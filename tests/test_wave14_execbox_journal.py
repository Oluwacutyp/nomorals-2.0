"""Wave-14 execbox artifacts: run journal, replay, languages QA."""

from __future__ import annotations

from types import SimpleNamespace

import nomorals.execbox.languages as languages
from nomorals.execbox import CodeRunner
from nomorals.execbox.evidence import journal
from nomorals.execbox.evidence.journal import (
    RunJournal,
    aggregate_runs,
    code_hash,
    replay_spec,
)
from nomorals.execbox.languages import (
    detect_language,
    normalize_language,
    probe_languages,
)


def test_languages_module_directly():
    assert normalize_language("py") == "python"
    assert normalize_language("C++") == "cpp"
    assert detect_language("", "main.rs") == "rust"
    assert detect_language("#!/usr/bin/env -S ruby -w\nx=1") == "ruby"
    probed = probe_languages()
    assert len(probed) >= 30
    assert probed["python"].available
    assert languages.LANGUAGE_SPECS
    assert "py" in languages.ALIASES or \
        "py" in probed["python"].aliases


def test_journal_append_aggregate_replay(tmp_path):
    log = RunJournal(tmp_path / "runs.jsonl")
    log.append_result(
        {"language": "python", "ok": True, "exit_code": 0,
         "wall_s": 0.2, "backend": "rlimit", "files": ["out.txt"]},
        code="print(1)", timeout=5.0)
    log.append_result(
        {"language": "bash", "ok": False, "exit_code": 1,
         "timed_out": True, "wall_s": 5.0, "backend": "rlimit"},
        code="sleep 99")
    agg = log.aggregate()
    assert agg["total"] == 2 and agg["ok"] == 1
    assert agg["timeouts"] == 1 and agg["success_rate"] == 0.5
    assert agg["by_language"]["python"]["success_rate"] == 1.0
    record = log.last(1)[0]
    spec = replay_spec(record)
    assert not spec["replayable"]  # hash only by default
    assert spec["code_hash"] == code_hash("sleep 99")
    assert "sleep 99" not in (tmp_path / "runs.jsonl").read_text()
    assert aggregate_runs([])["total"] == 0
    assert journal.JOURNAL_SCHEMA == 1


def test_journal_store_code_rotation_recovery(tmp_path):
    log = RunJournal(tmp_path / "runs.jsonl", max_bytes=600,
                     keep=2, store_code=True)
    for n in range(20):
        log.append_result(
            {"language": "python", "ok": True, "exit_code": 0,
             "wall_s": 0.01, "backend": "rlimit"},
            code=f"print({n})")
    assert log.rotations >= 1
    assert replay_spec(log.last(1)[0])["replayable"]
    with log.path.open("a", encoding="utf-8") as handle:
        handle.write("{corrupt\n")
    agg = log.aggregate()
    assert agg["total"] >= 1
    assert any("corrupt" in item for item in agg["recovery"])


def test_runner_attached_journal_records_real_run(tmp_path):
    box = CodeRunner(SimpleNamespace(router=None))
    log = box.attach_journal(RunJournal(tmp_path / "runs.jsonl"))
    result = box.run("print(40 + 2)", lang="python")
    assert result["ok"] and result["stdout"].strip() == "42"
    agg = log.aggregate()
    assert agg["total"] == 1 and agg["ok"] == 1
    assert agg["by_language"]["python"]["runs"] == 1
