"""COSEAT domain services.

All mutating operations receive a connection already inside BEGIN IMMEDIATE.
No service starts external Harness processes or calls model/provider APIs.
"""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import secrets
from uuid import uuid4

from .security import digest, issue_token


DEFAULT_MEMBER_SCOPES = (
    "workspace:read",
    "goal:read",
    "goal:participate",
    "message:read",
    "message:write",
    "inbox:read",
    "obligation:respond",
    "harness:register",
    "checkpoint:write",
    "context:read",
    "events:read",
    "authorization:propose",
)
ALLOWED_SCOPES = frozenset(
    DEFAULT_MEMBER_SCOPES
    + (
        "workspace:invite",
        "workspace:read",
        "goal:create",
        "goal:manage",
        "authorization:grant",
        "audit:read",
    )
)


class DomainError(Exception):
    def __init__(self, status_code, detail):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def ensure(condition, status_code, detail):
    if not condition:
        raise DomainError(status_code, detail)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def uid():
    return str(uuid4())


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256(value):
    if not isinstance(value, bytes):
        value = str(value).encode("utf-8")
    return hashlib.sha256(value).hexdigest()


def row_dict(row):
    return dict(row) if row is not None else None


def workspace_row(db, workspace_id):
    row = db.execute("SELECT * FROM workspaces WHERE id=?", (workspace_id,)).fetchone()
    ensure(row is not None, 404, "工作区不存在")
    ensure(row["status"] == "active", 409, "工作区已归档")
    return row


def authenticate(db, token):
    ensure(token and len(token) <= 512, 401, "需要有效的身份凭证")
    row = db.execute(
        """
        SELECT p.id,p.kind,p.display_name,p.created_at,p.disabled_at,
               c.id AS credential_id,c.expires_at,c.revoked_at
        FROM credentials c JOIN principals p ON p.id=c.principal_id
        WHERE c.token_hash=?
        """,
        (digest(token),),
    ).fetchone()
    ensure(row is not None, 401, "身份凭证无效")
    ensure(row["revoked_at"] is None, 401, "身份凭证已撤销")
    ensure(row["disabled_at"] is None, 401, "身份已停用")
    ensure(row["expires_at"] is None or row["expires_at"] > now(), 401, "身份凭证已过期")
    return {
        "id": row["id"],
        "kind": row["kind"],
        "display_name": row["display_name"],
        "credential_id": row["credential_id"],
    }


def require_scope(db, actor, workspace_id, scope, goal_id=None):
    workspace = workspace_row(db, workspace_id)
    membership = db.execute(
        "SELECT status FROM memberships WHERE workspace_id=? AND principal_id=?",
        (workspace_id, actor["id"]),
    ).fetchone()
    ensure(membership is not None and membership["status"] == "active", 403, "当前身份不属于此工作区")
    revision = workspace["auth_revision"]
    query = """
        SELECT 1 FROM authorization_grants
        WHERE workspace_id=? AND principal_id=?
          AND scope IN ('*',?)
          AND valid_from_revision<=?
          AND (valid_until_revision IS NULL OR valid_until_revision>?)
          AND (
            (resource_type='workspace' AND resource_id=?)
    """
    params = [workspace_id, actor["id"], scope, revision, revision, workspace_id]
    if goal_id is not None:
        query += " OR (resource_type='goal' AND resource_id=?)"
        params.append(goal_id)
    query += ") LIMIT 1"
    grant = db.execute(query, params).fetchone()
    ensure(grant is not None, 403, f"缺少权限范围：{scope}")
    return workspace


def append_event(db, workspace_id, event_type, entity_type, entity_id, actor_id, payload=None):
    previous = db.execute(
        "SELECT event_hash FROM events WHERE workspace_id=? ORDER BY seq DESC LIMIT 1",
        (workspace_id,),
    ).fetchone()
    previous_hash = previous["event_hash"] if previous else None
    created_at = now()
    body = {
        "workspace_id": workspace_id,
        "event_type": event_type,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "actor_id": actor_id,
        "payload": payload or {},
        "created_at": created_at,
        "previous_hash": previous_hash,
    }
    event_hash = sha256(canonical_json(body))
    cursor = db.execute(
        """
        INSERT INTO events(
            workspace_id,event_type,entity_type,entity_id,actor_id,
            payload_json,created_at,previous_hash,event_hash
        ) VALUES(?,?,?,?,?,?,?,?,?)
        """,
        (
            workspace_id,
            event_type,
            entity_type,
            entity_id,
            actor_id,
            canonical_json(payload or {}),
            created_at,
            previous_hash,
            event_hash,
        ),
    )
    seq = int(cursor.lastrowid)
    outbox_payload = {"seq": seq, "type": event_type, "entity_type": entity_type, "entity_id": entity_id}
    db.execute(
        """
        INSERT INTO outbox(workspace_id,event_seq,channel,payload_json,created_at,available_at)
        VALUES(?,?,'pull',?,?,?)
        """,
        (workspace_id, seq, canonical_json(outbox_payload), created_at, created_at),
    )
    return seq


def _new_auth_revision(db, workspace_id, actor_id, change):
    workspace = workspace_row(db, workspace_id)
    revision = int(workspace["auth_revision"]) + 1
    previous = db.execute(
        "SELECT revision_hash FROM authorization_revisions WHERE workspace_id=? ORDER BY revision DESC LIMIT 1",
        (workspace_id,),
    ).fetchone()
    previous_hash = previous["revision_hash"] if previous else None
    created_at = now()
    policy = {"change": change, "revision": revision, "created_at": created_at}
    revision_hash = sha256(canonical_json({"previous_hash": previous_hash, "policy": policy}))
    db.execute(
        """
        INSERT INTO authorization_revisions(
            workspace_id,revision,actor_id,policy_json,previous_hash,revision_hash,created_at
        ) VALUES(?,?,?,?,?,?,?)
        """,
        (workspace_id, revision, actor_id, canonical_json(policy), previous_hash, revision_hash, created_at),
    )
    db.execute("UPDATE workspaces SET auth_revision=? WHERE id=?", (revision, workspace_id))
    return revision


def _insert_grant(db, workspace_id, principal_id, scope, actor_id, revision, resource_type="workspace", resource_id=None):
    db.execute(
        """
        INSERT INTO authorization_grants(
            id,workspace_id,principal_id,scope,resource_type,resource_id,
            valid_from_revision,valid_until_revision,granted_by,created_at
        ) VALUES(?,?,?,?,?,?,?,NULL,?,?)
        """,
        (uid(), workspace_id, principal_id, scope, resource_type, resource_id or workspace_id,
         revision, actor_id, now()),
    )


def _create_workspace(db, principal_id, name):
    workspace_id = uid()
    created_at = now()
    db.execute(
        "INSERT INTO workspaces(id,name,created_by,created_at,auth_revision) VALUES(?,?,?,?,0)",
        (workspace_id, name.strip(), principal_id, created_at),
    )
    db.execute(
        "INSERT INTO memberships(id,workspace_id,principal_id,role,status,joined_at) VALUES(?,?,?,'owner','active',?)",
        (uid(), workspace_id, principal_id, created_at),
    )
    revision = _new_auth_revision(
        db, workspace_id, principal_id, {"type": "workspace_created", "principal_id": principal_id}
    )
    _insert_grant(db, workspace_id, principal_id, "*", principal_id, revision)
    append_event(db, workspace_id, "workspace.created", "workspace", workspace_id, principal_id)
    return {"id": workspace_id, "name": name.strip(), "created_at": created_at, "auth_revision": revision}


def setup_owner(db, display_name, workspace_name, client_token=None):
    count = db.execute("SELECT COUNT(*) FROM principals").fetchone()[0]
    ensure(count == 0, 409, "首次初始化已完成；请通过工作区邀请加入")
    token = client_token or issue_token()
    principal_id = uid()
    created_at = now()
    db.execute(
        "INSERT INTO principals(id,kind,display_name,created_at) VALUES(?,'human',?,?)",
        (principal_id, display_name.strip(), created_at),
    )
    db.execute(
        "INSERT INTO credentials(id,principal_id,token_hash,label,created_at) VALUES(?,?,?,?,?)",
        (uid(), principal_id, digest(token), "owner", created_at),
    )
    workspace = _create_workspace(db, principal_id, workspace_name)
    return {
        "token": token,
        "principal": {"id": principal_id, "kind": "human", "display_name": display_name.strip()},
        "workspace": workspace,
    }


def create_workspace(db, actor, name):
    return _create_workspace(db, actor["id"], name)


def create_invite(db, actor, workspace_id, kind, role, scopes, expires_hours=24):
    require_scope(db, actor, workspace_id, "workspace:invite")
    ensure(kind in ("human", "agent"), 422, "身份类型无效")
    ensure(role in ("coordinator", "member", "observer"), 422, "成员角色无效")
    ensure(0 < expires_hours <= 168, 422, "邀请有效期必须在 1 到 168 小时之间")
    clean_scopes = sorted(set(scopes or DEFAULT_MEMBER_SCOPES))
    ensure(bool(clean_scopes), 422, "至少需要一个权限范围")
    ensure(all(scope in ALLOWED_SCOPES for scope in clean_scopes), 422, "邀请包含未知权限范围")
    ensure("*" not in clean_scopes and "authorization:grant" not in clean_scopes, 403, "不能通过邀请授予最高授权")
    # An invite must never grant authority the inviter does not possess.
    for scope in clean_scopes:
        require_scope(db, actor, workspace_id, scope)
    code = issue_token()
    created_at = now()
    expires_at = (datetime.now(timezone.utc) + timedelta(hours=expires_hours)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    invite_id = uid()
    db.execute(
        """
        INSERT INTO invites(id,workspace_id,kind,role,scopes_json,code_hash,expires_at,created_by,created_at)
        VALUES(?,?,?,?,?,?,?,?,?)
        """,
        (invite_id, workspace_id, kind, role, canonical_json(clean_scopes), digest(code), expires_at, actor["id"], created_at),
    )
    append_event(db, workspace_id, "invite.created", "invite", invite_id, actor["id"], {"kind": kind, "role": role})
    return {"id": invite_id, "code": code, "kind": kind, "role": role, "scopes": clean_scopes, "expires_at": expires_at}


def accept_invite(db, code, display_name=None, kind=None, client_token=None, existing_token=None):
    row = db.execute("SELECT * FROM invites WHERE code_hash=?", (digest(code),)).fetchone()
    ensure(row is not None and row["used_at"] is None and row["expires_at"] > now(), 403, "邀请无效、过期或已使用")
    workspace_id = row["workspace_id"]
    workspace_row(db, workspace_id)
    inviter = db.execute(
        "SELECT id,kind,disabled_at FROM principals WHERE id=?", (row["created_by"],)
    ).fetchone()
    ensure(inviter is not None and inviter["disabled_at"] is None, 403, "邀请发起人已停用")
    # A pending invite must not preserve authority after it has been revoked.
    require_scope(db, inviter, workspace_id, "workspace:invite")
    scopes = json.loads(row["scopes_json"])
    ensure(all(scope in ALLOWED_SCOPES and scope != "authorization:grant" for scope in scopes),
           403, "邀请权限已失效")
    for scope in scopes:
        require_scope(db, inviter, workspace_id, scope)
    new_token = None
    if existing_token:
        actor = authenticate(db, existing_token)
        principal_id = actor["id"]
        ensure(actor["kind"] == row["kind"], 403, "身份类型与邀请不符")
    else:
        ensure(display_name and kind in ("human", "agent"), 422, "新身份需要名称和身份类型")
        ensure(kind == row["kind"], 403, "身份类型与邀请不符")
        new_token = client_token or issue_token()
        principal_id = uid()
        created_at = now()
        db.execute(
            "INSERT INTO principals(id,kind,display_name,created_at) VALUES(?,?,?,?)",
            (principal_id, kind, display_name.strip(), created_at),
        )
        db.execute(
            "INSERT INTO credentials(id,principal_id,token_hash,label,created_at) VALUES(?,?,?,?,?)",
            (uid(), principal_id, digest(new_token), "default", created_at),
        )
    existing = db.execute(
        "SELECT status FROM memberships WHERE workspace_id=? AND principal_id=?",
        (workspace_id, principal_id),
    ).fetchone()
    ensure(existing is None, 409, "该身份已经加入此工作区")
    joined_at = now()
    db.execute(
        "INSERT INTO memberships(id,workspace_id,principal_id,role,status,joined_at) VALUES(?,?,?,?, 'active',?)",
        (uid(), workspace_id, principal_id, row["role"], joined_at),
    )
    revision = _new_auth_revision(
        db, workspace_id, row["created_by"],
        {"type": "membership_created", "principal_id": principal_id, "scopes": scopes},
    )
    for scope in scopes:
        _insert_grant(db, workspace_id, principal_id, scope, row["created_by"], revision)
    db.execute("UPDATE invites SET used_at=? WHERE id=?", (joined_at, row["id"]))
    append_event(db, workspace_id, "membership.created", "membership", principal_id, principal_id,
                 {"role": row["role"], "auth_revision": revision})
    principal = db.execute(
        "SELECT id,kind,display_name,created_at FROM principals WHERE id=?", (principal_id,)
    ).fetchone()
    return {"token": new_token, "principal": row_dict(principal), "workspace_id": workspace_id, "role": row["role"], "auth_revision": revision}


def register_harness(db, actor, harness_name, harness_version="", adapter="http", capabilities=None, native_goal_mode="self_managed"):
    ensure(actor["kind"] == "agent", 403, "只有 agent 身份可以注册 Harness")
    ensure(native_goal_mode in ("self_managed", "unsupported", "unknown"), 422, "native_goal_mode 无效")
    capabilities = sorted(set(capabilities or []))
    ensure(len(capabilities) <= 64 and all(isinstance(item, str) and 0 < len(item) <= 80 for item in capabilities), 422, "能力列表无效")
    existing = db.execute(
        "SELECT id FROM harness_registrations WHERE principal_id=? AND harness_name=?",
        (actor["id"], harness_name.strip()),
    ).fetchone()
    timestamp = now()
    if existing:
        harness_id = existing["id"]
        db.execute(
            """
            UPDATE harness_registrations SET harness_version=?,adapter=?,capabilities_json=?,
                native_goal_mode=?,last_seen_at=?,disabled_at=NULL WHERE id=?
            """,
            (harness_version, adapter, canonical_json(capabilities), native_goal_mode, timestamp, harness_id),
        )
    else:
        harness_id = uid()
        db.execute(
            """
            INSERT INTO harness_registrations(
                id,principal_id,harness_name,harness_version,adapter,capabilities_json,
                native_goal_mode,created_at,last_seen_at
            ) VALUES(?,?,?,?,?,?,?,?,?)
            """,
            (harness_id, actor["id"], harness_name.strip(), harness_version, adapter,
             canonical_json(capabilities), native_goal_mode, timestamp, timestamp),
        )
    return {
        "id": harness_id, "principal_id": actor["id"], "harness_name": harness_name.strip(),
        "harness_version": harness_version, "adapter": adapter, "capabilities": capabilities,
        "native_goal_mode": native_goal_mode, "last_seen_at": timestamp,
    }


def create_goal(db, actor, workspace_id, title, description="", response_policy="all_required"):
    require_scope(db, actor, workspace_id, "goal:create")
    ensure(response_policy in ("all_required", "explicit_targets"), 422, "响应策略无效")
    timestamp = now()
    goal_id = uid()
    db.execute(
        """
        INSERT INTO goals(
            id,workspace_id,title,description,state,version,owner_id,response_policy,
            native_goal_policy,created_at,updated_at
        ) VALUES(?,?,?,?, 'active',1,?,?,'harness_owned',?,?)
        """,
        (goal_id, workspace_id, title.strip(), description.strip(), actor["id"], response_policy, timestamp, timestamp),
    )
    db.execute(
        """
        INSERT INTO goal_participants(
            id,goal_id,principal_id,harness_id,role,response_mode,status,joined_at
        ) VALUES(?,?,?,NULL,'coordinator','optional','active',?)
        """,
        (uid(), goal_id, actor["id"], timestamp),
    )
    append_event(db, workspace_id, "goal.created", "goal", goal_id, actor["id"],
                 {"version": 1, "response_policy": response_policy})
    return goal(db, actor, goal_id)


def goal(db, actor, goal_id):
    row = db.execute("SELECT * FROM goals WHERE id=?", (goal_id,)).fetchone()
    ensure(row is not None, 404, "持久目标不存在")
    require_scope(db, actor, row["workspace_id"], "goal:read", goal_id)
    participants = [
        dict(r) for r in db.execute(
            """
            SELECT gp.principal_id,gp.harness_id,gp.role,gp.response_mode,gp.status,
                   p.kind,p.display_name,h.harness_name
            FROM goal_participants gp
            JOIN principals p ON p.id=gp.principal_id
            LEFT JOIN harness_registrations h ON h.id=gp.harness_id
            WHERE gp.goal_id=? ORDER BY gp.joined_at,gp.id
            """,
            (goal_id,),
        )
    ]
    result = row_dict(row)
    result["participants"] = participants
    return result


def add_goal_participant(db, actor, goal_id, principal_id, harness_id=None, role="contributor", response_mode="required"):
    row = db.execute("SELECT * FROM goals WHERE id=?", (goal_id,)).fetchone()
    ensure(row is not None, 404, "持久目标不存在")
    require_scope(db, actor, row["workspace_id"], "goal:manage", goal_id)
    ensure(row["state"] == "active", 409, "只能向活动目标添加参与者")
    membership = db.execute(
        "SELECT status FROM memberships WHERE workspace_id=? AND principal_id=?",
        (row["workspace_id"], principal_id),
    ).fetchone()
    ensure(membership is not None and membership["status"] == "active", 422, "参与者必须先加入工作区")
    ensure(role in ("coordinator", "contributor", "reviewer", "observer"), 422, "目标角色无效")
    ensure(response_mode in ("required", "optional", "none"), 422, "响应模式无效")
    if harness_id:
        harness = db.execute(
            "SELECT principal_id,disabled_at FROM harness_registrations WHERE id=?", (harness_id,)
        ).fetchone()
        ensure(harness is not None and harness["principal_id"] == principal_id and harness["disabled_at"] is None,
               422, "Harness 注册不属于该身份或已停用")
    already = db.execute(
        "SELECT 1 FROM goal_participants WHERE goal_id=? AND principal_id=? AND status='active'",
        (goal_id, principal_id),
    ).fetchone()
    ensure(already is None, 409, "该身份已经加入此目标")
    timestamp = now()
    participant_id = uid()
    try:
        db.execute(
            """
            INSERT INTO goal_participants(
                id,goal_id,principal_id,harness_id,role,response_mode,status,joined_at
            ) VALUES(?,?,?,?,?,?,'active',?)
            """,
            (participant_id, goal_id, principal_id, harness_id, role, response_mode, timestamp),
        )
    except Exception as exc:
        if "UNIQUE" in str(exc):
            raise DomainError(409, "该身份已经加入此目标") from exc
        raise
    append_event(db, row["workspace_id"], "goal.participant_added", "goal", goal_id, actor["id"],
                 {"principal_id": principal_id, "harness_id": harness_id, "role": role, "response_mode": response_mode})
    return {"id": participant_id, "goal_id": goal_id, "principal_id": principal_id,
            "harness_id": harness_id, "role": role, "response_mode": response_mode, "status": "active",
            "joined_at": timestamp}


def start_run(db, actor, goal_id, harness_id=None, native_goal_ref=None, metadata=None):
    row = db.execute("SELECT * FROM goals WHERE id=?", (goal_id,)).fetchone()
    ensure(row is not None, 404, "持久目标不存在")
    require_scope(db, actor, row["workspace_id"], "goal:participate", goal_id)
    ensure(row["state"] == "active", 409, "目标当前未处于活动状态")
    participant = db.execute(
        "SELECT harness_id FROM goal_participants WHERE goal_id=? AND principal_id=? AND status='active'",
        (goal_id, actor["id"]),
    ).fetchone()
    ensure(participant is not None, 403, "当前身份不是该目标的参与者")
    if harness_id:
        ensure(participant["harness_id"] in (None, harness_id), 403, "当前 Harness 未分配到此目标")
    if harness_id:
        harness = db.execute(
            "SELECT principal_id,disabled_at FROM harness_registrations WHERE id=?", (harness_id,)
        ).fetchone()
        ensure(harness is not None and harness["principal_id"] == actor["id"] and harness["disabled_at"] is None,
               422, "Harness 注册无效")
    sequence = db.execute(
        "SELECT COALESCE(MAX(sequence),0)+1 FROM runs WHERE goal_id=? AND principal_id=?",
        (goal_id, actor["id"]),
    ).fetchone()[0]
    timestamp = now()
    run_id = uid()
    db.execute(
        """
        INSERT INTO runs(
            id,goal_id,principal_id,harness_id,sequence,status,native_goal_ref,
            native_goal_status,started_at,last_seen_at,metadata_json
        ) VALUES(?,?,?,?,?,'active',?,NULL,?,?,?)
        """,
        (run_id, goal_id, actor["id"], harness_id, sequence, native_goal_ref, timestamp, timestamp,
         canonical_json(metadata or {})),
    )
    append_event(db, row["workspace_id"], "run.started", "run", run_id, actor["id"],
                 {"goal_id": goal_id, "sequence": sequence, "harness_id": harness_id})
    return {"id": run_id, "goal_id": goal_id, "principal_id": actor["id"], "harness_id": harness_id,
            "sequence": sequence, "status": "active", "native_goal_ref": native_goal_ref,
            "started_at": timestamp, "last_seen_at": timestamp}


def report_run(db, actor, run_id, status, native_goal_status=None, metadata=None):
    run = db.execute(
        "SELECT r.*,g.workspace_id FROM runs r JOIN goals g ON g.id=r.goal_id WHERE r.id=?", (run_id,)
    ).fetchone()
    ensure(run is not None, 404, "运行记录不存在")
    require_scope(db, actor, run["workspace_id"], "goal:participate", run["goal_id"])
    ensure(actor["id"] == run["principal_id"] or _has_scope(db, actor, run["workspace_id"], "goal:manage", run["goal_id"]),
           403, "只能更新自己的运行记录")
    ensure(status in ("active", "idle", "interrupted", "completed", "unknown"), 422, "运行状态无效")
    timestamp = now()
    ended_at = timestamp if status in ("interrupted", "completed") else None
    db.execute(
        """
        UPDATE runs SET status=?,native_goal_status=?,last_seen_at=?,ended_at=?,
            metadata_json=COALESCE(?,metadata_json) WHERE id=?
        """,
        (status, native_goal_status, timestamp, ended_at,
         canonical_json(metadata) if metadata is not None else None, run_id),
    )
    append_event(db, run["workspace_id"], "run.reported", "run", run_id, actor["id"],
                 {"status": status, "native_goal_status": native_goal_status})
    result = db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
    return row_dict(result)


def _has_scope(db, actor, workspace_id, scope, goal_id=None):
    try:
        require_scope(db, actor, workspace_id, scope, goal_id)
        return True
    except DomainError:
        return False


def _insert_message(db, actor, workspace_id, goal_id, body, kind, reply_to_id=None, idempotency_key=None, request_hash=None, requires_response=False):
    message_id = uid()
    timestamp = now()
    body_hash = sha256(body)
    db.execute(
        """
        INSERT INTO messages(
            id,workspace_id,goal_id,topic_id,author_id,reply_to_id,body,body_hash,
            kind,requires_response,created_at,idempotency_key,request_hash
        ) VALUES(?,?,?,NULL,?,?,?,?,?,?,?,?,?)
        """,
        (message_id, workspace_id, goal_id, actor["id"], reply_to_id, body, body_hash,
         kind, 1 if requires_response else 0, timestamp, idempotency_key, request_hash),
    )
    event_seq = append_event(db, workspace_id, "message.created", "message", message_id, actor["id"],
                            {"goal_id": goal_id, "kind": kind, "requires_response": bool(requires_response)})
    db.execute("UPDATE messages SET event_seq=? WHERE id=?", (event_seq, message_id))
    return {
        "id": message_id, "workspace_id": workspace_id, "goal_id": goal_id, "author_id": actor["id"],
        "reply_to_id": reply_to_id, "body": body, "body_hash": body_hash, "kind": kind,
        "requires_response": bool(requires_response), "created_at": timestamp, "event_seq": event_seq,
    }


def post_message(db, actor, goal_id, body, kind="note", reply_to_id=None,
                 requires_response=False, recipient_ids=None, idempotency_key=None):
    goal_row = db.execute("SELECT * FROM goals WHERE id=?", (goal_id,)).fetchone()
    ensure(goal_row is not None, 404, "持久目标不存在")
    require_scope(db, actor, goal_row["workspace_id"], "message:write", goal_id)
    ensure(goal_row["state"] == "active", 409, "目标已暂停或结束，不能继续发言")
    participant = db.execute(
        "SELECT 1 FROM goal_participants WHERE goal_id=? AND principal_id=? AND status='active'",
        (goal_id, actor["id"]),
    ).fetchone()
    ensure(participant is not None, 403, "只有目标参与者可以发言")
    ensure(kind in ("note", "question", "directive", "review_request", "response"), 422, "消息类型无效")
    clean_body = body.strip()
    ensure(0 < len(clean_body) <= 20000, 422, "消息正文长度必须在 1 到 20000 字符之间")
    if reply_to_id:
        parent = db.execute("SELECT goal_id FROM messages WHERE id=?", (reply_to_id,)).fetchone()
        ensure(parent is not None and parent["goal_id"] == goal_id, 409, "回复必须属于同一个持久目标")
    targets = sorted(set(recipient_ids or []))
    ensure(len(targets) == len(recipient_ids or []), 422, "响应对象不能重复")
    ensure(not targets or requires_response, 422, "只有要求回应的消息才能指定响应对象")
    request_value = {
        "goal_id": goal_id, "body": clean_body, "kind": kind, "reply_to_id": reply_to_id,
        "requires_response": bool(requires_response), "recipient_ids": targets,
    }
    request_hash = sha256(canonical_json(request_value))
    if idempotency_key:
        existing = db.execute(
            # The database uniqueness constraint is per principal, not per workspace.
            "SELECT id,request_hash FROM messages WHERE author_id=? AND idempotency_key=?",
            (actor["id"], idempotency_key),
        ).fetchone()
        if existing:
            ensure(existing["request_hash"] == request_hash, 409, "相同幂等键对应不同请求内容")
            message = db.execute("SELECT * FROM messages WHERE id=?", (existing["id"],)).fetchone()
            obligations = [
                dict(r) for r in db.execute(
                    "SELECT id,assignee_id,state,created_at FROM response_obligations WHERE message_id=? ORDER BY assignee_id",
                    (existing["id"],),
                )
            ]
            return {"message": row_dict(message), "obligations": obligations, "idempotent_replay": True}

    if requires_response:
        if not targets and goal_row["response_policy"] == "all_required":
            targets = [
                r["principal_id"] for r in db.execute(
                    """
                    SELECT principal_id FROM goal_participants
                    WHERE goal_id=? AND status='active' AND response_mode='required' AND principal_id<>?
                    ORDER BY principal_id
                    """,
                    (goal_id, actor["id"]),
                )
            ]
        ensure(bool(targets), 422, "要求回应的消息必须有至少一个明确响应对象")
        for target in targets:
            row = db.execute(
                """
                SELECT principal_id FROM goal_participants
                WHERE goal_id=? AND principal_id=? AND status='active'
                """,
                (goal_id, target),
            ).fetchone()
            ensure(row is not None and target != actor["id"], 422, "响应对象必须是其他活动目标参与者")
    message = _insert_message(
        db, actor, goal_row["workspace_id"], goal_id, clean_body, kind, reply_to_id,
        idempotency_key, request_hash, requires_response,
    )
    obligations = []
    for target in targets:
        participant = db.execute(
            """
            SELECT harness_id FROM goal_participants
            WHERE goal_id=? AND principal_id=? AND status='active'
            """,
            (goal_id, target),
        ).fetchone()
        obligation_id = uid()
        created_at = now()
        db.execute(
            """
            INSERT INTO response_obligations(
                id,workspace_id,goal_id,message_id,assignee_id,assignee_harness_id,
                state,reason,created_at
            ) VALUES(?,?,?,?,?,?,'pending',?,?)
            """,
            (obligation_id, goal_row["workspace_id"], goal_id, message["id"], target,
             participant["harness_id"], kind, created_at),
        )
        seq = append_event(db, goal_row["workspace_id"], "response.obligation_created",
                           "response_obligation", obligation_id, actor["id"],
                           {"message_id": message["id"], "assignee_id": target})
        db.execute("UPDATE response_obligations SET created_seq=? WHERE id=?", (seq, obligation_id))
        obligations.append({"id": obligation_id, "assignee_id": target, "state": "pending", "created_at": created_at})
    return {"message": message, "obligations": obligations, "idempotent_replay": False}


# Keep both response count and body bytes bounded, independent of total history.
MESSAGE_PAGE_BODY_BYTES = 256 * 1024
MESSAGE_PAGE_MAX = 100
MAX_EVENT_SEQ = (1 << 63) - 1
MESSAGE_COLUMNS = (
    "id,workspace_id,goal_id,author_id,reply_to_id,body,body_hash,"
    "kind,requires_response,created_at,event_seq"
)


def _require_message_read(db, actor, goal_id):
    row = db.execute("SELECT workspace_id FROM goals WHERE id=?", (goal_id,)).fetchone()
    ensure(row is not None, 404, "持久目标不存在")
    require_scope(db, actor, row["workspace_id"], "message:read", goal_id)


def _public_message(row):
    value = row_dict(row)
    value["requires_response"] = bool(value["requires_response"])
    return value


def message_page(db, actor, goal_id, before=None, after=None, limit=50):
    """Keyset page over immutable message event sequences.

    Latest and before walk backward; after walks forward. All responses are
    chronological. Cursors are exclusive, and no offset/count query is needed.
    """
    _require_message_read(db, actor, goal_id)
    ensure(before is None or after is None, 422, "before 和 after 不能同时使用")
    ensure(1 <= limit <= MESSAGE_PAGE_MAX, 422, "消息分页数量无效")
    ensure(before is None or 1 <= before <= MAX_EVENT_SEQ, 422, "before 游标无效")
    ensure(after is None or 0 <= after <= MAX_EVENT_SEQ, 422, "after 游标无效")
    if after is not None:
        condition, boundary, direction = "event_seq>?", after, "ASC"
    elif before is not None:
        condition, boundary, direction = "event_seq<? AND event_seq>0", before, "DESC"
    else:
        condition, boundary, direction = "event_seq>?", 0, "DESC"
    # All interpolated SQL fragments are fixed constants, not request data.
    rows = db.execute(
        f"SELECT {MESSAGE_COLUMNS} FROM messages "
        f"WHERE goal_id=? AND {condition} ORDER BY event_seq {direction} LIMIT ?",
        (goal_id, boundary, limit + 1),
    )
    items = []
    body_bytes = 0
    has_more = False
    for row in rows:
        size = len(row["body"].encode("utf-8"))
        if len(items) >= limit or (items and body_bytes + size > MESSAGE_PAGE_BODY_BYTES):
            has_more = True
            break
        body_bytes += size
        items.append(_public_message(row))
    if direction == "DESC":
        items.reverse()
    oldest = items[0]["event_seq"] if items else None
    newest = items[-1]["event_seq"] if items else None
    cursor = (newest if direction == "ASC" else oldest) if items else (
        after if direction == "ASC" else before
    )
    return {"items": items, "oldest_seq": oldest, "newest_seq": newest,
            "next_cursor": cursor, "has_more": has_more, "body_bytes": body_bytes}


def get_message(db, actor, goal_id, message_id):
    _require_message_read(db, actor, goal_id)
    row = db.execute(
        f"SELECT {MESSAGE_COLUMNS} FROM messages WHERE id=? AND goal_id=? AND event_seq>0",
        (message_id, goal_id),
    ).fetchone()
    ensure(row is not None, 404, "消息不存在")
    return _public_message(row)


def list_inbox(db, actor, workspace_id, after=0, limit=50, states=None):
    require_scope(db, actor, workspace_id, "inbox:read")
    states = states or ("pending", "accepted", "blocked")
    placeholders = ",".join("?" for _ in states)
    rows = db.execute(
        f"""
        SELECT o.id,o.goal_id,o.message_id,o.assignee_id,o.assignee_harness_id,o.state,
               o.reason,o.created_at,o.created_seq,o.due_at,o.version,
               g.title AS goal_title,m.body AS message_body,m.kind AS message_kind,
               m.author_id,p.display_name AS author_name
        FROM response_obligations o
        JOIN goals g ON g.id=o.goal_id
        JOIN messages m ON m.id=o.message_id
        JOIN principals p ON p.id=m.author_id
        WHERE o.workspace_id=? AND o.assignee_id=? AND o.created_seq>?
          AND o.state IN ({placeholders})
        ORDER BY o.created_seq,o.id LIMIT ?
        """,
        (workspace_id, actor["id"], after, *states, limit + 1),
    ).fetchall()
    has_more = len(rows) > limit
    rows = rows[:limit]
    items = [row_dict(row) for row in rows]
    cursor = items[-1]["created_seq"] if items else after
    return {"items": items, "cursor": cursor, "has_more": has_more}


def respond_obligation(db, actor, obligation_id, outcome, response_text="", note=""):
    row = db.execute("SELECT * FROM response_obligations WHERE id=?", (obligation_id,)).fetchone()
    ensure(row is not None, 404, "响应义务不存在")
    require_scope(db, actor, row["workspace_id"], "obligation:respond", row["goal_id"])
    ensure(row["assignee_id"] == actor["id"], 403, "只有被指派的身份可以回应")
    ensure(outcome in ("responded", "no_action", "blocked"), 422, "回应结果无效")
    if row["state"] in ("responded", "no_action", "superseded"):
        ensure(row["state"] == outcome, 409, "该响应义务已经完成，不能覆盖")
        return {"id": obligation_id, "state": row["state"], "response_message_id": row["response_message_id"], "idempotent_replay": True}
    ensure(row["state"] in ("pending", "accepted", "blocked"), 409, "当前响应义务状态不可变更")
    if outcome == "responded":
        ensure(response_text.strip(), 422, "提交回应时必须提供正文")
    if outcome == "blocked":
        ensure(note.strip(), 422, "标记受阻时必须说明原因")
    response_message = None
    if outcome == "responded":
        response_message = _insert_message(
            db, actor, row["workspace_id"], row["goal_id"], response_text.strip(),
            "response", row["message_id"], None, None, False,
        )
    timestamp = now()
    db.execute(
        """
        UPDATE response_obligations SET state=?,responded_at=?,response_message_id=?,
            outcome_note=?,version=version+1 WHERE id=?
        """,
        (outcome, timestamp, response_message["id"] if response_message else None,
         note.strip(), obligation_id),
    )
    append_event(db, row["workspace_id"], "response.obligation_resolved",
                 "response_obligation", obligation_id, actor["id"],
                 {"outcome": outcome, "response_message_id": response_message["id"] if response_message else None})
    return {"id": obligation_id, "state": outcome, "responded_at": timestamp,
            "response_message_id": response_message["id"] if response_message else None,
            "idempotent_replay": False}


def create_checkpoint(db, actor, goal_id, summary, open_questions=None, next_actions=None, run_id=None, event_cursor=None):
    goal_row = db.execute("SELECT * FROM goals WHERE id=?", (goal_id,)).fetchone()
    ensure(goal_row is not None, 404, "持久目标不存在")
    require_scope(db, actor, goal_row["workspace_id"], "checkpoint:write", goal_id)
    participant = db.execute(
        "SELECT 1 FROM goal_participants WHERE goal_id=? AND principal_id=? AND status='active'",
        (goal_id, actor["id"]),
    ).fetchone()
    ensure(participant is not None, 403, "只有目标参与者可以创建检查点")
    if run_id:
        run = db.execute("SELECT principal_id,goal_id FROM runs WHERE id=?", (run_id,)).fetchone()
        ensure(run is not None and run["goal_id"] == goal_id and run["principal_id"] == actor["id"],
               403, "检查点只能关联自己的目标运行记录")
    cursor_now = db.execute(
        "SELECT COALESCE(MAX(seq),0) FROM events WHERE workspace_id=?", (goal_row["workspace_id"],)
    ).fetchone()[0]
    cursor_value = cursor_now if event_cursor is None else event_cursor
    ensure(isinstance(cursor_value, int) and 0 <= cursor_value <= cursor_now, 422, "事件游标无效")
    sequence = db.execute(
        "SELECT COALESCE(MAX(sequence),0)+1 FROM checkpoints WHERE goal_id=?", (goal_id,)
    ).fetchone()[0]
    checkpoint_id = uid()
    timestamp = now()
    auth_revision = int(workspace_row(db, goal_row["workspace_id"])["auth_revision"])
    questions = open_questions or []
    actions = next_actions or []
    ensure(len(questions) <= 100 and len(actions) <= 100, 422, "检查点列表过长")
    db.execute(
        """
        INSERT INTO checkpoints(
            id,workspace_id,goal_id,run_id,principal_id,sequence,goal_version,
            auth_revision,event_cursor,summary,open_questions_json,next_actions_json,created_at
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (checkpoint_id, goal_row["workspace_id"], goal_id, run_id, actor["id"], sequence,
         goal_row["version"], auth_revision, cursor_value, summary.strip(),
         canonical_json(questions), canonical_json(actions), timestamp),
    )
    append_event(db, goal_row["workspace_id"], "checkpoint.created", "checkpoint", checkpoint_id,
                 actor["id"], {"goal_id": goal_id, "sequence": sequence, "event_cursor": cursor_value})
    return {
        "id": checkpoint_id, "goal_id": goal_id, "run_id": run_id, "principal_id": actor["id"],
        "sequence": sequence, "goal_version": goal_row["version"], "auth_revision": auth_revision,
        "event_cursor": cursor_value, "summary": summary.strip(),
        "open_questions": questions, "next_actions": actions, "created_at": timestamp,
    }


def create_context_bundle(db, actor, goal_id, checkpoint_id=None, message_limit=50):
    goal_row = db.execute("SELECT * FROM goals WHERE id=?", (goal_id,)).fetchone()
    ensure(goal_row is not None, 404, "持久目标不存在")
    require_scope(db, actor, goal_row["workspace_id"], "context:read", goal_id)
    participant = db.execute(
        "SELECT 1 FROM goal_participants WHERE goal_id=? AND principal_id=? AND status='active'",
        (goal_id, actor["id"]),
    ).fetchone()
    ensure(participant is not None, 403, "只有目标参与者可以生成上下文包")
    if checkpoint_id:
        checkpoint_row = db.execute(
            "SELECT * FROM checkpoints WHERE id=? AND goal_id=?", (checkpoint_id, goal_id)
        ).fetchone()
    else:
        checkpoint_row = db.execute(
            "SELECT * FROM checkpoints WHERE goal_id=? ORDER BY sequence DESC LIMIT 1", (goal_id,)
        ).fetchone()
    ensure(checkpoint_row is not None, 409, "生成上下文包前必须先创建检查点")
    bundle_cursor = db.execute(
        "SELECT COALESCE(MAX(seq),0) FROM events WHERE workspace_id=?",
        (goal_row["workspace_id"],),
    ).fetchone()[0]
    message_rows = db.execute(
        """
        SELECT id,author_id,reply_to_id,body_hash,kind,created_at,event_seq
        FROM messages WHERE goal_id=? AND event_seq<=?
        ORDER BY event_seq DESC LIMIT ?
        """,
        (goal_id, bundle_cursor, max(1, min(message_limit, 100))),
    ).fetchall()
    message_refs = [
        {
            "id": row["id"], "author_id": row["author_id"], "reply_to_id": row["reply_to_id"],
            "body_hash": row["body_hash"], "kind": row["kind"],
            "created_at": row["created_at"], "event_seq": row["event_seq"],
        }
        for row in reversed(message_rows)
    ]
    obligation_rows = db.execute(
        """
        SELECT id,message_id,state,reason,created_seq FROM response_obligations
        WHERE goal_id=? AND assignee_id=? AND state IN ('pending','accepted','blocked')
        ORDER BY created_seq
        """,
        (goal_id, actor["id"]),
    ).fetchall()
    task_rows = db.execute(
        """
        SELECT id,title,description,status,assignee_id,version,updated_at
        FROM tasks WHERE goal_id=? AND status NOT IN ('done','cancelled')
        ORDER BY updated_at DESC LIMIT 100
        """,
        (goal_id,),
    ).fetchall()
    decision_rows = db.execute(
        """
        SELECT id,title,body_hash,created_by,created_at
        FROM decisions WHERE goal_id=? ORDER BY created_at DESC LIMIT 100
        """,
        (goal_id,),
    ).fetchall()
    checkpoint = {
        "id": checkpoint_row["id"], "sequence": checkpoint_row["sequence"],
        "principal_id": checkpoint_row["principal_id"], "run_id": checkpoint_row["run_id"],
        "goal_version": checkpoint_row["goal_version"], "auth_revision": checkpoint_row["auth_revision"],
        "event_cursor": checkpoint_row["event_cursor"], "summary": checkpoint_row["summary"],
        "open_questions": json.loads(checkpoint_row["open_questions_json"]),
        "next_actions": json.loads(checkpoint_row["next_actions_json"]),
        "created_at": checkpoint_row["created_at"],
    }
    manifest = {
        "schema_version": 1,
        "workspace_id": goal_row["workspace_id"],
        "principal_id": actor["id"],
        "goal": {
            "id": goal_id, "title": goal_row["title"], "description": goal_row["description"],
            "state": goal_row["state"], "version": goal_row["version"],
            "response_policy": goal_row["response_policy"],
        },
        "checkpoint": checkpoint,
        "authorization_revision": workspace_row(db, goal_row["workspace_id"])["auth_revision"],
        "event_cursor": bundle_cursor,
        "messages": message_refs,
        "open_obligations": [row_dict(row) for row in obligation_rows],
        "open_tasks": [row_dict(row) for row in task_rows],
        "decisions": [row_dict(row) for row in decision_rows],
    }
    manifest_json = canonical_json(manifest)
    content_hash = sha256(manifest_json)
    bundle_id = uid()
    timestamp = now()
    db.execute(
        """
        INSERT INTO context_bundles(
            id,workspace_id,goal_id,principal_id,checkpoint_id,goal_version,
            auth_revision,event_cursor,manifest_json,content_hash,created_at
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
        """,
        (bundle_id, goal_row["workspace_id"], goal_id, actor["id"], checkpoint_row["id"],
         goal_row["version"], manifest["authorization_revision"], bundle_cursor,
         manifest_json, content_hash, timestamp),
    )
    append_event(db, goal_row["workspace_id"], "context_bundle.created", "context_bundle",
                 bundle_id, actor["id"], {"goal_id": goal_id, "content_hash": content_hash})
    return {"id": bundle_id, "content_hash": content_hash, "created_at": timestamp, "manifest": manifest}


def get_context_bundle(db, actor, bundle_id):
    row = db.execute("SELECT * FROM context_bundles WHERE id=?", (bundle_id,)).fetchone()
    ensure(row is not None, 404, "上下文包不存在")
    require_scope(db, actor, row["workspace_id"], "context:read", row["goal_id"])
    ensure(row["principal_id"] == actor["id"], 403, "上下文包属于创建它的身份")
    manifest_json = row["manifest_json"]
    ensure(sha256(manifest_json) == row["content_hash"], 500, "上下文包摘要校验失败")
    manifest = json.loads(manifest_json)
    contents = []
    for reference in manifest["messages"]:
        message = db.execute(
            "SELECT id,body,body_hash FROM messages WHERE id=?", (reference["id"],)
        ).fetchone()
        ensure(message is not None and message["body_hash"] == reference["body_hash"]
               and sha256(message["body"]) == reference["body_hash"], 500, "上下文来源完整性校验失败")
        contents.append({"id": message["id"], "body": message["body"], "body_hash": message["body_hash"]})
    decision_contents = []
    for reference in manifest.get("decisions", []):
        decision = db.execute(
            "SELECT id,body,body_hash FROM decisions WHERE id=?", (reference["id"],)
        ).fetchone()
        ensure(decision is not None and decision["body_hash"] == reference["body_hash"]
               and sha256(decision["body"]) == reference["body_hash"], 500, "决定来源完整性校验失败")
        decision_contents.append({"id": decision["id"], "body": decision["body"], "body_hash": decision["body_hash"]})
    return {"id": bundle_id, "content_hash": row["content_hash"], "created_at": row["created_at"],
            "manifest": manifest, "message_contents": contents, "decision_contents": decision_contents}


def list_events(db, actor, workspace_id, after=0, limit=100):
    require_scope(db, actor, workspace_id, "events:read")
    bounded_limit = max(1, min(limit, 500))
    rows = db.execute(
        """
        SELECT seq,event_type,entity_type,entity_id,actor_id,payload_json,
               created_at,previous_hash,event_hash
        FROM events WHERE workspace_id=? AND seq>?
        ORDER BY seq LIMIT ?
        """,
        (workspace_id, after, bounded_limit + 1),
    ).fetchall()
    has_more = len(rows) > bounded_limit
    rows = rows[:bounded_limit]
    events = []
    owner_can_audit = _has_scope(db, actor, workspace_id, "audit:read")
    can_manage_authorization = owner_can_audit or _has_scope(db, actor, workspace_id, "authorization:grant")
    for row in rows:
        payload = json.loads(row["payload_json"])
        visible = True
        hide_timestamp = False
        if row["event_type"] in ("response.obligation_created", "response.obligation_accepted", "response.obligation_resolved", "response.obligation_superseded"):
            obligation = db.execute(
                "SELECT assignee_id,message_id FROM response_obligations WHERE id=?",
                (row["entity_id"],),
            ).fetchone()
            message_author = None
            if obligation:
                message = db.execute(
                    "SELECT author_id FROM messages WHERE id=?", (obligation["message_id"],)
                ).fetchone()
                message_author = message["author_id"] if message else None
            is_assignee = bool(obligation and obligation["assignee_id"] == actor["id"])
            is_author = message_author == actor["id"]
            visible = owner_can_audit or is_assignee or is_author
            hide_timestamp = is_author and not is_assignee and not owner_can_audit
        if row["event_type"] in ("authorization.revised", "authorization.proposed", "authorization.proposal_decided", "invite.created", "membership.created"):
            visible = can_manage_authorization
        if not visible:
            continue
        event_value = {
            "seq": row["seq"], "type": row["event_type"], "entity_type": row["entity_type"],
            "entity_id": row["entity_id"], "actor_id": row["actor_id"],
            "payload": payload, "previous_hash": row["previous_hash"], "event_hash": row["event_hash"],
        }
        if not hide_timestamp:
            event_value["created_at"] = row["created_at"]
        events.append(event_value)
    cursor = rows[-1]["seq"] if rows else after
    return {"events": events, "cursor": cursor, "has_more": has_more}


def revise_grant(db, actor, workspace_id, principal_id, scope, revoke=False, goal_id=None):
    require_scope(db, actor, workspace_id, "authorization:grant")
    ensure(actor["kind"] == "human", 403, "只有获授权的人类可以变更权限")
    ensure(scope in ALLOWED_SCOPES and scope != "*", 422, "权限范围无效")
    if goal_id is not None:
        goal_row = db.execute("SELECT workspace_id FROM goals WHERE id=?", (goal_id,)).fetchone()
        ensure(goal_row is not None and goal_row["workspace_id"] == workspace_id,
               404, "目标不属于当前工作区")
    if scope == "authorization:grant" and not revoke:
        target = db.execute("SELECT kind FROM principals WHERE id=?", (principal_id,)).fetchone()
        ensure(target is not None and target["kind"] == "human" and goal_id is None,
               403, "授权管理权限只能授予工作区内的人类身份")
    if not revoke:
        require_scope(db, actor, workspace_id, scope, goal_id)
    membership = db.execute(
        "SELECT status FROM memberships WHERE workspace_id=? AND principal_id=?",
        (workspace_id, principal_id),
    ).fetchone()
    ensure(membership is not None and membership["status"] == "active", 404, "目标成员不存在或已撤销")
    resource_type = "goal" if goal_id else "workspace"
    resource_id = goal_id or workspace_id
    revision = _new_auth_revision(
        db, workspace_id, actor["id"],
        {"type": "grant_revoked" if revoke else "grant_added", "principal_id": principal_id,
         "scope": scope, "resource_type": resource_type, "resource_id": resource_id},
    )
    if revoke:
        cursor = db.execute(
            """
            UPDATE authorization_grants SET valid_until_revision=?
            WHERE workspace_id=? AND principal_id=? AND scope=? AND resource_type=? AND resource_id=?
              AND valid_until_revision IS NULL
            """,
            (revision, workspace_id, principal_id, scope, resource_type, resource_id),
        )
        ensure(cursor.rowcount > 0, 404, "没有可撤销的授权")
    else:
        _insert_grant(db, workspace_id, principal_id, scope, actor["id"], revision, resource_type, resource_id)
    append_event(db, workspace_id, "authorization.revised", "authorization_revision",
                 str(revision), actor["id"],
                 {"principal_id": principal_id, "scope": scope, "revoked": revoke, "goal_id": goal_id})
    return {"workspace_id": workspace_id, "revision": revision, "principal_id": principal_id,
            "scope": scope, "revoked": revoke, "goal_id": goal_id}


def verify_event_chain(db, workspace_id):
    previous_hash = None
    count = 0
    for row in db.execute(
        "SELECT * FROM events WHERE workspace_id=? ORDER BY seq", (workspace_id,)
    ):
        body = {
            "workspace_id": row["workspace_id"],
            "event_type": row["event_type"],
            "entity_type": row["entity_type"],
            "entity_id": row["entity_id"],
            "actor_id": row["actor_id"],
            "payload": json.loads(row["payload_json"]),
            "created_at": row["created_at"],
            "previous_hash": row["previous_hash"],
        }
        expected = sha256(canonical_json(body))
        ensure(row["previous_hash"] == previous_hash and row["event_hash"] == expected,
               500, f"事件链在序号 {row['seq']} 处校验失败")
        previous_hash = row["event_hash"]
        count += 1
    return {"valid": True, "events": count, "head_hash": previous_hash}
