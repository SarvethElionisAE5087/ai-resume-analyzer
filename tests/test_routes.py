from io import BytesIO
from pathlib import Path
import sqlite3
import re

import pymupdf

import app as app_module
from models.analysis import get_analysis, initialize_database
from models.accounts import find_user_by_email


def fake_report(score=68):
    requirement = {
        "requirement": "Python programming", "priority": "High", "requirement_type": "Required",
        "status": "Demonstrated", "evidence_strength": "Moderate", "evidence_type": "PROJECT",
        "resume_evidence": "Built a backend service using Python.", "reasoning": "Project evidence is present.",
        "why_it_matters": "Python is required for the backend role.",
        "what_would_strengthen": "Describe a verified result.",
        "improvement": {"current_evidence": "Built a backend service using Python.", "what_is_missing": "Outcome details.", "how_to_improve": "Add a result.", "example_template": "Example template only."},
    }
    return {
        "match": {
            "candidate_level": "Student",
            "job_level": "Entry Level",
            "overall_fit": {"score": score, "level": "Moderate Fit", "summary": "Evidence aligns in part."},
            "requirements": [requirement], "strong_matches": ["Python programming"], "partial_matches": [], "critical_gaps": [],
            "score_breakdown": [
                {"name": "CORE REQUIREMENTS", "score": 85, "weight": 45, "included": True},
                {"name": "TECHNICAL EVIDENCE", "score": 75, "weight": 22, "included": True},
                {"name": "PROJECT RELEVANCE", "score": 70, "weight": 15, "included": True},
                {"name": "EDUCATION ALIGNMENT", "score": 0, "weight": 7, "included": False},
                {"name": "EXPERIENCE ALIGNMENT", "score": 0, "weight": 7, "included": False},
                {"name": "PREFERRED SKILLS", "score": 0, "weight": 4, "included": False},
            ], "score_method": "Deterministic test score.",
            "final_recommendation": {"decision": "Conditional Shortlist", "reason": "Test report."},
            "gap_groups": {"skill_gaps": [], "evidence_gaps": [], "experience_gaps": [], "hiring_considerations": []},
            "hiring_considerations": [], "evidence_map": [requirement],
            "skill_report": [{"name": "Python", "category": "Languages", "state": "matched", "evidence": ["Built a backend service using Python."], "evidence_type": ["PROJECT"]}],
            "project_cards": [{"name": "Resume Analyzer", "relevance": "High", "reason": "Backend project.", "technologies": ["Python"], "evidence_found": ["Built a backend service using Python."], "missing_evidence": [], "improvement_template": "If accurate, add details."}],
            "career_readiness": [{"category": "Backend", "status": "Demonstrated", "evidence": "Built a backend service using Python."}],
            "action_plan": [{"horizon": "NEXT 7 DAYS", "title": "Document evidence", "why": "Clear evidence helps.", "what_to_build": "Document a completed project.", "expected_evidence": "A README.", "resume_impact": "More detail."}],
        },
        "quality": {
            "resume_quality": {"rating": "Good", "summary": "Clear test resume."},
            "quality_metrics": [{"name": "STRUCTURE", "score": 75, "basis": "Test basis."}], "strengths": [], "weaknesses": [], "improvements": [], "learning_plan": [],
            "what_is_good": [], "what_needs_work": [], "exact_improvements": [],
        },
    }


def make_pdf():
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "Jordan Lee\nSkills\nPython\nEducation\nB.E. Computer Science")
    content = document.tobytes()
    document.close()
    return content


def setup_app(db_path, monkeypatch):
    upload_path = Path(app_module.app.root_path) / "uploads"
    initialize_database(db_path)
    for key,value in dict(TESTING=True, DATABASE=str(db_path), UPLOAD_FOLDER=str(upload_path), AUTH_RATE_LIMIT=100, SESSION_COOKIE_SECURE=False).items():
        monkeypatch.setitem(app_module.app.config,key,value)
    monkeypatch.setattr(app_module, "run_analysis", lambda _resume, _jd: fake_report())
    client = app_module.app.test_client()
    register(client)
    return client, db_path, upload_path


def token(client, path="/"):
    html = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def register(client, email="test@example.com", name="Test Member"):
    return client.post("/register", data={"csrf_token":token(client,"/register"), "name":name, "email":email, "password":"A-private-test-passphrase"})


def submit(client, filename="resume.pdf", title="Python Backend Developer", submission_token=None):
    html = client.get("/analyze").get_data(as_text=True)
    csrf = re.search(r'name="csrf_token" value="([^"]+)"',html).group(1)
    submission = submission_token or re.search(r'name="submission_token" value="([^"]+)"',html).group(1)
    return client.post("/upload", data={
        "csrf_token": csrf, "submission_token":submission,
        "resume": (BytesIO(make_pdf()), filename),
        "job_title": title, "company": "TechNova",
        "job_description": "Required Python and REST API implementation.",
    }, content_type="multipart/form-data", follow_redirects=False)


def test_home_upload_dashboard_routes_and_local_persistence(test_db_path, monkeypatch):
    client, db_path, upload_path = setup_app(test_db_path, monkeypatch)
    assert client.get("/").status_code == 200
    upload_names_before = {item.name for item in upload_path.iterdir()}
    response = submit(client)
    assert response.status_code == 303
    location = response.headers["Location"]
    assert location.startswith("/analysis/")
    analysis_id = location.split("/")[-1]
    report = get_analysis(db_path, analysis_id, find_user_by_email(db_path,"test@example.com")["id"])
    assert report["job_title"] == "Python Backend Developer"
    assert report["resume_filename"] == "resume.pdf"
    connection = sqlite3.connect(db_path)
    try:
        for table in ("analyses", "analysis_requirements", "analysis_skills", "analysis_projects", "analysis_recommendations"):
            assert connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 1
    finally:
        connection.close()
    assert {item.name for item in upload_path.iterdir()} == upload_names_before
    assert client.get(location).status_code == 200
    for section in ("requirements", "skills", "projects", "gaps", "action-plan", "resume-quality", "evidence-map"):
        assert client.get(f"/analysis/{analysis_id}/{section}").status_code == 200
    assert client.get("/history").status_code == 200
    assert client.get("/compare").status_code == 200
    assert client.get("/settings").status_code == 200


def test_history_compare_and_delete(test_db_path, monkeypatch):
    client, _db_path, _upload_path = setup_app(test_db_path, monkeypatch)
    score = {"value": 61}
    monkeypatch.setattr(app_module, "run_analysis", lambda _resume, _jd: fake_report(score["value"]))
    first_id = submit(client, "resume-a.pdf").headers["Location"].split("/")[-1]
    score["value"] = 74
    second_id = submit(client, "resume-b.pdf", "Flask Engineer").headers["Location"].split("/")[-1]
    compare = client.get(f"/compare?previous_id={first_id}&current_id={second_id}")
    assert compare.status_code == 200
    assert b"+13" in compare.data
    assert b"does not attribute the difference" in compare.data
    assert client.post(f"/history/{first_id}/delete", data={"csrf_token":token(client),"confirmed":"yes"}).status_code == 302
    assert client.get(f"/analysis/{first_id}").status_code == 404


def test_invalid_upload_has_user_facing_message(test_db_path, monkeypatch):
    client, _db_path, _upload_path = setup_app(test_db_path, monkeypatch)
    response = client.post("/upload", data={
        "csrf_token":token(client),
        "resume": (BytesIO(b"not a pdf"), "resume.pdf"),
        "job_description": "A complete job description.",
    }, content_type="multipart/form-data")
    assert response.status_code == 400
    assert b"not a valid PDF" in response.data
    assert b"Traceback" not in response.data
