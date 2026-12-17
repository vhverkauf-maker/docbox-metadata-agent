"""Box REST API access.

Plain helpers do the HTTP work; thin activities wrap them. The scheduled runs
act as the deployment, so Box is reached directly with a service token from the
``BOX_ACCESS_TOKEN`` secret instead of the OAuth-only Box connector. All
endpoints are on the fixed origin ``https://api.box.com``.
"""

import base64
from datetime import timedelta
from typing import Any

import mistralai.workflows as workflows
from pydantic import BaseModel, ConfigDict

from worker.workflows import config

BOX_API_BASE_URL = "https://api.box.com"
SIDECAR_SUFFIX = ".metadaten.json"


class BoxFile(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    id: str
    name: str


class BoxFileContent(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    id: str
    name: str
    content_b64: str


def is_sidecar(name: str) -> bool:
    return name.endswith(SIDECAR_SUFFIX)


async def _box_request(
    method: str,
    path: str,
    *,
    json_body: dict[str, Any] | None = None,
    data: dict[str, str] | None = None,
    files: dict[str, Any] | None = None,
) -> "Any":
    import httpx

    try:
        async with httpx.AsyncClient(
            base_url=BOX_API_BASE_URL,
            timeout=30,
            follow_redirects=True,
        ) as client:
            response = await client.request(
                method,
                path,
                headers={"Authorization": f"Bearer {config.box_access_token()}"},
                json=json_body,
                data=data,
                files=files,
            )
    except httpx.RequestError:
        raise workflows.WorkflowError("box_unavailable") from None
    if response.status_code in {429, 502, 503, 504}:
        raise workflows.WorkflowError(f"box_http_{response.status_code}", next_retry_delay=timedelta(seconds=10))
    if response.status_code >= 400:
        raise workflows.WorkflowError(f"box_http_{response.status_code}", non_retryable=True)
    return response


async def _list_folder_files(folder_id: str) -> list[BoxFile]:
    files: list[BoxFile] = []
    offset = 0
    while True:
        response = await _box_request(
            "GET", f"/2.0/folders/{folder_id}/items?limit=200&offset={offset}&fields=id,name,type"
        )
        body = response.json()
        for entry in body.get("entries", []):
            if entry.get("type") == "file":
                files.append(BoxFile(id=str(entry["id"]), name=str(entry["name"])))
        total = int(body.get("total_count", len(files)))
        offset += int(body.get("limit", 200))
        if offset >= total or not body.get("entries"):
            break
    return files


async def _download_file(file_id: str) -> BoxFileContent:
    name_response = await _box_request("GET", f"/2.0/files/{file_id}?fields=name")
    name = str(name_response.json().get("name", file_id))
    content = await _box_request("GET", f"/2.0/files/{file_id}/content")
    return BoxFileContent(id=file_id, name=name, content_b64=base64.b64encode(content.content).decode("ascii"))


async def _upload_or_replace_text_file(folder_id: str, name: str, content: str) -> str:
    existing = {item.name: item.id for item in await _list_folder_files(folder_id)}
    payload = content.encode("utf-8")
    if name in existing:
        response = await _box_request(
            "POST",
            f"/2.0/files/{existing[name]}/content",
            files={"file": (name, payload)},
        )
        return str(response.json()["id"])
    response = await _box_request(
        "POST",
        "/2.0/files/content",
        data={"attributes": f'{{"name": "{name}", "parent": {{"id": "{folder_id}"}}}}'},
        files={"file": (name, payload)},
    )
    return str(response.json()["id"])


async def _read_text_file(file_id: str) -> str:
    content = await _box_request("GET", f"/2.0/files/{file_id}/content")
    return content.content.decode("utf-8", errors="replace")


async def _move_file(file_id: str, folder_id: str) -> None:
    await _box_request("PUT", f"/2.0/files/{file_id}", json_body={"parent": {"id": folder_id}})


async def _delete_file(file_id: str) -> None:
    await _box_request("DELETE", f"/2.0/files/{file_id}")


@workflows.activity(
    name="box-list-folder",
    start_to_close_timeout=timedelta(seconds=60),
    retry_policy_max_attempts=3,
)
async def list_box_folder(folder_id: str) -> list[BoxFile]:
    return await _list_folder_files(folder_id)


@workflows.activity(
    name="box-download-file",
    start_to_close_timeout=timedelta(seconds=120),
    retry_policy_max_attempts=3,
)
async def download_box_file(file_id: str) -> BoxFileContent:
    return await _download_file(file_id)


@workflows.activity(
    name="box-upload-text-file",
    start_to_close_timeout=timedelta(seconds=60),
    retry_policy_max_attempts=3,
)
async def upload_or_replace_box_text_file(folder_id: str, name: str, content: str) -> str:
    return await _upload_or_replace_text_file(folder_id, name, content)


@workflows.activity(
    name="box-read-text-file",
    start_to_close_timeout=timedelta(seconds=60),
    retry_policy_max_attempts=3,
)
async def read_box_text_file(file_id: str) -> str:
    return await _read_text_file(file_id)


@workflows.activity(
    name="box-move-file",
    start_to_close_timeout=timedelta(seconds=60),
    retry_policy_max_attempts=3,
)
async def move_box_file(file_id: str, folder_id: str) -> None:
    await _move_file(file_id, folder_id)


@workflows.activity(
    name="box-delete-file",
    start_to_close_timeout=timedelta(seconds=60),
    retry_policy_max_attempts=3,
)
async def delete_box_file(file_id: str) -> None:
    await _delete_file(file_id)
