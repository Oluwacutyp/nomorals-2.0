#!/usr/bin/env python3
"""Render the proof MP4s for slice B's learned video techniques.

Every learned census technique gets a real render at 640x360 @ 24fps
from a moving fixture clip, checked with the same QA gate the learner
uses (``RenderReport.self_review`` + ``frames_vary``). The script
writes the MP4s next to itself plus ``proofs.json`` (machine-readable
evidence: render time, resolution, QA checks) and ``README.md``.

Reproduce everything with::

    python3 examples/learned-video/make_proofs.py

No Claude Code comparison is claimed here: this records the measured
evidence (render time, resolution, QA checks passed, exact spec) so a
comparison can be made later on real numbers.

Exit code is non-zero if any proof fails QA — a technique with no
passing render is NOT learned.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from nomorals.media.edit_engine.learn import (  # noqa: E402
    FIXTURE_BEATS,
    FIXTURE_WORDS,
    _expected_duration,
    _self_review_output,
    _template_expected_duration,
    beat_sync_cut,
    frames_vary,
    make_fixture_clip,
    make_green_fixture,
    make_still,
)
from nomorals.media.edit_engine.render import apply_effect  # noqa: E402
from nomorals.media.edit_engine.templates import apply_template  # noqa: E402

HERE = Path(__file__).resolve().parent
W, H, FPS, DUR = 640, 360, 24, 3.0

SOURCES = {
    "captions": "https://www.vidpal.ai/blog/how-to-make-hormozi-style-captions-2026",
    "captions2": "https://www.tykytok.com/posts/how-to-style-your-captions-to-match-the-viral-kinetic-typography-look/",
    "ramps": "https://inkroy.com/learn/how-to-make-a-velocity-edit-in-capcut",
    "green": "https://removebg.ltd/blog/tiktok-green-screen-effect/",
    "vhs": "https://edit.trysometh.ing/techniques/vfx-vhs-tracking",
    "pixel": "https://www.tutorialpedia.org/blog/ffmpeg-scale-video-without-filtering/",
    "beats": "https://editlogic.io/how-to-automatically-sync-video-clips-to-a-music-beat-in-capcut/",
    "templates": "https://capsapk.com/capcut-velocity-template/",
    "templates2": "https://shotkit.com/velocity-capcut",
}


def _qa(out: str, expect: float, render_s: float, wall_s: float) -> dict:
    review = _self_review_output(
        out, expect_duration=expect, width=W, height=H, fps=FPS)
    vary = frames_vary(out, duration=expect)
    return {
        "render_s": round(render_s, 2),
        "wall_s": round(wall_s, 2),
        "bytes": Path(out).stat().st_size,
        "width": review["width"],
        "height": review["height"],
        "fps": review["fps"],
        "duration": round(review["duration"], 2),
        "expected_duration": round(expect, 2),
        "qa_passed": bool(review["passed"]) and bool(vary["ok"]),
        "checks": {c["name"]: ("ok" if c["ok"] else "FAIL")
                   for c in review["checks"]},
        "frames_vary": vary["detail"],
    }


def main() -> int:
    fixture = make_fixture_clip(HERE / "_proof_fixture.mp4",
                                width=W, height=H, fps=FPS, duration=DUR)
    green = make_green_fixture(HERE / "_proof_green.mp4",
                               width=W, height=H, fps=FPS, duration=DUR)
    stills = [make_still(HERE / f"_proof_still{i}.png",
                         color=c, width=W, height=H)
              for i, c in enumerate([(200, 60, 60), (60, 120, 200),
                                     (60, 200, 120)])]
    words = [dict(w) for w in FIXTURE_WORDS]

    proofs: list[dict] = []

    def effect_proof(file: str, census: str, technique: str, source: str,
                     spec: str, effect: str, src: str | None = None,
                     **params) -> None:
        out = str(HERE / file)
        impl = {"effect": effect, "params": params}
        expect = _expected_duration(impl, DUR)
        t0 = time.time()
        run = apply_effect(src or fixture, effect, out=out, fps=FPS,
                           **params)
        render_s = float(run.get("seconds") or time.time() - t0)
        qa = _qa(out, expect, render_s, time.time() - t0)
        proofs.append({"file": file, "census": census, "technique": technique,
                       "source": source, "spec": spec, **qa})
        print(f"{'PASS' if qa['qa_passed'] else 'FAIL'} {file} "
              f"{qa['render_s']}s {qa['width']}x{qa['height']} "
              f"@{qa['fps']}fps {qa['duration']}s")

    # 1 — CapCut auto-caption pop/bounce templates.
    effect_proof("01_caption_pop.mp4", "1", "CapCut auto-caption pop",
                 SOURCES["captions"],
                 "apply_effect(fixture, 'caption_pop', words=FIXTURE_WORDS"
                 " (Watch/this/pop/now, 0.5s each), style='hormozi', "
                 "animate='pop')",
                 "caption_pop", words=words,
                 style="hormozi", animate="pop")
    effect_proof("02_caption_bounce.mp4", "1", "CapCut auto-caption bounce",
                 SOURCES["captions2"],
                 "apply_effect(fixture, 'caption_pop', words=FIXTURE_WORDS"
                 ", style='beast-bounce', animate='bounce')",
                 "caption_pop", words=words,
                 style="beast-bounce", animate="bounce")
    # 2 — eased speed ramps + freeze frame.
    effect_proof("03_speed_ramp_eased.mp4", "2",
                 "Eased speed ramp (slow 0.4x on the beat, fast 2.0x between)",
                 SOURCES["ramps"],
                 "apply_effect(fixture, 'velocity_ramp', ramps=[(0, 0.5, "
                 "1.0), (0.5, 2.0, 1.0, 0.4, 'smooth'), (2.0, 3.0, 2.0)])",
                 "velocity_ramp",
                 ramps=[(0, 0.5, 1.0), (0.5, 2.0, 1.0, 0.4, "smooth"),
                        (2.0, 3.0, 2.0)])
    effect_proof("04_freeze_frame.mp4", "2", "Freeze frame (0.8s hold)",
                 SOURCES["ramps"],
                 "apply_effect(fixture, 'freeze_frame', time=1.0, "
                 "duration=0.8)",
                 "freeze_frame", time=1.0, duration=0.8)
    # 3 — TikTok green-screen + background blur.
    effect_proof("05_green_screen.mp4", "3", "TikTok green screen",
                 SOURCES["green"],
                 "apply_effect(green_fixture, 'green_screen', "
                 "color='#00ff00', background='#232946')",
                 "green_screen", src=green, color="#00ff00",
                 background="#232946")
    effect_proof("06_background_blur.mp4", "3",
                 "TikTok green screen + background blur", SOURCES["green"],
                 "apply_effect(green_fixture, 'background_blur', "
                 "color='#00ff00', radius=8)",
                 "background_blur", src=green, color="#00ff00", radius=8)
    # 4 — retro/glitch pack from the stills registry.
    effect_proof("07_vhs.mp4", "4", "VHS tracking / retro look",
                 SOURCES["vhs"],
                 "apply_effect(fixture, 'vhs', tracking=0.6, noise=12)",
                 "vhs", tracking=0.6, noise=12)
    effect_proof("08_pixelate.mp4", "4", "Pixelate (retro 8-bit)",
                 SOURCES["pixel"],
                 "apply_effect(fixture, 'pixelate', size=12)",
                 "pixelate", size=12)
    effect_proof("09_edge_glow.mp4", "4", "Edge glow (glitch pack)",
                 SOURCES["vhs"],
                 "apply_effect(fixture, 'edge_glow', low=0.1, high=0.4)",
                 "edge_glow", low=0.1, high=0.4)
    effect_proof("10_posterize.mp4", "4", "Posterize (retro flat colour)",
                 SOURCES["vhs"],
                 "apply_effect(fixture, 'posterize', levels=4)",
                 "posterize", levels=4)
    effect_proof("11_hue_cycle.mp4", "4", "Hue cycle (retro rainbow)",
                 SOURCES["vhs"],
                 "apply_effect(fixture, 'hue_cycle', period=3.0)",
                 "hue_cycle", period=3.0)
    # 5 — beat-sync auto-cut + drop flash.
    out = str(HERE / "12_beat_sync_cut.mp4")
    t0 = time.time()
    rep = beat_sync_cut([fixture, fixture], list(FIXTURE_BEATS), out,
                        fps=FPS, width=W, height=H)
    render_s = time.time() - t0
    expect = float(rep.get("beat_total") or DUR)
    qa = _qa(out, expect, render_s, time.time() - t0)
    proofs.append({"file": "12_beat_sync_cut.mp4", "census": "5",
                   "technique": "Beat-sync auto-cut + drop flash",
                   "source": SOURCES["beats"],
                   "spec": "beat_sync_cut([fixture, fixture], beats="
                           "[0.5, 1.0, 1.5, 2.0, 2.5], drop_flash=True)",
                   **qa})
    print(f"{'PASS' if qa['qa_passed'] else 'FAIL'} 12_beat_sync_cut.mp4 "
          f"{qa['render_s']}s {qa['width']}x{qa['height']} "
          f"@{qa['fps']}fps {qa['duration']}s")
    effect_proof("13_drop_flash.mp4", "5", "Drop flash on the beat",
                 SOURCES["beats"],
                 "apply_effect(fixture, 'drop_flash', beats=[0.5, 1.0, "
                 "1.5, 2.0, 2.5], level=0.6)",
                 "drop_flash", beats=list(FIXTURE_BEATS), level=0.6)
    # 6 — CapCut-style edit-template registry.
    kw = {"beats": list(FIXTURE_BEATS), "words": words, "duration": DUR,
          "fps": FPS, "width": W, "height": H}
    for file, template, clips, extra in [
            ("14_template_velocity.mp4", "velocity_edit",
             [fixture] * 3, {}),
            ("15_template_photo_dump.mp4", "photo_dump", stills,
             {"still_duration": 1.0}),
            ("16_template_lyric.mp4", "lyric_video", [fixture], {}),
            ("17_template_amv.mp4", "amv", [fixture] * 2, {})]:
        out = str(HERE / file)
        tkw = {**kw, **extra}
        t0 = time.time()
        rep = apply_template(template, clips, out, **tkw)
        render_s = time.time() - t0
        expect = _template_expected_duration(template, clips, tkw, rep)
        qa = _qa(out, expect, render_s, time.time() - t0)
        proofs.append({"file": file, "census": "6",
                       "technique": f"Edit template: {template}",
                       "source": SOURCES["templates"],
                       "spec": f"apply_template({template!r}, "
                               f"{len(clips)} clip(s), beats={FIXTURE_BEATS})",
                       **qa})
        print(f"{'PASS' if qa['qa_passed'] else 'FAIL'} {file} "
              f"{qa['render_s']}s {qa['width']}x{qa['height']} "
              f"@{qa['fps']}fps {qa['duration']}s")

    (HERE / "proofs.json").write_text(
        json.dumps({"fixture": "testsrc2 640x360 @ 24fps, 3.0s "
                    "(green fixture: red box over solid green)",
                    "proofs": proofs}, indent=2))
    failed = [p for p in proofs if not p["qa_passed"]]
    print(f"{len(proofs) - len(failed)}/{len(proofs)} proofs passed QA")
    for p in (HERE / "_proof_fixture.mp4", HERE / "_proof_green.mp4",
              *stills):
        Path(p).unlink(missing_ok=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
