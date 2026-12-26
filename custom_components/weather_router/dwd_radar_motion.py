"""Precipitation motion and along-track forecast (WR, prepared 2026-12-21) · Christian Köhler · WeatherRouter.

Pure functions only – NOT registered as a command yet (no runtime effect). Concept:
WSP docs/collaboration/KONZEPT-ZUGRICHTUNG-UND-KARTENSTILE.md, section A2.

Grids are 2-D rate fields in mm/h on a regular km grid centred on the location,
row 0 = north, column 0 = west, `cell_km` per pixel.
1. `estimate_motion(prev, curr, minutes, cell_km)` – cross-correlation -> motion vector (km/h),
   direction it comes FROM, quality.
2. `along_track_forecast(curr, motion, cell_km, ...)` – samples upstream of the centre along
   the motion vector (corridor mean) and maps distance d to arrival time d / speed.
"""
from __future__ import annotations

import math
from typing import Any

WET_MM_H = 0.1
MIN_WET_FRACTION = 0.05
MIN_PEAK_RATIO = 0.5  # minimum normalized correlation
COMPASS = ("N", "NNO", "NO", "ONO", "O", "OSO", "SO", "SSO", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW")


def _np():
    import numpy as np
    return np


def compass_from(bearing_deg: float) -> str:
    return COMPASS[int(((bearing_deg % 360) + 11.25) // 22.5) % 16]


def estimate_motion(prev, curr, minutes: float, cell_km: float) -> dict[str, Any]:
    """Shift of `curr` relative to `prev` by cross-correlation."""
    np = _np()
    a = np.asarray(prev, dtype=float)
    b = np.asarray(curr, dtype=float)
    if a.shape != b.shape or a.ndim != 2 or minutes <= 0 or cell_km <= 0:
        return dict(status="invalid_input")
    wet = float(((a >= WET_MM_H) | (b >= WET_MM_H)).mean())
    if wet < MIN_WET_FRACTION:
        return dict(status="not_assessable", reason="too_little_precipitation", wet_fraction=round(wet, 3))
    # zero-padded FFT cross-correlation (robust for smooth rain fields; no wrap-around)
    h, w = a.shape
    pa = np.zeros((2 * h, 2 * w)); pb = np.zeros((2 * h, 2 * w))
    pa[:h, :w] = a - a.mean(); pb[:h, :w] = b - b.mean()
    corr = np.real(np.fft.ifft2(np.fft.fft2(pb) * np.conj(np.fft.fft2(pa))))
    max_shift = max(1, min(h, w) // 4)            # plausible motion within one step
    lim = np.full(corr.shape, -np.inf)
    for r_ in range(-max_shift, max_shift + 1):
        for c_ in range(-max_shift, max_shift + 1):
            lim[r_ % corr.shape[0], c_ % corr.shape[1]] = corr[r_ % corr.shape[0], c_ % corr.shape[1]]
    corr = lim
    peak_idx = np.unravel_index(int(np.argmax(corr)), corr.shape)
    peak = float(corr[peak_idx])
    r, c = peak_idx
    norm = math.sqrt(float(((a - a.mean()) ** 2).sum()) * float(((b - b.mean()) ** 2).sum()))
    ratio = peak / norm if norm > 0 else 0.0   # normalized correlation at best shift (0..1)
    dy = r if r <= corr.shape[0] // 2 else r - corr.shape[0]  # padded grid: wrap = negative shift   # + = moved south (rows grow southwards)
    dx = c if c <= corr.shape[1] // 2 else c - corr.shape[1]   # + = moved east
    east_km_h = dx * cell_km * 60.0 / minutes
    north_km_h = -dy * cell_km * 60.0 / minutes
    speed = math.hypot(east_km_h, north_km_h)
    heading = math.degrees(math.atan2(east_km_h, north_km_h)) % 360   # direction it moves TO
    from_deg = (heading + 180) % 360
    ok = ratio >= MIN_PEAK_RATIO
    return dict(status="ok" if ok else "not_assessable", reason=None if ok else "ambiguous_motion",
                east_km_h=round(float(east_km_h), 1), north_km_h=round(float(north_km_h), 1), speed_km_h=round(float(speed), 1),
                from_deg=round(from_deg), from_compass=compass_from(from_deg), correlation=round(float(ratio), 2),
                wet_fraction=round(wet, 3))


def along_track_forecast(curr, motion: dict, cell_km: float, *, max_km: float = 150.0, step_km: float = 2.0,
                         corridor_km: float = 3.0, horizon_min: float = 240.0) -> dict[str, Any]:
    """Samples upstream of the centre; each sample at distance d arrives after d / speed."""
    np = _np()
    g = np.asarray(curr, dtype=float)
    if motion.get("status") != "ok" or not motion.get("speed_km_h"):
        return dict(status="not_assessable", series=[])
    v = motion["speed_km_h"]
    ue, un = motion["east_km_h"] / v, motion["north_km_h"] / v     # unit vector of motion (east, north)
    cy, cx = (g.shape[0] - 1) / 2.0, (g.shape[1] - 1) / 2.0
    series = []
    d = 0.0
    while d <= max_km + 1e-9:
        minutes = d / v * 60.0
        if minutes > horizon_min:
            break
        vals = []
        o = -corridor_km
        while o <= corridor_km + 1e-9:
            east = -ue * d + un * o      # upstream = against motion; offset perpendicular
            north = -un * d - ue * o
            col, row = cx + east / cell_km, cy - north / cell_km
            ri, ci = int(round(row)), int(round(col))
            if 0 <= ri < g.shape[0] and 0 <= ci < g.shape[1] and math.isfinite(g[ri, ci]):
                vals.append(float(g[ri, ci]))
            o += cell_km
        if vals:
            series.append(dict(distance_km=round(d, 1), arrival_min=round(minutes, 1),
                               rate_mm_h=round(sum(vals) / len(vals), 3)))
        d += step_km
    wet = [s for s in series if s["rate_mm_h"] >= WET_MM_H]
    begin = wet[0]["arrival_min"] if wet else None
    peak = max(wet, key=lambda s: s["rate_mm_h"]) if wet else None
    return dict(status="ok", series=series, begin_min=begin,
                peak=dict(rate_mm_h=peak["rate_mm_h"], arrival_min=peak["arrival_min"]) if peak else None,
                nearest_wet_km=wet[0]["distance_km"] if wet else None)


# --- Raster acquisition (prepared; DWD response format still to be verified on VM109) ---------
KM_PER_DEG_LAT = 111.32


def grid_bbox(latitude: float, longitude: float, radius_km: float) -> tuple[float, float, float, float]:
    """EPSG:4326 bbox (west, south, east, north) covering ±radius_km around the point."""
    dlat = radius_km / KM_PER_DEG_LAT
    dlon = radius_km / (KM_PER_DEG_LAT * max(0.1, math.cos(math.radians(latitude))))
    return (longitude - dlon, latitude - dlat, longitude + dlon, latitude + dlat)


def getmap_url(base: str, latitude: float, longitude: float, when_iso: str, *, radius_km: float = 150.0,
               cell_km: float = 2.0, layer: str = "Niederschlagsradar", fmt: str = "image/geotiff") -> str:
    """WMS 1.1.1 GetMap as float GeoTIFF (raw RV values, mm per 5 min) – one request per frame."""
    from urllib.parse import urlencode
    w, s, e, n = grid_bbox(latitude, longitude, radius_km)
    px = int(round(2 * radius_km / cell_km)) + 1
    params = [("service", "WMS"), ("version", "1.1.1"), ("request", "GetMap"), ("layers", layer), ("styles", ""),
              ("srs", "EPSG:4326"), ("bbox", f"{w:.5f},{s:.5f},{e:.5f},{n:.5f}"), ("width", str(px)), ("height", str(px)),
              ("format", fmt), ("time", when_iso)]
    return f"{base}?{urlencode(params, safe=':,')}"


RASTER_FORMATS = ("image/geotiff", "image/tiff")


def sniff(data: bytes) -> str:
    """Short, safe description of an unexpected answer for diagnostics."""
    if not data:
        return "empty"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] in (b"II*\x00", b"MM\x00*"):
        return "tiff_non_float"
    head = data[:200].lstrip()
    if head[:1] == b"<":
        import re
        msg = re.search(rb"<ServiceException(?:\s[^>]*)?>(.*?)</ServiceException>", data[:2000], re.S)
        return "xml:" + (msg.group(1).decode("utf-8", "replace").strip()[:120] if msg else "unknown")
    return "bytes:" + data[:8].hex()


def legend_url(base: str, layer: str = "Niederschlagsradar") -> str:
    from urllib.parse import urlencode
    return f"{base}?{urlencode([('service', 'WMS'), ('version', '1.1.1'), ('request', 'GetLegendGraphic'), ('format', 'application/json'), ('layer', layer)])}"


def parse_legend(payload) -> list[tuple[tuple[int, int, int], float]]:
    """GeoServer JSON legend -> [((r,g,b), quantity)] from ColorMap entries (any rule/symbolizer)."""
    out: list = []

    def walk(o):
        if isinstance(o, dict):
            col, qty = o.get("color"), o.get("quantity")
            if isinstance(col, str) and col.startswith("#") and len(col) == 7 and qty is not None:
                try:
                    out.append(((int(col[1:3], 16), int(col[3:5], 16), int(col[5:7], 16)), float(qty)))
                except ValueError:
                    pass
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(payload)
    return out


def parse_png_with_legend(data: bytes, legend, *, to_mm_h: float = 12.0, max_dist: float = 40.0):
    """Coloured PNG -> mm/h via nearest legend colour (transparent = 0). None if not decodable."""
    np = _np()
    from io import BytesIO
    from PIL import Image
    if not legend:
        return None
    try:
        img = Image.open(BytesIO(data)).convert("RGBA")
    except Exception:
        return None
    a = np.asarray(img, dtype=float)
    rgb, alpha = a[..., :3], a[..., 3]
    cols = np.array([c for c, _ in legend], dtype=float)
    qty = np.array([q for _, q in legend], dtype=float)
    d = np.sqrt(((rgb[..., None, :] - cols[None, None, :, :]) ** 2).sum(-1))
    idx = d.argmin(-1)
    val = np.where(d.min(-1) <= max_dist, qty[idx], np.nan)
    val = np.where(alpha < 32, 0.0, val)
    val = np.where((val < 0) | (val > 50), np.nan, val)
    return val * to_mm_h


def parse_rv_tiff(data: bytes, *, to_mm_h: float = 12.0):
    """Float TIFF -> 2-D mm/h array (row 0 = north). Negative/no-data -> NaN. Returns None if not a float raster."""
    np = _np()
    from io import BytesIO
    from PIL import Image
    try:
        img = Image.open(BytesIO(data))
        if img.mode not in ("F", "I;16", "I"):
            return None          # colour PNG/TIFF – would need legend back-mapping instead
        arr = np.asarray(img, dtype=float)
    except Exception:
        return None
    arr = np.where((arr < 0) | (arr > 50) | ~np.isfinite(arr), np.nan, arr)
    return arr * to_mm_h


# --- Point service (WR 1.0.6.5): motion + along-track forecast, memory-buffered ---------------
from time import monotonic as _monotonic
import asyncio as _asyncio

CACHE_SECONDS = 300
_cache: dict[tuple, tuple[float, dict]] = {}
_inflight: dict[tuple, "_asyncio.Future"] = {}


async def async_point_motion(hass: Any, latitude: float, longitude: float, *, radius_km: float = 150.0,
                             fetch_bytes=None, capabilities=None) -> dict:
    key = (round(latitude, 2), round(longitude, 2), int(radius_km))
    hit = _cache.get(key)
    if hit and _monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    fut = _inflight.get(key)
    if fut is None or fut.done():
        fut = _asyncio.ensure_future(_compute(hass, latitude, longitude, radius_km, fetch_bytes, capabilities))
        _inflight[key] = fut
    result = await _asyncio.shield(fut)
    if result.get("motion", {}).get("status") in ("ok", "not_assessable"):
        _cache[key] = (_monotonic(), result)
        while len(_cache) > 8:
            _cache.pop(next(iter(_cache)))
    return result


async def _compute(hass, latitude, longitude, radius_km, fetch_bytes, capabilities) -> dict:
    from datetime import datetime, timezone
    cell = 2.0
    if capabilities is None:
        from .providers.dwd import _async_capabilities, _layer_time_dimension
        base, root = await _async_capabilities(hass)
        times, _ = _layer_time_dimension(root, "Niederschlagsradar")
    else:
        base, times = await capabilities()
    now = datetime.now(timezone.utc)
    past = [t for t in times if t <= now]
    if len(past) < 3:
        return dict(available=False, reason="no_time_axis", motion=dict(status="not_assessable"), track=dict(status="not_assessable", series=[]))
    t0, t1 = past[-3], past[-1]
    if fetch_bytes is None:
        from homeassistant.helpers.aiohttp_client import async_get_clientsession
        from .diagnostic_center import observed_clientsession
        session = observed_clientsession(hass, "dwd", async_get_clientsession(hass))

        async def fetch_bytes(url: str) -> bytes:
            async with session.get(url, timeout=20) as resp:
                if resp.status != 200:
                    raise RuntimeError(f"http_{resp.status}")
                return await resp.read()
    iso = lambda t: t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    g0 = g1 = None
    hint = None
    for fmt in RASTER_FORMATS:
        try:
            raw0, raw1 = await _asyncio.gather(
                fetch_bytes(getmap_url(base, latitude, longitude, iso(t0), radius_km=radius_km, cell_km=cell, fmt=fmt)),
                fetch_bytes(getmap_url(base, latitude, longitude, iso(t1), radius_km=radius_km, cell_km=cell, fmt=fmt)))
        except Exception as exc:
            hint = f"{fmt}:fetch:{str(exc)[:60]}"
            continue
        g0, g1 = parse_rv_tiff(raw0), parse_rv_tiff(raw1)
        if g0 is not None and g1 is not None:
            break
        hint = f"{fmt}:{sniff(raw1)}"
        g0 = g1 = None
    method = "geotiff"
    if g0 is None:  # fallback: coloured PNG + GeoServer legend (values approximated by colour class)
        try:
            import json
            legend = parse_legend(json.loads((await fetch_bytes(legend_url(base))).decode("utf-8", "replace")))
            p0, p1 = await _asyncio.gather(
                fetch_bytes(getmap_url(base, latitude, longitude, iso(t0), radius_km=radius_km, cell_km=cell, fmt="image/png")),
                fetch_bytes(getmap_url(base, latitude, longitude, iso(t1), radius_km=radius_km, cell_km=cell, fmt="image/png")))
            g0, g1 = parse_png_with_legend(p0, legend), parse_png_with_legend(p1, legend)
            method = "png_legend"
        except Exception as exc:
            hint = (hint or "") + f";png:{str(exc)[:60]}"
    if g0 is None or g1 is None:
        return dict(available=False, reason="raster_format_unsupported", detail=hint, motion=dict(status="unavailable"), track=dict(status="not_assessable", series=[]))
    np = _np()
    g0, g1 = np.nan_to_num(g0, nan=0.0), np.nan_to_num(g1, nan=0.0)
    minutes = (t1 - t0).total_seconds() / 60.0
    motion = estimate_motion(g0, g1, minutes, cell)
    track = along_track_forecast(g1, motion, cell, max_km=radius_km)
    return dict(available=motion.get("status") == "ok", reason=None if motion.get("status") == "ok" else motion.get("reason"),
                observed_at=iso(t1), motion=motion, track=track, cell_km=cell, radius_km=radius_km, method=method)
