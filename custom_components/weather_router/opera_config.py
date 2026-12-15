"""Persistent, admin-only OPERA service preferences; scientific admission is separate."""
from __future__ import annotations
from math import isfinite
from urllib.parse import urlsplit

# Explicitly trusted public OPERA object stores. An arbitrary URL would permit SSRF
# from Home Assistant's privileged server-side network context.
DEFAULT_PRIMARY = "https://s3.r1.cloud.eumetsat.int/openradar-24h/"
DEFAULT_BACKUP = "https://object-store.os-api.cci1.ecmwf.int/openradar-24h-backup/"
ALLOWED_SOURCE_PREFIXES = {
    "s3.r1.cloud.eumetsat.int": "/openradar-24h/",
    "object-store.os-api.cci1.ecmwf.int": "/openradar-24h-backup/",
    "s3.waw3-1.cloudferro.com": "/openradar-24h/",
}


def _trusted_bucket_path(host):
    """Provider-controlled domains may rotate their S3 subdomain without a release."""
    if host in ALLOWED_SOURCE_PREFIXES:
        return ALLOWED_SOURCE_PREFIXES[host]
    if host.endswith(".eumetsat.int") and host != ".eumetsat.int":
        return "/openradar-24h/"
    if host.endswith(".ecmwf.int") and host != ".ecmwf.int":
        return "/openradar-24h-backup/"
    return None


def validate_opera_source_url(value):
    """Admit only known official HTTPS object-store roots, never arbitrary URLs."""
    if type(value) is not str or len(value) > 256:
        raise ValueError("invalid_opera_source_url")
    try:
        p = urlsplit(value)
        if (p.scheme != "https" or _trusted_bucket_path(p.hostname or "") is None
                or p.netloc != p.hostname or p.username or p.password
                or p.port not in (None, 443) or p.query or p.fragment
                or p.path != _trusted_bucket_path(p.hostname)):
            raise ValueError("invalid_opera_source_url")
    except (ValueError, TypeError) as exc:
        raise ValueError("invalid_opera_source_url") from exc
    return value



PRODUCTS = ("RATE", "DBZH", "ACRR")
DEFAULTS = {"RATE": True, "DBZH": True, "ACRR": True}
MIN_AGE, MAX_AGE = 900, 3600

def _saved_source(options, key, fallback):
    try:
        return validate_opera_source_url(options.get(key, fallback))
    except ValueError:
        return fallback


def read_config(options):
    raw = options.get("opera_services", {})
    if not isinstance(raw, dict):
        raw = {}
    services = {p: raw.get(p, DEFAULTS[p]) is True for p in PRODUCTS}
    def age(key, old, default):
        value = options.get(key, options.get(old, default))
        return value if type(value) is int and MIN_AGE <= value <= MAX_AGE else default
    freshness = age("opera_max_age_seconds", "opera_dev_preview_max_age_seconds", 1650)
    stale = age("opera_stale_after_seconds", "opera_dev_preview_stale_after_seconds", 1651)
    return {
        "services": services,
        "source_primary": _saved_source(options, "opera_source_primary", DEFAULT_PRIMARY),
        "source_backup": _saved_source(options, "opera_source_backup", DEFAULT_BACKUP),
        "source_failover": options.get("opera_source_failover", True) is True,
        "max_age_seconds": freshness,
        "stale_after_seconds": stale,
        "max_stale_age_seconds": age("opera_max_stale_age_seconds", "opera_max_stale_age_seconds", MAX_AGE),
        "serve_stale": options.get("opera_serve_stale", options.get("opera_dev_preview_serve_stale", False)) is True,
        "scientific_status": {p: "UNVERIFIED" for p in PRODUCTS},
    }

def update_config(options, request):
    """Validate first, then return a new options mapping without enabling the provider."""
    if not isinstance(request, dict) or set(request) - {"services", "max_age_seconds", "stale_after_seconds", "serve_stale", "max_stale_age_seconds", "source_primary", "source_backup", "source_failover"}:
        raise ValueError("unknown_opera_setting")
    updated = dict(options)
    current = read_config(options)
    for field in ("max_age_seconds", "stale_after_seconds", "serve_stale"):
        updated["opera_" + field] = current[field]
        updated.pop("opera_dev_preview_" + field, None)
    for field in ("source_primary", "source_backup"):
        if field in request:
            updated["opera_" + field] = validate_opera_source_url(request[field])
    if "source_failover" in request:
        if type(request["source_failover"]) is not bool:
            raise ValueError("invalid_opera_source_failover")
        updated["opera_source_failover"] = request["source_failover"]
    if "services" in request:
        raw = request["services"]
        if not isinstance(raw, dict) or set(raw) != set(PRODUCTS) or any(type(v) is not bool for v in raw.values()):
            raise ValueError("invalid_opera_services")
        updated["opera_services"] = dict(raw)
    for public, stored in (("max_age_seconds", "opera_max_age_seconds"),
                           ("stale_after_seconds", "opera_stale_after_seconds"),
                           ("max_stale_age_seconds", "opera_max_stale_age_seconds")):
        if public in request:
            value = request[public]
            if type(value) is not int or not MIN_AGE <= value <= MAX_AGE:
                raise ValueError("invalid_opera_age")
            updated[stored] = value
            legacy = "opera_dev_preview_" + public
            updated.pop(legacy, None)
    if "serve_stale" in request:
        if type(request["serve_stale"]) is not bool:
            raise ValueError("invalid_opera_stale_flag")
        updated["opera_serve_stale"] = request["serve_stale"]
        updated.pop("opera_dev_preview_serve_stale", None)
    return updated

def frame_status(age_seconds, settings):
    """Classify a diagnostic frame without ever granting scientific approval."""
    if type(age_seconds) not in (int, float) or not isfinite(age_seconds) or age_seconds < 0:
        return "UNAVAILABLE"
    stale = settings["stale_after_seconds"]
    maximum = settings["max_age_seconds"]
    delivery = max(maximum, settings.get("max_stale_age_seconds", MAX_AGE)) if settings["serve_stale"] else maximum
    if age_seconds > delivery:
        return "UNAVAILABLE"
    if age_seconds > stale or age_seconds > maximum:
        return "STALE"
    return "CURRENT"


def service_allowed(options, product):
    """Independent opt-in, never enough for scientific approval."""
    return product in PRODUCTS and read_config(options)["services"][product] is True
