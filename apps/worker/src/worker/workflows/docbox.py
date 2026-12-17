"""DocBox API push activity.

The endpoint and payload follow the plan's HTTP contract; the path template and
base URL come from the worker environment so they can be matched to the DocBox
OpenAPI spec without a code change. The DocBox API key arrives as the
``DOCBOX_API_KEY`` workspace secret and is attached per request, never stored
in workflow state.
"""

from datetime import timedelta

import mistralai.workflows as workflows
from pydantic import BaseModel, ConfigDict

from worker.workflows import config
from worker.workflows.metadata import DocumentMetadata


class DocBoxPushPayload(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    source: str = "box"
    source_file_id: str
    source_file_name: str
    metadata: DocumentMetadata


def _docbox_url(payload: DocBoxPushPayload) -> str:
    return config.docbox_base_url() + config.docbox_metadata_path_template().format(
        source_file_id=payload.source_file_id
    )


def _retry_after_seconds(value: str | None) -> timedelta | None:
    if value is None:
        return None
    try:
        return timedelta(seconds=max(1, int(value)))
    except ValueError:
        return None


@workflows.activity(
    name="docbox-push-metadata",
    start_to_close_timeout=timedelta(seconds=30),
    retry_policy_max_attempts=4,
)
async def push_metadata_to_docbox(payload: DocBoxPushPayload) -> str:
    import httpx

    url = _docbox_url(payload)
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
            response = await client.post(
                url,
                headers={"Authorization": f"Bearer {config.docbox_api_key()}"},
                json=payload.model_dump(mode="json"),
            )
    except httpx.RequestError:
        raise workflows.WorkflowError("docbox_unavailable") from None
    if response.status_code in {429, 502, 503, 504}:
        raise workflows.WorkflowError(
            f"docbox_http_{response.status_code}",
            next_retry_delay=_retry_after_seconds(response.headers.get("Retry-After")),
        )
    if response.status_code >= 400:
        raise workflows.WorkflowError(f"docbox_http_{response.status_code}", non_retryable=True)
    return str(response.status_code)
