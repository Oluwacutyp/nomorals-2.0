"""Wave 6 worker E: api department corporation + systemic learning wiring.

Hermetic: fake contexts, fake sessions/providers, tmp NM_HOME.
No network, no credentials, no real traffic.  Runnable under both
pytest and unittest.
"""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

_TMP = tempfile.mkdtemp(prefix="nm-w6e-tests-")
os.environ["NM_HOME"] = str(Path(_TMP) / "nm-home")


def _stats(department: str) -> dict:
    from nomorals.core.department_learning import department_learning_stats, flush

    flush(timeout=5.0)
    return department_learning_stats(department)


def _delta(before: dict, after: dict, key: str) -> int:
    return int(after.get(key, 0)) - int(before.get(key, 0))


def _proof_server():
    from nomorals.api.department import _proof_server as make

    return make()


class ApiDepartmentTests(unittest.TestCase):
    def test_standalone_proof(self):
        from nomorals.api.department import self_proof

        proof = self_proof()
        failed = [c for c in proof["checks"] if not c["ok"]]
        self.assertTrue(proof["ok"], failed)

    def test_qa_and_health(self):
        from nomorals.api.department import api_health, qa_self_check

        self.assertTrue(qa_self_check()["ok"])
        health = api_health(_proof_server())
        self.assertTrue(health["ok"])
        self.assertGreaterEqual(health["route_count"], 20)
        self.assertIn("learning", health["specialists"])

    def test_catalog_openapi_and_routes(self):
        from nomorals.api.department import catalog, openapi_document

        server = _proof_server()
        cat = catalog(server)
        paths = {(r["method"], r["path"]) for r in cat["routes"]}
        for route in [("GET", "/api"), ("GET", "/api/status"),
                      ("GET", "/api/health"), ("GET", "/api/metrics"),
                      ("GET", "/api/catalog"), ("GET", "/api/openapi"),
                      ("GET", "/api/doctor"), ("GET", "/api/learning"),
                      ("POST", "/api/batch")]:
            self.assertIn(route, paths)
        doc = openapi_document(server)
        self.assertEqual(doc["openapi"], "3.1.0")
        self.assertIn("/api/batch", doc["paths"])
        self.assertNotIn("security", doc["paths"]["/live"]["get"])
        status, payload = server.dispatch("GET", "/api", {}, {})
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        status, payload = server.dispatch("GET", "/api/openapi", {}, {})
        self.assertEqual(status, 200)
        self.assertIn("paths", payload)

    def test_dispatch_learning_true_labels(self):
        from nomorals.api.server import Principal
        from nomorals.core.policy import CapabilitySet

        server = _proof_server()
        before = _stats("api")
        status, _ = server.dispatch("GET", "/api/status", {}, {})
        self.assertEqual(status, 200)
        empty = Principal(name="w6-empty", grant=CapabilitySet.none())
        status, _ = server.dispatch("GET", "/api/metrics", {}, {},
                                    principal=empty)
        self.assertEqual(status, 403)
        status, _ = server.dispatch("GET", "/w6-no-such-route", {}, {})
        self.assertEqual(status, 404)
        # /live does no work and must not be recorded.
        status, _ = server.dispatch("GET", "/live", {}, {})
        self.assertEqual(status, 200)
        after = _stats("api")
        self.assertEqual(_delta(before, after, "successes"), 1)
        self.assertEqual(_delta(before, after, "denied"), 1)
        self.assertEqual(_delta(before, after, "failures"), 1)
        actions = {a["action"] for a in after["actions"]}
        self.assertIn("GET <unmatched>", actions)
        self.assertNotIn("GET /live", actions)

    def test_batch_parallel_order_and_isolation(self):
        from nomorals.api.department import dispatch_batch
        from nomorals.api.server import OWNER_PRINCIPAL

        server = _proof_server()

        @server.route("POST", "/w6/sleep",
                      description="wave6 test slow route")
        def _sleep(body, query):
            time.sleep(0.15)
            return {"ok": True, "n": body.get("n")}

        requests = [{"method": "POST", "path": "/w6/sleep",
                     "body": {"n": i}, "key": f"w6-{i}"}
                    for i in range(6)]
        requests.append({"method": "GET", "path": "/w6-missing"})
        started = time.monotonic()
        batch = dispatch_batch(server, requests,
                               principal=OWNER_PRINCIPAL, workers=7)
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 0.7)  # serial would be 0.9s+
        self.assertEqual([r["payload"].get("n")
                          for r in batch["results"][:6]],
                         list(range(6)))
        self.assertEqual(batch["results"][6]["status"], 404)
        self.assertEqual(batch["failures"], 1)

    def test_batch_route_and_nested_refusal(self):
        from nomorals.api.server import OWNER_PRINCIPAL

        server = _proof_server()
        status, payload = server.dispatch(
            "POST", "/api/batch",
            {"requests": [{"method": "GET", "path": "/api/health"},
                          {"method": "POST", "path": "/api/batch"}]},
            {}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200)
        self.assertEqual(payload["results"][0]["status"], 200)
        self.assertEqual(payload["results"][1]["status"], 400)

    def test_register_tool_spec(self):
        from nomorals.api.department import TOOL_SPEC, register_tool

        registered = {}

        class FakeRegistry:
            def register(self, name, **kwargs):
                def decorator(fn):
                    registered[name] = (fn, kwargs)
                    return fn
                return decorator

        fn = register_tool(FakeRegistry(), _proof_server())
        self.assertIn(TOOL_SPEC["name"], registered)
        self.assertTrue(fn(action="status")["ok"])
        self.assertTrue(fn(action="catalog")["ok"])
        self.assertFalse(fn(action="bogus")["ok"])

    def test_ledger_migration_and_quarantine(self):
        from nomorals.api.department import ApiLedger

        with tempfile.TemporaryDirectory() as tmp:
            ledger = ApiLedger(tmp)
            self.assertTrue(ledger.save()["ok"])
            self.assertTrue(ApiLedger(tmp).summary()["exists"])
            path = Path(tmp) / "api_department" / "ledger.json"
            path.write_text('{"calls": 2}', encoding="utf-8")
            self.assertIn("migrated", ApiLedger(tmp).recovered)
            path.write_text("{broken", encoding="utf-8")
            rebuilt = ApiLedger(tmp)
            self.assertIn("quarantined", rebuilt.recovered)
            self.assertTrue(list(path.parent.glob(
                "ledger.json.corrupt-*")))


class LearningWiringTests(unittest.TestCase):
    def test_documents_parse_success_and_failure(self):
        from nomorals.documents import parse_bytes
        from nomorals.documents.errors import DocumentError

        before = _stats("documents")
        doc = parse_bytes(b"hello wave six\n", filename="note.txt")
        self.assertTrue(doc.sections or doc.format)
        with self.assertRaises(DocumentError):
            parse_bytes(b"\x00\x01\x02\x03", filename="blob.zzz9")
        after = _stats("documents")
        self.assertGreaterEqual(_delta(before, after, "successes"), 1)
        self.assertGreaterEqual(_delta(before, after, "failures"), 1)

    def test_voice_speak_and_transcribe(self):
        from nomorals.voice.stt import UniversalSTT
        from nomorals.voice.tts import UniversalTTS

        before = _stats("voice")

        class FakeTTS(UniversalTTS):
            def _speak_impl(self, *args, **kwargs):
                return {"path": "/tmp/x.wav", "bytes": 10,
                        "backend": "fake"}

        with tempfile.TemporaryDirectory() as tmp:
            tts = FakeTTS(backend="system", voices_dir=tmp)
            self.assertEqual(tts.speak("hi")["backend"], "fake")
            with self.assertRaises(RuntimeError):
                UniversalTTS(backend="bogus-w6",
                             voices_dir=tmp).speak("hi")

            stt = UniversalSTT(backend="faster-whisper")
            stt._impl = SimpleNamespace(
                name="fake",
                transcribe=lambda path, language="en", **kw: {
                    "text": "hello", "backend": "fake",
                    "segments": []})
            stt._loaded = True
            audio = Path(tmp) / "a.wav"
            audio.write_bytes(b"RIFF")
            self.assertEqual(stt.transcribe(str(audio))["text"],
                             "hello")
            with self.assertRaises(RuntimeError):
                UniversalSTT(backend="bogus-w6").transcribe(str(audio))

        after = _stats("voice")
        self.assertGreaterEqual(_delta(before, after, "successes"), 2)
        self.assertGreaterEqual(_delta(before, after, "failures"), 2)

    def test_security_audit_success_and_failure(self):
        from nomorals.security import audit_service
        from nomorals.security.audit_report import AuditBook
        from nomorals.security.audit_service import AuditService

        before = _stats("security")
        with tempfile.TemporaryDirectory() as tmp:
            service = AuditService(AuditBook(Path(tmp)).load(),
                                   osv_enabled=False)
            result = {"target": "https://example.com",
                      "findings": [], "checks_run": ["headers"],
                      "notes": [], "started_at": time.time(),
                      "finished_at": time.time()}
            with mock.patch.object(audit_service, "scan_url",
                                   return_value=result):
                finished = service.run_web_scan("https://example.com")
            self.assertEqual(finished["kind"], "web")
            with mock.patch.object(
                    audit_service, "scan_url",
                    side_effect=RuntimeError("scan exploded")):
                with self.assertRaises(RuntimeError):
                    service.run_web_scan("https://example.com")
        after = _stats("security")
        self.assertGreaterEqual(_delta(before, after, "successes"), 1)
        self.assertGreaterEqual(_delta(before, after, "failures"), 1)

    def test_builders_build_and_verify(self):
        from nomorals.builders import build_and_verify

        before = _stats("builders")
        with tempfile.TemporaryDirectory() as tmp:
            report = build_and_verify("cli_tool", "w6app", tmp,
                                      steps=["scaffold"])
            self.assertTrue(report.ok, report.summary())
            broken = build_and_verify("bogus-kind-w6", "w6bad", tmp,
                                      steps=["scaffold"])
            self.assertFalse(broken.ok)
            with self.assertRaises(ValueError):
                build_and_verify("cli_tool", "w6none", tmp, steps=[])
        after = _stats("builders")
        self.assertGreaterEqual(_delta(before, after, "successes"), 1)
        self.assertGreaterEqual(_delta(before, after, "failures"), 2)

    def test_browser_navigate_success_and_failure(self):
        from nomorals.browser.service import Tab
        from nomorals.core.errors import ToolError

        before = _stats("browser")

        class FakeSession:
            url = ""
            title = "Example"
            _raw = ""

            def open(self, url):
                self.url = url
                return {"ok": True, "status": 200}

        tab = Tab("w6-t1", "w6", FakeSession())
        self.assertEqual(
            tab.navigate("https://example.com/x?secret=1")["status"],
            200)

        class BoomSession(FakeSession):
            def open(self, url):
                raise ToolError("dns exploded")

        with self.assertRaises(Exception):
            Tab("w6-t2", "w6", BoomSession()).navigate(
                "https://example.com/")
        after = _stats("browser")
        self.assertGreaterEqual(_delta(before, after, "successes"), 1)
        self.assertGreaterEqual(_delta(before, after, "failures"), 1)
        details = " ".join(
            str(f.get("detail", ""))
            for f in after.get("recent_failures", []))
        self.assertNotIn("secret=1", details)

    def test_connectors_request_with_retry_labels(self):
        from nomorals.connectors.base import (
            ConnectorAuthError,
            ConnectorError,
            ConnectorRateLimitError,
            request_with_retry,
        )

        before = _stats("connectors")
        self.assertEqual(
            request_with_retry(lambda: "ok", op="w6-ok"), "ok")

        def auth():
            raise ConnectorAuthError("bad key")

        with self.assertRaises(ConnectorAuthError):
            request_with_retry(auth, op="w6-auth")

        def limited():
            raise ConnectorRateLimitError("slow down")

        with self.assertRaises(ConnectorError):
            request_with_retry(limited, op="w6-rate", max_attempts=1)
        after = _stats("connectors")
        self.assertGreaterEqual(_delta(before, after, "successes"), 1)
        self.assertGreaterEqual(_delta(before, after, "denied"), 2)

    def test_llm_chat_complete_success_and_failure(self):
        from nomorals.llm.base import LLMResponse, Message
        from nomorals.llm.providers.mock import MockProvider
        from nomorals.llm.router import LLMRouter

        before = _stats("llm")
        router = LLMRouter()
        router.add(MockProvider(model="w6"), primary=True, name="w6")
        self.assertTrue(router.chat([Message.user("hi")]).ok)
        self.assertTrue(router.complete("hi").ok)

        class Failing(MockProvider):
            def chat(self, messages, params=None, **kw):
                return LLMResponse(text="", provider=self.name,
                                   model=self.model,
                                   error="upstream exploded",
                                   failure_class="server")

        broken = LLMRouter()
        broken.add(Failing(model="w6bad"), primary=True, name="w6bad")
        self.assertFalse(broken.chat([Message.user("hi")]).ok)
        empty = LLMRouter()
        self.assertFalse(empty.chat([Message.user("hi")]).ok)
        after = _stats("llm")
        self.assertGreaterEqual(_delta(before, after, "successes"), 2)
        self.assertGreaterEqual(_delta(before, after, "failures"), 2)


if __name__ == "__main__":
    unittest.main()
