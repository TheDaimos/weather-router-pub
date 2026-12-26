"""Bounded in-memory source snapshot buffer for future DWD product adapters.

No HA imports, networking, timers, persistence or automatic consent. The owning
host schedules refreshes, enforces network gates and maps source outcomes into
category_health. Separate per-product slots share a bounded global byte budget.

This is deliberately NOT the MapLibre raster byte buffer or the protected OPERA
HDF5 original-file ring buffer.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from time import monotonic
from threading import RLock
from typing import Any, Mapping

from .preferences import PRODUCT_BY_ID

DEFAULT_MAX_BYTES = 16 * 1024 * 1024
DEFAULT_MAX_ENTRY_BYTES = 8 * 1024 * 1024
DEFAULT_MAX_STALE_SECONDS = 3600.0


@dataclass
class _Snapshot:
    data: Any
    size: int
    fetched_monotonic: float
    fetched_at: str
    valid_until: float
    stale_until: float
    last_access: float


class DwdProductBuffer:
    """Safe, bounded source snapshots, with stale-only metadata on failure.

    The caller MUST check the same data-kind, DWD product, site and permissions
    before using the payload; this is a source snapshot, not an authorized
    Consumer response or warning decision.
    """

    def __init__(
        self, *, limit_bytes: int = DEFAULT_MAX_BYTES,
        entry_limit_bytes: int = DEFAULT_MAX_ENTRY_BYTES,
    ) -> None:
        if type(limit_bytes) is not int or not 1 <= limit_bytes <= 64 * 1024 * 1024:
            raise ValueError("invalid_total_limit")
        if type(entry_limit_bytes) is not int or not 1 <= entry_limit_bytes <= limit_bytes:
            raise ValueError("invalid_entry_limit")
        self.limit_bytes = limit_bytes
        self.entry_limit_bytes = entry_limit_bytes
        self._data: dict[str, _Snapshot] = {}
        self._used = 0
        self._lock = RLock()
        self._closed = False

    @property
    def used_bytes(self) -> int:
        return self._used

    def _now(self, value: float | None) -> float:
        current = monotonic() if value is None else value
        if type(current) not in (float, int) or not 0 <= current < float("inf"):
            raise ValueError("invalid_clock")
        return float(current)

    def put(
        self, product_id: str, payload: Any, *,
        ttl_seconds: float, stale_seconds: float = DEFAULT_MAX_STALE_SECONDS,
        now: float | None = None, fetched_at: str | None = None,
    ) -> dict[str, Any]:
        """Accept only complete JSON-safe bounded snapshots, atomically.

        Failed writes do NOT discard a previous good snapshot.
        """
        if product_id not in PRODUCT_BY_ID:
            raise ValueError("unknown_product")
        if (type(ttl_seconds) not in (int, float)
                or not 0 < ttl_seconds <= 86400):
            raise ValueError("invalid_ttl")
        if (type(stale_seconds) not in (int, float)
                or not 0 <= stale_seconds <= 86400):
            raise ValueError("invalid_stale_window")
        stamp = fetched_at or datetime.now(timezone.utc).isoformat()
        if not isinstance(stamp, str) or len(stamp) > 40:
            raise ValueError("invalid_source_timestamp")
        dt = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            raise ValueError("timestamp_must_have_timezone")
        stamp = dt.astimezone(timezone.utc).isoformat()
        # Canonical serialization ensures no unsafe objects, NaNs, hidden bytes
        # or mutable references. The stored JSON object is decoded afresh to callers.
        raw = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
        size = len(raw)
        if size > self.entry_limit_bytes:
            raise ValueError("entry_too_large")
        current = self._now(now)
        value = json.loads(raw)
        with self._lock:
            if self._closed:
                raise RuntimeError("dwd_buffer_closed")
            previous = self._data.pop(product_id, None)
            if previous is not None:
                self._used -= previous.size
            # Evict oldest access first; this is a byte-bounded LRU.
            while self._data and self._used + size > self.limit_bytes:
                oldest = min(self._data, key=lambda key: self._data[key].last_access)
                self._used -= self._data.pop(oldest).size
            self._data[product_id] = _Snapshot(
                data=value, size=size, fetched_monotonic=current, fetched_at=stamp,
                valid_until=current + float(ttl_seconds),
                stale_until=current + float(ttl_seconds) + float(stale_seconds),
                last_access=current,
            )
            self._used += size
            return {"stored": True, "size_bytes": size}

    def status(self, product_id: str, *, now: float | None = None) -> str:
        """Fast freshness lookup without copying a potentially large payload."""
        if product_id not in PRODUCT_BY_ID:
            raise ValueError("unknown_product")
        current = self._now(now)
        with self._lock:
            item = self._data.get(product_id)
            if item is None:
                return "miss"
            if current > item.stale_until:
                return "expired"
            return "fresh" if current < item.valid_until else "stale"

    def get(
        self, product_id: str, *, now: float | None = None,
        allow_stale: bool = False,
    ) -> dict[str, Any]:
        """Read a safe snapshot without re-labelling stale data as fresh."""
        if product_id not in PRODUCT_BY_ID:
            raise ValueError("unknown_product")
        current = self._now(now)
        with self._lock:
            item = self._data.get(product_id)
            if item is None:
                return {"status": "miss", "data": None, "age_seconds": None}
            if current > item.stale_until:
                # Keep metadata until eviction; never return expired payload bytes.
                # This prevents a formerly green source from appearing fresh when
                # the last usable snapshot ages out.
                return {
                    "status": "expired", "data": None,
                    "age_seconds": max(0.0, current - item.fetched_monotonic),
                    "fetched_at": item.fetched_at,
                    "usable": False, "stale_available": False,
                }
            fresh = current < item.valid_until
            age = max(0.0, current - item.fetched_monotonic)
            item.last_access = current
            return {
                "status": "fresh" if fresh else "stale",
                "data": deepcopy(item.data) if fresh or allow_stale else None,
                "age_seconds": age,
                "fetched_at": item.fetched_at,
                "usable": fresh,
                "stale_available": not fresh,
            }

    def invalidate(self, product_id: str) -> None:
        if product_id not in PRODUCT_BY_ID:
            raise ValueError("unknown_product")
        with self._lock:
            old = self._data.pop(product_id, None)
            if old is not None:
                self._used -= old.size

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
            self._used = 0

    def close(self) -> None:
        """Permanently stop accepting writes, including pending executor work."""
        with self._lock:
            self._closed = True
            self._data.clear()
            self._used = 0

    def metadata(self, *, now: float | None = None) -> dict[str, Any]:
        """No payload, coordinates or raw URLs exposed in diagnostics."""
        current = self._now(now)
        with self._lock:
            entries = {}
            for key, entry in self._data.items():
                entries[key] = {
                    "age_seconds": max(0.0, current - entry.fetched_monotonic),
                    "fresh": current < entry.valid_until,
                    "stale_available": entry.valid_until <= current <= entry.stale_until,
                    "expired": current > entry.stale_until,
                    "size_bytes": entry.size,
                    "fetched_at": entry.fetched_at,
                }
            return {"used_bytes": self._used, "limit_bytes": self.limit_bytes,
                    "entries": entries}
