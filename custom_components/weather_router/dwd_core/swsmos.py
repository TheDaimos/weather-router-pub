"""DWD SWSMOS CSV/BZ2: bounded streaming model forecasts, not observations.

Official field definitions: DWD swis_swsmos_beschreibung.pdf. The inspected
2026-12-15 format includes Lat/Lon; unknown headers fail closed. No interpolation
from a road station to a property and no official warning is inferred here.
"""
import bz2
import csv
from datetime import datetime, timezone, timedelta
import math
import re

MAX_COMPRESSED = 8*1024*1024
MAX_EXPANDED = 64*1024*1024
MAX_LINE = 16384
MAX_ROWS = 500000
HEADER = 'ID;Lat;Lon;YYYYMMDDHHmm;TL;TLSTA;RRL1c;RRS1c;RR6;WWL6;WWS3;RRS3c;R650;RC;TS;TD'
CONDITION = {1:'dry',2:'moist',3:'snow',4:'hoar_frost',5:'freezing_wetness',6:'glaze_ice'}
RUN_FILE = re.compile(r'swsmos_(20[0-9]{12})_opendata\.csv\.bz2\Z')


def _instant(value):
    if not re.fullmatch(r'20[0-9]{10}',value):
        raise ValueError('swsmos_invalid_time')
    return datetime.strptime(value,'%Y%m%d%H%M').replace(tzinfo=timezone.utc)


def _number(value,low,high):
    if value.strip().replace('\u00ad','') in ('--','---',''):
        return None
    result=float(value)
    if not math.isfinite(result) or not low<=result<=high:
        raise ValueError('swsmos_invalid_value')
    return result


def iter_forecasts(path):
    """One row at a time; full validator exhausts generator before admission."""
    if path.is_symlink() or not 1<=path.stat().st_size<=MAX_COMPRESSED:
        raise ValueError('swsmos_compressed_limit')
    expanded=0;rows=0;station=None;seen=set();previous_valid=None
    with bz2.BZ2File(path,'rb') as stream:
        def line():
            nonlocal expanded
            data=stream.readline(MAX_LINE+1);expanded+=len(data)
            if len(data)>MAX_LINE or expanded>MAX_EXPANDED:
                raise ValueError('swsmos_expansion_limit')
            return data.decode('utf-8-sig').strip()
        header=line()
        if header!=HEADER:
            raise ValueError('swsmos_unknown_header')
        run=_instant(line())
        while True:
            text=line()
            if not text:
                # Empty interior rows are not silently accepted as EOF.
                if stream.read(1):
                    raise ValueError('swsmos_incomplete_rows')
                break
            parts=next(csv.reader([text],delimiter=';'))
            rows+=1
            if rows>MAX_ROWS or len(parts)!=16 or not re.fullmatch(r'[A-Z0-9_]{1,12}',parts[0]):
                raise ValueError('swsmos_invalid_row')
            identifier=parts[0];lat=_number(parts[1],-90,90);lon=_number(parts[2],-180,180)
            if lat is None or lon is None:
                raise ValueError('swsmos_missing_location')
            valid=_instant(parts[3])
            if not run<valid<=run+timedelta(days=8):
                raise ValueError('swsmos_forecast_time_conflict')
            if station!=identifier:
                if identifier in seen:
                    raise ValueError('swsmos_repeated_station_group')
                seen.add(identifier);station=identifier;previous_valid=None;station_location=(lat,lon)
            if station_location!=(lat,lon):
                raise ValueError('swsmos_station_location_conflict')
            if previous_valid is not None and valid<=previous_valid:
                raise ValueError('swsmos_duplicate_or_reversed_time')
            previous_valid=valid
            condition=_number(parts[13],1,6)
            if condition is not None and condition!=int(condition):
                raise ValueError('swsmos_invalid_condition')
            temperature=_number(parts[14],-120,100)
            yield {'station_id':identifier,'latitude':lat,'longitude':lon,
                   'model_run_at':run.isoformat(),'forecast_valid_at':valid.isoformat(),
                   'road_surface_temperature':temperature,'temperature_unit':'degC',
                   'road_condition_code':int(condition) if condition is not None else None,
                   'road_condition_forecast':CONDITION.get(condition),
                   'source_kind':'forecast','model':'METRo driven by DWD MOS',
                   'quality':'missing_fields' if temperature is None or condition is None else 'source_forecast'}
    if rows==0:
        raise ValueError('swsmos_no_rows')


def validate_forecast_file(path):
    for _ in iter_forecasts(path):
        pass
    return True


def station_forecast(path,station_id,*,limit=192):
    if not re.fullmatch(r'[A-Z0-9_]{1,12}',station_id) or type(limit) is not int or not 1<=limit<=192:
        raise ValueError('swsmos_invalid_station_query')
    result=[]
    for row in iter_forecasts(path):
        if row['station_id']==station_id:
            result.append(row)
            if len(result)>=limit:
                break
    return {'status':'ready' if result else 'not_covered','source_kind':'forecast',
            'station_id':station_id,'records':result,'official_warning':False,
            'property_measurement':False}
