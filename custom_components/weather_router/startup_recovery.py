"""Bounded runtime-only startup facts for the existing diagnostics export."""
from datetime import datetime, timezone
from time import monotonic


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def mark_consumer_ready(hass, product):
    report = hass.data.get("weather_router", {}).get("startup_recovery")
    if report is None:
        return
    at = utc_now()
    report.setdefault("first_consumer_ready_at", at)
    report["products"].setdefault(product, {}).setdefault("consumer_ready_at", at)


def mark_external_success(hass, product, started):
    report = hass.data.get("weather_router", {}).get("startup_recovery")
    if report is None:
        return
    facts = report["products"].setdefault(product, {})
    if "first_external_success_at" not in facts:
        facts["first_external_success_at"] = utc_now()
        facts["first_external_success_ms"] = round((monotonic()-started)*1000, 1)


async def measure_initial(report, product, refresh):
    started = monotonic()
    result = await refresh
    facts = report["products"].setdefault(product, {})
    facts["initial_refresh_ms"] = round((monotonic()-started)*1000, 1)
    facts["initial_refresh_status"] = result.get("status")
    if result.get("status") in ("ready", "unchanged"):
        facts.setdefault("first_external_success_at", utc_now())
    elif result.get("status") == "cache_hit":
        report["refresh_skipped_fresh_cache"] += 1
    if result.get("reason") in ("http_error", "network_error", "timeout", "invalid_payload"):
        facts["initial_refresh_error"] = result["reason"]
