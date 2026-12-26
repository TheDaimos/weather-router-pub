"""Bounded local CAP selection, no resident nationwide parsed JSON snapshot."""
from datetime import datetime,timezone
import json
import zipfile
import xml.etree.ElementTree as ET
from .storage_pool import StorageError
from .storage_cap import CAP

NS='{urn:oasis:names:tc:emergency:cap:1.2}'
OUTPUT_LIMIT=4*1024*1024  # Serialized selected output, not a Python RSS promise.
CONSUMER_MAX_AGE = 300


def _roots(path):
    with zipfile.ZipFile(path)as archive:
        for member in archive.infolist():
            if member.is_dir():continue
            with archive.open(member)as stream:
                raw=stream.read(2*1024*1024+1)
            if len(raw)>2*1024*1024 or len(raw)!=member.file_size:
                raise StorageError('cap_member_limit')
            root=ET.fromstring(raw)
            if root.tag!=NS+'alert':raise StorageError('cap_incomplete_alert')
            yield root


def _current(event,now):
    try:
        # A published warning may describe a hazard starting in the future.
        # CAP expires is optional (real DWD sea-weather alerts omit it): keep
        # that original's warning while the status snapshot is fresh, without
        # fabricating a validity end or waiting for the hazard onset.
        effective=datetime.fromisoformat((event.get('effective')or event['sent']).replace('Z','+00:00'))
        expiry=datetime.fromisoformat(event['expires'].replace('Z','+00:00'))if event.get('expires')else None
        return (effective.tzinfo is not None and effective<=now
                and (expiry is None or expiry.tzinfo is not None and now<expiry))
    except (ValueError,TypeError,KeyError,AttributeError):
        return False


def _select(pool,record,contexts,*,limit,now,historical,warning_areas=None,location_coverage=None):
    from .providers.dwd import _parse_dwd_cap_alert,_filter_dwd_cap_events
    from .providers.hazard_common import point_in_geometry
    output={};counts={};missing={};outside={};by_id={};announced={};total=0;geometry=0;members=0;budget=0
    from .dwd_warning_areas import municipality_id, official_geometry, area_layer
    unresolved = set()
    for key,lat,lon,bbox in contexts:
        output[key]=[];counts[key]=0;missing[key]=0;outside[key]=0;by_id[key]=0;announced[key]=0
    grouped={}
    for key,lat,lon,bbox in contexts:
        grouped.setdefault((lat,lon,bbox),[]).append(key)
    with pool.read(record['generation'])as path:
        superseded=set()
        latest={}
        # References are source facts; never call a vanished snapshot event a
        # physical all-clear. A cancel/update suppresses only referenced IDs.
        for root in _roots(path):
            members+=1
            if root.findtext(NS+'status')!='Actual':continue
            identifier=root.findtext(NS+'identifier')
            sent=datetime.fromisoformat(root.findtext(NS+'sent').replace('Z','+00:00'))
            if sent.tzinfo is None:raise StorageError('cap_invalid_time')
            latest[identifier]=max(latest.get(identifier,sent),sent)
            if root.findtext(NS+'msgType') in ('Cancel','Update'):
                for reference in (root.findtext(NS+'references')or'').split():
                    parts=reference.split(',')
                    if len(parts)!=3:raise StorageError('cap_invalid_references')
                    if parts[1] != root.findtext(NS+'identifier'):
                        superseded.add('dwd:'+parts[1])
                        if len(superseded)>20000:raise StorageError('cap_reference_limit')
        seen=set()
        for root in _roots(path):
            event=_parse_dwd_cap_alert(root)
            if event is None or event['id'] in superseded:continue
            identifier=root.findtext(NS+'identifier')
            if (event['id'] in seen or datetime.fromisoformat(event['sent'].replace('Z','+00:00'))!=latest.get(identifier)):
                continue
            seen.add(event['id'])
            total+=1;geometry+=isinstance(event.get('geometry'),dict)
            if not historical and not _current(event,now):continue
            eligible = False
            if event.get("geometry") is None and warning_areas is not None:
                ids = event.get("parameters", {}).get("warncell_ids", [])
                from .providers.dwd import _cap_info, _children, _child_text
                areas = _children(_cap_info(root), "area")
                eligible = ids and areas and all(
                    _children(area, 'geocode') and not any(_child_text(g,'valueName') == 'EXCLUDE_POLYGON'
                    for g in _children(area,'geocode')) for area in areas)
                resolved = official_geometry(ids,warning_areas) if eligible else None
                if resolved is not None:
                    event["geometry"] = resolved
                    event["parameters"]["cap_geometry_source"] = "DWD_WARNCELLID_WFS"
                    geometry += 1
                elif eligible:
                    unresolved.update(key for key in ids if area_layer(key) and key not in warning_areas)
            encoded_size=None
            for (lat,lon,bbox),keys in grouped.items():
                matched,evidence=_filter_dwd_cap_events([event],latitude=lat,longitude=lon,bbox=bbox)
                identity_match = False
                identity_outside = False
                # Only equal official municipality identities may substitute for a
                # missing polygon. Different area types are never compared as AGS.
                ids = event.get('parameters', {}).get('warncell_ids', [])
                local_id = (location_coverage or {}).get('warncell_id')
                if (evidence['excluded_missing_geometry'] and lat is not None and bbox is None
                        and municipality_id(local_id) and ids and eligible
                        and all(municipality_id(value) for value in ids)):
                    identity_match = local_id in ids
                    identity_outside = not identity_match
                    if identity_match:
                        matched = [event]
                event['relevance_basis'] = ('official_area_identity' if identity_match else
                    'official_area_polygon' if event.get('parameters',{}).get('cap_geometry_source') == 'DWD_WARNCELLID_WFS'
                    else 'cap_polygon' if event.get('geometry') else 'unresolved')
                for key in keys:
                    missing[key]+=bool(evidence['excluded_missing_geometry'] and not identity_match and not identity_outside)
                    outside[key]+=bool(identity_outside or not matched and event.get('geometry'))
                    by_id[key]+=bool(identity_match or event.get('parameters',{}).get('cap_geometry_source') == 'DWD_WARNCELLID_WFS')
                    if matched:
                        counts[key]+=1
                        onset = event.get('onset') or event.get('effective') or event.get('sent')
                        announced[key] += bool(onset and datetime.fromisoformat(onset.replace('Z','+00:00')) > now)
                        if len(output[key])<limit:
                            if encoded_size is None:encoded_size=len(json.dumps(event,ensure_ascii=True).encode('ascii'))
                            budget+=encoded_size
                            if budget>OUTPUT_LIMIT:raise StorageError('cap_query_budget_exhausted')
                            output[key].append(event)
    selected={}
    for key,lat,lon,bbox in contexts:
        _,spatial=_filter_dwd_cap_events([],latitude=lat,longitude=lon,bbox=bbox)
        # A known municipality polygon proves location coverage only for a
        # point, while unresolved active warnings still prevent an all-clear.
        # WR-DWD-005: the location's own official municipality polygon (looked up
        # independently of active warnings) is the primary proof; a cached polygon of
        # an earlier warning cell remains valid secondary evidence.
        located = lat is not None and lon is not None and location_coverage is not None
        cached = (not located and lat is not None and lon is not None and warning_areas is not None
                  and any(point_in_geometry(area,lon,lat) for area in warning_areas.values()))
        covered = located or cached
        spatial.update(input_event_count=total,matched_event_count=counts[key],geometry_event_count=geometry,
            unresolved_potentially_relevant_count=missing[key],proven_outside_count=outside[key],
            official_id_resolved_count=by_id[key],announced_event_count=announced[key],
            active_event_count=counts[key]-announced[key],evaluation_complete=missing[key]==0 and counts[key]<=limit,
            output_truncated=counts[key]>limit,assessment_version=2,
            excluded_missing_geometry=missing[key],authority_coverage_status=(
                'regional_declared'if spatial['mode']=='global'else'event_match_proven'if counts[key]
                else'municipality_coverage_proven'if covered else'unknown'),
            coverage_evidence=('location_municipality_polygon'if located else'warning_cell_polygon'if cached else None),
            coverage_checked_at=(location_coverage or {}).get('checked_at')if located else None)
        selected[key]={'events':output[key],'spatial_filter':spatial,'zip_member_count':members,
            'parsed_alert_count':total,'unfiltered_event_count':total,'invalid_xml_count':0,'geometry_event_count':geometry,
            '_unresolved_municipalities':sorted(unresolved)[:32]}
    return selected


def _record(pool,generation,now,max_age):
    rows=pool.generations(CAP)
    row=next((r for r in rows if r['generation']==generation),None)if generation else rows[-1]if rows else None
    if row is None:raise StorageError('cap_snapshot_missing')
    checked=_checked_at(pool,CAP,row)
    if generation is None and max_age is not None and not 0<=now.timestamp()-checked<=max_age:
        raise StorageError('cap_snapshot_stale')
    return row


def read_query(pool,*,latitude=None,longitude=None,bbox=None,limit=250,warning_areas=None,location_coverage=None):
    now=datetime.now(timezone.utc);row=_record(pool,None,now,CONSUMER_MAX_AGE)
    return _select(pool,row,[('query',latitude,longitude,bbox)],limit=max(1,min(int(limit),1000)),
        now=now,historical=False,warning_areas=warning_areas,location_coverage=location_coverage)['query']


def _checked_at(pool, key, row):
    markers = pool.state["checks"].get(key, ())
    return next((at for at, generation in reversed(markers) if generation == row["generation"]), row["captured_at"])


def cache_evidence(pool, key, *, max_age, model_age=None):
    """Local source/cache facts. A global cached run does not prove point coverage."""
    rows = pool.generations(key)
    if not rows:
        return {}
    row = rows[-1]
    stamp = lambda value: datetime.fromtimestamp(value,timezone.utc).isoformat() if value is not None else None
    now = datetime.now(timezone.utc).timestamp()
    checked = _checked_at(pool,key,row)
    data_at = row["metadata"].get("model_run_timestamp", checked)
    fresh = 0 <= now-checked <= max_age and (model_age is None or 0 <= now-data_at <= model_age)
    source = pool.source_health.get(key, {})
    return dict(fresh=fresh, stale_available=not fresh, fetched_at=stamp(row["captured_at"]),
                age_seconds=max(0,now-data_at), model_run_at=row["metadata"].get("model_run_at"),
                last_attempt_at=stamp(source.get("at")), last_success_at=stamp(source.get("success_at")),
                availability="available" if fresh else "unavailable", subproducts=[])


def query_locations(pool,locations,*,generation=None,now=None):
    now=now or datetime.now(timezone.utc);row=_record(pool,generation,now,None)
    contexts=[(loc['id'],loc['latitude'],loc['longitude'],None)for loc in locations if loc['enabled']]
    data=_select(pool,row,contexts,limit=250,now=now,historical=generation is not None)
    checked=_checked_at(pool,CAP,row)
    fresh=not generation and 0<=now.timestamp()-checked<=300
    results=[]
    for loc in locations:
        selected=data.get(loc['id'])
        results.append({'id':loc['id'],'status':'disabled'if not loc['enabled']else
            'historical'if generation else'stale'if not fresh else'active_warnings'if selected['events']else'unknown',
            'events':selected['events']if selected else[],
            'spatial_evidence':selected['spatial_filter']if selected else None})
    return {'status':'historical'if generation else'ready'if fresh else'stale','generation':row['generation'],
        'captured_at':row['captured_at'],'trend_status':'available'if len(pool.generations(CAP))>1 else'trend_unknown_no_baseline',
        'locations':results}
