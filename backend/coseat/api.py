"""Versioned HTTP API for the COSEAT backend runtime."""
from contextlib import asynccontextmanager
import ipaddress
import os
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, FileResponse
from pydantic import BaseModel, ConfigDict, Field

from .db import Store
from . import service, workflows, local_access


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SetupBody(Input):
    display_name: str = Field(min_length=1, max_length=80)
    workspace_name: str = Field(min_length=1, max_length=120)
    client_token: str | None = Field(default=None, min_length=43, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")


class WorkspaceBody(Input):
    name: str = Field(min_length=1, max_length=120)


class InviteBody(Input):
    kind: str
    role: str = "member"
    scopes: list[str] = Field(default_factory=lambda: list(service.DEFAULT_MEMBER_SCOPES), max_length=32)
    expires_hours: float = Field(default=24, gt=0, le=168)


class AcceptInviteBody(Input):
    code: str = Field(min_length=20, max_length=200)
    display_name: str | None = Field(default=None, min_length=1, max_length=80)
    kind: str | None = None
    client_token: str | None = Field(default=None, min_length=43, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")


class HarnessBody(Input):
    workspace_id: str = Field(min_length=1, max_length=80)
    harness_name: str = Field(min_length=1, max_length=100)
    harness_version: str = Field(default="", max_length=80)
    adapter: str = Field(default="http", min_length=1, max_length=40)
    capabilities: list[str] = Field(default_factory=list, max_length=64)
    native_goal_mode: str = "self_managed"


class GoalBody(Input):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=10000)
    response_policy: str = "all_required"


class GoalParticipantBody(Input):
    principal_id: str = Field(min_length=1, max_length=80)
    harness_id: str | None = None
    role: str = "contributor"
    response_mode: str = "required"


class RunBody(Input):
    harness_id: str | None = None
    native_goal_ref: str | None = Field(default=None, max_length=500)
    metadata: dict = Field(default_factory=dict)


class RunPatch(Input):
    status: str
    native_goal_status: str | None = Field(default=None, max_length=80)
    metadata: dict | None = None


class MessageBody(Input):
    body: str = Field(min_length=1, max_length=20000)
    kind: str = "note"
    reply_to_id: str | None = None
    requires_response: bool = False
    recipient_ids: list[str] = Field(default_factory=list, max_length=100)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=200)


class RespondBody(Input):
    outcome: str
    response_text: str = Field(default="", max_length=20000)
    note: str = Field(default="", max_length=5000)


class CheckpointBody(Input):
    summary: str = Field(min_length=1, max_length=20000)
    open_questions: list[str] = Field(default_factory=list, max_length=100)
    next_actions: list[str] = Field(default_factory=list, max_length=100)
    run_id: str | None = None
    event_cursor: int | None = Field(default=None, ge=0)


class ContextBundleBody(Input):
    checkpoint_id: str | None = None
    message_limit: int = Field(default=50, ge=1, le=100)


class GrantBody(Input):
    principal_id: str = Field(min_length=1, max_length=80)
    scope: str = Field(min_length=1, max_length=80)
    goal_id: str | None = None
    revoke: bool = False


def _bearer(request: Request):
    value = request.headers.get("authorization", "")
    scheme, _, token = value.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise service.DomainError(401, "需要有效的身份凭证")
    return token


def _actor(db, request: Request):
    if request.headers.get("authorization"):
        return service.authenticate(db, _bearer(request))
    return local_access.authenticate_session(db, request.cookies.get(local_access.SESSION_COOKIE))



class GoalPatch(Input):
    expected_version: int = Field(ge=1)
    state: str | None = None
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=10000)
    close_open_items: bool = False
    reason: str = Field(default="", max_length=4000)


class TaskCreateBody(Input):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=10000)
    assignee_id: str | None = None


class TaskPatchBody(Input):
    expected_version: int = Field(ge=1)
    status: str | None = None
    assignee_id: str | None = None
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=10000)


class DecisionBody(Input):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=20000)


class AuthorizationProposalBody(Input):
    scope: str = Field(min_length=1, max_length=80)
    goal_id: str | None = None
    reason: str = Field(min_length=1, max_length=4000)


class AuthorizationProposalDecisionBody(Input):
    approve: bool
    note: str = Field(default="", max_length=4000)


def create_app(data_dir=None, *, allow_test_setup=False):
    store = Store(data_dir)

    @asynccontextmanager
    async def lifespan(app):
        store.initialize()
        yield

    app = FastAPI(title="COSEAT API", version="2.0.0", lifespan=lifespan)
    app.state.store = store

    @app.exception_handler(service.DomainError)
    async def domain_error(request, exc):
        return JSONResponse(status_code=exc.status_code, content={"error": {
            "code": exc.status_code, "message": exc.detail
        }})

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        errors = []
        for error in exc.errors():
            location = ".".join(str(part) for part in error.get("loc", ())[1:])
            errors.append({"field": location, "message": error.get("msg", "invalid value")})
        return JSONResponse(status_code=422, content={"error": {
            "code": 422, "message": "请求参数无效", "fields": errors
        }})

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        unsafe = request.method not in ("GET", "HEAD", "OPTIONS")
        host = request.headers.get("host", "")
        try:
            parsed_host = urlsplit("http://" + host)
            valid_host = (
                parsed_host.hostname == "127.0.0.1"
                and parsed_host.username is None and parsed_host.password is None
                and not parsed_host.path and not parsed_host.query and not parsed_host.fragment
                and (parsed_host.port is None or 1 <= parsed_host.port <= 65535)
                and host == ("127.0.0.1" + (f":{parsed_host.port}" if parsed_host.port else ""))
            )
        except ValueError:
            valid_host = False
        local_write = request.url.path.startswith("/api/v2/local/")
        cookie_write = bool(request.cookies.get(local_access.SESSION_COOKIE)) and not request.headers.get("authorization")
        if not valid_host:
            response = JSONResponse(status_code=403, content={"error": {"code": 403, "message": "仅接受本机地址"}})
        elif unsafe and (local_write or cookie_write) and not request.headers.get("origin"):
            response = JSONResponse(status_code=403, content={"error": {"code": 403, "message": "缺少同源校验"}})
        elif unsafe and request.headers.get("sec-fetch-site", "").lower() == "cross-site":
            response = JSONResponse(status_code=403, content={"error": {"code": 403, "message": "拒绝跨站写入"}})
        else:
            origin = request.headers.get("origin")
            if unsafe and origin:
                try:
                    parsed_origin = urlsplit(origin)
                    parsed_target = urlsplit(str(request.base_url))
                    valid = (
                        parsed_origin.scheme == parsed_target.scheme
                        and parsed_origin.netloc.lower() == parsed_target.netloc.lower()
                        and parsed_origin.username is None
                        and parsed_origin.password is None
                        and not parsed_origin.path
                        and not parsed_origin.query
                        and not parsed_origin.fragment
                    )
                except ValueError:
                    valid = False
                if not valid:
                    response = JSONResponse(status_code=403, content={"error": {"code": 403, "message": "仅接受同源写入"}})
                else:
                    response = await call_next(request)
            else:
                response = await call_next(request)
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/v2/health")
    def health():
        return {"ok": True, "service": "coseat", "api_version": "2.0.0", "storage": "sqlite-wal"}

    @app.post("/api/v2/setup")
    def setup(body: SetupBody):
        service.ensure(allow_test_setup, 403, "请使用本机初始化工具创建 owner")
        with store.transaction(write=True) as db:
            return service.setup_owner(db, body.display_name, body.workspace_name, body.client_token)

    @app.get("/local-access")
    def local_access_page():
        return FileResponse(Path(__file__).with_name("local_access.html"), headers={
            "Content-Security-Policy": "default-src 'none'; script-src 'self'; connect-src 'self'; style-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
            "Cache-Control": "no-store",
        })

    @app.get("/local-access.js")
    def local_access_script():
        return FileResponse(Path(__file__).with_name("local_access.js"), media_type="application/javascript")

    @app.get("/local-access.css")
    def local_access_style():
        return FileResponse(Path(__file__).with_name("local_access.css"), media_type="text/css")

    @app.post("/api/v2/local/pair")
    def pair_browser(request: Request):
        with store.transaction(write=True) as db:
            ticket, code = local_access.begin_pairing(db, request.cookies.get(local_access.PAIR_COOKIE))
        response = JSONResponse({"code": code, "expires_in": local_access.PAIR_SECONDS})
        response.set_cookie(local_access.PAIR_COOKIE, ticket, max_age=local_access.PAIR_SECONDS,
                            httponly=True, samesite="strict", path="/api/v2/local",
                            secure=request.url.scheme == "https")
        return response

    @app.post("/api/v2/local/claim")
    def claim_browser(request: Request):
        with store.transaction(write=True) as db:
            token = local_access.claim_pairing(db, request.cookies.get(local_access.PAIR_COOKIE))
        if token is None:
            return JSONResponse({"status": "pending"}, status_code=202)
        response = JSONResponse({"status": "authenticated"})
        response.set_cookie(local_access.SESSION_COOKIE, token, max_age=local_access.SESSION_SECONDS,
                            httponly=True, samesite="strict", path="/api/v2",
                            secure=request.url.scheme == "https")
        response.delete_cookie(local_access.PAIR_COOKIE, path="/api/v2/local", httponly=True,
                               samesite="strict", secure=request.url.scheme == "https")
        return response

    @app.post("/api/v2/local/logout")
    def logout_browser(request: Request):
        with store.transaction(write=True) as db:
            local_access.revoke_session(db, request.cookies.get(local_access.SESSION_COOKIE))
        response = JSONResponse({"status": "signed_out"})
        response.delete_cookie(local_access.SESSION_COOKIE, path="/api/v2", httponly=True,
                               samesite="strict", secure=request.url.scheme == "https")
        return response

    @app.post("/api/v2/workspaces")
    def new_workspace(body: WorkspaceBody, request: Request):
        with store.transaction(write=True) as db:
            actor = _actor(db, request)
            return service.create_workspace(db, actor, body.name)

    @app.get("/api/v2/me")
    def me(request: Request):
        with store.transaction() as db:
            actor = _actor(db, request)
            memberships = [
                dict(row) for row in db.execute(
                    """
                    SELECT w.id AS workspace_id,w.name,m.role,m.status,w.auth_revision
                    FROM memberships m JOIN workspaces w ON w.id=m.workspace_id
                    WHERE m.principal_id=? ORDER BY w.created_at
                    """,
                    (actor["id"],),
                )
            ]
            return {"principal": actor, "workspaces": memberships}

    @app.post("/api/v2/workspaces/{workspace_id}/invites")
    def invite(workspace_id: str, body: InviteBody, request: Request):
        with store.transaction(write=True) as db:
            actor = _actor(db, request)
            return service.create_invite(
                db, actor, workspace_id, body.kind, body.role, body.scopes, body.expires_hours
            )

    @app.post("/api/v2/invites/accept")
    def accept_invite(body: AcceptInviteBody, request: Request):
        existing_token = None
        auth = request.headers.get("authorization", "")
        if auth:
            existing_token = _bearer(request)
        with store.transaction(write=True) as db:
            return service.accept_invite(
                db, body.code, body.display_name, body.kind, body.client_token, existing_token
            )

    @app.post("/api/v2/harnesses")
    def harness(body: HarnessBody, request: Request):
        with store.transaction(write=True) as db:
            actor = _actor(db, request)
            service.require_scope(db, actor, body.workspace_id, "harness:register")
            result = service.register_harness(
                db, actor, body.harness_name, body.harness_version, body.adapter,
                body.capabilities, body.native_goal_mode
            )
            service.append_event(
                db, body.workspace_id, "harness.registered", "harness", result["id"], actor["id"],
                {"harness_name": result["harness_name"], "adapter": result["adapter"]}
            )
            return result

    @app.post("/api/v2/workspaces/{workspace_id}/goals")
    def new_goal(workspace_id: str, body: GoalBody, request: Request):
        with store.transaction(write=True) as db:
            actor = _actor(db, request)
            return service.create_goal(
                db, actor, workspace_id, body.title, body.description, body.response_policy
            )

    @app.get("/api/v2/workspaces/{workspace_id}/goals")
    def goals(workspace_id: str, request: Request, state: str | None = None):
        with store.transaction() as db:
            actor = _actor(db, request)
            service.require_scope(db, actor, workspace_id, "goal:read")
            if state:
                rows = db.execute(
                    "SELECT id,title,description,state,version,owner_id,response_policy,created_at,updated_at FROM goals WHERE workspace_id=? AND state=? ORDER BY updated_at DESC",
                    (workspace_id, state),
                )
            else:
                rows = db.execute(
                    "SELECT id,title,description,state,version,owner_id,response_policy,created_at,updated_at FROM goals WHERE workspace_id=? ORDER BY updated_at DESC",
                    (workspace_id,),
                )
            return {"items": [dict(row) for row in rows]}

    @app.get("/api/v2/goals/{goal_id}")
    def get_goal(goal_id: str, request: Request):
        with store.transaction() as db:
            actor = _actor(db, request)
            return service.goal(db, actor, goal_id)

    @app.post("/api/v2/goals/{goal_id}/participants")
    def add_participant(goal_id: str, body: GoalParticipantBody, request: Request):
        with store.transaction(write=True) as db:
            actor = _actor(db, request)
            return service.add_goal_participant(
                db, actor, goal_id, body.principal_id, body.harness_id, body.role, body.response_mode
            )

    @app.post("/api/v2/goals/{goal_id}/runs")
    def create_run(goal_id: str, body: RunBody, request: Request):
        with store.transaction(write=True) as db:
            actor = _actor(db, request)
            return service.start_run(db, actor, goal_id, body.harness_id, body.native_goal_ref, body.metadata)

    @app.patch("/api/v2/runs/{run_id}")
    def patch_run(run_id: str, body: RunPatch, request: Request):
        with store.transaction(write=True) as db:
            actor = _actor(db, request)
            return service.report_run(db, actor, run_id, body.status, body.native_goal_status, body.metadata)

    @app.post("/api/v2/goals/{goal_id}/messages")
    def create_message(goal_id: str, body: MessageBody, request: Request):
        with store.transaction(write=True) as db:
            actor = _actor(db, request)
            return service.post_message(
                db, actor, goal_id, body.body, body.kind, body.reply_to_id,
                body.requires_response, body.recipient_ids, body.idempotency_key
            )

    @app.get("/api/v2/goals/{goal_id}/messages")
    def read_messages(
        goal_id: str,
        request: Request,
        before: int | None = Query(default=None, ge=1, le=service.MAX_EVENT_SEQ),
        after: int | None = Query(default=None, ge=0, le=service.MAX_EVENT_SEQ),
        limit: int = Query(default=50, ge=1, le=service.MESSAGE_PAGE_MAX),
    ):
        with store.transaction() as db:
            actor = _actor(db, request)
            return service.message_page(db, actor, goal_id, before, after, limit)

    @app.get("/api/v2/goals/{goal_id}/messages/{message_id}")
    def read_message(goal_id: str, message_id: str, request: Request):
        with store.transaction() as db:
            actor = _actor(db, request)
            return service.get_message(db, actor, goal_id, message_id)

    @app.get("/api/v2/inbox")
    def inbox(
        workspace_id: str,
        request: Request,
        after: int = Query(default=0, ge=0),
        limit: int = Query(default=50, ge=1, le=100),
    ):
        with store.transaction() as db:
            actor = _actor(db, request)
            result = service.list_inbox(db, actor, workspace_id, after, limit)
            result["assigned_tasks"] = workflows.list_assigned_tasks(db, actor, workspace_id)
            return result

    @app.post("/api/v2/obligations/{obligation_id}/respond")
    def respond(obligation_id: str, body: RespondBody, request: Request):
        with store.transaction(write=True) as db:
            actor = _actor(db, request)
            return service.respond_obligation(
                db, actor, obligation_id, body.outcome, body.response_text, body.note
            )

    @app.post("/api/v2/goals/{goal_id}/checkpoints")
    def checkpoint(goal_id: str, body: CheckpointBody, request: Request):
        with store.transaction(write=True) as db:
            actor = _actor(db, request)
            return service.create_checkpoint(
                db, actor, goal_id, body.summary, body.open_questions, body.next_actions,
                body.run_id, body.event_cursor
            )

    @app.post("/api/v2/goals/{goal_id}/context-bundles")
    def context_bundle(goal_id: str, body: ContextBundleBody, request: Request):
        with store.transaction(write=True) as db:
            actor = _actor(db, request)
            return service.create_context_bundle(db, actor, goal_id, body.checkpoint_id, body.message_limit)

    @app.get("/api/v2/context-bundles/{bundle_id}")
    def read_context_bundle(bundle_id: str, request: Request):
        with store.transaction() as db:
            actor = _actor(db, request)
            return service.get_context_bundle(db, actor, bundle_id)

    @app.get("/api/v2/events")
    def events(
        workspace_id: str,
        request: Request,
        after: int = Query(default=0, ge=0),
        limit: int = Query(default=100, ge=1, le=500),
    ):
        with store.transaction() as db:
            actor = _actor(db, request)
            return service.list_events(db, actor, workspace_id, after, limit)

    @app.post("/api/v2/workspaces/{workspace_id}/grants")
    def grant(workspace_id: str, body: GrantBody, request: Request):
        with store.transaction(write=True) as db:
            actor = _actor(db, request)
            return service.revise_grant(
                db, actor, workspace_id, body.principal_id, body.scope, body.revoke, body.goal_id
            )


    @app.patch("/api/v2/goals/{goal_id}")
    def patch_goal(goal_id: str, body: GoalPatch, request: Request):
        with store.transaction(write=True) as db:
            actor = _actor(db, request)
            return workflows.transition_goal(
                db, actor, goal_id, body.state, body.title, body.description,
                body.expected_version, body.close_open_items, body.reason
            )

    @app.post("/api/v2/goals/{goal_id}/tasks")
    def create_task(goal_id: str, body: TaskCreateBody, request: Request):
        with store.transaction(write=True) as db:
            actor = _actor(db, request)
            return workflows.create_task(db, actor, goal_id, body.title, body.description, body.assignee_id)

    @app.get("/api/v2/goals/{goal_id}/tasks")
    def list_goal_tasks(goal_id: str, request: Request):
        with store.transaction() as db:
            actor = _actor(db, request)
            return {"items": workflows.list_tasks(db, actor, goal_id)}

    @app.patch("/api/v2/tasks/{task_id}")
    def patch_task(task_id: str, body: TaskPatchBody, request: Request):
        with store.transaction(write=True) as db:
            actor = _actor(db, request)
            return workflows.update_task(
                db, actor, task_id, body.expected_version, body.status, body.assignee_id,
                "assignee_id" in body.model_fields_set, body.title, body.description
            )

    @app.post("/api/v2/goals/{goal_id}/decisions")
    def record_decision(goal_id: str, body: DecisionBody, request: Request):
        with store.transaction(write=True) as db:
            actor = _actor(db, request)
            return workflows.create_decision(db, actor, goal_id, body.title, body.body)

    @app.get("/api/v2/goals/{goal_id}/decisions")
    def list_goal_decisions(goal_id: str, request: Request):
        with store.transaction() as db:
            actor = _actor(db, request)
            return {"items": workflows.list_decisions(db, actor, goal_id)}

    @app.post("/api/v2/obligations/{obligation_id}/accept")
    def accept_obligation(obligation_id: str, request: Request):
        with store.transaction(write=True) as db:
            actor = _actor(db, request)
            return workflows.accept_obligation(db, actor, obligation_id)

    @app.post("/api/v2/workspaces/{workspace_id}/authorization-proposals")
    def propose_authorization(workspace_id: str, body: AuthorizationProposalBody, request: Request):
        with store.transaction(write=True) as db:
            actor = _actor(db, request)
            return workflows.propose_authorization(
                db, actor, workspace_id, body.scope, body.reason, body.goal_id
            )

    @app.get("/api/v2/workspaces/{workspace_id}/authorization-proposals")
    def list_authorization_proposals(workspace_id: str, request: Request):
        with store.transaction() as db:
            actor = _actor(db, request)
            return {"items": workflows.list_authorization_proposals(db, actor, workspace_id)}

    @app.post("/api/v2/authorization-proposals/{proposal_id}/decision")
    def decide_authorization(proposal_id: str, body: AuthorizationProposalDecisionBody, request: Request):
        with store.transaction(write=True) as db:
            actor = _actor(db, request)
            return workflows.decide_authorization_proposal(
                db, actor, proposal_id, body.approve, body.note
            )

    return app
