"""Stationsring (WR 1.0.7.1) · WeatherRouter by Christian Köhler.

Current 10-minute observations of the nearest DWD stations (CDC "zehn_now") around a point:
air temperature, precipitation (10 min) and wind gusts. Uses the existing DWD point storage
(same downloads, cache and product switches as `station_series`); no new provider, no new
persistent cache. Station coordinates are public DWD catalogue data; the requested point is
never returned.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from math import atan2, cos, degrees, radians, sin
from time import monotonic
from typing import Any

PARAMS = ("temperature", "precipitation_10min", "wind_gusts")
MAX_STATIONS = 8
MAX_RADIUS_KM = 100
CACHE_SECONDS = 600
CONCURRENCY = 2
_cache: dict[tuple, tuple[float, dict]] = {}
_inflight: dict[tuple, asyncio.Future] = {}


def bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Initial bearing from point 1 to point 2 in degrees (0 = north)."""
    p1, p2, dl = radians(lat1), radians(lat2), radians(lon2 - lon1)
    x = sin(dl) * cos(p2)
    y = cos(p1) * sin(p2) - sin(p1) * cos(p2) * cos(dl)
    return (degrees(atan2(x, y)) + 360) % 360


def select_stations(catalogue: list[dict], latitude: float, longitude: float, radius_km: float,
                    max_stations: int = MAX_STATIONS, *, today: datetime | None = None) -> list[dict]:
    """Nearest active stations inside the radius (catalogue end not older than 7 days)."""
    from .dwd_core.station_data import distance
    cutoff = ((today or datetime.now(timezone.utc)) - timedelta(days=7)).strftime("%Y%m%d")
    out = []
    for s in catalogue or []:
        try:
            km = distance(latitude, longitude, s)
        except (KeyError, TypeError, ValueError):
            continue
        end = str(s.get("catalogue_end") or "99999999")
        if km <= radius_km and end >= cutoff:
            out.append((km, s))
    out.sort(key=lambda x: x[0])
    return [dict(station_id=s["station_id"], name=s.get("name"), latitude=s["latitude"], longitude=s["longitude"],
                 elevation_m=s.get("elevation_m"), distance_km=round(km, 1),
                 bearing_deg=round(bearing(latitude, longitude, s["latitude"], s["longitude"])))
            for km, s in out[:max_stations]]


def _value(result: dict | None, station_id: str) -> dict | None:
    """Accept only the requested station's own latest value (never a neighbour substitute)."""
    if not isinstance(result, dict) or not result.get("available"):
        return None
    st = result.get("station") or {}
    if str(st.get("station_id")) != str(station_id):
        return None
    v = result.get("value")
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return None
    return {"value": float(v), "valid_at": result.get("data_time") or result.get("valid_at")}


async def async_station_ring(hass: Any, latitude: float, longitude: float, *, radius_km: float = 30,
                             max_stations: int = MAX_STATIONS, service=None) -> dict:
    radius_km = max(5.0, min(float(radius_km), MAX_RADIUS_KM))
    key = (round(latitude, 2), round(longitude, 2), int(radius_km), int(max_stations))
    hit = _cache.get(key)
    if hit and monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    fut = _inflight.get(key)
    if fut is None or fut.done():
        fut = asyncio.ensure_future(_collect(hass, latitude, longitude, radius_km, max_stations, service))
        _inflight[key] = fut
    result = await asyncio.shield(fut)
    if result.get("available") is not None:
        _cache[key] = (monotonic(), result)
        while len(_cache) > 8:
            _cache.pop(next(iter(_cache)))
    return result


async def _collect(hass, latitude, longitude, radius_km, max_stations, service) -> dict:
    from .storage_dwd_points import CDC
    if service is None:
        from .const import DOMAIN
        service = hass.data.get(DOMAIN, {}).get("dwd_point_sources")
    if service is None:
        return dict(available=False, reason="storage_unavailable", stations=[])
    try:
        catalogue = await service.catalogue(CDC, "air_temperature")
    except Exception:
        return dict(available=False, reason="catalogue_unavailable", stations=[])
    stations = select_stations(catalogue, latitude, longitude, radius_km, max_stations)
    if not stations:
        return dict(available=False, reason="no_station_in_radius", stations=[], radius_km=radius_km)
    sem = asyncio.Semaphore(CONCURRENCY)

    async def one(st: dict, param: str):
        async with sem:
            try:
                return await service.query(CDC, param, st["latitude"], st["longitude"])
            except Exception:
                return None

    for st in stations:
        results = await asyncio.gather(*(one(st, p) for p in PARAMS))
        values = {p: _value(r, st["station_id"]) for p, r in zip(PARAMS, results)}
        st["temperature_c"] = values["temperature"]["value"] if values["temperature"] else None
        st["precipitation_10min_mm"] = values["precipitation_10min"]["value"] if values["precipitation_10min"] else None
        gust = values["wind_gusts"]["value"] if values["wind_gusts"] else None
        st["wind_gust_kmh"] = round(gust * 3.6, 1) if gust is not None else None
        times = [v["valid_at"] for v in values.values() if v and v.get("valid_at")]
        st["observed_at"] = max(times) if times else None
    usable = [s for s in stations if any(s[k] is not None for k in ("temperature_c", "precipitation_10min_mm", "wind_gust_kmh"))]
    return dict(available=bool(usable), reason=None if usable else "no_current_values", stations=stations,
                radius_km=radius_km, observed_at=max((s["observed_at"] for s in stations if s["observed_at"]), default=None))
