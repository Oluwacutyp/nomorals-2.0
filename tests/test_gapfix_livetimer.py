"""Live progress timer ticks every second (gapfix151).

Owner report 2026-11-25: the live-edited timer showed 1s, then 2s/3s/4s
never appeared — the next visible value was 6s. Measured root cause
(see SURVEY.md): three stacked cadences — the reporter ticker ran every
5s (tick_s=5.0 at both live sites) and BOTH edit gates (reporter +
adapter) allowed at most one edit per 3s (DEFAULT_EDIT_INTERVAL_S).
The render itself costs ~10us, so Python is not the bottleneck and no
rewrite is needed: the fix moves the ticker and both gates to 1s, the
finest Telegram allows per message.

These tests pin the 1s cadence end to end (fake clock, no network).
Each display is proven separately — the timer, the download
tracker, and the countdown — because the shared gate alone is not
the proof: the timer's design and the download's design are
different, and a generic render would mix them up. On the pristine
base the gate, ticker, call-site, tracker and countdown tests fail;
only the render-cost guard passes there (the guard pins behaviour
that must not change).
"""
from __future__ import annotations

import time
from itertools import pairwise
from pathlib import Path

from nomorals.core.progress_events import DOWNLOADING, ProgressTracker
from nomorals.social.chat.confirm_live import DEFAULT_TICK_S, with_countdown
from nomorals.social.chat.progress import SPIN_FRAMES, ProgressReporter
from nomorals.social.chat.progress_throttle import DEFAULT_EDIT_INTERVAL_S, ProgressThrottler

try:
    from nomorals.social.chat.progress import LIVE_TICK_S
except ImportError:  # pristine: the constant does not exist yet
    LIVE_TICK_S = None  # type: ignore[assignment]


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def _shown_elapsed(texts: list[str]) -> list[str]:
    """Header elapsed tokens of the live (non-terminal) renders."""
    out = []
    for text in texts:
        if text and text[0] in SPIN_FRAMES:
            out.append(text.split("\n")[0].rsplit("·", 1)[-1].strip())
    return out


def test_default_edit_interval_is_one_second() -> None:
    assert DEFAULT_EDIT_INTERVAL_S == 1.0


def test_live_tick_is_one_second() -> None:
    assert LIVE_TICK_S == 1.0


def test_adapter_gate_allows_one_edit_per_second() -> None:
    clock = _Clock()
    gate = ProgressThrottler(clock=clock)
    assert gate.should_edit("a") is True      # t=0.0, first edit
    clock.now = 0.5
    assert gate.should_edit("b") is False     # too soon
    clock.now = 1.0
    assert gate.should_edit("c") is True      # 1s elapsed: allowed
    clock.now = 1.5
    assert gate.should_edit("d") is False
    clock.now = 2.0
    assert gate.should_edit("e") is True


def test_reporter_ticks_every_second() -> None:
    clock = _Clock()
    seen: list[str] = []
    rep = ProgressReporter(seen.append, title="🌐 Proxy lab",
                           clock=clock, tick_s=LIVE_TICK_S)
    clock.now = 1.0
    rep.milestone("scraping free lists…")
    for t in (2.0, 3.0, 4.0, 5.0, 6.0):
        clock.now = t
        rep.tick()
    # Every second visible, none skipped: 0s, 1s, 2s, 3s, 4s, 5s.
    assert _shown_elapsed(seen) == ["0s", "1s", "2s", "3s", "4s", "5s"]


def test_double_gate_still_ticks_every_second() -> None:
    """Reporter gate + adapter gate, both at the default: no second lost."""
    clock = _Clock()
    adapter_gate = ProgressThrottler(clock=clock)

    def emit(text: str) -> None:
        if adapter_gate.should_edit(text):
            seen.append(text)

    seen: list[str] = []
    rep = ProgressReporter(emit, title="🌐 Proxy lab",
                           clock=clock, tick_s=LIVE_TICK_S)
    clock.now = 1.0
    rep.milestone("scraping free lists…")
    for t in (2.0, 3.0, 4.0, 5.0, 6.0):
        clock.now = t
        rep.tick()
    shown = _shown_elapsed(seen)
    assert shown == ["0s", "1s", "2s", "3s", "4s", "5s"]
    # No gap bigger than one second between consecutive shown values.
    values = [int(v[:-1]) for v in shown]
    assert all(b - a == 1 for a, b in pairwise(values))


def test_ticker_thread_runs_at_live_tick() -> None:
    seen: list[str] = []
    rep = ProgressReporter(seen.append, title="job", tick_s=LIVE_TICK_S)
    assert rep._tick_s == 1.0
    rep.milestone("step one")
    assert rep._ticker is not None
    assert rep._ticker.is_alive()
    rep.finish("done")
    assert rep._ticker is not None
    rep._ticker.join(timeout=2.0)
    assert not rep._ticker.is_alive()


def test_render_cost_is_microseconds_not_the_bottleneck() -> None:
    """Guards the measurement behind the fix: one tick() costs ~10us,
    so the skipped seconds were the cadence, never Python speed."""
    clock = _Clock()
    seen: list[str] = []
    rep = ProgressReporter(seen.append, title="job", clock=clock, tick_s=0)
    clock.now = 1.0
    rep.milestone("step one")
    n = 2000
    start = time.perf_counter()
    for i in range(n):
        clock.now = 1.0 + i * 0.001
        rep.tick()
    mean_us = (time.perf_counter() - start) / n * 1e6
    assert mean_us < 1000.0, f"render too slow: {mean_us:.1f} us/tick"


def test_live_call_sites_use_live_tick() -> None:
    """Both production reporters (proxy lab, nav) tick at LIVE_TICK_S."""
    root = Path(__file__).resolve().parents[1]
    for rel in ("nomorals/agents/partner/runtime_system.py",
                "nomorals/agents/partner/runtime_group.py"):
        text = (root / rel).read_text(encoding="utf-8")
        assert "tick_s=LIVE_TICK_S" in text, rel
        assert "tick_s=5.0" not in text, rel


def test_download_tracker_default_interval_is_one_second() -> None:
    """The download display's own cadence: byte renders land every
    second by default, not every two."""
    assert ProgressTracker("op-test").min_render_interval_s == 1.0


def test_download_tracker_renders_every_second() -> None:
    """Download renders at its own steps: stage render at 0s, then a
    byte render every second — 0, 1, 2, 3, 4, 5, 6, never 0, 2, 4, 6."""
    clock = _Clock()
    rendered: list[float] = []
    tracker = ProgressTracker(
        "op-test", title="song", clock=clock,
        on_event=lambda ev: rendered.append(ev.mono))
    clock.now = 0.0
    tracker.set_stage(DOWNLOADING)
    for step in range(1, 13):
        clock.now = step * 0.5
        tracker.report_bytes(step * 500, 6000)
    assert [round(t, 1) for t in rendered] == [
        0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0]


def test_countdown_tick_is_one_second() -> None:
    """The countdown's own cadence: a fresh remaining-time line every
    second, not one per 5s."""
    assert DEFAULT_TICK_S == 1.0
    lines = [with_countdown("confirm?", "delete", 60.0, float(t))
             for t in range(7)]
    assert len(set(lines)) == 7
