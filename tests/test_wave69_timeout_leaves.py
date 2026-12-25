"""Wave 69 timeout leaves: shard0-021 / shard4-012 root fixes.

Fake legs only — no real renders, no nested suites.  Pins:
NM_CPU_BUDGET caps profile.cpu_count (lane budget), comparison QA
measurements memoise per unchanged file, ffmpeg QA thread args
divide the budget across parallel lanes, and the infrastructure
meta-suite hands each nested suite a single CPU lane.
"""
from __future__ import annotations

import os
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def test_cpu_budget_caps_cpu_count(monkeypatch):
    from nomorals.core.profile import cpu_count

    monkeypatch.setenv("NM_CPU_BUDGET", "1")
    assert cpu_count() == 1
    monkeypatch.setenv("NM_CPU_BUDGET", "not-a-number")
    assert cpu_count() >= 1  # invalid budget never breaks sizing
    monkeypatch.delenv("NM_CPU_BUDGET")
    assert cpu_count() >= 1


def test_measure_memo_per_unchanged_file(tmp_path):
    from nomorals.media.videogen import comparison as cmp

    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"fake-render-v1")
    calls = {"n": 0}

    def compute():
        calls["n"] += 1
        return {"status": "pass", "n": calls["n"]}

    first = cmp._memo("wave69-probe", clip, (), compute)
    again = cmp._memo("wave69-probe", clip, (), compute)
    assert first == again == {"status": "pass", "n": 1}
    assert calls["n"] == 1
    # Caller mutation never poisons the memo.
    again["status"] = "mutated"
    assert cmp._memo("wave69-probe", clip, (),
                     compute)["status"] == "pass"
    # A re-rendered file (different size) is re-measured.
    clip.write_bytes(b"fake-render-v2-longer")
    assert cmp._memo("wave69-probe", clip, (), compute)["n"] == 2


def test_ffmpeg_thread_args_divide_budget(monkeypatch):
    from nomorals.media.videogen import comparison as cmp

    monkeypatch.setenv("NM_CPU_BUDGET", "1")
    cmp._PARALLEL_LOCAL.workers = 3
    try:
        assert cmp._ffmpeg_thread_args() == ["-threads", "1"]
    finally:
        cmp._PARALLEL_LOCAL.workers = 1
    assert cmp._ffmpeg_thread_args() == ["-threads", "1"]


def test_infrastructure_nested_suites_get_one_lane():
    text = (REPO / "tests/test_infrastructure.py").read_text("utf-8")
    assert '"NM_CPU_BUDGET": "1"' in text
    assert '"PYTHONDONTWRITEBYTECODE": "1"' in text
    assert "no:cacheprovider" in text
    # Weight marker still covers the nested def count.
    assert "# nm-suite-weight:" in text


def test_codevideo_weight_marker_present():
    text = (REPO / "tests/test_codevideo_comparison.py").read_text(
        "utf-8")
    assert "# nm-suite-weight:" in text
    assert os.path.isfile(
        REPO / "nomorals/media/videogen/comparison.py")
