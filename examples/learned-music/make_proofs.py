"""Make the slice-C proof artifacts (rendered, not listed).

Usage (from the worktree root)::

    python3 examples/learned-music/make_proofs.py

Produces, in this directory:

* ``01_fixture.wav`` — the two-tone fixture (110 Hz + 880 Hz, 4 s).
* ``01_phonk_slowed.wav`` — the learned phonk-slowed variant
  rendered from the fixture through the real play-path renderer
  (``render_variant``), plus ``01_phonk_slowed.variant.json``.
* ``02_afrobeats_lyrics.txt`` — the learned Afrobeats form
  rendered for "Midnight Lagos" by the deterministic form
  renderer, with its structural grade appended.
* ``proofs.json`` — the machine-readable evidence (render seconds,
  bytes, ffprobe duration, spectrum-check results, lyric grade,
  Audius health-check result).

The script exits non-zero if any proof fails its check — except
the Audius health check, which is recorded honestly (up or down
with the reason) because this cell cannot reach the web; a down
result from the SSRF guard is evidence, not a failure of the
proof script.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent  # worktree root
sys.path.insert(0, str(ROOT))

# Importing the music organ registers "music" with the learner.
import nomorals.music  # noqa: F401,E402

from nomorals.music.learn import (  # noqa: E402
    audio_stats,
    ffprobe_duration,
    make_fixture_clip,
    spectrum_check,
    verify_music_skill,
)
from nomorals.music.lyrics_write import (  # noqa: E402
    check_lyric_form,
    render_lyric_form,
)
from nomorals.music.variants import render_variant  # noqa: E402


def main() -> int:
    proofs: dict[str, object] = {}
    failed: list[str] = []

    # ── 1. phonk-slowed proof render ─────────────────────────────
    t0 = time.time()
    fixture = make_fixture_clip(HERE / "01_fixture.wav")
    run = render_variant(fixture, "phonk-slowed",
                         out_dir=str(HERE), use_cache=False)
    render_s = time.time() - t0
    assert run["ok"], run
    out_path = Path(str(run["output"]))
    # A tidy proof name: the renderer names by source stem.
    proof_path = HERE / "01_phonk_slowed.wav"
    out_path.replace(proof_path)
    marker = out_path.with_suffix(".variant.json")
    if marker.is_file():
        marker.replace(HERE / "01_phonk_slowed.variant.json")
    out_path = proof_path
    check = spectrum_check(fixture, str(out_path),
                           expect_duration_ratio=1 / 0.86,
                           expect_low_up=True)
    proofs["phonk_slowed"] = {
        "variant": "phonk-slowed",
        "chain": "varispeed factor=0.86, reverb wet=0.25 decay=2.0, "
                 "eq low=5, normalize",
        "fixture": "01_fixture.wav",
        "render": "01_phonk_slowed.wav",
        "render_seconds": round(render_s, 2),
        "bytes": out_path.stat().st_size,
        "ffprobe_duration_s": round(ffprobe_duration(out_path), 2),
        "expected_duration_s": round(
            audio_stats(fixture)["duration"] / 0.86, 2),
        "fixture_low_band_share": round(
            audio_stats(fixture)["low_ratio"], 3),
        "render_low_band_share": round(
            check["out"]["low_ratio"], 3),
        "peak": round(check["out"]["peak"], 3),
        "checks": check["checks"],
        "ok": bool(check["ok"]),
    }
    if not check["ok"]:
        failed.append("phonk-slowed spectrum check")
    print(f"phonk-slowed: {out_path.name} "
          f"({out_path.stat().st_size} bytes, "
          f"{ffprobe_duration(out_path):.2f}s, "
          f"low-band {check['src']['low_ratio']:.3f} -> "
          f"{check['out']['low_ratio']:.3f}) "
          f"ok={check['ok']}")

    # ── 2. Afrobeats lyric sample ────────────────────────────────
    written = render_lyric_form("Midnight Lagos", "Tester")
    grade = check_lyric_form(written.text)
    lyric_path = HERE / "02_afrobeats_lyrics.txt"
    lyric_path.write_text(
        written.text + "\n\n--- structural grade ---\n"
        + "\n".join(
            f"{c['name']}: {'ok' if c['ok'] else 'FAIL'}"
            for c in grade["checks"]),
        encoding="utf-8")
    proofs["afrobeats_lyrics"] = {
        "form": "afrobeats",
        "title": "Midnight Lagos",
        "artist": "Tester",
        "file": "02_afrobeats_lyrics.txt",
        "lines": len(written.text.splitlines()),
        "checks": grade["checks"],
        "ok": bool(grade["ok"]),
    }
    if not grade["ok"]:
        failed.append("afrobeats structural grade")
    print(f"afrobeats: {lyric_path.name} "
          f"({len(written.text.splitlines())} lines) "
          f"ok={grade['ok']}")

    # ── 3. Audius health check (honest result) ───────────────────
    result = verify_music_skill({
        "name": "Audius source",
        "implementation": {"kind": "music_source",
                           "source_id": "audius"}})
    proofs["audius_health"] = {
        "source_id": "audius",
        "ok": bool(result["ok"]),
        "evidence": result["evidence"],
    }
    print(f"audius health: ok={result['ok']} — {result['evidence']}")

    (HERE / "proofs.json").write_text(
        json.dumps(proofs, indent=1, ensure_ascii=False),
        encoding="utf-8")
    if failed:
        print("FAILED: " + "; ".join(failed))
        return 1
    print("all proofs pass (Audius health recorded as measured)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
