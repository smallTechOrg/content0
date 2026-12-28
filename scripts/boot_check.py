"""Boot check: the documented run command starts and serves the built web app.

    uv run python scripts/boot_check.py

Starts ``uv run content0 serve`` as a subprocess on a free port with a throwaway database and file directory,
then checks: ``GET /health`` answers ``{"status": "ok", "version": "dev"}``; ``/`` returns the built page and
its linked JS and CSS answer 200 and are not empty; a log line ``http_request`` was written; and
``data/content0.db`` (the old app's database, when present) has the same size and modification time as
before. Stops the server and exits non-zero on any failure.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
OLD_DB = REPO_ROOT / "data" / "content0.db"
RUN_COMMAND = ["uv", "run", "content0", "serve"]
START_TIMEOUT_S = 60


@dataclass
class Server:
    base_url: str
    process: subprocess.Popen
    log_path: Path
    workdir: Path

    def log(self) -> str:
        return self.log_path.read_text(encoding="utf-8", errors="replace")


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def fetch(url: str, timeout: float = 10) -> tuple[int, bytes, str]:
    """(status, body, content type); HTTP errors are returned, not raised."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:  # noqa: S310 - loopback only
            return response.status, response.read(), response.headers.get("content-type", "")
    except urllib.error.HTTPError as error:
        return error.code, error.read(), error.headers.get("content-type", "")


def old_db_state() -> tuple[int, int] | None:
    if not OLD_DB.exists():
        return None
    stat = OLD_DB.stat()
    return stat.st_size, stat.st_mtime_ns


@contextmanager
def running_server(extra_env: dict[str, str] | None = None) -> Iterator[Server]:
    """Start the documented run command on a free port with a throwaway database and file directory; wait for
    ``/health``; always stop it."""
    workdir = Path(tempfile.mkdtemp(prefix="content0-boot-"))
    port = free_port()
    env = {key: value for key, value in os.environ.items()
           if not key.startswith("CONTENT0_") or key.startswith("CONTENT0_LLM_")}
    env.update({
        "CONTENT0_ENV": "local",
        "CONTENT0_HOST": "127.0.0.1",
        "CONTENT0_PORT": str(port),
        "CONTENT0_PUBLIC_URL": f"http://127.0.0.1:{port}",
        "CONTENT0_DATABASE_URL": f"sqlite:///{workdir / 'boot.sqlite3'}",
        "CONTENT0_FILES_DIR": str(workdir / "files"),
        "CONTENT0_LOG_FORMAT": "json",
        "CONTENT0_VERSION": "dev",
        "PYTHONUNBUFFERED": "1",
        # The server reads .env itself: never let a real Zernio key, a real Figma token or the real bases reach a
        # throwaway server (a blank value, since empty strings are ignored). A journey with the fakes overrides them.
        "CONTENT0_ZERNIO_API_KEY": " ",
        "CONTENT0_ZERNIO_API_BASE": "http://127.0.0.1:9/api/v1",
        "CONTENT0_FIGMA_TOKEN": " ",
        "CONTENT0_FIGMA_API_BASE": "http://127.0.0.1:9/v1",
        **(extra_env or {}),
    })
    log_path = workdir / "server.log"
    with log_path.open("wb") as log_file:
        process = subprocess.Popen(RUN_COMMAND, cwd=REPO_ROOT, env=env, stdout=log_file,  # noqa: S603
                                   stderr=subprocess.STDOUT, start_new_session=True)
        server = Server(f"http://127.0.0.1:{port}", process, log_path, workdir)
        try:
            deadline = time.time() + START_TIMEOUT_S
            while True:
                if process.poll() is not None:
                    raise RuntimeError(f"the server exited with code {process.returncode}:\n{server.log()[-2000:]}")
                try:
                    if fetch(f"{server.base_url}/health", timeout=2)[0] == 200:
                        break
                except OSError:
                    pass
                if time.time() > deadline:
                    raise RuntimeError(f"the server did not answer /health in {START_TIMEOUT_S} s:\n"
                                       f"{server.log()[-2000:]}")
                time.sleep(0.2)
            yield server
        finally:
            stop(process)
            shutil.rmtree(workdir, ignore_errors=True)


def stop(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)       # `uv run` and the server it started
    except ProcessLookupError:
        return
    try:
        process.wait(timeout=15)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=5)


def check(server: Server) -> list[str]:
    """Run every check; returns the lines to print. Raises AssertionError on the first failure."""
    lines = []
    status, body, _ = fetch(f"{server.base_url}/health")
    assert status == 200, f"/health answered {status}"
    health = json.loads(body)
    assert health == {"status": "ok", "version": "dev"}, f"/health answered {health}"
    lines.append(f"health        ok   {health}")

    status, body, content_type = fetch(f"{server.base_url}/")
    page = body.decode("utf-8", errors="replace")
    assert status == 200, f"/ answered {status}: {page[:200]}"
    assert "text/html" in content_type and '<div id="root">' in page, "/ did not return the built web app"
    assets = re.findall(r'(?:src|href)="(/assets/[^"]+\.(?:js|css))"', page)
    assert any(a.endswith(".js") for a in assets), "the page links no built JavaScript"
    assert any(a.endswith(".css") for a in assets), "the page links no built CSS"
    lines.append(f"page          ok   {len(body)} bytes, {len(assets)} linked assets")
    for asset in assets:
        status, body, _ = fetch(f"{server.base_url}{asset}")
        assert status == 200 and len(body) > 0, f"{asset} answered {status} with {len(body)} bytes"
        lines.append(f"asset         ok   {asset} ({len(body)} bytes)")

    status, body, _ = fetch(f"{server.base_url}/api/session")
    assert status == 200, f"/api/session answered {status}"
    session = json.loads(body)["data"]
    assert session["mode"] == "dev" and session["tenant"], f"unexpected session: {session}"
    lines.append(f"session       ok   developer mode, tenant {session['tenant']}, "
                 f"llm_configured={session['llm_configured']}")

    time.sleep(0.3)
    events = []
    for line in server.log().splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            continue
    requests = [event for event in events if event.get("event") == "http_request"]
    assert requests, "no http_request log line was written"
    assert any(event.get("path") == "/health" and event.get("status") == 200 for event in requests)
    lines.append(f"log           ok   {len(requests)} http_request lines")
    return lines


def main() -> int:
    if not (REPO_ROOT / "frontend" / "dist" / "index.html").is_file():
        print("BOOT CHECK FAILED: frontend/dist is missing. Run "
              "`ASDF_NODEJS_VERSION=22.16.0 npm --prefix frontend run build` first.")
        return 1
    before = old_db_state()
    try:
        with running_server() as server:
            for line in check(server):
                print(line)
            process = server.process
        assert process.poll() is not None, "the server is still running"
        print("stopped       ok")
        after = old_db_state()
        assert after == before, f"data/content0.db changed during the run: {before} -> {after}"
        print("old database  ok   " + ("untouched (same size and modification time)" if before else "not present"))
    except (AssertionError, RuntimeError) as error:
        print(f"BOOT CHECK FAILED: {error}")
        return 1
    print("BOOT CHECK OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
