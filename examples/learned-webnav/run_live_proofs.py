"""Live proofs for the slice-D webnav recipes.

Usage (from the worktree root)::

    NM_WEBNAV_PROXY='{"server": "http://127.0.0.1:18080"}' \\
    NM_WEBNAV_CHROMIUM_PATH="$HOME/.cache/ms-playwright/chromium-1255/chrome-linux64/chrome" \\
    NM_WEBNAV_IGNORE_HTTPS_ERRORS=1 \\
    python3 examples/learned-webnav/run_live_proofs.py

Runs every ``live``-mode corpus recipe through the real
``CdpDriver`` + loop + read-back verifier and writes the
evidence to ``proofs.json``. The env vars above are this cell's
route to the web (see ``run_learn_pass.py``); on a box with a
normal egress, run it with no env at all.

Exit code: 0 when every recipe that this cell CAN reach passes
and every recipe it cannot reach is recorded as cell-blocked
(the Konga/Jiji legs — the egress proxy returns 403 for CONNECT
to those hosts). A live recipe that fails for a recipe reason
(not the cell) exits non-zero. Cell-blocked is an honest
rejection, not a pass: the recipe is NOT claimed learned here.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent  # worktree root
sys.path.insert(0, str(ROOT))

import nomorals.browser  # noqa: F401,E402

from nomorals.browser.learn import (  # noqa: E402
    corpus_recipe,
    corpus_recipe_names,
    verify_webnav_skill,
)

LIVE_NAMES = [n for n in corpus_recipe_names()
              if (corpus_recipe(n) or {}).get("mode") == "live"]


def main() -> int:
    proofs: dict[str, dict[str, object]] = {}
    bad = 0
    for name in LIVE_NAMES:
        impl = corpus_recipe(name)
        assert impl is not None
        t0 = time.time()
        result = verify_webnav_skill({"name": name,
                                      "implementation": impl})
        evidence = str(result.get("evidence") or "")
        cell_blocked = "unreachable from this cell" in evidence
        proofs[name] = {
            "ok": bool(result.get("ok")),
            "cell_blocked": cell_blocked,
            "seconds": round(time.time() - t0, 2),
            "evidence": evidence,
        }
        status = ("LEARNED-LIVE" if result["ok"] else
                  "CELL-BLOCKED" if cell_blocked else "FAILED")
        if status == "FAILED":
            bad += 1
        print(f"{status:13s} {name} ({proofs[name]['seconds']}s)")
        print(f"             {evidence[:300]}")
    (HERE / "proofs.json").write_text(
        json.dumps(proofs, indent=1, sort_keys=True), encoding="utf-8")
    live_ok = sum(1 for p in proofs.values() if p["ok"])
    blocked = sum(1 for p in proofs.values() if p["cell_blocked"])
    print(f"live ok={live_ok} cell-blocked={blocked} failed={bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
