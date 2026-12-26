# WeatherRouter 1.0.7 FINAL

WeatherRouter is an independent optional Home Assistant integration. Existing consumers remain usable without it.

## Changes since 1.0.4

- Additional DWD station observations (CDC), point forecasts (MOSMIX), SWIS/GMA road observations and SWSMOS road forecasts. Source time, provenance, coverage and quality remain distinct; modeled values are not measurements.
- Expanded DWD warning coverage and radar/nowcast capabilities; explicit distinction between observation and forecast.
- Local source-data storage pool and diagnostics; OPERA and DWD retention and recovery.
- Export2Git confirms archive commits and identifies the installed release source. Diagnostic exports remain isolated from code repositories.
- Project catalogue: 251 distinct public data capability identifiers across 8 domains and 39 registered provider integrations; availability is regional and source-dependent.
- Existing moon engine and consumer APIs are retained. The Map Engine/PME is not included.

## Installation and compatibility

Existing public HACS repository: https://github.com/TheDaimos/weather-router-pub
Minimum HA version remains as declared in hacs.json. Public update path from 1.0.4 to 1.0.7; 1.0.7.3 DEV numerically exceeds 1.0.7 and requires the explicit channel switch rather than an automatic version upgrade.

## Release qualification

2,342 local automated tests passed, zero failed, one skipped, and 260 subtests passed. Two version-specific 1.0.4.2 frozen-snapshot assertions were executed separately on their historical source (three checks passed including name retention); they are not applicable to the 1.0.7 runtime. The 24 public tests passed. The local historical QA corrections were recovered from the approved previous FINAL audit; no runtime behavior was changed by that reconciliation. Operator reports the DEV build works in practical use; a complete independent real HA lifecycle and device/browser matrix has not been reproduced. No HA installation, restart, or production intervention is included. See [QA and release discipline](WR_FINAL_QA_CONTINUITY.md) and [DWD attribution](WR_107_DWD_SOURCE_ATTRIBUTION.md).

Original creator: Christian Köhler. Existing project licence, copyright and branding remain unchanged; rights of third parties remain unaffected.
