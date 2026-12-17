"""Worker configuration read from the deployment environment.

Names are declared in ``.env.example``. Credential values arrive as workspace-secret
bindings (``BOX_ACCESS_TOKEN``, ``DOCBOX_API_KEY``); this module never logs them.
"""

import json
import os

DEFAULT_TAG_MAP: dict[str, str] = {
    "title": "Titel",
    "issuer_sender": "Absender",
    "document_date": "Dokumentdatum",
    "document_type": "Dokumenttyp",
    "summary": "Zusammenfassung",
    "invoice_number": "Rechnungsnummer",
    "supplier": "Lieferant",
    "total_amount": "Betrag",
    "currency": "Waehrung",
    "due_date": "Faelligkeitsdatum",
    "tax_rate_percent": "Steuersatz",
    "contract_partner": "Vertragspartner",
    "contract_number": "Vertragsnummer",
    "start_date": "Vertragsbeginn",
    "end_date": "Vertragsende",
    "notice_period_text": "Kuendigungsfrist",
    "contract_amount": "Vertragsbetrag",
}


def box_access_token() -> str:
    token = os.environ.get("BOX_ACCESS_TOKEN", "").strip()
    if not token:
        raise ValueError("BOX_ACCESS_TOKEN is not set")
    return token


def input_folder_id() -> str:
    return os.environ.get("BOX_INPUT_FOLDER_ID", "").strip()


def review_folder_id() -> str:
    return os.environ.get("BOX_REVIEW_FOLDER_ID", "").strip()


def done_folder_id() -> str:
    return os.environ.get("BOX_DONE_FOLDER_ID", "").strip()


def rejected_folder_id() -> str:
    return os.environ.get("BOX_REJECTED_FOLDER_ID", "").strip()


def extraction_model() -> str:
    return os.environ.get("EXTRACTION_MODEL", "mistral-medium-latest").strip()


def batch_max_documents() -> int:
    raw = os.environ.get("BATCH_MAX_DOCUMENTS", "20").strip()
    try:
        return max(1, int(raw))
    except ValueError:
        return 20


def docbox_api_key() -> str:
    key = os.environ.get("DOCBOX_API_KEY", "").strip()
    if not key:
        raise ValueError("DOCBOX_API_KEY is not set")
    return key


def docbox_base_url() -> str:
    url = os.environ.get("DOCBOX_API_BASE_URL", "").strip().rstrip("/")
    if not url.startswith("https://"):
        raise ValueError("DOCBOX_API_BASE_URL must be set to an https:// URL")
    return url


def docbox_cloud_id() -> str:
    return os.environ.get("DOCBOX_CLOUD_ID", "").strip()


def docbox_target_folder() -> tuple[str, str]:
    """Returns (folder_id, folder_path); exactly one of them is set."""
    folder_id = os.environ.get("DOCBOX_TARGET_FOLDER_ID", "").strip()
    folder_path = os.environ.get("DOCBOX_TARGET_FOLDER_PATH", "").strip()
    if not folder_id and not folder_path:
        raise ValueError("DOCBOX_TARGET_FOLDER_ID or DOCBOX_TARGET_FOLDER_PATH must be set")
    return folder_id, folder_path


def docbox_tag_map() -> dict[str, str]:
    raw = os.environ.get("DOCBOX_TAG_MAP", "").strip()
    if not raw:
        return dict(DEFAULT_TAG_MAP)
    mapping = json.loads(raw)
    merged = dict(DEFAULT_TAG_MAP)
    for field, tag in mapping.items():
        if not tag:
            merged.pop(field, None)
        else:
            merged[field] = str(tag)
    return merged


def max_document_text_chars() -> int:
    raw = os.environ.get("MAX_DOCUMENT_TEXT_CHARS", "60000").strip()
    try:
        return max(1000, int(raw))
    except ValueError:
        return 60000
