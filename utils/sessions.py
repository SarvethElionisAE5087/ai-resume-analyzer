"""Revocable database sessions. The browser only receives an opaque random ID."""
import hashlib
import json
import re
import secrets
import sqlite3
import time
from datetime import datetime, timezone

from flask.sessions import SessionInterface, SessionMixin
from werkzeug.datastructures import CallbackDict
from models.analysis import _connection


class DatabaseSession(CallbackDict, SessionMixin):
    def __init__(self, data=None, sid=None, new=True, expires=None):
        super().__init__(data, lambda self: setattr(self, "modified", True))
        self.sid = sid or secrets.token_urlsafe(32)
        self.new = new
        self.expires = expires
        self.modified = False


def session_hash(sid):
    return hashlib.sha256(sid.encode()).hexdigest()


class SQLiteSessionInterface(SessionInterface):
    def open_session(self, app, request):
        sid = request.cookies.get(self.get_cookie_name(app), "")
        try:
            if re.fullmatch(r"[A-Za-z0-9_-]{43}", sid):
                with _connection(app.config["DATABASE"]) as connection:
                    row = connection.execute("SELECT data_json,expires_at FROM sessions WHERE id_hash=? AND expires_at>?", (session_hash(sid), int(time.time()))).fetchone()
                if row:
                    return DatabaseSession(json.loads(row["data_json"]), sid, False, row["expires_at"])
        except (sqlite3.Error, ValueError):
            # Request middleware returns the database error; Flask must still render it.
            pass
        return DatabaseSession()

    def save_session(self, app, session, response):
        if not session.modified:
            return
        name = self.get_cookie_name(app)
        try:
            with _connection(app.config["DATABASE"]) as connection:
                if not session:
                    connection.execute("DELETE FROM sessions WHERE id_hash=?", (session_hash(session.sid),))
                    response.delete_cookie(name, path="/")
                    return
                expiry = session.expires or int(time.time()) + app.config["SESSION_TTL_SECONDS"]
                args = (json.dumps(dict(session)), session.get("user_id"), expiry, session_hash(session.sid))
                if session.new:
                    connection.execute("INSERT INTO sessions(data_json,user_id,expires_at,id_hash) VALUES(?,?,?,?)", args)
                    connection.execute("DELETE FROM sessions WHERE expires_at<=?", (int(time.time()),))
                else:
                    # Never recreate a session revoked by a concurrent logout or admin action.
                    cursor = connection.execute("UPDATE sessions SET data_json=?,user_id=?,expires_at=? WHERE id_hash=?", args)
                    if not cursor.rowcount:
                        response.delete_cookie(name, path="/")
                        return
            response.set_cookie(name, session.sid, httponly=True, secure=app.config["SESSION_COOKIE_SECURE"], samesite="Lax", path="/", expires=datetime.fromtimestamp(expiry, timezone.utc))
            response.vary.add("Cookie")
        except sqlite3.Error:
            app.logger.error("Session persistence unavailable")
            response.status_code = 503

    def rotate(self, app, session):
        with _connection(app.config["DATABASE"]) as connection:
            connection.execute("DELETE FROM sessions WHERE id_hash=?", (session_hash(session.sid),))
        session.clear()
        session.sid = secrets.token_urlsafe(32)
        session.new = True
        session.expires = None
