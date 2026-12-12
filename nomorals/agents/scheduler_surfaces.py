"""Shared scheduler surface grammar + rendering (chat / CLI / tools).

One parser and one renderer per concept so ``/schedule``, ``nm
schedule`` and Devon's ``schedule_*`` tools can never drift apart:
list pagination/filter/state, update key=value parsing, and the
list/explain/preview/health text.  Rendering is a designed system
message: framed header, tabular rows, every command on its own
backticked line (individually copyable).  Normal chat stays plain —
only these system surfaces use the frame.
"""

from __future__ import annotations

import time
from typing import Any

LIST_STATES = ("all", "enabled", "disabled", "failed", "overdue",
               "routine", "heavy")
_BOOL_KEYS = {"heavy", "routine", "detached", "detached_retry"}
_INT_KEYS = {"max_retries", "retry_floor"}
_FLOAT_KEYS = {"retry_delay", "backoff_max_s", "backoff_jitter",
               "run_timeout_s", "weight", "depends_freshness_s",
               "routine_ttl_s"}
_INT_KEYS |= {"routine_max_uses"}
UPDATE_KEYS = (_BOOL_KEYS | _INT_KEYS | _FLOAT_KEYS | {
    "spec", "timezone", "depends_on", "depends_policy", "backoff",
    "missed_fire_policy", "overlap_policy", "alert_on", "enable_missed",
    "blackout_oneshot", "dst_gap", "blackout_dates", "rrule_month_end",
    "name", "routine_mode", "routine_path_scope"})
# Friendly aliases accepted on every surface.
UPDATE_ALIASES = {"missed": "missed_fire_policy", "overlap": "overlap_policy",
                  "routine_ttl": "routine_ttl_s",
                  "path_scope": "routine_path_scope",
                  "retry": "max_retries", "delay": "retry_delay",
                  "timeout": "run_timeout_s", "tz": "timezone",
                  "depends": "depends_on", "blackout": "blackout_dates"}


_QUOTES = (chr(34), chr(39))


def parse_add_name(parts: list[str]) -> tuple[str, list[str]]:
    """Job name for ``add``: one token (compat), a quoted spaced name
    (``"my job"`` / ``'my job'``, quotes may span split tokens), or
    ``name=<spaced name>`` / ``name="my job"``.  Boot registrars use
    spaced names; chat/CLI add must be able to create them too.
    Returns (name, remaining parts)."""
    if not parts:
        return "", []
    first = parts[0]
    if first.lower().startswith("name="):
        value = first[5:]
        if value[:1] in _QUOTES and len(value) >= 2 \
                and value[-1] == value[0]:
            return value[1:-1], parts[1:]
        if value[:1] in _QUOTES:
            quote = value[0]
            collected = [value[1:]]
            for i, tok in enumerate(parts[1:], 1):
                if tok.endswith(quote):
                    collected.append(tok[:-1])
                    return " ".join(collected).strip(), parts[i + 1:]
                collected.append(tok)
            return " ".join(collected).strip(), []
        return value, parts[1:]
    if first[:1] in _QUOTES:
        quote = first[0]
        if len(first) >= 2 and first.endswith(quote):
            return first[1:-1], parts[1:]
        collected = [first[1:]]
        for i, tok in enumerate(parts[1:], 1):
            if tok.endswith(quote):
                collected.append(tok[:-1])
                return " ".join(collected).strip(), parts[i + 1:]
            collected.append(tok)
        return " ".join(collected).strip(), []
    return first, parts[1:]


def parse_list_args(words: list[str]) -> dict[str, Any]:
    """``list [page] [all] [per <n>] [state <s>|<state>] [filter…]``.

    Bare number = page; ``all`` = every matched job (per_page=0,
    unlimited); ``per 0`` likewise. Remaining words are the filter
    text. Raises ValueError on a bad page/per/state value."""
    page, per_page, state, filt = 1, 15, "all", []
    i = 0
    while i < len(words):
        w = words[i].lower()
        if w == "all":
            per_page = 0
        elif w == "per" and i + 1 < len(words):
            i += 1
            try:
                per_page = int(words[i])
            except ValueError:
                raise ValueError(f"per needs a number, got {words[i]!r}") from None
            if per_page < 0:
                raise ValueError("per must be >= 0 (0 = all)")
        elif w.startswith("per="):
            per_page = int(w[4:]) if w[4:].isdigit() else -1
            if per_page < 0:
                raise ValueError("per must be >= 0 (0 = all)")
        elif w == "page" and i + 1 < len(words):
            i += 1
            if not words[i].isdigit():
                raise ValueError(f"page needs a number, got {words[i]!r}")
            page = int(words[i])
        elif w in LIST_STATES[1:]:
            state = w
        elif w == "state" and i + 1 < len(words):
            i += 1
            state = words[i].lower()
            if state not in LIST_STATES:
                raise ValueError(f"state must be one of {LIST_STATES}")
        elif w.isdigit() and not filt:
            page = int(w)
        else:
            filt.append(words[i])
        i += 1
    return {"page": page, "per_page": per_page, "state": state,
            "filter_text": " ".join(filt)}


def list_command(prefix: str, *, page: int, per_page: int, state: str,
                 filter_text: str) -> str:
    parts = [prefix, "list"]
    if per_page == 0:
        parts.append("all")
    else:
        parts += [str(page), "per", str(per_page)]
    if state != "all":
        parts.append(state)
    if filter_text:
        parts.append(filter_text)
    return " ".join(parts)


def parse_update_args(words: list[str]) -> tuple[str, dict[str, Any]]:
    """``update <ref…> key=value …`` → (ref, fields).

    Trailing ``key=value`` tokens are the fields (aliases resolved,
    values coerced); everything before them is the ref, so job names
    with spaces work. ``spec=`` takes the rest of the line joined —
    put it last (``spec=every 30m``)."""
    fields: dict[str, Any] = {}
    i = len(words)
    # spec= consumes to end-of-line, so find it first.
    for j, w in enumerate(words):
        if w.lower().startswith("spec="):
            fields["spec"] = " ".join([w[5:]] + words[j + 1:]).strip()
            i = j
            break
    while i > 0 and "=" in words[i - 1]:
        key, _, value = words[i - 1].partition("=")
        key = UPDATE_ALIASES.get(key.lower(), key.lower())
        if key not in UPDATE_KEYS:
            break
        fields[key] = _coerce(key, value)
        i -= 1
    ref = " ".join(words[:i]).strip()
    if not ref or not fields:
        raise ValueError(
            "usage: update <name or id> key=value … — keys: "
            + ", ".join(sorted(UPDATE_KEYS | set(UPDATE_ALIASES))))
    return ref, fields


def _coerce(key: str, value: str) -> Any:
    if key in _BOOL_KEYS:
        low = value.strip().lower()
        if low in {"on", "true", "yes", "1"}:
            return True
        if low in {"off", "false", "no", "0"}:
            return False
        raise ValueError(f"{key} must be on/off, got {value!r}")
    if key in _INT_KEYS:
        try:
            return int(value)
        except ValueError:
            raise ValueError(f"{key} must be an integer, got {value!r}") from None
    if key in _FLOAT_KEYS:
        try:
            return float(value)
        except ValueError:
            raise ValueError(f"{key} must be a number, got {value!r}") from None
    # Policy shorthands shared with /schedule add.
    if key == "missed_fire_policy":
        value = {"fire": "fire_now", "next": "next_only"}.get(
            value.lower(), value)
    if key == "depends_policy":
        value = {"all": "all_ok", "any": "any_ok",
                 "latest": "latest_ok"}.get(value.lower(), value)
    return value


def _job_line(job: dict[str, Any]) -> str:
    state = "on " if job.get("enabled") else "off"
    nxt = job.get("next_run_iso") or ("past" if job.get("kind") == "at" else "—")
    line = (f"  [{state}] {job.get('name')} — {job.get('kind')} "
            f"{job.get('spec')} (next: {nxt})")
    extras = []
    deps = job.get("depends_on") or []
    if deps:
        extras.append("after:" + ",".join(str(d)[:8] for d in deps))
    if job.get("max_retries"):
        extras.append(f"retry×{job['max_retries']}")
    if job.get("retry_count"):
        extras.append(f"retrying({job['retry_count']})")
    if job.get("heavy"):
        extras.append("heavy")
    if job.get("routine"):
        extras.append("routine")
    if str(job.get("missed_fire_policy") or "fire_now") != "fire_now":
        extras.append(f"missed:{job['missed_fire_policy']}")
    if str(job.get("overlap_policy") or "concurrent") != "concurrent":
        extras.append(f"overlap:{job['overlap_policy']}")
    if extras:
        line += " [" + ", ".join(extras) + "]"
    return line


def render_list(result: dict[str, Any], *, prefix: str = "/schedule") -> str:
    total, matched = result["total"], result["matched"]
    page, pages, per_page = result["page"], result["pages"], result["per_page"]
    filt = result.get("filter") or ""
    state = result.get("state") or "all"
    scope = f" · {state}" if state != "all" else ""
    scope += f" · filter {filt!r}" if filt else ""
    lines = [f"╭─ 🗓️ scheduled jobs — {matched} of {total}{scope} "
             f"· page {page}/{pages} ──"]
    if not result["jobs"]:
        lines.append("│ (no jobs match)")
    for job in result["jobs"]:
        lines.append("│" + _job_line(job))
        if job.get("last_result"):
            from .job_reports import summarize_last_result
            lines.append(f"│        last: {summarize_last_result(job)}")
    commands = []
    if per_page and page > 1:
        commands.append(list_command(prefix, page=page - 1,
                                     per_page=per_page, state=state,
                                     filter_text=filt))
    if per_page and page < pages:
        commands.append(list_command(prefix, page=page + 1,
                                     per_page=per_page, state=state,
                                     filter_text=filt))
    commands.append(list_command(prefix, page=1, per_page=0, state=state,
                                 filter_text=filt))
    commands.append(f"{prefix} health")
    lines.append("├─ copyable commands ──")
    lines += [f"│ `{c}`" for c in commands]
    lines.append("╰──────────────────────")
    return "\n".join(lines)


def render_explain(data: dict[str, Any], *, prefix: str = "/schedule") -> str:
    job = data["job"]
    mark = {"blocked": "⛔", "due": "⏰", "waiting": "✅"}.get(
        data["verdict"], "•")
    lines = [f"╭─ 🔎 {job['name']} — {mark} {data['verdict']} ──",
             f"│ {job['kind']} {job['spec']} · "
             f"{'enabled' if job['enabled'] else 'disabled'} · "
             f"next {job.get('next_run_iso') or '—'}"]
    for reason in data["reasons"]:
        lines.append(f"│ ⚠️ {reason['code']}: {reason['detail']}")
    if not data["reasons"]:
        lines.append("│ no blockers — it fires on its grid")
    if data.get("preview"):
        lines.append("│ next firings: " + ", ".join(data["preview"]))
    fixes = [c.replace("/schedule", prefix, 1) if prefix != "/schedule"
             else c for c in data.get("fixes") or []]
    commands = fixes + [f"{prefix} preview {job['name']} 5",
                        f"{prefix} runs {job['name']}",
                        f"{prefix} list"]
    lines.append("├─ copyable commands ──")
    lines += [f"│ `{c}`" for c in dict.fromkeys(commands)]
    lines.append("╰──────────────────────")
    return "\n".join(lines)


def render_preview(data: dict[str, Any], *, prefix: str = "/schedule") -> str:
    job = data["job"]
    lines = [f"╭─ ⏭️ {job['name']} — next {len(data['next_iso'])} firing(s) ──",
             f"│ {job['kind']} {job['spec']}"]
    lines += [f"│  {i}. {iso}" for i, iso in enumerate(data["next_iso"], 1)]
    if not data["next_iso"]:
        lines.append("│ (no future firings — exhausted one-shot?)")
    lines.append("├─ copyable commands ──")
    lines.append(f"│ `{prefix} explain {job['name']}`")
    lines.append(f"│ `{prefix} list`")
    lines.append("╰──────────────────────")
    return "\n".join(lines)


def health_fix_commands(h: dict[str, Any], *,
                        prefix: str = "/schedule") -> list[str]:
    """Copyable fix commands for everything health flags."""
    commands: list[str] = []
    for job in h.get("failing") or []:
        commands.append(f"{prefix} runs {job['name']}")
        commands.append(f"{prefix} explain {job['name']}")
    for job in h.get("overdue") or []:
        commands.append(f"{prefix} explain {job['name']}")
    for job in h.get("dead_jobs") or []:
        commands.append(f"{prefix} revive {job['name']}")
    for name in h.get("stuck_claims") or []:
        commands.append(f"{prefix} revive {name}")
    if (h.get("delivery", {}).get("queue", {}) or {}).get("dead"):
        commands.append(f"{prefix} revive dead")
    commands.append(f"{prefix} list")
    return list(dict.fromkeys(commands))


def fmt_ts(ts: float) -> str:
    return time.strftime("%m-%d %H:%M", time.localtime(ts))
