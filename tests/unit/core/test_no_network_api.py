"""A52 as narrowed by A208: content0 talks to no network's API except LinkedIn pages, and only from the LinkedIn
page publisher (``providers/zer0/linkedin.py``) with its base address setting (``config.py``)."""

from __future__ import annotations

from pathlib import Path

SRC = Path(__file__).resolve().parents[3] / "src"
HOSTS = ("api.linkedin.com", "api.twitter.com", "api.x.com", "graph.facebook.com", "graph.instagram.com")
ALLOWED = {"api.linkedin.com": {"content0/providers/zer0/linkedin.py", "content0/config.py"}}


def test_no_source_file_names_a_network_api_host_outside_the_linkedin_publisher() -> None:
    hits = [f"{path.relative_to(SRC)}: {host}" for path in SRC.rglob("*")
            if path.is_file() and path.suffix in (".py", ".md", ".json", ".txt", ".html", ".js")
            for host in HOSTS if host in path.read_text(encoding="utf-8", errors="ignore")
            and str(path.relative_to(SRC)) not in ALLOWED.get(host, set())]
    assert hits == []


def test_the_linkedin_publisher_is_the_one_place_that_names_linkedin() -> None:
    publisher = (SRC / "content0/providers/zer0/linkedin.py").read_text(encoding="utf-8")
    assert "/rest/posts" in publisher
