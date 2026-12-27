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
* every shared-run pytest entry names a test file that exists;
* the trigger-only exemptions stay honest (Merlin PR968 condition):
  measurement never claims them as evidence, and the CI full suite
  they defer to is the unshrunk ``tests/`` population — shard list
  partitions ``0..shard-count-1`` exactly, collection is over all
  of ``tests``, the awk partition and shard-file execution are
  present, and no pytest line shrinks the population with
  ``-k``/``--ignore``/``--deselect`` — so gate/plain_word coverage
  cannot silently rot while this pin stays green.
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
                raise AssertionError("bad_input:path_entry")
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


_SHRINKING = (" -k ", " --ignore", " --deselect", " --ignore-glob")


def _ci_suite_contract(ci_text: str, shared_text: str) -> dict:
    """Exact full-suite coverage contract; garbage is bad_input, no echo."""
    shards_match = re.search(r'shards:\s*"\[([0-9, ]+)\]"', ci_text)
    count_match = re.search(r"shard-count:\s*(\d+)", ci_text)
    if not shards_match or not count_match:
        raise AssertionError("bad_input:ci_shards")
    try:
        shards = [int(x) for x in shards_match.group(1).split(",")]
        count = int(count_match.group(1))
    except ValueError:
        raise AssertionError("bad_input:ci_shards") from None
    if count < 1 or sorted(shards) != list(range(count)):
        raise AssertionError("bad_input:ci_shard_partition")
    required = (
        "python3 -m pytest tests --collect-only",
        "NR % n == s",
        "python3 -m pytest $(cat /tmp/shard_files.txt)",
    )
    missing = [marker for marker in required if marker not in shared_text]
    if missing:
        raise AssertionError("bad_input:ci_suite_population")
    shrinking = [line.strip() for line in shared_text.splitlines()
                 if "pytest" in line
                 and any(token in f" {line} " for token in _SHRINKING)]
    if shrinking:
        raise AssertionError("bad_input:ci_suite_shrinking")
    return {"shards": shards, "shard_count": count,
            "population": "tests", "shrinking": []}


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

    def test_trigger_only_never_measurement_evidence(self):
        # Trigger-only means exactly that: measurement must not claim
        # these files, and they must exist for CI to cover them.
        self.assertEqual(set(_TRIGGER_ONLY) & set(self.run_files), set())
        missing = [f for f in _TRIGGER_ONLY if not (REPO / f).exists()]
        self.assertEqual(missing, [])

    def test_ci_full_suite_covers_gate_and_plain_word_unshrunk(self):
        contract = _ci_suite_contract(
            _read(WORKFLOWS / "ci.yml"),
            _read(WORKFLOWS / "shared-ci.yml"))
        self.assertEqual(contract["population"], "tests")
        self.assertEqual(contract["shrinking"], [])
        self.assertEqual(sorted(contract["shards"]),
                         list(range(contract["shard_count"])))
        covered = [f for f in _TRIGGER_ONLY
                   if "plain_word" in f or "gate_attribution" in f]
        self.assertEqual(set(covered), set(_TRIGGER_ONLY))

    def test_ci_suite_contract_garbage_is_bad_input_no_echo(self):
        secret = "ghp_" + "x" * 20
        for ci_text, shared_text in (
                (f'shards: "[{secret}]" shard-count: 8', "x"),
                ('shards: "[0, 1]" shard-count: 8', "x"),
                ('shards: "[0]" shard-count: 1',
                 "python3 -m pytest tests --collect-only -k plain_word"),
        ):
            with self.assertRaises(AssertionError) as ctx:
                _ci_suite_contract(ci_text, shared_text)
            self.assertTrue(str(ctx.exception).startswith("bad_input:"))
            self.assertNotIn(secret, str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
