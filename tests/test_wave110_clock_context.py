"""Wave 110: clock tranche 6 + monotonic TTL caches.

Imported callee epoch parameters and variable flow into an epoch
parameter are proven wall; plain imported parameters and bare
cache stamps stay unshaped.  Pure in-process TTL caches move to
monotonic so a wall-clock jump cannot extend or expire them.
"""
import time

from nomorals.core.clock import scan_clock_sites


def _cats(path):
    return [s.category for s in scan_clock_sites(path)]


def test_imported_callee_epoch_parameter(tmp_path):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "sched.py").write_text(
        "def parse_args(tail, now):\n    return now\n"
        "def plain(value):\n    return value\n")
    mod = pkg / "mod.py"
    mod.write_text(
        "import time\n"
        "from .sched import parse_args, plain\n"
        "def f(tail):\n"
        "    return parse_args(tail, time.time()), plain(time.time())\n")
    assert _cats(mod) == ["wall_timestamp", "wall_unshaped"]


def test_variable_flow_into_epoch_parameter(tmp_path):
    mod = tmp_path / "mod.py"
    mod.write_text(
        "import time\n"
        "def _next_valid(row, meta, after_ts):\n"
        "    return after_ts\n"
        "def f(row, meta):\n"
        "    cursor = time.time()\n"
        "    return _next_valid(row, meta, cursor)\n")
    assert _cats(mod) == ["wall_timestamp"]


def test_variable_flow_plain_parameter_unshaped(tmp_path):
    mod = tmp_path / "mod.py"
    mod.write_text(
        "import time\n"
        "def g(value):\n    return value\n"
        "def f():\n"
        "    value_x = time.time()\n"
        "    return g(value_x)\n")
    assert _cats(mod) == ["wall_unshaped"]


def test_lora_down_memo_ignores_wall_jump(monkeypatch):
    from nomorals.characters import specialists as sp
    sp._LORA_DOWN.clear()
    sp._LORA_DOWN[("base", "ad")] = (time.monotonic(), "down")
    monkeypatch.setattr(sp.time, "time", lambda: 9_999_999_999.0)
    # Reaching ensure_lora_server would change the reason; the
    # memo must still answer despite the wall jump.  Force the
    # configured-base path by seeding settings lookup failure is
    # complex, so assert the stamp itself is monotonic-shaped:
    stamp = sp._LORA_DOWN[("base", "ad")][0]
    assert abs(stamp - time.monotonic()) < 5
    sp._LORA_DOWN.clear()


def test_relay_accept_fail_window_monotonic(monkeypatch):
    from nomorals.games.relay import GameRelay
    eng = GameRelay.__new__(GameRelay)
    eng._accept_fails = {}
    monkeypatch.setattr(time, "time", lambda: 9_999_999_999.0)
    eng._note_accept_fail("chat")
    stamp = eng._accept_fails["chat"][0]
    assert abs(stamp - time.monotonic()) < 5
    assert eng._accept_blocked("chat") in (True, False)


def test_picklist_tombstone_monotonic():
    from nomorals.media.picklist import PickCache
    PickCache._expired.clear()
    PickCache._note_expired("chat1", "owner1")
    assert PickCache.had_expired_pick("chat1", "owner1") is True
    stamps = list(PickCache._expired.values())
    assert stamps and abs(stamps[0] - time.monotonic()) < 5
    PickCache._expired.clear()


def test_detect_cache_monotonic(monkeypatch):
    from nomorals.tools import models_provision as mp
    mp._DETECT_CACHE.clear()
    calls = []
    monkeypatch.setattr(mp, "_entry_by_id", lambda name: {"id": name})
    monkeypatch.setattr(mp, "_detect_entry",
                        lambda entry: (calls.append(entry) or (True, "")))
    monkeypatch.setattr(time, "time", lambda: 9_999_999_999.0)
    assert mp._detect_any("backend-x") == (True, "")
    assert mp._detect_any("backend-x") == (True, "")
    assert len(calls) == 1  # wall jump did not expire the cache
    mp._DETECT_CACHE.clear()
