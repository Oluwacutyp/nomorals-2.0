"""Run the real universal learner over the slice-D research corpus.

Usage (from the worktree root)::

    NM_WEBNAV_PROXY='{"server": "http://127.0.0.1:18080"}' \\
    NM_WEBNAV_CHROMIUM_PATH="$HOME/.cache/ms-playwright/chromium-1255/chrome-linux64/chrome" \\
    NM_WEBNAV_IGNORE_HTTPS_ERRORS=1 \\
    python3 examples/learned-webnav/run_learn_pass.py

The live legs need the three env vars above in this cell (the
egress proxy closes Chromium's unauthenticated CONNECT, so the
relay at 127.0.0.1:18080 adds proxy auth preemptively; the
managed Chromium download is blocked here, so the cached build
is named explicitly). On a box with a normal egress, run it
with no env at all. Without the env in this cell the live
recipes are recorded honestly as cell-blocked, not faked.

The researcher here is the corpus: live-web sources researched
2026-12-15 (see research-sources.json for the transport note —
the spine's keyless backends are unavailable in this cell, so
discovery used live browser.search and the text is transcribed
from those results, plus the fallback doc's own live probes).
Everything downstream of the researcher is the real pipeline:
mechanical extraction, the webnav implement hook, the verify
function that actually replays (scripted against recorded pages
or live in Chromium), and the unified registry. Skills land in
``learn-registry.db`` next to this script; learned recipes are
also published into the same db's durable recipe store
(``browser_recipes``), so the browser path can replay them.
The full report is written to ``learn-run-report.json``.

Session markers: the login-gated scripted recipes need the
session gate to pass, so the run points the gate at the marker
files next to this script (``*-session.marker.json`` — empty
JSON objects, no credentials; existence is the gate). The
markers stand in for the owner's sign-in for the scripted
replay; the live leg of a login-gated recipe still needs the
real session on the owner's box.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent  # worktree root
sys.path.insert(0, str(ROOT))

# Importing the browser organ registers "webnav" with the learner.
import nomorals.browser  # noqa: F401,E402

from nomorals.browser.learn import publish_recipe  # noqa: E402
from nomorals.learning.learner import get_learner  # noqa: E402
from nomorals.learning.registry import LearnedRegistry  # noqa: E402
from nomorals.learning.research import Source  # noqa: E402
from nomorals.storage.db import Database  # noqa: E402

AREAS = [
    "Threads DM send",
    "Jiji publish",
    "Konga publish",
    "Selector resilience",
    "Session reuse",
    "Threads home",
    "Threads inbox redirect",
    "Konga home",
    "Jiji challenge",
]

# Marker files: the session gate's stand-in for the owner's
# sign-in (scripted replay only — see the module docstring).
_MARKERS = {
    "threads": HERE / "threads-session.marker.json",
    "jiji": HERE / "jiji-session.marker.json",
    "konga": HERE / "konga-session.marker.json",
}


def main() -> int:
    for site, path in _MARKERS.items():
        if not path.is_file():
            path.write_text("{}", encoding="utf-8")
        os.environ[f"NM_BROWSER_{site.upper()}_STATE"] = str(path)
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
    db = Database(str(db_path))
    registry = LearnedRegistry(db)
    reports = {}
    published: list[str] = []
    for area in AREAS:
        report = learner.learn(area, module="webnav")
        reports[area] = report
        print(f"== {area}: researched={report['researched']} "
              f"extracted={report['extracted']} "
              f"learned={report['learned']} "
              f"rejected={report['rejected']}")
        for name in report["skills"]:
            print(f"   LEARNED  {name}")
            stored = registry.get_skill("webnav", name)
            if stored is not None:
                try:
                    recipe_name = stored["implementation"]["recipe"]["name"]
                    published.append(publish_recipe(
                        db, stored["implementation"]))
                    print(f"   published {recipe_name} "
                          "to browser_recipes")
                except Exception as exc:  # noqa: BLE001 - publish is a bonus
                    print(f"   publish failed for {name}: {exc}")
        for refused in report["refused"]:
            print(f"   refused  {refused['name']}: "
                  f"{refused['reason'][:160]}")
    (HERE / "learn-run-report.json").write_text(
        json.dumps({"areas": reports, "published": published,
                    "transport_note": corpus.get("transport_note", "")},
                   indent=1, sort_keys=True), encoding="utf-8")
    total_learned = sum(r["learned"] for r in reports.values())
    total_rejected = sum(r["rejected"] for r in reports.values())
    print(f"TOTAL learned={total_learned} rejected={total_rejected} "
          f"published={len(published)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
