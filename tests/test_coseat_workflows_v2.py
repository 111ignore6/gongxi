import sqlite3
import tempfile
import unittest

from backend.coseat.db import Store
from backend.coseat import service, workflows


class CoseatWorkflowV2Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(self.temp.name)
        self.store.initialize()
        with self.store.transaction(write=True) as db:
            owner_result = service.setup_owner(db, "Owner", "Workspace", "O" * 43)
            self.owner_token = owner_result["token"]
            self.workspace_id = owner_result["workspace"]["id"]
        with self.store.transaction() as db:
            self.owner = service.authenticate(db, self.owner_token)
        with self.store.transaction(write=True) as db:
            invite = service.create_invite(
                db, self.owner, self.workspace_id, "agent", "member",
                list(service.DEFAULT_MEMBER_SCOPES)
            )
            joined = service.accept_invite(db, invite["code"], "Planner", "agent", "A" * 43)
            self.agent_token = joined["token"]
            self.agent_id = joined["principal"]["id"]
        with self.store.transaction() as db:
            self.agent = service.authenticate(db, self.agent_token)
        with self.store.transaction(write=True) as db:
            self.goal = service.create_goal(
                db, self.owner, self.workspace_id, "COSEAT runtime", "Long-running objective"
            )
            self.harness = service.register_harness(
                db, self.agent, "Native Harness", "2.0", "http",
                ["goal-mode", "http"], "self_managed"
            )
            service.add_goal_participant(
                db, self.owner, self.goal["id"], self.agent_id,
                self.harness["id"], "contributor", "required"
            )

    def tearDown(self):
        self.temp.cleanup()

    def test_assigned_task_is_visible_and_uses_optimistic_versioning(self):
        with self.store.transaction(write=True) as db:
            task = workflows.create_task(
                db, self.owner, self.goal["id"], "Inspect the protocol", "Check edge cases", self.agent_id
            )
            self.assertEqual(task["status"], "assigned")
            inbox_tasks = workflows.list_assigned_tasks(db, self.agent, self.workspace_id)
            self.assertEqual([item["id"] for item in inbox_tasks], [task["id"]])

        with self.store.transaction(write=True) as db:
            updated = workflows.update_task(
                db, self.agent, task["id"], expected_version=1, status="in_progress"
            )
            self.assertEqual(updated["status"], "in_progress")
            self.assertEqual(updated["version"], 2)

        with self.store.transaction(write=True) as db:
            with self.assertRaises(service.DomainError) as raised:
                workflows.update_task(
                    db, self.agent, task["id"], expected_version=1, status="done"
                )
            self.assertEqual(raised.exception.status_code, 409)
            done = workflows.update_task(
                db, self.agent, task["id"], expected_version=2, status="done"
            )
            self.assertEqual(done["status"], "done")
            self.assertEqual(done["version"], 3)

    def test_goal_cannot_complete_with_open_work_without_explicit_supersession(self):
        with self.store.transaction(write=True) as db:
            message = service.post_message(
                db, self.owner, self.goal["id"], "Please provide a review.",
                "review_request", requires_response=True
            )
            task = workflows.create_task(
                db, self.owner, self.goal["id"], "Review the data", "Review assigned evidence", self.agent_id
            )
            with self.assertRaises(service.DomainError) as raised:
                workflows.transition_goal(
                    db, self.owner, self.goal["id"], state="completed", expected_version=1
                )
            self.assertEqual(raised.exception.status_code, 409)

            completed = workflows.transition_goal(
                db, self.owner, self.goal["id"], state="completed", expected_version=1,
                close_open_items=True, reason="Owner explicitly closed the remaining work."
            )
            self.assertEqual(completed["state"], "completed")
            self.assertEqual(completed["superseded_obligations"], 1)
            self.assertEqual(completed["cancelled_tasks"], 1)
            obligation = db.execute(
                "SELECT state FROM response_obligations WHERE message_id=?",
                (message["message"]["id"],)
            ).fetchone()
            task_row = db.execute("SELECT status FROM tasks WHERE id=?", (task["id"],)).fetchone()
            self.assertEqual(obligation["state"], "superseded")
            self.assertEqual(task_row["status"], "cancelled")

            archived = workflows.transition_goal(
                db, self.owner, self.goal["id"], state="archived", expected_version=2
            )
            self.assertEqual(archived["state"], "archived")
            self.assertEqual(archived["version"], 3)

    def test_agent_can_request_scope_but_cannot_grant_itself(self):
        with self.store.transaction(write=True) as db:
            proposal = workflows.propose_authorization(
                db, self.agent, self.workspace_id, "goal:manage",
                "I need to coordinate task assignment and review scheduling.", self.goal["id"]
            )
            self.assertEqual(proposal["status"], "pending")
            with self.assertRaises(service.DomainError) as raised:
                service.require_scope(db, self.agent, self.workspace_id, "goal:manage", self.goal["id"])
            self.assertEqual(raised.exception.status_code, 403)

        with self.store.transaction(write=True) as db:
            approved = workflows.decide_authorization_proposal(
                db, self.owner, proposal["id"], True, "Approved for this Goal only."
            )
            self.assertEqual(approved["status"], "approved")
            self.assertIsNotNone(approved["auth_revision"])
            service.require_scope(db, self.agent, self.workspace_id, "goal:manage", self.goal["id"])
            with self.assertRaises(service.DomainError) as raised:
                service.require_scope(db, self.agent, self.workspace_id, "goal:manage")
            self.assertEqual(raised.exception.status_code, 403)

    def test_decisions_are_append_only(self):
        with self.store.transaction(write=True) as db:
            decision = workflows.create_decision(
                db, self.owner, self.goal["id"], "Use explicit obligations",
                "Only explicitly routed information creates a response obligation."
            )
            self.assertEqual(decision["body_hash"], service.sha256(decision["body"]))
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE decisions SET body='rewritten' WHERE id=?", (decision["id"],))
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("DELETE FROM decisions WHERE id=?", (decision["id"],))

    def test_obligation_acceptance_is_separate_from_reading_and_response(self):
        with self.store.transaction(write=True) as db:
            posted = service.post_message(
                db, self.owner, self.goal["id"], "Please assess the trade-off.",
                "question", requires_response=True
            )
            obligation_id = posted["obligations"][0]["id"]
            accepted = workflows.accept_obligation(db, self.agent, obligation_id)
            replay = workflows.accept_obligation(db, self.agent, obligation_id)
            self.assertEqual(accepted["state"], "accepted")
            self.assertTrue(replay["idempotent_replay"])
            resolved = service.respond_obligation(
                db, self.agent, obligation_id, "responded", "I recommend the simpler protocol."
            )
            self.assertEqual(resolved["state"], "responded")



    def test_context_bundle_carries_task_and_decision_state(self):
        with self.store.transaction(write=True) as db:
            task = workflows.create_task(
                db, self.owner, self.goal["id"], "Gather source material", "Collect primary references", self.agent_id
            )
            decision = workflows.create_decision(
                db, self.owner, self.goal["id"], "Prefer primary sources",
                "Use original records before secondary commentary."
            )
            checkpoint = service.create_checkpoint(
                db, self.agent, self.goal["id"], "Collecting evidence and comparing sources.",
                ["Confirm source provenance"], ["Collect annual reports"]
            )
            bundle = service.create_context_bundle(
                db, self.agent, self.goal["id"], checkpoint["id"]
            )
            self.assertEqual(bundle["manifest"]["open_tasks"][0]["id"], task["id"])
            self.assertEqual(bundle["manifest"]["decisions"][0]["id"], decision["id"])
            fetched = service.get_context_bundle(db, self.agent, bundle["id"])
            self.assertEqual(fetched["decision_contents"][0]["id"], decision["id"])
            self.assertEqual(fetched["decision_contents"][0]["body"], decision["body"])

if __name__ == "__main__":
    unittest.main()
