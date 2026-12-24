"""Slice 199 decision pins: the HF hub cache and the pywhispercpp probe
are third-party defaults, NOT nomorals-home defaults — they stay put.

``nomorals/tools/models_provision.py:435`` (``_hf_hub_dir``) mirrors
``huggingface_hub``'s own cache resolution: ``HF_HUB_CACHE`` /
``HF_HOME`` first, else ``~/.cache/huggingface/hub`` (HF docs:
``HF_HOME`` defaults to ``~/.cache/huggingface`` unless
``XDG_CACHE_HOME`` is set; ``HF_HUB_CACHE`` defaults to
``$HF_HOME/hub``). The warm loads that actually download the weights
(``faster_whisper.WhisperModel``, ``whisperx.load_model``,
``Model('base')`` for pywhispercpp) resolve their caches through the
third-party libraries themselves — never through ``_hf_hub_dir``,
which is detection-only (``_hub_weights``). Moving the detector's
mirror under ``NM_HOME`` would desync detection from where the
weights really land: every provisioned model would read "not
installed" forever.

``models_provision.py:514`` (``_detect_whisper_cpp``) probes
``~/.cache/pywhispercpp/models/*.bin`` — pywhispercpp's `MODELS_DIR`
as this code was written against it. NOTE (slice 199, proven from
the pywhispercpp 1.5.1 sdist): the library's current `MODELS_DIR`
is ``Path(user_data_dir('pywhispercpp')) / 'models'``, i.e.
``~/.local/share/pywhispercpp/models`` on Linux — the probe's
``~/.cache`` value is the library's OLDER default, so the probe
is stale for current pywhispercpp. That staleness is a
detection-accuracy follow-up (mirror the library's current
default, or import `MODELS_DIR` from the library), NOT a home
move — and these pins do not bless the stale value: they pin
that the probe looks at the library's cache, not at `NM_HOME`.
Evidence excerpt: ``~/workspace/cap-sweep-scratch/s199/
pywhispercpp_models_dir_evidence.txt``.

These pins pass on the slice-199 base AND after (no production
change in this slice); they exist so a later slice does not
"fix" these two sites into the home seam. All HOME/NM_HOME
isolation is per-test via ``monkeypatch``; nothing touches the
real home or any real cache, and the planted weight files are
sparse (``truncate`` — no real bytes).
"""

from __future__ import annotations

import importlib
import shutil
from pathlib import Path

import pytest

import nomorals.tools.models_provision as mp


@pytest.fixture()
def isolated_homes(tmp_path, monkeypatch):
    """Sacrificial HOME + NM_HOME; ``Path.home()`` follows $HOME."""
    fake_home = tmp_path / "home"
    nm_home = tmp_path / "nmhome"
    fake_home.mkdir()
    nm_home.mkdir()
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("NM_HOME", str(nm_home))
    monkeypatch.delenv("HF_HOME", raising=False)
    monkeypatch.delenv("HF_HUB_CACHE", raising=False)
    # XDG_CACHE_HOME is part of HF's own resolution (the suite
    # runner sets it per shard); "no HF env" must clear it too or
    # the default legitimately lands under the XDG cache.
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    return fake_home, nm_home


def _plant_hub_weights(root: Path) -> Path:
    """Fake HF hub layout for ggerganov/whisper.cpp (>=10 MB, sparse)."""
    d = (root / ".cache" / "huggingface" / "hub"
         / "models--ggerganov--whisper.cpp" / "snapshots" / "abc")
    d.mkdir(parents=True, exist_ok=True)
    f = d / "ggml-base.bin"
    with open(f, "wb") as fh:
        fh.truncate(11_000_000)
    return f


def _plant_wcpp_model(root: Path) -> Path:
    d = root / ".cache" / "pywhispercpp" / "models"
    d.mkdir(parents=True, exist_ok=True)
    f = d / "ggml-base.bin"
    with open(f, "wb") as fh:
        fh.truncate(1_000)
    return f


def test_hf_hub_dir_unset_default_is_huggingface_default(isolated_homes):
    """No HF env: the HF default, even with NM_HOME set (slice 199)."""
    fake_home, _nm_home = isolated_homes
    assert mp._hf_hub_dir() == fake_home / ".cache" / "huggingface" / "hub"


def test_hf_hub_dir_hf_env_wins_over_nm_home(isolated_homes, monkeypatch,
                                             tmp_path):
    """HF_HOME / HF_HUB_CACHE win; NM_HOME never owns the HF cache."""
    _fake_home, _nm_home = isolated_homes
    hf_home = tmp_path / "hfhome"
    hf_home.mkdir()
    monkeypatch.setenv("HF_HOME", str(hf_home))
    assert mp._hf_hub_dir() == hf_home / "hub"
    cache = tmp_path / "hfcache" / "hub"
    monkeypatch.setenv("HF_HUB_CACHE", str(cache))
    assert mp._hf_hub_dir() == cache


def test_hub_weights_only_under_hf_cache(isolated_homes):
    """Detection sees weights in the HF cache — never under NM_HOME."""
    fake_home, nm_home = isolated_homes
    _plant_hub_weights(fake_home)
    assert mp._hub_weights("ggerganov/whisper.cpp", 10_000_000) is True
    _plant_hub_weights(nm_home)
    shutil.rmtree(fake_home / ".cache", ignore_errors=True)
    assert mp._hub_weights("ggerganov/whisper.cpp", 10_000_000) is False


def test_detect_whisper_cpp_only_under_pywhispercpp_cache(
        isolated_homes, tmp_path, monkeypatch):
    """The probe looks in pywhispercpp's own MODELS_DIR, not NM_HOME."""
    fake_home, nm_home = isolated_homes
    stub = tmp_path / "stub"
    (stub / "pywhispercpp").mkdir(parents=True)
    (stub / "pywhispercpp" / "__init__.py").write_text("# stub\n")
    monkeypatch.syspath_prepend(str(stub))
    importlib.invalidate_caches()
    _plant_wcpp_model(fake_home)
    assert mp._detect_whisper_cpp() is True
    shutil.rmtree(fake_home / ".cache", ignore_errors=True)
    _plant_wcpp_model(nm_home)
    assert mp._detect_whisper_cpp() is False
