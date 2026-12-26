# WeatherRouter-Projektseite · Funktionen und Vorteile · 26.12.2026

Christian Köhler, ursprünglicher Schöpfer und Projektgründer.

## Umfang

Ausgang: öffentlicher Commit `e3dd8211d5f47eda4fd687936d1463fb92363bb4`, WeatherRouter 1.0.4 FINAL. Dieser Auftrag ergänzt ausschließlich Projektseite, Übersetzungen, README und die zugehörigen Dokumentations-/Prüfwerkzeuge. Integrations-Runtime, Manifest, HACS-Konfiguration, Lizenz-/Brandingdokumente, Release-Workflows, vorhandene Tags und Releases werden nicht verändert. Keine Software-FINAL-Freigabe oder Installation.

GitHub Pages veröffentlicht laut lesender Pages-Abfrage aus `main` und `/`. Die Darstellung wird deshalb dort aktualisiert; keine neue Entwicklungs-/Versionslinie.

## Darstellung

Die bisherige Aussage „Eight domains, including DWD, OPERA and NASA“ vermischte Fachbereiche und Anbieter. Das deutsche und englische README unterscheiden nun Anbieter-Anbindungen von Datenfunktionen und erklären den Nutzen je Fachbereich. Die Projektseite erhält sichtbare Gesamtzahlen, einen eigenen Vorteile-Einstieg in der Navigation, konkrete DWD-Beispiele und acht ausführlichere Themenkarten. Alle sieben vorhandenen Seitensprachen sind ergänzt: Deutsch, Englisch, Französisch, Spanisch, Italienisch, Niederländisch und Polnisch.

Die Gesamtzahlen und Bereichszahlen werden aus den tatsächlichen öffentlichen Quelldateien erzeugt:

| Fachbereich | Katalogisierte Datenfunktionen |
| --- | ---: |
| Wetter | 78 |
| Pollen | 6 |
| Naturgefahren | 20 |
| Bevölkerungsschutz | 1 |
| Öffentliche Sicherheit | 1 |
| Luftfahrt | 3 |
| Sonne und Weltraum | 33 |
| Artenvorkommen | 88 |
| **Gesamt** | **230** |

Dazu kommen **39 Provider-Anbindungen in acht Fachbereichen**. Eine eindeutige öffentliche Capability-ID zählt einmal, auch wenn mehrere Anbieter sie liefern. Provider-Anbindungen sind Registry-Einträge aus Modul und Klasse; die drei NINA-Adapter im gemeinsamen Modul bleiben verschiedene Anbindungen. Anzahl und Nutzen sind nicht gleichbedeutend mit garantierter aktueller Verfügbarkeit oder fertigen Funktionen in jeder Consumer-Anwendung. Diese Einschränkung steht sichtbar auf der Webseite und im README. Arten-Nachweise sind keine akuten Gefahrenmeldungen und keine Populationsgrößen.

## Reproduzierbare Pflege

`python scripts/build_project_benefits.py` erzeugt markierte HTML-/README-Abschnitte, `assets/project-page/benefits-catalog.json` und `benefits-i18n.js`.

`python scripts/build_project_benefits.py --check` erkennt veraltete Ausgaben. Als Inputs dienen ausschließlich die committed Dateien `custom_components/weather_router/consumer_capability_map.json`, `providers/registry.json` und `manifest.json`; keine Providerabrufe oder HA-Importe. Die öffentliche Quellen-Provenienz enthält je Datei den tatsächlichen letzten Änderungscommit und SHA-256. Die Sprachdatei erhält einen inhaltsabhängigen Cache-Parameter. Redaktionelle Texte liegen in `assets/project-page/benefits-copy.json`; bestehende Übersetzungen werden nur um diese Texte ergänzt.

Bei einem späteren öffentlichen Stand, insbesondere dem geplanten 1.0.5 FINAL, sind Zahlen und Beschreibungen gegen dessen committed Katalog erneut zu erzeugen und fachlich zu prüfen. Dieser Seitenauftrag bestätigt keine 1.0.5-Kompatibilität von WSP und verändert keine WSP-Datei.

## Gezielte Prüfung

- Generator und `--check` bestanden: 39 Anbindungen, acht Bereiche, 230 eindeutige Datenfunktionen; sämtliche deklarierten IDs haben Provider-Zuordnungen.
- `node --check assets/project-page/benefits-i18n.js` und `node --check assets/project-page/i18n.js` bestanden.
- `node scripts/test_project_benefits.cjs`: tatsächlicher Edge-Browser und der vorhandene Sprachwahlschalter. Sieben Sprachen bei 1280px, Deutsch/Englisch zusätzlich bei 768/390/320px. 13 gezielte Kombinationen mit Feld-/Text-/Summenprüfung und Browserbildern. Abschließende Ergebnisse im QA-Nachweis.
- Mobile Kennzahlen und Navigation werden mit ausreichender Breite angeordnet; keine neuen Rastergrafiken, keine veränderten Originalbilder oder Signaturen.
- Integrationscode-/Lizenz-/Workflow-Erhaltung vor Commit prüfen. Vorhandene private Importdateien außerhalb der Änderung bleiben ungetrackt.

Die Veröffentlichung wird erst nach lokalem Browsernachweis gepusht. Ein frischer Remote-Abgleich sowie der tatsächliche Pages-Build und die ausgelieferte öffentliche Seite sind nach dem Push zu kontrollieren. Kein manuell ausgelöster Software-Publish-Workflow.
