"""GBIF authorization: the regular WeatherRouter provider rule, nothing more.

Since 1.0.5.4 GBIF is a regular provider. Requests are allowed exactly when
(1) WeatherRouter is active, (2) the domain ``biological_hazards`` is active and
(3) the provider ``gbif_biodiversity`` is active. There is no fourth consent.
The former ``gbif_domain_consent`` option is migrated once by
:func:`migrate_legacy_consent` so that no update changes the effective state.
(Module name kept for import stability.)
"""
from __future__ import annotations

from typing import Any

from .const import (
    CONF_ENABLED_DOMAINS,
    CONF_ENABLED_PROVIDERS,
    CONF_ROUTER_ENABLED,
    DOMAIN,
    LEGACY_CONF_GBIF_DOMAIN_CONSENT,
)

GBIF_PROVIDER = "gbif_biodiversity"
GBIF_DOMAIN = "biological_hazards"


def gbif_options_allow(options: dict[str, Any]) -> bool:
    """Router, domain and provider active; lists/defaults never imply access."""
    domains = options.get(CONF_ENABLED_DOMAINS)
    providers = options.get(CONF_ENABLED_PROVIDERS)
    return (
        options.get(CONF_ROUTER_ENABLED) is True
        and isinstance(domains, (list, tuple, set, frozenset))
        and GBIF_DOMAIN in domains
        and isinstance(providers, (list, tuple, set, frozenset))
        and GBIF_PROVIDER in providers
    )


def require_gbif_access(hass: Any) -> None:
    """Fail closed immediately before a GBIF request, including direct callers.

    Diagnostics, maps and tests reach GBIF only through the provider, which
    calls this guard; a direct call has no profile and cannot bypass it.
    """
    entries = hass.config_entries.async_entries(DOMAIN)
    if not entries or not gbif_options_allow(entries[0].options):
        raise PermissionError("GBIF benötigt aktiven Router, Fachbereich und Provider")


def migrate_legacy_consent(options: dict[str, Any]) -> dict[str, Any]:
    """Drop the obsolete consent; the regular provider switch decides.

    Operator decision 2026-12-16: GBIF is switched on by the update wherever its
    provider switch is on (single installation). A manually disabled provider,
    domain or router stays exactly as it is; no other setting is touched.
    """
    if LEGACY_CONF_GBIF_DOMAIN_CONSENT not in options:
        return options
    migrated = dict(options)
    migrated.pop(LEGACY_CONF_GBIF_DOMAIN_CONSENT)
    return migrated
