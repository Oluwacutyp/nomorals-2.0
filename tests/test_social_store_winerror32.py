"""The data/social stores survive a sibling process holding the
file (owner report 2026-12-06): _group_surface_turn recorded
WinError 32 eight times — the bot AND the userbot share
<workspace>/data/social/groups.json, and GroupStore.save() writes
a FIXED ".tmp" then replaces it. On Windows the sibling's open
handle makes both the tmp write and the replace fail, and save()
raises, killing the whole group turn. FederationStore and BanList
share the identical shape (same box, same race).

The fix: a unique tmp per save (mkstemp discipline) + a bounded
retry on PermissionError for the replace. The failure after
retries still raises — the in-memory data survives to the next
save, but a save that silently swallowed the error would lie
about durability.

These tests run on Linux, where an open file does not block a
replace — so the Windows lock is simulated by patching
os.replace (the call Path.replace makes under the hood), and the
tmp collision by recording the tmp paths. The retry and
unique-tmp tests are the deterministic failing-first signal;
the concurrency test is the live shape.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path

import pytest

from nomorals.community.federations import FederationStore
from nomorals.community.welcome_moderation import BanList
from nomorals.social.chat.group_surface import GroupStore

STORE_CASES = [
    ("groups", GroupStore, "groups.json"),
    ("federations", FederationStore, "federations.json"),
    ("bans", BanList, "bans.json"),
]


def _make_store(kind, path):
    if kind == "groups":
        store = GroupStore(Path(path))
        store.data = {"g1": {"settings": {}, "members": {},
                             "changes": [], "audit": [],
                             "join_requests": {},
                             "acceptance_state": {}}}
        return store
    if kind == "federations":
        return FederationStore(Path(path))
    return BanList(Path(path))


@pytest.mark.parametrize("kind,cls,filename", STORE_CASES)
def test_save_uses_unique_tmp_per_call(
        tmp_path, monkeypatch, kind, cls, filename):
    """Two sequential saves use DIFFERENT tmp files: a fixed
    ".tmp" is the cross-process collision (two runtimes truncate
    and replace the same tmp)."""
    store = _make_store(kind, tmp_path / filename)
    seen: list[str] = []
    real_mkstemp = tempfile.mkstemp

    def _recording(*a, **kw):
        fd, name = real_mkstemp(*a, **kw)
        seen.append(name)
        return fd, name

    monkeypatch.setattr(tempfile, "mkstemp", _recording)
    store.save()
    store.save()
    assert len(seen) == 2, seen
    assert seen[0] != seen[1], seen


@pytest.mark.parametrize("kind,cls,filename", STORE_CASES)
def test_save_retries_locked_replace(
        tmp_path, monkeypatch, kind, cls, filename):
    """The replace hits a held file twice (the sibling's open
    handle) then succeeds: save() retries and lands instead of
    killing the turn."""
    store = _make_store(kind, tmp_path / filename)
    real_replace = os.replace
    attempts = {"n": 0}

    def _flaky(src, dst):
        attempts["n"] += 1
        if attempts["n"] <= 2:
            raise PermissionError(
                "[WinError 32] The process cannot access the file "
                "because it is being used by another process")
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", _flaky)
    store.save()
    assert attempts["n"] == 3
    assert json.loads((tmp_path / filename).read_text()) is not None


@pytest.mark.parametrize("kind,cls,filename", STORE_CASES)
def test_save_raises_after_retries_exhausted(
        tmp_path, monkeypatch, kind, cls, filename):
    """Guard, not failing-first: a lock that never clears still
    raises (no silent swallow — a save that lies about
    durability is worse than a loud turn failure), and no tmp
    file is left behind."""
    store = _make_store(kind, tmp_path / filename)

    def _always_locked(src, dst):
        raise PermissionError(
            "[WinError 32] The process cannot access the file "
            "because it is being used by another process")

    monkeypatch.setattr(os, "replace", _always_locked)
    with pytest.raises(PermissionError):
        store.save()
    # mkstemp leftovers carry the target's name as a prefix
    # ("groups.json.XXXXXXXX") — no tmp file may remain.
    leftovers = [p for p in tmp_path.iterdir()
                 if p.name.startswith(filename + ".")]
    assert leftovers == [], leftovers


def test_group_store_concurrent_saves_stay_valid(tmp_path):
    """The live shape: 8 threads saving the same store. Every
    save lands and the file is valid JSON at the end (a shared
    fixed tmp tears it)."""
    store = _make_store("groups", tmp_path / "groups.json")
    errors: list[BaseException] = []

    def _saver(n: int) -> None:
        try:
            for i in range(30):
                store.data = {
                    f"g{n}": {"settings": {"n": i}, "members": {},
                              "changes": [], "audit": [],
                              "join_requests": {},
                              "acceptance_state": {}}}
                store.save()
        except BaseException as exc:  # noqa: BLE001 - collected
            errors.append(exc)

    threads = [threading.Thread(target=_saver, args=(n,))
               for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == [], errors[:1]
    json.loads((tmp_path / "groups.json").read_text(encoding="utf-8"))
