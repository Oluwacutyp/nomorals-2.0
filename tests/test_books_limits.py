"""Books limits: no hard caps, every cap env-configurable.

Owner rule pinned here: every NM_BOOKS_* limit defaults to 0 =
unlimited; a cap only bites when explicitly set positive, and then it
is named where it truncates.  The one finite default is the
protective passage byte bound, itself removable.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.books import limits


@pytest.fixture(autouse=True)
def _clean_caps(monkeypatch):
    for env, _default, _desc in limits.ALL_CAPS.values():
        monkeypatch.delenv(env, raising=False)
    monkeypatch.delenv("NM_NOVEL_SEARCH_FETCH", raising=False)
    yield


def _ctx(tmp):
    return SimpleNamespace(
        router=None,
        settings=SimpleNamespace(workspace_dir=str(tmp)))


def _router_ctx(payload_text):
    class Resp:
        ok = True

        def __init__(self, t):
            self.text = t

    class Router:
        def chat(self, msgs, params):
            return Resp(payload_text)

    return SimpleNamespace(
        router=Router(),
        settings=SimpleNamespace(offline=False, workspace_dir="/tmp"))


# ── cap parsing ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw", ["unlimited", "none", "inf", "-1", "0",
                                 "UNLIMITED", " 0 ", "-5"])
def test_cap_unlimited_spellings(monkeypatch, raw):
    monkeypatch.setenv("NM_BOOKS_ORGANIC_CHAPTERS", raw)
    assert limits.cap("NM_BOOKS_ORGANIC_CHAPTERS") == 0
    assert limits.organic_chapters() == 0


def test_cap_positive_invalid_and_unset(monkeypatch):
    assert limits.cap("NM_BOOKS_ORGANIC_CHAPTERS") == 0  # unset = unlimited
    assert limits.cap("NM_BOOKS_ORGANIC_CHAPTERS", 7) == 7  # caller default
    monkeypatch.setenv("NM_BOOKS_ORGANIC_CHAPTERS", "42")
    assert limits.organic_chapters() == 42
    monkeypatch.setenv("NM_BOOKS_ORGANIC_CHAPTERS", "banana")
    assert limits.cap("NM_BOOKS_ORGANIC_CHAPTERS") == 0  # invalid -> default
    assert limits.cap("NM_BOOKS_ORGANIC_CHAPTERS", 7) == 7
    monkeypatch.setenv("NM_BOOKS_ORGANIC_CHAPTERS", "")
    assert limits.organic_chapters() == 0


def test_env_int(monkeypatch):
    assert limits.env_int("NM_BOOKS_NOTES_CHARS", 9) == 9
    monkeypatch.setenv("NM_BOOKS_NOTES_CHARS", "123")
    assert limits.env_int("NM_BOOKS_NOTES_CHARS", 9) == 123
    monkeypatch.setenv("NM_BOOKS_NOTES_CHARS", "unlimited")
    assert limits.env_int("NM_BOOKS_NOTES_CHARS", 9) == 0
    monkeypatch.setenv("NM_BOOKS_NOTES_CHARS", "junk")
    assert limits.env_int("NM_BOOKS_NOTES_CHARS", 9) == 9


def test_slice_truncate_clamp_helpers():
    items = list(range(10))
    assert limits.slice_cap(items, 0) == items
    assert limits.slice_cap(items, 3) == [0, 1, 2]
    assert limits.tail_cap(items, 0) == items
    assert limits.tail_cap(items, 2) == [8, 9]
    assert limits.truncate_text("abcdef", 0) == ("abcdef", False)
    assert limits.truncate_text("abcdef", 3) == ("abc", True)
    assert limits.truncate_text("ab", 3) == ("ab", False)
    assert limits.capped(10, 0) is False
    assert limits.capped(10, 5) is True
    assert limits.capped(5, 5) is False
    assert limits.clamp_count(200, 0) == (200, False)
    assert limits.clamp_count(200, 60) == (60, True)


def test_defaults_unlimited_except_passage():
    caps = limits.effective_caps()
    assert set(caps) == set(limits.ALL_CAPS)
    for name, info in caps.items():
        assert info["env"].startswith("NM_BOOKS_")
        if name == "passage_bytes":
            assert info["value"] == 15_000_000
            assert info["unlimited"] is False
        else:
            assert info["default"] == 0, name
            assert info["value"] == 0, name
            assert info["unlimited"] is True, name
    assert limits.passage_bytes() == 15_000_000


def test_passage_protective_default_removable(monkeypatch):
    monkeypatch.setenv("NM_BOOKS_PASSAGE_BYTES", "unlimited")
    assert limits.passage_bytes() == 0
    monkeypatch.setenv("NM_BOOKS_PASSAGE_BYTES", "1000")
    assert limits.passage_bytes() == 1000


# ── organic growth ──────────────────────────────────────────────────────────

def test_template_outline_200_chapters_unlimited(monkeypatch):
    from nomorals.books.model import Book
    from nomorals.books.outline import template_outline
    book = Book(topic="the history of paper clips", slug="x")
    assert len(template_outline(book, n_chapters=200)) == 200
    monkeypatch.setenv("NM_BOOKS_ORGANIC_CHAPTERS", "50")
    assert len(template_outline(book, n_chapters=200)) == 50


def test_assess_continuation_unlimited_default(monkeypatch):
    from nomorals.books.model import Book, Chapter
    from nomorals.books.outline import assess_continuation
    book = Book(topic="mars voyage", slug="mars", organic=True,
                coverage=["mars"])
    book.chapters = [Chapter(number=i + 1, title=f"c{i}",
                             status="written", text="w " * 5000)
                     for i in range(100)]
    assert book.total_words >= 500_000
    decision = assess_continuation(book)
    assert decision["complete"] is False
    assert book.concluded is False
    # …but an owner-set cap concludes it, named honestly
    monkeypatch.setenv("NM_BOOKS_ORGANIC_WORDS", "1000")
    decision = assess_continuation(book)
    assert decision["complete"] is True
    assert book.concluded is True
    assert "NM_BOOKS_ORGANIC_WORDS=1000" in decision["reason"]


def test_legacy_max_names_read_live_env(monkeypatch):
    from nomorals.books import outline
    assert outline.MAX_ORGANIC_CHAPTERS == 0
    assert outline.MAX_ORGANIC_WORDS == 0
    monkeypatch.setenv("NM_BOOKS_ORGANIC_CHAPTERS", "33")
    assert outline.MAX_ORGANIC_CHAPTERS == 33
    from nomorals.books.outline import MAX_ORGANIC_CHAPTERS
    assert MAX_ORGANIC_CHAPTERS == 33


def test_explicit_count_honoured_and_clamped(tmp_path, monkeypatch):
    from nomorals.books.forge import BookForge
    book = BookForge(_ctx(tmp_path)).create(
        "the history of paper clips", chapters=200, research=False)
    assert len(book.chapters) == 200
    monkeypatch.setenv("NM_BOOKS_ORGANIC_CHAPTERS", "50")
    book2 = BookForge(_ctx(tmp_path / "b")).create(
        "the history of paper clips", chapters=200, research=False)
    assert len(book2.chapters) == 50


def test_infer_count_accepts_any_and_clamps(monkeypatch):
    from nomorals.books.forge import infer_chapter_count
    assert infer_chapter_count("an epic history", _router_ctx("150")) == 150
    monkeypatch.setenv("NM_BOOKS_ORGANIC_CHAPTERS", "60")
    assert infer_chapter_count("an epic history", _router_ctx("150")) == 60


def test_plan_book_beats_and_chapters_uncapped(monkeypatch):
    from nomorals.books.forge import plan_book
    chapters = [{"title": f"Part {i}", "beats": [f"b{j}" for j in range(20)]}
                for i in range(1, 81)]
    payload = json.dumps({"title": "The Long Work", "chapters": chapters})
    plan = plan_book("a sweeping work", "", _router_ctx(payload))
    assert len(plan["chapters"]) == 80
    assert len(plan["chapters"][0]["beats"]) == 20
    monkeypatch.setenv("NM_BOOKS_BEATS_PER_CHAPTER", "3")
    monkeypatch.setenv("NM_BOOKS_ORGANIC_CHAPTERS", "10")
    plan = plan_book("a sweeping work", "", _router_ctx(payload))
    assert len(plan["chapters"]) == 10
    assert len(plan["chapters"][0]["beats"]) == 3


def test_notes_uncapped_by_default(tmp_path, monkeypatch):
    from nomorals.books.forge import BookForge
    notes = "n" * 50_000
    book = BookForge(_ctx(tmp_path)).create(
        "a guide to sourdough", research=False, notes=notes)
    assert len(book.notes) == 50_000
    monkeypatch.setenv("NM_BOOKS_NOTES_CHARS", "100")
    book2 = BookForge(_ctx(tmp_path / "b")).create(
        "a guide to sourdough", research=False, notes=notes)
    assert len(book2.notes) == 100


# ── generation tokens ───────────────────────────────────────────────────────

def test_generation_max_tokens_uncapped(monkeypatch):
    assert limits.generation_max_tokens(1000) == int(1000 * 1.7) + 400
    # long chapters sail past the old baked-in 12,000 ceiling
    assert limits.generation_max_tokens(20_000) == 34_400
    monkeypatch.setenv("NM_BOOKS_GEN_MAX_TOKENS", "5000")
    assert limits.generation_max_tokens(20_000) == 5000
    assert limits.generation_max_tokens(1000) == 2100  # under the ceiling


# ── bible ───────────────────────────────────────────────────────────────────

def _model_bible_data():
    return {
        "characters": [{"name": f"Char {i}", "role": "supporting",
                        "description": "d" * 2000,
                        "traits": [f"t{j}" for j in range(15)],
                        "relationships": [f"r{j}" for j in range(15)]}
                       for i in range(40)],
        "threads": [{"summary": "s" * 1000, "status": "open"}
                    for _ in range(30)],
        "world_rules": ["rule " + "x" * 500 for _ in range(30)],
        "tone": [f"tone{i}" for i in range(15)],
        "voice_notes": "v" * 2000,
        "arc_summary": "a" * 5000,
    }


def test_bible_model_caps_unlimited_default(monkeypatch):
    from nomorals.books.bible import BibleBuilder
    bible = BibleBuilder(None)._from_model("s", "T", _model_bible_data(), 3)
    assert len(bible.characters) == 40
    assert len(bible.threads) == 30
    assert len(bible.world_rules) == 30
    assert len(bible.characters[0].traits) == 15
    assert len(bible.characters[0].relationships) == 15
    assert len(bible.tone) == 15
    assert len(bible.characters[0].description) == 2000
    assert len(bible.arc_summary) == 5000
    monkeypatch.setenv("NM_BOOKS_BIBLE_CHARACTERS", "5")
    monkeypatch.setenv("NM_BOOKS_BIBLE_THREADS", "4")
    monkeypatch.setenv("NM_BOOKS_BIBLE_WORLD_RULES", "3")
    monkeypatch.setenv("NM_BOOKS_PERSIST_TEXT_CHARS", "100")
    bible = BibleBuilder(None)._from_model("s", "T", _model_bible_data(), 3)
    assert len(bible.characters) == 5
    assert len(bible.threads) == 4
    assert len(bible.world_rules) == 3
    assert len(bible.characters[0].description) == 100
    assert len(bible.arc_summary) == 100


def test_arc_summary_parts(monkeypatch):
    from nomorals.books.continuation import StoryContinuer
    continuer = StoryContinuer.__new__(StoryContinuer)
    bible = SimpleNamespace(
        arc_summary=" // ".join(f"[ch.{i}] recap {i}" for i in range(20)))
    text = ("Mara crossed the black river at dawn and did not look back "
            "once. The gate stood open behind her in the cold light.")
    continuer._update_summary(bible, 21, text)
    assert len(bible.arc_summary.split(" // ")) == 21
    monkeypatch.setenv("NM_BOOKS_ARC_SUMMARY_PARTS", "3")
    continuer._update_summary(bible, 22, text)
    parts = bible.arc_summary.split(" // ")
    assert len(parts) == 3
    assert parts[-1].startswith("[ch.22]")


# ── publish ─────────────────────────────────────────────────────────────────

def test_publish_caps_unlimited_default(tmp_path, monkeypatch):
    from nomorals.books.publish import SerialPublication
    story = tmp_path / "books" / "fiction" / "tale"
    story.mkdir(parents=True)
    pub = SerialPublication("tale", context=_ctx(tmp_path))
    assert pub.start("manual")["ok"]
    long_comment = "c" * 5000
    for i in range(3):
        out = pub.feedback("reader", 1, "love", long_comment)
    assert out["feedback_count"] == 3
    assert "comment_truncated_to" not in out
    summary = pub.feedback_summary()
    assert summary["by_chapter"][1]["comments"][0] == long_comment
    out = pub.set_author_note(1, "n" * 5000)
    assert "author_note_truncated_to" not in out
    # owner-set caps truncate and are named in the result
    monkeypatch.setenv("NM_BOOKS_COMMENT_CHARS", "10")
    monkeypatch.setenv("NM_BOOKS_AUTHOR_NOTE_CHARS", "5")
    monkeypatch.setenv("NM_BOOKS_FEEDBACK_HISTORY", "2")
    out = pub.feedback("reader", 1, "love", long_comment)
    assert out["comment_truncated_to"] == "NM_BOOKS_COMMENT_CHARS=10"
    assert out["feedback_history_capped_to"] == \
        "NM_BOOKS_FEEDBACK_HISTORY=2"
    assert out["feedback_count"] == 2
    out = pub.set_author_note(1, "n" * 5000)
    assert out["author_note_truncated_to"] == \
        "NM_BOOKS_AUTHOR_NOTE_CHARS=5"


# ── novel search fetch ──────────────────────────────────────────────────────

def test_novel_search_fetch_truly_unlimited(monkeypatch):
    from nomorals.books.novel_engine import NovelEngine
    engine = NovelEngine.__new__(NovelEngine)
    seen = {}

    def fake_hits(query, fetch):
        seen["fetch"] = fetch
        return []

    engine._search_hits = fake_hits
    out = engine.search("Ember Realm")
    assert seen["fetch"] is None  # unlimited, not a fake 100000
    assert out["search_fetch_cap"] is None
    monkeypatch.setenv("NM_NOVEL_SEARCH_FETCH", "unlimited")
    engine.search("Ember Realm")
    assert seen["fetch"] is None
    monkeypatch.setenv("NM_NOVEL_SEARCH_FETCH", "0")
    engine.search("Ember Realm")
    assert seen["fetch"] is None
    monkeypatch.setenv("NM_NOVEL_SEARCH_FETCH", "25")
    out = engine.search("Ember Realm")
    assert seen["fetch"] == 25
    assert out["search_fetch_cap"] == "NM_NOVEL_SEARCH_FETCH=25"
    engine.search("Ember Realm", limit=100)
    assert seen["fetch"] == 100  # caller limit raises the fetch


# ── panel workers ───────────────────────────────────────────────────────────

def test_beta_panel_no_worker_cap(tmp_path, monkeypatch):
    from nomorals.books.literary_house import LiteraryHouse
    house = LiteraryHouse(_ctx(tmp_path))
    text = ("Mara crossed the river. " * 20) + "\n\n" + \
        ("The gate stood open. " * 20)
    panel = house.beta_panel(text, n=40)
    assert panel["readers"] == 40
    monkeypatch.setenv("NM_BOOKS_PANEL_WORKERS", "2")
    panel = house.beta_panel(text, n=40)
    assert panel["readers"] == 40  # cap bounds parallelism, not readers


# ── config registration ─────────────────────────────────────────────────────

def test_config_map_registration():
    from nomorals.core.config import _ENV_MAP
    repo = Path(__file__).resolve().parents[1]
    limits_src = (repo / "nomorals/books/limits.py").read_text()
    for env, _default, _desc in limits.ALL_CAPS.values():
        assert _ENV_MAP[env] == "direct:nomorals/books/limits.py", env
        assert env in limits_src, env
    novel_keys = [
        "NM_NOVEL_WORDS", "NM_NOVEL_ARC_CHAPTERS", "NM_NOVEL_QA_ATTEMPTS",
        "NM_NOVEL_SEARCH_FETCH", "NM_NOVEL_SEARCH_ENRICH",
        "NM_NOVEL_SEARCH_WORKERS", "NM_NOVEL_STYLE_SAMPLE",
        "NM_NOVEL_TENSION_MIN", "NM_NOVEL_VOICE_DRIFT_MAX",
        "NM_NOVEL_REPEAT_MAX", "NM_NOVEL_REPEAT_WINDOW",
        "NM_NOVEL_CLEAR_SCORE", "NM_NOVEL_CLEAR_MARGIN",
        "NM_NOVEL_HUMAN_LIKENESS_MIN", "NM_NOVEL_AI_TELLS_MAX_PER_1K",
        "NM_NOVEL_EXTENDED_FACTOR",
    ]
    engine_src = (repo / "nomorals/books/novel_engine.py").read_text()
    for key in novel_keys:
        assert _ENV_MAP[key] == "direct:nomorals/books/novel_engine.py", key
        assert key in engine_src, key
    assert _ENV_MAP["NM_NOVEL_SOURCES"] == "direct:nomorals/books/sources.py"
    assert "NM_NOVEL_SOURCES" in \
        (repo / "nomorals/books/sources.py").read_text()
    assert _ENV_MAP["NM_NOVEL_CONTINUE_MAX"] == \
        "direct:nomorals/agents/partner/runtime_search.py"
    assert "NM_NOVEL_CONTINUE_MAX" in (
        repo / "nomorals/agents/partner/runtime_search.py").read_text()
    assert os.environ.get("NM_BOOKS_ORGANIC_CHAPTERS") is None
