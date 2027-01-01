"""Devon jobs header-only auth: no credential rides a URL, anywhere.

Before: inference-job polling took the job capability token in the
query string (``GET /v1/jobs?token=...``, batch ``?tokens=a,b``)
and the trigger webhook accepted ``?secret=`` / ``?signature=`` —
credentials leaked into server logs, browser history and referrers,
the exact class the web header-auth lane closed on console surfaces.

After: dispatch refuses credential query parameters on *every* API
route with 403 ``token_in_query`` and a migration hint, value never
echoed, even alongside valid headers. Job polling reads
``X-Job-Token`` / ``X-Job-Tokens`` headers; trigger webhooks keep
provider signature headers and envelope-body secret/signature.
Job semantics are unchanged.
"""
import json
import pathlib
import types
import unittest
import uuid

from nomorals.api.server import OWNER_PRINCIPAL, APIServer

ROOT = pathlib.Path(__file__).resolve().parents[1]
OWNER = "owner-" + "tok"


def _api():
    return APIServer(types.SimpleNamespace(), token=OWNER)


def _submit(api):
    status, payload = api.dispatch(
        "POST", "/v1/jobs",
        {"category": "image_generation", "model": "test-model",
         "prompt": "a lighthouse",
         "idempotency_token": str(uuid.uuid4())},
        {}, principal=OWNER_PRINCIPAL)
    assert status == 200, payload
    return payload["inference_job_token"]


class JobsHeaderAuthTests(unittest.TestCase):
    def setUp(self):
        self.api = _api()
        self.job_token = _submit(self.api)

    def test_query_token_refused_even_correct(self):
        status, payload = self.api.dispatch(
            "GET", "/v1/jobs", {}, {"token": self.job_token},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 403, payload)
        self.assertEqual(payload.get("code"), "token_in_query")
        self.assertIn("X-Job-Token", payload.get("error", ""))
        self.assertNotIn(self.job_token, json.dumps(payload))

    def test_query_tokens_batch_refused(self):
        status, payload = self.api.dispatch(
            "GET", "/v1/jobs", {}, {"tokens": self.job_token},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 403, payload)
        self.assertEqual(payload.get("code"), "token_in_query")
        self.assertNotIn(self.job_token, json.dumps(payload))

    def test_query_token_refused_even_with_valid_header(self):
        status, payload = self.api.dispatch(
            "GET", "/v1/jobs", {}, {"token": "whatever"},
            principal=OWNER_PRINCIPAL,
            headers={"X-Job-Token": self.job_token})
        self.assertEqual(status, 403, payload)
        self.assertEqual(payload.get("code"), "token_in_query")
        self.assertNotIn("whatever", json.dumps(payload))

    def test_header_poll_works(self):
        status, payload = self.api.dispatch(
            "GET", "/v1/jobs", {}, {}, principal=OWNER_PRINCIPAL,
            headers={"X-Job-Token": self.job_token})
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("success"))
        self.assertIn("state", payload)

    def test_header_batch_poll_works(self):
        other = _submit(self.api)
        status, payload = self.api.dispatch(
            "GET", "/v1/jobs", {}, {}, principal=OWNER_PRINCIPAL,
            headers={"X-Job-Tokens": f"{self.job_token},{other}"})
        self.assertEqual(status, 200, payload)
        self.assertEqual(len(payload.get("job_states", [])), 2)

    def test_missing_header_names_migration(self):
        status, payload = self.api.dispatch(
            "GET", "/v1/jobs", {}, {}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 400, payload)
        self.assertIn("X-Job-Token", payload.get("error", ""))
        self.assertNotIn("?token=", payload.get("error", ""))

    def test_unknown_header_token_not_echoed(self):
        status, payload = self.api.dispatch(
            "GET", "/v1/jobs", {}, {}, principal=OWNER_PRINCIPAL,
            headers={"X-Job-Token": "jinf_nope_nope"})
        self.assertEqual(status, 400, payload)
        self.assertNotIn("jinf_nope_nope", json.dumps(payload))

    def test_cancel_body_token_unchanged(self):
        status, payload = self.api.dispatch(
            "POST", "/v1/jobs/cancel",
            {"token": self.job_token, "by": "user"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("success"))


class CredentialQueryGateTests(unittest.TestCase):
    def setUp(self):
        self.api = _api()

    def test_gate_covers_every_route_and_key(self):
        for key in ("token", "tokens", "secret", "signature",
                    "api_key", "apikey", "access_token",
                    "auth_token", "password", "Token", " SECRET "):
            status, payload = self.api.dispatch(
                "GET", "/v1/jobs", {}, {key: "s3cr3t-value"},
                principal=OWNER_PRINCIPAL)
            self.assertEqual(status, 403, (key, payload))
            self.assertEqual(payload.get("code"), "token_in_query", key)
            self.assertNotIn("s3cr3t-value", json.dumps(payload))

    def test_gate_refuses_blank_and_unknown_route(self):
        status, payload = self.api.dispatch(
            "GET", "/no-such-route", {}, {"token": ""},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 403, payload)
        self.assertEqual(payload.get("code"), "token_in_query")

    def test_trigger_webhook_query_secret_refused(self):
        for query in ({"trigger": "t1", "secret": "shh"},
                      {"trigger": "t1", "signature": "sha256=abc"}):
            status, payload = self.api.dispatch(
                "POST", "/triggers/webhook", {"payload": {}}, query,
                principal=OWNER_PRINCIPAL)
            self.assertEqual(status, 403, (query, payload))
            self.assertEqual(payload.get("code"), "token_in_query")
            self.assertNotIn("shh", json.dumps(payload))
            self.assertNotIn("sha256=abc", json.dumps(payload))

    def test_non_credential_query_still_routes(self):
        status, payload = self.api.dispatch(
            "GET", "/console/parts", {}, {"session_id": "tab-1"},
            principal=OWNER_PRINCIPAL)
        # Routes (owner bridge then answers its own honest state);
        # the credential gate does not fire on session_id.
        self.assertNotEqual(payload.get("code"), "token_in_query")


class SourceShapeTests(unittest.TestCase):
    def test_no_credential_query_reads_remain(self):
        for rel in ("nomorals/api/server.py",
                    "nomorals/triggers/webhook.py"):
            src = (ROOT / rel).read_text()
            for key in ("token", "tokens", "secret", "signature"):
                self.assertNotIn(f'query.get("{key}"', src, (rel, key))
        server = (ROOT / "nomorals/api/server.py").read_text()
        self.assertIn("x-job-token", server)
        self.assertIn("_credential_query_refusal", server)

    def test_docs_name_migration(self):
        readme = (ROOT / "README.md").read_text()
        self.assertIn("X-Job-Token", readme)


if __name__ == "__main__":
    unittest.main()
