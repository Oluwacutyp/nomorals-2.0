"""The music pick-list error block collapses (owner, 2026-12-02).

His /play ishe by lil kesh produced a pick message whose top HALF
was four verbose failure lines — the raw guard text, clipped
mid-word ("likely cause: thi") — burying the MUSIC PICK list below
it. His order: the error/couldn't-download block should be marked
up, like collapse. The failure detail hides behind a tap; the pick
list stays fully visible up front.

Telegram: the detail rides a native expandable blockquote, complete
lines, never clipped. Every other transport has no collapse
affordance: only the count + shape shows, the detail stays
reachable by asking. The same block in the plain failure report
(no pick list) collapses the same way — one shared mechanism,
never a one-off.
"""

import re
from types import SimpleNamespace
from unittest import mock

import pytest

from nomorals.media.picklist import PickCache

# A guard reason long enough that the old 120-char cap clipped it
# mid-word — the screenshot's "likely cause: thi".
LONG_REASON = (
    "download failed: 1. guard — site_error: this link failed "
    "recently (site_error) — not re-fetched (0.0s) likely cause: "
    "this link failed recently on this box, try again later")
LONG_TAIL = "try again later"

SC_URL = "https://soundcloud.com/ayorinde-mafoluku/lifestyle-ya-man"
REAL = {"kind": "soundcloud", "path": SC_URL,
        "title": "Lifestyle (YA MAN)", "artist": "Ayo Maff"}
MATCH = ("Lifestyle (YA MAN)", "Ayo Maff")
SEARCH_ATTEMPTS = ["soundcloud-search — ok (7)"]


@pytest.fixture(autouse=True)
def _clean_pick_cache():
    PickCache.clear()
    yield
    PickCache.clear()


@pytest.fixture(autouse=True)
def _isolated_download_failure_home(tmp_path, monkeypatch):
    # The fall-through consults the durable download-failure
    # memory — a URL recorded dead by an earlier test would be
    # skipped by the next, so each test gets a fresh home.
    from nomorals.media import download_failures as _df

    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    _df.clear_failures()
    yield
    _df.clear_failures()


def _mixin():
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    rt = RuntimeMediaMixin.__new__(RuntimeMediaMixin)
    rt.context = SimpleNamespace()
    rt.gateway = mock.Mock()
    rt.gateway.send.return_value = mock.Mock(ok=True)
    rt.gateway.send_file.return_value = mock.Mock(ok=True)
    return rt


def _chat(platform):
    return SimpleNamespace(key=f"{platform}:12345",
                           platform=platform, chat_id="12345")


def _pick_items():
    return [{"path": "https://example.invalid/song.mp3",
             "title": "Some Song", "artist": "An Artist",
             "duration": 200.0, "kind": "url"}]


def _blocked():
    return [
        ({"kind": "mp3pm", "title": "Ishe", "artist": "Lil Kesh"},
         LONG_REASON),
        ({"kind": "soundcloud", "title": "Ishe", "artist": "Lil Kesh"},
         "soundcloud failed on this song"),
    ]


def _preview():
    return [{"kind": "itunes", "title": "Ishe", "artist": "Lil Kesh"}]


# ── the shared collapse helper ────────────────────────────────────────


def test_collapse_block_telegram_is_expandable_blockquote():
    from nomorals.social.chat.present import collapse_block

    out = collapse_block("2 matches blocked.",
                         ["⚠ first line", "⚠ second line"],
                         "telegram-bot")
    assert out.startswith("2 matches blocked.\n<blockquote expandable>")
    assert out.endswith("</blockquote>")
    assert "⚠ first line\n⚠ second line" in out


def test_collapse_block_escapes_markup_in_detail():
    from nomorals.social.chat.present import collapse_block

    out = collapse_block("1 match blocked.",
                         ["⚠ found “A <B>” on mp3pm — blocked."],
                         "telegram-bot")
    assert "&lt;B&gt;" in out
    assert "<B>" not in out


def test_collapse_block_other_platforms_show_summary_only():
    from nomorals.social.chat.present import collapse_block

    for platform in ("whatsapp", "discord", "web", "", "local"):
        out = collapse_block("2 matches blocked.",
                             ["⚠ first line (site_error: boom)"],
                             platform)
        assert "<blockquote" not in out
        assert "site_error" not in out
        assert "2 matches blocked." in out
        assert "ask me why for the detail." in out


def test_collapse_block_empty_detail_is_summary_only():
    from nomorals.social.chat.present import collapse_block

    assert collapse_block("nothing blocked.", [], "telegram-bot") \
        == "nothing blocked."
    assert collapse_block("nothing blocked.", [], "whatsapp") \
        == "nothing blocked."


# ── the pick-list offer ───────────────────────────────────────────────


def test_telegram_offer_collapses_blocked_lines():
    rt = _mixin()
    offer = rt._play_picklist_offer(
        _pick_items(), _blocked(), _preview(),
        "ishe by lil kesh", _chat("telegram-bot"))
    assert offer
    # The visible head names the count and the shape — never the
    # raw guard text.
    head = offer.split("<blockquote")[0]
    assert "3 matches blocked or preview-only." in head
    assert "site_error" not in head
    # The detail is complete inside the collapse — the old cap
    # clipped this exact tail mid-word ("likely cause: thi").
    assert "<blockquote expandable>" in offer
    assert "</blockquote>" in offer
    assert LONG_TAIL in offer
    assert "only as a 30-second preview" in offer
    # The pick list itself is untouched and up front: the styled
    # header, ASCII rows, the pick token the adapters derive
    # buttons from. The rows wear the design now (owner order
    # 2026-12-05): the title is a name in script — the row NUMBER
    # stays plain ASCII, which is what the derivation keys on.
    from nomorals.social.chat.design import header as _header
    from nomorals.social.chat.design import name as _name

    assert _header("MUSIC PICK") in offer
    assert re.search(rf"^1\. {re.escape(_name('Some Song'))}", offer,
                     re.M)
    assert re.search(r"pick:[0-9a-f]{8}", offer)


def test_whatsapp_offer_shows_summary_only():
    rt = _mixin()
    offer = rt._play_picklist_offer(
        _pick_items(), _blocked(), _preview(),
        "ishe by lil kesh", _chat("whatsapp"))
    assert offer
    assert "<blockquote" not in offer
    assert "site_error" not in offer
    assert "3 matches blocked or preview-only." in offer
    assert "ask me why for the detail." in offer
    from nomorals.social.chat.design import header as _header

    assert _header("MUSIC PICK") in offer
    assert re.search(r"pick:[0-9a-f]{8}", offer)


def test_offer_without_blocked_matches_unchanged():
    rt = _mixin()
    offer = rt._play_picklist_offer(
        _pick_items(), [], [], "some song", _chat("telegram-bot"))
    assert offer
    assert "<blockquote" not in offer
    assert "ask me why" not in offer
    assert "none of the results matched your request" in offer
    assert re.search(r"pick:[0-9a-f]{8}", offer)


def test_blocked_line_full_keeps_reason_whole():
    rt = _mixin()
    item = {"kind": "mp3pm", "title": "Ishe", "artist": "Lil Kesh"}
    assert LONG_TAIL not in rt._play_blocked_line(item, LONG_REASON)
    assert LONG_TAIL in rt._play_blocked_line(
        item, LONG_REASON, full=True)


# ── the plain failure report (no pick list) ──────────────────────────


def test_plain_failure_collapses_blocked_lines():
    rt = _mixin()
    chat = _chat("telegram-bot")
    engine = mock.Mock()
    engine.queue.return_value = []
    engine.download.return_value = {"ok": False, "reason": LONG_REASON}
    out, sent = rt._play_send_with_fallthrough(
        engine, dict(REAL), [], SEARCH_ATTEMPTS, chat,
        match=MATCH, query="lifestyle (YA MAN) by Ayo Maff")
    assert sent is False
    assert "couldn't download" in out
    head = out.split("<blockquote")[0]
    assert "1 match blocked." in head
    assert "site_error" not in head
    assert "<blockquote expandable>" in out
    assert LONG_TAIL in out


def test_plain_failure_whatsapp_shows_summary_only():
    rt = _mixin()
    chat = _chat("whatsapp")
    engine = mock.Mock()
    engine.queue.return_value = []
    engine.download.return_value = {"ok": False, "reason": LONG_REASON}
    out, sent = rt._play_send_with_fallthrough(
        engine, dict(REAL), [], SEARCH_ATTEMPTS, chat,
        match=MATCH, query="lifestyle (YA MAN) by Ayo Maff")
    assert sent is False
    assert "<blockquote" not in out
    assert "site_error" not in out
    assert "1 match blocked." in out
    assert "ask me why for the detail." in out
