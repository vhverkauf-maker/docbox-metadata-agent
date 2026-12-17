"""Text extraction and metadata extraction activities.

Scanned PDFs and images run through Mistral OCR; everything else is read as
text. The metadata extraction is a single structured-output model call: the
model fills only the fields the document actually states.
"""

import base64
from datetime import timedelta

import mistralai.workflows as workflows
from mistralai.workflows.plugins.mistralai import (
    ChatCompletionRequest,
    UserMessage,
    chat_parse_to_model,
)

from worker.workflows import config
from worker.workflows.box_io import BoxFileContent
from worker.workflows.metadata import ExtractedMetadata

_OCR_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".webp"}

EXTRACTION_INSTRUCTIONS = """Du extrahierst Metadaten aus einem Geschäftsdokument (Rechnung, Beleg, Vertrag, Korrespondenz oder anderes).
Regeln:
- Fülle nur Felder, die das Dokument tatsächlich enthält. Erfinde niemals einen Wert.
- Ein Feld, das im Dokument nicht ersichtlich ist, bleibt null (bzw. leere Liste bei keywords).
- Wähle document_type: invoice (Rechnung), receipt (Beleg/Quittung), contract (Vertrag), correspondence (Schriftverkehr/Angebot), other.
- Beträge als Zahl ohne Tausenderpunkte (z. B. 1234.56), Währung als ISO-Code (EUR, CHF, USD).
- Steuersatz in Prozent als Zahl (z. B. 8.1).
- Zusammenfassung: maximal drei Sätze, sachlich.
Gib ausschließlich die Metadaten im geforderten Schema zurück."""


def _is_ocr_document(name: str) -> bool:
    dot = name.rfind(".")
    return dot >= 0 and name[dot:].lower() in _OCR_EXTENSIONS


@workflows.activity(
    name="document-text",
    start_to_close_timeout=timedelta(seconds=300),
    retry_policy_max_attempts=3,
)
async def document_text(file: BoxFileContent) -> str:
    data = base64.b64decode(file.content_b64)
    if _is_ocr_document(file.name):
        return await _ocr_document(file.name, data)
    return data.decode("utf-8", errors="replace")


async def _ocr_document(name: str, data: bytes) -> str:
    from mistralai.client.models import DocumentURLChunk
    from mistralai.workflows.plugins.mistralai import OCRRequest, get_mistral_client, mistralai_ocr

    client = get_mistral_client()
    uploaded = await client.files.upload_async(file={"file_name": name, "content": data}, purpose="ocr")
    signed = await client.files.get_signed_url_async(file_id=uploaded.id)
    result = await mistralai_ocr(
        OCRRequest(
            model="mistral-ocr-latest",
            document=DocumentURLChunk(document_url=signed.url),
        ),
    )
    return "\n\n".join(page.markdown for page in result.pages)


@workflows.activity(
    name="extract-metadata",
    start_to_close_timeout=timedelta(seconds=120),
    retry_policy_max_attempts=3,
)
async def extract_metadata(document_text_content: str, file_name: str) -> ExtractedMetadata:
    truncated = document_text_content[: config.max_document_text_chars()]
    request = ChatCompletionRequest(
        model=config.extraction_model(),
        messages=[
            UserMessage(
                content=(
                    f"{EXTRACTION_INSTRUCTIONS}\n\n"
                    f"Dateiname: {file_name}\n\nDokumentinhalt:\n{truncated}"
                )
            )
        ],
    )
    return await chat_parse_to_model(ExtractedMetadata, request)
