"""_write_tags self-provisions mutagen (owner report 2026-12-06):
the /status card showed 34 mutagen_import failures — mutagen was
never installed (it is declared NOWHERE, not even in the media
extra) and every tag write recorded the same missing-dep failure
and fell back to ffmpeg.

The fix: declare mutagen in the media extra + _ensure_mutagen()
at the use site (the _ensure_duckdb pattern: import it, or pip
install it once per process, then retry) + record the missing-dep
failure once per process, not once per call.

mutagen is NOT installed in this venv (by design — the tests
fake it), so the provision path is exercised with a stub module
and a stubbed pip install. The ffmpeg rung is real (ffmpeg is on
PATH in the test env).
"""
from __future__ import annotations

import subprocess
import sys
import types

import pytest

from nomorals.agents.partner.failures import (
    clear_failures,
    recent_failures,
)
from nomorals.agents.partner.runtime_media import RuntimeMediaMixin


class _FakeAudio(dict):
    """A mutagen easy-audio stand-in: tags dict + save()."""

    def __init__(self) -> None:
        super().__init__()
        self.tags = None
        self.saved = False

    def add_tags(self) -> None:
        self.tags = {}

    def save(self) -> None:
        self.saved = True


def _fake_mutagen_module() -> types.ModuleType:
    mod = types.ModuleType("mutagen")
    audios: list[_FakeAudio] = []

    def _file(path, easy=True):  # noqa: ANN001, ANN202
        audio = _FakeAudio()
        audios.append(audio)
        return audio

    mod.File = _file  # type: ignore[attr-defined]
    mod._audios = audios  # type: ignore[attr-defined]
    return mod


@pytest.fixture(autouse=True)
def _reset_mutagen_state():
    """Each test starts with a cold provisioner and no leaked
    stub: _MUTAGEN_STATE is process-cached (one install attempt
    per process), and the fake-pip stub writes sys.modules
    directly, so both must be reset or tests read each other's
    outcome."""
    from nomorals.agents.partner import runtime_media as rm

    rm._MUTAGEN_STATE.update(
        {"tried_install": False, "install_ok": False,
         "missing_recorded": False})
    sys.modules.pop("mutagen", None)
    yield
    rm._MUTAGEN_STATE.update(
        {"tried_install": False, "install_ok": False,
         "missing_recorded": False})
    sys.modules.pop("mutagen", None)


@pytest.fixture()
def _mutagen_blocked(monkeypatch):
    """mutagen unimportable: importing it raises ImportError."""
    monkeypatch.setitem(sys.modules, "mutagen", None)
    yield
    monkeypatch.delitem(sys.modules, "mutagen", raising=False)


def _count_mutagen_import_failures() -> int:
    return sum(
        1 for f in recent_failures(100)
        if f.site.endswith("_write_tags.mutagen_import"))


def test_write_tags_provisions_mutagen_when_missing(
        tmp_path, monkeypatch, _mutagen_blocked):
    """mutagen missing: _write_tags installs it (once) and writes
    the tags with it — the pip call names mutagen, the re-import
    succeeds, and the file is tagged by mutagen, not ffmpeg."""
    calls: list[list[str]] = []
    fake = _fake_mutagen_module()

    def _fake_pip(argv, **kw):  # noqa: ANN001, ANN202
        calls.append(list(argv))
        # The install landing makes the import work.
        sys.modules["mutagen"] = fake
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr("subprocess.run", _fake_pip)
    target = tmp_path / "song.mp3"
    target.write_bytes(b"\xff\xfb\x90\x00" * 64)
    assert RuntimeMediaMixin._write_tags(
        str(target), "Ava", "Amy", "test") is True
    assert any("mutagen" in a for c in calls for a in c), calls
    assert len(fake._audios) == 1
    assert fake._audios[0].saved is True
    assert fake._audios[0]["title"] == ["Ava"]


def test_write_tags_records_missing_mutagen_once(
        tmp_path, monkeypatch, _mutagen_blocked):
    """The install fails: the missing-dep failure is recorded
    ONCE per process, not once per call (34 rows for one
    persistent condition is the ledger noise the owner saw),
    and the ffmpeg rung still runs."""
    clear_failures()
    monkeypatch.setattr(
        "subprocess.run",
        lambda argv, **kw: subprocess.CompletedProcess(argv, 1, "", "nope"))
    target = tmp_path / "song.mp3"
    target.write_bytes(b"\xff\xfb\x90\x00" * 64)
    RuntimeMediaMixin._write_tags(str(target), "Ava", "Amy", "")
    RuntimeMediaMixin._write_tags(str(target), "Ava", "Amy", "")
    assert _count_mutagen_import_failures() == 1


def test_write_tags_uses_mutagen_when_present(
        tmp_path, monkeypatch):
    """mutagen importable: no pip install is attempted at all."""
    fake = _fake_mutagen_module()
    monkeypatch.setitem(sys.modules, "mutagen", fake)
    calls: list[list[str]] = []
    monkeypatch.setattr(
        "subprocess.run",
        lambda argv, **kw: calls.append(list(argv)) or
        subprocess.CompletedProcess(argv, 0, "", ""))
    target = tmp_path / "song.mp3"
    target.write_bytes(b"\xff\xfb\x90\x00" * 64)
    assert RuntimeMediaMixin._write_tags(
        str(target), "Ava", "Amy", "") is True
    assert calls == []
    assert fake._audios[0].saved is True
