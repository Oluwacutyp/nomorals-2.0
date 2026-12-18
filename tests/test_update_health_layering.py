"""Update health gate × layering baseline — the 2026-11-08 live bug.

The EC2 /update of fd6c871 passed disk, quiesce, snapshot, pull,
verify, and migrate, then ``health:_layering`` FAILED on exactly the
15 grandfathered layering violations and rolled the whole update
back.  The health check ran ``test_no_upward_imports`` raw — and that
test's ``KNOWN_VIOLATIONS`` had been emptied by T1.6 (2026-10-23)
while later waves re-introduced upward imports in agency/, anime/,
identity/, museum, music_sources/ and os/ that were never repaired
or re-grandfathered.  The owner's standing ruling (2026-10-25):
leave the grandfathered set; do not fix the violations.

The repair pinned here:

* the accepted baseline lives in exactly ONE place —
  ``tests/test_layering.py``'s ``KNOWN_VIOLATIONS`` — read by both
  the test suite and the update health gate (no duplicated lists);
* the health gate applies SUBSET semantics over that baseline:
  found ⊆ baseline passes (a repaired grandfathered violation must
  not fail an update), any violation NOT in the baseline fails and
  is named in the health detail.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
TESTS_DIR = str(REPO_ROOT / "tests")
if TESTS_DIR not in sys.path:
    sys.path.insert(0, TESTS_DIR)

import test_layering  # noqa: E402

#: The accepted grandfathered pairs at the fix's base (bf9afba):
#: 13 (importer, target) pairs producing 15 violation lines.
#: GROWN since bf9afba: ebaf90f2 grandfathered the 3
#: music_sources.live pairs (registry_bridge precedent — the live
#: registry-play collaborators wrap the media engine from the
#: shared layer) without updating this pin, so the live set is now
#: 16 pairs producing 18 violation lines.
#: RE-PINNED slice 144 (base b9ca7ae4): the live set is now 23 pairs
#: producing 36 violation lines on the rebased tree (the slice's 21
#: plus 2 main-side pairs: tools.power -> os.resources,
#: tools.system_profile -> system_profile).  Of the 16 pairs pinned above, 14
#: stopped violating in slices 109–141 — the imports still exist
#: but their layers were adjudicated so they are no longer upward
#: (agency.failures / identity.chat / museum_failures L1 -> core
#: L1; anime.present L4 -> tgbot_buttons / typography L4;
#: anime.transport L4 -> core.http L1; museum L5 ->
#: agents.apkforge.museum L5 / characters.store L4;
#: music_sources.live / registry_bridge L4 -> media.* L4 /
#: storage.kv L2) — debt closed, not grandfathered; and 19 pairs
#: joined the live set meanwhile (tgbot_buttons x3, benchmark,
#: exhibitor, artifacts, backup, music.search x3, music.download,
#: group_exchange, total_recall, tools.economy x6, mcp_client).
#: Only group_gangs -> join_codes and os.update -> verify_install
#: survive from the 1686b544 pin.  This pin tracks the LIVE set
#: (no KNOWN_VIOLATIONS entry added or removed here — D2
#: untouched); when the owner rules on D2 and L16 removes entries,
#: update this pin in the same change.  Per-pair live lines:
#: see docs/CAPS_SWEEP_SLICE144.md.
EXPECTED_BASELINE = frozenset({
    ("nomorals.agents.benchmark", "nomorals.cli"),
    ("nomorals.community.group_exchange", "nomorals.games.economy"),
    ("nomorals.community.group_gangs", "nomorals.games.join_codes"),
    ("nomorals.media.trendclip.exhibitor", "nomorals.museum"),
    ("nomorals.memory.total_recall", "nomorals.partner.chat_profile"),
    ("nomorals.music.download", "nomorals.connectors.spotify"),
    ("nomorals.music.search", "nomorals.connectors.soundcloud"),
    ("nomorals.music.search", "nomorals.connectors.spotify"),
    ("nomorals.music.search", "nomorals.connectors.wiring"),
    ("nomorals.os.update", "nomorals.os.verify_install"),
    ("nomorals.social.chat.tgbot_buttons", "nomorals.games.fairness"),
    ("nomorals.social.chat.tgbot_buttons", "nomorals.games.skills"),
    ("nomorals.social.chat.tgbot_buttons", "nomorals.games.titles"),
    ("nomorals.storage.artifacts", "nomorals.archives"),
    ("nomorals.storage.backup", "nomorals.archives"),
    ("nomorals.tools.economy", "nomorals.games.achievements"),
    ("nomorals.tools.economy", "nomorals.games.economy"),
    ("nomorals.tools.economy", "nomorals.games.gear"),
    ("nomorals.tools.economy", "nomorals.games.players"),
    ("nomorals.tools.economy", "nomorals.tools.games"),
    ("nomorals.tools.mcp_client", "nomorals.api.mcp_server"),
    ("nomorals.tools.power", "nomorals.os.resources"),
    ("nomorals.tools.system_profile", "nomorals.system_profile"),
})


def _health_layering():
    from nomorals.os.update import default_health_checks

    checks = default_health_checks(repo_dir=REPO_ROOT)
    return next(c for c in checks if c.__name__ == "_layering")


class TestBaselineIsOneSharedSet(unittest.TestCase):
    def test_baseline_pairs_are_the_accepted_set(self) -> None:
        self.assertEqual(test_layering.KNOWN_VIOLATIONS,
                         EXPECTED_BASELINE)

    def test_layering_test_method_green_on_real_tree(self) -> None:
        # The test suite reads the same baseline: with exactly the
        # grandfathered set present (and every pair still occurring),
        # test_no_upward_imports passes.  On the pristine base this
        # raises AssertionError with the 15 violations — the bug.
        case = test_layering.TestLayering("test_no_upward_imports")
        case.test_no_upward_imports()


class TestHealthLayeringSemantics(unittest.TestCase):
    def test_health_layering_green_on_real_tree(self) -> None:
        # THE reproduction pin: the health check over the tree as it
        # actually ships.  Pristine: False ("layering failed: Lists
        # differ: [the 15] != []") — the live failure.  Fixed: True.
        ok, detail = _health_layering()()
        self.assertTrue(ok, detail)
        self.assertIn("34 known grandfathered, 0 new", detail)

    def test_health_layering_names_a_new_violation(self) -> None:
        new = ["synthetic.py:9 (L0) imports nomorals.core (L1)"]
        canned = (new, [], {("nomorals.synthetic", "nomorals.core")},
                  {"nomorals.synthetic"})
        with mock.patch.object(test_layering, "scan_layering",
                               return_value=canned):
            ok, detail = _health_layering()()
        self.assertFalse(ok)
        self.assertIn("synthetic.py:9", detail)

    def test_health_layering_green_with_one_grandfathered_fixed(
            self) -> None:
        # Subset semantics: a baseline pair disappearing (a repair
        # landed) must NOT fail the update — the raw test's stale
        # ratchet is a suite concern, not a health verdict.
        known = [f"known.py:{i} (L0) imports nomorals.core (L1)"
                 for i in range(14)]
        seen = set(EXPECTED_BASELINE)
        seen.discard(("nomorals.os.update", "nomorals.os.verify_install"))
        canned = ([], known, seen,
                  {pair[0] for pair in EXPECTED_BASELINE})
        with mock.patch.object(test_layering, "scan_layering",
                               return_value=canned):
            ok, detail = _health_layering()()
        self.assertTrue(ok, detail)
        self.assertIn("14 known grandfathered, 0 new", detail)


if __name__ == "__main__":
    unittest.main()
