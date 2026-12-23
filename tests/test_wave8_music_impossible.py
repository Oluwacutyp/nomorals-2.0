"""Wave 8 worker A: music_sources + impossible departments.

Corporation organs, parallel lanes (measured vs serial), true-label
department learning on real paths, and the real bugs fixed:
ghanamusic registry row missing, downloader attempted flag never
set / empty payload claimed downloaded, serial probe/enrich/radio/
prior-art/digestion/digest sweeps, digest dormancy never persisted,
software claims attempted as hardware, queue/ledger corrupt-store
silent emptying + duplicate enqueue + ambiguous prefix, focus
refresh raising despite never-raises contract. All backends are
synthetic seams — no network, no credentials.
"""
from __future__ import annotations

import json
import time

import pytest


def _counts(department):
    from nomorals.core.department_learning import (
        department_learning_stats)
    return dict(department_learning_stats(department)["counts"])


def _warm_lanes():
    """One-time lane/tune startup is process cost, not sweep cost."""
    from nomorals.core.lanes import PriorityLaneExecutor
    with PriorityLaneExecutor(workers=2) as lanes:
        lanes.submit(lambda: None).result(timeout=10)


def _delta(before, after, label):
    return after.get(label, 0) - before.get(label, 0)


# ---------------------------------------------------------------- music

class TestMusicDepartment:
    def test_org_chart_covers_every_module_and_capability(self):
        from nomorals.music_sources import department as d
        reg = d.specialist_registry()
        assert reg["unowned_capabilities"] == []
        assert reg["uncovered_modules"] == []
        assert set(reg["modules"]) == set(d.MODULES)

    def test_capability_invariant_all_profiles(self):
        from nomorals.music_sources import department as d
        matrix = d.capability_matrix()
        assert matrix["capability_invariant_holds"] is True
        for row in matrix["profiles"].values():
            assert row["capabilities"] == list(d.CAPABILITIES)

    def test_health_qa_census(self):
        from nomorals.music_sources import department as d
        assert d.health()["ok"] is True
        assert d.qa_self_check()["ok"] is True
        census = d.census()
        assert census["ok"] is True
        assert census["registry"]["duplicate_ids"] == []

    def test_tool_surface(self):
        from nomorals.tools.music_sources_department import register
        tools = {}

        class Reg:
            def register(self, name, **kw):
                def deco(fn):
                    tools[name] = fn
                    return fn
                return deco

        register(Reg())
        fn = tools["music_sources_department"]
        assert fn("health")["ok"] is True
        assert fn("qa")["ok"] is True
        assert fn("metrics")["ok"] is True
        assert fn("learning")["ok"] is True
        assert fn("bogus")["ok"] is False

    def test_chat_department_verb(self):
        from nomorals.music_sources.chat import control_music_sources
        out = control_music_sources("department qa")
        assert "music_sources department qa" in out

    def test_main_standalone(self, capsys):
        from nomorals.music_sources import department as d
        assert d.main(["qa"]) == 0
        assert json.loads(capsys.readouterr().out)["ok"] is True


class TestMusicBugs:
    def test_ghanamusic_row_present_honest(self):
        from nomorals.music_sources.registry import by_id
        row = by_id("ghanamusic")
        assert row is not None
        assert row.source_class == "open" and row.bot_wall is True
        assert "NOT wired into the /play chain" in row.notes

    def test_registry_search_and_index(self):
        from nomorals.music_sources.registry import (
            by_id, registry_integrity, search_sources)
        assert registry_integrity()["ok"] is True
        assert by_id("musicbrainz") is not None
        hits = search_sources("musicbrainz")
        assert hits and hits[0].id == "musicbrainz"
        assert all(h.licence for h in hits)

    def test_download_attempted_and_empty(self):
        from nomorals.music_sources.downloader import download
        from nomorals.music_sources.registry import all_sources
        row = next(s for s in all_sources()
                   if s.source_class == "open")
        def boom(src, q):
            raise RuntimeError("dead")
        failed = download(row, query="x", fetch_fn=boom)
        assert failed.attempted is True and not failed.downloaded
        empty = download(row, query="x", fetch_fn=lambda s, q: b"")
        assert empty.attempted is True and not empty.downloaded
        ok = download(row, query="x",
                      fetch_fn=lambda s, q: {"path": "/tmp/x"})
        assert ok.attempted is True and ok.downloaded is True
        plan = download(row, query="x")
        assert plan.attempted is False and not plan.downloaded

    def test_focus_refresh_never_raises(self, tmp_path):
        from nomorals.music_sources.focus_mixes import (
            FocusMixStore, refresh_from_series)
        store = FocusMixStore(path=tmp_path / "mixes.json")
        def boom(url):
            raise RuntimeError("feed exploded")
        out = refresh_from_series(store, fetcher=boom)
        assert out["added"] == 0 and "feed exploded" in out["error"]

    def test_radio_store_batch_and_dedup(self, tmp_path):
        from nomorals.music_sources.radio import (
            Station, StationStore)
        store = StationStore(tmp_path / "radio.json")
        base = store.count()
        def station(i):
            return Station(id=f"s{i}", name=f"S{i}", city="Lagos",
                           country="Nigeria", country_code="NG", lat=6.5, lon=3.3,
                           stream_url=f"https://example.invalid/{i}")
        assert store.add_many([station(1), station(2),
                               station(1)]) == 2
        assert store.count() == base + 2
        assert store.add(station(1)) is False


class TestMusicParallel:
    def test_probe_all_parallel_beats_serial(self):
        from nomorals.music_sources.department import synthetic_ping
        from nomorals.music_sources.health import HealthProber
        from nomorals.music_sources.registry import all_sources
        _warm_lanes()
        sources = all_sources()[:16]
        ping = synthetic_ping(latency_s=0.04)
        serial = HealthProber(ping_fn=ping)
        started = time.perf_counter()
        for source in sources:
            serial.probe(source, force=True)
        serial_s = time.perf_counter() - started
        lane = HealthProber(ping_fn=ping)
        started = time.perf_counter()
        rows = lane.probe_all(sources, force=True, workers=8)
        lane_s = time.perf_counter() - started
        assert [r.source_id for r in rows] == [s.id for s in sources]
        assert all(r.status == "up" for r in rows)
        assert lane_s < serial_s / 2, (serial_s, lane_s)

    def test_enrich_batch_and_hop_parallel(self):
        from nomorals.music_sources.department import (
            synthetic_enrichment_chain)
        chain = synthetic_enrichment_chain(latency_s=0.01)
        items = [f"i{i}" for i in range(12)]
        started = time.perf_counter()
        for item in items:
            chain.resolve(item)
        serial_s = time.perf_counter() - started
        started = time.perf_counter()
        rows = chain.resolve_batch(items, workers=8)
        lane_s = time.perf_counter() - started
        assert all(r.musicbrainz_id == "mb-synthetic" for r in rows)
        assert rows[0].steps[0]["step"] == "fingerprint"
        assert lane_s < serial_s / 2, (serial_s, lane_s)

    def test_radio_check_all_parallel(self, tmp_path):
        from nomorals.music_sources.radio import (
            StationStore, check_all)
        store = StationStore(tmp_path / "radio.json")
        def read(url):
            time.sleep(0.02)
            return (200, "audio/mpeg", 1024, 0.02)
        started = time.perf_counter()
        out = check_all(store, read_fn=read, workers=8)
        lane_s = time.perf_counter() - started
        assert out["up"] == store.count() and out["down"] == 0
        # Serial would cost count*20ms; lanes must beat half.
        assert lane_s < store.count() * 0.02 / 2

    def test_download_many_and_play_many(self):
        from nomorals.music_sources.downloader import download_many
        from nomorals.music_sources.play import play_many
        from nomorals.music_sources.registry import all_sources
        rows = [s for s in all_sources()
                if s.source_class == "open"][:8]
        def fetch(src, q):
            time.sleep(0.02)
            return {"path": f"/tmp/{src.id}"}
        started = time.perf_counter()
        out = download_many([(s, "q") for s in rows],
                            fetch_fn=fetch, workers=8)
        assert time.perf_counter() - started < 8 * 0.02 / 2
        assert all(r.downloaded for r in out)
        played = play_many(
            ["a", "b", "c"],
            search_fn=lambda q: [{"source_id": rows[0].id}],
            download_fn=lambda s, q: download_many(
                [(s, q)], fetch_fn=fetch)[0])
        assert [p.status for p in played] == ["ready"] * 3

    def test_speed_proof_numbers(self):
        from nomorals.music_sources import department as d
        proof = d.speed_proof(16, workers=8)
        assert proof["ok"] is True
        assert proof["probe_lane_s"] < proof["probe_serial_s"]
        assert proof["enrich_lane_s"] < proof["enrich_serial_s"]
        assert proof["owner_wait_s_under_saturation"] < 0.3

    def test_learning_true_labels_on_real_paths(self):
        from nomorals.music_sources.downloader import download
        from nomorals.music_sources.health import HealthProber
        from nomorals.music_sources.registry import all_sources
        before = _counts("music_sources")
        row = next(s for s in all_sources()
                   if s.source_class == "open")
        download(row, query="x",
                 fetch_fn=lambda s, q: {"path": "/tmp/x"})
        def boom(src, q):
            raise RuntimeError("dead backend")
        download(row, query="x", fetch_fn=boom)
        download(row, query="x")  # plan only -> pending
        HealthProber().probe(row, force=True)  # unwired -> pending
        after = _counts("music_sources")
        assert _delta(before, after, "success") >= 1
        assert _delta(before, after, "errored") >= 1
        assert _delta(before, after, "pending") >= 2


# ------------------------------------------------------------ impossible

class TestImpossibleDepartment:
    def test_org_chart_covers_every_module_and_capability(self):
        from nomorals.impossible import department as d
        reg = d.specialist_registry()
        assert reg["unowned_capabilities"] == []
        assert reg["uncovered_modules"] == []

    def test_capability_invariant_and_health(self):
        from nomorals.impossible import department as d
        assert d.capability_matrix()[
            "capability_invariant_holds"] is True
        assert d.health()["ok"] is True
        assert d.qa_self_check()["ok"] is True
        census = d.census()
        assert census["digestion_sources"] == 24
        assert census["access"]["free"] == 14

    def test_tool_surface_and_chat(self):
        from nomorals.impossible.chat import control_impossible
        from nomorals.tools.impossible_department import register
        tools = {}

        class Reg:
            def register(self, name, **kw):
                def deco(fn):
                    tools[name] = fn
                    return fn
                return deco

        register(Reg())
        fn = tools["impossible_department"]
        assert fn("health")["ok"] is True
        assert fn("qa")["ok"] is True
        assert fn("bogus")["ok"] is False
        assert "department qa" in control_impossible(
            "/impossible department qa")

    def test_main_standalone(self, capsys):
        from nomorals.impossible import department as d
        assert d.main(["qa"]) == 0
        assert json.loads(capsys.readouterr().out)["ok"] is True


def _imp(tmp_path, name=""):
    from nomorals.impossible.core import ImpossibleMadePossible
    return ImpossibleMadePossible(
        ledger_path=str(tmp_path / f"ledger{name}.json"),
        queue_path=str(tmp_path / f"queue{name}.json"),
        spec_dir=str(tmp_path / f"specs{name}"))


class TestImpossibleBugs:
    def test_software_claim_attempted_as_software(self, tmp_path):
        imp = _imp(tmp_path)
        dossier = imp.submit(
            "a software tool that schedules focus sessions "
            "for a small team", domain="software")
        attempt = imp.attempt(dossier["claim_id"])
        assert attempt["kind"] == "software"
        assert "build_brief" in attempt

    def test_digest_dormancy_persists_and_goes_cold(self, tmp_path):
        from nomorals.impossible.digest import digest_tick
        imp = _imp(tmp_path)
        dossier = imp.submit(
            "a cooler that keeps drinks cold for 48 hours "
            "without power")
        for _ in range(3):
            digest_tick(queue=imp.queue, ledger=imp.ledger,
                        max_problems=1, standing_topics=[],
                        prior_art_fn=lambda q: {
                            "results": {}, "summary": "stub"})
        item = imp.queue.get(dossier["claim_id"])
        assert item["cycles_no_delta"] >= 3
        assert item["status"] == "cold"

    def test_queue_dedup_and_ambiguous_prefix(self, tmp_path):
        imp = _imp(tmp_path)
        first = imp.queue.enqueue("abcdef111111", "p1")
        again = imp.queue.enqueue("abcdef111111", "p1")
        assert first["claim_id"] == again["claim_id"]
        assert len(imp.queue.queue()) == 1
        imp.queue.enqueue("abcdef222222", "p2")
        assert imp.queue.get("abcdef") is None  # ambiguous
        assert imp.queue.get("abcdef1")["problem"] == "p1"

    def test_corrupt_ledger_quarantined_not_emptied(self, tmp_path):
        from nomorals.impossible.ledger import HonestyLedger
        path = tmp_path / "ledger.json"
        path.write_text("{corrupt", encoding="utf-8")
        ledger = HonestyLedger(path)
        assert ledger.list() == []
        quarantined = list(tmp_path.glob("ledger.json.corrupt-*"))
        assert quarantined
        assert quarantined[0].read_text() == "{corrupt"

    def test_spec_path_traversal_blocked(self, tmp_path):
        imp = _imp(tmp_path)
        imp.queue.enqueue("../../evil", "a hardware problem "
                          "that needs a spec")
        result = imp.queue.attempt(
            "../../evil",
            {"domain": "hardware", "hypothesis": {},
             "formulation": {}, "gate": {}, "reframed": {}})
        assert result["ok"] is True
        assert str(tmp_path) in result["spec_file"]
        assert ".." not in result["spec_file"].split("/")[-1]


class TestImpossibleParallel:
    def test_prior_art_parallel_beats_serial(self):
        from nomorals.impossible.department import synthetic_searchers
        from nomorals.impossible.prior_art import prior_art
        _warm_lanes()
        searchers = synthetic_searchers(latency_s=0.04)
        started = time.perf_counter()
        for fn in searchers.values():
            fn("q", 3)
        serial_s = time.perf_counter() - started
        started = time.perf_counter()
        out = prior_art("q", searchers=searchers, workers=8)
        lane_s = time.perf_counter() - started
        assert list(out["results"]) == list(searchers)
        assert lane_s < serial_s / 2, (serial_s, lane_s)

    def test_prior_art_one_dead_source_isolated(self):
        from nomorals.impossible.department import synthetic_searchers
        from nomorals.impossible.prior_art import prior_art
        searchers = synthetic_searchers()
        def boom(query, limit=3):
            raise RuntimeError("endpoint dead")
        searchers["arxiv"] = boom
        out = prior_art("q", searchers=searchers, workers=8)
        assert out["results"]["arxiv"][0]["status"] == "unavailable"
        assert out["results"]["openalex"][0]["status"] == "found"

    def test_digest_sources_parallel(self):
        from nomorals.impossible.department import synthetic_fetch
        from nomorals.impossible.sources import (
            digest_sources, free_sources)
        _warm_lanes()
        fetch = synthetic_fetch(latency_s=0.04)
        keys = [r["key"] for r in free_sources()]
        started = time.perf_counter()
        for key in keys:
            fetch(key, "q", 2)
        serial_s = time.perf_counter() - started
        started = time.perf_counter()
        out = digest_sources("q", fetch_fn=fetch, workers=8)
        lane_s = time.perf_counter() - started
        assert out["sources_read"] == sorted(keys)
        assert lane_s < serial_s / 2, (serial_s, lane_s)

    def test_digest_tick_parallel_problems(self, tmp_path):
        from nomorals.impossible.digest import digest_tick
        imp = _imp(tmp_path)
        for problem in (
                "a cooler that keeps drinks cold for 48 hours "
                "without power",
                "a cheap roof that lasts 20 years in Lagos "
                "humidity",
                "a house in Lagos that stays cool without "
                "grid power",
                "a bicycle that carries 100kg of market goods"):
            imp.submit(problem)
        def slow_art(q):
            time.sleep(0.05)
            return {"results": {"x": [{"status": "found"}]},
                    "summary": "hit"}
        started = time.perf_counter()
        out = digest_tick(queue=imp.queue, ledger=imp.ledger,
                          max_problems=4, standing_topics=[],
                          prior_art_fn=slow_art, workers=8)
        elapsed = time.perf_counter() - started
        assert out["problems_checked"] == 4
        assert len(out["problems_moved"]) == 4
        assert elapsed < 4 * 0.05 / 2, elapsed

    def test_submit_many_parallel_no_lost_claims(self, tmp_path):
        imp = _imp(tmp_path)
        problems = [
            "a cooler that keeps drinks cold for 48 hours "
            "without power",
            "a cheap roof that lasts 20 years in Lagos humidity",
            "a house in Lagos that stays cool without grid power",
            "a bicycle that carries 100kg of market goods",
            "a water filter that cleans river water for a village",
            "a solar lamp that charges in one hour of sunlight",
        ]
        out = imp.submit_many(problems, workers=8)
        assert all(row.get("claim_id") for row in out)
        assert len(imp.ledger.list()) == len(problems)
        assert len(imp.queue.queue()) == len(problems)

    def test_cross_query_parallel_sides(self):
        from nomorals.impossible.bridges import cross_query
        class Corpus:
            def ask(self, problem):
                time.sleep(0.05)
                class Answer:
                    passages = []
                return Answer()
        started = time.perf_counter()
        out = cross_query(
            "what is the meaning of consciousness and this story?",
            wisdom=Corpus())
        assert time.perf_counter() - started < 0.5
        assert "wisdomkeeper" in out and "impossible" in out

    def test_speed_proof_numbers(self):
        from nomorals.impossible import department as d
        proof = d.speed_proof(workers=8)
        assert proof["ok"] is True
        assert proof["prior_art_lane_s"] < proof["prior_art_serial_s"]
        assert proof["digestion_lane_s"] < proof["digestion_serial_s"]
        assert proof["owner_wait_s_under_saturation"] < 0.3

    def test_learning_true_labels_on_real_paths(self, tmp_path):
        from nomorals.impossible.department import synthetic_searchers
        from nomorals.impossible.prior_art import prior_art
        before = _counts("impossible")
        prior_art("q", searchers=synthetic_searchers(), workers=8)
        dead = {name: (lambda q, limit=3: [
            {"source": name, "status": "unavailable"}])
            for name in synthetic_searchers()}
        prior_art("q", searchers=dead, workers=8)
        imp = _imp(tmp_path)
        imp.submit("make it better")  # clarification -> pending
        after = _counts("impossible")
        assert _delta(before, after, "success") >= 1
        assert _delta(before, after, "errored") >= 1
        assert _delta(before, after, "pending") >= 1


def test_both_departments_self_test():
    from nomorals.impossible import department as imp_dept
    from nomorals.music_sources import department as music_dept
    assert music_dept.self_test()["ok"] is True
    assert imp_dept.self_test()["ok"] is True
