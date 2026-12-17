# DocBox Metadata Agent

Ein Mistral-Workflows-System, das Dokumente aus Box mit strukturierten Metadaten anreichert und
nach menschlicher Freigabe an DocBox übergibt.

## Aufbau

| Komponente | Name | Funktion |
| --- | --- | --- |
| Workflow (geplant) | `docbox-extract-batch` | Listet neue Dokumente im Box-Eingangsordner, lädt sie herunter, extrahiert Text (Mistral OCR für PDFs/Bilder), erkennt Dokumenttyp und Metadaten per strukturiertem Model-Call und legt beides in den Freigabe-Ordner (Metadaten als `<file_id>.metadaten.json` neben dem Dokument). |
| Workflow (konversational) | `docbox-review` | In Vibe Work: zeigt jedes wartende Dokument mit seinen Metadaten, Freigeben/Ablehnen pro Dokument. Freigegebene Metadaten gehen per POST an die DocBox-API, das Dokument wandert in den Verarbeitet-Ordner; abgelehnte in den Abgelehnt-Ordner. |

Die vier Box-Ordner (Eingang, Freigabe, Verarbeitet, Abgelehnt) bilden den Zustand: Ein Lauf
fasst nur Dokumente im Eingangsordner an, wiederholte Läufe sind damit idempotent.

## Konfiguration

Alle Einstellungen kommen aus der Deployment-Umgebung (Namen siehe `.env.example`). Zugangsdaten
sind Workspace-Secrets, die beim Deploy als Environment-Variablen gebunden werden:

- `BOX_ACCESS_TOKEN` – Box-Service-Token (Developer Token eines Service-Accounts) mit Zugriff auf
  die vier Ordner.
- `BOX_INPUT_FOLDER_ID`, `BOX_REVIEW_FOLDER_ID`, `BOX_DONE_FOLDER_ID`, `BOX_REJECTED_FOLDER_ID` –
  die IDs der vier Box-Ordner.
- `EXTRACTION_MODEL` (Standard `mistral-medium-latest`), `BATCH_MAX_DOCUMENTS` (Standard 20),
  `MAX_DOCUMENT_TEXT_CHARS` (Standard 60000).
- `DOCBOX_API_BASE_URL` (https, z. B. `https://{host}:8081/docbox.webapp/api`), `DOCBOX_API_KEY`,
  optional `DOCBOX_CLOUD_ID` (nur Cloud-Instanz), `DOCBOX_TARGET_FOLDER_ID` oder
  `DOCBOX_TARGET_FOLDER_PATH` (Zielordner in der DOCBOX für freigegebene Dokumente) sowie optional
  `DOCBOX_TAG_MAP` (JSON, um die DOCBOX-Metafeld-Tags umzusetzen).
- API-Vertrag: DOCBOX® REST API 8.3 ([Swagger-UI](https://wiki.docbox.eu/media/wiki/api/version-8-3.html),
  [OpenAPI-Spec](https://wiki.docbox.eu/media/wiki/api/openapi-8-3.json)). Freigegebene Dokumente
  werden per `POST /file-uploadV2` mit Datei, Schlüsselwörtern und Metadaten (`metadata`-Array nach
  `tag`/`value`) archiviert; der Status läuft über `GET /check-archiving-status`. Die Auth läuft
  über den `API-Key`-Header (Cloud zusätzlich `Cloud-ID`). Fehlgeschlagene Uploads lassen das
  Dokument in der Freigabe, damit der Vorgang wiederholt werden kann.

## Deployment

1. Secrets in Mistral Studio anlegen (`BOX_ACCESS_TOKEN`, `DOCBOX_API_KEY`) und beim Deploy als
   Secret-Bindings setzen.
2. Pushen und deployen: `mistral apps deploy` (oder `deploy_workflow_deployment` mit dem
   gepushten Commit).
3. `docbox-extract-batch` einmal per Hand ausführen und Ergebnis in Box prüfen.
4. Zeitplan anlegen (z. B. alle 15 Minuten, `pause_on_failure=true`).

## Freigabe in Vibe Work

`docbox-review` in Vibe aus dem `+`-Menü starten: Es listet alle wartenden Dokumente, zeigt je
Dokument die erkannten Metadaten und fragt Freigeben/Ablehnen. Fehlgeschlagene DocBox-Pushes
lassen das Dokument in der Freigabe, damit der Vorgang wiederholt werden kann.

## Tests

```bash
bunx nx run worker:test        # pytest (Fake Box, Fake Extraktion)
bunx nx run worker:typecheck   # ty
bunx nx run worker:semgrep     # Workflow-Regeln
```
