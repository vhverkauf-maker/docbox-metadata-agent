"""Scheduled metadata enrichment for the DOCBOX® source folder.

Every run lists the documents in the source folder that lack the processed
tag (default: ``Dokumenttyp``), reads their OCR text, extracts metadata with a
structured-output model call and writes it back to the DOCBOX together with
the keywords. Writing the processed tag marks a document as done, so reruns
are idempotent.
"""

from datetime import timedelta

import mistralai.workflows as workflows
from pydantic import BaseModel, ConfigDict

from worker.workflows import config, docbox
from worker.workflows.extraction import extract_metadata
from worker.workflows.metadata import DocumentMetadata

_SUMMARY_MAX = 40


class RunParams(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    max_documents: int | None = None


class RunResult(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    processed: list[str]
    failed: list[str]
    remaining: int


@workflows.activity(
    name="docbox-batch-limit",
    start_to_close_timeout=timedelta(seconds=10),
    retry_policy_max_attempts=1,
)
async def batch_limit() -> int:
    return config.batch_max_documents()


@workflows.workflow.define(name="docbox-metadata")
class DocBoxMetadataWorkflow:
    @workflows.workflow.entrypoint
    async def run(self, params: RunParams) -> RunResult:
        limit = params.max_documents or await batch_limit()
        incoming = await docbox.list_new_documents()
        batch = incoming[:limit]

        processed: list[str] = []
        failed: list[str] = []
        for document in batch:
            try:
                text = await docbox.read_document_text(document.id)
                extracted = await extract_metadata(text, document.name)
                meta = DocumentMetadata.from_extracted(extracted, document.id, document.name)
                await docbox.write_document_metadata(document.id, meta)
                if meta.keywords:
                    await docbox.write_document_keywords(document.id, meta.keywords)
                processed.append(document.name)
            except Exception:
                failed.append(document.name)

        return RunResult(
            processed=processed[:_SUMMARY_MAX],
            failed=failed[:_SUMMARY_MAX],
            remaining=len(incoming) - len(batch),
        )
