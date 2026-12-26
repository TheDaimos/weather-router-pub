"""Bounded CAP originals and local evaluations; never infer Entwarnung from loss."""
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
from pathlib import PurePosixPath
import math
import struct
import zipfile
import xml.etree.ElementTree as ET

from .storage_pool import ProductPolicy, StorageError, MIB

CAP = 'dwd/official_warnings'
MAX_CAP = 8*MIB


def validate_cap_file(path):
    """Complete alert XML only. Reject DTD/entities, duplicate members and bombs.

    Names never become filesystem paths. Parsing is executor-only and memberwise;
    no extracted file or national parsed JSON is persisted or kept in HA state.
    """
    if path.stat().st_size > MAX_CAP:
        raise StorageError('cap_size_exceeded')
    # Bound central-directory allocations before ZipFile builds ZipInfo objects.
    with path.open('rb')as stream:
        size=path.stat().st_size
        stream.seek(max(0,size-65557))
        tail=stream.read(65557)
    position=tail.rfind(b'PK\x05\x06')
    if position<0 or position+22>len(tail):raise StorageError('cap_invalid_zip_directory')
    _,disk,directory_disk,disk_count,count,directory_size,directory_offset,comment=struct.unpack('<4s4H2LH',tail[position:position+22])
    if (disk or directory_disk or disk_count!=count or not 1<=count<=5000
            or position+22+comment!=len(tail) or directory_offset+directory_size>size-22-comment):
        raise StorageError('cap_invalid_zip_directory')
    with zipfile.ZipFile(path) as archive:
        for member in archive.infolist():
            name=PurePosixPath(member.filename)
            if (name.is_absolute()or'..'in name.parts or'\\'in member.filename
                    or ':'in member.filename or len(member.filename)>256
                    or member.orig_filename!=member.filename):raise StorageError('cap_unsafe_member')
        entries = [m for m in archive.infolist() if not m.is_dir()]
        if not entries or len(entries)>5000 or len({m.filename for m in entries}) != len(entries):
            raise StorageError('cap_invalid_members')
        if sum(m.file_size for m in entries)>25*MIB:
            raise StorageError('cap_expansion_exceeded')
        for member in entries:
            name = PurePosixPath(member.filename)
            if (name.is_absolute() or '..' in name.parts or '\\' in member.filename
                    or member.flag_bits & 1 or member.file_size>2*MIB
                    or (member.external_attr >> 16) & 0o170000 == 0o120000):
                raise StorageError('cap_unsafe_member')
            with archive.open(member) as stream:
                raw = stream.read(2*MIB+1)
            if len(raw) != member.file_size or b'\x00' in raw or b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
                raise StorageError('cap_unsafe_xml')
            try:
                root = ET.fromstring(raw)
            except ET.ParseError:
                raise StorageError('cap_partial_xml') from None
            ns = '{urn:oasis:names:tc:emergency:cap:1.2}'
            if root.tag != ns+'alert' or any(not root.findtext(ns+k) for k in ('identifier','sender','sent','msgType')):
                raise StorageError('cap_incomplete_alert')
            if root.findtext(ns+'status') not in ('Actual','Exercise','System','Test','Draft'):
                raise StorageError('cap_invalid_status')
            if root.findtext(ns+'msgType') not in ('Alert','Update','Cancel','Ack','Error'):
                raise StorageError('cap_invalid_message_type')
            if root.findtext(ns+'status')=='Actual':
                kind=root.findtext(ns+'msgType')
                infos=root.findall(ns+'info')
                if kind in ('Alert','Update') and (not infos or any(
                        not info.findtext(ns+'event')for info in infos)):
                    raise StorageError('cap_incomplete_alert')
                if kind in ('Cancel','Update'):
                    references=(root.findtext(ns+'references')or'').split()
                    if not references or len(references)>20000 or any(
                            len(reference.split(','))!=3 for reference in references):
                        raise StorageError('cap_invalid_references')
            timestamps=[root.findtext(ns+'sent')]
            for info in root.findall(ns+'info'):
                timestamps.extend(info.findtext(ns+key) for key in ('effective','onset','expires') if info.findtext(ns+key))
            for value in timestamps:
                try:
                    if datetime.fromisoformat(value.replace('Z','+00:00')).tzinfo is None:raise ValueError()
                except (ValueError,TypeError,AttributeError):
                    raise StorageError('cap_invalid_time') from None
            for info in root.findall(ns+'info'):
                start=info.findtext(ns+'onset')or info.findtext(ns+'effective')or root.findtext(ns+'sent')
                expiry=info.findtext(ns+'expires')
                if expiry and datetime.fromisoformat(start.replace('Z','+00:00'))>=datetime.fromisoformat(expiry.replace('Z','+00:00')):
                    raise StorageError('cap_invalid_validity')
    return True


def register_cap(pool):
    from .dwd_warning_areas import register
    register(pool)
    pool.register(ProductPolicy('dwd','official_warnings','Amtliche DWD-Warnungen',
        validate_cap_file,MAX_CAP,recommended_min_bytes=16*MIB,
        retention_hours=12,retention_allowed_hours=(6,12,24,48,72),protected_generations=2,
        supports_refresh=True,expected_interval_seconds=300,
        # Background tick every 5 min; a check older than two ticks is overdue.
        freshness_seconds=600,
        info={'kind':'Amtliche Warnungen',
              'meaning':'Amtliche Wetterwarnungen des Deutschen Wetterdienstes im CAP-Format.',
              'stores':'Vollständige CAP-Warnpakete; ein neues Paket nur bei geänderten Inhalten.',
              'why':'Warnstatus und Warnhistorie unabhängig von kurzzeitigen Quellenausfällen.',
              'retention_note':'Unveränderte Pakete erzeugen keine Kopie, nur einen Prüfvermerk. Die zwei neuesten sind geschützt.'}))


def store_cap(pool, raw, *, authorized=lambda:True):
    rows = pool.generations(CAP)
    digest = sha256(raw).hexdigest()
    if rows and rows[-1]['sha256']==digest and pool.verify_generation(rows[-1]['generation']):
        if authorized() is not True:
            raise StorageError('permission_revoked')
        pool.checked(CAP,rows[-1]['generation'])
        return {'status':'unchanged','generation':rows[-1]['generation']}
    row = pool.put(CAP,raw,expected_sha256=digest,authorized=authorized)
    pool.checked(CAP,row['generation'])
    pool.cleanup()
    return {'status':'stored','generation':row['generation']}


def evaluate_locations(pool, locations, *, authorized, generation=None, now=None):
    """Internal bounded query, no new Consumer V1/V2 endpoint or stored locations."""
    if authorized is not True:
        return {'status':'disabled','locations':[]}
    if not isinstance(locations,list) or len(locations)>200:
        raise StorageError('invalid_locations')
    seen = set()
    for location in locations:
        if (not isinstance(location,dict) or not isinstance(location.get('id'),str)
                or not 1<=len(location['id'])<=80 or location['id'] in seen
                or type(location.get('enabled')) is not bool):
            raise StorageError('invalid_locations')
        seen.add(location['id'])
        for key,limit in [('latitude',90),('longitude',180)]:
            value = location.get(key)
            if type(value) not in (int,float) or not math.isfinite(value) or abs(value)>limit:
                raise StorageError('invalid_locations')
    if not any(loc['enabled'] for loc in locations):
        return {'status':'disabled','locations':[{'id':loc['id'],'status':'disabled','events':[]}for loc in locations]}
    rows = pool.generations(CAP)
    if not rows:
        return {'status':'unknown','reason':'snapshot_missing','locations':[]}
    record = next((r for r in rows if r['generation']==generation),None) if generation else rows[-1]
    if record is None:
        raise StorageError('generation_unavailable')
    from .storage_cap_query import query_locations
    return query_locations(pool,locations,generation=generation,now=now)

def compare_locations(pool, locations, *, authorized, now=None):
    """Compare two recorded originals; disappearance is not an official all-clear."""
    if authorized is not True:
        return {'status':'disabled','locations':[]}
    rows=pool.generations(CAP)
    if len(rows)<2:
        return {'status':'trend_unknown_no_baseline','locations':[]}
    old=evaluate_locations(pool,locations,authorized=True,generation=rows[-2]['generation'],now=now)
    new=evaluate_locations(pool,locations,authorized=True,generation=rows[-1]['generation'],now=now)
    results=[]
    for a,b in zip(old['locations'],new['locations']):
        before={e['id']:e for e in a['events']};after={e['id']:e for e in b['events']}
        results.append({'id':b['id'],'status':'disabled'if b['status']=='disabled'else'recorded_snapshot_comparison',
            'appeared':sorted(after.keys()-before.keys()),
            'no_longer_in_snapshot':sorted(before.keys()-after.keys()),
            'changed':[key for key in sorted(before.keys()&after.keys())if before[key]!=after[key]],
            'official_all_clear':False})
    return {'status':'recorded_snapshot_comparison','before_generation':rows[-2]['generation'],
        'after_generation':rows[-1]['generation'],'continuous_observation':False,'locations':results}
