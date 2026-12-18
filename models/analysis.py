"""SQLite persistence for analysis reports and their structured collections."""

import json
import sqlite3
import time
import secrets
from contextlib import contextmanager, closing
from datetime import datetime, timezone
from pathlib import Path
from models.migrations import migrate


SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS analyses (
    id TEXT PRIMARY KEY,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    resume_filename TEXT NOT NULL,
    job_title TEXT NOT NULL DEFAULT '',
    company TEXT NOT NULL DEFAULT '',
    overall_score INTEGER,
    recommendation TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'user' CHECK(role IN ('user','admin')),
    plan TEXT NOT NULL DEFAULT 'free' CHECK(plan IN ('free','premium')),
    analyses_used INTEGER NOT NULL DEFAULT 0,
    last_login TEXT,
    is_active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS usage_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    analysis_id TEXT UNIQUE REFERENCES analyses(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    plan TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS analysis_attempts (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS analysis_requirements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    analysis_id TEXT NOT NULL REFERENCES analyses(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    requirement TEXT NOT NULL,
    priority TEXT NOT NULL,
    requirement_type TEXT NOT NULL,
    status TEXT NOT NULL,
    evidence_strength TEXT NOT NULL,
    evidence_type TEXT NOT NULL,
    item_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS analysis_skills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    analysis_id TEXT NOT NULL REFERENCES analyses(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    state TEXT NOT NULL,
    evidence_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS analysis_projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    analysis_id TEXT NOT NULL REFERENCES analyses(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    relevance TEXT NOT NULL,
    item_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS analysis_recommendations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    analysis_id TEXT NOT NULL REFERENCES analyses(id) ON DELETE CASCADE,
    horizon TEXT NOT NULL,
    title TEXT NOT NULL,
    item_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_analyses_created_at ON analyses(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_usage_user_created ON usage_records(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_requirements_analysis ON analysis_requirements(analysis_id, position);
CREATE INDEX IF NOT EXISTS idx_skills_analysis ON analysis_skills(analysis_id, category);
CREATE INDEX IF NOT EXISTS idx_projects_analysis ON analysis_projects(analysis_id);
CREATE INDEX IF NOT EXISTS idx_recommendations_analysis ON analysis_recommendations(analysis_id);
"""


def _connect(db_path):
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(path), timeout=8)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


@contextmanager
def _connection(db_path):
    connection = _connect(db_path)
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_database(db_path):
    with _connection(db_path) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("BEGIN IMMEDIATE")
        for statement in SCHEMA.split(";"):
            if statement.strip():
                connection.execute(statement)
        columns = {row[1] for row in connection.execute("PRAGMA table_info(analyses)")}
        if "user_id" not in columns:
            connection.execute("ALTER TABLE analyses ADD COLUMN user_id INTEGER REFERENCES users(id) ON DELETE CASCADE")
        connection.execute("CREATE INDEX IF NOT EXISTS idx_analyses_user_created ON analyses(user_id, created_at DESC)")
        connection.executemany(
            "INSERT OR IGNORE INTO app_settings(key, value) VALUES (?, ?)",
            [("free_analysis_limit", "2"), ("premium_enabled", "0"), ("registration_enabled", "1"), ("maintenance_mode", "0")],
        )
        migrate(connection)


def _dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _load(value, fallback):
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return fallback


def reserve_analysis_slot(db_path, user_id, token, fingerprint, ttl=900):
    """Reserve capacity and deduplicate requests across tabs/workers atomically."""
    now = int(time.time())
    with _connection(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("UPDATE analysis_attempts SET status='failed',error_code='expired' WHERE status='reserved' AND expires_at<=?", (now,))
        user = connection.execute("SELECT plan, analyses_used, role, is_active FROM users WHERE id=?", (user_id,)).fetchone()
        if not user or not user["is_active"]:
            return {"allowed": False, "reason": "account"}
        existing = connection.execute("SELECT * FROM analysis_attempts WHERE token=?", (token,)).fetchone()
        if existing and (existing["user_id"] != user_id or existing["fingerprint"] != fingerprint):
            return {"allowed": False, "reason": "request_conflict"}
        duplicate = connection.execute("SELECT * FROM analysis_attempts WHERE user_id=? AND fingerprint=? AND status IN ('reserved','completed') ORDER BY created_at DESC LIMIT 1", (user_id, fingerprint)).fetchone()
        if duplicate:
            return {"allowed": False, "reason": duplicate["status"], "analysis_id": duplicate["analysis_id"]}
        plan = user["plan"]
        if plan == "free":
            setting = connection.execute("SELECT value FROM app_settings WHERE key='free_analysis_limit'").fetchone()
            limit = max(0, int(setting["value"] if setting else "2"))
            active = connection.execute("SELECT COUNT(*) FROM analysis_attempts WHERE user_id=? AND status='reserved'", (user_id,)).fetchone()[0]
            if user["analyses_used"] + active >= limit:
                return {"allowed": False, "reason": "limit", "used": user["analyses_used"], "limit": limit}
        lease_id = secrets.token_hex(16)
        connection.execute("""INSERT INTO analysis_attempts(token,user_id,created_at,status,fingerprint,lease_id,expires_at,plan)
            VALUES(?,?,?,'reserved',?,?,?,?) ON CONFLICT(token) DO UPDATE SET
            status='reserved',lease_id=excluded.lease_id,expires_at=excluded.expires_at,plan=excluded.plan,error_code=NULL""",
            (token, user_id, datetime.now(timezone.utc).isoformat(timespec="seconds"), fingerprint, lease_id, now + ttl, plan))
        return {"allowed": True, "plan": plan, "lease_id": lease_id}


def release_analysis_slot(db_path, token, lease_id, error_code="failed"):
    with _connection(db_path) as connection:
        connection.execute("UPDATE analysis_attempts SET status='failed',error_code=? WHERE token=? AND lease_id=? AND status='reserved'", (error_code, token, lease_id))


def save_analysis(db_path, analysis_id, payload, user_id, reservation_token, lease_id):
    match = payload.get("match", {})
    quality = payload.get("quality", {})
    fit = match.get("overall_fit", {})
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with _connection(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        attempt = connection.execute("SELECT * FROM analysis_attempts WHERE token=? AND user_id=?", (reservation_token, user_id)).fetchone()
        if not attempt or attempt["status"] != "reserved" or attempt["lease_id"] != lease_id or attempt["expires_at"] <= time.time():
            raise ValueError("The analysis reservation is no longer active.")
        user = connection.execute("SELECT is_active FROM users WHERE id=?", (user_id,)).fetchone()
        if not user or not user["is_active"]:
            raise ValueError("The account is no longer active.")
        connection.execute(
            """INSERT INTO analyses
            (id, user_id, created_at, resume_filename, job_title, company, overall_score, recommendation, payload_json,job_description)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                analysis_id, user_id, created_at, payload.get("resume_filename", "resume.pdf"),
                payload.get("job_title", ""), payload.get("company", ""),
                fit.get("score"), match.get("final_recommendation", {}).get("decision", ""),
                _dump(payload), payload.get("job_description", ""),
            ),
        )
        for position, item in enumerate(match.get("requirements", [])):
            connection.execute(
                """INSERT INTO analysis_requirements
                (analysis_id, position, requirement, priority, requirement_type, status, evidence_strength, evidence_type, item_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (analysis_id, position, item.get("requirement", ""), item.get("priority", "Medium"),
                 item.get("requirement_type", "Required"), item.get("status", "Not Demonstrated"),
                 item.get("evidence_strength", "None"), item.get("evidence_type", "NONE"), _dump(item)),
            )
        for item in match.get("skill_report", []):
            connection.execute(
                "INSERT INTO analysis_skills (analysis_id, name, category, state, evidence_json) VALUES (?, ?, ?, ?, ?)",
                (analysis_id, item.get("name", ""), item.get("category", "Tools"), item.get("state", "detected"), _dump(item)),
            )
        for item in match.get("project_cards", []):
            connection.execute(
                "INSERT INTO analysis_projects (analysis_id, name, relevance, item_json) VALUES (?, ?, ?, ?)",
                (analysis_id, item.get("name", "Project"), item.get("relevance", "Unrated"), _dump(item)),
            )
        for item in match.get("action_plan", []):
            connection.execute(
                "INSERT INTO analysis_recommendations (analysis_id, horizon, title, item_json) VALUES (?, ?, ?, ?)",
                (analysis_id, item.get("horizon", "NEXT STEPS"), item.get("title", "Recommendation"), _dump(item)),
            )
        for item in quality.get("improvements", []) + quality.get("learning_plan", []):
            connection.execute(
                "INSERT INTO analysis_recommendations (analysis_id, horizon, title, item_json) VALUES (?, ?, ?, ?)",
                (analysis_id, "AI RECOMMENDATION", str(item)[:200], _dump({"text": item})),
            )
        connection.execute("UPDATE analysis_attempts SET status='completed',analysis_id=? WHERE token=?", (analysis_id, reservation_token))
        connection.execute("INSERT INTO usage_records(user_id, analysis_id, created_at, plan) VALUES (?, ?, ?, ?)", (user_id, analysis_id, created_at, attempt["plan"]))
        connection.execute("UPDATE users SET analyses_used = analyses_used + 1 WHERE id = ?", (user_id,))
    return created_at


def get_analysis(db_path, analysis_id, user_id):
    with _connection(db_path) as connection:
        row = connection.execute("SELECT * FROM analyses WHERE id = ? AND user_id=?", (analysis_id,user_id)).fetchone()
    if row is None:
        return None
    payload = _load(row["payload_json"], {})
    payload["id"] = row["id"]
    payload["created_at"] = row["created_at"]
    payload["user_id"] = row["user_id"]
    return payload


def list_analyses(db_path, user_id, limit=100, search="", min_score=None, max_score=None, recommendation=None, sort="newest", offset=0):
    with _connection(db_path) as connection:
        clauses, params = ["user_id = ?"], [user_id]
        if search:
            clauses.append("(job_title LIKE ? OR company LIKE ? OR recommendation LIKE ?)")
            params.extend([f"%{search}%"] * 3)
        if min_score is not None:
            clauses.append("overall_score >= ?")
            params.append(min_score)
        if max_score is not None:
            clauses.append("overall_score <= ?")
            params.append(max_score)
        if recommendation:
            clauses.append("recommendation = ?")
            params.append(recommendation)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        order = "ASC" if sort == "oldest" else "DESC"
        params.extend([max(1, min(int(limit), 500)), max(0, int(offset))])
        rows = connection.execute(
            "SELECT id, user_id, created_at, resume_filename, job_title, company, overall_score, recommendation FROM analyses" + where + f" ORDER BY created_at {order} LIMIT ? OFFSET ?",
            params,
        ).fetchall()
    return [dict(row) for row in rows]


def delete_analysis(db_path, analysis_id, user_id):
    with _connection(db_path) as connection:
        sql, params = "DELETE FROM analyses WHERE id = ? AND user_id=?", [analysis_id,user_id]
        cursor = connection.execute(sql, params)
        return cursor.rowcount > 0


def latest_analysis_id(db_path, user_id):
    with closing(_connect(db_path)) as connection:
        row = connection.execute("SELECT id FROM analyses WHERE user_id = ? ORDER BY created_at DESC LIMIT 1", (user_id,)).fetchone()
    return row["id"] if row else None
