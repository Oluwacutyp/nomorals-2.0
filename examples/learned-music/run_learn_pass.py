"""Run the real universal learner over the slice-C research corpus.

Usage (from the worktree root)::

    python3 examples/learned-music/run_learn_pass.py

The researcher here is the corpus: live-web sources researched
2026-12-14 (see research-sources.json for the transport note —
the spine's keyless backends are unavailable in this cell, so
discovery used live browser.search and the text is transcribed
from those results). Everything downstream of the researcher is
the real pipeline: mechanical extraction, the music implement
hook, the verify function that actually renders / pings / grades,
and the unified registry. Skills land in ``learn-registry.db``
next to this script; the full report is written to
``learn-run-report.json``.

The lyric-form outcomes are additionally journaled into the
living-learning spine with ``record_action`` (the census's
taste-grading seam): a passing structural grade journals a
successful ``action:learn`` outcome, a failing one journals a
failed outcome. That is the grade that survives past the unit
test — the hourly living-learning pass picks it up from there.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent  # worktree root
sys.path.insert(0, str(ROOT))

# Importing the music organ registers "music" with the learner.
import nomorals.music  # noqa: F401,E402

from nomorals.cognition.living_learning import record_action  # noqa: E402
from nomorals.learning.learner import get_learner  # noqa: E402
from nomorals.learning.registry import LearnedRegistry  # noqa: E402
from nomorals.learning.research import Source  # noqa: E402

AREAS = [
    "TikTok phonk slowed reverb",
    "Audius music source",
    "Afrobeats lyric form",
]


def main() -> int:
    corpus = json.loads(
        (HERE / "research-sources.json").read_text(encoding="utf-8"))
    by_area = corpus["areas"]

    def corpus_researcher(area: str, *, max_sources: int = 0):
        srcs = []
        for raw in by_area.get(area, []):
            srcs.append(Source(
                url=raw["url"], title=raw["title"],
                text=raw["text"], snippet=raw["text"][:500]))
            if max_sources and len(srcs) >= int(max_sources):
                break
        return srcs

    db_path = HERE / "learn-registry.db"
    learner = get_learner(str(db_path), researcher=corpus_researcher)
    reports = {}
    for area in AREAS:
        report = learner.learn(area, module="music")
        reports[area] = report
        print(f"== {area}: researched={report['researched']} "
              f"extracted={report['extracted']} "
              f"learned={report['learned']} "
              f"rejected={report['rejected']}")
        for name in report["skills"]:
            print(f"   LEARNED  {name}")
        for refused in report["refused"]:
            print(f"   refused  {refused['name']}: "
                  f"{refused['reason'][:160]}")
    (HERE / "learn-run-report.json").write_text(
        json.dumps(reports, indent=1, ensure_ascii=False),
        encoding="utf-8")
    registry = LearnedRegistry(str(db_path))
    print("\nregistry skills (music):")
    for skill in registry.skills(module="music", limit=0):
        print(f"  [{skill['status']}] {skill['name']} "
              f"(area: {skill['capability_area']})")
        for src in skill["sources"]:
            print(f"      source: {src.get('url')}")
    # Lyric-form outcomes -> the living-learning spine. The grade
    # is structural; the journal is what the hourly pass grades
    # for taste over time (user outcomes, not a unit test).
    print("\nliving-learning journal (lyric form):")
    for skill in registry.skills(module="music", limit=0):
        impl = skill.get("implementation") or {}
        if impl.get("kind") != "lyric_form":
            continue
        ok = bool((skill.get("verification") or {}).get("ok"))
        journaled = record_action(
            str(db_path), kind="learn",
            name=f"afrobeats lyric form: {skill['name']}",
            success=ok, surface="music",
            detail=str((skill.get("verification") or {}).get(
                "evidence", ""))[:500])
        print(f"  journaled={journaled} success={ok} "
              f"{skill['name']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
