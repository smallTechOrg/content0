"""``CONTENT0_JOB_MODE=cloud_tasks``: one Cloud Tasks HTTP task per job (A35, A183).

The task POSTs ``<CONTENT0_PUBLIC_URL>/internal/jobs/<job_id>/run`` with ``Authorization: Bearer
<CONTENT0_INTERNAL_TOKEN>``; that route runs the job inside the request. The task is named after the job, so
dispatching the same job twice creates one task (Cloud Tasks answers 409, taken as done). The dispatch deadline
is Cloud Tasks' maximum, 30 minutes, which covers the longest video render; the Cloud Run request timeout is
longer still.
"""

from __future__ import annotations

import base64
import threading
from typing import Protocol

import httpx

from content0.config import Settings, get_settings
from content0.errors import ConfigError
from content0.gcp import MetadataToken, TokenProvider, request

TASKS_API = "https://cloudtasks.googleapis.com/v2"
DISPATCH_DEADLINE = "1800s"


class TaskExists(Exception):
    """A task with this name already exists (or ran recently): the job is already dispatched."""


class TasksClient(Protocol):
    def create_task(self, queue: str, task: dict) -> None: ...   # TaskExists on 409


class CloudTasksRest:
    """``projects.locations.queues.tasks.create`` as the runtime service account."""

    def __init__(self, *, token: TokenProvider | None = None, client: httpx.Client | None = None,
                 base_url: str = TASKS_API) -> None:
        self._token = token or MetadataToken()
        self._client = client or httpx.Client(timeout=15)
        self._base = base_url.rstrip("/")

    def create_task(self, queue: str, task: dict) -> None:
        response = request(self._client, self._token, "POST", f"{self._base}/{queue}/tasks", json={"task": task})
        if response.status_code == 409:
            raise TaskExists(task.get("name", ""))
        response.raise_for_status()


_client: TasksClient | None = None
_lock = threading.Lock()


def get_client() -> TasksClient:
    global _client
    with _lock:
        if _client is None:
            _client = CloudTasksRest()
        return _client


def set_client(client: TasksClient | None) -> None:
    """Install a client (tests install a fake), or forget it."""
    global _client
    with _lock:
        _client = client


def build_task(settings: Settings, job_id: str) -> tuple[str, dict]:
    """(queue, task) for one job. ``ConfigError`` when the queue, the token or the public URL is missing."""
    queue = (settings.cloud_tasks_queue or "").strip()
    token = settings.internal_token.get_secret_value() if settings.internal_token else ""
    if not queue or not token:
        raise ConfigError("CONTENT0_JOB_MODE=cloud_tasks needs CONTENT0_CLOUD_TASKS_QUEUE and CONTENT0_INTERNAL_TOKEN")
    url = f"{settings.public_url.rstrip('/')}/internal/jobs/{job_id}/run"
    task = {
        "name": f"{queue}/tasks/{job_id}",
        "dispatchDeadline": DISPATCH_DEADLINE,
        "httpRequest": {
            "httpMethod": "POST",
            "url": url,
            "headers": {"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            "body": base64.b64encode(b"{}").decode("ascii"),
        },
    }
    return queue, task


def enqueue(job_id: str) -> None:
    """Create the job's task. A task that already exists counts as dispatched."""
    queue, task = build_task(get_settings(), job_id)
    try:
        get_client().create_task(queue, task)
    except TaskExists:
        return
