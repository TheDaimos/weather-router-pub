"""Official DWD boundaries, resolved by identities, never by place-name guesses."""
import json
import re
from time import monotonic

AREA_PRODUCT = "dwd/warning_areas"


def validate_original(path):
    data = json.loads(path.read_bytes())
    return (data.get('type') == 'FeatureCollection'
            and data.get('crs', {}).get('properties', {}).get('name') == 'urn:ogc:def:crs:EPSG::4326'
            and isinstance(data.get('features'), list) and len(data['features']) <= 64
            and all(isinstance(f.get('properties'), dict) and isinstance(f.get('geometry'), dict)
                    and f['geometry'].get('type') in ('Polygon','MultiPolygon') for f in data['features']))


def register(pool):
    from .storage_pool import ProductPolicy, MIB
    pool.register(ProductPolicy('dwd','warning_areas','Amtliche DWD-Warngebiete',
        validate_original,4*MIB,recommended_min_bytes=8*MIB,retention_hours=24,
        retention_allowed_hours=(6,12,24,48,72),protected_generations=2,
        freshness_seconds=86400,info={'kind':'Amtliche Gebietsgeometrie',
        'meaning':'Unveränderte DWD-WFS-Antworten, Zuordnung nur nach WARNCELLID.',
        'stores':'Begrenzte WFS-Originalpakete ohne genaue Bezugskoordinaten.',
        'why':'Gemeinsame Warngebietsauflösung und Wiederanlauf aus dem Speicherpool.',
        'retention_note':'24 Stunden, Poolbudget und Nutzer-Aufbewahrung gelten.'}))


def persist(pool, raw, *, cell=None, allowed=lambda: True):
    from hashlib import sha256
    metadata = {'location_cell': cell} if cell else {}
    digest = sha256(raw).hexdigest()
    rows = pool.generations(AREA_PRODUCT)
    prior = next((r for r in reversed(rows[-32:]) if r['sha256'] == digest and r['metadata'] == metadata), None)
    if prior and allowed():
        pool.checked(AREA_PRODUCT,prior['generation'])
    else:
        pool.put(AREA_PRODUCT, raw, metadata=metadata, authorized=allowed)
        pool.cleanup()


def recover(pool, state):
    """Rebuild only a bounded index from fresh originals; no separate disk cache."""
    from time import time
    from .storage_pool import StorageError
    state['recovered'] = True
    for row in pool.generations(AREA_PRODUCT)[-32:]:
        from .storage_cap_query import _checked_at
        age = time()-_checked_at(pool,AREA_PRODUCT,row)
        if not 0 <= age < LOCATION_TTL:
            continue
        try:
            with pool.read(row['generation']) as path:
                data = json.loads(path.read_bytes())
            at = monotonic()-age
            cell = row['metadata'].get('location_cell')
            if cell:
                if store_location(state, cell, data):
                    state['locations'][cell]['at'] = at
            else:
                for feature in data['features']:
                    key = str(feature['properties'].get('WARNCELLID',''))
                    if area_layer(key):
                        state['areas'][key] = at, feature['geometry']
                while len(state['areas']) > 128:
                    del state['areas'][next(iter(state['areas']))]
        except (ValueError, KeyError, TypeError, OSError, StorageError):
            continue


def municipality_id(value):
    return isinstance(value, str) and re.fullmatch(r"8[0-9]{8}", value) is not None


# WFS GetCapabilities, checked 2026-12-24. An absent feature never proves outside.
# 9 also contains aggregations: request the exact ID, never derive a state polygon.
AREA_LAYERS = {"1": "Kreise", "2": "Binnenseen", "5": "Kueste",
               "7": "Gemeinden", "8": "Gemeinden", "9": "Bundeslaender"}


def area_layer(value):
    return AREA_LAYERS.get(value[:-8]) if isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{8}", value) else None


def official_geometry(ids, boundaries):
    if not ids or not all(area_layer(key) and key in boundaries for key in ids):
        return None
    polygons = []
    for key in ids:
        geometry = boundaries[key]
        if geometry.get("type") == "Polygon":
            polygons.append(geometry["coordinates"])
        elif geometry.get("type") == "MultiPolygon":
            polygons.extend(geometry["coordinates"])
        else:
            return None
    return {"type": "MultiPolygon", "coordinates": polygons} if polygons else None


def municipality_geometry(ids, boundaries):
    """Resolve a complete set of area identities without guessing missing areas."""
    if not ids or not all(municipality_id(key) and key in boundaries for key in ids):
        return None
    polygons = []
    for key in ids:
        geometry = boundaries[key]
        if geometry["type"] == "Polygon":
            polygons.append(geometry["coordinates"])
        elif geometry["type"] == "MultiPolygon":
            polygons.extend(geometry["coordinates"])
        else:
            return None
    return {"type": "MultiPolygon", "coordinates": polygons} if polygons else None


async def refresh(hass, state, ids, allowed):
    # One existing single-flight job, at most 32 identities and six small requests.
    groups = {}
    for key in ids[:32]:
        if area_layer(key):
            groups.setdefault(area_layer(key), []).append(key)
    for layer, keys in groups.items():
        if not allowed():
            return
        await _refresh_layer(hass, state, keys, layer, allowed)


async def _refresh_layer(hass, state, ids, layer, allowed):
    from aiohttp import ClientError
    from homeassistant.helpers.aiohttp_client import async_get_clientsession
    from .diagnostic_center import observed_clientsession

    params = dict(service="WFS", version="2.0.0", request="GetFeature",
                  typeNames="dwd:Warngebiete_"+layer, outputFormat="application/json",
                  srsName="EPSG:4326",
                  count=len(ids), CQL_FILTER="WARNCELLID IN ("+",".join(ids)+")")
    try:
        session = observed_clientsession(hass, "dwd", async_get_clientsession(hass))
        async with session.get("https://maps.dwd.de/geoserver/dwd/ows", params=params,
                               timeout=8, allow_redirects=False) as response:
            response.raise_for_status()
            if response.status != 200:
                return
            raw = bytearray()
            async for chunk in response.content.iter_chunked(32768):
                raw.extend(chunk)
                if len(raw) > 1024*1024:
                    return
        data = await hass.async_add_executor_job(json.loads, raw)
        if not allowed() or data.get("crs", {}).get("properties", {}).get("name") != "urn:ogc:def:crs:EPSG::4326":
            return
        areas = state["areas"]
        for feature in data.get("features", [])[:len(ids)]:
            key = str(feature["properties"]["WARNCELLID"])
            geometry = feature["geometry"]
            if key in ids and geometry["type"] in ("Polygon", "MultiPolygon"):
                areas[key] = monotonic(), geometry
        while len(areas) > 128:
            del areas[next(iter(areas))]
        pool = hass.data.get('weather_router', {}).get('storage_pool')
        if pool is not None:
            from functools import partial
            await hass.async_add_executor_job(partial(persist, pool, bytes(raw), allowed=allowed))
    except (ClientError, TimeoutError, ValueError, TypeError, KeyError, AttributeError):
        return


# WR-DWD-005: location coverage independent of active warnings.
# Only a coarse grid cell (0.1°) is sent to DWD, never the exact location. All
# municipality polygons intersecting that cell are loaded once and kept in memory;
# the exact point is tested locally. A truncated answer or any error proves nothing.
LOCATION_STEP = 0.1
LOCATION_MAX_FEATURES = 64
LOCATION_TTL = 86400
LOCATION_CELLS = 8


def location_cell(latitude, longitude, step=LOCATION_STEP):
    """Grid-aligned cell key and WFS bbox (lon/lat, EPSG:4326) containing the point."""
    from math import floor
    lat0 = floor(round(latitude/step, 9))*step
    lon0 = floor(round(longitude/step, 9))*step
    key = f"{lat0:.1f}:{lon0:.1f}"
    return key, (round(lon0, 6), round(lat0, 6), round(lon0+step, 6), round(lat0+step, 6))


def location_coverage(state, latitude, longitude, now):
    """Return (warncell_id, checked_monotonic) when a fresh official municipality polygon contains the point."""
    from .providers.hazard_common import point_in_geometry
    if latitude is None or longitude is None:
        return None
    entry = state.get("locations", {}).get(location_cell(latitude, longitude)[0])
    if not entry or now >= entry["at"]+LOCATION_TTL or not entry.get("areas"):
        return None
    for key, geometry in entry["areas"].items():
        if point_in_geometry(geometry, longitude, latitude):
            return key, entry["at"]
    return None


def location_due(state, latitude, longitude, now):
    if latitude is None or longitude is None:
        return False
    entry = state.get("locations", {}).get(location_cell(latitude, longitude)[0])
    return entry is None or now >= entry["at"]+LOCATION_TTL


async def refresh_location(hass, state, latitude, longitude, allowed):
    """Load the municipality polygons intersecting the coarse cell; bounded and fail-closed."""
    from aiohttp import ClientError
    from homeassistant.helpers.aiohttp_client import async_get_clientsession
    from .diagnostic_center import observed_clientsession

    key, bbox = location_cell(latitude, longitude)
    params = dict(service="WFS", version="2.0.0", request="GetFeature",
                  typeNames="dwd:Warngebiete_Gemeinden", outputFormat="application/json", srsName="EPSG:4326",
                  count=LOCATION_MAX_FEATURES, bbox=",".join(f"{v:.6f}" for v in bbox)+",EPSG:4326")
    try:
        session = observed_clientsession(hass, "dwd", async_get_clientsession(hass))
        async with session.get("https://maps.dwd.de/geoserver/dwd/ows", params=params,
                               timeout=10, allow_redirects=False) as response:
            response.raise_for_status()
            if response.status != 200:
                return
            raw = bytearray()
            async for chunk in response.content.iter_chunked(32768):
                raw.extend(chunk)
                if len(raw) > 4*1024*1024:
                    return
        data = await hass.async_add_executor_job(json.loads, raw)
        if store_location(state, key, data, allowed):
            pool = hass.data.get('weather_router', {}).get('storage_pool')
            if pool is not None:
                from functools import partial
                await hass.async_add_executor_job(partial(persist, pool, bytes(raw), cell=key, allowed=allowed))
    except (ClientError, TimeoutError, ValueError, TypeError, KeyError, AttributeError):
        return


def store_location(state, key, data, allowed=lambda: True):
    """Validate a WFS answer and keep it; anything incomplete is discarded."""
    if not allowed() or data.get("crs", {}).get("properties", {}).get("name") != "urn:ogc:def:crs:EPSG::4326":
        return False
    features = data.get("features", [])
    if not isinstance(features, list) or len(features) >= LOCATION_MAX_FEATURES:
        return False  # possibly truncated: no coverage proof
    areas = {}
    for feature in features:
        cell = str(feature["properties"]["WARNCELLID"])
        geometry = feature["geometry"]
        if (municipality_id(cell) or cell.startswith('7') and area_layer(cell)) and geometry and geometry.get("type") in ("Polygon", "MultiPolygon"):
            areas[cell] = geometry
    locations = state.setdefault("locations", {})
    locations.pop(key, None)
    locations[key] = {"at": monotonic(), "areas": areas, "feature_count": len(features)}
    while len(locations) > LOCATION_CELLS:
        del locations[next(iter(locations))]
    return True
