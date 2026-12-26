"""Breach tools: ``breach_password`` + ``breach_watch`` + query parity.

Thin surfaces over :mod:`nomorals.security.breach` — the organ owns
the k-anonymity password check, the HIBP account check and the
watcher. The email/domain check already exists as ``breach_check``
in ``tools/osint_people``; these are the halves it never had, plus
one validated query surface (``breach_query``) composing the organ
exactly for endpoint / brain / plain-words parity. No second
checker or store: status/home/actions/sources page the catalogues,
password/account drive the organ checks, watched/seen/watch_add/
watch_remove/check drive the organ watch store + tick.

Privacy, stated once: the password check sends only the first 5
characters of the password's SHA-1 to the range service. The
password itself, the full hash, the 5-char prefix and the HIBP key
are inputs only — never stored, never logged, never echoed in any
query output or reply. Every content-bearing action (watched,
seen, password, account, watch_add, watch_remove, check) is
POST-only so an address or password never rides a query string;
GET serves catalogue/status/sources only, and status carries
counts, never addresses.
"""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from ..core.policy import Capability

__all__ = ["BREACH_QUERY_ACTIONS", "breach_is_write", "breach_query",
           "format_breach_query", "register"]

BREACH_QUERY_ACTIONS = (
    "status", "home", "actions", "sources",
    "watched", "seen", "password", "account",
    "watch_add", "watch_remove", "check",
)
_BREACH_ALIASES = {"catalogue": "actions", "catalog": "actions",
                   "list": "watched", "add": "watch_add",
                   "remove": "watch_remove", "tick": "check",
                   "email": "account", "domain": "account",
                   "pwned": "password"}
_BREACH_POST_ONLY = frozenset((
    "watched", "seen", "password", "account",
    "watch_add", "watch_remove", "check"))
_BREACH_MUTATING = frozenset(("watch_add", "watch_remove", "check"))
_BREACH_CATALOGUE_READS = ("status", "home", "actions", "sources")
_BREACH_WATCH_ACTIONS = ("watched", "seen", "watch_add",
                         "watch_remove", "check")
_BREACH_SOURCE = (
    "Devon breach organ (nomorals.security.breach — Pwned "
    "Passwords k-anonymity for passwords: only the first 5 "
    "SHA-1 characters ever leave this box, free, no key; "
    "official HaveIBeenPwned v3 for accounts/domains and the "
    "watcher, key NM_OSINT_HIBP_KEY; the watcher stores breach "
    "names only; password/prefix/key are inputs only, never "
    "echoed)")
_BREACH_DESCRIPTIONS = {
    "status": "organ status: watched count, last check, HIBP "
              "key set (counts only, never addresses) + catalogue",
    "home": "home + watch-store paths and counts + catalogue",
    "actions": "action catalogue, paged",
    "sources": "data sources (pwned-passwords / hibp-account / "
               "hibp-domain / watcher), paged",
    "watched": "watched addresses with seen counts, paged "
               "(POST-only)",
    "seen": "breach names already seen for one watched address, "
            "paged (POST-only)",
    "password": "has this password appeared in a known breach? "
                "k-anonymity, no key (POST-only)",
    "account": "has this email/domain appeared in a known "
               "breach? HIBP v3, key required (POST-only)",
    "watch_add": "watch one of your own addresses for new "
                 "breaches (POST-only)",
    "watch_remove": "stop watching an address (POST-only)",
    "check": "run one breach-watch tick now (POST-only)",
}
_BREACH_SOURCES = (
    {"id": "pwned-passwords", "name": "Pwned Passwords",
     "description": "k-anonymity range check: SHA-1 locally, "
                    "only the first 5 hash characters are sent, "
                    "suffixes match client-side",
     "key_required": False, "env": "",
     "sends": "first 5 SHA-1 characters only",
     "actions": ["password"]},
    {"id": "hibp-account", "name": "HaveIBeenPwned account",
     "description": "official HIBP v3 breachedaccount: breach "
                    "names, dates and data classes, never "
                    "credential content",
     "key_required": True, "env": "NM_OSINT_HIBP_KEY",
     "sends": "the email address, key in a header",
     "actions": ["account", "check"]},
    {"id": "hibp-domain", "name": "HaveIBeenPwned domain",
     "description": "official HIBP v3 breacheddomain for one "
                    "dotted domain",
     "key_required": True, "env": "NM_OSINT_HIBP_KEY",
     "sends": "the domain, key in a header",
     "actions": ["account"]},
    {"id": "watcher", "name": "Breach watcher",
     "description": "your watched addresses in "
                    "data/breach_watch.json, checked daily; a "
                    "new breach pages you once; stores breach "
                    "names only",
     "key_required": True, "env": "NM_OSINT_HIBP_KEY",
     "sends": "each watched address to HIBP on a check",
     "actions": ["watched", "seen", "watch_add",
                 "watch_remove", "check"]},
)


def breach_is_write(action: Any) -> bool:
    """True when the action is POST-only: it carries an address
    or a password that must never ride a query string (watch_add/
    watch_remove/check also mutate the watch store)."""
    if not isinstance(action, str):
        return False
    act = action.strip().lower().replace("-", "_")
    return _BREACH_ALIASES.get(act, act) in _BREACH_POST_ONLY


def _breach_err(message: str, kind: str = "bad_input",
                action: str = "",
                extra: dict[str, Any] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"ok": False, "action": action,
                           "error": message, "error_kind": kind,
                           "source": _BREACH_SOURCE,
                           "provenance": _BREACH_SOURCE}
    if extra:
        out.update(extra)
    out["reply"] = format_breach_query(out)
    return out


def _breach_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _breach_filter(rows: list[dict[str, Any]], query: str,
                   keys: tuple[str, ...]) -> list[dict[str, Any]]:
    if not query:
        return rows
    needle = query.lower()
    return [row for row in rows
            if needle in " ".join(
                str(row.get(key) or "") for key in keys).lower()]


def _resolve_home(home: Any) -> Path | None:
    """Explicit home wins; ``home=""`` is explicitly no home;
    otherwise NM_HOME, else ~/.nomorals."""
    if home is not None:
        if not str(home).strip():
            return None
        return Path(str(home).strip()).expanduser()
    env = os.environ.get("NM_HOME") or ""
    if env.strip():
        return Path(env.strip()).expanduser()
    return Path("~/.nomorals").expanduser()


def _resolve_key(hibp_key: Any) -> str:
    if isinstance(hibp_key, str) and hibp_key.strip():
        return hibp_key.strip()
    return (os.environ.get("NM_OSINT_HIBP_KEY") or "").strip()


def _scrub(message: str, *secrets: str) -> str:
    for secret in secrets:
        if secret:
            message = message.replace(secret, "***")
    return message


def breach_query(action: str = "status", *, password: Any = None,
                 target: Any = None, address: Any = None,
                 query: Any = "", limit: Any = 20,
                 offset: Any = 0, home: Any = None,
                 hibp_key: Any = None, fetcher: Any = None,
                 notifier: Any = None) -> dict[str, Any]:
    """Compose the breach organ exactly. All validation (unknown
    action, bool/non-int paging, non-string fields, fields that
    do not belong to the action, missing fields, email/domain
    shape, non-callable fetcher/notifier) runs before the store
    or network is touched; no home / no HIBP key is unavailable,
    an unwatched address is not_found, a duplicate watch is
    refused, an organ/network failure is upstream — never a
    faked answer. ``limit``/``offset`` page every list with
    count/total/has_more and no repeat or skip. Reads (status/
    watched/seen) never create the watch file or its directory.
    The password, its hash prefix and the HIBP key are inputs
    only and never appear in the output or reply."""
    from ..security import breach as organ

    if action is not None and not isinstance(action, str):
        return _breach_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _BREACH_ALIASES.get(raw, raw)
    if action not in BREACH_QUERY_ACTIONS:
        return _breach_err(
            f"unknown action {action!r} — one of "
            f"{', '.join(BREACH_QUERY_ACTIONS)}; plain words: "
            "'has this password leaked', 'is my email in a "
            "breach', 'watch my address for breaches'",
            action=action)
    for label, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _breach_err(f"{label} must be an integer",
                               action=action)
    if limit < 1 or offset < 0:
        return _breach_err("limit must be >= 1 and offset >= 0",
                           action=action)
    for label, value in (("password", password),
                         ("target", target),
                         ("address", address),
                         ("query", query),
                         ("hibp_key", hibp_key)):
        if value is not None and not isinstance(value, str):
            return _breach_err(f"{label} must be a string",
                               action=action)
    if home is not None and not isinstance(home, (str, Path)):
        return _breach_err("home must be a string", action=action)
    if fetcher is not None and not callable(fetcher):
        return _breach_err("fetcher must be callable",
                           action=action)
    if notifier is not None and not callable(notifier) \
            and not callable(getattr(notifier, "publish", None)):
        return _breach_err(
            "notifier must be callable or carry a publish method",
            action=action)
    query = (query or "").strip()
    target_norm = target.strip().lower() \
        if isinstance(target, str) else None
    address_norm = address.strip().lower() \
        if isinstance(address, str) else None

    relevance = (
        ("password", password is not None, ("password",)),
        ("target", target is not None, ("account",)),
        ("address", address is not None,
         ("seen", "watch_add", "watch_remove")),
        ("query", bool(query), _BREACH_CATALOGUE_READS),
    )
    for label, present, allowed in relevance:
        if present and action not in allowed:
            return _breach_err(
                f"{label} belongs to {'/'.join(allowed)}; "
                f"{action} does not take it", action=action)
    if action == "password" and not password:
        return _breach_err(
            "password needs password=<the password to check> "
            "(checked exactly as given, never stored or echoed)",
            action=action)
    if action == "account":
        if not target_norm:
            return _breach_err(
                "account needs target=<email or domain>",
                action=action)
        if not organ.valid_breach_target(target_norm):
            return _breach_err(
                "not a valid email or domain — give one email "
                "(ada@example.com) or one dotted domain "
                "(example.com), no spaces or scheme",
                action=action)
    if action in ("seen", "watch_add", "watch_remove"):
        if not address_norm:
            return _breach_err(
                f"{action} needs address=<email to watch>",
                action=action)
        if not organ.valid_breach_address(address_norm):
            return _breach_err(
                "not a valid email address — give one email "
                "with a dotted domain (ada@example.com), no "
                "spaces or scheme", action=action)

    home_path = _resolve_home(home)
    key = _resolve_key(hibp_key)
    if action in _BREACH_WATCH_ACTIONS and home_path is None:
        return _breach_err(
            "no home for the breach watch store — set NM_HOME",
            kind="unavailable", action=action)
    if action == "account" and not key:
        return _breach_err(
            "no HIBP API key set — add NM_OSINT_HIBP_KEY to "
            "~/.nomorals/.env (free, 5k calls/month, "
            "non-commercial)", kind="unavailable", action=action)

    def _catalogue() -> list[dict[str, Any]]:
        return [{"name": name,
                 "description": _BREACH_DESCRIPTIONS[name],
                 "post_only": name in _BREACH_POST_ONLY,
                 "write": name in _BREACH_MUTATING}
                for name in BREACH_QUERY_ACTIONS]

    def _base(extra: dict[str, Any]) -> dict[str, Any]:
        out = {"ok": True, "action": action,
               "source": _BREACH_SOURCE,
               "provenance": _BREACH_SOURCE}
        out.update(extra)
        out["reply"] = format_breach_query(out)
        return out

    def _store() -> Any:
        assert home_path is not None
        return organ.BreachWatchStore(
            home_path / "data" / "breach_watch.json")

    try:
        if action in ("status", "home", "actions"):
            rows = _breach_filter(_catalogue(), query,
                                  ("name", "description"))
            page, paging = _breach_page(rows, limit, offset)
            watched_count: int | None = None
            last_check: float | None = None
            if home_path is not None:
                store = _store()  # read-only: creates nothing
                watched_count = len(store.list_watched())
                last_check = store.last_check()
            return _base({
                "catalogue": page, **paging,
                "post_only": sorted(_BREACH_POST_ONLY),
                "watched_count": watched_count,
                "last_check": last_check,
                "hibp_key_set": bool(key),
                "home": str(home_path) if home_path else "",
                "watch_path": str(home_path / "data"
                                  / "breach_watch.json")
                if home_path else "",
                "note": "Password checks are k-anonymity (only 5 "
                        "hash characters leave this box, no key); "
                        "account checks and the watcher ride "
                        "HaveIBeenPwned v3 and need "
                        "NM_OSINT_HIBP_KEY. Plain words: 'has "
                        "this password leaked', 'is my email in "
                        "a breach', 'watch my address'."})
        if action == "sources":
            rows = [{**row, "actions": list(row["actions"])}
                    for row in _BREACH_SOURCES]
            rows = _breach_filter(rows, query,
                                  ("id", "name", "description"))
            page, paging = _breach_page(rows, limit, offset)
            return _base({"sources": page, **paging,
                          "hibp_key_set": bool(key)})
        if action == "password":
            result = organ.check_password(password, fetcher=fetcher)
            if not result.get("ok"):
                return _breach_err(
                    _scrub(str(result.get("error")
                               or "password check failed"),
                           password or "", key),
                    kind="upstream", action=action)
            # The prefix already travelled to the range service;
            # it still never rides back out in an answer.
            return _base({
                "kind": "password",
                "pwned": bool(result.get("pwned")),
                "count": int(result.get("count") or 0),
                "note": "Pwned Passwords k-anonymity — only the "
                        "first 5 characters of the SHA-1 left "
                        "this box; the password and full hash "
                        "were never stored or echoed"})
        if action == "account":
            result = organ.check_account(target_norm, key=key,
                                         fetcher=fetcher)
            if not result.get("ok"):
                return _breach_err(
                    _scrub(str(result.get("error")
                               or "account check failed"), key),
                    kind="upstream", action=action)
            breaches = list(result.get("breaches") or [])
            page, paging = _breach_page(breaches, limit, offset)
            return _base({
                "kind": "account", "target": target_norm,
                "pwned": bool(result.get("pwned")),
                "breach_count": len(breaches),
                "breaches": page, **paging,
                "note": str(result.get("note") or "")})
        if action == "watched":
            store = _store()
            rows = [{"address": addr,
                     "seen_count": len(store.seen_names(addr))}
                    for addr in store.list_watched()]
            page, paging = _breach_page(rows, limit, offset)
            return _base({"watched": page, **paging,
                          "watched_count": len(rows),
                          "last_check": store.last_check()})
        if action == "seen":
            store = _store()
            if address_norm not in store.list_watched():
                return _breach_err(
                    f"{address_norm} is not watched — watch_add "
                    "it first", kind="not_found", action=action)
            names = store.seen_names(address_norm)
            page, paging = _breach_page(names, limit, offset)
            return _base({"address": address_norm, "seen": page,
                          **paging})
        if action == "watch_add":
            store = _store()
            if address_norm in store.list_watched():
                return _breach_err(
                    f"{address_norm} is already watched",
                    kind="refused", action=action)
            if not store.add(address_norm):
                return _breach_err(
                    f"could not watch {address_norm}",
                    kind="refused", action=action)
            return _base({
                "address": address_norm, "added": True,
                "watched_count": len(store.list_watched()),
                "last_check": store.last_check()})
        if action == "watch_remove":
            store = _store()
            if address_norm not in store.list_watched():
                return _breach_err(
                    f"{address_norm} is not watched",
                    kind="not_found", action=action)
            store.remove(address_norm)
            return _base({
                "address": address_norm, "removed": True,
                "watched_count": len(store.list_watched()),
                "last_check": store.last_check()})
        # check: one watcher tick, the same code the daily job runs
        store = _store()
        watched = store.list_watched()
        if watched and not key:
            return _breach_err(
                "no HIBP API key set — add NM_OSINT_HIBP_KEY to "
                "~/.nomorals/.env", kind="unavailable",
                action=action)
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home_path,
            osint=SimpleNamespace(hibp_key=key)))
        tick_notifier = notifier
        if notifier is not None and callable(notifier) \
                and not callable(getattr(notifier, "publish", None)):
            # A plain callable notifier: adapt to the organ's
            # publish(kind, title=, body=) contract.
            tick_notifier = SimpleNamespace(
                publish=lambda kind, title=None, body=None:
                notifier(kind, title=title, body=body))
        tick = organ.run_breach_watch_tick_once(
            context=context, notifier=tick_notifier,
            fetcher=fetcher,
            state_path=home_path / "data" / "breach_watch.json")
        extra = {
            "checked": list(tick.get("checked") or []),
            "checked_count": len(tick.get("checked") or []),
            "new": list(tick.get("new") or []),
            "new_count": len(tick.get("new") or []),
            "failed": list(tick.get("failed") or []),
            "skipped": str(tick.get("skipped") or ""),
            "watched_count": len(watched),
            "last_check": store.last_check(),
        }
        if tick.get("warning"):
            extra["warning"] = _scrub(str(tick["warning"]), key)
        if not tick.get("ok"):
            message = _scrub(str(tick.get("error")
                                 or "breach watch check failed"),
                             key)
            kind = "unavailable" if (
                "no HIBP API key" in message
                or "no home" in message) else "upstream"
            return _breach_err(message, kind=kind, action=action,
                               extra=extra)
        return _base(extra)
    except Exception as exc:  # noqa: BLE001 — honest upstream
        return _breach_err(
            _scrub(f"breach organ failed: {exc}",
                   password or "", key),
            kind="upstream", action=action)


def format_breach_query(out: Any) -> str:
    """Plain-words rendering for TG/WA parity. Never carries a
    password, a hash prefix or the HIBP key — they are not in
    the output this renders."""
    if not isinstance(out, dict):
        return "Breach check: failed"
    if not out.get("ok"):
        return f"Breach check: {out.get('error') or 'failed'}"
    action = out.get("action")
    lines: list[str] = []
    rows = lambda key: [r for r in (out.get(key) or [])  # noqa: E731
                        if isinstance(r, dict)] \
        if isinstance(out.get(key), list) else []
    if action in ("status", "home", "actions"):
        lines.append("Breach check actions:")
        lines += [f"• {r.get('name')}"
                  + (" (POST-only)" if r.get("post_only") else "")
                  + f" — {r.get('description')}"
                  for r in rows("catalogue")]
        watched = out.get("watched_count")
        lines.append(
            f"Watched: {watched if watched is not None else 'unknown'}"
            f" address(es) · last check: "
            f"{out.get('last_check') or 'never'} · HIBP key: "
            f"{'set' if out.get('hibp_key_set') else 'not set'}")
        if out.get("note"):
            lines.append(str(out["note"]))
    elif action == "sources":
        lines.append(f"Breach sources ({out.get('total')}):")
        lines += [f"• {r.get('id')} — {r.get('description')} "
                  f"({'key ' + str(r.get('env')) if r.get('key_required') else 'no key'})"
                  for r in rows("sources")]
    elif action == "password":
        count = out.get("count")
        count = count if isinstance(count, int) \
            and not isinstance(count, bool) and count > 0 else 0
        if out.get("pwned") is True:
            lines.append(
                f"🔓 this password has appeared in {count:,} "
                "known breach(es) — do not use it.")
            lines.append(
                "(k-anonymity — only 5 hash characters ever "
                "left this box).")
        else:
            lines.append(
                "✅ this password has not appeared in any known "
                "breach (k-anonymity — only 5 hash characters "
                "ever left this box).")
    elif action == "account":
        breaches = rows("breaches")
        total = out.get("breach_count")
        if not isinstance(total, int) or isinstance(total, bool):
            total = len(breaches)
        if out.get("pwned") is not True and not breaches:
            lines.append(
                f"✅ {out.get('target')} — clean, not found in "
                "HaveIBeenPwned data.")
        else:
            lines.append(
                f"🔓 {out.get('target')} appears in {total} "
                "breach(es):")
            for row in breaches:
                classes = row.get("data_classes")
                classes = [c for c in classes
                           if isinstance(c, str)] \
                    if isinstance(classes, list) else []
                when = f" — {row.get('date')}" if row.get("date") \
                    else ""
                lines.append(
                    f"  • {row.get('name')}{when} — exposed: "
                    f"{', '.join(classes) or 'data classes not listed'}")
    elif action == "watched":
        watched = rows("watched")
        if not watched and not out.get("total"):
            lines.append("No watched addresses yet — watch_add "
                         "one of your own addresses.")
        else:
            lines.append(
                f"Watched addresses ({out.get('total')}):")
            lines += [f"  • {r.get('address')} — "
                      f"{r.get('seen_count')} known breach(es)"
                      for r in watched]
    elif action == "seen":
        seen = [n for n in (out.get("seen") or [])
                if isinstance(n, str)] \
            if isinstance(out.get("seen"), list) else []
        if not seen and not out.get("total"):
            lines.append(
                f"{out.get('address')}: no breaches seen yet.")
        else:
            lines.append(
                f"{out.get('address')} — seen in "
                f"({out.get('total')}):")
            lines += [f"  • {name}" for name in seen]
    elif action == "watch_add":
        lines.append(
            f"Watching {out.get('address')} — a new breach "
            "naming it pages you once.")
    elif action == "watch_remove":
        lines.append(f"No longer watching {out.get('address')}.")
    elif action == "check":
        if out.get("skipped"):
            lines.append(
                f"Breach watch: {out.get('skipped')}.")
        elif out.get("new"):
            lines.append("New breach(es) on watched addresses:")
            lines += [f"  • {name}" for name in out["new"]
                      if isinstance(name, str)]
        else:
            lines.append(
                f"Watch check done — {out.get('checked_count')} "
                "address(es) checked, nothing new.")
        failed = [a for a in out.get("failed") or []
                  if isinstance(a, str)] \
            if isinstance(out.get("failed"), list) else []
        if failed:
            lines.append(
                f"Could not check: {', '.join(failed)}"
                + (f" ({out['warning']})"
                   if out.get("warning") else ""))
    else:
        lines.append("Breach check: done")
    if out.get("has_more"):
        lines.append("More available — page with limit/offset.")
    return "\n".join(lines)


# ── brain tools ────────────────────────────────────────────────────────────


def _hibp_key_from_context(context: Any) -> str:
    try:
        settings = getattr(context, "settings", None) if context else None
        if settings is None:
            return ""
        osint = getattr(settings, "osint", None)
        if osint is None:
            return ""
        key = getattr(osint, "hibp_key", "")
    except Exception:  # noqa: BLE001 - a broken context is no key
        return ""
    return key if isinstance(key, str) else ""


def _home_path(context: Any) -> Path | None:
    try:
        settings = getattr(context, "settings", None) if context else None
        if settings is None:
            return None
        home = getattr(settings, "home_path", None) \
            or getattr(settings, "home", None)
    except Exception:  # noqa: BLE001 - a broken context is no home
        return None
    if not isinstance(home, (str, Path)) or not str(home).strip():
        return None
    return Path(home)


def register(registry: Any) -> None:
    """Attach the ``breach_password`` + ``breach_watch`` tools."""
    context = registry.context

    @registry.register(
        "breach_password",
        description=(
            "Has this password appeared in a known breach? Pwned "
            "Passwords k-anonymity: only the first 5 characters of the "
            "password's SHA-1 ever leave this box; the password itself "
            "and the full hash are never stored or logged. Free, no key. "
            "password=<the password to check, exactly as given>. "
            "Returns ok, pwned, count."
        ),
        capability=Capability.NET_OUT,
    )
    def breach_password_tool(password: str = "") -> dict[str, Any]:
        # Exact string, never stripped or coerced: a spaces-only
        # password is a password, a non-string is refused by name.
        if not isinstance(password, str) or not password:
            raise ValueError(
                "breach_password needs a password (a non-empty string)")
        out = breach_query("password", password=password)
        if not out.get("ok"):
            out = {**out, "kind": "password", "pwned": False,
                   "count": 0}
        return out

    @registry.register(
        "breach_watch",
        description=(
            "Watch the owner's own addresses for new breaches: add or "
            "remove a watched address, list them, show the watch "
            "status, or run a check now. A new breach naming a watched "
            "address pages the owner once. action=<add|remove|list|"
            "status|check>; address=<email> for add/remove."
        ),
        capability=Capability.NET_OUT,
    )
    def breach_watch_tool(action: str = "list",
                          address: str = "") -> dict[str, Any]:
        if action is not None and not isinstance(action, str):
            raise ValueError("breach_watch action must be a string")
        if address is not None and not isinstance(address, str):
            raise ValueError("breach_watch address must be a string")
        action = (action or "list").strip().lower()
        if action not in ("add", "remove", "list", "status", "check"):
            raise ValueError(
                "breach_watch action must be add|remove|list|status|check")
        home = _home_path(context)
        if home is None:
            raise ValueError("breach_watch needs a home directory")
        address = (address or "").strip().lower()

        def _watched() -> list[str]:
            out = breach_query("watched", home=home,
                               limit=1_000_000)
            return [row["address"] for row in out.get("watched", [])]

        if action == "add":
            out = breach_query("watch_add", address=address,
                               home=home)
            if not out.get("ok") \
                    and out.get("error_kind") == "bad_input":
                raise ValueError(str(out.get("error")
                                     or "breach_watch add needs "
                                        "an email address"))
            return {"ok": bool(out.get("ok")), "action": "add",
                    "address": address, "watched": _watched()}
        if action == "remove":
            out = breach_query("watch_remove", address=address,
                               home=home)
            return {"ok": bool(out.get("ok")), "action": "remove",
                    "address": address, "watched": _watched()}
        if action == "list":
            out = breach_query("status", home=home, limit=1)
            return {"ok": True, "action": "list",
                    "watched": _watched(),
                    "last_check": out.get("last_check")}
        if action == "status":
            out = breach_query("status", home=home, limit=1)
            watched = _watched()
            seen = {}
            for addr in watched:
                seen_out = breach_query("seen", address=addr,
                                        home=home,
                                        limit=1_000_000)
                seen[addr] = list(seen_out.get("seen") or [])
            return {"ok": True, "action": "status",
                    "watched": watched,
                    "last_check": out.get("last_check"),
                    "seen": seen}
        # check: one tick, right now — the daily job's own code
        out = breach_query(
            "check", home=home,
            hibp_key=_hibp_key_from_context(context) or None)
        return {"ok": bool(out.get("ok")), "action": "check",
                "checked": list(out.get("checked") or []),
                "new": list(out.get("new") or []),
                "failed": list(out.get("failed") or []),
                "skipped": str(out.get("skipped") or ""),
                "error": str(out.get("error") or ""),
                **({"error_kind": out["error_kind"]}
                   if out.get("error_kind") else {}),
                "last_check": out.get("last_check"),
                "reply": out.get("reply", "")}
