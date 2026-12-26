# BUFR local descriptor compatibility table

TableB.json is a transformed subset of the ecCodes 2.10.0 element table
(Centre 78, subcentre 0, local table 8), under Apache License 2.0. See
LICENSE.ecCodes.txt and NOTICE.ecCodes.txt. Original upstream:
https://github.com/ecmwf/eccodes/blob/5fd46bca0dcb3a1f085ca3476c08d718077690cc/definitions/bufr/tables/0/local/8/78/0/element.table

WeatherRouter serializes 333 entries, excludes the two decision-threshold
descriptors not present in the tested compatibility inventory, and retains
the existing decoder convention that flag and code descriptors are numeric
code-table values for this compatibility table. TableD.json is empty.
The generated files are byte-identical to the already tested WeatherRouter
1.0.7 DEV assets. No observations, data source, decode logic or measurements
have been changed. Source attribution: ECMWF, WMO and Deutscher Wetterdienst.
The WeatherRouter project licence does not replace these third-party rights.
