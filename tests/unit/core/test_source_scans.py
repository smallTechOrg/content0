"""Scans of the source tree: the session-import guard and "no brand values in code"."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
SRC = REPO_ROOT / "src" / "content0"
MIGRATIONS = REPO_ROOT / "migrations"

# Only these may import the session machinery (architecture.md › Tenancy).
SESSION_ALLOWED_DIRS = ("db/",)
SESSION_ALLOWED_FILES = ("jobs/runner.py",)
FORBIDDEN_NAMES = {
    "sqlalchemy.orm": {"Session", "sessionmaker", "scoped_session"},
    "sqlalchemy": {"text", "create_engine"},
    "sqlalchemy.sql": {"text"},
    "sqlalchemy.sql.expression": {"text"},
    "content0.db.engine": {"get_engine", "build_engine"},
}
# system_session (no tenant filter): the tenant row, job claiming, stale-job recovery, the health probe.
# Phase 3 adds the web-session lookup here.
SYSTEM_SESSION_ALLOWED = {"db/system.py", "jobs/runner.py"}

HEX = re.compile(r"#[0-9a-fA-F]{6}\b")
BRAND_VALUE_ALLOWED_HEX = {"design/color.py": {"#000000", "#FFFFFF"}}


def python_files() -> list[Path]:
    return sorted(path for path in SRC.rglob("*.py"))


def relative(path: Path) -> str:
    return path.relative_to(SRC).as_posix()


def runtime_imports(tree: ast.AST) -> list[ast.Import | ast.ImportFrom]:
    """Import statements that run: those under ``if TYPE_CHECKING:`` are left out."""
    found: list[ast.Import | ast.ImportFrom] = []

    def visit(node: ast.AST) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.If) and "TYPE_CHECKING" in ast.unparse(child.test):
                for other in child.orelse:
                    visit(other)
                continue
            if isinstance(child, ast.Import | ast.ImportFrom):
                found.append(child)
            visit(child)

    visit(tree)
    return found


def session_violations(path: Path) -> list[str]:
    problems = []
    for node in runtime_imports(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom):
            forbidden = FORBIDDEN_NAMES.get(node.module or "", set())
            for alias in node.names:
                if alias.name in forbidden or (forbidden and alias.name == "*"):
                    problems.append(f"{relative(path)}:{node.lineno} imports {alias.name} from {node.module}")
        else:
            for alias in node.names:
                if alias.name == "sqlalchemy" or alias.name.startswith("sqlalchemy."):
                    problems.append(f"{relative(path)}:{node.lineno} imports the module {alias.name}")
    return problems


def test_session_machinery_is_imported_only_inside_db_and_the_job_runner() -> None:
    problems = []
    for path in python_files():
        name = relative(path)
        if name.startswith(SESSION_ALLOWED_DIRS) or name in SESSION_ALLOWED_FILES:
            continue
        problems += session_violations(path)
    assert problems == [], "\n".join(problems)


def test_the_guard_itself_catches_a_runtime_import_and_allows_a_type_only_one(tmp_path: Path) -> None:
    bad = tmp_path / "bad.py"
    bad.write_text("from sqlalchemy.orm import Session\nfrom sqlalchemy import select, text\n"
                   "from content0.db.engine import get_engine\nimport sqlalchemy\n")
    good = tmp_path / "good.py"
    good.write_text("from typing import TYPE_CHECKING\nfrom sqlalchemy import select\n"
                    "if TYPE_CHECKING:\n    from sqlalchemy.orm import Session\n")

    def check(path: Path) -> list[str]:
        return [n for n in (
            f"{alias.name}" for node in runtime_imports(ast.parse(path.read_text()))
            for alias in node.names
            if (isinstance(node, ast.ImportFrom) and alias.name in FORBIDDEN_NAMES.get(node.module or "", set()))
            or (isinstance(node, ast.Import) and alias.name.startswith("sqlalchemy"))
        )]

    assert sorted(check(bad)) == ["Session", "get_engine", "sqlalchemy", "text"]
    assert check(good) == []


def test_system_session_is_used_only_by_its_pinned_callers() -> None:
    users = {relative(path) for path in python_files() if "system_session" in path.read_text(encoding="utf-8")}
    assert users == SYSTEM_SESSION_ALLOWED


def test_every_model_except_tenant_is_tenant_owned_with_tenant_first_in_every_index() -> None:
    from content0.db import models  # noqa: F401
    from content0.db.base import Base, TenantOwned

    for mapper in Base.registry.mappers:
        cls = mapper.class_
        if cls.__name__ == "Tenant":
            assert not issubclass(cls, TenantOwned)
            continue
        assert issubclass(cls, TenantOwned), f"{cls.__name__} must inherit TenantOwned"
        table = cls.__table__
        assert table.c.tenant.nullable is False
        for index in table.indexes:
            assert list(index.columns)[0].name == "tenant", f"{index.name}: tenant must be the first column"
        for constraint in table.constraints:
            if constraint.__class__.__name__ == "UniqueConstraint":
                assert list(constraint.columns)[0].name == "tenant", f"{table.name}: unique must start with tenant"


def scanned_text_files() -> list[Path]:
    files = python_files()
    for folder, patterns in ((SRC / "render" / "templates", ("*",)), (SRC / "render" / "js", ("*",)),
                             (SRC / "prompts", ("*",))):
        if folder.is_dir():
            for pattern in patterns:
                files += [path for path in folder.rglob(pattern) if path.is_file()]
    return [path for path in files if "fonts/bundled/" not in relative(path)]


def bundled_family_names() -> list[str]:
    manifest = json.loads((SRC / "fonts" / "bundled" / "manifest.json").read_text(encoding="utf-8"))
    return [family["family"] for family in manifest["families"]]


def test_no_hex_colour_literal_lives_in_code_templates_or_prompts() -> None:
    problems = []
    for path in scanned_text_files():
        allowed = BRAND_VALUE_ALLOWED_HEX.get(relative(path), set())
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
            for match in HEX.findall(line):
                if match.upper() not in allowed:
                    problems.append(f"{relative(path)}:{number} {match}")
    assert problems == [], "\n".join(problems)


def test_no_font_family_name_lives_in_code_templates_or_prompts() -> None:
    names = bundled_family_names()
    assert len(names) == 6
    patterns = [re.compile(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])") for name in names]
    problems = []
    for path in scanned_text_files():
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
            for name, pattern in zip(names, patterns, strict=True):
                if pattern.search(line):
                    problems.append(f"{relative(path)}:{number} {name}")
    assert problems == [], "\n".join(problems)


def test_no_tenant_or_brand_name_lives_in_code() -> None:
    problems = [relative(path) for path in scanned_text_files()
                if re.search(r"small\s?tech", path.read_text(encoding="utf-8", errors="replace"), re.I)]
    assert problems == []


def test_no_network_api_host_lives_in_code() -> None:
    hosts = ("api.linkedin.com", "api.twitter.com", "api.x.com", "graph.facebook.com", "graph.instagram.com")
    allowed = {"api.linkedin.com": {"providers/zer0/linkedin.py", "config.py"}}     # A208: LinkedIn pages only
    problems = [f"{relative(path)}: {host}" for path in scanned_text_files() for host in hosts
                if host in path.read_text(encoding="utf-8", errors="replace")
                and not any(relative(path).endswith(name) for name in allowed.get(host, set()))]
    assert problems == []
