"""End-to-end test of the batch workflow against a fake Box and a fake extraction."""

import asyncio
import json
from datetime import timedelta
from typing import Any

import pytest
from mistralai.workflows.testing import create_test_worker

import mistralai.workflows as workflows

from worker.workflows import box_io, extraction
from worker.workflows.extract_batch import (
    DocBoxExtractBatch,
    BatchParams,
    batch_limit,
    list_input_documents,
    stage_for_review,
)
from worker.workflows.extraction import (
    document_text,
    extract_metadata,
)
from worker.workflows.box_io import (
    delete_box_file,
    download_box_file,
    list_box_folder,
    move_box_file,
    read_box_text_file,
    upload_or_replace_box_text_file,
)
from worker.workflows.metadata import DocumentMetadata, DocumentType, ExtractedMetadata
WORKFLOW_EXECUTION_TIMEOUT = timedelta(seconds=10)


class FakeResponse:
    def __init__(self, json_body: dict[str, Any] | None = None, content: bytes = b"") -> None:
        self._json = json_body or {}
        self.content = content
        self.status_code = 200

    def json(self) -> dict[str, Any]:
        return self._json


class FakeBox:
    def __init__(self) -> None:
        self.files: dict[str, dict[str, Any]] = {}
        self.next_id = 1000

    def add_file(self, folder_id: str, name: str, content: bytes) -> str:
        file_id = str(self.next_id)
        self.next_id += 1
        self.files[file_id] = {"name": name, "parent": folder_id, "content": content}
        return file_id

    async def __call__(self, method: str, path: str, **kwargs: Any) -> FakeResponse:
        clean = path.split("?")[0]
        parts = [p for p in clean.split("/") if p]
        assert parts[0] == "2.0", path
        if method == "GET" and parts[1] == "folders":
            folder_id = parts[2]
            entries = [
                {"id": fid, "name": f["name"], "type": "file"}
                for fid, f in self.files.items()
                if f["parent"] == folder_id
            ]
            return FakeResponse({"total_count": len(entries), "limit": 200, "offset": 0, "entries": entries})
        if method == "GET" and parts[1] == "files" and len(parts) == 3:
            file_id = parts[2]
            return FakeResponse({"id": file_id, "name": self.files[file_id]["name"]})
        if method == "GET" and parts[1] == "files" and parts[3] == "content":
            file_id = parts[2]
            return FakeResponse(content=self.files[file_id]["content"])
        if method == "POST" and parts[1] == "files" and parts[2] == "content":
            attributes = json.loads(kwargs["data"]["attributes"])
            file_id = str(self.next_id)
            self.next_id += 1
            self.files[file_id] = {
                "name": attributes["name"],
                "parent": attributes["parent"]["id"],
                "content": kwargs["files"]["file"][1],
            }
            return FakeResponse({"id": file_id})
        if method == "POST" and parts[1] == "files" and len(parts) == 4 and parts[3] == "content":
            file_id = parts[2]
            self.files[file_id]["content"] = kwargs["files"]["file"][1]
            return FakeResponse({"id": file_id})
        if method == "PUT" and parts[1] == "files":
            file_id = parts[2]
            self.files[file_id]["parent"] = kwargs["json_body"]["parent"]["id"]
            return FakeResponse({"id": file_id})
        if method == "DELETE" and parts[1] == "files":
            del self.files[parts[2]]
            return FakeResponse({})
        raise AssertionError(f"unexpected call {method} {path}")


@pytest.fixture
def box(monkeypatch: pytest.MonkeyPatch) -> FakeBox:
    fake = FakeBox()
    monkeypatch.setattr(box_io, "_box_request", fake)
    for key, value in [
        ("BOX_ACCESS_TOKEN", "test-token"),
        ("BOX_INPUT_FOLDER_ID", "F-IN"),
        ("BOX_REVIEW_FOLDER_ID", "F-REVIEW"),
        ("BOX_DONE_FOLDER_ID", "F-DONE"),
        ("BOX_REJECTED_FOLDER_ID", "F-REJ"),
    ]:
        monkeypatch.setenv(key, value)
    return fake


@pytest.fixture
def fake_extraction(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_parse(model: type, request: Any) -> ExtractedMetadata:
        assert model is ExtractedMetadata
        return ExtractedMetadata.model_validate(
            {
                "document_type": "invoice",
                "title": "Rechnung R-1",
                "invoice": {"invoice_number": "R-1", "total_amount": 99.5, "currency": "EUR"},
            }
        )

    monkeypatch.setattr(extraction, "chat_parse_to_model", fake_parse)


async def test_batch_extracts_and_stages_documents(
    temporal_env: Any, box: FakeBox, fake_extraction: None
) -> None:
    box.add_file("F-IN", "rechnung.txt", b"Rechnung R-1 ueber 99.50 EUR")
    async with create_test_worker(
        temporal_env,
        workflows=[DocBoxExtractBatch],
        activities=[
            list_box_folder,
            download_box_file,
            upload_or_replace_box_text_file,
            move_box_file,
            read_box_text_file,
            delete_box_file,
            document_text,
            extract_metadata,
            list_input_documents,
            stage_for_review,
            batch_limit,
        ],
    ):
        handle = await temporal_env.client.start_workflow(
            "docbox-extract-batch",
            BatchParams().model_dump(),
            id="test-extract-batch",
            task_queue="test-task-queue",
            execution_timeout=WORKFLOW_EXECUTION_TIMEOUT,
        )
        result = await asyncio.wait_for(handle.result(), timeout=15)

    assert result["extracted"] == ["rechnung.txt"]
    assert result["failed"] == []
    assert result["remaining_in_input"] == 0
    sidecars = [f for f in box.files.values() if f["name"].endswith(box_io.SIDECAR_SUFFIX)]
    assert len(sidecars) == 1
    meta = DocumentMetadata.model_validate_json(sidecars[0]["content"].decode("utf-8"))
    assert meta.document_type == DocumentType.INVOICE
    assert meta.source_file_name == "rechnung.txt"
    assert sidecars[0]["parent"] == "F-REVIEW"
    assert not any(f["parent"] == "F-IN" for f in box.files.values())


async def test_batch_is_idempotent_on_rerun(
    temporal_env: Any, box: FakeBox, fake_extraction: None
) -> None:
    async with create_test_worker(
        temporal_env,
        workflows=[DocBoxExtractBatch],
        activities=[
            list_box_folder,
            download_box_file,
            upload_or_replace_box_text_file,
            move_box_file,
            read_box_text_file,
            delete_box_file,
            document_text,
            extract_metadata,
            list_input_documents,
            stage_for_review,
            batch_limit,
        ],
    ):
        for run_id in ("rerun-1", "rerun-2"):
            handle = await temporal_env.client.start_workflow(
                "docbox-extract-batch",
                BatchParams().model_dump(),
                id=run_id,
                task_queue="test-task-queue",
                execution_timeout=WORKFLOW_EXECUTION_TIMEOUT,
            )
            result = await asyncio.wait_for(handle.result(), timeout=15)
            assert result == {"extracted": [], "failed": [], "remaining_in_input": 0}


async def test_batch_reports_failed_document_and_keeps_it(
    temporal_env: Any, box: FakeBox, fake_extraction: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    file_id = box.add_file("F-IN", "kaputt.txt", b"content")
    original = box_io._box_request

    async def failing_download(method: str, path: str, **kwargs: Any) -> Any:
        if method == "GET" and path.startswith(f"/2.0/files/{file_id}/content"):
            raise workflows.WorkflowError("box_http_500", non_retryable=True)
        return await original(method, path, **kwargs)

    monkeypatch.setattr(box_io, "_box_request", failing_download)
    async with create_test_worker(
        temporal_env,
        workflows=[DocBoxExtractBatch],
        activities=[
            list_box_folder,
            download_box_file,
            upload_or_replace_box_text_file,
            move_box_file,
            read_box_text_file,
            delete_box_file,
            document_text,
            extract_metadata,
            list_input_documents,
            stage_for_review,
            batch_limit,
        ],
    ):
        handle = await temporal_env.client.start_workflow(
            "docbox-extract-batch",
            BatchParams().model_dump(),
            id="test-extract-batch-failure",
            task_queue="test-task-queue",
            execution_timeout=WORKFLOW_EXECUTION_TIMEOUT,
        )
        result = await asyncio.wait_for(handle.result(), timeout=15)

    assert result["failed"] == ["kaputt.txt"]
    assert box.files[file_id]["parent"] == "F-IN"


async def test_batch_respects_max_documents(
    temporal_env: Any, box: FakeBox, fake_extraction: None
) -> None:
    box.add_file("F-IN", "a.txt", b"a")
    box.add_file("F-IN", "b.txt", b"b")
    box.add_file("F-IN", "c.txt", b"c")
    async with create_test_worker(
        temporal_env,
        workflows=[DocBoxExtractBatch],
        activities=[
            list_box_folder,
            download_box_file,
            upload_or_replace_box_text_file,
            move_box_file,
            read_box_text_file,
            delete_box_file,
            document_text,
            extract_metadata,
            list_input_documents,
            stage_for_review,
            batch_limit,
        ],
    ):
        handle = await temporal_env.client.start_workflow(
            "docbox-extract-batch",
            BatchParams(max_documents=2).model_dump(),
            id="test-extract-batch-limit",
            task_queue="test-task-queue",
            execution_timeout=WORKFLOW_EXECUTION_TIMEOUT,
        )
        result = await asyncio.wait_for(handle.result(), timeout=15)

    assert len(result["extracted"]) == 2
    assert result["remaining_in_input"] == 1
