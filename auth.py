"""Central authentication, CSRF, account validation and request protections."""
import hashlib
import hmac
import re
import secrets
import sqlite3
import time
from functools import wraps
from urllib.parse import urlsplit

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash
from models.analysis import _connection
from models.accounts import create_user, find_user_by_email, get_user, update_login, update_profile, usage_summary
from utils.sessions import SQLiteSessionInterface

auth = Blueprint("auth", __name__)
DUMMY_HASH = generate_password_hash(secrets.token_urlsafe(24))


def login_required(view):
    @wraps(view)
    def protected(*args, **kwargs):
        if not g.user:
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)
    return protected


def admin_required(view):
    @wraps(view)
    @login_required
    def protected(*args, **kwargs):
        if g.user["role"] != "admin":
            abort(403)
        return view(*args, **kwargs)
    return protected


def safe_next(value):
    if not value or "\\" in value or any(ord(c) < 32 for c in value):
        return url_for("dashboard")
    parsed = urlsplit(value)
    if parsed.scheme or parsed.netloc or not value.startswith("/") or value.startswith("//"):
        return url_for("dashboard")
    return value


def validate_identity(name, email, password=None):
    name, email = " ".join(name.split()), email.strip().lower()
    if not 2 <= len(name) <= 80 or any(ord(c) < 32 for c in name):
        raise ValueError("Enter a name between 2 and 80 characters.")
    if len(email) > 254 or not re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,63}", email):
        raise ValueError("Enter a valid email address.")
    if password is not None and not 12 <= len(password) <= 128:
        raise ValueError("Use a password with 12 to 128 characters.")
    return name, email


def rate_limit():
    now = int(time.time())
    # Ignore forwarded IP headers unless a trusted proxy is explicitly configured.
    source = request.remote_addr or "unknown"
    key = hmac.new(current_app.secret_key.encode(), (request.endpoint + source).encode(), hashlib.sha256).hexdigest()
    with _connection(current_app.config["DATABASE"]) as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("DELETE FROM auth_limits WHERE resets_at<=?", (now,))
        row = connection.execute("SELECT count FROM auth_limits WHERE key=?", (key,)).fetchone()
        if row and row["count"] >= current_app.config["AUTH_RATE_LIMIT"]:
            abort(429, description="Too many account attempts. Please wait 15 minutes and try again.")
        connection.execute("INSERT INTO auth_limits(key,count,resets_at) VALUES(?,1,?) ON CONFLICT(key) DO UPDATE SET count=count+1", (key, now + current_app.config["AUTH_RATE_WINDOW"]))


def sign_in(user):
    current_app.session_interface.rotate(current_app, session)
    session["user_id"] = user["id"]
    session["csrf_token"] = secrets.token_urlsafe(32)
    update_login(current_app.config["DATABASE"], user["id"])


def install_security(app):
    app.session_interface = SQLiteSessionInterface()
    app.register_blueprint(auth)

    @app.before_request
    def protect_request():
        g.user, g.settings = None, {}
        if request.endpoint == "static":
            return
        with _connection(app.config["DATABASE"]) as connection:
            g.settings = {row["key"]: row["value"] for row in connection.execute("SELECT key,value FROM app_settings")}
        if session.get("user_id"):
            g.user = get_user(app.config["DATABASE"], session["user_id"])
            if not g.user or not g.user["is_active"]:
                app.session_interface.rotate(app, session)
                g.user = None
        if g.settings.get("maintenance_mode") == "1" and not (g.user and g.user["role"] == "admin") and request.endpoint not in {"auth.login", "auth.logout", "health"}:
            abort(503, description="ASTRA is undergoing maintenance. Please try again later.")
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            expected = session.get("csrf_token", "")
            supplied = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token", "")
            if not expected or not hmac.compare_digest(supplied.encode(), expected.encode()):
                abort(400, description="This form has expired. Reload the page and try again.")

    @app.context_processor
    def security_context():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        return dict(current_user=getattr(g, "user", None), csrf_token=session["csrf_token"], app_settings=getattr(g, "settings", {}))

    @app.after_request
    def security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        if app.config["SESSION_COOKIE_SECURE"]:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response


@auth.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(url_for("dashboard"))
    if g.settings.get("registration_enabled") == "0":
        abort(403, description="Registration is temporarily closed. Existing members can still sign in.")
    error = None
    if request.method == "POST":
        rate_limit()
        try:
            name, email = validate_identity(request.form.get("name", ""), request.form.get("email", ""), request.form.get("password", ""))
            user_id = create_user(current_app.config["DATABASE"], name, email, generate_password_hash(request.form["password"]))
            sign_in(get_user(current_app.config["DATABASE"], user_id))
            return redirect(url_for("dashboard"), code=303)
        except ValueError as exc:
            error = str(exc)
        except sqlite3.IntegrityError:
            error = "An account with this email already exists. Sign in to continue."
    return render_template("auth.html", mode="register", title="Create your account", error=error), 400 if error else 200


@auth.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("dashboard"))
    error = None
    if request.method == "POST":
        rate_limit()
        user = find_user_by_email(current_app.config["DATABASE"], request.form.get("email", "")[:254])
        password = request.form.get("password", "")
        valid = check_password_hash(user["password_hash"] if user else DUMMY_HASH, password[:128]) and len(password) <= 128
        if user and valid and user["is_active"]:
            sign_in(user)
            return redirect(safe_next(request.form.get("next", "")), code=303)
        error = "Unable to sign in. Check your email and password, or contact your administrator if your account is inactive."
    return render_template("auth.html", mode="login", title="Welcome back", error=error), 400 if error else 200


@auth.post("/logout")
@login_required
def logout():
    current_app.session_interface.rotate(current_app, session)
    return redirect(url_for("home"), code=303)


@auth.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    error = None
    if request.method == "POST":
        rate_limit()
        try:
            name, email = validate_identity(request.form.get("name", ""), request.form.get("email", ""))
            password = request.form.get("password", "")
            if email != g.user["email"] or password:
                if not check_password_hash(g.user["password_hash"], request.form.get("current_password", "")[:128]):
                    raise ValueError("Enter your current password to change your email or password.")
            if password:
                validate_identity(name, email, password)
            update_profile(current_app.config["DATABASE"], g.user["id"], name, email, generate_password_hash(password) if password else None)
            if password or email != g.user["email"]:
                with _connection(current_app.config["DATABASE"]) as connection:
                    connection.execute("DELETE FROM sessions WHERE user_id=?", (g.user["id"],))
                sign_in(g.user)
            flash("Your profile has been updated.", "success")
            return redirect(url_for("auth.profile"), code=303)
        except ValueError as exc:
            error = str(exc)
        except sqlite3.IntegrityError:
            error = "That email address is already registered."
    return render_template("profile.html", title="Your profile", active_page="profile", error=error, usage=usage_summary(current_app.config["DATABASE"], g.user["id"])), 400 if error else 200
