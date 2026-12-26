"""WeatherRouter Home Assistant integration."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from math import isfinite
from functools import partial
from pathlib import Path
from typing import Any

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_LATITUDE, ATTR_LONGITUDE
from homeassistant.core import HomeAssistant, callback, valid_entity_id
from homeassistant.exceptions import ConfigEntryError, ServiceValidationError
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.typing import ConfigType

from .const import (
    CONF_ENABLED_DOMAINS,
    CONF_ENABLED_PROVIDERS,
    CONF_CONSUMER_PROFILES,
    CONF_REFERENCE_LOCATION,
    CONF_ROUTER_ENABLED,
    CONF_SHOW_SIDEBAR_PANEL,
    DEFAULT_OPTIONS,
    DOMAIN,
    INTEGRATION_VERSION,
    LOCATION_DOMAINS,
    PLATFORMS,
    ROUTER_DOMAINS,
)
from .consumer_api import async_register as async_register_consumer_api
from .consumer_raster_mosaic_api import async_register as async_register_consumer_mosaic_api
from .consumer_wind_field_api import async_register as async_register_consumer_wind_field_api
from .consumer_temperature_field_api import async_register as async_register_consumer_temperature_field_api
from .consumer_synoptic_api import async_register as async_register_consumer_synoptic_api
from .consumer_api_monitor_ws import async_register as async_register_monitor_api, async_unload as async_unload_monitor
from .consumer_profiles import validate_consumer_profiles
from .dwd_core.preferences import SELECTION_KEY, normalize_selections, update_selections
from .dwd_core.product_buffer import DwdProductBuffer
from .dwd_core.refresh_coordinator import DwdRefreshCoordinator
from .consumer_event_time_policy import _declared_policies
from .extensions import async_notify_routing_changed, async_setup_extensions, async_unload_extensions
from .websocket_api import async_register as async_register_websocket_api
from .routing_diagnostics import async_register as async_register_routing_diagnostics_api
from .opera_ha_core_runtime_ws import async_register as async_register_opera_core_runtime

LAB_URL_PATH = "weather-router-lab"
LAB_STATIC_URL = "/weather_router_static"
LAB_FRONTEND_REV = "2026-12-26-wr-v1.0.7-final-loader360"


def _validate_options(options: dict[str, Any]) -> None:
    """Validate the complete current WeatherRouter options model."""
    maximum = options.get("weather_router_disk_cache_max_mib", 256)
    if type(maximum) is not int or not 256 <= maximum <= 2048:
        raise ValueError("invalid storage maximum")
    reference = options[CONF_REFERENCE_LOCATION]
    if (
        not isinstance(reference, str)
        or not valid_entity_id(reference)
        or reference.split(".", 1)[0] not in LOCATION_DOMAINS
    ):
        raise ValueError(f"Invalid reference_location: {reference!r}")


    if not isinstance(options[CONF_ROUTER_ENABLED], bool):
        raise ValueError("router_enabled must be boolean")
    if not isinstance(options[CONF_SHOW_SIDEBAR_PANEL], bool):
        raise ValueError("show_sidebar_panel must be boolean")

    domains = options[CONF_ENABLED_DOMAINS]
    if (
        not isinstance(domains, (list, tuple))
        or any(not isinstance(item, str) or item not in ROUTER_DOMAINS for item in domains)
        or len(set(domains)) != len(domains)
    ):
        raise ValueError("enabled_domains contains an unsupported router domain")

    validate_consumer_profiles(options[CONF_CONSUMER_PROFILES])

    providers = options[CONF_ENABLED_PROVIDERS]
    if (
        not isinstance(providers, (list, tuple))
        or any(
            not isinstance(item, str)
            or not item
            or not item.replace("_", "").isalnum()
            for item in providers
        )
        or len(set(providers)) != len(providers)
    ):
        raise ValueError("enabled_providers contains an invalid provider id")


def _options_with_defaults(existing: dict[str, Any]) -> dict[str, Any]:
    """Add missing defaults without overwriting existing valid choices."""
    options = {**DEFAULT_OPTIONS, **existing}
    _validate_options(options)
    return options


@dataclass(frozen=True, slots=True)
class ReferenceContext:
    """Resolved metadata for the optional default/reference location."""

    entity_id: str
    domain: str
    available: bool
    latitude: float | None
    longitude: float | None

    @property
    def has_coordinates(self) -> bool:
        """Return whether the reference currently has usable coordinates."""
        return self.latitude is not None and self.longitude is not None


@dataclass(slots=True)
class WeatherRouterRuntimeData:
    """Runtime access to WeatherRouter's Config Entry backed state."""

    hass: HomeAssistant
    entry: ConfigEntry[WeatherRouterRuntimeData]
    # Per-instance bounded DWD snapshot buffer. No implicit fetching, no
    # filesystem writes and no state shared with OPERA's original-file ring.
    dwd_product_buffer: DwdProductBuffer = field(default_factory=DwdProductBuffer)
    dwd_product_health: dict[str, dict[str, Any]] = field(default_factory=dict)
    dwd_refresher: DwdRefreshCoordinator | None = None
    dwd_cap_disk_task: Any = None
    dwd_swsmos_disk_task: Any = None

    def dwd_refresh_coordinator(self) -> DwdRefreshCoordinator:
        """Host-owned single-flight refresher, created only when explicitly used."""
        if self.dwd_refresher is None:
            self.dwd_refresher = DwdRefreshCoordinator(
                self.dwd_product_buffer, self.dwd_product_health
            )
        return self.dwd_refresher

    def get(self, key: str) -> Any:
        """Return a setting from Config Entry options."""
        return self.entry.options[key]

    @callback
    def async_set(self, key: str, value: Any) -> None:
        """Validate and persist one option atomically."""
        options = {**self.entry.options, key: value}
        try:
            _validate_options(options)
        except ValueError as err:
            raise ServiceValidationError(str(err)) from err
        self.hass.config_entries.async_update_entry(self.entry, options=options)

    def consumer_profiles(self) -> dict[str, dict[str, Any]]:
        """Return a defensive copy of persisted Consumer API profiles."""
        return {
            profile_id: dict(profile)
            for profile_id, profile in self.get(CONF_CONSUMER_PROFILES).items()
        }

    @callback
    def async_set_consumer_profiles(
        self,
        profiles: dict[str, dict[str, Any]],
    ) -> None:
        """Validate and persist the complete Consumer API profile set atomically."""
        validate_consumer_profiles(profiles)
        self.async_set(CONF_CONSUMER_PROFILES, profiles)

    def routing_settings(self) -> dict[str, Any]:
        """Return the persistent router eligibility settings."""
        return {
            "router_enabled": bool(self.get(CONF_ROUTER_ENABLED)),
            "enabled_domains": tuple(self.get(CONF_ENABLED_DOMAINS)),
            "enabled_providers": tuple(self.get(CONF_ENABLED_PROVIDERS)),
            "dwd_product_preferences": normalize_selections(self.entry.options.get(SELECTION_KEY)),
        }

    @callback
    def async_set_routing(
        self,
        *,
        router_enabled: bool | None = None,
        enabled_domains: list[str] | tuple[str, ...] | None = None,
        enabled_providers: list[str] | tuple[str, ...] | None = None,
        dwd_product_preferences: dict[str, bool] | None = None,
    ) -> None:
        """Persist routing and optional DWD preferences atomically."""
        options = dict(self.entry.options)
        if dwd_product_preferences is not None:
            options[SELECTION_KEY] = update_selections(
                options.get(SELECTION_KEY), dwd_product_preferences
            )
        if router_enabled is not None:
            options[CONF_ROUTER_ENABLED] = router_enabled
        if enabled_domains is not None:
            options[CONF_ENABLED_DOMAINS] = list(dict.fromkeys(enabled_domains))
        if enabled_providers is not None:
            options[CONF_ENABLED_PROVIDERS] = list(dict.fromkeys(enabled_providers))
        try:
            _validate_options(options)
        except ValueError as err:
            raise ServiceValidationError(str(err)) from err
        self.hass.config_entries.async_update_entry(self.entry, options=options)
        # A DWD product checkbox only changes its own stored preference.
        # Avoid needless global routing invalidation and unrelated cache work.
        if any(value is not None for value in (
            router_enabled, enabled_domains, enabled_providers
        )):
            self.hass.async_create_task(
                async_notify_routing_changed(self.hass, self.entry, options)
            )

    def reference_context(self) -> ReferenceContext:
        """Resolve the configured default location without inventing coordinates."""
        entity_id = self.get(CONF_REFERENCE_LOCATION)
        domain = entity_id.split(".", 1)[0]
        state = self.hass.states.get(entity_id)
        if state is None or state.state in {"unknown", "unavailable"}:
            return ReferenceContext(entity_id, domain, False, None, None)

        latitude = _coordinate(state.attributes.get(ATTR_LATITUDE), -90.0, 90.0)
        longitude = _coordinate(state.attributes.get(ATTR_LONGITUDE), -180.0, 180.0)
        return ReferenceContext(entity_id, domain, True, latitude, longitude)


def _coordinate(value: Any, minimum: float, maximum: float) -> float | None:
    """Return one finite in-range coordinate or None."""
    if isinstance(value, bool):
        return None
    try:
        coordinate = float(value)
    except (TypeError, ValueError):
        return None
    if not isfinite(coordinate) or not minimum <= coordinate <= maximum:
        return None
    return coordinate


type WeatherRouterConfigEntry = ConfigEntry[WeatherRouterRuntimeData]


async def _async_register_lab_panel(hass: HomeAssistant) -> None:
    """Register the admin-only diagnostic Lab panel."""
    frontend.async_remove_panel(hass, LAB_URL_PATH, warn_if_unknown=False)
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=LAB_URL_PATH,
        webcomponent_name="weather-router-lab-dev-loader",
        sidebar_title="WeatherRouter",
        sidebar_icon="mdi:weather-partly-cloudy",
        module_url=f"{LAB_STATIC_URL}/weather-router-lab-dev-loader.js?v={LAB_FRONTEND_REV}",
        require_admin=True,
        config={"development_lab": True, "version": INTEGRATION_VERSION, "frontend_hot_reload": True},
        handle_safe_area=True,
    )


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register static Lab assets and the diagnostic WebSocket API once."""
    await hass.http.async_register_static_paths(
        [StaticPathConfig(LAB_STATIC_URL, str(Path(__file__).parent / "frontend"), False)]
    )
    # Warm the strict event-time policy cache outside Home Assistant's event loop.
    # A first Consumer capability WebSocket request must never read files synchronously.
    await hass.async_add_executor_job(_declared_policies)
    # Reap only stale historical OPERA diagnostic files; never touch live jobs.
    from .opera_historical_diagnostic import cleanup_orphans
    try:
        await hass.async_add_executor_job(cleanup_orphans)
    except (OSError, ValueError):
        # A cleanup error must not prevent native-free V1/V2 from loading.
        pass
    async_register_websocket_api(hass)
    from .storage_ws import async_register as register_storage
    register_storage(hass)
    async_register_consumer_api(hass)
    async_register_consumer_mosaic_api(hass)
    async_register_consumer_wind_field_api(hass)
    async_register_consumer_temperature_field_api(hass)
    async_register_consumer_synoptic_api(hass)
    async_register_monitor_api(hass)
    async_register_routing_diagnostics_api(hass)
    async_register_opera_core_runtime(hass)
    from .opera_ring_ws import async_register as async_register_opera_ring
    async_register_opera_ring(hass)
    from .opera_settings_ws import async_register as async_register_opera_settings
    async_register_opera_settings(hass)
    from .nasa_mosaic_settings import async_register as async_register_nasa_mosaic
    async_register_nasa_mosaic(hass)
    # Existing authenticated view: installed once, with an initially closed gate.
    from .opera_rate_delivery import RateDelivery
    from .opera_tile_http import OperaTileView
    from .opera_preview_age_policy import preview_continuity_from_entries
    preview_max_age = lambda: preview_continuity_from_entries(hass.config_entries.async_entries(DOMAIN))["delivery_limit_seconds"]
    delivery = RateDelivery(max_age_seconds=preview_max_age)
    area = hass.data.setdefault(DOMAIN, {})
    from .opera_config import service_allowed
    def admin_allowed(user, product):
        entries = hass.config_entries.async_entries(DOMAIN)
        options = entries[0].options if entries else {}
        return (user is not None and product == "RATE"
                and area.get("opera_rate_delivery", {}).get("enabled") is True
                and options.get(CONF_ROUTER_ENABLED, True) is True
                and "opera" in options.get(CONF_ENABLED_PROVIDERS, ())
                and service_allowed(options, "RATE"))
    area["opera_rate_delivery"] = {
        "delivery": delivery, "registry": delivery.registry,
        "http_route_active": True, "enabled": False,
        "profile_authorizer": lambda user, query: (
            user is not None
            and isinstance(query, dict)
            and query.get("capability") == "weather.precipitation.layer"),
    }
    hass.http.register_view(OperaTileView(
        hass, registry_lookup=delivery.registry.lookup,
        is_permitted=admin_allowed,
        is_provider_enabled=lambda: any(
            "opera" in entry.options.get(CONF_ENABLED_PROVIDERS, ())
            and entry.options.get(CONF_ROUTER_ENABLED, True) is True
            and service_allowed(entry.options, "RATE")
            for entry in hass.config_entries.async_entries(DOMAIN)),
        is_enabled=lambda: area.get("opera_rate_delivery", {}).get("enabled") is True,
        is_diagnostic=delivery.registry.is_diagnostic,
        max_age_seconds=preview_max_age))
    # VIS-01: isolated, explicitly disabled on each HA restart.
    # This is not the scientific tile view and cannot be enabled by updates.
    from .opera_preview_tile import OperaPreviewTileView
    # Preserve an explicit administrator opt-in through config-entry/panel reloads.
    # hass.data is process-local; live Config Entry options determine the gate.
    preview_state = area.setdefault("opera_preview", {"http_route_active": True})
    preview_state["http_route_active"] = True
    def preview_allowed():
        return any(entry.options.get("opera_dev_preview_enabled") is True
                   and service_allowed(entry.options, "RATE")
                   for entry in hass.config_entries.async_entries(DOMAIN))
    hass.http.register_view(OperaPreviewTileView(
        hass, registry_lookup=delivery.registry.lookup,
        is_diagnostic=delivery.registry.is_diagnostic,
        enabled=lambda: preview_allowed(),
        max_age_seconds=preview_max_age,
        provider_enabled=lambda: any(
            "opera" in entry.options.get(CONF_ENABLED_PROVIDERS, ())
            and entry.options.get(CONF_ROUTER_ENABLED, True) is True
            for entry in hass.config_entries.async_entries(DOMAIN)),
        permitted=lambda user, product: (
            getattr(user, "is_admin", False) is True
            and product == "RATE"
            and preview_allowed())))
    return True


async def async_setup_entry(hass: HomeAssistant, entry: WeatherRouterConfigEntry) -> bool:
    """Set up WeatherRouter from a Config Entry."""
    from .startup_recovery import utc_now, measure_initial
    from .const import DEV_BUILD_VERSION, DEV_LOADER_REV
    from time import monotonic
    startup = {"version": DEV_BUILD_VERSION, "loader": DEV_LOADER_REV,
               "started_at": utc_now(), "products": {},
               "refresh_started": 0, "refresh_skipped_fresh_cache": 0}
    hass.data.setdefault(DOMAIN, {})["startup_recovery"] = startup
    from .gbif_consent import migrate_legacy_consent
    try:
        options = _options_with_defaults(migrate_legacy_consent(dict(entry.options)))
    except (KeyError, TypeError, ValueError) as err:
        raise ConfigEntryError(f"Invalid WeatherRouter options: {err}") from err

    if options != entry.options:
        hass.config_entries.async_update_entry(entry, options=options)

    from .diagnostic_center import record as d2_record
    d2_record(hass, category="runtime", outcome="started", details={"ready": False})
    entry.runtime_data = WeatherRouterRuntimeData(hass=hass, entry=entry)
    # Restore the administrator's experimental preview choice after a full
    # HA restart and after a Config Entry reload. Scientific gates remain closed.
    preview = hass.data.setdefault(DOMAIN, {}).setdefault(
        "opera_preview", {"enabled": False, "http_route_active": True})

    await async_setup_extensions(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Restore administrator-selected recording on the server, independent of a UI.
    # Home Assistant Store uses atomic writes in persistent .storage.
    from homeassistant.helpers.storage import Store
    from .consumer_api_monitor import get_monitor
    api_monitor_store = Store(hass, 1, "weather_router_api_monitor")
    api_monitor = get_monitor(hass)
    try:
        saved_api = await api_monitor_store.async_load()
        api_monitor.restore(saved_api)
    except (OSError, ValueError, TypeError):
        api_monitor.restore(None)
    api_monitor._changed = lambda: api_monitor_store.async_delay_save(
        api_monitor.persistable, 2.0)
    hass.data.setdefault(DOMAIN, {})["api_monitor_persistent_store"] = api_monitor_store
    if options[CONF_SHOW_SIDEBAR_PANEL]:
        await _async_register_lab_panel(hass)
    else:
        frontend.async_remove_panel(hass, LAB_URL_PATH, warn_if_unknown=False)
    # Opt-in store foundation: executor-only filesystem initialization, no S3 polling.
    from .storage_runtime import setup_storage
    try:
        storage_started = monotonic()
        ring, recovery = await setup_storage(hass, entry)
        pool = hass.data[DOMAIN].get("storage_pool")
        if pool is not None:
            startup["storage_ready_at"] = utc_now()
            startup["storage_init_ms"] = round((monotonic()-storage_started)*1000, 1)
            products = ("official_warnings", "road_weather_forecast", "station_observations",
                        "point_forecast", "road_surface_observation", "station_catalogues")
            restored = {}
            for product in products:
                rows = pool.generations("dwd/"+product)
                if rows:
                    restored[product] = len({row["metadata"].get("record_key", product) for row in rows})
            startup["restored_products"] = len(restored)
            startup["restored_groups"] = sum(restored.values())
    except (OSError, ValueError):
        import logging
        logging.getLogger(__name__).exception(
            "WeatherRouter storage pool setup failed; legacy OPERA store remains active")
        # A failed shared store must not disable the previously independent
        # OPERA data path. The old bounded store remains available until repair;
        # it is explicitly outside an unavailable global pool, never hidden usage.
        from .storage_runtime import legacy_opera_fallback
        try:
            ring, recovery = await hass.async_add_executor_job(
                legacy_opera_fallback, hass.config.config_dir,
                hass.data.get(DOMAIN, {}).get('storage_location'))
        except (OSError, ValueError):
            ring = None
            recovery = None
    hass.data.setdefault(DOMAIN, {})["opera_ring_buffer"] = {
        "store": ring, "recovery": recovery, "monitor_enabled": (ring is not None and options.get("opera_ring_monitor_enabled", True) is True),
        "poll_interval_seconds": (options.get("opera_ring_poll_seconds") if type(options.get("opera_ring_poll_seconds")) is int and options.get("opera_ring_poll_seconds") in (15, 20, 30, 60) else 30),
        "historical_http_enabled": False, "scientific_approved": False,
    }
    ring_state = hass.data.get(DOMAIN, {}).get("opera_ring_buffer", {})
    if ring_state.get("store") is not None:
        from .opera_monitor import OperaMonitor
        monitor = OperaMonitor(
            hass, ring_state["store"],
            enabled=ring_state.get("monitor_enabled") is True,
            interval=ring_state.get("poll_interval_seconds", 30))
        ring_state["monitor"] = monitor
        await monitor.start()
    stage = hass.data.get(DOMAIN, {}).get("opera_rate_delivery", {})
    if stage:
        stage["enabled"] = True
        if ring_state.get("store") is not None:
            from .opera_ring_rate_bridge import RingRateBridge
            from .opera_preview_age_policy import preview_continuity_from_entries
            from .opera_rate_scoped_approval import admit_current_rate
            bridge = RingRateBridge(
                ring=ring_state["store"], delivery=stage["delivery"],
                trusted_admission=admit_current_rate,
                age_limit=lambda: preview_continuity_from_entries(
                    hass.config_entries.async_entries(DOMAIN))["delivery_limit_seconds"])
            ring_state["rate_bridge"] = bridge
            from .opera_config import service_allowed
            options = entry.options
            allowed = (options.get(CONF_ROUTER_ENABLED, True) is True
                       and "opera" in options.get(CONF_ENABLED_PROVIDERS, ())
                       and service_allowed(options, "RATE"))
            try:
                ring_state["last_rate_stage"] = await hass.async_add_executor_job(
                    partial(bridge.stage_latest, allowed=allowed))
            except (OSError, ValueError):
                ring_state["last_rate_stage"] = {
                    "status": "rate_stage_failed", "scientific_status": "UNVERIFIED"}

    # Start optional source refresh after HA is running. Local reads do not
    # wait for these tasks or for the first periodic tick.
    from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
    from .dwd_cap_background import async_refresh_cap_snapshot, cap_authorized
    from .storage_swsmos import async_refresh_swsmos, swsmos_authorized

    @callback
    def _dwd_cap_background_tick(now: datetime) -> None:
        if not hass.is_running:
            return
        if cap_authorized(dict(entry.options)):
            hass.async_create_background_task(async_refresh_cap_snapshot(hass, entry), "WeatherRouter CAP refresh")
        if swsmos_authorized(dict(entry.options)):
            hass.async_create_background_task(async_refresh_swsmos(hass, entry), "WeatherRouter SWSMOS refresh")
        source = hass.data.get(DOMAIN, {}).get("dwd_point_sources")
        if source is not None and not source.closed:
            source.spawn(("refresh", "active"), source.refresh_active())

    @callback
    def _dwd_startup_refresh(_event=None) -> None:
        if "initial_refresh_started_at" in startup:
            return
        startup["ha_running_at"] = utc_now()
        startup["initial_refresh_started_at"] = startup["ha_running_at"]
        from .storage_cap_query import cache_evidence
        pool = hass.data[DOMAIN].get("storage_pool")
        for product, allowed, refresh in (
            ("official_warnings", cap_authorized, async_refresh_cap_snapshot),
            ("road_weather_forecast", swsmos_authorized, async_refresh_swsmos),
        ):
            if allowed(dict(entry.options)):
                if pool is not None:
                    freshness = (300, None) if product == "official_warnings" else (3600, 21600)
                    if cache_evidence(pool, "dwd/"+product, max_age=freshness[0], model_age=freshness[1]).get("fresh"):
                        startup["refresh_skipped_fresh_cache"] += 1
                        startup["products"].setdefault(product, {})["initial_refresh_status"] = "cache_hit"
                        continue
                startup["refresh_started"] += 1
                hass.async_create_background_task(measure_initial(startup, product, refresh(hass, entry)),
                                                  "WeatherRouter initial " + product)

    if hass.is_running:
        _dwd_startup_refresh()
    else:
        entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, _dwd_startup_refresh))

    entry.async_on_unload(
        async_track_time_interval(
            hass, _dwd_cap_background_tick, timedelta(minutes=5),
            name="WeatherRouter DWD CAP snapshot",
        )
    )
    d2_record(hass, category="runtime", outcome="success", details={"ready": True})
    return True


async def async_unload_entry(hass: HomeAssistant, entry: WeatherRouterConfigEntry) -> bool:
    """Unload WeatherRouter cleanly, including its development Lab panel."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        import asyncio
        areas = hass.data.get(DOMAIN, {}).pop("dwd_warning_areas", {})
        area_task = areas.get("task")
        if area_task is not None and not area_task.done():
            area_task.cancel()
            await asyncio.gather(area_task, return_exceptions=True)
        location_task = areas.get("location_task")
        if location_task is not None and not location_task.done():
            location_task.cancel()
            await asyncio.gather(location_task, return_exceptions=True)
        runtime = getattr(entry, "runtime_data", None)
        road_task = getattr(runtime, "dwd_swsmos_disk_task", None)
        if road_task is not None and not road_task.done():
            road_task.cancel()
            import asyncio
            await asyncio.gather(road_task, return_exceptions=True)
        cap_task = getattr(runtime, "dwd_cap_disk_task", None)
        if cap_task is not None and not cap_task.done():
            cap_task.cancel()
            import asyncio
            await asyncio.gather(cap_task, return_exceptions=True)
        refresher = getattr(runtime, "dwd_refresher", None)
        if refresher is not None:
            await refresher.stop()
        dwd_buffer = getattr(runtime, "dwd_product_buffer", None)
        if dwd_buffer is not None:
            # Close prevents executor jobs that outlive cancellation from
            # repopulating a buffer belonging to an unloaded Config Entry.
            dwd_buffer.close()
        nasa_job = hass.data.get(DOMAIN, {}).pop("nasa_metadata_preparation", None)
        if nasa_job is not None:
            nasa_job.close()
        ring_state = hass.data.get(DOMAIN, {}).get("opera_ring_buffer", {})
        monitor = ring_state.get("monitor")
        if monitor is not None:
            await monitor.stop()
        stage = hass.data.get(DOMAIN, {}).get("opera_rate_delivery", {})
        if stage:
            stage["enabled"] = False
            await hass.async_add_executor_job(stage["delivery"].reset)
            from .diagnostic_center import record as d2_record
            d2_record(hass, category="raster", outcome="unloaded", details={"frame_count": 0})
        hass.data.get(DOMAIN, {}).pop("opera_ring_buffer", None)
        source = hass.data.get(DOMAIN, {}).pop("dwd_point_sources", None)
        if source is not None:
            await source.close()
        pool = hass.data.get(DOMAIN, {}).pop("storage_pool", None)
        if pool is not None:
            await hass.async_add_executor_job(pool.close)
        await async_unload_extensions(hass, entry)
        async_unload_monitor(hass)
        frontend.async_remove_panel(hass, LAB_URL_PATH, warn_if_unknown=False)
        from .diagnostic_center import record as d2_record
        d2_record(hass, category="runtime", outcome="unloaded", details={"ready": False})
    return unloaded
