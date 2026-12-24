"""Lookup deep fix (feat/lookup-deep, 2026-12-10): the /lookup
dossier's photo, WhatsApp check, and leak pivots.

Proven live before these tests were written:
- wa.me/<number> 302-redirects to api.whatsapp.com/send with
  HTTP 200 for BOTH a real number and a nonsense one, and the
  send page's og:image is the generic WhatsApp logo — so wa.me
  cannot confirm registration and its name/photo/business are
  junk.  fetch_wa now says so instead of claiming "registered".
- LeakCheck's public API answers 200 on both leakcheck.io
  (current docs) and leakcheck.net.

A photo is media, never a bare URL in the text: on WhatsApp a
bare URL is just text — no preview, no picture, and the CDN
link expires.  The bridge check (check_number + contact_info)
is now the authoritative WhatsApp answer for a Telegram
dossier; wa.me is only the fallback when the bridge is down.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from nomorals.agents import lookup_deepdig as _dd
from nomorals.agents import osint_pivots as _pv
from nomorals.agents.lookup_deepdig import breach_check, render_deepdig
from nomorals.agents.partner_runtime import PartnerRuntime


class _Resp:
    def __init__(self, body, status=200):
        self._body = body.encode() if isinstance(body, str) else body
        self.status = status

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _opener(mapping):
    def open_it(request):
        url = request.full_url if hasattr(request, "full_url") \
            else str(request)
        for key, (status, body) in mapping.items():
            if key in url:
                return _Resp(body, status)
        return _Resp("", 404)
    return open_it


def _bare_runtime():
    """A PartnerRuntime with no __init__ — enough for the pure
    lookup helpers, with the live rungs stubbed by each test."""
    rt = object.__new__(PartnerRuntime)
    rt.gateway = SimpleNamespace()
    return rt


class FetchWaTests(unittest.TestCase):
    def test_200_send_page_is_answered_not_registered(self):
        # The fixture page is the old lie in miniature: it carries
        # the literal "api.whatsapp.com/send" and a name/photo —
        # the real page does the same for an INVALID number too.
        found = _pv.fetch_wa(
            "+2348012345678",
            opener=_opener({
                "wa.me/": (200,
                           "<html><body>Chat on WhatsApp "
                           '<a href="https://api.whatsapp.com/send?'
                           'phone=2348012345678">'
                           "api.whatsapp.com/send</a></body></html>"),
                "api.whatsapp.com": (200, "<html></html>")}))
        self.assertIsNotNone(found)
        self.assertIsNone(found["registered"])
        self.assertTrue(found["answered"])
        self.assertEqual(found["name"], "")
        self.assertEqual(found["photo_url"], "")

    def test_404_is_a_real_not_registered(self):
        found = _pv.fetch_wa(
            "+2348000000000",
            opener=_opener({"wa.me/": (404, "")}))
        self.assertIsNotNone(found)
        self.assertIs(found["registered"], False)

    def test_unreachable_is_none(self):
        self.assertIsNone(_pv.fetch_wa(
            "+2348012345678",
            opener=lambda req: (_ for _ in ()).throw(
                ConnectionError("down"))))


class WaBridgeTests(unittest.TestCase):
    def test_full_pivots_uses_bridge_first(self):
        rt = _bare_runtime()
        seen = {}

        class FakeWA:
            def check_number(self, phone):
                seen["checked"] = phone
                return {"ok": True, "exists": True,
                        "jid": "2348012345678@s.whatsapp.net"}

            def contact_info(self, phone):
                seen["info"] = phone
                return {"ok": True, "registered": True,
                        "about": "Builder of things.",
                        "photo_url": "https://pps.whatsapp.net/x.jpg",
                        "verified_name": "Ada",
                        "lid": "12345", "business": None}

        rt._group_adapter = lambda platform: (
            FakeWA() if platform == "whatsapp" else None)
        rt._lookup_fragment = lambda username: {}
        pivots = rt._lookup_full_pivots("+2348012345678", "ada")
        wa = pivots["wa"]
        self.assertIs(wa["registered"], True)
        self.assertEqual(wa["about"], "Builder of things.")
        self.assertEqual(wa["verified_name"], "Ada")
        self.assertEqual(wa["source"], "whatsapp bridge")
        self.assertEqual(seen["checked"], "+2348012345678")
        text = rt._lookup_wa_text(wa)
        self.assertIn("registered", text)
        self.assertIn("Builder of things.", text)
        self.assertNotIn("photo:", text)
        self.assertIn("whatsapp: registered", pivots["tried"])

    def test_full_pivots_falls_back_to_wa_me_when_bridge_down(self):
        rt = _bare_runtime()
        rt._group_adapter = lambda platform: None
        rt._lookup_wa_me = lambda number: {
            "registered": None, "answered": True, "name": "",
            "photo_url": "", "business": None}
        rt._lookup_fragment = lambda username: {}
        pivots = rt._lookup_full_pivots("+2348012345678", "")
        self.assertIsNone(pivots["wa"]["registered"])
        self.assertTrue(pivots["wa"]["answered"])
        self.assertIn("cannot confirm registration",
                      rt._lookup_wa_text(pivots["wa"]))

    def test_bridge_not_registered_is_a_real_answer(self):
        rt = _bare_runtime()

        class FakeWA:
            def check_number(self, phone):
                return {"ok": True, "exists": False, "jid": ""}

            def contact_info(self, phone):
                raise AssertionError("must not be called")

        rt._group_adapter = lambda platform: FakeWA()
        out = rt._lookup_wa_bridge("+2348000000000")
        self.assertIs(out["registered"], False)
        self.assertEqual(rt._lookup_wa_text(out),
                         "not registered on WhatsApp")


class PhotoTests(unittest.TestCase):
    def setUp(self):
        # The download seam: HttpClient refuses file:// (SSRF
        # guard), so the fixture photo lands via a copy double —
        # the send_media path under test is unchanged, and a
        # missing source still fails the download honestly.
        from nomorals.agents.partner import runtime_group as _rg

        def _copy_download(url, path, **_kw):
            src = url[len("file://"):] if url.startswith("file://") else ""
            if not src or not os.path.isfile(src):
                return False
            shutil.copyfile(src, path)
            return True

        patcher = mock.patch.object(
            _rg, "_download_photo", _copy_download)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.tmp = tempfile.mkdtemp(prefix="nm-lookup-test-")
        # A minimal valid JPEG (SOI + EOI) the dossier can carry.
        self.jpg = os.path.join(self.tmp, "ada.jpg")
        with open(self.jpg, "wb") as fh:
            fh.write(b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\xff\xd9")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        home = os.path.expanduser("~/.nomorals")
        shutil.rmtree(os.path.join(home, "lookup-photos"),
                      ignore_errors=True)

    def _rt_with_fake_adapter(self):
        rt = _bare_runtime()
        sent = {}

        class FakeAdapter:
            def send_media(self, chat, media, caption=None):
                sent["path"] = media.path
                sent["kind"] = media.kind
                sent["caption"] = caption
                with open(media.path, "rb") as fh:
                    sent["bytes"] = fh.read()
                return {"ok": True}

        rt.gateway._adapter_for = lambda platform: FakeAdapter()
        rt._telegramdb_home = lambda: self.tmp
        return rt, sent

    def test_photo_url_is_sent_as_media_not_text(self):
        """The real send path: a file:// photo URL is downloaded
        and handed to send_media as a LOCAL path (what both
        bridges accept — a URL would be rejected), with the
        dossier's caption.  The bytes that arrive are the photo."""
        rt, sent = self._rt_with_fake_adapter()
        message = SimpleNamespace(
            chat=SimpleNamespace(platform="whatsapp"))
        ok = rt._lookup_send_photo_url(
            message, "file://" + self.jpg, "Ada Lovelace")
        self.assertTrue(ok)
        self.assertTrue(sent["path"].endswith(".jpg"))
        self.assertFalse(sent["path"].startswith("file://"))
        self.assertEqual(sent["kind"], "photo")
        self.assertEqual(sent["bytes"], open(self.jpg, "rb").read())

    def test_tme_dossier_sends_photo_and_carries_no_link(self):
        rt, sent = self._rt_with_fake_adapter()
        message = SimpleNamespace(
            chat=SimpleNamespace(platform="whatsapp"))
        rt._lookup_record_pivots = lambda *a, **k: None
        out = rt._lookup_tme_dossier(
            {"name": "Ada Lovelace", "verified": False,
             "bio": "Builder.", "photo_url": "file://" + self.jpg,
             "subscribers": "", "phone": "", "members": "",
             "kind": "user"},
            "@ada", ["t.me: hit"], message, pivots={})
        out = str(out)
        self.assertIn("sent as a photo message above", out)
        self.assertNotIn("file://", out)
        self.assertNotIn("cdn.example", out)
        self.assertTrue(sent["path"].endswith(".jpg"))

    def test_pivot_dossier_sends_photo_and_carries_no_link(self):
        rt, sent = self._rt_with_fake_adapter()
        message = SimpleNamespace(
            chat=SimpleNamespace(platform="whatsapp"))
        rt._lookup_record_pivots = lambda *a, **k: None
        out = rt._lookup_pivot_dossier(
            {"wa": {"registered": None, "answered": True},
             "tme": {"name": "Ada Lovelace", "verified": False,
                     "bio": "Builder.",
                     "photo_url": "file://" + self.jpg},
             "number": "+2348012345678"},
            "+2348012345678", ["wa.me: answered"], message)
        out = str(out)
        self.assertNotIn("file://", out)
        self.assertNotIn("photo:", out)
        self.assertTrue(sent["path"].endswith(".jpg"))

    def test_failed_download_sends_nothing_and_dossier_stands(self):
        rt, sent = self._rt_with_fake_adapter()
        message = SimpleNamespace(
            chat=SimpleNamespace(platform="whatsapp"))
        rt._lookup_record_pivots = lambda *a, **k: None
        ok = rt._lookup_send_photo_url(
            message, "file:///does/not/exist.jpg", "Ada")
        self.assertFalse(ok)
        self.assertNotIn("path", sent)
        out = rt._lookup_tme_dossier(
            {"name": "Ada", "verified": False, "bio": "",
             "photo_url": "file:///does/not/exist.jpg",
             "subscribers": "", "phone": "", "members": "",
             "kind": "user"},
            "@ada", ["t.me: hit"], message, pivots={})
        out = str(out)
        self.assertIn("Display name", out)
        self.assertNotIn("file://", out)

    def test_queued_send_keeps_the_file(self):
        """When the send only queues (bridge down), the photo
        file must survive for the outbox flush — the old temp
        dir was deleted immediately after the send returned."""
        rt = _bare_runtime()
        rt.gateway._adapter_for = lambda platform: SimpleNamespace(
            send_media=lambda chat, media, caption=None: {
                "ok": False,
                "error": "bridge not connected — queued"})
        rt._telegramdb_home = lambda: self.tmp
        message = SimpleNamespace(
            chat=SimpleNamespace(platform="whatsapp"))
        ok = rt._lookup_send_photo_url(
            message, "file://" + self.jpg, "Ada")
        self.assertFalse(ok)
        kept = [name for name in os.listdir(
            os.path.join(self.tmp, "lookup-photos"))]
        self.assertEqual(len(kept), 1)
        self.assertTrue(os.path.getsize(os.path.join(
            self.tmp, "lookup-photos", kept[0])) > 0)


class DeepDigRenderTests(unittest.TestCase):
    def test_not_found_rungs_are_printed_not_dropped(self):
        board = render_deepdig({
            "numverify": {"status": "skipped"},
            "callerid": {"status": "skipped"},
            "breach": {"status": "not_found", "rungs": [
                {"rung": "leakcheck", "kind": "phone",
                 "status": "not_found", "count": 0, "detail": "",
                 "tried": "leakcheck: no breach for phone "
                          "+2348012345678"},
                {"rung": "hudsonrock", "kind": "username",
                 "status": "not_found", "count": 0, "detail": "",
                 "tried": "hudsonrock: no info-stealer hit for ada"},
                {"rung": "dehashed", "kind": "both",
                 "status": "skipped", "count": 0, "detail": "",
                 "tried": "dehashed: skipped — no key"},
                {"rung": "leakcheck-pro", "kind": "both",
                 "status": "skipped", "count": 0, "detail": "",
                 "tried": "leakcheck-pro: skipped — no key"},
            ]},
            "carrier": {"status": "skipped"},
            "local": {},
        })
        self.assertIn("leakcheck: no breach for phone", board)
        self.assertIn("hudsonrock: no info-stealer hit", board)
        self.assertIn("dehashed: skipped — no key", board)
        self.assertIn("/keys set leakcheck", board)

    def test_leakcheck_blocked_is_not_a_clean_negative(self):
        with mock.patch(
                "nomorals.search.osint.LeakCheckAdapter"
                ".search_with_status",
                return_value=([], "blocked")):
            out = breach_check("someone", "+2348012345678")
        rung = [r for r in out["rungs"]
                if r["rung"] == "leakcheck"
                and r["kind"] == "phone"][0]
        self.assertEqual(rung["status"], "blocked")
        self.assertIn("no answer", rung["tried"])
        self.assertNotIn("no breach", rung["tried"])

    def test_leakcheck_pro_phone_is_an_unverified_lead(self):
        records = [{"source": "SomeBreach2021",
                    "username": "ada",
                    "phone": "+2348012345678",
                    "email": "ada@example.com"}]
        with mock.patch(
                "nomorals.search.osint.LeakCheckAdapter.search_pro",
                return_value=(records, "ok")):
            out = breach_check(
                "ada", "", leakcheck_pro_key="test-key")
        rung = [r for r in out["rungs"]
                if r["rung"] == "leakcheck-pro"][0]
        self.assertEqual(rung["status"], "found")
        self.assertIn("+2348012345678", rung["detail"])
        self.assertIn("UNVERIFIED lead", rung["detail"])
        self.assertEqual(rung["possible_phones"],
                         ["+2348012345678"])

    def test_leakcheck_pro_skips_honestly_without_key(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            out = breach_check("ada", "")
        rung = [r for r in out["rungs"]
                if r["rung"] == "leakcheck-pro"][0]
        self.assertEqual(rung["status"], "skipped")
        self.assertIn("NM_LEAKCHECK_API_KEY", rung["tried"])
        self.assertIn("/keys set leakcheck", rung["tried"])

    def test_pro_phone_extraction_shapes(self):
        self.assertEqual(
            _dd._leakcheck_pro_phone({"phone": "234 801 234 5678"}),
            "+2348012345678")
        self.assertEqual(
            _dd._leakcheck_pro_phone(
                {"fields": {"mobile": "+1-555-0100"}}),
            "+15550100")
        self.assertEqual(_dd._leakcheck_pro_phone({"phone": "abc"}),
                         "")
        self.assertEqual(_dd._leakcheck_pro_phone({}), "")


class KeysTests(unittest.TestCase):
    def test_leakcheck_is_a_keys_service(self):
        from nomorals.accounts.provisioning import (
            LOOKUP_KEY_SERVICE_IDS,
            get_provision_service,
            lookup_key_services,
        )

        self.assertIn("leakcheck", LOOKUP_KEY_SERVICE_IDS)
        svc = get_provision_service("leakcheck")
        self.assertIsNotNone(svc)
        self.assertEqual(svc.env_keys, ("NM_LEAKCHECK_API_KEY",))
        self.assertIn("leakcheck",
                      [s.id for s in lookup_key_services()])


if __name__ == "__main__":
    unittest.main()
