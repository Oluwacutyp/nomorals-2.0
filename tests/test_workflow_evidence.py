"""Workflow-evidence pin: trigger is not evidence.

Measurement (``.github/workflows/measurement.yml``) is the short
exact-head gate. Its push/pull_request path lists decide when it
runs; ``shared-measurement.yml`` decides what it actually proves.
Before this pin the two drifted silently: a duplicated path entry,
``shared-ci.yml`` and the ci-setup composite action absent from the
path lists (workflow changes there never triggered measurement),
and path-listed tests that triggered measurement without ever
running in it. A green measurement run therefore proved less than
its trigger implied.

Contract pinned here, parsed from the workflow files themselves
(no YAML dependency, garbage shapes raise, never count as empty):

* push and pull_request path lists are identical, with no
  duplicate entries;
* every workflow file and the ci-setup composite action is in the
  path lists, so a workflow-evidence change triggers measurement;
* every path-listed test file either runs in the shared
  measurement pytest list or is named in ``_TRIGGER_ONLY`` with a
  reason — silent trigger-without-evidence is refused;
* every shared-run pytest entry names a test file that exists.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
WORKFLOWS = REPO / ".github" / "workflows"

#: Path-listed tests that trigger measurement but do not run in it.
#: Each entry is a named, reviewed exemption, not silent drift: the
#: full CI suite runs these files on every push/PR; measurement is
#: the registry/capability gate and re-running them there would
#: spend its 15-minute budget without adding registry evidence.
#: Removing an exemption means adding the file to the shared run
#: list in the same ship.
_TRIGGER_ONLY = {
    "tests/test_gate_attribution.py": "gate-attribution workflow runs it",
    "tests/test_plain_word_brain_check.py": "ci full suite",
    "tests/test_plain_word_goal_execution.py": "ci full suite",
    "tests/test_plain_word_handler.py": "ci full suite",
    "tests/test_plain_word_handoff.py": "ci full suite",
    "tests/test_plain_word_learned_apply.py": "ci full suite",
    "tests/test_plain_word_learned_audit.py": "ci full suite",
    "tests/test_plain_word_learned_lifecycle.py": "ci full suite",
    "tests/test_plain_word_learned_persist.py": "ci full suite",
    "tests/test_plain_word_learned_recovery.py": "ci full suite",
    "tests/test_plain_word_learned_recovery_audit.py": "ci full suite",
    "tests/test_plain_word_learned_recovery_audit_watch.py": "ci full suite",
}


def _read(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    if not text.strip():
        raise AssertionError(f"{path}: empty workflow file")
    return text


def _path_lists(text: str) -> dict[str, list[str]]:
    """push/pull_request ``paths:`` entries from measurement.yml."""
    lists: dict[str, list[str]] = {}
    event = None
    in_paths = False
    for line in text.splitlines():
        stripped = line.strip()
        if line.startswith("  ") and not line.startswith("    "):
            event = stripped.rstrip(":") if stripped.endswith(":") else None
            in_paths = False
        elif stripped == "paths:" and event in ("push", "pull_request"):
            in_paths = True
            lists[event] = []
        elif in_paths and stripped.startswith("- "):
            entry = stripped[2:].strip().strip("'\"")
            if not entry or "/" not in entry:
                raise AssertionError(f"bad_input:path entry {entry!r}")
            lists[event].append(entry)
        elif in_paths and stripped:
            in_paths = False
    if set(lists) != {"push", "pull_request"} or not all(lists.values()):
        raise AssertionError(f"measurement path lists missing: {sorted(lists)}")
    return lists


def _shared_run_files(text: str) -> list[str]:
    match = re.search(r"pytest (.+?) -s --durations", text, re.S)
    if not match:
        raise AssertionError("shared-measurement pytest run not found")
    files = [entry.split("::")[0]
             for entry in re.findall(r"tests/[\w./:]+", match.group(1))]
    if not files:
        raise AssertionError("shared-measurement pytest run is empty")
    return files


class TestWorkflowEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lists = _path_lists(_read(WORKFLOWS / "measurement.yml"))
        cls.run_files = _shared_run_files(
            _read(WORKFLOWS / "shared-measurement.yml"))

    def test_push_and_pull_request_paths_identical_no_duplicates(self):
        for event, entries in self.lists.items():
            self.assertEqual(
                len(entries), len(set(entries)),
                f"{event} paths duplicate entries: "
                f"{sorted({e for e in entries if entries.count(e) > 1})}")
        self.assertEqual(set(self.lists["push"]),
                         set(self.lists["pull_request"]))

    def test_every_workflow_and_action_triggers_measurement(self):
        covered = set(self.lists["push"])
        expected = {f".github/workflows/{p.name}"
                    for p in WORKFLOWS.glob("*.yml")}
        expected.add(".github/actions/ci-setup/action.yml")
        self.assertEqual(expected - covered, set(),
                         "workflow files missing from measurement paths")

    def test_path_tests_run_or_named_trigger_only(self):
        path_tests = {e for e in self.lists["push"]
                      if e.startswith("tests/test_")}
        silent = path_tests - set(self.run_files) - set(_TRIGGER_ONLY)
        self.assertEqual(silent, set(),
                         "trigger-without-evidence tests unnamed")
        stale = set(_TRIGGER_ONLY) - path_tests
        self.assertEqual(stale, set(), "trigger-only exemptions stale")
        for reason in _TRIGGER_ONLY.values():
            self.assertTrue(reason.strip())

    def test_shared_run_entries_exist_on_disk(self):
        missing = [f for f in self.run_files if not (REPO / f).exists()]
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
