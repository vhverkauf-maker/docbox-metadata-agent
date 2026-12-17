"""Conversational review workflow, published in Vibe Work.

Lists the documents staged by the batch, shows each document with its extracted
metadata and waits for an accept/decline decision. Accepted documents are pushed
to DocBox and filed as processed; declined ones are filed as rejected. A failed
DocBox push leaves the document staged so the review can be repeated.
"""

from datetime import timedelta

import mistralai.workflows as workflows
import mistralai.workflows.plugins.mistralai as workflows_mistralai
from pydantic import BaseModel, ConfigDict

from worker.workflows import box_io, config
from worker.workflows.docbox import DocBoxPushPayload, push_metadata_to_docbox
from worker.workflows.metadata import DocumentMetadata, format_metadata_markdown


class ReviewParams(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)


class StagedDocument(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    metadata: DocumentMetadata
    document_file_id: str
    sidecar_file_id: str


@workflows.activity(
    name="docbox-list-staged",
    start_to_close_timeout=timedelta(seconds=120),
    retry_policy_max_attempts=3,
)
async def list_staged_documents() -> list[StagedDocument]:
    review_folder = config.review_folder_id()
    if not review_folder:
        raise workflows.WorkflowError("box_folders_not_configured", non_retryable=True)
    items = await box_io._list_folder_files(review_folder)
    sidecars = [item for item in items if box_io.is_sidecar(item.name)]
    document_ids = {item.id for item in items if not box_io.is_sidecar(item.name)}
    staged: list[StagedDocument] = []
    for sidecar in sidecars:
        try:
            meta = DocumentMetadata.model_validate_json(await box_io._read_text_file(sidecar.id))
        except Exception:
            continue
        if meta.source_file_id in document_ids:
            staged.append(
                StagedDocument(
                    metadata=meta,
                    document_file_id=meta.source_file_id,
                    sidecar_file_id=sidecar.id,
                )
            )
    return staged


@workflows.activity(
    name="docbox-file-reviewed-document",
    start_to_close_timeout=timedelta(seconds=90),
    retry_policy_max_attempts=3,
)
async def file_reviewed_document(document_file_id: str, sidecar_file_id: str, accepted: bool) -> None:
    done_folder = config.done_folder_id()
    rejected_folder = config.rejected_folder_id()
    if not done_folder or not rejected_folder:
        raise workflows.WorkflowError("box_folders_not_configured", non_retryable=True)
    await box_io._move_file(document_file_id, done_folder if accepted else rejected_folder)
    await box_io._delete_file(sidecar_file_id)


@workflows.workflow.define(name="docbox-review")
class DocBoxReview(workflows.InteractiveWorkflow):
    @workflows.workflow.entrypoint
    async def run(self, params: ReviewParams) -> workflows_mistralai.ChatAssistantWorkflowOutput:
        staged = await list_staged_documents()
        if not staged:
            return workflows_mistralai.ChatAssistantWorkflowOutput(
                content=[
                    workflows_mistralai.TextOutput(text="Es warten keine Dokumente auf die Freigabe.")
                ]
            )

        approved: list[str] = []
        declined: list[str] = []
        failed: list[str] = []
        for doc in staged:
            await workflows_mistralai.send_assistant_message(
                f"**Dokument zur Freigabe**\n\n{format_metadata_markdown(doc.metadata)}"
            )
            confirmation = await self.wait_for_input(
                workflows_mistralai.AcceptDeclineConfirmation(
                    description=f"Metadaten für „{doc.metadata.source_file_name}“ an DocBox übergeben?",
                    accept_label="Freigeben",
                    decline_label="Ablehnen",
                )
            )
            if workflows_mistralai.is_accepted(confirmation):
                try:
                    await push_metadata_to_docbox(
                        DocBoxPushPayload(
                            source_file_id=doc.metadata.source_file_id,
                            source_file_name=doc.metadata.source_file_name,
                            metadata=doc.metadata,
                        )
                    )
                    await file_reviewed_document(doc.document_file_id, doc.sidecar_file_id, accepted=True)
                    approved.append(doc.metadata.source_file_name)
                except Exception:
                    failed.append(doc.metadata.source_file_name)
            else:
                await file_reviewed_document(doc.document_file_id, doc.sidecar_file_id, accepted=False)
                declined.append(doc.metadata.source_file_name)

        summary_lines = [
            f"Freigegeben: {len(approved)}" + (f" ({', '.join(approved)})" if approved else ""),
            f"Abgelehnt: {len(declined)}" + (f" ({', '.join(declined)})" if declined else ""),
        ]
        if failed:
            summary_lines.append(f"Fehlgeschlagen (bleibt in der Freigabe): {', '.join(failed)}")
        return workflows_mistralai.ChatAssistantWorkflowOutput(
            content=[workflows_mistralai.TextOutput(text="\n".join(summary_lines))]
        )
