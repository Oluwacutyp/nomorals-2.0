"""Run the real universal learner over the slice-B research corpus.

Usage (from the worktree root)::

    python3 examples/learned-video/run_learn_pass.py

The researcher here is the corpus: live-web sources researched
2026-12-14 (see research-sources.json for the transport note — the
spine's keyless backends are unavailable in this cell, so discovery
used live browser.search and the text is transcribed from those
results). Everything downstream of the researcher is the real
pipeline: mechanical extraction, the video implement hook, the
verify function that actually renders, and the unified registry.
Skills land in ``learn-registry.db`` next to this script; the full
report is written to ``learn-run-report.json``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent  # worktree root
sys.path.insert(0, str(ROOT))

# Importing the video organ registers "video" with the learner.
import nomorals.media.edit_engine  # noqa: F401,E402

from nomorals.learning.learner import get_learner  # noqa: E402
from nomorals.learning.registry import LearnedRegistry  # noqa: E402
from nomorals.learning.research import Source  # noqa: E402

AREAS = [
    "CapCut auto captions",
    "CapCut speed ramps",
    "TikTok green screen",
    "TikTok retro filters",
    "CapCut beat sync",
    "CapCut edit templates",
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
        report = learner.learn(area, module="video")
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
    print("\nregistry skills (video):")
    for skill in registry.skills(module="video", limit=0):
        print(f"  [{skill['status']}] {skill['name']} "
              f"(area: {skill['capability_area']})")
        for src in skill["sources"]:
            print(f"      source: {src.get('url')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
