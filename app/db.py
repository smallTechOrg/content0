"""SQLite persistence: brands, knowledge base (FTS5), campaigns, agent runs, posts."""
import json
import os
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SCHEMA = """
CREATE TABLE IF NOT EXISTS brands (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  voice TEXT DEFAULT '',
  audience TEXT DEFAULT '',
  dos TEXT DEFAULT '',
  donts TEXT DEFAULT '',
  examples TEXT DEFAULT '',
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS documents (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  brand_id INTEGER NOT NULL REFERENCES brands(id) ON DELETE CASCADE,
  title TEXT NOT NULL,
  kind TEXT NOT NULL,            -- paste | upload | url
  source TEXT DEFAULT '',
  content TEXT NOT NULL,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks USING fts5(text, doc_id UNINDEXED, brand_id UNINDEXED, title UNINDEXED);
CREATE TABLE IF NOT EXISTS campaigns (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  brand_id INTEGER NOT NULL REFERENCES brands(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  brief TEXT NOT NULL,
  goal TEXT DEFAULT '',
  audience TEXT DEFAULT '',
  platforms TEXT NOT NULL,       -- json list
  variants INTEGER DEFAULT 2,
  urls TEXT DEFAULT '[]',        -- json list
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  campaign_id INTEGER NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
  status TEXT NOT NULL DEFAULT 'running',   -- running | done | error
  steps TEXT NOT NULL DEFAULT '[]',         -- json list of {key,label,status,detail,started,ended}
  plan TEXT DEFAULT '{}',
  usage TEXT DEFAULT '{}',
  error TEXT DEFAULT '',
  created_at TEXT DEFAULT CURRENT_TIMESTAMP,
  finished_at TEXT
);
CREATE TABLE IF NOT EXISTS posts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  campaign_id INTEGER REFERENCES campaigns(id) ON DELETE CASCADE,
  run_id INTEGER,
  brand_id INTEGER NOT NULL,
  platform TEXT NOT NULL,
  angle TEXT DEFAULT '',
  text TEXT NOT NULL,
  why TEXT DEFAULT '',
  score INTEGER,
  review TEXT DEFAULT '',
  flags TEXT DEFAULT '[]',        -- json list of strings
  status TEXT DEFAULT 'draft',    -- draft | approved | published | rejected
  versions TEXT DEFAULT '[]',     -- json list of {text, note, at}
  created_at TEXT DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);
"""

POST_STATUSES = ("draft", "approved", "published", "rejected")


def db_path() -> Path:
    p = Path(os.getenv("CONTENT0_DB_PATH", "data/content0.db"))
    return p if p.is_absolute() else ROOT / p


@contextmanager
def conn():
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init():
    with conn() as c:
        c.executescript(SCHEMA)


def _row(r, json_fields=()):
    if r is None:
        return None
    d = dict(r)
    for f in json_fields:
        if f in d and isinstance(d[f], str):
            d[f] = json.loads(d[f] or "null")
    return d


# ---------- brands ----------
BRAND_FIELDS = ("name", "voice", "audience", "dos", "donts", "examples")


def list_brands():
    with conn() as c:
        rows = c.execute(
            "SELECT b.*, (SELECT COUNT(*) FROM documents d WHERE d.brand_id=b.id) AS doc_count,"
            " (SELECT COUNT(*) FROM posts p WHERE p.brand_id=b.id) AS post_count FROM brands b ORDER BY b.id"
        ).fetchall()
    return [dict(r) for r in rows]


def get_brand(brand_id: int):
    with conn() as c:
        return _row(c.execute("SELECT * FROM brands WHERE id=?", (brand_id,)).fetchone())


def create_brand(data: dict) -> dict:
    vals = {k: data.get(k, "") or "" for k in BRAND_FIELDS}
    with conn() as c:
        cur = c.execute(
            f"INSERT INTO brands ({','.join(BRAND_FIELDS)}) VALUES ({','.join('?' * len(BRAND_FIELDS))})",
            tuple(vals.values()),
        )
        bid = cur.lastrowid
    return get_brand(bid)


def update_brand(brand_id: int, data: dict):
    vals = {k: data[k] for k in BRAND_FIELDS if k in data and data[k] is not None}
    if vals:
        with conn() as c:
            c.execute(
                f"UPDATE brands SET {','.join(f'{k}=?' for k in vals)} WHERE id=?",
                (*vals.values(), brand_id),
            )
    return get_brand(brand_id)


def delete_brand(brand_id: int):
    with conn() as c:
        c.execute("DELETE FROM chunks WHERE brand_id=?", (brand_id,))
        c.execute("DELETE FROM posts WHERE brand_id=?", (brand_id,))
        c.execute("DELETE FROM brands WHERE id=?", (brand_id,))


# ---------- knowledge base ----------
def chunk_text(text: str, size: int = 900, overlap: int = 150) -> list[str]:
    text = re.sub(r"[ \t]+", " ", text).strip()
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks, cur = [], ""
    for p in paras:
        while len(p) > size:  # very long paragraph: hard split
            head, p = p[:size], p[size - overlap:]
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(head)
        if len(cur) + len(p) + 2 <= size:
            cur = f"{cur}\n\n{p}" if cur else p
        else:
            if cur:
                chunks.append(cur)
            cur = p
    if cur:
        chunks.append(cur)
    return chunks


def add_document(brand_id: int, title: str, kind: str, source: str, content: str) -> dict:
    with conn() as c:
        cur = c.execute(
            "INSERT INTO documents (brand_id, title, kind, source, content) VALUES (?,?,?,?,?)",
            (brand_id, title, kind, source, content),
        )
        doc_id = cur.lastrowid
        for ch in chunk_text(content):
            c.execute("INSERT INTO chunks (text, doc_id, brand_id, title) VALUES (?,?,?,?)",
                      (ch, doc_id, brand_id, title))
    return get_document(doc_id)


def get_document(doc_id: int):
    with conn() as c:
        r = c.execute(
            "SELECT id, brand_id, title, kind, source, length(content) AS chars, created_at,"
            " substr(content,1,300) AS preview FROM documents WHERE id=?", (doc_id,)
        ).fetchone()
    return _row(r)


def list_documents(brand_id: int):
    with conn() as c:
        rows = c.execute(
            "SELECT id, brand_id, title, kind, source, length(content) AS chars, created_at,"
            " substr(content,1,300) AS preview FROM documents WHERE brand_id=? ORDER BY id DESC", (brand_id,)
        ).fetchall()
    return [dict(r) for r in rows]


def delete_document(doc_id: int):
    with conn() as c:
        c.execute("DELETE FROM chunks WHERE doc_id=?", (doc_id,))
        c.execute("DELETE FROM documents WHERE id=?", (doc_id,))


STOP = set("""a an and are as at be by for from has have how i in is it its of on or our that the this to
was we what when where which who will with you your about into can do does just more most not so than
then they them their there these those us very via""".split())


def search_chunks(brand_id: int, query: str, k: int = 6) -> list[dict]:
    words = [w for w in re.findall(r"[a-zA-Z0-9]{3,}", query.lower()) if w not in STOP]
    if not words:
        return []
    fts = " OR ".join(f'"{w}"*' for w in dict.fromkeys(words))
    with conn() as c:
        try:
            rows = c.execute(
                "SELECT text, doc_id, title, bm25(chunks) AS rank FROM chunks"
                " WHERE chunks MATCH ? AND brand_id=? ORDER BY rank LIMIT ?",
                (fts, brand_id, k),
            ).fetchall()
        except sqlite3.OperationalError:
            return []
    return [dict(r) for r in rows]


def brand_kb_overview(brand_id: int, k: int = 3) -> list[dict]:
    """Fallback context when search finds nothing: first chunk of the most recent docs."""
    with conn() as c:
        rows = c.execute(
            "SELECT d.title, d.id AS doc_id, substr(d.content,1,900) AS text FROM documents d"
            " WHERE d.brand_id=? ORDER BY d.id DESC LIMIT ?", (brand_id, k)
        ).fetchall()
    return [dict(r) for r in rows]


# ---------- campaigns / runs ----------
def create_campaign(data: dict) -> dict:
    with conn() as c:
        cur = c.execute(
            "INSERT INTO campaigns (brand_id, name, brief, goal, audience, platforms, variants, urls)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (data["brand_id"], data["name"], data["brief"], data.get("goal", ""), data.get("audience", ""),
             json.dumps(data["platforms"]), data.get("variants", 2), json.dumps(data.get("urls", []))),
        )
        cid = cur.lastrowid
    return get_campaign(cid)


def get_campaign(cid: int):
    with conn() as c:
        r = c.execute("SELECT * FROM campaigns WHERE id=?", (cid,)).fetchone()
    return _row(r, ("platforms", "urls"))


def list_campaigns(brand_id: int):
    with conn() as c:
        rows = c.execute(
            "SELECT c.*, (SELECT COUNT(*) FROM posts p WHERE p.campaign_id=c.id) AS post_count,"
            " (SELECT COUNT(*) FROM posts p WHERE p.campaign_id=c.id AND p.status IN ('approved','published')) AS approved_count"
            " FROM campaigns c WHERE c.brand_id=? ORDER BY c.id DESC", (brand_id,)
        ).fetchall()
    return [_row(r, ("platforms", "urls")) for r in rows]


def delete_campaign(cid: int):
    with conn() as c:
        c.execute("DELETE FROM posts WHERE campaign_id=?", (cid,))
        c.execute("DELETE FROM campaigns WHERE id=?", (cid,))


def create_run(campaign_id: int) -> int:
    with conn() as c:
        return c.execute("INSERT INTO runs (campaign_id) VALUES (?)", (campaign_id,)).lastrowid


def update_run(run_id: int, **fields):
    sets, vals = [], []
    for k, v in fields.items():
        sets.append(f"{k}=?")
        vals.append(json.dumps(v) if isinstance(v, (dict, list)) else v)
    if fields.get("status") in ("done", "error"):
        sets.append("finished_at=CURRENT_TIMESTAMP")
    with conn() as c:
        c.execute(f"UPDATE runs SET {','.join(sets)} WHERE id=?", (*vals, run_id))


def get_run(run_id: int):
    with conn() as c:
        r = c.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
    return _row(r, ("steps", "plan", "usage"))


def latest_run(campaign_id: int):
    with conn() as c:
        r = c.execute("SELECT * FROM runs WHERE campaign_id=? ORDER BY id DESC LIMIT 1", (campaign_id,)).fetchone()
    return _row(r, ("steps", "plan", "usage"))


def fail_stale_runs():
    """Runs left 'running' by a previous server process can never finish."""
    with conn() as c:
        c.execute("UPDATE runs SET status='error', error='Server restarted during this run — please generate again.',"
                  " finished_at=CURRENT_TIMESTAMP WHERE status='running'")


def usage_totals():
    with conn() as c:
        rows = c.execute("SELECT usage FROM runs").fetchall()
    tot = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "llm_calls": 0, "runs": len(rows)}
    for r in rows:
        u = json.loads(r["usage"] or "{}")
        for k in ("prompt_tokens", "completion_tokens", "total_tokens", "llm_calls"):
            tot[k] += int(u.get(k) or 0)
    return tot


# ---------- posts ----------
POST_JSON = ("flags", "versions")


def add_post(data: dict) -> dict:
    with conn() as c:
        cur = c.execute(
            "INSERT INTO posts (campaign_id, run_id, brand_id, platform, angle, text, why, score, review, flags, versions)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (data.get("campaign_id"), data.get("run_id"), data["brand_id"], data["platform"], data.get("angle", ""),
             data["text"], data.get("why", ""), data.get("score"), data.get("review", ""),
             json.dumps(data.get("flags", [])), json.dumps(data.get("versions", []))),
        )
        pid = cur.lastrowid
    return get_post(pid)


def get_post(pid: int):
    with conn() as c:
        r = c.execute(
            "SELECT p.*, c.name AS campaign_name FROM posts p LEFT JOIN campaigns c ON c.id=p.campaign_id WHERE p.id=?",
            (pid,),
        ).fetchone()
    return _row(r, POST_JSON)


def list_posts(brand_id: int, campaign_id: int | None = None, status: str | None = None,
               platform: str | None = None, q: str | None = None):
    sql = ("SELECT p.*, c.name AS campaign_name FROM posts p LEFT JOIN campaigns c ON c.id=p.campaign_id"
           " WHERE p.brand_id=?")
    args: list = [brand_id]
    if campaign_id:
        sql += " AND p.campaign_id=?"
        args.append(campaign_id)
    if status:
        sql += " AND p.status=?"
        args.append(status)
    if platform:
        sql += " AND p.platform=?"
        args.append(platform)
    if q:
        sql += " AND p.text LIKE ?"
        args.append(f"%{q}%")
    sql += " ORDER BY p.id DESC"
    with conn() as c:
        rows = c.execute(sql, args).fetchall()
    return [_row(r, POST_JSON) for r in rows]


def update_post(pid: int, text: str | None = None, status: str | None = None, note: str = "",
                score=None, review: str | None = None, flags: list | None = None, why: str | None = None):
    post = get_post(pid)
    if post is None:
        return None
    sets, vals = ["updated_at=CURRENT_TIMESTAMP"], []
    if text is not None and text != post["text"]:
        versions = post["versions"] + [{"text": post["text"], "note": note or "edit"}]
        sets += ["text=?", "versions=?"]
        vals += [text, json.dumps(versions[-20:])]
    if status is not None:
        sets.append("status=?")
        vals.append(status)
    for k, v in (("score", score), ("review", review), ("why", why)):
        if v is not None:
            sets.append(f"{k}=?")
            vals.append(v)
    if flags is not None:
        sets.append("flags=?")
        vals.append(json.dumps(flags))
    with conn() as c:
        c.execute(f"UPDATE posts SET {','.join(sets)} WHERE id=?", (*vals, pid))
    return get_post(pid)


def delete_post(pid: int):
    with conn() as c:
        c.execute("DELETE FROM posts WHERE id=?", (pid,))


def style_examples(brand_id: int, platform: str | None = None, k: int = 4) -> list[dict]:
    """Approved/published posts — the team's taste, used as few-shot examples."""
    sql = "SELECT platform, text FROM posts WHERE brand_id=? AND status IN ('approved','published')"
    args: list = [brand_id]
    if platform:
        sql += " AND platform=?"
        args.append(platform)
    sql += " ORDER BY updated_at DESC, id DESC LIMIT ?"
    args.append(k)
    with conn() as c:
        return [dict(r) for r in c.execute(sql, args).fetchall()]


def recent_hooks(brand_id: int, k: int = 12) -> list[str]:
    """First lines of recent kept posts, so the agent avoids repeating hooks/angles."""
    with conn() as c:
        rows = c.execute(
            "SELECT text FROM posts WHERE brand_id=? AND status IN ('approved','published')"
            " ORDER BY id DESC LIMIT ?", (brand_id, k)
        ).fetchall()
    return [r["text"].strip().splitlines()[0][:140] for r in rows if r["text"].strip()]
