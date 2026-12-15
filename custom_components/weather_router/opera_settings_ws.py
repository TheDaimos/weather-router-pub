"""Administration-only OPERA product selection, separate from scientific approval."""
from __future__ import annotations
import asyncio
from datetime import datetime, timezone, timedelta
from time import monotonic
from urllib.parse import quote, urlsplit
from functools import partial
from pathlib import Path
from tempfile import NamedTemporaryFile
import xml.etree.ElementTree as ET
import voluptuous as vol
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.components import websocket_api
from .const import DOMAIN, CONF_ENABLED_PROVIDERS, CONF_ROUTER_ENABLED
from .opera_config import read_config, update_config, validate_opera_source_url
from .providers.opera import validate_key, MAX_BYTES
from .opera_odim_metadata import inspect_odim_hdf5

@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "weather_router/opera/settings",
    vol.Optional("settings"): dict,
})
@websocket_api.async_response
async def ws_opera_settings(hass, connection, msg):
    entries = hass.config_entries.async_entries(DOMAIN)
    if len(entries) != 1:
        connection.send_error(msg["id"], "not_configured", "WeatherRouter not configured")
        return
    entry = entries[0]
    if "settings" in msg:
        try:
            options = update_config(entry.options, msg["settings"])
        except ValueError:
            connection.send_error(msg["id"], "invalid_opera_settings", "Invalid settings")
            return
        hass.config_entries.async_update_entry(entry, options=options)
        ring_state = hass.data.get(DOMAIN, {}).get("opera_ring_buffer", {})
        monitor = ring_state.get("monitor")
        if monitor is not None:
            monitor.enabled = True
            ring_state["monitor_enabled"] = True
            await monitor.start()
        hass.bus.async_fire("weather_router_opera_cycle_available", {
            "provider_id": "opera", "product_id": "RATE", "policy_changed": True,
        })
    settings = read_config(entry.options)
    runtime = hass.data.get(DOMAIN, {}).get("opera_rate_delivery", {})
    registry = runtime.get("registry") if isinstance(runtime, dict) else None
    approved_stamp = registry.current_approved_stamp() if registry is not None else None
    from .opera_preview_age_policy import preview_continuity_from_entries
    state = registry.delivery_state(
        enabled=(entry.options.get(CONF_ROUTER_ENABLED, True) is True
                 and "opera" in entry.options.get(CONF_ENABLED_PROVIDERS, ())
                 and settings["services"]["RATE"] and runtime.get("enabled") is True),
        max_age_seconds=preview_continuity_from_entries(entries)["delivery_limit_seconds"]
    ) if registry is not None else {}
    settings.update(schema="weather_router.opera.settings.v1",
                    provider_enabled=("opera" in entry.options.get(CONF_ENABLED_PROVIDERS, ())
                                      and entry.options.get(CONF_ROUTER_ENABLED, True) is True),
                    raster_approved=approved_stamp is not None,
                    approved_rate_stamp=approved_stamp)
    settings.update({key: value for key, value in state.items() if key != "scientific_status"})
    settings["scientific_status"]["RATE"] = state.get("scientific_status", "NO_ADMITTED_RATE_FRAME")
    connection.send_result(msg["id"], settings)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "weather_router/opera/source/check",
    vol.Required("url"): str,
})
@websocket_api.async_response
async def ws_opera_source_check(hass, connection, msg):
    """Bounded S3, download and ODIM inspection; never registers a frame."""
    try:
        base = validate_opera_source_url(msg["url"])
    except ValueError:
        connection.send_error(msg["id"], "invalid_source_url", "Only approved OPERA HTTPS bucket roots are allowed")
        return
    session = async_get_clientsession(hass)
    now = datetime.now(timezone.utc)
    slot = now.replace(second=0, microsecond=0)
    slot -= timedelta(minutes=slot.minute % 15)
    host = urlsplit(base).hostname
    began = monotonic()
    tested = 0
    result = "no_rate_object"
    failure = None
    latest_stamp = None
    latest_key = None
    latest_dt = None
    original_downloaded = False
    odim_validated = False
    original_size = None
    # No more than 8 exact-prefix probes, with a total deadline.
    try:
        async with asyncio.timeout(18):
            for offset in range(8):
                t = slot - timedelta(minutes=15 * offset)
                stamp = t.strftime("%Y%m%dT%H%M%SZ")
                prefix = t.strftime("%Y/%m/%d/OPERA/COMP/OPERA@%Y%m%dT%H%M@0@RATE.")
                url = base.rstrip("/") + "/?list-type=2&max-keys=4&prefix=" + quote(prefix, safe="")
                tested += 1
                async with session.get(url, allow_redirects=False, ssl=True) as response:
                    if response.status != 200:
                        failure = "http_" + str(response.status)
                        result = "listing_failed"
                        break
                    if response.content_length is not None and response.content_length > 65536:
                        failure = "listing_oversized"
                        result = "listing_failed"
                        break
                    raw = await response.content.read(65537)
                if len(raw) > 65536 or b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
                    failure = "invalid_listing"
                    result = "listing_failed"
                    break
                try:
                    root = ET.fromstring(raw)
                except ET.ParseError:
                    failure = "invalid_xml"
                    result = "listing_failed"
                    break
                if root.tag.rsplit("}", 1)[-1] != "ListBucketResult":
                    failure = "unexpected_response"
                    result = "listing_failed"
                    break
                if (root.findtext("{*}IsTruncated") or "").strip().lower() != "false":
                    failure = "listing_truncated"
                    result = "listing_failed"
                    break
                for item in root.findall("{*}Contents"):
                    key = item.findtext("{*}Key") or ""
                    parsed = validate_key(key)
                    if key.startswith(prefix) and parsed and parsed[0] == "RATE" and parsed[1] == t and parsed[2] == "h5":
                        result = "rate_object_found"
                        latest_stamp = stamp
                        latest_key = key
                        latest_dt = t
                        break
                if latest_stamp:
                    break
    except asyncio.TimeoutError:
        result, failure = "listing_failed", "timeout"
    except (OSError, ValueError):
        result, failure = "listing_failed", "transport_error"

    if result == "rate_object_found" and latest_key:
        # The source check must establish more than an object-listing success,
        # without writing to or authorizing the operational ring buffer.
        download_url = base.rstrip("/") + "/" + quote(latest_key, safe="/@.")
        try:
            async with asyncio.timeout(15):
                async with session.get(download_url, ssl=True, allow_redirects=False,
                                       auto_decompress=False,
                                       headers={"Accept-Encoding": "identity"}) as response:
                    if response.status != 200 or (response.content_length is not None
                                                 and response.content_length > MAX_BYTES):
                        raise ValueError("download_rejected")
                    if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                        raise ValueError("unexpected_encoding")
                    advertised_size = response.content_length
                    chunks = bytearray()
                    async for chunk in response.content.iter_chunked(65536):
                        chunks.extend(chunk)
                        if len(chunks) > MAX_BYTES:
                            raise ValueError("download_oversized")
            original = bytes(chunks)
            if (advertised_size is not None and advertised_size != len(original)
                    or not original.startswith(bytes((137,72,68,70,13,10,26,10)))):
                raise ValueError("invalid_hdf5_body")
            original_downloaded = True
            original_size = len(original)

            def inspect_temporary_bytes():
                with NamedTemporaryFile(suffix=".h5", delete=False) as handle:
                    location = Path(handle.name)
                    try:
                        handle.write(original)
                        handle.flush()
                    except Exception:
                        location.unlink(missing_ok=True)
                        raise
                try:
                    metadata = inspect_odim_hdf5(location, expected_product="RATE")
                    utc = datetime.fromisoformat(metadata.valid_at.replace("Z", "+00:00"))
                    return (metadata.product == "RATE"
                            and utc == latest_dt and metadata.raster_approved is False)
                finally:
                    location.unlink(missing_ok=True)

            odim_validated = await hass.async_add_executor_job(inspect_temporary_bytes)
            if odim_validated:
                result = "validated_rate_original"
            else:
                result, failure = "original_validation_failed", "odim_mismatch"
        except asyncio.CancelledError:
            raise
        except asyncio.TimeoutError:
            result, failure = "original_validation_failed", "download_timeout"
        except Exception:
            # No exception payload, file path, object URL or source secrets leak.
            result, failure = "original_validation_failed", "download_or_odim_failed"
    output = {
        "schema": "weather_router.opera.source_check.v1",
        "source_host": host,
        "checked_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "result": result,
        "reason": failure,
        "checked_slots": tested,
        "last_matching_stamp": latest_stamp,
        "duration_ms": round((monotonic() - began) * 1000, 1),
        "original_downloaded": original_downloaded,
        "original_bytes": original_size,
        "odim_validated": odim_validated,
        "scientific_approved": False,
    }
    # Expose source checks in the existing monitor provenance, without making
    # a discovery-only success look like a validated downloaded original.
    ring = hass.data.get(DOMAIN, {}).get("opera_ring_buffer", {})
    monitor = ring.get("monitor")
    if monitor is not None:
        monitor._source_event(base, "check_" + result, latest_stamp)
        try:
            await hass.async_add_executor_job(monitor._save_source_history)
        except OSError:
            pass
    connection.send_result(msg["id"], output)

def async_register(hass):
    websocket_api.async_register_command(hass, ws_opera_settings)
    websocket_api.async_register_command(hass, ws_opera_source_check)
