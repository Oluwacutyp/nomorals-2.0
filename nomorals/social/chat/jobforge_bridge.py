"""JobForge — two rungs, have-it-all.

1. External host preferred WHEN JOBFORGE_URL is set: POST
   {JOBFORGE_URL}/bridge {"text": "/jobs search accountant",
   "profile": "owner", "platform": "telegram"} -> {"text": ...,
   "buttons": [{"label": "Draft application",
   "payload": "/jobs draft 3"}]} (jobforge BRIDGE.md).
2. Embedded rung (jobforge_embed.py, in-process port of the
   JobForge search/digest core) answers when no URL is set —
   /jobforge works with no external host at all — and as labelled
   fallback when the external host is down / refusing / speaking
   the wrong shape, with the wall named in the reply.
   JOBFORGE_EMBED=off disables rung 2 (honest unavailable card
   instead). No silent localhost default: on a box with nothing
   listening there, that default WAS the host wall.

Devon doors: /jobforge is the primary (every bridge intent, plain
words = search; leading ``profile=<label>`` picks whose ranking,
e.g. /jobforge profile=partner list). /jobs keeps its background
chat-job board bare / <id> / cancel / collect; /jobs <bridge
intent> delegates here so bridge payloads round-trip.

Buttons: each reply button renders as its meaning label plus the
exact payload in a code span — Devon's content-button derivation
turns authored code-span commands into native buttons on every
surface, label text stays human, payload stays the command.

Never fake jobs, never submit an application.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request

INTENTS = frozenset({
    "help", "search", "list", "show", "save", "dismiss", "draft",
    "drafts", "digest", "profile", "onboard", "answer", "skip",
    "top", "new", "sources", "status",
})

_PROFILE_RE = re.compile(r"^profile=([a-z0-9_-]{1,32})\s*(.*)$", re.I | re.S)


def is_bridge_intent(tail: str) -> bool:
    parts = (tail or "").strip().split()
    return bool(parts) and parts[0].lower() in INTENTS


def bridge_url(env=None) -> str:
    """'' when unset = embedded rung. No silent localhost default."""
    env = os.environ if env is None else env
    return str(env.get("JOBFORGE_URL") or "").strip().rstrip("/")


def embed_enabled(env=None) -> bool:
    env = os.environ if env is None else env
    return str(env.get("JOBFORGE_EMBED") or "").strip().lower() != "off"


def split_profile(tail: str, env=None) -> tuple[str, str]:
    """(profile, rest): explicit profile=<label> wins, else env
    JOBFORGE_PROFILE, else owner (Devon /jobforge is personal)."""
    env = os.environ if env is None else env
    m = _PROFILE_RE.match((tail or "").strip())
    if m:
        return m.group(1).lower(), m.group(2).strip()
    return str(env.get("JOBFORGE_PROFILE") or "owner"), (tail or "").strip()


def _unavailable(why: str) -> str:
    return (
        "🧭 JobForge — host not running\n"
        f"{why}\n"
        "No jobs were searched and nothing was faked.\n"
        "Embedded rung is off (JOBFORGE_EMBED=off) and no external "
        "host answered. Start JobForge where it lives:\n"
        "`python -m jobforge.jobsearch serve` (API on :8765), set "
        "JOBFORGE_URL (and JOBFORGE_API_TOKEN when the API sets "
        "one), or unset JOBFORGE_EMBED to use the embedded rung.\n"
        "Then: `/jobforge search accountant` · `/jobforge onboard` "
        "· `/jobforge profile=partner list`\n"
        "Background chat jobs are untouched: bare `/jobs`"
    )


def render_reply(payload: dict) -> str:
    text = str(payload.get("text") or "").strip()
    lines = [text] if text else []
    buttons = payload.get("buttons") or []
    rendered = []
    for b in buttons[:4]:
        if not isinstance(b, dict):
            continue
        label = str(b.get("label") or "").strip()
        cmd = str(b.get("payload") or "").strip()
        # Payloads must stay inside the bridge namespace.
        if label and re.match(r"^/jobs\b", cmd):
            rendered.append(f"• {label}: `{cmd}`")
    if rendered:
        lines.append("\n".join(rendered))
    return "\n\n".join(lines)


def _embedded(rest: str, profile: str, env, embed_store,
              embed_fetcher) -> str:
    from .jobforge_embed import handle_embedded

    return render_reply(handle_embedded(
        rest, profile, store=embed_store, fetcher=embed_fetcher,
        env=env))


def call_bridge(tail: str, *, env=None, opener=None,
                timeout: float = 20.0, embed_store=None,
                embed_fetcher=None) -> str:
    env = os.environ if env is None else env
    profile, rest = split_profile(tail, env)
    if not bridge_url(env):
        if not embed_enabled(env):
            return _unavailable("No JOBFORGE_URL set.")
        return _embedded(rest, profile, env, embed_store,
                         embed_fetcher)

    def fallback(why: str) -> str:
        if not embed_enabled(env):
            return _unavailable(why)
        return ("🧭 External JobForge unreachable "
                f"({why}) — embedded rung answered.\n\n"
                + _embedded(rest, profile, env, embed_store,
                            embed_fetcher))

    body = json.dumps({
        "text": f"/jobs {rest}".strip(),
        "profile": profile,
        "platform": "telegram",
    }).encode()
    headers = {"Content-Type": "application/json"}
    token = env.get("JOBFORGE_API_TOKEN") or ""
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(
        f"{bridge_url(env)}/bridge", data=body, headers=headers,
        method="POST")
    open_fn = opener or urllib.request.urlopen
    try:
        with open_fn(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return fallback(
                "external host refused the token — set "
                "JOBFORGE_API_TOKEN on Devon to match the API")
        return fallback(f"external host answered HTTP {e.code}")
    except Exception as e:  # noqa: BLE001 - honest wall, named
        return fallback(
            f"could not reach {bridge_url(env)}/bridge "
            f"({type(e).__name__}: {e})")
    if not isinstance(payload, dict) or not isinstance(
            payload.get("text"), str):
        return fallback(
            "external reply had no text — bridge shape mismatch")
    return render_reply(payload)


def handle_jobforge(tail: str, chat_key: str = "") -> str:
    return call_bridge(tail)
