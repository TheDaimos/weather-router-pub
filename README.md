<div align="center">

<img src="https://raw.githubusercontent.com/TheDaimos/weather-router-pub/main/custom_components/weather_router/frontend/assets/branding/weather-router-emblem.png" alt="WeatherRouter – Original-Emblem" width="166">

# WeatherRouter

### Eine Idee weiter gedacht.

**Intelligentes Wetter- und Gefahrenrouting für Home Assistant**

**Version 1.0.7 FINAL** · **Native Home-Assistant-Integration** · **Powered by independent weather sources**

*Konzept und Entwicklung · Christian Köhler*

[**Projektseite / Project website**](https://thedaimos.github.io/weather-router-pub/) · [**GitHub-Repository**](https://github.com/TheDaimos/weather-router-pub) · [**Release v1.0.7**](https://github.com/TheDaimos/weather-router-pub/releases/tag/v1.0.7)

**[Deutsch](#deutsch--weatherrouter-entdecken) · [English](#english--discover-weatherrouter)**

</div>

---

<a id="deutsch--weatherrouter-entdecken"></a>
## 🇩🇪 Deutsch · WeatherRouter entdecken

> **Wetterdaten intelligent verbinden.** Die Anwendung beschreibt ihren Bedarf – WeatherRouter findet unter geeigneten, freigegebenen Quellen die passende Datenressource.

WeatherRouter verbindet Wetter-, Umwelt- und Gefahrenquellen mit einer **zentralen, nachvollziehbaren Consumer-Schnittstelle**. Statt einen Provider fest zu verdrahten, berücksichtigt der Router Datenart, räumliche Abdeckung, Aktualität und fachliche Eignung. Die Entscheidung bleibt über Diagnose- und Provenienzinformationen nachvollziehbar.

### Was WeatherRouter besonders macht

| | Funktion | Ihr Mehrwert |
| :---: | --- | --- |
| 🌐 | **Providerneutrales Routing** | Datenquellen nach fachlichem Bedarf statt nach festgelegtem Namen auswählen. |
| 🛰️ | **39 registrierte Provider** | Quellen wie DWD, OPERA und NASA; mehrere Datenfunktionen je Anbindung. |
| 🌦️ | **Mehrere Wetterdatenarten** | Niederschlag, Wind, Temperatur und synoptische Datenwege nach Providervertrag. |
| ⚡ | **Progressive Bereitstellung** | Verfügbare Ergebnisse nutzen, ohne andere Provider unnötig zu blockieren. |
| 🔬 | **Diagnose und Provenienz** | Auswahl, Gültigkeit und Datenherkunft nachvollziehen. |
| 🧭 | **Home-Assistant-Erlebnis** | Eigene Seitenleiste, WeatherRouter Lab und integrierte Projektvorstellung. |
| ✨ | **GewitterRadar-Zusammenspiel** | Zusätzliche fachliche Datenwege für unterstützte GewitterRadar-Funktionen. |

<!-- PROJECT-BENEFITS-DE:START -->
### Konkrete Funktionen und Vorteile

**251 Datenfunktionen · 8 Fachbereiche · 39 Provider-Anbindungen**

Ein Beispiel ist der DWD: Sein Katalog umfasst Niederschlagsradar, Gewitterzellen, Blitzdichte, amtliche Wetterwarnungen und Modellfelder für Niederschlag, Temperatur und Wind. Weitere Quellen wie OPERA und NASA ergänzen den Datenzugang.

| Fachbereiche | Datenfunktionen | Ihr Nutzen |
| --- | ---: | --- |
| Wetter | 99 | Regenradar, kurzfristige Niederschlagsentwicklung, Wetterprognosen, Messwerte, Satellitenbilder, Blitzinformationen und UV. |
| Pollen | 6 | Informationen zu Erle, Birke, Gräsern, Beifuß, Olive und Ambrosia. |
| Naturgefahren | 20 | Informationen zu Hochwasser, Erdbeben, Vulkanaktivität, Tsunami und tropischen Wirbelstürmen. |
| Bevölkerungsschutz | 1 | Zusammengeführte amtliche Meldungen, etwa zu Bränden, Evakuierungen und Infrastrukturausfällen. |
| Öffentliche Sicherheit | 1 | Amtliche Sicherheits- und Polizeimeldungen. |
| Luftfahrt | 3 | Flugwetterwarnungen wie SIGMET, AIRMET und G-AIRMET. |
| Sonne und Weltraum | 33 | Sonnenbilder, Polarlichtdaten, Sonnen- und Mondzeiten, Mondkarten und ISS-Livebilder. |
| Artenvorkommen | 88 | Vorkommensdaten und Nachweisdichten zu Arten und Wildtieren. Keine Aussage über eine akute Gefahr oder die Populationsgröße. |

Die Zahlen beschreiben den registrierten Katalogumfang. Welche Daten tatsächlich nutzbar sind, hängt von Region, Quellenfreigabe, Aktualität und der unterstützenden Anwendung ab. Eine Datenfunktion kann mehrere Anbieter haben und wird trotzdem nur einmal gezählt.

Katalogstand: WeatherRouter 1.0.7. [Funktionskatalog](https://github.com/TheDaimos/weather-router-pub/blob/e8d3d3b53fece91a5f13b80bbb3599d5066ddf0a/custom_components/weather_router/consumer_capability_map.json) · [Providerregister](https://github.com/TheDaimos/weather-router-pub/blob/e8d3d3b53fece91a5f13b80bbb3599d5066ddf0a/custom_components/weather_router/providers/registry.json) · [DWD](https://github.com/TheDaimos/weather-router-pub/blob/e8d3d3b53fece91a5f13b80bbb3599d5066ddf0a/custom_components/weather_router/dwd_point_catalog.py).

<!-- PROJECT-BENEFITS-DE:END -->
<p align="center">
<img src="https://raw.githubusercontent.com/TheDaimos/weather-router-pub/main/assets/project-page/weatherrouter-routing-illustration-v1.png" alt="WeatherRouter – Routing-Konzept" width="800">
</p>

### Neu in Version 1.0.7

- DWD-Warngebiete und nachvollziehbare örtliche Warnungszuordnung.
- Niederschlagsentwicklung, regionale Stationsdaten und Straßenwetter.
- Optionaler Pegelabruf über WSV PEGELONLINE.
- Begrenzter, persistenter Wetterdatenpool außerhalb der üblichen HA-Backups.
- Erweiterte optionale Schnittstelle für Weather Station Premium und andere Consumer.

### Schnellstart mit HACS

1. In **HACS → Benutzerdefinierte Repositories** dieses Repository als Typ **Integration** hinzufügen:  
   `https://github.com/TheDaimos/weather-router-pub`
2. **WeatherRouter 1.0.7 FINAL** installieren.
3. Home Assistant **vollständig neu starten**.
4. Unter **Einstellungen → Geräte & Dienste → Integration hinzufügen** WeatherRouter auswählen.
5. **WeatherRouter Lab** und die Seitenleiste öffnen; Providerstatus kontrollieren.

**Seitenleiste:** Unter **Einstellungen → Geräte & Dienste → WeatherRouter → Konfigurieren** lässt sich „In Seitenleiste anzeigen“ jederzeit ein- oder ausschalten. Die Provider-Einstellungen bleiben erhalten.

**Neuinstallation:** Die 39 registrierten Provider sind grundsätzlich standardmäßig aktiviert. Fachliche, wissenschaftliche, lizenzrechtliche und technische Freigaben bleiben wirksam – *aktiviert* bedeutet nicht automatisch *momentan verfügbar*. Gespeicherte Einstellungen bestehender Installationen werden nicht bewusst überschrieben.

### Mehr erfahren

**[Offizielle Projektseite öffnen](https://thedaimos.github.io/weather-router-pub/)** · **[GitHub-Quellcode ansehen](https://github.com/TheDaimos/weather-router-pub)** · **[FINAL-Release](https://github.com/TheDaimos/weather-router-pub/releases/tag/v1.0.7)**

Direkte Adressen, falls HACS externe Markdown-Links falsch auflöst:

- Projektseite: https://thedaimos.github.io/weather-router-pub/
- Repository: https://github.com/TheDaimos/weather-router-pub

---

<a id="english--discover-weatherrouter"></a>
## 🇬🇧 English · Discover WeatherRouter

> **Connecting weather data intelligently.** Applications describe what they need; WeatherRouter selects a suitable resource from eligible, authorized sources.

WeatherRouter gives Home Assistant a **provider-neutral gateway for weather, environmental and hazard information**. It evaluates semantic compatibility, geographic coverage, freshness and availability rather than hard-coding a single data provider. Diagnostic and provenance information help explain the result.

### Highlights

| | Capability | Benefit |
| :---: | --- | --- |
| 🌐 | **Provider-neutral routing** | Select sources based on the requested capability. |
| 🛰️ | **39 registered providers** | Sources include DWD, OPERA and NASA, with multiple capabilities per integration. |
| 🌦️ | **Weather data pathways** | Precipitation, wind, temperature and synoptic information, subject to source contracts. |
| ⚡ | **Progressive results** | Make available data useful while independent sources continue updating. |
| 🔬 | **Diagnostics & provenance** | Understand selected sources, validity and fallback decisions. |
| 🧭 | **Home Assistant integration** | Sidebar entry, WeatherRouter Lab and an offline project overview. |
| ✨ | **GewitterRadar interoperability** | Extended weather capabilities for supported GewitterRadar features. |

<!-- PROJECT-BENEFITS-EN:START -->
### Concrete capabilities and benefits

**251 Data capabilities · 8 Domains · 39 Provider integrations**

DWD is one example: its catalogue includes precipitation radar, thunderstorm cells, lightning density, official weather warnings and model layers for precipitation, temperature and wind. Other sources, including OPERA and NASA, extend the available data pathways.

| Domains | Data capabilities | Your benefit |
| --- | ---: | --- |
| Weather | 99 | Rain radar, short-term precipitation development, forecasts, observations, satellite imagery, lightning information and UV. |
| Pollen | 6 | Information on alder, birch, grass, mugwort, olive and ragweed. |
| Natural hazards | 20 | Information on floods, earthquakes, volcanic activity, tsunamis and tropical cyclones. |
| Civil protection | 1 | Aggregated official messages, including fires, evacuations and infrastructure outages. |
| Public safety | 1 | Official safety and police messages. |
| Aviation | 3 | Aviation weather advisories such as SIGMET, AIRMET and G-AIRMET. |
| Sun and space | 33 | Solar imagery, aurora data, sun and moon times, lunar maps and live ISS imagery. |
| Species occurrence | 88 | Occurrence records and reporting densities for species and wildlife. These do not establish an immediate danger or population size. |

These figures describe the registered catalogue. Actual usability depends on region, source eligibility, freshness and application support. A data capability can have several providers and is still counted only once.

Catalogue baseline: WeatherRouter 1.0.7. [Capability catalogue](https://github.com/TheDaimos/weather-router-pub/blob/e8d3d3b53fece91a5f13b80bbb3599d5066ddf0a/custom_components/weather_router/consumer_capability_map.json) · [Provider registry](https://github.com/TheDaimos/weather-router-pub/blob/e8d3d3b53fece91a5f13b80bbb3599d5066ddf0a/custom_components/weather_router/providers/registry.json) · [DWD](https://github.com/TheDaimos/weather-router-pub/blob/e8d3d3b53fece91a5f13b80bbb3599d5066ddf0a/custom_components/weather_router/dwd_point_catalog.py).

<!-- PROJECT-BENEFITS-EN:END -->
### New in version 1.0.7

- DWD warning area resolution and traceable local warning assessment.
- Precipitation nowcast, regional station data and road weather.
- Optional WSV PEGELONLINE gauge retrieval.
- Bounded persistent weather data storage outside the usual HA backups.
- Extended optional interface for Weather Station Premium and other consumers.

### Install with HACS

1. Add `https://github.com/TheDaimos/weather-router-pub` under **HACS → Custom repositories** as an **Integration**.
2. Install **WeatherRouter 1.0.7 FINAL**.
3. **Fully restart** Home Assistant.
4. Go to **Settings → Devices & services → Add integration** and select **WeatherRouter**.
5. Open WeatherRouter Lab and check the provider status.

On fresh installations, all 39 registered providers are enabled by default. Scientific, licensing, availability and release gates remain in force; *enabled* does not imply *currently delivering data*.

**[Explore the official website](https://thedaimos.github.io/weather-router-pub/)** · **[Browse the GitHub repository](https://github.com/TheDaimos/weather-router-pub)** · **[FINAL release](https://github.com/TheDaimos/weather-router-pub/releases/tag/v1.0.7)**

---

## Qualität, Datenschutz & Lizenz / Quality, privacy & license

- **Release-Basis / Release baseline:** WR `1.0.7.3 DEV` · Loader `360` → `1.0.7 FINAL` · `1.0-loader-360`.
- **Qualität / Quality:** 2.342 lokale Prüfungen bestanden, 0 fehlgeschlagen (1 übersprungen; zwei historische Freeze-Tests separat). / 2,342 local tests passed, 0 failed (1 skipped; two historical freeze tests executed separately).
- **[Verbindliche FINAL-Prüfkontinuität / FINAL QA continuity](docs/WR_FINAL_QA_CONTINUITY.md)**
- **Datenschutz / Privacy:** Private Realtests, Export2Git und instanzbezogene Diagnose-Exporte werden nicht öffentlich verteilt. / Private real-world test exports and instance diagnostics are excluded from this distribution.
- **[Gemeinschaftslizenz Modell B / Community License Model B](https://github.com/TheDaimos/weather-router-pub/blob/v1.0.0/LICENSE.md)**

<div align="center">

---

**WeatherRouter · Eine Idee weiter gedacht.**

Copyright © 2026 **Christian Köhler** · Konzept und Entwicklung

</div>
