"""Deep-dig fetchers behind /lookup (slice 1, 2026-12-02).

The dossier used to stop at the Telegram surface + the local ledger:
identity, presence, phone routes, wa.me / fragment pivots, a pivot
confidence from ten signals.  The owner called that child's play — a
lookup should dig everything out.  These fetchers are the dig:

- message dig: what was SAID about / by the account, out of the
  userbot's server-side archive (``messages.SearchGlobal`` — the
  adapter already had it; the lookup never called it);
- stories: the account's live stories right now (userbot only);
- username sweep: the @handle's life on the rest of the internet
  (``search.osint.UsernameSweepAdapter`` — sherlock / maigret /
  25-site hand sweep — keyless, public pages only; the lookup never
  called it);
- numverify: carrier / line type / location for a number (keyed rung
  — ``NM_NUMVERIFY_API_KEY``; missing key skips honestly);
- local depth: detail the local DB already holds but the dossier never
  showed — warn reasons, strike rules, per-group activity, reputation
  records.

Every fetcher returns a dict with a ``status`` (``found`` /
``not_found`` / ``down`` / ``skipped`` / ``error``) and a ``tried``
line naming the rung hit-or-miss, so no dossier field ever ends at a
bare "not visible".  No fetcher ever raises: a dead rung is a status,
never a broken dossier.  The bot session cannot do the message dig or
stories (bots cannot call those) — the userbot is a BONUS there, never
a dependency.
"""

from __future__ import annotations

import json
import os
import time
import urllib.parse
import urllib.request
from typing import Any

MESSAGE_DIG_LIMIT = 5
SWEEP_LIMIT = 8
LOCAL_DETAIL_LIMIT = 3
_SNIPPET_LEN = 120


def _fmt_ts(ts: Any) -> str:
    """One date, UTC, no invented precision: ``2026-12-02``."""
    try:
        value = float(ts or 0)
    except (TypeError, ValueError):
        return "no date"
    if not value:
        return "no date"
    return time.strftime("%Y-%m-%d", time.gmtime(value))


def _clip(text: str, limit: int = _SNIPPET_LEN) -> str:
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "…"


def _msg_field(msg: Any, name: str, default: Any = "") -> Any:
    """One field off a ChatMessage (or a dict-shaped fake in tests)."""
    if isinstance(msg, dict):
        return msg.get(name, default)
    return getattr(msg, name, default)


def message_dig(adapter: Any, *, username: str = "",
                name: str = "", target_id: str = "") -> dict[str, Any]:
    """Mentions of the account across the userbot's archive.

    One ``search_global`` for the @handle when one is known, else the
    display name.  Hits carry chat title, sender, text and date; a hit
    whose sender id IS the target is marked "from them", the rest are
    "about them".  ``down`` when the userbot is absent or has no search
    — the dossier continues without it.
    """
    query = ("@" + str(username or "").strip().lstrip("@")
             if (username or "").strip() else str(name or "").strip())
    if not query:
        return {"status": "not_found", "hits": [], "query": "",
                "tried": "message dig: no handle or name to search"}
    if adapter is None:
        return {"status": "down", "hits": [], "query": query,
                "tried": "message dig: userbot down"}
    fn = getattr(adapter, "search_global", None)
    if fn is None:
        return {"status": "down", "hits": [], "query": query,
                "tried": "message dig: userbot has no search"}
    try:
        res = fn(query, limit=MESSAGE_DIG_LIMIT) or {}
    except Exception as exc:  # noqa: BLE001 - a failed dig is a status
        return {"status": "error", "hits": [], "query": query,
                "tried": "message dig: failed (" +
                         _clip(str(exc), 60) + ")"}
    if not isinstance(res, dict) or not res.get("ok"):
        err = ""
        if isinstance(res, dict):
            err = str(res.get("error") or "")
        return {"status": "error", "hits": [], "query": query,
                "tried": "message dig: no answer" +
                         (f" ({_clip(err, 60)})" if err else "")}
    hits: list[dict[str, Any]] = []
    for msg in res.get("messages") or []:
        chat = _msg_field(msg, "chat", None)
        chat_title = ""
        if chat is not None:
            chat_title = str(_msg_field(chat, "title", "") or "")
        sender_id = str(_msg_field(msg, "sender_id", "") or "")
        sender = str(_msg_field(msg, "sender", "") or "")
        hits.append({
            "chat": chat_title or "unknown chat",
            "sender": sender or "unknown sender",
            "from_target": bool(target_id and sender_id
                               and sender_id == str(target_id)),
            "text": _clip(_msg_field(msg, "text", "")),
            "ts": _msg_field(msg, "ts", None),
            "date": _fmt_ts(_msg_field(msg, "ts", None)),
        })
    if hits:
        return {"status": "found", "hits": hits, "query": query,
                "total": res.get("total", len(hits)),
                "tried": f"message dig: {len(hits)} hit" +
                         ("s" if len(hits) != 1 else "")}
    return {"status": "not_found", "hits": [], "query": query,
            "total": 0,
            "tried": "message dig: no mentions of " + query}


def stories_now(adapter: Any, target_id: str) -> dict[str, Any]:
    """The account's live stories right now (userbot only).

    ``fetch_active_stories`` sweeps every peer's live stories; this
    filters to the target poster.  ``down`` when the userbot is absent
    or has no story sweep — the bot session cannot read stories at
    all, so there is no spine rung here, only the bonus.
    """
    if adapter is None:
        return {"status": "down", "stories": [],
                "tried": "stories: userbot down"}
    fn = getattr(adapter, "fetch_active_stories", None)
    if fn is None:
        return {"status": "down", "stories": [],
                "tried": "stories: userbot has no story sweep"}
    try:
        all_stories = fn() or []
    except Exception as exc:  # noqa: BLE001 - a failed sweep is a status
        return {"status": "error", "stories": [],
                "tried": "stories: failed (" +
                         _clip(str(exc), 60) + ")"}
    mine = [s for s in all_stories
            if isinstance(s, dict)
            and str(s.get("poster_id") or "") == str(target_id)]
    stories = [{
        "story_id": str(s.get("story_id") or ""),
        "kind": str(s.get("kind") or ""),
        "date": _fmt_ts(s.get("ts")),
        "ts": s.get("ts"),
    } for s in mine]
    if stories:
        return {"status": "found", "stories": stories,
                "tried": f"stories: {len(stories)} live"}
    return {"status": "not_found", "stories": [],
            "tried": "stories: none live for this account"}


def username_sweep(username: str) -> dict[str, Any]:
    """The @handle on the rest of the internet (keyless sweep).

    ``UsernameSweepAdapter`` — sherlock, then maigret, then the
    built-in 25-site hand sweep — public profile pages only.  Each hit
    names its site, URL and the engine that found it.
    """
    user = str(username or "").strip().lstrip("@")
    if not user:
        return {"status": "not_found", "hits": [], "engine": "",
                "tried": "username sweep: no handle to sweep"}
    try:
        from ..search.osint import UsernameSweepAdapter

        found = UsernameSweepAdapter().search(
            user, limit=SWEEP_LIMIT) or []
    except Exception as exc:  # noqa: BLE001 - a failed sweep is a status
        return {"status": "error", "hits": [], "engine": "",
                "tried": "username sweep: failed (" +
                         _clip(str(exc), 60) + ")"}
    hits: list[dict[str, Any]] = []
    engines: list[str] = []
    for hit in found:
        provenance = getattr(hit, "provenance", None) or {}
        if isinstance(provenance, dict):
            url = str(provenance.get("url") or "")
            engine = str(provenance.get("engine") or "")
        else:
            url, engine = "", ""
        title = str(getattr(hit, "title", "") or "")
        site = (title.rsplit(" on ", 1)[-1].strip()
                if " on " in title else title)
        hits.append({"site": site or "unknown site",
                     "url": url, "title": title})
        if engine and engine not in engines:
            engines.append(engine)
    engine = engines[0] if engines else ""
    if hits:
        return {"status": "found", "hits": hits, "engine": engine,
                "tried": f"username sweep: {len(hits)} site" +
                         ("s" if len(hits) != 1 else "") +
                         (f" ({engine})" if engine else "")}
    return {"status": "not_found", "hits": [], "engine": engine,
            "tried": "username sweep: no public profiles for @" + user}


def numverify_lookup(phone: str, *, api_key: str | None = None,
                     opener: Any = None) -> dict[str, Any]:
    """Carrier / line type / location for a number (KEYED rung).

    ``GET api.numverify.com/v1/validate`` — needs
    ``NM_NUMVERIFY_API_KEY``.  No key: the rung skips honestly and
    says so; the dossier never pretends the check ran.  ``opener`` is
    the injectable fetch (tests stub it; production uses urlopen).
    """
    key = (api_key if api_key is not None
           else os.environ.get("NM_NUMVERIFY_API_KEY", "") or "")
    if not key:
        return {"status": "skipped", "detail": {},
                "tried": "numverify: skipped — no key "
                         "(NM_NUMVERIFY_API_KEY)"}
    number = str(phone or "").strip()
    if not number:
        return {"status": "not_found", "detail": {},
                "tried": "numverify: no number on file to check"}
    url = ("https://api.numverify.com/v1/validate?access_key="
           + urllib.parse.quote(key)
           + "&number=" + urllib.parse.quote(number)
           + "&format=1")
    try:
        if opener is not None:
            raw = opener(url)
            data = raw if isinstance(raw, dict) else json.loads(raw)
        else:
            req = urllib.request.Request(
                url, headers={"User-Agent": "Devon-lookup/1.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001 - a dead API is a status
        return {"status": "blocked", "detail": {},
                "tried": "numverify: no answer"}
    if not isinstance(data, dict) or not data.get("valid"):
        return {"status": "not_found", "detail": {},
                "tried": "numverify: number not valid"}
    detail = {
        "carrier": str(data.get("carrier") or ""),
        "line_type": str(data.get("line_type") or ""),
        "country": str(data.get("country_name") or ""),
        "location": str(data.get("location") or ""),
    }
    text = ", ".join(v for v in (
        detail["carrier"],
        detail["line_type"],
        detail["country"],
        detail["location"]) if v) or "valid number"
    return {"status": "found", "detail": detail,
            "tried": "numverify: " + text}


def local_depth(surface: Any, group_key: str, target_id: str, *,
                groups: list[dict[str, Any]] | None = None
                ) -> dict[str, Any]:
    """Detail the local DB already holds but the dossier never showed.

    Latest warns (reason + date + by), latest strikes (rule + date),
    the groups the account is most active in, latest reputation
    records.  Everything here is Devon's own record — no new fetch,
    no new credential.
    """
    out: dict[str, Any] = {"warns": [], "strikes": [],
                           "activity": [], "reputation": []}
    if surface is None or not group_key:
        return out
    try:
        member = surface.member(group_key, target_id) or {}
    except Exception:  # noqa: BLE001 - no record, no detail
        member = {}
    for warn in list(reversed(member.get("warns") or []))[
            :LOCAL_DETAIL_LIMIT]:
        if not isinstance(warn, dict):
            continue
        out["warns"].append({
            "reason": str(warn.get("reason") or "no reason given"),
            "by": str(warn.get("by") or ""),
            "date": _fmt_ts(warn.get("ts")),
        })
    try:
        strikes = (surface.strikes_for(group_key, target_id)
                   .get("strikes") or [])
    except Exception:  # noqa: BLE001 - no ledger, no detail
        strikes = []
    for strike in list(reversed(strikes))[:LOCAL_DETAIL_LIMIT]:
        if not isinstance(strike, dict):
            continue
        out["strikes"].append({
            "rule": str(strike.get("rule") or strike.get("action")
                        or "strike"),
            "date": _fmt_ts(strike.get("ts")),
        })
    activity: list[dict[str, Any]] = []
    for entry in groups or []:
        key = str(entry.get("key") or "")
        if not key:
            continue
        try:
            rec = surface.member(key, target_id) or {}
        except Exception:  # noqa: BLE001 - no record, no row
            continue
        count = int(rec.get("message_count") or 0)
        if count:
            activity.append({
                "title": str(entry.get("title") or key),
                "count": count,
            })
    activity.sort(key=lambda row: row["count"], reverse=True)
    out["activity"] = activity[:LOCAL_DETAIL_LIMIT]
    try:
        records = (surface.reputation_view(group_key, target_id)
                   .get("records") or [])
    except Exception:  # noqa: BLE001 - no book, no detail
        records = []
    for rec in list(records)[-LOCAL_DETAIL_LIMIT:]:
        if not isinstance(rec, dict):
            continue
        text = (str(rec.get("text") or rec.get("reason")
                    or rec.get("summary") or "").strip())
        out["reputation"].append({
            "text": _clip(text, 100) if text else "record on file",
            "date": _fmt_ts(rec.get("ts")),
        })
    return out


def render_deepdig(dig: dict[str, Any]) -> str:
    """One "Deep dig" board from the fetcher dicts (pure text)."""
    lines: list[str] = []
    messages = dig.get("messages") or {}
    hits = messages.get("hits") or []
    if hits:
        lines.append("Messages — what was said:")
        for hit in hits:
            who = ("from them" if hit.get("from_target")
                   else "about them")
            lines.append(f"· {hit.get('chat')}: "
                         f"{hit.get('sender')} ({who}) — "
                         f"“{hit.get('text')}” ({hit.get('date')})")
        total = messages.get("total")
        if isinstance(total, int) and total > len(hits):
            lines.append(f"  ({total} mentions in the archive, "
                         f"showing {len(hits)})")
    else:
        lines.append("Messages — " +
                     {"down": "userbot down, archive not searched",
                      "error": "the archive search failed",
                      "not_found": "no mentions found"}.get(
                         str(messages.get("status") or ""), "none"))
    stories = dig.get("stories") or {}
    found_stories = stories.get("stories") or []
    if found_stories:
        kinds = ", ".join(sorted({str(s.get("kind") or "story")
                                  for s in found_stories if s.get("kind")}))
        latest = max((str(s.get("date") or "") for s in found_stories),
                     default="")
        lines.append(f"Stories — {len(found_stories)} live"
                     + (f" ({kinds})" if kinds else "")
                     + (f", latest {latest}" if latest else ""))
    else:
        lines.append("Stories — " +
                     {"down": "userbot down, stories not checked",
                      "error": "the story sweep failed",
                      "not_found": "none live right now"}.get(
                         str(stories.get("status") or ""), "none"))
    sweep = dig.get("sweep") or {}
    sweep_hits = sweep.get("hits") or []
    if sweep_hits:
        lines.append("Also on — the @handle elsewhere:")
        for hit in sweep_hits:
            url = hit.get("url") or ""
            lines.append(f"· {hit.get('site')}" +
                         (f" — {url}" if url else ""))
    else:
        lines.append("Also on — " +
                     {"error": "the sweep failed",
                      "not_found": "no public profiles on the "
                                   "swept sites"}.get(
                         str(sweep.get("status") or ""),
                         "not swept (no handle)"))
    numverify = dig.get("numverify") or {}
    if numverify.get("status") == "found":
        detail = numverify.get("detail") or {}
        lines.append("Number intel — " + ", ".join(v for v in (
            str(detail.get("carrier") or ""),
            str(detail.get("line_type") or ""),
            str(detail.get("country") or ""),
            str(detail.get("location") or "")) if v))
    else:
        lines.append("Number intel — " +
                     {"skipped": "skipped — no key "
                                "(NM_NUMVERIFY_API_KEY)",
                      "blocked": "no answer from numverify",
                      "not_found": "number not valid per numverify",
                      "error": "the check failed"}.get(
                         str(numverify.get("status") or ""),
                         "not checked"))
    local = dig.get("local") or {}
    warns = local.get("warns") or []
    strikes = local.get("strikes") or []
    activity = local.get("activity") or []
    reputation = local.get("reputation") or []
    if warns:
        lines.append("Warnings — latest:")
        for warn in warns:
            by = f" by {warn['by']}" if warn.get("by") else ""
            lines.append(f"· {warn.get('reason')}{by} "
                         f"({warn.get('date')})")
    if strikes:
        lines.append("Strikes — latest:")
        for strike in strikes:
            lines.append(f"· {strike.get('rule')} "
                         f"({strike.get('date')})")
    if activity:
        lines.append("Most active in:")
        for row in activity:
            lines.append(f"· {row.get('title')} — "
                         f"{row.get('count')} messages")
    if reputation:
        lines.append("Reputation — latest:")
        for rec in reputation:
            lines.append(f"· {rec.get('text')} ({rec.get('date')})")
    if not (warns or strikes or activity or reputation):
        lines.append("Local depth — nothing beyond the dossier rows")
    return "\n".join(lines)
