"""Additive Consumer V1 command: point precipitation nowcast (WR 1.0.6.2).

`weather_router/consumer/precipitation_nowcast` returns the DWD radar rate series (observed
frame + RADVOR forecast frames, 5 min, up to +120 min) at one point. Uses the same global
enablement as the radar layer (an enabled DWD candidate for `weather.radar.precipitation` or
`weather.precipitation.layer`); no other capability, provider or contract changes.
"""
import voluptuous as vol
from homeassistant.components import websocket_api

PUBLIC = ("weather.radar.precipitation", "weather.precipitation.layer")


@websocket_api.websocket_command({
    vol.Required("type"): "weather_router/consumer/precipitation_nowcast",
    vol.Required("contract_version"): int,
    vol.Required("context"): dict,
    vol.Optional("profile_id"): str,
    vol.Optional("consumer_id"): str,
    vol.Optional("correlation_id"): str,
})
@websocket_api.async_response
async def websocket_precipitation_nowcast(hass, connection, msg):
    from . import consumer_api as api
    from .const import CONSUMER_CONTRACT_VERSION
    from .dwd_radar_nowcast import async_point_nowcast
    try:
        if msg["contract_version"] != CONSUMER_CONTRACT_VERSION:
            raise ValueError("contract_version_unsupported")
        context = api._context(msg)
        if context["type"] != "point":
            raise ValueError("point_context_required")
        profile_id, profile = api._profile_for_request(hass, msg)
        ready, state = api._runtime_state(hass)
        if not ready:
            raise ValueError("temporarily_unavailable")
        mapping = await api._async_mapping(hass)
        providers = await api._async_providers(hass)
        enabled = False
        for public in PUBLIC:
            allowed, _ = api.profile_allows_capability(profile, mapping, public)
            if not allowed:
                continue
            for c in api._candidates(providers, mapping, public):
                if c.provider.id == "dwd" and api._candidate_enabled(state, c.provider, public)[0] and api.profile_allows_provider(profile, "dwd"):
                    enabled = True
        if not enabled:
            raise ValueError("requirements_not_met")
        result = await async_point_nowcast(hass, context["latitude"], context["longitude"])
        connection.send_result(msg["id"], dict(schema="weather_router.consumer.precipitation_nowcast.v1",
            contract_version=CONSUMER_CONTRACT_VERSION, status="available" if result.get("available") else "unavailable",
            reason=result.get("reason"), series=result.get("series", []), step_minutes=result.get("step_minutes", 5), missing_frames=result.get("missing_frames"),
            unit="mm/h", source_kind="observation_and_nowcast",
            provenance=dict(provider_id="dwd", product=result.get("product"), attribution="Deutscher Wetterdienst (DWD)")))
    except Exception as exc:
        safe = str(exc) if isinstance(exc, ValueError) and str(exc).replace("_", "").isalpha() else "temporarily_unavailable"
        if type(exc).__name__ == "CandidateUnavailable" and getattr(exc, "code", None):
            safe = exc.code
        connection.send_error(msg["id"], safe, "Niederschlags-Nowcast nicht verfügbar.")


RING_PUBLIC = ("weather.observation.temperature", "weather.observation.wind_gusts", "weather.observation.precipitation_10min")


@websocket_api.websocket_command({
    vol.Required("type"): "weather_router/consumer/station_ring",
    vol.Required("contract_version"): int,
    vol.Required("context"): dict,
    vol.Optional("radius_km"): vol.All(vol.Coerce(float), vol.Range(min=5, max=100)),
    vol.Optional("max_stations"): vol.All(vol.Coerce(int), vol.Range(min=1, max=8)),
    vol.Optional("profile_id"): str,
    vol.Optional("consumer_id"): str,
    vol.Optional("correlation_id"): str,
})
@websocket_api.async_response
async def websocket_station_ring(hass, connection, msg):
    """WR 1.0.7.1: current DWD 10-min observations of the nearest stations (additive)."""
    from . import consumer_api as api
    from .const import CONSUMER_CONTRACT_VERSION
    from .station_ring import async_station_ring
    try:
        if msg["contract_version"] != CONSUMER_CONTRACT_VERSION:
            raise ValueError("contract_version_unsupported")
        context = api._context(msg)
        if context["type"] != "point":
            raise ValueError("point_context_required")
        profile_id, profile = api._profile_for_request(hass, msg)
        ready, state = api._runtime_state(hass)
        if not ready:
            raise ValueError("temporarily_unavailable")
        mapping = await api._async_mapping(hass)
        providers = await api._async_providers(hass)
        enabled = False
        for public in RING_PUBLIC:
            allowed, _ = api.profile_allows_capability(profile, mapping, public)
            if not allowed:
                continue
            for c in api._candidates(providers, mapping, public):
                if c.provider.id == "dwd" and api._candidate_enabled(state, c.provider, public)[0] and api.profile_allows_provider(profile, "dwd"):
                    enabled = True
        if not enabled:
            raise ValueError("requirements_not_met")
        result = await async_station_ring(hass, context["latitude"], context["longitude"],
                                          radius_km=float(msg.get("radius_km", 30)), max_stations=int(msg.get("max_stations", 6)))
        connection.send_result(msg["id"], dict(schema="weather_router.consumer.station_ring.v1",
            contract_version=CONSUMER_CONTRACT_VERSION, status="available" if result.get("available") else "unavailable",
            reason=result.get("reason"), stations=result.get("stations", []), radius_km=result.get("radius_km"),
            observed_at=result.get("observed_at"), source_kind="observation",
            units=dict(temperature_c="°C", precipitation_10min_mm="mm", wind_gust_kmh="km/h"),
            provenance=dict(provider_id="dwd", product="DWD CDC 10-Minuten-Stationsdaten (zehn_now)", attribution="Deutscher Wetterdienst (DWD)")))
    except Exception as exc:
        safe = str(exc) if isinstance(exc, ValueError) and str(exc).replace("_", "").isalpha() else "temporarily_unavailable"
        if type(exc).__name__ == "CandidateUnavailable" and getattr(exc, "code", None):
            safe = exc.code
        connection.send_error(msg["id"], safe, "Stationsring nicht verfügbar.")


@websocket_api.websocket_command({
    vol.Required("type"): "weather_router/consumer/gauges",
    vol.Required("contract_version"): int,
    vol.Required("context"): dict,
    vol.Required("consent"): bool,
    vol.Optional("radius_km"): vol.All(vol.Coerce(float), vol.Range(min=5, max=50)),
    vol.Optional("max_stations"): vol.All(vol.Coerce(int), vol.Range(min=1, max=6)),
    vol.Optional("profile_id"): str,
    vol.Optional("consumer_id"): str,
    vol.Optional("correlation_id"): str,
})
@websocket_api.async_response
async def websocket_gauges(hass, connection, msg):
    """WR 1.0.7.2: nächste WSV-Pegel (PEGELONLINE), nur mit Einwilligung des Consumers (additive)."""
    from . import consumer_api as api
    from .const import CONSUMER_CONTRACT_VERSION
    from .pegelonline import async_gauges
    try:
        if msg["contract_version"] != CONSUMER_CONTRACT_VERSION:
            raise ValueError("contract_version_unsupported")
        context = api._context(msg)
        if context["type"] != "point":
            raise ValueError("point_context_required")
        api._profile_for_request(hass, msg)
        ready, _state = api._runtime_state(hass)
        if not ready:
            raise ValueError("temporarily_unavailable")
        if msg["consent"] is not True:
            raise ValueError("consent_required")
        result = await async_gauges(hass, context["latitude"], context["longitude"], radius_km=float(msg.get("radius_km", 25)),
                                    max_stations=int(msg.get("max_stations", 6)), consent=True)
        connection.send_result(msg["id"], dict(schema="weather_router.consumer.gauges.v1",
            contract_version=CONSUMER_CONTRACT_VERSION, status="available" if result.get("available") else "unavailable",
            reason=result.get("reason"), stations=result.get("stations", []), radius_km=result.get("radius_km"),
            source_kind="observation", units=dict(water_level_cm="cm über Pegelnullpunkt"),
            provenance=dict(provider_id="wsv", product="WSV PEGELONLINE (REST-API v2)",
                            attribution="Wasserstraßen- und Schifffahrtsverwaltung des Bundes (WSV), Datenlizenz Deutschland – Zero – 2.0")))
    except Exception as exc:
        safe = str(exc) if isinstance(exc, ValueError) and str(exc).replace("_", "").isalpha() else "temporarily_unavailable"
        connection.send_error(msg["id"], safe, "Pegel nicht verfügbar.")


_REFRESHER_KEY = "weather_router_radar_nowcast_refresher"


@websocket_api.websocket_command({
    vol.Required("type"): "weather_router/consumer/precipitation_motion",
    vol.Required("contract_version"): int,
    vol.Required("context"): dict,
    vol.Optional("profile_id"): str,
    vol.Optional("consumer_id"): str,
    vol.Optional("correlation_id"): str,
    vol.Optional("radius_km"): vol.All(vol.Coerce(float), vol.Range(min=20, max=150)),
})
@websocket_api.async_response
async def websocket_precipitation_motion(hass, connection, msg):
    from . import consumer_api as api
    from .const import CONSUMER_CONTRACT_VERSION
    from .dwd_radar_motion import async_point_motion
    try:
        if msg["contract_version"] != CONSUMER_CONTRACT_VERSION:
            raise ValueError("contract_version_unsupported")
        context = api._context(msg)
        if context["type"] != "point":
            raise ValueError("point_context_required")
        profile_id, profile = api._profile_for_request(hass, msg)
        ready, state = api._runtime_state(hass)
        if not ready:
            raise ValueError("temporarily_unavailable")
        mapping = await api._async_mapping(hass)
        providers = await api._async_providers(hass)
        enabled = False
        for public in PUBLIC:
            allowed, _ = api.profile_allows_capability(profile, mapping, public)
            if not allowed:
                continue
            for c in api._candidates(providers, mapping, public):
                if c.provider.id == "dwd" and api._candidate_enabled(state, c.provider, public)[0] and api.profile_allows_provider(profile, "dwd"):
                    enabled = True
        if not enabled:
            raise ValueError("requirements_not_met")
        result = await async_point_motion(hass, context["latitude"], context["longitude"], radius_km=float(msg.get("radius_km", 150)))
        connection.send_result(msg["id"], dict(schema="weather_router.consumer.precipitation_motion.v1",
            contract_version=CONSUMER_CONTRACT_VERSION, status="available" if result.get("available") else "unavailable",
            reason=result.get("reason"), detail=result.get("detail"), observed_at=result.get("observed_at"), motion=result.get("motion"), track=result.get("track"),
            radius_km=result.get("radius_km"), cell_km=result.get("cell_km"), method=result.get("method"), source_kind="observation_extrapolation",
            provenance=dict(provider_id="dwd", product="DWD Niederschlagsradar (RV) via WMS GetMap", attribution="Deutscher Wetterdienst (DWD)")))
    except Exception as exc:
        safe = str(exc) if isinstance(exc, ValueError) and str(exc).replace("_", "").isalpha() else "temporarily_unavailable"
        if type(exc).__name__ == "CandidateUnavailable" and getattr(exc, "code", None):
            safe = exc.code
        connection.send_error(msg["id"], safe, "Zugrichtung nicht verfügbar.")


_REFRESHER_KEY = "weather_router_radar_nowcast_refresher"



def async_register(hass):
    websocket_api.async_register_command(hass, websocket_precipitation_nowcast)
    websocket_api.async_register_command(hass, websocket_precipitation_motion)
    websocket_api.async_register_command(hass, websocket_station_ring)
    websocket_api.async_register_command(hass, websocket_gauges)
    # WR 1.0.6.3: background buffer for points that consumers actually ask for (idle otherwise).
    if not hass.data.get(_REFRESHER_KEY):
        from homeassistant.const import EVENT_HOMEASSISTANT_STOP
        from .dwd_radar_nowcast import async_setup_refresher
        unsub = async_setup_refresher(hass)
        hass.data[_REFRESHER_KEY] = unsub

        def _stop(_event) -> None:
            cancel = hass.data.pop(_REFRESHER_KEY, None)
            if cancel:
                cancel()

        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _stop)
