# DocBox Metadata Agent

Ein Mistral-Workflows-System, das Dokumente im DOCBOX®-Quellordner automatisch mit Metadaten
angereichert. Die DOCBOX® archiviert die Dokumente selbst (Workflow-Manager/Eingang); der Agent
liest sie dort, extrahiert die Metadaten per KI und schreibt sie zurück in die DOCBOX.

## Aufbau

| Komponente | Name | Funktion |
| --- | --- | --- |
| Workflow (geplant) | `docbox-metadata` | Listet Dokumente im Quellordner, die noch keine Metadaten haben (`excluded-matadata-keys` = Verarbeitungs-Tag, Standard `Dokumenttyp`), liest ihren OCR-Text, erkennt Dokumenttyp und Metadaten per strukturiertem Model-Call und schreibt beides per API zurück. Das geschriebene `Dokumenttyp`-Feld markiert das Dokument als verarbeitet, damit Reruns idempotent sind. |

Metadaten: Standard-Set (Titel, Absender, Datum, Zusammenfassung), Rechnungsfelder (Rechnungsnummer,
Lieferant, Betrag, Währung, Fälligkeit, Steuersatz) und Vertragsfelder (Partner, Nummer, Laufzeit,
Kündigungsfrist, Betrag). Das Modell füllt nur Felder, die im Dokument stehen – nie erfundene Werte.

## Konfiguration

Alle Einstellungen kommen aus der Deployment-Umgebung (Namen siehe `.env.example`). Das
API-Key-Secret ist ein Workspace-Secret, das beim Deploy als Environment-Variable gebunden wird:

- `DOCBOX_API_BASE_URL` – z. B. `https://cloud.docbox.eu:8081/docbox.webapp/api`
  (Inhouse: `https://{host}:{port}/docbox.webapp/api`).
- `DOCBOX_API_KEY` – API-Key aus der DOCBOX (Module → API), als Workspace-Secret.
- `DOCBOX_CLOUD_ID` – nur bei DOCBOX-Cloud.
- `DOCBOX_SOURCE_FOLDER_ID` – ID des Quellordners (z. B. `56`).
- `DOCBOX_PROCESSED_TAG` – Metafeld-Tag, der „verarbeitet" markiert (Standard `Dokumenttyp`).
- `DOCBOX_TAG_MAP` – optional JSON, um die Metafeld-Tags umzusetzen (z. B.
  `{"invoice_number": "RG-Nr"}`; `null` entfernt ein Feld). Standardnamen siehe
  `config.py` (`DEFAULT_TAG_MAP`). Die Tags der Instanz liefert `GET /metattributes/list`.
- `EXTRACTION_MODEL` (Standard `mistral-medium-latest`), `BATCH_MAX_DOCUMENTS` (Standard 20),
  `MAX_DOCUMENT_TEXT_CHARS` (Standard 60000).

## Deployment

1. Secret `DOCBOX_API_KEY` in Mistral Studio anlegen.
2. Pushen und deployen: `mistral apps deploy` (oder `deploy_workflow_deployment` mit dem
   gepushten Commit) inklusive Secret-Bindings und Env-Variablen.
3. `docbox-metadata` einmal per Hand ausführen und das Ergebnis in der DOCBOX prüfen.
4. Zeitplan anlegen (z. B. alle 15 Minuten, `pause_on_failure=true`).

## Tests

```bash
bunx nx run worker:test        # pytest (Fake DOCBOX-API, Fake Extraktion)
bunx nx run worker:typecheck   # ty
bunx nx run worker:semgrep     # Workflow-Regeln
```
