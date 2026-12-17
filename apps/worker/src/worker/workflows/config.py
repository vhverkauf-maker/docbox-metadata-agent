"""Worker configuration read from the deployment environment.

Names are declared in ``.env.example``. Credential values arrive as workspace-secret
bindings (``BOX_ACCESS_TOKEN``, ``DOCBOX_API_KEY``); this module never logs them.
"""

import os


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


def docbox_metadata_path_template() -> str:
    template = os.environ.get("DOCBOX_METADATA_PATH_TEMPLATE", "").strip()
    return template or "/api/v1/documents/{source_file_id}/metadata"


def max_document_text_chars() -> int:
    raw = os.environ.get("MAX_DOCUMENT_TEXT_CHARS", "60000").strip()
    try:
        return max(1000, int(raw))
    except ValueError:
        return 60000
