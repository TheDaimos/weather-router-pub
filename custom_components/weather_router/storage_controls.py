"""Registered source-owned admin operations, independent of global pool policy."""
import asyncio
from functools import partial
from .storage_pool import StorageError


def opera_source_health(hass):
    monitor=hass.data.get('weather_router',{}).get('opera_ring_buffer',{}).get('monitor')
    if monitor is None:return {'status':'not_checked'}
    if not monitor.enabled:return {'status':'disabled'}
    if monitor.last_error_code:return {'status':'source_error','reason':monitor.last_error_code}
    return {'status':'ready'if monitor.last_check else'not_checked'}


def source_control(key,authorized,refresh,task_field,*,invalidate=None,health_products=()):
    async def control(hass,entry,pool,action):
        if action in ('reload','clear_and_reload') and not authorized(dict(entry.options)):
            raise StorageError('reload_not_authorized')
        task=getattr(entry.runtime_data,task_field,None)
        if task and not task.done():
            await asyncio.shield(task)
        cleared=None;result=None
        if action in ('clear','clear_and_reload'):
            cleared=await hass.async_add_executor_job(partial(pool.clear,key,confirmed=True))
            pool.source_observation(key,'not_checked','never_checked')
            await hass.async_add_executor_job(pool.flush_state)
            if invalidate:
                entry.runtime_data.dwd_product_buffer.invalidate(invalidate)
            from .dwd_core.category_health import record_observation
            for product in health_products:
                record_observation(entry.runtime_data.dwd_product_health,product,{'status':'not_checked','reason':'never_checked'})
        if action in ('reload','clear_and_reload'):
            result=await refresh(hass,entry,force=True)
        return cleared,result
    return control


async def opera_control(hass,entry,pool,action):
    from .storage_opera import RATE
    state=hass.data['weather_router'].get('opera_ring_buffer',{})
    monitor=state.get('monitor')
    if action in ('reload','clear_and_reload') and (monitor is None or not monitor.enabled or not monitor._rate_allowed()):
        raise StorageError('reload_not_authorized')
    previous_enabled = monitor.enabled if monitor else False
    if monitor:
        monitor.enabled = False
        await monitor.stop()
    cleared=None;result=None
    try:
        async def clear_owned():
            nonlocal cleared
            if action in ('clear','clear_and_reload'):
                ring=state.get('store')
                before=await hass.async_add_executor_job(pool.snapshot)
                count=await hass.async_add_executor_job(partial(ring.clear,confirmed=True))
                after=await hass.async_add_executor_job(pool.snapshot)
                cleared={'cleared_files':count,'freed_bytes':max(0,before['used_bytes']-after['used_bytes'])}
                stage=hass.data['weather_router'].get('opera_rate_delivery',{})
                if stage.get('delivery')is not None:
                    await hass.async_add_executor_job(stage['delivery'].reset)
                bridge=state.get('rate_bridge')
                if bridge is not None:bridge.last_stamp=None
        if monitor:
            async with monitor._lock:
                await clear_owned()
        else:
            await clear_owned()
        if monitor:
            monitor.enabled = previous_enabled
        if action in ('reload','clear_and_reload'):
            result=await monitor.check_once()
    finally:
        if monitor:
            monitor.enabled = previous_enabled
            if previous_enabled:
                await monitor.start()
    return cleared,result
