import os
import unittest
from unittest import mock

from fastapi.testclient import TestClient

# Never connected: these tests stop before any query. Set before the app loads .env.
os.environ["DATABASE_URL"] = "postgresql+psycopg2://test:test@127.0.0.1:1/test"

from app import auth
from app.main import app

PASSWORD = "test-only-password"


class LoginTests(unittest.TestCase):
    def setUp(self):
        auth._failures.clear()
        env = mock.patch.dict(os.environ, {"APP_PASSWORD": PASSWORD, "AUTH_SECRET": "test-secret"})
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(app)

    def login(self, password=PASSWORD):
        return self.client.post("/auth/login", json={"password": password})

    def get_fhir(self, token):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return self.client.get("/summary/PT-none/fhir", headers=headers).status_code

    def test_every_clinical_route_needs_a_token(self):
        open_paths = {"/health", "/ready", "/auth/login"}
        for path, methods in app.openapi()["paths"].items():
            if path in open_paths:
                continue
            for method in methods:
                with self.subTest(path=path, method=method):
                    url = path.replace("{patient_id}", "PT-1")
                    self.assertEqual(self.client.request(method, url).status_code, 401)

    def test_token_from_login_is_accepted(self):
        token = self.login().json()["token"]
        auth.require_auth(mock.Mock(credentials=token))

    def test_wrong_expired_and_forged_are_rejected(self):
        self.assertEqual(self.login("nope").status_code, 401)
        token = self.login().json()["token"]
        expires, signature = token.split(".")
        self.assertEqual(self.get_fhir(f"{int(expires) + 60}.{signature}"), 401)
        with mock.patch.object(auth.time, "time", return_value=int(expires) + 1):
            self.assertEqual(self.get_fhir(token), 401)
        os.environ["APP_PASSWORD"] = "changed"
        self.assertEqual(self.get_fhir(token), 401)

    def test_repeated_failures_are_locked_out(self):
        for _ in range(auth.MAX_FAILURES):
            self.login("nope")
        self.assertEqual(self.login().status_code, 429)

    def test_no_password_configured_refuses_everything(self):
        os.environ["APP_PASSWORD"] = ""
        self.assertEqual(self.login("").status_code, 503)
        self.assertEqual(self.get_fhir(None), 503)

    def test_cors_allows_only_listed_origins(self):
        def preflight(origin):
            return self.client.options("/extract", headers={
                "Origin": origin, "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "authorization,content-type",
            }).headers.get("access-control-allow-origin")

        self.assertEqual(preflight("http://localhost:3000"), "http://localhost:3000")
        self.assertIsNone(preflight("https://evil.example"))
