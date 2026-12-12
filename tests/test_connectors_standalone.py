"""Standalone-grade tests for the connectors + integrations round.

Covers the census gaps closed here (all HTTP mocked — no network):

* limits: every cap env-driven, unlimited by default where it is ours
* paginate: unlimited by default, env cap respected
* registry: all 37 connectors load; status is honest with no keys
  (never connected, never a fake live status); health_snapshot
  separates configured from live-proven
* YouTube resumable uploads (session + 308 resume + completion)
* Wise fund_transfer (POST /v1/transfers/{id}/payments)
* Jumia consignment create / update / stock (GPM)
* AWS S3 multipart upload (create / parts / complete / abort)
* Dropbox upload sessions (start / append / finish)
* AudD / Leonardo / MQTT caps via limits
* integrations.stt façade delegates to voice.stt (no duplication)
* voice_integration whisper-api refuses honestly without a key
* chat /connectors + /integrations (designed replies, buttons,
  copyable commands, confirm-gated disconnect)
* CLI nm connectors search/describe/categories/limits + nm integrations
* brain tools connector_describe + integration_list/status +
  service_status configured-vs-live states
"""

from __future__ import annotations

import asyncio
import json
import os
import unittest
import urllib.parse
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

import pytest

from nomorals.accounts.vault import CredentialVault
from nomorals.core.policy import CapabilitySet
from nomorals.agents.partner.runtime_system import RuntimeSystemMixin
from nomorals.connectors import limits as _limits
from nomorals.connectors.base import ConnectorError, paginate
from nomorals.connectors.registry import (
    health_snapshot,
    list_connectors,
)
from nomorals.storage.db import Database


def _vault() -> CredentialVault:
    return CredentialVault(Database(":memory:"), master_passphrase="test")


class _Base(unittest.TestCase):
    """unittest-native helpers (pytest fixtures don't inject into
    unittest.TestCase methods)."""

    def tmp_path(self) -> Path:
        import shutil
        import tempfile
        td = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, td, True)
        return td

    def setenv(self, name: str, value: str) -> None:
        import os
        old = os.environ.get(name)
        os.environ[name] = value
        if old is None:
            self.addCleanup(os.environ.pop, name, None)
        else:
            self.addCleanup(os.environ.__setitem__, name, old)

    def delenv(self, name: str) -> None:
        import os
        old = os.environ.get(name)
        os.environ.pop(name, None)
        if old is not None:
            self.addCleanup(os.environ.__setitem__, name, old)

    def chat_vault(self) -> CredentialVault:
        self.setenv("NM_VAULT_PASSPHRASE", "test")
        for var in ("LEONARDO_API_KEY", "NOTION_TOKEN"):
            self.delenv(var)
        return _vault()


class FakeResponse:
    def __init__(self, status: int = 200, payload: Any = None,
                 headers: dict[str, str] | None = None) -> None:
        self.status = status
        self._payload = payload
        self.headers = headers or {}

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    @property
    def text(self) -> str:
        return json.dumps(self._payload)

    def json(self) -> Any:
        return self._payload


class FakeHttp:
    """Scripted stand-in for HttpClient. No network."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, Any, Any]] = []
        self.routes: list[tuple[str, str, FakeResponse]] = []
        self.script: list[FakeResponse] = []

    def route(self, method: str, path: str, response: FakeResponse) -> None:
        self.routes.append((method.upper(), path, response))

    def _dispatch(self, method: str, url: str, payload: Any = None,
                  **kw: Any) -> FakeResponse:
        self.calls.append((method.upper(), url, payload, kw.get("headers")))
        if self.script:
            return self.script.pop(0)
        for rm, rp, resp in sorted(self.routes, key=lambda r: -len(r[1])):
            if rm == method.upper() and rp in url:
                return resp
        return FakeResponse(404, {"ok": False, "description": "not mocked"})

    def get(self, url: str, **kw: Any) -> FakeResponse:
        params = kw.pop("params", None) or {}
        if params:
            sep = "&" if "?" in url else "?"
            if isinstance(params, dict):
                url = f"{url}{sep}{urllib.parse.urlencode(params)}"
            else:
                url = f"{url}{sep}{urllib.parse.urlencode(params)}"
        return self._dispatch("GET", url, None, **kw)

    def post_json(self, url: str, payload: Any, **kw: Any) -> FakeResponse:
        return self._dispatch("POST", url, payload, **kw)

    def post_form(self, url: str, form: Any, **kw: Any) -> FakeResponse:
        return self._dispatch("POST", url, form, **kw)

    def request(self, method: str, url: str, **kw: Any) -> FakeResponse:
        return self._dispatch(method, url, kw.get("data"), **kw)


# ── limits + paginate ──────────────────────────────────────────────────

class TestLimits(_Base):
    def test_defaults(self) -> None:
        for var in ("NM_CONNECTOR_MAX_PAGES", "NM_AUDD_MAX_FILE_BYTES",
                    "NM_LEONARDO_MAX_DIMENSION", "NM_MQTT_BACKOFF_CAP_S"):
            self.delenv(var)
        self.assertEqual(_limits.max_pages(), 0)  # unlimited
        self.assertEqual(_limits.audd_max_file_bytes(), 10 * 1024 * 1024)
        self.assertEqual(_limits.leonardo_max_dimension(), 2048)
        self.assertEqual(_limits.mqtt_backoff_cap_s(), 300.0)

    def test_env_overrides_and_junk(self) -> None:
        self.setenv("NM_CONNECTOR_MAX_PAGES", "7")
        self.assertEqual(_limits.max_pages(), 7)
        self.setenv("NM_CONNECTOR_MAX_PAGES", "junk")
        self.assertEqual(_limits.max_pages(), 0)
        self.setenv("NM_CONNECTOR_MAX_PAGES", "-3")
        self.assertEqual(_limits.max_pages(), 0)
        self.setenv("NM_AUDD_MAX_FILE_BYTES", "0")
        self.assertEqual(_limits.audd_max_file_bytes(), 0)  # unlimited
        self.setenv("NM_LEONARDO_MAX_DIMENSION", "1024")
        self.assertEqual(_limits.leonardo_max_dimension(), 1024)

    def test_limits_table_covers_every_setting(self) -> None:
        rows = _limits.limits_table()
        names = {r["setting"] for r in rows}
        self.assertIn("NM_CONNECTOR_MAX_PAGES", names)
        self.assertIn("NM_YOUTUBE_UPLOAD_CHUNK_MB", names)
        self.assertIn("NM_AWS_MULTIPART_THRESHOLD_MB", names)
        self.assertIn("NM_DROPBOX_SESSION_THRESHOLD_MB", names)
        self.assertTrue(all(r["value"] and r["scope"] for r in rows))


class TestPaginate(_Base):
    def test_unlimited_by_default(self) -> None:
        os.environ.pop("NM_CONNECTOR_MAX_PAGES", None)
        seen = []

        def fetch(page: int, per_page: int) -> list[int]:
            seen.append(page)
            return [page] if page <= 120 else []

        out = list(paginate(fetch, style="page", per_page=1))
        self.assertEqual(out, list(range(1, 121)))
        self.assertEqual(seen, list(range(1, 122)))

    def test_env_cap_respected(self) -> None:
        self.setenv("NM_CONNECTOR_MAX_PAGES", "3")

        def fetch(page: int, per_page: int) -> list[int]:
            return [page]

        self.assertEqual(
            list(paginate(fetch, style="page", per_page=1)), [1, 2, 3])

    def test_explicit_max_pages_still_works(self) -> None:
        def fetch(url: str = "") -> tuple[list[int], dict[str, str]]:
            return [1], {"link": '<https://x/more>; rel="next"'}

        self.assertEqual(
            list(paginate(fetch, style="link", max_pages=5)), [1] * 5)


# ── registry honesty ─────────────────────────────────────────────────

class TestRegistryHonesty(_Base):
    def test_all_connectors_load_and_report_not_connected(self) -> None:
        from nomorals.connectors import create_connector

        vault = _vault()
        http = FakeHttp()
        infos = list_connectors()
        self.assertEqual(len(infos), 37)
        for info in infos:
            conn = create_connector(info["id"], vault, http=http)
            try:
                st = conn.status()
            except ConnectorError:
                continue  # an honest raise is fine; a fake True is not
            self.assertFalse(st.connected, info["id"])
            self.assertIsNone(conn._load_credential())

    def test_health_snapshot_separates_configured_from_live(self) -> None:
        from nomorals.connectors.base import ConnectorStatus

        class _Fake:
            def __init__(self, vault, http=None):
                self.name = "Fake"

            def _load_credential(self):
                return object()  # configured…

            def status(self):
                return ConnectorStatus(connected=False,
                                       detail="live check failed")

        class _Bare:
            def __init__(self, vault, http=None):
                self.name = "Bare"

            def _load_credential(self):
                return None  # …vs not configured at all

            def status(self):
                return ConnectorStatus(connected=False,
                                       detail="not connected")

        def factory(cid, vault):
            return _Fake(vault) if cid == "fake" else _Bare(vault)

        snap = health_snapshot(_vault(), ids=["fake", "bare"],
                               factory=factory)
        by_id = {d["id"]: d for d in snap["details"]}
        self.assertEqual(snap["connected"], 0)
        self.assertTrue(by_id["fake"]["configured"])
        self.assertFalse(by_id["bare"]["configured"])
        self.assertIn("live check failed", by_id["fake"]["detail"])


# ── YouTube resumable ────────────────────────────────────────────────

class TestYouTubeResumable(_Base):
    def _conn(self, http):
        from nomorals.connectors.youtube import YouTubeConnector
        conn = YouTubeConnector(_vault(), http=http)
        conn._google_access_token = lambda: "tok"  # noqa: SLF001
        return conn

    def test_resumable_session_with_308_resume(self) -> None:
        tmp_path = self.tmp_path()
        video = tmp_path / "v.mp4"
        video.write_bytes(b"0123456789ABCDEFGHIJ")  # 20 bytes
        http = FakeHttp()
        session_url = "https://upload.example/session/1"
        http.script = [
            # POST session → Location
            FakeResponse(200, {}, headers={"location": session_url}),
            # PUT chunk 1 → 308, server has bytes 0-7
            FakeResponse(308, {}, headers={"range": "bytes=0-7"}),
            # PUT chunk 2 (resume at 8) → 308, server has bytes 0-15
            FakeResponse(308, {}, headers={"range": "bytes=0-15"}),
            # PUT final chunk → 200 with the video
            FakeResponse(200, {"id": "vid-1",
                               "snippet": {"title": "T"},
                               "status": {"privacyStatus": "private"}}),
        ]
        conn = self._conn(http)
        out = conn.upload_video_resumable(
            video, "T", confirmed=True, chunk_mb=1)
        # 1 MiB chunks over a 20-byte file, but the scripted 308s make
        # the server acknowledge only 8 bytes, then 16, then the final
        # PUT completes: 3 chunks, resumed twice, never restarted.
        self.assertEqual(out["video_id"], "vid-1")
        self.assertEqual(out["bytes"], 20)
        self.assertEqual(out["chunks"], 3)

    def test_resumable_chunks_and_resume_offsets(self) -> None:
        tmp_path = self.tmp_path()
        video = tmp_path / "v.mp4"
        video.write_bytes(b"0123456789ABCDEFGHIJ")  # 20 bytes
        http = FakeHttp()
        session_url = "https://upload.example/session/1"
        calls: list[tuple[str, str, Any, Any]] = []

        def _request(method, url, **kw):
            calls.append((method, url, kw.get("data"), kw.get("headers")))
            if method == "POST":
                return FakeResponse(
                    200, {}, headers={"location": session_url})
            # PUT: first chunk stalls at 8, second at 16, third completes
            headers = kw.get("headers", {})
            if headers.get("Content-Range", "").startswith("bytes 0-7/"):
                return FakeResponse(308, {}, headers={"range": "bytes=0-7"})
            if headers.get("Content-Range", "").startswith("bytes 8-15/"):
                return FakeResponse(308, {}, headers={"range": "bytes=0-15"})
            return FakeResponse(200, {"id": "vid-2",
                                      "snippet": {"title": "T"},
                                      "status": {"privacyStatus": "private"}})

        http.request = _request  # type: ignore[method-assign]
        conn = self._conn(http)
        out = conn._upload_resumable_now(
            {"file": str(video), "title": "T", "description": "",
             "tags": [], "privacy": "private", "category_id": "22",
             "size": 20},
            chunk_bytes=8)
        self.assertEqual(out["video_id"], "vid-2")
        # 8-byte chunks; each 308 resumes from the server's Range:
        # 0-7 stalls at 8, 8-15 stalls at 16, 16-19 completes.
        self.assertEqual(out["chunks"], 3)
        ranges = [c[3]["Content-Range"] for c in calls
                  if c[0] == "PUT"]
        self.assertEqual(ranges, ["bytes 0-7/20", "bytes 8-15/20",
                                  "bytes 16-19/20"])

    def test_upload_video_routes_large_files_to_resumable(
            self) -> None:
        tmp_path = self.tmp_path()
        self.setenv("NM_YOUTUBE_MULTIPART_MAX_MB", "0")
        video = tmp_path / "v.mp4"
        video.write_bytes(b"0123456789")
        http = FakeHttp()
        http.route("POST", "uploadType=resumable",
                   FakeResponse(200, {},
                                headers={"location": "https://up/s/1"}))
        http.route("PUT", "https://up/s/1",
                   FakeResponse(200, {"id": "vid-9",
                                      "snippet": {"title": "T"},
                                      "status": {"privacyStatus": "private"}}))
        conn = self._conn(http)
        out = conn.upload_video(video, "T", confirmed=True)
        self.assertEqual(out["video_id"], "vid-9")


# ── Wise funding ─────────────────────────────────────────────────────

class TestWiseFunding(_Base):
    def _connected(self):
        from nomorals.connectors.wise import WiseConnector
        http = FakeHttp()
        conn = WiseConnector(_vault(), http=http)
        http.route("GET", "/v1/profiles",
                   FakeResponse(200, [{"id": 111, "type": "personal"}]))
        self.assertTrue(conn.connect(token="<redacted>").ok)
        return conn, http

    def test_fund_transfer_posts_payments(self) -> None:
        conn, http = self._connected()
        http.route("POST", "/v1/transfers/42/payments",
                   FakeResponse(200, {"id": 42, "status": "processing",
                                      "type": "BALANCE"}))
        out = conn.fund_transfer(42, confirmed=True)
        self.assertEqual(out["status"], "processing")
        method, url, body, _ = http.calls[-1]
        self.assertEqual(method, "POST")
        self.assertIn("/v1/transfers/42/payments", url)
        self.assertEqual(body, {"type": "BALANCE"})

    def test_fund_transfer_rejects_bad_type(self) -> None:
        conn, _http = self._connected()
        with self.assertRaises(ConnectorError):
            conn.fund_transfer(42, funding_type="CASH", confirmed=True)

    def test_fund_transfer_needs_id(self) -> None:
        conn, _http = self._connected()
        with self.assertRaises(ConnectorError):
            conn.fund_transfer(0, confirmed=True)


# ── Jumia consignment ────────────────────────────────────────────────

class TestJumiaConsignment(_Base):
    _TOKENS = {"access_token": "access-123", "refresh_token": "refresh-456",
               "expires_in": 3600}
    _SHOPS = {"shops": [{"shopId": "s-1", "name": "Shop One"}]}

    def _conn(self):
        from nomorals.connectors.jumia import JUMIA_API_BASE, JumiaConnector
        http = FakeHttp()
        vault = _vault()
        http.route("POST", f"{JUMIA_API_BASE}/token",
                   FakeResponse(200, dict(self._TOKENS)))
        http.route("GET", f"{JUMIA_API_BASE}/shops",
                   FakeResponse(200, dict(self._SHOPS)))
        conn = JumiaConnector(vault, http=http)
        conn.connect(client_id="client-1", refresh_token="<redacted>")
        return conn, http

    def test_create_consignment_order(self) -> None:
        from nomorals.connectors.jumia import JUMIA_API_BASE
        conn, http = self._conn()
        http.route("POST", f"{JUMIA_API_BASE}/consignment-order",
                   FakeResponse(201, {"purchaseOrderNumber": "PO-1"}))
        out = conn.create_consignment_order(
            "s-1", "NG", "2026-12-20 10:00:00",
            [{"sku": "SKU-1", "quantity": 5}])
        self.assertEqual(out["purchaseOrderNumber"], "PO-1")
        method, url, body, _ = http.calls[-1]
        self.assertEqual(method, "POST")
        self.assertEqual(body["shopId"], "s-1")
        self.assertEqual(body["businessClientCode"], "NG")
        self.assertEqual(body["products"], [{"sku": "SKU-1", "quantity": 5}])

    def test_create_validates_products(self) -> None:
        from nomorals.connectors.jumia import JumiaError
        conn, _http = self._conn()
        with self.assertRaises(JumiaError):
            conn.create_consignment_order("s-1", "NG", "2026-12-20 10:00:00",
                                          [])
        with self.assertRaises(JumiaError):
            conn.create_consignment_order("s-1", "NG", "2026-12-20 10:00:00",
                                          [{"sku": "X", "quantity": 0}])
        with self.assertRaises(JumiaError):
            conn.create_consignment_order(
                "s-1", "NG", "2026-12-20 10:00:00",
                [{"sku": f"S-{i}", "quantity": 1} for i in range(2001)])

    def test_update_and_stock(self) -> None:
        from nomorals.connectors.jumia import JUMIA_API_BASE
        conn, http = self._conn()
        http.route("PATCH", f"{JUMIA_API_BASE}/consignment-order/PO-1",
                   FakeResponse(200, {"purchaseOrderNumber": "PO-1"}))
        http.route("GET", f"{JUMIA_API_BASE}/consignment-stock",
                   FakeResponse(200, {"stock": []}))
        out = conn.update_consignment_order("PO-1", shipped=True)
        self.assertEqual(out["purchaseOrderNumber"], "PO-1")
        method, url, body, _ = http.calls[-1]
        self.assertEqual(method, "PATCH")
        self.assertEqual(json.loads(body), {"shipped": True})
        stock = conn.list_consignment_stock(shop_id="s-1", sku="SKU-1")
        self.assertEqual(stock, {"stock": []})

    def test_capabilities_advertise_consignment(self) -> None:
        conn, _http = self._conn()
        caps = conn.capabilities()
        self.assertIn("consignment", caps["can"])
        self.assertNotIn("consignment", caps["cannot"])


# ── AWS multipart ────────────────────────────────────────────────────

class FakeS3:
    def __init__(self, fail_part: bool = False) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.fail_part = fail_part

    def put_object(self, **kw):
        self.calls.append(("put_object", kw))
        return {"ETag": '"put-etag"'}

    def create_multipart_upload(self, **kw):
        self.calls.append(("create_multipart_upload", kw))
        return {"UploadId": "up-1"}

    def upload_part(self, **kw):
        self.calls.append(("upload_part", kw))
        if self.fail_part:
            raise RuntimeError("boom")
        return {"ETag": f'"etag-{kw["PartNumber"]}"'}

    def complete_multipart_upload(self, **kw):
        self.calls.append(("complete_multipart_upload", kw))
        return {"ETag": '"final-etag"'}

    def abort_multipart_upload(self, **kw):
        self.calls.append(("abort_multipart_upload", kw))
        return {}


class TestAWSMultipart(_Base):
    def _conn(self, s3):
        from nomorals.connectors.aws import AWSConnector
        conn = AWSConnector(_vault(), http=FakeHttp())
        conn._client = lambda service, region="": s3  # noqa: SLF001
        return conn

    def test_small_file_still_single_put(self) -> None:
        tmp_path = self.tmp_path()
        f = tmp_path / "small.bin"
        f.write_bytes(b"x" * 100)
        s3 = FakeS3()
        out = self._conn(s3).s3_upload("b", "k", f, confirmed=True)
        self.assertFalse(out["multipart"])
        self.assertEqual(out["size"], 100)
        self.assertEqual([c[0] for c in s3.calls], ["put_object"])

    def test_large_file_multiparts_and_completes(
            self) -> None:
        tmp_path = self.tmp_path()
        self.setenv("NM_AWS_MULTIPART_THRESHOLD_MB", "0")
        self.setenv("NM_AWS_MULTIPART_PART_MB", "5")
        f = tmp_path / "big.bin"
        f.write_bytes(b"x" * (5 * 1024 * 1024 + 10))
        s3 = FakeS3()
        out = self._conn(s3).s3_upload("b", "k", f, confirmed=True)
        self.assertTrue(out["multipart"])
        self.assertEqual(out["parts"], 2)
        ops = [c[0] for c in s3.calls]
        self.assertEqual(ops, ["create_multipart_upload", "upload_part",
                               "upload_part", "complete_multipart_upload"])
        completed = s3.calls[-1][1]
        self.assertEqual(len(completed["MultipartUpload"]["Parts"]), 2)

    def test_failed_part_aborts(self) -> None:
        tmp_path = self.tmp_path()
        self.setenv("NM_AWS_MULTIPART_THRESHOLD_MB", "0")
        f = tmp_path / "big.bin"
        f.write_bytes(b"x" * 100)
        s3 = FakeS3(fail_part=True)
        with self.assertRaises(Exception):
            self._conn(s3).s3_upload("b", "k", f, confirmed=True)
        self.assertIn("abort_multipart_upload",
                      [c[0] for c in s3.calls])


# ── Dropbox sessions ─────────────────────────────────────────────────

class TestDropboxSession(_Base):
    def _conn(self, http):
        from nomorals.connectors.dropbox import DropboxConnector
        vault = _vault()
        vault.store(service="connector:dropbox", username="u",
                    password="tok", credential_type="api_key",
                    metadata={"auth": "api_key"})
        return DropboxConnector(vault, http=http)

    def test_small_file_single_shot(self) -> None:
        tmp_path = self.tmp_path()
        f = tmp_path / "a.txt"
        f.write_bytes(b"hello")
        http = FakeHttp()
        http.route("POST", "/2/files/upload",
                   FakeResponse(200, {},
                                headers={"dropbox-api-result": json.dumps(
                                    {"name": "a.txt", "path_lower": "/a.txt",
                                     "size": 5, "id": "id:1"})}))
        out = self._conn(http).upload(f, "/a.txt", confirmed=True)
        self.assertFalse(out["session"])
        self.assertEqual(out["id"], "id:1")

    def test_large_file_uses_session(self) -> None:
        tmp_path = self.tmp_path()
        self.setenv("NM_DROPBOX_SESSION_THRESHOLD_MB", "0")
        self.setenv("NM_DROPBOX_SESSION_CHUNK_MB", "1")
        f = tmp_path / "big.bin"
        f.write_bytes(b"y" * 10)
        http = FakeHttp()
        http.script = [
            FakeResponse(200, {}, headers={"dropbox-api-result":
                                           json.dumps({"session_id": "s1"})}),
            FakeResponse(200, {}, headers={"dropbox-api-result":
                                           json.dumps(
                                               {"name": "big.bin",
                                                "path_lower": "/big.bin",
                                                "size": 10, "id": "id:9"})}),
        ]
        out = self._conn(http).upload(f, "/big.bin", confirmed=True)
        self.assertTrue(out["session"])
        self.assertEqual(out["id"], "id:9")
        called = [c[1] for c in http.calls]
        self.assertTrue(any("/2/files/upload_session/start" in u
                            for u in called))
        self.assertTrue(any("/2/files/upload_session/finish" in u
                            for u in called))


# ── caps on AudD / Leonardo / MQTT ───────────────────────────────────

class TestOwnCaps(_Base):
    def test_audd_cap_env(self) -> None:
        from nomorals.connectors.audd import _max_file_bytes
        self.setenv("NM_AUDD_MAX_FILE_BYTES", "0")
        self.assertEqual(_max_file_bytes(), 0)
        self.setenv("NM_AUDD_MAX_FILE_BYTES", "1234")
        self.assertEqual(_max_file_bytes(), 1234)

    def test_leonardo_cap_env(self) -> None:
        from nomorals.connectors.leonardo import _max_dimension
        self.setenv("NM_LEONARDO_MAX_DIMENSION", "1024")
        self.assertEqual(_max_dimension(), 1024)

    def test_mqtt_backoff_cap_env(self) -> None:
        from nomorals.integrations.mqtt_client import _backoff_cap
        self.setenv("NM_MQTT_BACKOFF_CAP_S", "60")
        self.assertEqual(_backoff_cap(), 60.0)


# ── STT façade + voice whisper-api ───────────────────────────────────

class TestSTTFacade(_Base):
    def test_delegates_to_canonical_backend(self) -> None:
        tmp_path = self.tmp_path()
        import nomorals.voice.stt as _canonical
        from nomorals.integrations.stt import SpeechToText, STTEngine

        audio = tmp_path / "a.wav"
        audio.write_bytes(b"RIFF....")
        seen: dict[str, Any] = {}

        class _FakeBackend:
            def __init__(self, model: str = "") -> None:
                seen["model"] = model

            def transcribe(self, path: str, language: str = "en",
                           **kw: Any) -> dict[str, Any]:
                seen["kwargs"] = kw
                return {"text": "hello world", "language": language,
                        "backend": "faster-whisper",
                        "segments": [
                            {"start": 0.5, "end": 1.5, "text": "hello",
                             "words": [{"word": "hello", "start": 0.5,
                                        "end": 1.0, "prob": 0.9}]},
                            {"start": 1.6, "end": 2.5, "text": "world"}]}

        _patcher = mock.patch.object(
            _canonical, "FasterWhisperBackend", _FakeBackend)
        _patcher.start()
        self.addCleanup(_patcher.stop)
        stt = SpeechToText(engine=STTEngine.FASTER_WHISPER,
                           whisper_model="tiny")
        result = asyncio.run(stt.transcribe_full(
            str(audio), language="en", word_timestamps=True))
        self.assertEqual(result.text, "hello world")
        self.assertEqual(result.engine, STTEngine.FASTER_WHISPER)
        self.assertEqual(len(result.segments), 2)
        self.assertEqual(result.segments[0].words[0].word, "hello")
        self.assertEqual(seen["model"], "tiny")
        self.assertTrue(seen["kwargs"]["word_timestamps"])

    def test_whisper_api_needs_key(self) -> None:
        tmp_path = self.tmp_path()
        from nomorals.integrations.stt import SpeechToText, STTEngine

        self.delenv("OPENAI_API_KEY")
        audio = tmp_path / "a.wav"
        audio.write_bytes(b"RIFF....")
        stt = SpeechToText(engine=STTEngine.WHISPER_API)
        with self.assertRaises(ValueError):
            asyncio.run(stt.transcribe_full(str(audio)))

    def test_voice_whisper_api_refuses_without_key(
            self) -> None:
        tmp_path = self.tmp_path()
        from nomorals.integrations.voice_integration import STTEngine

        self.delenv("OPENAI_API_KEY")
        audio = tmp_path / "a.wav"
        audio.write_bytes(b"RIFF....")
        engine = STTEngine(engine="whisper-api")
        with self.assertRaises(RuntimeError):
            asyncio.run(engine.transcribe(str(audio)))


# ── chat surfaces ────────────────────────────────────────────────────

class _FakeCtx:
    def __init__(self, db):
        self.db = db
        self.settings = SimpleNamespace()


class _FakeSelf(RuntimeSystemMixin):
    def __init__(self, db=None):
        self.context = _FakeCtx(db)


def _call(method, fake_self, *args, **kwargs):
    from nomorals.agents.partner.runtime_system import RuntimeSystemMixin
    fn = getattr(RuntimeSystemMixin, method)
    return fn.__get__(fake_self)(*args, **kwargs)


def _text(out) -> str:
    return getattr(out, "text", out)


class TestConnectorsChat(_Base):
    def test_list_is_designed_with_buttons_and_copyable_commands(
            self) -> None:
        chat_env = self.chat_vault()
        self.setenv("NM_VAULT_PASSPHRASE", "test")
        out = _call("_control_connectors", _FakeSelf(chat_env.db), "")
        text = _text(out)
        self.assertIn("connectors (37):", text.splitlines()[0])
        self.assertIn("`/connectors status <name>`", text)
        self.assertIn("`/connectors health`", text)
        buttons = getattr(out, "buttons", None)
        self.assertTrue(buttons)
        flat = [c for row in buttons for (_l, c) in row]
        self.assertIn("connectors health", flat)

    def test_search_describe_categories_limits(self) -> None:
        chat_env = self.chat_vault()
        self.setenv("NM_VAULT_PASSPHRASE", "test")
        fake = _FakeSelf(chat_env.db)
        out = _text(_call("_control_connectors", fake, "search pay"))
        self.assertIn("paystack", out)
        out = _text(_call("_control_connectors", fake, "describe jumia"))
        self.assertIn("Jumia", out)
        self.assertIn("features:", out)
        self.assertIn("cannot:", out)  # buyer-side honestly excluded
        out = _text(_call("_control_connectors", fake, "categories"))
        self.assertIn("payments", out)
        out = _text(_call("_control_connectors", fake, "limits"))
        self.assertIn("NM_CONNECTOR_MAX_PAGES", out)

    def test_status_not_connected_actionable(self) -> None:
        chat_env = self.chat_vault()
        self.setenv("NM_VAULT_PASSPHRASE", "test")
        out = _call("_control_connectors", _FakeSelf(chat_env.db),
                    "status trello")
        self.assertIn("not connected", _text(out))
        self.assertTrue(getattr(out, "buttons", None))

    def test_single_health_honest_without_keys(
            self) -> None:
        chat_env = self.chat_vault()
        self.setenv("NM_VAULT_PASSPHRASE", "test")
        out = _text(_call("_control_connectors", _FakeSelf(chat_env.db),
                          "health trello"))
        self.assertIn("trello", out.lower())

    def test_disconnect_needs_confirm_then_removes(
            self) -> None:
        chat_env = self.chat_vault()
        self.setenv("NM_VAULT_PASSPHRASE", "test")
        chat_env.store(service="connector:wise", username="w-user",
                       password="<redacted>", credential_type="api_key")
        fake = _FakeSelf(chat_env.db)
        out = _text(_call("_control_connectors", fake, "disconnect wise"))
        self.assertIn("`/connectors disconnect wise confirm`", out)
        self.assertTrue(chat_env.list_all(service="connector:wise"))
        out = _text(_call("_control_connectors", fake,
                          "disconnect wise confirm"))
        self.assertIn("disconnected", out)
        self.assertEqual(chat_env.list_all(service="connector:wise"), [])

    def test_unknown_name_suggests(self) -> None:
        chat_env = self.chat_vault()
        self.setenv("NM_VAULT_PASSPHRASE", "test")
        out = _text(_call("_control_connectors", _FakeSelf(chat_env.db),
                          "status leonrdo"))
        self.assertIn("unknown connector", out)
        self.assertIn("leonardo", out)


class TestIntegrationsChat(_Base):
    def test_index_lists_everything_honestly(self) -> None:
        out = _call("_control_integrations", _FakeSelf(), "")
        text = _text(out)
        for section in ("email", "calendar", "smart home", "digital twin",
                        "shopping", "routines", "voice", "market",
                        "payments"):
            self.assertIn(section, text.lower())
        self.assertTrue(getattr(out, "buttons", None))

    def test_email_backends_honest(self) -> None:
        out = _text(_call("_control_integrations", _FakeSelf(), "email"))
        self.assertIn("gmail_api", out)
        self.assertIn("imap", out)
        self.assertNotIn("browser", out)

    def test_calendar_backends_honest(self) -> None:
        out = _text(_call("_control_integrations", _FakeSelf(), "calendar"))
        self.assertIn("google_api", out)
        self.assertNotIn("caldav", out)

    def test_unknown_section(self) -> None:
        out = _text(_call("_control_integrations", _FakeSelf(), "bogus"))
        self.assertIn("unknown section", out)
        self.assertIn("`/integrations list`", out)


# ── CLI ──────────────────────────────────────────────────────────────

class TestConnectorsCLI(_Base):
    def _args(self, *argv):
        from nomorals.cmdline.parser import _parser
        return _parser().parse_args(list(argv))

    def test_search_describe_categories_limits(self) -> None:
        from nomorals.cmdline.commands.meta import _cmd_connectors
        ctx = SimpleNamespace(db=Database(":memory:"))
        for argv in (["connectors", "search", "--query", "pay"],
                     ["connectors", "describe", "--name", "jumia"],
                     ["connectors", "categories"],
                     ["connectors", "limits"]):
            self.assertEqual(
                _cmd_connectors(self._args(*argv), ctx), 0, argv)

    def test_list_with_locked_vault_still_lists(self) -> None:
        from nomorals.cmdline.commands.meta import _cmd_connectors
        self.delenv("NM_VAULT_PASSPHRASE")
        ctx = SimpleNamespace(db=Database(":memory:"))
        self.assertEqual(
            _cmd_connectors(self._args("connectors", "list"), ctx), 0)

    def test_integrations_cli(self) -> None:
        from nomorals.cmdline.commands.meta import _cmd_integrations
        ctx = SimpleNamespace(db=Database(":memory:"))
        for argv in (["integrations", "list"],
                     ["integrations", "email"],
                     ["integrations", "calendar"],
                     ["integrations", "smarthome"]):
            self.assertEqual(
                _cmd_integrations(self._args(*argv), ctx), 0, argv)
        # An unknown section is rejected by the parser itself.
        with self.assertRaises(SystemExit):
            self._args("integrations", "bogus")


# ── brain tools ──────────────────────────────────────────────────────

class TestConnectorBrainTools(_Base):
    def _registry(self):
        from nomorals.tools import integrations as _itools
        from nomorals.tools import services as _services
        from nomorals.tools.registry import ToolRegistry
        reg = ToolRegistry()
        _services.register(reg)
        _itools.register(reg)
        return reg

    def test_connector_describe(self) -> None:
        reg = self._registry()
        out = reg.call("connector_describe", context=SimpleNamespace(),
                       connector="jumia", capabilities=CapabilitySet.all())
        self.assertTrue(out.ok)
        manifest = out.value["connector"]
        self.assertEqual(manifest["id"], "jumia")
        self.assertIn("create_consignment_order", manifest["features"])
        out = reg.call("connector_describe", context=SimpleNamespace(),
                       query="pay", capabilities=CapabilitySet.all())
        ids = {c["id"] for c in out.value["connectors"]}
        self.assertIn("paystack", ids)

    def test_integration_list_and_status(self) -> None:
        reg = self._registry()
        out = reg.call("integration_list", context=SimpleNamespace(),
                       capabilities=CapabilitySet.all())
        self.assertTrue(out.ok)
        ids = {s["id"] for s in out.value["integrations"]}
        self.assertEqual(ids, {"email", "calendar", "smarthome", "twin",
                               "shopping", "routines", "voice", "market",
                               "payments"})
        out = reg.call("integration_status", context=SimpleNamespace(),
                       integration="email",
                       capabilities=CapabilitySet.all())
        self.assertTrue(out.ok)
        names = {b["name"] for b in
                 out.value["integration"]["backends"]}
        self.assertEqual(names, {"gmail_api", "imap"})
        out = reg.call("integration_status", context=SimpleNamespace(),
                       integration="nope",
                       capabilities=CapabilitySet.all())
        # Unknown section: the registry surfaces the tool's
        # {"ok": False} as a failed outcome naming the section.
        self.assertFalse(out.ok)
        self.assertIn("unknown integration", str(out.error))

    def test_service_status_configured_vs_live(
            self) -> None:
        self.setenv("NM_VAULT_PASSPHRASE", "test")
        reg = self._registry()
        ctx = SimpleNamespace(db=Database(":memory:"), vault=None,
                              capabilities=None)
        out = reg.call("service_status", context=ctx, connector="trello",
                       capabilities=CapabilitySet.all())
        self.assertTrue(out.ok)
        row = out.value["services"][0]
        self.assertEqual(row["connector"], "trello")
        # Empty vault: not configured is a different fact from down.
        self.assertEqual(row["status"], "not_configured")
        self.assertFalse(row["configured"])


if __name__ == "__main__":
    unittest.main()
