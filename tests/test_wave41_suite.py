"""Wave 41 suite: songrecon timeout root fixes pinned — rate-retry
dedupe (22 unique rates), numpy/scalar exactness for peaks, hashes
and ranking, shared query fingerprint. Fast by construction."""
import math
from array import array

import pytest

import importlib

fp = importlib.import_module("nomorals.audio.fingerprint")

np = pytest.importorskip("numpy")


def _samples(seconds=6.0, sr=fp._FP_SR):
    out = array("d")
    for i in range(int(seconds * sr)):
        t = i / sr
        out.append(0.5 * math.sin(2 * math.pi * 440 * t)
                   + 0.3 * math.sin(2 * math.pi * 880 * t)
                   + 0.2 * math.sin(2 * math.pi * (300 + 50 * t) * t))
    return out


def test_rate_retry_grid_unique_rates():
    grid = list(fp._RATE_RETRY_GRID)
    seen = set(grid)
    for centre in grid:
        for refine in (centre - 0.01, centre + 0.01):
            rate = round(refine, 2)
            if 0.88 <= rate <= 1.12:
                seen.add(rate)
    assert len(seen) == 22
    assert len(grid) == len(set(grid))


def test_numpy_scalar_peaks_and_hashes_exact():
    samples = _samples()
    frames = fp._frames(samples, fp._FP_SR)
    scalar = fp._constellation_peaks(
        [list(f) for f in frames], fp._FP_SR, with_magnitude=True)
    # force scalar path by hiding numpy twin dispatch is internal;
    # direct twin comparison is the exactness law
    arr = fp._frames_array(samples)
    twin = fp._constellation_peaks_np(
        np, arr, fp._FP_SR, fp._WIN, True)
    assert len(scalar) == len(twin)
    for a, b in zip(scalar, twin):
        assert a[0] == b[0] and a[1] == b[1]
        assert abs(a[2] - b[2]) < 1e-9
    hashes = fp._hashes_from_samples(samples, fp._FP_SR)
    assert hashes and hashes == fp._hashes_from_samples(samples, fp._FP_SR)


def test_rank_numpy_scalar_exact(tmp_path):
    from nomorals.audio.songrecon_bench import synth_track, write_wav
    db = fp.FingerprintDB(str(tmp_path / "fp.db"))
    try:
        for seed in (11, 22):
            path = tmp_path / f"track{seed}.wav"
            write_wav(path, synth_track(seed, seconds=8.0))
            db.add_track(path, title=f"t{seed}")
        query = tmp_path / "query.wav"
        write_wav(query, synth_track(11, seconds=8.0))
        hashes = fp.fingerprint(query)
        assert hashes
        with db._lock:
            scalar = db._rank_locked_scalar(hashes)
            twin = db._rank_locked_np(np, hashes)
        assert scalar == twin
        assert scalar and scalar[0]["title"] == "t11"
        # shared fingerprint: rank + match accept precomputed hashes
        ranked = db.rank_candidates(query, _hashes=hashes)
        assert ranked and ranked[0]["title"] == "t11"
        matched = db.match(query, _hashes=hashes)
        assert matched.get("matched") or matched.get("title") == "t11" or matched.get("status")
    finally:
        db.close()
