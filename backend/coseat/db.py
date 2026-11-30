"""SQLite storage for the COSEAT runtime.

The database is deliberately normalized. Conversation bodies are stored once,
events and outbox rows contain references, and context bundles are manifests
over immutable source records rather than duplicate transcripts.
"""
from contextlib import closing, contextmanager
import os
from pathlib import Path
import sqlite3


SCHEMA_VERSION = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS principals (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('human','agent')),
    display_name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    disabled_at TEXT
);

CREATE TABLE IF NOT EXISTS credentials (
    id TEXT PRIMARY KEY,
    principal_id TEXT NOT NULL REFERENCES principals(id),
    token_hash TEXT NOT NULL UNIQUE,
    label TEXT NOT NULL DEFAULT 'default',
    created_at TEXT NOT NULL,
    expires_at TEXT,
    revoked_at TEXT
);
CREATE INDEX IF NOT EXISTS credentials_principal ON credentials(principal_id);

CREATE TABLE IF NOT EXISTS browser_pairings (
    ticket_hash TEXT PRIMARY KEY,
    code_hash TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    approved_credential_id TEXT REFERENCES credentials(id),
    claimed_at TEXT
);
CREATE INDEX IF NOT EXISTS browser_pairings_expiry ON browser_pairings(expires_at);

CREATE TABLE IF NOT EXISTS browser_sessions (
    token_hash TEXT PRIMARY KEY,
    credential_id TEXT NOT NULL REFERENCES credentials(id),
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked_at TEXT
);
CREATE INDEX IF NOT EXISTS browser_sessions_expiry ON browser_sessions(expires_at);
CREATE INDEX IF NOT EXISTS browser_sessions_credential ON browser_sessions(credential_id);

CREATE TABLE IF NOT EXISTS workspaces (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES principals(id),
    created_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','archived')),
    auth_revision INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS workspaces_created_by ON workspaces(created_by,status);

CREATE TABLE IF NOT EXISTS memberships (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    principal_id TEXT NOT NULL REFERENCES principals(id),
    role TEXT NOT NULL CHECK (role IN ('owner','coordinator','member','observer')),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','revoked')),
    joined_at TEXT NOT NULL,
    revoked_at TEXT,
    UNIQUE(workspace_id,principal_id)
);
CREATE INDEX IF NOT EXISTS memberships_principal ON memberships(principal_id,status);

CREATE TABLE IF NOT EXISTS authorization_revisions (
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    revision INTEGER NOT NULL,
    actor_id TEXT NOT NULL REFERENCES principals(id),
    policy_json TEXT NOT NULL,
    previous_hash TEXT,
    revision_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(workspace_id,revision)
);

CREATE TABLE IF NOT EXISTS authorization_grants (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    principal_id TEXT NOT NULL REFERENCES principals(id),
    scope TEXT NOT NULL,
    resource_type TEXT NOT NULL CHECK (resource_type IN ('workspace','goal')),
    resource_id TEXT NOT NULL,
    valid_from_revision INTEGER NOT NULL,
    valid_until_revision INTEGER,
    granted_by TEXT NOT NULL REFERENCES principals(id),
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS grants_lookup ON authorization_grants(
    workspace_id,principal_id,scope,valid_from_revision,valid_until_revision
);

CREATE TABLE IF NOT EXISTS invites (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    kind TEXT NOT NULL CHECK (kind IN ('human','agent')),
    role TEXT NOT NULL CHECK (role IN ('coordinator','member','observer')),
    scopes_json TEXT NOT NULL,
    code_hash TEXT NOT NULL UNIQUE,
    expires_at TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES principals(id),
    created_at TEXT NOT NULL,
    used_at TEXT
);
CREATE INDEX IF NOT EXISTS invites_workspace ON invites(workspace_id,used_at,expires_at);

CREATE TABLE IF NOT EXISTS harness_registrations (
    id TEXT PRIMARY KEY,
    principal_id TEXT NOT NULL REFERENCES principals(id),
    harness_name TEXT NOT NULL,
    harness_version TEXT NOT NULL DEFAULT '',
    adapter TEXT NOT NULL DEFAULT 'http',
    capabilities_json TEXT NOT NULL,
    native_goal_mode TEXT NOT NULL DEFAULT 'self_managed'
        CHECK (native_goal_mode IN ('self_managed','unsupported','unknown')),
    created_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    disabled_at TEXT,
    UNIQUE(principal_id,harness_name)
);
CREATE INDEX IF NOT EXISTS harness_principal ON harness_registrations(principal_id,disabled_at);

CREATE TABLE IF NOT EXISTS goals (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL CHECK (state IN ('active','paused','completed','archived')),
    version INTEGER NOT NULL,
    owner_id TEXT NOT NULL REFERENCES principals(id),
    response_policy TEXT NOT NULL CHECK (response_policy IN ('all_required','explicit_targets')),
    native_goal_policy TEXT NOT NULL DEFAULT 'harness_owned'
        CHECK (native_goal_policy = 'harness_owned'),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT
);
CREATE INDEX IF NOT EXISTS goals_workspace_state ON goals(workspace_id,state,updated_at);

CREATE TABLE IF NOT EXISTS goal_participants (
    id TEXT PRIMARY KEY,
    goal_id TEXT NOT NULL REFERENCES goals(id),
    principal_id TEXT NOT NULL REFERENCES principals(id),
    harness_id TEXT REFERENCES harness_registrations(id),
    role TEXT NOT NULL CHECK (role IN ('coordinator','contributor','reviewer','observer')),
    response_mode TEXT NOT NULL CHECK (response_mode IN ('required','optional','none')),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','removed')),
    joined_at TEXT NOT NULL,
    removed_at TEXT,
    UNIQUE(goal_id,principal_id,harness_id)
);
CREATE INDEX IF NOT EXISTS goal_participants_active ON goal_participants(goal_id,status,response_mode);
CREATE INDEX IF NOT EXISTS goal_participants_principal ON goal_participants(principal_id,status);

CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    goal_id TEXT NOT NULL REFERENCES goals(id),
    principal_id TEXT NOT NULL REFERENCES principals(id),
    harness_id TEXT REFERENCES harness_registrations(id),
    sequence INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('active','idle','interrupted','completed','unknown')),
    native_goal_ref TEXT,
    native_goal_status TEXT,
    started_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    ended_at TEXT,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    UNIQUE(goal_id,principal_id,sequence)
);
CREATE INDEX IF NOT EXISTS runs_goal ON runs(goal_id,sequence DESC);
CREATE INDEX IF NOT EXISTS runs_principal ON runs(principal_id,status,last_seen_at);

CREATE TABLE IF NOT EXISTS topics (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    goal_id TEXT REFERENCES goals(id),
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL REFERENCES principals(id),
    created_at TEXT NOT NULL,
    archived_at TEXT
);
CREATE INDEX IF NOT EXISTS topics_workspace ON topics(workspace_id,created_at DESC);
CREATE INDEX IF NOT EXISTS topics_goal ON topics(goal_id,created_at DESC);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    goal_id TEXT REFERENCES goals(id),
    topic_id TEXT REFERENCES topics(id),
    author_id TEXT NOT NULL REFERENCES principals(id),
    reply_to_id TEXT REFERENCES messages(id),
    body TEXT NOT NULL,
    body_hash TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('note','question','directive','review_request','response')),
    requires_response INTEGER NOT NULL DEFAULT 0 CHECK (requires_response IN (0,1)),
    created_at TEXT NOT NULL,
    event_seq INTEGER,
    idempotency_key TEXT,
    request_hash TEXT,
    UNIQUE(author_id,idempotency_key)
);
CREATE INDEX IF NOT EXISTS messages_goal_seq ON messages(goal_id,event_seq DESC);
CREATE INDEX IF NOT EXISTS messages_topic_seq ON messages(topic_id,event_seq DESC);
CREATE INDEX IF NOT EXISTS messages_workspace_seq ON messages(workspace_id,event_seq DESC);

CREATE TABLE IF NOT EXISTS response_obligations (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    goal_id TEXT NOT NULL REFERENCES goals(id),
    message_id TEXT NOT NULL REFERENCES messages(id),
    assignee_id TEXT NOT NULL REFERENCES principals(id),
    assignee_harness_id TEXT REFERENCES harness_registrations(id),
    state TEXT NOT NULL CHECK (state IN ('pending','accepted','responded','no_action','blocked','superseded')),
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL,
    created_seq INTEGER,
    due_at TEXT,
    responded_at TEXT,
    response_message_id TEXT REFERENCES messages(id),
    outcome_note TEXT NOT NULL DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1,
    UNIQUE(message_id,assignee_id)
);
CREATE INDEX IF NOT EXISTS obligations_inbox ON response_obligations(
    assignee_id,state,created_seq DESC
);
CREATE INDEX IF NOT EXISTS obligations_goal ON response_obligations(goal_id,state,created_seq DESC);

CREATE TABLE IF NOT EXISTS checkpoints (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    goal_id TEXT NOT NULL REFERENCES goals(id),
    run_id TEXT REFERENCES runs(id),
    principal_id TEXT NOT NULL REFERENCES principals(id),
    sequence INTEGER NOT NULL,
    goal_version INTEGER NOT NULL,
    auth_revision INTEGER NOT NULL,
    event_cursor INTEGER NOT NULL,
    summary TEXT NOT NULL,
    open_questions_json TEXT NOT NULL,
    next_actions_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(goal_id,sequence)
);
CREATE INDEX IF NOT EXISTS checkpoints_goal ON checkpoints(goal_id,sequence DESC);

CREATE TABLE IF NOT EXISTS context_bundles (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    goal_id TEXT NOT NULL REFERENCES goals(id),
    principal_id TEXT NOT NULL REFERENCES principals(id),
    checkpoint_id TEXT NOT NULL REFERENCES checkpoints(id),
    goal_version INTEGER NOT NULL,
    auth_revision INTEGER NOT NULL,
    event_cursor INTEGER NOT NULL,
    manifest_json TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS bundles_principal ON context_bundles(principal_id,created_at DESC);
CREATE INDEX IF NOT EXISTS bundles_goal ON context_bundles(goal_id,created_at DESC);


CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    goal_id TEXT NOT NULL REFERENCES goals(id),
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK (status IN ('open','assigned','in_progress','blocked','done','cancelled')),
    assignee_id TEXT REFERENCES principals(id),
    created_by TEXT NOT NULL REFERENCES principals(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    completed_at TEXT
);
CREATE INDEX IF NOT EXISTS tasks_inbox ON tasks(assignee_id,status,updated_at DESC);
CREATE INDEX IF NOT EXISTS tasks_goal ON tasks(goal_id,status,updated_at DESC);

CREATE TABLE IF NOT EXISTS decisions (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    goal_id TEXT NOT NULL REFERENCES goals(id),
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    body_hash TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES principals(id),
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS decisions_goal ON decisions(goal_id,created_at DESC);
CREATE TRIGGER IF NOT EXISTS decisions_are_immutable_update
BEFORE UPDATE ON decisions BEGIN
    SELECT RAISE(ABORT,'decisions are append-only');
END;
CREATE TRIGGER IF NOT EXISTS decisions_are_immutable_delete
BEFORE DELETE ON decisions BEGIN
    SELECT RAISE(ABORT,'decisions are append-only');
END;

CREATE TABLE IF NOT EXISTS authorization_proposals (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    target_principal_id TEXT NOT NULL REFERENCES principals(id),
    scope TEXT NOT NULL,
    goal_id TEXT REFERENCES goals(id),
    reason TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending','approved','rejected')),
    created_by TEXT NOT NULL REFERENCES principals(id),
    created_at TEXT NOT NULL,
    decided_by TEXT REFERENCES principals(id),
    decided_at TEXT,
    auth_revision INTEGER,
    decision_note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS authorization_proposals_inbox
ON authorization_proposals(workspace_id,status,created_at DESC);
CREATE INDEX IF NOT EXISTS authorization_proposals_principal
ON authorization_proposals(created_by,status,created_at DESC);

CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    event_type TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    actor_id TEXT NOT NULL REFERENCES principals(id),
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    previous_hash TEXT,
    event_hash TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS events_workspace_seq ON events(workspace_id,seq);
CREATE INDEX IF NOT EXISTS events_entity ON events(entity_type,entity_id,seq);

CREATE TABLE IF NOT EXISTS outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    event_seq INTEGER NOT NULL REFERENCES events(seq),
    channel TEXT NOT NULL DEFAULT 'pull',
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    available_at TEXT NOT NULL,
    delivered_at TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    UNIQUE(event_seq,channel)
);
CREATE INDEX IF NOT EXISTS outbox_pending ON outbox(delivered_at,available_at,id);

CREATE TRIGGER IF NOT EXISTS events_are_immutable_update
BEFORE UPDATE ON events BEGIN
    SELECT RAISE(ABORT,'events are append-only');
END;
CREATE TRIGGER IF NOT EXISTS events_are_immutable_delete
BEFORE DELETE ON events BEGIN
    SELECT RAISE(ABORT,'events are append-only');
END;
"""


class Store:
    def __init__(self, data_dir=None):
        root = Path(__file__).resolve().parents[2]
        configured = data_dir or os.environ.get("COSEAT_DATA_DIR") or root / "data" / "coseat-v2"
        self.data_dir = Path(configured).expanduser().resolve()
        self.path = self.data_dir / "coseat.sqlite3"

    def connect(self):
        connection = sqlite3.connect(
            self.path, timeout=15, check_same_thread=False, isolation_level=None
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=15000")
        connection.execute("PRAGMA synchronous=NORMAL")
        return connection

    def initialize(self):
        self.data_dir.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            current = connection.execute("PRAGMA user_version").fetchone()[0]
            if current > SCHEMA_VERSION:
                raise RuntimeError(
                    f"Database schema {current} is newer than this runtime ({SCHEMA_VERSION})"
                )
            # All migrations in this increment are additive CREATE TABLE/INDEX/TRIGGER
            # operations, so an existing v1 database is upgraded without rewriting data.
            connection.executescript(SCHEMA)
            connection.execute(f"PRAGMA user_version={SCHEMA_VERSION}")

    @contextmanager
    def transaction(self, write=False):
        connection = self.connect()
        try:
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()
