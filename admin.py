"""Protected administration; reports here expose metadata only."""
import os
from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, url_for
from auth import admin_required
from models.administration import overview, user_detail, user_action, delete_report, save_settings
from models.accounts import system_status

admin = Blueprint("admin", __name__, url_prefix="/admin")


@admin.get("")
@admin_required
def dashboard():
    page = max(1, request.args.get("page",1,type=int))
    search = request.args.get("q", "")[:160]
    data = overview(current_app.config["DATABASE"], search, page)
    return render_template("admin.html", title="Administration", active_page="admin", page_number=page, search=search,
                           database_status=system_status(current_app.config["DATABASE"]),
                           gemini_status="Configured · not probed" if os.getenv("GEMINI_API_KEY") else "Not configured", **data)


@admin.get("/users/<int:user_id>")
@admin_required
def user(user_id):
    account, reports = user_detail(current_app.config["DATABASE"], user_id)
    if not account:
        abort(404)
    return render_template("admin_user.html", account=account, reports=reports, title="Account details", active_page="admin")


@admin.post("/users/<int:user_id>")
@admin_required
def update_user(user_id):
    if request.form.get("confirmed") != "yes":
        abort(400, description="Confirm the account change before continuing.")
    try:
        user_action(current_app.config["DATABASE"], g.user["id"], user_id, request.form.get("action"), request.form.get("value", ""))
        flash("Account updated. Access changes take effect immediately.", "success")
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(url_for("admin.dashboard"), code=303)


@admin.post("/analyses/<analysis_id>/delete")
@admin_required
def remove_analysis(analysis_id):
    if request.form.get("confirmed") != "yes":
        abort(400)
    if not delete_report(current_app.config["DATABASE"], g.user["id"], analysis_id):
        abort(404)
    flash("Report deleted. Lifetime usage is unchanged.", "success")
    return redirect(url_for("admin.dashboard"), code=303)


@admin.route("/settings", methods=["GET", "POST"])
@admin_required
def settings():
    error = None
    if request.method == "POST":
        try:
            save_settings(current_app.config["DATABASE"], g.user["id"], request.form)
            flash("Application settings saved.", "success")
            return redirect(url_for("admin.settings"), code=303)
        except (ValueError, TypeError):
            error = "Enter a whole-number free limit between 0 and 1,000."
    return render_template("admin_settings.html", title="Application settings", active_page="admin", error=error), 400 if error else 200
