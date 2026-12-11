"""Novel-engine surface wiring: /novel chat verbs, registry tools,
CLI actions and inline buttons — against a mocked NovelEngine
(the engine itself is built separately; this pins the surface)."""

from __future__ import annotations

import argparse
import json
import sys
import threading
import types

import pytest

from nomorals.agents.partner import runtime_search
from nomorals.agents.partner.runtime_search import RuntimeSearchMixin
from nomorals.core.policy import Capability
from nomorals.social.chat.tgbot_buttons import buttons_for_text

SLUG = "cultivation-online"


class FakeEngine:
    def __init__(self):
        self.calls = []
        self.done = threading.Event()

    def _rec(self, _name, *a, **kw):
        self.calls.append((_name, a, kw))

    def search(self, query, limit=None):
        self._rec("search", query, limit=limit)
        return {"query": query, "candidates": self._candidates()}

    def _candidates(self):
        return [
            {"title": "Cultivation Online", "author": "MyLittleBrother",
             "source": "freewebnovel", "url": "https://x/co",
             "score": 0.97, "latest_chapter": 1450},
            {"title": "Cultivation Online: Side Story", "author": "MLB",
             "source": "novelfull", "url": "https://x/co2",
             "score": 0.61, "latest_chapter": 40},
        ]

    def add(self, query, pick=None, user=""):
        self._rec("add", query, pick=pick, user=user)
        if pick is None:
            return {"status": "candidates",
                    "candidates": self._candidates()}
        return {"status": "followed", "slug": SLUG,
                "title": "Cultivation Online",
                "author": "MyLittleBrother", "source": "freewebnovel",
                "official_latest": 1450, "ingested": 1450}

    def import_text(self, title, text, author="", user=""):
        self._rec("import_text", title, text, author=author, user=user)
        return {"status": "followed", "slug": "pasted-story"}

    def status(self, slug):
        self._rec("status", slug)
        return {"slug": slug, "title": "Cultivation Online",
                "author": "MyLittleBrother", "source": "freewebnovel",
                "official_latest": 1450, "official_status": "ongoing",
                "ingested": 1450, "bible_canon_chapters": 1450,
                "continuation_head": 1453, "continuation_count": 3,
                "divergence_chapter": 1451, "direction": "faithful",
                "arc": {"briefs": [{"number": 1454, "title": "Next"}]},
                "complete": False,
                "mode": "continue_unending"}

    def directions(self, slug):
        self._rec("directions", slug)
        return {"slug": slug, "directions": [
            {"id": "faithful", "label": "Faithful",
             "summary": "the author's line", "threads": ["the duel"]},
            {"id": "dark-turn", "label": "Dark turn",
             "summary": "the sect falls", "threads": ["betrayal"]},
        ]}

    def set_direction(self, slug, direction, user=""):
        self._rec("set_direction", slug, direction, user=user)
        return {"slug": slug, "direction": direction}

    def plan_arc(self, slug, direction="faithful", chapters=10):
        self._rec("plan_arc", slug, direction=direction,
                  chapters=chapters)
        return {"slug": slug, "direction": direction,
                "arc": {"briefs": [
                    {"number": 1454, "title": "The Duel",
                     "summary": "Yuan faces the elder"},
                    {"number": 1455, "title": "Aftermath",
                     "summary": "the sect reacts"}]}}

    def plan_completion(self, slug, direction="faithful"):
        self._rec("plan_completion", slug, direction=direction)
        return {"slug": slug, "direction": direction,
                "outline": {"summary": "Yuan ascends",
                            "arcs": [{"title": "Final arc",
                                      "briefs": [
                                          {"number": 1500,
                                           "title": "Ascension",
                                           "summary": "the end"}]}]}}

    def write(self, slug, n=1, direction="faithful", words=None,
              user="", mode="chapter"):
        self._rec("write", slug, n=n, direction=direction,
                  words=words, user=user, mode=mode)
        self.done.set()
        return {"slug": slug, "chapters": [
            {"number": 1454 + i, "title": f"Chapter {1454 + i}",
             "text": "prose " * 20, "words": 1500,
             "style_score": 0.93, "style_before": 0.81,
             "style_after": 0.93,
             "qa": {"verdict": "pass", "score": 0.91,
                    "human_likeness": 0.88, "tension": 0.7,
                    "scores": {"overall": 0.91, "continuity": 1.0,
                               "repetition": 0.02, "tension": 0.7,
                               "human_likeness": 0.88}}}
            for i in range(max(1, n))],
            "status": self.status(slug)}

    def complete(self, slug, direction="faithful", words=None,
                 user=""):
        self._rec("complete", slug, direction=direction,
                  words=words, user=user)
        self.done.set()
        return {"slug": slug, "chapters": [
            {"number": 1500, "title": "Ascension", "text": "the end",
             "words": 2000, "qa": {"verdict": "pass"}}],
            "status": {**self.status(slug), "complete": True}}

    def read(self, slug, chapter=None, user=""):
        self._rec("read", slug, chapter, user=user)
        number = chapter or 1451
        return {"slug": slug, "number": number,
                "title": f"Chapter {number}", "text": "chapter prose",
                "kind": "continuation" if number > 1450 else "official",
                "official_latest": 1450, "continuation_head": 1453}

    def check_releases(self, slug):
        self._rec("check_releases", slug)
        return {"slug": slug, "official_latest": 1452,
                "new_chapters": 2, "divergence_chapter": 1451}

    def reconcile(self, slug, mode="keep_both"):
        self._rec("reconcile", slug, mode=mode)
        return {"slug": slug, "mode": mode, "kept": 3,
                "official_latest": 1452}

    def link_universe(self, slugs, name=""):
        self._rec("link_universe", slugs, name=name)
        return {"name": name or "the yuan-verse",
                "members": [{"slug": s, "title": s.title()}
                            for s in slugs]}

    def universe(self, slug):
        self._rec("universe", slug)
        return {"name": "the yuan-verse",
                "members": [{"slug": slug, "title": "Cultivation Online"},
                            {"slug": "other-story",
                             "title": "Other Story"}]}

    def analyze(self, slug):
        self._rec("analyze", slug)
        return {"slug": slug, "title": "Cultivation Online",
                "themes": ["perseverance", {"name": "family",
                                            "summary": "the bond"}],
                "trajectory": "toward ascension",
                "motivations": [{"character": "Yuan",
                                 "motivation": "protect his family"}],
                "open_threads": ["the duel"]}

    def set_mode(self, slug, mode, user=""):
        self._rec("set_mode", slug, mode, user=user)
        return {"slug": slug, "mode": mode}

    def style_profile(self, slug):
        self._rec("style_profile", slug)
        return {"slug": slug, "title": "Cultivation Online",
                "fingerprint": {"pov": "third person",
                                "dialogue_ratio": 0.32},
                "ranges": {"sentence_words": {"min": 8, "max": 24,
                                              "mean": 15},
                           "dialogue_ratio": {"low": 0.2,
                                              "high": 0.45}}}

    def feedback(self, slug, chapter, reaction, user=""):
        self._rec("feedback", slug, chapter, reaction, user=user)
        return {"slug": slug, "chapter": chapter,
                "reaction": reaction, "recorded": True}

    def create_original(self, title_or_premise, genre="", user=""):
        self._rec("create_original", title_or_premise, genre=genre,
                  user=user)
        self.done.set()
        return {"slug": "my-original", "title": "My Original",
                "chapters": [{"number": 1, "title": "Chapter 1",
                              "text": "it began", "words": 1200}]}


class FakeGateway:
    def __init__(self):
        self.sent = []

    def send(self, platform, chat, text, buttons=None, **kw):
        self.sent.append((platform, text, buttons))
        return types.SimpleNamespace(ok=True)


class Runtime(RuntimeSearchMixin):
    def __init__(self):
        self.context = object()
        self.gateway = FakeGateway()
        self.long_sent = []
        self.notified = []

    @staticmethod
    def _ref_from_key(key):
        plat, _, cid = key.partition(":")
        return types.SimpleNamespace(platform=plat or "local",
                                     chat_id=cid or key)

    def _notify(self, chat, text):
        self.notified.append(text)

    def _send_long_checked(self, platform, chat, text, **kw):
        self.long_sent.append(text)
        return ""

    def _release_db_thread(self):
        pass

    def _ensure_story_engine(self):
        pass

    def _record_story_position(self, *a, **kw):
        return None


@pytest.fixture()
def surface(monkeypatch):
    engine = FakeEngine()
    monkeypatch.setattr(runtime_search, "_novel_engine",
                        lambda context: engine)
    return Runtime(), engine


def _flat(buttons):
    return [data for row in (buttons or []) for _label, data in row]


def _assert_callbacks_fit(buttons):
    for data in _flat(buttons):
        assert len(data.encode()) <= 47, data


# ── add / search ────────────────────────────────────────────────────

def test_add_candidates_render_copyable_picks_and_buttons(surface):
    rt, engine = surface
    reply = rt._control_novel("add cultivation online", "telegram:1")
    assert "Cultivation Online" in reply.text
    assert "`/novel add cultivation online pick 1`" in reply.text
    assert "`/novel add cultivation online pick 2`" in reply.text
    assert "novel add cultivation online pick 1" in _flat(reply.buttons)
    _assert_callbacks_fit(reply.buttons)
    assert engine.calls[0][0] == "add"
    assert engine.calls[0][2]["pick"] is None


def test_add_pick_follows(surface):
    rt, engine = surface
    reply = rt._control_novel("add cultivation online pick 1",
                              "telegram:1")
    assert "Cultivation Online" in reply.text
    assert f"`/novel status {SLUG}`" in reply.text
    assert f"novel continue {SLUG}" in _flat(reply.buttons)
    assert engine.calls[0][2]["pick"] == 1


def test_search_lists_candidates(surface):
    rt, _engine = surface
    reply = rt._control_novel("search cultivation online", "telegram:1")
    assert "`/novel add cultivation online pick 1`" in reply.text
    _assert_callbacks_fit(reply.buttons)


# ── status / directions ─────────────────────────────────────────────

def test_status_screen_table_buttons_and_modes(surface):
    rt, _engine = surface
    reply = rt._control_novel(f"status {SLUG}", "telegram:1")
    for needle in ("ongoing", "1450", "1453", "1451", "faithful",
                   "the yuan-verse", "Other Story"):
        assert needle in reply.text, needle
    # every command individually copyable, one per line
    for cmd in (f"/novel next {SLUG}", f"/novel continue {SLUG} 1",
                f"/novel arc {SLUG} write", f"/novel complete {SLUG}",
                f"/novel continue {SLUG} unending",
                f"/novel directions {SLUG}", f"/novel analyze {SLUG}",
                f"/novel releases {SLUG}", "/menu"):
        assert f"\n`{cmd}`" in "\n" + reply.text, cmd
    flat = _flat(reply.buttons)
    for data in (f"novel next {SLUG}", f"novel continue {SLUG}",
                 f"novel continue {SLUG} 1", f"novel arc {SLUG} write",
                 f"novel complete {SLUG}",
                 f"novel continue {SLUG} unending",
                 f"novel directions {SLUG}", f"novel analyze {SLUG}",
                 f"novel releases {SLUG}", "menu"):
        assert data in flat, data
    _assert_callbacks_fit(reply.buttons)


def test_directions_pick_and_set(surface):
    rt, engine = surface
    reply = rt._control_novel(f"directions {SLUG}", "telegram:1")
    assert f"`/novel direction {SLUG} dark-turn`" in reply.text
    assert f"novel direction {SLUG} dark-turn" in _flat(reply.buttons)
    reply = rt._control_novel(f"direction {SLUG} dark-turn",
                              "telegram:1")
    assert "dark-turn" in reply.text
    assert ("set_direction", (SLUG, "dark-turn"),
            {"user": "telegram:1"}) in engine.calls


# ── arc / outline / complete / analyze / original ───────────────────

def test_arc_plan_shows_briefs(surface):
    rt, engine = surface
    reply = rt._control_novel(f"arc {SLUG} 12 dark-turn", "telegram:1")
    assert "The Duel" in reply.text
    assert f"`/novel arc {SLUG} write`" in reply.text
    assert ("plan_arc", (SLUG,),
            {"direction": "dark-turn", "chapters": 12}) in engine.calls


def test_arc_write_writes_whole_arc(surface):
    rt, engine = surface
    assert rt._control_novel(f"arc {SLUG} write", "telegram:1") == ""
    assert engine.done.wait(5)
    write = [c for c in engine.calls if c[0] == "write"][0]
    assert write[2]["mode"] == "arc"


def test_outline_and_complete(surface):
    rt, engine = surface
    reply = rt._control_novel(f"outline {SLUG}", "telegram:1")
    assert "Ascension" in reply.text
    assert f"novel complete {SLUG}" in _flat(reply.buttons)
    assert rt._control_novel(f"complete {SLUG} dark-turn",
                             "telegram:1") == ""
    assert engine.done.wait(5)
    assert [c for c in engine.calls if c[0] == "complete"][0][2][
        "direction"] == "dark-turn"


def test_analyze_screen(surface):
    rt, _engine = surface
    reply = rt._control_novel(f"analyze {SLUG}", "telegram:1")
    for needle in ("perseverance", "ascension", "Yuan",
                   "protect his family"):
        assert needle in reply.text, needle
    assert f"novel directions {SLUG}" in _flat(reply.buttons)


def test_original_creates_own_story(surface):
    rt, engine = surface
    assert rt._control_novel(
        "original a cook who levels up by feeding dragons fantasy",
        "telegram:1") == ""
    assert engine.done.wait(5)
    call = [c for c in engine.calls if c[0] == "create_original"][0]
    assert call[2]["genre"] == "fantasy"
    assert "dragons" in call[1][0]


# ── continue: no 5-cap, QA, unending ────────────────────────────────

def test_continue_has_no_five_cap_and_shows_qa(surface, monkeypatch):
    monkeypatch.delenv("NM_NOVEL_CONTINUE_MAX", raising=False)
    rt, engine = surface
    assert rt._control_novel(f"continue {SLUG} 9", "telegram:1") == ""
    assert engine.done.wait(5)
    write = [c for c in engine.calls if c[0] == "write"][0]
    assert write[2]["n"] == 9
    # chapters labelled continuation, QA incl. human-likeness/tension
    assert any("continuation — chapter 1454" in t
               and "human-likeness 0.88" in t and "tension 0.7" in t
               for t in rt.long_sent)
    done_text, done_buttons = rt.gateway.sent[-1][1], \
        rt.gateway.sent[-1][2]
    assert f"`/novel read {SLUG} 1454`" in done_text
    flat = _flat(done_buttons)
    assert f"novel read {SLUG} 1454" in flat
    assert f"novel continue {SLUG}" in flat
    assert f"novel status {SLUG}" in flat
    assert "menu" in flat
    # feedback buttons on the delivered chapters (last chapter)
    # slug prefix-truncated to the 47-byte callback budget
    assert "novel feedback cultivation-onlin 1462 praise" in flat
    assert "novel feedback cultivation-onlin 1462 skip" in flat
    assert "novel feedback cultivation-onlin 1462 complaint" in flat
    _assert_callbacks_fit(done_buttons)


def test_continue_env_cap_is_configurable(surface, monkeypatch):
    monkeypatch.setenv("NM_NOVEL_CONTINUE_MAX", "3")
    rt, engine = surface
    rt._control_novel(f"continue {SLUG} 9", "telegram:1")
    assert engine.done.wait(5)
    assert [c for c in engine.calls if c[0] == "write"][0][2]["n"] == 3


def test_continue_unending_mode(surface):
    rt, engine = surface
    rt._control_novel(f"continue {SLUG} unending 4", "telegram:1")
    assert engine.done.wait(5)
    write = [c for c in engine.calls if c[0] == "write"][0]
    assert write[2]["mode"] == "unending"
    assert write[2]["n"] == 4


# ── read / next / releases / reconcile / universe ───────────────────

def test_read_continuation_past_official_end(surface):
    rt, _engine = surface
    # Bot API chat: the userbot (plain "telegram:") cannot render
    # buttons, so the reading pager falls back to a chunked send
    # there — the pager (actionable) is only served on a surface
    # that holds buttons + text edit.
    reply = rt._control_novel(f"read {SLUG} 1452", "telegram-bot:1")
    assert "continuation" in reply.text
    assert "chapter 1452" in reply.text
    _assert_callbacks_fit(reply.buttons)


def test_next_is_per_user(surface):
    rt, engine = surface
    reply = rt._control_novel(f"next {SLUG}", "telegram-bot:42")
    assert "chapter 1451" in reply.text
    read = [c for c in engine.calls if c[0] == "read"][0]
    assert read[1][1] is None
    assert read[2]["user"] == "telegram-bot:42"


def test_releases_and_reconcile(surface):
    rt, engine = surface
    reply = rt._control_novel(f"releases {SLUG}", "telegram:1")
    assert "1452" in reply.text
    assert f"`/novel reconcile {SLUG} keep_both`" in reply.text
    assert f"novel reconcile {SLUG}" in _flat(reply.buttons)
    reply = rt._control_novel(f"reconcile {SLUG} merge", "telegram:1")
    assert "merge" in reply.text
    assert ("reconcile", (SLUG,), {"mode": "merge"}) in engine.calls
    bad = rt._control_novel(f"reconcile {SLUG} whatever", "telegram:1")
    assert "usage:" in bad


def test_universe_link_and_show(surface):
    rt, engine = surface
    reply = rt._control_novel(
        f"universe link {SLUG} other-story as the yuan-verse",
        "telegram:1")
    assert "yuan-verse" in reply.text
    link = [c for c in engine.calls if c[0] == "link_universe"][0]
    assert link[1][0] == [SLUG, "other-story"]
    assert link[2]["name"] == "the yuan-verse"
    reply = rt._control_novel(f"universe {SLUG}", "telegram:1")
    assert "Other Story" in reply.text
    assert "`/novel status other-story`" in reply.text


def test_usage_lists_engine_verbs(surface):
    rt, _engine = surface
    reply = rt._control_novel("bogusverb", "telegram:1")
    for cmd in ("/novel add <name or link>", "/novel status <slug>",
                "/novel complete <slug> [direction]",
                "/novel analyze <slug>",
                "/novel original <premise> [genre]"):
        assert f"`{cmd}`" in reply


# ── buttons derived from reply text ─────────────────────────────────

def test_buttons_for_text_novel_screens(surface):
    rt, _engine = surface
    status = rt._control_novel(f"status {SLUG}", "telegram:1")
    flat = _flat(buttons_for_text(status.text))
    assert f"novel arc {SLUG} write" in flat
    assert f"novel analyze {SLUG}" in flat
    assert f"novel continue {SLUG} unending" in flat
    cands = rt._control_novel("add cultivation online", "telegram:1")
    flat = _flat(buttons_for_text(cands.text))
    assert "novel add cultivation online pick 2" in flat
    dirs = rt._control_novel(f"directions {SLUG}", "telegram:1")
    flat = _flat(buttons_for_text(dirs.text))
    assert f"novel direction {SLUG} faithful" in flat


# ── registry tools ──────────────────────────────────────────────────

def _books_tools(monkeypatch):
    engine = FakeEngine()
    module = types.ModuleType("nomorals.books.novel_engine")
    module.NovelEngine = lambda context: engine
    monkeypatch.setitem(sys.modules, "nomorals.books.novel_engine",
                        module)
    from nomorals.books.tools import register

    seen = {}

    class FakeRegistry:
        context = object()

        def register(self, name, description="", capability=None,
                     parameters=None):
            def deco(fn):
                seen[name] = (fn, capability, description)
                return fn
            return deco

    register(FakeRegistry())
    return seen, engine


def test_novel_tools_registered_with_capabilities(monkeypatch):
    seen, _engine = _books_tools(monkeypatch)
    expected = {
        "novel_search": Capability.NET_OUT,
        "novel_add": Capability.NET_OUT,
        "novel_status": Capability.FS_READ,
        "novel_directions": Capability.FS_READ,
        "novel_plan_arc": Capability.FS_WRITE,
        "novel_plan_completion": Capability.FS_WRITE,
        "novel_write": Capability.NET_OUT,
        "novel_complete": Capability.NET_OUT,
        "novel_read": Capability.NET_OUT,
        "novel_check_releases": Capability.NET_OUT,
        "novel_reconcile": Capability.FS_WRITE,
        "novel_import_text": Capability.FS_WRITE,
        "novel_link_universe": Capability.FS_WRITE,
        "novel_universe": Capability.FS_READ,
        "novel_analyze": Capability.FS_READ,
        "novel_create_original": Capability.NET_OUT,
        "novel_set_mode": Capability.FS_WRITE,
        "novel_style_profile": Capability.FS_READ,
        "novel_feedback": Capability.FS_WRITE,
    }
    for name, capability in expected.items():
        assert name in seen, name
        assert seen[name][1] == capability, name
    # story_continue may ingest over the network: NET_OUT, noted
    assert seen["story_continue"][1] == Capability.NET_OUT
    assert "NET_OUT" in seen["story_continue"][2]


def test_novel_tools_call_engine(monkeypatch):
    seen, engine = _books_tools(monkeypatch)
    seen["novel_write"][0](SLUG, n=2, mode="unending")
    write = [c for c in engine.calls if c[0] == "write"][0]
    assert write[2]["mode"] == "unending" and write[2]["n"] == 2
    seen["novel_link_universe"][0](f"{SLUG}, other-story",
                                   name="yuan-verse")
    link = [c for c in engine.calls if c[0] == "link_universe"][0]
    assert link[1][0] == [SLUG, "other-story"]
    assert seen["novel_analyze"][0](SLUG)["trajectory"]
    assert seen["novel_create_original"][0](
        "a premise", genre="fantasy")["slug"] == "my-original"


# ── CLI ─────────────────────────────────────────────────────────────

def _cli(monkeypatch, capsys, action, **over):
    engine = FakeEngine()
    module = types.ModuleType("nomorals.books.novel_engine")
    module.NovelEngine = lambda context: engine
    monkeypatch.setitem(sys.modules, "nomorals.books.novel_engine",
                        module)
    from nomorals.cmdline.commands.book import _cmd_book

    args = argparse.Namespace(
        action=action, topic="", chapters=5, words=2000,
        no_research=False, slug="", genre="", mode="", theme="",
        direction="", json=True)
    for key, value in over.items():
        setattr(args, key, value)
    rc = _cmd_book(args, object())
    out = capsys.readouterr().out
    return rc, json.loads(out) if out.strip() else {}, engine


def test_cli_novel_actions(monkeypatch, capsys):
    rc, payload, _ = _cli(monkeypatch, capsys, "novel-status",
                          slug=SLUG)
    assert rc == 0 and payload["official_latest"] == 1450
    rc, payload, _ = _cli(monkeypatch, capsys, "novel-search",
                          topic="cultivation online")
    assert rc == 0 and len(payload["candidates"]) == 2
    rc, payload, _ = _cli(monkeypatch, capsys, "novel-directions",
                          slug=SLUG)
    assert rc == 0 and payload["directions"][0]["id"] == "faithful"
    rc, payload, engine = _cli(monkeypatch, capsys, "novel-arc",
                               slug=SLUG, chapters=7)
    assert rc == 0
    assert [c for c in engine.calls if c[0] == "plan_arc"][0][2][
        "chapters"] == 7
    rc, payload, engine = _cli(monkeypatch, capsys, "novel-reconcile",
                               slug=SLUG, mode="merge")
    assert rc == 0 and payload["mode"] == "merge"
    rc, payload, _ = _cli(monkeypatch, capsys, "novel-analyze",
                          slug=SLUG)
    assert rc == 0 and payload["themes"]
    rc, payload, _ = _cli(monkeypatch, capsys, "novel-original",
                          topic="a premise", genre="fantasy")
    assert rc == 0 and payload["slug"] == "my-original"
    rc, payload, _ = _cli(monkeypatch, capsys, "novel-universe",
                          slug=SLUG)
    assert rc == 0 and len(payload["members"]) == 2


MODES = ("continue_ongoing", "sequel", "original_ending",
         "original_unending", "continue_unending", "extended_ending")


def test_mode_screen_lists_all_six(surface):
    rt, _engine = surface
    reply = rt._control_novel(f"mode {SLUG}", "telegram:1")
    for mode in MODES:
        assert f"`/novel mode {SLUG} {mode}`" in reply.text, mode
        assert f"`/novel continue {SLUG} 1 {mode}`" in reply.text
        assert f"novel mode {SLUG} {mode}" in _flat(reply.buttons)
    assert "continue_unending" in reply.text  # current mode shown
    _assert_callbacks_fit(reply.buttons)


def test_set_mode_verb_routes(surface):
    rt, engine = surface
    reply = rt._control_novel(f"mode {SLUG} sequel", "telegram:1")
    assert "sequel" in reply.text
    assert ("set_mode", (SLUG, "sequel"),
            {"user": "telegram:1"}) in engine.calls
    bad = rt._control_novel(f"mode {SLUG} sideways", "telegram:1")
    assert "usage:" in bad and "continue_ongoing" in bad


def test_continue_passes_mode_through(surface):
    rt, engine = surface
    rt._control_novel(f"continue {SLUG} 2 extended_ending",
                      "telegram:1")
    assert engine.done.wait(5)
    write = [c for c in engine.calls if c[0] == "write"][0]
    assert write[2]["mode"] == "extended_ending"
    assert write[2]["n"] == 2
    # style score + before/after on chapter delivery
    assert any("style 0.93" in t and "0.81 → 0.93" in t
               for t in rt.long_sent)


def test_status_shows_mode_and_mode_buttons(surface):
    rt, _engine = surface
    reply = rt._control_novel(f"status {SLUG}", "telegram:1")
    assert "continue_unending" in reply.text
    flat = _flat(reply.buttons)
    for mode in MODES:
        assert f"novel mode {SLUG} {mode}" in flat, mode
    _assert_callbacks_fit(reply.buttons)


def test_style_screen(surface):
    rt, _engine = surface
    reply = rt._control_novel(f"style {SLUG}", "telegram:1")
    assert "third person" in reply.text
    assert "8–24" in reply.text and "mean 15" in reply.text
    assert "0.2–0.45" in reply.text
    assert f"novel analyze {SLUG}" in _flat(reply.buttons)


def test_feedback_verb(surface):
    rt, engine = surface
    reply = rt._control_novel(f"feedback {SLUG} 1454 praise",
                              "telegram:1")
    assert "praise" in reply.text
    assert ("feedback", (SLUG, 1454, "praise"),
            {"user": "telegram:1"}) in engine.calls
    reply = rt._control_novel(
        f"feedback {SLUG} 1454 the duel felt rushed", "telegram:1")
    assert "the duel felt rushed" in reply.text
    assert "usage:" in rt._control_novel(
        f"feedback {SLUG} praise", "telegram:1")


def test_mode_style_feedback_tools_and_cli(monkeypatch, capsys):
    seen, engine = _books_tools(monkeypatch)
    seen["novel_set_mode"][0](SLUG, "sequel")
    assert ("set_mode", (SLUG, "sequel"), {"user": ""}) in engine.calls
    assert seen["novel_style_profile"][0](SLUG)["ranges"]
    seen["novel_feedback"][0](SLUG, 1454, "skip")
    assert [c for c in engine.calls if c[0] == "feedback"]
    seen["novel_write"][0](SLUG, mode="original_ending")
    assert [c for c in engine.calls if c[0] == "write"][0][2][
        "mode"] == "original_ending"
    rc, payload, _ = _cli(monkeypatch, capsys, "novel-mode",
                          slug=SLUG, mode="sequel")
    assert rc == 0 and payload["mode"] == "sequel"
    rc, payload, _ = _cli(monkeypatch, capsys, "novel-style",
                          slug=SLUG)
    assert rc == 0 and payload["fingerprint"]
    rc, payload, _ = _cli(monkeypatch, capsys, "novel-feedback",
                          slug=SLUG, chapters=1454, topic="praise")
    assert rc == 0 and payload["recorded"]


# ── literary house ──────────────────────────────────────────────────

class FakeHouse:
    def __init__(self):
        self.calls = []
        self.done = threading.Event()

    def _rec(self, _name, *a, **kw):
        self.calls.append((_name, a, kw))

    def roster(self):
        self._rec("roster")
        return {"roles": [{"role": "poet", "count": 1},
                          {"role": "editor", "count": 1}],
                "personas": [
                    {"name": "Maya", "role": "poet",
                     "genre": "poetry", "voice": "lyric, spare"},
                    {"name": "Ed", "role": "editor",
                     "voice": "ruthless with adverbs"}]}

    def list_personas(self, role=None):
        self._rec("list_personas", role=role)
        personas = self.roster()["personas"]
        if role:
            personas = [p for p in personas if p["role"] == role]
        return personas

    def create_persona(self, role, name="", voice="", genre=""):
        self._rec("create_persona", role, name=name, voice=voice,
                  genre=genre)
        return {"name": name, "role": role, "genre": genre}

    def persona(self, id_or_name):
        self._rec("persona", id_or_name)
        return {"name": id_or_name, "role": "poet",
                "voice": "lyric, spare"}

    def work(self, persona, task, **kw):
        self._rec("work", persona, task, **kw)
        self.done.set()
        return {"text": "a poem about rain",
                "attribution": persona}

    def collaborate(self, personas, task):
        self._rec("collaborate", personas, task)
        self.done.set()
        return {"text": "the house piece",
                "attribution": ", ".join(personas)}

    def convene(self, task, roles=None):
        self._rec("convene", task, roles=roles)
        self.done.set()
        return {"text": "the house piece", "attribution": "the house"}


@pytest.fixture()
def house_surface(monkeypatch):
    house = FakeHouse()
    monkeypatch.setattr(runtime_search, "_literary_house",
                        lambda context: house)
    return Runtime(), house


def test_house_roster_buttons_per_role(house_surface):
    rt, _house = house_surface
    reply = rt._control_novel("house", "telegram:1")
    assert "Maya" in reply.text and "Ed" in reply.text
    assert "`/novel personas poet`" in reply.text
    flat = _flat(reply.buttons)
    assert "novel personas poet" in flat
    assert "novel personas editor" in flat
    _assert_callbacks_fit(reply.buttons)


def test_personas_and_persona_create(house_surface):
    rt, house = house_surface
    reply = rt._control_novel("personas poet", "telegram:1")
    assert "Maya" in reply.text and "Ed" not in reply.text
    assert "`/novel ask Maya <task>`" in reply.text
    reply = rt._control_novel("persona create poet June poetry",
                              "telegram:1")
    assert "June" in reply.text
    assert ("create_persona", ("poet",),
            {"name": "June", "voice": "",
             "genre": "poetry"}) in house.calls
    reply = rt._control_novel("persona Maya", "telegram:1")
    assert "lyric, spare" in reply.text


def test_ask_and_convene(house_surface):
    rt, house = house_surface
    assert rt._control_novel("ask Maya write about rain",
                             "telegram:1") == ""
    assert house.done.wait(5)
    assert ("work", ("Maya", "write about rain"), {}) in house.calls
    assert any("a poem about rain" in t and "Maya" in t
               for t in rt.long_sent)
    house.done.clear()
    assert rt._control_novel("convene draft a sonnet cycle",
                             "telegram:1") == ""
    assert house.done.wait(5)
    assert [c for c in house.calls if c[0] == "convene"][0][1][0] == \
        "draft a sonnet cycle"
    assert "usage:" in rt._control_novel("ask Maya", "telegram:1")


def test_literary_tools(monkeypatch):
    house = FakeHouse()
    module = types.ModuleType("nomorals.books.literary_house")
    module.LiteraryHouse = lambda context: house
    monkeypatch.setitem(sys.modules, "nomorals.books.literary_house",
                        module)
    seen, _engine = _books_tools(monkeypatch)
    assert seen["literary_roster"][1] == Capability.FS_READ
    assert seen["literary_personas"][1] == Capability.FS_READ
    assert seen["literary_create_persona"][1] == Capability.FS_WRITE
    assert seen["literary_work"][1] == Capability.MODEL_CALL
    assert seen["literary_collaborate"][1] == Capability.MODEL_CALL
    assert seen["literary_work"][0]("Maya", "a poem")["text"]
    seen["literary_collaborate"][0]("Maya, Ed", "a piece")
    assert [c for c in house.calls if c[0] == "collaborate"][0][1][0] \
        == ["Maya", "Ed"]
    seen["literary_collaborate"][0]("", "a piece", roles="poet,editor")
    assert [c for c in house.calls if c[0] == "convene"][0][2][
        "roles"] == ["poet", "editor"]


def test_house_team_and_model_tiers(house_surface, monkeypatch):
    rt, house = house_surface
    house.roster = lambda: {
        "roles": [{"role": "poet", "count": 1,
                   "model_tier": "small-fast",
                   "personas": [{"name": "Maya"}]},
                  {"role": "editor", "count": 1}],
        "model_tiers": {"editor": "large-careful"},
        "personas": [{"name": "Maya", "role": "poet"}],
        "queue": [{"persona": "Maya", "task": "ode"}]}
    reply = rt._control_novel("house", "telegram:1")
    assert "model tier: small-fast" in reply.text
    assert "model tier: large-careful" in reply.text
    assert "commissions queued" in reply.text
    assert "`/novel queue`" in reply.text


def test_panel_queue_debate(house_surface):
    rt, house = house_surface
    house.beta_panel = lambda ref, n=None: (
        house._rec("beta_panel", ref, n=n), house.done.set(),
        {"readers": [{"persona": "Maya", "verdict": "loved it",
                      "notes": "the duel sings"},
                     {"persona": "Ed", "verdict": "trim ch. middle"}],
         "consensus": "ship after a trim"})[2]
    assert rt._control_novel(f"panel {SLUG} 1454", "telegram:1") == ""
    assert house.done.wait(5)
    assert ("beta_panel", (f"{SLUG}:1454",), {"n": None}) in house.calls
    done = rt.gateway.sent[-1]
    assert "beta panel" in done[1].lower() or "Maya" in done[1]
    assert "ship after a trim" in done[1]
    assert f"novel feedback {SLUG} 1454 praise" in _flat(done[2])

    house.queue_work = lambda persona, task: (
        house._rec("queue_work", persona, task),
        {"id": 7, "status": "queued"})[1]
    house.queue = lambda: {"queue": [
        {"persona": "Maya", "task": "ode to rain",
         "status": "queued"}]}
    house.run_queue = lambda: (
        house._rec("run_queue"), house.done.set(),
        {"results": [{"persona": "Maya", "text": "the ode",
                      "attribution": "Maya"}]})[2]
    reply = rt._control_novel("queue add Maya ode to rain",
                              "telegram:1")
    assert "queued" in reply.text
    assert "novel queue run" in _flat(reply.buttons)
    reply = rt._control_novel("queue", "telegram:1")
    assert "ode to rain" in reply.text
    house.done.clear()
    assert rt._control_novel("queue run", "telegram:1") == ""
    assert house.done.wait(5)
    assert any("the ode" in t for t in rt.long_sent)

    house.debate = lambda topic: (
        house._rec("debate", topic), house.done.set(),
        {"text": "Maya: yes. Ed: no.", "verdict": "split"})[2]
    house.done.clear()
    assert rt._control_novel("debate should Yuan ascend",
                             "telegram:1") == ""
    assert house.done.wait(5)
    assert any("Maya: yes" in t for t in rt.long_sent)


def test_house_tools_beyond_brief(monkeypatch):
    house = FakeHouse()
    house.beta_panel = lambda ref, n=None: {"readers": []}
    house.queue_work = lambda persona, task: {"status": "queued"}
    house.run_queue = lambda: {"results": []}
    house.debate = lambda topic: {"text": "…"}
    module = types.ModuleType("nomorals.books.literary_house")
    module.LiteraryHouse = lambda context: house
    monkeypatch.setitem(sys.modules, "nomorals.books.literary_house",
                        module)
    seen, _engine = _books_tools(monkeypatch)
    assert seen["literary_beta_panel"][1] == Capability.MODEL_CALL
    assert seen["literary_queue_work"][1] == Capability.FS_WRITE
    assert seen["literary_run_queue"][1] == Capability.MODEL_CALL
    assert seen["literary_debate"][1] == Capability.MODEL_CALL
    assert seen["literary_beta_panel"][0](f"{SLUG}:1454") == \
        {"readers": []}


def test_demo_proof_loop(surface, house_surface, monkeypatch):
    rt, engine = surface
    _rt2, house = house_surface
    house.beta_panel = lambda ref, n=None: (
        house._rec("beta_panel", ref, n=n),
        {"readers": [{"persona": "Maya", "verdict": "loved it"}],
         "consensus": "ship it"})[1]
    house.work = lambda persona, task, **kw: (
        house._rec("work", persona, task),
        {"text": f"{persona} notes", "attribution": persona})[1]
    # title omitted -> built-in original premise
    assert rt._control_novel("demo", "telegram:1") == ""
    assert engine.done.wait(5)
    # wait for the demo done screen
    for _ in range(100):
        if any("demo done" in (t or "") or "✓" in (t or "")
               for _p, t, _b in rt.gateway.sent):
            break
        threading.Event().wait(0.05)
    stage_calls = [c[0] for c in engine.calls]
    assert "create_original" in stage_calls
    assert "analyze" in stage_calls
    assert "plan_completion" in stage_calls
    assert "write" in stage_calls
    assert [c for c in house.calls if c[0] == "beta_panel"]
    assert {c[1][0] for c in house.calls if c[0] == "work"} == \
        {"editor", "critic"}
    sample = [t for t in rt.long_sent if "demo sample" in t]
    assert sample and "continuity 1.0" in sample[0]
    assert "repetition 0.02" in sample[0]
    assert "tension 0.7" in sample[0]
    done_text, done_buttons = rt.gateway.sent[-1][1], \
        rt.gateway.sent[-1][2]
    flat = _flat(done_buttons)
    assert any(d.startswith("novel feedback") and
               d.endswith("praise") for d in flat)
    assert any(d.endswith("skip") for d in flat)
    assert any(d.endswith("complaint") for d in flat)


def test_scores_trend(surface):
    rt, engine = surface
    engine.scores = lambda slug: {"chapters": [
        {"number": 1451, "scores": {"overall": 0.8,
                                    "continuity": 0.9,
                                    "tension": 0.5}},
        {"number": 1452, "scores": {"overall": 0.91,
                                    "continuity": 1.0,
                                    "tension": 0.7}}]}
    reply = rt._control_novel(f"scores {SLUG}", "telegram:1")
    assert "ch 1451" in reply.text and "ch 1452" in reply.text
    assert "█" in reply.text and "0.91" in reply.text


def test_cadence_persists_and_schedules(surface, tmp_path):
    rt, _engine = surface
    rt.context = types.SimpleNamespace(
        settings=types.SimpleNamespace(
            workspace_dir=str(tmp_path)))
    reply = rt._control_novel(f"cadence {SLUG} daily 7",
                              "telegram:1")
    assert "daily at 07:00" in reply.text
    assert "hook" in reply.text  # no scheduler reachable: reported
    import json as _json
    data = _json.loads(
        (tmp_path / "books" / "novel_cadence.json").read_text())
    assert data[SLUG]["spec"] == "daily 07:00"
    # with a scheduler reachable the job registers
    jobs = {}

    class FakeScheduler:
        def list_jobs(self):
            return [{"name": n} for n in jobs]

        def add(self, name, spec, kind, payload, routine=None):
            jobs[name] = (spec, kind, payload)
            return {"id": 1}

        def remove(self, name):
            jobs.pop(name, None)
            return True

    rt.context.scheduler = FakeScheduler()
    reply = rt._control_novel(f"cadence {SLUG} weekly 8",
                              "telegram:1")
    assert "job registered" in reply.text
    assert jobs[f"novel cadence {SLUG}"][0] == "cron 0 8 * * 1"
    assert jobs[f"novel cadence {SLUG}"][2]["tool"] == "novel_write"
    reply = rt._control_novel(f"cadence {SLUG} off", "telegram:1")
    assert "off" in reply.text
    assert not jobs


def test_proof_loop_tools(monkeypatch, tmp_path):
    seen, engine = _books_tools(monkeypatch)
    house = FakeHouse()
    house.beta_panel = lambda ref, n=None: {"readers": []}
    house.work = lambda persona, task, **kw: {"text": "notes"}
    module = types.ModuleType("nomorals.books.literary_house")
    module.LiteraryHouse = lambda context: house
    monkeypatch.setitem(sys.modules, "nomorals.books.literary_house",
                        module)
    assert seen["novel_demo"][1] == Capability.NET_OUT
    assert seen["novel_scores"][1] == Capability.FS_READ
    assert seen["novel_cadence"][1] == Capability.FS_WRITE
    result = seen["novel_demo"][0]()
    assert result["ok"] and result["slug"] == "my-original"
    assert result["metrics"]["continuity"] == 1.0
    assert all(s["ok"] for s in result["stages"])
    engine.scores = lambda slug: {"chapters": [{"number": 1}]}
    assert seen["novel_scores"][0](SLUG)["chapters"]
