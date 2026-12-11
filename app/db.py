import json
import os
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def db_path() -> Path:
    p = Path(os.getenv("CONTENT0_DB_PATH", "data/content0.db"))
    return p if p.is_absolute() else ROOT / p


def connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE IF NOT EXISTS profile (id INTEGER PRIMARY KEY CHECK (id=1),"
        " company TEXT, voice TEXT, facts TEXT)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS generations (id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " created_at TEXT DEFAULT CURRENT_TIMESTAMP, brief TEXT, request TEXT, result TEXT)"
    )
    return conn


def get_profile() -> dict:
    with connect() as c:
        row = c.execute("SELECT company, voice, facts FROM profile WHERE id=1").fetchone()
    return dict(row) if row else {"company": "", "voice": "", "facts": ""}


def save_profile(company: str, voice: str, facts: str) -> dict:
    with connect() as c:
        c.execute(
            "INSERT INTO profile (id, company, voice, facts) VALUES (1, ?, ?, ?)"
            " ON CONFLICT(id) DO UPDATE SET company=excluded.company, voice=excluded.voice, facts=excluded.facts",
            (company, voice, facts),
        )
    return get_profile()


def save_generation(brief: str, request: dict, result: dict) -> int:
    with connect() as c:
        cur = c.execute(
            "INSERT INTO generations (brief, request, result) VALUES (?, ?, ?)",
            (brief, json.dumps(request), json.dumps(result)),
        )
        return cur.lastrowid


def list_generations(limit: int = 20) -> list[dict]:
    with connect() as c:
        rows = c.execute(
            "SELECT id, created_at, brief, result FROM generations ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [
        {"id": r["id"], "created_at": r["created_at"], "brief": r["brief"], "result": json.loads(r["result"])}
        for r in rows
    ]
