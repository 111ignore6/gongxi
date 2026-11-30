import tempfile
import unittest
from backend.coseat.db import Store
from backend.coseat import service, local_access


class LocalAccessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(self.temp.name)
        self.store.initialize()
        with self.store.transaction(write=True) as db:
            self.owner = service.setup_owner(db, "Owner", "Workspace")
    def tearDown(self):
        self.temp.cleanup()

    def test_pair_claim_restart_and_credential_revocation(self):
        with self.store.transaction(write=True) as db:
            ticket, code = local_access.begin_pairing(db)
            self.assertIsNone(local_access.claim_pairing(db, ticket))
            local_access.approve_pairing(db, self.owner["token"], code)
            with self.assertRaises(service.DomainError):
                local_access.claim_pairing(db, code)
            session = local_access.claim_pairing(db, ticket)
            with self.assertRaises(service.DomainError):
                local_access.claim_pairing(db, ticket)
            with self.assertRaises(service.DomainError):
                service.authenticate(db, session)
        restarted = Store(self.temp.name)
        restarted.initialize()
        with restarted.transaction() as db:
            self.assertEqual(local_access.authenticate_session(db, session)["id"],
                             self.owner["principal"]["id"])
        with restarted.transaction(write=True) as db:
            db.execute("UPDATE credentials SET revoked_at=? WHERE principal_id=?",
                       (service.now(), self.owner["principal"]["id"]))
        with restarted.transaction() as db:
            with self.assertRaises(service.DomainError):
                local_access.authenticate_session(db, session)

    def test_agent_cannot_approve_and_session_logout(self):
        with self.store.transaction(write=True) as db:
            owner = service.authenticate(db, self.owner["token"])
            invite = service.create_invite(db, owner, self.owner["workspace"]["id"],
                                           "agent", "member", list(service.DEFAULT_MEMBER_SCOPES))
            agent = service.accept_invite(db, invite["code"], "Agent", "agent")
            ticket, code = local_access.begin_pairing(db)
            with self.assertRaises(service.DomainError) as error:
                local_access.approve_pairing(db, agent["token"], code)
            self.assertEqual(error.exception.status_code, 403)
            local_access.approve_pairing(db, self.owner["token"], code)
            session = local_access.claim_pairing(db, ticket)
            local_access.revoke_session(db, session)
            with self.assertRaises(service.DomainError):
                local_access.authenticate_session(db, session)

    def test_expired_and_replaced_pairings(self):
        with self.store.transaction(write=True) as db:
            ticket, code = local_access.begin_pairing(db)
            second, next_code = local_access.begin_pairing(db, ticket)
            with self.assertRaises(service.DomainError):
                local_access.approve_pairing(db, self.owner["token"], code)
            db.execute("UPDATE browser_pairings SET expires_at='2000-01-01T00:00:00Z'")
            with self.assertRaises(service.DomainError):
                local_access.approve_pairing(db, self.owner["token"], next_code)
            with self.assertRaises(service.DomainError):
                local_access.claim_pairing(db, second)


if __name__ == "__main__":
    unittest.main()
