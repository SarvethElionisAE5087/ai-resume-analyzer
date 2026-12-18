"""Metadata-only administrative queries and audited, transactional mutations."""
from datetime import datetime, timedelta, timezone
from models.analysis import _connection
from models.accounts import now_utc

PUBLIC_USER_FIELDS = "id,name,email,plan,role,analyses_used,created_at,last_login,is_active"


def audit(connection, actor_id, action, target, detail=""):
    connection.execute("INSERT INTO audit_events(actor_id,action,target,detail,created_at) VALUES(?,?,?,?,?)", (actor_id, action, str(target), detail, now_utc()))


def require_actor(connection, actor_id):
    actor = connection.execute("SELECT role,is_active FROM users WHERE id=?", (actor_id,)).fetchone()
    if not actor or actor["role"] != "admin" or not actor["is_active"]:
        raise ValueError("Administrator access is no longer active.")


def user_action(db_path, actor_id, user_id, action, value=""):
    allowed = {"plan": ("plan", {"free", "premium"}), "role": ("role", {"user", "admin"}), "active": ("is_active", {"0", "1"})}
    if action != "delete" and (action not in allowed or value not in allowed[action][1]):
        raise ValueError("Choose a valid account action.")
    with _connection(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        require_actor(connection, actor_id)
        user = connection.execute("SELECT role,is_active FROM users WHERE id=?", (user_id,)).fetchone()
        if not user:
            raise ValueError("This account no longer exists.")
        removes_admin = action == "delete" or (action == "active" and value == "0") or (action == "role" and value == "user")
        if removes_admin and actor_id == user_id:
            raise ValueError("Ask another administrator to change or remove your own administrative access.")
        if removes_admin and user["role"] == "admin" and user["is_active"]:
            count = connection.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND is_active=1").fetchone()[0]
            if count <= 1:
                raise ValueError("The last active administrator cannot be removed or disabled.")
        if action == "plan" and value == "premium":
            enabled = connection.execute("SELECT value FROM app_settings WHERE key='premium_enabled'").fetchone()[0]
            if enabled != "1":
                raise ValueError("Enable manual premium access in settings first. No payment is collected.")
        if action == "delete":
            connection.execute("DELETE FROM users WHERE id=?", (user_id,))
        else:
            connection.execute(f"UPDATE users SET {allowed[action][0]}=? WHERE id=?", (value,user_id))
            if action in {"role", "active"}:
                connection.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
        if action == "active" and value == "0":
            connection.execute("UPDATE analysis_attempts SET status='failed',error_code='account_disabled' WHERE user_id=? AND status='reserved'", (user_id,))
        audit(connection, actor_id, "user." + action, user_id, value)


def delete_report(db_path, actor_id, analysis_id):
    with _connection(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        require_actor(connection, actor_id)
        removed = connection.execute("DELETE FROM analyses WHERE id=?", (analysis_id,)).rowcount
        if removed:
            audit(connection, actor_id, "analysis.delete", analysis_id)
        return bool(removed)


def save_settings(db_path, actor_id, values):
    limit = int(values.get("free_analysis_limit", "2"))
    if not 0 <= limit <= 1000:
        raise ValueError("The free limit must be between 0 and 1,000.")
    settings = {"free_analysis_limit": str(limit)}
    settings.update({key: "1" if values.get(key) == "1" else "0" for key in ("premium_enabled", "registration_enabled", "maintenance_mode")})
    with _connection(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        require_actor(connection, actor_id)
        for key,value in settings.items():
            connection.execute("UPDATE app_settings SET value=? WHERE key=?", (value,key))
            audit(connection, actor_id, "setting.update", key, value)


def overview(db_path, search="", page=1):
    today = datetime.now(timezone.utc).date()
    since = (today-timedelta(days=13)).isoformat()
    with _connection(db_path) as c:
        stats = dict(c.execute("""SELECT
            (SELECT COUNT(*) FROM users) users,
            (SELECT COUNT(*) FROM users WHERE is_active=1) active,
            (SELECT COUNT(*) FROM users WHERE is_active=0) inactive,
            (SELECT COUNT(*) FROM analyses) analyses,
            (SELECT COUNT(*) FROM analyses WHERE substr(created_at,1,10)=?) today,
            (SELECT ROUND(AVG(overall_score)) FROM analyses) average,
            (SELECT COUNT(*) FROM users WHERE plan='free') free_users,
            (SELECT COUNT(*) FROM users WHERE plan='premium') premium_users""", (today.isoformat(),)).fetchone())
        query = "%" + search + "%"
        total = c.execute("SELECT COUNT(*) FROM users WHERE name LIKE ? OR email LIKE ?", (query,query)).fetchone()[0]
        users = [dict(row) for row in c.execute(f"SELECT {PUBLIC_USER_FIELDS} FROM users WHERE name LIKE ? OR email LIKE ? ORDER BY created_at DESC,id DESC LIMIT 20 OFFSET ?", (query,query,(page-1)*20))]
        analyses = [dict(row) for row in c.execute("SELECT a.id,a.user_id,a.job_title,a.company,a.overall_score,a.recommendation,a.created_at,u.name FROM analyses a LEFT JOIN users u ON u.id=a.user_id ORDER BY a.created_at DESC LIMIT 30")]
        events = [dict(row) for row in c.execute("SELECT e.*,u.name actor FROM audit_events e LEFT JOIN users u ON u.id=e.actor_id ORDER BY e.id DESC LIMIT 30")]
        daily = {row["day"]: dict(row) for row in c.execute("SELECT substr(created_at,1,10) day,COUNT(*) count,ROUND(AVG(overall_score)) average FROM analyses WHERE created_at>=? GROUP BY day", (since,))}
        registered = {row["day"]: row["count"] for row in c.execute("SELECT substr(created_at,1,10) day,COUNT(*) count FROM users WHERE created_at>=? GROUP BY day", (since,))}
        plans = {row["plan"]: row["count"] for row in c.execute("SELECT plan,COUNT(*) count FROM analysis_attempts WHERE status='completed' GROUP BY plan")}
        failures = [dict(row) for row in c.execute("SELECT error_code,COUNT(*) count FROM analysis_attempts WHERE status='failed' AND created_at>=? GROUP BY error_code", (since,))]
    chart = []
    for index in range(14):
        day = (today-timedelta(days=13-index)).isoformat()
        chart.append({"day": day, "count": daily.get(day,{}).get("count",0), "average": daily.get(day,{}).get("average"), "registrations": registered.get(day,0)})
    return dict(stats=stats, users=users, total_users=total, analyses=analyses, events=events, chart=chart, plan_usage=plans, failures=failures)


def user_detail(db_path, user_id):
    with _connection(db_path) as c:
        user = c.execute(f"SELECT {PUBLIC_USER_FIELDS} FROM users WHERE id=?", (user_id,)).fetchone()
        reports = c.execute("SELECT id,job_title,company,overall_score,recommendation,created_at FROM analyses WHERE user_id=? ORDER BY created_at DESC LIMIT 50", (user_id,)).fetchall()
    return dict(user) if user else None, [dict(r) for r in reports]
