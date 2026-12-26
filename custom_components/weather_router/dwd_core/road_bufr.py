"""DWD national SWIS observation template, decoded by MIT PyBufrKit.

Only the verified template/edition/table combination is accepted. No SWSMOS
fields, guessed byte offsets or inferred ice observations are used here.
"""
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock

from .station_data import coordinates, checked_value

TEMPLATE = [1018,1015,1241,1242,1243,2243,2244,2245,301011,301012,301021,
            7030,7032,12101,12103,13003,7032,20001,109000,31001,2242,12241,
            102000,31001,7061,12242,7061,13241,20241,4025,20024,13055,20021,
            13011,7032,8021,4025,11001,11002,8021,4025,11043,11041,33005]
TEMPLATE_PRECISE = TEMPLATE.copy()
TEMPLATE_PRECISE[TEMPLATE_PRECISE.index(109000)] = 113000
_water = TEMPLATE_PRECISE.index(13241)
TEMPLATE_PRECISE[_water:_water+1] = [201131,202129,13241,202000,201000]
# Official WMO 307102 equivalent descriptors (names/units/code table verified).
WMO_EQUIVALENTS = {1106:1243,1104:1241,1105:1242,3016:2242,
                   12128:12241,12129:12242,13116:13241,20138:20241}
ROAD_CONDITIONS = {0:"dry",1:"moist",2:"wet",3:"rime",4:"snow",5:"ice",6:"glaze",7:"not_dry"}
_LOCK = Lock()


def road_observations(raw, *, header_only=False):
    if not 16 <= len(raw) <= 128*1024 or raw[:4] != b"BUFR" or raw[7] not in (3,4):
        raise ValueError("unsupported_bufr_frame")
    if int.from_bytes(raw[4:7], "big") != len(raw) or raw[-4:] != b"7777":
        raise ValueError("bufr_length")
    from pybufrkit.decoder import Decoder
    from pybufrkit.errors import PyBufrKitError
    def decode(decoder, **kwargs):
        try:
            return decoder.process(raw, **kwargs)
        except PyBufrKitError:
            raise ValueError("invalid_bufr_payload") from None
    tables = str(Path(__file__).with_name("bufr_tables"))
    with _LOCK:
        decoder = Decoder(tables_local_dir=tables)
        header = decode(decoder, info_only=True)
        if (header.originating_centre.value != 78 or header.master_table_number.value != 0
                or header.sections[1].data_local_subcategory.value != 70 or header.is_compressed.value
                or not 1 <= header.n_subsets.value <= 512):
            raise ValueError("unsupported_dwd_bufr_header")
        # Header decode includes section 3: reject unfamiliar replication before
        # expanding data. The verified delayed factors are bounded 8-bit values.
        template = list(header.unexpanded_descriptors.value)
        national = (header.master_table_version.value in (13,14,23)
                    and header.local_table_version.value == 8
                    and template in (TEMPLATE,TEMPLATE_PRECISE))
        # RP's official observation bulletin sets section-3 is_observation=False.
        # 307102 is explicitly a road station observation template: source date
        # and template determine the data kind, never the malformed flag alone.
        international = (header.master_table_version.value in (26,28)
                         and header.local_table_version.value == 0 and template == [307102])
        if not (national or international):
            raise ValueError("unsupported_road_template")
        if header_only:
            return True
        message = decode(decoder)
    data = message.template_data.value
    result = []
    rejected_subsets = 0
    for descriptors, values in zip(data.decoded_descriptors_all_subsets, data.decoded_values_all_subsets):
        if len(values) > 5000 or len(descriptors) != len(values):
            raise ValueError("bufr_expansion_limit")
        pairs = [(WMO_EQUIVALENTS.get(d.id,d.id), v.decode("ascii",errors="replace").strip() if isinstance(v, bytes) else v)
                 for d, v in zip(descriptors, values)]
        first = {}
        sensor_heights = {}
        current_height = None
        for descriptor, value in pairs:
            first.setdefault(descriptor, value)
            if descriptor == 7032:
                current_height = value
            elif descriptor in (12101,12103,13003,11001,11002,11041):
                sensor_heights.setdefault(descriptor,current_height)
        sid = first.get(1018)
        if not isinstance(sid, str) or not sid.strip():
            rejected_subsets += 1
            continue  # e.g. SH publishes an empty-ID, all-missing station row
        lat, lon = coordinates(first.get(5001), first.get(6001))
        at = datetime(*(int(first[k]) for k in (4001,4002,4003,4004,4005)),
                      tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")
        flags = first.get(33005)
        # Preserve the complete source flag. Zero alone means no flags set;
        # absence/"no automated checks" is never advertised as quality checked.
        quality = "unknown" if flags is None else "no_flags_set" if flags == 0 else "unchecked" if flags == 536870912 else "flagged"
        observations = {}
        def put(parameter, value, unit, quantity, descriptor):
            suspect_bits = {"temperature":(4,),"dew_point":(4,6),"relative_humidity":(6,),
                "wind_speed":(3,),"wind_direction":(3,),"wind_gusts":(3,),
                "road_surface_temperature":(7,),"road_surface_condition":(17,19,20),"water_film":(21,)}
            rejected = flags is not None and (flags & 127 or any(flags & (1 << (30-bit)) for bit in suspect_bits[parameter]))
            if rejected:
                value = None
            checked = checked_value(parameter,value,unit=unit)
            observations[parameter] = dict(value=value, unit=unit, quantity=quantity,
                source_descriptor=f"{next((k for k,v in WMO_EQUIVALENTS.items() if v == descriptor),descriptor) if international else descriptor:06d}", quality="suspect_rejected" if rejected else quality, quality_flags=flags,
                observation_kind="observation", valid_at=at)
            observations[parameter]["value"] = checked
            if value is not None and checked is None:
                observations[parameter]["quality"] = "invalid_value_rejected"
            if descriptor in sensor_heights:
                observations[parameter]["sensor_height_m"] = sensor_heights[descriptor]
        for descriptor, parameter, unit, quantity in (
            (12101,"temperature","°C","air_temperature"),
            (12103,"dew_point","°C","dew_point_temperature"),
            (13003,"relative_humidity","%","relative_humidity"),
            (11001,"wind_direction","°","wind_direction"),
            (11002,"wind_speed","m/s","wind_speed"),
            (11041,"wind_gusts","m/s","wind_gust_speed"),
        ):
            value = first.get(descriptor)
            if value is not None and descriptor in (12101,12103):
                value = round(value-273.15, 5)
            put(parameter, value, unit, quantity, descriptor)
        sensors = []
        sensor = None
        depth = None
        for descriptor, value in pairs:
            if descriptor == 2242:
                sensor = dict(position_code=value, position_descriptor="003016" if international else "002242",subsurface=[])
                sensors.append(sensor)
            elif sensor is not None:
                if descriptor == 12241:
                    sensor["surface_temperature_c"] = None if value is None else round(value-273.15,5)
                elif descriptor == 7061:
                    depth = value
                elif descriptor == 12242:
                    sensor["subsurface"].append(dict(depth_m=depth,
                        temperature_c=None if value is None else round(value-273.15,5)))
                elif descriptor == 13241:
                    sensor["water_film_m"] = value
                elif descriptor == 20241:
                    sensor["condition_code"] = value
                    sensor["condition"] = ROAD_CONDITIONS.get(value, "unknown")
        # Never average or arbitrarily prefer replicated road sensors. The
        # scalar is available only for one sensor; all sensors remain in context.
        selected = sensors[0] if len(sensors) == 1 else {}
        put("road_surface_temperature", selected.get("surface_temperature_c"), "°C", "road_surface_temperature",12241)
        put("road_surface_condition", selected.get("condition_code"), "wmo_020138" if international else "dwd_020241", None,20241)
        put("water_film", selected.get("water_film_m"), "m", "water_film_thickness",13241)
        result.append(dict(station=dict(station_id=sid.strip(), name=first.get(1015),
            latitude=lat, longitude=lon, elevation_m=first.get(7030), road=first.get(1242)),
            station_id=sid.strip(), observed_at=at, values=observations,
            road_sensors=sensors, quality_flags=flags,
            source_template="307102" if international else "dwd_national",
            master_table_version=header.master_table_version.value,
            local_table_version=header.local_table_version.value,
            source_observation_flag=header.is_observation.value))
    if not result or len(result)+rejected_subsets != message.n_subsets.value:
        raise ValueError("bufr_subset_count")
    for row in result:
        row["source_rejected_subsets"] = rejected_subsets
    return result
