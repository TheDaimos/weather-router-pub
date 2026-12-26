"""Optional DWD CAP source loader for the existing HA-owned snapshot buffer.

Not registered as an independent provider or poller. Caller explicitly invokes
this adapter after checking user consent; no Consumer V1/V2 contract changes.
The nationwide CAP status snapshot is cached BEFORE any site-specific filtering.
"""
from __future__ import annotations

from typing import Any

from .const import (
    CONF_ENABLED_DOMAINS, CONF_ENABLED_PROVIDERS, CONF_ROUTER_ENABLED,
)
from .dwd_core.preferences import SELECTION_KEY, normalize_selections
from .dwd_core.refresh_coordinator import DwdSourceFailure, SourcePermissionRevoked


def cap_authorized(options: dict[str, Any]) -> bool:
    """All existing routing gates and the explicit CAP preference must permit it."""
    return (
        options.get(CONF_ROUTER_ENABLED) is True
        and "dwd" in options.get(CONF_ENABLED_PROVIDERS, ())
        and "weather" in options.get(CONF_ENABLED_DOMAINS, ())
        and normalize_selections(options.get(SELECTION_KEY))["official_warnings"] is True
    )


def validate_cap_snapshot(parsed: Any) -> dict[str, Any]:
    """Accept only a complete nationwide ZIP status, never a filtered feed.

    The legacy parser already enforces ZIP/XML safety. This additional boundary
    rejects incomplete or malformed parser outcomes before storing a snapshot.
    A zero-warning nationwide dataset is not a site-specific Entwarnung.
    """
    if not isinstance(parsed, dict):
        raise ValueError("invalid_dwd_cap_snapshot")
    events = parsed.get("events")
    if not isinstance(events, list) or not all(isinstance(item, dict) for item in events):
        raise ValueError("invalid_dwd_cap_events")
    for key in ("zip_member_count", "parsed_alert_count", "invalid_xml_count"):
        value = parsed.get(key)
        if type(value) is not int or value < 0:
            raise ValueError("invalid_dwd_cap_metadata")
    if parsed["zip_member_count"] <= 0 or parsed["invalid_xml_count"] > 0:
        raise ValueError("partial_dwd_cap_snapshot")
    # The unfiltered CAP ZIP parser returns exactly one event per parsed alert.
    # A mismatch indicates a partial or altered snapshot, not an Entwarnung.
    if (parsed["parsed_alert_count"] != len(events)
            or parsed["parsed_alert_count"] > parsed["zip_member_count"]):
        raise ValueError("inconsistent_dwd_cap_snapshot")
    # Keep only upstream source facts, not downstream private location queries.
    return {
        "events": events,
        "zip_member_count": parsed["zip_member_count"],
        "parsed_alert_count": parsed["parsed_alert_count"],
    }


async def async_refresh_cap_snapshot(
    hass: Any,
    entry: Any,
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Option-gated on-demand refresh, usable by a future bounded HA scheduler.

    Uses the existing official CAP URL and parser, all network errors are
    translated by DwdRefreshCoordinator and cannot affect DWD WMS or OPERA.
    The saved nationwide payload is never exposed by the health WebSocket.
    """
    from aiohttp import ClientConnectionError, ClientPayloadError, ClientResponseError
    from zipfile import BadZipFile
    from homeassistant.helpers.aiohttp_client import async_get_clientsession
    from .diagnostic_center import observed_clientsession

    runtime = getattr(entry, "runtime_data", None)
    if runtime is None:
        return {"status": "not_configured", "cached": False}

    options = dict(entry.options)
    # Persistent originals replace resident national JSON on storage-enabled hosts.
    from .const import DOMAIN
    pool = hass.data.get(DOMAIN, {}).get('storage_pool') if hasattr(hass, 'data') else None
    if pool is not None:
        return await _async_refresh_disk(hass, entry, pool, force=force)
    from .providers.dwd import _DWD_CAP_WARNINGS_URL, _parse_dwd_cap_zip, _REQUEST_TIMEOUT_SECONDS
    coordinator = runtime.dwd_refresh_coordinator()
    # Do not open the network if any route, provider or user choice is off.
    if not cap_authorized(options):
        return {"status": "disabled", "cached": False}

    async def loader() -> dict[str, Any]:
        session = observed_clientsession(hass, "dwd", async_get_clientsession(hass))
        try:
            async with session.get(
                _DWD_CAP_WARNINGS_URL,
                headers={
                    "Accept": "application/zip,application/octet-stream,*/*",
                    "User-Agent": "WeatherRouter/1.0 (+https://github.com/TheDaimos/weather-router-pub)",
                },
                timeout=_REQUEST_TIMEOUT_SECONDS,
            ) as response:
                response.raise_for_status()
                raw = await response.read()
        except ClientResponseError as err:
            outcome = "temporarily_unavailable" if err.status in (429, 500, 502, 503, 504) else "source_error"
            raise DwdSourceFailure(outcome, "http_error") from None
        except ClientConnectionError:
            raise DwdSourceFailure("temporarily_unavailable", "network_error") from None
        except ClientPayloadError:
            raise DwdSourceFailure("source_error", "parse_error") from None
        # Decompression/parser is CPU work; do not block the HA event loop.
        try:
            parsed = await hass.async_add_executor_job(_parse_dwd_cap_zip, raw)
        except (BadZipFile, ValueError, TypeError):
            raise DwdSourceFailure("source_error", "parse_error") from None
        snapshot = validate_cap_snapshot(parsed)
        # A checkbox can be changed while an HTTP request is in flight.
        # Never publish a newly fetched result after user revocation.
        if not cap_authorized(dict(entry.options)):
            raise SourcePermissionRevoked("dwd_product_disabled_during_refresh")
        return snapshot

    result = await coordinator.refresh(
        "official_warnings", enabled=True, loader=loader,
        ttl_seconds=300, stale_seconds=900, force=force,
    )
    return result


async def _async_refresh_disk(hass, entry, pool, *, force=False):
    import asyncio
    from aiohttp import ClientConnectionError, ClientResponseError
    from functools import partial
    from .storage_cap import CAP, MAX_CAP
    from .storage_pool import StorageError
    from .dwd_core.category_health import record_observation
    from .providers.dwd import _DWD_CAP_WARNINGS_URL, _REQUEST_TIMEOUT_SECONDS
    from homeassistant.helpers.aiohttp_client import async_get_clientsession
    from .diagnostic_center import observed_clientsession
    from hashlib import sha256
    from time import time

    runtime = entry.runtime_data
    if not cap_authorized(dict(entry.options)):
        return {'status':'disabled','cached':False}
    running = getattr(runtime, 'dwd_cap_disk_task', None)
    if running is not None and not running.done():
        return await asyncio.shield(running)

    def report(status,reason,detail=None):
        record_observation(runtime.dwd_product_health,'official_warnings',{'status':status,'reason':reason})
        pool.source_observation(CAP,status,detail or reason)

    async def run():
        token = None
        try:
            rows = await hass.async_add_executor_job(pool.generations,CAP)
            checks = pool.state['checks'].get(CAP) or []
            # Only suppress duplicate refreshes. 300 s equalled the 5-min tick and
            # skipped every second tick (checks every ~10 min, data 'stale').
            if not force and rows and checks and 0 <= time()-checks[-1][0]<120:
                return {'status':'cache_hit','cached':True}
            if getattr(hass,'is_running',True) is False:
                return {'status':'temporarily_unavailable','reason':'home_assistant_starting','cached':False}
            token = await hass.async_add_executor_job(pool.begin,CAP,MAX_CAP)
            session = observed_clientsession(hass,'dwd',async_get_clientsession(hass))
            network_digest=sha256();received=0
            async with session.get(_DWD_CAP_WARNINGS_URL,
                headers={'Accept':'application/zip','Accept-Encoding':'identity',
                    'User-Agent':'WeatherRouter/1.0 (+https://github.com/TheDaimos/weather-router-pub)'},
                timeout=_REQUEST_TIMEOUT_SECONDS,allow_redirects=False,auto_decompress=False)as response:
                response.raise_for_status()
                if getattr(response,'headers',{}).get('Content-Encoding','identity')!='identity':
                    raise StorageError('cap_content_encoding')
                async for chunk in response.content.iter_chunked(65536):
                    received+=len(chunk)
                    if received>MAX_CAP:raise StorageError('cap_size_exceeded')
                    network_digest.update(chunk)
                    await hass.async_add_executor_job(pool.append,token,chunk)
            if not cap_authorized(dict(entry.options)):
                raise SourcePermissionRevoked()
            digest = network_digest.hexdigest()
            duplicate=bool(rows and rows[-1]['sha256']==digest)
            if duplicate:
                duplicate=await hass.async_add_executor_job(pool.verify_generation,rows[-1]['generation'])
            if duplicate:
                await hass.async_add_executor_job(pool.abort,token)
                token = None
                await hass.async_add_executor_job(pool.checked,CAP,rows[-1]['generation'])
                result={'status':'unchanged','generation':rows[-1]['generation'],'cached':True}
            else:
                await hass.async_add_executor_job(pool.shrink_reservation,token,received)
                row = await hass.async_add_executor_job(partial(pool.commit,token,None,
                    expected_sha256=digest,authorized=lambda:cap_authorized(dict(entry.options))))
                token=None
                await hass.async_add_executor_job(pool.checked,CAP,row['generation'])
                await hass.async_add_executor_job(pool.cleanup)
                result={'status':'ready','generation':row['generation'],'cached':True}
            report('ready','none')
            return result
        except SourcePermissionRevoked:
            return {'status':'disabled','cached':False}
        except asyncio.CancelledError:
            raise
        except TimeoutError:
            report('temporarily_unavailable','timeout')
            return {'status':'temporarily_unavailable','reason':'timeout','cached':False}
        except ClientConnectionError:
            report('temporarily_unavailable','network_error')
            return {'status':'temporarily_unavailable','reason':'network_error','cached':False}
        except ClientResponseError as exc:
            status='temporarily_unavailable'if exc.status==429 or exc.status>=500 else'source_error'
            report(status,'http_error')
            return {'status':status,'reason':'http_error','cached':False}
        except Exception as exc:
            reason = str(exc) if isinstance(exc,StorageError) else 'source_error'
            report('source_error','invalid_payload',reason)
            return {'status':'source_error','reason':reason,'cached':False}
        finally:
            if token is not None:
                await hass.async_add_executor_job(pool.abort,token)
    runtime.dwd_cap_disk_task = asyncio.create_task(run(),name='weather_router_cap_disk')
    result = await asyncio.shield(runtime.dwd_cap_disk_task)
    await hass.async_add_executor_job(pool.flush_state)  # last source check survives restarts
    return result
