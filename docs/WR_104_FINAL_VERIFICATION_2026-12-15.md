# WeatherRouter 1.0.4 FINAL – Kandidatenprüfung

Stand: 15.12.2026 · Status: isolierte Vorbereitung / keine Veröffentlichung allein durch dieses Dokument.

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
1. [ ] Git-Trees/184 Runtime-Blobs gegen private Quelle und genau fünf autorisierte Metadaten-/Anzeigeausnahmen unabhängig prüfen.
2. [ ] Öffentliche Kandidaten-QA tatsächlich erfolgreich; Workflow/Commit/Artefakte und Prüfsummen nachweisen. Der öffentliche Prüflauf ist nicht die vollständige private Testsuite.
3. [ ] V1.0.3-FINAL-Vertrag, HACS, Installation und Lizenz dokumentiert vergleichen, reale Upgrade-/Rollback-Risiken prüfen.
4. [ ] Genaue Veröffentlichungskandidaten-SHA, Release-Namen und README-/Metadaten-Konsistenz prüfen.
5. [ ] Veröffentlichung nur vom exakt geprüften Codebestand in `TheDaimos/weather-router-pub` als `v1.0.4`, ohne alte `v1.0.3`-Assets zu überschreiben; danach GitHub-Release/ZIP/SHA256/Source-Tag unabhängig prüfen.
6. [ ] Betreiberabnahme echter Installationen als separate Evidenz; keine Behauptung realer HA-Fresh-Install-/PROD-Tests ohne tatsächlichen Nachweis.

## Rückfall
`v1.0.3` bleibt die veröffentlichte Vorgängerversion; privater betriebsfähiger Rückfall `protected/wr-1.0.4.2-loader336-2026-12-14` bleibt unangetastet. Kein automatischer Rollback einer HA-Installation.