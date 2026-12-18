"""Isolated local UI verification server. AI is explicitly mocked in this process."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["ASTRA_DATABASE_PATH"] = str(ROOT / "tests" / ".browser-test.sqlite3")

import app as app_module
from tests.test_routes import fake_report
from models.accounts import create_user, find_user_by_email
from werkzeug.security import generate_password_hash


def visual_report(*_args):
    report = fake_report(68)
    match = report["match"]
    for name, status, priority in [("REST API implementation", "Partially Demonstrated", "High"), ("SQL database integration", "Not Demonstrated", "High"), ("Docker", "Not Demonstrated", "Low")]:
        req = dict(match["requirements"][0])
        req.update(requirement=name,status=status,priority=priority,requirement_type="Preferred" if priority=="Low" else "Required",
                   resume_evidence="Listed in the Skills section." if status.startswith("Partially") else "Not found in the provided resume.",
                   evidence_strength="Weak" if status.startswith("Partially") else "None",evidence_type="SKILLS LIST" if status.startswith("Partially") else "NONE",
                   reasoning="The resume does not include implementation detail for this requirement.")
        match["requirements"].append(req)
        match["skill_report"].append(dict(name=name,state="partial" if status.startswith("Partially") else "missing",category="Backend"))
    match["partial_matches"]=["REST API implementation"]
    match["critical_gaps"]=["Evidence for SQL database integration was not found in the provided resume."]
    match["gap_groups"]["skill_gaps"]=match["critical_gaps"]
    match["recommendations"]=["Document a completed REST API project with its endpoints and error handling.", "Add database integration evidence after implementing and validating it."]
    match["overall_fit"]["summary"]="Your Python project provides a useful foundation for this backend role. The resume would be stronger with specific API implementation details and evidence of working with a relational database."
    report["quality"]["exact_improvements"]=["Describe your individual contribution to the Python project.", "Add measurable impact when supported by records.", "Explain the API and database work you have actually completed."]
    report["quality"]["quality_metrics"].append(dict(name="ATS READABILITY",score=100,basis="Selectable text was extracted successfully."))
    return report


if __name__ == "__main__":
    email = "browser-admin@example.test"
    password = os.environ["ASTRA_BROWSER_ADMIN_PASSWORD"]
    if not find_user_by_email(app_module.app.config["DATABASE"], email):
        create_user(app_module.app.config["DATABASE"],"Browser Administrator",email,generate_password_hash(password),role="admin")
    app_module.run_analysis = visual_report
    app_module.app.config.update(TESTING=False,SESSION_COOKIE_SECURE=False)
    app_module.app.run(port=5051,debug=False,use_reloader=False)
