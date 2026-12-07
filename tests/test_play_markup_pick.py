"""The /play failure offer edits as real markup, and pick rows wear the
design — without breaking the two load-bearing lines.

Defect 1 (live, owner 2026-12-05): the /play failure/offer text
carries a real ``<blockquote expandable>`` from ``collapse_block``,
but the ack-edit path (``_play_download_bg`` -> ``_edit_chat_message``
-> adapter ``edit_message``) never passed a parse_mode, so Telegram
showed the raw tags literally. The edit must carry parse_mode HTML
for HTML-bearing text. (A note in this docstring used to claim the
missing parse_mode also explained the ``&#x27;`` entities showing
raw — that premise is FALSE: parse_mode HTML does NOT make Telegram
decode ``&#x27;``; the owner screenshot 2026-12-07 shows them raw
with parse_mode HTML in effect. The entities are fixed at the
source — content escaping is quote=False — not by the parse mode.)

Defect 2: the pick-list rows were bare — the header and query wear
the design, the rows did not. Rows now wear it (names in script) while
the two load-bearing lines stay byte-identical plain ASCII: the row
numbers (``1. ...``, adapters derive buttons from ASCII digit + ``". "``)
and the ``pick:<token>`` marker.

Defect 3: the sweep's grown freesound rung returned page titles
("resend the verification email", "Collections", "Random sound") as
candidates. A candidate whose title is a page/site string, not a
track, never reaches a pick list.
"""

from types import SimpleNamespace
from unittest import mock


class _ModeAdapter:
    """Records edits WITH the parse_mode the edit carried."""

    def __init__(self):
        self.edits = []  # (message_id, text, buttons, parse_mode)

    def _derive_buttons(self, chat, text):
        from nomorals.social.chat.adaptive_buttons import (
            adaptive_buttons_for,
        )
        from nomorals.social.chat.tgbot_buttons import personal_buttons_for

        return (personal_buttons_for(text, "")
                or adaptive_buttons_for(origin_command="", text=text))

    def edit_message(self, chat, message_id, text, *, buttons=None,
                     parse_mode=""):
        self.edits.append((str(message_id), text, buttons, parse_mode))
        return {"ok": True}

    def edit_progress(self, chat, message_id, text):
        self.edits.append((str(message_id), text, None, ""))
        return {"ok": True}


class _PlainAdapter:
    """An adapter whose edit verb takes no buttons/parse_mode kwarg."""

    def __init__(self):
        self.edits = []

    def edit_message(self, chat, message_id, text):
        self.edits.append((str(message_id), text))
        return {"ok": True}

    def edit_progress(self, chat, message_id, text):
        self.edits.append((str(message_id), text))
        return {"ok": True}


class _FakeGateway:
    """Records sends; plays the adapter for edit verbs."""

    def __init__(self, adapter):
        self.adapter = adapter
        self.sent = []
        self._n = 0

    def send(self, platform, chat, text, **kw):
        self._n += 1
        self.sent.append((platform, chat, text))
        return SimpleNamespace(ok=True, platform=platform,
                               message_id=f"m{self._n}")

    def _adapter_for(self, platform):
        return self.adapter


def _handler(adapter):
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    rt = RuntimeMediaMixin.__new__(RuntimeMediaMixin)
    rt.context = SimpleNamespace()
    rt.gateway = _FakeGateway(adapter)
    return rt


def _chat(chat_id="12345", platform="telegram-bot"):
    chat = mock.Mock()
    chat.platform = platform
    chat.chat_id = chat_id
    chat.key = f"{platform}:{chat_id}"
    return chat


def _cands(n=8):
    from nomorals.media.resolver import ResolvedAudio

    return [ResolvedAudio(
        ok=True, path_or_url=f"https://example.com/track{i}.mp3",
        title=f"Track {i}", artist="T.I BLAZE", duration=151.0,
        kind="audiomack", source_name="Audiomack search",
        downloadable=True) for i in range(1, n + 1)]


def _offer_text(token="a1b2c3d4"):
    from nomorals.media.picklist import format_picklist
    from nomorals.social.chat.present import collapse_block

    head = collapse_block(
        "couldn't download “lose my mind by ti blaze” — 1 match "
        "blocked or preview-only.",
        ["⚠ found “Lose My Mind” — T.I Blaze_Music on YouTube — but "
         "couldn't download it (YouTube download failed)"],
        "telegram-bot")
    assert "<blockquote expandable>" in head
    return (head
            + "\nthe other results didn't match your request closely "
            "enough to send one blind — pick one:\n"
            + format_picklist(_cands(), "lose my mind by ti blaze",
                              token))


def _collect(chat_key, title="lose my mind by ti blaze", timeout=10.0):
    from nomorals.core.jobs import shared_registry

    snaps = shared_registry().list(
        labels={"owner": "play", "chat": chat_key, "title": title})
    assert snaps, f"no play job for {chat_key}/{title}"
    job = shared_registry().collect(snaps[-1]["id"], timeout=timeout)
    assert job is not None and job.done(), \
        f"job never finished: {job.status if job else None}"
    return job


def _button_total(buttons):
    return sum(len(row) for row in buttons if row)


# ── 1: the offer edit carries parse_mode HTML ─────────────────────────


def test_body_edits_blockquote_offer_with_html_parse_mode():
    rt = _handler(_ModeAdapter())
    chat = _chat("mode-1")
    offer = _offer_text()
    out = rt._play_download_bg(
        chat, chat.key, "⏳ lose my mind by ti blaze",
        lambda: (offer, False),
        title="lose my mind by ti blaze")
    assert out == ""
    job = _collect(chat.key)
    assert job.result["delivered"] is True
    assert len(rt.gateway.adapter.edits) == 1
    _mid, text, buttons, parse_mode = rt.gateway.adapter.edits[0]
    assert text == offer
    assert "<blockquote expandable>" in text
    assert parse_mode == "HTML"
    assert buttons is not None
    assert _button_total(buttons) == 8


def test_body_edits_plain_final_without_parse_mode():
    rt = _handler(_ModeAdapter())
    chat = _chat("mode-2")
    final = "couldn't download “lose my mind by ti blaze” — every match was blocked."
    out = rt._play_download_bg(
        chat, chat.key, "⏳ lose my mind by ti blaze",
        lambda: (final, False),
        title="lose my mind by ti blaze")
    assert out == ""
    job = _collect(chat.key)
    assert job.result["delivered"] is True
    assert len(rt.gateway.adapter.edits) == 1
    _mid, _text, _buttons, parse_mode = rt.gateway.adapter.edits[0]
    assert parse_mode == ""


def test_edit_chat_message_passes_parse_mode():
    rt = _handler(_ModeAdapter())
    chat = _chat("mode-3")
    text = "<blockquote expandable>detail line</blockquote>"
    assert rt._edit_chat_message(chat, "m1", text, buttons=[],
                                 parse_mode="HTML") is True
    _mid, _text, _buttons, parse_mode = rt.gateway.adapter.edits[0]
    assert parse_mode == "HTML"


def test_edit_chat_message_falls_back_for_adapters_without_parse_mode():
    rt = _handler(_PlainAdapter())
    chat = _chat("mode-4")
    text = "<blockquote expandable>detail line</blockquote>"
    assert rt._edit_chat_message(chat, "m1", text, buttons=[],
                                 parse_mode="HTML") is True
    assert rt.gateway.adapter.edits == [("m1", text)]


# ── 2: styled pick rows keep the load-bearing lines ───────────────────


def _styled_text(n=3):
    from nomorals.media.picklist import PickCache, format_picklist

    cands = _cands(n)
    token = PickCache.store(cands, "telegram-bot:12345")
    return format_picklist(cands, "lose my mind by ti blaze", token), \
        cands, token


def test_styled_pick_rows_keep_ascii_numbers_and_marker():
    text, _cands, token = _styled_text()
    rows = [ln for ln in text.splitlines()
            if ln[:2].rstrip(".").isdigit() and ln[1:3] == ". "]
    assert len(rows) == 3
    assert rows[0].startswith("1. ")
    assert rows[1].startswith("2. ")
    assert rows[2].startswith("3. ")
    assert f"pick:{token}" in text.splitlines()
    assert "— pick one" in text


def test_styled_pick_rows_wear_script_names():
    from nomorals.social.chat.design import name

    text, _cands, _token = _styled_text()
    rows = [ln for ln in text.splitlines() if ln.startswith(("1. ", "2. ", "3. "))]
    assert name("Track 1") in rows[0]
    assert name("T.I BLAZE") in rows[0]
    # the plain ASCII title/artist no longer appear literally
    assert "Track 1" not in rows[0]
    assert "T.I BLAZE" not in rows[0]
    # duration and source tag stay plain
    assert "(2:31)" in rows[0]
    assert "[Audiomack]" in rows[0]


def test_styled_pick_rows_still_derive_buttons():
    from nomorals.social.chat.tgbot_buttons import buttons_for_text

    text, _cands, token = _styled_text(8)
    kb = buttons_for_text(text)
    assert kb is not None
    flat = [b for row in kb for b in row]
    assert len(flat) == 8
    assert ("1", f"play pick {token} 1") in flat
    assert ("8", f"play pick {token} 8") in flat


def test_styled_pick_rows_resolve_taps_to_the_same_candidate():
    from nomorals.media.picklist import PickCache

    text, cands, token = _styled_text(8)
    entry = PickCache.get(token)
    assert entry is not None
    # the 3rd rendered row names the 3rd cached candidate, so tapping
    # "3" downloads the track the row showed — never a neighbour.
    from nomorals.social.chat.design import name

    rows = [ln for ln in text.splitlines() if ln.startswith("3. ")]
    assert len(rows) == 1
    assert name(cands[2].title) in rows[0]
    assert entry.candidates[2].title == cands[2].title
    assert entry.candidates[2].path_or_url == cands[2].path_or_url


# ── 3: freesound page titles never reach a pick list ──────────────────


def test_junk_titles_are_junk():
    from nomorals.media.picklist import is_junk_track_title

    for junk in ("resend the verification email",
                 "Collections",
                 "Random sound",
                 "resend the verification email [grown:cdn.freesound.org]",
                 "  Random Sound  "):
        assert is_junk_track_title(junk) is True, junk
    for real in ("Lose My Mind",
                 "Ocean Waves Ambience",
                 "Collections of Love",
                 "Random Sound Waves",
                 "",
                 "  "):
        assert is_junk_track_title(real) is False, real


def test_sweep_drops_junk_titles():
    from nomorals.media.resolver import ResolvedAudio, SourceResolver

    def _cand(title, kind, url):
        return ResolvedAudio(
            ok=True, path_or_url=url, title=title, artist="",
            duration=0.0, kind=kind, source_name="grown source",
            downloadable=True)

    junk = [
        _cand("resend the verification email", "grown:cdn.freesound.org",
              "https://cdn.freesound.org/previews/1.mp3"),
        _cand("Collections", "grown:cdn.freesound.org",
              "https://cdn.freesound.org/previews/2.mp3"),
        _cand("Random sound", "grown:cdn.freesound.org",
              "https://cdn.freesound.org/previews/3.mp3"),
        _cand("resend the verification email [grown:cdn.freesound.org]",
              "grown:cdn.freesound.org",
              "https://cdn.freesound.org/previews/4.mp3"),
    ]
    real = [
        _cand("Lose My Mind", "openverse",
              "https://example.com/lose-my-mind.mp3"),
        _cand("Ocean Waves Ambience", "grown:cdn.freesound.org",
              "https://cdn.freesound.org/previews/5.mp3"),
    ]
    r = SourceResolver(None)
    names = ["_mp3pm_search_many", "_mp3juice_search_many",
             "_netnaija_search_many", "_notjustok_search_many",
             "_tooxclusive_search_many", "_loadedhitz_search_many",
             "_soundcloud_search_many", "_audiomack_search_many",
             "_bandcamp_search_many", "_youtube_search_many",
             "_youtube_music_search_many", "_archiveorg_search_many",
             "_jamendo_search_many", "_fma_search_many",
             "_jiosaavn_search_many", "_deezer_search_many",
             "_mdundo_search_many", "_musicbrainz_search_many",
             "_openverse_search_many", "_wikimedia_search_many",
             "_itunes_search_many"]
    with (mock.patch.object(r, "_openverse_search_many",
                             return_value=junk + real),
          mock.patch.multiple(
              r, **{n: mock.Mock(return_value=[]) for n in names
                    if n != "_openverse_search_many"})):
        out = r.search_candidates("lose my mind by ti blaze")
    titles = [c.title for c in out]
    assert "Lose My Mind" in titles
    assert "Ocean Waves Ambience" in titles
    for j in ("resend the verification email",
              "Collections",
              "Random sound",
              "resend the verification email [grown:cdn.freesound.org]"):
        assert j not in titles, j
