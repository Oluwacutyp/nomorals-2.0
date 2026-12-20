"""Theme-aware DJ: the winning party theme steers the radio's picks.

Coverage for the theme work on feat/music-universal (ballot ported
from feat/games-economy, listening-party DJ layer ported from
feat/listening-party, theme steering new here):

* the theme map itself (resolve / banner / variants / no-match);
* the radio's next-song selection under several themes, and the
  unthemed behaviour unchanged;
* a mid-party theme change steering the next pick;
* the vote -> party -> DJ chain end-to-end through the real
  ``/party`` commands, with fakes standing in for search +
  download + delivery — no network, no live chat;
* the honest fallback when a theme has no catalogue match;
* theme-first suggestions with the off-theme option marked;
* theme-fitting variant suggestions (never forced);
* theme-visible presentation (announcements, opener, queue).

The fake catalogue spans genres so a themed pick is checkable by
genre, not by one lucky title.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nomorals.community.parties import (  # noqa: E402
    PartyManager, PartyStore, _party_manager, control_party,
    party_buttons,
)
from nomorals.music import radio as radio_mod  # noqa: E402
from nomorals.music import themes as themes_mod  # noqa: E402
from nomorals.music.radio import RadioStation  # noqa: E402
from nomorals.music.track import Track  # noqa: E402
from nomorals.social.chat.base import ChatKind  # noqa: E402


# -- fake catalogue + search ----------------------------------------------

def _catalog() -> list[Track]:
    return [
        Track(title="Lose My Mind", artist="TI Blaze",
              album="El Major", genre="afrobeats", duration_s=200,
              source="spotify"),
        Track(title="Try Me", artist="TI Blaze",
              album="El Major", genre="afrobeats", duration_s=190,
              source="soundcloud"),
        Track(title="Calm Down", artist="Rema",
              album="Rave & Roses", genre="afrobeats", duration_s=220,
              source="spotify"),
        Track(title="Essence", artist="Wizkid",
              album="Made in Lagos", genre="afrobeats", duration_s=250,
              source="spotify"),
        Track(title="Not Like Us", artist="Kendrick Lamar",
              album="GNX", genre="hip-hop", duration_s=270,
              source="spotify"),
        Track(title="God's Plan", artist="Drake",
              album="Scorpion", genre="hip-hop", duration_s=200,
              source="spotify"),
        Track(title="Levitating", artist="Dua Lipa",
              album="Future Nostalgia", genre="pop", duration_s=203,
              source="spotify"),
        Track(title="Cruel Summer", artist="Taylor Swift",
              album="Lover", genre="pop", duration_s=178,
              source="spotify"),
        Track(title="Snooze", artist="SZA",
              album="SOS", genre="r&b", duration_s=200,
              source="spotify"),
        Track(title="Tobechukwu", artist="Nathaniel Bassey",
              album="Hallelujah Live", genre="gospel", duration_s=400,
              source="soundcloud"),
        Track(title="Midnight LoFi", artist="Lofi Beats",
              album="Study", genre="lofi", duration_s=180,
              source="library"),
    ]


def _fake_search(catalog: list[Track]):
    def search(query: str, limit: int) -> list[Track]:
        q = (query or "").lower()
        out = [t for t in catalog
               if q in t.artist.lower() or q in t.genre.lower()
               or q in t.album.lower() or q in t.title.lower()]
        return out[:limit]
    return search


class FakeAudio:
    """Resolver + deliver hooks that record every call."""

    def __init__(self) -> None:
        self.resolved: list[str] = []
        self.delivered: list[tuple[str, str]] = []

    def resolve(self, query: str) -> dict[str, Any] | None:
        self.resolved.append(query)
        q = query.lower()
        for track in _catalog():
            if track.title.lower() in q:
                return {"path": f"/tmp/fake-audio/{track.title}.mp3",
                        "title": track.title, "artist": track.artist,
                        "duration": float(track.duration_s),
                        "source": track.source}
        for track in _catalog():
            if track.artist.lower() in q:
                return {"path": f"/tmp/fake-audio/{track.title}.mp3",
                        "title": track.title, "artist": track.artist,
                        "duration": float(track.duration_s),
                        "source": track.source}
        return None

    def deliver(self, path: str, caption: str) -> bool:
        self.delivered.append((path, caption))
        return True


@pytest.fixture()
def manager(tmp_path: Path):
    audio = FakeAudio()
    mgr = PartyManager(
        store=PartyStore(tmp_path / "parties"),
        audio_resolver=audio.resolve,
        deliver_audio=audio.deliver,
        radio_search=_fake_search(_catalog()),
    )
    mgr._audio = audio  # type: ignore[attr-defined]
    return mgr


def _live_party(mgr: PartyManager, group: str = "telegram:-1001",
                theme: str = "afrobeats"):
    party = mgr.create_party(group, "Friday Party", time.time() + 60,
                             host="host1", theme=theme)
    assert party is not None
    assert mgr.start_party(party)
    return party


def _station(theme: str = "") -> RadioStation:
    station = RadioStation(chat_id="theme-test",
                           search=_fake_search(_catalog()))
    assert station.start("Lose My Mind") is not None
    if theme:
        station.set_theme(theme)
    return station


def _text(result: Any) -> str:
    if isinstance(result, str):
        return result
    return str(getattr(result, "text", result))


# -- the theme map ----------------------------------------------------------

def test_resolve_theme_known_names_aliases_keywords() -> None:
    assert themes_mod.resolve_theme("Afrobeats").key == "afrobeats"
    assert themes_mod.resolve_theme("naija").key == "afrobeats"
    assert themes_mod.resolve_theme("80s night").key == "throwback"
    assert themes_mod.resolve_theme("old school").key == "throwback"
    assert themes_mod.resolve_theme("date night").key == "romantic"
    assert themes_mod.resolve_theme("lofi").key == "chill"
    assert themes_mod.resolve_theme("trap").key == "hip-hop"
    assert themes_mod.resolve_theme("gym").key == "workout"
    assert themes_mod.resolve_theme("worship").key == "gospel"


def test_resolve_theme_unknown_is_none_not_a_guess() -> None:
    assert themes_mod.resolve_theme("underwater basket weaving") is None
    assert themes_mod.resolve_theme("") is None
    assert themes_mod.resolve_theme("   ") is None


def test_theme_banner_carries_emoji_and_styling() -> None:
    banner = themes_mod.theme_banner("afrobeats")
    assert "🪘" in banner, banner
    # Styled through the shared design layer: the name is not the
    # plain text it went in as.
    assert "Afrobeats" not in banner, banner
    assert themes_mod.theme_banner("underwater basket weaving") == \
        "underwater basket weaving"


def test_theme_variants_fit_the_style() -> None:
    assert themes_mod.theme_variants("afrobeats")[:2] == [
        "slowed", "reverb"]
    assert "nightcore" in themes_mod.theme_variants("party")
    assert "sped up" in themes_mod.theme_variants("workout")
    assert themes_mod.theme_variants("underwater basket weaving") == []


# -- the radio under a theme --------------------------------------------------

@pytest.mark.parametrize("theme,genres", [
    ("afrobeats", {"afrobeats"}),
    ("hip-hop", {"hip-hop"}),
    ("pop", {"pop"}),
    ("gospel", {"gospel"}),
    ("chill", {"lofi"}),
])
def test_themed_radio_picks_match_the_theme(theme: str,
                                            genres: set[str]) -> None:
    station = _station(theme)
    pick = station.next_track()
    assert pick is not None
    assert pick.genre in genres, \
        f"theme {theme} picked {pick.display} ({pick.genre})"


def test_unthemed_radio_is_unchanged() -> None:
    station = _station()
    pick = station.next_track()
    assert pick is not None
    # Same artist + album + genre as the seed: the old similarity
    # order, with no theme in play.
    assert pick.title == "Try Me" and pick.artist == "TI Blaze"
    assert station.theme == "" and station.theme_unmapped is False


def test_unmapped_theme_falls_back_to_unthemed_picks() -> None:
    station = _station("underwater basket weaving")
    assert station.theme_unmapped is True
    pick = station.next_track()
    assert pick is not None
    assert pick.title == "Try Me" and pick.artist == "TI Blaze"
    assert "no match" in station.now_playing_text()


def test_set_theme_returns_mapped_flag() -> None:
    station = RadioStation(chat_id="t", search=_fake_search(_catalog()))
    assert station.set_theme("afrobeats") is True
    assert station.set_theme("underwater basket weaving") is False
    assert station.set_theme("") is True
    assert station.theme == ""


# -- mid-party theme change ----------------------------------------------------

def test_mid_party_theme_change_steers_next_pick(manager: PartyManager) -> None:
    party = _live_party(manager, theme="afrobeats")
    manager.radio_start(party, "Lose My Mind")
    first = manager.next_track(party)
    assert first is not None and first["genre"] == "afrobeats"
    ok, how = manager.set_party_theme(party, "hip-hop", who="host1")
    assert ok and how == "mapped"
    assert party.theme == "hip-hop"
    nxt = manager.next_track(party)
    assert nxt is not None
    assert nxt["genre"] == "hip-hop", f"after the change: {nxt}"


def test_theme_change_is_host_only(manager: PartyManager) -> None:
    party = _live_party(manager, theme="afrobeats")
    ok, how = manager.set_party_theme(party, "pop", who="intruder")
    assert ok is False
    assert party.theme == "afrobeats"
    ok, _ = manager.set_party_theme(party, "pop", who="host1")
    assert ok is True and party.theme == "pop"


def test_theme_clear_plays_open(manager: PartyManager) -> None:
    party = _live_party(manager, theme="afrobeats")
    manager.radio_start(party, "Lose My Mind")
    ok, how = manager.set_party_theme(party, "off", who="host1")
    assert ok and how == "cleared"
    assert party.theme == ""
    station = manager._radio_manager().station_for(party.group_id)
    assert station.theme == ""


def test_unmapped_mid_party_change_says_so(manager: PartyManager) -> None:
    party = _live_party(manager, theme="afrobeats")
    ok, how = manager.set_party_theme(
        party, "underwater basket weaving", who="host1")
    assert ok and how == "unmapped"
    assert any("no match" in m for m in party.outbox)


# -- the ballot (ported from feat/games-economy) -------------------------------

def test_party_theme_vote_double_counts_and_applies(tmp_path: Path) -> None:
    ctx = SimpleNamespace(settings=SimpleNamespace(
        community_dir=str(tmp_path)))
    mgr = _party_manager(ctx)
    gid = "telegram-bot:-1001"
    entry = mgr.cast_theme_vote(gid, "u1", "Afrobeats", weight=2)
    assert entry["weight"] == 2
    entry = mgr.cast_theme_vote(gid, "u1", "afrobeats", weight=2)
    assert entry["weight"] == 4, "same theme, case-insensitive"
    assert entry["name"] == "Afrobeats", "first-seen casing wins"
    mgr.cast_theme_vote(gid, "u2", "Throwback", weight=2)
    standings = mgr.theme_standings(gid)
    assert standings[0]["name"] == "Afrobeats"
    assert standings[1]["name"] == "Throwback"
    chat = SimpleNamespace(platform="telegram-bot", chat_id="-1001",
                           kind=ChatKind.GROUP)
    out = control_party("themes", context=ctx, chat=chat,
                        sender_id="u1", sender="Ada")
    assert "Afrobeats" in out and "4 vote(s)" in out, out
    # A new party with no theme of its own takes the winner —
    # and the ballot is spent on that one party.
    out = control_party("new Friday Night", context=ctx, chat=chat,
                        sender_id="u1", sender="Ada")
    assert "Afrobeats" in out, out
    party = mgr.store.load(gid)[-1]
    assert party.theme == "Afrobeats"
    assert mgr.theme_standings(gid) == []
    assert "no theme votes yet" in control_party(
        "themes", context=ctx, chat=chat, sender_id="u1", sender="Ada")
    # A host-named theme leaves the ballot for the next party.
    mgr.cast_theme_vote(gid, "u1", "Chill", weight=2)
    out = control_party("new Saturday | Throwback", context=ctx,
                        chat=chat, sender_id="u1", sender="Ada")
    assert mgr.store.load(gid)[-1].theme == "Throwback"
    assert mgr.theme_standings(gid), "explicit theme must not eat votes"


# -- the chain, end to end through /party --------------------------------------

def _group_chat():
    return SimpleNamespace(platform="telegram", chat_id="-1001",
                           kind="group", thread_id="", key="telegram:-1001")


def test_theme_vote_to_party_to_dj_chain(tmp_path: Path) -> None:
    """Vote -> new party (ballot winner) -> start (themed opener)
    -> bare /party radio (theme seed) -> themed pick -> host
    re-themes -> next pick follows the new theme.  All through
    the real /party commands, with fakes for search + audio."""
    audio = FakeAudio()
    search = _fake_search(_catalog())
    ctx = SimpleNamespace(
        settings=SimpleNamespace(community_dir=str(tmp_path)))
    chat = _group_chat()
    kw = dict(context=ctx, chat=chat, radio_search=search,
              audio_resolver=audio.resolve,
              deliver_audio=audio.deliver)
    mgr = _party_manager(ctx)
    gid = "telegram:-1001"
    mgr.cast_theme_vote(gid, "u1", "Afrobeats", weight=2)
    mgr.cast_theme_vote(gid, "u2", "Throwback", weight=2)

    out = _text(control_party("new Friday Night", sender_id="host1",
                              sender="Host", **kw))
    assert "Afrobeats" in out, out
    out = _text(control_party("start", sender_id="host1",
                              sender="Host", **kw))
    assert "LIVE" in out and "🪘" in out, out
    assert "cued from TI Blaze" in out, out

    # Bare /party radio opens the set from the theme — no seed typed.
    out = _text(control_party("radio", sender_id="host1",
                              sender="Host", **kw))
    assert "TI Blaze" in out or "afrobeats" in out.lower(), out
    party = mgr.store.live(gid)
    assert party is not None and party.radio_on is True
    assert party.current_track is not None
    assert party.current_track.get("artist") in (
        "TI Blaze", "Rema", "Wizkid"), party.current_track

    # The DJ's next pick stays in the theme while the queue is dry.
    out = _text(control_party("next", sender_id="alice",
                              sender="Alice", **kw))
    party = mgr.store.live(gid)
    assert party is not None
    assert party.current_track is not None
    assert party.current_track.get("artist") in (
        "TI Blaze", "Rema", "Wizkid"), party.current_track

    # Host re-themes mid-party: the next pick follows the new theme.
    out = _text(control_party("theme hip-hop", sender_id="host1",
                              sender="Host", **kw))
    assert "hip-hop" in out.lower() or "🎤" in out, out
    party = mgr.store.live(gid)
    assert party is not None and party.theme == "hip-hop"
    out = _text(control_party("next", sender_id="alice",
                              sender="Alice", **kw))
    party = mgr.store.live(gid)
    assert party is not None
    assert party.current_track is not None
    assert party.current_track.get("artist") in (
        "Kendrick Lamar", "Drake"), party.current_track


def test_opener_for_unmapped_theme_is_honest(tmp_path: Path) -> None:
    ctx = SimpleNamespace(
        settings=SimpleNamespace(community_dir=str(tmp_path)))
    chat = _group_chat()
    control_party("new Friday | underwater basket weaving",
                  context=ctx, chat=chat, sender_id="host1")
    out = _text(control_party("start", context=ctx, chat=chat,
                              sender_id="host1"))
    assert "no match" in out, out
    assert "plays open" in out, out


def test_party_show_and_queue_carry_the_theme(manager: PartyManager) -> None:
    party = _live_party(manager, theme="afrobeats")
    manager.request_track(party, "alice", "Lose My Mind")
    from nomorals.community.parties import _render_party

    rendered = _render_party(party, manager.theme_standings(
        party.group_id))
    assert "🪘" in rendered, rendered
    # The queue header carries the theme (name styled by the
    # shared design layer, so match the emoji + "night", not the
    # plain name).
    assert " night" in rendered, rendered


def test_theme_command_via_control(tmp_path: Path) -> None:
    ctx = SimpleNamespace(
        settings=SimpleNamespace(community_dir=str(tmp_path)))
    chat = _group_chat()
    control_party("new Friday | afrobeats", context=ctx, chat=chat,
                  sender_id="host1")
    control_party("start", context=ctx, chat=chat, sender_id="host1")
    out = _text(control_party("theme pop", context=ctx, chat=chat,
                              sender_id="mallory"))
    assert "only the host" in out, out
    out = _text(control_party("theme pop", context=ctx, chat=chat,
                              sender_id="host1"))
    assert "✨" in out or "Pop" in out, out
    out = _text(control_party("theme", context=ctx, chat=chat,
                              sender_id="host1"))
    assert "Pop" in out or "✨" in out, out


# -- suggestions ---------------------------------------------------------------

def test_suggest_theme_first_with_off_theme_marked() -> None:
    # Seed outside the theme (hip-hop) so the pool holds an
    # off-theme option to mark; the theme still leads.
    station = RadioStation(chat_id="theme-test",
                           search=_fake_search(_catalog()))
    assert station.start("Not Like Us") is not None
    station.set_theme("afrobeats")
    picks = station.suggest_next(5)
    assert picks, "a playing themed station suggests"
    assert picks[0][1] is True, "theme first"
    assert any(on is False for _, on in picks), \
        "one off-theme option, marked — never hidden"
    assert all(t.genre == "afrobeats" for t, on in picks if on)


def test_suggest_unthemed_has_no_off_theme_mark() -> None:
    station = _station()
    picks = station.suggest_next(5)
    assert picks and all(on is True for _, on in picks)


def test_party_suggest_via_control(tmp_path: Path) -> None:
    audio = FakeAudio()
    search = _fake_search(_catalog())
    ctx = SimpleNamespace(
        settings=SimpleNamespace(community_dir=str(tmp_path)))
    chat = _group_chat()
    kw = dict(context=ctx, chat=chat, radio_search=search,
              audio_resolver=audio.resolve,
              deliver_audio=audio.deliver)
    control_party("new Friday | afrobeats", sender_id="host1",
                  sender="Host", **kw)
    control_party("start", sender_id="host1", sender="Host", **kw)
    out = _text(control_party("suggest", sender_id="alice",
                              sender="Alice", **kw))
    assert "DJ suggests" in out, out
    assert "off-theme" in out, out
    assert "TI Blaze" in out or "Rema" in out or "Wizkid" in out, out


def test_party_suggest_unmapped_theme_is_honest(tmp_path: Path) -> None:
    # An unmapped theme must not claim a theme steer that isn't
    # happening: suggestions play open and the footer says so.
    audio = FakeAudio()
    search = _fake_search(_catalog())
    ctx = SimpleNamespace(
        settings=SimpleNamespace(community_dir=str(tmp_path)))
    chat = _group_chat()
    kw = dict(context=ctx, chat=chat, radio_search=search,
              audio_resolver=audio.resolve,
              deliver_audio=audio.deliver)
    control_party("new Friday | underwater basket weaving",
                  sender_id="host1", sender="Host", **kw)
    control_party("start", sender_id="host1", sender="Host", **kw)
    control_party("radio Lose My Mind", sender_id="host1",
                  sender="Host", **kw)
    out = _text(control_party("suggest", sender_id="alice",
                              sender="Alice", **kw))
    assert "DJ suggests" in out, out
    assert "no catalogue match" in out, out
    assert "Theme first" not in out, out
    # The bare theme query is just as honest.
    out = _text(control_party("theme", sender_id="alice",
                              sender="Alice", **kw))
    assert "no catalogue match" in out, out


# -- variant suggestions --------------------------------------------------------

def test_variant_line_fits_the_theme(manager: PartyManager) -> None:
    party = _live_party(manager, theme="afrobeats")
    manager.request_track(party, "alice", "Lose My Mind")
    played = manager.next_track(party)
    assert played is not None
    assert any("slowed" in m and "play TI Blaze Lose My Mind slowed" in m
               for m in party.outbox), party.outbox


def test_variant_line_absent_without_a_theme(manager: PartyManager) -> None:
    party = _live_party(manager, theme="")
    manager.request_track(party, "alice", "Lose My Mind")
    manager.next_track(party)
    assert not any("Fits the night" in m for m in party.outbox)


def test_party_buttons_carry_theme_variant(manager: PartyManager) -> None:
    party = _live_party(manager, theme="afrobeats")
    manager.request_track(party, "alice", "Lose My Mind")
    manager.next_track(party)
    rows = party_buttons(party)
    flat = [cmd for row in rows for (_label, cmd) in row]
    assert "play TI Blaze Lose My Mind slowed" in flat, flat
    labels = [label for row in rows for (label, _cmd) in row]
    assert any("slowed" in label.lower() for label in labels)


# -- the radio tool carries the theme ------------------------------------------

def test_music_radio_tool_reports_theme() -> None:
    fns: dict[str, Any] = {}

    def register(name: str, **kw: Any):
        def deco(fn: Any) -> Any:
            fns[name] = fn
            return fn
        return deco

    from nomorals.music import tools as music_tools  # noqa: E402

    registry = SimpleNamespace(
        context=SimpleNamespace(settings=SimpleNamespace()),
        register=register)
    music_tools.register(registry)
    radio = fns["music_radio"]
    out = radio(command="status", chat_id="theme-tool-chat")
    assert out["ok"] is True and out["playing"] is False
    assert out["theme"] == ""


# -- the shop entry point (ported from feat/games-economy) ----------------
# Driven through the real _control_gshop with a bare-runtime rig
# (both mixins, real GroupSurface + ExpressionLibrary, fake
# adapter that records media sends).

_GKEY = "telegram-bot:-1001234567"


def _gshop_rig(tmp_path, *, gate=True):
    from pathlib import Path
    from types import SimpleNamespace

    from nomorals.agents.partner.runtime_expression import (
        RuntimeExpressionMixin)
    from nomorals.agents.partner.runtime_group import RuntimeGroupMixin
    from nomorals.social.chat.expression import ExpressionLibrary
    from nomorals.social.chat.group_surface import (
        GroupStore, GroupSurface)

    sent_media = []

    class _Adapter:
        def admin_member(self, chat, user_id):
            return {"status": "administrator"}

        def send_media(self, chat, ref, **kwargs):
            sent_media.append((chat, ref))
            return SimpleNamespace(ok=True, platform="telegram-bot",
                                   message_id="7", media_file_id="",
                                   error="")

    class _RT(RuntimeGroupMixin, RuntimeExpressionMixin):
        def _group_adapter(self, platform):
            return _Adapter()

        def _is_operator(self, message):
            return False

        def _game_engine(self):
            return SimpleNamespace(store=SimpleNamespace(),
                                   db=SimpleNamespace())

        def _group_gate(self, message, what):
            return gate

        def _expression_root(self):
            return Path(tmp_path) / "expr"

    rt = _RT()
    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    rt._group_surface_obj = surface
    rt._expression_service_obj = SimpleNamespace(
        library=ExpressionLibrary(
            tmp_path / "expr" / "expression_library.json"))
    rt.context = SimpleNamespace(
        settings=SimpleNamespace(
            community_dir=str(tmp_path / "community"),
            workspace_dir=str(tmp_path)),
        db=None)
    return rt, surface, sent_media


def _gmsg(*, sender_id="55", sender="Bola", username="bola", text=""):
    return SimpleNamespace(
        chat=SimpleNamespace(key=_GKEY, platform="telegram-bot",
                             kind="group", title="Builders",
                             chat_id="-1001234567"),
        sender_id=sender_id, sender=sender,
        sender_username=username, text=text, meta={},
        message_id="1", ts=None)


def _gfund(surface, amount=300, *, user_id="55"):
    from tests.frozen_clock import MIDDAY_TS

    surface.handle_message(_GKEY, user_id, username="bola",
                           name="Bola", text="hello group")
    base = MIDDAY_TS
    remaining, step = amount, 0
    while remaining > 0:
        chunk = min(190, remaining)
        surface.game_award(_GKEY, user_id, chunk, "ttt",
                           now=base - step * 8 * 86400)
        remaining -= chunk
        step += 1
    return surface.economy.balance(_GKEY, user_id)


def test_gshop_theme_vote_casts_double_via_shop(tmp_path: Path) -> None:
    rt, surface, _ = _gshop_rig(tmp_path)
    _gfund(surface)
    before = surface.economy.balance(_GKEY, "55")
    out = rt._control_gshop("buy party_theme_vote Afrobeats", _gmsg())
    assert "Double vote" in out, out
    assert surface.economy.balance(_GKEY, "55") == before - 40
    mgr = _party_manager(rt.context)
    standings = mgr.theme_standings(_GKEY)
    assert standings and standings[0]["name"] == "Afrobeats"
    assert standings[0]["weight"] == 2
    rt._control_gshop("buy party_theme_vote Afrobeats", _gmsg())
    assert mgr.theme_standings(_GKEY)[0]["weight"] == 4


def test_gshop_theme_vote_asks_for_arg_without_arg(tmp_path: Path) -> None:
    # A bare ``buy party_theme_vote`` is NOT a refusal: the shop asks
    # for the theme (pending ask) and the buyer's plain-text reply
    # completes the buy — see _control_gshop's _ARG_PROMPTS branch.
    # The buy must still take no sparks until the theme arrives.
    # (Was test_gshop_theme_vote_refuses_without_arg, pinned to the
    # superseded "needs …" refusal wording: the pending-ask branch
    # landed in the be5cebec merge (2026-12-12) and slice 159
    # (dd03db25) removed the dead refusal branch and re-pinned the
    # sibling tails in test_games_economy_branch.py; this tail in
    # test_party_theme_dj.py was never updated. Slice 205.)
    rt, surface, _ = _gshop_rig(tmp_path)
    _gfund(surface)
    before = surface.economy.balance(_GKEY, "55")
    out = rt._control_gshop("buy party_theme_vote", _gmsg())
    assert "which party theme gets your double vote?" in out, out
    assert "/gshop buy party_theme_vote <your answer>" in out, out
    assert "needs" not in out, out  # the old refusal wording is gone
    ask = surface._extras(_GKEY).get("pending_ask") or {}
    assert ask.get("kind") == "gshop_arg", ask
    assert ask.get("item_id") == "party_theme_vote", ask
    assert ask.get("by") == "55", ask
    assert surface.economy.balance(_GKEY, "55") == before
    # The prompt is completable, not a dead end: the buyer's
    # plain-text reply finishes the pending buy.
    out = rt._resolve_pending_ask(surface, _GKEY,
                                  _gmsg(text="Afrobeats"))
    assert out is not None and "Double vote" in out, out
    assert surface.economy.balance(_GKEY, "55") == before - 40
    mgr = _party_manager(rt.context)
    standings = mgr.theme_standings(_GKEY)
    assert standings and standings[0]["name"] == "Afrobeats"
    assert standings[0]["weight"] == 2
    assert not (surface._extras(_GKEY).get("pending_ask") or {})


def test_gshop_dj_request_banks_token_without_party(tmp_path: Path) -> None:
    rt, surface, _ = _gshop_rig(tmp_path)
    _gfund(surface)
    before = surface.economy.balance(_GKEY, "55")
    out = rt._control_gshop("buy dj_request Lose My Mind", _gmsg())
    assert "banked" in out, out
    assert surface.economy.balance(_GKEY, "55") == before - 50
    mgr = _party_manager(rt.context)
    assert mgr.store.dj_token_count(_GKEY, "55") == 1


# -- ending clears the steering -------------------------------------------------

def test_end_party_clears_station_theme(manager: PartyManager) -> None:
    party = _live_party(manager, theme="afrobeats")
    manager.radio_start(party, "Lose My Mind")
    station = manager._radio_manager().station_for(party.group_id)
    assert station.theme == "afrobeats"
    manager.end_party(party)
    assert station.theme == ""
