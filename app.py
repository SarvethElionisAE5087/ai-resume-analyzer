"""ASTRA Flask application and dashboard routes."""

import logging
import os
import re
import sqlite3
import uuid
import hmac
import hashlib
import json
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, abort, g, redirect, render_template, request, url_for, send_file
from werkzeug.security import generate_password_hash
from werkzeug.exceptions import HTTPException
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
import click
from config import configuration
from auth import install_security, login_required, validate_identity
from admin import admin
from models.migrations import backup_before_migration
from services.report_service import prepare_report
from werkzeug.utils import secure_filename

from models.analysis import (
    delete_analysis,
    get_analysis,
    initialize_database,
    list_analyses,
    save_analysis,
    reserve_analysis_slot,
    release_analysis_slot,
)
from models.accounts import (
    create_user, find_user_by_email, dashboard_stats, usage_summary,
)

from services.analysis_service import AnalysisFailure, run_analysis
from services.resume_service import ResumeParseError, extract_pdf_text
from utils.validation import (
    InputValidationError,
    clean_metadata,
    validate_job_description,
    validate_resume_upload,
)

load_dotenv()
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger(__name__)

app = Flask(__name__)
app.config.update(configuration())
Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)
backup_before_migration(app.config["DATABASE"])
initialize_database(app.config["DATABASE"])
install_security(app)
app.register_blueprint(admin)


@app.cli.command("init-db")
def init_db_command():
    """Apply additive schema migrations; existing unowned reports stay private."""
    backup_before_migration(app.config["DATABASE"])
    initialize_database(app.config["DATABASE"])
    click.echo("Database initialized.")


@app.cli.command("init-admin")
def init_admin_command():
    """Create an admin from ADMIN_EMAIL and ADMIN_PASSWORD; never print secrets."""
    email, password = os.getenv("ADMIN_EMAIL", ""), os.getenv("ADMIN_PASSWORD", "")
    try:
        name, email = validate_identity(os.getenv("ADMIN_NAME", "ASTRA Administrator"), email, password)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from None
    if find_user_by_email(app.config["DATABASE"], email):
        raise click.ClickException("This email already exists. Use an existing administrator to change its role.")
    create_user(app.config["DATABASE"], name, email, generate_password_hash(password), role="admin")
    click.echo("Administrator created. Remove ADMIN_PASSWORD from the environment after setup.")


@app.get("/health")
def health():
    return {"status": "ok"}



def _recent_analyses():
    try:
        return list_analyses(app.config["DATABASE"], g.user["id"], limit=5) if g.user else []
    except sqlite3.Error:
        logger.exception("Could not read analysis history")
        return []


def _home(upload_error=None, error_code=None, status=200):
    return render_template(
        "index.html",
        upload_error=upload_error,
        error_code=error_code,
        job_title=request.form.get("job_title", "") if request.method == "POST" else "",
        company=request.form.get("company", "") if request.method == "POST" else "",
        job_description=request.form.get("job_description", "") if request.method == "POST" else "",
        recent_analyses=_recent_analyses(),
        usage=usage_summary(app.config["DATABASE"], g.user["id"]) if g.user else None,
        submission_token=URLSafeTimedSerializer(app.secret_key, salt="analysis").dumps({"user": g.user["id"], "token": uuid.uuid4().hex}) if g.user else "",
        active_page="new",

    ), status


def _get_analysis_or_404(analysis_id):
    if not re.fullmatch(r"[a-f0-9]{32}", analysis_id or ""):
        abort(404)
    try:
        result = get_analysis(app.config["DATABASE"], analysis_id, g.user["id"])
    except sqlite3.Error:
        logger.exception("Could not load analysis report")
        abort(503)
    if result is None:
        abort(404)
    return prepare_report(result)


@app.route("/")
def home():
    return _home()


@app.errorhandler(413)
def request_too_large(_error):
    # Do not re-read request.form after Flask has rejected the request body.
    return render_template("error.html", title="Upload too large", message="Choose a PDF under 10 MB and a job description under 12,000 characters."), 413


@app.route("/upload", methods=["POST"])
@login_required
def upload():
    resume = request.files.get("resume")
    filepath, reservation, token = None, None, None
    failure_code = "failed"
    try:
        validate_resume_upload(resume)
        job_description = validate_job_description(request.form.get("job_description", ""))
        job_title = clean_metadata(request.form.get("job_title", ""))
        company = clean_metadata(request.form.get("company", ""))

        original_name = secure_filename(Path(resume.filename).name) or "resume.pdf"
        unique_name = f"{uuid.uuid4().hex}.pdf"
        upload_root = Path(app.config["UPLOAD_FOLDER"]).resolve()
        filepath = (upload_root / unique_name).resolve()
        if filepath.parent != upload_root:
            raise InputValidationError("The uploaded filename is not valid.", "invalid_filename")
        resume.save(filepath)
        resume_text = extract_pdf_text(filepath)
        if len(resume_text) > 100_000:
            raise InputValidationError(
                "This PDF contains too much extracted text for one analysis. Upload a shorter resume PDF.",
                "resume_text_too_long",
            )

        try:
            signed = URLSafeTimedSerializer(app.secret_key, salt="analysis").loads(request.form.get("submission_token", ""), max_age=3600)
            if signed.get("user") != g.user["id"]:
                raise BadSignature("Account mismatch")
            token = signed["token"]
        except (BadSignature, SignatureExpired, KeyError, TypeError):
            return _home("This upload form has expired. Please choose your resume again.", "expired_form", 400)
        fingerprint = hmac.new(app.secret_key.encode(), json.dumps([resume_text,job_description,job_title,company],ensure_ascii=False).encode(), hashlib.sha256).hexdigest()
        reservation = reserve_analysis_slot(app.config["DATABASE"], g.user["id"], token, fingerprint, app.config["RESERVATION_TTL_SECONDS"])
        if not reservation["allowed"]:
            if reservation["reason"] == "completed":
                existing = get_analysis(app.config["DATABASE"], reservation["analysis_id"], g.user["id"])
                if existing:
                    return redirect(url_for("analysis", analysis_id=reservation["analysis_id"]), code=303)
                return _home("This analysis was already completed and later deleted. Deleted reports still count toward lifetime usage.", "already_completed", 409)
            if reservation["reason"] == "limit":
                return render_template("limit.html", title="Your analysis allowance", usage=usage_summary(app.config["DATABASE"], g.user["id"])), 403
            return _home("This analysis is already running, or this form cannot be reused. Check your history shortly or reload the form.", "request_conflict", 409)
        report = run_analysis(resume_text, job_description)
        analysis_id = uuid.uuid4().hex
        payload = {
            "resume_filename": original_name[:240],
            "job_title": job_title,
            "company": company,
            "job_description": job_description,
            "candidate_name": clean_metadata(request.form.get("candidate_name", ""), 80) or "Not supplied",
            "match": report["match"],
            "quality": report["quality"],
        }
        try:
            save_analysis(app.config["DATABASE"], analysis_id, payload, g.user["id"], token, reservation["lease_id"])
        except sqlite3.Error:
            logger.error("Analysis persistence failed")
            return _home(
                "ASTRA completed the analysis but could not save it to history. Check the local database file and try again.",
                "database_error",
                503,
            )
        return redirect(url_for("analysis", analysis_id=analysis_id), code=303)
    except InputValidationError as error:
        return _home(str(error), error.code, 400 if error.code not in {"pdf_too_large"} else 413)
    except ResumeParseError as error:
        return _home(str(error), "unreadable_pdf", 400)
    except AnalysisFailure as error:
        failure_code = error.code
        if error.code == "quota_exceeded":
            message = "AI analysis is temporarily unavailable because the API quota has been reached. Please try again later. This attempt did not use an analysis slot."
            if error.retry_after_seconds is not None:
                message += f" Gemini indicated retry after about {error.retry_after_seconds} seconds."
            status = 429
        elif error.code == "temporarily_unavailable":
            message, status = "The AI service is temporarily unavailable. Please try again shortly.", 503
        elif error.code == "timeout":
            message, status = "Resume analysis timed out. Please try again in a moment.", 504
        elif error.code == "api_key_missing":
            message, status = "AI analysis has not been configured by the administrator yet. Your analysis slot is unchanged.", 503
        else:
            logger.warning("Analysis was not completed: %s", error.code)
            message, status = "ASTRA could not complete this analysis. Please try again with a text-based PDF and a complete job description.", 502
        return _home(message, error.code, status)
    except Exception:
        logger.error("Analysis request failed safely")
        return _home("ASTRA encountered an unexpected error. Your resume was not added to history; please try again.", "server_error", 500)
    finally:
        if reservation and reservation.get("allowed"):
            try:
                release_analysis_slot(app.config["DATABASE"], token, reservation["lease_id"], failure_code)
            except sqlite3.Error:
                logger.error("Reservation cleanup deferred to lease expiry")
        if filepath and filepath.exists():
            try:
                filepath.unlink()
            except OSError:
                logger.warning("Could not remove temporary resume upload %s", filepath.name)


@app.get("/analyze")
@login_required
def analyze():
    return _home()


@app.route("/dashboard")
@login_required
def dashboard():
    stats = dashboard_stats(app.config["DATABASE"], g.user["id"])
    return render_template("dashboard.html", title="Your career intelligence", active_page="dashboard", stats=stats,
                           usage=usage_summary(app.config["DATABASE"],g.user["id"]), analyses=_recent_analyses())


@app.route("/analysis/<analysis_id>")
@login_required
def analysis(analysis_id):
    return render_template(
        "results.html",
        analysis=_get_analysis_or_404(analysis_id),
        page="overview",
        active_page="overview",
        title="Analysis overview",
    )


@app.get("/analysis/<analysis_id>/print")
@login_required
def print_analysis(analysis_id):
    return render_template("report_export.html", analysis=_get_analysis_or_404(analysis_id), pdf=False)


@app.get("/analysis/<analysis_id>/pdf")
@login_required
def download_analysis(analysis_id):
    from services.export_service import render_pdf
    html = render_template("report_export.html", analysis=_get_analysis_or_404(analysis_id), pdf=True)
    return send_file(render_pdf(html), mimetype="application/pdf", as_attachment=True, download_name="ASTRA-career-report.pdf")


def _analysis_page(analysis_id, page, title):
    return render_template(
        "results.html",
        analysis=_get_analysis_or_404(analysis_id),
        page=page,
        active_page=page,
        title=title,
    )


@app.route("/analysis/<analysis_id>/requirements")
@login_required
def analysis_requirements(analysis_id):
    return _analysis_page(analysis_id, "requirements", "Requirement intelligence")


@app.route("/analysis/<analysis_id>/skills")
@login_required
def analysis_skills(analysis_id):
    return _analysis_page(analysis_id, "skills", "Skill intelligence")


@app.route("/analysis/<analysis_id>/projects")
@login_required
def analysis_projects(analysis_id):
    return _analysis_page(analysis_id, "projects", "Project intelligence")


@app.route("/analysis/<analysis_id>/gaps")
@login_required
def analysis_gaps(analysis_id):
    return _analysis_page(analysis_id, "gaps", "Evidence gaps and hiring considerations")


@app.route("/analysis/<analysis_id>/action-plan")
@login_required
def analysis_action_plan(analysis_id):
    return _analysis_page(analysis_id, "action-plan", "Personalized action plan")


@app.route("/analysis/<analysis_id>/resume-quality")
@login_required
def analysis_resume_quality(analysis_id):
    return _analysis_page(analysis_id, "resume-quality", "Resume quality")


@app.route("/analysis/<analysis_id>/evidence-map")
@login_required
def analysis_evidence_map(analysis_id):
    return _analysis_page(analysis_id, "evidence-map", "Evidence map")


@app.route("/history")
@login_required
def history():
    page_number = max(1, request.args.get("page", 1, type=int))
    filters = dict(search=request.args.get("q", "")[:160], min_score=request.args.get("min_score", type=int),
                   max_score=request.args.get("max_score", type=int), recommendation=request.args.get("recommendation", "")[:80],
                   sort=request.args.get("sort", "newest"))
    rows = list_analyses(app.config["DATABASE"], g.user["id"], limit=13, offset=(page_number-1)*12, **filters)
    def page_link(number):
        args = request.args.to_dict()
        args["page"] = number
        return url_for("history", **args)
    return render_template("history.html", analyses=rows[:12], has_next=len(rows)>12, page_number=page_number,
                           previous_url=page_link(page_number-1), next_url=page_link(page_number+1),
                           error=request.args.get("error"), active_page="history", title="Analysis history")


@app.route("/history/<analysis_id>/delete", methods=["POST"])
@login_required
def history_delete(analysis_id):
    if request.form.get("confirmed") != "yes":
        abort(400, description="Confirm deletion before continuing.")
    if not re.fullmatch(r"[a-f0-9]{32}", analysis_id or ""):
        abort(404)
    try:
        if not delete_analysis(app.config["DATABASE"], analysis_id, g.user["id"]):
            abort(404)
    except sqlite3.Error:
        logger.exception("Could not delete analysis history item")
        return redirect(url_for("history", error="database"))
    return redirect(url_for("history"))


def _comparison_metrics(report):
    match = report.get("match", {})
    requirements = match.get("requirements", [])
    coverage = round(sum(item.get("status") == "Demonstrated" for item in requirements) / len(requirements) * 100) if requirements else None
    breakdown = {item["name"].title(): item["score"] for item in match.get("score_breakdown", []) if item.get("included")}
    quality_scores = [item["score"] for item in report.get("quality", {}).get("quality_metrics", []) if item.get("score") is not None]
    quality = round(sum(quality_scores) / len(quality_scores)) if quality_scores else None
    return {
        "overall_match": match.get("overall_fit", {}).get("score"),
        "requirement_coverage": coverage,
        "technical_evidence": breakdown.get("Technical Evidence"),
        "project_relevance": breakdown.get("Project Relevance"),
        "resume_quality": quality,
        "missing_skills": match.get("gap_groups", {}).get("skill_gaps", []),
    }


@app.route("/compare", methods=["GET", "POST"])
@login_required
def compare():
    try:
        analyses = list_analyses(app.config["DATABASE"], g.user["id"])
    except sqlite3.Error:
        logger.exception("Could not read analysis history for comparison")
        return render_template("error.html", title="Comparison unavailable", message="ASTRA could not read its local analysis database."), 503
    previous_id = request.values.get("previous_id", "")
    current_id = request.values.get("current_id", "")
    if not previous_id or not current_id:
        return render_template("compare.html", analyses=analyses, comparison=None, active_page="compare", title="Compare analyses")
    if previous_id == current_id:
        return render_template("compare.html", analyses=analyses, comparison=None, compare_error="Choose two different analyses.", active_page="compare", title="Compare analyses"), 400
    previous = _get_analysis_or_404(previous_id)
    current = _get_analysis_or_404(current_id)
    comparison = {
        "previous": previous,
        "current": current,
        "previous_metrics": _comparison_metrics(previous),
        "current_metrics": _comparison_metrics(current),
    }
    return render_template("compare.html", analyses=analyses, comparison=comparison, active_page="compare", title="Compare analyses")


@app.route("/settings")
@login_required
def settings():
    from gemini_utils import PRIMARY_MODEL
    return render_template("settings.html", active_page="settings", title="Settings", model_name=PRIMARY_MODEL)


@app.errorhandler(sqlite3.Error)
def database_error(_error):
    logger.error("Database operation unavailable")
    return render_template("error.html", title="Service unavailable", message="ASTRA could not access its database. Please try again shortly."), 503


@app.errorhandler(HTTPException)
def http_error(error):
    messages = {
        400: "This form has expired or contains invalid data. Reload the page and try again.",
        403: "You do not have access to this feature.",
        404: "This page or report is unavailable. It may have been deleted or belong to another account.",
        405: "This action requires the form on the corresponding page.",
        429: "Too many attempts. Please wait 15 minutes and try again.",
        503: "ASTRA is temporarily unavailable. Please try again later.",
    }
    specific_messages = {
        "Registration is temporarily closed. Existing members can still sign in.",
        "ASTRA is undergoing maintenance. Please try again later.",
        "Confirm deletion before continuing.",
        "Confirm the account change before continuing.",
    }
    message = error.description if error.description in specific_messages else messages.get(error.code, "ASTRA could not complete this request.")
    return render_template("error.html", title=error.name, message=message), error.code


@app.errorhandler(Exception)
def internal_error(error):
    logger.error("Unhandled request failure: %s", type(error).__name__)
    return render_template("error.html", title="Something went wrong", message="ASTRA could not finish this request. Please return to your dashboard and try again."), 500


if __name__ == "__main__":
    app.run(debug=not app.config["PRODUCTION"] and os.getenv("FLASK_DEBUG", "0") == "1")
