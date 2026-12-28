"""Fakes of the two Google APIs the production runtime calls: a bucket and a Cloud Tasks queue (no network)."""

from __future__ import annotations

from content0.jobs.cloud_tasks import TaskExists
from content0.storage.gcs import ObjectMissing


class FakeBucket:
    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.downloads: list[str] = []
        self.fail_upload = False

    def upload(self, name: str, data: bytes, content_type: str) -> None:
        if self.fail_upload:
            raise RuntimeError("bucket unavailable")
        self.objects[name] = (data, content_type)

    def download(self, name: str) -> bytes:
        self.downloads.append(name)
        if name not in self.objects:
            raise ObjectMissing(name)
        return self.objects[name][0]

    def delete(self, name: str) -> None:
        self.objects.pop(name, None)


class FakeTasks:
    def __init__(self) -> None:
        self.tasks: list[tuple[str, dict]] = []
        self.fail: Exception | None = None

    def create_task(self, queue: str, task: dict) -> None:
        if self.fail is not None:
            raise self.fail
        if any(existing["name"] == task["name"] for _, existing in self.tasks):
            raise TaskExists(task["name"])
        self.tasks.append((queue, task))
