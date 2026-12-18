"""Deployment configuration; secrets are never sent to templates."""
import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")


def configuration():
    production = os.getenv("ASTRA_ENV", "development") == "production"
    key = os.getenv("SECRET_KEY", "")
    if production and len(key) < 32:
        raise RuntimeError("Production requires a SECRET_KEY with at least 32 characters.")
    if not key:
        secret_file = ROOT / "instance" / ".secret_key"
        secret_file.parent.mkdir(exist_ok=True)
        try:
            with secret_file.open("x", encoding="utf-8") as stream:
                stream.write(secrets.token_hex(32))
        except FileExistsError:
            pass
        key = secret_file.read_text(encoding="utf-8").strip()
    return dict(
        SECRET_KEY=key,
        DATABASE=os.getenv("ASTRA_DATABASE_PATH", str(ROOT / "database" / "astra.sqlite3")),
        UPLOAD_FOLDER=str(ROOT / "uploads"),
        MAX_CONTENT_LENGTH=10 * 1024 * 1024 + 256 * 1024,
        MAX_FORM_MEMORY_SIZE=128 * 1024,
        MAX_FORM_PARTS=20,
        MAX_JOB_DESCRIPTION_CHARS=12000,
        SESSION_COOKIE_NAME="astra_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE", "1" if production else "0") == "1",
        SESSION_TTL_SECONDS=43200,
        RESERVATION_TTL_SECONDS=900,
        AUTH_RATE_LIMIT=20,
        AUTH_RATE_WINDOW=900,
        PRODUCTION=production,
    )
