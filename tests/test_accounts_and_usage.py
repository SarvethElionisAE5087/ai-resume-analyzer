"""Account and transaction boundaries, with real SQLite and mocked Gemini only."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import re
import time
import uuid

import pytest
from werkzeug.security import generate_password_hash
import app as app_module
from models.accounts import create_user, find_user_by_email, get_user, set_setting, usage_summary
from models.analysis import _connection, get_analysis, initialize_database, reserve_analysis_slot, release_analysis_slot, save_analysis
from models.administration import user_action
from services.analysis_service import AnalysisFailure
from tests.test_routes import setup_app, token, register, submit, fake_report, make_pdf


def login(client, email="test@example.com", password="A-private-test-passphrase", next_url=""):
    return client.post("/login", data={"csrf_token":token(client,"/login"),"email":email,"password":password,"next":next_url})


def logout(client):
    return client.post("/logout",data={"csrf_token":token(client)})


def current_user(db):
    return find_user_by_email(db,"test@example.com")


def test_authentication_validation_and_logout(test_db_path,monkeypatch):
    client,db,_ = setup_app(test_db_path,monkeypatch)
    user = current_user(db)
    assert user["password_hash"].startswith("scrypt:")
    assert user["password_hash"] != "A-private-test-passphrase"
    assert client.get("/dashboard").status_code == 200
    assert logout(client).status_code == 303
    assert client.get("/dashboard").status_code == 302
    assert register(client).status_code == 400
    assert login(client,password="wrong-password").status_code == 400
    assert login(client,next_url="https://evil.example/path").headers["Location"] == "/dashboard"
    assert client.get("/logout").status_code == 405
    assert get_user(db,user["id"])["last_login"]


@pytest.mark.parametrize("name,email,password",[("X","valid@example.com","long-passphrase"),("Valid Name","bad-email","long-passphrase"),("Valid Name","valid@example.com","short")])
def test_invalid_registration(test_db_path,monkeypatch,name,email,password):
    client,_,_ = setup_app(test_db_path,monkeypatch)
    logout(client)
    response = client.post("/register",data={"csrf_token":token(client,"/register"),"name":name,"email":email,"password":password})
    assert response.status_code == 400


def test_csrf_and_private_routes(test_db_path,monkeypatch):
    client,_,_ = setup_app(test_db_path,monkeypatch)
    assert client.post("/logout").status_code == 400
    assert client.post("/profile",data={"csrf_token":"invalid"}).status_code == 400
    assert client.get("/admin").status_code == 403
    assert client.post("/admin/settings",data={"csrf_token":token(client)}).status_code == 403
    logout(client)
    for route in ("/dashboard","/analyze","/history","/profile","/admin","/compare","/settings","/analysis/"+"a"*32):
        assert client.get(route).status_code == 302


def test_two_successes_third_blocked_and_deletion_does_not_refund(test_db_path,monkeypatch):
    client,db,_ = setup_app(test_db_path,monkeypatch)
    first = submit(client,title="First role")
    second = submit(client,title="Second role")
    assert first.status_code == second.status_code == 303
    assert current_user(db)["analyses_used"] == 2
    assert submit(client,title="Third role").status_code == 403
    assert b"Your free analyses are complete" in submit(client,title="Third role").data
    aid=first.headers["Location"].split("/")[-1]
    assert client.post(f"/history/{aid}/delete",data={"csrf_token":token(client),"confirmed":"yes"}).status_code == 302
    logout(client)
    login(client)
    assert submit(client,title="Fourth role").status_code == 403
    assert current_user(db)["analyses_used"] == 2


@pytest.mark.parametrize("code,status",[("quota_exceeded",429),("temporarily_unavailable",503),("timeout",504),("invalid_response",502),("api_key_missing",503),("analysis_failed",502)])
def test_ai_failures_release_capacity(test_db_path,monkeypatch,code,status):
    client,db,_ = setup_app(test_db_path,monkeypatch)
    def fail(*_):
        raise AnalysisFailure("private error must not be shown",code)
    monkeypatch.setattr(app_module,"run_analysis",fail)
    result=submit(client)
    assert result.status_code == status
    assert b"private error" not in result.data
    assert current_user(db)["analyses_used"] == 0
    assert usage_summary(db,current_user(db)["id"])["pending"] == 0
    monkeypatch.setattr(app_module,"run_analysis",lambda *_:fake_report())
    assert submit(client).status_code == 303


def test_duplicate_input_and_replayed_form_charge_once(test_db_path,monkeypatch):
    client,db,_=setup_app(test_db_path,monkeypatch)
    calls=[]
    monkeypatch.setattr(app_module,"run_analysis",lambda *_:calls.append(1) or fake_report())
    html=client.get("/analyze").get_data(as_text=True)
    submission=re.search(r'name="submission_token" value="([^"]+)"',html).group(1)
    first=submit(client,submission_token=submission)
    assert submit(client,submission_token=submission).headers["Location"] == first.headers["Location"]
    assert submit(client).headers["Location"] == first.headers["Location"]
    assert submit(client,title="Changed role",submission_token=submission).status_code == 409
    assert calls == [1]
    assert current_user(db)["analyses_used"] == 1


def test_user_ownership_including_comparison_and_exports(test_db_path,monkeypatch):
    first,db,_=setup_app(test_db_path,monkeypatch)
    path=submit(first).headers["Location"]
    aid=path.split("/")[-1]
    second=app_module.app.test_client()
    register(second,"other@example.com","Other Member")
    for suffix in ("","/requirements","/skills","/projects","/gaps","/action-plan","/resume-quality","/evidence-map","/print","/pdf"):
        assert second.get(path+suffix).status_code == 404
    own=submit(second,title="Other role").headers["Location"].split("/")[-1]
    assert second.get(f"/compare?previous_id={aid}&current_id={own}").status_code == 404
    assert second.post(f"/history/{aid}/delete",data={"csrf_token":token(second),"confirmed":"yes"}).status_code == 404
    assert first.get(path).status_code == 200
    assert b"Python Backend Developer" not in second.get("/history").data


def test_profile_changes_and_session_revocation(test_db_path,monkeypatch):
    client,db,_=setup_app(test_db_path,monkeypatch)
    other=app_module.app.test_client()
    login(other)
    assert client.post("/profile",data={"csrf_token":token(client),"name":"Updated Name","email":"new@example.com"}).status_code == 400
    response=client.post("/profile",data={"csrf_token":token(client),"name":"Updated Name","email":"new@example.com","current_password":"A-private-test-passphrase","password":"An-updated-long-passphrase"})
    assert response.status_code == 303
    assert other.get("/dashboard").status_code == 302
    assert b"Updated Name" in client.get("/profile").data
    assert find_user_by_email(db,"new@example.com")


def test_admin_actions_settings_and_disabled_account(test_db_path,monkeypatch):
    member,db,_=setup_app(test_db_path,monkeypatch)
    admin_id=create_user(db,"Administrator","admin@example.com",generate_password_hash("A-private-test-passphrase"),role="admin")
    administrator=app_module.app.test_client();login(administrator,"admin@example.com")
    assert administrator.get("/admin").status_code == 200
    uid=current_user(db)["id"]
    assert administrator.get(f"/admin/users/{uid}").status_code == 200
    csrf=token(administrator)
    assert administrator.post("/admin/settings",data={"csrf_token":csrf,"free_analysis_limit":"2","premium_enabled":"1","registration_enabled":"1"}).status_code == 303
    for action,value in (("plan","premium"),("role","user"),("active","0")):
        result=administrator.post(f"/admin/users/{uid}",data={"csrf_token":csrf,"action":action,"value":value,"confirmed":"yes"})
        assert result.status_code == 303
    assert member.get("/dashboard").status_code == 302
    assert login(member).status_code == 400
    with pytest.raises(ValueError):
        user_action(db,admin_id,admin_id,"delete")
    user_action(db,admin_id,uid,"active","1")
    assert login(member).status_code == 303
    for title in ("One","Two","Three"):
        assert submit(member,title=title).status_code == 303
    user_action(db,admin_id,uid,"delete")
    assert get_user(db,uid) is None
    with _connection(db) as c:
        assert c.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0]>=8
        assert c.execute("SELECT COUNT(*) FROM analyses WHERE user_id=?",(uid,)).fetchone()[0] == 0


def test_concurrent_reservations_and_fenced_completion(test_db_path):
    initialize_database(test_db_path)
    uid=create_user(test_db_path,"Concurrent Member","parallel@example.com",generate_password_hash("A-long-passphrase"))
    def reserve(index):
        return str(index),reserve_analysis_slot(test_db_path,uid,str(index),f"input-{index}")
    with ThreadPoolExecutor(max_workers=8) as pool:
        results=list(pool.map(reserve,range(8)))
    allowed=[(t,r) for t,r in results if r["allowed"]]
    assert len(allowed) == 2
    key,reservation=allowed[0]
    save_analysis(test_db_path,uuid.uuid4().hex,fake_report(),uid,key,reservation["lease_id"])
    with pytest.raises(ValueError):
        save_analysis(test_db_path,uuid.uuid4().hex,fake_report(),uid,key,reservation["lease_id"])
    failed,active=allowed[1]
    release_analysis_slot(test_db_path,failed,active["lease_id"])
    retry=reserve_analysis_slot(test_db_path,uid,failed,f"input-{failed}")
    assert retry["allowed"]
    release_analysis_slot(test_db_path,failed,active["lease_id"])
    with pytest.raises(ValueError):
        save_analysis(test_db_path,uuid.uuid4().hex,fake_report(),uid,failed,active["lease_id"])
    save_analysis(test_db_path,uuid.uuid4().hex,fake_report(),uid,failed,retry["lease_id"])
    assert get_user(test_db_path,uid)["analyses_used"] == 2


def test_expired_reservation_does_not_block_or_complete(test_db_path,monkeypatch):
    _,db,_=setup_app(test_db_path,monkeypatch)
    uid=current_user(db)["id"]
    old=reserve_analysis_slot(db,uid,"expired","fingerprint",ttl=-1)
    new=reserve_analysis_slot(db,uid,"expired","fingerprint")
    assert new["allowed"]
    with pytest.raises(ValueError):
        save_analysis(db,uuid.uuid4().hex,fake_report(),uid,"expired",old["lease_id"])


def test_rate_limit_registration_switch_and_maintenance(test_db_path,monkeypatch):
    client,db,_=setup_app(test_db_path,monkeypatch)
    logout(client)
    monkeypatch.setitem(app_module.app.config,"AUTH_RATE_LIMIT",2)
    assert login(client,password="incorrect").status_code == 400
    assert login(client,password="incorrect").status_code == 400
    assert login(client,password="incorrect").status_code == 429
    set_setting(db,"registration_enabled","0")
    assert client.get("/register").status_code == 403
    set_setting(db,"maintenance_mode","1")
    assert client.get("/").status_code == 503
    assert client.get("/health").status_code == 200


def test_upload_validation_and_temporary_cleanup(test_db_path,monkeypatch):
    client,db,uploads=setup_app(test_db_path,monkeypatch)
    before={p.name for p in uploads.iterdir()}
    for body,name,jd,status in ((b"not a PDF at all","resume.pdf","Python",400),(make_pdf(),"resume.exe","Python",400),(make_pdf(),"resume.pdf","",400),(b"%PDF-1.4\n"+b"x"*(10*1024*1024),"large.pdf","Python",413)):
        result=client.post("/upload",data={"csrf_token":token(client),"resume":(BytesIO(body),name),"job_description":jd},content_type="multipart/form-data")
        assert result.status_code == status
        assert b"Traceback" not in result.data
    assert {p.name for p in uploads.iterdir()} == before
    assert current_user(db)["analyses_used"] == 0


def test_all_screens_assets_and_sparse_report(test_db_path,monkeypatch):
    client,_,_=setup_app(test_db_path,monkeypatch)
    for path in ("/","/analyze","/dashboard","/history","/profile","/compare","/settings","/health","/static/css/product.css","/static/js/product.js"):
        assert client.get(path).status_code == 200
    monkeypatch.setattr(app_module,"run_analysis",lambda *_:{"match":{"overall_fit":{"score":None}},"quality":{}})
    path=submit(client).headers["Location"]
    for suffix in ("","/requirements","/skills","/projects","/gaps","/action-plan","/resume-quality","/evidence-map","/print","/pdf"):
        response=client.get(path+suffix)
        assert response.status_code == 200,(suffix,response.data[:200])
    assert client.get(path+"/pdf").data.startswith(b"%PDF-")


def test_signed_submission_and_session_replay(test_db_path,monkeypatch):
    client,db,_=setup_app(test_db_path,monkeypatch)
    assert submit(client,submission_token="forged-token").status_code == 400
    cookie=client.get_cookie("astra_session").value
    logout(client)
    stolen=app_module.app.test_client()
    stolen.set_cookie("astra_session",cookie)
    assert stolen.get("/dashboard").status_code == 302
    assert current_user(db)["analyses_used"] == 0
