"""DWD radar nowcast at a point (WR 1.0.6.2) · Christian Köhler · WeatherRouter.

Reads the official DWD WMS layer "Niederschlagsradar" (German RV product, 1 km, 5-minute
time axis incl. RADVOR forecast frames) at one location with WMS GetFeatureInfo, from the last
observed frame up to +120 min. Returns the raw rate series (mm/h) with observation/forecast
marking. No interpolation, no own advection, no persistent cache (memory only).
WR 1.0.6.3: buffered. Points asked for in the last hour are refreshed in the background every
5 minutes; answers come from memory (fresh up to 5 min, served up to 30 min while a refresh runs).
Consumers (e.g. Weather Station Premium) derive begin/duration/intensity themselves.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from time import monotonic
from typing import Any
from urllib.parse import urlencode

LAYER = "Niederschlagsradar"
HORIZON = timedelta(minutes=120)
MAX_FRAMES = 30
CACHE_SECONDS = 300
STALE_SECONDS = 1800
WATCH_SECONDS = 3600
REFRESH_INTERVAL = timedelta(minutes=5)
CONCURRENCY = 5
_cache: dict[tuple, tuple[float, dict]] = {}
_watch: dict[tuple, tuple[float, float, float]] = {}
_inflight: dict[tuple, asyncio.Future] = {}


def feature_info_url(base: str, latitude: float, longitude: float, when: datetime) -> str:
    """GetFeatureInfo for one pixel around the point (EPSG:4326, WMS 1.1.1)."""
    d = 0.005
    params = [("service", "WMS"), ("version", "1.1.1"), ("request", "GetFeatureInfo"),
              ("layers", LAYER), ("query_layers", LAYER), ("styles", ""), ("srs", "EPSG:4326"),
              ("bbox", f"{longitude-d:.5f},{latitude-d:.5f},{longitude+d:.5f},{latitude+d:.5f}"),
              ("width", "3"), ("height", "3"), ("x", "1"), ("y", "1"),
              ("info_format", "application/json"), ("feature_count", "1"),
              ("time", when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"))]
    return f"{base}?{urlencode(params, safe=':,')}"


RV_FIELD = "RV_ANALYSIS"
RV_TO_MM_H = 12.0  # DWD RV = Niederschlagshöhe je 5 min (mm) -> mm/h


def parse_feature_value(payload: Any) -> float | None:
    """DWD GetFeatureInfo (verified 2026-12-19): properties.RV_ANALYSIS = mm per 5 min -> mm/h.

    Empty collection = no value (outside coverage / no data) -> None, never "dry" (WR 1.0.7.0).
    Negative/no-data -> None. Unknown layout -> None (never guess).
    """
    feats = payload.get("features") if isinstance(payload, dict) else None
    if not isinstance(feats, list):
        return None
    if not feats:
        return None
    props = feats[0].get("properties") if isinstance(feats[0], dict) else None
    if not isinstance(props, dict):
        return None
    value = props.get(RV_FIELD)
    if value is None:
        value = next((v for k, v in props.items() if isinstance(k, str) and k.upper().startswith("RV")), None)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    v = float(value)
    if v != v or v in (float("inf"), float("-inf")) or v < 0 or v > 50:
        return None
    return round(v * RV_TO_MM_H, 3)


def select_times(times: list[datetime], now: datetime) -> list[datetime]:
    past = [t for t in times if t <= now]
    start = past[-1] if past else None
    chosen = [t for t in times if (start is None or t >= start) and t <= now + HORIZON]
    return chosen[:MAX_FRAMES]


def _key(latitude: float, longitude: float) -> tuple:
    return (round(latitude, 3), round(longitude, 3))


async def async_point_nowcast(hass: Any, latitude: float, longitude: float, *, fetch_json=None, capabilities=None) -> dict:
    """Return {available, series:[{valid_at, rate_mm_h, kind}], ...} for one point (buffered)."""
    key = _key(latitude, longitude)
    now_m = monotonic()
    _watch[key] = (latitude, longitude, now_m)
    while len(_watch) > 16:
        _watch.pop(next(iter(_watch)))
    hit = _cache.get(key)
    if hit and now_m - hit[0] < CACHE_SECONDS:
        return {**hit[1], "buffer_age_s": round(now_m - hit[0])}
    if hit and now_m - hit[0] < STALE_SECONDS:
        _start_refresh(hass, key, latitude, longitude, fetch_json, capabilities)
        return {**hit[1], "buffer_age_s": round(now_m - hit[0]), "refreshing": True}
    return await _start_refresh(hass, key, latitude, longitude, fetch_json, capabilities)


def _start_refresh(hass, key, latitude, longitude, fetch_json, capabilities) -> asyncio.Future:
    """One fetch per point at a time; concurrent callers share it."""
    fut = _inflight.get(key)
    if fut is None or fut.done():
        fut = asyncio.ensure_future(_fetch(hass, latitude, longitude, fetch_json=fetch_json, capabilities=capabilities))
        _inflight[key] = fut
        fut.add_done_callback(lambda f, k=key: (_inflight.pop(k, None) if _inflight.get(k) is f else None, f.cancelled() or f.exception()))
    return asyncio.shield(fut)


async def async_refresh_watched(hass: Any, *, fetch_json=None, capabilities=None) -> int:
    """Background tick: refresh every point a consumer asked for within the last hour."""
    now_m = monotonic()
    count = 0
    for key, (lat, lon, asked) in list(_watch.items()):
        if now_m - asked > WATCH_SECONDS:
            _watch.pop(key, None)
            continue
        try:
            await _start_refresh(hass, key, lat, lon, fetch_json, capabilities)
            count += 1
        except Exception:
            pass
    return count


def async_setup_refresher(hass: Any):
    """Start the 5-minute background refresh; returns the unsubscribe callable."""
    from homeassistant.helpers.event import async_track_time_interval

    async def _tick(_now) -> None:
        await async_refresh_watched(hass)

    return async_track_time_interval(hass, _tick, REFRESH_INTERVAL, name="weather_router_radar_nowcast")


async def _fetch(hass: Any, latitude: float, longitude: float, *, fetch_json=None, capabilities=None) -> dict:
    key = _key(latitude, longitude)
    if capabilities is None:
        from .providers.dwd import _async_capabilities, _layer_time_dimension
        base, root = await _async_capabilities(hass)
        times, _ = _layer_time_dimension(root, LAYER)
    else:
        base, times = await capabilities()
    now = datetime.now(timezone.utc)
    chosen = select_times(times, now)
    if not chosen:
        return dict(available=False, reason="no_time_axis", series=[])
    if fetch_json is None:
        from homeassistant.helpers.aiohttp_client import async_get_clientsession
        from .diagnostic_center import observed_clientsession
        session = observed_clientsession(hass, "dwd", async_get_clientsession(hass))

        async def fetch_json(url: str) -> Any:
            async with session.get(url, timeout=15) as resp:
                if resp.status != 200:
                    raise RuntimeError(f"http_{resp.status}")
                return await resp.json(content_type=None)
    sem = asyncio.Semaphore(CONCURRENCY)

    async def one(t: datetime) -> dict:
        value = None
        for attempt in range(2):  # one retry: single failed frames cut the curve short otherwise
            async with sem:
                try:
                    value = parse_feature_value(await fetch_json(feature_info_url(base, latitude, longitude, t)))
                except Exception:
                    value = None
            if value is not None:
                break
            await asyncio.sleep(0.5 * (attempt + 1))
        return dict(valid_at=t.isoformat().replace("+00:00", "Z"), rate_mm_h=value, kind="observation" if t <= now else "forecast")

    series = await asyncio.gather(*(one(t) for t in chosen))
    valid = [s for s in series if s["rate_mm_h"] is not None]
    result = dict(available=bool(valid), reason="none" if valid else "no_values", series=series,
                  missing_frames=len(series) - len(valid), frames=len(series),
                  observed_at=series[0]["valid_at"] if series else None, step_minutes=5,
                  product="DWD Niederschlagsradar (RV/RADVOR) via WMS", unit="mm/h",
                  attribution="Deutscher Wetterdienst (DWD)")
    if valid:
        _cache.pop(key, None)
        _cache[key] = (monotonic(), result)
        while len(_cache) > 16:
            _cache.pop(next(iter(_cache)))
    return result
