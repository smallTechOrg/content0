from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

import io  # noqa: E402
import re  # noqa: E402

from fastapi import FastAPI, File, Form, HTTPException, Response, UploadFile  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from app import agent, db, graphics, llm, sources  # noqa: E402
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
        "graphics": {
            "templates": [{"key": k, "label": t["label"], "fields": list(t["fields"]), "limits": t["fields"]}
                          for k, t in graphics.TEMPLATES.items()],
            "sizes": [{"key": k, "label": f"{k.capitalize()} {w}×{h}"} for k, (w, h) in graphics.SIZES.items()],
            "styles": graphics.STYLES,
            "fonts": graphics.available_fonts(),
            "default_size": graphics.DEFAULT_SIZE,
            "defaults": graphics.DEFAULT_IDENTITY,
        },
    }


@app.get("/api/stats")
def stats():
    return db.usage_totals()


# ---------------------------------------------------------------- brands
HEX = r"^#[0-9a-fA-F]{6}$"


class BrandIn(BaseModel):
    name: str | None = None
    voice: str | None = None
    audience: str | None = None
    dos: str | None = None
    donts: str | None = None
    examples: str | None = None
    color_primary: str | None = Field(default=None, pattern=HEX)
    color_accent: str | None = Field(default=None, pattern=HEX)
    color_dark: str | None = Field(default=None, pattern=HEX)
    color_light: str | None = Field(default=None, pattern=HEX)
    font_family: str | None = None
    graphic_style: str | None = None
    footer_text: str | None = Field(default=None, max_length=60)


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
    if b.font_family is not None and b.font_family not in graphics.available_fonts() and b.font_family != "Custom":
        raise HTTPException(400, "That font isn't available on this machine")
    if b.graphic_style is not None and b.graphic_style not in graphics.STYLES:
        raise HTTPException(400, f"Style must be one of {', '.join(graphics.STYLES)}")
    return db.update_brand(brand_id, b.model_dump())


# ---------------------------------------------------------------- visual identity assets
@app.post("/api/brands/{brand_id}/logo")
async def upload_logo(brand_id: int, file: UploadFile = File(...)):
    _404(db.get_brand(brand_id), "Brand not found")
    data = await file.read()
    if len(data) > 5 * 1024 * 1024:
        raise HTTPException(400, "Logo must be under 5 MB")
    from PIL import Image, UnidentifiedImageError
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except (UnidentifiedImageError, OSError):
        raise HTTPException(400, "Upload a PNG, JPG or WebP logo (SVG isn't supported — export it as PNG)")
    img = img.convert("RGBA")
    img.thumbnail((1200, 1200))
    bbox = img.getbbox()  # trim transparent padding so the logo sits tight
    if bbox:
        img = img.crop(bbox)
    path = db.assets_dir() / f"brand{brand_id}_logo.png"
    img.save(path, "PNG")
    return db.update_brand(brand_id, {"logo_path": str(path)})


@app.delete("/api/brands/{brand_id}/logo")
def delete_logo(brand_id: int):
    b = _404(db.get_brand(brand_id), "Brand not found")
    if b.get("logo_path"):
        Path(b["logo_path"]).unlink(missing_ok=True)
    return db.update_brand(brand_id, {"logo_path": ""})


@app.get("/api/brands/{brand_id}/logo.png")
def get_logo(brand_id: int):
    b = _404(db.get_brand(brand_id), "Brand not found")
    if not b.get("logo_path") or not Path(b["logo_path"]).exists():
        raise HTTPException(404, "No logo")
    return FileResponse(b["logo_path"], media_type="image/png", headers={"Cache-Control": "no-cache"})


@app.post("/api/brands/{brand_id}/font")
async def upload_font(brand_id: int, file: UploadFile = File(...)):
    _404(db.get_brand(brand_id), "Brand not found")
    name = (file.filename or "").lower()
    if not name.endswith((".ttf", ".otf")):
        raise HTTPException(400, "Upload a .ttf or .otf font file")
    data = await file.read()
    path = db.assets_dir() / f"brand{brand_id}_font{Path(name).suffix}"
    path.write_bytes(data)
    from PIL import ImageFont
    try:
        family = " ".join(ImageFont.truetype(str(path), 20).getname()).strip()
    except OSError:
        path.unlink(missing_ok=True)
        raise HTTPException(400, "That font file couldn't be read")
    b = db.update_brand(brand_id, {"font_path": str(path), "font_family": "Custom"})
    return {**b, "custom_font_name": family}


@app.delete("/api/brands/{brand_id}/font")
def delete_font(brand_id: int):
    b = _404(db.get_brand(brand_id), "Brand not found")
    if b.get("font_path"):
        Path(b["font_path"]).unlink(missing_ok=True)
    return db.update_brand(brand_id, {"font_path": "", "font_family": graphics.DEFAULT_IDENTITY["font_family"]})


@app.get("/api/brands/{brand_id}/preview.png")
def preview_graphic(brand_id: int, template: str = "announcement", size: str = "square", style: str | None = None,
                    color_primary: str | None = None, color_accent: str | None = None, color_dark: str | None = None,
                    color_light: str | None = None, font_family: str | None = None, footer_text: str | None = None):
    """Live preview with unsaved overrides from the brand form."""
    b = _404(db.get_brand(brand_id), "Brand not found")
    identity = agent.identity_of(b)
    for k, v in (("color_primary", color_primary), ("color_accent", color_accent), ("color_dark", color_dark),
                 ("color_light", color_light), ("font_family", font_family), ("footer_text", footer_text)):
        if v is not None and (not k.startswith("color") or re.fullmatch(r"#[0-9a-fA-F]{6}", v)):
            identity[k] = v
    font_path = b.get("font_path") if identity.get("font_family") == "Custom" else None
    png = graphics.render(template, graphics.SAMPLE_FIELDS.get(template, {}), size, style or identity.get("graphic_style"),
                          identity, b["name"], b.get("logo_path") or None, font_path)
    return Response(png, media_type="image/png", headers={"Cache-Control": "no-store"})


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
    with_graphics: bool = True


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


class GraphicIn(BaseModel):
    template: str | None = None
    size: str | None = None
    style: str | None = None
    fields: dict | None = None  # when given, just re-render (no LLM); otherwise the agent writes new copy


@app.post("/api/posts/{pid}/graphic")
async def make_graphic(pid: int, g: GraphicIn):
    post = _404(db.get_post(pid), "Post not found")
    brand = db.get_brand(post["brand_id"])
    if g.fields is not None:
        template = g.template or (post.get("graphic") or {}).get("template") or "announcement"
        graphic = agent.render_graphic(brand, post, template, g.fields, g.size, g.style)
        return {"post": db.get_post(pid), "graphic": graphic, "usage": {}}
    _check_llm()
    try:
        graphic, usage = await agent.suggest_graphic(post, g.template, g.size, g.style)
    except llm.LLMError as e:
        raise HTTPException(502, str(e))
    return {"post": db.get_post(pid), "graphic": graphic, "usage": usage}


@app.delete("/api/posts/{pid}/graphic")
def remove_graphic(pid: int):
    _404(db.get_post(pid), "Post not found")
    db.delete_graphic(pid)
    return db.get_post(pid)


@app.get("/api/graphics/{gid}.png")
def get_graphic_png(gid: int, download: int = 0):
    g = _404(db.get_graphic(gid), "Graphic not found")
    if not Path(g["path"]).exists():
        raise HTTPException(404, "Graphic file missing")
    post = db.get_post(g["post_id"]) or {}
    name = f"{re.sub(r'[^a-z0-9]+', '-', (post.get('campaign_name') or 'post').lower()).strip('-')[:40]}-{post.get('platform', '')}-{g['post_id']}.png"
    headers = {"Cache-Control": "public, max-age=31536000, immutable"}  # files are versioned
    if download:
        headers["Content-Disposition"] = f'attachment; filename="{name}"'
    return FileResponse(g["path"], media_type="image/png", headers=headers)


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
