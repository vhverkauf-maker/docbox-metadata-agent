"""Unit and workflow tests for the DOCBOX metadata enrichment."""

import asyncio
import json
from datetime import timedelta
from typing import Any

import pytest
from mistralai.workflows.testing import create_test_worker

import mistralai.workflows as workflows
from worker.workflows import docbox, extraction
from worker.workflows.docbox import (
    DocBoxDocument,
    list_new_documents,
    metadata_map,
    read_document_text,
    write_document_keywords,
    write_document_metadata,
)
from worker.workflows.extraction import extract_metadata
from worker.workflows.metadata import DocumentMetadata, DocumentType, ExtractedMetadata
from worker.workflows.metadata_workflow import DocBoxMetadataWorkflow, RunParams, batch_limit


@pytest.fixture
def docbox_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCBOX_API_BASE_URL", "https://cloud.docbox.eu:8081/docbox.webapp/api")
    monkeypatch.setenv("DOCBOX_API_KEY", "test-key")
    monkeypatch.setenv("DOCBOX_CLOUD_ID", "9012-1520-3442-FED7")
    monkeypatch.setenv("DOCBOX_SOURCE_FOLDER_ID", "56")
    monkeypatch.delenv("DOCBOX_TAG_MAP", raising=False)
    monkeypatch.delenv("DOCBOX_PROCESSED_TAG", raising=False)


def _metadata() -> DocumentMetadata:
    extracted = ExtractedMetadata.model_validate(
        {
            "document_type": "invoice",
            "title": "Rechnung R-1",
            "issuer_sender": "Muster AG",
            "document_date": "2024-03-01",
            "summary": "Rechnung fuer Bueroausstattung.",
            "keywords": ["Büro", "Ausstattung"],
            "invoice": {
                "invoice_number": "R-1",
                "supplier": "Muster AG",
                "total_amount": 99.5,
                "currency": "EUR",
                "due_date": "2024-03-31",
            },
        }
    )
    return DocumentMetadata.from_extracted(extracted, "1036", "rechnung.pdf")


def test_metadata_maps_to_docbox_tags_as_strings(docbox_env: None) -> None:
    mapping = metadata_map(_metadata())
    assert mapping == {
        "Dokumenttyp": "invoice",
        "Titel": "Rechnung R-1",
        "Absender": "Muster AG",
        "Dokumentdatum": "2024-03-01",
        "Zusammenfassung": "Rechnung fuer Bueroausstattung.",
        "Rechnungsnummer": "R-1",
        "Lieferant": "Muster AG",
        "Betrag": "99.5",
        "Waehrung": "EUR",
        "Faelligkeitsdatum": "2024-03-31",
    }


def test_metadata_map_skips_empty_values(docbox_env: None) -> None:
    meta = DocumentMetadata(document_id="1", document_name="leer.pdf")
    assert metadata_map(meta) == {"Dokumenttyp": "other"}


def test_tag_map_can_be_overridden_and_cleared(docbox_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCBOX_TAG_MAP", '{"title": "Belegtitel", "summary": null}')
    tag_map = config_tag_map()
    assert tag_map["title"] == "Belegtitel"
    assert "summary" not in tag_map
    assert tag_map["supplier"] == "Lieferant"


def config_tag_map() -> dict[str, str]:
    from worker.workflows import config

    return config.docbox_tag_map()


class FakeResponse:
    def __init__(self, status_code: int = 200, json_body: Any = None, text: str = "") -> None:
        self.status_code = status_code
        self._json = json_body if json_body is not None else {}
        self.text = text

    def json(self) -> Any:
        return self._json


@pytest.fixture
def fake_api(monkeypatch: pytest.MonkeyPatch) -> dict[str, list]:
    calls: dict[str, list] = {"requests": []}

    async def handler(method: str, path: str, *, params: dict | None = None, json_body: Any = None) -> FakeResponse:
        calls["requests"].append({"method": method, "path": path, "params": params, "json": json_body})
        if method == "GET" and path == "/document/list":
            return FakeResponse(
                json_body={"documents": [{"id": 1036, "name": "rechnung.pdf"}, {"id": 1037, "name": "vertrag.pdf"}]}
            )
        if method == "GET" and path == "/document/1036/ocr-result":
            return FakeResponse(text="Rechnung R-1 ueber 99.50 EUR von der Muster AG")
        if method == "GET" and path == "/document/1037/ocr-result":
            return FakeResponse(text="Wartungsvertrag mit Muster GmbH")
        if method == "POST" and path.endswith("/metadata"):
            return FakeResponse()
        if method == "POST" and path.endswith("/keywords"):
            return FakeResponse()
        raise AssertionError(f"unexpected call {method} {path}")

    async def patched(method: str, path: str, **kwargs: Any) -> FakeResponse:
        return await handler(method, path, **kwargs)

    monkeypatch.setattr(docbox, "_request", patched)
    return calls


async def test_list_new_documents_filters_by_processed_tag(docbox_env: None, fake_api: dict) -> None:
    documents = await list_new_documents()
    assert documents == [DocBoxDocument(id="1036", name="rechnung.pdf"), DocBoxDocument(id="1037", name="vertrag.pdf")]
    assert fake_api["requests"][0]["params"] == {"folder-id": 56, "excluded-matadata-keys": "Dokumenttyp"}


async def test_list_new_documents_requires_source_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCBOX_API_BASE_URL", "https://cloud.docbox.eu:8081/docbox.webapp/api")
    monkeypatch.setenv("DOCBOX_API_KEY", "k")
    monkeypatch.delenv("DOCBOX_SOURCE_FOLDER_ID", raising=False)
    with pytest.raises(ValueError):
        await list_new_documents()


async def test_workflow_enriches_documents(
    temporal_env: Any, docbox_env: None, fake_api: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_parse(model: type, request: Any) -> ExtractedMetadata:
        if "vertrag" in request.messages[0].content:
            return ExtractedMetadata.model_validate(
                {
                    "document_type": "contract",
                    "contract": {"contract_partner": "Muster GmbH", "contract_number": "V-42"},
                }
            )
        return ExtractedMetadata.model_validate(
            {
                "document_type": "invoice",
                "title": "Rechnung R-1",
                "invoice": {"invoice_number": "R-1", "total_amount": 99.5, "currency": "EUR"},
                "keywords": ["Büro"],
            }
        )

    monkeypatch.setattr(extraction, "chat_parse_to_model", fake_parse)
    async with create_test_worker(
        temporal_env,
        workflows=[DocBoxMetadataWorkflow],
        activities=[
            list_new_documents,
            read_document_text,
            write_document_metadata,
            write_document_keywords,
            extract_metadata,
            batch_limit,
        ],
    ):
        handle = await temporal_env.client.start_workflow(
            "docbox-metadata",
            RunParams().model_dump(),
            id="test-docbox-metadata",
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=10),
        )
        result = await asyncio.wait_for(handle.result(), timeout=15)

    assert result["processed"] == ["rechnung.pdf", "vertrag.pdf"]
    assert result["failed"] == []
    assert result["remaining"] == 0
    metadata_calls = [r for r in fake_api["requests"] if r["method"] == "POST" and r["path"].endswith("/metadata")]
    assert len(metadata_calls) == 2
    invoice_meta = next(r for r in metadata_calls if r["path"] == "/document/1036/metadata")
    assert invoice_meta["json"]["Rechnungsnummer"] == "R-1"
    assert invoice_meta["json"]["Dokumenttyp"] == "invoice"
    keyword_calls = [r for r in fake_api["requests"] if r["method"] == "POST" and r["path"].endswith("/keywords")]
    assert keyword_calls[0]["json"] == ["Büro"]


async def test_workflow_reports_failure_and_continues(
    temporal_env: Any, docbox_env: None, fake_api: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_parse(model: type, request: Any) -> ExtractedMetadata:
        if "vertrag" in request.messages[0].content:
            raise workflows.WorkflowError("extraction_failed", non_retryable=True)
        return ExtractedMetadata.model_validate({"document_type": "invoice"})

    monkeypatch.setattr(extraction, "chat_parse_to_model", fake_parse)
    async with create_test_worker(
        temporal_env,
        workflows=[DocBoxMetadataWorkflow],
        activities=[
            list_new_documents,
            read_document_text,
            write_document_metadata,
            write_document_keywords,
            extract_metadata,
            batch_limit,
        ],
    ):
        handle = await temporal_env.client.start_workflow(
            "docbox-metadata",
            RunParams().model_dump(),
            id="test-docbox-metadata-failure",
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=10),
        )
        result = await asyncio.wait_for(handle.result(), timeout=15)

    assert result["failed"] == ["vertrag.pdf"]
    assert result["processed"] == ["rechnung.pdf"]


async def test_write_metadata_rejects_non_https_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCBOX_API_BASE_URL", "http://insecure.example.com")
    monkeypatch.setenv("DOCBOX_API_KEY", "k")
    monkeypatch.setenv("DOCBOX_SOURCE_FOLDER_ID", "56")
    with pytest.raises(ValueError):
        await write_document_metadata("1", DocumentMetadata(document_id="1", document_name="a.pdf"))
