"""Account, usage, and centralized application setting persistence."""

import sqlite3
import time
from contextlib import closing
from datetime import datetime, timezone

from models.analysis import _connect, _connection


def now_utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def usage_summary(db_path, user_id):
    with closing(_connect(db_path)) as connection:
        user = connection.execute("SELECT plan,analyses_used FROM users WHERE id=?", (user_id,)).fetchone()
        limit = int(connection.execute("SELECT value FROM app_settings WHERE key='free_analysis_limit'").fetchone()[0])
        pending = connection.execute("SELECT COUNT(*) FROM analysis_attempts WHERE user_id=? AND status='reserved' AND expires_at>?", (user_id,int(time.time()))).fetchone()[0]
    return {"plan": user["plan"], "used": user["analyses_used"], "limit": limit, "pending": pending,
            "remaining": None if user["plan"] == "premium" else max(0,limit-user["analyses_used"]-pending)}


def create_user(db_path, name, email, password_hash, role="user", plan="free"):
    with _connection(db_path) as connection:
        cursor = connection.execute(
            "INSERT INTO users(name,email,password_hash,created_at,role,plan) VALUES(?,?,?,?,?,?)",
            (name.strip(), email.strip().lower(), password_hash, now_utc(), role, plan),
        )
        return cursor.lastrowid


def get_user(db_path, user_id):
    with closing(_connect(db_path)) as connection:
        row = connection.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return dict(row) if row else None


def find_user_by_email(db_path, email):
    with closing(_connect(db_path)) as connection:
        row = connection.execute("SELECT * FROM users WHERE email = ? COLLATE NOCASE", (email.strip(),)).fetchone()
    return dict(row) if row else None


def update_login(db_path, user_id):
    with _connection(db_path) as connection:
        connection.execute("UPDATE users SET last_login = ? WHERE id = ?", (now_utc(), user_id))


def update_profile(db_path, user_id, name, email, password_hash=None):
    with _connection(db_path) as connection:
        if password_hash:
            connection.execute("UPDATE users SET name=?, email=?, password_hash=? WHERE id=?", (name, email.lower(), password_hash, user_id))
        else:
            connection.execute("UPDATE users SET name=?, email=? WHERE id=?", (name, email.lower(), user_id))


def get_setting(db_path, key, default=None):
    with closing(_connect(db_path)) as connection:
        row = connection.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(db_path, key, value):
    with _connection(db_path) as connection:
        connection.execute("INSERT INTO app_settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))


def get_user_analyses(db_path, user_id):
    with closing(_connect(db_path)) as connection:
        return [dict(row) for row in connection.execute("SELECT * FROM analyses WHERE user_id=? ORDER BY created_at DESC", (user_id,)).fetchall()]


def dashboard_stats(db_path, user_id):
    with closing(_connect(db_path)) as connection:
        row = connection.execute(
            "SELECT COUNT(*) total, ROUND(AVG(overall_score)) average, MAX(overall_score) best FROM analyses WHERE user_id=?",
            (user_id,),
        ).fetchone()
        counts = connection.execute(
            "SELECT SUM(CASE WHEN state='matched' THEN 1 ELSE 0 END) matched, SUM(CASE WHEN state='partial' THEN 1 ELSE 0 END) partial, SUM(CASE WHEN state='missing' THEN 1 ELSE 0 END) missing FROM analysis_skills s JOIN analyses a ON a.id=s.analysis_id WHERE a.user_id=?",
            (user_id,),
        ).fetchone()
    return {**dict(row), **dict(counts)}


def system_status(db_path):
    try:
        with closing(_connect(db_path)) as connection:
            connection.execute("SELECT 1").fetchone()
        database = "Operational"
    except sqlite3.Error:
        database = "Unavailable"
    return database
