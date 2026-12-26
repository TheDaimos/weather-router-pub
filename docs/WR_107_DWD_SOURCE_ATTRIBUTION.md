# DWD sources and attribution

Data source: Deutscher Wetterdienst (DWD).

- CDC station data: https://opendata.dwd.de/climate_environment/CDC/observations_germany/climate/10_minutes/
- CDC terms: https://opendata.dwd.de/climate_environment/CDC/Nutzungsbedingungen_German.pdf — CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/).
- MOSMIX: https://opendata.dwd.de/weather/local_forecasts/mos/MOSMIX_L/single_stations/
- SWIS road observations: https://opendata.dwd.de/weather/weather_reports/road_weather_stations/
- DWD national BUFR descriptor tables: https://opendata.dwd.de/weather/lib/bufr/bufrtables_ecCodes-local-dwd.tar.bz2
  - Archive SHA-256 recorded by the development source audit: 0893a78e9220fa26950e0c02de14609480b0f828d15e50a670bf94d7d5ac0c47.
  - The two repository JSON tables are a reformatted derivative of the official local descriptor tables (Centre 78, subcentre 0, table 8), not original WeatherRouter measurements.
  - For redistribution, the two JSON assets have been independently reproduced byte-for-byte from the Apache-2.0-licensed ecCodes 2.10.0 source, pinned to [commit 5fd46bca](https://github.com/ecmwf/eccodes/tree/5fd46bca0dcb3a1f085ca3476c08d718077690cc). [Source table](https://github.com/ecmwf/eccodes/blob/5fd46bca0dcb3a1f085ca3476c08d718077690cc/definitions/bufr/tables/0/local/8/78/0/element.table), Git blob `8581083514e0a06ea81b00bde491c06cea3aa257`. The conversion excludes two additional decision-threshold descriptors and retains the tested compatibility representation of flags as code-table values. Both JSON byte comparisons passed. Apache license and original ECMWF NOTICE are distributed beside the tables. No license assumption about the separate DWD tarball is required for this reproduction. See `scripts/reproduce_bufr_compatibility.py`.
- PyBufrKit 0.2.26 (MIT) and bitstring 4.3.1 (MIT) are installed dependencies, not embedded copies. See respective package licences.
- DWD terms and attribution: https://www.dwd.de/copyright

WeatherRouter performs transformations, capability routing and source validation. Project licence applies to original WeatherRouter material only; third-party rights remain unaffected.
