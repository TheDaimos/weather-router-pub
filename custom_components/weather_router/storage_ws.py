"""Admin-only storage control. No raw bytes, file paths or consumer mutation.

Decorator order is load-bearing (1.0.5.2 root cause): ``require_admin`` wraps
its target in a *synchronous* function that calls it without awaiting. It must
therefore sit OUTSIDE ``async_response`` (as in every other WeatherRouter
handler). Placed inside, ``async_response`` awaited ``None``; Home Assistant
answered every storage call with ``unknown_error`` and the coroutine never ran.
"""
import errno
import logging

import voluptuous as vol
from homeassistant.components import websocket_api

from .const import DOMAIN
from .storage_pool import StorageError
from .storage_runtime import storage_action

_LOGGER = logging.getLogger(__name__)

# Stable, frontend-safe codes. Never include paths, exception text or secrets.
ERR_READ_FAILED = 'storage_status_read_failed'
ERR_DISK = 'storage_disk_unavailable'
ERR_PERMISSION = 'storage_permission_denied'
ERR_IO = 'storage_io_error'

_DISK_ERRNOS = {getattr(errno, name) for name in ('ENOENT', 'ENODEV', 'ENXIO', 'EROFS', 'ENOSPC', 'EIO', 'ESTALE') if hasattr(errno, name)}


def classify_os_error(exc):
    """Map an OSError to a safe code without leaking its path/message."""
    if isinstance(exc, PermissionError) or exc.errno in (errno.EACCES, errno.EPERM):
        return ERR_PERMISSION
    if exc.errno in _DISK_ERRNOS:
        return ERR_DISK
    return ERR_IO


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required('type'):'weather_router/storage',
    vol.Optional('action',default='status'):vol.In(('status','configure','clear','reload','clear_and_reload','prepare_rollback')),
    vol.Optional('product'):str,
    vol.Optional('confirm'):bool,
    vol.Optional('max_mib'):vol.All(vol.Coerce(int),vol.Range(min=256,max=2048)),
    vol.Optional('retention_hours'):int,
    vol.Optional('weight'):vol.In((1,2,4,8)),
    vol.Optional('priority_mode'):vol.In(('auto','manual')),
})
@websocket_api.async_response
async def ws_storage(hass,connection,msg):
    entries = hass.config_entries.async_entries(DOMAIN)
    action = msg.get('action', 'status')
    try:
        if not entries:
            raise StorageError('not_configured')
        result = await storage_action(hass,entries[0],msg)
    except StorageError as exc:
        code = str(exc)
        connection.send_error(msg['id'],code,code)
        return
    except OSError as exc:
        code = classify_os_error(exc)
        _LOGGER.exception('WeatherRouter storage %s failed (%s)', action, code)
        connection.send_error(msg['id'],code,code)
        return
    except Exception:  # noqa: BLE001 - logged with traceback, safe code to UI
        # Not suppressed: full traceback goes to the HA log; the browser only
        # receives a stable code instead of HA's opaque unknown_error.
        _LOGGER.exception('WeatherRouter storage %s failed unexpectedly', action)
        connection.send_error(msg['id'],ERR_READ_FAILED if action == 'status' else 'storage_action_failed',
                              'storage_internal_error')
        return
    connection.send_result(msg['id'],result)


def async_register(hass):
    websocket_api.async_register_command(hass,ws_storage)
