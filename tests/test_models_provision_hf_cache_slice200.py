"""Slice 200 detection-accuracy pins: ``_hf_hub_dir`` and
``_detect_whisper_cpp`` must mirror the third-party libraries'
own resolution (slice 199 proved the divergences and left them
open; this slice fixes them — detection only, no home move, no
change to where any download lands).

``huggingface_hub`` 2.7.0 (installed source, re-verified this
slice: ``~/workspace/nm-test-venv/.../huggingface_hub/
constants.py:160-190``, same block in
``~/workspace/suite-runs/venv/...``):
``HF_HOME`` = env, else ``$XDG_CACHE_HOME/huggingface``, else
``~/.cache/huggingface``; default hub cache ``$HF_HOME/hub``;
``HF_HUB_CACHE`` = env used verbatim, falling back to the legacy
``HUGGINGFACE_HUB_CACHE`` (also verbatim). Precedence:
``HF_HUB_CACHE`` > ``HUGGINGFACE_HUB_CACHE`` > ``$HF_HOME/hub``.

``pywhispercpp`` 1.5.1 (sdist, evidence in
``~/workspace/cap-sweep-scratch/s199/
pywhispercpp_models_dir_evidence.txt``):
``MODELS_DIR = Path(user_data_dir('pywhispercpp')) / 'models'``,
i.e. ``$XDG_DATA_HOME/pywhispercpp/models`` if ``XDG_DATA_HOME``
is set (platformdirs 4.14.10: only an absolute value counts),
else ``~/.local/share/pywhispercpp/models``. The old
``~/.cache/pywhispercpp/models`` is kept as a fallback only.

All HOME/NM_HOME isolation is per-test via ``monkeypatch``;
nothing touches the real home or any real cache, and the planted
weight files are sparse (``truncate`` — no real bytes).
"""

from __future__ import annotations

import importlib
import shutil
import sys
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
    for var in ("HF_HOME", "HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE",
                "XDG_CACHE_HOME", "XDG_DATA_HOME"):
        monkeypatch.delenv(var, raising=False)
    return fake_home, nm_home


@pytest.fixture()
def stub_pywhispercpp(tmp_path, monkeypatch):
    """Bare pywhispercpp stub on sys.path; sys.modules kept clean."""
    for mod in ("pywhispercpp", "pywhispercpp.constants"):
        sys.modules.pop(mod, None)
    stub = tmp_path / "stub"
    (stub / "pywhispercpp").mkdir(parents=True)
    (stub / "pywhispercpp" / "__init__.py").write_text("# stub\n")
    monkeypatch.syspath_prepend(str(stub))
    importlib.invalidate_caches()
    yield stub
    for mod in ("pywhispercpp", "pywhispercpp.constants"):
        sys.modules.pop(mod, None)
    importlib.invalidate_caches()


def _plant_bin(models_dir: Path, name: str = "ggml-base.bin") -> Path:
    models_dir.mkdir(parents=True, exist_ok=True)
    f = models_dir / name
    with open(f, "wb") as fh:
        fh.truncate(1_000)
    return f


def _plant_hub_weights(root: Path) -> Path:
    d = (root / ".cache" / "huggingface" / "hub"
         / "models--ggerganov--whisper.cpp" / "snapshots" / "abc")
    d.mkdir(parents=True, exist_ok=True)
    f = d / "ggml-base.bin"
    with open(f, "wb") as fh:
        fh.truncate(11_000_000)
    return f


# --- _hf_hub_dir() mirrors huggingface_hub 2.7.0 ---

def test_hf_hub_cache_verbatim_non_hub_suffix(isolated_homes, monkeypatch,
                                              tmp_path):
    """HF_HUB_CACHE is the cache dir itself — no /hub appended."""
    _fake_home, _nm_home = isolated_homes
    cache = tmp_path / "mycache"
    cache.mkdir()
    monkeypatch.setenv("HF_HUB_CACHE", str(cache))
    assert mp._hf_hub_dir() == cache


def test_hf_hub_cache_hub_suffix_still_itself(isolated_homes, monkeypatch,
                                              tmp_path):
    """HF_HUB_CACHE ending in /hub is still itself (regression pin)."""
    _fake_home, _nm_home = isolated_homes
    cache = tmp_path / "hub"
    cache.mkdir()
    monkeypatch.setenv("HF_HUB_CACHE", str(cache))
    assert mp._hf_hub_dir() == cache


def test_xdg_cache_home_fallback(isolated_homes, monkeypatch, tmp_path):
    """No HF vars: $XDG_CACHE_HOME/huggingface/hub, like the library."""
    _fake_home, _nm_home = isolated_homes
    xdg = tmp_path / "xdgcache"
    xdg.mkdir()
    monkeypatch.setenv("XDG_CACHE_HOME", str(xdg))
    assert mp._hf_hub_dir() == xdg / "huggingface" / "hub"


def test_hf_home_wins_over_xdg_cache_home(isolated_homes, monkeypatch,
                                          tmp_path):
    """HF_HOME beats XDG_CACHE_HOME (library precedence)."""
    _fake_home, _nm_home = isolated_homes
    hf_home = tmp_path / "hfhome"
    hf_home.mkdir()
    monkeypatch.setenv("HF_HOME", str(hf_home))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdgcache"))
    assert mp._hf_hub_dir() == hf_home / "hub"


def test_legacy_huggingface_hub_cache_honoured(isolated_homes, monkeypatch,
                                               tmp_path):
    """Legacy HUGGINGFACE_HUB_CACHE is honoured verbatim."""
    _fake_home, _nm_home = isolated_homes
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    monkeypatch.setenv("HUGGINGFACE_HUB_CACHE", str(legacy))
    assert mp._hf_hub_dir() == legacy


def test_legacy_loses_to_hf_hub_cache(isolated_homes, monkeypatch, tmp_path):
    """HF_HUB_CACHE beats the legacy var."""
    _fake_home, _nm_home = isolated_homes
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "new"))
    monkeypatch.setenv("HUGGINGFACE_HUB_CACHE", str(tmp_path / "legacy"))
    assert mp._hf_hub_dir() == tmp_path / "new"


def test_legacy_wins_over_hf_home(isolated_homes, monkeypatch, tmp_path):
    """Legacy var beats the $HF_HOME/hub default (library precedence)."""
    _fake_home, _nm_home = isolated_homes
    monkeypatch.setenv("HF_HOME", str(tmp_path / "hfhome"))
    monkeypatch.setenv("HUGGINGFACE_HUB_CACHE", str(tmp_path / "legacy"))
    assert mp._hf_hub_dir() == tmp_path / "legacy"


# --- _detect_whisper_cpp() mirrors pywhispercpp 1.5.1 MODELS_DIR ---

def test_detect_whisper_cpp_new_models_dir(isolated_homes, stub_pywhispercpp):
    """A .bin under ~/.local/share/pywhispercpp/models is found."""
    fake_home, _nm_home = isolated_homes
    _plant_bin(fake_home / ".local" / "share" / "pywhispercpp" / "models")
    assert mp._detect_whisper_cpp() is True


def test_detect_whisper_cpp_old_dir_still_fallback(isolated_homes,
                                                   stub_pywhispercpp):
    """A .bin under the old ~/.cache/pywhispercpp/models still counts."""
    fake_home, _nm_home = isolated_homes
    _plant_bin(fake_home / ".cache" / "pywhispercpp" / "models")
    assert mp._detect_whisper_cpp() is True


def test_detect_whisper_cpp_xdg_data_home(isolated_homes, stub_pywhispercpp,
                                          monkeypatch, tmp_path):
    """XDG_DATA_HOME moves MODELS_DIR; ~/.local/share no longer counts."""
    fake_home, _nm_home = isolated_homes
    xdg = tmp_path / "xdgdata"
    monkeypatch.setenv("XDG_DATA_HOME", str(xdg))
    _plant_bin(xdg / "pywhispercpp" / "models")
    assert mp._detect_whisper_cpp() is True
    shutil.rmtree(xdg, ignore_errors=True)
    _plant_bin(fake_home / ".local" / "share" / "pywhispercpp" / "models")
    assert mp._detect_whisper_cpp() is False


def test_detect_whisper_cpp_imported_models_dir(isolated_homes,
                                                stub_pywhispercpp):
    """An importable MODELS_DIR from the library wins over the default."""
    fake_home, _nm_home = isolated_homes
    custom = fake_home / "custom-models"
    stub = stub_pywhispercpp / "pywhispercpp"
    (stub / "constants.py").write_text(
        "from pathlib import Path\n"
        f"MODELS_DIR = Path({str(custom)!r})\n")
    importlib.invalidate_caches()
    _plant_bin(custom)
    assert mp._detect_whisper_cpp() is True


def test_detect_whisper_cpp_hub_fallback_when_no_bin(
        isolated_homes, stub_pywhispercpp):
    """No .bin anywhere: the HF hub fallback still applies, then False."""
    fake_home, _nm_home = isolated_homes
    assert mp._detect_whisper_cpp() is False
    _plant_hub_weights(fake_home)
    assert mp._detect_whisper_cpp() is True
