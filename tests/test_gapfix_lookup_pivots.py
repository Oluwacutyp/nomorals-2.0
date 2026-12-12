"""The /lookup keyless pivots (owner paste 2026-11-29): wa.me,
fragment.com, t.me/s previews, one composite confidence score,
and the node/edge fragment for the identity graph — merged
into the live /lookup ladder, not a parallel system.

Failing-first: every test here fails on pristine b46dc7de —
the pivot module does not exist (unit tests fail at import),
the runtime has no wa.me/fragment/preview rungs (a number
that would pivot returns "no record"), and the t.me dossier
carries no Fragment / Recent posts / confidence rows.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.social.chat.base import ChatKind
from nomorals.social.chat.group_surface import GroupStore, GroupSurface

KEY = "telegram-bot:-100123"
NOW = 1_790_000_000.0


def _pivots():
    """The pivot organ, imported inside the test so the file
    still collects on pristine — where the import itself is
    the failing-first evidence."""
    from nomorals.agents import osint_pivots

    return osint_pivots


class _Resp:
    """A urllib-shaped fake response for the injected opener."""

    def __init__(self, body, status=200):
        self._body = body.encode() if isinstance(body, str) else body
        self.status = status

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


# ── pivot fetchers, unit tests ──────────────────────────────────

WA_REGISTERED_PAGE = (
    "<html><body>Chat on WhatsApp with +2348012345678 "
    '<a href="https://api.whatsapp.com/send?phone=2348012345678">'
    "api.whatsapp.com/send</a></body></html>")
WA_SEND_PAGE = (
    "<html><head><title>Ada Lovelace - WhatsApp</title>"
    '<meta property="og:image" content="https://cdn.example/ada.jpg">'
    "</head><body>business account</body></html>")
#: fragment fixtures in the page's real row shape: the nav
#: carries "For sale" / "Sold" as filter labels and every
#: other row carries its own status and price, so a substring
#: read lies — the exact row is the only honest read.
FRAGMENT_SALE_PAGE = (
    '<ul><li><a href="/?query=x&filter=sale">For sale</a></li>'
    '<li><a href="/?query=x&filter=sold">Sold</a></li></ul>'
    '<table>'
    '<tr class="tm-row-selectable"><td>'
    '<a href="/username/star_chan" class="table-cell">'
    '<div class="table-cell-value-row">'
    '<div class="table-cell-value tm-value">@star_chan</div>'
    '<div class="table-cell-status-thin thin-only tm-status-avail">'
    'On auction</div></div>'
    '<div class="table-cell-desc">star_chan.t.me</div></a></td>'
    '<td class="thin-last-col">'
    '<a href="/username/star_chan" class="table-cell">'
    '<div class="table-cell-value tm-value icon-before icon-ton">'
    '1 250</div>'
    '<div class="table-cell-desc">Minimum bid</div></a></td>'
    '<td class="wide-only">'
    '<a href="/username/star_chan" class="table-cell">'
    '<div class="table-cell-value tm-value tm-status-avail">'
    'On auction</div>'
    '<div class="table-cell-desc">Minimum bid</div></a></td></tr>'
    '<tr class="tm-row-selectable"><td>'
    '<a href="/username/other_chan" class="table-cell">'
    '<div class="table-cell-value-row">'
    '<div class="table-cell-value tm-value">@other_chan</div>'
    '<div class="table-cell-status-thin thin-only tm-status-sold">'
    'Sold</div></div></a></td>'
    '<td class="thin-last-col">'
    '<a href="/username/other_chan" class="table-cell">'
    '<div class="table-cell-value tm-value icon-before icon-ton">'
    '500</div></a></td>'
    '<td class="wide-only">'
    '<a href="/username/other_chan" class="table-cell">'
    '<div class="table-cell-value tm-value tm-status-sold">'
    'Sold</div></a></td></tr>'
    '</table>')
FRAGMENT_SOLD_PAGE = (
    '<table><tr class="tm-row-selectable"><td>'
    '<a href="/username/old_chan" class="table-cell">'
    '<div class="table-cell-value-row">'
    '<div class="table-cell-value tm-value">@old_chan</div>'
    '<div class="table-cell-status-thin thin-only tm-status-sold">'
    'Sold</div></div></a></td>'
    '<td class="wide-only">'
    '<a href="/username/old_chan" class="table-cell">'
    '<div class="table-cell-value tm-value tm-status-sold">'
    'Sold</div></a></td></tr></table>')
FRAGMENT_UNAVAIL_PAGE = (
    '<ul><li>For sale</li><li>Sold</li></ul><table>'
    '<tr class="tm-row-selectable"><td>'
    '<a href="/username/telegram" class="table-cell">'
    '<div class="table-cell-value tm-value tm-status-unavail">'
    'Unavailable</div>'
    '<div class="table-cell-desc">Not for sale</div></a></td></tr>'
    '<tr class="tm-row-selectable"><td>'
    '<a href="/username/vip_telegram" class="table-cell">'
    '<div class="table-cell-value tm-value tm-status-avail">'
    'On auction</div></a></td>'
    '<td><div class="table-cell-value tm-value icon-before icon-ton">'
    '210</div></td></tr>'
    '</table>')
#: a listed name's own detail page (the live vip_telegram
#: shape): header status + Highest Bid | Bid Step |
#: Minimum Bid.  The honest price is the minimum bid (210),
#: never the highest bid so far (200).
FRAGMENT_DETAIL_PAGE = (
    '<div class="tm-section-header"><h2>'
    '<span class="tm-section-header-domain">'
    '<span class="tm-web3-address"><span class="subdomain">'
    'vip_telegram</span><span class="domain">.t.me</span>'
    '</span></span> '
    '<span class="tm-section-header-status tm-status-avail">'
    'On auction</span></h2></div>'
    '<table class="table tm-table tm-table-fixed"><thead><tr>'
    '<th style="--width:37%">Highest Bid</th>'
    '<th style="--width:28%">Bid Step</th>'
    '<th style="--width:35%">Minimum Bid</th>'
    '</tr></thead><tbody><td>'
    '<div class="table-cell-value tm-value icon-before icon-ton">'
    '200</div></td><td>'
    '<div class="table-cell-value tm-value icon-before icon-ton">'
    '10</div></td><td>'
    '<div class="table-cell-value tm-value icon-before icon-ton">'
    '210</div></td></tbody></table>')
PREVIEW_PAGE = (
    '<div class="tgme_widget_message" data-post="1">'
    '<div class="tgme_widget_message_text">Hello channel</div>'
    '<span class="tgme_widget_message_views">1.2K</span>'
    '<time datetime="2026-11-28T10:00:00+00:00"></time></div>'
    '<div class="tgme_widget_message" data-post="2">'
    '<div class="tgme_widget_message_text">Second post</div>'
    '<span class="tgme_widget_message_views">300</span>'
    '<time datetime="2026-11-27T10:00:00+00:00"></time></div>'
    '<span class="counter_value">12 345</span>'
    '<span class="counter_type">subscribers</span>')
TME_NUMBER_PAGE = (
    "<html><head>"
    '<meta property="og:title" content="Ada Lovelace">'
    '<meta property="og:description" content="Builder of things.">'
    '<meta property="og:image" content="https://cdn.example/ada.jpg">'
    "</head><body>"
    '<a href="tel:+2348012345678">+2348012345678</a>'
    "</body></html>")


class PivotFetchTests(unittest.TestCase):
    def _opener(self, pages):
        """An opener answering each URL substring from pages."""
        def open_it(request):
            url = request.full_url
            for needle, (status, body) in pages.items():
                if needle in url:
                    return _Resp(body, status)
            return _Resp("", 404)

        return open_it

    def test_fetch_wa_registered_with_name_business_photo(self):
        # wa.me cannot confirm registration (verified live
        # 2026-12-10: the send page answers 200 for any number
        # and its og:image is the generic logo) — a 200 page
        # means only "answered", never a name/photo/business.
        pv = _pivots()
        found = pv.fetch_wa(
            "+2348012345678",
            opener=self._opener({
                "wa.me/": (200, WA_REGISTERED_PAGE),
                "api.whatsapp.com": (200, WA_SEND_PAGE)}))
        assert found is not None
        assert found["registered"] is None
        assert found["answered"] is True
        assert found["name"] == ""
        assert found["business"] is None
        assert found["photo_url"] == ""

    def test_fetch_wa_not_registered_is_a_real_answer(self):
        pv = _pivots()
        found = pv.fetch_wa(
            "+2348000000000",
            opener=self._opener({"wa.me/": (404, "")}))
        assert found is not None
        assert found["registered"] is False

    def test_fetch_wa_unreachable_is_none(self):
        pv = _pivots()
        assert pv.fetch_wa("+2348012345678",
                           opener=lambda req: (_ for _ in ()).throw(
                               ConnectionError("down"))) is None

    def test_fetch_fragment_for_sale_with_price(self):
        pv = _pivots()
        found = pv.fetch_fragment(
            "star_chan",
            opener=self._opener({
                "fragment.com": (200, FRAGMENT_SALE_PAGE)}))
        assert found is not None
        assert found["listed"] is True
        assert found["for_sale"] is True
        assert found["sold"] is False
        # the exact row's minimum bid — not the decoy row's
        # 500, not a buy-now price.
        assert found["price_ton"] == "1 250"
        assert found["status"] == "On auction"

    def test_fetch_fragment_sold(self):
        pv = _pivots()
        found = pv.fetch_fragment(
            "old_chan",
            opener=self._opener({
                "fragment.com": (200, FRAGMENT_SOLD_PAGE)}))
        assert found is not None
        assert found["listed"] is True
        assert found["sold"] is True
        assert found["for_sale"] is False
        assert found["price_ton"] == ""
        assert found["status"] == "Sold"

    def test_fetch_fragment_unavailable_reads_the_exact_row(self):
        # The live "telegram" case: the nav says "For sale" /
        # "Sold" and a decoy row is on auction at 210 — the
        # exact row says Unavailable, and that is the answer.
        pv = _pivots()
        found = pv.fetch_fragment(
            "telegram",
            opener=self._opener({
                "fragment.com": (200, FRAGMENT_UNAVAIL_PAGE)}))
        assert found is not None
        assert found["listed"] is False
        assert found["for_sale"] is False
        assert found["sold"] is False
        assert found["price_ton"] == ""
        assert found["status"] == "Unavailable"

    def test_fetch_fragment_detail_page_minimum_bid(self):
        # A listed name gets its own detail page: the price is
        # the MINIMUM bid (210), never the highest bid so far
        # (200) — reporting 200 would understate the entry
        # cost.
        pv = _pivots()
        found = pv.fetch_fragment(
            "vip_telegram",
            opener=self._opener({
                "fragment.com": (200, FRAGMENT_DETAIL_PAGE)}))
        assert found is not None
        assert found["listed"] is True
        assert found["for_sale"] is True
        assert found["sold"] is False
        assert found["price_ton"] == "210"
        assert found["status"] == "On auction"

    def test_fetch_fragment_name_absent_is_not_listed(self):
        pv = _pivots()
        found = pv.fetch_fragment(
            "ghost_name",
            opener=self._opener({
                "fragment.com": (200, FRAGMENT_SALE_PAGE)}))
        assert found is not None
        assert found["listed"] is False
        assert found["for_sale"] is False
        assert found["sold"] is False

    def test_fetch_fragment_unreachable_is_none(self):
        pv = _pivots()
        assert pv.fetch_fragment(
            "star_chan",
            opener=self._opener({"fragment.com": (404, "")})) is None

    def test_fetch_tme_preview_posts_and_counters(self):
        pv = _pivots()
        found = pv.fetch_tme_preview(
            "star_chan",
            opener=self._opener({"t.me/s/": (200, PREVIEW_PAGE)}))
        assert found is not None
        assert len(found["posts"]) == 2
        assert found["posts"][0]["text"] == "Hello channel"
        assert found["posts"][0]["views"] == 1200
        assert found["posts"][0]["at"] == "2026-11-28T10:00:00+00:00"
        assert found["counters"]["subscribers"] == 12345

    def test_fetch_tme_preview_garbage_is_none(self):
        pv = _pivots()
        assert pv.fetch_tme_preview(
            "star_chan",
            opener=self._opener({"t.me/s/": (200, "<html>")})) is None

    def test_fetch_tme_accepts_plus_number(self):
        from nomorals.agents.osint_tme import fetch_tme

        found = fetch_tme(
            "+2348012345678",
            opener=self._opener({"t.me/": (200, TME_NUMBER_PAGE)}))
        assert found is not None
        assert found["name"] == "Ada Lovelace"
        assert found["phone"] == "+2348012345678"
        assert found["kind"] == "user"

    def test_normalize_number(self):
        pv = _pivots()
        assert pv.normalize_number("08012345678") == "+2348012345678"
        assert pv.normalize_number("+447911123456") == "+447911123456"
        assert pv.normalize_number("004478911123456") == "+4478911123456"
        assert pv.normalize_number("15551234567") == "+15551234567"

    def test_score_bands_and_missing(self):
        pv = _pivots()
        # Rescored 2026-12-02 for the lookup deep-dig: the sweep /
        # message-dig / stories signals joined the table and the old
        # weights were trimmed to keep the sum at 100 — so the old
        # full set (without the new signals) now scores 81, and the
        # new full set scores 100.
        # Rescored 2026-12-03 for deep-dig slice 2: breach /
        # carrier / shared-WhatsApp-groups joined (6 / 3 / 2) and
        # the old weights were trimmed to keep the sum at 100 —
        # so the slice-1 full set now scores 89, and the new full
        # set scores 100.
        full = pv.score_pivots({
            "tg_exists": True, "phone": True, "verified": True,
            "photo": True, "bio": True, "wa_registered": True,
            "wa_business": True, "fragment_for_sale": True,
            "common_chats": 3, "preview_posts": True,
            "sweep": True, "message_dig": True, "stories": True,
            "breach": True, "carrier": True, "wa_shared": 2})
        assert full["score"] == 100
        assert full["band"] == "comprehensive"
        assert full["missing"] == []
        old_full = pv.score_pivots({
            "tg_exists": True, "phone": True, "verified": True,
            "photo": True, "bio": True, "wa_registered": True,
            "wa_business": True, "fragment_for_sale": True,
            "common_chats": 3, "preview_posts": True,
            "sweep": True, "message_dig": True, "stories": True})
        assert old_full["score"] == 89
        assert "breach exposure" in old_full["missing"]
        thin = pv.score_pivots({"tg_exists": True})
        assert thin["score"] == 22
        # Rescored 2026-12-03 for deep-dig slice 2: tg_exists
        # alone is 22 now (was 25), and the band floor for
        # "partial" is 25 — so a bare Telegram profile is
        # honestly "thin", not "partial".
        assert thin["band"] == "thin"
        assert "phone" in thin["missing"]
        assert "WhatsApp registration" in thin["missing"]

    def test_pivot_edges_shape(self):
        pv = _pivots()
        nodes, edges = pv.pivot_edges(
            query="+2348012345678", number="+2348012345678",
            username="ada_ng",
            wa={"registered": True, "business": True},
            tg={"name": "Ada", "phone": "+2348012345678"},
            fragment={"for_sale": True, "listed": True},
            common_chats=[{"title": "Crew"}])
        kinds = {n["kind"] for n in nodes}
        assert {"identity", "phone", "wa", "handle", "tg",
                "group", "signal"} <= kinds
        relations = {e["relation"] for e in edges}
        assert "registered on WhatsApp" in relations
        assert "Telegram profile" in relations
        assert "shared group" in relations
        assert "flag" in relations


# ── id >> 32 is NOT a registration date ─────────────────────────
class IdShiftFalsityTests(unittest.TestCase):
    """The pasted pivots claimed the signup Unix time lives in
    the upper 32 bits of every Telegram user id.  It does not:
    every real user id's upper 32 bits are 0, 1 or 2.  The
    claim confuses MTProto *message* ids (which do carry time
    up there) with *user* ids (sequential counters) — so no
    reg_date_from_id ships, and the dossier keeps the
    ID-range estimate."""

    def test_known_ids_shift_to_nonsense(self):
        for uid in (1, 5478650254, 8133295902, 8355000000,
                    2768409, 5170000000):
            assert uid >> 32 in (0, 1, 2), uid

    def test_no_real_id_can_carry_a_timestamp(self):
        # A 2013-2025 Unix time is 1.38e9..1.76e9; ts << 32
        # would be ~6e18, while real user ids are <= ~8.4e9.
        assert (1762000000 << 32) > 7e18
        assert 8355000000 < (1380000000 << 32)

    def test_dossier_keeps_the_estimate(self):
        from nomorals.social.chat.account_age import (
            render_account_age,
        )

        assert "estimate" in render_account_age(5478650254).lower()


# ── the pivots in the live /lookup ladder ───────────────────────
class PivotRuntimeTests(unittest.TestCase):
    def setUp(self):
        from nomorals.agents.partner_runtime import PartnerRuntime
        from nomorals.storage.db import Database

        self._tmp = tempfile.TemporaryDirectory(prefix="nm-test-pivot-")
        rt = PartnerRuntime.__new__(PartnerRuntime)
        db = Database(":memory:")
        db.migrate()  # production boot migrates; kv_store must exist
        rt.context = SimpleNamespace(
            db=db,
            settings=SimpleNamespace(
                community_dir=self._tmp.name,
                home=self._tmp.name),
        )
        rt._owner_chats = {"5478650254"}
        rt._owner_sender_ids = {"5478650254"}
        self.rt = rt
        surface = GroupSurface(
            GroupStore(Path(self._tmp.name) / "g.json").load())
        surface.record_join(KEY, "7", username="ada",
                            name="Ada Lovelace", ts=NOW)
        surface.store.save()
        self.surface = surface
        self.rt._group_surface_obj = surface
        # every live rung down unless a test arms it; the
        # pivots answer only when a test arms them.
        self.rt._group_adapter = lambda platform: None
        self.rt._lookup_bot_session = lambda: None
        self.rt._lookup_tme = lambda username: {}
        self.rt._lookup_wa_me = lambda number: {}
        self.rt._lookup_fragment = lambda username: {}
        self.rt._lookup_tme_preview = lambda slug: {}

    def tearDown(self):
        self._tmp.cleanup()

    def _dm(self, sender_id, text):
        chat = SimpleNamespace(key=f"telegram:{sender_id}",
                               platform="telegram", kind=ChatKind.DM,
                               chat_id=sender_id)
        return SimpleNamespace(chat=chat, text=text, meta={},
                               sender="someone", sender_id=sender_id)

    def _lookup(self, sender_id, tail):
        out = self.rt.handle_control(
            f"/lookup {tail}", f"telegram:{sender_id}",
            self._dm(sender_id, f"/lookup {tail}"))
        return getattr(out, "text", out)

    def test_number_pivot_dossier_when_wa_and_tme_answer(self):
        self.rt._lookup_wa_me = lambda number: {
            "registered": True, "name": "Ada Lovelace",
            "photo_url": "", "business": False}
        self.rt._lookup_tme = lambda username: {
            "name": "Ada Lovelace", "verified": False,
            "bio": "Builder of things.",
            "photo_url": "https://cdn.example/ada.jpg",
            "subscribers": "", "phone": "+2348012345678",
            "members": "", "kind": "user"} \
            if username.startswith("+") else {}
        out = self._lookup("5478650254", "+2348012345678")
        assert "registered" in out.lower()
        assert "Ada Lovelace" in out
        assert "Builder of things." in out
        assert "Pivot confidence" in out
        assert "whatsapp: registered" in out.lower()
        assert "t.me/+number" in out.lower()
        assert "no record of +2348012345678" not in out.lower()

    def test_number_with_no_pivot_still_no_record(self):
        out = self._lookup("5478650254", "+2348000000000")
        assert "no record of +2348000000000" in out.lower()
        assert "wa.me" in out.lower()
        assert "t.me/+number" in out.lower()

    def test_tme_dossier_carries_fragment_and_preview(self):
        self.rt._lookup_tme = lambda username: {
            "name": "Star Channel", "verified": True,
            "bio": "The channel.", "photo_url": "",
            "subscribers": "12 000", "phone": "",
            "members": "12 000 subscribers",
            "kind": "channel/group"}
        self.rt._lookup_fragment = lambda username: {
            "listed": True, "for_sale": True, "sold": False,
            "price_ton": "1 250", "status": "On auction"}
        self.rt._lookup_tme_preview = lambda slug: {
            "posts": [{"text": "Hello channel", "views": 1200,
                       "at": "2026-11-28T10:00:00+00:00"}],
            "counters": {"subscribers": 12345}}
        out = self._lookup("5478650254", "@star_chan")
        from nomorals.social.chat.design import name as design_name
        assert design_name("Star Channel") in out
        assert "on auction" in out.lower()
        assert "minimum bid 1 250 TON" in out
        assert "Hello channel" in out
        assert "Pivot confidence" in out
        assert "fragment: on auction" in out.lower()
        assert "t.me/s preview: hit" in out.lower()

    def test_tme_dossier_personal_account_gets_no_preview(self):
        self.rt._lookup_tme = lambda username: {
            "name": "Ada Lovelace", "verified": False,
            "bio": "Builder.", "photo_url": "",
            "subscribers": "", "phone": "",
            "members": "", "kind": "user"}
        self.rt._lookup_fragment = lambda username: {
            "listed": False, "for_sale": False, "sold": False,
            "price_ton": ""}
        out = self._lookup("5478650254", "@ada_lovelace")
        from nomorals.social.chat.design import name as design_name
        assert design_name("Ada Lovelace") in out
        assert "not shown" in out.lower()
        assert "previews only channels" in out.lower()
        assert "t.me/s preview: not applicable" in out.lower()

    def test_full_dossier_carries_wa_fragment_and_score(self):
        self.rt._lookup_user_full = lambda uid: {
            "username": "ada", "name": "Ada Lovelace",
            "phone": "+2348012345678", "bot": False,
            "premium": False, "verified": True, "scam": False,
            "fake": False, "restricted": False,
            "support": False, "mutual_contact": True,
            "deleted": False, "lang_code": "en",
            "about": "Builder of things.",
            "status_kind": "offline", "last_seen_ts": None,
            "usernames": [], "personal_channel_id": "",
            "personal_channel_title": "", "has_photo": True,
            "photo_id": "999", "photo_dc": 4, "photo_count": 1,
            "common_chats_count": 0}
        self.rt._lookup_wa_me = lambda number: {
            "registered": True, "name": "Ada Lovelace",
            "photo_url": "", "business": False}
        self.rt._lookup_fragment = lambda username: {
            "listed": True, "for_sale": True, "sold": False,
            "price_ton": "1 250"}
        out = self._lookup("5478650254", "7")
        assert "WhatsApp registration" in out
        assert "registered" in out.lower()
        assert "Fragment" in out
        assert "for sale" in out.lower()
        assert "Pivot confidence" in out
        assert "whatsapp: registered" in out.lower()
        assert "fragment: for sale" in out.lower()

    def test_pivot_edges_land_in_the_graph(self):
        from nomorals.agents.osint_graph import IdentityGraph
        from nomorals.agents.osint_pivots import pivot_edges

        self.rt.context.db.execute(
            "CREATE TABLE IF NOT EXISTS kv_store ("
            "key TEXT PRIMARY KEY, value TEXT NOT NULL, "
            "kind TEXT NOT NULL DEFAULT 'json', "
            "updated_at REAL NOT NULL, expires_at REAL)")
        nodes, edges = pivot_edges(
            query="@star_chan", username="star_chan",
            tg={"name": "Star Channel", "kind": "channel/group"},
            fragment={"listed": True, "for_sale": True},
            common_chats=[{"title": "Crew"}])
        graph = IdentityGraph(self.rt.context)
        graph.record_links(nodes, edges, source="lookup")
        read = IdentityGraph(self.rt.context).node(
            "handle:star_chan", depth=1)
        kinds = {(link["kind"], link["value"])
                 for link in read["links"]}
        assert ("tg", "star_chan") in kinds
        assert ("group", "Crew") in kinds
        assert ("signal", "fragment: for sale") in kinds


# ── the pivots in osint_people's phone loop ─────────────────────
class PeoplePhonesTests(unittest.TestCase):
    def test_phones_loop_runs_live_pivots(self):
        import nomorals.tools.osint_people as people

        ctx = SimpleNamespace(settings=None)
        with mock.patch(
                "nomorals.agents.osint_pivots.fetch_wa",
                lambda n, **kw: {
                    "registered": True, "name": "Ada",
                    "photo_url": "", "business": False}), \
            mock.patch(
                "nomorals.agents.osint_tme.fetch_tme",
                lambda u, **kw: {
                    "name": "Ada", "verified": False, "bio": "",
                    "photo_url": "", "subscribers": "",
                    "phone": "", "members": "", "kind": "user"}):
            out = people.osint_people(
                ctx, json.dumps({"phones": ["+2348012345678"]}))
        section = out["sections"]["phones"]["+2348012345678"]
        assert section["wa_registered"] is True
        assert section["wa_name"] == "Ada"
        assert section["tg_exists"] is True
        assert section["tg_name"] == "Ada"
        assert section["rating"] > 0
        assert any(n["kind"] == "wa" for n in out["nodes"])
        assert any(e["relation"] == "registered on WhatsApp"
                   for e in out["edges"])

    def test_phones_loop_survives_dead_pivots(self):
        import nomorals.tools.osint_people as people

        ctx = SimpleNamespace(settings=None)
        with mock.patch(
                "nomorals.agents.osint_pivots.fetch_wa",
                lambda n, **kw: None), \
            mock.patch(
                "nomorals.agents.osint_tme.fetch_tme",
                lambda u, **kw: None):
            out = people.osint_people(
                ctx, json.dumps({"phones": ["+2348012345678"]}))
        section = out["sections"]["phones"]["+2348012345678"]
        assert section["e164"] == "+2348012345678"
        assert "wa_registered" not in section


if __name__ == "__main__":
    unittest.main()
