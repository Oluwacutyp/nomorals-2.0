"""The ``stream`` tool: Devon inspects her own live event stream.

The stream organ (``nomorals.stream``) had a CLI (``nm stream``)
and the API server's ``/stream`` route, but no brain tool and no
chat surface — Devon could emit through it but never invoke or
inspect it. Worse, its two clients were test-only: ``DashboardClient``
(the four dashboard jobs) and ``SSEClient`` (the phone client) had
no production caller, because the ``StreamServer`` never
implemented the ``/api/<job>`` endpoints the dashboard fetches.
This tool is the production caller for both clients, and the
server now answers the four jobs (see ``StreamServer.dashboard_job``).

Actions: status | dashboard | events | watch.

``status`` probes ``/health`` on the stream server. ``dashboard``
runs the four dashboard jobs through ``DashboardClient`` against
that server and renders the phone answer. ``events`` reads the
recent Timeline events the stream carries (the stream's own
source, straight from the database). ``watch`` follows the live
SSE stream for a bounded number of events.

Grants: the dashboard/SSE clients enforce a timed grant
(``stream:read``). The grant is minted from ``NM_STREAM_SECRET``
(or the settings ``stream_secret``); without one, an ephemeral
secret mints a 5-minute grant — expiry is still enforced
client-side. Note honestly: the stream server itself does not
verify bearer tokens today (pre-existing); the grant is an
expiry + client-side discipline, not server auth.
"""

from __future__ import annotations

import json
import os
import secrets
from datetime import datetime, timezone
from typing import Any

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = ["register", "run_stream", "stream_secret", "stream_url"]

_ACTIONS = ("status", "dashboard", "events", "watch")


def stream_url(context: Any, host: str = "", port: int = 0) -> str:
    """The stream server URL: args > env > default 127.0.0.1:8899."""
    settings = getattr(context, "settings", None) if context else None
    host = (host or os.environ.get("NM_STREAM_HOST", "")
            or getattr(settings, "stream_host", "") or "127.0.0.1")
    if not port:
        env_port = os.environ.get("NM_STREAM_PORT", "")
        port = int(env_port) if env_port.isdigit() else 0
        port = port or int(getattr(settings, "stream_port", 0) or 8899)
    return f"http://{host}:{port}"


def stream_secret(context: Any) -> str | None:
    """The stream grant secret, or None (ephemeral grant then)."""
    settings = getattr(context, "settings", None) if context else None
    secret = (os.environ.get("NM_STREAM_SECRET", "")
              or getattr(settings, "stream_secret", "") or "")
    return str(secret) if secret else None


def _grant(context: Any) -> Any:
    from ..stream.phone_client import mint_stream_grant

    secret = stream_secret(context)
    return mint_stream_grant(secret or secrets.token_hex(16), ttl_s=300)


def _health(url: str) -> dict[str, Any] | None:
    # Slice 43: the codebase-wide HTTP seam (core.http.http_urlopen)
    # instead of a bare urlopen — same timeout, plus the response
    # size cap. The stream server is loopback by default
    # (127.0.0.1:8899), so private IPs are allowed here, as in the
    # other loopback callers (a2a_client); the URL itself is the
    # owner-configured stream host/port, never caller input.
    from ..core.http import http_urlopen

    try:
        with http_urlopen(f"{url}/health", timeout=3,
                          allow_private_ips=True) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        return payload if isinstance(payload, dict) else None
    except Exception:  # noqa: BLE001 - unreachable server is an answer
        return None


def _timeline(context: Any) -> Any:
    db = getattr(context, "db", None) if context else None
    db_path = getattr(db, "path", None) if db else None
    if not db_path:
        return None
    from ..os.timeline import Timeline

    return Timeline(db_path)


def run_stream(context: Any, action: str = "status", target: str = "",
               host: str = "", port: int = 0, n: int = 0) -> str:
    """Run one stream action. The CLI and chat surfaces call this too."""
    from ..stream._poll import max_drain_depth, page_limit

    action = (action or "status").lower().strip()
    url = stream_url(context, host=host, port=port)

    if action == "status":
        health = _health(url)
        depth = max_drain_depth()
        lines = [f"stream server at {url}:"]
        if health is None:
            lines.append("  down — no /health answer "
                         "(start it with nm stream).")
        else:
            lines.append(f"  {'up' if health.get('ok') else 'unhealthy'} "
                         f"(version {health.get('version', '?')}, "
                         f"{health.get('subscribers', 0)} subscriber(s), "
                         f"{health.get('events_emitted', 0)} emitted, "
                         f"{health.get('events_dropped', 0)} dropped)")
        lines.append(f"  page limit: {page_limit() or 'unlimited'} events, "
                     f"drain depth: "
                     f"{depth if depth is not None else 'unlimited'} pages")
        return "\n".join(lines)

    if action == "dashboard":
        from ..stream.dashboard_client import (
            DashboardClient,
            render_phone_answer,
        )

        secret = stream_secret(context)
        client = DashboardClient(url, _grant(context),
                                 secret=secret)
        try:
            snapshot = client.run_four_jobs()
        except Exception as exc:  # noqa: BLE001 - grant failures are real
            return f"dashboard failed: {type(exc).__name__}: {exc}"
        return render_phone_answer(snapshot)

    if action == "events":
        timeline = _timeline(context)
        if timeline is None:
            return ("no timeline database on this context — events "
                    "needs context.db.path.")
        limit = int(n or 10)
        if limit <= 0:
            limit = 200
        try:
            events = timeline.query(limit=limit)
        finally:
            close = getattr(timeline, "close", None)
            if callable(close):
                close()
        if not events:
            return "no timeline events yet."
        lines = [f"recent timeline events ({len(events)}):"]
        for ev in events:
            ts = ev.get("ts") or 0
            when = datetime.fromtimestamp(float(ts), tz=timezone.utc
                                          ).strftime("%H:%M:%S")
            topic = str(ev.get("topic") or "?")
            data = ev.get("data")
            summary = ""
            if isinstance(data, dict):
                summary = ", ".join(
                    f"{k}={str(v)[:40]}"
                    for k, v in list(data.items())[:3])
            lines.append(f"  {when} {topic}"
                         + (f" — {summary}" if summary else ""))
        return "\n".join(lines)

    if action == "watch":
        from ..stream.phone_client import TokenExpired, TokenInvalid

        count = int(n or 5)
        if count <= 0:
            count = 5
        topic = (target or "").strip() or None
        client = None
        try:
            from ..stream.dashboard_client import DashboardClient

            client = DashboardClient(url, _grant(context))
            events = list(client.stream_events(topic=topic,
                                              max_events=count))
        except (TokenExpired, TokenInvalid) as exc:
            return f"stream watch refused: {exc}"
        except Exception as exc:  # noqa: BLE001 - unreachable server is an answer
            return (f"stream watch failed: {type(exc).__name__}: {exc} "
                    f"— is the server up at {url}? (nm stream)")
        if not events:
            return "stream watch: no events arrived."
        lines = [f"live stream events ({len(events)}):"]
        for ev in events:
            lines.append(f"  {ev.get('id', '?')}: "
                         f"{ev.get('topic', ev.get('event', '?'))} — "
                         f"{str(ev.get('data', ''))[:120]}")
        return "\n".join(lines)

    return (f"unknown stream action {action!r} — " + " | ".join(_ACTIONS))


def register(registry: Any) -> None:
    context = registry.context

    @registry.register(
        "stream",
        description=(
            "Live event stream (SSE) — Devon's own broadcast. Actions: "
            "status (probe the stream server's /health + the "
            "configured page limit / drain depth), dashboard (run the "
            "four dashboard jobs — sessions, groups+queue, costs+jobs, "
            "organ health — through DashboardClient and render the "
            "phone answer), events [n] (recent Timeline events the "
            "stream carries), watch [n] [topic] (follow the live SSE "
            "stream for n events). host/port pick the server "
            "(default 127.0.0.1:8899, NM_STREAM_HOST/NM_STREAM_PORT)."
        ),
        capability="stream.read",
        parameters={
            "action": "str — " + "|".join(_ACTIONS),
            "target": "str — topic glob (watch)",
            "host": "str — stream server host",
            "port": "int — stream server port (0 = default)",
            "n": "int — how many events (events/watch, default 10/5)",
        },
    )
    def stream(action: str = "status", target: str = "", host: str = "",
               port: int = 0, n: int = 0) -> str:
        return run_stream(context, action=action, target=target,
                          host=host, port=port, n=n)
    return None
