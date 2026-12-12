"""Books standalone surfaces (slice C): brain tools, honest status,
chat decoy verbs, CLI actions, public commands, output family.

Handler-level, following tests/test_novel_engine_surface.py: fake
registry for tools, a RuntimeSearchMixin stub for chat verbs (with
the fiction engine faked so /book fiction provably never becomes a
BookForge topic), and the real CLI parser for new actions.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import types

import pytest

from nomorals.agents.partner import runtime_search
from nomorals.agents.partner.runtime_search import RuntimeSearchMixin
from nomorals.books.standalone import books_status, render_books_status
from nomorals.core.policy import Capability


# ── brain tools ─────────────────────────────────────────────────────

def _ctx(tmp_path):
    return types.SimpleNamespace(
        settings=types.SimpleNamespace(workspace_dir=str(tmp_path)))


def _tools(tmp_path=None):
    from nomorals.books.tools import register

    seen = {}

    class FakeRegistry:
        context = _ctx(tmp_path) if tmp_path is not None else object()

        def register(self, name, description="", capability=None,
                     parameters=None):
            def deco(fn):
                seen[name] = (fn, capability, parameters or {})
                return fn
            return deco

    register(FakeRegistry())
    return seen


def test_new_brain_tools_registered(tmp_path):
    seen = _tools(tmp_path)
    expected = {
        "books_status": Capability.FS_READ,
        "library_declassify": Capability.FS_WRITE,
        "book_read_aloud": Capability.MEDIA,
        "library_to_novel": Capability.FS_WRITE,
        "library_cache_sync": Capability.FS_WRITE,
        "story_export": Capability.FS_WRITE,
        "book_review": Capability.FS_READ,
        "serial_list": Capability.FS_READ,
        "serial_status": Capability.FS_READ,
    }
    for name, capability in expected.items():
        assert name in seen, name
        assert seen[name][1] == capability, name
    # library_read gained limit (0 = unlimited); story_download
    # gained keep_text
    assert "limit" in seen["library_read"][2]
    assert "keep_text" in seen["story_download"][2]


def test_books_status_tool_renders_card(tmp_path):
    seen = _tools(tmp_path)
    out = seen["books_status"][0]()
    assert out["ok"] is True
    assert "`/book caps`" in out["card_text"]


# ── standalone status ───────────────────────────────────────────────

def test_books_status_shape_and_honesty(monkeypatch):
    monkeypatch.delenv("NM_BOOKS_ORGANIC_CHAPTERS", raising=False)
    status = books_status()
    assert status["ok"] is True
    # caps: registered table, unlimited by default
    assert "organic_chapters" in status["caps"]
    assert status["caps"]["organic_chapters"]["unlimited"] is True
    assert status["caps"]["organic_chapters"]["env"] == \
        "NM_BOOKS_ORGANIC_CHAPTERS"
    # ingest backend truth
    assert ".docx" in status["ingest"]["formats"]
    assert ".epub" in status["ingest"]["formats"]
    assert isinstance(status["ingest"]["docx_dependency_present"], bool)
    assert status["ingest"]["backends"][".docx"]["ready"] == \
        status["ingest"]["docx_dependency_present"]
    # TTS truth is probed, never assumed
    assert status["tts"]["ready"] == bool(status["tts"]["backends"])
    # verified vs unverified pools are disjoint and named
    verified = set(status["sources"]["verified"])
    unverified = set(status["sources"]["unverified"])
    assert verified and unverified
    assert not (verified & unverified)
    assert "pandanovel" in unverified
    # six novel modes
    assert [m["id"] for m in status["novel_modes"]] == [
        "continue_ongoing", "sequel", "original_ending",
        "original_unending", "continue_unending", "extended_ending"]
    # no context -> counts honestly unprobed, not zero
    assert status["library"]["available"] is False
    assert "story chapter discovery" in status["jobs"]


def test_books_status_env_cap_is_live(monkeypatch):
    monkeypatch.setenv("NM_BOOKS_ORGANIC_CHAPTERS", "7")
    status = books_status()
    assert status["caps"]["organic_chapters"]["value"] == 7
    assert status["caps"]["organic_chapters"]["unlimited"] is False
    assert "organic_chapters" in status["caps_set"]


def test_render_books_status_copyable_commands():
    text = render_books_status(books_status())
    assert "standalone status" in text
    for cmd in ("/book caps", "/book status", "/novel caps"):
        # each command its own copyable code span, alone on its line
        assert f"\n`{cmd}`" in "\n" + text, cmd
    assert "unlimited" in text


# ── chat verbs ──────────────────────────────────────────────────────

class FakeGateway:
    def __init__(self):
        self.sent = []

    def send(self, platform, chat, text, buttons=None, **kw):
        self.sent.append((platform, text, buttons))
        return types.SimpleNamespace(ok=True)

    def send_file(self, *a, **kw):
        return types.SimpleNamespace(ok=True)


class Runtime(RuntimeSearchMixin):
    def __init__(self):
        self.context = object()
        self.gateway = FakeGateway()
        self._book_busy = set()
        self._queue_guard = threading.Lock()

    @staticmethod
    def _ref_from_key(key):
        plat, _, cid = key.partition(":")
        return types.SimpleNamespace(platform=plat or "local",
                                     chat_id=cid or key)

    def _notify(self, chat, text):
        pass

    def _send_long_checked(self, platform, chat, text, **kw):
        return text

    def _release_db_thread(self):
        pass

    def _ensure_story_engine(self):
        pass

    def _record_story_position(self, *a, **kw):
        return None


def _flat(buttons):
    return [data for row in (buttons or []) for _label, data in row]


def test_book_fiction_never_becomes_bookforge_topic(monkeypatch):
    calls = []

    class FakeFiction:
        def __init__(self, context):
            pass

        def start(self, premise, genre="fantasy", mode="novel",
                  **kw):
            calls.append(("start", premise, genre, mode))
            return {"slug": "dragon-cook-fantasy",
                    "title": "Dragon Cook", "genre": genre,
                    "mode": mode, "shape": "three arcs",
                    "chapter_1": {"words": 900,
                                  "text": "it began"}}

    module = types.ModuleType("nomorals.books.fiction")
    module.FictionWriter = FakeFiction
    monkeypatch.setitem(sys.modules, "nomorals.books.fiction", module)

    rt = Runtime()
    reply = rt._control_book(
        "fiction a cook who feeds dragons --genre fantasy "
        "--mode serial", "telegram:1")
    # the fiction engine got it — BookForge never saw a topic
    assert calls == [("start", "a cook who feeds dragons",
                      "fantasy", "serial")]
    assert "Dragon Cook" in reply.text
    assert "`/book fiction-write dragon-cook-fantasy`" in reply.text
    assert "book fiction-write dragon-cook-fantasy" in _flat(
        reply.buttons)
    assert rt._book_busy == set()


def test_book_fiction_usage_not_topic(monkeypatch):
    rt = Runtime()
    reply = rt._control_book("fiction", "telegram:1")
    assert "usage:" in reply
    assert rt._book_busy == set()


def test_book_caps_and_novel_caps_render_status(tmp_path):
    rt = Runtime()
    rt.context = _ctx(tmp_path)
    for reply in (rt._control_book("caps", "telegram:1"),
                  rt._control_novel("caps", "telegram:1")):
        assert "standalone status" in reply.text
        assert "`/book caps`" in reply.text
        assert "book list" in _flat(reply.buttons)
        assert "menu" in _flat(reply.buttons)


def test_book_serial_list_usage(monkeypatch):
    class FakeSerial:
        def __init__(self, context):
            self.fiction = types.SimpleNamespace(
                list_stories=lambda: [
                    {"slug": "night-market", "title": "Night Market",
                     "mode": "serial", "chapters_written": 4}])

    module = types.ModuleType("nomorals.books.serial")
    module.SerialManager = FakeSerial
    monkeypatch.setitem(sys.modules, "nomorals.books.serial", module)
    rt = Runtime()
    reply = rt._control_book("serial list", "telegram:1")
    assert "night-market" in reply.text
    assert "`/book serial status night-market`" in reply.text
    assert "book serial status night-market" in _flat(reply.buttons)


def test_explicit_chapters_not_clamped(monkeypatch):
    # 40 chapters asked -> 40 planned (no 3-24 clamp), unless the
    # owner set NM_BOOKS_ORGANIC_CHAPTERS.
    monkeypatch.delenv("NM_BOOKS_ORGANIC_CHAPTERS", raising=False)
    created = {}
    done = threading.Event()

    class FakeBook:
        slug = "big-topic"
        display_title = "Big Topic"

    class FakeForge:
        def __init__(self, context):
            self.last_list_unreadable = 0

        def create(self, topic, chapters=0, research=True):
            created["chapters"] = chapters
            created["topic"] = topic
            return FakeBook()

        def write_next(self, slug):
            done.set()
            return {"done": True}

        def build(self, slug):
            return {"chapters_written": 40, "words": 1, "pages": 1,
                    "pdf": "/tmp/x.pdf"}

    import nomorals.books as books_pkg
    monkeypatch.setattr(books_pkg, "BookForge", FakeForge)
    rt = Runtime()
    rt._control_book("big topic 40", "telegram:1")
    assert done.wait(5)
    assert created == {"chapters": 40, "topic": "big topic"}


# ── public commands + output family ─────────────────────────────────

def test_books_and_novel_are_public():
    from nomorals.social.chat.control import (PUBLIC_COMMANDS,
                                              caller_may_run,
                                              public_menu_text)

    assert "books" in PUBLIC_COMMANDS
    assert "novel" in PUBLIC_COMMANDS
    assert caller_may_run("books", is_owner=False)
    assert caller_may_run("novel", is_owner=False)
    # library stays owner-only
    assert "library" not in PUBLIC_COMMANDS
    menu = public_menu_text()
    assert "/books" in menu and "/novel" in menu


def test_book_output_family():
    from nomorals.social.chat.output_style import (emoji_for,
                                                   family_for,
                                                   is_system_kind)

    for kind in ("book", "books", "library"):
        assert is_system_kind(kind), kind
        assert family_for(kind) is not None
        assert emoji_for(kind)
    assert family_for("book")[2] == "book"


# ── CLI ─────────────────────────────────────────────────────────────

def test_cli_parser_accepts_new_actions():
    from nomorals.cmdline.parser import _parser

    parser = _parser()
    for argv, action in (
            (["book", "caps"], "caps"),
            (["book", "house"], "house"),
            (["book", "house", "personas"], "house"),
            (["books", "declassify", "slug", "--class", "fiction"],
             "declassify"),
            (["books", "read-aloud", "slug", "--chapter", "2"],
             "read-aloud"),
            (["books", "to-novel", "slug"], "to-novel"),
            (["books", "cache", "slug"], "cache")):
        args = parser.parse_args(argv)
        assert args.action == action, argv


def test_cli_book_caps_and_status(capsys, tmp_path):
    from nomorals.cmdline.commands.book import _cmd_book

    for action in ("caps", "status"):
        args = argparse.Namespace(
            action=action, topic="", chapters=5, words=2000,
            no_research=False, slug="", genre="", mode="", theme="",
            direction="", json=True)
        rc = _cmd_book(args, _ctx(tmp_path))
        payload = json.loads(capsys.readouterr().out)
        assert rc == 0
        assert payload["ok"] is True
        assert "organic_chapters" in payload["caps"]
