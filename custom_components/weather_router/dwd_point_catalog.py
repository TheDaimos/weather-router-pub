"""Additive DWD station capability contribution; frozen base maps stay intact."""
from copy import deepcopy
from functools import lru_cache
from .dwd_core.station_data import CDC_FIELDS, MOS_FIELDS

PRODUCTS = {"cdc":"station_observations", "mosmix":"point_forecast", "gma":"road_surface_observation", "swsmos":"road_temperature_forecast"}
SPECS = {}
for _field, (_parameter,_unit,_quantity) in CDC_FIELDS.items():
    SPECS["cdc_"+_parameter] = ("cdc",_parameter,_unit,_quantity)
for _field, (_parameter,_unit,_quantity,*_) in MOS_FIELDS.items():
    SPECS["mosmix_"+_parameter] = ("mosmix",_parameter,_unit,_quantity)
for _parameter,_unit,_quantity in (
    ("temperature","°C","air_temperature"),("dew_point","°C","dew_point_temperature"),
    ("relative_humidity","%","relative_humidity"),("wind_speed","m/s","wind_speed"),
    ("wind_direction","°","wind_direction"),("wind_gusts","m/s","wind_gust_speed"),
    ("road_surface_temperature","°C","road_surface_temperature"),
    ("road_surface_condition","dwd_020241",None),("water_film","m","water_film_thickness"),
):
    SPECS["gma_"+_parameter] = ("gma",_parameter,_unit,_quantity)
SPECS["swsmos_road_surface_temperature"] = ("swsmos","road_surface_temperature","°C","road_surface_temperature")
SPECS["swsmos_road_surface_condition"] = ("swsmos","road_surface_condition","dwd_swsmos_RC",None)


def source_product(source, parameter):
    return "road_condition_forecast" if source == "swsmos" and parameter == "road_surface_condition" else PRODUCTS[source]


def public_id(source, parameter):
    # Existing station temperature intent is provider-neutral; forecasts never
    # participate in observation intents, road measurements never in SWSMOS.
    if source in ("mosmix","swsmos"):
        return "weather.point."+parameter
    if source == "gma" and parameter not in ("road_surface_temperature","road_surface_condition","water_film"):
        return "weather.road_observation."+parameter
    return "weather.observation."+parameter


def capabilities():
    from .providers import CapabilityInfo
    return tuple(CapabilityInfo(id=internal,name="DWD "+source.upper()+" · "+parameter,
        unit=unit if quantity is not None else None, source_class="model" if source in ("mosmix","swsmos") else "station",
        render_mode="value", coverage="Source station within 150 km (MOSMIX) / 75 km (observation)",
        description="Stationsbezug, Entfernung, Quellzeit und Qualität stehen im Wertkontext.",
        documentation_url="https://opendata.dwd.de/")
        for internal,(source,parameter,unit,quantity) in SPECS.items())


@lru_cache(maxsize=128)
def product_for_public(public):
    products = {source_product(source,parameter) for source,parameter,unit,quantity in SPECS.values()
                if public_id(source,parameter) == public}
    return next(iter(products)) if len(products) == 1 else None


def merge_map(base):
    """Only add internal candidates and new public identities. Never rewrite old metadata."""
    payload = deepcopy(base)
    for phenomenon,name in (("sunshine","Sonnenscheindauer"),("road_condition","Straßenmessungen")):
        payload["phenomena"].setdefault(phenomenon,dict(name=name))
    for internal,(source,parameter,unit,quantity) in SPECS.items():
        public = public_id(source,parameter)
        if internal in payload["providers"]["dwd"]:
            raise ValueError("dwd_station_capability_collision")
        payload["providers"]["dwd"][internal] = [public]
        model = source in ("mosmix","swsmos")
        origin,kind = ("model","forecast") if model else ("station","observation")
        method = {"cdc":"dwd_cdc_10minute_station_observation",
                  "mosmix":"dwd_mosmix_station_forecast", "gma":"dwd_swis_bufr_road_observation", "swsmos":"dwd_swsmos_station_forecast"}[source]
        payload["capability_resource_types"]["providers"]["dwd"][internal] = "value"
        payload["capability_physical_semantics"]["providers"]["dwd"][internal] = dict(
            numeric=quantity is not None,quantity=quantity,unit_source="provider_capability" if quantity else "not_applicable")
        payload["capability_source_semantics"]["providers"]["dwd"][internal] = dict(data_origin=origin,measurement_method=method)
        payload["capability_observation_semantics"]["providers"]["dwd"][internal] = dict(observation_kind=kind)
        payload["capability_time_semantics"]["providers"]["dwd"][internal] = deepcopy(
            payload["capability_time_semantics"]["providers"]["open_meteo"]["temperature"])
        temporal = payload["capability_time_semantics"]["providers"]["dwd"][internal]
        if not model:
            temporal["forecast_reference_time"] = "not_applicable"
        if parameter in ("precipitation_10min","sunshine_10min","precipitation_1h","sunshine_1h","precipitation_probability") or model and parameter == "wind_gusts":
            temporal.update(interval_start="optional_runtime",interval_end="optional_runtime",
                            accumulation_period="provider_runtime_interval")
        payload["capability_coverage_semantics"]["providers"]["dwd"][internal] = deepcopy(
            payload["capability_coverage_semantics"]["providers"]["open_meteo"]["temperature"])
        template = "wind_speed" if parameter.startswith("wind") else "dew_point" if parameter == "dew_point" else "relative_humidity" if parameter == "relative_humidity" else "air_pressure" if "pressure" in parameter else "precipitation" if "precipitation" in parameter else "cloud_cover" if parameter == "cloud_cover" else "weather_code" if parameter in ("weather_code","road_surface_condition") else "temperature"
        # Topic assignments reuse an established topic, not a provider-specific category.
        candidates = payload["capability_topic_assignments"]["providers"]
        topic = next((v[template] for v in candidates.values() if template in v), candidates["open_meteo"]["temperature"])
        payload["capability_topic_assignments"]["providers"]["dwd"][internal] = deepcopy(topic)
        payload["candidate_semantics"]["dwd/"+internal] = dict(data_origin=origin,
            measurement_method=method,observation_kind=kind,quantity=quantity,unit=unit if quantity else None)
        if public not in payload["public_capabilities"]:
            phenomenon = "sunshine" if "sunshine" in parameter else "road_condition" if source == "gma" or parameter == "water_film" else "temperature" if "temperature" in parameter else "dew_point" if parameter == "dew_point" else "humidity" if parameter == "relative_humidity" else "pressure" if "pressure" in parameter else "wind" if parameter.startswith("wind") else "precipitation" if "precipitation" in parameter else "weather_condition"
            payload["public_capabilities"][public] = dict(family="point" if model else "observation",
                phenomena=[phenomenon],resource_types=["value"],name="DWD · "+parameter,
                description="Stationsbezogene Prognose" if model else "Stationsmessung, keine Messung am angefragten Grundstück",
                routing_preferences=dict(observation_kinds=[kind],data_origins=[origin]))
    return payload


def merge_time_contracts(payload):
    for internal,(source,parameter,unit,quantity) in SPECS.items():
        if internal in payload["providers"]["dwd"]:
            raise ValueError("dwd_station_time_collision")
        payload["providers"]["dwd"][internal] = dict(status="static_code_evidence",fields={
            "data_time":dict(format="rfc3339",role="forecast_reference_time" if source == "swsmos" else "issued_at" if source == "mosmix" else "observed_at",timezone="UTC",evidence="dwd_core/station_data.py; dwd_core/road_bufr.py; dwd_core/swsmos.py: explicit source UTC"),
            "values[].valid_at":dict(format="rfc3339",role="valid_at",timezone="UTC",evidence="DWD source time axis, never acquisition time"),
            "values[].interval_start":dict(format="rfc3339",role="interval_start",timezone="UTC",evidence="DWD source interval: CDC 10 minutes; MOSMIX supported 1 hour parameters"),
            "values[].interval_end":dict(format="rfc3339",role="interval_end",timezone="UTC",evidence="DWD source interval: CDC 10 minutes; MOSMIX supported 1 hour parameters"),
        })
        if source == "swsmos":
            payload["providers"]["dwd"][internal]["fields"]["values[].model_run_at"] = dict(format="rfc3339",role="forecast_reference_time",timezone="UTC",evidence="dwd_core/swsmos.py: run line of official original, not publication time")
    return payload


async def fetch_point(hass, latitude, longitude, internal_ids):
    from .const import DOMAIN
    service = hass.data.get(DOMAIN,{}).get("dwd_point_sources")
    if service is None:
        return dict(available=False,unavailable_code="temporarily_unavailable",reason="storage_unavailable")
    values = {}
    result = {}
    for internal in internal_ids:
        if internal not in SPECS:
            continue
        source,parameter,unit,quantity = SPECS[internal]
        try:
            result = await service.query(source_product(source,parameter),parameter,latitude,longitude)
        except Exception as exc:
            from .storage_dwd_points import failure_reason
            return dict(available=False,unavailable_code="temporarily_unavailable",reason=failure_reason(exc))
        if not result.get("available"):
            return result
        from .startup_recovery import mark_consumer_ready
        mark_consumer_ready(hass, source_product(source,parameter))
        values[internal] = {**result["value"],"station":result["station"],
            "distance_km":result["distance_km"],"source_kind":result["source_kind"],
            "referenced_models":result["referenced_models"],"attribution":result["attribution"]}
    return {**result,"provider":"dwd","values":values}
