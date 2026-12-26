"""DWD category health projection for WeatherRouter and optional clients.

Additive, independent of the frozen Consumer V1/V2 contracts. No network access,
secrets, personal coordinates, exceptions, timers or Home Assistant imports.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

from .preferences import GROUPS, PRODUCTS, normalize_selections

SCHEMA = "weather_router.dwd_category_health.v1"
ALLOWED = frozenset({
    "ready", "no_active_warning", "no_data", "stale", "source_error",
    "temporarily_unavailable", "not_covered", "disabled", "not_supported",
    "not_checked", "loading",
})
FAULT_STATUSES = frozenset({"source_error", "temporarily_unavailable", "stale"})
# Error codes are machine-readable, not exception messages, URLs, or raw remote data.
REASONS = frozenset({
    "none", "no_active_warning", "empty_dataset", "data_outdated", "network_error",
    "timeout", "http_error", "parse_error", "invalid_payload", "unavailable",
    "no_coverage", "router_disabled", "provider_disabled", "product_disabled",
    "network_disabled", "not_implemented", "never_checked", "loading",
})
IDS = frozenset(p.id for p in PRODUCTS)


def point_cache_details(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Allowlisted additive diagnostics; never forward arbitrary source fields."""
    result = {}
    for field in ("measurement_at", "model_run_at", "issued_at", "last_attempt_at", "last_success_at"):
        value = raw.get(field)
        try:
            result[field] = clean_observation(dict(status="ready",observed_at=value))["observed_at"]
        except (ValueError,TypeError,OverflowError):
            result[field] = None
    if raw.get("availability") in ("available","partial","unavailable"):
        result["availability"] = raw["availability"]
    children = raw.get("subproducts")
    if isinstance(children,list):
        safe = []
        for child in children[:128]:
            if not isinstance(child,Mapping):
                continue
            identity = child.get("id")
            if not isinstance(identity,str) or len(identity) > 160 or not all(c.isascii() and (c.isalnum() or c in "_:-") for c in identity):
                continue
            try:
                entry = clean_observation(child)
                entry["id"] = identity
                for field in ("measurement_at","model_run_at","issued_at","cached_at","checked_at","last_success_at"):
                    entry[field] = clean_observation(dict(status="ready",observed_at=child.get(field)))["observed_at"]
                if child.get("cache_state") not in ("fresh","stale","empty"):
                    continue
                entry["cache_state"] = child["cache_state"]
                safe.append(entry)
            except (ValueError,TypeError,OverflowError):
                continue
        result["subproducts"] = safe
    return result


def clean_observation(raw: Any) -> dict[str, Any]:
    """Strictly sanitize input; discard all unexpected/private/provider fields."""
    if not isinstance(raw, Mapping):
        raise ValueError("observation must be a mapping")
    status = raw.get("status")
    reason = raw.get("reason", "none")
    if status not in ALLOWED or reason not in REASONS:
        raise ValueError("unsupported category status or reason")
    captured = raw.get("observed_at")
    if captured is not None:
        if not isinstance(captured, str) or len(captured) > 40:
            raise ValueError("invalid observed_at")
        dt = datetime.fromisoformat(captured.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            raise ValueError("timestamp requires timezone")
        captured = dt.astimezone(timezone.utc).isoformat()
    age = raw.get("age_seconds")
    if age is not None and (type(age) not in (int, float) or not 0 <= age <= 31_536_000):
        raise ValueError("invalid age")
    return {
        "status": status, "reason": reason,
        "observed_at": captured, "age_seconds": age,
    }


def record_observation(store: dict[str, Any], product_id: str, raw: Mapping[str, Any]) -> None:
    """Replace only the target product; one failed source cannot taint others."""
    if product_id not in IDS:
        raise ValueError("unknown DWD product")
    store[product_id] = clean_observation(raw)


def category_health(
    raw_prefs: Any,
    observations: Mapping[str, Any] | None,
    *,
    router_enabled: bool,
    provider_enabled: bool,
    network_allowed: bool,
    implemented: frozenset[str] = frozenset(),
    cache_metadata: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """One safe read-only snapshot for admin UI, GR and WSP consumers.

    A new preference defaults ON. That alone does not make an unimplemented
    capability available and does not invent an observation of success/failure.
    """
    for flag in (router_enabled, provider_enabled, network_allowed):
        if type(flag) is not bool:
            raise ValueError("gates must be booleans")
    selected = normalize_selections(raw_prefs)
    seen = observations if isinstance(observations, Mapping) else {}
    cache_entries = cache_metadata if isinstance(cache_metadata, Mapping) else {}
    rows = []
    for group_id, title in GROUPS.items():
        products = []
        for product in PRODUCTS:
            if product.group != group_id:
                continue
            enabled = selected[product.id]
            supported = product.id in implemented
            raw = seen.get(product.id)
            cached = cache_entries.get(product.id)
            cached = cached if isinstance(cached, Mapping) else {}
            cached_stale = cached.get("stale_available") is True
            cached_expired = cached.get("expired") is True
            try:
                state = clean_observation(raw) if supported and isinstance(raw, Mapping) else None
            except (TypeError, ValueError, OverflowError):
                # Invalid telemetry in one source must not break other categories.
                state = {"status": "source_error", "reason": "invalid_payload",
                         "observed_at": None, "age_seconds": None}
            if not router_enabled:
                code, reason = "disabled", "router_disabled"
            elif not provider_enabled:
                code, reason = "disabled", "provider_disabled"
            elif not enabled:
                code, reason = "disabled", "product_disabled"
            elif not supported:
                code, reason = "not_supported", "not_implemented"
            elif not network_allowed:
                code, reason = "disabled", "network_disabled"
            elif state is None:
                code, reason = "not_checked", "never_checked"
            else:
                code, reason = state["status"], state["reason"]
            # Source errors remain source errors, even when old cached data is
            # still present. A formerly good snapshot cannot hide a new failure.
            if ((cached_stale or cached_expired)
                    and code in ("ready", "no_active_warning", "not_checked")):
                code, reason = "stale", "data_outdated"
            products.append({
                "id": product.id, "label": product.label, "data_kind": product.kind,
                "selected": enabled, "supported": supported,
                "status": code, "reason": reason,
                "is_error": code in FAULT_STATUSES,
                "observed_at": state["observed_at"] if state else None,
                "age_seconds": state["age_seconds"] if state else None,
                "cache_state": (
                    "expired" if cached_expired else "stale" if cached_stale else
                    "fresh" if cached.get("fresh") is True else "empty"
                ),
                "cached_age_seconds": cached.get("age_seconds")
                    if type(cached.get("age_seconds")) in (int, float) else None,
                "cached_at": cached.get("fetched_at")
                    if isinstance(cached.get("fetched_at"), str) else None,
                **(point_cache_details(cached) if "subproducts" in cached else {}),
            })
        has_fault = any(p["is_error"] for p in products)
        has_ready = any(p["status"] in ("ready", "no_active_warning") for p in products)
        all_off = all(p["status"] in ("disabled", "not_supported") for p in products)
        group_status = (
            "error" if has_fault else "ready" if has_ready else
            "disabled" if all_off else "unknown"
        )
        rows.append({"id": group_id, "title": title, "status": group_status, "products": products})
    return {"schema": SCHEMA, "source": "weather_router", "groups": rows}
