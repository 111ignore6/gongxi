"""Local browser pairing and separate, revocable browser sessions.

Only a locally authenticated human owner may approve a browser pairing.
Pairing codes identify requests, not identities or credentials.
"""
from datetime import datetime, timedelta, timezone
import secrets

from . import service
from .security import digest, issue_token

SESSION_COOKIE = "coseat_v2_session"
PAIR_COOKIE = "coseat_v2_pair"
PAIR_SECONDS = 300
SESSION_SECONDS = 7 * 24 * 3600


def expires(seconds):
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat(
        timespec="milliseconds").replace("+00:00", "Z")


def begin_pairing(db, previous_ticket=None):
    now = service.now()
    db.execute("DELETE FROM browser_pairings WHERE expires_at<=?", (now,))
    if previous_ticket:
        db.execute("DELETE FROM browser_pairings WHERE ticket_hash=? AND claimed_at IS NULL",
                   (digest(previous_ticket),))
    active = db.execute(
        "SELECT COUNT(*) FROM browser_pairings WHERE claimed_at IS NULL AND expires_at>?", (now,)
    ).fetchone()[0]
    service.ensure(active < 20, 429, "配对请求过多，请稍后重试")
    ticket = issue_token()
    # Eight random hex digits; the code alone cannot claim the browser session.
    while True:
        code = secrets.token_hex(4).upper()
        if not db.execute("SELECT 1 FROM browser_pairings WHERE code_hash=?", (digest(code),)).fetchone():
            break
    db.execute("INSERT INTO browser_pairings(ticket_hash,code_hash,created_at,expires_at) VALUES(?,?,?,?)",
               (digest(ticket), digest(code), now, expires(PAIR_SECONDS)))
    return ticket, code


def _valid_credential(db, credential_id):
    row = db.execute(
        """SELECT p.id,p.kind,p.display_name,p.disabled_at,c.id AS credential_id,
                  c.expires_at,c.revoked_at
           FROM credentials c JOIN principals p ON p.id=c.principal_id WHERE c.id=?""",
        (credential_id,),
    ).fetchone()
    service.ensure(row is not None and row["revoked_at"] is None and row["disabled_at"] is None
                   and (row["expires_at"] is None or row["expires_at"] > service.now()),
                   401, "本机身份凭证无效或已失效")
    return {key: row[key] for key in ("id", "kind", "display_name", "credential_id")}


def approve_pairing(db, owner_token, code):
    actor = service.authenticate(db, owner_token)
    service.ensure(actor["kind"] == "human", 403, "只有本机人类 owner 可以批准浏览器")
    owner = db.execute(
        "SELECT 1 FROM memberships WHERE principal_id=? AND role='owner' AND status='active'",
        (actor["id"],),
    ).fetchone()
    service.ensure(owner is not None, 403, "当前身份不是有效 owner")
    row = db.execute("SELECT * FROM browser_pairings WHERE code_hash=?", (digest(code.strip().upper()),)).fetchone()
    service.ensure(row is not None and row["expires_at"] > service.now()
                   and row["claimed_at"] is None, 404, "配对请求不存在或已过期")
    service.ensure(row["approved_credential_id"] is None, 409, "配对已批准")
    db.execute("UPDATE browser_pairings SET approved_credential_id=? WHERE ticket_hash=?",
               (actor["credential_id"], row["ticket_hash"]))


def claim_pairing(db, ticket):
    service.ensure(ticket and len(ticket) <= 128, 401, "浏览器尚未发起配对")
    row = db.execute("SELECT * FROM browser_pairings WHERE ticket_hash=?", (digest(ticket),)).fetchone()
    service.ensure(row is not None and row["expires_at"] > service.now()
                   and row["claimed_at"] is None, 401, "配对已失效，请重新发起")
    if row["approved_credential_id"] is None:
        return None
    actor = _valid_credential(db, row["approved_credential_id"])
    token = issue_token()
    now = service.now()
    db.execute("DELETE FROM browser_sessions WHERE expires_at<=?", (now,))
    db.execute("INSERT INTO browser_sessions(token_hash,credential_id,created_at,expires_at) VALUES(?,?,?,?)",
               (digest(token), actor["credential_id"], now, expires(SESSION_SECONDS)))
    db.execute("UPDATE browser_pairings SET claimed_at=? WHERE ticket_hash=?", (now, row["ticket_hash"]))
    return token


def authenticate_session(db, token):
    service.ensure(token and len(token) <= 128, 401, "浏览器会话无效")
    row = db.execute("SELECT * FROM browser_sessions WHERE token_hash=?", (digest(token),)).fetchone()
    service.ensure(row is not None and row["revoked_at"] is None and row["expires_at"] > service.now(),
                   401, "浏览器会话已过期或退出")
    return _valid_credential(db, row["credential_id"])


def revoke_session(db, token):
    if token and len(token) <= 128:
        db.execute("UPDATE browser_sessions SET revoked_at=? WHERE token_hash=? AND revoked_at IS NULL",
                   (service.now(), digest(token)))
