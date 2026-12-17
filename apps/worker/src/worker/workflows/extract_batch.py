"""Scheduled batch: extract metadata for every new document in the Box input folder.

Per document: download, extract text (OCR when needed), extract metadata with a
structured-output model call, stage the metadata as a sidecar file and move the
document to the review folder. Documents already in the review folder are never
touched again, which keeps reruns idempotent.
"""

from datetime import timedelta

import mistralai.workflows as workflows
from pydantic import BaseModel, ConfigDict

from worker.workflows import box_io, config
from worker.workflows.extraction import document_text, extract_metadata
from worker.workflows.metadata import DocumentMetadata

_STAGED_SUMMARY_MAX = 40


class BatchParams(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    max_documents: int | None = None


class BatchResult(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    extracted: list[str]
    failed: list[str]
    remaining_in_input: int


@workflows.activity(
    name="box-list-input-documents",
    start_to_close_timeout=timedelta(seconds=60),
    retry_policy_max_attempts=3,
)
async def list_input_documents() -> list[box_io.BoxFile]:
    folder = config.input_folder_id()
    if not folder:
        raise workflows.WorkflowError("box_folders_not_configured", non_retryable=True)
    return [f for f in await box_io._list_folder_files(folder) if not box_io.is_sidecar(f.name)]


@workflows.activity(
    name="docbox-stage-for-review",
    start_to_close_timeout=timedelta(seconds=90),
    retry_policy_max_attempts=3,
)
async def stage_for_review(file_id: str, file_name: str, metadata_json: str) -> None:
    review_folder = config.review_folder_id()
    if not review_folder:
        raise workflows.WorkflowError("box_folders_not_configured", non_retryable=True)
    sidecar_name = f"{file_id}{box_io.SIDECAR_SUFFIX}"
    await box_io._upload_or_replace_text_file(review_folder, sidecar_name, metadata_json)
    await box_io._move_file(file_id, review_folder)


@workflows.activity(
    name="docbox-batch-limit",
    start_to_close_timeout=timedelta(seconds=10),
    retry_policy_max_attempts=1,
)
async def batch_limit() -> int:
    return config.batch_max_documents()


@workflows.workflow.define(name="docbox-extract-batch")
class DocBoxExtractBatch:
    @workflows.workflow.entrypoint
    async def run(self, params: BatchParams) -> BatchResult:
        limit = params.max_documents or await batch_limit()
        incoming = await list_input_documents()
        batch = incoming[:limit]

        extracted: list[str] = []
        failed: list[str] = []
        for file in batch:
            try:
                content = await box_io.download_box_file(file.id)
                text = await document_text(content)
                meta_model = await extract_metadata(text, file.name)
                meta = DocumentMetadata.from_extracted(meta_model, file.id, file.name)
                await stage_for_review(file.id, file.name, meta.model_dump_json(indent=2))
                extracted.append(file.name)
            except Exception:
                failed.append(file.name)

        remaining = len(incoming) - len(batch)
        return BatchResult(
            extracted=extracted[:_STAGED_SUMMARY_MAX],
            failed=failed[:_STAGED_SUMMARY_MAX],
            remaining_in_input=remaining,
        )
