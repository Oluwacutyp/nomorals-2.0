"""Wave 111: clock tranche 7 + monotonic in-process TTLs.

Epoch-stamp containers, cross-process tagged stamps, event-log
first-field epochs and ``_now`` helpers are proven wall; plain
containers/tags stay unshaped.  Pure in-process TTL/queue/history
stamps move to monotonic so a wall jump cannot corrupt them.
"""
import time

from nomorals.core.clock import scan_clock_sites


def _cats(path):
    return [s.category for s in scan_clock_sites(path)]


def test_epoch_container_and_plain_container(tmp_path):
    mod = tmp_path / "mod.py"
    mod.write_text(
        "import time\n"
        "def f(self, data, fp, chat):\n"
        "    self._acknowledged[fp] = time.time()\n"
        "    first = dict(data.get('first_run') or {})\n"
        "    first[chat] = time.time()\n"
        "    plain = {}\n"
        "    plain[chat] = time.time()\n")
    assert _cats(mod) == ["wall_timestamp", "wall_timestamp",
                          "wall_unshaped"]


def test_tagged_stamp_and_plain_tag(tmp_path):
    mod = tmp_path / "mod.py"
    mod.write_text(
        "import time\n"
        "def f(q, wid):\n"
        "    q.put(('heartbeat', wid, time.time()))\n"
        "    q.put(('note', wid, time.time()))\n")
    assert _cats(mod) == ["wall_timestamp", "wall_unshaped"]


def test_events_append_and_now_helper(tmp_path):
    mod = tmp_path / "mod.py"
    mod.write_text(
        "import time\n"
        "def _now(clock):\n"
        "    return float(clock() if clock else time.time())\n"
        "class M:\n"
        "    def observe(self, host):\n"
        "        self.events.append((time.time(), host))\n"
        "        self.other.append((time.time(), host))\n")
    assert _cats(mod) == ["wall_timestamp", "wall_timestamp",
                          "wall_unshaped"]


def test_group_role_cache_monotonic(monkeypatch):
    from nomorals.partner import group_roles as gr
    gr.clear_role_cache()
    gr._store("tg", "c1", "u1", "admin")
    monkeypatch.setattr(time, "time", lambda: 9_999_999_999.0)
    assert gr._cached("tg", "c1", "u1") == "admin"
    gr.clear_role_cache()


def test_trust_cache_monotonic(monkeypatch):
    from nomorals.core.trust import SourceTrust
    store = SourceTrust.__new__(SourceTrust)
    store._cache = {"h": (3, 1, time.monotonic())}
    monkeypatch.setattr(time, "time", lambda: 9_999_999_999.0)
    assert store._history("https://h/x") == (3, 1)


def test_power_history_monotonic(monkeypatch):
    from collections import deque

    from nomorals.power.monitor import PowerMonitor, PowerStatus
    mon = PowerMonitor.__new__(PowerMonitor)
    mon._history = deque()
    monkeypatch.setattr(time, "time", lambda: 9_999_999_999.0)
    mon._record_sample(PowerStatus(battery_pct=80.0, thermal_state=None, throttled=False,
                                   ok=True, reasons=[], charging=False,
                                   drain_rate_pct_per_h=1.0))
    assert mon._history
    assert abs(mon._history[0][0] - time.monotonic()) < 5
