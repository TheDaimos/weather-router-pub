"""DWD feature-selection model shared by provider and DWD-detail views.

Pure standard-library policy layer. No network calls or HA imports. Defaults are
preselected, but source support, network permission and consumer gates stay separate.
The HA host owns persistence, authorization, network gating and fetching. DWD CAP and
existing radar/OPERA providers retain their pre-existing independent controls.
"""
from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping, Any


@dataclass(frozen=True)
class Product:
    id: str
    group: str
    label: str
    kind: str
    implemented: bool = False


# Stable internal IDs: do not advertise new Consumer API capabilities here.
PRODUCTS = (
    Product("road_condition_forecast", "traffic", "Fahrbahnzustand (SWSMOS)", "model"),
    Product("road_temperature_forecast", "traffic", "Fahrbahntemperatur (SWSMOS)", "model"),
    Product("road_surface_observation", "traffic", "Straßenmessstellen (GMA/BUFR)", "observation"),
    Product("official_warnings", "warnings", "Amtliche Wetterwarnungen", "warning"),
    Product("station_observations", "observations", "Offizielle DWD-Messstationen (CDC)", "observation"),
    Product("point_forecast", "forecasts", "DWD-Vorhersage (MOSMIX)", "model"),
)
GROUPS = MappingProxyType({
    "traffic": "Verkehr & Straßenwetter",
    "warnings": "Amtliche Wetterwarnungen & Naturgefahren",
    "observations": "Messstationen & Umweltbeobachtung",
    "forecasts": "Vorhersagen & Modelle",
})
PRODUCT_BY_ID = MappingProxyType({item.id: item for item in PRODUCTS})
SELECTION_KEY = "dwd_product_preferences_v1"
# DWD options are preselected; no unimplemented or unauthorized fetch can occur.
DEFAULT_SELECTIONS = MappingProxyType({item.id: True for item in PRODUCTS})


def normalize_selections(raw: Any) -> dict[str, bool]:
    """Default missing choices to ON; explicit False always persists and wins.

    Unsupported sources and network gates remain OFF regardless of selection.
    """
    if not isinstance(raw, Mapping):
        return dict(DEFAULT_SELECTIONS)
    return {
        item.id: raw.get(item.id, True) is True
        for item in PRODUCTS
    }


def update_selections(raw: Any, changes: Mapping[str, bool]) -> dict[str, bool]:
    """Create new immutable-on-input settings after strict ID/type validation."""
    if not isinstance(changes, Mapping):
        raise ValueError("changes must be a mapping")
    invalid = set(changes) - set(PRODUCT_BY_ID)
    if invalid:
        raise ValueError("unknown DWD product")
    if any(type(value) is not bool for value in changes.values()):
        raise ValueError("DWD selections must be booleans")
    updated = normalize_selections(raw)
    updated.update(changes)
    return updated


def effective_selections(
    raw: Any,
    *,
    router_enabled: bool,
    dwd_provider_enabled: bool,
    allowed_network: bool,
    enabled_products: frozenset[str] = frozenset(),
) -> dict[str, bool]:
    """Hierarchical deny-only runtime permission, independent of default preferences.

    enabled_products must contain only source implementations actually approved
    by the host. A stored choice alone never claims source readiness.
    """
    if any(type(v) is not bool for v in (router_enabled, dwd_provider_enabled, allowed_network)):
        raise ValueError("gate flags must be booleans")
    selections = normalize_selections(raw)
    permitted = router_enabled and dwd_provider_enabled and allowed_network
    return {
        item.id: bool(permitted and selections[item.id] and item.id in enabled_products)
        for item in PRODUCTS
    }


def view_groups(
    raw: Any,
    *,
    router_enabled: bool,
    dwd_provider_enabled: bool,
    allowed_network: bool,
    enabled_products: frozenset[str] = frozenset(),
) -> tuple[dict[str, Any], ...]:
    """Identical model for provider settings and DWD module UI."""
    selected = normalize_selections(raw)
    effective = effective_selections(
        selected, router_enabled=router_enabled, dwd_provider_enabled=dwd_provider_enabled,
        allowed_network=allowed_network, enabled_products=enabled_products,
    )
    return tuple({
        "id": group_id,
        "title": title,
        "products": tuple({
            "id": item.id,
            "label": item.label,
            "data_kind": item.kind,
            "selected": selected[item.id],
            "supported": item.id in enabled_products,
            "effective": effective[item.id],
            "status": (
                "not_supported" if item.id not in enabled_products
                else "disabled" if not effective[item.id]
                else "active"
            ),
        } for item in PRODUCTS if item.group == group_id),
    } for group_id, title in GROUPS.items())
