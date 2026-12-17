"""DOCBOX® REST API integration.

Documents are archived with ``POST /file-uploadV2``, which carries the file,
the keywords and the metadata in one multipart call; the upload status is then
polled via ``GET /check-archiving-status``. API contract: DOCBOX® 8.3
(https://wiki.docbox.eu/media/wiki/api/version-8-3.html). The key arrives as
the ``DOCBOX_API_KEY`` workspace secret and is attached per request; cloud
instances additionally need the ``DOCBOX_CLOUD_ID`` header.
"""

import base64
import json
from datetime import timedelta

import mistralai.workflows as workflows
from pydantic import BaseModel, ConfigDict

from worker.workflows import config
from worker.workflows.box_io import BoxFileContent
from worker.workflows.metadata import DocumentMetadata

DEFAULT_TAG_MAP = config.DEFAULT_TAG_MAP
DATE_FIELDS = {"document_date", "due_date", "start_date", "end_date"}
NUMBER_FIELDS = {"total_amount", "tax_rate_percent", "contract_amount"}


def metadata_entries(meta: DocumentMetadata) -> list[dict]:
    """Build the DOCBOX metadata array: {tag, value} plus date type and format."""
    tag_map = config.docbox_tag_map()
    values: dict[str, object] = {
        "title": meta.title,
        "issuer_sender": meta.issuer_sender,
        "document_type": meta.document_type.value,
        "summary": meta.summary,
        "invoice_number": meta.invoice.invoice_number if meta.invoice else None,
        "supplier": meta.invoice.supplier if meta.invoice else None,
        "total_amount": meta.invoice.total_amount if meta.invoice else None,
        "currency": meta.invoice.currency if meta.invoice else None,
        "due_date": meta.invoice.due_date if meta.invoice else None,
        "tax_rate_percent": meta.invoice.tax_rate_percent if meta.invoice else None,
        "contract_partner": meta.contract.contract_partner if meta.contract else None,
        "contract_number": meta.contract.contract_number if meta.contract else None,
        "start_date": meta.contract.start_date if meta.contract else None,
        "end_date": meta.contract.end_date if meta.contract else None,
        "notice_period_text": meta.contract.notice_period_text if meta.contract else None,
        "contract_amount": meta.contract.contract_amount if meta.contract else None,
        "document_date": meta.document_date,
    }
    entries: list[dict] = []
    for field, tag in tag_map.items():
        value = values.get(field)
        if value in (None, "", []):
            continue
        if field in DATE_FIELDS:
            entries.append({"tag": tag, "value": str(value), "type": 3, "format": "yyyy-MM-dd"})
        elif field in NUMBER_FIELDS:
            entries.append({"tag": tag, "value": value})
        else:
            entries.append({"tag": tag, "value": str(value)})
    return entries


def _docbox_headers() -> dict[str, str]:
    headers = {"API-Key": config.docbox_api_key()}
    cloud_id = config.docbox_cloud_id()
    if cloud_id:
        headers["Cloud-ID"] = cloud_id
    return headers


def _target_folder() -> dict[str, str]:
    folder_id, folder_path = config.docbox_target_folder()
    if folder_id:
        return {"target-folder-id": folder_id}
    return {"target-folder-path": folder_path}


def _is_terminal(status_body: dict, upload_id: str) -> str | None:
    if upload_id in status_body.get("finished", []):
        return "archived"
    for entry in status_body.get("failed", []):
        if entry.get("id") == upload_id:
            return f"failed: {entry.get('error', 'unknown error')}"
    return None


@workflows.activity(
    name="docbox-upload-document",
    start_to_close_timeout=timedelta(seconds=150),
    retry_policy_max_attempts=2,
)
async def upload_to_docbox(file: BoxFileContent, metadata_json: str) -> str:
    """Archive the file with its metadata and keywords; returns the final status."""
    import asyncio

    import httpx

    meta = DocumentMetadata.model_validate_json(metadata_json)
    data = _target_folder() | {
        "target-document-name": meta.source_file_name,
        "metadata": json.dumps(metadata_entries(meta), ensure_ascii=False),
    }
    if meta.keywords:
        data["keywords"] = ",".join(meta.keywords)
    async with httpx.AsyncClient(base_url=config.docbox_base_url(), timeout=60) as client:
        response = await client.post(
            "/file-uploadV2",
            headers=_docbox_headers(),
            data=data,
            files={"upload-data": (file.name, base64.b64decode(file.content_b64))},
        )
        if response.status_code not in (200, 202):
            raise workflows.WorkflowError(f"docbox_upload_http_{response.status_code}", non_retryable=True)
        upload_id = str(response.json()["uploadId"])
        for _ in range(30):
            await asyncio.sleep(2)
            status = await client.get(
                "/check-archiving-status", headers=_docbox_headers(), params={"uploadIds[]": upload_id}
            )
            if status.status_code >= 400:
                raise workflows.WorkflowError(f"docbox_status_http_{status.status_code}", non_retryable=True)
            terminal = _is_terminal(status.json(), upload_id)
            if terminal is not None:
                if terminal.startswith("failed"):
                    raise workflows.WorkflowError("docbox_upload_failed", non_retryable=True)
                return terminal
    return "pending"
