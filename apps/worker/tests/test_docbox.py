"""Unit tests for the DOCBOX integration: metadata building and the upload call."""

import json
from typing import Any

import httpx
import pytest

import mistralai.workflows as workflows
from worker.workflows import config
from worker.workflows.box_io import BoxFileContent
from worker.workflows.docbox import _docbox_headers, _is_terminal, metadata_entries, upload_to_docbox
from worker.workflows.metadata import DocumentMetadata, DocumentType, ExtractedMetadata


@pytest.fixture
def docbox_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCBOX_API_BASE_URL", "https://docbox.example.com:8081/docbox.webapp/api")
    monkeypatch.setenv("DOCBOX_API_KEY", "test-key")
    monkeypatch.setenv("DOCBOX_TARGET_FOLDER_PATH", "/Eingangsrechnungen/")
    monkeypatch.delenv("DOCBOX_CLOUD_ID", raising=False)
    monkeypatch.delenv("DOCBOX_TAG_MAP", raising=False)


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
    return DocumentMetadata.from_extracted(extracted, "42", "rechnung.pdf")


def test_metadata_entries_maps_to_docbox_tags(docbox_env: None) -> None:
    entries = {e["tag"]: e for e in metadata_entries(_metadata())}
    assert entries["Rechnungsnummer"] == {"tag": "Rechnungsnummer", "value": "R-1"}
    assert entries["Betrag"] == {"tag": "Betrag", "value": 99.5}
    assert entries["Dokumentdatum"] == {
        "tag": "Dokumentdatum",
        "value": "2024-03-01",
        "type": 3,
        "format": "yyyy-MM-dd",
    }
    assert "Vertragspartner" not in entries


def test_metadata_entries_skips_empty_values(docbox_env: None) -> None:
    meta = DocumentMetadata(source_file_id="1", source_file_name="leer.pdf")
    entries = metadata_entries(meta)
    assert entries == [{"tag": "Dokumenttyp", "value": "other"}]


def test_tag_map_can_be_overridden_and_cleared(docbox_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCBOX_TAG_MAP", '{"title": "Belegtitel", "summary": null}')
    tag_map = config.docbox_tag_map()
    assert tag_map["title"] == "Belegtitel"
    assert "summary" not in tag_map
    assert tag_map["supplier"] == "Lieferant"


def test_docbox_headers_carry_api_key_and_optional_cloud_id(
    docbox_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _docbox_headers() == {"API-Key": "test-key"}
    monkeypatch.setenv("DOCBOX_CLOUD_ID", "1234")
    assert _docbox_headers() == {"API-Key": "test-key", "Cloud-ID": "1234"}


def test_is_terminal_reports_finished_and_failed() -> None:
    assert _is_terminal({"finished": ["u1"]}, "u1") == "archived"
    assert _is_terminal({"failed": [{"id": "u1", "error": "bad file"}]}, "u1") == "failed: bad file"
    assert _is_terminal({"pending": ["u1"]}, "u1") is None


async def test_upload_rejects_non_https_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCBOX_API_BASE_URL", "http://insecure.example.com")
    monkeypatch.setenv("DOCBOX_API_KEY", "test-key")
    monkeypatch.setenv("DOCBOX_TARGET_FOLDER_PATH", "/x/")
    meta = DocumentMetadata(source_file_id="1", source_file_name="a.pdf")
    with pytest.raises(ValueError):
        await upload_to_docbox(BoxFileContent(id="1", name="a.pdf", content_b64="AA=="), meta.model_dump_json())


async def test_upload_archives_document_with_metadata_and_keywords(
    docbox_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict[str, Any] = {}

    class FakeResponse:
        def __init__(self, status_code: int, json_body: dict[str, Any] | None = None) -> None:
            self.status_code = status_code
            self._json = json_body or {}

        def json(self) -> dict[str, Any]:
            return self._json

    class FakeClient:
        def __init__(self, **kwargs: Any) -> None:
            captured["base_url"] = kwargs.get("base_url")

        async def __aenter__(self) -> "FakeClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, path: str, headers: dict[str, str], data: dict[str, Any], files: dict[str, Any]) -> FakeResponse:
            captured["path"] = path
            captured["headers"] = headers
            captured["data"] = data
            captured["files"] = files
            return FakeResponse(202, {"uploadId": "u1", "documentId": 7})

        async def get(self, path: str, headers: dict[str, str], params: dict[str, Any]) -> FakeResponse:
            captured["status_params"] = params
            return FakeResponse(200, {"finished": ["u1"]})

    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
    meta = _metadata()
    status = await upload_to_docbox(
        BoxFileContent(id="42", name="rechnung.pdf", content_b64="AA=="), meta.model_dump_json()
    )
    assert status == "archived"
    assert captured["path"] == "/file-uploadV2"
    assert captured["headers"]["API-Key"] == "test-key"
    assert captured["data"]["target-folder-path"] == "/Eingangsrechnungen/"
    assert captured["data"]["target-document-name"] == "rechnung.pdf"
    assert captured["data"]["keywords"] == "Büro,Ausstattung"
    entries = json.loads(captured["data"]["metadata"])
    assert {"tag": "Rechnungsnummer", "value": "R-1"} in entries
    assert captured["files"]["upload-data"][0] == "rechnung.pdf"
    assert captured["status_params"]["uploadIds[]"] == "u1"


async def test_upload_raises_on_failed_status(docbox_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeResponse:
        def __init__(self, status_code: int, json_body: dict[str, Any] | None = None) -> None:
            self.status_code = status_code
            self._json = json_body or {}

        def json(self) -> dict[str, Any]:
            return self._json

    class FakeClient:
        def __init__(self, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "FakeClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, path: str, headers: dict[str, str], data: dict[str, Any], files: dict[str, Any]) -> FakeResponse:
            return FakeResponse(202, {"uploadId": "u2", "documentId": 8})

        async def get(self, path: str, headers: dict[str, str], params: dict[str, Any]) -> FakeResponse:
            return FakeResponse(200, {"failed": [{"id": "u2", "error": "ungueltiger metafield tag"}]})

    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
    meta = DocumentMetadata(source_file_id="1", source_file_name="a.pdf")
    with pytest.raises(workflows.WorkflowError):
        await upload_to_docbox(BoxFileContent(id="1", name="a.pdf", content_b64="AA=="), meta.model_dump_json())
