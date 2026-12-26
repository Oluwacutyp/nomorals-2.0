"""Code-video comparison harness — ours vs Claude Code (slice A).

One test per comparison axis and per task wiring, per the comparison
census (``~/workspace/code-video-census/census-comparison.md`` §4–§5).

Modes are labelled in every headline: Claude Code is NOT installed
here, so nothing below asserts a head-to-head win — the harness is
tested in PUBLISHED-REFERENCE / SELF-ONLY mode, and the verdict rules
are tested with fabricated both-sides inputs. Fixtures are synthetic
(ffmpeg lavfi / PIL) and the tests say so.
"""
# nm-suite-weight: 420
# ^ Campaign weight (scripts/suite_shards.py): 39 defs but every
# task test renders real 1080x1920 video; as a bisect leaf it
# timed out at 258 s (shard4-chunk012, wave 67); wave 69
# measured 403 s isolated under campaign load after QA
# memoisation + qc parallel axes (was 696 s).  Weight is in
# measured-seconds units, like --durations-from weights, so the
# chunk budget scales to the renders instead of strangling them.

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from nomorals.media.videogen import comparison as cmp
from nomorals.media.videogen.comparison import (
    TASKS,
    apply_standard_tweak,
    contrast_ratio,
    decode_errors,
    fixture_manifest,
    generate_fixtures,
    git_history_recoverable,
    headline_label,
    inside_safe_area,
    list_tasks,
    measure_caption_sync,
    measure_frames_vary,
    measure_lighting,
    measure_loudness,
    measure_motion,
    measure_quality,
    measure_safe_area_contrast,
    median_s,
    overall_verdict,
    phash,
    phash_distance,
    probe_file,
    reference_row,
    reproducibility_manifest,
    rerender_determinism,
    run_comparison,
    run_task_ours,
    speed_verdict,
    sync_verdict,
    task_brief,
    task_verdict,
)

REPO = Path(__file__).resolve().parent.parent
FIXTURES = REPO / "nomorals/media/videogen/comparison_fixtures"

NEEDS_FFMPEG = pytest.mark.skipif(
    os.system("ffmpeg -hide_banner -version > /dev/null 2>&1") != 0,
    reason="ffmpeg not installed")
NEEDS_TESSERACT = pytest.mark.skipif(
    shutil.which("tesseract") is None,
    reason="tesseract not installed")
NO_TESSERACT = pytest.mark.skipif(
    shutil.which("tesseract") is not None,
    reason="tesseract is installed — the unmeasured branch cannot run")


# ── labels / references ───────────────────────────────────────────────

def test_headline_labels_exact():
    assert headline_label("HEAD-TO-HEAD", date="2026-12-14") == (
        "HEAD-TO-HEAD — same machine, same inputs, 2026-12-14")
    assert headline_label("PUBLISHED-REFERENCE", date="2026-12-14",
                          machine="this VM",
                          source="video-edit skill",
                          source_date="2026-12-14",
                          their_machine="not stated in source") == (
        "PUBLISHED-REFERENCE — ours measured 2026-12-14 on this VM; "
        "theirs as published in video-edit skill, 2026-12-14, on "
        "not stated in source")
    assert headline_label("SELF-ONLY") == (
        "SELF-ONLY — no Claude Code equivalent found")
    with pytest.raises(ValueError):
        headline_label("HEAD-TO-HEAD-PLUS")


def test_reference_row_compares_against_best_end():
    # R2 publishes 3–5 s per video-s; the best end is 3 s, never 5.
    row = reference_row("render_s_per_video_s", 0.28)
    assert row["theirs_range"] == [3.0, 5.0]
    assert row["theirs_best"] == 3.0
    assert row["ours_vs_best"] == round(0.28 / 3.0, 2)
    assert "PUBLISHED-REFERENCE" in row["label"]
    assert "claudecode.directory" in row["theirs_source"]


def test_missing_number_stays_not_published():
    # Never fill a missing Claude Code number by assumption (§5 rule 2).
    row = reference_row("caption_sync_median_ms", 42.0)
    assert row["theirs"] == "NOT PUBLISHED"
    assert "SELF-ONLY" in row["label"]
    row2 = reference_row("render_s_per_video_s", None,
                         ref_key="no-such-reference")
    assert row2["theirs"] == "NOT PUBLISHED"


def test_task_briefs_verbatim():
    assert task_brief("T1") == (
        "Make a lyric video for this song: lyrics appear on time with "
        "the singing, title card at the start, readable on a phone.")
    assert task_brief("T2") == (
        "Cut this talking-head take into a vertical short: remove "
        "silences and filler words, burn word-level captions (2–4 "
        "words on screen, current word highlighted), keep it inside "
        "the 9:16 safe area.")
    assert task_brief("T3") == (
        "Join these 3 clips with smooth transitions, cut them to the "
        "music beat, normalise loudness for social, add a title card.")
    assert task_brief("T4") == (
        "Make a 6-second product promo from this product photo: slow "
        "zoom, product name and price animate in, clean background, "
        "ends on the price.")
    assert task_brief("T5") == (
        "Take this clip and make the slowed + reverb version with a "
        "matching visual treatment: slowed motion, glow captions of "
        "the hook line, and a nightcore-speed variant of the same edit.")
    assert list_tasks() == ["T1", "T2", "T3", "T4", "T5"]
    with pytest.raises(ValueError):
        task_brief("T9")


def test_task_specs_and_gaps():
    for task_id in list_tasks():
        spec = TASKS[task_id]
        assert (spec["width"], spec["height"]) == (1080, 1920)
        assert spec["fps"] == 30
        assert spec["duration_s"] == 6.0
    assert TASKS["T1"]["needs_audio"] is True
    assert TASKS["T4"]["needs_audio"] is False
    # No GAP-OPEN task remains: the T3 beat-sync gap closed with
    # edit_engine.beat_cut (2026-12-15) — every task's gaps are [].
    for task_id in list_tasks():
        assert TASKS[task_id]["gaps"] == [], task_id


def test_protocol_constants():
    assert cmp.ITERATION_BUDGET == 3
    assert cmp.MEDIAN_RUNS == 3
    assert cmp.SPEED_WIN_FRACTION == 0.20
    assert cmp.CAPTION_SYNC_MEDIAN_MS == 150.0
    assert cmp.CAPTION_SYNC_MAX_MS == 400.0
    assert cmp.DURATION_TOLERANCE_S == 0.1
    assert cmp.LOUDNESS_TARGET_LUFS == -16.0
    assert cmp.LOUDNESS_TOLERANCE_LUFS == 1.0
    assert cmp.WCAG_AA_CONTRAST == 4.5


# ── fixtures ──────────────────────────────────────────────────────────

@NEEDS_FFMPEG
def test_generate_fixtures_are_synthetic(tmp_path):
    manifest = generate_fixtures(tmp_path)
    assert manifest["synthetic"] is True
    assert manifest["kind"] == "comparison_fixtures"
    assert "ffmpeg" in manifest
    names = sorted(manifest["files"])
    assert names == ["t2-talking-head-standin.mp4", "t2-words.json",
                     "t3-clip-a.mp4", "t3-clip-b.mp4", "t3-clip-c.mp4",
                     "t3-music.wav", "t3-title.json", "t4-product.png",
                     "t5-hook.json"]
    for name, info in manifest["files"].items():
        assert info["synthetic"] is True, name
        assert Path(info["path"]).is_file(), name
        assert len(info["sha256"]) == 64, name
    words = json.loads((tmp_path / "t2-words.json").read_text("utf-8"))
    assert len(words) == 14
    assert all(w["timing_source"] == "synthetic-fixture" for w in words)
    assert words[-1]["end"] <= 6.0  # timings fit inside the 6 s clip
    assert (tmp_path / "manifest.json").is_file()
    assert fixture_manifest(tmp_path)["synthetic"] is True
    with pytest.raises(FileNotFoundError):
        fixture_manifest(tmp_path / "nope")


@NEEDS_FFMPEG
def test_committed_fixtures_present():
    assert (FIXTURES / "manifest.json").is_file()
    manifest = fixture_manifest(FIXTURES)
    assert manifest["synthetic"] is True
    probe = probe_file(FIXTURES / "t2-talking-head-standin.mp4")
    assert (probe["width"], probe["height"]) == (1080, 1920)
    assert probe["fps"] == 30.0
    assert abs(probe["duration_s"] - 6.0) < 0.1
    assert probe["has_video"] and probe["has_audio"]
    from PIL import Image

    with Image.open(FIXTURES / "t4-product.png") as im:
        assert im.size == (1080, 1920)


# ── quality axis ──────────────────────────────────────────────────────

@NEEDS_FFMPEG
def test_probe_and_decode_on_fixture():
    probe = probe_file(FIXTURES / "t2-talking-head-standin.mp4")
    assert probe["bytes"] > 0
    dec = decode_errors(FIXTURES / "t2-talking-head-standin.mp4")
    assert dec["passed"] is True
    assert dec["error_count"] == 0
    assert dec["exit_code"] == 0


@NEEDS_FFMPEG
def test_phash_same_frame_zero_different_frames_positive():
    from nomorals.media.videogen.comparison import _grab_gray

    frame = _grab_gray(str(FIXTURES / "t2-talking-head-standin.mp4"), 3.0)
    assert frame is not None
    assert phash_distance(phash(frame), phash(frame)) == 0
    other = _grab_gray(str(FIXTURES / "t3-clip-b.mp4"), 1.0)
    assert other is not None
    assert phash_distance(phash(frame), phash(other)) > 0


@NEEDS_FFMPEG
def test_frames_vary_pass_on_moving_clip_fail_on_frozen(tmp_path):
    moving = measure_frames_vary(
        FIXTURES / "t2-talking-head-standin.mp4", duration_s=6.0)
    assert moving["status"] == "pass"
    assert all(d > 0 for d in moving["distances"])
    frozen = tmp_path / "frozen.mp4"
    rc = os.system(
        f"ffmpeg -hide_banner -y -v error -f lavfi -i "
        f"color=c=black:size=1080x1920:rate=30:duration=2 "
        f"-c:v libx264 -pix_fmt yuv420p {frozen}")
    assert rc == 0
    flat = measure_frames_vary(frozen, duration_s=2.0)
    assert flat["status"] == "fail"
    assert flat["distances"] == [0, 0]


@NEEDS_FFMPEG
def test_lighting_pass_on_bright_clip_fail_on_black(tmp_path):
    bright = measure_lighting(FIXTURES / "t2-talking-head-standin.mp4")
    assert bright["status"] == "pass"
    assert bright["crushed_black_frames"] == 0
    assert bright["blown_highlight_frames"] == 0
    black = tmp_path / "black.mp4"
    rc = os.system(
        f"ffmpeg -hide_banner -y -v error -f lavfi -i "
        f"color=c=black:size=1080x1920:rate=30:duration=2 "
        f"-c:v libx264 -pix_fmt yuv420p {black}")
    assert rc == 0
    dark = measure_lighting(black)
    assert dark["status"] == "fail"
    assert dark["crushed_black_frames"] == len(
        [s for s in dark["samples"] if s.get("measured")])
    white = tmp_path / "white.mp4"
    rc = os.system(
        f"ffmpeg -hide_banner -y -v error -f lavfi -i "
        f"color=c=white:size=1080x1920:rate=30:duration=2 "
        f"-c:v libx264 -pix_fmt yuv420p {white}")
    assert rc == 0
    assert measure_lighting(white)["status"] == "fail"


@NEEDS_FFMPEG
def test_lighting_dark_look_passes_when_content_is_visible():
    # Calibration pin: the committed fast lyric render is a dark neon
    # look (mean luma ~6, p1 = 1–7) — the literal p1 > 8 bar would fail
    # it, but the white lyric text is visible, so it is a look, not
    # crushed blacks. The deciding bar is the defect signature.
    result = measure_lighting(
        REPO / "nomorals/music/lyric_video/samples/fast.mp4")
    assert result["status"] == "pass"
    assert result["mean_luma"] < 16.0
    assert result["samples"][0]["p1"] <= 8.0  # literal bar would fail
    assert result["samples"][0]["max"] >= 128.0  # ...but text is visible


@NEEDS_FFMPEG
def test_motion_frozen_clip_has_duplicate_frames():
    from nomorals.media.videogen.comparison import _run_ffmpeg

    frozen = Path("/tmp/codevideo-test-frozen.mp4")
    _run_ffmpeg(["-f", "lavfi", "-i",
                 "color=c=black:size=1080x1920:rate=30:duration=2",
                 "-c:v", "libx264", "-pix_fmt", "yuv420p", "-an",
                 str(frozen)])
    try:
        motion = measure_motion(frozen)
        assert motion["frames"] == 60
        assert motion["duplicated_frame_pairs"] > 0
        assert motion["status"] == "fail"
    finally:
        frozen.unlink(missing_ok=True)


@NEEDS_FFMPEG
def test_motion_fast_lyric_renderer_holds_frames_python_does_not():
    # Ground truth, measured: the static-field fast renderer holds
    # identical frames while a lyric line stays on screen; the
    # kinetic python renderer holds none. The harness records this,
    # it does not smooth it over.
    fast = measure_motion(
        REPO / "nomorals/music/lyric_video/samples/fast.mp4")
    assert fast["frames"] == 90
    assert fast["duplicated_frame_pairs"] == 27
    assert fast["duplicate_runs"] == 10
    assert fast["status"] == "fail"
    python = measure_motion(
        REPO / "nomorals/music/lyric_video/samples/python.mp4")
    assert python["duplicated_frame_pairs"] == 0


def test_sync_verdict_thresholds():
    assert sync_verdict([80.0, 100.0, 120.0])["status"] == "pass"
    assert sync_verdict([100.0, 200.0, 300.0])["status"] == "fail"  # median
    assert sync_verdict([50.0, 60.0, 500.0])["status"] == "fail"  # max
    assert sync_verdict([50.0], missing=1)["status"] == "fail"
    assert sync_verdict([])["status"] == "unmeasured"


@NO_TESSERACT
def test_caption_sync_unmeasured_without_tesseract():
    words = json.loads((FIXTURES / "t2-words.json").read_text("utf-8"))
    result = measure_caption_sync(
        FIXTURES / "t2-talking-head-standin.mp4", words=words)
    assert result["status"] == "unmeasured"
    assert "tesseract" in result["reason"]


def test_contrast_ratio_known_values():
    assert contrast_ratio("white", "black") == 21.0
    assert contrast_ratio("#000000", "#000000") == 1.0
    assert contrast_ratio("white", "black") >= 4.5
    # #777777 on white is 4.47 — just under WCAG AA.
    assert contrast_ratio("#777777", "#ffffff") < 4.5


def test_inside_safe_area():
    assert inside_safe_area((90, 90, 990, 1830), width=1080, height=1920)
    assert not inside_safe_area((10, 90, 990, 1830),
                                width=1080, height=1920)
    assert not inside_safe_area((90, 90, 1070, 1830),
                                width=1080, height=1920)
    # Margin scales with width: at 540 wide the margin is 45 px.
    assert inside_safe_area((45, 45, 495, 915), width=540, height=960)
    assert not inside_safe_area((10, 45, 495, 915), width=540, height=960)


def test_safe_area_contrast_pass_and_fail():
    boxes = [{"x0": 90, "y0": 1400, "x1": 990, "y1": 1750}]
    ok = measure_safe_area_contrast(text_boxes=boxes, fg="white",
                                    bg="black", width=1080, height=1920)
    assert ok["status"] == "pass"
    assert ok["contrast_ratio"] == 21.0
    low = measure_safe_area_contrast(text_boxes=boxes, fg="#777777",
                                     bg="#ffffff", width=1080, height=1920)
    assert low["status"] == "fail"
    outside = measure_safe_area_contrast(
        text_boxes=[{"x0": 0, "y0": 1400, "x1": 990, "y1": 1750}],
        fg="white", bg="black", width=1080, height=1920)
    assert outside["status"] == "fail"
    assert outside["boxes_outside_safe_area"] == 1
    assert measure_safe_area_contrast(
        text_boxes=None, fg=None, bg=None,
        width=1080, height=1920)["status"] == "unmeasured"


@NEEDS_FFMPEG
def test_measure_loudness_returns_measured_lufs():
    result = measure_loudness(FIXTURES / "t2-talking-head-standin.mp4")
    assert "integrated_lufs" in result
    assert isinstance(result["integrated_lufs"], float)
    assert result["method"].startswith("edit_engine.audio")


@NEEDS_FFMPEG
def test_measure_quality_on_fixture_has_every_gate():
    quality = measure_quality(
        FIXTURES / "t2-talking-head-standin.mp4", "T2")
    for name in ("resolution", "fps", "duration", "streams", "decode",
                 "frames_vary", "lighting", "motion", "loudness",
                 "edit_gate"):
        assert name in quality["checks"], name
    assert quality["checks"]["resolution"]["status"] == "pass"
    assert quality["checks"]["fps"]["status"] == "pass"
    assert quality["checks"]["duration"]["status"] == "pass"
    assert quality["checks"]["streams"]["status"] == "pass"
    assert quality["checks"]["decode"]["status"] == "pass"
    assert quality["checks"]["frames_vary"]["status"] == "pass"
    # Caption sync is unmeasured without OCR — a named gap, not a pass.
    assert "caption_sync" not in quality["checks"]


@NEEDS_FFMPEG
def test_measure_quality_reuses_qa_dept_for_t1():
    quality = measure_quality(
        REPO / "nomorals/music/lyric_video/samples/fast.mp4", "T1",
        use_qa_dept=True)
    qa = quality["checks"]["qa_dept"]
    assert qa["checks"]["frames_vary"] is True
    assert qa["checks"]["has_video"] is True
    # The committed sample is the draft tier (540x960/15), not the
    # hd task spec — the resolution gate correctly fails it.
    assert quality["checks"]["resolution"]["status"] == "fail"


# ── speed axis ────────────────────────────────────────────────────────

def test_median_s():
    assert median_s([1.0, 2.0, 3.0]) == 2.0
    assert median_s([5.0]) == 5.0
    assert median_s([3.0, 1.0, 2.0]) == 2.0
    with pytest.raises(ValueError):
        median_s([])


def test_speed_verdict_twenty_percent_rule():
    assert speed_verdict(10.0, 13.0)["winner"] == "ours"  # 30% faster
    assert speed_verdict(13.0, 10.0)["winner"] == "theirs"
    assert speed_verdict(10.0, 11.0)["winner"] == "tie"  # under 20%
    assert speed_verdict(10.0, 12.0)["winner"] == "ours"  # exactly 20%
    assert speed_verdict(10.0, 11.9)["winner"] == "tie"


# ── reproducibility axis ──────────────────────────────────────────────

def test_reproducibility_manifest_cache_key_shape():
    # source_fingerprint needs a real file (path + size + mtime).
    src = str(FIXTURES / "t3-clip-c.mp4")
    spec = {"clips": [{"path": src}], "title": "T",
            "width": 1080, "height": 1920, "fps": 30}
    first = reproducibility_manifest([src], spec)
    again = reproducibility_manifest([src], spec)
    assert first["cache_key"] == again["cache_key"]
    assert len(first["cache_key"]) == 64
    # profile/out are machine hints, never part of the key.
    hinted = reproducibility_manifest(
        [src], {**spec, "profile": "fast", "out": "/tmp/x.mp4"})
    assert hinted["cache_key"] == first["cache_key"]
    # A different pack is a different render.
    packed = reproducibility_manifest(
        [src], spec, pack={"style": "phonk"})
    assert packed["cache_key"] != first["cache_key"]
    assert first["sources"][0]["path"].endswith("t3-clip-c.mp4")


@NEEDS_FFMPEG
def test_rerender_determinism_byte_identical_and_differs(tmp_path):
    src = FIXTURES / "t3-clip-c.mp4"

    def _copy(out_path: str) -> None:
        shutil.copyfile(src, out_path)

    result = rerender_determinism(_copy, out_a=str(tmp_path / "a.mp4"),
                                  out_b=str(tmp_path / "b.mp4"))
    assert result["deterministic"] is True
    assert result["mode"] == "byte-identical"

    counter = {"n": 0}

    def _vary(out_path: str) -> None:
        counter["n"] += 1
        Path(out_path).write_bytes(b"render-" + str(counter["n"]).encode())

    result2 = rerender_determinism(_vary, out_a=str(tmp_path / "c.mp4"),
                                   out_b=str(tmp_path / "d.mp4"))
    assert result2["deterministic"] is False
    assert result2["mode"] == "differs"


def test_apply_standard_tweak_within_two_files():
    spec = {"clips": [{"path": "a.mp4"}], "title": "Old",
            "accent": "#000000",
            "text_layers": [{"text": "Old", "color": "#000000"}],
            "width": 1080, "height": 1920, "fps": 30}
    tweaked = apply_standard_tweak(spec, title="New", accent="#ff0000")
    assert tweaked["files_touched"] == 1
    assert tweaked["within_budget"] is True
    assert tweaked["spec"]["title"] == "New"
    assert tweaked["spec"]["text_layers"][0]["text"] == "New"
    assert tweaked["spec"]["text_layers"][0]["color"] == "#ff0000"
    assert tweaked["lines_changed"] > 0
    # The input spec is untouched.
    assert spec["title"] == "Old"


def test_git_history_recoverable(tmp_path):
    # Proven against a real repo built here, so the test holds in
    # an exported snapshot with no .git (the suite campaign runs
    # one — wave 70) as well as in a checkout.  The old shape
    # asserted on REPO itself and read "snapshot" as "no history".
    import subprocess

    if shutil.which("git") is None:
        pytest.skip("git not installed")
    repo = tmp_path / "repo"
    (repo / "pkg").mkdir(parents=True)
    (repo / "pkg" / "mod.py").write_text("x = 1\n", encoding="utf-8")
    env = {**os.environ,
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    for argv in (["init", "-q"], ["add", "pkg/mod.py"],
                 ["commit", "-q", "-m", "one"]):
        subprocess.run(["git", "-C", str(repo), *argv],
                       check=True, capture_output=True, env=env)
    result = git_history_recoverable(repo, ["pkg/mod.py"])
    assert result["repo"] is True
    assert result["recoverable"] is True
    missing = git_history_recoverable(repo, ["no-such-file-ever.py"])
    assert missing["repo"] is True
    assert missing["recoverable"] is False
    # Not a checkout at all: a distinct, named fact — not "the
    # path has no history".
    plain_dir = tmp_path / "snapshot"
    plain_dir.mkdir()
    snap = git_history_recoverable(plain_dir, ["pkg/mod.py"])
    assert snap["repo"] is False
    assert snap["recoverable"] is False
    assert snap["reason"]
    # And when this tree IS a checkout, its real history answers.
    if (REPO / ".git").exists():
        real = git_history_recoverable(
            REPO, ["nomorals/music/lyric_video/benchmark.py"])
        assert real["recoverable"] is True


# ── verdicts ──────────────────────────────────────────────────────────

def test_task_verdict_gap_open_is_incomplete_not_a_loss():
    verdict = task_verdict(
        mode="HEAD-TO-HEAD", quality_pass_ours=True, violations_ours=0,
        quality_pass_theirs=False, violations_theirs=5,
        speed_winner="ours", repro_ours=True, repro_theirs=False,
        gaps=["beat-sync cutting: no engine rung"])
    assert verdict["verdict"] == "incomplete"
    assert verdict["status"] == "GAP-OPEN"


def test_task_verdict_never_claims_a_win_outside_head_to_head():
    for mode in ("PUBLISHED-REFERENCE", "SELF-ONLY"):
        verdict = task_verdict(
            mode=mode, quality_pass_ours=True, violations_ours=0,
            quality_pass_theirs=None, violations_theirs=None,
            speed_winner=None, repro_ours=True, repro_theirs=None)
        assert verdict["verdict"] == "not-comparable"


def test_task_verdict_head_to_head_rules():
    ours = task_verdict(
        mode="HEAD-TO-HEAD", quality_pass_ours=True, violations_ours=0,
        quality_pass_theirs=False, violations_theirs=3,
        speed_winner="ours", repro_ours=True, repro_theirs=False)
    assert ours["verdict"] == "ours"
    theirs = task_verdict(
        mode="HEAD-TO-HEAD", quality_pass_ours=False, violations_ours=3,
        quality_pass_theirs=True, violations_theirs=0,
        speed_winner="theirs", repro_ours=False, repro_theirs=True)
    assert theirs["verdict"] == "theirs"
    tie = task_verdict(
        mode="HEAD-TO-HEAD", quality_pass_ours=True, violations_ours=1,
        quality_pass_theirs=True, violations_theirs=1,
        speed_winner="tie", repro_ours=True, repro_theirs=True)
    assert tie["verdict"] == "tie"


def test_overall_verdict_needs_three_wins_no_losses():
    def _v(verdict: str) -> dict[str, str]:
        return {"verdict": verdict}

    assert overall_verdict(
        {f"T{i}": _v("ours") for i in range(1, 4)} |
        {"T4": _v("tie"), "T5": _v("tie")},
        mode="HEAD-TO-HEAD")["overall"] == "ours-wins"
    # Three wins WITH a loss is competitive, not beaten.
    assert overall_verdict(
        {"T1": _v("ours"), "T2": _v("ours"), "T3": _v("ours"),
         "T4": _v("theirs"), "T5": _v("tie")},
        mode="HEAD-TO-HEAD")["overall"] == "competitive-not-beaten"
    # Two wins is competitive, not beaten.
    assert overall_verdict(
        {"T1": _v("ours"), "T2": _v("ours"), "T3": _v("tie"),
         "T4": _v("tie"), "T5": _v("tie")},
        mode="HEAD-TO-HEAD")["overall"] == "competitive-not-beaten"
    # A GAP-OPEN task makes the comparison incomplete.
    assert overall_verdict(
        {"T1": _v("ours"), "T2": _v("ours"), "T3": _v("incomplete"),
         "T4": _v("ours"), "T5": _v("tie")},
        mode="HEAD-TO-HEAD")["overall"] == "incomplete"
    assert overall_verdict(
        {"T1": _v("ours")}, mode="PUBLISHED-REFERENCE")["overall"] == (
        "not-comparable")


# ── per-task wiring ───────────────────────────────────────────────────

@NEEDS_FFMPEG
def test_run_task_t1_uses_benchmark_row_shape(tmp_path):
    rows = run_task_ours("T1", tmp_path, fixtures_dir=FIXTURES,
                         quality="draft", runs=1)
    assert [r["renderer"] for r in rows] == ["fast", "python"]
    for row in rows:
        assert row["ok"] is True
        # Benchmark row shape, extended with comparison fields.
        for key in ("wall_s", "render_s", "per_second_s", "backend",
                    "quality", "resolution", "fps", "qa",
                    "rework_attempts", "probe"):
            assert key in row, key
        for key in ("task", "mode", "label", "gaps",
                    "iteration_budget", "quality", "reproducibility",
                    "reference"):
            assert key in row, key
        assert row["task"] == "T1"
        assert row["mode"] == "PUBLISHED-REFERENCE"
        assert row["reference"]["theirs_range"] == [3.0, 5.0]
        # The matrix sheet needs the render path: without it T1 shows
        # "no contact sheet" even though the file rendered fine.
        assert Path(row["output"]).is_file(), row.get("renderer")
        # The draft tier is 540x960/15, not the hd task spec, so the
        # spec gates fail — but the lyric QA department itself ran
        # and saw varying frames on both renderers.
        assert "qa_dept" in row["quality"]["checks"]
        assert row["quality"]["checks"]["qa_dept"]["checks"][
            "frames_vary"] is True


@NEEDS_FFMPEG
def test_run_task_t2_caption_burn_wiring(tmp_path):
    rows = run_task_ours("T2", tmp_path, fixtures_dir=FIXTURES, runs=1)
    assert len(rows) == 1
    row = rows[0]
    assert row["ok"] is True, row.get("error")
    assert Path(row["output"]).is_file()
    probe = probe_file(row["output"])
    assert (probe["width"], probe["height"]) == (1080, 1920)
    assert probe["fps"] == 30.0
    assert probe["has_video"] and probe["has_audio"]
    assert row["quality"]["checks"]["decode"]["status"] == "pass"


@NEEDS_FFMPEG
def test_run_task_t3_beat_sync_cuts_with_measured_beats(tmp_path):
    rows = run_task_ours("T3", tmp_path, fixtures_dir=FIXTURES, runs=1)
    assert len(rows) == 1
    row = rows[0]
    assert row["ok"] is True, row.get("error")
    assert row["status"] == "pass", row["quality"]
    assert row["gaps"] == [], "T3's beat-sync gap is closed"
    assert isinstance(row["beat_grid_s"], list)
    assert row["beat_grid_s"], "beat grid must be measured from the bed"
    assert row["cut_beats_s"] == [0.975, 1.974, 2.972, 3.971, 4.969]
    assert row["cut_points_s"][0] == 0.0
    assert abs(row["cut_points_s"][-1] - (6.0 + 5 * 0.15)) <= 1 / 30
    assert len(row["segments_plan"]) == 6
    # The beat axis is measured on the finished render, not claimed.
    sync = row["quality"]["checks"]["beat_sync"]
    assert sync["measured"] is True, sync
    assert sync["ok"] is True, sync
    assert sync["status"] == "pass"
    assert sync["median_abs_offset_s"] <= 0.15, sync
    assert sync["matched_fraction"] >= 0.8, sync
    assert row["quality"]["passed"] is True, row["quality"]
    loud = row["quality"]["checks"]["loudness"]
    assert loud["status"] in ("pass", "fail")
    assert "integrated_lufs" in loud
    # The census bar: -16 LUFS ±1, measured not claimed.
    assert loud["status"] == "pass"
    assert abs(loud["integrated_lufs"] - (-16.0)) <= 1.0


@NEEDS_FFMPEG
def test_run_task_t4_product_promo_wiring(tmp_path):
    rows = run_task_ours("T4", tmp_path, fixtures_dir=FIXTURES, runs=1)
    assert len(rows) == 1
    row = rows[0]
    assert row["ok"] is True, row.get("error")
    probe = probe_file(row["output"])
    assert (probe["width"], probe["height"]) == (1080, 1920)
    assert probe["fps"] == 30.0
    assert abs(probe["duration_s"] - 6.0) <= 0.1
    assert row["quality"]["checks"]["resolution"]["status"] == "pass"


@NEEDS_FFMPEG
def test_run_task_t5_two_variants_rendered_not_fetched(tmp_path):
    rows = run_task_ours("T5", tmp_path, fixtures_dir=FIXTURES, runs=1)
    assert [r["variant"] for r in rows] == ["slowed", "nightcore"]
    slowed, nightcore = rows
    assert slowed["ok"] is True and nightcore["ok"] is True
    assert abs(probe_file(slowed["output"])["duration_s"] - 7.5) <= 0.5
    assert abs(probe_file(nightcore["output"])["duration_s"] - 4.8) <= 0.5
    # The variant-duration check reads the probe's duration_s key —
    # the old "duration" key read None and failed every variant.
    for row, expected in ((slowed, 7.5), (nightcore, 4.8)):
        vd = row["quality"]["checks"]["variant_duration"]
        assert vd["status"] == "pass", vd
        assert abs(float(vd["measured"]) - expected) <= 0.5
    # Slowed motion keeps the task frame rate (motion-interpolated,
    # not a 24 fps retime and not duplicated frames).
    assert probe_file(slowed["output"])["fps"] == 30.0
    assert probe_file(nightcore["output"])["fps"] == 30.0
    assert probe_file(slowed["output"])["has_audio"]
    assert probe_file(nightcore["output"])["has_audio"]


@NEEDS_FFMPEG
def test_run_comparison_writes_json_and_markdown(tmp_path):
    report = run_comparison(["T2"], out_dir=tmp_path,
                            fixtures_dir=FIXTURES, runs=1)
    assert (tmp_path / "comparison.json").is_file()
    md_path = tmp_path / "COMPARISON.md"
    assert md_path.is_file()
    md = md_path.read_text("utf-8")
    # The mode label is the first paragraph, not a footnote.
    assert "PUBLISHED-REFERENCE" in md.split("\n\n")[1]
    assert "NEVER folded into wall time" in md
    assert report["mode"] == "PUBLISHED-REFERENCE"
    assert report["verdicts"]["T2"]["verdict"] == "not-comparable"
    assert report["overall"]["overall"] == "not-comparable"
    assert report["conditions"]["iteration_budget"] == 3
    assert (tmp_path / "matrix-sheet.png").is_file()
