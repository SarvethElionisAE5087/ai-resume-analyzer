from io import BytesIO
import json
import sqlite3
import uuid

import httpx
import pymupdf
import pytest

import app as app_module
import gemini_utils
from models.analysis import initialize_database, _connection, reserve_analysis_slot, save_analysis, get_analysis
from models.accounts import create_user, get_user, usage_summary
from services.resume_service import extract_pdf_text, ResumeParseError
from services.analysis_service import run_analysis, AnalysisFailure
from services import analysis_service
from tests.test_accounts_and_usage import current_user
from tests.test_routes import setup_app, submit, token, fake_report
from tests.test_gemini import _install_client, SCHEMA


def test_migration_preserves_legacy_data_and_stays_idempotent(test_db_path):
    with _connection(test_db_path) as c:
        c.execute("CREATE TABLE analyses(id TEXT PRIMARY KEY,created_at TEXT NOT NULL,resume_filename TEXT NOT NULL,job_title TEXT NOT NULL DEFAULT '',company TEXT NOT NULL DEFAULT '',overall_score INTEGER,recommendation TEXT NOT NULL DEFAULT '',payload_json TEXT NOT NULL)")
        c.execute("INSERT INTO analyses VALUES(?,?,?,?,?,?,?,?)",("a"*32,"2026-10-01","legacy.pdf","Legacy role","",68,"Shortlist",json.dumps(fake_report())))
    initialize_database(test_db_path)
    initialize_database(test_db_path)
    with _connection(test_db_path) as c:
        row=c.execute("SELECT * FROM analyses").fetchone()
        assert row["job_title"] == "Legacy role"
        assert row["user_id"] is None
        assert c.execute("PRAGMA foreign_key_check").fetchall() == []
        assert c.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 2
    assert get_analysis(test_db_path,"a"*32,1) is None


def test_usage_ledger_survives_report_deletion(test_db_path,monkeypatch):
    client,db,_=setup_app(test_db_path,monkeypatch)
    aid=submit(client).headers["Location"].split("/")[-1]
    client.post(f"/history/{aid}/delete",data={"csrf_token":token(client),"confirmed":"yes"})
    with _connection(db) as c:
        assert c.execute("SELECT analysis_id FROM usage_records").fetchone()[0] is None
        assert c.execute("SELECT COUNT(*) FROM analysis_requirements").fetchone()[0] == 0
    assert current_user(db)["analyses_used"] == 1


def test_completion_rolls_back_all_rows_on_database_failure(test_db_path,monkeypatch):
    client,db,_=setup_app(test_db_path,monkeypatch)
    with _connection(db) as c:
        c.execute("CREATE TRIGGER fail_usage BEFORE INSERT ON usage_records BEGIN SELECT RAISE(ABORT,'forced accounting failure'); END")
    result=submit(client)
    assert result.status_code == 503
    assert current_user(db)["analyses_used"] == 0
    assert usage_summary(db,current_user(db)["id"])["pending"] == 0
    with _connection(db) as c:
        assert c.execute("SELECT COUNT(*) FROM analyses").fetchone()[0] == 0
        assert c.execute("SELECT COUNT(*) FROM analysis_requirements").fetchone()[0] == 0


def test_pdf_empty_encrypted_sparse_and_excessive_pages(test_db_path):
    path=test_db_path.with_suffix('.pdf')
    try:
        for mode in ("empty","encrypted","sparse","many"):
            with pymupdf.open() as d:
                page=d.new_page()
                if mode=="sparse":page.insert_text((72,72),"Hello")
                if mode=="encrypted":
                    page.insert_text((72,72),"A complete private resume example with enough text to parse safely.")
                    path.write_bytes(d.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256,owner_pw="owner",user_pw="locked"))
                else:
                    if mode=="many":
                        for _ in range(30):d.new_page()
                    path.write_bytes(d.tobytes())
            with pytest.raises(ResumeParseError):extract_pdf_text(path)
    finally:
        path.unlink(missing_ok=True)


def test_network_errors_have_bounded_retry(monkeypatch):
    calls=_install_client(monkeypatch,lambda **_:(_ for _ in ()).throw(httpx.ConnectError("private network detail")))
    delays=[]
    monkeypatch.setattr(gemini_utils.time,"sleep",delays.append)
    with pytest.raises(gemini_utils.GeminiTemporarilyUnavailable):gemini_utils.generate_json_analysis("prompt",SCHEMA)
    assert len(calls)==gemini_utils.MAX_ATTEMPTS
    assert delays==[1,2]


def test_schema_rejects_invalid_enums_and_excessive_responses():
    with pytest.raises(gemini_utils.GeminiResponseError):gemini_utils._validate_schema("Made up",{"type":"string","enum":["Required","Preferred"]})
    with pytest.raises(gemini_utils.GeminiResponseError):gemini_utils._validate_schema(["x"]*101,{"type":"array","items":{"type":"string"}})
    with pytest.raises(gemini_utils.GeminiResponseError):gemini_utils._parse_json_response('{"score":NaN}')


def test_empty_and_incomplete_primary_results_never_become_a_report(monkeypatch):
    for response in ({}, {"requirements": []}):
        monkeypatch.setattr(analysis_service,"analyze_job_fit",lambda *_:{"success":True,"analysis":response})
        with pytest.raises(AnalysisFailure,match="response"):run_analysis("resume text", "job description")


def test_health_database_failure_and_no_secrets(test_db_path,monkeypatch):
    client,db,_=setup_app(test_db_path,monkeypatch)
    assert client.get("/health").json=={"status":"ok"}
    content=client.get("/profile").get_data(as_text=True)
    assert current_user(db)["password_hash"] not in content
    assert app_module.app.secret_key not in content
    assert 'GEMINI_API_KEY=' not in content
    response=client.get("/dashboard")
    assert response.headers['Cache-Control']=='no-store'
    assert response.headers['X-Content-Type-Options']=='nosniff'
    assert "frame-ancestors 'none'" in response.headers['Content-Security-Policy']
    monkeypatch.setitem(app_module.app.config,"DATABASE",str(db.parent))
    result=client.get("/health")
    assert result.status_code == 503
    assert b"Traceback" not in result.data


def test_admin_bootstrap_requires_explicit_valid_credentials(test_db_path,monkeypatch):
    _,db,_=setup_app(test_db_path,monkeypatch)
    runner=app_module.app.test_cli_runner()
    monkeypatch.setenv('ADMIN_EMAIL','bootstrap@example.test')
    monkeypatch.setenv('ADMIN_PASSWORD','short')
    assert runner.invoke(args=['init-admin']).exit_code != 0
    password='Explicit-bootstrap-passphrase'
    monkeypatch.setenv('ADMIN_PASSWORD',password)
    result=runner.invoke(args=['init-admin'])
    assert result.exit_code == 0
    assert password not in result.output
    assert runner.invoke(args=['init-admin']).exit_code != 0


def test_request_body_limit_does_not_reparse_rejected_body(test_db_path,monkeypatch):
    client,_,_=setup_app(test_db_path,monkeypatch)
    result=client.post('/upload',data={"csrf_token":token(client),"resume":(BytesIO(b'%PDF-1.4\n'+b'x'*(11*1024*1024)),"large.pdf"),"job_description":"A complete job description."},content_type='multipart/form-data')
    assert result.status_code == 413
    assert b"Upload too large" in result.data
    assert b"Traceback" not in result.data
