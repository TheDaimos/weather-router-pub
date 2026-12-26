"""DWD station originals in the existing global pool; bounded, demand-driven I/O.

No startup download, private request coordinates on disk, or independent cache.
Product locks isolate these sources from CAP/SWSMOS, OPERA and other providers.
"""
from __future__ import annotations

import asyncio
from collections import OrderedDict
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from functools import partial
from hashlib import sha256
from math import isfinite
import re
from time import monotonic, time

from .const import DOMAIN
from .dwd_core.preferences import SELECTION_KEY, normalize_selections
from .dwd_core.station_data import (CDC_GROUPS, cdc_catalogue, cdc_observations,
                                    archive_member, decode_text, distance, mos_catalogue, mos_forecast)
from .dwd_core.road_bufr import road_observations
from .storage_pool import ProductPolicy, StorageError

CDC = "station_observations"
MOS = "point_forecast"
ROAD = "road_surface_observation"
CAT = "station_catalogues"
BASE = "https://opendata.dwd.de/"
CDC_BASE = BASE+"climate_environment/CDC/observations_germany/climate/10_minutes/"
# Catalogue abbreviations are NOT the case-sensitive archive product names.
CDC_ARCHIVES = {"air_temperature":"TU", "wind":"wind",
                "extreme_wind":"extrema_wind", "precipitation":"nieder", "solar":"SOLAR"}


def cdc_url(group, sid):
    return CDC_BASE+group+"/now/10minutenwerte_"+CDC_ARCHIVES[group]+"_"+sid+"_now.zip"


MOS_CATALOGUE = "https://www.dwd.de/DE/leistungen/met_verfahren_mosmix/mosmix_stationskatalog.cfg?view=nasPublication&nn=16102"
ROAD_BASE = BASE+"weather/weather_reports/road_weather_stations/"
LIMIT = 1024*1024
# WR-DWD-006: CDC "now" files carry a 10-minute measuring grid; the publication
# delay of DWD is not guaranteed. Actively used CDC stations are therefore checked
# every 15 min (target, no promised latency) by the existing 5-min tick; identical
# originals are deduplicated by SHA-256. MAX_AGE (fresh/stale) is unchanged.
CADENCE = {CDC:900, MOS:3600, ROAD:900, CAT:86400}
MAX_AGE = {CDC:3*3600, MOS:12*3600, ROAD:90*60, CAT:7*86400}
# Storage-pool history continuity keeps the previously accepted intervals, so the
# shorter CDC check cadence cannot mark existing history as incomplete.
HISTORY_INTERVAL = {CDC:3600, MOS:3600, ROAD:900, CAT:86400}
# After a failed CDC check the next periodic attempt waits one cadence (backoff);
# forced/manual refreshes are unaffected.
FAILURE_RETRY = {CDC:900}


def failure_reason(exc):
    from aiohttp import ClientResponseError, ClientConnectionError
    if isinstance(exc,StorageError) and str(exc) in ("timeout","network_error","http_error","invalid_payload"):
        return str(exc)
    return "timeout" if isinstance(exc,TimeoutError) else "network_error" if isinstance(exc,ClientConnectionError) else "http_error" if isinstance(exc,ClientResponseError) else "invalid_payload"


def key(product):
    return "dwd/"+product


def authorized(options, product):
    return (options.get("router_enabled") is True
            and "weather" in options.get("enabled_domains", ())
            and "dwd" in options.get("enabled_providers", ())
            and normalize_selections(options.get(SELECTION_KEY)).get(product) is True)


def parse(product, raw, group):
    if product == CDC:
        return cdc_observations(raw, group.split(":")[1])
    if product == MOS:
        return mos_forecast(raw, group)
    if product == ROAD:
        return road_observations(raw)
    if product == CAT:
        return mos_catalogue(raw) if group == "mosmix" else cdc_catalogue(raw)
    raise ValueError("unknown_dwd_product")


def validate_original(product, path):
    raw = path.read_bytes()
    if not raw or len(raw) > (2*LIMIT if product == CAT else LIMIT):
        return False
    if product == CDC:
        header = decode_text(archive_member(raw,suffix=".txt")).splitlines()[0]
        return "STATIONS_ID" in header and "MESS_DATUM" in header
    if product == MOS:
        xml = archive_member(raw,suffix=".kml",maximum=2*LIMIT)
        return b"\x00" not in xml and not re.search(br"<!\s*(DOCTYPE|ENTITY)\b",xml,re.I)
    if product == ROAD:
        return road_observations(raw,header_only=True)
    return bool(mos_catalogue(raw) if raw.startswith(b"ID ") else cdc_catalogue(raw))


def validate_record(product, path, metadata):
    """Recovered source URLs cannot become arbitrary refresh/SSRF targets."""
    group, url = metadata.get("record_key"), metadata.get("source_url")
    if not isinstance(group,str) or not isinstance(url,str):
        return False
    # Full source parsing is mandatory before admission. Recovery validates the
    # immutable receipt + entire original SHA, not thousands of derived fields.
    # A direct/internal commit without this receipt is rejected, not trusted.
    if path is not None and product != CAT:
        if (metadata.get("full_validation") != "dwd.station.original.v1"
                or metadata.get("full_validation_sha256") != sha256(path.read_bytes()).hexdigest()):
            return False
    if product == CAT:
        return url == (MOS_CATALOGUE if group == "mosmix" else
            CDC_BASE+group+"/now/zehn_now_"+CDC_GROUPS[group]+"_Beschreibung_Stationen.txt") if group in (*CDC_GROUPS,"mosmix") else False
    if product == MOS:
        return bool(re.fullmatch(r"[A-Z0-9]{1,5}",group)) and url == BASE+"weather/local_forecasts/mos/MOSMIX_L/single_stations/"+group+"/kml/MOSMIX_L_LATEST_"+group+".kmz"
    if product == CDC:
        parts = group.split(":")
        return (len(parts) == 2 and parts[0] in CDC_GROUPS and bool(re.fullmatch(r"[0-9]{5}",parts[1]))
            and (url == cdc_url(parts[0],parts[1]) or
                 # Preserve previously admitted originals during recovery. New
                 # downloads/refreshes always use the corrected official name.
                 path is not None and url == CDC_BASE+parts[0]+"/now/10minutenwerte_"+CDC_GROUPS[parts[0]].upper()+"_"+parts[1]+"_now.zip"))
    return bool(re.fullmatch(re.escape(ROAD_BASE)+r"[A-Z]{2}/swis2-[A-Za-z0-9_-]{1,100}_LATEST-[A-Za-z0-9_-]{1,60}bin",url))


def register_points(pool):
    details = {
        CDC:"10-Minuten-Messungen aus kleinen Stations-ZIP-Dateien: Temperatur, Feuchte, Taupunkt, Stationsdruck, Wind, Böen, Niederschlag und Sonnenschein (SD_10 in Stunden). QN bleibt erhalten; now ist vorläufig.",
        MOS:"MOSMIX L je Station als KMZ: Ausgabezeit, Referenzmodelle und stündliche Gültigkeiten getrennt. Kein bundesweiter Massendownload. Vorhersagehorizont ist nicht gleich Aufbewahrungszeit.",
        ROAD:"Regionale originale SWIS-BUFR-Messungen mit Sensor- und Qualitätskontext. Strikt getrennt von SWSMOS. Fehlende/unbekannte Werte bleiben fehlend; keine eigene Glätteableitung.",
        CAT:"Amtliche Stationsmetadaten, täglich geprüft und im selben Pool abgerechnet. MOSMIX-Katalogkoordinaten sind Grad/Minuten; ungültige Zeilen werden ausgeschlossen.",
    }
    for product, label, retention in (
        (CDC,"DWD · CDC-Messungen",24), (MOS,"DWD · MOSMIX",48),
        (ROAD,"Straßenmessstellen · GMA/BUFR",24), (CAT,"DWD · Stationskataloge",72),
    ):
        pool.register(ProductPolicy("dwd",product,label,
            partial(validate_original,product),2*LIMIT if product == CAT else LIMIT,
            recommended_min_bytes=2*LIMIT, retention_hours=retention,
            retention_allowed_hours=(24,48,72), protected_generations=1,
            protection_group_field="record_key", history_time_field="source_timestamp",
            freshness_time_field=None if product == CAT else "source_timestamp", freshness_seconds=MAX_AGE[product],
            expected_interval_seconds=HISTORY_INTERVAL[product], supports_refresh=product != CAT,
            record_validator=partial(validate_record,product),
            controls=("retention","priority","clear") if product == CAT else None,
            weight=1, time_axis_label="Katalogprüfung" if product == CAT else "Ausgabezeit" if product == MOS else "Messzeit",
            info={"kind":"Stationskatalog" if product == CAT else "Prognose" if product == MOS else "Beobachtung",
                  "meaning":label,
                  "stores":details[product],
                  "why":"Bedarfsgesteuerte Stationsabfrage; CDC/MOSMIX stationsweise, GMA regionale BUFR-Bulletins.",
                  "retention_note":"24/48/72 Stunden ab tatsächlicher Quellzeit. Keine garantierte Rückbefüllung. MOSMIX enthält zusätzlich den Prognosehorizont des jeweiligen Laufs."}))


def bind_points(hass, entry, pool):
    service = PointSources(hass, entry, pool)
    hass.data[DOMAIN]["dwd_point_sources"] = service
    for product in (CDC,MOS,ROAD):
        pool.policies[key(product)] = replace(pool.policies[key(product)],
            enabled=lambda p=product: authorized(dict(entry.options),p))
        hass.data[DOMAIN]["storage_controllers"][key(product)] = partial(service.control,product)
    pool.policies[key(CAT)] = replace(pool.policies[key(CAT)],
        enabled=lambda:any(authorized(dict(entry.options),p) for p in (CDC,MOS,ROAD)))
    return service


class PointSources:
    """One host lifecycle; at most 64 active station groups and two HTTP bodies."""
    def __init__(self, hass, entry, pool):
        self.hass, self.entry, self.pool = hass, entry, pool
        self.locks = {p:asyncio.Lock() for p in (CDC,MOS,ROAD,CAT)}
        self.network = asyncio.Semaphore(2)
        self.tasks = {}
        self.active = {}  # source keys only, never private request coordinates
        self.closed = False
        self.road_index_checked = 0
        self.queries = set()
        self.failures = {}
        # Bounded source-failure metadata in the existing pool settings, not a
        # second data store. Restart must not turn an isolated error into success.
        saved = pool.state.get("dwd_point_failures_v1",[])
        for item in saved[:128] if isinstance(saved,list) else ():
            if (isinstance(item,list) and len(item) == 4 and item[0] in (CDC,MOS,ROAD)
                    and isinstance(item[1],str) and re.fullmatch(r"[A-Za-z0-9_:-]{1,160}",item[1])
                    and type(item[2]) in (int,float) and isfinite(item[2]) and 0 <= item[2] <= time()+300
                    and item[3] in ("http_error","network_error","timeout","invalid_payload")):
                self.failures[(item[0],item[1])] = (item[2],item[3])
        self.catalogue_aliases = {}
        self.road_cache = OrderedDict()  # at most 32 derived generations, no separate disk store
        self.group_checks = OrderedDict()  # bounded TTL memo; no CAP/SWSMOS marker-ring consumption
        self.swsmos_values = OrderedDict()  # up to 16 derived point results, existing pool original only
        self.swsmos_lock = asyncio.Lock()
        self.swsmos_attempt = 0
        current = {}
        for row in pool.generations(key(ROAD)):
            current[row["metadata"]["record_key"]] = row
        if current:
            self.road_index_checked = min(row["captured_at"] for row in current.values())

    async def io(self, function, *args, **kwargs):
        return await self.hass.async_add_executor_job(partial(function,*args,**kwargs))

    def allowed(self, product):
        return (not self.closed and getattr(self.hass,"is_running",True) is not False
                and authorized(dict(self.entry.options), product))

    def spawn(self, identity, coroutine):
        if identity in self.tasks and not self.tasks[identity].done():
            coroutine.close()
            return self.tasks[identity]
        task = self.hass.async_create_background_task(coroutine,"WeatherRouter DWD station source")
        self.tasks[identity] = task
        def finished(done):
            if self.tasks.get(identity) is done:
                self.tasks.pop(identity,None)
            if not done.cancelled():
                done.exception()
        task.add_done_callback(finished)
        return task

    async def close(self):
        self.closed = True
        tasks = list(set(self.tasks.values()) | {task for product,task in self.queries})
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)

    async def download(self, url, maximum):
        from homeassistant.helpers.aiohttp_client import async_get_clientsession
        from .diagnostic_center import observed_clientsession
        session = observed_clientsession(self.hass,"dwd",async_get_clientsession(self.hass))
        async with self.network:
            async with session.get(url,timeout=20,allow_redirects=False,auto_decompress=False,
                headers={"Accept-Encoding":"identity","User-Agent":"WeatherRouter (+https://github.com/TheDaimos/weather-router-pub)"}) as response:
                response.raise_for_status()
                if response.status != 200:
                    raise StorageError("http_error")
                if response.headers.get("Content-Encoding","identity") != "identity":
                    raise StorageError("unexpected_encoding")
                length = response.content_length
                if length is not None and length > maximum:
                    raise StorageError("download_limit")
                raw = bytearray()
                async for chunk in response.content.iter_chunked(32768):
                    if len(raw)+len(chunk) > maximum:
                        raise StorageError("download_limit")
                    raw.extend(chunk)
                return bytes(raw), response.headers.get("Last-Modified")

    async def groups(self, product, group=None):
        rows = await self.io(self.pool.generations,key(product))
        alias = self.catalogue_aliases.get(group) if product == CAT else None
        return [r for r in rows if group is None or r["metadata"].get("record_key") == group or r["generation"] == alias]

    async def checked_generation(self, product, group, generation):
        self.group_checks[(product,group)] = time()
        self.group_checks.move_to_end((product,group))
        while len(self.group_checks) > 256:
            self.group_checks.popitem(last=False)
        # A grouped source needs one aggregate check marker, not thousands of
        # pulses competing with the existing CAP/SWSMOS continuity evidence.
        await self.io(self.pool.checked,key(product),generation,marker_limit=1)

    def source_view(self, product):
        """Memory-only view; recompute age without inventing a network check."""
        swsmos = product in ("road_condition_forecast","road_temperature_forecast")
        storage_key = "dwd/road_weather_forecast" if swsmos else key(product)
        maximum_age = 6*3600 if swsmos else MAX_AGE[product]
        source_timestamp = "model_run_timestamp" if swsmos else "source_timestamp"
        source_time = "model_run_at" if swsmos else "source_time"
        raw = self.pool.source_health.get(storage_key,{})
        state = dict(status=raw.get("status","not_checked"),reason=raw.get("reason","never_checked"))
        rows = self.pool.generations(storage_key)
        latest = {}
        for row in rows:
            latest["swsmos" if swsmos else row["metadata"]["record_key"]] = row
        failures = {g:f for (p,g),f in self.failures.items() if p == product}
        if failures and authorized(dict(self.entry.options),product):
            state = dict(status="temporarily_unavailable",reason=max(failures.values())[1])
        age = max(0,time()-rows[-1]["metadata"][source_timestamp]) if rows else None
        if not authorized(dict(self.entry.options),product):
            state = dict(status="disabled",reason="product_disabled")
        elif state["status"] == "ready" and age is not None and age > maximum_age:
            state = dict(status="stale",reason="data_outdated")
        observed = datetime.fromtimestamp(raw["at"],timezone.utc).isoformat() if raw.get("at") else None
        observation = {**state,"observed_at":observed,"age_seconds":age if age is None or age <= 31536000 else None}
        stamp = lambda value: datetime.fromtimestamp(value,timezone.utc).isoformat() if value is not None else None
        subproducts = []
        for group in sorted(set(latest) | set(failures)):
            row = latest.get(group)
            meta = row["metadata"] if row else {}
            source_age = max(0,time()-meta[source_timestamp]) if row else None
            fault = failures.get(group)
            fresh = row is not None and source_age <= maximum_age
            checked = self.group_checks.get((product,group))
            subproducts.append(dict(id=group,status="temporarily_unavailable" if fault else "ready" if fresh else "stale" if row else "not_checked",
                reason=fault[1] if fault else "none" if fresh else "data_outdated" if row else "never_checked",
                cache_state="fresh" if fresh else "stale" if row else "empty",
                measurement_at=meta.get(source_time) if product not in (MOS,"road_condition_forecast","road_temperature_forecast") else None,
                model_run_at=meta.get(source_time) if swsmos else None,
                issued_at=meta.get(source_time) if product == MOS else None,
                cached_at=stamp(row["captured_at"]) if row else None,
                checked_at=stamp(fault[0] if fault else checked),last_success_at=stamp(checked),age_seconds=source_age))
        valid = sum(s["cache_state"] == "fresh" for s in subproducts)
        cached = dict(age_seconds=age,fresh=bool(valid),
                      stale_available=bool(rows and not valid),expired=False,
                      fetched_at=stamp(rows[-1]["captured_at"]) if rows else None,
                      measurement_at=rows[-1]["metadata"][source_time] if rows and product not in (MOS,"road_condition_forecast","road_temperature_forecast") else None,
                      model_run_at=rows[-1]["metadata"][source_time] if rows and swsmos else None,
                      issued_at=rows[-1]["metadata"][source_time] if rows and product == MOS else None,
                      last_attempt_at=stamp(raw.get("at")),last_success_at=stamp(raw.get("success_at")),
                      availability="partial" if valid and (failures or state["status"] in ("source_error","temporarily_unavailable","stale")) else "available" if valid else "unavailable",
                      subproducts=subproducts)
        return state,observation,cached

    def remember_road(self, generation, parsed):
        self.road_cache[generation] = parsed
        self.road_cache.move_to_end(generation)
        while len(self.road_cache) > 32:
            self.road_cache.popitem(last=False)

    async def read(self, row, product, *, cache=True):
        generation = row["generation"]
        if product == ROAD and generation in self.road_cache:
            if await self.io(self.pool.verify_generation,generation):
                self.road_cache.move_to_end(generation)
                return self.road_cache[generation]
            self.road_cache.pop(generation,None)
        def load():
            with self.pool.read(generation) as path:
                return parse(product,path.read_bytes(),row["metadata"]["record_key"])
        result = await self.io(load)
        if product == ROAD and cache:
            self.remember_road(generation,result)
        return result

    async def acquire(self, product, group, url, *, owner=None, force=False, station=None):
        """Caller holds product lock. Reserve globally before buffering a body."""
        owner = owner or product
        if not self.allowed(owner):
            raise StorageError("product_disabled")
        if not validate_record(product,None,dict(record_key=group,source_url=url)):
            raise StorageError("invalid_source_identity")
        rows = await self.groups(product,group)
        latest = rows[-1] if rows else None
        checks = self.pool.state["checks"].get(key(product), ())
        checked = self.group_checks.get((product,group),max((t for t,g in checks if latest and g == latest["generation"]),default=latest["captured_at"] if latest else 0))
        if not force and latest and 0 <= time()-checked < CADENCE[product]:
            return {**latest,"_cache_hit":True}
        failure = self.failures.get((product,group))
        if not force and failure and 0 <= time()-failure[0] < FAILURE_RETRY.get(product,60):
            raise StorageError(failure[1])
        if latest is None and product != CAT:
            groups = {}
            for record in await self.groups(product):
                groups.setdefault(record["metadata"]["record_key"],[]).append(record)
            if len(groups) >= 64:
                inactive = [(records[-1]["metadata"]["source_timestamp"],name,records)
                            for name,records in groups.items() if (product,name) not in self.active]
                if not inactive:
                    raise StorageError("station_capacity")
                for record in min(inactive)[2]:
                    await self.io(self.pool.discard_generation,key(product),record["generation"])
        token = await self.io(self.pool.begin,key(product),2*LIMIT if product == CAT else LIMIT)
        try:
            raw, modified = await self.download(url,2*LIMIT if product == CAT else LIMIT)
            parsed = await self.io(parse,product,raw,group)
            self.failures.pop((product,group),None)
            digest = sha256(raw).hexdigest()
            if product == CAT:
                # FF and FX catalogues can be byte-identical. Share their
                # verified original, not a second disk copy of the same data.
                equivalent = next((r for r in await self.groups(CAT) if r["sha256"] == digest),None)
                if equivalent is not None:
                    latest = equivalent
            if latest and digest == latest["sha256"] and await self.io(self.pool.verify_generation,latest["generation"]):
                await self.io(self.pool.abort,token); token = None
                await self.checked_generation(product,group,latest["generation"])
                if product == CAT:
                    self.catalogue_aliases[group] = latest["generation"]
                if product == ROAD:
                    self.remember_road(latest["generation"],parsed)
                return latest
            if product == MOS:
                at = parsed["issued_at"]
                if station is not None and distance(station["latitude"],station["longitude"],parsed["station"]) > 3:
                    raise StorageError("station_coordinates_mismatch")
            elif product in (CDC,ROAD):
                at = max(x["observed_at"] for x in parsed)
            else:
                at = datetime.now(timezone.utc).isoformat()
            timestamp = datetime.fromisoformat(at.replace("Z","+00:00")).timestamp()
            if timestamp > time()+300:
                raise StorageError("future_source_time")
            if latest and timestamp < latest["metadata"]["source_timestamp"]:
                raise StorageError("source_time_regressed")
            for offset in range(0,len(raw),65536):
                await self.io(self.pool.append,token,raw[offset:offset+65536])
            await self.io(self.pool.shrink_reservation,token,len(raw))
            metadata = dict(record_key=group, source_timestamp=timestamp, source_time=at,
                            source_url=url, published_http_last_modified=modified)
            if product != CAT:
                metadata.update(full_validation="dwd.station.original.v1",full_validation_sha256=digest)
            if station is not None:
                metadata["station"] = station
            if product == ROAD:
                metadata["source_rejected_subsets"] = parsed[0]["source_rejected_subsets"]
            result = await self.io(self.pool.commit,token,None,expected_sha256=digest,metadata=metadata,
                authorized=lambda:self.allowed(owner))
            token = None
            await self.checked_generation(product,group,result["generation"])
            await self.io(self.pool.cleanup)
            if product == ROAD:
                self.remember_road(result["generation"],parsed)
            return result
        except Exception as exc:
            if len(self.failures) >= 128:
                self.failures.pop(next(iter(self.failures)))
            self.failures[(product,group)] = (time(),failure_reason(exc))
            raise
        finally:
            if token is not None:
                await self.io(self.pool.abort,token)

    async def health(self, product, status, reason="none"):
        self.pool.source_observation(key(product),status,reason)
        failures = [v for (p,g),v in self.failures.items() if p == product]
        if status == "ready" and failures:
            status, reason = "temporarily_unavailable", max(failures)[1]
            self.pool.source_observation(key(product),status,reason)
        def persist():
            # Use the pool's existing synchronization, size accounting and atomic
            # settings write; no files, paths or pool policies are introduced.
            with self.pool._lock:
                self.pool.state["dwd_point_failures_v1"] = [[p,g,at,why] for (p,g),(at,why) in self.failures.items() if p in (CDC,MOS,ROAD)]
                self.pool.flush_state()
        await self.io(persist)
        from .dwd_core.category_health import record_observation
        record_observation(self.entry.runtime_data.dwd_product_health,product,dict(status=status,reason=reason))

    async def catalogue(self, product, group, *, refresh=False):
        if product == CDC:
            url = CDC_BASE+group+"/now/zehn_now_"+CDC_GROUPS[group]+"_Beschreibung_Stationen.txt"
        else:
            group, url = "mosmix", MOS_CATALOGUE
        existing = await self.groups(CAT,group)
        cached = existing[-1] if existing else None
        checked = self.group_checks.get((CAT,group),cached["captured_at"] if cached else 0)
        if not refresh and cached and 0 <= time()-checked <= MAX_AGE[CAT]:
            if time()-checked >= CADENCE[CAT] and self.allowed(product) and getattr(self.hass,"is_running",True):
                self.spawn((CAT,group),self.catalogue(product,group,refresh=True))
            return self._active_catalogue(product,await self.read(cached,CAT))
        async with self.locks[CAT]:
            try:
                row = await self.acquire(CAT,group,url,owner=product)
                if not row.get("_cache_hit"):
                    self.pool.source_observation(key(CAT),"ready","none")
                    await self.io(self.pool.flush_state)
            except Exception as exc:
                reason = failure_reason(exc)
                self.pool.source_observation(key(CAT),"temporarily_unavailable" if reason != "invalid_payload" else "source_error",reason)
                await self.io(self.pool.flush_state)
                rows = await self.groups(CAT,group)
                checks = self.pool.state["checks"].get(key(CAT),())
                checked = self.group_checks.get((CAT,group),max((t for t,g in checks if rows and g == rows[-1]["generation"]),default=rows[-1]["captured_at"] if rows else 0))
                if not rows or time()-checked > MAX_AGE[CAT]:
                    raise
                row = rows[-1]
            return self._active_catalogue(product,await self.read(row,CAT))

    @staticmethod
    def _active_catalogue(product, stations):
        if product != CDC:
            return stations
        now = datetime.now(timezone.utc)
        cutoff = (now-timedelta(days=7)).strftime("%Y%m%d")
        today = now.strftime("%Y%m%d")
        return [s for s in stations if s["catalogue_end"] >= cutoff and s["catalogue_start"] <= today]

    async def update(self, product, group, url, station=None, *, force=False):
        async with self.locks[product]:
            try:
                started = monotonic()
                row = await self.acquire(product,group,url,force=force,station=station)
                age = time()-row["metadata"]["source_timestamp"]
                if not row.get("_cache_hit"):
                    from .startup_recovery import mark_external_success
                    mark_external_success(self.hass, product, started)
                    await self.health(product,"ready" if 0 <= age <= MAX_AGE[product] else "stale",
                                      "none" if 0 <= age <= MAX_AGE[product] else "data_outdated")
                return row
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                reason = failure_reason(exc)
                await self.health(product,"temporarily_unavailable" if reason != "invalid_payload" else "source_error",reason)
                rows = await self.groups(product,group)
                if rows:
                    return rows[-1]  # freshness remains the original source time
                raise StorageError(reason) from None

    async def regional_index(self, *, force=False):
        """Discover coordinates from real BUFR, not guessed region/station maps.

        Initial bounded regional acquisition runs in a background task. Later
        queries refresh only regions already requested, never nationwide files.
        """
        async with self.locks[ROAD]:
            if not self.allowed(ROAD):
                raise StorageError("product_disabled")
            rows = await self.groups(ROAD)
            if rows and not force and 0 <= time()-self.road_index_checked < 86400:
                return
            if not force and time()-self.road_index_checked < 900:
                return
            self.road_index_checked = time()
            listing, _ = await self.download(ROAD_BASE,128*1024)
            regions = sorted(set(re.findall(r'href="([A-Z]{2})/"',listing.decode("ascii"))))
            if not 1 <= len(regions) <= 48:
                raise StorageError("invalid_region_index")
            successes = 0
            failures = 0
            seen = set()
            for region in regions:
                if not self.allowed(ROAD):
                    raise StorageError("product_disabled")
                try:
                    index, _ = await self.download(ROAD_BASE+region+"/",256*1024)
                    names = sorted(set(re.findall(r'href="(swis2-[A-Za-z0-9_-]{1,100}_LATEST-[A-Za-z0-9_-]{1,60}bin)"',index.decode("ascii"))))
                    if len(names) > 4:
                        raise StorageError("regional_bulletin_limit")
                    for name in names:
                        if name in seen:
                            continue  # mirrored original, same protected source identity
                        seen.add(name)
                        url = ROAD_BASE+region+"/"+name
                        try:
                            await self.acquire(ROAD,name,url,force=force)
                            successes += 1
                        except asyncio.CancelledError:
                            raise
                        except Exception:
                            failures += 1
                except asyncio.CancelledError:
                    raise
                except Exception:
                    failures += 1
            await self.health(ROAD,"ready" if successes and not failures else "temporarily_unavailable",
                              "none" if successes and not failures else "http_error")
            if not successes:
                raise StorageError("road_sources_unavailable")

    def remember(self, product, group, url, station=None):
        if product == CDC:
            source_group, sid = group.split(":")
            url = cdc_url(source_group,sid)
        identity = (product,group)
        self.active.pop(identity,None)
        if identity not in self.active and len(self.active) >= 64:
            self.active.pop(next(iter(self.active)))
        self.active[identity] = (url,station)

    async def query(self, product, parameter, latitude, longitude, **kwargs):
        if len(self.queries) >= 8:
            return dict(available=False,unavailable_code="temporarily_unavailable",reason="request_capacity")
        task = asyncio.current_task()
        self.queries.add((product,task))
        try:
            if product in ("road_condition_forecast","road_temperature_forecast"):
                if kwargs.get("start") is not None:
                    # WR 1.0.6.1: forecast window of the existing SWSMOS run (no history, no second cache).
                    return await self.swsmos_query(product,parameter,latitude,longitude,
                        window=(kwargs.get("start"),kwargs.get("end")),limit=kwargs.get("limit",500))
                return await self.swsmos_query(product,parameter,latitude,longitude)
            result = None
            # Product-specific catalogues already select the correct station
            # population. Try at most three nearby stations when one source or
            # measurement is missing; never substitute a model or expand radius.
            for index in range(3 if product == CDC else 1):
                try:
                    candidate = await self._query(product,parameter,latitude,longitude,_station_index=index,**kwargs)
                except StorageError as exc:
                    candidate = dict(available=False,unavailable_code="temporarily_unavailable",reason=str(exc))
                if candidate.get("available"):
                    return candidate
                if candidate.get("coverage_status") == "outside_coverage":
                    return result or candidate
                result = candidate
                if candidate.get("reason") == "product_disabled":
                    break
            return result
        finally:
            self.queries.discard((product,task))

    async def swsmos_query(self, product, parameter, latitude, longitude, *, window=None, limit=500):
        async with self.swsmos_lock:
            return await self._swsmos_query(product,parameter,latitude,longitude,window=window,limit=limit)

    async def _swsmos_query(self, product, parameter, latitude, longitude, *, window=None, limit=500):
        from .storage_swsmos import KEY, async_refresh_swsmos, point_forecast
        if not self.allowed(product):
            return dict(available=False,unavailable_code="temporarily_unavailable",reason="product_disabled")
        rows = await self.io(self.pool.generations,KEY)
        usable_run = rows and 0 <= time()-rows[-1]["metadata"]["model_run_timestamp"] <= 6*3600
        if not usable_run and time()-self.swsmos_attempt >= 60:
            self.swsmos_attempt = time()
            await async_refresh_swsmos(self.hass,self.entry)
            rows = await self.io(self.pool.generations,KEY)
        identity = (rows[-1]["generation"] if rows else None,latitude,longitude)
        result = self.swsmos_values.get(identity)
        if result is not None:
            self.swsmos_values.move_to_end(identity)
        if result is not None and not await self.io(self.pool.verify_generation,identity[0]):
            self.swsmos_values.pop(identity,None)
            return dict(available=False,unavailable_code="temporarily_unavailable",reason="invalid_payload")
        if result is None:
            result = await self.io(point_forecast,self.pool,latitude,longitude,options=dict(self.entry.options))
            if result.get("available"):
                self.swsmos_values[identity] = result
                while len(self.swsmos_values) > 16:
                    self.swsmos_values.popitem(last=False)
        if not self.allowed(product):
            return dict(available=False,unavailable_code="temporarily_unavailable",reason="product_disabled")
        if not result.get("available"):
            return result
        if not 0 <= time()-datetime.fromisoformat(result["data_time"]).timestamp() <= 6*3600:
            return dict(available=False,unavailable_code="temporarily_unavailable",reason="stale_source_data")
        field = "road_condition_code" if parameter == "road_surface_condition" else "road_surface_temperature"
        entry = lambda r: dict(value=r[field],unit="dwd_swsmos_RC" if field == "road_condition_code" else "°C",
                     model_run_at=r["model_run_at"],valid_at=r["forecast_valid_at"],quality=r["quality"],
                     observation_kind="forecast",station=result["station"],model=r["model"])
        if window is not None:
            lo = datetime.fromisoformat(str(window[0]).replace("Z","+00:00"))
            hi = datetime.fromisoformat(str(window[1]).replace("Z","+00:00")) if window[1] else None
            series = [entry(r) for r in result["records"] if r.get(field) is not None
                      and datetime.fromisoformat(r["forecast_valid_at"]) >= lo
                      and (hi is None or datetime.fromisoformat(r["forecast_valid_at"]) <= hi)][:max(1,int(limit))]
            if not series:
                return dict(available=False,unavailable_code="temporarily_unavailable",reason="missing_or_expired_parameter",
                            station=result["station"],series=[])
            return {k:v for k,v in {**result,"value":series[0],"series":series,"referenced_models":[],"history_complete":False}.items() if k != "records"}
        selected = next((r for r in result["records"] if r.get(field) is not None and datetime.fromisoformat(r["forecast_valid_at"]) >= datetime.now(timezone.utc)),None)
        if selected is None:
            return dict(available=False,unavailable_code="temporarily_unavailable",reason="missing_or_expired_parameter")
        value = dict(value=selected[field],unit="dwd_swsmos_RC" if field == "road_condition_code" else "°C",
                     model_run_at=selected["model_run_at"],valid_at=selected["forecast_valid_at"],quality=selected["quality"],
                     observation_kind="forecast",station=result["station"],model=selected["model"])
        return {k:v for k,v in {**result,"value":value,"series":[value],"referenced_models":[],"history_complete":False}.items() if k != "records"}

    async def _query(self, product, parameter, latitude, longitude, *, start=None, end=None, limit=500, _station_index=0):
        if not self.allowed(product):
            return dict(available=False,unavailable_code="temporarily_unavailable",reason="product_disabled")
        if product == ROAD:
            rows = await self.groups(ROAD)
            fresh = any(0 <= time()-row["metadata"]["source_timestamp"] <= MAX_AGE[ROAD] for row in rows)
            if not fresh:
                await asyncio.shield(self.spawn((ROAD,"index"),self.regional_index()))
                rows = await self.groups(ROAD)
            elif getattr(self.hass,"is_running",True) and time()-self.road_index_checked >= 86400:
                self.spawn((ROAD,"index"),self.regional_index())
            current = {}
            for row in rows:
                current[row["metadata"]["record_key"]] = row
            stations = []
            for region, row in current.items():
                for item in await self.read(row,ROAD):
                    stations.append((distance(latitude,longitude,item["station"]),item["station"],region))
        else:
            group = next((g for g, fields in {
                "air_temperature":("temperature","near_ground_temperature","dew_point","relative_humidity","station_pressure"),
                "wind":("wind_speed","wind_direction"),"extreme_wind":("wind_gusts",),
                "precipitation":("precipitation_10min",),"solar":("sunshine_10min",),
            }.items() if parameter in fields),None) if product == CDC else "mosmix"
            if group is None:
                raise StorageError("unsupported_parameter")
            catalogue = await self.catalogue(product,group)
            stations = [(distance(latitude,longitude,s),s,group) for s in catalogue]
        stations.sort(key=lambda x:x[0])
        if len(stations) <= _station_index or stations[_station_index][0] > (150 if product == MOS else 75):
            return dict(available=False,coverage_status="outside_coverage",reason="no_nearby_station")
        km, station, source_group = stations[_station_index]
        sid = station["station_id"]
        if product == CDC:
            group = source_group+":"+sid
            url = cdc_url(source_group,sid)
        elif product == MOS:
            group = sid
            url = BASE+"weather/local_forecasts/mos/MOSMIX_L/single_stations/"+sid+"/kml/MOSMIX_L_LATEST_"+sid+".kmz"
        else:
            group = source_group
            url = current[group]["metadata"]["source_url"]
        self.remember(product,group,url,station if product != ROAD else None)
        originals = await self.groups(product,group)
        current = originals[-1] if originals else None
        if current is None or (start is None and not 0 <= time()-current["metadata"]["source_timestamp"] <= MAX_AGE[product]):
            current = await asyncio.shield(self.spawn((product,group),self.update(product,group,url,
                station if product != ROAD else None)))
        if not self.allowed(product):
            return dict(available=False,unavailable_code="temporarily_unavailable",reason="product_disabled")
        rows = await self.groups(product,group) if start is not None else [current]
        series = {}
        models = []
        window_start = datetime.fromisoformat(start.replace("Z","+00:00")) if start is not None else None
        window_end = datetime.fromisoformat(end.replace("Z","+00:00")) if end is not None else None
        for row in rows:
            parsed = await self.read(row,product,cache=start is None)
            records = parsed["records"] if product == MOS else parsed
            if product == MOS:
                models = parsed["referenced_models"]
                # Source KML has precise coordinates; selection used the rounded catalogue.
                station = parsed["station"]
                km = distance(latitude,longitude,station)
            for item in records:
                if item["station_id"] != sid or parameter not in item["values"]:
                    continue
                if product == ROAD and (item["station"]["latitude"],item["station"]["longitude"]) != (station["latitude"],station["longitude"]):
                    continue
                entry = dict(item["values"][parameter])
                entry["station"] = item["station"] if product == ROAD else parsed["station"] if product == MOS else row["metadata"].get("station")
                entry["source_sha256"] = row["sha256"]
                at = entry["valid_at"]
                instant = datetime.fromisoformat(at.replace("Z","+00:00"))
                if (window_start is not None and instant < window_start) or (window_end is not None and instant > window_end):
                    continue
                if product == ROAD:
                    entry["road_sensors"] = item["road_sensors"]
                    entry["source_rejected_subsets"] = item["source_rejected_subsets"]
                    entry["bufr_template"] = item["source_template"]
                    entry["bufr_tables"] = dict(master=item["master_table_version"],local=item["local_table_version"])
                if product == MOS:
                    entry["referenced_models"] = parsed["referenced_models"]
                series[at] = entry
        entries = [series[t] for t in sorted(series)]
        usable = [x for x in entries if x["value"] is not None]
        now = datetime.now(timezone.utc)
        candidates = [x for x in usable if datetime.fromisoformat(x["valid_at"].replace("Z","+00:00")) >= now] if product == MOS and start is None else usable
        selected = candidates[0] if product == MOS and candidates else candidates[-1] if candidates else None
        if selected is None:
            return dict(available=False,unavailable_code="temporarily_unavailable",reason="missing_or_expired_parameter",
                        station=station,series=entries[:limit])
        source_time = selected["issued_at"] if product == MOS else selected["valid_at"]
        age = time()-datetime.fromisoformat(source_time.replace("Z","+00:00")).timestamp()
        if not 0 <= age <= MAX_AGE[product] and start is None:
            return dict(available=False,unavailable_code="temporarily_unavailable",reason="stale_source_data")
        return dict(available=True, data_time=source_time, station=station, distance_km=round(km,3),
                    value=selected, series=entries[-limit:] if product != MOS else entries[:limit],
                    history_complete=False, referenced_models=models, source_kind="forecast" if product == MOS else "observation",
                    source_url=current["metadata"]["source_url"], generation=current["generation"],
                    source_age_seconds=max(0,age), attribution="Deutscher Wetterdienst (DWD)")

    async def refresh_active(self, product=None, *, force=False):
        active = list(self.active.items())
        if product is not None and not any(p == product for (p,g),v in active):
            # A reload after restart can reconstruct source keys from originals.
            for row in await self.groups(product):
                meta = row["metadata"]
                self.remember(product,meta["record_key"],meta["source_url"],meta.get("station"))
            active = list(self.active.items())
        # A failed/slow CDC source must not prevent MOSMIX or road refreshes.
        jobs = [self.update(p,group,url,station,force=force)
                for (p,group),(url,station) in active
                if (product is None or p == product) and self.allowed(p)]
        results = await asyncio.gather(*jobs,return_exceptions=True)
        if product == ROAD and not results:
            await self.regional_index(force=force)
            return dict(status=self.source_view(ROAD)[0]["status"],
                        checked_sources=len({r["metadata"]["record_key"] for r in await self.groups(ROAD)}))
        failures = sum(isinstance(r,BaseException) for r in results)
        return dict(status="temporarily_unavailable" if failures else "ready" if results else "not_checked",refreshed=len(results)-failures,
                    failed=failures,
                    reason="station_selected_on_first_consumer_request" if not results else "none")

    async def control(self, product, hass, entry, pool, action):
        if action in ("reload","clear_and_reload") and not self.allowed(product):
            raise StorageError("reload_not_authorized")
        cleared = result = None
        if action == "clear_and_reload":
            for row in await self.groups(product):
                meta = row["metadata"]
                self.remember(product,meta["record_key"],meta["source_url"],meta.get("station"))
        if action in ("clear","clear_and_reload"):
            tasks = {t for (p,g),t in self.tasks.items() if p == product}
            tasks.update(t for p,t in self.queries if p == product)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
        # Queries cannot commit through a clear; wait for product I/O lock.
        async with self.locks[product]:
            if action in ("clear","clear_and_reload"):
                cleared = await self.io(pool.clear,key(product),confirmed=True)
                if product == ROAD:
                    self.road_index_checked = 0
                    self.road_cache.clear()
                self.failures = {k:v for k,v in self.failures.items() if k[0] != product}
                await self.health(product,"not_checked","never_checked")
        if action in ("reload","clear_and_reload"):
            result = await self.refresh_active(product,force=True)
        return cleared,result
