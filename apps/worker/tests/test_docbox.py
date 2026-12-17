"""Unit tests for the DocBox push activity's request building and error handling."""

from datetime import timedelta
from typing import Any

import httpx
import pytest

import mistralai.workflows as workflows
from worker.workflows import config
from worker.workflows.docbox import DocBoxPushPayload, _docbox_url, _retry_after_seconds, push_metadata_to_docbox
from worker.workflows.metadata import DocumentMetadata, DocumentType


@pytest.fixture
def docbox_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCBOX_API_BASE_URL", "https://docbox.example.com")
    monkeypatch.setenv("DOCBOX_API_KEY", "test-key")
    monkeypatch.delenv("DOCBOX_METADATA_PATH_TEMPLATE", raising=False)


def _payload() -> DocBoxPushPayload:
    return DocBoxPushPayload(
        source_file_id="42",
        source_file_name="rechnung.pdf",
        metadata=DocumentMetadata(source_file_id="42", source_file_name="rechnung.pdf", document_type=DocumentType.INVOICE),
    )


def test_default_url_contains_document_id(docbox_env: None) -> None:
    assert _docbox_url(_payload()) == "https://docbox.example.com/api/v1/documents/42/metadata"


def test_path_template_from_environment(docbox_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCBOX_METADATA_PATH_TEMPLATE", "/documents/{source_file_id}/meta")
    assert _docbox_url(_payload()) == "https://docbox.example.com/documents/42/meta"


def test_retry_after_parsing() -> None:
    assert _retry_after_seconds(None) is None
    assert _retry_after_seconds("30") == timedelta(seconds=30)
    assert _retry_after_seconds("not-a-number") is None
    assert _retry_after_seconds("0") == timedelta(seconds=1)


async def test_push_rejects_non_https_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCBOX_API_BASE_URL", "http://insecure.example.com")
    monkeypatch.setenv("DOCBOX_API_KEY", "test-key")
    with pytest.raises(ValueError):
        await push_metadata_to_docbox(_payload())


async def test_push_sends_bearer_and_metadata(
    docbox_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict[str, Any] = {}

    class FakeResponse:
        status_code = 200
        headers: dict[str, str] = {}
        content = b""

        def json(self) -> dict[str, Any]:
            return {}

    class FakeClient:
        def __init__(self, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "FakeClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, url: str, headers: dict[str, str], json: dict[str, Any]) -> FakeResponse:
            captured["url"] = url
            captured["headers"] = headers
            captured["json"] = json
            return FakeResponse()

    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
    status = await push_metadata_to_docbox(_payload())
    assert status == "200"
    assert captured["url"] == "https://docbox.example.com/api/v1/documents/42/metadata"
    assert captured["headers"]["Authorization"] == "Bearer test-key"
    assert captured["json"]["source_file_id"] == "42"
    assert captured["json"]["metadata"]["document_type"] == "invoice"


async def test_push_marks_client_errors_non_retryable(
    docbox_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    class FakeResponse:
        status_code = 422
        headers: dict[str, str] = {}
        content = b""

        def json(self) -> dict[str, Any]:
            return {}

    class FakeClient:
        def __init__(self, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "FakeClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, url: str, headers: dict[str, str], json: dict[str, Any]) -> FakeResponse:
            return FakeResponse()

    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
    with pytest.raises(workflows.WorkflowError) as exc_info:
        await push_metadata_to_docbox(_payload())
    assert exc_info.value.non_retryable
