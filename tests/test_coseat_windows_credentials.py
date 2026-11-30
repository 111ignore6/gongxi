import os
from pathlib import Path
import tempfile
import unittest

from backend.coseat.db import Store
from backend.coseat import service, windows_credentials
from scripts import coseat_local


class LocalLauncherTests(unittest.TestCase):
    def test_occupied_port_is_not_replaced(self):
        with coseat_local.bind_local(0) as first:
            port = first.getsockname()[1]
            with self.assertRaises(OSError):
                coseat_local.bind_local(port)
            self.assertEqual(first.getsockname()[1], port)

    @unittest.skipUnless(os.name == "nt", "Windows CurrentUser DPAPI only")
    def test_dpapi_owner_setup_reuse_and_missing_credential(self):
        with tempfile.TemporaryDirectory() as temp:
            store = Store(temp)
            name = coseat_local.ensure_owner(store, "Owner", "Space")
            self.assertEqual(name, "Owner")
            path = Path(temp) / "owner.dpapi"
            token = windows_credentials.load(path)
            self.assertNotIn(token.encode(), path.read_bytes())
            with store.transaction() as db:
                actor = service.authenticate(db, token)
                principal_id = actor["id"]
            # A subsequent launch needs no input or a new credential.
            self.assertEqual(coseat_local.ensure_owner(store), "Owner")
            self.assertEqual(windows_credentials.load(path), token)
            with store.transaction() as db:
                self.assertEqual(service.authenticate(db, token)["id"], principal_id)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM principals").fetchone()[0], 1)
            path.unlink()
            with self.assertRaises(RuntimeError):
                coseat_local.ensure_owner(store, "Replacement")
            with store.transaction() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM principals").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
