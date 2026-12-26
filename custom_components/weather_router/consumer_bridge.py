"""Consumer V1 Python bridge for other Home Assistant integrations (WR 1.0.6.0).

Christian Köhler · WeatherRouter. Requested 2026-12-19 for Weather Station Premium background
sensors (road weather / slippery roads), which run without an open browser.

`async_consumer_resolve(hass, request)` runs exactly the public WebSocket handler
`weather_router/consumer/resolve` and returns the same result dictionary. No routing, provider,
cache or contract behavior is changed; the bridge only replaces the browser connection by an
in-process collector. Errors that the WebSocket handler would send as `send_error` are raised as
`ConsumerBridgeError(code, message)`.
"""
from __future__ import annotations

import asyncio
import inspect
from typing import Any

BRIDGE_VERSION = 7
RESOLVE_TYPE = "weather_router/consumer/resolve"
SERIES_TYPE = "weather_router/consumer/station_series"
NOWCAST_TYPE = "weather_router/consumer/precipitation_nowcast"
MOTION_TYPE = "weather_router/consumer/precipitation_motion"
RING_TYPE = "weather_router/consumer/station_ring"
GAUGES_TYPE = "weather_router/consumer/gauges"


class ConsumerBridgeError(Exception):
    """WebSocket-equivalent error of the Consumer V1 resolve handler."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code
        self.message = message


class _CollectingConnection:
    """Minimal stand-in for websocket_api.ActiveConnection (result/error only)."""

    user = None

    def __init__(self) -> None:
        self.done = asyncio.get_running_loop().create_future()

    def send_result(self, msg_id: int, result: Any = None) -> None:
        if not self.done.done():
            self.done.set_result(("result", result))

    def send_error(self, msg_id: int, code: str, message: str = "", *args: Any, **kwargs: Any) -> None:
        if not self.done.done():
            self.done.set_result(("error", (str(code), str(message))))

    def send_message(self, *args: Any, **kwargs: Any) -> None:  # pragma: no cover - not used by resolve
        return None


def _command(kind: str):
    if kind == "series":
        from .consumer_station_series import websocket_station_series as command
    elif kind == "nowcast":
        from .consumer_nowcast_api import websocket_precipitation_nowcast as command
    elif kind == "motion":
        from .consumer_nowcast_api import websocket_precipitation_motion as command
    elif kind == "ring":
        from .consumer_nowcast_api import websocket_station_ring as command
    elif kind == "gauges":
        from .consumer_nowcast_api import websocket_gauges as command
    else:
        from .consumer_api import websocket_consumer_resolve as command
    return command


def _validated(request: dict[str, Any], kind: str = "resolve") -> dict[str, Any]:
    if not isinstance(request, dict):
        raise ConsumerBridgeError("invalid_consumer_request", "request must be a dict")
    msg = {key: value for key, value in request.items() if key not in ("id", "type")}
    msg["type"] = {"series": SERIES_TYPE, "nowcast": NOWCAST_TYPE, "motion": MOTION_TYPE, "ring": RING_TYPE, "gauges": GAUGES_TYPE}.get(kind, RESOLVE_TYPE)
    msg["id"] = 0
    schema = getattr(_command(kind), "_ws_schema", None)
    if callable(schema):
        try:
            msg = schema(msg)
        except Exception as err:  # voluptuous.Invalid in HA
            raise ConsumerBridgeError("invalid_consumer_request", str(err)) from None
    return msg


async def _run(hass: Any, request: dict[str, Any], kind: str, timeout: float) -> dict[str, Any]:
    msg = _validated(request, kind)
    connection = _CollectingConnection()
    command = _command(kind)
    handler = getattr(command, "__wrapped__", command)
    outcome = handler(hass, connection, msg)
    if inspect.isawaitable(outcome):
        await outcome
    try:
        result, payload = await asyncio.wait_for(asyncio.shield(connection.done), timeout)
    except asyncio.TimeoutError:
        raise ConsumerBridgeError("timeout", "no consumer response") from None
    if result == "error":
        raise ConsumerBridgeError(*payload)
    return payload


async def async_consumer_resolve(hass: Any, request: dict[str, Any], *, timeout: float = 30.0) -> dict[str, Any]:
    """Resolve one Consumer V1 capability in-process; same result as the WebSocket command."""
    return await _run(hass, request, "resolve", timeout)


async def async_consumer_station_series(hass: Any, request: dict[str, Any], *, timeout: float = 30.0) -> dict[str, Any]:
    """Point series (observation history or forecast window, e.g. SWSMOS) – same result as
    `weather_router/consumer/station_series` (since WR 1.0.6.1)."""
    return await _run(hass, request, "series", timeout)


async def async_consumer_precipitation_nowcast(hass: Any, request: dict[str, Any], *, timeout: float = 45.0) -> dict[str, Any]:
    """DWD radar nowcast at a point (since WR 1.0.6.2) – same result as the WebSocket command."""
    return await _run(hass, request, "nowcast", timeout)


async def async_consumer_precipitation_motion(hass: Any, request: dict[str, Any], *, timeout: float = 60.0) -> dict[str, Any]:
    """Precipitation motion + along-track forecast (since WR 1.0.6.9) – same result as the WebSocket command."""
    return await _run(hass, request, "motion", timeout)


async def async_consumer_station_ring(hass: Any, request: dict[str, Any], *, timeout: float = 90.0) -> dict[str, Any]:
    """Current DWD station observations around a point (since WR 1.0.7.1)."""
    return await _run(hass, request, "ring", timeout)


async def async_consumer_gauges(hass: Any, request: dict[str, Any], *, timeout: float = 45.0) -> dict[str, Any]:
    """Nächste WSV-Pegel (seit WR 1.0.7.2); request braucht consent: true."""
    return await _run(hass, request, "gauges", timeout)


def async_bridge_info() -> dict[str, Any]:
    """Small capability marker for consumers (no data, no I/O)."""
    return {"schema": "weather_router.consumer.bridge.v1", "bridge_version": BRIDGE_VERSION, "contract_versions": [1], "commands": ["resolve", "station_series", "precipitation_nowcast", "precipitation_motion", "station_ring", "gauges", "warning_center"]}


async def async_consumer_warning_center(hass: Any, request: dict[str, Any], *, timeout: float = 30.0) -> dict[str, Any]:
    """Same authorized pool catalogue as the additive WebSocket command; no network."""
    from .warning_center import async_catalogue
    return await asyncio.wait_for(async_catalogue(hass,request),timeout)
