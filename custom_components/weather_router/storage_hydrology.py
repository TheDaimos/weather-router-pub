"""Typed hydrologic original adapters; no inferred flood/property safety.

WSV observations are raw centimetres above the specific station gauge zero.
GaugeZero is provenance, never an implicit conversion to an absolute height.
BSH/NLWKN products remain unavailable until authoritative feed approval.
"""
from datetime import datetime, timezone
import json
import math
import re

from .storage_pool import ProductPolicy, StorageError

KINDS={'gauge_observation','tide_prediction','official_water_level_forecast',
       'official_flood_warning','barrier_status'}
PILOT_NUMBERS=frozenset({'4970020','4970040','4960080','4960070','4960060',
                       '4960030','5990020','5970094','5970035','5952050','5930060','501060'})


def utc(value):
    if not isinstance(value,str) or len(value)>40:
        raise StorageError('hydrology_invalid_time')
    try:
        instant=datetime.fromisoformat(value.replace('Z','+00:00'))
        if instant.tzinfo is None:
            raise ValueError()
        return instant.astimezone(timezone.utc)
    except ValueError:
        raise StorageError('hydrology_invalid_time') from None


def validate_record(record):
    if not isinstance(record,dict) or record.get('schema')!='weather_router.hydrology.v1':
        raise StorageError('hydrology_invalid_schema')
    kind=record.get('product_kind')
    if kind not in KINDS:
        raise StorageError('hydrology_invalid_kind')
    for key in ('station_id','water_body','region','source_authority','quality'):
        if not isinstance(record.get(key),str) or not 1<=len(record[key])<=120:
            raise StorageError('hydrology_missing_identity')
    ingested=utc(record.get('ingested_at'))
    if kind in ('gauge_observation','tide_prediction','official_water_level_forecast'):
        reference=record.get('reference_datum')
        if (record.get('unit') not in ('cm','m') or not isinstance(reference,dict)
                or reference.get('kind') not in ('station_gauge_zero','NHN','SKN')
                or not isinstance(reference.get('identity'),str) or not reference['identity']):
            raise StorageError('hydrology_reference_required')
        value=record.get('value')
        if type(value) not in (int,float) or not math.isfinite(value):
            raise StorageError('hydrology_invalid_value')
    if kind=='gauge_observation':
        if utc(record.get('measured_at'))>ingested:
            raise StorageError('hydrology_observation_after_ingestion')
        if record.get('official_warning_level') is not None:
            raise StorageError('hydrology_observation_not_warning')
    if kind in ('tide_prediction','official_water_level_forecast'):
        issued=utc(record.get('forecast_issued_at'));valid=utc(record.get('forecast_valid_at'))
        if issued>valid or issued>ingested:
            raise StorageError('hydrology_forecast_time_conflict')
    if kind=='official_flood_warning':
        if not isinstance(record.get('official_warning_level'),str) or not record['official_warning_level']:
            raise StorageError('hydrology_official_warning_required')
        if utc(record.get('valid_from'))>=utc(record.get('valid_until')):
            raise StorageError('hydrology_warning_time_conflict')
    if kind=='barrier_status' and record.get('barrier_state') not in ('open','closed','partial','unknown'):
        raise StorageError('hydrology_invalid_barrier_state')
    return True


def validate_file(path):
    if path.stat().st_size>1024*1024:
        raise StorageError('hydrology_file_limit')
    value=json.loads(path.read_bytes())
    return validate_series(value) if value.get('schema')=='weather_router.hydrology.series.v1' else validate_record(value)


def observation_trend(previous,current):
    validate_record(previous);validate_record(current)
    if any(previous.get(k)!=current.get(k) for k in ('station_id','unit','reference_datum','product_kind')):
        return {'status':'unknown','reason':'incompatible_reference'}
    if current['product_kind']!='gauge_observation' or utc(current['measured_at'])<=utc(previous['measured_at']):
        return {'status':'unknown','reason':'missing_ordered_observations'}
    change=current['value']-previous['value']
    return {'status':'ready','direction':'rising'if change>0 else'falling'if change<0 else'unchanged',
            'difference':change,'unit':current['unit'],'official_flood_warning':None,
            'tide_or_flood_inference':False,'property_safety_assessment':None}


def normalize_wsv_station(station,*,ingested_at):
    """Normalize only official W observations; no Q/temperature masquerading as W."""
    if not isinstance(station,dict) or not re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',str(station.get('uuid',''))):
        raise StorageError('wsv_invalid_station')
    series=[x for x in station.get('timeseries',[]) if x.get('shortname')=='W']
    if len(series)!=1 or series[0].get('unit')!='cm':
        raise StorageError('wsv_water_level_series_required')
    series=series[0];measurement=series.get('currentMeasurement');zero=series.get('gaugeZero')
    if not isinstance(measurement,dict) or not isinstance(zero,dict):
        raise StorageError('wsv_measurement_or_datum_missing')
    if (type(zero.get('value')) not in (int,float) or not math.isfinite(zero['value'])
            or not isinstance(zero.get('unit'),str) or not zero['unit']
            or not re.fullmatch(r'20[0-9]{2}-[0-9]{2}-[0-9]{2}',str(zero.get('validFrom','')))):
        raise StorageError('wsv_invalid_gauge_zero')
    water=station.get('water',{}).get('shortname')
    if water not in ('WESER','HUNTE','ELBE'):
        raise StorageError('wsv_not_pilot_water')
    record={'schema':'weather_router.hydrology.v1','product_kind':'gauge_observation',
            'station_id':station['uuid'],'station_number':station.get('number'),
            'water_body':water,'region':'pilot_weser_hunte_elbe',
            'source_authority':'WSV PEGELONLINE','quality':'unvalidated_raw_measurement',
            'measured_at':utc(measurement.get('timestamp')).isoformat(),
            'ingested_at':utc(ingested_at).isoformat(),'value':measurement.get('value'),'unit':'cm',
            'reference_datum':{'kind':'station_gauge_zero','identity':station['uuid'],
                'zero_value':zero['value'],'zero_unit':zero['unit'],'valid_from':zero['validFrom']},
            'official_warning_level':None}
    validate_record(record)
    return record


def register_hydrology(pool,*,enabled=lambda:False):
    pool.register(ProductPolicy('wsv','gauge_observation','WSV · Pegel-Rohmessungen (Pilot)',
        validate_file,1024*1024,retention_hours=24,retention_allowed_hours=(24,48,72),
        protected_generations=1,protection_group_field='station_id',enabled=enabled,
        freshness_seconds=1800,history_time_field='measured_timestamp',
        freshness_time_field='measured_timestamp',time_axis_label='Messzeit',record_validator=validate_observation_metadata,
        info={'kind':'Messdaten (Pilot)',
              'meaning':'Rohmessungen von Pegeln der Wasserstraßen- und Schifffahrtsverwaltung (PEGELONLINE).',
              'stores':'Einzelmessungen je Pegelstation mit Messzeit.',
              'why':'Pegelverlauf für hydrologische Auswertungen; Pilotbetrieb.',
              'retention_note':'Je Station bleibt die neueste Messung geschützt. Ein automatischer Livefeed ist noch nicht freigegeben.'}))
    # Real validator/model are present, source feed implementation is not claimed.
    for provider,product,label in [('bsh','tide_prediction','BSH · Tideprognosen'),
        ('bsh','official_water_level_forecast','BSH · Amtliche Wasserstandsprognosen'),
        ('nlwkn','official_flood_warning','NLWKN · Amtliche Hochwasserwarnungen'),
        ('nlwkn','barrier_status','NLWKN · Sperrwerksstatus')]:
        pool.register(ProductPolicy(provider,product,label,validate_file,1024*1024,
            retention_hours=None,retention_allowed_hours=(),available=False,
            info={'kind':'Noch nicht verfügbar','meaning':label,
                  'stores':'Keine Daten: Validierung und Datenmodell sind vorbereitet, eine Quellenanbindung ist nicht implementiert.',
                  'why':'Vorbereitete Speicherstruktur für eine spätere Integration.',
                  'retention_note':'Keine Einstellungen, solange das Produkt nicht verfügbar ist.'}))


def store_observation(pool,record):
    validate_record(record)
    if record['product_kind']!='gauge_observation' or record['source_authority']!='WSV PEGELONLINE':
        raise StorageError('wsv_wrong_product')
    raw=json.dumps(record,ensure_ascii=True,separators=(',',':'),allow_nan=False).encode('ascii')
    return pool.put('wsv/gauge_observation',raw,metadata={'station_id':record['station_id'],
        'water_body':record['water_body'],'measured_at':record['measured_at'],
        'measured_timestamp':utc(record['measured_at']).timestamp()})


def validate_observation_metadata(path,metadata):
    record=json.loads(path.read_bytes())
    if record.get('schema')=='weather_router.hydrology.series.v1':record=record['records'][-1]
    return (record['product_kind']=='gauge_observation'
        and record['source_authority']=='WSV PEGELONLINE'
        and metadata.get('station_id')==record['station_id']
        and metadata.get('water_body')==record['water_body']
        and metadata.get('measured_timestamp')==utc(record['measured_at']).timestamp())


async def fetch_wsv_station(session,station_uuid,*,consent):
    """Explicit adapter port only, no automatic HA polling or new public API."""
    if consent is not True:
        raise StorageError('wsv_consent_required')
    if not re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',station_uuid):
        raise StorageError('wsv_invalid_station')
    url='https://pegelonline.wsv.de/webservices/rest-api/v2/stations/'+station_uuid+'.json?includeTimeseries=true&includeCurrentMeasurement=true'
    raw=bytearray()
    async with session.get(url,timeout=20,allow_redirects=False,auto_decompress=False,headers={'Accept-Encoding':'identity'})as response:
        response.raise_for_status()
        async for chunk in response.content.iter_chunked(65536):
            if len(raw)+len(chunk)>1024*1024:
                raise StorageError('wsv_response_limit')
            raw.extend(chunk)
    record=normalize_wsv_station(json.loads(raw),ingested_at=datetime.now(timezone.utc).isoformat())
    if record['station_id']!=station_uuid:
        raise StorageError('wsv_station_identity_mismatch')
    return record

def validate_series(series):
    """Bounded, lossless station batch; no interpolation, cross-datum aggregation."""
    records=series.get('records')
    if series.get('schema')!='weather_router.hydrology.series.v1' or not isinstance(records,list) or not 1<=len(records)<=5000:
        raise StorageError('hydrology_invalid_series')
    previous=None
    for record in records:
        validate_record(record)
        if record['product_kind']!='gauge_observation' or record['source_authority']!='WSV PEGELONLINE':
            raise StorageError('wsv_wrong_product')
        if previous is not None:
            if any(previous.get(k)!=record.get(k)for k in ('station_id','water_body','unit','reference_datum')):
                raise StorageError('hydrology_series_reference_conflict')
            if utc(previous['measured_at'])>=utc(record['measured_at']):
                raise StorageError('hydrology_series_time_conflict')
        previous=record
    return True


def store_series(pool,records):
    series={'schema':'weather_router.hydrology.series.v1','records':records}
    validate_series(series)
    raw=json.dumps(series,ensure_ascii=True,separators=(',',':'),allow_nan=False).encode('ascii')
    last=records[-1]
    return pool.put('wsv/gauge_observation',raw,metadata={'station_id':last['station_id'],
        'water_body':last['water_body'],'measured_at':last['measured_at'],
        'measured_timestamp':utc(last['measured_at']).timestamp(),
        'series_first_timestamp':utc(records[0]['measured_at']).timestamp(),'sample_count':len(records)})
