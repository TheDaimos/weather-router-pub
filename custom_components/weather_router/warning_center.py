"""Read-only bounded DWD catalogue/history from the shared original pool.

No provider request, timer, private location persistence or second alert archive.
"""
from datetime import datetime, timezone
from functools import partial
import json
import math
from time import monotonic

from .storage_cap import CAP
from .storage_cap_query import _select, _checked_at, _roots, NS
from .storage_pool import StorageError


def distance_km(geometry, latitude, longitude):
    """Minimum spherical point/short great-circle-edge distance (not centroid)."""
    from .providers.hazard_common import point_in_geometry, _geometry_rings
    if point_in_geometry(geometry, longitude, latitude):
        return 0.0
    rad = math.radians
    def angular(a, b):
        p, q = rad(a[1]), rad(b[1])
        return 2*math.asin(min(1, math.sqrt(math.sin((q-p)/2)**2+math.cos(p)*math.cos(q)*math.sin(rad(b[0]-a[0])/2)**2)))
    def bearing(a, b):
        p, q, d = rad(a[1]), rad(b[1]), rad(b[0]-a[0])
        return math.atan2(math.sin(d)*math.cos(q), math.cos(p)*math.sin(q)-math.sin(p)*math.cos(q)*math.cos(d))
    point = (longitude, latitude)
    best = math.pi
    for ring in _geometry_rings(geometry):
        for a, b in zip(ring, ring[1:]):
            d, edge = angular(a, point), angular(a, b)
            delta = bearing(a, point)-bearing(a, b)
            along = math.atan2(math.sin(d)*math.cos(delta), math.cos(d))
            cross = abs(math.asin(max(-1,min(1,math.sin(d)*math.sin(delta)))))
            best = min(best, cross if 0 <= along <= edge else min(d,angular(b,point)))
    return round(best*6371.0088, 2) if best < math.pi else None


def catalogue(pool, state, latitude, longitude, radius, include_history=True):
    from .dwd_warning_areas import location_coverage
    rows = pool.generations(CAP)
    if not rows:
        raise StorageError('cap_snapshot_missing')
    now = datetime.now(timezone.utc)
    tick = monotonic()
    areas = {key: geometry for key,(at,geometry) in state.get('areas',{}).items() if tick-at < 86400}
    located = location_coverage(state,latitude,longitude,tick)
    proof = {'warncell_id':located[0], 'checked_at':datetime.fromtimestamp(now.timestamp()-(tick-located[1]),timezone.utc).isoformat()} if located else None
    row = rows[-1]
    selection = _select(pool,row,[('local',latitude,longitude,None),('map',None,None,None)],
        limit=250,now=now,historical=False,warning_areas=areas,location_coverage=proof)
    local = {ev['id'] for ev in selection['local']['events']}
    events = []
    for ev in selection['map']['events']:
        geom = ev.get('geometry')
        distance = distance_km(geom,latitude,longitude) if geom else None
        relevance = 'local' if ev['id'] in local else 'regional' if distance is not None and distance <= radius else 'outside' if distance is not None else 'unresolved'
        onset = ev.get('onset') or ev.get('effective') or ev.get('sent')
        period = 'upcoming' if onset and datetime.fromisoformat(onset.replace('Z','+00:00')) > now else 'active'
        events.append({**ev,'source_semantics':'warning_authority','relevance':relevance,
                       'period':period,'distance_km':distance})
    # Original snapshots are already retained by the pool. Return only bounded
    # versions absent from the current status set; never infer cancellation from
    # disappearance. Keep an explicit reference-based cancellation marker.
    current = {ev['id'] for ev in events}
    history = {}
    cancellations = {}
    for previous in (rows[-12:] if include_history else []):
        with pool.read(previous['generation']) as path:
            for root in _roots(path):
                if root.findtext(NS+'status') == 'Actual' and root.findtext(NS+'msgType') == 'Cancel':
                    for reference in (root.findtext(NS+'references') or '').split():
                        parts = reference.split(',')
                        if len(parts) == 3:
                            cancellations['dwd:'+parts[1]] = root.findtext(NS+'sent')
                            if len(cancellations)>20000:
                                raise StorageError('cap_reference_limit')
        old = _select(pool,previous,[('q',None,None,None)],limit=250,now=now,historical=True,warning_areas=areas)['q']
        for ev in old['events']:
            if ev['id'] in current:
                continue
            geometry = ev.get('geometry')
            distance = distance_km(geometry,latitude,longitude) if geometry else None
            if distance is None or distance > radius:
                continue
            end = ev.get('expires')
            period = 'expired' if end and datetime.fromisoformat(end.replace('Z','+00:00')) <= now else 'historical'
            history[(ev['id'],ev.get('sent'))] = {**ev,'source_semantics':'warning_authority',
                'relevance':'local' if distance == 0 else 'regional','distance_km':distance,'period':period}
            while len(history)>100:
                del history[next(iter(history))]
    historical = list(history.values())[-100:]
    for ev in historical:
        if ev['id'] in cancellations:
            ev.update(period='cancelled',cancelled_at=cancellations[ev['id']])
    checked = _checked_at(pool,CAP,row)
    spatial = selection['local']['spatial_filter']
    source_status = pool.source_health.get(CAP,{}).get('status','not_checked')
    fresh = 0 <= now.timestamp()-checked <= 300
    spatial.update(source_status=source_status,source_fresh=fresh,
        local_evaluation_complete=spatial['evaluation_complete'] and fresh and source_status in ('ready','unchanged','cache_hit')
        and spatial['authority_coverage_status'] in ('event_match_proven','municipality_coverage_proven'))
    spatial['official_warning_status'] = ('active_warnings' if local else 'partial_geography'
        if spatial['unresolved_potentially_relevant_count'] else 'no_active_warnings'
        if spatial['local_evaluation_complete'] else 'coverage_unconfirmed')
    result = dict(schema='weather_router.consumer.warning_center.v1',contract_version=1,status='available',
        provider_id='dwd',source_kind='official_warning',events=events,history=historical,
        history_complete=False,history_reason='bounded_retained_snapshots',
        history_from=datetime.fromtimestamp(rows[max(0,len(rows)-12)]['captured_at'],timezone.utc).isoformat(),
        spatial_filter=spatial,source_status=source_status,
        source_stale=not 0 <= now.timestamp()-checked <= 300,
        last_success_at=datetime.fromtimestamp(checked,timezone.utc).isoformat(),
        attribution='Quelle: Deutscher Wetterdienst',radius_km=radius,
        map_complete=not selection['map']['spatial_filter']['output_truncated'])
    if len(json.dumps(result,ensure_ascii=True).encode('ascii')) > 4*1024*1024:
        raise StorageError('cap_query_budget_exhausted')
    return result


async def async_catalogue(hass,msg):
    from . import consumer_api as api
    from .dwd_cap_background import cap_authorized
    from . import dwd_warning_areas
    if msg.get('contract_version') != 1:
        raise ValueError('contract_version_unsupported')
    context = api._context(msg)
    if context['type'] != 'point':
        raise ValueError('point_context_required')
    _, profile = api._profile_for_request(hass,msg)
    ready, runtime = api._runtime_state(hass)
    mapping = await api._async_mapping(hass)
    allowed,_ = api.profile_allows_capability(profile,mapping,'weather.warning.official')
    entries = hass.config_entries.async_entries('weather_router')
    if not ready or not allowed or not api.profile_allows_provider(profile,'dwd') or not entries or not cap_authorized(dict(entries[0].options)):
        raise ValueError('requirements_not_met')
    pool = hass.data['weather_router'].get('storage_pool')
    if pool is None:
        raise ValueError('temporarily_unavailable')
    state = hass.data['weather_router'].setdefault('dwd_warning_areas',{'areas':{},'attempt':-60.0})
    if not state.get('recovered'):
        await hass.async_add_executor_job(dwd_warning_areas.recover,pool,state)
    radius = msg.get('radius_km',30)
    if type(radius) not in (int,float) or not math.isfinite(radius) or not 10 <= radius <= 150:
        raise ValueError('invalid_radius')
    if type(msg.get('include_history',True)) is not bool:
        raise ValueError('invalid_history_option')
    import asyncio
    semaphore=hass.data['weather_router'].setdefault('cap_query_semaphore',asyncio.Semaphore(2))
    async with semaphore:
        result = await hass.async_add_executor_job(partial(catalogue,pool,state,context['latitude'],context['longitude'],radius,msg.get('include_history',True)))
    if not cap_authorized(dict(entries[0].options)):
        raise ValueError('requirements_not_met')
    return result


def async_register(hass):
    import voluptuous as vol
    from homeassistant.components import websocket_api

    @websocket_api.websocket_command({vol.Required('type'):'weather_router/consumer/warning_center',
        vol.Required('contract_version'):int,vol.Required('context'):dict,
        vol.Optional('radius_km'):vol.All(vol.Coerce(float),vol.Range(min=10,max=150)),
        vol.Optional('include_history',default=True):bool,
        vol.Optional('consumer_id'):str,vol.Optional('profile_id'):str,vol.Optional('correlation_id'):str})
    @websocket_api.async_response
    async def command(hass,connection,msg):
        try:
            connection.send_result(msg['id'],await async_catalogue(hass,msg))
        except Exception:
            connection.send_error(msg['id'],'warning_center_unavailable','Warnbestand nicht verfügbar.')
    websocket_api.async_register_command(hass,command)
