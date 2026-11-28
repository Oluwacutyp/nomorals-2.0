"""Audit L9 (V13): a partial survey must never emit dead_module.

The arena survey's importer graph is built only from the files the
read+parse pass actually covered. On a partial run (deadline break,
unreadable file) a module whose only importers sit in the uncovered
tail looks dead — a false positive that ranks at 100 and files first
as "Delete {path} from the tree". The gate:

* survey.py: dead_module findings are emitted only when the survey
  covered the whole tree (surveyed == total, i.e. not partial).
  Local findings — stub, silent_swallow, unwired_tool — keep flowing
  on partial runs; they are measured per file, not from the graph.
* loop.py: the tick drops dead_module findings from a partial survey
  before ranking/filing, so a stale or hand-built partial result can
  never file a delete ticket either. The run record says how many
  were suppressed.

Warm-cache hydration counts toward surveyed (cached files are
covered), so a warm survey that completes the graph still emits
dead_module findings.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.storage.db import Database


def _db():
    db = Database(":memory:")
    db.migrate()
    return db


def _ctx(db=None, proactive=True, home=None):
    db = db or _db()
    partner = SimpleNamespace(proactive_enabled=proactive, quiet_start=22,
                              quiet_end=8)
    settings = SimpleNamespace(partner=partner, home=home)
    return SimpleNamespace(db=db, settings=settings)


def _enable_research(ctx):
    from nomorals.agents.features import FeatureRegistry

    FeatureRegistry(ctx.db).set("research", True)


def _write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _kinds(findings):
    return sorted({f["kind"] for f in findings})


class PartialSurveyTests(unittest.TestCase):
    """Emission gate in survey.py."""

    def _root(self, tmp):
        # dead.py is imported ONLY by broken.py, through a relative
        # import (no "nomorals.pkg_a.dead" string anywhere in
        # broken.py's text, so the dotted-ref scan cannot save it).
        # broken.py fails to parse, so the read+parse pass never
        # contributes its import to the graph — on the old code
        # dead.py looks dead; the survey is partial by construction.
        root = Path(tmp) / "repo"
        _write(root, "nomorals/pkg_a/__init__.py",
               "from nomorals.pkg_a.caller import go\n")
        _write(root, "nomorals/pkg_a/live.py",
               "VALUE = 1\n\n\ndef used():\n    return VALUE\n")
        _write(root, "nomorals/pkg_a/dead.py",
               "VALUE = 2\n\n\ndef never_called():\n    return VALUE\n")
        _write(root, "nomorals/pkg_a/caller.py",
               "from nomorals.pkg_a.live import used\n\n\n"
               "def go():\n    return used()\n")
        _write(root, "nomorals/pkg_a/broken.py",
               "from .dead import never_called\n\n\n"
               "def go():\n    return never_called()\n\n\n"
               "def broken(:\n")
        _write(root, "nomorals/pkg_a/stubbed.py",
               "def not_done_yet():\n"
               "    raise NotImplementedError(\"later\")\n")
        _write(root, "nomorals/pkg_a/noisy.py",
               "def a():\n"
               "    try:\n        risky()\n    except Exception:\n        pass\n\n\n"
               "def b():\n"
               "    try:\n        risky()\n    except Exception:\n        pass\n\n\n"
               "def c():\n"
               "    try:\n        risky()\n    except Exception:\n        pass\n")
        return root

    def test_partial_survey_emits_no_dead_module_but_keeps_locals(self):
        from nomorals.agents.arena_researcher.survey import survey_repo

        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(tmp)
            findings = survey_repo(root)
        self.assertTrue(findings.partial, findings)
        self.assertLess(findings.surveyed_files, findings.total_files)
        dead = [f for f in findings if f["kind"] == "dead_module"]
        self.assertEqual(dead, [])
        # Local findings are per-file, not from the graph: they keep
        # flowing on a partial run.
        self.assertIn("stub", _kinds(findings))
        self.assertIn("silent_swallow", _kinds(findings))

    def test_full_survey_still_emits_dead_module(self):
        from nomorals.agents.arena_researcher.survey import survey_repo

        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(tmp)
            # Repair the importer: the survey completes, the graph is
            # whole — and dead.py is now genuinely imported, so use
            # a module nobody imports at all instead.
            _write(root, "nomorals/pkg_a/broken.py",
                   "from .dead import never_called\n\n\n"
                   "def go():\n    return never_called()\n")
            _write(root, "nomorals/pkg_a/orphan.py",
                   "VALUE = 9\n")
            findings = survey_repo(root)
        self.assertFalse(findings.partial, findings)
        self.assertEqual(findings.surveyed_files, findings.total_files)
        dead = [f["path"] for f in findings if f["kind"] == "dead_module"]
        # The genuinely unimported module is still emitted; the one
        # broken.py now imports is not.
        self.assertIn("nomorals/pkg_a/orphan.py", dead)
        self.assertNotIn("nomorals/pkg_a/dead.py", dead)

    def test_deadline_break_emits_no_dead_module(self):
        # Deterministic deadline break: monotonic() returns 0.0 for
        # the first three calls (started + two loop checks) and then
        # jumps past the deadline, so the pass stops after two files.
        # Sorted order is __init__.py, aaa.py, zzz.py — aaa.py is
        # covered, its only importer (zzz.py) is not.
        from nomorals.agents.arena_researcher.survey import survey_repo

        calls = {"n": 0}

        def fake_monotonic():
            calls["n"] += 1
            return 0.0 if calls["n"] <= 3 else 1000.0

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            _write(root, "nomorals/pkg_b/__init__.py", "")
            _write(root, "nomorals/pkg_b/aaa.py", "VALUE = 1\n")
            _write(root, "nomorals/pkg_b/zzz.py",
                   "from nomorals.pkg_b.aaa import VALUE\n\n\n"
                   "def go():\n    return VALUE\n")
            with mock.patch("time.monotonic", fake_monotonic):
                findings = survey_repo(root, deadline_s=120)
        self.assertTrue(findings.partial, findings)
        self.assertEqual(findings.surveyed_files, 2)
        self.assertEqual(findings.total_files, 3)
        dead = [f for f in findings if f["kind"] == "dead_module"]
        self.assertEqual(dead, [])

    def test_warm_cache_completes_graph_and_dead_module_flows(self):
        from nomorals.agents.arena_researcher.survey import survey_repo

        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(tmp)
            _write(root, "nomorals/pkg_a/broken.py",
                   "from .dead import never_called\n\n\n"
                   "def go():\n    return never_called()\n")
            _write(root, "nomorals/pkg_a/orphan.py",
                   "VALUE = 9\n")
            cache = Path(tmp) / "arena_survey_cache.json"
            first = survey_repo(root, cache_path=cache)
            self.assertFalse(first.partial, first)
            # Second run: every file is a cache hit, nothing is
            # re-parsed — but cached files still count as surveyed,
            # so the graph is complete and dead_module still flows.
            second = survey_repo(root, cache_path=cache)
        self.assertFalse(second.partial, second)
        self.assertEqual(second.surveyed_files, second.total_files)
        dead = [f["path"] for f in second if f["kind"] == "dead_module"]
        self.assertIn("nomorals/pkg_a/orphan.py", dead)
        self.assertNotIn("nomorals/pkg_a/dead.py", dead)


class TickGateTests(unittest.TestCase):
    """Consumer defense in loop.py: never file a dead_module ticket
    from a partial survey, even if one arrives."""

    def _dead_finding(self):
        return {
            "kind": "dead_module",
            "path": "nomorals/agents/research_loop.py",
            "line": 82, "organ": "agents",
            "evidence": ("zero production importers in nomorals/ and "
                         "zero dotted-name references in nomorals/"),
            "id": "ar-l9-dead",
        }

    def _stub_finding(self):
        return {
            "kind": "stub",
            "path": "nomorals/agents/research_loop.py",
            "line": 90, "organ": "agents",
            "evidence": "function f has no implementation "
                        "(raises NotImplementedError or empty body)",
            "id": "ar-l9-stub",
        }

    def _partial_findings(self):
        from nomorals.agents.arena_researcher.survey import SurveyFindings

        return SurveyFindings(
            [self._dead_finding(), self._stub_finding()],
            partial=True, surveyed_files=1, total_files=3)

    def _tick(self, ctx, findings):
        from nomorals.agents.arena_researcher import ArenaResearcher

        with mock.patch(
                "nomorals.agents.research_loop._in_quiet_hours_now",
                return_value=False), \
            mock.patch(
                "nomorals.agents.arena_researcher.loop.survey_repo",
                return_value=findings), \
            mock.patch(
                "nomorals.agents.research_digest.ResearchPipeline.run",
                return_value={"claims": [], "tickets": []}), \
            mock.patch(
                "nomorals.agents.notifier.Notifier.publish",
                lambda self, kind, title="", body="", **kw:
                    {"delivered": True}):
            return ArenaResearcher(ctx).tick()

    def test_tick_drops_dead_module_from_partial_but_files_stub(self):
        from nomorals.agents.upgrade_queue import UpgradeQueue

        ctx = _ctx()
        _enable_research(ctx)
        out = self._tick(ctx, self._partial_findings())
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["survey_partial"], out)
        self.assertEqual(out.get("dead_module_suppressed"), 1, out)
        self.assertEqual(out["findings_count"], 1, out)
        self.assertEqual(out["proposals_created"], 1, out)
        row = UpgradeQueue(ctx).get(out["proposal_ids"][0])
        self.assertEqual(row["source"], "arena_researcher")
        self.assertIn("ar-l9-stub", row.get("claim_ids") or [])
        self.assertNotIn("ar-l9-dead", row.get("claim_ids") or [])

    def test_tick_files_dead_module_from_full_survey(self):
        ctx = _ctx()
        _enable_research(ctx)
        # A plain list (no .partial attribute) is how the old tests
        # mock the survey — it must keep behaving as a full survey.
        out = self._tick(ctx, [self._dead_finding()])
        self.assertTrue(out["ok"], out)
        self.assertFalse(out["survey_partial"], out)
        self.assertEqual(out.get("dead_module_suppressed"), 0, out)
        self.assertEqual(out["proposals_created"], 1, out)


if __name__ == "__main__":
    unittest.main()
