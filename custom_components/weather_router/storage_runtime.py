"""HA host integration for the internal storage registry, not a Consumer API."""
import asyncio
from functools import partial
from pathlib import Path

from .const import DOMAIN
from .storage_pool import StoragePool, StorageError
from .storage_opera import register_opera, PooledOperaRing
from .storage_cap import register_cap, CAP

MAX_OPTION = 'weather_router_disk_cache_max_mib'


def legacy_opera_fallback(config_dir, location=None):
    """Preserve the independent OPERA ring if optional pool setup fails.

    No pool status is published; its existing 256 MiB bound remains in force.
    Successfully migrated originals stay untouched in the persistent pool and
    become visible again after its settings/integrity issue has been repaired.
    1.0.5.3: the ring lives below the backup-excluded data root only. If its own
    migration failed, no ring is opened (never a fresh one over pending data,
    never a backup-relevant path).
    """
    from .opera_ring_buffer import OperaRingBuffer
    from .storage_paths import data_path, ensure_backup_excluded
    items=(location or {}).get('items') if isinstance(location,dict) else None
    if not isinstance(items,dict) or items.get('opera_ring',{}).get('status')=='error':
        raise StorageError('storage_migration_failed')
    ring=OperaRingBuffer(ensure_backup_excluded(config_dir,data_path(config_dir,'opera_ring')))
    recovery=ring.recover()
    recovery['storage_status']='global_pool_unavailable_legacy_only'
    return ring,recovery


def build_storage(root, legacy, max_mib, products=None, *, config_dir=None):
    if config_dir is not None:
        # Architecture rule: data roots must be below <config>/.cache/weather_router.
        from .storage_paths import ensure_backup_excluded, BackupRelevantPathError
        try:
            root=ensure_backup_excluded(config_dir,root);legacy=ensure_backup_excluded(config_dir,legacy)
        except BackupRelevantPathError as exc:
            raise StorageError('backup_relevant_path_forbidden') from exc
    pool = StoragePool(Path(root),max_mib=max_mib)
    register_opera(pool)
    from .storage_delivery import register_delivery
    register_delivery(pool)
    register_cap(pool)
    from .storage_swsmos import register_swsmos
    register_swsmos(pool)
    from .storage_hydrology import register_hydrology
    register_hydrology(pool)
    from .storage_dwd_points import register_points
    register_points(pool)
    pool.recover()
    if products is not None:
        if not isinstance(products,dict):
            raise StorageError('invalid_product_options')
        validated={}
        for product,settings in products.items():
            policy=pool.policies.get(product)
            if policy is None or not isinstance(settings,dict) or set(settings)-{'retention_hours','weight','priority_mode'}:
                raise StorageError('invalid_product_options')
            if (settings.get('retention_hours') not in policy.retention_allowed_hours
                    or settings.get('weight') not in (1,2,4,8)
                    or settings.get('priority_mode') not in ('auto','manual')):
                raise StorageError('invalid_product_options')
            validated[product]=dict(settings)
        # ConfigEntry is canonical. Restoring settings never clears originals or
        # writes quota-unaccounted files before the legacy namespace is adopted.
        pool.state['products']=validated
    ring = PooledOperaRing(Path(legacy),pool)
    try:
        recovery = ring.recover()
    except StorageError as exc:
        if str(exc) != 'migration_headroom_required':
            raise
        # All verified legacy and imported originals remain readable. Do not
        # replace a capacity problem with a disabled existing OPERA data path.
        pool.degraded.add('pending_migration_headroom')
        recovery = {'status':'pending_migration_headroom','originals':ring.list_frames()}
    return pool,ring,recovery


async def backup_classification(hass):
    """Classify whether HA backups exclude the data root; never guesses 'excluded'."""
    from .storage_paths import classify_backup
    try:
        from homeassistant.helpers.hassio import is_hassio
        hassio=is_hassio(hass)
    except Exception:  # noqa: BLE001 - optional helper across HA versions
        hassio=False
    try:
        if hassio:
            from homeassistant.components.hassio import get_supervisor_info
            info=get_supervisor_info(hass) or {}
            return classify_backup(hassio=True,supervisor_version=info.get('version'))
        from homeassistant.components.backup.const import EXCLUDE_FROM_BACKUP
        return classify_backup(core_excludes=list(EXCLUDE_FROM_BACKUP))
    except Exception:  # noqa: BLE001
        return classify_backup(hassio=hassio)


async def setup_storage(hass, entry):
    from .storage_migration import prepare_location
    from .storage_paths import data_path
    config_dir=hass.config.config_dir
    data=hass.data.setdefault(DOMAIN,{})
    data['storage_backup']=await backup_classification(hass)
    data['storage_location']=None
    try:
        location=await hass.async_add_executor_job(prepare_location,config_dir)
    except (OSError,ValueError) as exc:
        code=str(exc) if isinstance(exc,ValueError) and str(exc).replace('_','').isalpha() else 'migration_io_error'
        data['storage_location']={'origin':'unknown','items':{'pool':{'status':'error','reason':code}}}
        raise
    data['storage_location']=location
    if any(location['items'][name].get('status')=='error' for name in ('pool','opera_ring')):
        # Pending/unverified data stays where it is; no empty pool is created over it.
        raise StorageError('storage_migration_failed')
    pool,ring,recovery = await hass.async_add_executor_job(partial(build_storage,
        data_path(config_dir,'pool'),data_path(config_dir,'opera_ring'),
        entry.options.get(MAX_OPTION,256),entry.options.get('weather_router_storage_products_v1'),
        config_dir=config_dir))
    from dataclasses import replace
    from .dwd_cap_background import cap_authorized
    from .opera_config import service_allowed
    from .storage_opera import RATE
    from .storage_controls import opera_source_health
    from .storage_swsmos import KEY as SWSMOS, swsmos_authorized
    pool.policies[SWSMOS] = replace(pool.policies[SWSMOS], enabled=lambda:swsmos_authorized(dict(entry.options)))
    pool.policies[CAP] = replace(pool.policies[CAP], enabled=lambda:cap_authorized(dict(entry.options)))
    pool.policies[RATE] = replace(pool.policies[RATE], enabled=lambda:(
        entry.options.get('router_enabled') is True
        and 'opera' in entry.options.get('enabled_providers',())
        and service_allowed(entry.options,'RATE')),
        refresh_allowed=lambda:bool(hass.data.get(DOMAIN,{}).get('opera_ring_buffer',{}).get('monitor')
            and hass.data[DOMAIN]['opera_ring_buffer']['monitor'].enabled),
        source_health_reader=lambda:opera_source_health(hass))
    delivery=hass.data.get(DOMAIN,{}).get('opera_rate_delivery',{}).get('delivery')
    if delivery is not None:
        from .storage_delivery import bind_delivery
        await hass.async_add_executor_job(bind_delivery,delivery,pool)
    hass.data.setdefault(DOMAIN,{})['storage_pool'] = pool
    hass.data[DOMAIN]['storage_actions_lock'] = asyncio.Lock()
    from .storage_controls import source_control,opera_control
    from .dwd_cap_background import async_refresh_cap_snapshot
    from .storage_swsmos import async_refresh_swsmos
    hass.data[DOMAIN]['storage_controllers'] = {
        CAP:source_control(CAP,cap_authorized,async_refresh_cap_snapshot,'dwd_cap_disk_task',invalidate='official_warnings',health_products=('official_warnings',)),
        SWSMOS:source_control(SWSMOS,swsmos_authorized,async_refresh_swsmos,'dwd_swsmos_disk_task',health_products=('road_condition_forecast','road_temperature_forecast')),
        RATE:opera_control,
    }
    from .storage_dwd_points import bind_points
    bind_points(hass,entry,pool)
    return ring,recovery


def pool_absent_reason(hass, entry):
    """Explain a missing pool without guessing or inventing status values."""
    location = hass.data.get(DOMAIN,{}).get('storage_location')
    if isinstance(location,dict) and location.get('origin')=='rollback_prepared':
        return 'storage_rollback_prepared'
    if isinstance(location,dict) and any(row.get('status')=='error' for row in location.get('items',{}).values()
                                         if isinstance(row,dict)):
        return 'storage_migration_failed'
    ring = hass.data.get(DOMAIN,{}).get('opera_ring_buffer',{})
    recovery = ring.get('recovery') if isinstance(ring,dict) else None
    if isinstance(recovery,dict) and recovery.get('storage_status')=='global_pool_unavailable_legacy_only':
        # setup_storage failed; OPERA runs on its old bounded store (logged at setup).
        return 'storage_pool_unavailable'
    state = getattr(getattr(entry,'state',None),'name',None)
    if state in ('SETUP_IN_PROGRESS','NOT_LOADED','SETUP_RETRY'):
        return 'storage_initializing'
    return 'storage_unavailable'


async def async_prepare_rollback(hass):
    """Operator action before a DRA rollback to <=1.0.5.2 (documented, never automatic)."""
    from .storage_migration import prepare_legacy_rollback
    data=hass.data.setdefault(DOMAIN,{})
    source=data.pop('dwd_point_sources',None)
    if source is not None:
        await source.close()
    ring_state=data.get('opera_ring_buffer',{})
    monitor=ring_state.get('monitor')
    if monitor is not None:
        monitor.enabled=False
        await monitor.stop()
    stage=data.get('opera_rate_delivery',{})
    if stage:
        stage['enabled']=False
    pool=data.pop('storage_pool',None)
    if pool is not None:
        await hass.async_add_executor_job(pool.close)
    ring_state['store']=None
    data['storage_location']={'origin':'rollback_prepared','items':{}}
    report=await hass.async_add_executor_job(prepare_legacy_rollback,hass.config.config_dir)
    data['storage_location']['rollback']=report
    return {'status':'rollback_prepared','items':report}


async def storage_action(hass, entry, msg):
    if msg.get('action')=='prepare_rollback':
        if msg.get('confirm') is not True:
            raise StorageError('confirmation_required')
        async with hass.data.setdefault(DOMAIN,{}).setdefault('storage_actions_lock',asyncio.Lock()):
            return await async_prepare_rollback(hass)
    pool = hass.data.get(DOMAIN,{}).get('storage_pool')
    if pool is None:
        raise StorageError(pool_absent_reason(hass, entry))
    if msg['action']=='status':
        result = await hass.async_add_executor_job(pool.snapshot)
        result['location'] = await hass.async_add_executor_job(location_view,hass.config.config_dir,
            hass.data[DOMAIN].get('storage_location'),hass.data[DOMAIN].get('storage_backup'))
        from .storage_info import provider_view
        result['providers'] = provider_view(result['products'])
        return result
    async with hass.data[DOMAIN]['storage_actions_lock']:
        if msg['action']=='configure':
            kwargs={key:msg[key] for key in ('max_mib','product','retention_hours','weight','priority_mode') if key in msg}
            if 'product' in kwargs:
                policy=pool.policies.get(kwargs['product'])
                allowed=pool._controls(policy,True) if policy is not None else []
                if (('retention_hours' in kwargs and 'retention' not in allowed)
                        or (('weight' in kwargs or 'priority_mode' in kwargs) and 'priority' not in allowed)):
                    raise StorageError('control_not_supported')
            result = await hass.async_add_executor_job(partial(pool.configure,**kwargs))
            if 'pending_migration_headroom' in pool.degraded:
                ring = hass.data[DOMAIN].get('opera_ring_buffer',{}).get('store')
                if ring is not None:
                    try:
                        await hass.async_add_executor_job(ring.recover)
                        pool.degraded.discard('pending_migration_headroom')
                        result = await hass.async_add_executor_job(pool.snapshot)
                    except StorageError:
                        pass
            # ConfigEntry is canonical for global limit; unrelated options survive.
            persisted={**entry.options,'weather_router_storage_products_v1':{
                key:dict(value) for key,value in pool.state['products'].items()}}
            if 'max_mib' in kwargs:
                persisted[MAX_OPTION]=kwargs['max_mib']
            hass.config_entries.async_update_entry(entry,options=persisted)
            return result
        key = msg.get('product')
        if key not in pool.policies or not pool.policies[key].available:
            raise StorageError('product_unavailable')
        action = msg['action']
        allowed = pool._controls(pool.policies[key],True)
        if action in ('clear','clear_and_reload') and 'clear' not in allowed:
            # e.g. immutable delivery copies: never deletable via the UI/WebSocket.
            # Reload stays governed by the registered source controller below.
            raise StorageError('control_not_supported')
        if action in ('clear','clear_and_reload') and msg.get('confirm') is not True:
            raise StorageError('confirmation_required')
        if action in ('reload','clear_and_reload'):
            from time import monotonic
            attempts=hass.data[DOMAIN].setdefault('storage_admin_attempts',{})
            previous=attempts.get(key)
            if previous is not None and monotonic()-previous<5:
                raise StorageError('source_cooldown')
            attempts[key]=monotonic()
        before = await hass.async_add_executor_job(pool.snapshot)
        cleared = None
        refresh = None
        controller=hass.data[DOMAIN].get('storage_controllers',{}).get(key)
        if controller is not None:
            cleared,refresh=await controller(hass,entry,pool,action)
        elif action=='clear':
            cleared=await hass.async_add_executor_job(partial(pool.clear,key,confirmed=True))
        else:
            raise StorageError('refresh_not_supported')
        after = await hass.async_add_executor_job(pool.snapshot)
        # A completed check is not a successful source download/store.
        return {'before_bytes':before['used_bytes'],'after_bytes':after['used_bytes'],
                'cleared':cleared,'refresh':refresh,'storage':after}


_SAFE_ITEM_KEYS = ('status','reason','mode','files','bytes','moved_files','identical_removed','conflicting_files')


def location_view(config_dir, location, backup):
    """Frontend-safe storage location and backup state (no host paths)."""
    from .storage_migration import legacy_residue
    from .storage_paths import data_root, data_path, display_path
    items={}
    for name,row in ((location or {}).get('items') or {}).items():
        if isinstance(row,dict):
            items[name]={k:row[k] for k in _SAFE_ITEM_KEYS if k in row and isinstance(row[k],(str,int,float))}
    root=data_root(config_dir)
    backup=dict(backup) if isinstance(backup,dict) else {'status':'unknown','basis':'not_checked'}
    residue=legacy_residue(config_dir)
    failed=[n for n,r in items.items() if r.get('status')=='error']
    # Never report 'excluded' while data still sits in a backup-relevant path.
    effective=backup.get('status')
    if (residue>0 or failed) and effective=='excluded':
        effective='partially_included'
    return {'data_root':display_path(config_dir,root),'pool_path':display_path(config_dir,data_path(config_dir,'pool')),
            'backup':backup,'backup_effective':effective,'migration_failed':failed,
            'restart_persistent':True,
            'origin':(location or {}).get('origin','unknown'),'migration':items,
            'legacy_residue_bytes':residue,
            'review_pending':(root/'restored-legacy').is_dir() and any((root/'restored-legacy').iterdir())}


def dwd_validity_dir(hass):
    """DWD validity-mask cache below the excluded data root, or None if its
    migration failed (masks are optional: a missing mask grants nothing)."""
    from .storage_paths import data_path
    location=hass.data.get(DOMAIN,{}).get('storage_location')
    if not isinstance(location,dict) or location.get('origin')=='rollback_prepared':
        return None
    if location.get('items',{}).get('dwd_validity',{}).get('status')=='error':
        return None
    return str(data_path(hass.config.config_dir,'dwd_validity'))
