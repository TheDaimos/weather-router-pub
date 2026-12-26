"""One hourly national SWSMOS original, shared by two existing preferences."""
import asyncio
from datetime import datetime, timezone
from functools import partial
import re
from time import time
from aiohttp import ClientConnectionError, ClientResponseError

from .dwd_core.preferences import normalize_selections, SELECTION_KEY
from .dwd_core.swsmos import MAX_COMPRESSED, RUN_FILE, validate_forecast_file, station_forecast, iter_forecasts
from .storage_pool import ProductPolicy, StorageError

KEY='dwd/road_weather_forecast'
BASE='https://opendata.dwd.de/weather/local_forecasts/swsmos/'


def swsmos_authorized(options):
    selected=normalize_selections(options.get(SELECTION_KEY))
    return (options.get('router_enabled') is True
        and 'dwd' in options.get('enabled_providers',())
        and 'weather' in options.get('enabled_domains',())
        and (selected['road_condition_forecast'] or selected['road_temperature_forecast']))


def register_swsmos(pool,*,enabled=lambda:True):
    # Measured 2026-12-15: 2,102,839 compressed bytes/run, hourly publication.
    # 24 h is a desired retention, never a guaranteed partition or minimum.
    pool.register(ProductPolicy('dwd','road_weather_forecast','SWSMOS · Fahrbahnprognosen',
        validate_forecast_file,MAX_COMPRESSED,retention_hours=24,
        retention_allowed_hours=(24,48,72),protected_generations=2,
        supports_refresh=True,enabled=enabled,
        # Current = last successful hourly check confirmed the newest published run
        # (≤ 90 min ago) AND that run is at most 6 h old. Older data is never 'current'.
        freshness_mode='latest_available',freshness_seconds=5400,max_data_age_seconds=6*3600,
        history_time_field='model_run_timestamp',freshness_time_field='model_run_timestamp',time_axis_label='Modelllauf',
        record_validator=validate_model_metadata,expected_interval_seconds=3600,
        info={'kind':'Prognose (Modell)',
              'meaning':'DWD-SWSMOS-Fahrbahnprognosen (Straßenzustand und Fahrbahntemperatur).',
              'stores':'Komplette Modellläufe als Originaldatei mit Modelllaufzeit.',
              'why':'Glätte- und Straßenwetterprognosen ohne erneuten Download je Anfrage.',
              'retention_note':'Ein neuer Lauf nur bei geänderter Datei; Prüfung höchstens stündlich. Prognosen sind keine Messwerte.'}))


def validate_model_metadata(path,metadata):
    iterator=iter_forecasts(path)
    try:first=next(iterator)
    finally:iterator.close()
    return metadata.get('model_run_timestamp')==datetime.fromisoformat(first['model_run_at']).timestamp()


async def async_refresh_swsmos(hass,entry,*,force=False):
    if not swsmos_authorized(dict(entry.options)):
        return {'status':'disabled'}
    pool=hass.data.get('weather_router',{}).get('storage_pool')
    if pool is None or KEY not in pool.policies:
        return {'status':'not_available'}
    runtime=entry.runtime_data
    task=getattr(runtime,'dwd_swsmos_disk_task',None)
    if task is not None and not task.done():
        return await asyncio.shield(task)
    async def run():
        token=None
        try:
            rows=await hass.async_add_executor_job(pool.generations,KEY)
            checks=pool.state['checks'].get(KEY) or []
            if not force and checks and 0<=time()-checks[-1][0]<3600:
                return {'status':'cache_hit','cached':True}
            if getattr(hass,'is_running',True) is False:
                return {'status':'temporarily_unavailable','reason':'home_assistant_starting','cached':False}
            from homeassistant.helpers.aiohttp_client import async_get_clientsession
            from .diagnostic_center import observed_clientsession
            session=observed_clientsession(hass,'dwd',async_get_clientsession(hass))
            from hashlib import sha256
            network_digest=sha256()
            async def download(url,maximum,*,spool=None):
                raw=bytearray();received=0
                async with session.get(url,timeout=30,allow_redirects=False,auto_decompress=False,headers={'Accept-Encoding':'identity','User-Agent':'WeatherRouter/1.0 (+https://github.com/TheDaimos/weather-router-pub)'})as response:
                    response.raise_for_status()
                    if getattr(response,'headers',{}).get('Content-Encoding','identity')!='identity':
                        raise StorageError('swsmos_content_encoding')
                    async for chunk in response.content.iter_chunked(65536):
                        received+=len(chunk)
                        if received>maximum:
                            raise StorageError('swsmos_download_limit')
                        if spool is None:raw.extend(chunk)
                        else:
                            network_digest.update(chunk)
                            await hass.async_add_executor_job(pool.append,spool,chunk)
                return raw if spool is None else received
            listing=(await download(BASE,1024*1024)).decode('utf-8')
            names=sorted(set(re.findall(r'href="(swsmos_20[0-9]{12}_opendata\.csv\.bz2)"',listing)))
            if not names:
                raise StorageError('swsmos_no_run')
            name=names[-1]
            model_run=datetime.strptime(RUN_FILE.fullmatch(name).group(1),'%Y%m%d%H%M%S').replace(tzinfo=timezone.utc)
            if model_run.timestamp()>time()+300:
                raise StorageError('swsmos_future_run')
            token=await hass.async_add_executor_job(pool.begin,KEY,MAX_COMPRESSED)
            received=await download(BASE+name,MAX_COMPRESSED,spool=token)
            duplicate=bool(rows and rows[-1]['sha256']==network_digest.hexdigest())
            if duplicate:
                duplicate=await hass.async_add_executor_job(pool.verify_generation,rows[-1]['generation'])
            if duplicate:
                await hass.async_add_executor_job(pool.abort,token)
                token=None
                await hass.async_add_executor_job(pool.checked,KEY,rows[-1]['generation'])
                return {'status':'unchanged','cached':True,'generation':rows[-1]['generation']}
            await hass.async_add_executor_job(pool.shrink_reservation,token,received)
            row=await hass.async_add_executor_job(partial(pool.commit,token,None,expected_sha256=network_digest.hexdigest(),
                metadata={'model_run_at':model_run.isoformat(),'model_run_timestamp':model_run.timestamp(),
                    'source_file':name,'ingested_at':time()},
                authorized=lambda:swsmos_authorized(dict(entry.options)),
                validate=lambda path:next(iter_forecasts(path))['model_run_at']==model_run.isoformat()))
            token=None
            await hass.async_add_executor_job(pool.checked,KEY,row['generation'])
            await hass.async_add_executor_job(pool.cleanup)
            return {'status':'ready','cached':True,'generation':row['generation']}
        except asyncio.CancelledError:
            raise
        except TimeoutError:
            return {'status':'temporarily_unavailable','reason':'timeout','cached':False}
        except ClientConnectionError:
            return {'status':'temporarily_unavailable','reason':'network_error','cached':False}
        except ClientResponseError as exc:
            return {'status':'temporarily_unavailable'if exc.status==429 or exc.status>=500 else'source_error',
                'reason':'http_error','cached':False}
        except Exception as exc:
            return {'status':'source_error','cached':False,
                'reason':str(exc) if isinstance(exc,StorageError) else 'swsmos_download_or_validation_failed'}
        finally:
            if token is not None:
                await hass.async_add_executor_job(pool.abort,token)
    runtime.dwd_swsmos_disk_task=asyncio.create_task(run(),name='weather_router_swsmos')
    result=await asyncio.shield(runtime.dwd_swsmos_disk_task)
    from .dwd_core.category_health import record_observation
    healthy=result.get('status') in ('ready','unchanged','cache_hit')
    latest=await hass.async_add_executor_job(pool.generations,KEY)
    # Same rule as the storage policy: a successful check confirmed the newest
    # published run; it is only outdated beyond the 6 h ceiling (no new runs).
    stale=bool(latest) and not 0<=time()-latest[-1]['metadata']['model_run_timestamp']<=6*3600
    if result.get('status')!='cache_hit':
        pool.source_observation(KEY,('stale'if stale else'ready')if healthy else result.get('status','source_error'),
            ('data_outdated'if stale else'none')if healthy else
            result.get('reason')if result.get('reason')in('timeout','network_error','http_error')else'invalid_payload')
    await hass.async_add_executor_job(pool.flush_state)  # survive restarts
    for product in ('road_condition_forecast','road_temperature_forecast'):
        record_observation(runtime.dwd_product_health,product,{
            'status':('stale' if stale else 'ready') if healthy else result.get('status','source_error'),
            'reason':('data_outdated' if stale else 'none') if healthy else
                result.get('reason') if result.get('reason') in ('timeout','network_error','http_error') else 'invalid_payload'})
    return result


def read_station(pool,station_id,*,options,generation=None):
    if not swsmos_authorized(options):
        return {'status':'disabled','records':[]}
    rows=pool.generations(KEY)
    record=next((r for r in rows if r['generation']==generation),None)if generation else rows[-1]if rows else None
    if record is None:
        return {'status':'unknown','records':[]}
    with pool.read(record['generation'])as path:
        result=station_forecast(path,station_id)
    chosen=normalize_selections(options.get(SELECTION_KEY))
    for row in result['records']:
        if not chosen['road_condition_forecast']:
            row.pop('road_condition_code',None);row.pop('road_condition_forecast',None)
        if not chosen['road_temperature_forecast']:
            row.pop('road_surface_temperature',None);row.pop('temperature_unit',None)
    result['generation']=record['generation']
    result['historical_run']=generation is not None
    model_at=datetime.fromisoformat(result['records'][0]['model_run_at']).timestamp()if result['records']else record['captured_at']
    result['source_stale']=not 0<=time()-model_at<=7200
    return result


def point_forecast(pool, latitude, longitude, *, options):
    """Existing SWSMOS original -> nearest station, in one bounded stream.

    Executor-only. No second persistent cache and no observation substitution.
    Both products are read together; per-product permission is applied by caller.
    """
    from .dwd_core.station_data import distance
    if not swsmos_authorized(options):
        return dict(available=False,unavailable_code="temporarily_unavailable",reason="product_disabled")
    rows = pool.generations(KEY)
    if not rows:
        return dict(available=False,unavailable_code="temporarily_unavailable",reason="no_cached_run")
    original = rows[-1]
    model_at = original["metadata"]["model_run_timestamp"]
    if not 0 <= time()-model_at <= 6*3600:
        return dict(available=False,unavailable_code="temporarily_unavailable",reason="stale_source_data")
    nearest, station, records = 75.0, None, []
    previous = None
    keep = False
    with pool.read(original["generation"]) as path:
        for item in iter_forecasts(path):
            if item["station_id"] != previous:
                previous = item["station_id"]
                location = dict(station_id=previous,latitude=item["latitude"],longitude=item["longitude"])
                km = distance(latitude,longitude,location)
                keep = km < nearest
                if keep:
                    nearest, station, records = km, location, []
            if keep and len(records) < 192:
                records.append(item)
    if station is None:
        return dict(available=False,coverage_status="outside_coverage",reason="no_nearby_station")
    now = datetime.now(timezone.utc)
    future = [row for row in records if datetime.fromisoformat(row["forecast_valid_at"]) >= now]
    return dict(available=bool(future),unavailable_code="temporarily_unavailable",reason="none" if future else "missing_or_expired_parameter",
                station=station,distance_km=round(nearest,3),records=future,generation=original["generation"],
                data_time=datetime.fromtimestamp(model_at,timezone.utc).isoformat(),
                source_url=BASE+original["metadata"]["source_file"],source_kind="forecast",
                source_age_seconds=time()-model_at,attribution="Deutscher Wetterdienst (DWD)")
