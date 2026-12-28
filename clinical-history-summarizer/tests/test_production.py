import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

os.environ["DATABASE_URL"] = "postgresql+psycopg2://test:test@127.0.0.1:1/test"

from app import auth
from app.db import models  # noqa: F401
from app.db.database import Base, get_db
from app.main import app
from app.services import extractor

NOTE = "Dry cough for a week.\nNo fever.\nStarted cetirizine 10 mg."


class ApiTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        engine = create_engine(f"sqlite:///{folder.name}/t.db", connect_args={"check_same_thread": False})
        Base.metadata.create_all(engine)
        session = sessionmaker(bind=engine)

        def database():
            with session() as db:
                yield db

        app.dependency_overrides[get_db] = database
        self.addCleanup(app.dependency_overrides.clear)
        env = mock.patch.dict(os.environ, {"APP_PASSWORD": "test-only-password"})
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(app)
        self.headers = {"Authorization": f"Bearer {auth.issue_token()}"}

    def test_extract_store_and_export(self):
        reply = json.dumps({
            "symptoms": ["cough"],
            "narrative_summary": "The doctor suspects tuberculosis and plans admission.",
        })
        with mock.patch.object(extractor, "_call_llm", return_value=(reply, "fake")):
            made = self.client.post("/extract?mode=patient", headers=self.headers,
                                    json={"patient_id": "PT-1", "raw_notes": NOTE})
        self.assertEqual(made.status_code, 200, made.text)
        body = made.json()
        for text in (body["summary"]["narrative_summary"], body["patient_friendly_summary"]):
            self.assertIn("cough", text)
            self.assertNotIn("tuberculosis", text)
        self.assertEqual(self.client.get("/summary/PT-1", headers=self.headers).status_code, 200)
        bundle = self.client.get("/summary/PT-1/fhir", headers=self.headers).json()
        self.assertEqual(bundle["resourceType"], "Bundle")

    def test_medicine_with_a_wrong_detail_is_flagged_not_dropped(self):
        reply = json.dumps({"current_medications": [{
            "drug": "cetirizine", "dose": "10 mg", "frequency": "twice daily",
            "source": {"document_id": "notes", "line_number": 1, "quoted_text": "Cetirizine 10 mg once daily."}}]})
        with mock.patch.object(extractor, "_call_llm", return_value=(reply, "fake")):
            summary, _ = extractor.extract_summary_with_sources("Cetirizine 10 mg once daily.", "PT-1")
        self.assertIn("Medicines to check in the note: cetirizine", summary.narrative_summary)

    def test_oversized_upload_is_refused(self):
        files = {"file": ("big.txt", b"a" * (5 * 1024 * 1024 + 1), "text/plain")}
        response = self.client.post("/upload-prescription", headers=self.headers, files=files)
        self.assertEqual(response.status_code, 413)

    def test_app_starts_without_a_database_and_says_so(self):
        code = (
            "from fastapi.testclient import TestClient\n"
            "from app.db import database\nfrom app.main import app\n"
            "c = TestClient(app)\n"
            "assert c.get('/health').status_code == 200\n"
            "assert c.get('/ready').status_code == 503\n"
            "try:\n    next(database.get_db())\n"
            "except Exception as e:\n    assert 'DATABASE_URL' in e.detail\n"
            "else:\n    raise AssertionError('no error')\n"
        )
        # A fresh process, with an empty value that .env cannot override.
        done = subprocess.run([sys.executable, "-c", code], env={**os.environ, "DATABASE_URL": ""},
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_security_headers_and_readiness(self):
        self.assertEqual(self.client.get("/health").headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(self.client.get("/ready").status_code, 503)
