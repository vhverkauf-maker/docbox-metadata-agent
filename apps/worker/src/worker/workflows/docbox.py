"""DOCBOX® REST API activities.

API contract: DOCBOX® 8.3 (https://wiki.docbox.eu/media/wiki/api/version-8-3.html).
New documents are found with ``GET /document/list`` filtered to documents that
lack the processed tag, their text comes from ``GET /document/{id}/ocr-result``
(DOCBOX does its own OCR) and metadata is written with ``POST
/document/{id}/metadata`` plus ``POST /document/{id}/keywords``. The key
arrives as the ``DOCBOX_API_KEY`` workspace secret and is attached per
request; cloud instances additionally need the ``DOCBOX_CLOUD_ID`` header.
"""

import json
from datetime import timedelta

from typing import Any

import mistralai.workflows as workflows
from pydantic import BaseModel, ConfigDict

from worker.workflows import config
from worker.workflows.metadata import DocumentMetadata


class DocBoxDocument(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    id: str
    name: str


async def _request(method: str, path: str, *, params: dict | None = None, json_body: dict[str, str] | list[str] | None = None) -> "Any":
    import httpx

    headers = {"API-Key": config.docbox_api_key()}
    cloud_id = config.docbox_cloud_id()
    if cloud_id:
        headers["Cloud-ID"] = cloud_id
    try:
        async with httpx.AsyncClient(base_url=config.docbox_base_url(), timeout=60) as client:
            response = await client.request(method, path, headers=headers, params=params, json=json_body)
    except httpx.RequestError:
        raise workflows.WorkflowError("docbox_unavailable") from None
    if response.status_code in {429, 502, 503, 504}:
        raise workflows.WorkflowError(f"docbox_http_{response.status_code}")
    if response.status_code >= 400:
        raise workflows.WorkflowError(f"docbox_http_{response.status_code}", non_retryable=True)
    return response


def metadata_map(meta: DocumentMetadata) -> dict[str, str]:
    """Build the tag -> value map for POST /document/{id}/metadata (string values)."""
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
    result: dict[str, str] = {}
    for field, tag in tag_map.items():
        value = values.get(field)
        if value in (None, "", []):
            continue
        result[tag] = str(value)
    return result


@workflows.activity(
    name="docbox-list-new-documents",
    start_to_close_timeout=timedelta(seconds=60),
    retry_policy_max_attempts=3,
)
async def list_new_documents() -> list[DocBoxDocument]:
    response = await _request(
        "GET",
        "/document/list",
        params={
            "folder-id": config.docbox_source_folder_id(),
            "excluded-matadata-keys": config.processed_tag(),
        },
    )
    return [
        DocBoxDocument(id=str(entry["id"]), name=str(entry.get("name", entry["id"])))
        for entry in response.json().get("documents", [])
    ]


@workflows.activity(
    name="docbox-read-document-text",
    start_to_close_timeout=timedelta(seconds=120),
    retry_policy_max_attempts=3,
)
async def read_document_text(document_id: str) -> str:
    response = await _request("GET", f"/document/{document_id}/ocr-result")
    return response.text


@workflows.activity(
    name="docbox-write-metadata",
    start_to_close_timeout=timedelta(seconds=60),
    retry_policy_max_attempts=3,
)
async def write_document_metadata(document_id: str, meta: DocumentMetadata) -> None:
    await _request(
        "POST",
        f"/document/{document_id}/metadata",
        json_body=metadata_map(meta),
    )


@workflows.activity(
    name="docbox-write-keywords",
    start_to_close_timeout=timedelta(seconds=60),
    retry_policy_max_attempts=3,
)
async def write_document_keywords(document_id: str, keywords: list[str]) -> None:
    await _request("POST", f"/document/{document_id}/keywords", json_body=keywords)
