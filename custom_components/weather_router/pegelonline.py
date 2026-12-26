"""Pegel an Bundeswasserstraßen (WSV PEGELONLINE) · WeatherRouter by Christian Köhler · ab WR 1.0.7.2.

Additive, opt-in Abfrage der nächsten Pegel um einen Punkt (REST-API v2, offene Daten der WSV,
Datenlizenz Deutschland – Zero – 2.0). Freigegeben von Christian am 23.12.2026.

Grundsätze (wie storage_hydrology.py):
- Nur Wasserstand W in cm über dem jeweiligen Pegelnullpunkt; keine Umrechnung in absolute Höhen,
  keine Hochwasser-Ableitung durch WeatherRouter. Die Einstufungen `stateMnwMhw` (niedrig/normal/hoch
  gegenüber MNW/MHW) und `stateNswHsw` (gegenüber Höchstem Schifffahrtswasserstand) stammen von der WSV
  selbst und werden unverändert weitergegeben.
- Abruf nur mit ausdrücklicher Einwilligung des Consumers (`consent: true`), nur im Speicher
  (10 min), keine Dateien, kein Polling ohne Anfrage.
- Der angefragte Punkt wird nicht zurückgegeben; Pegelkoordinaten sind öffentliche WSV-Stammdaten.
"""
from __future__ import annotations

import asyncio
import json
import math
import re
from time import monotonic
from typing import Any
from urllib.parse import urlencode

HOST = "pegelonline.wsv.de"
BASE = "https://" + HOST + "/webservices/rest-api/v2/stations.json"
MAX_RADIUS_KM = 50
MAX_STATIONS = 6
CACHE_SECONDS = 600
RESPONSE_LIMIT = 2 * 1024 * 1024
STATES = {"low": "niedrig", "normal": "normal", "high": "hoch", "unknown": "unbekannt", "commented": "kommentiert", "out-dated": "veraltet"}
TRENDS = {-1: "fallend", 0: "gleichbleibend", 1: "steigend"}
_cache: dict[tuple, tuple[float, dict]] = {}
_inflight: dict[tuple, asyncio.Future] = {}


def stations_url(latitude: float, longitude: float, radius_km: float) -> str:
    return BASE + "?" + urlencode([("latitude", f"{latitude:.4f}"), ("longitude", f"{longitude:.4f}"),
                                   ("radius", str(int(radius_km))), ("timeseries", "W"),
                                   ("includeTimeseries", "true"), ("includeCurrentMeasurement", "true")])


def _distance(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371.0088 * 2 * math.asin(min(1, math.sqrt(a)))


def _bearing(lat1, lon1, lat2, lon2) -> int:
    p1, p2, dl = math.radians(lat1), math.radians(lat2), math.radians(lon2 - lon1)
    return round((math.degrees(math.atan2(math.sin(dl) * math.cos(p2), math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl))) + 360) % 360)


def normalize(stations: Any, latitude: float, longitude: float, radius_km: float, max_stations: int = MAX_STATIONS) -> list[dict]:
    """Nur Pegel mit aktueller W-Messung in cm; sortiert nach Entfernung."""
    out = []
    for st in stations if isinstance(stations, list) else []:
        if not isinstance(st, dict) or not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", str(st.get("uuid", ""))):
            continue
        lat, lon = st.get("latitude"), st.get("longitude")
        if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in (lat, lon)):
            continue
        km = _distance(latitude, longitude, lat, lon)
        if km > radius_km:
            continue
        ws = [t for t in st.get("timeseries") or [] if isinstance(t, dict) and t.get("shortname") == "W" and t.get("unit") == "cm"]
        if len(ws) != 1 or not isinstance(ws[0].get("currentMeasurement"), dict):
            continue
        m = ws[0]["currentMeasurement"]
        value = m.get("value")
        if type(value) not in (int, float) or not math.isfinite(value):
            continue
        trend = m.get("trend") if m.get("trend") in (-1, 0, 1) else None
        out.append({
            "station_id": st["uuid"], "name": str(st.get("longname") or st.get("shortname") or "")[:80],
            "water": str((st.get("water") or {}).get("longname") or (st.get("water") or {}).get("shortname") or "")[:80],
            "latitude": lat, "longitude": lon, "distance_km": round(km, 1), "bearing_deg": _bearing(latitude, longitude, lat, lon),
            "water_level_cm": value, "reference": "Pegelnullpunkt", "measured_at": m.get("timestamp"),
            "trend": TRENDS.get(trend) if trend is not None else None,
            "state_mnw_mhw": m.get("stateMnwMhw") if m.get("stateMnwMhw") in STATES else None,
            "state_nsw_hsw": m.get("stateNswHsw") if m.get("stateNswHsw") in STATES else None,
        })
    out.sort(key=lambda s: s["distance_km"])
    return out[:max_stations]


async def async_gauges(hass: Any, latitude: float, longitude: float, *, radius_km: float = 25, max_stations: int = MAX_STATIONS,
                       consent: bool = False, fetch_json=None) -> dict:
    if consent is not True:
        return dict(available=False, reason="consent_required", stations=[])
    radius_km = max(5.0, min(float(radius_km), MAX_RADIUS_KM))
    key = (round(latitude, 2), round(longitude, 2), int(radius_km), int(max_stations))
    hit = _cache.get(key)
    if hit and monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    fut = _inflight.get(key)
    if fut is None or fut.done():
        fut = asyncio.ensure_future(_collect(hass, latitude, longitude, radius_km, max_stations, fetch_json))
        _inflight[key] = fut
    result = await asyncio.shield(fut)
    if result.get("reason") != "fetch_failed":
        _cache[key] = (monotonic(), result)
        while len(_cache) > 8:
            _cache.pop(next(iter(_cache)))
    return result


async def _collect(hass, latitude, longitude, radius_km, max_stations, fetch_json) -> dict:
    if fetch_json is None:
        from homeassistant.helpers.aiohttp_client import async_get_clientsession
        from .diagnostic_center import observed_clientsession
        session = observed_clientsession(hass, "pegelonline", async_get_clientsession(hass))

        async def fetch_json(url: str):
            raw = bytearray()
            async with session.get(url, timeout=20, allow_redirects=False) as resp:
                if resp.status != 200:
                    raise RuntimeError(f"http_{resp.status}")
                async for chunk in resp.content.iter_chunked(65536):
                    if len(raw) + len(chunk) > RESPONSE_LIMIT:
                        raise RuntimeError("response_limit")
                    raw.extend(chunk)
            return json.loads(raw)
    try:
        data = await fetch_json(stations_url(latitude, longitude, radius_km))
    except Exception:
        return dict(available=False, reason="fetch_failed", stations=[])
    stations = normalize(data, latitude, longitude, radius_km, max_stations)
    return dict(available=bool(stations), reason=None if stations else "no_gauge_in_radius", stations=stations, radius_km=radius_km)
