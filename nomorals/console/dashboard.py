"""Live status dashboard renderer for the Devon console.

``render_dashboard`` is a pure function: it takes a snapshot dict and returns
the dashboard text. The snapshot is assembled by the entrypoint
(``scripts/run_chat_bot.py``) so this module stays testable without a
running bot.

Snapshot shape (all keys optional — missing sections render as "n/a")::

    {
        "uptime_s": 3723.5,
        "adapters": {"telegram": {"running": True, "received": 12, "sent": 9}, ...},
        "traffic": {"messages": 40, "replies": 32, "errors": 1, "controls": 0},
        "history": [3, 5, 2, ...],          # per-minute inbound counts (sparkline)
        "llm": {"active": "groq", "chain": [...], "health": {...}},
        "scheduler": {"running": True, "jobs": [
            {"name": "briefing", "enabled": True, "next_run": 1760000000.0}, ...]},
        "games": {"players": 7, "active_tables": 2},
        "extras": {"autonomy": "on", "arena": "off"},
        "theme": "ocean",
    }
"""

from __future__ import annotations

import datetime
import time
from typing import Any

from .palette import (
    ACCENT,
    BOLD,
    BRIGHT_WHITE,
    CYAN,
    DIM,
    GREEN,
    MAGENTA,
    RESET,
    SUBTLE,
    TITLE,
    WARN,
    paint,
    strip_ansi,
)
from .themes import Theme, get_theme
from .widgets import gauge, panel, sparkline, table
from .failures import record_failure

_WIDTH = 58


def _resolve_width(width: int | None) -> int:
    """Responsive width: explicit > terminal > default (TUI idiom)."""
    if width:
        return max(40, int(width))
    try:
        import shutil

        return max(40, shutil.get_terminal_size((80, 24)).columns - 2)
    except Exception as e:
        record_failure('dashboard._resolve_width', e)
        return _WIDTH


def _fmt_uptime(seconds: float) -> str:
    seconds = max(0, int(seconds))
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    if days:
        return f"{days}d {hours}h {minutes}m"
    if hours:
        return f"{hours}h {minutes}m {seconds}s"
    if minutes:
        return f"{minutes}m {seconds}s"
    return f"{seconds}s"


def _fmt_ts(ts: float | None) -> str:
    if not ts:
        return "—"
    try:
        dt = datetime.datetime.fromtimestamp(float(ts))
        return dt.strftime("%H:%M")
    except (OSError, OverflowError, ValueError):
        return "—"


def _bar(label: str, value: str, value_color: str = BRIGHT_WHITE) -> str:
    label_p = paint(f"{label:<12}", CYAN)
    return f"  {label_p} {paint(value, value_color)}"


def _rule(title: str, width: int = _WIDTH) -> str:
    t = paint(f" {title} ", TITLE + BOLD)
    fill = "─" * max(2, width - len(strip_ansi(t)) - 2)
    return f"{paint('┌', SUBTLE)}{t}{paint(fill, SUBTLE)}{paint('┐', SUBTLE)}"


def _end(width: int = _WIDTH) -> str:
    return paint("└" + "─" * (width - 2) + "┘", SUBTLE)


def render_dashboard(
    snap: dict[str, Any] | None,
    *,
    color: bool | None = None,
    theme: Theme | None = None,
    bare: bool = False,
    width: int | None = None,
) -> str:
    """Render the full dashboard for ``snap``.

    With ``bare=True`` the outer frame (rule/end borders and hints) is
    skipped — the watch screen draws its own pane borders around it.
    ``width`` overrides the responsive terminal-derived width.
    """
    snap = snap or {}
    theme = theme or get_theme((snap.get("theme") or None))
    w = _resolve_width(width)
    t = lambda s, role: paint(s, theme.get(role, ""), color=color)  # noqa: E731
    lines: list[str] = []
    if not bare:
        lines.append("")
        lines.append(_rule("DEVON · live status", w))

    # ── system ──
    uptime = _fmt_uptime(float(snap.get("uptime_s", 0) or 0))
    lines.append(_bar("uptime", uptime, GREEN))
    extras = snap.get("extras") or {}
    for key in ("autonomy", "arena", "brain"):
        if key in extras:
            val = str(extras[key])
            vc = GREEN if val.lower() in {"on", "up", "ok", "ready"} else SUBTLE
            lines.append(_bar(key, val, vc))

    # ── brain (LLM) ──
    llm = snap.get("llm") or {}
    if llm:
        active = str(llm.get("active") or "—")
        chain = llm.get("chain") or []
        health = llm.get("health") or {}
        bad = [n for n, h in health.items() if isinstance(h, dict) and h.get("cooldown_until")]
        brain_color = GREEN if active and active != "—" else MAGENTA
        lines.append(_bar("brain", f"{active}  ({len(chain)} in chain)", brain_color))
        if bad:
            lines.append(f"    {t('cooling down:', 'warn')} {t(', '.join(bad[:4]), 'subtle')}")

    # ── adapters ──
    adapters = snap.get("adapters") or {}
    lines.append(_bar("adapters", f"{len(adapters)} configured"))
    for name in sorted(adapters):
        info = adapters[name] or {}
        running = bool(info.get("running"))
        dot = paint("●", GREEN) if running else paint("○", SUBTLE)
        recv = info.get("received", "—")
        sent = info.get("sent", "—")
        label = paint(f"{name:<14}", BRIGHT_WHITE)
        lines.append(
            f"    {dot} {label} "
            f"{paint('in', SUBTLE)} {recv} {paint('out', SUBTLE)} {sent}"
        )

    # ── traffic + sparkline ──
    traffic = snap.get("traffic") or {}
    msgs = traffic.get("messages", "—")
    replies = traffic.get("replies", "—")
    errors = traffic.get("errors", 0)
    ctrls = traffic.get("controls", "—")
    err_color = MAGENTA if errors else GREEN
    lines.append(
        _bar(
            "traffic",
            f"{msgs} msgs · {replies} replies · "
            f"{paint(str(errors), err_color + BOLD)} errors · {ctrls} controls",
        )
    )
    history = snap.get("history") or []
    if history:
        lines.append(f"    {paint('activity', CYAN):<21} {sparkline(history, color=color)}")

    # ── scheduler ──
    sched = snap.get("scheduler") or {}
    if sched:
        running = bool(sched.get("running"))
        jobs = sched.get("jobs") or []
        enabled = sum(1 for j in jobs if j.get("enabled", True))
        sdot = paint("●", GREEN) if running else paint("○", SUBTLE)
        lines.append(f"  {paint('scheduler', CYAN):<21} {sdot} {enabled}/{len(jobs)} jobs enabled")
        for job in jobs[:5]:
            name = str(job.get("name") or job.get("id", "?"))[:24]
            nxt = _fmt_ts(job.get("next_run"))
            en = "" if job.get("enabled", True) else paint(" (off)", SUBTLE)
            lines.append(f"    {paint('›', ACCENT)} {name:<24}{en} {paint('next ' + nxt, DIM)}")
        if len(jobs) > 5:
            lines.append(f"    {paint(f'… +{len(jobs) - 5} more', SUBTLE)}")
    else:
        lines.append(_bar("scheduler", "n/a", SUBTLE))

    # ── games ──
    games = snap.get("games") or {}
    if games:
        players = games.get("players", "—")
        tables = games.get("active_tables")
        extra = f" · {tables} active" if tables else ""
        lines.append(_bar("players", f"{players} game profiles{extra}", BRIGHT_WHITE))

    if not bare:
        lines.append(_end(w))
        lines.append(paint("  type 'dashboard --watch' for live mode · 'help' for commands", DIM))
        lines.append("")
    out = "\n".join(lines)
    if color is False:
        return strip_ansi(out)
    return out


def render_status_line(snap: dict[str, Any] | None) -> str:
    """One-line compact status for the ``status`` console command."""
    snap = snap or {}
    uptime = _fmt_uptime(float(snap.get("uptime_s", 0) or 0))
    adapters = snap.get("adapters") or {}
    up = sum(1 for a in adapters.values() if (a or {}).get("running"))
    traffic = snap.get("traffic") or {}
    sched = snap.get("scheduler") or {}
    jobs = sched.get("jobs") or []
    parts = [
        paint("devon", TITLE + BOLD),
        f"up {paint(uptime, GREEN)}",
        f"adapters {paint(f'{up}/{len(adapters)}', GREEN if up else WARN)}",
        f"msgs {paint(str(traffic.get('messages', '—')), CYAN)}",
        f"errors {paint(str(traffic.get('errors', 0)), MAGENTA if traffic.get('errors') else GREEN)}",
        f"jobs {paint(str(len(jobs)), CYAN)}",
    ]
    return " · ".join(parts)


# ── watch-mode views ──────────────────────────────────────────────────────

def render_view(
    snap: dict[str, Any] | None,
    view: str,
    *,
    color: bool | None = None,
    theme: Theme | None = None,
    bare: bool = False,
) -> str:
    """Render one watch-mode view: status | games | jobs | brain | debug.

    ``bare=True`` skips each view's own frame — the watch screen draws
    pane borders itself.
    """
    view = (view or "status").lower()
    if view == "games":
        return render_games_view(snap, color=color, theme=theme, bare=bare)
    if view == "jobs":
        return render_scheduler_view(snap, color=color, theme=theme, bare=bare)
    if view == "brain":
        return render_llm_view(snap, color=color, theme=theme, bare=bare)
    if view == "debug":
        return render_debug_view(snap, color=color, theme=theme, bare=bare)
    if view == "adapters":
        return render_adapters_view(snap, color=color, theme=theme, bare=bare)
    if view == "health":
        return render_health_view(snap, color=color, theme=theme, bare=bare)
    if view == "top":
        return render_top_view(snap, color=color, theme=theme, bare=bare)
    return render_dashboard(snap, color=color, theme=theme, bare=bare)


def render_games_view(
    snap: dict[str, Any] | None,
    *,
    color: bool | None = None,
    theme: Theme | None = None,
    bare: bool = False,
) -> str:
    """Games-focused watch view: tables, players, activity bars."""
    from .widgets import barchart, sparkline

    snap = snap or {}
    theme = theme or get_theme((snap.get("theme") or None))
    t = lambda s, role: paint(s, theme.get(role, ""), color=color)  # noqa: E731
    lines: list[str] = []
    if not bare:
        lines.append("")
        lines.append(_rule("games"))

    games = snap.get("games") or {}
    players = games.get("players", "—")
    tables = games.get("active_tables", 0)
    lines.append(_bar("players", str(players), BRIGHT_WHITE))
    lines.append(_bar("active tables", str(tables), GREEN if tables else SUBTLE))

    # Per-game activity bar chart.
    activity = games.get("activity") or {}
    if activity:
        try:
            items = sorted(
                ((str(k), float(v)) for k, v in activity.items()),
                key=lambda kv: kv[1],
                reverse=True,
            )[:8]
            lines.append("")
            lines.append(f"  {paint('most played', CYAN)}")
            lines.extend(barchart(items, color=color))
        except (TypeError, ValueError):
            lines.append(f"  {paint('(activity data unreadable)', DIM)}")

    # Recent results / top players.
    top = games.get("top_players") or []
    if top:
        lines.append("")
        lines.append(f"  {paint('top players', CYAN)}")
        for i, p in enumerate(top[:5], 1):
            name = str(p.get("name") or p.get("id", "?"))[:20]
            score = p.get("score", p.get("wins", "—"))
            lines.append(
                f"    {paint(str(i), ACCENT)} {paint(name, BRIGHT_WHITE)} "
                f"{paint(str(score), DIM)}"
            )

    # Sparkline of game starts if provided.
    gstarts = games.get("starts_history") or []
    if gstarts:
        lines.append("")
        lines.append(
            f"  {paint('game starts', CYAN):<21} {sparkline(gstarts, color=color)}"
        )
    if not activity and not top and not gstarts:
        lines.append(f"  {paint('(no game activity yet — play a game to light this up)', DIM)}")
    if not bare:
        lines.append(_end())
    out = "\n".join(lines)
    return strip_ansi(out) if color is False else out


def render_scheduler_view(
    snap: dict[str, Any] | None,
    *,
    color: bool | None = None,
    theme: Theme | None = None,
    bare: bool = False,
) -> str:
    """Scheduler-focused watch view: every job, full detail."""
    snap = snap or {}
    theme = theme or get_theme((snap.get("theme") or None))
    lines: list[str] = []
    if not bare:
        lines.append("")
        lines.append(_rule("scheduler"))

    sched = snap.get("scheduler") or {}
    running = bool(sched.get("running"))
    jobs = sched.get("jobs") or []
    enabled = sum(1 for j in jobs if j.get("enabled", True))
    sdot = paint("●", GREEN) if running else paint("○", SUBTLE)
    lines.append(
        f"  {paint('state', CYAN):<12} {sdot} "
        f"{paint('running' if running else 'stopped', GREEN if running else SUBTLE)}"
    )
    lines.append(_bar("jobs", f"{enabled}/{len(jobs)} enabled"))
    if jobs:
        lines.append("")
        for job in jobs[:12]:
            name = str(job.get("name") or job.get("id", "?"))[:26]
            spec = str(job.get("spec") or job.get("schedule") or "")
            nxt = _fmt_ts(job.get("next_run"))
            en = job.get("enabled", True)
            dot = paint("●", GREEN) if en else paint("○", SUBTLE)
            retry = ""
            if job.get("retry_count"):
                retry = paint(f" retrying({job['retry_count']})", WARN)
            dep = ""
            if job.get("depends_on"):
                dep = paint(f" after:{job['depends_on']}", DIM)
            lines.append(
                f"    {dot} {paint(name, BRIGHT_WHITE):<28} "
                f"{paint(spec, DIM)}"
            )
            lines.append(
                f"      {paint('next ' + nxt, CYAN)}{retry}{dep}"
            )
        if len(jobs) > 12:
            lines.append(f"    {paint(f'… +{len(jobs) - 12} more', SUBTLE)}")
    else:
        lines.append(f"  {paint('(no jobs scheduled)', DIM)}")
    if not bare:
        lines.append(_end())
    out = "\n".join(lines)
    return strip_ansi(out) if color is False else out


def render_llm_view(
    snap: dict[str, Any] | None,
    *,
    color: bool | None = None,
    theme: Theme | None = None,
    bare: bool = False,
) -> str:
    """Brain-focused watch view: provider chain, health, active model."""
    from .widgets import barchart

    snap = snap or {}
    theme = theme or get_theme((snap.get("theme") or None))
    lines: list[str] = []
    if not bare:
        lines.append("")
        lines.append(_rule("brain · LLM providers"))

    llm = snap.get("llm") or {}
    active = str(llm.get("active") or "—")
    chain = llm.get("chain") or []
    health = llm.get("health") or {}
    stats = llm.get("stats") or {}

    brain_color = GREEN if active and active != "—" else MAGENTA
    lines.append(_bar("active", active, brain_color))
    lines.append("")
    lines.append(f"  {paint('provider chain', CYAN)}")
    for i, name in enumerate(chain):
        h = health.get(name) if isinstance(health, dict) else None
        cooling = bool(isinstance(h, dict) and h.get("cooldown_until"))
        if cooling:
            dot, state = paint("◌", WARN), paint("cooling down", WARN)
        elif str(name) == active:
            dot, state = paint("●", GREEN), paint("active", GREEN)
        else:
            dot, state = paint("●", SUBTLE), paint("standby", SUBTLE)
        lines.append(f"    {dot} {paint(str(name), BRIGHT_WHITE):<20} {state}")

    # Per-provider call counts as bars.
    calls = {}
    for name in chain:
        c = stats.get(name) if isinstance(stats, dict) else None
        if isinstance(c, dict) and c.get("calls"):
            calls[str(name)] = float(c["calls"])
        elif isinstance(c, (int, float)):
            calls[str(name)] = float(c)
    if calls:
        lines.append("")
        lines.append(f"  {paint('calls', CYAN)}")
        lines.extend(
            barchart(sorted(calls.items(), key=lambda kv: -kv[1]),
                     color=color, bar_color=GREEN)
        )
    if not chain:
        lines.append(f"  {paint('(no providers configured)', DIM)}")
    if not bare:
        lines.append(_end())
    out = "\n".join(lines)
    return strip_ansi(out) if color is False else out


def render_debug_view(
    snap: dict[str, Any] | None,
    *,
    color: bool | None = None,
    theme: Theme | None = None,
    bare: bool = False,
) -> str:
    """Debug-focused watch view: log tail, level counts, slow ops, LLM calls.

    Fed by :class:`nomorals.console.debug.DebugHub` — the watch screen
    installs it automatically, so the pane fills as soon as watch mode
    starts. With ``bare=True`` the outer frame is skipped (the watch
    screen draws its own pane borders).
    """
    from .debug import DebugHub
    from .widgets import barchart

    snap = snap or {}
    theme = theme or get_theme((snap.get("theme") or None))
    lines: list[str] = []
    if not bare:
        lines.append("")
        lines.append(_rule("debug · telemetry"))

    stats = DebugHub.stats()
    captured = stats["captured"]
    err = stats["errors"]
    warn = stats["warnings"]
    err_c = WARN + BOLD if err else SUBTLE
    warn_c = WARN if warn else SUBTLE
    level_legend = (
        f"{paint('ERRO', WARN + BOLD, color=color)} "
        f"{paint('WARN', WARN, color=color)} "
        f"{paint('INFO', SUBTLE, color=color)} "
        f"{paint('DEBU', DIM, color=color)}"
    )
    lines.append(
        _bar(
            "telemetry",
            f"{captured} logs · "
            f"{paint(str(err), err_c)} errors · "
            f"{paint(str(warn), warn_c)} warnings",
        )
    )
    lines.append(f"    {level_legend}")

    # ── noisiest loggers ──
    top = DebugHub.top_loggers(5)
    if top:
        lines.append("")
        lines.append(f"  {paint('noisiest loggers', CYAN)}")
        lines.extend(
            barchart([(name, float(cnt)) for name, cnt in top],
                     color=color, bar_color=MAGENTA, width=14)
        )

    # ── recent log lines ──
    lines.append("")
    lines.append(f"  {paint('recent logs', CYAN)}")
    recent = DebugHub.recent(10)
    if recent:
        for ts, level, logger_name, msg in recent[-10:]:
            tstr = datetime.datetime.fromtimestamp(ts).strftime("%H:%M:%S")
            if level in {"ERROR", "CRITICAL"}:
                lc = paint(level[:4], WARN + BOLD)
            elif level == "WARNING":
                lc = paint(level[:4], WARN)
            elif level == "DEBUG":
                lc = paint(level[:4], DIM)
            else:
                lc = paint(level[:4], SUBTLE)
            short_logger = logger_name.split(".")[-1][:16]
            text = " ".join(msg.split())
            if len(text) > 72:
                text = text[:69] + "…"
            lines.append(
                f"    {paint(tstr, DIM)} {lc} "
                f"{paint(short_logger, ACCENT)} {text}"
            )
    else:
        lines.append(
            f"    {paint('(capturing — logs appear here while watch mode runs)', DIM)}"
        )

    # ── slowest operations ──
    lines.append("")
    lines.append(f"  {paint('slowest ops', CYAN)}")
    slow = DebugHub.slow_ops()[:6]
    if slow:
        lines.extend(
            barchart(
                [(str(e["name"])[:30], float(e["duration_s"])) for e in slow],
                color=color, bar_color=WARN, width=14,
            )
        )
    else:
        lines.append(f"    {paint('(none recorded)', DIM)}")

    # ── LLM call traces ──
    lines.append("")
    lines.append(f"  {paint('LLM calls', CYAN)}")
    calls = DebugHub.llm_calls(8)
    if calls:
        for call in calls:
            tstr = datetime.datetime.fromtimestamp(call["ts"]).strftime("%H:%M:%S")
            ok = call["success"]
            mark = paint("✓", GREEN) if ok else paint("✗", WARN + BOLD)
            prov = str(call["provider"])[:16]
            op = str(call["operation"])[:12]
            lat = call["latency_s"]
            latc = WARN + BOLD if lat >= 10 else (WARN if lat >= 3 else SUBTLE)
            err_txt = ""
            if not ok and call.get("error"):
                err_txt = f" {paint(str(call['error'])[:36], DIM)}"
            lines.append(
                f"    {paint(tstr, DIM)} {mark} "
                f"{paint(prov, BRIGHT_WHITE):<18} {paint(op, CYAN):<14} "
                f"{paint(f'{lat:.2f}s', latc)}{err_txt}"
            )
    else:
        lines.append(f"    {paint('(no LLM calls recorded)', DIM)}")

    if not bare:
        lines.append(_end())
    out = "\n".join(lines)
    return strip_ansi(out) if color is False else out


def render_adapters_view(
    snap: dict[str, Any] | None,
    *,
    color: bool | None = None,
    theme: Theme | None = None,
    bare: bool = False,
    width: int | None = None,
) -> str:
    """Adapter drill-down (lazydocker detail-pane idiom): per-adapter table.

    Traffic share rendered as btop-style gauges, so the busiest adapter
    is visible at a glance instead of read from numbers.
    """
    snap = snap or {}
    theme = theme or get_theme((snap.get("theme") or None))
    w = _resolve_width(width)
    lines: list[str] = []
    if not bare:
        lines.append("")
        lines.append(_rule("adapters · detail", w))

    adapters = snap.get("adapters") or {}
    if not adapters:
        lines.append(f"  {paint('(no adapters configured)', DIM, color=color)}")
    else:
        total_in = sum(
            (a or {}).get("received", 0) if isinstance((a or {}).get("received"), (int, float)) else 0
            for a in adapters.values()
        ) or 1
        rows = []
        for name in sorted(adapters):
            info = adapters[name] or {}
            running = bool(info.get("running"))
            recv = info.get("received", "—")
            sent = info.get("sent", "—")
            share = (
                float(info.get("received", 0)) / total_in
                if isinstance(info.get("received"), (int, float)) else 0.0
            )
            rows.append([
                f'{"●" if running else "○"} {name}',
                str(recv),
                str(sent),
                gauge(share, width=10, color=color),
            ])
        lines.extend(
            f"  {ln}" for ln in table(
                ["adapter", "in", "out", "share of inbound"],
                rows, color=color, max_width=w - 4,
            )
        )
    if not bare:
        lines.append(_end(w))
    out = "\n".join(lines)
    return strip_ansi(out) if color is False else out


def render_health_view(
    snap: dict[str, Any] | None,
    *,
    color: bool | None = None,
    theme: Theme | None = None,
    bare: bool = False,
    width: int | None = None,
) -> str:
    """System health (btop widget-grid idiom): errors, log rate, slow ops.

    Fed by :class:`nomorals.console.debug.DebugHub` — install it (the
    watch screen does this automatically) for live numbers.
    """
    from .debug import DebugHub
    from .widgets import barchart, columns_chart

    snap = snap or {}
    theme = theme or get_theme((snap.get("theme") or None))
    w = _resolve_width(width)
    lines: list[str] = []
    if not bare:
        lines.append("")
        lines.append(_rule("health · system", w))

    stats = DebugHub.stats()
    traffic = snap.get("traffic") or {}
    msgs = traffic.get("errors", 0)
    total = max(1, int(traffic.get("messages", 0) or 0))
    err_ratio = min(1.0, (stats["errors"] + int(msgs or 0)) / max(1, stats["captured"] + total))

    lines.append(f"  {paint('error ratio', CYAN, color=color)}")
    lines.append(f"  {gauge(err_ratio, width=min(30, w - 20), color=color, warn_at=0.05, crit_at=0.2)}")
    lines.append("")
    log_rate = f"{stats['log_rate_s']:.2f}/s"
    lines.append(
        f"  {paint('log rate', CYAN, color=color)}  "
        f"{paint(log_rate, BRIGHT_WHITE, color=color)}  "
        f"{paint('telemetry', CYAN, color=color)}  "
        f"{paint(str(stats['captured']), BRIGHT_WHITE, color=color)} logs · "
        f"{paint(str(stats['exceptions']), WARN if stats['exceptions'] else SUBTLE, color=color)} exceptions"
    )

    # Log-volume histogram as vertical columns (lnav histogram idiom).
    hist = DebugHub.histogram(n=24, bucket_s=60)
    err_series = hist["series"]["ERROR"]
    if any(err_series):
        lines.append("")
        lines.append(f"  {paint('errors / minute (last 24m)', CYAN, color=color)}")
        lines.extend(
            f"  {ln}" for ln in columns_chart(err_series, height=4, color=color, bar_color=WARN)
        )

    slow = DebugHub.slow_ops()[:5]
    if slow:
        lines.append("")
        lines.append(f"  {paint('slowest ops', CYAN, color=color)}")
        lines.extend(
            barchart([(str(e["name"])[:28], float(e["duration_s"])) for e in slow],
                     color=color, bar_color=WARN, width=12)
        )
    if not bare:
        lines.append(_end(w))
    out = "\n".join(lines)
    return strip_ansi(out) if color is False else out


def render_top_view(
    snap: dict[str, Any] | None,
    *,
    color: bool | None = None,
    theme: Theme | None = None,
    bare: bool = False,
    width: int | None = None,
) -> str:
    """``top`` for the bot (htop idiom): adapters by traffic, noisiest loggers."""
    from .debug import DebugHub
    from .widgets import barchart

    snap = snap or {}
    theme = theme or get_theme((snap.get("theme") or None))
    w = _resolve_width(width)
    lines: list[str] = []
    if not bare:
        lines.append("")
        lines.append(_rule("top · activity", w))

    adapters = snap.get("adapters") or {}
    traffic_rows = []
    for name in sorted(adapters):
        info = adapters[name] or {}
        recv = info.get("received", 0)
        sent = info.get("sent", 0)
        if isinstance(recv, (int, float)) and isinstance(sent, (int, float)):
            traffic_rows.append((name, float(recv + sent)))
    traffic_rows.sort(key=lambda kv: kv[1], reverse=True)
    lines.append(f"  {paint('adapters by traffic', CYAN, color=color)}")
    if traffic_rows:
        lines.extend(barchart(traffic_rows[:8], color=color, width=14))
    else:
        lines.append(f"    {paint('(no traffic yet)', DIM, color=color)}")

    top = DebugHub.top_loggers(8)
    lines.append("")
    lines.append(f"  {paint('noisiest loggers', CYAN, color=color)}")
    if top:
        lines.extend(
            barchart([(name, float(cnt)) for name, cnt in top], color=color,
                     bar_color=MAGENTA, width=14)
        )
    else:
        lines.append(f"    {paint('(telemetry not installed — open watch mode)', DIM, color=color)}")
    if not bare:
        lines.append(_end(w))
    out = "\n".join(lines)
    return strip_ansi(out) if color is False else out


def render_summary(
    snap: dict[str, Any] | None,
    *,
    color: bool | None = None,
    theme: Theme | None = None,
) -> str:
    """Compact card for ``export``: one panel with the key numbers."""
    snap = snap or {}
    theme = theme or get_theme((snap.get("theme") or None))
    uptime = _fmt_uptime(float(snap.get("uptime_s", 0) or 0))
    adapters = snap.get("adapters") or {}
    up = sum(1 for a in adapters.values() if (a or {}).get("running"))
    traffic = snap.get("traffic") or {}
    llm = snap.get("llm") or {}
    body = [
        f"uptime    {uptime}",
        f"adapters  {up}/{len(adapters)} running",
        f"messages  {traffic.get('messages', '—')} in · {traffic.get('replies', '—')} out",
        f"errors    {traffic.get('errors', 0)}",
        f"brain     {llm.get('active') or '—'}",
    ]
    return "\n".join(panel(body, title="devon · summary", color=color))


def render_statusbar(
    snap: dict[str, Any] | None,
    view: str = "status",
    *,
    unread: int = 0,
    color: bool | None = None,
) -> str:
    """One-line bottom status bar for watch mode."""
    snap = snap or {}
    uptime = _fmt_uptime(float(snap.get("uptime_s", 0) or 0))
    traffic = snap.get("traffic") or {}
    msgs = traffic.get("messages", 0)
    errors = traffic.get("errors", 0)
    games = snap.get("games") or {}
    tables = games.get("active_tables", 0)
    llm = snap.get("llm") or {}
    active = str(llm.get("active") or "—")

    parts = [
        f"{paint('⏱', CYAN, color=color)} {paint(uptime, BRIGHT_WHITE, color=color)}",
        f"{paint('📨', CYAN, color=color)} {paint(str(msgs), BRIGHT_WHITE, color=color)}",
        f"{paint('🎮', CYAN, color=color)} {paint(str(tables), BRIGHT_WHITE, color=color)}",
        f"{paint('🧠', CYAN, color=color)} {paint(active, GREEN if active != '—' else MAGENTA, color=color)}",
    ]
    if errors:
        parts.append(
            f"{paint('⚠', WARN, color=color)} "
            f"{paint(str(errors), WARN + BOLD, color=color)}"
        )
    if unread:
        parts.append(
            f"{paint('📬', WARN, color=color)} "
            f"{paint(f'{unread} new', WARN + BOLD, color=color)}"
        )
    keys = paint("[1-4] views · d debug · q quit", DIM, color=color)
    return "  ".join(parts) + "    " + keys


__all__ = [
    'render_dashboard',
    'render_status_line',
    'render_view',
    'render_games_view',
    'render_scheduler_view',
    'render_llm_view',
    'render_debug_view',
    'render_adapters_view',
    'render_health_view',
    'render_top_view',
    'render_summary',
    'render_statusbar',
]
