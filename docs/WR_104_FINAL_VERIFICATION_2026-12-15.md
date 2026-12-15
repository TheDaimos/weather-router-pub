# WeatherRouter 1.0.4 FINAL – Kandidatenprüfung

Stand: 15.12.2026 · Status: **WeatherRouter 1.0.4 FINAL veröffentlicht**, Geräteabnahme bleibt getrennt.

## Quelle und Autorisierung
Geprüfte private Quelle: `TheDaimos/weather-router-dev@review/wr-1.0.4.2-final-stabilization-2026-12-15`, HEAD `280681ab95e880a26f3a3fdf3a2ef726482f68f4`, Funktionsfix `3bf7e4a7776e579591b4e6b64bee952cbc2c0464`.
Betreiber bestätigt: ausschließlich bestehendes Eigenwerk, Lizenz und zentrale Veröffentlichungsbedingungen unverändert. V1.0.3 FINAL in `weather-router-pub` bleibt Grundlage. Keine neue DWD-Entwicklung.

## Technische Beweislage
- Unveränderte private geprüfte Source-Basis: 2.184/2.184 lokale Tests grün, 260 Unterprüfungen, 180 gesonderte Regressionen, SCI09 security/all, Struktur und Node grün. Diese Tests wurden **vor** der hier erforderlichen Versions-/Kanalumstellung auf 1.0.4 ausgeführt; ein identischer FINAL-Testlauf ist gesondert nachzuweisen.
- Der Transfer übernimmt exakt die 184 Runtime-Dateien des gepinnten privaten Prüfstands, davon 160 Git-Blobs bereits identisch zur V1.0.3-Distribution; 24 geänderte oder neue Dateien. Technische Abweichungen zur geprüften privaten Quelle werden ausschließlich für Versions-/Kanalidentität zugelassen: `manifest.json`, `const.py` (Kommentar), `__init__.py` (Frontendrevision), `frontend/weather-router-lab-dev-loader.js` und `frontend/weather-router-lab.js`. Alle übrigen Source-Blobs müssen exakt mit der gepinnten Quelle übereinstimmen.
- Auslieferungsversion `1.0.4`, bisheriger Loader `1.0-loader-336`; Consumer-Verträge bleiben unabhängig. Kein aktiver DWD-/OPERA-Hotpath oder Zeitstandard geändert.
- Operative Zeitpolitik 1650/1651/3600 s, synthetische SCI09-Vektoren 900 s.
- V1.0.3 FINAL-Lizenzdateien `LICENSE.md`, `COPYRIGHT.md`, `BRANDING.md`, `hacs.json` bleiben unberührt. Keine Änderungen vorhandener Projektseitenassets.
- Nachweis der realen schnellen DWD-/OPERA-Installation bezieht sich auf DEV VM109 mit der Vorversion; keine neue vergleichbare reale HA-/Browser-Latenzprüfung des FINAL-Kandidaten behaupten.
- Keine privaten GitHub Actions. Der öffentliche Prüfworkflow ist nur für diesen öffentlichen isolierten Releasevorbereitungszweig vorgesehen.
- Der funktionierende private Branch `deploy/dev`, der Rückfallbranch und PROD bleiben unverändert.

## Abnahmekette vor Veröffentlichung
1. [x] 184 Runtime-Blobs geprüft: 179 identisch mit der privaten QA-Quelle, exakt fünf zugelassene Versions-/Anzeigeanpassungen.
2. [x] Öffentliche Kandidaten-QA grün: [Run 49489292472](https://github.com/TheDaimos/weather-router-pub/actions/runs/49489292472). Nicht identisch mit der vollständigen privaten Testsuite.
3. [x] Lizenz, Copyright, Branding und HACS-Dateien byteidentisch zur bisherigen 1.0.3 FINAL. [ ] Reales Update/HA-Rollback der neuen FINAL noch nicht geprüft.
4. [x] Versions-, README-, Manifest- und Quellidentität der neuen 1.0.4 FINAL geprüft; 1.0-loader-336.
5. [x] [Release v1.0.4](https://github.com/TheDaimos/weather-router-pub/releases/tag/v1.0.4) veröffentlicht, [Publisher Run 49489728509](https://github.com/TheDaimos/weather-router-pub/actions/runs/49489728509) grün. ZIP und SHA256SUMS veröffentlicht; Tag zeigt auf `e5f363cdf5a6b7e815cea34d04a4a147b293d13a`. V1.0.3 erhalten. Eine externe erneute ZIP-Byteprüfung ist noch nicht nachgewiesen.
6. [ ] Betreiberabnahme echter Installationen als separate Evidenz; keine Behauptung realer HA-Fresh-Install-/PROD-Tests ohne tatsächlichen Nachweis.

## Rückfall
`v1.0.3` bleibt die veröffentlichte Vorgängerversion; privater betriebsfähiger Rückfall `protected/wr-1.0.4.2-loader336-2026-12-14` bleibt unangetastet. Kein automatischer Rollback einer HA-Installation.

## Tatsächlich veröffentlichte Artefakte (15.12.2026)

- GitHub-Release: https://github.com/TheDaimos/weather-router-pub/releases/tag/v1.0.4 · veröffentlicht 07:38:36 UTC, kein Draft/Prerelease.
- `WeatherRouter-1.0.4-FINAL.zip`: 2.236.183 Bytes, GitHub-Asset-SHA256 `14e7551c371b38584c7f74d6907d4c6965054baba357f04bd21b80fae9acd2bf`.
- `SHA256SUMS`: 96 Bytes, GitHub-Asset-SHA256 `430c431801889c6ffa951a21e44f2722e8d234041d7a3a4ee574539ad0fdd391`.
- Publikationslauf [49489728509](https://github.com/TheDaimos/weather-router-pub/actions/runs/49489728509): ZIP-Integrität und `sha256sum -c` bestanden, Release inkl. zweier Dateien nachträglich über die GitHub API bestätigt.
- Erster Publisher-Lauf 49489415714 baute das ZIP erfolgreich, aber Release-API verweigerte wegen GitHub-Workflowberechtigungen (HTTP 403) den zunächst auf einen älteren Workflow-Commit gerichteten Tag. Veröffentlichung im korrigierten Lauf erfolgreich.
- DEV/DRA, geschützter Rückfallbranch und PROD unverändert. HA-Geräte-/Upgrade-/Rollback-Abnahme **nicht** nachträglich als durchgeführt ausgeben.
