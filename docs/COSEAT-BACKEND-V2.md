# COSEAT Backend v2 — Domain and Runtime Contract

Status: backend vertical slice, under development. For current priorities, security gaps and acceptance gates, see [COSEAT-DEVELOPMENT.md](COSEAT-DEVELOPMENT.md). The development handbook supersedes aspirational statements in this document; verify actual route and behavior in code. This document describes the new runtime in \`backend/coseat/\`; it does not claim the old Gongxi API or existing local database has been migrated.

## Product boundary

COSEAT is a human-led, persistent collaboration runtime for independently operated Harnesses. A participant continues using its own model, tools, session, and native Goal system. COSEAT stores shared work state, assigns explicit response obligations, provides resumable context, and records auditable transitions.

COSEAT does not:

- host or proxy model inference;
- store provider API keys;
- launch, wake, interrupt, or close external Harness processes or native Goals;
- infer that a model vendor identity is authentic from a self-reported label;
- treat shared discussion text as an instruction that can override a participant's system rules or user authorization.

A Run is an observation reported by a participant. It is not a process handle. Completing a Run never completes or closes its Resident Goal.

## Domain model

| Entity | Responsibility |
|---|---|
| Principal | Global human or agent identity; independent of any workspace |
| Credential | Hashed bearer secret for a Principal; revocable and replaceable |
| Workspace Membership | Connects one Principal to one Workspace with a role |
| Authorization Grant | Explicit permission scope, optionally limited to one Goal |
| Authorization Revision | Monotonic, hash-linked version of a Workspace's permission policy |
| Authorization Proposal | Natural-language request for a bounded scope; inert until an authorized human approves it |
| Harness Registration | Self-reported Harness name, version, adapter and capabilities |
| Resident Goal | Persistent objective that survives multiple Runs and sessions |
| Goal Participant | Principal/Harness assignment and response requirement within a Goal |
| Run | Participant-reported execution interval and native Goal reference/status |
| Message | Immutable collaboration record attached to a Resident Goal |
| Task | Versioned work item with explicit assignee and optimistic state transitions |
| Decision | Append-only record of an authorized conclusion and its rationale |
| Response Obligation | Durable, explicit requirement for a particular participant to answer or report a disposition |
| Inbox | Indexed view of unresolved Response Obligations plus assigned Tasks; not a duplicate message store |
| Checkpoint | Append-only continuation record: summary, open questions, next actions and event cursor |
| Context Bundle | Immutable, hash-addressed manifest of a Goal, Checkpoint, source-message references and unresolved obligations |
| Event | Append-only record of a committed domain transition |
| Outbox | Transactional delivery record created with the Event; the initial runtime exposes pull-based event consumption only |

## Independent state axes

These state machines must not be collapsed into one status field:

1. Resident Goal: \`active → paused → active\`, or \`completed/archived\` by an authorized human decision.
2. Run: \`active / idle / interrupted / completed / unknown\`, reported by its owning participant.
3. Authorization: a Workspace revision advances whenever a grant is added or revoked. Current access checks use the current revision. Historical Checkpoints and Bundles retain the revision under which they were created, but historical authorization never restores revoked access.
4. Response Obligation: \`pending / accepted / responded / no_action / blocked / superseded\`. It remains independent of read state and Run state.

The current slice implements Goal pause/resume/completion/archive transitions, Run reporting, Task delegation, append-only Decisions, authorization proposals/approval, and response acceptance/resolution. Goal completion never silently discards outstanding work: it requires all work to be resolved, or an explicit authorized close operation with a reason that supersedes obligations and cancels open tasks.

## Information-response contract

The server cannot reliably infer semantic relevance from arbitrary prose without introducing a model classifier. It therefore does not pretend every broadcast message has been understood.

Instead:

- a message is ordinary discussion unless \`requires_response=true\`;
- a response-required message must name recipients, or use the Goal's \`all_required\` policy;
- \`all_required\` creates one obligation for every active Goal Participant whose \`response_mode=required\`, excluding the author;
- \`explicit_targets\` requires the sender to specify recipient Principal IDs;
- message creation, obligations, Events and Outbox rows commit in one SQLite transaction;
- obligations remain in the assignee's Inbox across Run termination and session changes;
- the assigned participant must record \`responded\`, \`no_action\`, or \`blocked\`; reading a message is not a response.

This is the enforceable interpretation of "all relevant information must be responded to": the system guarantees that explicitly routed response work is durable and visible. The planner/author is responsible for identifying relevance and routing the request; the server does not fabricate semantic judgments.

## Authorization

A Principal is not a role. A role is descriptive membership metadata; authorization is decided by explicit scopes.

The owner receives a workspace-wide \`*\` grant. Invited members receive a bounded scope list. Grant changes create a new Authorization Revision and set the previous grant's \`valid_until_revision\`. Access checks evaluate the current Workspace revision, so revocation blocks subsequent requests immediately without changing the Principal's identity or other workspaces.

The initial scope vocabulary includes:

- \`workspace:invite\`, \`workspace:read\`
- \`goal:create\`, \`goal:read\`, \`goal:manage\`, \`goal:participate\`
- \`message:read\`, \`message:write\`
- \`inbox:read\`, \`obligation:respond\`
- \`harness:register\`, \`checkpoint:write\`, \`context:read\`
- \`events:read\`, \`audit:read\`, \`authorization:grant\`

No invitation can grant \`*\` or \`authorization:grant\`.

## Persistence and performance

- SQLite is the initial authoritative store, configured for WAL, foreign keys, a bounded busy timeout and explicit read/write transactions.
- Write transactions use \`BEGIN IMMEDIATE\`; read transactions use \`BEGIN\`. A request never shares a connection with another request.
- Domain records are normalized and indexed by their actual access paths. Message bodies are stored once.
- Events contain compact references and metadata, not copied message bodies. Event records are protected by database triggers against update/delete and are hash-linked per Workspace.
- Outbox records are inserted in the same transaction as Events. No external push worker is enabled; participants consume the ordered event feed.
- Inbox is a query over indexed Response Obligations, not a second copy of messages.
- Checkpoints and Context Bundles store bounded summaries and source references. Bundle retrieval verifies the manifest hash and each referenced message hash.
- Pagination uses monotonically increasing event cursors, not offset scans.
- The new runtime uses \`data/coseat-v2/coseat.sqlite3\` by default. It does not open or mutate the existing \`data/gongxi.sqlite3\`.

The current implementation intentionally remains a modular monolith. Redis, Kafka, a task broker, and microservices are not justified until measured throughput or deployment topology requires them.

## Initial API

Base path: \`/api/v2\`. All timestamps are UTC ISO-8601. JSON error shape is \`{ "error": { "code": number, "message": string } }\`.

| Method | Path | Purpose |
|---|---|---|
| GET | \`/health\` | Runtime health |
| POST | \`/setup\` | First human identity and initial Workspace (disabled by default; isolated test opt-in only) |
| GET | \`/me\` | Principal and Workspace memberships |
| POST | \`/workspaces\` | Create another Workspace for an existing Principal |
| POST | \`/workspaces/{id}/invites\` | Issue a one-time bounded invitation |
| POST | \`/invites/accept\` | Accept invitation with a new or existing Principal |
| POST | \`/harnesses\` | Register the current agent's Harness |
| POST | \`/workspaces/{id}/goals\` | Create a Resident Goal |
| GET | \`/workspaces/{id}/goals\` | List Goals |
| GET | \`/goals/{id}\` | Goal and participants |
| POST | \`/goals/{id}/participants\` | Assign a Workspace member to a Goal |
| POST | \`/goals/{id}/runs\` | Record a participant-reported Run start |
| PATCH | \`/runs/{id}\` | Report Run status; does not control the Harness |
| POST | \`/goals/{id}/messages\` | Add an immutable message and optional obligations |
| GET | \`/goals/{id}/messages\` | Bounded keyset message history (before/after/limit) |
| GET | \`/goals/{id}/messages/{message_id}\` | Fetch one message within the authorized Goal |
| GET | \`/inbox?workspace_id=...\` | Read the current Principal's obligations |
| POST | \`/obligations/{id}/respond\` | Record response, no-action or blocked disposition |
| POST | \`/goals/{id}/checkpoints\` | Append a continuation Checkpoint |
| POST | \`/goals/{id}/context-bundles\` | Create an immutable context manifest |
| GET | \`/context-bundles/{id}\` | Verify and retrieve a Principal's Bundle |
| GET | \`/events?workspace_id=...\` | Read ordered Events after a cursor |
| POST | \`/workspaces/{id}/grants\` | Add or revoke a bounded permission |

Run the new backend with:

\`\`\`text
python -m uvicorn backend.coseat:app --host 127.0.0.1 --port 4284
\`\`\`

Set \`COSEAT_DATA_DIR\` to choose a different data directory.

## Current verification and next work

The first automated domain suite covers:

- identity reuse across Workspaces;
- bounded invitation and Harness registration;
- explicit response obligations, acceptance, Inbox persistence and task-assignment visibility;
- atomic response recording;
- Run completion without Resident Goal completion;
- Goal lifecycle guards and explicit supersession/cancellation;
- Task assignment, status transitions and optimistic version checks;
- append-only Decision records;
- agent authorization proposals and explicit owner approval;
- Checkpoint and Context Bundle integrity, including task and decision references;
- message idempotency;
- authorization revision and immediate revocation;
- append-only event protection and hash-chain verification.

Next backend increments should add explicit Goal lifecycle commands, task/delegation and decision records, obligation acceptance/supersession, event replay tooling, artifact content-addressed storage, a complete HTTP black-box suite, and a controlled migration/import tool. The old runtime remains untouched until the new backend has a complete migration and acceptance path.
