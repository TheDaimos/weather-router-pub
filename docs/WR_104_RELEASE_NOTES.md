# WeatherRouter 1.0.4 FINAL

WeatherRouter 1.0.4 ist die geprüfte Nachfolgeversion von 1.0.3 FINAL. Die bestehende Architektur, Lizenz, Provider und Consumer-Schnittstellen bleiben erhalten.

## DWD und OPERA wieder zuverlässig
Die Wiederherstellung des DWD-Radars nach fehlgeschlagenem kaltem Coverage-Abruf ist verbessert: Nach der bestehenden Wartezeit erhält der Dienst einen begrenzten erneuten Versuch. Ungültige WMS-Antworten werden nicht mehr als nutzbare Coverage gespeichert. Die bestehende TLS-Prüfung bleibt aktiv.

Für OPERA lassen sich die primäre und alternative Datenadresse jetzt direkt in WeatherRouter verwalten und prüfen. Die Quellenprüfung und der erlaubte Ersatzweg helfen, wenn ein Listing ausfällt. Vorhandene wissenschaftliche Freigaben, Originaldatenprüfungen, Zeitgrenzen und die aktive ODIM-/HDF5-Verarbeitung bleiben erhalten.

## Diagnostik und Stabilität
Export2Git berücksichtigt nun die begrenzte OPERA-Quellenhistorie und die DWD-WMS-/Cache-/Backoff-Diagnostik; private Daten werden weiterhin vor dem Export geprüft und redigiert. Eine ausdrücklich gespeicherte OPERA-Monitor-AUS-Einstellung bleibt auch nach Neustart wirksam. Zwei fehlende Zeitparameter in einem nicht aktivierten CoG-Pfad und im administrativen SCI09-Selbsttest wurden korrigiert.

Die operative Altersrichtlinie bleibt unverändert: 1.650 s Standard, 1.651 s Stale-Grenze und maximal 3.600 s ausdrücklich erlaubte historische Bereitstellung. Die 900 s in SCI09 sind nur synthetische Selbsttestvektoren.

## Qualität und Herkunft
Technische Basis: privat geprüfte WeatherRouter-Version 1.0.4.2 DEV / Loader 336, gezielter Stabilisierungscommit `3bf7e4a7776e579591b4e6b64bee952cbc2c0464`. Lokaler Quellstand: 2.184 Tests und 260 Unterprüfungen bestanden; 180 zusätzliche gezielte Regressionstests bestanden; SCI09 security/all, Strukturtest und Node-Exporte grün. Nur drei Runtime-Dateien beziehungsweise fünf inhaltliche Zeilen waren für die Stabilisierung geändert; die DWD-/OPERA-Hotpaths blieben byteidentisch.

Für die öffentliche FINAL-Fassung wurden nur fünf Dateien für Versions-/Kanalbezeichnungen angepasst; die übrigen 179 Runtime-Dateien sind byteidentisch zur geprüften privaten Quelle. Der öffentliche Releasekandidat `8e9d76e12946f249eabaeed6b0885d014de20c54` bestand die unabhängige öffentliche QA einschließlich der vorhandenen FINAL-Tests, JavaScript-/Python-Syntax, Paketumfang, HACS-Metadaten und ZIP-/Prüfsummenprüfung: [Kandidaten-QA](https://github.com/TheDaimos/weather-router-pub/actions/runs/49489033864).

Die positiven DWD-/OPERA-Realbeobachtungen stammen aus der HA-DEV-Installation der vorangehenden technischen Version. Eine zusätzliche vollständige reale HA-/Android-/iPad-Neuinstallationsmatrix speziell mit diesem FINAL-Paket wurde nicht durchgeführt.

## Installation und Aktualisierung
Bestehende WeatherRouter-Installationen über das öffentliche Custom-Repository `TheDaimos/weather-router-pub` beziehungsweise den bisherigen HACS-Installationsweg aktualisieren. Nach dem Update Home Assistant neu starten; gespeicherte Optionen und vorhandene Dienste bleiben erhalten. Vor einem Update ein HA-Backup anfertigen. Die vorherige [1.0.3 FINAL](https://github.com/TheDaimos/weather-router-pub/releases/tag/v1.0.3) bleibt als Rückfallversion verfügbar.

Copyright und Gemeinschaftslizenz, urheberrechtliche Hinweise sowie die Nutzungsbedingungen sind **unverändert** gegenüber 1.0.3 FINAL. Die Veröffentlichung umfasst keine neue DWD-Kernentwicklung für Weather Station Premium.
