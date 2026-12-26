"""Bounded official DWD station products. No HA, I/O, interpolation or fallback values.

CDC is preliminary observation; MOSMIX is postprocessed forecast. Station
coordinates describe the source station, never a measurement at the request point.
"""
from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
from io import BytesIO, StringIO
from math import asin, cos, isfinite, radians, sin, sqrt
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile

UTC = timezone.utc
CDC_GROUPS = {"air_temperature": "tu", "wind": "ff", "extreme_wind": "fx",
              "precipitation": "rr", "solar": "sd"}
# (canonical parameter, unit, quantity). Pressure is station-level, not MSL.
CDC_FIELDS = {
    "TT_10": ("temperature", "°C", "air_temperature"),
    "TM5_10": ("near_ground_temperature", "°C", "near_ground_air_temperature"),
    "TD_10": ("dew_point", "°C", "dew_point_temperature"),
    "RF_10": ("relative_humidity", "%", "relative_humidity"),
    "PP_10": ("station_pressure", "hPa", "station_air_pressure"),
    "FF_10": ("wind_speed", "m/s", "wind_speed"),
    "DD_10": ("wind_direction", "°", "wind_direction"),
    "FX_10": ("wind_gusts", "m/s", "wind_gust_speed"),
    "RWS_10": ("precipitation_10min", "mm", "precipitation_amount"),
    "SD_10": ("sunshine_10min", "h", "sunshine_duration"),
}
MOS_FIELDS = {
    "TTT": ("temperature", "°C", "air_temperature", -273.15, 1),
    "Td": ("dew_point", "°C", "dew_point_temperature", -273.15, 1),
    "PPPP": ("air_pressure", "hPa", "air_pressure", 0, .01),
    "FF": ("wind_speed", "m/s", "wind_speed", 0, 1),
    "FX1": ("wind_gusts", "m/s", "wind_gust_speed", 0, 1),
    "DD": ("wind_direction", "°", "wind_direction", 0, 1),
    "RR1c": ("precipitation_1h", "mm", "precipitation_amount", 0, 1),
    "R101": ("precipitation_probability", "%", "precipitation_probability", 0, 1),
    "N": ("cloud_cover", "%", "cloud_fraction", 0, 1),
    "SunD1": ("sunshine_1h", "s", "sunshine_duration", 0, 1),
    "ww": ("weather_code", "wmo_ww", None, 0, 1),
}


def instant(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("missing_time_zone")
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def number(value):
    if str(value).strip() in ("", "-", "-999", "-999.0"):
        return None
    result = float(value)
    if not isfinite(result):
        raise ValueError("nonfinite_value")
    return result


def checked_value(parameter, value, *, unit):
    """Reject nonphysical values; never clamp or interpolate upstream data."""
    if value is None:
        return None
    if ("temperature" in parameter or parameter == "dew_point") and value < -273.15:
        return None
    if parameter in ("relative_humidity","precipitation_probability","cloud_cover") and not 0 <= value <= 100:
        return None
    if parameter == "wind_direction" and not 0 <= value <= 360:
        return None
    if "pressure" in parameter and value <= 0:
        return None
    if (parameter.startswith(("wind_speed","wind_gusts","precipitation_","sunshine_")) or "pressure" in parameter) and value < 0:
        return None
    if parameter.startswith("sunshine_") and value > (.17 if unit == "h" else 3600):
        return None
    return value


def coordinates(latitude, longitude):
    lat, lon = float(latitude), float(longitude)
    if not isfinite(lat) or not isfinite(lon) or not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise ValueError("invalid_coordinates")
    return lat, lon


def distance(lat, lon, station):
    a, b = coordinates(lat, lon)
    c, d = coordinates(station["latitude"], station["longitude"])
    x = sin(radians(c-a)/2)**2 + cos(radians(a))*cos(radians(c))*sin(radians(d-b)/2)**2
    return 6371.0088 * 2 * asin(min(1, sqrt(x)))


def archive_member(raw, *, suffix, maximum=4*1024*1024):
    if not raw or len(raw) > 1024*1024:
        raise ValueError("archive_size")
    with ZipFile(BytesIO(raw)) as archive:
        members = archive.infolist()
        if not 1 <= len(members) <= 16 or sum(x.file_size for x in members) > maximum:
            raise ValueError("archive_expansion")
        for item in members:
            if item.flag_bits & 1 or item.filename.startswith(("/", "\\")) or ".." in item.filename.replace("\\", "/").split("/"):
                raise ValueError("unsafe_archive")
        selected = [x for x in members if x.filename.lower().endswith(suffix)]
        if len(selected) != 1:
            raise ValueError("archive_members")
        return archive.read(selected[0])  # ZIP CRC is checked by zipfile.


def decode_text(raw):
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252")


def cdc_catalogue(raw):
    if len(raw) > 2*1024*1024:
        raise ValueError("catalogue_size")
    result = []
    for line in decode_text(raw).splitlines():
        parts = line.split(maxsplit=6)
        if len(parts) != 7 or not re.fullmatch(r"\d{5}", parts[0]):
            continue
        lat, lon = coordinates(parts[4], parts[5])
        result.append(dict(station_id=parts[0], latitude=lat, longitude=lon,
                           elevation_m=float(parts[3]), name=parts[6].strip(),
                           catalogue_start=parts[1], catalogue_end=parts[2]))
    if not result or len(result) > 10000:
        raise ValueError("invalid_cdc_catalogue")
    return result


def mos_catalogue(raw):
    """DWD catalogue coordinates are signed degrees.minutes, NOT decimal degrees."""
    if len(raw) > 2*1024*1024:
        raise ValueError("catalogue_size")
    def dm(value):
        sign = -1 if value.startswith("-") else 1
        degrees, minutes = value.lstrip("+-").split(".")
        if len(minutes) != 2 or int(minutes) >= 60:
            raise ValueError("invalid_degrees_minutes")
        return sign*(int(degrees)+int(minutes)/60)
    result = []
    for line in decode_text(raw).splitlines()[2:]:
        match = re.fullmatch(r"\s*([A-Z0-9]{1,5})\s+\S+\s+(.+?)\s+(-?\d+\.\d{2})\s+(-?\d+\.\d{2})\s+(-?\d+)\s*", line)
        if not match:
            continue
        sid, name, lat, lon, elevation = match.groups()
        try:
            a, b = coordinates(dm(lat), dm(lon))
        except ValueError:
            # The official catalogue contains an invalid 41.60 entry (37531).
            # Exclude that station; do not guess a coordinate or discard others.
            continue
        result.append(dict(station_id=sid, name=name.strip(), latitude=a,
                           longitude=b, elevation_m=int(elevation)))
    if not result or len(result) > 10000:
        raise ValueError("invalid_mosmix_catalogue")
    return result


def cdc_observations(raw, station_id=None):
    text = decode_text(archive_member(raw, suffix=".txt"))
    result = []
    reader = csv.DictReader(StringIO(text), delimiter=";")
    for original in reader:
        row = {str(k).strip(): str(v).strip() for k, v in original.items() if k is not None}
        sid = row.get("STATIONS_ID", "").zfill(5)
        if not re.fullmatch(r"\d{5}", sid) or station_id is not None and sid != station_id:
            raise ValueError("station_mismatch")
        at = datetime.strptime(row["MESS_DATUM"], "%Y%m%d%H%M").replace(tzinfo=UTC).isoformat().replace("+00:00", "Z")
        quality = row.get("QN")
        values = {}
        for field, (parameter, unit, quantity) in CDC_FIELDS.items():
            if field in row:
                original_value = number(row[field])
                value = checked_value(parameter,original_value,unit=unit)
                values[parameter] = dict(value=value, unit=unit, quantity=quantity,
                    source_field=field, quality_flag=quality, quality="preliminary",
                    observation_kind="observation", valid_at=at)
                if original_value is not None and value is None:
                    values[parameter]["quality"] = "invalid_value_rejected"
                if field in ("TT_10","TM5_10"):
                    values[parameter]["sensor_height_m"] = 2 if field == "TT_10" else .05
                if field == "TD_10":
                    values[parameter]["derived_by_source"] = True
                if field in ("RWS_10","SD_10"):
                    values[parameter]["interval_end"] = at
                    values[parameter]["interval_start"] = (datetime.fromisoformat(at.replace("Z","+00:00"))-timedelta(minutes=10)).isoformat().replace("+00:00","Z")
                    values[parameter]["period_seconds"] = 600
        if not values:
            raise ValueError("unsupported_cdc_fields")
        result.append(dict(station_id=sid, observed_at=at, values=values))
        if len(result) > 512:
            raise ValueError("record_limit")
    if not result:
        raise ValueError("empty_cdc_data")
    return result


def mos_forecast(raw, station_id=None):
    xml = archive_member(raw, suffix=".kml", maximum=2*1024*1024)
    if b"\x00" in xml or re.search(br"<!\s*(DOCTYPE|ENTITY)\b", xml, re.I):
        raise ValueError("unsafe_xml")
    root = ET.fromstring(xml)
    ns = {"k": "http://www.opengis.net/kml/2.2",
          "d": "https://opendata.dwd.de/weather/lib/pointforecast_dwd_extension_V1_0.xsd"}
    stations = root.findall(".//k:Placemark", ns)
    if len(stations) != 1:
        raise ValueError("single_station_required")
    place = stations[0]
    sid = place.findtext("k:name", namespaces=ns)
    if not sid or station_id is not None and sid != station_id:
        raise ValueError("station_mismatch")
    coord = place.findtext("k:Point/k:coordinates", namespaces=ns).strip().split(",")
    lat, lon = coordinates(coord[1], coord[0])
    issued = instant(root.findtext(".//d:IssueTime", namespaces=ns))
    times = [instant(x.text) for x in root.findall(".//d:ForecastTimeSteps/d:TimeStep", ns)]
    if not times or len(times) > 1000 or len(set(times)) != len(times) or times != sorted(times):
        raise ValueError("invalid_forecast_axis")
    references = []
    for model in root.findall(".//d:ReferencedModel/d:Model", ns):
        refs = {k.rsplit("}", 1)[-1]: v for k, v in model.attrib.items()}
        if "referenceTime" in refs:
            refs["referenceTime"] = instant(refs["referenceTime"])
        references.append(refs)
    rows = [dict(station_id=sid, valid_at=t, issued_at=issued, values={}) for t in times]
    seen = set()
    for field in place.findall(".//d:Forecast", ns):
        name = field.get("{"+ns["d"]+"}elementName")
        if name not in MOS_FIELDS:
            continue
        if name in seen:
            raise ValueError("duplicate_parameter")
        seen.add(name)
        values = field.findtext("d:value", namespaces=ns).split()
        if len(values) != len(rows):
            raise ValueError("forecast_length_mismatch")
        parameter, unit, quantity, offset, scale = MOS_FIELDS[name]
        for row, raw_value in zip(rows, values):
            value = number(raw_value)
            converted = None if value is None else round(value*scale+offset, 5)
            checked = checked_value(parameter,converted,unit=unit)
            row["values"][parameter] = dict(value=checked,
                unit=unit, quantity=quantity, source_field=name, quality="model_forecast",
                observation_kind="forecast", valid_at=row["valid_at"], issued_at=issued)
            if converted is not None and checked is None:
                row["values"][parameter]["quality"] = "invalid_value_rejected"
            if name in ("RR1c", "R101", "SunD1", "FX1"):
                value_entry = row["values"][parameter]
                value_entry["interval_end"] = row["valid_at"]
                value_entry["interval_start"] = (datetime.fromisoformat(row["valid_at"].replace("Z", "+00:00"))-timedelta(hours=1)).isoformat().replace("+00:00", "Z")
            if name == "R101":
                row["values"][parameter]["threshold_mm"] = 0.1
    if not seen:
        raise ValueError("no_supported_forecast_parameters")
    return dict(station=dict(station_id=sid, name=place.findtext("k:description", namespaces=ns),
                latitude=lat, longitude=lon, elevation_m=float(coord[2])),
                issued_at=issued, referenced_models=references, records=rows)
