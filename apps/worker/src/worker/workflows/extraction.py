"""Metadata extraction activity.

The text comes from the DOCBOX OCR result; a single structured-output model
call fills only the fields the document actually states.
"""

from datetime import timedelta

import mistralai.workflows as workflows
from mistralai.workflows.plugins.mistralai import (
    ChatCompletionRequest,
    UserMessage,
    chat_parse_to_model,
)

from worker.workflows import config
from worker.workflows.metadata import ExtractedMetadata

EXTRACTION_INSTRUCTIONS = """Du extrahierst Metadaten aus einem Geschäftsdokument (Rechnung, Beleg, Vertrag, Korrespondenz oder anderes).
Regeln:
- Fülle nur Felder, die das Dokument tatsächlich enthält. Erfinde niemals einen Wert.
- Ein Feld, das im Dokument nicht ersichtlich ist, bleibt null (bzw. leere Liste bei keywords).
- Wähle document_type: invoice (Rechnung), receipt (Beleg/Quittung), contract (Vertrag), correspondence (Schriftverkehr/Angebot), other.
- Beträge als Zahl ohne Tausenderpunkte (z. B. 1234.56), Währung als ISO-Code (EUR, CHF, USD).
- Steuersatz in Prozent als Zahl (z. B. 8.1).
- Zusammenfassung: maximal drei Sätze, sachlich.
Gib ausschließlich die Metadaten im geforderten Schema zurück."""


@workflows.activity(
    name="extract-metadata",
    start_to_close_timeout=timedelta(seconds=120),
    retry_policy_max_attempts=3,
)
async def extract_metadata(document_text_content: str, document_name: str) -> ExtractedMetadata:
    truncated = document_text_content[: config.max_document_text_chars()]
    request = ChatCompletionRequest(
        model=config.extraction_model(),
        messages=[
            UserMessage(
                content=(
                    f"{EXTRACTION_INSTRUCTIONS}\n\n"
                    f"Dokumentname: {document_name}\n\nDokumentinhalt:\n{truncated}"
                )
            )
        ],
    )
    return await chat_parse_to_model(ExtractedMetadata, request)
