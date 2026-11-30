"""Exercise the actual ASGI server over loopback HTTP; no httpx dependency."""
import http.client
from http.cookies import SimpleCookie
import json
import socket
import tempfile
import threading
import time
import unittest

import uvicorn
from backend.coseat.api import create_app
from backend.coseat import local_access, service


class LocalAccessHttpTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = create_app(self.temp.name)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(("127.0.0.1", 0))
        self.addCleanup(self.sock.close)
        self.port = self.sock.getsockname()[1]
        self.origin = f"http://127.0.0.1:{self.port}"
        self.server = uvicorn.Server(uvicorn.Config(
            self.app, host="127.0.0.1", port=self.port, log_level="critical",
            access_log=False, proxy_headers=False, lifespan="on",
        ))
        self.thread = threading.Thread(target=self.server.run,
                                       kwargs={"sockets": [self.sock]}, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_server)
        deadline = time.monotonic() + 10
        while not self.server.started and self.thread.is_alive() and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertTrue(self.server.started, "test server failed to start")

    def stop_server(self):
        self.server.should_exit = True
        self.thread.join(timeout=10)
        if self.thread.is_alive():
            self.server.force_exit = True
            self.thread.join(timeout=2)

    def request(self, method, path, headers=None, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            h = dict(headers or {})
            if body is not None:
                body = json.dumps(body).encode()
                h["Content-Type"] = "application/json"
            conn.request(method, path, body=body, headers=h)
            res = conn.getresponse()
            raw = res.read()
            cookies = SimpleCookie()
            for key, value in res.getheaders():
                if key.lower() == "set-cookie":
                    cookies.load(value)
            return res.status, raw, cookies
        finally:
            conn.close()

    def test_real_http_initialization_pairing_and_session(self):
        prefix = "/api/v2"
        origin = {"Origin": self.origin}
        status, _, _ = self.request("POST", prefix + "/setup",
                                    body={"display_name": "Attacker", "workspace_name": "Space"})
        self.assertEqual(status, 403)
        self.assertEqual(self.request("GET", prefix + "/health", {"Host": "invalid.example"})[0], 403)
        self.assertEqual(self.request("POST", prefix + "/local/pair")[0], 403)
        self.assertEqual(self.request("POST", prefix + "/local/pair",
                                      {"Origin": "https://invalid.example"})[0], 403)
        self.assertEqual(self.request("GET", "/local-access")[0], 404)
        with self.app.state.store.transaction(write=True) as db:
            owner = service.setup_owner(db, "Owner", "Space")
        status, body, cookies = self.request("POST", prefix + "/local/pair", origin)
        self.assertEqual(status, 200)
        code = json.loads(body)["code"]
        ticket = cookies[local_access.PAIR_COOKIE]
        self.assertTrue(ticket["httponly"])
        self.assertEqual(ticket["samesite"].lower(), "strict")
        self.assertNotIn(ticket.value.encode(), body)
        pair_headers = dict(origin, Cookie=f"{ticket.key}={ticket.value}")
        self.assertEqual(self.request("POST", prefix + "/local/claim", pair_headers)[0], 202)
        with self.app.state.store.transaction(write=True) as db:
            local_access.approve_pairing(db, owner["token"], code)
        self.assertEqual(self.request("POST", prefix + "/local/claim", origin)[0], 401)
        status, body, cookies = self.request("POST", prefix + "/local/claim", pair_headers)
        self.assertEqual(status, 200)
        session = cookies[local_access.SESSION_COOKIE]
        self.assertTrue(session["httponly"])
        self.assertEqual(session["samesite"].lower(), "strict")
        self.assertNotIn(session.value.encode(), body)
        self.assertEqual(self.request("POST", prefix + "/local/claim", pair_headers)[0], 401)
        headers = {"Cookie": f"{session.key}={session.value}"}
        status, body, _ = self.request("GET", prefix + "/me", headers)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["principal"]["id"], owner["principal"]["id"])
        self.assertEqual(self.request("POST", prefix + "/workspaces", headers,
                                      {"name": "Denied"})[0], 403)
        self.assertEqual(self.request("POST", prefix + "/workspaces", dict(headers, **origin),
                                      {"name": "Allowed"})[0], 200)
        self.assertEqual(self.request("POST", prefix + "/local/logout", dict(headers, **origin))[0], 200)
        self.assertEqual(self.request("GET", prefix + "/me", headers)[0], 401)
        self.assertEqual(self.request("GET", prefix + "/me",
                                      {"Authorization": "Bearer " + owner["token"]})[0], 200)


if __name__ == "__main__":
    unittest.main()
