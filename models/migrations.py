"""Additive migrations for pre-account ASTRA installations."""
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

EXTRA_SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_migrations(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(
    id_hash TEXT PRIMARY KEY, data_json TEXT NOT NULL,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE, expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_sessions_expiry ON sessions(expires_at);
CREATE TABLE IF NOT EXISTS auth_limits(key TEXT PRIMARY KEY, count INTEGER NOT NULL, resets_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS audit_events(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    action TEXT NOT NULL, target TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_events(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_attempt_user ON analysis_attempts(user_id, status, expires_at);
CREATE INDEX IF NOT EXISTS idx_attempt_fingerprint ON analysis_attempts(user_id, fingerprint, status);
"""


def backup_before_migration(path):
    path = Path(path)
    if not path.exists():
        return
    backup = path.with_suffix(path.suffix + ".pre-saas.bak")
    if backup.exists():
        return
    with closing(sqlite3.connect(str(path))) as source:
        with closing(sqlite3.connect(str(backup))) as target:
            source.backup(target)


def migrate(connection):
    additions = {
        "analyses": {"job_description": "TEXT NOT NULL DEFAULT ''"},
        "analysis_attempts": {
            "status": "TEXT NOT NULL DEFAULT 'reserved' CHECK(status IN ('reserved','completed','failed'))",
            "fingerprint": "TEXT NOT NULL DEFAULT ''",
            "lease_id": "TEXT NOT NULL DEFAULT ''",
            "expires_at": "INTEGER NOT NULL DEFAULT 0",
            "analysis_id": "TEXT",
            "plan": "TEXT NOT NULL DEFAULT 'free'",
            "error_code": "TEXT",
        },
    }
    for table, columns in additions.items():
        present = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
        for name, definition in columns.items():
            if name not in present:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
    # Preserve accounting rows when a private report is deleted. Copy all existing
    # rows within this transaction before replacing the old foreign-key definition.
    old_usage = any(row[2] == "analyses" and row[6] == "CASCADE" for row in connection.execute("PRAGMA foreign_key_list(usage_records)"))
    if old_usage:
        connection.execute("""CREATE TABLE usage_records_next(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            analysis_id TEXT UNIQUE REFERENCES analyses(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL, plan TEXT NOT NULL)""")
        connection.execute("INSERT INTO usage_records_next SELECT id,user_id,analysis_id,created_at,plan FROM usage_records")
        connection.execute("DROP TABLE usage_records")
        connection.execute("ALTER TABLE usage_records_next RENAME TO usage_records")
        connection.execute("CREATE INDEX idx_usage_user_created ON usage_records(user_id,created_at DESC)")
    # Statements are static; execute one by one so the migration stays transactional.
    for statement in EXTRA_SCHEMA.split(";"):
        if statement.strip():
            connection.execute(statement)
    connection.execute("INSERT OR IGNORE INTO schema_migrations VALUES(1,?)", (datetime.now(timezone.utc).isoformat(),))
    connection.execute("INSERT OR IGNORE INTO schema_migrations VALUES(2,?)", (datetime.now(timezone.utc).isoformat(),))
