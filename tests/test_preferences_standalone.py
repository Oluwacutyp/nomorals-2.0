"""Standalone preferences: service, adapters, reader, consumers, CLI/tool.

The probe that matters: teach a like/dislike, then watch a real
consumer ranking (music version choice, federated search) change
order — and watch it stay byte-identical with the reader off, with
nothing learned, and when the reader itself blows up.
"""

from __future__ import annotations

import pytest

from nomorals.preferences import (
    PreferenceStore,
    PreferencesService,
    ensure_domain_adapters,
    get_adapter,
    rank_candidates,
    reset_adapters,
    score_adjustment,
)
from nomorals.preferences import reader as prefs_reader
from nomorals.preferences.domain_adapters import (
    BooksAdapter,
    MediaAdapter,
    MusicAdapter,
    SearchAdapter,
)


@pytest.fixture(autouse=True)
def _clean(monkeypatch, tmp_path):
    reset_adapters()
    prefs_reader.reset_reader_cache()
    # Point the shared store at a temp home so consumers read what
    # these tests teach — and never the developer's real taste.
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    monkeypatch.delenv("NM_PREFS_STORE", raising=False)
    monkeypatch.delenv("NM_PREFS_READER_MODE", raising=False)
    yield
    reset_adapters()
    prefs_reader.reset_reader_cache()


@pytest.fixture()
def service(tmp_path):
    svc = PreferencesService(path=str(tmp_path / "data" / "preferences.sqlite"))
    yield svc
    svc.store.close()


# ── adapters: real consumer shapes ───────────────────────────────

def test_music_adapter_translates_track_and_row_shapes():
    adapter = MusicAdapter()
    # Ambiguous-choice row shape (genre + year, no axis keys for era).
    assert adapter.extract({"title": "X", "genre": "Afrobeats",
                            "year": "2019"}) == {
        "genre": ["afrobeats"], "era": ["2010s"]}
    # Track-like object with measured energy/tempo.
    class _Track:
        genre, year, language = "jazz", "1994", "en"
        extra = {"energy": 0.9, "bpm": 140}
    assert adapter.extract(_Track()) == {
        "genre": ["jazz"], "language": ["en"], "era": ["1990s"],
        "energy": ["high"], "tempo": ["veryfast"]}
    # Superset of the passthrough: axis dicts extract as before.
    assert adapter.extract({"energy": "high", "tempo": "fast"}) == {
        "energy": ["high"], "tempo": ["fast"]}


def test_search_media_books_adapters():
    class _Hit:
        source, type = "books", "book"
        provenance = {"language": "en"}
        timestamp = 1_700_000_000  # 2023
    assert SearchAdapter().extract(_Hit()) == {
        "source": ["books"], "type": ["book"], "language": ["en"],
        "era": ["2020s"]}
    assert MediaAdapter().extract(
        {"genre": "drama", "kind": "film", "year": 2008}) == {
        "genre": ["drama"], "format": ["film"], "era": ["2000s"]}
    assert BooksAdapter().extract(
        {"genre": "fantasy", "pages": 900, "year": "2011"}) == {
        "genre": ["fantasy"], "era": ["2010s"], "length": ["long"]}


def test_ensure_domain_adapters_registers_and_respects_custom():
    ensure_domain_adapters()
    assert isinstance(get_adapter("music"), MusicAdapter)
    assert isinstance(get_adapter("search"), SearchAdapter)
    # A custom adapter is respected, not stomped.
    from nomorals.preferences import register_adapter

    class _Custom:
        domain = "music"
        def describe(self):
            return {"axes": ["genre"]}
        def extract(self, item):
            return {}
    register_adapter("music", _Custom())
    ensure_domain_adapters()
    assert isinstance(get_adapter("music"), _Custom)
    ensure_domain_adapters(force=True)
    assert isinstance(get_adapter("music"), MusicAdapter)


# ── service verbs ────────────────────────────────────────────────

def test_service_status_list_show_honest_empty(service):
    status = service.status()
    assert status["ok"] and status["learned_weights"] == 0
    assert "nothing learned yet" in status["text"]
    assert "`/prefs like music | genre:afrobeats`" in status["text"]
    assert status["buttons"]  # buttons correspond to shown domains
    listed = service.list_domains()
    assert {d["domain"] for d in listed["domains"]} >= {
        "music", "search", "media", "books"}
    shown = service.show("music")
    assert shown["ok"] and shown["learned_weights"] == 0
    assert service.show("nope")["ok"] is False


def test_service_like_dislike_record_rank_signals_clear(service):
    liked = service.like("music", {"genre": "afrobeats", "era": "2010s"})
    assert liked["ok"] and liked["delta"] == pytest.approx(1.0)
    disliked = service.dislike("music", {"genre": "rock"})
    assert disliked["delta"] == pytest.approx(-1.5)
    recorded = service.record("search", {"source": "books"}, True,
                              source="test")
    assert recorded["ok"] and recorded["source"] if "source" in recorded \
        else recorded["ok"]
    ranked = service.rank("music", [
        {"title": "rock song", "genre": "rock"},
        {"title": "afro song", "genre": "afrobeats", "era": "2010s"},
    ])
    assert [r["item"]["title"] for r in ranked["ranked"]] == [
        "afro song", "rock song"]
    signals = service.signals("music")
    assert signals["total"] == 2
    cleared = service.clear("music")
    assert cleared["removed"]["weights"] == 3
    assert service.show("music")["learned_weights"] == 0
    # Unknown axis item: logged, nothing learned, said honestly.
    noop = service.like("music", {"banana": "yellow"})
    assert noop["ok"] and noop["updates"] == {}
    assert "nothing learned" in noop["text"]


def test_service_learn_from_entries(service):
    result = service.learn([
        {"domain": "music", "owner_feedback": 1,
         "item": {"genre": "afrobeats"}},
        {"domain": "music", "owner_feedback": None, "item": {}},
    ])
    assert result["recorded"] == 1 and result["skipped"] == 1


def test_weights_configurable_via_env(service, monkeypatch):
    monkeypatch.setenv("NM_PREFS_APPROVE_WEIGHT", "2.5")
    monkeypatch.setenv("NM_PREFS_DISAPPROVE_WEIGHT", "0.5")
    assert service.like("music", {"genre": "jazz"})["delta"] == 2.5
    assert service.dislike("music", {"genre": "jazz"})["delta"] == -0.5


# ── reader ───────────────────────────────────────────────────────

def test_reader_no_store_no_side_effects(tmp_path):
    # Nothing taught yet: reader is a no-op and creates nothing.
    assert prefs_reader.default_store() is None
    rows = [{"genre": "rock"}, {"genre": "jazz"}]
    assert rank_candidates("music", rows) == rows
    assert score_adjustment("music", {"genre": "rock"}) == 0.0
    assert not (tmp_path / "data").exists()


def test_reader_boost_filter_off_modes(service, monkeypatch):
    service.like("music", {"genre": "afrobeats"})
    service.dislike("music", {"genre": "rock"})
    rows = [{"id": "rock", "genre": "rock", "score": 0.9},
            {"id": "afro", "genre": "afrobeats", "score": 0.8}]
    base = lambda r: r["score"]  # noqa: E731
    boosted = rank_candidates("music", rows, base_score_fn=base,
                              store=service.store)
    # 0.8 + 0.15*1.0 = 0.95 beats 0.9 + 0.15*(-1.5) = 0.675.
    assert [r["id"] for r in boosted] == ["afro", "rock"]
    monkeypatch.setenv("NM_PREFS_READER_MODE", "off")
    assert [r["id"] for r in rank_candidates(
        "music", rows, base_score_fn=base, store=service.store)] == [
        "rock", "afro"]
    monkeypatch.setenv("NM_PREFS_READER_MODE", "filter")
    filtered = rank_candidates("music", rows, base_score_fn=base,
                               store=service.store)
    assert [r["id"] for r in filtered] == ["afro"]  # rock dropped
    # Filter never empties: all-disliked keeps the best of them.
    only_rock = [{"id": "r1", "genre": "rock", "score": 0.5},
                 {"id": "r2", "genre": "rock", "score": 0.9}]
    kept = rank_candidates("music", only_rock, base_score_fn=base,
                           store=service.store)
    assert [r["id"] for r in kept] == ["r2", "r1"]
    assert score_adjustment("music", {"genre": "rock"},
                            store=service.store) is None


def test_reader_failure_isolation(service, monkeypatch):
    service.like("music", {"genre": "afrobeats"})
    rows = [{"id": "a", "genre": "rock"}, {"id": "b", "genre": "afrobeats"}]

    def boom(*args, **kwargs):
        raise RuntimeError("reader exploded")
    monkeypatch.setattr(prefs_reader, "score_item", boom)
    # Exploding scorer -> original order, zero adjustment, no raise.
    assert rank_candidates("music", rows, store=service.store) == rows
    assert score_adjustment("music", rows[1], store=service.store) == 0.0
    # Exploding key_fn -> original order.
    monkeypatch.undo()
    assert rank_candidates("music", rows, store=service.store,
                           key_fn=boom) == rows
    # Unknown domain -> original order.
    assert rank_candidates("nope", rows, store=service.store) == rows


def test_reader_weight_configurable(service, monkeypatch):
    service.like("music", {"genre": "afrobeats"})
    monkeypatch.setenv("NM_PREFS_READER_WEIGHT", "1.0")
    assert score_adjustment("music", {"genre": "afrobeats"},
                            store=service.store) == pytest.approx(1.0)
    monkeypatch.setenv("NM_PREFS_READER_MAX_ADJ", "0.25")
    assert score_adjustment("music", {"genre": "afrobeats"},
                            store=service.store) == pytest.approx(0.25)


# ── probe: learned taste moves real consumer rankings ────────────

def test_probe_music_version_choice_changes_with_taste(service, monkeypatch):
    """Bare-title pick: popularity wins until taste is taught."""
    from nomorals.music.ambiguous import choose_ambiguous

    candidates = [
        {"title": "Lose My Mind", "artist": "Rock Act", "genre": "rock",
         "year": "2005", "score": 0.90, "popularity": 100},
        {"title": "Lose My Mind", "artist": "Afro Act",
         "genre": "afrobeats", "year": "2019", "score": 0.88,
         "popularity": 90},
    ]
    # Nothing learned: historic order, rock version picked.
    before = choose_ambiguous(candidates, mode="popular")
    assert before.alternatives[0]["artist"] == "Rock Act"
    # Teach: love afrobeats/2010s, dislike rock.  Same store the
    # consumer reads (NM_HOME/data/preferences.sqlite).
    service.like("music", {"genre": "afrobeats", "era": "2010s"})
    service.dislike("music", {"genre": "rock"})
    prefs_reader.reset_reader_cache()
    after = choose_ambiguous(candidates, mode="popular")
    assert after.alternatives[0]["artist"] == "Afro Act"
    assert after.picked["artist"] == "Afro Act"
    # Reader off: historic order returns.
    monkeypatch.setenv("NM_PREFS_READER_MODE", "off")
    off = choose_ambiguous(candidates, mode="popular")
    assert off.alternatives[0]["artist"] == "Rock Act"


def test_probe_federated_search_ranking_changes_with_taste(service):
    """Federated hits: source taste reorders the merged ranking."""
    from nomorals.search.federated import federated_search
    from nomorals.search.model import SearchResult

    class _Adapter:
        def __init__(self, hits):
            self._hits = hits
        def probe(self):
            return None
        def search(self, query, *, limit=10, since=None, before=None):
            # Fresh copies: federated normalizes scores in place.
            from dataclasses import replace
            return [replace(h) for h in self._hits]

    def hit(source, title, score):
        return SearchResult(query="q", title=title, snippet=title,
                            source=source, type="doc", score=score,
                            raw_score=score)

    # Use real source names so validation passes; adapters injected.
    from nomorals.search.sources import valid_source_names
    names = valid_source_names()
    first, second = names[0], names[1]
    adapters = {
        first: _Adapter([hit(first, "alpha result", 0.9)]),
        second: _Adapter([hit(second, "beta result", 0.85)]),
    }
    before = federated_search("q", sources=[first, second],
                              adapters=adapters, limit=10)
    assert [h.title for h in before.hits] == ["alpha result", "beta result"]
    # Teach a strong taste for the second source.
    for _ in range(3):
        service.like("search", {"source": second})
    service.dislike("search", {"source": first})
    prefs_reader.reset_reader_cache()
    adapters = {
        first: _Adapter([hit(first, "alpha result", 0.9)]),
        second: _Adapter([hit(second, "beta result", 0.85)]),
    }
    after = federated_search("q", sources=[first, second],
                             adapters=adapters, limit=10)
    assert [h.title for h in after.hits] == ["beta result", "alpha result"]


# ── brain tool + CLI parity ──────────────────────────────────────

def test_brain_tool_and_cli_parity(tmp_path, monkeypatch):
    from nomorals.cmdline.commands.prefs import run_prefs
    from nomorals.tools.preferences_standalone import register

    registered = {}

    class _Registry:
        def register(self, name, **kwargs):
            def deco(fn):
                registered[name] = fn
                return fn
            return deco
    register(_Registry())
    tool = registered["preferences"]

    assert tool("status")["learned_weights"] == 0
    assert tool("like", domain="music",
                pairs="genre:afrobeats,era:2010s")["ok"]
    shown = tool("show", domain="music")
    assert shown["weights"]["genre"]["afrobeats"] == pytest.approx(1.0)
    ranked = tool("rank", domain="music", candidates_json=(
        '[{"title":"a","genre":"rock"},'
        '{"title":"b","genre":"afrobeats"}]'))
    assert ranked["ranked"][0]["item"]["title"] == "b"
    assert tool("bogus")["ok"] is False

    code, text = run_prefs(["show", "music"])
    assert code == 0 and "genre:afrobeats" in text
    code, text = run_prefs(["dislike", "music", "genre:rock"])
    assert code == 0 and "-1.50" in text
    code, text = run_prefs(["rank", "music", "a=genre:rock",
                            "b=genre:afrobeats"])
    assert code == 0 and "1. b" in text
    code, _ = run_prefs(["bogus"])
    assert code == 2
    code, text = run_prefs(["signals", "music"])
    assert code == 0 and "2 signal(s)" in text


def test_store_clear_domain_json_backend(tmp_path):
    store = PreferenceStore(str(tmp_path / "prefs.json"))
    svc = PreferencesService(store=store)
    svc.like("food", {"spice": "hot"})
    assert svc.clear("food")["removed"] == {"weights": 1, "signals": 1}
    assert svc.show("food")["learned_weights"] == 0
