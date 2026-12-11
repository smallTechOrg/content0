from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

from fastapi import FastAPI, HTTPException  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from app import db, llm, sources  # noqa: E402

app = FastAPI(title="content0")


class Profile(BaseModel):
    company: str = ""
    voice: str = ""
    facts: str = ""


class GenerateRequest(BaseModel):
    brief: str = Field(min_length=3)
    platforms: list[str] = ["linkedin", "x"]
    variants: int = Field(default=2, ge=1, le=4)
    urls: list[str] = []


@app.get("/health")
def health():
    cfg = llm.config()
    return {"status": "ok", "llm_configured": bool(cfg["base_url"] and cfg["api_key"] and cfg["model"]),
            "model": cfg["model"] or None}


@app.get("/")
def index():
    return FileResponse(ROOT / "app" / "static" / "index.html")


@app.get("/api/profile")
def get_profile():
    return db.get_profile()


@app.put("/api/profile")
def put_profile(p: Profile):
    return db.save_profile(p.company, p.voice, p.facts)


@app.post("/api/generate")
async def generate(req: GenerateRequest):
    platforms = [p for p in (x.lower() for x in req.platforms) if p in llm.PLATFORM_RULES]
    if not platforms:
        raise HTTPException(400, "Pick at least one platform: linkedin, x")
    urls = [u.strip() for u in req.urls if u.strip()][:5]
    srcs, warnings = await sources.fetch_sources(urls)
    try:
        result = await llm.generate(db.get_profile(), req.brief, platforms, req.variants, srcs)
    except llm.LLMError as e:
        raise HTTPException(502, str(e))
    result["source_warnings"] = warnings
    result["sources_used"] = [s["url"] for s in srcs]
    result["id"] = db.save_generation(req.brief, req.model_dump(), result)
    return result


@app.get("/api/history")
def history():
    return db.list_generations()
