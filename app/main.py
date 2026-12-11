from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

from fastapi import FastAPI, File, Form, HTTPException, UploadFile  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from app import agent, db, llm, sources  # noqa: E402
from app.platforms import PLATFORMS  # noqa: E402

QUICK_LABELS = {"shorter": "Shorter", "punchier": "Punchier", "proof": "Add proof", "cta": "Stronger CTA",
                "less_salesy": "Less salesy", "story": "Make it a story"}
GOALS = ["Awareness", "Engagement", "Lead generation", "Product launch", "Thought leadership", "Hiring", "Event promotion"]


def migrate_legacy_profile():
    """v0.1 stored a single 'profile' row — turn it into the first brand."""
    with db.conn() as c:
        has_profile = c.execute("SELECT name FROM sqlite_master WHERE name='profile'").fetchone()
        if not has_profile or c.execute("SELECT COUNT(*) FROM brands").fetchone()[0]:
            return
        row = c.execute("SELECT company, voice, facts FROM profile WHERE id=1").fetchone()
    if row and (row["company"] or row["voice"] or row["facts"]):
        b = db.create_brand({"name": row["company"] or "My company", "voice": row["voice"] or ""})
        if (row["facts"] or "").strip():
            db.add_document(b["id"], "Company & product facts", "paste", "", row["facts"])


@asynccontextmanager
async def lifespan(_app):
    db.init()
    db.fail_stale_runs()
    migrate_legacy_profile()
    yield


app = FastAPI(title="content0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=ROOT / "app" / "static"), name="static")


def _404(obj, what="Not found"):
    if obj is None:
        raise HTTPException(404, what)
    return obj


# ---------------------------------------------------------------- meta
@app.get("/health")
def health():
    cfg = llm.config()
    return {"status": "ok", "llm_configured": llm.configured(), "model": cfg["model"] or None}


@app.get("/")
def index():
    return FileResponse(ROOT / "app" / "static" / "index.html")


@app.get("/api/config")
def get_config():
    return {
        "platforms": [{"key": k, "label": v["label"], "max_chars": v["max_chars"]} for k, v in PLATFORMS.items()],
        "goals": GOALS,
        "quick_refines": [{"key": k, "label": QUICK_LABELS.get(k, k)} for k in agent.QUICK_INSTRUCTIONS],
        "model": llm.config()["model"] or None,
        "llm_configured": llm.configured(),
    }


@app.get("/api/stats")
def stats():
    return db.usage_totals()


# ---------------------------------------------------------------- brands
class BrandIn(BaseModel):
    name: str | None = None
    voice: str | None = None
    audience: str | None = None
    dos: str | None = None
    donts: str | None = None
    examples: str | None = None


@app.get("/api/brands")
def list_brands():
    return db.list_brands()


@app.post("/api/brands")
def create_brand(b: BrandIn):
    if not (b.name or "").strip():
        raise HTTPException(400, "Brand name is required")
    return db.create_brand(b.model_dump())


@app.get("/api/brands/{brand_id}")
def get_brand(brand_id: int):
    return _404(db.get_brand(brand_id), "Brand not found")


@app.put("/api/brands/{brand_id}")
def update_brand(brand_id: int, b: BrandIn):
    _404(db.get_brand(brand_id), "Brand not found")
    if b.name is not None and not b.name.strip():
        raise HTTPException(400, "Brand name can't be empty")
    return db.update_brand(brand_id, b.model_dump())


@app.delete("/api/brands/{brand_id}")
def delete_brand(brand_id: int):
    db.delete_brand(brand_id)
    return {"ok": True}


# ---------------------------------------------------------------- knowledge base
class DocIn(BaseModel):
    title: str = Field(min_length=1)
    content: str = Field(min_length=20)


class UrlIn(BaseModel):
    url: str = Field(min_length=8)


@app.get("/api/brands/{brand_id}/documents")
def list_documents(brand_id: int):
    return db.list_documents(brand_id)


@app.post("/api/brands/{brand_id}/documents")
def add_document(brand_id: int, d: DocIn):
    _404(db.get_brand(brand_id), "Brand not found")
    return db.add_document(brand_id, d.title.strip(), "paste", "", d.content)


@app.post("/api/brands/{brand_id}/documents/upload")
async def upload_document(brand_id: int, file: UploadFile = File(...), title: str = Form("")):
    _404(db.get_brand(brand_id), "Brand not found")
    data = await file.read()
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(400, "File is larger than 15 MB")
    try:
        text = sources.file_to_text(file.filename or "file.txt", data)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:  # noqa: BLE001 — corrupt PDFs etc.
        raise HTTPException(400, f"Could not read that file ({type(e).__name__})")
    return db.add_document(brand_id, title.strip() or file.filename or "Upload", "upload", file.filename or "", text)


@app.post("/api/brands/{brand_id}/documents/url")
async def import_url(brand_id: int, u: UrlIn):
    _404(db.get_brand(brand_id), "Brand not found")
    try:
        page = await sources.fetch_url(u.url.strip(), limit=sources.MAX_DOC_CHARS)
    except ValueError as e:
        raise HTTPException(400, f"Couldn't import that page: {e}")
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"Couldn't fetch that URL ({type(e).__name__})")
    return db.add_document(brand_id, page["title"][:200], "url", page["url"], page["text"])


@app.delete("/api/documents/{doc_id}")
def delete_document(doc_id: int):
    db.delete_document(doc_id)
    return {"ok": True}


@app.get("/api/brands/{brand_id}/search")
def search_kb(brand_id: int, q: str):
    return db.search_chunks(brand_id, q, k=8)


# ---------------------------------------------------------------- campaigns & runs
class CampaignIn(BaseModel):
    brand_id: int
    name: str = ""
    brief: str = Field(min_length=10)
    goal: str = ""
    audience: str = ""
    platforms: list[str] = ["linkedin", "x"]
    variants: int = Field(default=2, ge=1, le=4)
    urls: list[str] = []


@app.get("/api/brands/{brand_id}/campaigns")
def list_campaigns(brand_id: int):
    return db.list_campaigns(brand_id)


def auto_name(brief: str, limit: int = 60) -> str:
    first = brief.strip().split("\n")[0].split(": ")[0].strip()
    first = first.split(". ")[0].rstrip(".")
    if len(first) <= limit:
        return first
    cut = first[:limit].rsplit(" ", 1)[0].rstrip(",;:-")
    return cut + "…"


def _check_llm():
    if not llm.configured():
        raise HTTPException(503, "LLM gateway not configured — set CONTENT0_LLM_BASE_URL, CONTENT0_LLM_API_KEY "
                                 "and CONTENT0_LLM_MODEL in .env")


@app.post("/api/campaigns")
async def create_campaign(c: CampaignIn):
    _404(db.get_brand(c.brand_id), "Brand not found")
    platforms = [p for p in dict.fromkeys(c.platforms) if p in PLATFORMS]
    if not platforms:
        raise HTTPException(400, f"Pick at least one platform: {', '.join(PLATFORMS)}")
    if len(platforms) * c.variants > 12:
        raise HTTPException(400, "That's more than 12 posts in one go — reduce platforms or variants")
    _check_llm()
    data = c.model_dump()
    data["platforms"] = platforms
    data["urls"] = [u.strip() for u in c.urls if u.strip().startswith(("http://", "https://"))][:5]
    data["name"] = c.name.strip() or auto_name(c.brief)
    campaign = db.create_campaign(data)
    run_id = agent.start_run(campaign["id"])
    return {"campaign": campaign, "run_id": run_id}


@app.get("/api/campaigns/{cid}")
def get_campaign(cid: int):
    campaign = _404(db.get_campaign(cid), "Campaign not found")
    return {"campaign": campaign, "run": db.latest_run(cid), "posts": db.list_posts(campaign["brand_id"], campaign_id=cid)}


@app.post("/api/campaigns/{cid}/runs")
async def rerun_campaign(cid: int):
    _404(db.get_campaign(cid), "Campaign not found")
    _check_llm()
    return {"run_id": agent.start_run(cid)}


@app.delete("/api/campaigns/{cid}")
def delete_campaign(cid: int):
    db.delete_campaign(cid)
    return {"ok": True}


@app.get("/api/runs/{run_id}")
def get_run(run_id: int):
    return _404(db.get_run(run_id), "Run not found")


# ---------------------------------------------------------------- posts
class PostPatch(BaseModel):
    text: str | None = None
    status: str | None = None


class RefineIn(BaseModel):
    instruction: str = Field(min_length=2, max_length=600)


@app.get("/api/brands/{brand_id}/posts")
def list_posts(brand_id: int, status: str | None = None, platform: str | None = None,
               campaign_id: int | None = None, q: str | None = None):
    return db.list_posts(brand_id, campaign_id=campaign_id, status=status or None, platform=platform or None, q=q or None)


@app.patch("/api/posts/{pid}")
def patch_post(pid: int, p: PostPatch):
    post = _404(db.get_post(pid), "Post not found")
    if p.status is not None and p.status not in db.POST_STATUSES:
        raise HTTPException(400, f"Status must be one of {', '.join(db.POST_STATUSES)}")
    if p.text is not None and not p.text.strip():
        raise HTTPException(400, "Post text can't be empty")
    from app.platforms import validate
    flags = validate(post["platform"], p.text) if p.text is not None else None
    return db.update_post(pid, text=p.text, status=p.status, note="manual edit", flags=flags)


@app.post("/api/posts/{pid}/refine")
async def refine(pid: int, r: RefineIn):
    post = _404(db.get_post(pid), "Post not found")
    _check_llm()
    try:
        updated, usage = await agent.refine_post(post, r.instruction.strip())
    except llm.LLMError as e:
        raise HTTPException(502, str(e))
    return {"post": updated, "usage": usage}


@app.post("/api/posts/{pid}/restore/{index}")
def restore_version(pid: int, index: int):
    post = _404(db.get_post(pid), "Post not found")
    if not 0 <= index < len(post["versions"]):
        raise HTTPException(400, "No such version")
    from app.platforms import validate
    text = post["versions"][index]["text"]
    return db.update_post(pid, text=text, note="before restoring an older version", flags=validate(post["platform"], text))


@app.delete("/api/posts/{pid}")
def delete_post(pid: int):
    db.delete_post(pid)
    return {"ok": True}


# ---------------------------------------------------------------- proactive ideas
@app.post("/api/brands/{brand_id}/ideas")
async def ideas(brand_id: int):
    brand = _404(db.get_brand(brand_id), "Brand not found")
    _check_llm()
    try:
        items, usage = await agent.suggest_briefs(brand)
    except llm.LLMError as e:
        raise HTTPException(502, str(e))
    return {"ideas": items, "usage": usage}
