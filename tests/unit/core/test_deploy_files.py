"""The deploy files only add to the Cloud Run service's settings: ``--set-env-vars`` / ``--set-secrets`` (and
their ``--clear-*`` and ``--remove-*`` siblings) would drop what Terraform put there."""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
DEPLOY_FILES = sorted([*(REPO / "deploy").rglob("*"), *(REPO / ".github" / "workflows").rglob("*.yml")])
CLOBBERING = re.compile(r"--(set|clear|remove)-(env-vars|secrets)\b")


def test_no_deploy_file_replaces_or_clears_the_services_env_or_secrets() -> None:
    files = [path for path in DEPLOY_FILES if path.is_file()]
    assert any(path.name == "deploy.sh" for path in files)
    found = [f"{path.relative_to(REPO)}:{number}: {line.strip()}"
             for path in files for number, line in enumerate(path.read_text(errors="replace").splitlines(), 1)
             if CLOBBERING.search(line)]
    assert found == []


def test_the_deploy_script_updates_env_and_secrets_by_key() -> None:
    script = (REPO / "deploy" / "deploy.sh").read_text()
    assert '--update-env-vars "$ENV_VARS"' in script and '--update-secrets "$SECRETS"' in script
