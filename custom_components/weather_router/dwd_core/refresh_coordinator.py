"""Deduplicated asynchronous refresh adapter for DWD source snapshots.

A host-owned caller decides *when* to invoke a refresh, which source is
authorized, and whether it is enabled. No internal polling, HA imports,
network targets, credentials, timers, or reclassification of official warnings.
"""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from typing import Any

from .category_health import record_observation
from .preferences import PRODUCT_BY_ID
from .product_buffer import DwdProductBuffer

AsyncLoader = Callable[[], Awaitable[Any]]


class SourcePermissionRevoked(PermissionError):
    """Host gate was disabled while an authorized request was in flight."""


class DwdSourceFailure(Exception):
    """Secret-safe classified source failure; never expose raw HTTP exceptions."""

    def __init__(self, status: str, reason: str) -> None:
        allowed = {
            ("source_error", "http_error"),
            ("source_error", "parse_error"),
            ("source_error", "invalid_payload"),
            ("temporarily_unavailable", "network_error"),
            ("temporarily_unavailable", "http_error"),
            ("temporarily_unavailable", "timeout"),
        }
        if (status, reason) not in allowed:
            raise ValueError("invalid_dwd_source_failure_classification")
        self.status, self.reason = status, reason
        super().__init__(f"{status}:{reason}")


class DwdRefreshCoordinator:
    """Single-flight bounded refresh, independent for every DWD product."""

    def __init__(
        self, buffer: DwdProductBuffer,
        health: dict[str, dict[str, Any]],
    ) -> None:
        self.buffer = buffer
        self.health = health
        self._running: dict[str, asyncio.Task[dict[str, Any]]] = {}

    async def refresh(
        self, product_id: str, *,
        enabled: bool,
        loader: AsyncLoader,
        ttl_seconds: float,
        stale_seconds: float,
        successful_status: str = "ready",
        force: bool = False,
    ) -> dict[str, Any]:
        """Get and cache a validated whole-product snapshot.

        A domain-specific loader must return a complete immutable-capable JSON
        snapshot. CAP no-warning must be *explicitly* classified by the loader;
        this helper must never infer Entwarnung from an empty collection.
        """
        if product_id not in PRODUCT_BY_ID:
            raise ValueError("unknown_product")
        if type(enabled) is not bool:
            raise ValueError("enabled_must_be_boolean")
        if successful_status not in ("ready", "no_active_warning"):
            raise ValueError("invalid_success_classification")
        if successful_status == "no_active_warning" and product_id != "official_warnings":
            raise ValueError("only_official_warnings_may_report_no_active_warning")
        if type(force) is not bool:
            raise ValueError("force_must_be_boolean")
        if not enabled:
            record_observation(self.health, product_id, {
                "status": "disabled", "reason": "product_disabled",
            })
            return {"status": "disabled", "cached": False}

        running = self._running.get(product_id)
        if running is not None and not running.done():
            # A cancelled caller must not cancel a shared source download.
            return await asyncio.shield(running)
        # Reuse an up-to-date cached snapshot instead of contacting the DWD
        # on each client request. A host background tick may opt into force=True.
        if not force and self.buffer.status(product_id) == "fresh":
            return {"status": "cache_hit", "cached": True}

        def report(status: str, reason: str) -> None:
            record_observation(self.health, product_id, {
                "status": status, "reason": reason,
                "observed_at": datetime.now(timezone.utc).isoformat(),
            })

        async def run() -> dict[str, Any]:
            report("loading", "loading")
            try:
                payload = await loader()
                # Serialize/validate sizeable nationwide CAP data off the
                # Home Assistant event loop; the buffer locks its shared state.
                stored = await asyncio.to_thread(
                    self.buffer.put, product_id, payload,
                    ttl_seconds=ttl_seconds, stale_seconds=stale_seconds,
                )
            except asyncio.CancelledError:
                report("not_checked", "never_checked")
                raise
            except SourcePermissionRevoked:
                report("disabled", "product_disabled")
                return {"status": "disabled", "cached": False}
            except DwdSourceFailure as failure:
                report(failure.status, failure.reason)
                return {"status": failure.status, "cached": False}
            except TimeoutError:
                report("temporarily_unavailable", "timeout")
                return {"status": "temporarily_unavailable", "cached": False}
            except (ValueError, TypeError, OverflowError):
                report("source_error", "invalid_payload")
                return {"status": "source_error", "cached": False}
            except Exception:
                # Do not leak exception messages or remote URLs to clients.
                report("source_error", "unavailable")
                return {"status": "source_error", "cached": False}
            report(
                successful_status,
                "no_active_warning" if successful_status == "no_active_warning" else "none",
            )
            return {"status": successful_status, "cached": stored["stored"]}

        task = asyncio.create_task(run(), name=f"weather_router_dwd_{product_id}")
        self._running[product_id] = task
        def cleanup(completed: asyncio.Task[dict[str, Any]]) -> None:
            if self._running.get(product_id) is completed:
                self._running.pop(product_id, None)
        task.add_done_callback(cleanup)
        return await asyncio.shield(task)

    async def stop(self) -> None:
        """Cancel owned requests cleanly on integration unload."""
        pending = list(self._running.values())
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        self._running.clear()
