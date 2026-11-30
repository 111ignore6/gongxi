import sqlite3
import tempfile
import unittest

from backend.coseat.db import Store
from backend.coseat import service


class CoseatBackendV2Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(self.temp.name)
        self.store.initialize()
        with self.store.transaction(write=True) as db:
            self.owner_result = service.setup_owner(
                db, "Owner", "Research Space", "O" * 43
            )
        with self.store.transaction() as db:
            self.owner = service.authenticate(db, self.owner_result["token"])
        with self.store.transaction(write=True) as db:
            invite = service.create_invite(
                db, self.owner, self.owner_result["workspace"]["id"], "agent", "member",
                list(service.DEFAULT_MEMBER_SCOPES)
            )
            self.agent_invite = invite["code"]
        with self.store.transaction(write=True) as db:
            joined = service.accept_invite(
                db, self.agent_invite, "Analyst Harness", "agent", "A" * 43
            )
            self.agent_token = joined["token"]
            self.agent_id = joined["principal"]["id"]
        with self.store.transaction() as db:
            self.agent = service.authenticate(db, self.agent_token)
        with self.store.transaction(write=True) as db:
            service.require_scope(
                db, self.agent, self.owner_result["workspace"]["id"], "harness:register"
            )
            self.harness = service.register_harness(
                db, self.agent, "Example Harness", "1.0", "http",
                ["read", "write", "native-goal"], "self_managed"
            )
        with self.store.transaction(write=True) as db:
            self.goal = service.create_goal(
                db, self.owner, self.owner_result["workspace"]["id"],
                "Build a reliable analysis", "A persistent shared objective."
            )
            self.participant = service.add_goal_participant(
                db, self.owner, self.goal["id"], self.agent_id,
                self.harness["id"], "contributor", "required"
            )

    def tearDown(self):
        self.temp.cleanup()

    def test_response_obligations_inbox_and_atomic_response(self):
        with self.store.transaction(write=True) as db:
            posted = service.post_message(
                db, self.owner, self.goal["id"],
                "Please review the assumptions and identify missing evidence.",
                "review_request", requires_response=True
            )
            self.assertEqual(len(posted["obligations"]), 1)
            obligation_id = posted["obligations"][0]["id"]

        with self.store.transaction() as db:
            inbox = service.list_inbox(db, self.agent, self.owner_result["workspace"]["id"])
            self.assertEqual(len(inbox["items"]), 1)
            self.assertEqual(inbox["items"][0]["id"], obligation_id)
            self.assertEqual(inbox["items"][0]["message_body"],
                             "Please review the assumptions and identify missing evidence.")

        with self.store.transaction(write=True) as db:
            result = service.respond_obligation(
                db, self.agent, obligation_id, "responded",
                "I reviewed the assumptions. Two sources are missing."
            )
            self.assertEqual(result["state"], "responded")
            self.assertIsNotNone(result["response_message_id"])

        with self.store.transaction() as db:
            inbox = service.list_inbox(db, self.agent, self.owner_result["workspace"]["id"])
            self.assertEqual(inbox["items"], [])
            original = db.execute(
                "SELECT state,response_message_id FROM response_obligations WHERE id=?",
                (obligation_id,)
            ).fetchone()
            self.assertEqual(original["state"], "responded")
            self.assertEqual(original["response_message_id"], result["response_message_id"])

    def test_run_lifecycle_does_not_control_resident_goal(self):
        with self.store.transaction(write=True) as db:
            run = service.start_run(
                db, self.agent, self.goal["id"], self.harness["id"],
                native_goal_ref="native-goal://my-harness/goal-17"
            )
            completed = service.report_run(db, self.agent, run["id"], "completed", "completed")
            self.assertEqual(completed["status"], "completed")
            goal = db.execute("SELECT state FROM goals WHERE id=?", (self.goal["id"],)).fetchone()
            self.assertEqual(goal["state"], "active")

    def test_checkpoint_and_immutable_context_bundle(self):
        with self.store.transaction(write=True) as db:
            run = service.start_run(db, self.agent, self.goal["id"], self.harness["id"])
            service.post_message(
                db, self.owner, self.goal["id"], "Initial shared context.", "note"
            )
            checkpoint = service.create_checkpoint(
                db, self.agent, self.goal["id"],
                "The objective is active; source verification remains open.",
                ["Verify source B"], ["Collect source B"], run["id"]
            )
            bundle = service.create_context_bundle(db, self.agent, self.goal["id"], checkpoint["id"])
            self.assertEqual(bundle["manifest"]["checkpoint"]["id"], checkpoint["id"])
            fetched = service.get_context_bundle(db, self.agent, bundle["id"])
            self.assertEqual(fetched["content_hash"], bundle["content_hash"])
            self.assertEqual(fetched["message_contents"][0]["body"], "Initial shared context.")
            self.assertTrue(service.verify_event_chain(db, self.owner_result["workspace"]["id"])["valid"])

    def test_message_idempotency_and_event_immutability(self):
        with self.store.transaction(write=True) as db:
            first = service.post_message(
                db, self.owner, self.goal["id"], "One logical write.", idempotency_key="write-001"
            )
            replay = service.post_message(
                db, self.owner, self.goal["id"], "One logical write.", idempotency_key="write-001"
            )
            self.assertFalse(first["idempotent_replay"])
            self.assertTrue(replay["idempotent_replay"])
            self.assertEqual(first["message"]["id"], replay["message"]["id"])
            with self.assertRaises(service.DomainError) as raised:
                service.post_message(
                    db, self.owner, self.goal["id"], "Different content.", idempotency_key="write-001"
                )
            self.assertEqual(raised.exception.status_code, 409)

        with self.store.transaction(write=True) as db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE events SET event_type='tampered' WHERE workspace_id=?",
                           (self.owner_result["workspace"]["id"],))

    def test_authorization_revision_revokes_immediately(self):
        with self.store.transaction(write=True) as db:
            before = db.execute(
                "SELECT auth_revision FROM workspaces WHERE id=?",
                (self.owner_result["workspace"]["id"],)
            ).fetchone()[0]
            result = service.revise_grant(
                db, self.owner, self.owner_result["workspace"]["id"],
                self.agent_id, "message:write", revoke=True
            )
            self.assertGreater(result["revision"], before)
            with self.assertRaises(service.DomainError) as raised:
                service.require_scope(
                    db, self.agent, self.owner_result["workspace"]["id"], "message:write"
                )
            self.assertEqual(raised.exception.status_code, 403)

    def test_one_identity_can_join_multiple_workspaces(self):
        with self.store.transaction(write=True) as db:
            workspace = service.create_workspace(db, self.agent, "Second Space")
            self.assertEqual(workspace["auth_revision"], 1)
        with self.store.transaction() as db:
            memberships = db.execute(
                "SELECT COUNT(*) FROM memberships WHERE principal_id=?", (self.agent_id,)
            ).fetchone()[0]
            self.assertEqual(memberships, 2)

    def test_inviter_cannot_delegate_scope_it_does_not_hold(self):
        ws = self.owner_result["workspace"]["id"]
        with self.store.transaction(write=True) as db:
            service.revise_grant(db, self.owner, ws, self.agent_id, "workspace:invite")
            with self.assertRaises(service.DomainError) as raised:
                service.create_invite(db, self.agent, ws, "agent", "member", ["goal:manage"])
            self.assertEqual(raised.exception.status_code, 403)
            invite = service.create_invite(db, self.agent, ws, "agent", "member", ["message:read"])
        with self.store.transaction(write=True) as db:
            service.revise_grant(db, self.owner, ws, self.agent_id, "message:read", revoke=True)
        with self.assertRaises(service.DomainError) as raised:
            with self.store.transaction(write=True) as db:
                service.accept_invite(db, invite["code"], "New", "agent")
        self.assertEqual(raised.exception.status_code, 403)
        with self.store.transaction() as db:
            row = db.execute("SELECT used_at FROM invites WHERE id=?", (invite["id"],)).fetchone()
            self.assertIsNone(row["used_at"])

    def test_grant_requires_human_and_matching_goal_workspace(self):
        ws = self.owner_result["workspace"]["id"]
        with self.store.transaction(write=True) as db:
            with self.assertRaises(service.DomainError) as raised:
                service.revise_grant(db, self.owner, ws, self.agent_id, "authorization:grant")
            self.assertEqual(raised.exception.status_code, 403)
            other = service.create_workspace(db, self.agent, "Agent Space")
            with self.assertRaises(service.DomainError) as raised:
                service.revise_grant(db, self.agent, other["id"], self.agent_id, "message:read")
            self.assertEqual(raised.exception.status_code, 403)
            with self.assertRaises(service.DomainError) as raised:
                service.revise_grant(db, self.owner, ws, self.agent_id, "goal:manage",
                                     goal_id="not-in-workspace")
            self.assertEqual(raised.exception.status_code, 404)

    def test_message_cursor_pages_and_concurrent_append(self):
        goal_id = self.goal["id"]
        with self.store.transaction(write=True) as db:
            messages = [service.post_message(db, self.owner, goal_id, f"Message {i}")["message"]
                        for i in range(12)]
        with self.store.transaction() as db:
            latest = service.message_page(db, self.agent, goal_id, limit=5)
            self.assertEqual([m["id"] for m in latest["items"]], [m["id"] for m in messages[7:]])
            self.assertTrue(latest["has_more"])
            self.assertEqual(latest["next_cursor"], latest["oldest_seq"])
            self.assertNotIn("idempotency_key", latest["items"][0])
        with self.store.transaction(write=True) as db:
            appended = service.post_message(db, self.owner, goal_id, "New arrival")["message"]
        with self.store.transaction() as db:
            older = service.message_page(db, self.agent, goal_id, before=latest["next_cursor"], limit=5)
            self.assertEqual([m["id"] for m in older["items"]], [m["id"] for m in messages[2:7]])
            oldest = service.message_page(db, self.agent, goal_id, before=older["next_cursor"], limit=5)
            self.assertEqual([m["id"] for m in oldest["items"]], [m["id"] for m in messages[:2]])
            self.assertFalse(oldest["has_more"])
            new = service.message_page(db, self.agent, goal_id, after=latest["newest_seq"])
            self.assertEqual([m["id"] for m in new["items"]], [appended["id"]])
            self.assertEqual(new["next_cursor"], appended["event_seq"])
            empty = service.message_page(db, self.agent, goal_id, after=new["next_cursor"])
            self.assertFalse(empty["has_more"])
            self.assertEqual(empty["next_cursor"], appended["event_seq"])
            self.assertEqual(service.get_message(db, self.agent, goal_id, messages[0]["id"])["body"],
                             "Message 0")
            with self.assertRaises(service.DomainError) as raised:
                service.message_page(db, self.agent, goal_id, before=10, after=0)
            self.assertEqual(raised.exception.status_code, 422)

    def test_message_page_byte_budget_and_permission(self):
        goal_id = self.goal["id"]
        body = "界" * 20000
        with self.store.transaction(write=True) as db:
            ids = [service.post_message(db, self.owner, goal_id, body)["message"]["id"] for _ in range(9)]
        with self.store.transaction() as db:
            latest = service.message_page(db, self.agent, goal_id, limit=100)
            self.assertEqual(len(latest["items"]), 4)
            self.assertLessEqual(latest["body_bytes"], service.MESSAGE_PAGE_BODY_BYTES)
            self.assertTrue(latest["has_more"])
            first = service.message_page(db, self.agent, goal_id, after=0, limit=100)
            self.assertEqual([m["id"] for m in first["items"]], ids[:4])
            second = service.message_page(db, self.agent, goal_id, after=first["next_cursor"], limit=100)
            self.assertEqual([m["id"] for m in second["items"]], ids[4:8])
        with self.store.transaction(write=True) as db:
            service.revise_grant(db, self.owner, self.goal["workspace_id"], self.agent_id,
                                 "message:read", revoke=True)
        with self.store.transaction() as db:
            for action in (lambda: service.message_page(db, self.agent, goal_id),
                           lambda: service.get_message(db, self.agent, goal_id, ids[0])):
                with self.assertRaises(service.DomainError) as raised:
                    action()
                self.assertEqual(raised.exception.status_code, 403)

    def test_cross_workspace_message_idempotency_conflict_and_isolation(self):
        with self.store.transaction(write=True) as db:
            first = service.post_message(db, self.owner, self.goal["id"], "First", idempotency_key="same")
            second_ws = service.create_workspace(db, self.owner, "Second")
            second_goal = service.create_goal(db, self.owner, second_ws["id"], "Second Goal")
            with self.assertRaises(service.DomainError) as raised:
                service.post_message(db, self.owner, second_goal["id"], "Second", idempotency_key="same")
            self.assertEqual(raised.exception.status_code, 409)
            second = service.post_message(db, self.owner, second_goal["id"], "Second")
        with self.store.transaction() as db:
            with self.assertRaises(service.DomainError) as raised:
                service.get_message(db, self.owner, self.goal["id"], second["message"]["id"])
            self.assertEqual(raised.exception.status_code, 404)
            with self.assertRaises(service.DomainError) as raised:
                service.message_page(db, self.agent, second_goal["id"])
            self.assertEqual(raised.exception.status_code, 403)
            plan = db.execute(
                "EXPLAIN QUERY PLAN SELECT body FROM messages WHERE goal_id=? AND event_seq<? "
                "AND event_seq>0 ORDER BY event_seq DESC LIMIT ?", (self.goal["id"], 100, 51)
            ).fetchall()
            description = " ".join(row[3] for row in plan)
            self.assertIn("messages_goal_seq", description)
            self.assertNotIn("TEMP B-TREE", description.upper())


if __name__ == "__main__":
    unittest.main()
