"""Additive station-series V1 command; existing Consumer V1/V2 stay unchanged.

Uses the same candidate catalogue and restrictive Consumer profiles as latest
resolution. Original-file paths, private query coordinates and raw traces are
never included in the persisted monitor/Export2Git payload.
"""
import asyncio
from datetime import datetime, timedelta, timezone
import voluptuous as vol
from homeassistant.components import websocket_api

from .dwd_core.station_data import instant


@websocket_api.websocket_command({
    vol.Required("type"): "weather_router/consumer/station_series",
    vol.Required("contract_version"): int,
    vol.Required("capability"): str,
    vol.Required("context"): dict,
    vol.Required("start"): str,
    vol.Required("end"): str,
    vol.Optional("limit",default=500): vol.All(int,vol.Range(min=1,max=1000)),
    vol.Optional("profile_id"): str,
    vol.Optional("consumer_id"): str,
    vol.Optional("correlation_id"): str,
})
@websocket_api.async_response
async def websocket_station_series(hass, connection, msg):
    from . import consumer_api as api
    from .const import DOMAIN, CONSUMER_CONTRACT_VERSION
    from .consumer_api_monitor import monitored_connection
    from .dwd_point_catalog import SPECS, source_product
    from .routing_diagnostics import begin_routing_trace
    connection = monitored_connection(hass,connection,msg,"V1")
    trace = begin_routing_trace(hass,capability=msg["capability"],contract_version=msg["contract_version"])
    connection._monitor_trace = trace
    try:
        if msg["contract_version"] != CONSUMER_CONTRACT_VERSION:
            raise ValueError("contract_version_unsupported")
        context = api._context(msg)
        if context["type"] != "point":
            raise ValueError("point_context_required")
        start, end = instant(msg["start"]), instant(msg["end"])
        a = datetime.fromisoformat(start.replace("Z","+00:00"))
        b = datetime.fromisoformat(end.replace("Z","+00:00"))
        now = datetime.now(timezone.utc)
        if a > b or a < now-timedelta(hours=72) or b > now+timedelta(days=11):
            raise ValueError("unsupported_time_window")
        profile_id, profile = api._profile_for_request(hass,msg)
        ready, state = api._runtime_state(hass)
        if not ready:
            raise ValueError("temporarily_unavailable")
        mapping = await api._async_mapping(hass)
        providers = await api._async_providers(hass)
        api._validate_mapping_against_providers(providers,mapping)
        public = msg["capability"]
        allowed, reason = api.profile_allows_capability(profile,mapping,public)
        if not allowed:
            raise ValueError(reason)
        eligible = [c for c in api._candidates(providers,mapping,public)
            if c.provider.id == "dwd" and c.capability.id in SPECS
            and api._candidate_enabled(state,c.provider,public)[0]
            and api.profile_allows_provider(profile,c.provider.id)
            and api.profile_allows_candidate(profile,c.semantics)[0]]
        if not eligible:
            raise ValueError("requirements_not_met")
        candidate = sorted(eligible,key=lambda c:c.capability.id)[0]
        source,parameter,unit,quantity = SPECS[candidate.capability.id]
        service = hass.data.get(DOMAIN,{}).get("dwd_point_sources")
        if service is None:
            raise ValueError("storage_unavailable")
        trace.set_request(context_type="point",time_mode="station_series",profile_id=profile_id)
        trace_key = "dwd/"+candidate.capability.id
        trace.add_candidate(key=trace_key,provider_id="dwd",provider_name="Deutscher Wetterdienst (DWD)",
            capability_id=candidate.capability.id,resource_type="value",
            source_class="model" if source in ("mosmix","swsmos") else "station",order=0,
            data_origin=candidate.semantics.get("data_origin"),
            observation_kind=candidate.semantics.get("observation_kind"))
        trace.candidate_attempt(trace_key)
        trace.candidate_provider_contact(trace_key)
        result = await service.query(source_product(source,parameter),parameter,context["latitude"],context["longitude"],
            start=start,end=end,limit=msg.get("limit",500))
        records = result.get("series",[])
        status = "available" if any(r.get("value") is not None for r in records) else "unavailable"
        trace.candidate_result(trace_key,result=status)
        trace.set_decision(status=status,selected_provider="dwd",selected_capability=candidate.capability.id,
                           code=None if status == "available" else "temporarily_unavailable")
        trace.finish(status=status)
        connection.send_result(msg["id"],dict(schema="weather_router.consumer.station_series.v1",
            contract_version=CONSUMER_CONTRACT_VERSION,status=status,capability=public,
            source_kind="forecast" if source in ("mosmix","swsmos") else "observation",records=records,
            station=result.get("station"),distance_km=result.get("distance_km"),
            history_complete=False,reason=result.get("reason"),
            provenance=dict(provider_id="dwd",capability_id=candidate.capability.id,
                            attribution="Deutscher Wetterdienst (DWD)")))
    except asyncio.CancelledError:
        trace.finish(status="unavailable",code="request_cancelled")
        raise
    except Exception as exc:
        safe = str(exc) if isinstance(exc,ValueError) and str(exc).replace("_","").isalpha() else "temporarily_unavailable"
        if isinstance(exc,api.CandidateUnavailable):
            safe = exc.code
        trace.set_decision(status="unavailable",code=safe)
        trace.finish(status="unavailable",code=safe)
        connection.send_error(msg["id"],safe,"Stationsreihe nicht verfügbar; globale Freigaben und Profil prüfen.")


def async_register(hass):
    websocket_api.async_register_command(hass,websocket_station_series)
