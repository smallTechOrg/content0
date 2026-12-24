"""Isolation with two tenants, ``alpha`` and ``beta``, at the session, file and job layers.
(The HTTP walk over every route is ``tests/integration/test_isolation_http.py``, slice P1-I.)"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import aliased, selectinload

from content0.db.models import AssetFile, Brand, BrandVersion, Job, Post, PostCaption, Tenant
from content0.db.session import tenant_session
from content0.deps import Deps
from content0.errors import TenantViolation
from content0.jobs import registry, runner
from content0.jobs.reporter import StepReporter
from content0.storage.files import FileNotFound
from content0.tenancy.context import TenantContext
from tests.fakes.fake_llm import FakeLLM


def make_brand(ctx: TenantContext, name: str, versions: int = 2) -> str:
    with tenant_session(ctx) as session:
        brand = Brand(name=name)
        brand.versions = [BrandVersion(number=n, profile={"name": name}, design_system={})
                          for n in range(1, versions + 1)]
        session.add(brand)
        session.flush()
        post = Post(brand_id=brand.id, title=f"{name} post", topic=f"{name} topic", channels=["x"])
        post.captions = [PostCaption(channel="x", text=f"{name} caption")]
        session.add(post)
        session.flush()
        return brand.id


@pytest.fixture
def brands(alpha: TenantContext, beta: TenantContext) -> tuple[str, str]:
    return make_brand(alpha, "Alpha Brand"), make_brand(beta, "Beta Brand")


# --- session layer ------------------------------------------------------------------------------------

def test_new_rows_get_the_sessions_tenant(alpha: TenantContext, brands: tuple[str, str]) -> None:
    with tenant_session(alpha) as session:
        brand = session.get(Brand, brands[0])
        assert brand is not None and brand.tenant == "alpha"
        assert {v.tenant for v in brand.versions} == {"alpha"}


def test_get_by_id_returns_nothing_for_another_tenants_row(alpha: TenantContext, beta: TenantContext,
                                                          brands: tuple[str, str]) -> None:
    with tenant_session(beta) as session:
        assert session.get(Brand, brands[0]) is None
        assert session.get(Brand, brands[1]) is not None
    with tenant_session(alpha) as session:
        assert session.get(Brand, brands[1]) is None


def test_filtered_queries_counts_and_text_search_see_only_own_rows(alpha: TenantContext, beta: TenantContext,
                                                                  brands: tuple[str, str]) -> None:
    with tenant_session(beta) as session:
        assert [b.name for b in session.scalars(select(Brand))] == ["Beta Brand"]
        assert session.scalars(select(Brand).where(Brand.name == "Alpha Brand")).all() == []
        assert session.scalars(select(Brand).where(Brand.id == brands[0])).all() == []
        assert session.scalar(select(func.count()).select_from(Brand)) == 1
        assert session.scalar(select(func.count(BrandVersion.id))) == 2
        assert session.scalars(select(Post).where(Post.topic.like("%Alpha%"))).all() == []
        assert session.scalars(select(Brand.name)).all() == ["Beta Brand"]            # column selects too


def test_joins_and_aliases_cannot_reach_another_tenants_rows(alpha: TenantContext, beta: TenantContext,
                                                            brands: tuple[str, str]) -> None:
    with tenant_session(beta) as session:
        joined = session.execute(select(Brand.name, BrandVersion.number).join(BrandVersion)).all()
        assert {name for name, _ in joined} == {"Beta Brand"} and len(joined) == 2
        # a join that asks for alpha's parent by id finds no child rows either
        rows = session.scalars(select(BrandVersion).join(Brand).where(Brand.id == brands[0])).all()
        assert rows == []
        # a child row of alpha addressed directly through its foreign key
        assert session.scalars(select(BrandVersion).where(BrandVersion.brand_id == brands[0])).all() == []
        other = aliased(Brand)
        assert session.scalars(select(other).where(other.id == brands[0])).all() == []
        captions = session.scalars(select(PostCaption).join(Post).join(Brand, Post.brand_id == Brand.id)).all()
        assert [c.text for c in captions] == ["Beta Brand caption"]


def test_relationship_loads_are_filtered_lazy_and_eager(alpha: TenantContext, beta: TenantContext,
                                                       brands: tuple[str, str]) -> None:
    # A row of beta that points at alpha's brand id (a forged or corrupted foreign key): alpha's relationship
    # must still load only alpha's rows.
    with tenant_session(beta) as session:
        session.add(BrandVersion(brand_id=brands[0], number=3, profile={"name": "smuggled"}, design_system={}))
    with tenant_session(alpha) as session:
        brand = session.get(Brand, brands[0])
        assert brand is not None
        assert [v.number for v in brand.versions] == [1, 2]                         # lazy load
        eager = session.scalars(select(Brand).options(selectinload(Brand.versions))).all()
        assert [(b.name, len(b.versions)) for b in eager] == [("Alpha Brand", 2)]   # eager load
        post = session.scalars(select(Post)).one()
        assert [c.text for c in post.captions] == ["Alpha Brand caption"]


def test_bulk_update_and_delete_touch_only_own_rows(alpha: TenantContext, beta: TenantContext,
                                                   brands: tuple[str, str]) -> None:
    with tenant_session(beta) as session:
        changed = session.execute(update(Brand).values(status="active")).rowcount
        assert changed == 1
        assert session.execute(update(Brand).where(Brand.id == brands[0]).values(name="Hijacked")).rowcount == 0
        assert session.execute(delete(BrandVersion).where(BrandVersion.brand_id == brands[0])).rowcount == 0
        assert session.execute(delete(PostCaption)).rowcount == 1
    with tenant_session(alpha) as session:
        brand = session.get(Brand, brands[0])
        assert brand is not None and (brand.name, brand.status) == ("Alpha Brand", "draft")
        assert len(brand.versions) == 2
        assert session.scalar(select(func.count(PostCaption.id))) == 1


def test_inserting_with_a_foreign_tenant_raises_and_saves_nothing(alpha: TenantContext, beta: TenantContext) -> None:
    with pytest.raises(TenantViolation):
        with tenant_session(alpha) as session:
            session.add(Brand(name="Ok"))
            session.add(Brand(name="Smuggled", tenant="beta"))
    for ctx in (alpha, beta):
        with tenant_session(ctx) as session:
            assert session.scalars(select(Brand)).all() == []


def test_changing_the_tenant_of_a_row_raises(alpha: TenantContext, brands: tuple[str, str]) -> None:
    with pytest.raises(TenantViolation):
        with tenant_session(alpha) as session:
            brand = session.get(Brand, brands[0])
            assert brand is not None
            brand.tenant = "beta"
    with tenant_session(alpha) as session:
        assert session.get(Brand, brands[0]) is not None


def test_the_tenant_table_cannot_be_written_through_a_tenant_session(alpha: TenantContext) -> None:
    with pytest.raises(TenantViolation):
        with tenant_session(alpha) as session:
            session.add(Tenant(slug="gamma", name="Gamma", settings={}))


def test_a_context_whose_tenant_is_not_a_slug_is_refused(make_ctx: Callable[..., TenantContext]) -> None:
    for bad in ("", "Alpha", "a", "../beta", "alpha;drop"):
        with pytest.raises(TenantViolation):
            with tenant_session(make_ctx(bad)):
                pass


def test_an_error_inside_the_session_rolls_everything_back(alpha: TenantContext) -> None:
    with pytest.raises(RuntimeError):
        with tenant_session(alpha) as session:
            session.add(Brand(name="Half done"))
            session.flush()
            raise RuntimeError("boom")
    with tenant_session(alpha) as session:
        assert session.scalars(select(Brand)).all() == []


# --- file layer ---------------------------------------------------------------------------------------

def test_files_are_stored_under_their_tenant_and_invisible_to_the_other(deps: Deps, alpha: TenantContext,
                                                                       beta: TenantContext, workdir) -> None:  # type: ignore[no-untyped-def]
    a_file = deps.files.put(alpha, kind="logo", data=b"alpha-bytes", ext="svg", mime="image/svg+xml")
    b_file = deps.files.put(beta, kind="logo", data=b"beta-bytes", ext="svg", mime="image/svg+xml")
    assert deps.files.open_path(alpha, a_file.id).relative_to(workdir / "files").parts[0] == "alpha"
    assert deps.files.open_path(beta, b_file.id).relative_to(workdir / "files").parts[0] == "beta"
    with tenant_session(alpha) as session:
        keys = session.scalars(select(AssetFile.storage_key)).all()
    assert keys == [f"alpha/logo/{a_file.id}.svg"]
    for action in (deps.files.read, deps.files.open_path, deps.files.info, deps.files.delete):
        with pytest.raises(FileNotFound):
            action(beta, a_file.id)
    assert deps.files.read(alpha, a_file.id) == b"alpha-bytes"                   # still there after beta's delete


def test_a_row_whose_storage_key_points_into_another_tenant_is_refused(deps: Deps, alpha: TenantContext,
                                                                      beta: TenantContext) -> None:
    a_file = deps.files.put(alpha, kind="logo", data=b"alpha-bytes", ext="svg", mime="image/svg+xml")
    b_file = deps.files.put(beta, kind="logo", data=b"beta-bytes", ext="svg", mime="image/svg+xml")
    with tenant_session(beta) as session:      # simulate a corrupted or forged key on beta's own row
        row = session.get(AssetFile, b_file.id)
        assert row is not None
        row.storage_key = f"alpha/logo/{a_file.id}.svg"
    for action in (deps.files.read, deps.files.open_path):
        with pytest.raises(FileNotFound):
            action(beta, b_file.id)
    with tenant_session(beta) as session:
        row = session.get(AssetFile, b_file.id)
        assert row is not None
        row.storage_key = f"beta/../alpha/logo/{a_file.id}.svg"
    with pytest.raises(FileNotFound):
        deps.files.read(beta, b_file.id)


# --- job layer ----------------------------------------------------------------------------------------

def test_a_job_runs_with_its_submitters_tenant_and_writes_only_there(
        monkeypatch: pytest.MonkeyPatch, deps: Deps, fake_llm: FakeLLM, make_ctx: Callable[..., TenantContext],
        alpha: TenantContext, beta: TenantContext, brands: tuple[str, str], workdir) -> None:  # type: ignore[no-untyped-def]
    from content0.llm.client import CallContext
    from content0.llm.json_tools import chat_json

    seen: list[TenantContext] = []

    async def handler(ctx: TenantContext, job_input: dict, report: StepReporter) -> dict:
        seen.append(ctx)
        with tenant_session(ctx) as session:      # what a pipeline does: read context, call the model, save
            names = session.scalars(select(Brand.name)).all()
            captions = session.scalars(select(PostCaption.text)).all()
        prompt = f"<step:plan>\nBrands: {names}\nExamples: {captions}"
        await chat_json(deps.llm, [{"role": "user", "content": prompt}],
                        ctx=CallContext(tenant=ctx.tenant, job_id=report.job_id, purpose="plan"), usage=report.usage)
        stored = deps.files.put(ctx, kind="render_png", data=b"png", ext="png", mime="image/png")
        with tenant_session(ctx) as session:
            session.add(Brand(name=f"made by job for {ctx.tenant}"))
        return {"file_id": stored.id}

    monkeypatch.setitem(registry.HANDLERS, "produce_post", handler)
    editor = make_ctx("alpha", role="editor", sub="alice")
    job_id = runner.submit(editor, "produce_post", {"post_ids": []})

    view = runner.get_job(alpha, job_id)
    assert view.status == "succeeded"
    assert seen == [TenantContext(tenant="alpha", actor=editor.actor, role="editor", source="job")]
    # only alpha rows and files were written
    with tenant_session(alpha) as session:
        assert "made by job for alpha" in session.scalars(select(Brand.name)).all()
        assert session.get(Job, job_id) is not None
    with tenant_session(beta) as session:
        assert session.scalars(select(Brand.name)).all() == ["Beta Brand"]
        assert session.get(Job, job_id) is None
    file_id = view.result["file_id"]  # type: ignore[index]
    assert deps.files.open_path(alpha, file_id).relative_to(workdir / "files").parts[0] == "alpha"
    with pytest.raises(FileNotFound):
        deps.files.read(beta, file_id)
    # nothing of beta reached a prompt
    assert "Alpha Brand" in fake_llm.all_text()
    assert "Beta" not in fake_llm.all_text()
    assert [call.ctx.tenant for call in fake_llm.calls] == ["alpha"]
    assert view.usage.llm_calls == 1


def test_a_job_is_invisible_and_uncancellable_from_another_tenant(monkeypatch: pytest.MonkeyPatch,
                                                                 alpha: TenantContext, beta: TenantContext) -> None:
    from content0.errors import NotFound

    monkeypatch.setattr(runner, "dispatch", lambda job_id: None)
    job_id = runner.submit(alpha, "render_post", {})
    with pytest.raises(NotFound):
        runner.get_job(beta, job_id)
    with pytest.raises(NotFound):
        runner.request_cancel(beta, job_id)
    assert runner.active_job_id(beta, "post", "po_1") is None
    assert runner.get_job(alpha, job_id).status == "queued"


def test_the_job_context_comes_from_the_row_not_from_the_caller(monkeypatch: pytest.MonkeyPatch,
                                                               alpha: TenantContext, beta: TenantContext) -> None:
    seen: list[str] = []

    async def handler(ctx: TenantContext, job_input: dict, report: StepReporter) -> dict:
        seen.append(ctx.tenant)
        return {}

    monkeypatch.setitem(registry.HANDLERS, "render_post", handler)
    monkeypatch.setattr(runner, "dispatch", lambda job_id: None)
    job_id = runner.submit(beta, "render_post", {})
    runner.run_job(job_id)                         # whoever runs it, it runs as beta
    assert seen == ["beta"]
    assert runner.get_job(beta, job_id).status == "succeeded"
