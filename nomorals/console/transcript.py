"""Session transcript export + accessible plain-text rendering.

The console specialists render for a live terminal; this organ
renders for everywhere else — the audit trail, the demo, the
screen reader, the pipe:

* ``export_transcript`` — a recorded session (``SessionRecorder``
  events or plain dicts) as Markdown, JSON or plain text, in
  record order, ANSI stripped, timestamps humanised.
* ``plain_summary`` — a dashboard snapshot as accessible plain
  text: no ANSI, no box-drawing dependence, labelled lines a
  screen reader or a log file can consume (``NO_COLOR``/pipe
  posture for the whole department).
* ``render_many`` — many transcripts/summaries in parallel lanes
  (per-session FIFO keys, owner lane available), order preserved.
* ``demo`` / ``doctor`` / ``main`` — standalone proof surface:
  ``python -m nomorals.console.transcript demo|doctor|json`` runs
  hermetically (no terminal takeover, no network, no credentials)
  and records true-label department learning.

Owner sovereignty: export format/width are owner choices; nothing
is filtered or redacted by this organ — what was recorded is what
exports.
"""

from __future__ import annotations

import argparse
import json
import time
from typing import Any, Iterable, Optional, Sequence

from .palette import strip_ansi, truncate_visible

__all__ = [
    "demo", "doctor", "export_transcript", "main", "plain_summary",
    "render_many", "transcript_stats",
]

_FORMATS = ("markdown", "json", "plain")


def _events_of(source: Any) -> list[dict[str, Any]]:
    """Normalise a recorder / event iterable to event dicts."""
    if hasattr(source, "events"):
        return list(source.events())
    return [dict(e) for e in (source or []) if isinstance(e, dict)]


def _fmt_ts(ts: Any) -> str:
    """Epoch → HH:MM:SS local, honest blank for missing stamps."""
    try:
        value = float(ts or 0)
    except (TypeError, ValueError):
        return ""
    return time.strftime("%H:%M:%S", time.localtime(value)) if value else ""


def _payload_text(payload: Any) -> str:
    """One payload as single-line plain text (ANSI stripped)."""
    if payload is None:
        return ""
    if isinstance(payload, str):
        return strip_ansi(payload).strip()
    return strip_ansi(json.dumps(payload, default=str, sort_keys=True))


def export_transcript(source: Any, *, format: str = "markdown",
                      title: str = "console session",
                      width: int = 0) -> str:
    """Export a recorded session as markdown / json / plain text.

    ``width`` > 0 truncates each rendered line to that many
    display cells (narrow-terminal / log posture); 0 = unlimited,
    the owner's call.
    """
    fmt = str(format or "markdown").strip().lower()
    if fmt not in _FORMATS:
        raise ValueError(
            f"unknown transcript format {format!r} "
            f"(one of {', '.join(_FORMATS)})")
    events = _events_of(source)
    if fmt == "json":
        return json.dumps(
            {"title": title, "events": events,
             "stats": transcript_stats(events)},
            indent=2, default=str)
    lines: list[str] = []
    if fmt == "markdown":
        lines += [f"# {title}", "",
                  f"{len(events)} events, record order.", ""]
    else:
        lines += [title, f"{len(events)} events, record order.", ""]
    for event in events:
        stamp = _fmt_ts(event.get("ts"))
        kind = str(event.get("kind") or "event")
        text = _payload_text(event.get("payload"))
        seq = event.get("seq", "")
        if fmt == "markdown":
            line = f"- `[{stamp}]` **{kind}**"
            if text:
                line += f" — {text}"
        else:
            line = f"[{stamp}] #{seq} {kind}"
            if text:
                line += f": {text}"
        if width and width > 0:
            line = truncate_visible(line, int(width))
        lines.append(line)
    return "\n".join(lines) + "\n"


def transcript_stats(source: Any) -> dict[str, Any]:
    """Event counts by kind + span (metrics/observability)."""
    events = _events_of(source)
    by_kind: dict[str, int] = {}
    for event in events:
        kind = str(event.get("kind") or "event")
        by_kind[kind] = by_kind.get(kind, 0) + 1
    stamps = [float(e["ts"]) for e in events
              if isinstance(e.get("ts"), (int, float)) and e["ts"]]
    return {"events": len(events),
            "by_kind": dict(sorted(by_kind.items())),
            "span_s": round(max(stamps) - min(stamps), 3)
            if len(stamps) >= 2 else 0.0}


def plain_summary(snapshot: dict[str, Any] | None, *,
                  width: int = 0) -> str:
    """Accessible plain-text summary of a dashboard snapshot.

    Labelled lines, no ANSI, no box drawing: consumable by screen
    readers, pipes, logs and ``NO_COLOR`` terminals alike.  Unknown
    snapshot shapes degrade to a JSON line, never a crash.
    """
    snap = snapshot or {}
    lines = ["console status (plain text)"]
    if not isinstance(snap, dict) or not snap:
        lines.append("snapshot: empty")
        return "\n".join(lines) + "\n"
    uptime = snap.get("uptime_s")
    if isinstance(uptime, (int, float)):
        lines.append(f"uptime: {int(uptime // 60)} minutes")
    llm = snap.get("llm") or {}
    if isinstance(llm, dict) and llm.get("active"):
        lines.append(f"brain: {llm['active']}")
    traffic = snap.get("traffic") or {}
    if isinstance(traffic, dict) and traffic.get("messages") is not None:
        lines.append(f"messages: {traffic['messages']}")
    for key in sorted(snap):
        if key in ("uptime_s", "llm", "traffic"):
            continue
        value = snap[key]
        if isinstance(value, (str, int, float, bool)):
            lines.append(f"{key}: {value}")
        elif isinstance(value, dict):
            inner = ", ".join(
                f"{k}={v}" for k, v in sorted(value.items())
                if isinstance(v, (str, int, float, bool)))
            if inner:
                lines.append(f"{key}: {inner}")
        elif isinstance(value, (list, tuple)):
            lines.append(f"{key}: {len(value)} items")
    out = [strip_ansi(line) for line in lines]
    if width and width > 0:
        out = [truncate_visible(line, int(width)) for line in out]
    return "\n".join(out) + "\n"


def render_many(sources: Iterable[Any], *, format: str = "markdown",
                workers: int | None = None,
                owner: bool = False) -> list[str]:
    """Export many session transcripts in parallel lanes.

    Per-session keys keep each transcript's own order; different
    sessions render in parallel and results keep input order.
    """
    from .department import parallel_map

    seq = list(sources or [])
    return parallel_map(
        lambda src: export_transcript(src, format=format), seq,
        workers=workers, owner=owner, capture_errors=True,
        key=lambda src: f"transcript:{id(src)}")


def demo() -> dict[str, Any]:
    """Standalone demo: record, export every format, summarise."""
    from .recording import SessionRecorder

    recorder = SessionRecorder()
    recorder.record_event("command", "status")
    recorder.record_event("output", "all organs green")
    recorder.record_event("alert", {"severity": "info",
                                    "message": "demo"})
    exports = {fmt: export_transcript(recorder, format=fmt)
               for fmt in _FORMATS}
    summary = plain_summary({"uptime_s": 3660,
                             "llm": {"active": "demo-model"},
                             "traffic": {"messages": 42}})
    ok = all(exports.values()) and "demo-model" in summary \
        and "\x1b" not in summary
    return {"ok": ok, "formats": sorted(exports),
            "stats": transcript_stats(recorder),
            "summary_lines": len(summary.splitlines())}


def doctor() -> dict[str, Any]:
    """Transcript health: demo + recorder posture + formats."""
    from .recording import SessionRecorder

    result = demo()
    return {"ok": result["ok"], "demo": result,
            "recorder": SessionRecorder().stats(),
            "formats": list(_FORMATS)}


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Standalone CLI: demo | doctor | json (hermetic proof)."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.console.transcript",
        description="Console transcript export, standalone.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=("demo", "doctor", "json"))
    args = parser.parse_args(list(argv) if argv is not None else None)
    started = time.perf_counter()
    try:
        result = doctor() if args.action in ("doctor", "json") else demo()
    except Exception as exc:  # noqa: BLE001 — honest failure surface
        try:
            from .department import record_outcome

            record_outcome("transcript_proof", False,
                           detail=f"errored: {type(exc).__name__}",
                           status="errored")
        except Exception:  # noqa: BLE001 — fail-open
            pass
        print(json.dumps({"ok": False,
                          "error": f"{type(exc).__name__}: {exc}"},
                         indent=2))
        return 1
    try:
        from .department import record_outcome

        record_outcome("transcript_proof", bool(result.get("ok")),
                       latency_ms=(time.perf_counter() - started) * 1000,
                       status=None if result.get("ok") else "errored")
    except Exception:  # noqa: BLE001 — fail-open
        pass
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
