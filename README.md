<div align="center">

<img src="https://raw.githubusercontent.com/TheDaimos/weather-router-pub/main/custom_components/weather_router/frontend/assets/branding/weather-router-emblem.png" alt="WeatherRouter – Original-Emblem" width="166">

# WeatherRouter

### Eine Idee weiter gedacht.

**Intelligentes Wetter- und Gefahrenrouting für Home Assistant**

**Version 1.0.7 FINAL** · **Native Home-Assistant-Integration** · **Powered by independent weather sources**

*Konzept und Entwicklung · Christian Köhler*

[**Projektseite / Project website**](https://thedaimos.github.io/weather-router-pub/) · [**GitHub-Repository**](https://github.com/TheDaimos/weather-router-pub) · [**Releases**](https://github.com/TheDaimos/weather-router-pub/releases)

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
| 🛰️ | **39 registrierte Provider** | Acht Fachbereiche, darunter DWD, OPERA und NASA. |
| 🌦️ | **Mehrere Wetterdatenarten** | Niederschlag, Wind, Temperatur und synoptische Datenwege nach Providervertrag. |
| ⚡ | **Progressive Bereitstellung** | Verfügbare Ergebnisse nutzen, ohne andere Provider unnötig zu blockieren. |
| 🔬 | **Diagnose und Provenienz** | Auswahl, Gültigkeit und Datenherkunft nachvollziehen. |
| 🧭 | **Home-Assistant-Erlebnis** | Eigene Seitenleiste, WeatherRouter Lab und integrierte Projektvorstellung. |
| ✨ | **Consumer-Zusammenspiel** | Zusätzliche Datenwege für unterstützte GewitterRadar- und Weather-Station-Premium-Funktionen. |

<p align="center">
<img src="https://raw.githubusercontent.com/TheDaimos/weather-router-pub/main/assets/project-page/weatherrouter-routing-illustration-v1.png" alt="WeatherRouter – Routing-Konzept" width="800">
</p>

### Wetter, Warnungen und regionale Messdaten

| | Funktionsbereich | Daten und Möglichkeiten |
| :---: | --- | --- |
| 🌧️ | **Niederschlag & Radar** | DWD, OPERA, NASA und weitere geeignete Quellen; abgestufte Bereitstellung, Kartenmosaike und Herkunftsnachweise. Punkt-Nowcast mit 5-Minuten-Schritten bis zu 120 Minuten. |
| 🧭 | **Niederschlagsbewegung** | Ableitung von Zugrichtung, Geschwindigkeit und voraussichtlicher Annäherung aus DWD-Radardaten; fehlende Daten bleiben als Lücken erkennbar. |
| 🌡️ | **DWD-Stationsdaten & Prognosen** | CDC-Messwerte, MOSMIX-L, GMA/BUFR und regionale Stationsauswahl: bis zu acht umliegende DWD-Stationen in einem Radius von 5–100 km. |
| 🧊 | **Straßenzustand** | SWSMOS-Prognosen zu Straßenoberflächentemperatur und Straßenzustand einschließlich Zeitreihen; Messung und Vorhersage bleiben getrennt. |
| ⚠️ | **Amtliche Warnungen** | DWD-CAP, amtliche Warngebiete einschließlich Küsten- und Seewarngebieten, lokale und regionale Relevanz, Warnstufen, Quellenstatus und begrenzte Warnungshistorie. NINA-/LHP-Hochwassermeldungen mit räumlicher Filterung. |
| 🌊 | **Pegel & Hydrologie** | Optionale WSV-PEGELONLINE-Abfrage nach ausdrücklicher Einwilligung: Wasserstand über Pegelnullpunkt, Tendenz, amtliche Bezugsstufen, Entfernung und Richtung. Pegelmessung ist keine Hochwasserwarnung. |
| 🌙 | **Weitere Wetter- und Umweltinformationen** | Windfelder, Temperatur, Wolken und Satelliten, Isobaren und Hoch-/Tiefdruck, Blitzdaten, Sonne und Mond, Pollen, Naturgefahren sowie Bevölkerungsschutz – je nach Quelle und Freigabe. |

### Dynamischer Speicherpool

WeatherRouter verwaltet persistente Originaldaten und ausgewählte Historien in einem gemeinsam nutzbaren, konfigurierbaren Speicherpool (256–2048 MiB). Quellenbezogene Aufbewahrung, Prioritäten, Integritätsprüfung, Wiederanlauf und die Wiederverwendung vorhandener Daten sind Bestandteil des Konzepts. Wetterdateien liegen außerhalb regulärer Home-Assistant-Backups; Konfiguration und Einstellungen bleiben im Backup. Nicht jedes Produkt verwendet eine persistente Historie – einzelne Abfragen werden zusätzlich im Arbeitsspeicher gepuffert.

### Eine gemeinsame Datenbasis für mehrere Anwendungen

GewitterRadar und Weather Station Premium können WeatherRouter optional als gemeinsame Wetterdatenbasis verwenden. Die authentifizierte Consumer-Schnittstelle sowie die additive Python-Brücke ermöglichen auch serverseitige Abfragen und eigene Sensoren. Unterstützte Funktionen hängen von Consumer-Version, Freigaben, geografischer Abdeckung und Datenverfügbarkeit ab. Die Consumer bleiben ohne WeatherRouter eigenständig lauffähig.

### Schnellstart mit HACS

1. In **HACS → Benutzerdefinierte Repositories** dieses Repository als Typ **Integration** hinzufügen:  
   `https://github.com/TheDaimos/weather-router-pub`
2. **WeatherRouter 1.0.7 FINAL** nach Veröffentlichung über HACS installieren.
3. Home Assistant **vollständig neu starten**.
4. Unter **Einstellungen → Geräte & Dienste → Integration hinzufügen** WeatherRouter auswählen.
5. **WeatherRouter Lab** und die Seitenleiste öffnen; Providerstatus kontrollieren.

**Seitenleiste:** Unter **Einstellungen → Geräte & Dienste → WeatherRouter → Konfigurieren** lässt sich „In Seitenleiste anzeigen“ jederzeit ein- oder ausschalten. Die Provider-Einstellungen bleiben erhalten.

**Neuinstallation:** Die 39 registrierten Provider sind grundsätzlich standardmäßig aktiviert. Fachliche, wissenschaftliche, lizenzrechtliche und technische Freigaben bleiben wirksam – *aktiviert* bedeutet nicht automatisch *momentan verfügbar*. Gespeicherte Einstellungen bestehender Installationen werden nicht bewusst überschrieben.

### Mehr erfahren

**[Offizielle Projektseite öffnen](https://thedaimos.github.io/weather-router-pub/)** · **[GitHub-Quellcode ansehen](https://github.com/TheDaimos/weather-router-pub)** · **[Releases](https://github.com/TheDaimos/weather-router-pub/releases)**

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
| 🛰️ | **39 registered providers** | Eight domains, including DWD, OPERA and NASA. |
| 🌦️ | **Weather data pathways** | Precipitation, wind, temperature and synoptic information, subject to source contracts. |
| ⚡ | **Progressive results** | Make available data useful while independent sources continue updating. |
| 🔬 | **Diagnostics & provenance** | Understand selected sources, validity and fallback decisions. |
| 🧭 | **Home Assistant integration** | Sidebar entry, WeatherRouter Lab and an offline project overview. |
| ✨ | **Consumer interoperability** | Extended data pathways for supported GewitterRadar and Weather Station Premium features. |

### Weather, warnings and regional observations

| | Capability | Data and features |
| :---: | --- | --- |
| 🌧️ | **Precipitation & radar** | DWD, OPERA, NASA and other eligible sources; progressive delivery, map mosaics and provenance. Point nowcast in 5-minute steps up to 120 minutes. |
| 🧭 | **Precipitation motion** | DWD radar-derived direction, speed and estimated arrival; missing data remains distinguishable from dry conditions. |
| 🌡️ | **DWD observations & forecasts** | CDC measurements, MOSMIX-L, GMA/BUFR and regional station selection: up to eight nearby DWD stations within 5–100 km. |
| 🧊 | **Road conditions** | SWSMOS road surface temperature and condition forecasts including time series; observations and forecasts remain distinct. |
| ⚠️ | **Official warnings** | DWD CAP and official warning areas including coastal and marine areas, local and regional relevance, warning levels, source status and bounded warning history. Spatial filtering of NINA/LHP flood alerts. |
| 🌊 | **Gauges & hydrology** | Optional WSV PEGELONLINE queries with explicit consent: water level above gauge zero, trend, official reference classifications, distance and direction. A gauge reading is not a flood warning. |
| 🌙 | **Further weather and environmental information** | Wind fields, temperature, clouds and satellite imagery, isobars and pressure centres, lightning, sun and moon, pollen, natural hazards and civil protection, subject to source coverage and permissions. |

### Dynamic storage pool

WeatherRouter manages persistent originals and selected histories in a shared, configurable storage pool (256–2048 MiB). Source-specific retention, priorities, integrity checks, recovery and reuse of existing data form part of the design. Weather files are excluded from regular Home Assistant backups; configuration and settings remain included. Not every product uses a persistent history; some requests additionally use short-lived memory caches.

### A shared data foundation for multiple applications

GewitterRadar and Weather Station Premium can optionally use WeatherRouter as a common weather data foundation. The authenticated consumer interface and additive Python bridge also support server-side requests and sensors. Supported features depend on consumer version, permissions, geographic coverage and data availability. Consumers continue to function independently without WeatherRouter.

### Install with HACS

1. Add `https://github.com/TheDaimos/weather-router-pub` under **HACS → Custom repositories** as an **Integration**.
2. Install **WeatherRouter 1.0.7 FINAL** via HACS once published.
3. **Fully restart** Home Assistant.
4. Go to **Settings → Devices & services → Add integration** and select **WeatherRouter**.
5. Open WeatherRouter Lab and check the provider status.

On fresh installations, all 39 registered providers are enabled by default. Scientific, licensing, availability and release gates remain in force; *enabled* does not imply *currently delivering data*.

**[Explore the official website](https://thedaimos.github.io/weather-router-pub/)** · **[Browse the GitHub repository](https://github.com/TheDaimos/weather-router-pub)** · **[Releases](https://github.com/TheDaimos/weather-router-pub/releases)**

---

## Qualität, Datenschutz & Lizenz / Quality, privacy & license

- **Release-Basis / Release baseline:** Entwicklungsstand 1.0.7.3 DEV als technische Grundlage der vorgesehenen V1.0.7 FINAL. / Development version 1.0.7.3 DEV is the technical basis of the intended V1.0.7 FINAL.
- **Qualität / Quality:** Quell-, Paket-, Vertrags- und reale Geräteabnahmen sind getrennte Nachweise. Verfügbarkeit und Vollständigkeit hängen von der jeweiligen Datenquelle ab; fehlende Daten werden nicht als sichere Entwarnung oder Nullmessung ausgegeben. / Source, package, contract and real-device validation are separate forms of evidence. Availability and completeness depend on the source; missing data is not reported as an all-clear or zero measurement.
- **[Releases und jeweilige Prüfberichte / Releases and associated verification reports](https://github.com/TheDaimos/weather-router-pub/releases)**

- **Datenschutz / Privacy:** Private Realtests, Export2Git und instanzbezogene Diagnose-Exporte werden nicht öffentlich verteilt. / Private real-world test exports and instance diagnostics are excluded from this distribution.
- **[Gemeinschaftslizenz Modell B / Community License Model B](https://github.com/TheDaimos/weather-router-pub/blob/v1.0.0/LICENSE.md)**

<div align="center">

---

**WeatherRouter · Eine Idee weiter gedacht.**

Copyright © 2026 **Christian Köhler** · Konzept und Entwicklung

</div>
