"""Goal workflows, task delegation, decisions and authorization proposals.

This module composes the normalized persistence and security primitives in
service.py. It never controls an external Harness or native Goal process.
"""
import json

from . import service


def transition_goal(db, actor, goal_id, state=None, title=None, description=None,
                    expected_version=None, close_open_items=False, reason=""):
    row = db.execute("SELECT * FROM goals WHERE id=?", (goal_id,)).fetchone()
    service.ensure(row is not None, 404, "持久目标不存在")
    service.require_scope(db, actor, row["workspace_id"], "goal:manage", goal_id)
    service.ensure(expected_version == row["version"], 409, "目标版本已变化，请刷新后重试")
    next_state = state or row["state"]
    allowed = {
        "active": ("paused", "completed"),
        "paused": ("active", "completed"),
        "completed": ("archived",),
        "archived": (),
    }
    service.ensure(next_state == row["state"] or next_state in allowed[row["state"]],
                   409, f"不允许从 {row['state']} 转换到 {next_state}")
    next_title = title.strip() if title is not None else row["title"]
    next_description = description.strip() if description is not None else row["description"]
    service.ensure(next_title and len(next_title) <= 200, 422, "目标标题无效")
    service.ensure(len(next_description) <= 10000, 422, "目标说明过长")
    service.ensure(
        next_state != row["state"] or next_title != row["title"] or next_description != row["description"],
        422, "没有实际变更"
    )
    superseded_obligations = 0
    cancelled_tasks = 0
    timestamp = service.now()
    if next_state == "completed":
        open_obligations = list(db.execute(
            """
            SELECT id FROM response_obligations
            WHERE goal_id=? AND state IN ('pending','accepted','blocked')
            """,
            (goal_id,),
        ))
        open_tasks = list(db.execute(
            """
            SELECT id FROM tasks
            WHERE goal_id=? AND status IN ('open','assigned','in_progress','blocked')
            """,
            (goal_id,),
        ))
        if open_obligations or open_tasks:
            service.ensure(close_open_items and reason.strip(), 409,
                           "目标仍有未完成响应或任务；先处理，或明确授权将其置为 superseded/cancelled 并说明原因")
        if close_open_items:
            for item in open_obligations:
                db.execute(
                    """
                    UPDATE response_obligations SET state='superseded',responded_at=?,
                        outcome_note=?,version=version+1 WHERE id=?
                    """,
                    (timestamp, reason.strip(), item["id"]),
                )
                service.append_event(
                    db, row["workspace_id"], "response.obligation_superseded",
                    "response_obligation", item["id"], actor["id"], {"reason": reason.strip()}
                )
                superseded_obligations += 1
            for item in open_tasks:
                db.execute(
                    "UPDATE tasks SET status='cancelled',updated_at=?,version=version+1 WHERE id=?",
                    (timestamp, item["id"]),
                )
                service.append_event(
                    db, row["workspace_id"], "task.cancelled", "task", item["id"],
                    actor["id"], {"reason": reason.strip(), "goal_id": goal_id}
                )
                cancelled_tasks += 1
    completed_at = timestamp if next_state == "completed" else row["completed_at"]
    version = row["version"] + 1
    db.execute(
        """
        UPDATE goals SET state=?,title=?,description=?,version=?,updated_at=?,completed_at=?
        WHERE id=?
        """,
        (next_state, next_title, next_description, version, timestamp, completed_at, goal_id),
    )
    service.append_event(
        db, row["workspace_id"], "goal.updated", "goal", goal_id, actor["id"],
        {
            "from_state": row["state"], "to_state": next_state, "version": version,
            "superseded_obligations": superseded_obligations,
            "cancelled_tasks": cancelled_tasks, "reason": reason.strip(),
        },
    )
    return {
        "id": goal_id, "workspace_id": row["workspace_id"], "title": next_title,
        "description": next_description, "state": next_state, "version": version,
        "completed_at": completed_at, "superseded_obligations": superseded_obligations,
        "cancelled_tasks": cancelled_tasks,
    }


def create_task(db, actor, goal_id, title, description="", assignee_id=None):
    goal_row = db.execute("SELECT * FROM goals WHERE id=?", (goal_id,)).fetchone()
    service.ensure(goal_row is not None, 404, "持久目标不存在")
    service.require_scope(db, actor, goal_row["workspace_id"], "goal:manage", goal_id)
    service.ensure(goal_row["state"] == "active", 409, "只能在活动目标中创建任务")
    clean_title = title.strip()
    clean_description = description.strip()
    service.ensure(clean_title and len(clean_title) <= 200, 422, "任务标题无效")
    service.ensure(len(clean_description) <= 10000, 422, "任务说明过长")
    if assignee_id:
        participant = db.execute(
            """
            SELECT 1 FROM goal_participants
            WHERE goal_id=? AND principal_id=? AND status='active'
            """,
            (goal_id, assignee_id),
        ).fetchone()
        service.ensure(participant is not None, 422, "任务负责人必须是目标参与者")
    timestamp = service.now()
    task_id = service.uid()
    status = "assigned" if assignee_id else "open"
    db.execute(
        """
        INSERT INTO tasks(
            id,workspace_id,goal_id,title,description,status,assignee_id,
            created_by,created_at,updated_at,version
        ) VALUES(?,?,?,?,?,?,?,?,?,?,1)
        """,
        (task_id, goal_row["workspace_id"], goal_id, clean_title, clean_description,
         status, assignee_id, actor["id"], timestamp, timestamp),
    )
    service.append_event(
        db, goal_row["workspace_id"], "task.created", "task", task_id, actor["id"],
        {"goal_id": goal_id, "assignee_id": assignee_id, "status": status}
    )
    return service.row_dict(db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone())


def update_task(db, actor, task_id, expected_version, status=None, assignee_id=None,
                assignee_supplied=False, title=None, description=None):
    row = db.execute(
        "SELECT t.*,g.workspace_id,g.state AS goal_state FROM tasks t JOIN goals g ON g.id=t.goal_id WHERE t.id=?",
        (task_id,),
    ).fetchone()
    service.ensure(row is not None, 404, "任务不存在")
    can_participate = service._has_scope(db, actor, row["workspace_id"], "goal:participate", row["goal_id"])
    manager = service._has_scope(db, actor, row["workspace_id"], "goal:manage", row["goal_id"])
    service.ensure(can_participate or manager, 403, "缺少任务操作权限")
    service.ensure(expected_version == row["version"], 409, "任务版本已变化，请刷新后重试")
    service.ensure(manager or actor["id"] == row["assignee_id"], 403, "只能更新自己负责的任务")
    service.ensure(row["status"] not in ("done", "cancelled"), 409, "已结束任务不能再次修改")
    if not manager:
        service.ensure(not assignee_supplied or assignee_id == row["assignee_id"], 403, "不能重新分配他人任务")
        service.ensure(status in ("in_progress", "blocked", "done"), 403, "负责人只能推进、阻塞或完成自己的任务")
    next_assignee = assignee_id if assignee_supplied else row["assignee_id"]
    if assignee_supplied and next_assignee is not None:
        participant = db.execute(
            """
            SELECT 1 FROM goal_participants
            WHERE goal_id=? AND principal_id=? AND status='active'
            """,
            (row["goal_id"], next_assignee),
        ).fetchone()
        service.ensure(participant is not None, 422, "任务负责人必须是目标参与者")
    next_status = status or row["status"]
    if manager and assignee_supplied and next_assignee != row["assignee_id"] and status is None:
        next_status = "assigned" if next_assignee else "open"
    service.ensure(next_status in ("open", "assigned", "in_progress", "blocked", "done", "cancelled"),
                   422, "任务状态无效")
    service.ensure(next_status != "assigned" or next_assignee is not None, 422, "已分配任务必须有负责人")
    service.ensure(next_status not in ("assigned", "in_progress", "blocked", "done") or next_assignee is not None,
                   409, "执行中或已分配的任务必须有负责人")
    service.ensure(next_status != "open" or next_assignee is None, 409, "开放任务不能保留负责人")
    assignee_changed = next_assignee != row["assignee_id"]
    if assignee_changed and next_assignee is not None and next_assignee != actor["id"]:
        service.ensure(next_status == "assigned", 409, "新负责人必须先接受任务，不能代替其标记为执行中")
    service.ensure(next_status != "cancelled" or manager, 403, "只有协调者可以取消任务")
    service.ensure(row["goal_state"] == "active" or manager, 409, "目标已暂停或结束")
    next_title = title.strip() if title is not None else row["title"]
    next_description = description.strip() if description is not None else row["description"]
    service.ensure(next_title and len(next_title) <= 200 and len(next_description) <= 10000, 422, "任务内容无效")
    service.ensure(
        next_status != row["status"] or next_assignee != row["assignee_id"]
        or next_title != row["title"] or next_description != row["description"],
        422, "没有实际变更"
    )
    timestamp = service.now()
    completed_at = timestamp if next_status == "done" else row["completed_at"]
    version = row["version"] + 1
    db.execute(
        """
        UPDATE tasks SET title=?,description=?,status=?,assignee_id=?,
            updated_at=?,version=?,completed_at=? WHERE id=?
        """,
        (next_title, next_description, next_status, next_assignee,
         timestamp, version, completed_at, task_id),
    )
    event_type = "task.assigned" if next_assignee != row["assignee_id"] and next_assignee else "task.updated"
    service.append_event(
        db, row["workspace_id"], event_type, "task", task_id, actor["id"],
        {"goal_id": row["goal_id"], "status": next_status,
         "assignee_id": next_assignee, "version": version}
    )
    return service.row_dict(db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone())


def list_tasks(db, actor, goal_id):
    goal_row = db.execute("SELECT workspace_id FROM goals WHERE id=?", (goal_id,)).fetchone()
    service.ensure(goal_row is not None, 404, "持久目标不存在")
    service.require_scope(db, actor, goal_row["workspace_id"], "goal:read", goal_id)
    return [service.row_dict(row) for row in db.execute(
        "SELECT * FROM tasks WHERE goal_id=? ORDER BY created_at,id", (goal_id,)
    )]


def list_assigned_tasks(db, actor, workspace_id):
    service.require_scope(db, actor, workspace_id, "inbox:read")
    return [service.row_dict(row) for row in db.execute(
        """
        SELECT id,goal_id,title,description,status,assignee_id,created_by,
               created_at,updated_at,version
        FROM tasks WHERE workspace_id=? AND assignee_id=?
          AND status IN ('assigned','blocked')
        ORDER BY updated_at DESC LIMIT 50
        """,
        (workspace_id, actor["id"]),
    )]


def create_decision(db, actor, goal_id, title, body):
    goal_row = db.execute("SELECT * FROM goals WHERE id=?", (goal_id,)).fetchone()
    service.ensure(goal_row is not None, 404, "持久目标不存在")
    service.require_scope(db, actor, goal_row["workspace_id"], "goal:manage", goal_id)
    clean_title = title.strip()
    clean_body = body.strip()
    service.ensure(clean_title and len(clean_title) <= 200, 422, "决定标题无效")
    service.ensure(clean_body and len(clean_body) <= 20000, 422, "决定正文无效")
    decision_id = service.uid()
    timestamp = service.now()
    body_hash = service.sha256(clean_body)
    db.execute(
        """
        INSERT INTO decisions(id,workspace_id,goal_id,title,body,body_hash,created_by,created_at)
        VALUES(?,?,?,?,?,?,?,?)
        """,
        (decision_id, goal_row["workspace_id"], goal_id, clean_title, clean_body,
         body_hash, actor["id"], timestamp),
    )
    service.append_event(
        db, goal_row["workspace_id"], "decision.recorded", "decision", decision_id,
        actor["id"], {"goal_id": goal_id, "body_hash": body_hash}
    )
    return service.row_dict(db.execute("SELECT * FROM decisions WHERE id=?", (decision_id,)).fetchone())


def list_decisions(db, actor, goal_id):
    goal_row = db.execute("SELECT workspace_id FROM goals WHERE id=?", (goal_id,)).fetchone()
    service.ensure(goal_row is not None, 404, "持久目标不存在")
    service.require_scope(db, actor, goal_row["workspace_id"], "goal:read", goal_id)
    return [service.row_dict(row) for row in db.execute(
        "SELECT * FROM decisions WHERE goal_id=? ORDER BY created_at,id", (goal_id,)
    )]


def accept_obligation(db, actor, obligation_id):
    row = db.execute("SELECT * FROM response_obligations WHERE id=?", (obligation_id,)).fetchone()
    service.ensure(row is not None, 404, "响应义务不存在")
    service.require_scope(db, actor, row["workspace_id"], "obligation:respond", row["goal_id"])
    service.ensure(row["assignee_id"] == actor["id"], 403, "只有被指派的身份可以接受")
    if row["state"] == "accepted":
        return {"id": obligation_id, "state": "accepted", "idempotent_replay": True}
    service.ensure(row["state"] == "pending", 409, "当前响应义务不可接受")
    db.execute(
        "UPDATE response_obligations SET state='accepted',version=version+1 WHERE id=?",
        (obligation_id,),
    )
    service.append_event(
        db, row["workspace_id"], "response.obligation_accepted",
        "response_obligation", obligation_id, actor["id"]
    )
    return {"id": obligation_id, "state": "accepted", "idempotent_replay": False}


def propose_authorization(db, actor, workspace_id, scope, reason, goal_id=None):
    service.require_scope(db, actor, workspace_id, "authorization:propose")
    service.ensure(
        scope in service.ALLOWED_SCOPES and scope not in ("*", "authorization:grant"),
        422, "不能申请此权限范围"
    )
    service.ensure(reason.strip() and len(reason.strip()) <= 4000, 422, "必须说明申请权限的用途")
    if goal_id:
        target_goal = db.execute(
            "SELECT workspace_id FROM goals WHERE id=?", (goal_id,)
        ).fetchone()
        service.ensure(target_goal is not None and target_goal["workspace_id"] == workspace_id,
                       404, "目标不存在")
    proposal_id = service.uid()
    timestamp = service.now()
    db.execute(
        """
        INSERT INTO authorization_proposals(
            id,workspace_id,target_principal_id,scope,goal_id,reason,status,created_by,created_at
        ) VALUES(?,?,?,?,?,?,'pending',?,?)
        """,
        (proposal_id, workspace_id, actor["id"], scope, goal_id, reason.strip(), actor["id"], timestamp),
    )
    service.append_event(
        db, workspace_id, "authorization.proposed", "authorization_proposal",
        proposal_id, actor["id"], {"scope": scope, "goal_id": goal_id}
    )
    return service.row_dict(db.execute(
        "SELECT * FROM authorization_proposals WHERE id=?", (proposal_id,)
    ).fetchone())


def decide_authorization_proposal(db, actor, proposal_id, approve, note=""):
    proposal = db.execute(
        "SELECT * FROM authorization_proposals WHERE id=?", (proposal_id,)
    ).fetchone()
    service.ensure(proposal is not None, 404, "授权申请不存在")
    service.require_scope(db, actor, proposal["workspace_id"], "authorization:grant")
    service.ensure(actor["kind"] == "human", 403, "授权申请必须由获授权的人类处理")
    service.ensure(proposal["status"] == "pending", 409, "授权申请已经处理")
    timestamp = service.now()
    revision = None
    status = "approved" if approve else "rejected"
    if approve:
        result = service.revise_grant(
            db, actor, proposal["workspace_id"], proposal["target_principal_id"],
            proposal["scope"], False, proposal["goal_id"]
        )
        revision = result["revision"]
    db.execute(
        """
        UPDATE authorization_proposals SET status=?,decided_by=?,decided_at=?,
            auth_revision=?,decision_note=? WHERE id=?
        """,
        (status, actor["id"], timestamp, revision, note.strip(), proposal_id),
    )
    service.append_event(
        db, proposal["workspace_id"], "authorization.proposal_decided",
        "authorization_proposal", proposal_id, actor["id"],
        {"status": status, "scope": proposal["scope"], "auth_revision": revision}
    )
    return service.row_dict(db.execute(
        "SELECT * FROM authorization_proposals WHERE id=?", (proposal_id,)
    ).fetchone())


def list_authorization_proposals(db, actor, workspace_id):
    service.require_scope(db, actor, workspace_id, "workspace:read")
    if (service._has_scope(db, actor, workspace_id, "audit:read")
            or service._has_scope(db, actor, workspace_id, "authorization:grant")):
        rows = db.execute(
            "SELECT * FROM authorization_proposals WHERE workspace_id=? ORDER BY created_at DESC",
            (workspace_id,),
        )
    else:
        rows = db.execute(
            "SELECT * FROM authorization_proposals WHERE workspace_id=? AND created_by=? ORDER BY created_at DESC",
            (workspace_id, actor["id"]),
        )
    return [service.row_dict(row) for row in rows]
