"""RuntimeReachMixin: PartnerRuntime command group (reachability wave).

Commands added here expose capabilities that already existed in code but
had no chat surface: temp mail / temp SMS (per-user inboxes), the
browser tool, paper trading, the people spine, the commitment ledger,
and focus sessions.

Per-user scoping (temp mail / temp SMS): an inbox is stored under the
requester's identity (``chat_key`` + platform ``sender_id``), and a
read from any other identity is refused. A temp inbox created in one
chat can never be read from another chat or by another user.
"""

from __future__ import annotations

import json
import re
import threading
import time
from typing import Any

from ...core.limits import register_cap
from ...core.logging_setup import get_logger
from .failures import record_failure

_log = get_logger(__name__)

#: Lazy-init guard for the runtime's cached singletons (session
#: store, takeover manager, browser service, proxy pool). Several
#: agents can spawn browsers concurrently — without this, two
#: threads build two stores and the loser's sessions vanish
#: (each instance saves only its own dict). Double-checked
#: locking: the fast path reads the attribute, the slow path
#: builds under the lock.
_INIT_LOCK = threading.Lock()

#: Temp-mail inboxes live at most a day; temp numbers a couple of hours.
#: KV TTL expiry makes a stale inbox read as "none" — the honest answer
#: is "run /tempmail new", never a resurrected address.
_TEMP_MAIL_TTL_S = 86400.0
_TEMP_SMS_TTL_S = 7200.0
#: Chat replies stay bounded — a full email body is truncated, never dumped.
#: Registered cap (slice 27); 0 = no truncation (``BrowserSession.text``
#: slices ``[:0]`` to empty, so the call site passes ``10**18`` at 0 —
#: the same unlimited sentinel ``memory/manager.py`` uses).
_MAX_BODY_CHARS = register_cap(
    "NM_AGENTS_PARTNER_RUNTIME_REACH_MAX_BODY_CHARS",
    2000,
    area="agents",
    what="most chars of a message body / page text shown in chat (0 = unlimited)",
)


def _tempmail_dies_in(expires_at: float) -> str:
    """Human countdown to an expires_at: 'in 9m 12s' / '9m ago'."""
    delta = expires_at - time.time()
    past = delta < 0
    total = max(0, int(abs(delta)))
    mins, secs = divmod(total, 60)
    if mins >= 60:
        hours, mins = divmod(mins, 60)
        text = f"{hours}h {mins}m"
    elif mins:
        text = f"{mins}m {secs}s"
    else:
        text = f"{secs}s"
    return f"{text} ago" if past else f"in {text}"


def _own_domain_live_expires(address: str) -> float | None:
    """Live expires_at for an own-domain address from the store, or
    None when the mailbox is gone or the rung is unconfigured. The
    store is authoritative — the per-user record can outlive the
    mailbox (its KV TTL is 24h), so a reaper-deleted inbox must read
    as gone here, never as alive. Never raises."""
    try:
        from ...accounts import temp_mail as _tm

        box = _tm.get_provider("owndomain")._store_for().mailbox(address)
    except Exception:  # noqa: BLE001 - store failure reads as gone
        return None
    return float(box["expires_at"]) if box else None


def _attach_approval_receipt(result: dict[str, Any],
                             approver: Any) -> None:
    """Attach a run's consequential verdicts to its result IN PLACE.

    The receipt names every consequential verdict, and a stop at an
    approval says WHY — owner denied / no answer / no channel —
    never a bare denial. Shared by the model-driven runner and the
    recipe-replay runner: both doors report the same way.
    """
    outcomes = getattr(approver, "outcomes", None) or []
    if not outcomes:
        return
    result["consequential_approvals"] = list(outcomes)
    last = outcomes[-1]
    if result.get("stopped_reason") == "approval denied / no approver":
        verdict_lines = {
            "denied": "approval denied by owner",
            "timeout": "approval timed out (no owner answer)",
            "no_channel": "approval impossible (no owner channel)",
        }
        line = verdict_lines.get(str(last.get("verdict", "")))
        if line:
            result["stopped_reason"] = (
                f"{line}: {last.get('kind', '')} on "
                f"{last.get('url', '')} — run stopped")


#: Flow step kinds the session-replay driver can actually drive
#: on a live tab (shared or attached). Anything else fails the
#: save loudly — a replay never silently skips a step.
_REPLAYABLE_STEP_KINDS = frozenset({
    "navigate", "click", "click_at", "fill", "type", "key",
    "select", "check", "submit", "wait", "wait_text", "scroll",
    "back",
})


def _parse_kv(text: str) -> dict[str, str]:
    """Parse ``key value`` pairs from a command tail.

    ``goal`` swallows the rest of the string (a goal is free
    text, not one token). Unknown keys are kept verbatim — the
    caller decides what is an error.
    """
    kv: dict[str, str] = {}
    tokens = (text or "").strip().split()
    i = 0
    while i < len(tokens):
        key = tokens[i].lower()
        if key == "goal":
            kv["goal"] = " ".join(tokens[i + 1:])
            break
        if i + 1 < len(tokens):
            kv[key] = tokens[i + 1]
            i += 2
        else:
            i += 1
    return kv


class RuntimeReachMixin:
    """RuntimeReachMixin for :class:`PartnerRuntime`."""

    # ── per-user temp-inbox store ──────────────────────────────────────
    def _temp_kv(self) -> Any:
        """KVStore namespaced to temp inboxes, or None when no DB."""
        db = getattr(self.context, "db", None)
        if db is None:
            return None
        from ...storage.kv import KVStore

        return KVStore(db).namespaced("temp_inbox")

    @staticmethod
    def _temp_owner(message: Any, chat_key: str) -> str:
        """Identity a temp inbox belongs to.

        ``message=None`` means an internal call, which runs as the
        owner. Otherwise the platform sender id disambiguates users
        sharing one group chat; the chat key is the fallback when the
        adapter did not supply a sender id.
        """
        if message is None:
            return "owner:internal"
        sid = (getattr(message, "sender_id", "") or "").strip()
        if sid:
            return f"{chat_key}:{sid}"
        return chat_key

    def _temp_load(self, kind: str, message: Any, chat_key: str) -> Any:
        """Stored temp record for this identity, or None."""
        kv = self._temp_kv()
        if kv is None:
            return None
        rec = kv.get(f"{kind}:{self._temp_owner(message, chat_key)}")
        if not isinstance(rec, dict):
            return None
        return rec

    def _temp_save(self, kind: str, message: Any, chat_key: str,
                   record: dict[str, Any], ttl: float) -> bool:
        kv = self._temp_kv()
        if kv is None:
            return False
        record = dict(record)
        record["owner"] = self._temp_owner(message, chat_key)
        kv.set(f"{kind}:{record['owner']}", record, ttl=ttl)
        return True

    def _temp_forget(self, kind: str, message: Any, chat_key: str) -> bool:
        kv = self._temp_kv()
        if kv is None:
            return False
        try:
            kv.delete(f"{kind}:{self._temp_owner(message, chat_key)}")
        except AttributeError:
            return False
        return True

    # ── temp mail: /tempmail /checkmail ─────────────────────────────────
    def _control_tempmail(self, tail: str, *, chat_key: str = "",
                          message: Any = None) -> str:
        """Temp inbox: /tempmail new | status | extend | forget (bare shows it)."""
        from ...accounts import temp_mail as _tm

        verb = (tail or "").strip().split(None, 1)[0].lower() \
            if (tail or "").strip() else ""
        if verb in ("new", "generate", "create"):
            try:
                addr = _tm.grab_address_cascade()
            except Exception as exc:  # noqa: BLE001 - providers are network
                return f"couldn't get a temp address — all providers failed ({exc})"
            if not self._temp_save("mail", message, chat_key, {
                    "address": addr.address, "login": addr.login,
                    "domain": addr.domain, "provider": addr.provider,
                    "token": addr.token,
                    "expires_at": addr.expires_at}, _TEMP_MAIL_TTL_S):
                return "temp-mail storage is off in this session."
            if addr.provider == "owndomain" and addr.expires_at:
                return (f"temp inbox: {addr.address} (via owndomain — "
                        "your own domain)\nsend mail to it, then "
                        "/checkmail to read it. "
                        f"It dies {_tempmail_dies_in(addr.expires_at)}; "
                        "/tempmail extend adds 10 more · /tempmail "
                        "forget drops it now.")
            return (f"temp inbox: {addr.address} (via {addr.provider})\n"
                    "send mail to it, then /checkmail to read it. "
                    "It expires in 24h; /tempmail forget drops it now.")
        if verb == "forget":
            self._temp_forget("mail", message, chat_key)
            return "temp inbox forgotten."
        if verb == "extend":
            rec = self._temp_load("mail", message, chat_key)
            if rec is None:
                return "no temp inbox here — /tempmail new makes one."
            if str(rec.get("provider", "")) != "owndomain":
                return ("only own-domain inboxes extend — this one is "
                        f"via {rec.get('provider')}.")
            addr = _tm.TempAddress(
                address=str(rec.get("address", "")),
                login=str(rec.get("login", "")),
                domain=str(rec.get("domain", "")),
                provider="owndomain",
                token=str(rec.get("token", "")),
                expires_at=float(rec.get("expires_at") or 0))
            try:
                new_expires = _tm.get_provider("owndomain") \
                    .extend_address(addr)
            except Exception as exc:  # noqa: BLE001
                return f"couldn't extend that inbox ({exc})"
            if not new_expires:
                return ("that inbox is already gone — /tempmail new "
                        "makes a fresh one.")
            rec["expires_at"] = new_expires
            self._temp_save("mail", message, chat_key, rec,
                            _TEMP_MAIL_TTL_S)
            return (f"extended — {addr.address} now dies "
                    f"{_tempmail_dies_in(new_expires)}.")
        if verb in ("status", ""):
            rec = self._temp_load("mail", message, chat_key)
            if rec is None:
                if verb == "status":
                    return "no temp inbox here — /tempmail new makes one."
                return ("usage: /tempmail new — get a temp inbox\n"
                        "       /checkmail — read it\n"
                        "       /tempmail status | extend | forget")
            expires_at = float(rec.get("expires_at") or 0)
            if str(rec.get("provider", "")) == "owndomain":
                live = _own_domain_live_expires(
                    str(rec.get("address", "")))
                if live is None:
                    if expires_at:
                        return ("that inbox is gone — it died "
                                f"{_tempmail_dies_in(expires_at)} · "
                                "/tempmail new makes a fresh one.")
                    return ("that inbox is gone — /tempmail new makes "
                            "a fresh one.")
                expires_at = live
            if expires_at:
                if expires_at <= time.time():
                    return ("that inbox is gone — it died "
                            f"{_tempmail_dies_in(expires_at)} · "
                            "/tempmail new makes a fresh one.")
                return (f"temp inbox: {rec.get('address')} "
                        f"(via {rec.get('provider')})\n"
                        f"dies {_tempmail_dies_in(expires_at)} · "
                        "/checkmail to read it · /tempmail extend adds "
                        "10 minutes · /tempmail new for a fresh one.")
            return (f"temp inbox: {rec.get('address')} "
                    f"(via {rec.get('provider')})\n"
                    "/checkmail to read it · /tempmail new for a fresh one.")
        return ("usage: /tempmail new — get a temp inbox\n"
                "       /checkmail — read it\n"
                "       /tempmail status | extend | forget")

    def _control_checkmail(self, tail: str, *, chat_key: str = "",
                           message: Any = None) -> str:
        """Read the caller's temp inbox: /checkmail [read <n> | code | forget]."""
        from ...accounts import temp_mail as _tm

        rec = self._temp_load("mail", message, chat_key)
        if rec is None:
            return "no temp inbox here (it may have expired) — /tempmail new makes one."
        expires_at = float(rec.get("expires_at") or 0)
        if str(rec.get("provider", "")) == "owndomain":
            live = _own_domain_live_expires(str(rec.get("address", "")))
            if live is None:
                if expires_at:
                    return ("that inbox died "
                            f"{_tempmail_dies_in(expires_at)} — "
                            "/tempmail new makes a fresh one.")
                return ("that inbox is gone — /tempmail new makes a "
                        "fresh one.")
            expires_at = live
        if expires_at and expires_at <= time.time():
            return ("that inbox died "
                    f"{_tempmail_dies_in(expires_at)} — /tempmail new "
                    "makes a fresh one.")
        addr = _tm.TempAddress(
            address=str(rec.get("address", "")),
            login=str(rec.get("login", "")),
            domain=str(rec.get("domain", "")),
            provider=str(rec.get("provider", "")),
            token=str(rec.get("token", "")))
        try:
            prov = _tm.get_provider(addr.provider or "1secmail")
        except ValueError as exc:
            return str(exc)
        parts = (tail or "").strip().split(None, 1)
        verb = parts[0].lower() if parts else ""
        rest = parts[1] if len(parts) > 1 else ""
        if verb == "forget":
            self._temp_forget("mail", message, chat_key)
            return "temp inbox forgotten."
        try:
            msgs = prov.get_messages(addr)
        except Exception as exc:  # noqa: BLE001 - providers are network
            return f"couldn't read the inbox ({exc})"
        if verb == "code":
            for m in msgs[:5]:
                try:
                    full = prov.read_message(addr, m)
                except Exception as exc:  # noqa: BLE001 - one bad read skips
                    record_failure("runtime_reach._control_checkmail", exc)
                    continue
                if full.code:
                    return (f"code: {full.code}\nfrom: {full.sender}\n"
                            f"subject: {full.subject}")
            return "no verification code in the inbox yet."
        if verb in ("read", "show"):
            try:
                idx = int((rest or "1").strip()) - 1
            except ValueError:
                return "usage: /checkmail read <n> — e.g. /checkmail read 1"
            if idx < 0 or idx >= len(msgs):
                return f"only {len(msgs)} message(s) in the inbox."
            try:
                full = prov.read_message(addr, msgs[idx])
            except Exception as exc:  # noqa: BLE001
                return f"couldn't read that message ({exc})"
            body = (full.body_text or "").strip()
            if _MAX_BODY_CHARS and len(body) > _MAX_BODY_CHARS:
                body = body[:_MAX_BODY_CHARS] + "… [truncated]"
            code_line = f"\ncode: {full.code}" if full.code else ""
            return (f"from: {full.sender}\nsubject: {full.subject}\n"
                    f"date: {full.date}{code_line}\n\n{body or '(empty body)'}")
        if verb in ("", "list"):
            if not msgs:
                return (f"inbox for {addr.address} is empty — "
                        "nothing arrived yet.")
            lines = [f"inbox for {addr.address} ({len(msgs)}):"]
            for i, m in enumerate(msgs, 1):
                lines.append(f"  {i}. {m.sender} — {m.subject} ({m.date})")
            lines.append("read one: /checkmail read <n> · code: /checkmail code")
            return "\n".join(lines)
        return "usage: /checkmail [read <n> | code | forget]"

    # ── temp SMS: /vnumber /checksms ────────────────────────────────────
    def _control_vnumber(self, tail: str, *, chat_key: str = "",
                         message: Any = None) -> str:
        """Temp number: /vnumber [country] | new [country] | status | forget."""
        from ...accounts import temp_sms as _ts

        parts = (tail or "").strip().split()
        verb = parts[0].lower() if parts else ""
        if verb in ("status",):
            rec = self._temp_load("sms", message, chat_key)
            if rec is None:
                return "no temp number here — /vnumber new [country] gets one."
            shown = rec.get("number") or rec.get("masked") or "?"
            return (f"temp number: {shown} "
                    f"(via {rec.get('provider')}, {rec.get('country')})\n"
                    "/checksms to read it · /vnumber new for a fresh one.")
        if verb == "forget":
            self._temp_forget("sms", message, chat_key)
            return "temp number forgotten."
        country = "us"
        if verb in ("new", "get"):
            if len(parts) > 1:
                country = parts[1].lower()
        elif verb:
            country = verb
        else:
            rec = self._temp_load("sms", message, chat_key)
            if rec is not None:
                shown = rec.get("number") or rec.get("masked") or "?"
                return (f"temp number: {shown} "
                        f"(via {rec.get('provider')}, {rec.get('country')})\n"
                        "/checksms to read it · /vnumber new for a fresh one.")
            return ("usage: /vnumber new [country] — get a temp number\n"
                    "       /checksms — read SMS on it\n"
                    "       /vnumber status | forget")
        info = _ts.grab_number_cascade(country=country)
        if info.get("status") != "ok":
            return (f"couldn't get a temp number for {country} "
                    f"({info.get('notes', 'all sources exhausted')})")
        if not self._temp_save("sms", message, chat_key, dict(info),
                               _TEMP_SMS_TTL_S):
            return "temp-number storage is off in this session."
        shown = info.get("number") or info.get("masked") or "?"
        return (f"temp number: {shown} "
                f"(via {info.get('provider')}, {info.get('country')})\n"
                "send SMS to it, then /checksms to read it. "
                "It expires in 2h; /vnumber forget drops it now.")

    def _control_checksms(self, tail: str, *, chat_key: str = "",
                          message: Any = None) -> str:
        """Read SMS on the caller's temp number: /checksms [code | forget]."""
        from ...accounts import temp_sms as _ts

        rec = self._temp_load("sms", message, chat_key)
        if rec is None:
            return ("no temp number here (it may have expired) — "
                    "/vnumber new [country] gets one.")
        try:
            prov = _ts.get_provider(str(rec.get("provider", "simcodes")))
        except ValueError as exc:
            return str(exc)
        num = _ts.TempNumber(
            number=str(rec.get("number", "")),
            masked=str(rec.get("masked", "")),
            country=str(rec.get("country", "us")),
            country_name=str(rec.get("country_name", "")),
            provider=str(rec.get("provider", "simcodes")),
            inbox_id=str(rec.get("inbox_id", "")))
        verb = (tail or "").strip().split(None, 1)[0].lower() \
            if (tail or "").strip() else ""
        if verb == "forget":
            self._temp_forget("sms", message, chat_key)
            return "temp number forgotten."
        try:
            msgs = prov.get_messages(num)
        except Exception as exc:  # noqa: BLE001 - providers are network
            return f"couldn't read the SMS inbox ({exc})"
        if verb == "code":
            for m in msgs:
                if m.code:
                    return f"code: {m.code}\nfrom: {m.sender}\n{m.body[:300]}"
            return "no verification code in the SMS inbox yet."
        if verb in ("", "list"):
            if not msgs:
                return "SMS inbox is empty — nothing arrived yet."
            lines = [f"SMS for {num.number or num.masked} ({len(msgs)}):"]
            for m in msgs[:20]:
                code = f" [code {m.code}]" if m.code else ""
                lines.append(f"  {m.sender}: {m.body[:160]}{code}")
            lines.append("latest code: /checksms code")
            return "\n".join(lines)
        return "usage: /checksms [code | forget]"

    # ── browser: /browser ──────────────────────────────────────────────
    def _control_browser(self, tail: str, *, chat_key: str = "",
                         message: Any = None) -> str:
        """The browser tool in chat: /browser open|text|links|forms <url>.

        ``takeover`` is the owner-only takeover verb:
        ``/browser takeover`` = active takeover sessions;
        ``/browser takeover <url>`` = open a live tab on the URL and run
        the challenge ladder (self-solve first, takeover last resort).
        """
        parts = (tail or "").strip().split(None, 1)
        if parts and parts[0].lower() == "takeover":
            rest = parts[1].strip() if len(parts) > 1 else ""
            return self._control_browser_takeover(
                rest, chat_key=chat_key, message=message)
        if parts and parts[0].lower() == "start":
            rest = parts[1].strip() if len(parts) > 1 else ""
            return self._control_browser_start(
                rest, chat_key=chat_key, message=message)
        if parts and parts[0].lower() == "proxies":
            rest = parts[1].strip() if len(parts) > 1 else ""
            return self._control_browser_proxies(
                rest, chat_key=chat_key, message=message)
        if parts and parts[0].lower() == "proxy":
            rest = parts[1].strip() if len(parts) > 1 else ""
            return self._control_browser_proxy(
                rest, chat_key=chat_key, message=message)
        if parts and parts[0].lower() == "browser":
            rest = parts[1].strip() if len(parts) > 1 else ""
            return self._control_browser_browser(
                rest, chat_key=chat_key, message=message)
        if parts and parts[0].lower() in ("status", "caps", "engines"):
            return self._control_browser_status(
                parts[0].lower(), message=message)
        if parts and parts[0].lower() == "sessions":
            return self._control_browser_sessions(
                chat_key=chat_key, message=message)
        if parts and parts[0].lower() == "give":
            rest = parts[1].strip() if len(parts) > 1 else ""
            return self._control_browser_give(
                rest, chat_key=chat_key, message=message)
        if parts and parts[0].lower() == "devon":
            rest = parts[1].strip() if len(parts) > 1 else ""
            return self._control_browser_devon(
                rest, chat_key=chat_key, message=message)
        if parts and parts[0].lower() == "close":
            rest = parts[1].strip() if len(parts) > 1 else ""
            return self._control_browser_close(
                rest, chat_key=chat_key, message=message)
        if parts and parts[0].lower() == "watch":
            rest = parts[1].strip() if len(parts) > 1 else ""
            return self._control_browser_watch(
                rest, chat_key=chat_key, message=message)
        if parts and parts[0].lower() == "unwatch":
            return self._control_browser_unwatch(
                chat_key=chat_key, message=message)
        if parts and parts[0].lower() == "run":
            rest = parts[1].strip() if len(parts) > 1 else ""
            return self._control_browser_run(
                rest, chat_key=chat_key, message=message)
        if parts and parts[0].lower() == "recipe":
            rest = parts[1].strip() if len(parts) > 1 else ""
            return self._control_browser_recipe(
                rest, chat_key=chat_key, message=message)
        if parts and parts[0].lower() in ("approve", "deny"):
            rest = parts[1].strip() if len(parts) > 1 else ""
            return self._control_browser_approval(
                rest, approved=parts[0].lower() == "approve",
                message=message)
        if len(parts) < 2:
            return ("usage: /browser status — honest backend/engines/"
                    "caps report (owner-only)\n"
                    "       /browser caps — every cap + env knob "
                    "(owner-only)\n"
                    "       /browser engines — selectable browsers, "
                    "probed live (owner-only)\n"
                    "       /browser open <url> — fetch + show the text\n"
                    "       /browser text <url> — page text only\n"
                    "       /browser links <url> — outgoing links\n"
                    "       /browser forms <url> — forms + fields\n"
                    "       /browser start [url] — open the browser "
                    "for YOU to drive (owner-only)\n"
                    "       /browser start [url] proxy <ref> browser "
                    "<name> [profile <id>] — with a proxy / engine "
                    "(owner-only)\n"
                    "       /browser proxies — the active proxy pool "
                    "(owner-only)\n"
                    "       /browser proxies refresh — re-scrape + "
                    "re-test the pool (owner-only)\n"
                    "       /browser proxy <session> <proxy|direct> — "
                    "switch proxy mid-session (owner-only)\n"
                    "       /browser browser <session> <name> "
                    "[profile <id>] — switch engine mid-session "
                    "(owner-only)\n"
                    "       /browser sessions — your sessions + live "
                    "tabs, who holds control (owner-only)\n"
                    "       /browser give <session> [goal] — hand a "
                    "session to Devon, same tab (owner-only)\n"
                    "       /browser devon — Devon's own browser: "
                    "profiles, status (owner-only)\n"
                    "       /browser devon start [url] [profile <name>] "
                    "[proxy <ref>] [goal <…>] — she drives her browser "
                    "(owner-only)\n"
                    "       /browser devon profile create <name> "
                    "[preset <p>] [proxy <ref>] [browser <engine>] | "
                    "delete <name> | claim <engine> <id> | list "
                    "<engine> (owner-only)\n"
                    "       /browser close <session> — close a "
                    "session's tab (owner-only)\n"
                    "       /browser takeover [url] — takeover sessions "
                    "(owner-only)\n"
                    "       /browser takeover <session> — take over a "
                    "live session yourself (owner-only)\n"
                    "       /browser run <url> [goal] — drive a live tab "
                    "with the agent loop (owner-only, background job)\n"
                    "       /browser run status [job] — job progress\n"
                    "       /browser recipe list|show|replay|delete — "
                    "compiled drive recipes (owner-only)\n"
                    "       /browser approve <id> — let a paused run do "
                    "its consequential step (owner-only)\n"
                    "       /browser deny <id> — stop that run at the "
                    "step (owner-only)\n"
                    "       /browser watch [session] — attach a live view "
                    "to a running browser session (owner-only)\n"
                    "       /browser unwatch — detach the live view "
                    "(owner-only)")
        verb, url = parts[0].lower(), parts[1].strip()
        if verb not in ("open", "text", "links", "forms", "headings"):
            return ("usage: /browser open|text|links|forms|headings <url>\n"
                    "       /browser start [url] — open the browser "
                    "for you to drive (owner-only)\n"
                    "       /browser proxies | proxy <session> "
                    "<proxy|direct> | browser <session> <name> "
                    "(owner-only)\n"
                    "       /browser sessions | give <session> [goal] | "
                    "close <session> (owner-only)\n"
                    "       /browser devon [profiles | profile … | start "
                    "…] — Devon's own browser (owner-only)\n"
                    "       /browser takeover [url] — takeover sessions "
                    "(owner-only)\n"
                    "       /browser takeover <session> — take over a "
                    "live session yourself (owner-only)\n"
                    "       /browser run <url> [goal] — agent loop on a "
                    "live tab (owner-only, background job)\n"
                    "       /browser run status [job] — job progress\n"
                    "       /browser watch [session] | unwatch — live "
                    "view (owner-only)\n"
                    "       /browser approve|deny <id> — answer a paused "
                    "run's consequential step (owner-only)")
        if not url.startswith(("http://", "https://")):
            return "give a full URL starting with http:// or https://"
        from ...tools.browser import BrowserSession
        try:
            # A command argument is the owner directing the
            # open himself — robots.txt governs autonomous
            # crawling, never this.
            sess = BrowserSession(origin="owner")
            opened = sess.open(url)
            if verb == "links":
                res = sess.links()
                out = [f"links on {opened.get('url')} ({len(res.get('links', []))}):"]
                for link in res.get("links", [])[:30]:
                    out.append(f"  {link.get('text', '')} → {link.get('url', '')}")
                return "\n".join(out) or "no links on that page."
            if verb == "forms":
                res = sess.extract(kind="forms")
                forms = res.get("forms", [])
                if not forms:
                    return "no forms on that page."
                out = [f"forms on {opened.get('url')} ({len(forms)}):"]
                for form in forms:
                    fields = ", ".join(
                        f"{f.get('name', '?')}({f.get('type', '?')})"
                        for f in form.get("fields", []))
                    out.append(f"  {form.get('method', '?')} "
                               f"{form.get('action', '')} [{fields}]")
                return "\n".join(out)
            if verb == "headings":
                res = sess.extract(kind="headings")
                heads = res.get("items", [])
                if not heads:
                    return "no headings on that page."
                out = [f"outline of {opened.get('url')}:"]
                for h in heads[:40]:
                    out.append(f"  {'#' * int(h.get('level', 1))} {h.get('text', '')}")
                return "\n".join(out)
            res = sess.text(max_chars=_MAX_BODY_CHARS or 10 ** 18)
            body = (res.get("text") or "").strip()
            title = res.get("title") or opened.get("title") or url
            if verb == "open":
                head = (f"{title}\n{opened.get('url')} "
                        f"(HTTP {opened.get('status')}, "
                        f"{opened.get('links', 0)} links, "
                        f"{opened.get('forms', 0)} forms)")
                return head + "\n\n" + (body or "(page has no readable text)")
            return body or "(page has no readable text)"
        except Exception as exc:  # noqa: BLE001 - network + parse errors
            return f"browser failed: {exc}"[:500]

    # ── browser takeover: the Telegram seam ─────────────────────────────
    # The takeover library (browser/takeover.py + challenge.py) can issue
    # grants and format escalation messages, but it cannot reach the
    # owner by itself — its notifier is injected. These three helpers
    # close that seam: one persistent manager, one browser service, and
    # a notifier bound to the real partner-runtime Telegram sender.
    def _takeover_notifier(self) -> Any:
        """``(message, url) -> None`` sending escalations to the owner.

        Owner-only by construction: :class:`Notifier` resolves delivery
        targets from ``partner.owner_chats`` alone — a non-owner chat
        can never be a target. ``force=True`` bypasses dedupe because
        every wall escalation carries a FRESH one-time link; deduping a
        second escalation would strand the owner with the first grant's
        (expired) link. Proactive gates still apply for non-proactive
        kinds (none here), and per-chat proactive-off is honored.
        Never raises — a failed send must not break solving.
        """
        def _notify(message: str, url: str) -> None:
            try:
                from ..notifier import Notifier

                Notifier(self.context, self.gateway).publish(
                    kind="browser-takeover",
                    title="🧱 Browser wall — your turn",
                    body=message,
                    force=True,
                    channels=["telegram"],
                    alert_hints={"actionable": True,
                                 "subject": "browser wall"},
                )
            except Exception:  # noqa: BLE001 - notify failure is reported
                _log.warning("takeover escalation notify failed",
                             exc_info=True)

        return _notify

    def _takeover_manager(self) -> Any:
        """The ONE persistent takeover manager for this runtime.

        Grants must be visible to both the challenge ladder (which
        issues them) and ``/browser takeover`` (which lists them), and
        the stream server must stay up — so the manager is built once
        and cached, never fresh per command.
        """
        mgr = getattr(self, "_takeover_manager_inst", None)
        if mgr is None:
            with _INIT_LOCK:
                mgr = getattr(self, "_takeover_manager_inst", None)
                if mgr is None:
                    from ...browser.takeover import (
                        TakeoverConfig, shared_manager)

                    cfg = TakeoverConfig.from_settings(self.settings)
                    # One manager per data dir per process
                    # (shared_manager): the brain tool's browser_watch
                    # issues grants on this same manager, so its links
                    # are served and listed by the same server
                    # /browser takeover sees.
                    mgr = shared_manager(
                        cfg,
                        data_dir=self.settings.resolve("data/takeover"),
                        notifier=self._takeover_notifier())
                    self._takeover_manager_inst = mgr
        # The takeover page's one-tap switcher routes through the
        # manager's control endpoint — the runtime owns the switch
        # (it knows sessions, the pool and the engines).
        mgr.options_handler = self._takeover_page_options
        mgr.switch_handler = self._takeover_page_switch
        # The viewer panels (downloads, flows) route the same way.
        mgr.downloads_handler = self._takeover_page_downloads
        mgr.flows_handler = self._takeover_page_flows
        return mgr

    def _browser_service_for_takeover(self) -> Any:
        """The ONE browser service for takeover tabs (cached)."""
        svc = getattr(self, "_takeover_browser_service", None)
        if svc is None:
            with _INIT_LOCK:
                svc = getattr(self, "_takeover_browser_service", None)
                if svc is None:
                    from ...browser.service import BrowserService

                    svc = BrowserService(
                        data_dir=self.settings.resolve(
                            "data/browser-service"))
                    self._takeover_browser_service = svc
        return svc

    # ── same-tab hand-off (shared tabs) ─────────────────────────────
    # A user session's tab lives on ONE dedicated owner thread for
    # its whole life (browser/shared_tab.py): the owner drives it
    # over CDP, Devon drives the SAME tab through the marshalled
    # proxy — no second tab, no lost state. The runtime keeps one
    # SharedTab per session id; opening, closing and relaunching
    # all go through it.
    def _shared_tabs(self) -> dict[str, Any]:
        tabs = getattr(self, "_shared_tabs_inst", None)
        if tabs is None:
            tabs = {}
            self._shared_tabs_inst = tabs
        return tabs

    def _shared_tab_for(self, session_id: str) -> Any | None:
        return self._shared_tabs().get((session_id or "").strip())

    def _open_shared_user_tab(self, service: Any, session_name: str,
                              url: str, *, proxy: str = "",
                              **open_kwargs: Any) -> Any:
        """Open a user session's tab on its own owner thread."""
        from ...browser.shared_tab import SharedTab

        return SharedTab.open(service, session_name, url, proxy=proxy,
                              **open_kwargs)

    def _drop_shared_tab(self, session_id: str) -> None:
        """Close a session's shared tab (owner thread) and forget
        it. Best-effort — never raises."""
        shared = self._shared_tabs().pop((session_id or "").strip(),
                                         None)
        if shared is None:
            return
        try:
            shared.close()
        except Exception:  # noqa: BLE001 - close never raises
            _log.debug("shared tab close failed", exc_info=True)

    def _devon_browser(self) -> Any:
        """Devon's OWN browser (cached): her profiles, her
        service, her estate — never the user's."""
        browser = getattr(self, "_devon_browser_inst", None)
        if browser is None:
            from ...browser.devon_browser import DevonBrowser

            browser = DevonBrowser(
                self.settings.resolve("data/devon-browser"))
            self._devon_browser_inst = browser
        return browser

    def _give_jobs(self) -> dict[str, Any]:
        """Live same-tab give jobs, by user session id. A job is
        removed when its runner finishes — the takeover path
        consults this to park Devon before taking the tab back."""
        jobs = getattr(self, "_give_jobs_inst", None)
        if jobs is None:
            jobs = {}
            self._give_jobs_inst = jobs
        return jobs

    def _control_webnav(self, tail: str, *, chat_key: str = "",
                        message: Any = None) -> str:
        """Non-visual web navigation in chat: /webnav <url> [steps...].

        One DomDriver session for the whole command — navigate once,
        then run the step words in order (observe | extract [kind] |
        find [role] <name> | click <target> | fill <target> = <value>
        | submit | wait ... | eval <js> | box <ref> | ...). Owner-only
        (the gate runs before dispatch); a missing Playwright /
        Chromium or a dead route is reported honestly, never faked.
        No login anywhere.
        """
        from ...tools.webnav import (
            format_webnav_result,
            parse_webnav_steps,
            split_webnav_tail,
            webnav_run,
        )

        words = split_webnav_tail(tail)
        if not words:
            return self._control_webnav_help()
        url = words[0]
        if url.lower() in ("help", "?"):
            return self._control_webnav_help()
        try:
            steps = parse_webnav_steps(words[1:]) or [{"action": "observe"}]
            result = webnav_run(url, steps)
            return format_webnav_result(result)
        except Exception as exc:  # noqa: BLE001 - chat replies, never traces
            record_failure("runtime_reach._control_webnav", exc)
            _log.exception("webnav command failed: %s", exc)
            return f"webnav: failed ({exc})"

    def _control_webnav_help(self) -> str:
        return (
            "webnav — non-visual web navigation (owner-only):\n"
            "/webnav <url> — read the page as an accessibility tree\n"
            "/webnav <url> extract [tables|headings|links|forms|text]\n"
            "/webnav <url> find [role] <name> | click <target>\n"
            "/webnav <url> fill <target> = <value> | submit [target]\n"
            "/webnav <url> wait text <text> | wait url <pattern>\n"
            "/webnav <url> eval <js> | back|forward|reload | box <ref>\n"
            "steps run in order, in one browser session; "
            "refs live only inside that session")

    def _control_browser_takeover(self, tail: str, *, chat_key: str = "",
                                  message: Any = None) -> str:
        """Owner-only: ``/browser takeover [url]``.

        No URL → status of active takeover sessions (metadata only —
        never the token-bearing link). With a URL → open a live tab on
        it and run the challenge ladder: self-solve first, takeover
        LAST. On a wall the escalation (attempt receipt + link) is sent
        to the owner's Telegram AND returned here. The verb never
        blocks waiting for the owner — the grant stays open until the
        owner taps Done (then the wall is verified before resume) or
        it expires.
        """
        if message is None or not self._is_operator(message):
            return "takeover is owner-only — run it from the owner's chat."
        mgr = self._takeover_manager()
        rest = (tail or "").strip()
        if not rest:
            grants = mgr.active_grants()
            if not grants:
                return "no active takeover sessions."
            lines = ["active takeover sessions:"]
            for g in grants:
                exp = f"expires in {g['expires_in_s']}s"
                warn = (" — ⚠️ host-network-only link "
                        "(set NM_TAKEOVER_BASE_URL for a public link)"
                        if g["needs_public_base"] else "")
                lines.append(
                    f"  {g['session_id']} — {g['task_label']} "
                    f"({g['signal_kind']}, {exp}){warn}")
            return "\n".join(lines)
        if not rest.startswith(("http://", "https://")):
            return self._control_browser_takeover_session(
                rest, chat_key=chat_key, message=message)
        url = rest.split()[0]
        if not url.startswith(("http://", "https://")):
            return "give a full URL starting with http:// or https://"
        try:
            service = self._browser_service_for_takeover()
            tab = service.open_rendered_tab("takeover", url)
        except Exception as exc:  # noqa: BLE001 - playwright/config errors
            return f"takeover failed: could not open a live tab: {exc}"[:500]
        try:
            from ...browser.challenge import ChallengeSolver
            from ...browser.challenge_memory import ChallengeMemory
            from ...browser.service import RenderedTabTakeoverAdapter

            memory = ChallengeMemory(
                self.settings.resolve("data/takeover")
                / "challenge-memory.sqlite3")
            solver = ChallengeSolver(
                takeover_manager=mgr, notifier=self._takeover_notifier(),
                memory=memory,
                session_store=service.solved_session_store())
            outcome = solver.solve(
                tab=RenderedTabTakeoverAdapter(tab),
                resume_state={"step": 0, "url": url},
                owner_chat=chat_key or "",
                task_label=f"takeover {url}",
                session_id=f"takeover-{int(time.time() * 1000)}")
        except Exception as exc:  # noqa: BLE001 - solver errors are data
            return f"takeover failed: {exc}"[:500]
        if outcome.cleared:
            if outcome.via == "no_challenge":
                return f"no wall on {url} — page is clean."
            return f"wall cleared via {outcome.via} — no takeover needed."
        if outcome.via == "takeover_required":
            return ("wall persists and takeover is unavailable "
                    "(no takeover manager).")
        if outcome.takeover_url:
            lines = [f"takeover open: {outcome.takeover_url}",
                     "I also sent this link to your Telegram — solve the "
                     "challenge in the live view, then tap "
                     "\"Done, take over\"."]
            grant = outcome.takeover_grant
            if grant is not None and getattr(
                    grant, "needs_public_base", False):
                # Lead with it: a loopback link presented first reads
                # as a working link and dies silently on the phone.
                from ...browser.takeover import public_base_warning
                lines.insert(0, public_base_warning())
            return "\n".join(lines)
        return f"takeover failed: {outcome.message}"[:500]

    def _control_browser_takeover_session(self, ref: str, *,
                                          chat_key: str = "",
                                          message: Any = None) -> str:
        """Owner-only: ``/browser takeover <session>``.

        Take over a LIVE session by name — the one the owner is
        watching, or any live session. This is the owner-initiated
        half the wall flow never had: the takeover manager issues a
        one-time expiring link for the session's real tab (the same
        live page and pause semantics as a wall takeover), the link
        goes to the owner's Telegram AND is returned here, and a
        daemon watcher hands the session back the moment the owner
        taps Done — or when the grant expires, so Devon never stays
        parked forever. A run job driving the tab is parked at its
        next step boundary first (``BrowserRunJob.pause``); a tab
        with no driving loop is simply yours until Done. Plain-HTTP
        tabs have no live page to drive and are refused honestly —
        start a rendered run first.
        """
        if message is None or not self._is_operator(message):
            return "takeover is owner-only — run it from the owner's chat."
        # User sessions first: the owner taking back a tab they
        # handed to Devon. The give job is parked AND the shared
        # lease moves back to the owner (one driver at a time);
        # the grant is the session's own grant, re-issued.
        want = (ref or "").strip()
        store = self._user_session_store()
        urec = store.find(want) if want else None
        if urec is not None and getattr(urec, "status", "") == "live":
            return self._takeover_user_session(urec, chat_key=chat_key)
        from ...browser.sessions import (
            describe_sessions,
            find_live_tab,
            is_driveable_tab,
            live_sessions,
        )

        rec = find_live_tab(want) if want else None
        if rec is None:
            sessions = live_sessions()
            if not sessions:
                return ("no live browser session to take over — "
                        "sessions exist while a drive is running. "
                        "Start one with /browser start <url> (your "
                        "own session) or /browser run <url> (an agent "
                        "drive) first.")
            return (f"no live session {want!r}.\n"
                    + describe_sessions(sessions)
                    + "\n— say /browser takeover <name>.")
        tab = rec["tab"]
        if not is_driveable_tab(tab):
            return (f"session {rec['display']!r} is an HTTP tab — "
                    "there's no live page to drive. Start a rendered "
                    "run first: /browser run "
                    f"{rec['url'] or '<url>'}")
        mgr = self._takeover_manager()
        for grant in mgr.active_grants():
            if grant.get("task_label") == f"takeover {rec['session']}":
                return (f"takeover is already active on session "
                        f"{rec['display']!r} (expires in "
                        f"{grant['expires_in_s']}s) — the link was "
                        "sent to your Telegram when it opened.")
        parked = False
        # The session record carries the driving run's bound
        # pause/resume (None when no loop drives the tab). Parking
        # goes through the record — the chat verb owns no job
        # manager, and the record is the one place both surfaces
        # agree on.
        pause = rec.get("pause")
        resume = rec.get("resume")
        if callable(pause):
            try:
                parked = bool(pause())
            except Exception:  # noqa: BLE001 - pause never gates
                parked = False
        try:
            from ...browser.service import RenderedTabTakeoverAdapter

            grant = mgr.request_takeover(
                session_id=f"watch-takeover-{int(time.time() * 1000)}",
                url=rec["url"], task_label=f"takeover {rec['session']}",
                signal_kind="owner_takeover", attempts=[],
                resume_state={"step": 0, "url": rec["url"]},
                tab=RenderedTabTakeoverAdapter(tab),
                owner_chat=chat_key or "")
        except Exception as exc:  # noqa: BLE001 - grant errors are data
            if parked and callable(resume):
                try:
                    resume()
                except Exception:  # noqa: BLE001 - resume never gates
                    _log.debug("session takeover resume failed",
                               exc_info=True)
            return f"takeover failed: {exc}"[:500]
        try:
            self._takeover_notifier()(
                f"You're driving Devon's browser — {rec['url']} "
                f"(session {rec['display']}). Devon is parked on it "
                "until you tap Done in the page.",
                grant.url)
        except Exception:  # noqa: BLE001 - notify failure is reported
            _log.warning("session takeover notify failed", exc_info=True)
        self._watch_takeover_grant(mgr, grant, resume=resume)
        lines = [f"takeover open: {grant.url}",
                 "I also sent this link to your Telegram — drive the "
                 "live page, then tap \"Done, take over\"."]
        if parked:
            lines.append("Devon parked the run at its next step — "
                         "she resumes the moment you tap Done.")
        else:
            lines.append("Nothing is driving this tab right now — "
                         "it's yours until you tap Done.")
        if getattr(grant, "needs_public_base", False):
            # Lead with it: a loopback link presented first reads as a
            # working link and dies silently on the phone.
            from ...browser.takeover import public_base_warning
            lines.insert(0, public_base_warning())
        return "\n".join(lines)

    def _watch_takeover_grant(self, mgr: Any, grant: Any,
                              *, resume: Any = None,
                              on_handback: Any = None) -> None:
        """Daemon watcher for an owner-initiated takeover grant —
        delegates to :func:`browser.takeover.watch_grant`, which
        resumes the parked run job on Done or expiry and then runs
        ``on_handback(grant)`` (a user session goes idle there, or
        a handover goal starts Devon on the tab)."""
        from ...browser.takeover import watch_grant

        watch_grant(mgr, grant, resume=resume, on_handback=on_handback)

    # ── user-initiated browser sessions ─────────────────────────────
    # The reverse of the wall flow: the owner starts a browser
    # session themselves (/browser start), drives it through the
    # takeover live view, and hands it to Devon (/browser give, or
    # the 🤖 Hand to Devon button in the page) or parks it (Done)
    # at will. The session record lives in browser/user_sessions.py;
    # the runtime owns the tab, the grant, and the run job.
    def _user_session_store(self) -> Any:
        """The ONE user-session store for this runtime (cached)."""
        store = getattr(self, "_user_session_store_inst", None)
        if store is None:
            with _INIT_LOCK:
                store = getattr(self, "_user_session_store_inst", None)
                if store is None:
                    from ...browser.user_sessions import UserSessionStore

                    store = UserSessionStore(
                        self.settings.resolve("data/browser-sessions"))
                    self._user_session_store_inst = store
        return store

    def _takeover_user_session(self, rec: Any, *,
                               chat_key: str = "") -> str:
        """Owner takes back a user session's live tab.

        Parks Devon's give job (if any) and moves the shared
        lease to the owner, then issues the session's live-view
        grant (the same grant the start issued — re-issued, so
        the old link dies). The watcher's handback resumes her
        paused job on Done when she was driving it, or parks the
        session idle when she was not. External sessions attach
        over CDP — the grant's tab is an ExternalTabAdapter
        rebuilt from the recorded endpoint, never a faked drive.
        """
        from ...browser.jobs import (
            STATUS_BLOCKED, STATUS_CANCELLED, STATUS_DONE,
            STATUS_FAILED)

        store = self._user_session_store()
        parked = False
        job = self._give_jobs().get(rec.session_id)
        if job is not None and str(
                getattr(job, "status", "")) not in (
                STATUS_DONE, STATUS_BLOCKED, STATUS_FAILED,
                STATUS_CANCELLED):
            try:
                parked = bool(job.pause())
            except Exception:  # noqa: BLE001 - pause never gates
                parked = False
        browser = (rec.browser or "chromium")
        if browser in ("chromium", "devon"):
            shared = self._shared_tab_for(rec.session_id)
            if shared is None:
                return (f"{rec.name} has no live tab to take over — "
                        "the tab was closed. /browser start a new one.")
            shared.hand_back(by="owner", note="owner took over")
            cur_url = str(getattr(shared, "url", "")
                          or rec.url or "")
            from ...browser.service import RenderedTabTakeoverAdapter

            adapter = RenderedTabTakeoverAdapter(shared)
        else:
            http_base = (getattr(rec, "cdp_http_url", "") or "").strip()
            if not http_base:
                return (f"{rec.name} has no CDP endpoint recorded — "
                        "re-attach it first (/browser browser "
                        f"{rec.name} {browser}).")
            from ...browser.engines import ExternalTabAdapter

            cur_url = (rec.url or "").strip() or "about:blank"
            adapter = ExternalTabAdapter(
                http_base,
                cur_url if cur_url != "about:blank" else "",
                engine=browser,
                profile_id=getattr(rec, "profile_id", "") or "")
        grant, err = self._issue_user_grant(
            rec, adapter, cur_url, proxy_ref=rec.proxy or "",
            proxy_label=rec.proxy_label or "", browser_name=browser,
            profile_id=getattr(rec, "profile_id", "") or "",
            chat_key=chat_key)
        if err:
            if parked and job is not None:
                try:
                    job.resume()
                except Exception:  # noqa: BLE001 - resume never gates
                    _log.debug("session takeover resume failed",
                               exc_info=True)
            return err
        store.set_control(rec.session_id, "owner", by="owner",
                          note="owner took over")
        who = ("Devon's browser" if browser == "devon"
               else "your browser")
        try:
            self._takeover_notifier()(
                f"You're driving {rec.name} — {cur_url} ({who}). "
                "Devon is parked on it until you tap Done in the "
                "page.",
                grant.url)
        except Exception:  # noqa: BLE001 - notify failure is reported
            _log.warning("session takeover notify failed", exc_info=True)
        lines = [f"takeover open: {grant.url}",
                 "I also sent this link to your Telegram — drive the "
                 "live page, then tap \"Done, take over\"."]
        if parked:
            lines.append("Devon parked the run at its next step — "
                         "she resumes the same tab the moment you "
                         "tap Done.")
        else:
            lines.append("Nothing is driving this tab right now — "
                         "it's yours until you tap Done.")
        return "\n".join(lines)

    def _user_session_handback(self, session_id: str, mgr: Any) -> Any:
        """``on_handback`` for a user session's takeover grant.

        Runs on the watcher thread when the owner taps Done (park)
        or Hands to Devon in the takeover page, or when the grant
        expires. A handover goal starts Devon on the LIVE tab
        (same-tab give — shared lease for chromium/devon, CDP
        attach for external engines); a blank goal parks the
        session idle, unless she was driving it — then Done hands
        the tab back and her paused give job resumes on the same
        tab. The owner's tab itself stays open either way.

        Stale watchers stay out: when a proxy/browser switch
        relaunches the tab, the old grant's watcher fires (its
        grant was marked done) — but the manager already holds a
        NEW live grant for the session, so this callback returns
        without touching control. The live grant is the source of
        truth; only the watcher whose grant is still current (or
        when no grant is live at all) acts.

        Wave 74: "already holds" was the race — under load the
        old watcher fired BETWEEN mark_done(old) and the new
        grant being issued, saw no current grant, and parked the
        relaunched session idle. The guards below are
        timing-independent: a grant the system itself retired
        (superseded flag, or the relaunch done-note) or whose
        recorded successor prefix differs is stale whenever its
        watcher happens to run.
        """
        def _on_handback(grant: Any) -> None:
            if getattr(grant, "superseded", False):
                return  # replaced by a newer grant — stale watcher
            if (getattr(grant, "done_note", "") or "") == "relaunched":
                return  # system retired it for a relaunch, not Done
            try:
                current = mgr.grant_for_session(
                    f"user-session-{session_id}")
            except Exception:  # noqa: BLE001 - manager read is data
                current = None
            if current is not None and current is not grant:
                return  # superseded by a newer grant — stale watcher
            store = self._user_session_store()
            rec = store.get(session_id)
            if rec is None or getattr(rec, "status", "") != "live":
                return
            recorded = (getattr(rec, "grant_token_hash_prefix", "")
                        or "")
            if recorded and recorded != (
                    getattr(grant, "token_hash", "") or "")[:8]:
                return  # a successor grant is on record — stale
            goal = (getattr(grant, "handover_goal", "") or "").strip()
            if not goal:
                # Owner tapped Done: hand the tab back to Devon if
                # she was driving it (her paused give job resumes
                # on the same tab), otherwise park it idle.
                existing = self._give_jobs().get(session_id)
                live = False
                if existing is not None:
                    from ...browser.jobs import (
                        STATUS_BLOCKED, STATUS_CANCELLED, STATUS_DONE,
                        STATUS_FAILED)
                    live = str(getattr(existing, "status", "")) not in (
                        STATUS_DONE, STATUS_BLOCKED, STATUS_FAILED,
                        STATUS_CANCELLED)
                if live:
                    self._give_shared_or_attached(
                        rec, "",
                        chat_key=getattr(grant, "owner_chat", ""))
                    return
                store.set_control(session_id, "idle", by="owner",
                                  note="parked — tab stays open")
                shared = self._shared_tab_for(session_id)
                if shared is not None:
                    try:
                        shared.park(by="owner", note="parked")
                    except Exception:  # noqa: BLE001 - park never gates
                        _log.debug("handback park failed", exc_info=True)
                return
            store.note_handover(session_id, goal)
            url = (rec.url or "").strip()
            if not url:
                tab = getattr(grant, "tab", None)
                url = str(getattr(tab, "url", "") or "").strip()
            if not url or url == "about:blank":
                store.set_control(session_id, "idle", by="owner",
                                  note="handed to Devon with no URL "
                                  "to drive — open a page first")
                return
            # Same-tab give: Devon drives THIS tab (shared lease
            # for chromium/devon, CDP attach for external
            # engines) — never a fresh tab on the same URL.
            try:
                self._give_shared_or_attached(
                    rec, goal, chat_key=getattr(grant, "owner_chat", ""))
            except Exception:  # noqa: BLE001 - handover never raises
                _log.warning("user session handover run failed",
                             exc_info=True)
            if (store.get(session_id).control or "") != "agent":
                store.set_control(session_id, "idle", by="owner",
                                  note="handed to Devon but the run "
                                  "would not start")

        return _on_handback

    # ── takeover page switcher (options / switch) ───────────────────
    def _takeover_page_options(self, grant: Any) -> dict[str, Any]:
        """Options the takeover page's switcher row shows for a grant.

        Owner-safe: engine availability (probed live) + healthy
        proxy rows from the active pool, no passwords. The grant
        itself is the authorisation — the Node server only calls
        this after the token validated against the control
        endpoint. A grant that is not a user session (wall / run
        takeovers) gets an error: its tab has no switchable
        session behind it.
        """
        rec = self._user_session_for_grant(grant)
        if rec is None:
            return {"ok": False, "error": "this page's browser can't "
                    "be switched from here — it belongs to a Devon "
                    "run, not a user session."}
        from ...browser.engines import (
            ENGINE_NAMES, engine_registry, probe_engine)
        from ...browser.proxy_picker import picker_rows

        engines = []
        for name in ENGINE_NAMES:
            info = engine_registry()[name]
            available, reason = probe_engine(name)
            engines.append({"name": name, "display": info.display,
                            "available": available, "reason": reason,
                            "profile_hint": info.profile_hint,
                            "proxy_repoint": info.proxy_repoint})
        rows = picker_rows(self._proxy_pool())
        proxies = []
        for row in rows:
            age_s = row["age_s"]
            freshness = ("never checked" if age_s < 0
                         else f"checked {int(age_s)}s ago"
                         + (" (stale)" if row["stale"] else ""))
            proxies.append({"ref": row["id"],
                            "label": row["masked_url"],
                            "country": row["country"] or "",
                            "freshness": freshness,
                            "latency_ms": row["latency_ms"],
                            "score": row["score"]})
        store = self._user_session_store()
        return {"ok": True,
                "session": {"id": rec.session_id, "name": rec.name,
                            "browser": rec.browser or "chromium",
                            "profile_id": getattr(rec, "profile_id", "")
                            or "",
                            "proxy": rec.proxy or "",
                            "proxy_label": rec.proxy_label or "direct",
                            "url": rec.url or ""},
                "engines": engines, "proxies": proxies,
                "last_used": store.last_used()}

    def _takeover_page_switch(self, grant: Any,
                              body: dict[str, Any]) -> dict[str, Any]:
        """Apply a switch from the takeover page's switcher row.

        Same rules as the chat commands, one tap: change the
        browser and/or the proxy mid-session. ``body`` carries
        ``browser`` (absent = unchanged), ``proxy`` (absent =
        unchanged, "" = direct) and ``profile_id`` for external
        engines. Browser first (it re-applies the session's
        proxy to the new profile), then proxy on the new engine.
        Returns the NEW grant URL on success — the page
        redirects to it — or ``{"error": ...}`` with the
        session untouched on failure.
        """
        rec = self._user_session_for_grant(grant)
        if rec is None:
            return {"ok": False, "error": "this page's browser can't "
                    "be switched from here — it belongs to a Devon "
                    "run, not a user session."}
        body = body or {}
        new_browser = str(body.get("browser") or "").strip().lower()
        proxy_present = "proxy" in body and body.get("proxy") is not None
        new_proxy = str(body.get("proxy") or "").strip() \
            if proxy_present else None
        profile_id = str(body.get("profile_id") or "").strip()
        mgr = self._takeover_manager()
        session_key = f"user-session-{rec.session_id}"
        old_grant = mgr.grant_for_session(session_key)
        errors: list[str] = []
        if new_browser and new_browser != (rec.browser or "chromium"):
            if new_browser == "chromium":
                reply = self._switch_session_to_chromium(rec, "")
            elif new_browser == "devon":
                reply = self._switch_session_to_devon(
                    rec, profile_id, chat_key="")
            else:
                reply = self._switch_session_to_external(
                    rec, new_browser, profile_id, chat_key="")
            after = mgr.grant_for_session(session_key)
            if after is old_grant or after is None:
                errors.append(reply)
        if new_proxy is not None:
            current_proxy = rec.proxy or ""
            current_label = rec.proxy_label or ""
            if (new_proxy != current_proxy
                    or (not new_proxy
                        and current_label == "stored profile proxy")):
                proxy_url, proxy_label, err = self._resolve_proxy(
                    new_proxy,
                    carries_credentials=(
                        (rec.browser or "chromium") == "devon"))
                if err:
                    errors.append(err)
                elif (rec.browser or "chromium") == "chromium":
                    url, err2 = self._switch_chromium_proxy(
                        rec, proxy_url, new_proxy, proxy_label,
                        chat_key="")
                    if err2:
                        errors.append(err2)
                elif (rec.browser or "chromium") == "devon":
                    url, err2 = self._switch_devon_proxy(
                        rec, proxy_url, new_proxy, proxy_label,
                        chat_key="")
                    if err2:
                        errors.append(err2)
                else:
                    reply = self._switch_external_proxy(
                        rec, proxy_url, new_proxy, proxy_label,
                        chat_key="")
                    after = mgr.grant_for_session(session_key)
                    if after is old_grant or after is None:
                        errors.append(reply)
        new_grant = mgr.grant_for_session(session_key)
        if new_grant is None or new_grant is old_grant:
            return {"ok": False,
                    "error": "; ".join(errors) if errors else
                    "nothing changed — the session is already on "
                    "that browser and proxy."}
        return {"ok": True, "url": new_grant.url,
                "notes": [e for e in errors if e]}

    def _takeover_page_downloads(self, grant: Any) -> dict[str, Any]:
        """The viewer downloads panel: this session's downloads.

        Names, sizes, categories and times from the service's
        download registry — never file contents. The Node server
        serves a file only by name from the dir returned here
        (with a traversal guard), so the panel lists exactly what
        the server can serve.
        """
        rec = self._user_session_for_grant(grant)
        if rec is None:
            return {"ok": False,
                    "error": "this page's downloads can't be listed "
                    "— it belongs to a Devon run, not a user session."}
        browser = (rec.browser or "chromium")
        if browser == "devon":
            service = self._devon_browser().service
            profile = (getattr(rec, "profile_id", "") or "").strip()
            session_name = f"devon-{profile or 'main'}"
        else:
            service = self._browser_service_for_takeover()
            session_name = f"user-{rec.session_id}"
        try:
            rows = service.list_downloads(session_name=session_name)
        except Exception as exc:  # noqa: BLE001 - registry is data
            return {"ok": False, "error": str(exc)[:300]}
        downloads_dir = service.data_dir / "downloads" / session_name
        return {"ok": True,
                "downloads": [
                    {"name": str(r.get("name") or r.get("filename") or ""),
                     "filename": str(r.get("filename") or ""),
                     "size": r.get("size"),
                     "category": str(r.get("category") or ""),
                     "started_at": r.get("started_at"),
                     "url": str(r.get("url") or "")}
                    for r in rows],
                "downloads_dir": str(downloads_dir)}

    def _browser_flows_dir(self) -> Any:
        """Where named session-replay flows live (one JSON each)."""
        return self.settings.resolve("data/browser-flows")

    def _takeover_page_flows(self, grant: Any, action: str,
                             body: dict[str, Any]) -> dict[str, Any]:
        """Session replay: list / save / replay named flows.

        A flow is a validated :class:`BrowserFlow` — the viewer
        records what the owner did (navigate, click_at, type, key)
        and saves it here; replay drives it on the session's live
        tab in the background (the viewer polls ``list`` for the
        ``last_run`` outcome). Steps the replay driver cannot
        drive (extract, evaluate, download, …) fail the save
        loudly instead of being silently skipped.
        """
        rec = self._user_session_for_grant(grant)
        if rec is None:
            return {"ok": False,
                    "error": "flows can't be listed here — this page "
                    "belongs to a Devon run, not a user session."}
        action = (action or "list").strip().lower()
        flows_dir = self._browser_flows_dir()
        if action == "list":
            from ...browser.flows import BrowserFlow

            flows = []
            if flows_dir.is_dir():
                for path in sorted(flows_dir.glob("*.json")):
                    try:
                        raw = json.loads(path.read_text(
                            encoding="utf-8"))
                    except Exception:  # noqa: BLE001 - one bad file
                        continue
                    if not isinstance(raw, dict):
                        continue
                    flows.append({
                        "name": str(raw.get("name") or path.stem),
                        "steps": len(raw.get("steps") or []),
                        "status": str(raw.get("status") or ""),
                        "last_run": raw.get("last_run") or None})
            return {"ok": True, "flows": flows}
        if action == "save":
            from ...browser.flows import BrowserFlow, FlowError

            name = str(body.get("name") or "").strip()
            steps = body.get("steps") or []
            if not name or not re.match(
                    r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$", name):
                return {"ok": False,
                        "error": "flow name: letters, digits, - and "
                        "_ only, up to 64 chars"}
            if not isinstance(steps, list) or not steps:
                return {"ok": False,
                        "error": "a flow needs at least one step"}
            try:
                flow = BrowserFlow(steps=steps, name=name)
            except FlowError as exc:
                return {"ok": False, "error": str(exc)[:300]}
            undrivable = sorted(
                {s.kind for s in flow.steps
                 if s.kind not in _REPLAYABLE_STEP_KINDS})
            if undrivable:
                return {"ok": False,
                        "error": "these steps can't be replayed: "
                        + ", ".join(undrivable)
                        + " — record a flow with navigate, click, "
                        "click_at, fill, type, key, select, check, "
                        "submit, scroll, wait, wait_text or back"}
            flows_dir.mkdir(parents=True, exist_ok=True)
            flow.save(flows_dir / f"{name}.json")
            return {"ok": True, "flow": name,
                    "steps": len(flow.steps)}
        if action == "replay":
            name = str(body.get("name") or "").strip()
            path = flows_dir / f"{name}.json"
            if not path.is_file():
                return {"ok": False, "error": f"no flow {name!r}"}
            threading.Thread(
                target=self._replay_flow_on_session,
                args=(rec.session_id, name, path),
                name=f"flow-replay-{name}", daemon=True).start()
            return {"ok": True, "flow": name,
                    "note": f"replaying {name} on {rec.name} — watch "
                    "the live view; /flows lists the outcome."}
        return {"ok": False, "error": f"unknown flows action "
                f"{action!r}"}

    def _replay_flow_on_session(self, session_id: str, name: str,
                                path: Any) -> None:
        """Replay a named flow on a user session's live tab.

        Background thread (the viewer polls ``/flows`` for the
        outcome). Chromium / Devon: the SharedTab under the agent
        lease (one driver at a time — the owner is told the tab
        is busy when the lease refuses). External engines: a CDP
        attach that disconnects when done, never stopping the
        profile. The outcome lands in the flow file's
        ``last_run``.
        """
        try:
            from ...browser.flows import BrowserFlow

            flow = BrowserFlow.load(path)
        except Exception as exc:  # noqa: BLE001 - replay never raises
            self._record_flow_run(path, "failed", str(exc)[:300])
            return
        store = self._user_session_store()
        rec = store.find(session_id)
        if rec is None:
            self._record_flow_run(path, "failed", "session is gone")
            return
        browser = (rec.browser or "chromium")
        try:
            if browser in ("chromium", "devon"):
                shared = self._shared_tab_for(session_id)
                if shared is None:
                    raise RuntimeError("no live tab to replay on")
                if not shared.acquire_for_agent(
                        by="owner", note=f"replaying flow {name}"):
                    raise RuntimeError(
                        "the tab is being driven by someone else — "
                        "replay refused (one driver at a time)")
                try:
                    self._drive_flow_steps(shared, flow)
                finally:
                    shared.park(by="agent",
                                note=f"flow {name} finished")
            else:
                http_base = (getattr(rec, "cdp_http_url", "")
                             or "").strip()
                if not http_base:
                    raise RuntimeError("no CDP endpoint recorded")
                from playwright.sync_api import sync_playwright

                from ...browser.attached_page import AttachedPageTab
                from ...browser.engines import (
                    connect_attached, open_attached_page)

                with sync_playwright() as pw:
                    attached = connect_attached(pw, http_base)
                    try:
                        page = open_attached_page(
                            attached, rec.url or "")
                        tab = AttachedPageTab(page)
                        tab.url = rec.url or ""
                        self._drive_flow_steps(tab, flow)
                    finally:
                        try:
                            attached.close()
                        except Exception:  # noqa: BLE001 - disconnect
                            _log.debug("flow replay disconnect failed",
                                       exc_info=True)
            self._record_flow_run(path, "done", "")
        except Exception as exc:  # noqa: BLE001 - replay never raises
            self._record_flow_run(path, "failed", str(exc)[:300])
            _log.warning("flow replay %s failed: %s", name, exc)

    @staticmethod
    def _drive_flow_steps(tab: Any, flow: Any) -> None:
        """Drive a validated flow's steps on a tab (any adapter).

        ``wait`` steps carry milliseconds in ``value``; ``scroll``
        targets are ``dx,dy`` (or a single downward distance);
        ``click_at`` targets are normalised ``x,y``. Anything
        outside :data:`_REPLAYABLE_STEP_KINDS` raises — a replay
        never silently skips a step.
        """
        for step in flow.steps:
            kind = (step.kind or "").strip().lower()
            if kind == "navigate":
                tab.navigate(step.target)
            elif kind == "click":
                tab.click(step.target)
            elif kind == "click_at":
                x, y = (float(p)
                        for p in str(step.target).split(",", 1))
                tab.click_norm(x, y)
            elif kind == "fill":
                tab.fill(step.target, step.value or "")
            elif kind == "type":
                tab.type_into_focused(step.value or "")
            elif kind == "key":
                tab.press_key(step.target)
            elif kind == "select":
                tab.select(step.target, step.value or "")
            elif kind == "check":
                tab.check(step.target)
            elif kind == "submit":
                tab.submit(step.target)
            elif kind == "wait":
                time.sleep(max(0.0, float(step.value or 0)) / 1000.0)
            elif kind == "wait_text":
                tab.wait_for_text(step.target)
            elif kind == "scroll":
                target = str(step.target or "0").strip()
                if "," in target:
                    dx, dy = (float(p)
                              for p in target.split(",", 1))
                else:
                    dx, dy = 0.0, float(target)
                tab.scroll_norm(dx, dy)
            elif kind == "back":
                tab.back()
            else:
                raise ValueError(
                    f"flow step {kind!r} cannot be replayed")

    @staticmethod
    def _record_flow_run(path: Any, status: str, error: str) -> None:
        """Stamp a flow file's ``last_run`` (best-effort)."""
        try:
            from pathlib import Path

            p = Path(path)
            raw = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return
            raw["last_run"] = {"status": status, "error": error,
                               "ts": time.time()}
            p.write_text(json.dumps(raw, indent=2, sort_keys=True),
                         encoding="utf-8")
        except Exception:  # noqa: BLE001 - bookkeeping never gates
            _log.debug("flow run record failed", exc_info=True)

    def _user_session_for_grant(self, grant: Any) -> Any | None:
        """The user session behind a takeover grant, or None.

        User-session grants carry ``session_id``
        ``user-session-<id>``; wall / run grants do not.
        """
        session_id = str(getattr(grant, "session_id", "") or "")
        if not session_id.startswith("user-session-"):
            return None
        return self._user_session_store().get(
            session_id[len("user-session-"):])

    def _control_browser_start(self, tail: str, *, chat_key: str = "",
                               message: Any = None) -> str:
        """Owner-only: ``/browser start [url] [proxy <ref>] [browser <name>] [profile <id>]``.

        Open the agent's browser for the OWNER to drive — no agent
        task, no goal, no wall needed. A rendered tab opens on the
        URL (or a blank tab with no URL — navigate from the
        takeover page's address bar), a user session is recorded
        (control: owner), and a takeover grant is issued at once
        so the owner drives it through the live view. The link goes
        to the owner's Telegram AND is returned here. The session
        idles when the owner parks it and lives until
        ``/browser close`` — it is never reaped by a timer.

        ``proxy <ref>`` browses through one of the system's active
        proxies (``/browser proxies`` lists them; ``direct`` = no
        proxy). ``browser <name>`` picks the engine: ``chromium``
        (Devon launches it herself) or an anti-detect app —
        ``adspower`` / ``dolphin`` / ``octo`` / ``kameleo`` /
        ``multilogin`` (``gologin`` is SDK-only, not wired yet).
        An external engine needs ``profile <id>`` (the vendor
        profile to start) and is refused honestly when the app is
        not running on this box. Both choices are per-session and
        switchable mid-session (``/browser proxy`` /
        ``/browser browser``) — never a sticky binding. When
        browser/proxy are omitted, the last-used pick is offered
        as the default (a suggestion only — any explicit choice
        overrides it).
        """
        if message is None or not self._is_operator(message):
            return "browser start is owner-only — run it from the owner's chat."
        url, proxy_ref, browser_name, profile_id, err = (
            self._parse_browser_start(tail))
        if err:
            return err
        store = self._user_session_store()
        last = store.last_used()
        used_last: list[str] = []
        browser_explicit = bool(browser_name)
        proxy_explicit = bool(proxy_ref)
        if not browser_name:
            browser_name = last.get("browser") or "chromium"
            if last.get("browser"):
                used_last.append(f"browser {browser_name}")
        if not proxy_ref:
            proxy_ref = last.get("proxy") or ""
            if last.get("proxy"):
                used_last.append(
                    f"proxy {last.get('proxy_label') or proxy_ref}")
        # A default is a suggestion, not an order: a last-used
        # external browser without a named profile cannot start,
        # so fall back to chromium and say so (instead of
        # refusing a start the user asked for with no args).
        # Devon's browser is exempt — it has a default profile
        # (devon-main) and always starts without one named.
        fallback_note = ""
        if (browser_name not in ("chromium", "devon")
                and not browser_explicit and not profile_id):
            fallback_note = (
                f"your last browser was {browser_name}, but no "
                "profile was named — started on chromium instead; "
                f"add browser {browser_name} profile <id> to use it.")
            browser_name = "chromium"
            used_last = [u for u in used_last
                         if not u.startswith("browser ")]
        from ...browser.engines import ENGINE_NAMES, describe_engines

        if browser_name not in ENGINE_NAMES:
            return (f"unknown browser {browser_name!r}.\n"
                    + describe_engines())
        if browser_name == "devon":
            return self._control_browser_start_devon(
                url, proxy_ref, profile_id, chat_key=chat_key,
                message=message, used_last=used_last,
                proxy_explicit=proxy_explicit)
        if browser_name != "chromium":
            return self._control_browser_start_external(
                url, proxy_ref, browser_name, profile_id,
                chat_key=chat_key, message=message,
                used_last=used_last, proxy_explicit=proxy_explicit)
        proxy_url, proxy_label, perr = self._resolve_proxy(proxy_ref)
        if perr:
            return perr
        rec = store.start(url="" if url == "about:blank" else url,
                          proxy=proxy_ref, proxy_label=proxy_label,
                          browser=browser_name)
        try:
            service = self._browser_service_for_takeover()
            # Same-tab hand-off: the tab opens on its own owner
            # thread and stays there — Devon later drives THIS
            # tab through the marshalled proxy, never a second
            # tab (see _control_browser_give).
            shared = self._open_shared_user_tab(
                service, f"user-{rec.session_id}", url, proxy=proxy_url)
            self._shared_tabs()[rec.session_id] = shared
            tab = shared
        except Exception as exc:  # noqa: BLE001 - playwright/config errors
            store.close(rec.session_id, by="owner")
            return f"browser start failed: could not open a live tab: {exc}"[:500]
        store.set_tab(rec.session_id,
                      str(getattr(tab, "tab_id", "") or ""))
        store.set_cdp(rec.session_id, shared.cdp_http_url)
        mgr = self._takeover_manager()
        try:
            from ...browser.service import RenderedTabTakeoverAdapter

            grant = mgr.request_takeover(
                session_id=f"user-session-{rec.session_id}",
                url=str(getattr(tab, "url", "") or url),
                task_label=f"user session {rec.name}",
                signal_kind="user_session", attempts=[],
                resume_state={"step": 0,
                              "url": str(getattr(tab, "url", "") or url),
                              "started_by": "owner",
                              "user_session_id": rec.session_id,
                              "proxy": proxy_ref,
                              "proxy_label": proxy_label,
                              "browser": browser_name},
                tab=RenderedTabTakeoverAdapter(tab),
                owner_chat=chat_key or "")
        except RuntimeError as exc:
            # H-28 fail: no public base URL configured. The tab IS
            # open and the session IS recorded (idle) — only the
            # link is missing. Say exactly what to set; do not
            # present a dead link as working.
            store.set_control(rec.session_id, "idle", by="owner",
                              note="no takeover link issued")
            return (f"your browser is open (session {rec.name} — "
                    f"{url}), but I can't send you a link to drive "
                    f"it yet: {exc}\nSet NM_TAKEOVER_BASE_URL to a "
                    "public URL for this box, or "
                    "NM_TAKEOVER_NO_PUBLIC_BASE=warn for a "
                    "host-network-only link, then /browser take "
                    f"{rec.name}.")
        except Exception as exc:  # noqa: BLE001 - grant errors are data
            return f"browser start failed: {exc}"[:500]
        store.set_grant(rec.session_id, grant.token_hash[:8])
        try:
            self._takeover_notifier()(
                f"Your browser is open — "
                f"{getattr(tab, 'url', '') or url} "
                f"(session {rec.name}). Drive it in the live view; "
                "hand it to Devon from the page or with "
                f"/browser give {rec.name}.",
                grant.url)
        except Exception:  # noqa: BLE001 - notify failure is reported
            _log.warning("user session start notify failed", exc_info=True)
        self._watch_takeover_grant(
            mgr, grant, resume=None,
            on_handback=self._user_session_handback(rec.session_id, mgr))
        store.record_last_used(browser=browser_name,
                               proxy=proxy_ref,
                               proxy_label=proxy_label)
        via = proxy_label or ("direct" if not proxy_ref else proxy_ref)
        lines = [f"your browser is open: {grant.url}",
                 f"session {rec.name} — {getattr(tab, 'url', '') or url} "
                 f"({browser_name} via {via})",
                 "Drive it in the live view — I also sent this link "
                 "to your Telegram.",
                 "Hand it to me any time: tap 🤖 Hand to Devon in "
                 "the page, or /browser give "
                 f"{rec.name} [goal]. Park it: ✅ Done in the page. "
                 f"Switch proxy mid-session: /browser proxy "
                 f"{rec.name} <proxy>. Switch browser: /browser "
                 f"browser {rec.name} <name>. "
                 f"Close the tab: /browser close {rec.name}."]
        if used_last:
            lines.append("using your last "
                         + " + ".join(used_last)
                         + " as the default — switch any time, "
                           "nothing here is fixed.")
        if fallback_note:
            lines.append(fallback_note)
        if getattr(grant, "needs_public_base", False):
            from ...browser.takeover import public_base_warning
            lines.insert(0, public_base_warning())
        return "\n".join(lines)

    # ── external engines (anti-detect apps) ───────────────────────
    # The vendor app owns the profile; the takeover only needs
    # its CDP endpoint. Start → ExternalTabAdapter (live URL +
    # CDP base, read from the browser's /json/list) → grant →
    # the Node frame server attaches exactly as it does for
    # Chromium. No Playwright object is held here: the vendor
    # browser is a separate process, and the adapter's reads are
    # plain HTTP, so the control-endpoint thread can drive a
    # switch without touching Playwright's thread.
    def _control_browser_start_external(
            self, url: str, proxy_ref: str, browser_name: str,
            profile_id: str, *, chat_key: str = "",
            message: Any = None,
            used_last: list[str] | None = None,
            proxy_explicit: bool = True) -> str:
        """Start a user session on an external anti-detect engine.

        The profile must exist in the app (this starts it, never
        creates one). When a proxy is NAMED, the profile is
        re-pointed at it BEFORE the start (the profile must be
        stopped for that) — vendors without a verified re-point
        call refuse the proxy+engine combination honestly instead
        of starting on the wrong proxy; with no proxy named, the
        profile's stored proxy applies untouched and the session
        says so.
        """
        from ...browser.engines import (
            EngineError, ExternalTabAdapter, engine_registry,
            probe_engine, set_profile_proxy, start_profile,
            stop_profile)

        info = engine_registry()[browser_name]
        available, reason = probe_engine(browser_name)
        if not available:
            return (f"can't start on {browser_name}: {reason}\n"
                    "Start the app on this box first, or use "
                    "chromium.")
        if not profile_id:
            return (f"{browser_name} needs a profile id: "
                    f"{info.profile_hint}\n"
                    "e.g. /browser start "
                    f"{url if url != 'about:blank' else '<url>'} "
                    f"browser {browser_name} profile <id>")
        # Resolve the proxy first: a named proxy must be
        # checkable before anything is started. A proxy that
        # only arrived as the last-used default is the choice
        # for this start too — except on a manual engine, where
        # it cannot be applied: then it is dropped (the stored
        # proxy applies) and the reply says so, instead of
        # refusing a start the user asked for with no proxy arg.
        proxy_url = ""
        proxy_label = ""
        dropped_proxy_note = ""
        dropped_proxy_ref = ""
        dropped_proxy_label = ""
        if proxy_ref:
            proxy_url, proxy_label, perr = self._resolve_proxy(proxy_ref)
            if perr:
                return perr
        if proxy_ref and info.proxy_repoint == "manual":
            if proxy_explicit:
                return (f"{browser_name} profiles carry their own "
                        "stored proxy — there is no verified API to "
                        "re-point one. Change the proxy in the "
                        f"{info.display} app, then start without a "
                        "proxy (the stored proxy applies), or pick a "
                        "profile already on that proxy.")
            dropped_proxy_ref = proxy_ref
            dropped_proxy_label = proxy_label
            dropped_proxy_note = (
                f"your last proxy ({proxy_label or proxy_ref}) "
                f"could not be applied to {browser_name} — its "
                "profiles carry their stored proxy. Started on "
                "the stored proxy instead.")
            proxy_ref = ""
            proxy_url = ""
            proxy_label = "stored profile proxy"
            # The reply's "using your last …" line must not claim
            # the dropped proxy was used — drop that entry.
            used_last = [u for u in (used_last or [])
                         if not u.startswith("proxy ")]
        if proxy_ref:
            # Re-point the STOPPED profile (it is stopped — it
            # has not been started yet), then start it.
            try:
                note = set_profile_proxy(browser_name, profile_id,
                                         proxy_url)
            except EngineError as exc:
                return str(exc)
            _log.info("external profile proxy: %s", note)
        else:
            proxy_label = "stored profile proxy"
        try:
            profile = start_profile(browser_name, profile_id)
        except EngineError as exc:
            return f"can't start {browser_name} profile {profile_id}: {exc}"[:500]
        # Vendor-claim status (Track A L3, re-verified): this
        # start is the OWNER starting their own profile, so an
        # unclaimed profile is NOT refused here — refusing it
        # would break the owner's own browser, and the drive-
        # time gate lives where Devon drives: /browser run
        # (see _start_run_on_engine) refuses an unclaimed
        # profile outright, and /browser give is an explicit
        # owner handover of the live tab. The reply says
        # which side of the line this profile sits on, so the
        # owner is never left guessing.
        try:
            _claimed = self._devon_browser().store \
                .is_devon_vendor_profile(browser_name,
                                         profile.profile_id)
        except Exception:  # noqa: BLE001 - status is advisory
            _claimed = False
        adapter = ExternalTabAdapter(
            profile.http_base, url if url != "about:blank" else "",
            engine=browser_name, profile_id=profile.profile_id)
        store = self._user_session_store()
        rec = store.start(url="" if url == "about:blank" else url,
                          proxy=proxy_ref, proxy_label=proxy_label,
                          browser=browser_name,
                          profile_id=profile.profile_id)
        store.set_tab(rec.session_id, adapter.tab_id)
        grant, err = self._issue_user_grant(
            rec, adapter, url if url != "about:blank" else "about:blank",
            proxy_ref=proxy_ref, proxy_label=proxy_label,
            browser_name=browser_name,
            profile_id=profile.profile_id, chat_key=chat_key)
        if err:
            # H-28 (or another grant failure): the profile stays
            # running and the session stays recorded (idle) — the
            # same shape as the chromium path. Stop nothing.
            return err
        # A dropped proxy stays the last-used suggestion: it was
        # not applied to THIS engine, but it is still the user's
        # preferred proxy — the next chromium start should offer
        # it again instead of forgetting it.
        store.record_last_used(browser=browser_name,
                               proxy=dropped_proxy_ref or proxy_ref,
                               proxy_label=dropped_proxy_label
                               or proxy_label)
        try:
            self._takeover_notifier()(
                f"Your browser is open on {browser_name} "
                f"(profile {profile.profile_id}) — "
                f"{url} (session {rec.name}). Drive it in the live "
                "view; hand it to Devon from the page or with "
                f"/browser give {rec.name}.",
                grant.url)
        except Exception:  # noqa: BLE001 - notify failure is reported
            _log.warning("user session start notify failed", exc_info=True)
        via = proxy_label or ("direct" if not proxy_ref else proxy_ref)
        lines = [f"your browser is open: {grant.url}",
                 f"session {rec.name} — {url} "
                 f"({browser_name} profile {profile.profile_id} "
                 f"via {via})",
                 "Drive it in the live view — I also sent this link "
                 "to your Telegram.",
                 "Hand it to me any time: tap 🤖 Hand to Devon in "
                 "the page, or /browser give "
                 f"{rec.name} [goal]. Park it: ✅ Done in the page. "
                 f"Switch proxy mid-session: /browser proxy "
                 f"{rec.name} <proxy>. Switch browser: /browser "
                 f"browser {rec.name} <name>. "
                 f"Close the tab: /browser close {rec.name}.",
                 "Cookies live in the vendor profile, not in "
                 "Devon's cookie estate — a login earned here "
                 "stays in this profile."]
        if _claimed:
            lines.append(
                "This is one of Devon's claimed profiles — she "
                "can drive it with /browser run too.")
        else:
            lines.append(
                "This profile is yours, not Devon's — she can "
                "drive it only when you hand her the live tab "
                "(/browser give), or once you claim it as hers "
                "(/browser devon profile claim "
                f"{browser_name} {profile.profile_id}).")
        if dropped_proxy_note:
            lines.append(dropped_proxy_note)
        if used_last:
            lines.append("using your last "
                         + " + ".join(used_last)
                         + " as the default — switch any time, "
                           "nothing here is fixed.")
        if getattr(grant, "needs_public_base", False):
            from ...browser.takeover import public_base_warning
            lines.insert(0, public_base_warning())
        return "\n".join(lines)

    def _issue_user_grant(self, rec: Any, adapter: Any, url: str, *,
                          proxy_ref: str, proxy_label: str,
                          browser_name: str, profile_id: str = "",
                          chat_key: str = "") -> tuple[Any, str]:
        """Issue a fresh takeover grant for a user session's tab.

        Returns ``(grant, error)`` — ``error`` is "" on success.
        On H-28 (no public base URL) the session is parked idle
        and ``error`` carries the instructions, exactly like the
        chromium start path; the tab/profile itself stays open.
        """
        store = self._user_session_store()
        mgr = self._takeover_manager()
        try:
            grant = mgr.request_takeover(
                session_id=f"user-session-{rec.session_id}",
                url=url, task_label=f"user session {rec.name}",
                signal_kind="user_session", attempts=[],
                resume_state={"step": 0, "url": url,
                              "started_by": "owner",
                              "user_session_id": rec.session_id,
                              "proxy": proxy_ref,
                              "proxy_label": proxy_label,
                              "browser": browser_name,
                              "profile_id": profile_id},
                tab=adapter, owner_chat=chat_key or "")
        except RuntimeError as exc:
            store.set_control(rec.session_id, "idle", by="owner",
                              note="no takeover link issued")
            return None, (f"your browser is open (session "
                          f"{rec.name} — {url}), but I can't send "
                          f"you a link to drive it yet: {exc}\nSet "
                          "NM_TAKEOVER_BASE_URL to a public URL for "
                          "this box, or NM_TAKEOVER_NO_PUBLIC_BASE="
                          "warn for a host-network-only link, then "
                          f"/browser take {rec.name}.")
        except Exception as exc:  # noqa: BLE001 - grant errors are data
            return None, f"browser start failed: {exc}"[:500]
        store.set_grant(rec.session_id, grant.token_hash[:8])
        # The fresh grant means the owner is driving — assert
        # it here so a stale watcher that fired mid-switch
        # cannot leave the session parked idle (wave 74).
        store.set_control(rec.session_id, "owner",
                          by="owner", note="owner driving")
        self._watch_takeover_grant(
            mgr, grant, resume=None,
            on_handback=self._user_session_handback(rec.session_id, mgr))
        return grant, ""

    def _stop_user_tab(self, rec: Any) -> None:
        """Stop a user session's live tab. External engine: stop
        the vendor profile (its state saves on stop). Chromium /
        Devon's browser: close the rendered tab ON ITS OWNER
        THREAD (Playwright is thread-bound — closing from the
        command thread would fail the thread check) and drop the
        shared tab. Best-effort — never raises."""
        browser = (rec.browser or "chromium")
        if browser not in ("chromium", "devon"):
            if getattr(rec, "profile_id", ""):
                try:
                    from ...browser.engines import stop_profile

                    stop_profile(browser, rec.profile_id)
                except Exception:  # noqa: BLE001 - stop is best-effort
                    _log.debug("external profile stop failed",
                               exc_info=True)
            return
        shared = self._shared_tab_for(rec.session_id)
        if shared is not None:
            tab_id = str(getattr(shared, "tab_id", "") or "")
            service = (self._devon_browser().service
                       if browser == "devon"
                       else self._browser_service_for_takeover())
            if tab_id:
                try:
                    shared.call(service.close_rendered_tab, tab_id)
                except Exception:  # noqa: BLE001 - tab may be gone
                    _log.debug("session tab close failed", exc_info=True)
            self._drop_shared_tab(rec.session_id)
            return
        if getattr(rec, "tab_id", ""):
            try:
                service = (self._devon_browser().service
                           if browser == "devon"
                           else self._browser_service_for_takeover())
                service.close_rendered_tab(rec.tab_id)
            except Exception:  # noqa: BLE001 - tab may be gone
                _log.debug("session tab close failed", exc_info=True)

    # ── per-session proxy + browser ─────────────────────────────────
    # Proxy selection comes from the system's active proxy pool
    # (the pool the proxy lab feeds with proven proxies); the
    # browser choice is per-session and switchable mid-session.
    # Neither is a constant/sticky binding: switching relaunches
    # the tab (Playwright launch is where proxy + engine are set —
    # a running Chromium cannot change them), cookies carry via
    # the per-session storage state, and a fresh takeover grant
    # (new link) is issued. The old tab is only closed AFTER the
    # new one loads, so a failed switch never loses the session.
    def _parse_browser_start(self, tail: str) -> tuple[str, str, str, str, str]:
        """Parse ``/browser start`` args.

        Returns ``(url, proxy_ref, browser_name, profile_id,
        error)`` — ``error`` is "" on success. ``browser_name``
        is "" when omitted (the caller applies the last-used
        suggestion, else chromium); ``proxy_ref`` is "" when
        omitted (same). ``proxy <ref>``, ``browser <name>`` and
        ``profile <id>`` may come in any order, after the URL.
        """
        url = "about:blank"
        proxy_ref = ""
        browser_name = ""
        profile_id = ""
        tokens = (tail or "").strip().split()
        i = 0
        seen_url = False
        while i < len(tokens):
            low = tokens[i].lower()
            if low == "proxy" and i + 1 < len(tokens):
                proxy_ref = tokens[i + 1]
                i += 2
            elif low == "browser" and i + 1 < len(tokens):
                browser_name = tokens[i + 1].lower()
                i += 2
            elif low == "profile" and i + 1 < len(tokens):
                profile_id = tokens[i + 1]
                i += 2
            elif not seen_url and tokens[i].startswith(
                    ("http://", "https://")):
                url = tokens[i]
                seen_url = True
                i += 1
            else:
                return ("", "", "", "", "usage: /browser start [url] "
                        "[proxy <ref>] [browser <name>] "
                        "[profile <id>] — e.g. "
                        "/browser start https://example.test/ "
                        "proxy uk-1 browser octo profile "
                        "<uuid>")
        return url, proxy_ref, browser_name, profile_id, ""

    def _proxy_pool(self) -> Any:
        """The system's active proxy pool, or None.

        Built from the context vault via the connector registry
        (the proxylab bridge's own convention). None when the
        context carries no vault or the pool cannot be built —
        proxy commands then say so honestly instead of raising.
        """
        if getattr(self, "_proxy_pool_tried", False):
            return getattr(self, "_proxy_pool_inst", None)
        with _INIT_LOCK:
            if getattr(self, "_proxy_pool_tried", False):
                return getattr(self, "_proxy_pool_inst", None)
            self._proxy_pool_tried = True
            pool: Any = None
            try:
                vault = getattr(getattr(self, "context", None),
                                "vault", None)
                if vault is not None:
                    import importlib

                    registry_mod = importlib.import_module(
                        "nomorals.connectors.registry")
                    pool = registry_mod.create_connector(
                        "proxypool", vault)
            except Exception:  # noqa: BLE001 - pool is best-effort
                _log.debug("proxy pool unavailable", exc_info=True)
                pool = None
            self._proxy_pool_inst = pool
            return pool

    @staticmethod
    def _mask_proxy_url(proxy_url: str) -> str:
        """``scheme://host:port`` — auth stripped for display/logs."""
        try:
            from urllib.parse import urlparse

            parsed = urlparse(proxy_url)
            host = parsed.hostname or ""
            port = f":{parsed.port}" if parsed.port else ""
            return f"{parsed.scheme or 'http'}://{host}{port}"
        except Exception:  # noqa: BLE001 - display never raises
            return "proxy"

    def _resolve_proxy(self, ref: str, *,
                       carries_credentials: bool = False
                       ) -> tuple[str, str, str]:
        """Resolve a proxy ref to ``(proxy_url, label, error)``.

        ``""``/``direct`` = no proxy. Otherwise the ref is matched
        against the active pool (id or endpoint substring,
        case-insensitive); a pool hit is checked on demand right
        now (the picker contract — a proxy that passed 30 minutes
        ago may already be dead) and, on failure, the next fresh
        proxy is tried automatically (same country first) and the
        label says so. A hit returns its authenticated URL
        (secret — passed to the browser only, never displayed) and
        its masked endpoint as the label. A ref that already looks
        like a proxy URL (``scheme://host:port``) is the owner's
        own proxy and is used as-is. Anything else is an honest
        error naming the pool.

        Tier gate (Track A item 5): a pool hit's tier is gated
        here — the path actually used — not only in the picker
        rows and the service rotation. ``carries_credentials=True``
        refuses a ``free`` (scraped) pool proxy, because a Devon
        tab seeds estate cookies through it; the auto-next
        fallback then only offers non-free replacements. Raw-URL
        refs carry no tier information (they are the owner's own
        proxy, not a pool entry) and are used as-is, exactly as
        before. Callers that do not know whether the traffic
        carries credentials leave the default False and keep the
        old behaviour.
        """
        ref = (ref or "").strip()
        if not ref or ref.lower() in ("direct", "none", "off"):
            return "", "direct", ""
        pool = self._proxy_pool()
        if pool is not None:
            try:
                rows = pool.list_proxies() or []
            except Exception:  # noqa: BLE001 - pool read is data
                rows = []
            low = ref.lower()
            hit = None
            for row in rows:
                ident = str(row.get("id") or "")
                endpoint = str(row.get("url") or "")
                if ident.lower() == low or endpoint.lower() == low:
                    hit = row
                    break
            if hit is None:
                for row in rows:
                    ident = str(row.get("id") or "")
                    endpoint = str(row.get("url") or "")
                    if low in ident.lower() or low in endpoint.lower():
                        hit = row
                        break
            if hit is not None:
                checked, label, url_with_auth = self._check_pool_proxy(
                    pool, hit)
                if checked:
                    # Tier gate on the pool hit itself: a free
                    # proxy never carries credential traffic.
                    # A refusal falls through to the auto-next
                    # below (non-free replacements only), never
                    # to a silent use of the refused proxy. An
                    # unrecognised tier string is treated as
                    # free (fail-closed), never as trusted.
                    from ...core.proxy_tiers import (
                        TierGate, TierGateRefusal, normalize_tier)

                    try:
                        tier = normalize_tier(hit.get("tier"))
                    except ValueError:
                        tier = "free"
                    try:
                        TierGate.require(
                            tier,
                            carries_credentials=carries_credentials)
                    except TierGateRefusal as exc:
                        checked = False
                        label = str(exc)
                    if checked:
                        return url_with_auth, label, ""
                # The named proxy failed its check-on-demand (or
                # the tier gate refused it): auto-next from the
                # fresh pool (same country first, then anywhere),
                # never silently retry the dead entry. The
                # candidates are tier-gated too when the traffic
                # carries credentials.
                try:
                    from ...browser.proxy_picker import picker_rows

                    country = str(hit.get("country") or "")
                    tried = {str(hit.get("id") or "")}
                    candidates: list[dict[str, Any]] = []
                    if country:
                        candidates.extend(
                            picker_rows(
                                pool, country=country,
                                carries_credentials=carries_credentials))
                    candidates.extend(
                        picker_rows(
                            pool,
                            carries_credentials=carries_credentials))
                    for row in candidates:
                        if str(row.get("id") or "") in tried:
                            continue
                        tried.add(str(row.get("id") or ""))
                        nxt = self._check_pool_proxy(pool, row)
                        if nxt[0]:
                            auto_label = (
                                f"{nxt[1]} (auto: "
                                f"{self._mask_proxy_url(str(hit.get('url') or ''))} "
                                "failed its check)")
                            return nxt[2], auto_label, ""
                except Exception:  # noqa: BLE001 - picker is data
                    pass
                return "", "", (
                    f"proxy {ref!r} failed its check and no fresh "
                    "replacement was found — pick another from "
                    "/browser proxies, or browse direct.")
        if "://" in ref:
            return ref, self._mask_proxy_url(ref), ""
        if ":" in ref and "/" not in ref:
            return f"http://{ref}", self._mask_proxy_url(
                f"http://{ref}"), ""
        pool_note = (" — /browser proxies lists the pool"
                     if pool is not None else
                     " (no proxy pool on this box)")
        return "", "", (f"no proxy {ref!r} in the active pool"
                        f"{pool_note}; use a pool id, an endpoint, "
                        "or a full proxy URL.")

    def _proxy_country_for_ref(self, ref: str) -> str:
        """The exit country (ISO alpha-2, upper case) of the pool
        proxy ``ref`` names, or "" when the ref is direct, a raw
        URL, or not in the pool. Used for the proxy→locale/
        timezone alignment on a Devon switch: the country is
        read from the pool row, never guessed from the URL."""
        ref = (ref or "").strip()
        if not ref or ref.lower() in ("direct", "none", "off"):
            return ""
        if "://" in ref or (":" in ref and "/" not in ref):
            return ""
        pool = self._proxy_pool()
        if pool is None:
            return ""
        try:
            rows = pool.list_proxies() or []
        except Exception:  # noqa: BLE001 - pool read is data
            return ""
        low = ref.lower()
        for row in rows:
            ident = str(row.get("id") or "")
            endpoint = str(row.get("url") or "")
            if ident.lower() == low or endpoint.lower() == low:
                return str(row.get("country") or "").strip().upper()
        for row in rows:
            ident = str(row.get("id") or "")
            endpoint = str(row.get("url") or "")
            if low in ident.lower() or low in endpoint.lower():
                return str(row.get("country") or "").strip().upper()
        return ""

    def _proxy_locale_timezone(self, ref: str
                               ) -> tuple[str | None, str | None]:
        """``(locale, timezone_id)`` aligning a Devon tab to the
        proxy ``ref`` exits through, or ``(None, None)`` when
        the country is unknown — the profile's own values stand
        then. The override is per-tab only; the stored profile
        is never mutated by a switch."""
        from ...browser.devon_browser import (
            locale_timezone_for_country)

        country = self._proxy_country_for_ref(ref)
        if not country:
            return None, None
        found = locale_timezone_for_country(country)
        if found is None:
            return None, None
        return found[0], found[1]

    def _check_pool_proxy(
            self, pool: Any, row: dict[str, Any]
            ) -> tuple[bool, str, str]:
        """Check one pool proxy on demand, right now.

        Returns ``(ok, label, url_with_auth)``. ``row`` is a pool
        public view (``url``) or a picker row (``masked_url``).
        A failed check demotes the proxy via ``record_failure``
        so the pool stops offering it. Pools without a
        ``health_check`` are trusted as listed (the check is
        best-effort, never a gate that breaks a pool without one).
        """
        proxy_id = str(row.get("id") or "")
        endpoint = str(row.get("url") or row.get("masked_url") or "")
        label = self._mask_proxy_url(endpoint) if endpoint else proxy_id
        checker = getattr(pool, "health_check", None)
        if callable(checker) and proxy_id:
            try:
                checker(proxy_id)
            except Exception as exc:  # noqa: BLE001 - dead proxy
                _log.info("proxy %s failed check-on-demand (%s)",
                          label, exc)
                recorder = getattr(pool, "record_failure", None)
                if callable(recorder):
                    try:
                        recorder(proxy_id, str(exc))
                    except Exception:  # noqa: BLE001 - best effort
                        pass
                return False, label, ""
        try:
            details = pool.get_proxy(proxy_id)
            url_with_auth = str(details.get("url_with_auth") or "")
        except Exception:  # noqa: BLE001 - pool read is data
            url_with_auth = ""
        if not url_with_auth:
            return False, label, ""
        return True, label, url_with_auth

    def _relaunch_user_tab(self, rec: Any, *, proxy_url: str,
                           proxy_ref: str, proxy_label: str,
                           browser_name: str, chat_key: str = "",
                           profile_id: str = "",
                           locale: str | None = None,
                           timezone_id: str | None = None
                           ) -> tuple[Any, Any, str]:
        """Relaunch a user session's tab through a new proxy/engine.

        Opens the NEW tab first (same per-session service name, so
        cookies/storage carry; current URL, so the owner lands back
        where they were), then closes the old tab and issues a fresh
        takeover grant. The new tab is a SharedTab on the right
        service (the takeover service for chromium, Devon's own
        service for devon — with her profile's fingerprint and
        canvas script), and the old shared tab is closed on ITS
        owner thread. Returns ``(tab, grant, error)`` — on error
        the old tab is untouched and ``tab``/``grant`` are None.
        """
        store = self._user_session_store()
        is_devon = (browser_name or "") == "devon"
        if is_devon:
            devon = self._devon_browser()
            name = (profile_id or getattr(rec, "profile_id", "")
                    or "").strip() or devon.store.ensure_default().name
            if devon.store.get(name) is None:
                return None, None, (f"no Devon profile {name!r}.\n"
                                    + devon.store.describe())
            service = devon.service
        else:
            service = self._browser_service_for_takeover()
            name = ""
        cur_url = (rec.url or "").strip()
        if not cur_url:
            from ...browser.sessions import find_live_tab

            found = find_live_tab(rec.name)
            if found is not None:
                cur_url = str(found.get("url") or "").strip()
        if not cur_url:
            cur_url = "about:blank"
        try:
            if is_devon:
                _tab_kw: dict[str, Any] = {}
                if locale:
                    _tab_kw["locale"] = locale
                if timezone_id:
                    _tab_kw["timezone_id"] = timezone_id
                new_tab = devon.open_tab(name, cur_url,
                                         proxy=proxy_url,
                                         **_tab_kw)
            else:
                new_tab = self._open_shared_user_tab(
                    service, f"user-{rec.session_id}", cur_url,
                    proxy=proxy_url)
        except Exception as exc:  # noqa: BLE001 - relaunch is data
            return None, None, (f"could not reopen {rec.name} "
                                f"through {proxy_label}: {exc} — "
                                "the old tab is untouched.")
        old_tab_id = (rec.tab_id or "").strip()
        new_tab_id = str(getattr(new_tab, "tab_id", "") or "")
        old_shared = self._shared_tabs().get(rec.session_id)
        if old_shared is not None and old_shared is not new_tab:
            # Close the old tab on ITS owner thread, against ITS
            # service (the old browser's — a switch changes the
            # service too), then swap the cache.
            if old_tab_id and old_tab_id != new_tab_id:
                old_service = (
                    self._devon_browser().service
                    if (rec.browser or "") == "devon"
                    else self._browser_service_for_takeover())
                try:
                    old_shared.call(old_service.close_rendered_tab,
                                    old_tab_id)
                except Exception:  # noqa: BLE001 - close is best-effort
                    _log.debug("relaunch old tab close failed",
                               exc_info=True)
            self._drop_shared_tab(rec.session_id)
        elif old_tab_id and old_tab_id != new_tab_id:
            try:
                service.close_rendered_tab(old_tab_id)
            except Exception:  # noqa: BLE001 - close is best-effort
                _log.debug("relaunch old tab close failed", exc_info=True)
        self._shared_tabs()[rec.session_id] = new_tab
        store.set_tab(rec.session_id, new_tab_id)
        store.set_cdp(rec.session_id, new_tab.cdp_http_url)
        if is_devon:
            store.set_profile(rec.session_id, name)
        mgr = self._takeover_manager()
        old_grant = mgr.grant_for_session(f"user-session-{rec.session_id}")
        if old_grant is not None:
            try:
                mgr.mark_done(old_grant, note="relaunched")
            except Exception:  # noqa: BLE001 - best-effort
                _log.debug("relaunch old grant close failed", exc_info=True)
        try:
            from ...browser.service import RenderedTabTakeoverAdapter

            grant = mgr.request_takeover(
                session_id=f"user-session-{rec.session_id}",
                url=str(getattr(new_tab, "url", "") or cur_url),
                task_label=f"user session {rec.name}",
                signal_kind="user_session", attempts=[],
                resume_state={"step": 0,
                              "url": str(getattr(new_tab, "url", "")
                                         or cur_url),
                              "started_by": "owner",
                              "user_session_id": rec.session_id,
                              "proxy": proxy_ref,
                              "proxy_label": proxy_label,
                              "browser": browser_name},
                tab=RenderedTabTakeoverAdapter(new_tab),
                owner_chat=chat_key or "")
        except Exception as exc:  # noqa: BLE001 - grant errors are data
            return new_tab, None, (f"the tab reopened through "
                                   f"{proxy_label}, but no takeover "
                                   f"link could be issued: {exc}")
        store.set_grant(rec.session_id, grant.token_hash[:8])
        # The fresh grant means the owner is driving — assert
        # it here so a stale watcher that fired mid-switch
        # cannot leave the session parked idle (wave 74).
        store.set_control(rec.session_id, "owner",
                          by="owner", note="owner driving")
        self._watch_takeover_grant(
            mgr, grant, resume=None,
            on_handback=self._user_session_handback(rec.session_id, mgr))
        return new_tab, grant, ""

    def _control_browser_start_devon(
            self, url: str, proxy_ref: str, profile_id: str, *,
            chat_key: str = "", message: Any = None,
            used_last: list[str] | None = None,
            proxy_explicit: bool = False) -> str:
        """Owner-only: start a tab in DEVON'S OWN browser.

        ``/browser start <url> browser devon [profile <name>]``.
        Her profiles, her fingerprint, her storage state, her
        estate — never the user's chromium tab. The tab is a
        SharedTab on Devon's service, so the same live-view link
        and the same-tab hand-off apply (see _control_browser_give).
        """
        if message is None or not self._is_operator(message):
            return ("browser start is owner-only — run it from the "
                    "owner's chat.")
        store = self._user_session_store()
        devon = self._devon_browser()
        name = (profile_id or "").strip()
        if not name:
            name = devon.store.ensure_default().name
        profile = devon.store.get(name)
        if profile is None:
            return (f"no Devon profile {name!r}.\n"
                    + devon.store.describe())
        # Re-resolve the profile's stored proxy at open time
        # (Track A item 5): with no proxy named, the profile's
        # own proxy is the ref — a pool ref is re-checked on
        # demand right now (a proxy that passed 30 minutes ago
        # may already be dead; the stored snapshot is never
        # trusted stale), and a Devon tab carries estate
        # cookies, so the tier gate runs with
        # carries_credentials=True. An explicit proxy ref
        # wins over the profile's, as before.
        effective_ref = (proxy_ref or "").strip() or profile.proxy
        proxy_url, proxy_label, perr = self._resolve_proxy(
            effective_ref, carries_credentials=True)
        if perr:
            return perr
        # Align this tab's locale/timezone to the proxy's exit
        # country (per-tab override — the stored profile is
        # not mutated).
        locale, timezone_id = self._proxy_locale_timezone(
            effective_ref)
        rec = store.start(url="" if url == "about:blank" else url,
                          proxy=effective_ref,
                          proxy_label=proxy_label,
                          browser="devon", profile_id=name)
        try:
            # locale/timezone only when the proxy country is
            # known — a plain open_tab(name, url, proxy=...)
            # call stays the same shape fakes expect.
            _tab_kw: dict[str, Any] = {}
            if locale:
                _tab_kw["locale"] = locale
            if timezone_id:
                _tab_kw["timezone_id"] = timezone_id
            shared = devon.open_tab(
                name, url, proxy=proxy_url, **_tab_kw)
            self._shared_tabs()[rec.session_id] = shared
        except Exception as exc:  # noqa: BLE001 - playwright/config errors
            store.close(rec.session_id, by="owner")
            return (f"browser start failed: could not open a live "
                    f"tab in Devon's browser: {exc}")[:500]
        store.set_tab(rec.session_id,
                      str(getattr(shared, "tab_id", "") or ""))
        store.set_cdp(rec.session_id, shared.cdp_http_url)
        mgr = self._takeover_manager()
        try:
            from ...browser.service import RenderedTabTakeoverAdapter

            grant = mgr.request_takeover(
                session_id=f"user-session-{rec.session_id}",
                url=str(getattr(shared, "url", "") or url),
                task_label=f"user session {rec.name} (Devon's browser)",
                signal_kind="user_session", attempts=[],
                resume_state={"step": 0,
                              "url": str(getattr(shared, "url", "") or url),
                              "started_by": "owner",
                              "user_session_id": rec.session_id,
                              "proxy": effective_ref,
                              "proxy_label": proxy_label,
                              "browser": "devon",
                              "profile_id": name},
                tab=RenderedTabTakeoverAdapter(shared),
                owner_chat=chat_key or "")
        except RuntimeError as exc:
            # H-28 fail: no public base URL configured. The tab IS
            # open in Devon's browser and the session IS recorded
            # (idle) — only the link is missing.
            store.set_control(rec.session_id, "idle", by="owner",
                              note="no takeover link issued")
            return (f"Devon's browser is open (session {rec.name} — "
                    f"{url}, profile {name}), but I can't send you "
                    f"a link to drive it yet: {exc}\nSet "
                    "NM_TAKEOVER_BASE_URL to a public URL for this "
                    "box, or NM_TAKEOVER_NO_PUBLIC_BASE=warn for a "
                    "host-network-only link, then /browser take "
                    f"{rec.name}.")
        except Exception as exc:  # noqa: BLE001 - grant errors are data
            return f"browser start failed: {exc}"[:500]
        store.set_grant(rec.session_id, grant.token_hash[:8])
        try:
            self._takeover_notifier()(
                f"Devon's browser is open — "
                f"{getattr(shared, 'url', '') or url} "
                f"(session {rec.name}, profile {name}). Drive it in "
                "the live view; hand it to Devon from the page or "
                f"with /browser give {rec.name}.",
                grant.url)
        except Exception:  # noqa: BLE001 - notify failure is reported
            _log.warning("user session start notify failed", exc_info=True)
        self._watch_takeover_grant(
            mgr, grant, resume=None,
            on_handback=self._user_session_handback(rec.session_id, mgr))
        via = (proxy_label or ("direct" if not proxy_ref else proxy_ref))
        lines = [f"Devon's browser is open: {grant.url}",
                 f"session {rec.name} — {url} "
                 f"(Devon's profile {name} via {via})",
                 "This is HER browser, not yours — her profiles, "
                 "her logins, her storage. Drive it in the live "
                 "view — I also sent this link to your Telegram.",
                 "Hand it to her any time: tap 🤖 Hand to Devon in "
                 f"the page, or /browser give {rec.name} [goal]. "
                 f"Park it: ✅ Done in the page. Switch proxy "
                 f"mid-session: /browser proxy {rec.name} <proxy>. "
                 f"Close the tab: /browser close {rec.name}.",
                 "Cookies live in Devon's own estate — a login "
                 "earned here stays in HER browser, never in yours."]
        if used_last:
            lines.append("using your last "
                         + " + ".join(used_last)
                         + " as the default — switch any time, "
                           "nothing here is fixed.")
        return "\n".join(lines)

    def _control_browser_devon(self, tail: str, *, chat_key: str = "",
                               message: Any = None) -> str:
        """Owner-only: ``/browser devon …`` — Devon's OWN browser.

        ``profiles`` — list her profiles; ``profile create <name>
        [preset <p>] [proxy <ref>] [browser <engine>]`` — a new
        profile in her built-in browser, or (browser <engine>) a
        vendor profile created + claimed as hers; ``profile delete
        <name>``; ``profile claim <engine> <profile-id>
        [name <n>]`` — claim an existing vendor-app profile as
        hers; ``profile list <engine>`` — the app's own profile
        list; ``start [url] [profile <name>] [proxy <ref>]
        [goal …]`` — she opens her browser and drives it; no
        args — status (her browser, profiles, live tabs).
        Secrets (proxy passwords, tokens) are never printed:
        the store masks them on describe.
        """
        if message is None or not self._is_operator(message):
            return ("Devon's browser is owner-managed — run it from "
                    "the owner's chat.")
        parts = (tail or "").strip().split()
        devon = self._devon_browser()
        if not parts:
            return devon.describe()
        verb = parts[0].lower()
        if verb == "profiles":
            return devon.store.describe()
        if verb == "profile":
            return self._control_browser_devon_profile(
                parts[1:], chat_key=chat_key, message=message)
        if verb == "start":
            # She opens HER browser and drives it: open the tab
            # on her service (owner grant issued, so the owner
            # can watch), then hand the SAME tab to her.
            rest = (tail or "").strip()[len("start"):].strip()
            url = ""
            goal = ""
            profile = ""
            proxy_ref = ""
            tokens = rest.split()
            if tokens and tokens[0].lower() not in (
                    "profile", "proxy", "goal"):
                url = tokens[0]
                rest = " ".join(tokens[1:])
            # key/value pairs: profile <name>, proxy <ref>, goal <…>
            kv = _parse_kv(rest)
            profile = kv.get("profile", "")
            proxy_ref = kv.get("proxy", "")
            goal = kv.get("goal", "")
            url = url or "about:blank"
            # Reuse the owner start (issues the live-view link),
            # then give the same tab to Devon.
            opened = self._control_browser_start_devon(
                url, proxy_ref, profile, chat_key=chat_key,
                message=message)
            if not opened.startswith("Devon's browser is open:"):
                return opened
            store = self._user_session_store()
            # The session name is in the open reply
            # ("session <name> — <url>"); look it up rather than
            # guessing the newest record.
            match = re.search(r"session (\S+) —", opened)
            rec = (store.find(match.group(1)) if match else None)
            if rec is None:
                return opened
            if not goal:
                goal = f"drive Devon's browser from {url}"
            return self._control_browser_give(
                f"{rec.name} {goal}", chat_key=chat_key,
                message=message)
        return ("usage: /browser devon [profiles | profile create "
                "<name> [preset <p>] [proxy <ref>] [browser <engine>]"
                " | profile delete <name> | profile claim <engine> "
                "<profile-id> [name <n>] | profile list <engine> | "
                "start [url] [profile <name>] [proxy <ref>] "
                "[goal <…>]]")

    def _control_browser_devon_profile(self, parts: list[str], *,
                                       chat_key: str = "",
                                       message: Any = None) -> str:
        """``/browser devon profile …`` subcommands."""
        devon = self._devon_browser()
        if not parts:
            return devon.store.describe()
        verb = parts[0].lower()
        if verb == "create":
            if len(parts) < 2:
                return ("usage: /browser devon profile create <name> "
                        "[preset <p>] [proxy <ref>] "
                        "[browser <engine>]")
            name = parts[1]
            kv = _parse_kv(" ".join(parts[2:]))
            preset = kv.get("preset", "")
            engine = kv.get("browser", "").lower()
            proxy_ref = kv.get("proxy", "")
            proxy_url, proxy_label, perr = ("", "", "")
            if proxy_ref:
                proxy_url, proxy_label, perr = (
                    self._resolve_proxy(proxy_ref))
                if perr:
                    return perr
            if engine and engine != "devon":
                # A vendor profile, created + claimed as Devon's.
                # Only AdsPower's create call is verified — the
                # rest refuse honestly (see engines.create_profile).
                from ...browser.engines import (
                    EngineError, create_profile)
                try:
                    vendor_id = create_profile(
                        engine, name, proxy_url=proxy_url)
                except EngineError as exc:
                    return str(exc)
                try:
                    rec = devon.store.claim_vendor_profile(
                        engine, vendor_id, name=name,
                        proxy=proxy_url, proxy_label=proxy_label)
                except Exception as exc:  # noqa: BLE001 - store data
                    return (f"the {engine} profile was created "
                            f"({vendor_id}) but claiming it as "
                            f"Devon's failed: {exc} — claim it with "
                            f"/browser devon profile claim {engine} "
                            f"{vendor_id} name {name}")
                return (f"Devon's {engine} profile is ready: "
                        f"{rec.name} (vendor profile {vendor_id}, "
                        f"via {proxy_label or 'stored proxy'}).\n"
                        f"Drive it with /browser start <url> "
                        f"browser {engine} profile {vendor_id} — "
                        "she drives HER profile, never yours.")
            try:
                rec = devon.store.create(
                    name, preset=preset or "windows-chrome",
                    proxy=proxy_url, proxy_label=proxy_label)
            except Exception as exc:  # noqa: BLE001 - store data
                return str(exc)
            return (f"Devon's profile is ready: {rec.name} "
                    f"({rec.preset}, {rec.viewport.get('width')}x"
                    f"{rec.viewport.get('height')}, via "
                    f"{proxy_label or 'direct'}).\nOpen it with "
                    f"/browser start <url> browser devon profile "
                    f"{rec.name}.")
        if verb == "delete":
            if len(parts) < 2:
                return ("usage: /browser devon profile delete <name>")
            name = parts[1]
            # The live-tab guard lives in the store now
            # (delete_with_cleanup refuses a live profile) —
            # the chat layer keeps its own check so the reply
            # stays the same shape, and the delete also clears
            # the profile's storage state, downloads and estate
            # cookies (a deleted profile's logins do not survive
            # to be re-seeded).
            try:
                report = devon.delete_profile(name)
            except Exception as exc:  # noqa: BLE001 - store data
                return str(exc)
            if report["profile"] is None:
                return (f"no Devon profile {name!r}.\n"
                        + devon.store.describe())
            bits = [f"Devon's profile {name!r} is deleted."]
            if report["estate_cookies_removed"]:
                bits.append(
                    f"{report['estate_cookies_removed']} estate "
                    "cookie(s) cleared.")
            if not report["storage_removed"]:
                bits.append(
                    "some profile storage could not be removed: "
                    + "; ".join(report.get("storage_errors") or []))
            if report.get("estate_error"):
                bits.append(
                    "estate cleanup failed: "
                    + str(report["estate_error"]))
            return " ".join(bits)
        if verb == "claim":
            if len(parts) < 3:
                return ("usage: /browser devon profile claim <engine> "
                        "<profile-id> [name <n>]")
            engine, vendor_id = parts[1].lower(), parts[2]
            kv = _parse_kv(" ".join(parts[3:]))
            try:
                rec = devon.store.claim_vendor_profile(
                    engine, vendor_id, name=kv.get("name", ""))
            except Exception as exc:  # noqa: BLE001 - store data
                return str(exc)
            return (f"claimed: {engine} profile {vendor_id} is now "
                    f"Devon's (as {rec.name}). She drives it — "
                    "your profiles stay yours.")
        if verb == "list":
            if len(parts) < 2:
                return ("usage: /browser devon profile list <engine>")
            from ...browser.engines import EngineError, list_profiles
            try:
                rows = list_profiles(parts[1].lower())
            except EngineError as exc:
                return str(exc)
            if not rows:
                return f"no profiles in {parts[1]}."
            claimed = {r.vendor_profile_id
                       for r in devon.store.list_profiles()
                       if (r.vendor_engine or "") == parts[1].lower()}
            lines = [f"{parts[1]} profiles:"]
            for row in rows:
                mark = " 🤖 Devon's" if row.get("id") in claimed else ""
                lines.append(f"  {row.get('name') or row.get('id')} "
                             f"({row.get('id')}){mark}")
            return "\n".join(lines)
        return ("usage: /browser devon profile create <name> "
                "[preset <p>] [proxy <ref>] [browser <engine>] | "
                "delete <name> | claim <engine> <profile-id> "
                "[name <n>] | list <engine>")

    def _control_browser_proxies(self, tail: str = "", *,
                                 chat_key: str = "",
                                 message: Any = None) -> str:
        """Owner-only: ``/browser proxies`` — the active pool.

        Rows come from the proxy picker
        (``browser/proxy_picker.py``): healthy first, freshest
        first, country/latency/score shown, passwords never
        shown. When nothing is healthy, the raw pool list is
        shown instead so an unhealthy pool reads as unhealthy,
        not empty.

        ``/browser proxies refresh`` runs the lab's full cycle
        (re-scrape the sources, re-test every candidate, store
        the working pool, bridge it into the pool — the
        ``proxy_refresh`` job) and reports the fresh counts.
        """
        if message is None or not self._is_operator(message):
            return "browser proxies is owner-only — run it from the owner's chat."
        if (tail or "").strip().lower().startswith("refresh"):
            return self._tool_reply("proxy_refresh", chat_key)
        pool = self._proxy_pool()
        if pool is None:
            return ("no proxy pool on this box — the pool lives in "
                    "the vault, and this context carries none. "
                    "Proxies still work by full URL: /browser start "
                    "<url> proxy http://host:port.")
        try:
            from ...browser.proxy_picker import (
                describe_rows, picker_rows)

            rows = picker_rows(pool)
        except Exception:  # noqa: BLE001 - picker errors are data
            rows = []
        if rows:
            return (describe_rows(rows)
                    + "\nuse one with /browser start <url> proxy <id> "
                    "or /browser proxy <session> <id>.")
        try:
            raw = pool.list_proxies() or []
        except Exception as exc:  # noqa: BLE001 - pool read is data
            return f"could not list the proxy pool: {exc}"[:500]
        if not raw:
            return ("the proxy pool is empty — no active proxies. "
                    "The proxy lab scrapes and proves public lists "
                    "into it; add one by hand with the pool's "
                    "add_proxy, or browse direct.")
        lines = [f"active proxies ({len(raw)}) — none healthy right now:"]
        for row in raw:
            health = (row.get("health") or {}).get("status", "unknown")
            where = [row.get("country", ""), row.get("city", "")]
            place = ", ".join(p for p in where if p)
            lines.append(f"  {row.get('id')} [{row.get('tier')}] — "
                         f"{health}" + (f" — {place}" if place else ""))
        lines.append("run a health check first, or browse direct.")
        return "\n".join(lines)

    def _control_browser_proxy(self, tail: str, *, chat_key: str = "",
                               message: Any = None) -> str:
        """Owner-only: ``/browser proxy <session> <proxy|direct>``.

        Switch a live session's proxy mid-session — one tap, no
        lock-in. Chromium: the tab is relaunched through the new
        proxy (same page, cookies carry) and a fresh takeover
        link is issued; the old tab only closes once the new one
        loads. External engine: the profile is stopped, its
        stored proxy is re-pointed via the vendor API, and it is
        started again (a vendor profile's proxy is bound at
        process start — there is no live re-point); vendors
        without a verified re-point call refuse honestly with
        the manual steps instead of pretending. The switch is
        recorded on the session — never a sticky binding.
        """
        if message is None or not self._is_operator(message):
            return "browser proxy is owner-only — run it from the owner's chat."
        parts = (tail or "").strip().split(None, 1)
        if len(parts) < 2:
            return ("usage: /browser proxy <session> <proxy|direct> — "
                    "e.g. /browser proxy example.test uk-1")
        ref, proxy_ref = parts[0], parts[1].strip()
        store = self._user_session_store()
        rec = store.find(ref)
        if rec is None:
            return (f"no user session {ref!r}.\n" + store.describe())
        # A Devon session's tab seeds estate cookies through
        # its proxy, so the tier gate runs credential-carrying
        # here (a free pool proxy is refused for it).
        proxy_url, proxy_label, err = self._resolve_proxy(
            proxy_ref,
            carries_credentials=((rec.browser or "chromium")
                                 == "devon"))
        if err:
            return err
        if (not proxy_url and not (rec.proxy or "")
                and (rec.proxy_label or "") != "stored profile proxy"):
            return f"{rec.name} is already direct."
        if (rec.browser or "chromium") == "devon":
            url, err2 = self._switch_devon_proxy(
                rec, proxy_url, proxy_ref, proxy_label, chat_key=chat_key)
            if err2:
                return err2
            lines = [f"{rec.name} now browses via {proxy_label} in "
                     "Devon's browser: "
                     f"{url}",
                     "New link — the old one died with the relaunch. I "
                     "also sent it to your Telegram."]
            return "\n".join(lines)
        if (rec.browser or "chromium") != "chromium":
            return self._switch_external_proxy(
                rec, proxy_url, proxy_ref, proxy_label,
                chat_key=chat_key)
        url, err2 = self._switch_chromium_proxy(
            rec, proxy_url, proxy_ref, proxy_label, chat_key=chat_key)
        if err2:
            return err2
        lines = [f"{rec.name} now browses via {proxy_label}: {url}",
                 "New link — the old one died with the relaunch. I "
                 "also sent it to your Telegram."]
        return "\n".join(lines)

    def _switch_chromium_proxy(self, rec: Any, proxy_url: str,
                               proxy_ref: str, proxy_label: str, *,
                               chat_key: str = "") -> tuple[str, str]:
        """Chromium proxy switch: relaunch + fresh grant.

        Returns ``(grant_url, error)`` — the grant URL is ""
        when no link could be issued (H-28 parks the session
        idle; the tab still reopened on the new proxy). The
        chat wrapper and the takeover-page switcher both use
        this; neither re-implements the relaunch.
        """
        _tab, grant, rerr = self._relaunch_user_tab(
            rec, proxy_url=proxy_url, proxy_ref=proxy_ref,
            proxy_label=proxy_label, browser_name=rec.browser or "chromium",
            chat_key=chat_key)
        if rerr and grant is None:
            return "", rerr
        store = self._user_session_store()
        store.set_proxy(rec.session_id, proxy_ref,
                        proxy_label=proxy_label, by="owner")
        store.record_last_used(browser=rec.browser or "chromium",
                               proxy=proxy_ref,
                               proxy_label=proxy_label)
        if grant is None:
            return "", rerr
        try:
            self._takeover_notifier()(
                f"{rec.name} now browses via {proxy_label} — new "
                "live-view link (the old one died with the relaunch).",
                grant.url)
        except Exception:  # noqa: BLE001 - notify failure is reported
            _log.warning("proxy switch notify failed", exc_info=True)
        return grant.url, ""

    def _switch_external_proxy(self, rec: Any, proxy_url: str,
                               proxy_ref: str, proxy_label: str, *,
                               chat_key: str = "") -> str:
        """Switch an external-engine session's proxy mid-session.

        Stop → re-point the stored proxy via the vendor API →
        start → fresh grant. A failed re-point restarts the
        profile on its old (still stored) proxy and the session
        stays put; a failed start leaves the new proxy stored
        and says so plainly.
        """
        from ...browser.engines import (
            EngineError, ExternalTabAdapter, engine_registry,
            set_profile_proxy, start_profile, stop_profile)

        name = (rec.browser or "chromium")
        profile_id = getattr(rec, "profile_id", "") or ""
        info = engine_registry()[name]
        if info.proxy_repoint == "manual":
            return (f"{name} profiles carry their own stored proxy "
                    "— there is no verified API to re-point one. "
                    "Change it in the "
                    f"{info.display} app (tick the profile → "
                    "Change Proxy, paid plans), then /browser "
                    f"browser {rec.name} {name} to re-attach. "
                    f"{rec.name} stays on its current proxy.")
        stop_profile(name, profile_id)
        try:
            note = set_profile_proxy(name, profile_id, proxy_url)
        except EngineError as exc:
            try:
                start_profile(name, profile_id)
            except Exception:  # noqa: BLE001 - restore is best-effort
                _log.debug("external proxy restore start failed",
                           exc_info=True)
            return (f"could not point the {name} profile at "
                    f"{proxy_label}: {exc} — {rec.name} stays on "
                    "its current proxy (profile restarted).")
        _log.info("external proxy switch: %s", note)
        try:
            profile = start_profile(name, profile_id)
        except EngineError as exc:
            store = self._user_session_store()
            store.set_proxy(rec.session_id, proxy_ref,
                            proxy_label=proxy_label + " (stored — "
                            "start failed)", by="owner")
            return (f"the {name} profile now stores {proxy_label}, "
                    f"but it would not start: {exc} — the profile "
                    "is stopped with the new proxy stored. Retry, "
                    "or switch back with /browser proxy "
                    f"{rec.name} <old proxy>.")
        cur_url = (rec.url or "").strip() or "about:blank"
        adapter = ExternalTabAdapter(
            profile.http_base,
            cur_url if cur_url != "about:blank" else "",
            engine=name, profile_id=profile.profile_id)
        store = self._user_session_store()
        grant, err = self._issue_user_grant(
            rec, adapter, cur_url, proxy_ref=proxy_ref,
            proxy_label=proxy_label, browser_name=name,
            profile_id=profile.profile_id, chat_key=chat_key)
        if err:
            store.set_proxy(rec.session_id, proxy_ref,
                            proxy_label=proxy_label, by="owner")
            store.set_tab(rec.session_id, adapter.tab_id)
            return err
        store.set_proxy(rec.session_id, proxy_ref,
                        proxy_label=proxy_label, by="owner")
        store.set_tab(rec.session_id, adapter.tab_id)
        store.record_last_used(browser=name, proxy=proxy_ref,
                               proxy_label=proxy_label)
        try:
            self._takeover_notifier()(
                f"{rec.name} now browses via {proxy_label} — new "
                "live-view link (the old one died with the switch).",
                grant.url)
        except Exception:  # noqa: BLE001 - notify failure is reported
            _log.warning("proxy switch notify failed", exc_info=True)
        lines = [f"{rec.name} now browses via {proxy_label}: {grant.url}",
                 "New link — the old one died with the switch. I "
                 "also sent it to your Telegram."]
        if getattr(grant, "needs_public_base", False):
            from ...browser.takeover import public_base_warning
            lines.insert(0, public_base_warning())
        return "\n".join(lines)

    def _control_browser_browser(self, tail: str, *, chat_key: str = "",
                                 message: Any = None) -> str:
        """Owner-only: ``/browser browser <session> <name> [profile <id>]``.

        Switch a live session's engine mid-session — one tap, no
        lock-in. Chromium is the engine Devon drives herself;
        Octo / AdsPower / Dolphin / Kameleo / Multilogin are
        external apps whose local API must be listening on this
        box (probed live, never assumed) and whose profile must
        be named (``profile <id>`` — there is no way to guess
        which profile). The new engine starts FIRST; only then
        does the old tab/profile stop, so a failed switch never
        loses the session. The session's proxy is re-applied to
        the new profile where the vendor's API allows it
        (AdsPower / Octo / Kameleo); where it does not (Dolphin
        / Multilogin), the switch still happens and the reply
        says the new profile uses its stored proxy. Cookies do
        NOT carry across browsers (cross-vendor portability is
        unverified — assume absent), so the reply says the owner
        will likely need to log in again.
        """
        if message is None or not self._is_operator(message):
            return "browser browser is owner-only — run it from the owner's chat."
        parts = (tail or "").strip().split()
        if len(parts) < 2:
            from ...browser.engines import describe_engines

            return ("usage: /browser browser <session> <name> "
                    "[profile <id>]\n" + describe_engines())
        ref, name = parts[0], parts[1].strip().lower()
        profile_id = ""
        if len(parts) >= 4 and parts[2].lower() == "profile":
            profile_id = parts[3]
        store = self._user_session_store()
        rec = store.find(ref)
        if rec is None:
            return (f"no user session {ref!r}.\n" + store.describe())
        from ...browser.engines import (
            ENGINE_NAMES, describe_engines, probe_engine)

        if name not in ENGINE_NAMES:
            return (f"unknown browser {name!r}.\n" + describe_engines())
        if (rec.browser or "chromium") == name:
            return f"{rec.name} is already on {name}."
        available, reason = probe_engine(name)
        if not available:
            return (f"can't switch {rec.name} to {name}: {reason}")
        if name == "chromium":
            return self._switch_session_to_chromium(rec, chat_key)
        if name == "devon":
            return self._switch_session_to_devon(
                rec, profile_id, chat_key)
        return self._switch_session_to_external(
            rec, name, profile_id, chat_key=chat_key)

    def _switch_session_to_chromium(self, rec: Any,
                                    chat_key: str = "") -> str:
        """Switch a live session back to Devon's own Chromium."""
        proxy_url, _label, err = self._resolve_proxy(rec.proxy or "")
        if err:
            return err
        # Chromium has no stored profile proxy: a session that
        # came from an external engine with no proxy is direct
        # here, whatever its record still says.
        proxy_label = ((rec.proxy_label or "direct")
                       if (rec.proxy or "") else "direct")
        _tab, grant, rerr = self._relaunch_user_tab(
            rec, proxy_url=proxy_url, proxy_ref=rec.proxy or "",
            proxy_label=proxy_label, browser_name="chromium",
            chat_key=chat_key)
        if rerr and grant is None:
            return rerr
        store = self._user_session_store()
        store.set_browser(rec.session_id, "chromium", by="owner",
                          profile_id="")
        if not (rec.proxy or "") and (rec.proxy_label or "") == \
                "stored profile proxy":
            store.set_proxy(rec.session_id, "", proxy_label="direct",
                            by="owner")
        store.record_last_used(browser="chromium",
                               proxy=rec.proxy or "",
                               proxy_label=rec.proxy_label or "")
        if grant is None:
            return rerr
        try:
            self._takeover_notifier()(
                f"{rec.name} is back on chromium — new live-view "
                "link (the old one died with the relaunch).",
                grant.url)
        except Exception:  # noqa: BLE001 - notify failure is reported
            _log.warning("browser switch notify failed", exc_info=True)
        return (f"{rec.name} is on chromium now: {grant.url}\n"
                "New link — the old one died with the relaunch. I "
                "also sent it to your Telegram.")

    def _switch_session_to_devon(self, rec: Any, profile_id: str,
                                 chat_key: str = "") -> str:
        """Switch a live session to DEVON'S OWN browser.

        The tab relaunches on her service under the named profile
        (default devon-main) — her fingerprint, her storage, her
        estate. Cookies do not carry across browsers: a login the
        owner earned in their browser stays there.
        """
        devon = self._devon_browser()
        name = (profile_id or "").strip()
        if not name:
            name = devon.store.ensure_default().name
        profile = devon.store.get(name)
        if profile is None:
            return (f"no Devon profile {name!r}.\n"
                    + devon.store.describe())
        # The session's proxy wins; with none, the profile's
        # stored proxy is re-resolved at switch time (never
        # trusted stale) — a session from an external engine
        # with no proxy and a profile with no proxy is direct.
        effective_ref = (rec.proxy or "").strip() or profile.proxy
        proxy_url, _label, err = self._resolve_proxy(
            effective_ref, carries_credentials=True)
        if err:
            return err
        proxy_label = ((rec.proxy_label or "direct")
                       if (rec.proxy or "") else
                       (_label or "direct"))
        locale, timezone_id = self._proxy_locale_timezone(
            effective_ref)
        _tab, grant, rerr = self._relaunch_user_tab(
            rec, proxy_url=proxy_url, proxy_ref=effective_ref,
            proxy_label=proxy_label, browser_name="devon",
            chat_key=chat_key, profile_id=name,
            locale=locale, timezone_id=timezone_id)
        if rerr and grant is None:
            return rerr
        store = self._user_session_store()
        store.set_browser(rec.session_id, "devon", by="owner",
                          profile_id=name)
        store.record_last_used(browser="devon",
                               proxy=rec.proxy or "",
                               proxy_label=rec.proxy_label or "")
        if grant is None:
            return rerr
        try:
            self._takeover_notifier()(
                f"{rec.name} is on Devon's browser now (profile "
                f"{name}) — new live-view link (the old one died "
                "with the relaunch).",
                grant.url)
        except Exception:  # noqa: BLE001 - notify failure is reported
            _log.warning("browser switch notify failed", exc_info=True)
        return (f"{rec.name} is on Devon's browser now (profile "
                f"{name}): {grant.url}\n"
                "New link — the old one died with the relaunch. I "
                "also sent it to your Telegram.\n"
                "This is HER browser — her logins, her storage. "
                "Cookies don't carry across browsers.")

    def _switch_devon_proxy(self, rec: Any, proxy_url: str,
                            proxy_ref: str, proxy_label: str, *,
                            chat_key: str = "") -> tuple[str, str]:
        """Devon-browser proxy switch: relaunch + fresh grant.

        Returns ``(grant_url, error)`` — the grant URL is ""
        when no link could be issued (H-28 parks the session
        idle; the tab still reopened on the new proxy).
        The relaunch is the switch path (a rendered tab's proxy
        is launch-bound — see relaunch_rendered_tab), and the
        new tab's locale/timezone align to the new proxy's exit
        country (per-tab override; the profile is untouched).
        """
        locale, timezone_id = self._proxy_locale_timezone(proxy_ref)
        _tab, grant, rerr = self._relaunch_user_tab(
            rec, proxy_url=proxy_url, proxy_ref=proxy_ref,
            proxy_label=proxy_label, browser_name="devon",
            chat_key=chat_key, locale=locale,
            timezone_id=timezone_id)
        if rerr and grant is None:
            return "", rerr
        store = self._user_session_store()
        store.set_proxy(rec.session_id, proxy_ref,
                        proxy_label=proxy_label, by="owner")
        store.record_last_used(browser="devon", proxy=proxy_ref,
                               proxy_label=proxy_label)
        if grant is None:
            return "", rerr
        try:
            self._takeover_notifier()(
                f"{rec.name} now browses via {proxy_label} in "
                "Devon's browser — new live-view link (the old one "
                "died with the relaunch).",
                grant.url)
        except Exception:  # noqa: BLE001 - notify failure is reported
            _log.warning("proxy switch notify failed", exc_info=True)
        return grant.url, ""

    def _switch_session_to_external(self, rec: Any, name: str,
                                    profile_id: str, *,
                                    chat_key: str = "") -> str:
        """Switch a live session to an external anti-detect engine."""
        from ...browser.engines import (
            EngineError, ExternalTabAdapter, engine_registry,
            set_profile_proxy, start_profile)

        info = engine_registry()[name]
        if not profile_id:
            return (f"switching to {name} needs a profile id: "
                    f"{info.profile_hint}\n"
                    "e.g. /browser browser "
                    f"{rec.name} {name} profile <id>")
        cur_url = (rec.url or "").strip()
        if not cur_url:
            from ...browser.sessions import find_live_tab

            found = find_live_tab(rec.name)
            if found is not None:
                cur_url = str(found.get("url") or "").strip()
        if not cur_url:
            cur_url = "about:blank"
        # Re-apply the session's proxy to the new profile where
        # the vendor allows it. Where it does not, the switch
        # still happens — the reply says the new profile uses
        # its stored proxy (warn, don't block: the user asked
        # for the browser change; the proxy is secondary).
        proxy_url = ""
        proxy_label = rec.proxy_label or "direct"
        proxy_warn = ""
        if (rec.proxy or "").strip():
            proxy_url, proxy_label, err = self._resolve_proxy(rec.proxy)
            if err:
                return err
            if info.proxy_repoint == "manual":
                proxy_warn = (
                    f"{name} profiles carry their stored proxy — "
                    "the switch keeps the new profile's stored "
                    "proxy (re-point it in the app, or /browser "
                    f"proxy {rec.name} <proxy> once a re-point "
                    "call is verified).")
                proxy_label = "stored profile proxy"
            else:
                try:
                    set_profile_proxy(name, profile_id, proxy_url)
                except EngineError as exc:
                    return (f"could not point the {name} profile at "
                            f"{proxy_label}: {exc} — {rec.name} "
                            "stays put.")
        else:
            # No proxy named: the new profile's stored proxy
            # applies untouched (it may be direct, it may not —
            # the record says "stored", never "direct", unless
            # the owner set it explicitly).
            proxy_label = "stored profile proxy"
        try:
            profile = start_profile(name, profile_id)
        except EngineError as exc:
            return (f"can't start {name} profile {profile_id}: "
                    f"{exc} — {rec.name} stays on {rec.browser}.")
        adapter = ExternalTabAdapter(
            profile.http_base,
            cur_url if cur_url != "about:blank" else "",
            engine=name, profile_id=profile.profile_id)
        # The new engine is live — only now stop the old tab.
        self._stop_user_tab(rec)
        store = self._user_session_store()
        grant, err = self._issue_user_grant(
            rec, adapter, cur_url, proxy_ref=rec.proxy or "",
            proxy_label=proxy_label, browser_name=name,
            profile_id=profile.profile_id, chat_key=chat_key)
        if err:
            # The new profile is running but no link could be
            # issued (H-28 parks the session idle). Record the
            # switch anyway — the live browser IS the new one —
            # so a retry / close works on the right engine.
            store.set_browser(rec.session_id, name, by="owner",
                              profile_id=profile.profile_id)
            store.set_tab(rec.session_id, adapter.tab_id)
            return err
        store.set_browser(rec.session_id, name, by="owner",
                          profile_id=profile.profile_id)
        store.set_tab(rec.session_id, adapter.tab_id)
        if proxy_label != (rec.proxy_label or ""):
            store.set_proxy(rec.session_id, rec.proxy or "",
                            proxy_label=proxy_label, by="owner")
        store.record_last_used(browser=name, proxy=rec.proxy or "",
                               proxy_label=proxy_label)
        try:
            self._takeover_notifier()(
                f"{rec.name} is on {name} now (profile "
                f"{profile.profile_id}) — new live-view link (the "
                "old one died with the switch).",
                grant.url)
        except Exception:  # noqa: BLE001 - notify failure is reported
            _log.warning("browser switch notify failed", exc_info=True)
        lines = [f"{rec.name} is on {name} now: {grant.url}",
                 "New link — the old one died with the switch. I "
                 "also sent it to your Telegram.",
                 "Cookies don't carry across browsers — you'll "
                 "likely need to log in again in the new browser."]
        if proxy_warn:
            lines.append(proxy_warn)
        if getattr(grant, "needs_public_base", False):
            from ...browser.takeover import public_base_warning
            lines.insert(0, public_base_warning())
        return "\n".join(lines)

    def _control_browser_status(self, section: str, *,
                                message: Any = None) -> str:
        """Owner-only: ``/browser status|caps|engines``.

        One honest report (browser/standalone.py): rendered engine
        ready or why not, every engine probed live, concurrency +
        caps effective values, live sessions, proxy wiring,
        takeover config presence (parked — state only).
        """
        if message is None or not self._is_operator(message):
            return (f"browser {section} is owner-only — run it "
                    "from the owner's chat.")
        from ...browser.standalone import browser_status, format_status
        pool = None
        try:
            pool = self._proxy_pool()
        except Exception:  # noqa: BLE001 - status never breaks
            pool = None
        return format_status(browser_status(pool=pool), section=section)

    def _control_browser_sessions(self, *, chat_key: str = "",
                                  message: Any = None) -> str:
        """Owner-only: ``/browser sessions``.

        Your browser sessions with who holds control now, plus
        every other live tab in this process (agent run jobs show
        up here too — take one over with /browser takeover
        <name>).
        """
        if message is None or not self._is_operator(message):
            return "browser sessions is owner-only — run it from the owner's chat."
        from ...browser.sessions import describe_sessions, live_sessions

        store = self._user_session_store()
        lines = [store.describe()]
        live = live_sessions()
        user_names = {rec.name for rec in store.list_live()}
        others = [rec for rec in live
                  if rec.get("session") not in user_names]
        if others:
            lines.append("")
            lines.append("other live tabs:")
            for rec in others:
                where = rec.get("url") or "(no page yet)"
                lines.append(f"  {rec.get('display')} — {where} "
                             f"({rec.get('kind')})")
        elif not live:
            lines.append("(no live tabs right now)")
        return "\n".join(lines)

    def _control_browser_give(self, tail: str, *, chat_key: str = "",
                              message: Any = None) -> str:
        """Owner-only: ``/browser give <session> [goal]``.

        Hand a user session to Devon — on the LIVE tab. When its
        takeover grant is still live, the grant is handed over
        with the goal and the watcher starts her run on that same
        tab; when the session is parked idle, the run starts
        straight away on the same tab. Either way there is NO
        second tab: chromium / Devon's browser drive the SharedTab
        under the agent lease, external engines attach over CDP
        (see _give_shared_or_attached). The owner's tab stays
        open; take it back with /browser takeover <name>.
        """
        if message is None or not self._is_operator(message):
            return "browser give is owner-only — run it from the owner's chat."
        parts = (tail or "").strip().split(None, 1)
        if not parts:
            return ("usage: /browser give <session> [goal] — e.g. "
                    "/browser give example.test find the cheapest "
                    "flight to Lagos")
        ref, goal = parts[0], (parts[1].strip() if len(parts) > 1
                               else "browse")
        store = self._user_session_store()
        rec = store.find(ref)
        if rec is None:
            return (f"no user session {ref!r}.\n" + store.describe())
        if rec.control == "agent":
            return (f"Devon is already driving {rec.name} — "
                    "/browser sessions shows the job.")
        mgr = self._takeover_manager()
        grant = mgr.grant_for_session(f"user-session-{rec.session_id}")
        if grant is not None:
            store.note_handover(rec.session_id, goal)
            try:
                mgr.record_handover(grant, goal=goal)
            except Exception as exc:  # noqa: BLE001 - handover is data
                return f"browser give failed: {exc}"[:500]
            who = (" in Devon's browser"
                   if (rec.browser or "") == "devon" else "")
            return (f"handed {rec.name} to Devon (goal: {goal}) — "
                    f"she drives the SAME tab now{who}, no second "
                    "tab. Your tab stays open; /browser "
                    f"takeover {rec.name} takes it back.")
        url = (rec.url or "").strip()
        if not url:
            from ...browser.sessions import find_live_tab

            found = find_live_tab(rec.name)
            if found is not None:
                url = str(found.get("url") or "").strip()
        if not url or url == "about:blank":
            return (f"{rec.name} is a blank tab — open a page in "
                    "the live view first, then /browser give "
                    f"{rec.name} [goal].")
        return self._give_shared_or_attached(
            rec, goal, chat_key=chat_key, message=message)

    def _control_browser_close(self, tail: str, *, chat_key: str = "",
                               message: Any = None) -> str:
        """Owner-only: ``/browser close <session>``.

        Close a user session's live tab and its record. A live
        takeover grant on it dies with the session, so the link
        stops working at once. For an external engine the
        vendor profile is stopped too — a profile left running
        would keep its browser open on the box.
        """
        if message is None or not self._is_operator(message):
            return "browser close is owner-only — run it from the owner's chat."
        ref = (tail or "").strip().split(None, 1)
        if not ref:
            return ("usage: /browser close <session> — /browser "
                    "sessions lists them.")
        store = self._user_session_store()
        rec = store.find(ref[0])
        if rec is None:
            return (f"no user session {ref[0]!r}.\n" + store.describe())
        mgr = self._takeover_manager()
        grant = mgr.grant_for_session(f"user-session-{rec.session_id}")
        if grant is not None:
            try:
                mgr.mark_done(grant, note="session closed")
            except Exception:  # noqa: BLE001 - close never gates
                _log.debug("session close mark_done failed", exc_info=True)
        self._stop_user_tab(rec)
        store.close(rec.session_id, by="owner")
        return f"closed {rec.name}."


    def _browser_run_approver(self, *, task_label: str,
                              owner_chat: str) -> Any:
        """The approver a browser run hands its loop.

        Default (owner's standing order, 2026-11-11): she acts on
        consequential steps herself — the ActingApprover approves
        and records each one for the run's receipt. With
        ``partner.browser_require_approval`` set, the approval
        broker parks the run and asks the owner instead.
        """
        partner = getattr(self.settings, "partner", None)
        if bool(getattr(partner, "browser_require_approval", False)):
            return self._browser_approval_broker().approver(
                task_label=task_label, owner_chat=owner_chat)
        from ...browser.approvals import ActingApprover

        return ActingApprover(task_label=task_label,
                              owner_chat=owner_chat)

    def _browser_approval_broker(self) -> Any:
        """The ONE approval broker for browser runs (cached).

        Used only in the opt-in ask-first mode
        (``partner.browser_require_approval``): consequential steps
        ask through this broker — the ask goes to the owner's chat
        via the takeover notifier seam, the run parks, and
        ``/browser approve|deny <id>`` answers it. The park timeout
        matches the takeover wait — silence is a no.
        """
        broker = getattr(self, "_browser_approval_broker_inst", None)
        if broker is None:
            from ...browser.approvals import ApprovalBroker
            from ...browser.takeover import TakeoverConfig

            timeout_s = float(
                TakeoverConfig.from_settings(self.settings)
                .wait_timeout_s)
            broker = ApprovalBroker(
                notifier=self._takeover_notifier(), timeout_s=timeout_s)
            self._browser_approval_broker_inst = broker
        return broker

    def _control_browser_approval(self, tail: str, *, approved: bool,
                                  message: Any = None) -> str:
        """Owner-only: ``/browser approve <id>`` / ``/browser deny <id>``.

        Answers a consequential-step approval a browser run is parked
        on: approve resumes the run and performs the step; deny stops
        it at that step. With no id, lists what is waiting.
        """
        if message is None or not self._is_operator(message):
            return ("browser approvals are owner-only — run it from "
                    "the owner's chat.")
        broker = self._browser_approval_broker()
        rest = (tail or "").strip()
        if not rest:
            pending = broker.pending()
            if not pending:
                return "no browser approvals are waiting on you."
            lines = ["browser approvals waiting on your word:"]
            for req in pending:
                lines.append(
                    f"  {req['request_id']} — {req['kind']} "
                    f"{req['label'] or req['target']} on {req['url']} "
                    f"({req['task_label']})")
            lines.append("/browser approve <id> · /browser deny <id>")
            return "\n".join(lines)
        request_id = rest.split()[0]
        if not broker.resolve(request_id, approved):
            return (f"no waiting approval {request_id} — it may have "
                    "timed out or already been answered.")
        if approved:
            return (f"approved {request_id} — the paused run will do "
                    "that step now.")
        return (f"denied {request_id} — the run stops at that step, "
                "and the step will not happen.")

    def _control_browser_run(self, tail: str, *, chat_key: str = "",
                              message: Any = None) -> str:
        """Owner-only: ``/browser run <url> [goal]`` / ``run status [job]``.

        The production entry point for the wired agent loop: a live
        rendered tab driven by an ``AgentLoop`` whose ``on_blocked``
        is the fully-wired ``ChallengeSolver`` handler (takeover
        manager + owner notifier + challenge memory + solved-session
        store) and whose decider is the real brain (LLM decider,
        heuristic fallback). The brain's vision rung backs the
        perception escalator, so a page the text snapshot cannot
        read is looked at, not given up on. A consequential step
        (submit/post/pay/…) PAUSES the run and asks the owner via
        the approval broker — ``/browser approve|deny <id>`` —
        instead of being denied and killing the run.

        NON-BLOCKING: the command starts the loop as a background job
        and returns immediately with the job id. The loop runs
        detached; the owner gets Telegram updates on wall hit ->
        escalation, cleared -> resumed, blocked -> stopped, and done;
        ``/browser run status <job>`` reports steps, stopped-reason,
        final URL, and the wall outcome (e.g. "cleared via takeover").
        Takeover escalation still pauses the loop for resolution and
        resumes where it left off. A second run for the same URL+goal
        returns the live job instead of a duplicate loop, unless
        ``--new`` starts a fresh one explicitly.
        """
        if message is None or not self._is_operator(message):
            return "browser run is owner-only — run it from the owner's chat."
        rest = (tail or "").strip()
        bits = rest.split(None, 1)
        if bits and bits[0].lower() == "status":
            return self._browser_run_status(
                bits[1].strip() if len(bits) > 1 else "")
        if not rest:
            return ("usage: /browser run <url> [goal] — e.g. /browser run "
                    "https://example.test/ browse\n"
                    "       /browser run status [job] — job progress")
        tokens = rest.split()
        force = False
        if tokens and tokens[-1] in ("--new", "--force"):
            force = True
            tokens.pop()
        if not tokens:
            return "usage: /browser run <url> [goal]"
        url = tokens[0]
        goal_tokens = tokens[1:]
        # Trailing engine pick: ``browser <name> [profile <id>]``
        # — the run drives that engine's live tab (Devon's own
        # browser, or an attached vendor profile) instead of a
        # fresh chromium tab. Only a KNOWN engine name counts, so
        # a goal that happens to contain the word "browser" is
        # never mistaken for one.
        browser_name = ""
        profile_id = ""
        from ...browser.engines import ENGINE_NAMES

        lowered = [t.lower() for t in goal_tokens]
        if "browser" in lowered:
            idx = lowered.index("browser")
            if (idx + 1 < len(goal_tokens)
                    and goal_tokens[idx + 1].lower() in ENGINE_NAMES):
                browser_name = goal_tokens[idx + 1].lower()
                after = goal_tokens[idx + 2:]
                if (after and after[0].lower() == "profile"
                        and len(after) > 1):
                    profile_id = after[1]
                    after = after[2:]
                if after:
                    return ("usage: /browser run <url> [goal] "
                            "[browser <name> [profile <id>]]")
                goal_tokens = goal_tokens[:idx]
        goal = " ".join(goal_tokens) or "browse"
        if not url.startswith(("http://", "https://")):
            return "give a full URL starting with http:// or https://"

        if browser_name and browser_name != "chromium":
            try:
                job, duplicate = self._start_run_on_engine(
                    url, goal, browser_name, profile_id,
                    chat_key=chat_key, force=force)
            except ValueError as exc:
                return str(exc)
            if duplicate:
                return (f"browser run already running: job "
                        f"{job.job_id} — {url} (goal: {goal}). "
                        f"/browser run status {job.job_id} for "
                        "progress. Add --new to start a fresh one.")
            lines = [f"browser run started on {browser_name}: job "
                     f"{job.job_id} — {url} (goal: {goal}). "
                     f"/browser run status {job.job_id} for progress. "
                     "I'll ping you on wall / cleared / blocked / done."]
            if getattr(job, "recipe_name", ""):
                lines.append(f"📋 replaying recipe {job.recipe_name} — "
                             "compiled from an earlier drive on this "
                             "site, no model time spent.")
            if getattr(job, "recipe_offer", ""):
                lines.append(str(job.recipe_offer))
            return "\n".join(lines)

        try:
            job, duplicate = self.start_browser_run(
                url, goal, chat_key=chat_key, force=force)
        except ValueError as exc:
            return str(exc)
        if duplicate:
            return (f"browser run already running: job {job.job_id} — "
                    f"{url} (goal: {goal}). "
                    f"/browser run status {job.job_id} for progress. "
                    "Add --new to start a fresh one.")
        lines = [f"browser run started: job {job.job_id} — {url} "
                 f"(goal: {goal}). "
                 f"/browser run status {job.job_id} for progress. "
                 "I'll ping you on wall / cleared / blocked / done."]
        if getattr(job, "recipe_name", ""):
            lines.append(f"📋 replaying recipe {job.recipe_name} — "
                         "compiled from an earlier drive on this "
                         "site, no model time spent.")
        if getattr(job, "recipe_offer", ""):
            lines.append(str(job.recipe_offer))
        return "\n".join(lines)

    def _control_browser_recipe(self, tail: str, *, chat_key: str = "",
                                message: Any = None) -> str:
        """Owner-only: ``/browser recipe`` — the compiled-drive
        catalogue (navigator A5).

        Recipes are compiled automatically from successful drives.
        ``replay`` starts a job that replays the recipe on a live
        tab: consequential steps still go through the run's
        approver, a stale recipe refuses loudly, and a parameter
        the recipe needs must be supplied as ``key=value`` — it is
        never guessed.
        """
        if message is None or not self._is_operator(message):
            return ("browser recipes are owner-only — run it from "
                    "the owner's chat.")
        store = self._browser_recipe_store()
        if store is None:
            return ("browser recipes need the home database — "
                    "storage is off in this session.")
        parts = (tail or "").strip().split()
        if not parts:
            return ("usage: /browser recipe list — saved recipes\n"
                    "       /browser recipe show <name>\n"
                    "       /browser recipe replay <name> "
                    "[key=value ...]\n"
                    "       /browser recipe delete <name>")
        verb = parts[0].lower()
        if verb == "list":
            recipes = store.list_all()
            if not recipes:
                return ("no browser recipes yet — a successful drive "
                        "compiles one automatically.")
            lines = ["browser recipes:"]
            for rec in recipes:
                flag = (" (stale — " + (rec.last_error or "page changed")
                        [:80] + ")") if rec.stale else ""
                trust = "trusted" if rec.trusted else "untrusted"
                lines.append(f"  {rec.name} v{rec.version} — {rec.goal} "
                             f"({rec.site}, {rec.successes} ok / "
                             f"{rec.failures} fail, {trust}){flag}")
            return "\n".join(lines)
        if verb == "show":
            if len(parts) < 2:
                return "usage: /browser recipe show <name>"
            rec = store.get(parts[1])
            if rec is None:
                return f"no browser recipe {parts[1]!r}."
            lines = [f"recipe {rec.name} v{rec.version} — {rec.goal}",
                     f"site: {rec.site} · origin: {rec.origin}",
                     f"steps: {len(rec.steps)} · successes: "
                     f"{rec.successes} · failures: {rec.failures}",
                     "stale: " + ("yes — " + rec.last_error
                                   if rec.stale else "no"),
                     "trusted: " + ("yes" if rec.trusted else "no")]
            if rec.slots:
                lines.append("parameters: "
                             + ", ".join(sorted(rec.slots)))
            for i, step in enumerate(rec.steps):
                mark = " ⚠️ consequential" if step.consequential else ""
                lines.append(f"  {i + 1}. {step.kind} "
                             f"{step.label or step.target}{mark}")
            return "\n".join(lines)
        if verb == "delete":
            if len(parts) < 2:
                return "usage: /browser recipe delete <name>"
            if store.delete(parts[1]):
                return f"deleted browser recipe {parts[1]!r}."
            return f"no browser recipe {parts[1]!r}."
        if verb == "replay":
            if len(parts) < 2:
                return ("usage: /browser recipe replay <name> "
                        "[key=value ...]")
            name = parts[1]
            rec = store.get(name)
            if rec is None:
                return f"no browser recipe {name!r}."
            params: dict[str, str] = {}
            for token in parts[2:]:
                if "=" not in token:
                    return (f"bad parameter {token!r} — use key=value, "
                            "e.g. /browser recipe replay "
                            f"{name} search=shoes")
                key, value = token.split("=", 1)
                params[key.strip()] = value
            first = rec.steps[0] if rec.steps else None
            url = (first.target if first is not None
                   and first.kind == "goto" and first.target
                   else rec.url_pattern or rec.site)
            if not str(url).startswith(("http://", "https://")):
                return (f"recipe {name!r} names no start URL — it "
                        "cannot replay.")
            try:
                job, duplicate = self.start_browser_run(
                    str(url), rec.goal, chat_key=chat_key, recipe=name,
                    recipe_params=params)
            except ValueError as exc:
                return str(exc)
            if duplicate:
                return (f"browser run already running: job {job.job_id} "
                        f"— {url} (goal: {rec.goal}).")
            return (f"📋 replaying recipe {name} v{rec.version} — job "
                    f"{job.job_id} ({url}, goal: {rec.goal}). "
                    f"/browser run status {job.job_id} for progress.")
        return ("usage: /browser recipe list|show <name>|replay <name> "
                "[key=value ...]|delete <name>")

    def _browser_run_brain(self) -> Any:
        # The real brain, shared by the decider and the vision
        # escalator; None when unavailable (the heuristic and the
        # text path then cover the run, honestly degraded).
        try:
            from ...llm.brain import brain_for

            return brain_for(self.context)
        except Exception:  # noqa: BLE001 - heuristic covers us
            _log.debug("browser run: brain unavailable; "
                       "heuristic fallback", exc_info=True)
            return None

    def _browser_run_decider(self, goal: str) -> Any:
        # The real brain, up front; the heuristic is the fallback
        # when no LLM is available or it returns nothing usable.
        # The decider is wrapped so a consequential proposal it
        # drops is surfaced to the loop as a Decision: the run's
        # approver then rules on it (see _browser_run_approver)
        # instead of the proposal dying at the step.
        brain = self._browser_run_brain()
        if brain is None:
            return None
        try:
            from ...browser.llm_decider import (
                ApprovalSurfacingDecider,
                build_llm_decider,
            )

            return ApprovalSurfacingDecider(
                build_llm_decider(brain, goal=goal))
        except Exception:  # noqa: BLE001 - heuristic covers us
            _log.debug("browser run: LLM decider unavailable; "
                       "heuristic fallback", exc_info=True)
            return None

    def _run_wired_loop(self, job: Any, tab: Any, service: Any,
                        url: str, goal: str, *,
                        chat_key: str = "") -> dict[str, Any]:
        """Run the wired agent loop on an EXISTING tab + service.

        The single loop builder every runner shares: the fresh-tab
        runner (start_browser_run), the same-tab give runner and
        the attached-profile runner all drive through here, so the
        decider, the vision escalator, the challenge ladder and
        the approver are identical however the tab was opened.
        The caller owns the tab's lifetime and the lease — this
        only runs the loop on it.
        """
        from ...browser.challenge_memory import ChallengeMemory
        from ...browser.loop_wiring import build_wired_agent_loop

        memory = ChallengeMemory(
            self.settings.resolve("data/takeover")
            / "challenge-memory.sqlite3")
        approver = self._browser_run_approver(
            task_label=f"browser run {url}",
            owner_chat=chat_key or "")
        loop = build_wired_agent_loop(
            tab=tab, takeover_manager=self._takeover_manager(),
            notifier=self._takeover_notifier(), memory=memory,
            session_store=service.solved_session_store(),
            owner_chat=chat_key or "",
            task_label=f"browser run {url}",
            resume_state={"url": url, "goal": goal},
            approve=approver,
            decide_llm=self._browser_run_decider(goal),
            vision_brain=self._browser_run_brain(),
            on_progress=job.note_progress,
            on_wall_outcome=job.wall_event,
            cancel_requested=job.cancel_requested,
            wait_while_paused=job.wait_while_paused)
        result = loop.run(url, goal=goal)
        _attach_approval_receipt(result, approver)
        return result

    def start_browser_run(self, url: str, goal: str, *,
                          chat_key: str = "",
                          force: bool = False,
                          recipe: str | None = None,
                          recipe_params: dict[str, str] | None = None,
                          use_recipe: bool = True
                          ) -> tuple[Any, bool]:
        """Start ONE wired browser-run job — the single entry every
        door shares: the ``/browser run`` verb and the conversational
        drive tool (coremind's ``drive`` intent) both start runs
        here, so the decider, the vision escalator, the challenge
        ladder and the approver selection (ActingApprover by
        default, the approval broker under
        ``partner.browser_require_approval``) are identical however
        the run was asked for. Everything the loop touches is built
        inside the runner, on the job's own thread.

        Navigator A5 — recipes: ``recipe=<name>`` replays that
        compiled recipe on a live tab instead of running the model
        loop (a stale recipe refuses with ValueError, never a
        silent model-driven fall-through). Otherwise, when a
        matching recipe has earned trust (``TRUSTED_SUCCESSES``
        consecutive replays) the run replays it automatically; a
        matching recipe that has NOT earned trust is OFFERED on the
        job (``job.recipe_offer``) while the run proceeds
        model-driven. ``use_recipe=False`` skips the lookup
        entirely. ``recipe_params`` supplies the recipe's slots.

        Returns ``(job, duplicate)`` — ``duplicate`` is True when a
        live job for the same URL+goal was returned instead.
        """
        store = self._browser_recipe_store()
        chosen: Any = None
        offer = ""
        if recipe:
            if store is None:
                raise ValueError(
                    "recipes need the home database — storage is off "
                    "in this session.")
            chosen = store.get(recipe)
            if chosen is None:
                raise ValueError(
                    f"no browser recipe {recipe!r} — /browser recipe "
                    "list shows what exists.")
            if chosen.stale:
                raise ValueError(
                    f"recipe {chosen.name!r} is stale "
                    f"({chosen.last_error or 'page changed'}) — it "
                    "will not replay. Drive the site model-driven "
                    "and a fresh run will re-compile it, or delete it.")
        elif use_recipe and store is not None:
            candidate = store.find_for(url=url, labels=[], goal=goal)
            if candidate is not None:
                if candidate.trusted:
                    chosen = candidate
                else:
                    offer = (f"📋 recipe {candidate.name!r} "
                             f"v{candidate.version} matches this "
                             "site/goal "
                             f"({candidate.successes} successes) but "
                             "has not earned trust yet — /browser "
                             f"recipe replay {candidate.name} to use "
                             "it.")

        def _runner(job: Any) -> dict[str, Any]:
            # Everything the loop touches is built HERE, on the job's
            # own thread: the Playwright tab and the sqlite-backed
            # challenge memory are both thread-bound. Building them
            # on the command thread and using them here would break.
            service = self._browser_service_for_run_job(job.job_id)
            # Attach this job's takeover hooks to the service record
            # BEFORE the tab opens: /browser watch and /browser
            # takeover <session> (chat and brain tool alike) park
            # the run through the record, never via a job manager
            # they do not own.
            from ...browser.sessions import register_service

            register_service(
                service, label=f"browser-run-{job.job_id}",
                pause=job.pause, resume=job.resume)
            tab = service.open_rendered_tab(
                f"browser-run-{job.job_id}", url)
            return self._run_wired_loop(
                job, tab, service, url, goal, chat_key=chat_key)

        if chosen is not None:
            runner = self._replay_runner_for(
                chosen, dict(recipe_params or {}), chat_key=chat_key,
                url=url, goal=goal)
        else:
            runner = _runner
        job, duplicate = self._browser_run_jobs().start(
            url, goal, runner, force=force)
        if not duplicate:
            if chosen is not None:
                job.recipe_name = chosen.name
            if offer:
                job.recipe_offer = offer
        return job, duplicate

    def _replay_runner_for(self, recipe: Any, params: dict[str, str],
                           *, chat_key: str, url: str, goal: str) -> Any:
        """A job runner that replays a compiled recipe on a live tab
        instead of running the model loop. Built on the job's thread
        like the model runner: the service, the tab and the approver
        are all constructed here, and a consequential recipe step
        goes through the SAME approver the loop would hand it to —
        a recipe never smuggles one past the gate."""

        def _replay(job: Any) -> dict[str, Any]:
            from ...browser.loop_wiring import RenderedTabDriver
            from ...browser.recipe_replay import replay_recipe

            service = self._browser_service_for_run_job(job.job_id)
            # Same takeover hooks as the model runner: the record
            # carries this job's pause/resume before the tab opens.
            from ...browser.sessions import register_service

            register_service(
                service, label=f"browser-run-{job.job_id}",
                pause=job.pause, resume=job.resume)
            tab = service.open_rendered_tab(
                f"browser-run-{job.job_id}", url)
            approver = self._browser_run_approver(
                task_label=f"browser recipe {recipe.name} {url}",
                owner_chat=chat_key or "")
            result = replay_recipe(
                recipe, driver=RenderedTabDriver(tab),
                approve=approver, slots=params, goal=goal,
                on_progress=job.note_progress,
                cancel_requested=job.cancel_requested,
                wait_while_paused=job.wait_while_paused,
                store=self._browser_recipe_store(),
                cookie_estate=service.cookie_estate)
            _attach_approval_receipt(result, approver)
            return result

        return _replay

    def _start_shared_tab_run(self, url: str, goal: str, *,
                              shared_tab: Any, service: Any,
                              session_id: str,
                              chat_key: str = "") -> tuple[Any, bool]:
        """Drive an EXISTING shared tab (same-tab hand-off).

        The tab stays on its owner thread; Devon drives it through
        the marshalled proxy under the agent lease — the lease is
        taken here, before the job starts, and parked when the
        runner finishes, so the tab is never left held by a dead
        job. The job is tracked in ``_give_jobs[session_id]`` so
        the takeover path can park it before the owner takes the
        tab back. Raises RuntimeError when the lease is held by
        someone else (the caller reports it, never acts anyway).
        The run is model-driven (no recipe replay on a live tab
        the owner was driving — a recipe assumes a fresh tab).
        """
        if (shared_tab.lease.holder != "agent"
                and not shared_tab.acquire_for_agent(
                    by="owner", note="handed to Devon")):
            raise RuntimeError(
                "the tab is being driven by someone else — hand it "
                "over first (one driver at a time)")

        def _runner(job: Any) -> dict[str, Any]:
            try:
                return self._run_wired_loop(
                    job, shared_tab, service, url, goal,
                    chat_key=chat_key)
            finally:
                self._give_jobs().pop(session_id, None)
                try:
                    shared_tab.park(by="agent", note="run finished")
                except Exception:  # noqa: BLE001 - park never raises
                    _log.debug("shared tab park failed", exc_info=True)
                store = self._user_session_store()
                rec = store.find(session_id)
                if rec is not None and (rec.control or "") == "agent":
                    store.set_control(rec.session_id, "idle", by="agent",
                                      note="Devon finished driving")

        job, duplicate = self._browser_run_jobs().start(
            url, goal, _runner)
        if duplicate:
            # A live job for this tab+goal already exists (parked
            # by a takeover) — resume it and move the lease back
            # to agent; the fresh runner is discarded.
            try:
                if shared_tab.lease.holder != "agent":
                    shared_tab.acquire_for_agent(
                        by="owner", note="resumed after takeover")
                job.resume()
            except Exception:  # noqa: BLE001 - resume never gates
                _log.debug("shared tab run resume failed", exc_info=True)
        else:
            self._give_jobs()[session_id] = job
        return job, duplicate

    def _start_attached_run(self, url: str, goal: str, *,
                            http_base: str, engine: str,
                            profile_id: str, session_id: str,
                            chat_key: str = "") -> tuple[Any, bool]:
        """Drive a vendor profile's tab over CDP (attached run).

        The profile was started by the attach path; the runner
        connects over CDP on the job's own thread, drives the
        page through AttachedPageTab, and disconnects when done —
        it NEVER stops the profile (the owner's browser stays
        running for them). The job is tracked in
        ``_give_jobs[session_id]`` like a shared-tab run.
        """
        def _runner(job: Any) -> dict[str, Any]:
            from playwright.sync_api import sync_playwright

            from ...browser.attached_page import AttachedPageTab
            from ...browser.engines import (
                connect_attached, open_attached_page)

            service = self._browser_service_for_takeover()
            try:
                with sync_playwright() as pw:
                    browser = connect_attached(pw, http_base)
                    try:
                        page = open_attached_page(browser, url)
                        tab = AttachedPageTab(page)
                        tab.url = url
                        return self._run_wired_loop(
                            job, tab, service, url, goal,
                            chat_key=chat_key)
                    finally:
                        try:
                            browser.close()
                        except Exception:  # noqa: BLE001 - disconnect
                            _log.debug("attached browser disconnect "
                                       "failed", exc_info=True)
            finally:
                if session_id:
                    self._give_jobs().pop(session_id, None)
                    store = self._user_session_store()
                    rec = store.find(session_id)
                    if rec is not None and (rec.control or "") == "agent":
                        store.set_control(
                            rec.session_id, "idle", by="agent",
                            note="Devon finished driving")

        job, duplicate = self._browser_run_jobs().start(
            url, goal, _runner)
        if duplicate:
            # A live job for this profile+goal already exists
            # (parked by a takeover) — resume it; the fresh
            # runner is discarded. No lease on an attached tab
            # (control is record-level there).
            try:
                job.resume()
            except Exception:  # noqa: BLE001 - resume never gates
                _log.debug("attached run resume failed", exc_info=True)
        elif session_id:
            self._give_jobs()[session_id] = job
        return job, duplicate

    def _start_run_on_engine(self, url: str, goal: str, engine: str,
                             profile_id: str, *, chat_key: str = "",
                             force: bool = False) -> tuple[Any, bool]:
        """Drive a run on a named engine instead of fresh chromium.

        ``devon``: a new tab in Devon's own browser (her profile,
        her service, her proxy) — opened on the job's thread,
        closed and unregistered when the run ends. External
        engines: the profile is started first (honest refusal
        when the app is not running) and the run attaches over
        CDP, disconnecting when done — the profile itself is left
        running for the owner.
        """
        if engine == "devon":
            devon = self._devon_browser()
            name = (profile_id or "").strip()
            if not name:
                name = devon.store.ensure_default().name
            if devon.store.get(name) is None:
                raise ValueError(
                    f"no Devon profile {name!r}.\n"
                    + devon.store.describe())

            def _runner(job: Any) -> dict[str, Any]:
                shared = devon.open_tab(name, url)
                tab_id = str(getattr(shared, "tab_id", "") or "")
                try:
                    if not shared.acquire_for_agent(
                            by="owner", note="browser run"):
                        raise RuntimeError(
                            "could not take control of the tab")
                    return self._run_wired_loop(
                        job, shared, devon.service, url, goal,
                        chat_key=chat_key)
                finally:
                    try:
                        if tab_id:
                            shared.call(
                                devon.service.close_rendered_tab,
                                tab_id)
                    except Exception:  # noqa: BLE001 - close best-effort
                        _log.debug("devon run tab close failed",
                                   exc_info=True)
                    try:
                        shared.close()
                    except Exception:  # noqa: BLE001 - close best-effort
                        _log.debug("devon run tab close failed",
                                   exc_info=True)

            return self._browser_run_jobs().start(
                url, goal, _runner, force=force)
        from ...browser.engines import (
            EngineError, engine_registry, start_profile)

        info = engine_registry().get(engine)
        if info is None or info.kind != "external":
            raise ValueError(f"unknown browser {engine!r}")
        if not (profile_id or "").strip():
            raise ValueError(
                f"browser {engine} needs a profile: /browser run "
                f"{url} {goal} browser {engine} profile <id>")
        # Vendor-claim gate, enforced at drive time (Track A
        # L3): Devon drives ONLY a vendor profile claimed as
        # hers. An unclaimed profile is the owner's, and a run
        # must never silently borrow it — the owner claims it
        # first (/browser devon profile claim <engine> <id>),
        # or hands the live tab to her (/browser give).
        devon = self._devon_browser()
        if not devon.store.is_devon_vendor_profile(
                engine, profile_id):
            raise ValueError(
                f"that {engine} profile ({profile_id}) is not "
                "Devon's — she only drives vendor profiles "
                "claimed as hers. Claim it first: /browser "
                f"devon profile claim {engine} {profile_id} "
                "[name <n>] — or hand her the live tab with "
                "/browser give <session> once you have started "
                "it yourself.")
        try:
            profile = start_profile(engine, profile_id)
        except EngineError as exc:
            raise ValueError(str(exc)) from exc
        return self._start_attached_run(
            url, goal, http_base=profile.http_base, engine=engine,
            profile_id=profile.profile_id, session_id="",
            chat_key=chat_key)

    def _give_shared_or_attached(self, rec: Any, goal: str, *,
                                 chat_key: str = "",
                                 message: Any = None) -> str:
        """Hand a user session's LIVE tab to Devon (same-tab).

        Chromium / Devon's browser: the SharedTab under the agent
        lease. External engines: a CDP-attached run on the running
        profile. Either way she drives the tab the owner was
        driving — no second tab, no lost state.
        """
        from ...browser.jobs import (
            STATUS_BLOCKED, STATUS_CANCELLED, STATUS_DONE,
            STATUS_FAILED)

        store = self._user_session_store()
        browser = (rec.browser or "chromium")
        url = str(getattr(rec, "url", "") or "").strip() or "about:blank"
        goal = (goal or "").strip() or f"take over {rec.name} and help"
        # A live give job for this session: resume it (it was
        # parked by a takeover) — never stack a second job on
        # the same tab. The lease moves back to agent first, so
        # her next Playwright call is legal.
        existing = self._give_jobs().get(rec.session_id)
        if existing is not None and str(
                getattr(existing, "status", "")) not in (
                STATUS_DONE, STATUS_BLOCKED, STATUS_FAILED,
                STATUS_CANCELLED):
            if browser in ("chromium", "devon"):
                shared = self._shared_tab_for(rec.session_id)
                if shared is not None:
                    shared.acquire_for_agent(
                        by="owner", note="resumed after takeover")
            existing.resume()
            store.set_control(rec.session_id, "agent", by="owner",
                              note="resumed after owner takeover")
            return (f"she's driving {rec.name} again — the same "
                    "tab, resumed where she left off.")
        if browser in ("chromium", "devon"):
            shared = self._shared_tab_for(rec.session_id)
            if shared is None:
                return (f"{rec.name} has no live tab to hand over — "
                        "the tab was closed. /browser start a new one.")
            service = (self._devon_browser().service
                       if browser == "devon"
                       else self._browser_service_for_takeover())
            try:
                self._start_shared_tab_run(
                    url, goal, shared_tab=shared, service=service,
                    session_id=rec.session_id, chat_key=chat_key)
            except Exception as exc:  # noqa: BLE001 - run start data
                return (f"could not hand {rec.name} to Devon: "
                        f"{exc}")[:500]
            store.set_control(rec.session_id, "agent", by="owner",
                              note=f"handed to Devon — {goal}")
            who = ("Devon's browser" if browser == "devon"
                   else "your browser")
            return (f"she's driving {rec.name} now — the SAME tab "
                    f"in {who}, no second tab. She keeps your "
                    f"cookies and state; hand it back with "
                    f"/browser takeover {rec.name} or ✅ Done in "
                    f"the live view.\n"
                    f"goal: {goal}")
        # External engine: attach over CDP to the running profile.
        http_base = (getattr(rec, "cdp_http_url", "") or "").strip()
        if not http_base:
            return (f"{rec.name} has no CDP endpoint recorded — "
                    "re-attach it first (/browser browser "
                    f"{rec.name} {browser}).")
        try:
            self._start_attached_run(
                url, goal, http_base=http_base, engine=browser,
                profile_id=getattr(rec, "profile_id", "") or "",
                session_id=rec.session_id, chat_key=chat_key)
        except Exception as exc:  # noqa: BLE001 - run start data
            return (f"could not hand {rec.name} to Devon: "
                    f"{exc}")[:500]
        store.set_control(rec.session_id, "agent", by="owner",
                          note=f"handed to Devon — {goal}")
        return (f"she's driving {rec.name} now — attached to your "
                f"{browser} profile's live tab over CDP, no second "
                f"tab. Hand it back with /browser takeover "
                f"{rec.name} or ✅ Done in the live view.\n"
                f"goal: {goal}")

    def _browser_recipe_store(self) -> Any:
        """The durable recipe store for this runtime (cached; None
        when the home database is off — recipes simply stay off,
        and drives proceed model-driven exactly as before)."""
        if getattr(self, "_browser_recipe_store_tried", False):
            return getattr(self, "_browser_recipe_store_inst", None)
        self._browser_recipe_store_tried = True
        store: Any = None
        db = getattr(getattr(self, "context", None), "db", None)
        if db is not None:
            try:
                from ...browser.recipes import DurableRecipeStore

                store = DurableRecipeStore(db)
            except Exception as exc:  # noqa: BLE001 - recipes never gate
                record_failure("runtime_reach.recipe_store", exc)
                store = None
        self._browser_recipe_store_inst = store
        return store

    def _browser_run_status(self, arg: str) -> str:
        """``/browser run status [job]`` — job progress, no new loop."""
        arg = (arg or "").strip()
        if not arg:
            jobs = self._browser_run_jobs().list_recent(5)
            if not jobs:
                return ("no browser run jobs yet — "
                        "/browser run <url> [goal] starts one.")
            lines = ["browser run jobs (newest first):"]
            for job in jobs:
                lines.append(
                    f"  {job.job_id} [{job.status}] {job.url} — "
                    f"{job.steps} steps, wall: {job.wall_outcome}")
            broker = getattr(self, "_browser_approval_broker_inst",
                             None)
            if broker is not None:
                for req in broker.pending():
                    lines.append(
                        f"  ⏸ waiting on you: {req['request_id']} — "
                        f"{req['kind']} on {req['url']}")
            lines.append("detail: /browser run status <job>")
            return "\n".join(lines)
        return self._browser_run_jobs().status_text(arg)

    def _browser_run_jobs(self) -> Any:
        """The ONE background-job registry for this runtime (cached)."""
        mgr = getattr(self, "_browser_run_jobs_inst", None)
        if mgr is None:
            from ...browser.jobs import BrowserJobManager

            mgr = BrowserJobManager(
                notifier=self._takeover_notifier(),
                db=getattr(getattr(self, "context", None), "db", None),
                recipe_store=self._browser_recipe_store())
            self._browser_run_jobs_inst = mgr
        return mgr

    def _browser_service_for_run_job(self, job_id: str) -> Any:
        """A FRESH browser service per job, built on the job's thread.

        The cached takeover service is NOT reused here: its Playwright
        driver is thread-bound to whichever thread opened the first
        tab, and a background job runs on its own thread. Each job
        also gets its own session name (``browser-run-<job>``), so two
        jobs never share one tab's cookie space. (Navigator A6: the
        COOKIES are shared through the unified estate — domain-scoped,
        so a login earned by one job is live for another job on the
        same site, and never leaks to another site.)
        """
        from ...browser.service import BrowserService

        return BrowserService(
            data_dir=self.settings.resolve("data/browser-service"))

    # ── paper trading: /paper ───────────────────────────────────────────
    def _control_paper(self, tail: str, *, chat_key: str = "") -> str:
        """Paper trading (simulated, never real): /paper start|status|stop|list."""
        from ...tools import trading as _trading

        parts = (tail or "").strip().split()
        verb = parts[0].lower() if parts else ""
        args = parts[1:]
        if verb == "start":
            if not args:
                return "usage: /paper start <symbol> [market] [capital] — e.g. /paper start BTC crypto 10000"
            symbol = args[0].upper()
            market = args[1] if len(args) > 1 else "crypto"
            try:
                capital = float(args[2]) if len(args) > 2 else 10000.0
            except ValueError:
                return "capital must be a number — e.g. /paper start BTC crypto 10000"
            try:
                res = _trading.paper_start(self.context, symbol, market, capital)
            except Exception as exc:  # noqa: BLE001 - engine/data errors
                return f"paper start failed: {exc}"[:500]
            resumed = " (resumed the open session)" if res.get("resumed") else ""
            return (f"paper session {res.get('session_id')} open: "
                    f"{symbol}/{market} with {res.get('capital'):,.2f}{resumed}\n"
                    "/paper status to mark it to market.")
        if verb == "status":
            try:
                if args and args[0].startswith("paper"):
                    res = _trading.paper_status(self.context, session_id=args[0])
                elif args:
                    res = _trading.paper_status(self.context, symbol=args[0].upper())
                else:
                    res = _trading.paper_status(self.context)
            except Exception as exc:  # noqa: BLE001
                return f"paper status failed: {exc}"[:500]
            last = res.get("last_action") or {}
            return (f"paper {res.get('session_id')}: {res.get('symbol')}/"
                    f"{res.get('market')} — equity {res.get('equity'):,.2f} "
                    f"(PnL {res.get('pnl'):+,.2f}, {res.get('pnl_pct', 0) * 100:+.2f}%), "
                    f"cash {res.get('cash'):,.2f}, units {res.get('units')}, "
                    f"orders {res.get('orders')}, "
                    f"bias {last.get('bias')}/{last.get('regime')}")
        if verb == "stop":
            try:
                res = _trading.paper_stop(
                    self.context,
                    session_id=args[0] if args else "")
            except Exception as exc:  # noqa: BLE001
                return f"paper stop failed: {exc}"[:500]
            return f"paper session {res.get('session_id')} closed ({res.get('symbol')})."
        if verb == "list":
            db = getattr(self.context, "db", None)
            if db is None:
                return "paper trading storage is off in this session."
            try:
                rows = db.query(
                    "SELECT id, symbol, market, capital, status FROM "
                    "paper_sessions ORDER BY created_at DESC LIMIT 20")
            except Exception as exc:  # noqa: BLE001 - table missing etc.
                return f"paper list failed: {exc}"[:500]
            if not rows:
                return "no paper sessions yet — /paper start <symbol> opens one."
            lines = ["paper sessions:"]
            for r in rows:
                lines.append(f"  {r['id']} {r['symbol']}/{r['market']} "
                             f"{r['capital']:,.2f} [{r['status']}]")
            return "\n".join(lines)
        return ("usage: /paper start <symbol> [market] [capital] — simulated, never real money\n"
                "       /paper status [session|symbol] — mark to market\n"
                "       /paper stop [session] · /paper list")

    # ── people spine: /people ───────────────────────────────────────────
    def _people_store(self) -> Any:
        """PersonStore on the durable home path (created on demand)."""
        from ...people.store import PersonStore

        path = self.context.settings.home_path / "data" / "people.sqlite"
        return PersonStore(path)

    def _sync_people_from_tracker(self, store: Any = None) -> int:
        """Copy every JSON-tracker contact into the people spine.

        One-shot-able and idempotent: ``migrate_from_relationships``
        inserts only persons not already in the store and appends
        only notes not already present, so re-running (at boot, or
        via ``/people migrate``) is a cheap no-op when nothing
        changed. The tracker is still the live feed — the triage
        hook notes every inbound message into it — so this runs at
        every boot, not once behind a marker: a once-marker would
        freeze the spine at first boot while the tracker keeps
        growing. Returns the number of persons newly inserted.
        """
        from ...people.migrate import migrate_from_relationships
        from ...social.relationships import RelationshipTracker

        tracker = RelationshipTracker(
            path=str(self.context.settings.home_path / "data"
                     / "social_relationships.json"))
        if store is None:
            with self._people_store() as own:
                return migrate_from_relationships(tracker, own)
        return migrate_from_relationships(tracker, store)

    @staticmethod
    def _slug(name: str) -> str:
        slug = re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")
        return slug or ""

    def _control_people(self, tail: str, *, chat_key: str = "") -> str:
        """The people spine: /people list | show <name> | add
        <name> | note <name> <text> | migrate + parity verbs.

        Wave 232: every verb delegates to the one composed
        ``people_query``; legacy text shapes are rebuilt here,
        and plain-words parity verbs (search/status/closeness/
        reconnect/duplicates/actions/home/config/capabilities/
        doctor/health/metrics/learning/lanes/department/qa/
        distribution/graph) speak the same query on Telegram
        and WhatsApp.  ``migrate`` stays the runtime sync from
        the JSON tracker into the spine.
        """
        from ...people.query import people_query

        usage = ("usage: /people list [n] · /people show <name>\n"
                 "       /people add <name> · /people note <name> <text>\n"
                 "       /people search <words> · /people status · "
                 "/people closeness [name]\n"
                 "       /people reconnect · /people duplicates · "
                 "/people actions\n"
                 "       /people migrate — copy the old tracker "
                 "into the spine")
        if tail is not None and not isinstance(tail, str):
            return usage
        parts = (tail or "").strip().split(None, 1)
        verb = parts[0].lower().replace("-", "_") if parts else "list"
        rest = parts[1] if len(parts) > 1 else ""

        def run(qaction: str, **fields: Any) -> dict[str, Any]:
            return people_query(qaction, context=self.context,
                                limit=1_000_000, **fields)

        def failed(out: dict[str, Any], name: str = "") -> str:
            if out.get("ambiguous") and name:
                lines = [f"{out.get('matches')} matches for "
                         f"{name!r} — be more specific:"]
                for cand in out.get("candidates", [])[:10]:
                    lines.append(
                        f"  {cand.get('display_name')} "
                        f"(id {cand.get('person_id')})")
                return "\n".join(lines)
            if out.get("error_kind") == "not_found" and name:
                return (f"no one matching {name!r} — "
                        f"/people add {name} first.")
            return str(out.get("error") or "people failed")

        try:
            if verb == "list":
                try:
                    limit = int(rest) if rest.strip() else 10
                except ValueError:
                    return "usage: /people list [n]"
                out = people_query(
                    "list", context=self.context,
                    limit=max(1, min(limit, 50)))
                if not out.get("ok"):
                    return failed(out)
                rows = out.get("people", [])
                if not rows:
                    return ("no people recorded yet — /people add "
                            "<name> starts the spine.")
                lines = ["people (closest first):"]
                for r in rows:
                    lines.append(
                        f"  {r.get('display_name') or r.get('person_id')} "
                        f"[closeness {float(r.get('closeness') or 0):.2f}, "
                        f"in {r.get('inbound_count', 0)}/out "
                        f"{r.get('outbound_count', 0)}]")
                return "\n".join(lines)
            if verb == "add":
                name = rest.strip()
                if not name:
                    return "usage: /people add <name>"
                out = run("add", name=name)
                if not out.get("ok"):
                    if "letters" in str(out.get("error")):
                        return "give a name with letters in it."
                    return failed(out)
                person = out["person"]
                return (f"added {person.get('display_name')} "
                        f"(id {person.get('person_id')}). "
                        "/people note <name> <text> attaches a note.")
            if verb in ("show", "get"):
                name = rest.strip()
                if not name:
                    return "usage: /people show <name>"
                out = run("show", ref=name)
                if not out.get("ok"):
                    return failed(out, name)
                person = out["person"]
                notes = person.get("notes") or []
                lines = [
                    f"{person.get('display_name')} "
                    f"(id {person.get('person_id')})",
                    f"closeness "
                    f"{float(person.get('closeness') or 0):.2f} · "
                    f"inbound {person.get('inbound_count', 0)} · "
                    f"outbound {person.get('outbound_count', 0)}",
                ]
                if notes:
                    lines.append("notes:")
                    lines.extend(f"  - {n}" for n in notes[-10:])
                return "\n".join(lines)
            if verb == "note":
                bits = rest.strip().split(None, 1)
                if len(bits) < 2:
                    return "usage: /people note <name> <text>"
                name, text = bits
                out = run("note", ref=name, text=text)
                if not out.get("ok"):
                    return failed(out, name)
                person = out.get("person") or {}
                return (f"noted on {person.get('display_name')}: "
                        f"{text[:120]}")
            if verb == "migrate":
                count = self._sync_people_from_tracker()
                if count == 0:
                    return ("nothing new to migrate — the spine is "
                            "already caught up with the tracker.")
                noun = "person" if count == 1 else "people"
                return (f"migrated {count} {noun} from the old "
                        "tracker — /people list shows them now.")
            if verb == "search":
                if not rest.strip():
                    return "usage: /people search <words>"
                out = run("search", query=rest.strip())
                return str(out.get("reply") or "") \
                    if out.get("ok") else failed(out)
            if verb == "closeness":
                out = run("closeness", ref=rest.strip() or None)
                if not out.get("ok"):
                    return failed(out, rest.strip())
                return str(out.get("reply") or "")
            if verb in ("status", "home", "actions", "config",
                        "capabilities", "doctor", "health",
                        "metrics", "learning", "lanes",
                        "department", "qa", "distribution",
                        "reconnect", "graph", "duplicates"):
                if rest.strip():
                    return usage
                out = run(verb)
                return str(out.get("reply") or "") \
                    if out.get("ok") else failed(out)
            return usage
        except Exception as exc:  # noqa: BLE001 - named, never echoed
            return f"people failed: {type(exc).__name__}"[:500]


    # ── commitment ledger: /commitments ────────────────────────────────
    def _control_commitments(self, tail: str, *, chat_key: str = "") -> str:
        """The obligation layer: /commitments list|add|kept|broken|cancel|overdue|due|remind|reliability|verify|household|extract|audit.

        Census #20: delegates to commitments.service (the one
        implementation chat / CLI / brain share); the reply is the
        designed frame with actions, wrapped with tappable
        per-row buttons. The ledger → world-graph projection still
        runs inside the service (AA-12).
        """
        from ...commitments.service import (
            CommitmentService,
            buttons_for_commitments,
            handle_commitments_command,
        )
        from ...social.chat.tgbot_buttons import actionable

        try:
            svc = CommitmentService(
                home=self.context.settings.home_path)
        except Exception:  # noqa: BLE001 - named, never echoed
            return "commitments unavailable"
        text = handle_commitments_command(tail or "", svc)
        verb = (tail or "").strip().split(None, 1) \
            if isinstance(tail, str) else []
        verb = verb[0].lower() if verb else "list"
        rows = None
        view = "list"
        try:
            if verb in ("list", "open", ""):
                rows, _ok = svc.unified_open()
                view = "list"
            elif verb == "overdue":
                rows = [{"id": c.id, "what": c.what, "status": c.status,
                         "source": "personal"} for c in svc.ledger.overdue()]
                view = "overdue"
            elif verb == "due":
                rows = [{"id": c.id, "what": c.what, "status": c.status,
                         "source": "personal"} for c in svc.ledger.due_soon()]
                view = "due"
            elif verb == "remind":
                rows = [{"id": r["id"], "what": r["what"],
                         "status": r["status"], "source": "personal"}
                        for r in svc.reminders()]
                view = "due"
            elif verb == "household":
                rows = svc.household_commitments()
                view = "household"
            elif verb in ("search", "show"):
                rows = [{"id": c.id, "what": c.what,
                         "status": c.status, "source": "personal"}
                        for c in svc.ledger.open_commitments()]
                view = "list"
            return actionable(text, buttons_for_commitments(view, rows))
        except Exception:  # noqa: BLE001 — buttons never fail a command
            return text

    def _focus_timer(self) -> Any:
        """FocusTimer on the durable home path."""
        from ...focus.sessions import FocusTimer

        path = self.context.settings.home_path / "data" / "focus.json"
        return FocusTimer(str(path))

    def _control_focus(self, tail: str, *, chat_key: str = "") -> str:
        """Focus sessions + week review: /focus start|pause|resume|stop|interrupt|status|today|week|month|mix.

        Census #20: session verbs delegate to focus.service (the one
        implementation chat / CLI / brain share); the mix branch stays
        here — it needs the chat player.
        """
        from ...focus.sessions import format_duration

        parts = (tail or "").strip().split(None, 1)
        verb = parts[0].lower() if parts else "status"
        rest = parts[1] if len(parts) > 1 else ""
        timer = self._focus_timer()
        if verb == "mix":
            # MusicForProgramming (#31): /focus mix list|show|play|
            # assemble|refresh over the focus-mix store.
            from ...music_sources.focus_mixes import (
                MOOD_TAGS,
                FocusMixStore,
                assemble_mix,
                find_mix,
                format_mix_reply,
                refresh_from_series,
                render_mix,
                start_focus_session_with_mix,
            )
            from ...tools.focus_mix import dj_planner, read_owner_taste

            store = FocusMixStore(self.context.settings.home_path)
            sub = (rest or "").strip().split(None, 1)
            subverb = sub[0].lower() if sub else "list"
            subrest = sub[1] if len(sub) > 1 else ""
            if subverb in ("list", ""):
                mixes = store.list()
                if not mixes:
                    return ("no focus mixes yet — /focus mix assemble "
                            "builds one from your library, /focus mix "
                            "refresh pulls the Music For Programming "
                            "series.")
                lines = ["focus mixes:"]
                for mix in mixes:
                    lines.append(
                        f"  {mix.id} — {mix.title} "
                        f"({len(mix.tracks)} tracks, "
                        f"{format_duration(mix.duration_s)}, "
                        f"played in {mix.sessions_played} session(s))")
                return "\n".join(lines)
            if subverb == "show":
                mix = find_mix(store, subrest)
                if mix is None:
                    return ("no focus mix matches that id or title — "
                            "/focus mix list to see them.")
                return render_mix(mix)
            if subverb == "play":
                mix = find_mix(store, subrest)
                if mix is None:
                    return ("no focus mix matches that id or title — "
                            "/focus mix list to see them.")
                result = start_focus_session_with_mix(
                    timer, store, mix,
                    player=self._focus_mix_player(chat_key))
                return format_mix_reply(mix, result["session"],
                                        result["play"])
            if subverb == "assemble":
                mood = subrest.strip().lower()
                tags = dict(MOOD_TAGS[mood]) if mood in MOOD_TAGS else {}
                if mood and mood not in MOOD_TAGS:
                    return (f"unknown mood {mood!r} — darker | lighter | "
                            "deep | driving | calm | ambient")
                library = None
                db = getattr(self.context, "db", None)
                if db is not None:
                    try:
                        from ...media.library import MusicLibrary

                        library = MusicLibrary(self.context)
                    except Exception:  # noqa: BLE001 - no library, honest
                        library = None
                try:
                    mix = assemble_mix(
                        store, library=library,
                        feedback_rows=read_owner_taste(), tags=tags,
                        planner=dj_planner)
                except ValueError as exc:
                    return str(exc)
                return render_mix(mix)
            if subverb == "refresh":
                result = refresh_from_series(store)
                if result.get("error"):
                    return f"series refresh failed: {result['error']}"
                return (f"series refreshed: {result['added']} new "
                        f"episode(s) of {result['total']} in the feed.")
            return ("usage: /focus mix [list] · show <id> · play <id> · "
                    "assemble [mood] · refresh")
        if verb == "start":
            # /focus start <label> --mix <id|title|episode N>: start
            # the session with a mix attached, first track playing.
            label, _, mix_ref = rest.partition("--mix")
            label = label.strip()
            mix_ref = mix_ref.strip()
            if mix_ref:
                from ...music_sources.focus_mixes import (
                    FocusMixStore,
                    find_mix,
                    format_mix_reply,
                    start_focus_session_with_mix,
                )

                store = FocusMixStore(self.context.settings.home_path)
                mix = find_mix(store, mix_ref)
                if mix is None:
                    return (f"no focus mix matches {mix_ref!r} — "
                            "/focus mix list to see them.")
                result = start_focus_session_with_mix(
                    timer, store, mix,
                    player=self._focus_mix_player(chat_key), label=label)
                return format_mix_reply(mix, result["session"],
                                        result["play"])
        # Session verbs: one implementation (focus.service).
        from ...focus.service import (
            FocusService,
            buttons_for_focus,
            handle_focus_command,
        )
        from ...social.chat.tgbot_buttons import actionable

        svc = FocusService(home=self.context.settings.home_path)
        text = handle_focus_command(tail or "", svc)
        if verb == "stop":
            # R3-55 remainder: the hold lifts with the session — a
            # held alert arrives now, not at the next tick.  The
            # flush never blocks the stop reply (it never raises;
            # a failure just leaves the rows held for the tick).
            try:
                from ..notifier import Notifier

                flushed = Notifier(
                    self.context, self.gateway).flush_held_focus()
                if flushed.get("sent"):
                    text += (f"\n{flushed['sent']} held alert(s) "
                             "delivered.")
            except Exception:  # noqa: BLE001 - stop reply stands alone
                pass
        if verb in ("start", "pause", "resume", "stop", "interrupt",
                    "status", ""):
            try:
                active = svc.status()["active"]
                return actionable(text, buttons_for_focus("status", active))
            except Exception:  # noqa: BLE001 — buttons never fail a command
                return text
        return text

    def _decisions_journal(self) -> Any:
        """DecisionJournal on the durable home path (AA-24)."""
        from ...decisions.journal import DecisionJournal

        path = self.context.settings.home_path / "data" / "decisions.json"
        return DecisionJournal(str(path))

    def _commitments_ledger(self) -> Any:
        """CommitmentLedger on the durable home path.

        Census #20: restored after delegation — the chat surface
        delegates to the service, but this accessor is still the
        shared entry point for other surfaces/tests.
        """
        from ...commitments.ledger import CommitmentLedger

        path = self.context.settings.home_path / "data" / "commitments.json"
        return CommitmentLedger(str(path))

    def _world_graph(self) -> Any:
        """The shared planning WorldGraph (same object /graph uses).

        Cached on ``_commitment_world_graph`` — NOT on the method's
        own name (runtime_memory's ``_control_graph`` convention).
        Census #20: restored after delegation (tests/surfaces use it).
        """
        g = getattr(self, "_commitment_world_graph", None)
        if g is None:
            from pathlib import Path

            from ...planning.graph import WorldGraph

            # Anchor at THIS runtime's home (like _decisions_journal):
            # a bare WorldGraph() resolves through the process-global
            # NM_HOME, leaking nodes across tenants/tests sharing a
            # process — duplicate labels then read as ambiguous.
            home = getattr(getattr(getattr(self, "context", None),
                                   "settings", None), "home_path", None)
            g = (WorldGraph(str(Path(home) / "planning" / "world_graph.db"))
                 if home else WorldGraph())
            self._commitment_world_graph = g
        return g

    def _assets_ledger(self) -> Any:
        """AssetLedger on the durable home path (E-6 vehicle wiring)."""
        from ...assets.maintenance import AssetLedger

        path = self.context.settings.home_path / "data" / "assets.json"
        return AssetLedger(str(path))

    def _resolve_asset(self, ledger: Any, ref: str) -> Any:
        """Exact id, else unique id-prefix, else None."""
        ref = (ref or "").strip()
        if ref in ledger.assets:
            return ledger.assets[ref]
        matches = [a for aid, a in ledger.assets.items()
                   if aid.startswith(ref)]
        return matches[0] if len(matches) == 1 else None

    def _control_assets(self, tail: str, *, chat_key: str = "") -> str:
        """Vehicle & asset maintenance: /assets list|add|service|due|costs|show.

        The MORE_TO_ADD gap 7 organ (nomorals/assets/maintenance.py) had
        no production importer at all — this is its surface. Costs are
        typed in major units and stored as integer minor units; a service
        defaults to today and takes an optional YYYY-MM-DD.
        """
        import datetime as _dt

        from ...assets.maintenance import Asset, AssetLedger, ServiceRecord

        parts = (tail or "").strip().split(None, 1)
        verb = parts[0].lower() if parts else "list"
        rest = parts[1] if len(parts) > 1 else ""
        ledger = self._assets_ledger()
        if verb in ("list", ""):
            if not ledger.assets:
                return ("no assets yet — /assets add <name> [| kind | "
                        "interval_km | interval_days | odometer_km] records one.")
            lines = [f"assets ({len(ledger.assets)}):"]
            for asset in ledger.assets.values():
                last = (asset.last_service_date.isoformat()
                        if asset.last_service_date else "never")
                lines.append(
                    f"  {asset.id}: {asset.name} ({asset.kind}) — "
                    f"{asset.odometer_km:,.0f} km, last service {last}")
            return "\n".join(lines)
        if verb == "add":
            fields = [f.strip() for f in rest.split("|")]
            name = fields[0] if fields else ""
            if not name:
                return ("usage: /assets add <name> [| kind | interval_km | "
                        "interval_days | odometer_km]")
            kind = fields[1] if len(fields) > 1 and fields[1] else "other"
            try:
                interval_km = (float(fields[2])
                               if len(fields) > 2 and fields[2] else None)
                interval_days = (int(fields[3])
                                 if len(fields) > 3 and fields[3] else None)
                odometer_km = (float(fields[4])
                               if len(fields) > 4 and fields[4] else 0.0)
            except ValueError:
                return ("intervals and odometer must be numbers — e.g. "
                        "/assets add Camry | vehicle | 5000 | 180 | 14000")
            try:
                asset = ledger.add_asset(Asset(
                    name=name, kind=kind, interval_km=interval_km,
                    interval_days=interval_days, odometer_km=odometer_km))
            except ValueError as exc:
                return str(exc)
            out = f"recorded: {asset.id}: {asset.name} ({asset.kind})"
            if interval_km:
                out += f" — service every {interval_km:,.0f} km"
            if interval_days:
                out += f" / {interval_days} days"
            return out + (" — log a service with "
                          f"/assets service {asset.id} <what> "
                          "[| cost | odometer_km | vendor]")
        if verb == "service":
            fields = [f.strip() for f in rest.split("|")]
            head = fields[0].split(None, 1) if fields else []
            if len(head) < 2:
                return ("usage: /assets service <id> <description> "
                        "[| cost | odometer_km | vendor | YYYY-MM-DD]")
            asset = self._resolve_asset(ledger, head[0])
            if asset is None:
                return (f"no asset matching {head[0]!r} — "
                        "/assets list shows ids.")
            try:
                cost_minor = 0
                if len(fields) > 1 and fields[1]:
                    cost_minor = int(round(float(fields[1]) * 100))
                odometer_km = (float(fields[2])
                               if len(fields) > 2 and fields[2] else None)
                vendor = fields[3] if len(fields) > 3 else ""
                service_date = _dt.date.today()
                if len(fields) > 4 and fields[4]:
                    service_date = _dt.date.fromisoformat(fields[4])
            except ValueError:
                return ("cost and odometer must be numbers and the date "
                        "YYYY-MM-DD — e.g. /assets service <id> oil change "
                        "| 45000 | 15000 | AutoServe")
            try:
                ledger.log_service(ServiceRecord(
                    asset_id=asset.id, service_date=service_date,
                    description=head[1], cost_minor=cost_minor,
                    odometer_km=odometer_km, vendor=vendor))
            except ValueError as exc:
                return str(exc)
            cost_text = AssetLedger.format_cost(cost_minor, asset.currency)
            return (f"logged: {asset.name} — {head[1]} on "
                    f"{service_date.isoformat()} ({cost_text})")
        if verb == "due":
            try:
                upcoming = int(rest.strip()) if rest.strip() else 14
            except ValueError:
                return "/assets due [days] — days must be a number."
            reminders = ledger.due_reminders(
                _dt.date.today(), upcoming_days=upcoming)
            if not reminders:
                return f"no services due in the next {upcoming} days."
            lines = [f"services due ({len(reminders)}):"]
            for reminder in reminders:
                lines.append(f"  {reminder.detail}")
            return "\n".join(lines)
        if verb == "costs":
            if rest.strip():
                asset = self._resolve_asset(ledger, rest.strip())
                if asset is None:
                    return (f"no asset matching {rest.strip()!r} — "
                            "/assets list shows ids.")
                total = ledger.total_cost(asset.id)
                count = sum(1 for r in ledger.records
                            if r.asset_id == asset.id)
                return (f"{asset.name}: "
                        f"{AssetLedger.format_cost(total, asset.currency)} "
                        f"across {count} service(s).")
            if not ledger.assets:
                return "no assets yet — /assets add <name> records one."
            lines = ["service costs:"]
            for asset in ledger.assets.values():
                total = ledger.total_cost(asset.id)
                lines.append(f"  {asset.name}: "
                             f"{AssetLedger.format_cost(total, asset.currency)}")
            return "\n".join(lines)
        if verb == "show":
            asset = self._resolve_asset(ledger, rest.strip())
            if asset is None:
                return (f"no asset matching {rest.strip()!r} — "
                        "/assets list shows ids.")
            last = (asset.last_service_date.isoformat()
                    if asset.last_service_date else "never")
            lines = [
                f"{asset.name} ({asset.kind}) — {asset.id}",
                f"  odometer: {asset.odometer_km:,.0f} km · last service: {last}",
            ]
            if asset.interval_km:
                every = f"  service every {asset.interval_km:,.0f} km"
                if asset.interval_days:
                    every += f" / {asset.interval_days} days"
                lines.append(every)
            elif asset.interval_days:
                lines.append(f"  service every {asset.interval_days} days")
            rows = [r for r in ledger.records if r.asset_id == asset.id]
            if not rows:
                lines.append("  no services logged yet.")
            else:
                lines.append(f"  services ({len(rows)}):")
                for record in rows:
                    odo = (f", {record.odometer_km:,.0f} km"
                           if record.odometer_km is not None else "")
                    vendor = f" — {record.vendor}" if record.vendor else ""
                    lines.append(
                        f"    {record.service_date.isoformat()}: "
                        f"{record.description} "
                        f"({AssetLedger.format_cost(record.cost_minor, asset.currency)}"
                        f"{odo}{vendor})")
            return "\n".join(lines)
        return ("usage: /assets list | add <name> [| kind | interval_km | "
                "interval_days | odometer_km] | service <id> <description> "
                "[| cost | odometer_km | vendor | YYYY-MM-DD] | due [days] | "
                "costs [id] | show <id>")

    def _legacy_store(self) -> Any:
        """WillStore on the durable home path (E-6 legacy wiring)."""
        from ...legacy.will import WillStore

        path = self.context.settings.home_path / "data" / "legacy.json"
        return WillStore(str(path))

    def _legacy_vault(self) -> Any:
        """Open the accounts vault for will sealing (actor "legacy").

        Lazy import, same shape as runtime_system/runtime_media: the
        vault opens with whatever owner credential is at hand; a locked
        vault raises VaultLockedError naming every source checked, so
        seal/reveal fail closed instead of storing anything unsealed.
        """
        from ...accounts.vault import open_vault

        return open_vault(getattr(self.context, "db", None),
                          context=self.context, actor="legacy")

    def _legacy_show(self, will: Any) -> str:
        """Metadata-only rendering — delegates to the shared control."""
        from ...legacy.control import render_will

        return render_will(will)

    def _control_legacy(self, tail: str, *, chat_key: str = "") -> str:
        """Digital will — thin wrapper over the shared control.

        Chat, ``nm legacy`` and the ``legacy`` brain tool all run
        :func:`nomorals.legacy.control.legacy_control` over the same
        store and vault, so the verbs can never drift apart. Owner-only:
        the kind is absent from PUBLIC_COMMANDS, so caller_may_run
        denies non-owners before this runs.
        """
        from ...legacy.control import legacy_control

        try:
            store = self._legacy_store()
        except ValueError as exc:
            return str(exc)
        return legacy_control(tail, store=store,
                              vault_factory=self._legacy_vault)

    def _family_registry(self) -> Any:
        """FamilyRegistry on the durable home path (family-mode wiring)."""
        from ...family.registry import family_registry

        root = self.context.settings.home_path / "family"
        return family_registry(root)

    def _control_household(self, tail: str, *, chat_key: str = "") -> str:
        """Household shared layer: /household status|commitments|….

        Owner-only like /family (absent from PUBLIC_COMMANDS); speaks
        as the roster owner, role visibility enforced in the service.
        """
        from ...household.service import (
            HouseholdService, handle_household_command)

        try:
            svc = HouseholdService(registry=self._family_registry())
        except Exception:  # noqa: BLE001 - named, never echoed
            return "household unavailable"
        try:
            return handle_household_command(tail or "", svc)
        finally:
            svc.close()

    def _owner_config_reply(self, result: Any) -> Any:
        """Owner-config reply with tappable buttons where the
        surface takes them; the numbered text picks ride the reply
        itself, so buttonless surfaces lose nothing."""
        buttons = getattr(result, "buttons", ()) or ()
        if not buttons:
            return result.reply
        try:
            from ...social.chat.tgbot_buttons import actionable
            rows = [[btn] for btn in buttons]
            return actionable(result.reply, rows)
        except Exception:  # noqa: BLE001 - buttons never fail a reply
            return result.reply

    def _owner_config_nl_hook(self, message: Any) -> Any:
        """Plain owner words -> family-safety / accounts config.

        "turn off kid-safe filtering", "cap accounts at 2 per
        service", "auto-confirm personas from now on" — no command
        to memorize.  Owner DM only (the caller gates operator +
        non-slash; groups keep the slash form, whose personal-scope
        reply routes private).  Returns None for ordinary chat."""
        chat = getattr(message, "chat", None)
        if str(getattr(chat, "kind", "") or "").lower() != "dm":
            return None
        from ...social.chat.owner_config_command import (
            OwnerConfigContext, handle_owner_config_command,
            parse_owner_config_text)
        parsed = parse_owner_config_text(
            str(getattr(message, "text", "") or ""))
        if parsed is None:
            return None
        kind, tail = parsed
        if kind == "family":
            registry = self._family_registry()
            household = registry.household
            members = household.list_members(actor_role="owner")
            owner = next((str(m["person_id"]) for m in members
                          if m.get("role") == "owner"
                          and m.get("status") == "active"), "")
            ctx = OwnerConfigContext(
                is_owner=True,
                household=household if owner else None,
                actor_id=owner or "owner")
        else:
            ctx = OwnerConfigContext(
                is_owner=True, db=getattr(self.context, "db", None))
        result = handle_owner_config_command(kind, tail, ctx)
        return self._owner_config_reply(result) \
            if result is not None else None

    def _control_family(self, tail: str, *, chat_key: str = "") -> str:
        """Family mode: /family list|add|revoke|role|item|items|show|share|delete|audit|check|policy.

        The MORE_TO_ADD gap 4 organ (nomorals/family/) had no production
        importer at all — this is its surface. The household lives under
        <home>/family/ (members.json, audit.jsonl, one directory per
        person); the organ owns the layout, this handler only points it
        at Devon's home. Owner-only: the kind is absent from
        PUBLIC_COMMANDS, so caller_may_run denies non-owners before
        this runs. The chat surface speaks as the household's first
        active owner (resolved from the roster, never a claimed role —
        the roster may call the owner by their real name, not "owner").
        Item writes act as the item's owner instead, so the organ's
        per-role kid-safe rules apply to the member the item belongs to
        (a child's flagged write is refused, a teen's is masked). The
        audit read goes through the organ's claimed-role path on
        purpose: the dispatch layer already established the caller is
        the owner, and the roster-gated path would refuse a household
        whose owner record uses a different person_id (or none yet).
        The household shared layer (nomorals/household — commitments,
        calendar, assets) is exposed as /household (see _control_household)
        (see household/library.json).
        """
        import datetime as _dt
        import uuid as _uuid

        from ...family.locales import get_locale_pack, list_locale_packs
        from ...family.policy import family_policy

        usage = ("usage: /family list | add <person_id> <name> "
                 "[| role | locale] | revoke <person_id> [reason] "
                 "| role <person_id> <role> | item <person_id> <kind> "
                 "<title> [| body | shared|private] | items <person_id> "
                 "| show <person_id> <item_id> | share <person_id> "
                 "<item_id> | delete <person_id> <item_id> | audit [n] "
                 "| check <role> <text> | policy | safety [show|on|off|"
                 "child|teen off|mask|refuse|add-term <t>|"
                 "remove-term <t>]")
        parts = (tail or "").strip().split(None, 1)
        verb = parts[0].lower() if parts else ""
        rest = parts[1] if len(parts) > 1 else ""
        registry = self._family_registry()
        household = registry.household

        def _owner_actor() -> str:
            members = household.list_members(actor_role="owner")
            for m in members:
                if (m.get("role") == "owner"
                        and m.get("status") == "active"):
                    return str(m["person_id"])
            return "owner"

        def _roster_lines(members: list) -> list[str]:
            lines = [f"household ({len(members)} member(s)):"]
            for m in members:
                line = (f"  {m['person_id']} — {m['display_name']} "
                        f"({m['role']}, {m.get('locale', 'ng')})")
                if m.get("status") == "revoked":
                    line += " [revoked]"
                lines.append(line)
            return lines

        # Wave 59: /family safety … — the household owner's own
        # filtering config (on/off, per-role modes, owner terms),
        # same handler on every surface (owner_config_command).
        from ...social.chat.owner_config_command import (
            OwnerConfigContext, handle_owner_config_command,
            is_family_safety_tail)
        if is_family_safety_tail(tail):
            _members = household.list_members(actor_role="owner")
            _has_owner = any(m.get("role") == "owner"
                             and m.get("status") == "active"
                             for m in _members)
            _res = handle_owner_config_command(
                "family", tail,
                OwnerConfigContext(
                    is_owner=True,
                    household=household if _has_owner else None,
                    actor_id=_owner_actor()))
            if _res is not None:
                return self._owner_config_reply(_res)
        if verb in ("actions", "board", "digests", "locales",
                    "doctor", "health", "metrics", "learning",
                    "lanes", "department", "qa", "capabilities",
                    "search"):
            from ...family.query import family_query
            _kw = {"query": rest} if verb == "search" else {}
            _out = family_query(
                verb, context=getattr(self, "context", None), **_kw)
            return _out.get("reply") or "family: ok"
        try:
            if verb == "":
                members = household.list_members(actor_role="owner")
                if not members:
                    return ("no household yet — /family add owner "
                            "<your name> sets you up as the first owner.")
                lines = _roster_lines(members)
                lines.append("verbs: add | revoke | role | item | items | "
                             "show | share | delete | audit | check | "
                             "policy | safety")
                return "\n".join(lines)
            if verb == "list":
                members = household.list_members(actor_role="owner")
                if not members:
                    return ("no members yet — /family add owner <your name> "
                            "sets you up as the first owner.")
                return "\n".join(_roster_lines(members))
            if verb == "add":
                fields = [f.strip() for f in rest.split("|")]
                head = fields[0].split(None, 1) if fields else []
                if len(head) < 2:
                    return ("usage: /family add <person_id> <name> "
                            "[| role | locale]")
                person_id, display_name = head
                role = fields[1] if len(fields) > 1 and fields[1] else ""
                locale = fields[2] if len(fields) > 2 and fields[2] else "ng"
                if not role:
                    existing = household.list_members(actor_role="owner")
                    role = "owner" if not existing else "adult"
                added = registry.call(
                    "family_person_add", actor_id=_owner_actor(),
                    actor_role="owner", person_id=person_id,
                    display_name=display_name, role=role, locale=locale)
                return (f"added: {added['person_id']} — "
                        f"{added['display_name']} "
                        f"({added['role']}, {added.get('locale', 'ng')})")
            if verb == "revoke":
                head = rest.split(None, 1)
                if not head:
                    return "usage: /family revoke <person_id> [reason]"
                reason = head[1] if len(head) > 1 else ""
                revoked = registry.call(
                    "family_person_revoke", actor_id=_owner_actor(),
                    actor_role="owner", person_id=head[0], reason=reason)
                return (f"revoked: {revoked['person_id']} — "
                        f"{revoked['display_name']} ({revoked['role']})")
            if verb == "role":
                head = rest.split(None, 1)
                if len(head) < 2:
                    return "usage: /family role <person_id> <role>"
                before = household.get_member(head[0])
                old = before["role"] if before else ""
                changed = household.set_role(
                    actor_id=_owner_actor(), actor_role="owner",
                    person_id=head[0], role=head[1].strip())
                return (f"role: {changed['person_id']} is now "
                        f"{changed['role']} (was {old})")
            if verb == "item":
                fields = [f.strip() for f in rest.split("|")]
                head = fields[0].split(None, 2) if fields else []
                if len(head) < 3:
                    return ("usage: /family item <person_id> <kind> <title> "
                            "[| body | shared|private]")
                person_id, kind, title = head
                body = fields[1] if len(fields) > 1 else ""
                visibility = (fields[2].lower()
                              if len(fields) > 2 and fields[2] else "private")
                if visibility not in ("shared", "private"):
                    return ("visibility must be shared or private — e.g. "
                            "/family item ada note title | body | shared")
                item_id = _uuid.uuid4().hex[:12]
                stored = registry.call(
                    "family_item_put", actor_id=person_id,
                    actor_role="owner", person_id=person_id,
                    item_id=item_id, kind=kind, title=title, body=body,
                    visibility=visibility)
                out = (f"stored: {stored['id']} — {stored['title']} "
                       f"({stored['kind']}, {stored['visibility']})")
                if stored.get("flags"):
                    out += " — flagged: " + ", ".join(stored["flags"])
                return out
            if verb == "items":
                person_id = rest.strip()
                if not person_id:
                    return "usage: /family items <person_id>"
                items = registry.call(
                    "family_item_list", actor_id=_owner_actor(),
                    actor_role="owner", person_id=person_id)
                if not items:
                    return f"no items for {person_id}."
                lines = [f"items for {person_id} ({len(items)}):"]
                for it in items:
                    line = (f"  {it['id']}: {it['kind']} — {it['title']} "
                            f"({it['visibility']})")
                    if it.get("flags"):
                        line += " [flagged: " + ", ".join(it["flags"]) + "]"
                    lines.append(line)
                return "\n".join(lines)
            if verb == "show":
                head = rest.split(None, 1)
                if len(head) < 2:
                    return "usage: /family show <person_id> <item_id>"
                item = registry.call(
                    "family_item_get", actor_id=_owner_actor(),
                    actor_role="owner", person_id=head[0],
                    item_id=head[1].strip())
                lines = [item["title"],
                         f"  kind: {item['kind']} · visibility: "
                         f"{item['visibility']} · kid-safe: "
                         f"{'yes' if item.get('kid_safe') else 'no'}"]
                if item.get("body"):
                    lines.append(f"  {item['body']}")
                if item.get("flags"):
                    lines.append("  flagged: " + ", ".join(item["flags"]))
                return "\n".join(lines)
            if verb == "share":
                head = rest.split(None, 1)
                if len(head) < 2:
                    return "usage: /family share <person_id> <item_id>"
                shared = registry.call(
                    "family_item_share", actor_id=_owner_actor(),
                    actor_role="owner", person_id=head[0],
                    item_id=head[1].strip())
                return f"shared: {shared['id']} — {shared['title']}"
            if verb == "delete":
                head = rest.split(None, 1)
                if len(head) < 2:
                    return "usage: /family delete <person_id> <item_id>"
                result = registry.call(
                    "family_item_delete", actor_id=_owner_actor(),
                    actor_role="owner", person_id=head[0],
                    item_id=head[1].strip())
                if result.get("deleted"):
                    return f"deleted: {head[1].strip()}"
                return f"no item {head[1].strip()} for {head[0]}."
            if verb == "audit":
                try:
                    limit = int(rest.strip()) if rest.strip() else 10
                except ValueError:
                    return "/family audit [n] — n must be a number."
                entries = household.audit_log(actor_role="owner")
                if not entries:
                    return "audit log is empty."
                shown = entries[-limit:] if limit > 0 else entries
                lines = [f"audit ({len(entries)} entries):"]
                for e in shown:
                    when = _dt.datetime.fromtimestamp(
                        e["ts"]).strftime("%Y-%m-%d %H:%M")
                    detail = f" {e['detail']}" if e.get("detail") else ""
                    lines.append(
                        f"  {when} — {e['actor_id']} {e['action']} "
                        f"{e.get('target', '')}{detail}")
                return "\n".join(lines)
            if verb == "check":
                head = rest.split(None, 1)
                if len(head) < 2:
                    return "usage: /family check <role> <text>"
                result = registry.call(
                    "family_kid_check", text=head[1],
                    role=head[0].strip(), locale="ng")
                flags = result.get("flags") or []
                if not result.get("allowed"):
                    return (f"refused for {result['role']} — flagged: "
                            + ", ".join(flags))
                text = result.get("text", "")
                if text != head[1]:
                    return (f"masked for {result['role']}: {text} "
                            f"(flagged: " + ", ".join(flags) + ")")
                if flags:
                    return (f"passes for {result['role']} — flagged: "
                            + ", ".join(flags))
                return f"passes for {result['role']} — clean"
            if verb == "policy":
                policy = family_policy()
                packs = list_locale_packs()
                return ("family policy — allowlist: "
                        + ", ".join(policy["allowlist"])
                        + " (everything else denied).\nlocales: "
                        + ", ".join(packs)
                        + f" (default {get_locale_pack(None)['code']}).")
            return usage
        except (ValueError, KeyError, PermissionError, LookupError) as exc:
            return str(exc)

    def _show_store(self) -> Any:
        """ShowStore on the durable home path (shows wiring)."""
        from ...shows.store import ShowStore

        path = (self.context.settings.home_path / "data" / "shows.json")
        return ShowStore(path)

    def _resolve_show(self, store: Any, ref: str) -> Any:
        """Exact show id, else unique id-prefix, else None."""
        ref = (ref or "").strip()
        hit = store.get_show(ref)
        if hit is not None:
            return hit
        matches = [s for s in store.list_shows()
                   if str(s.get("id", "")).startswith(ref)]
        return matches[0] if len(matches) == 1 else None

    def _resolve_episode(self, store: Any, ref: str) -> Any:
        """Exact episode id, else unique id-prefix, else None."""
        ref = (ref or "").strip()
        hit = store.get_episode(ref)
        if hit is not None:
            return hit
        matches = []
        for show in store.list_shows():
            matches.extend(
                ep for ep in store.list_episodes(str(show.get("id", "")))
                if str(ep.get("id", "")).startswith(ref))
        return matches[0] if len(matches) == 1 else None

    def _control_show(self, tail: str, *, chat_key: str = "") -> str:
        """Shows: /show list|create|show|episode|episodes|rss|publish|delete|remove.

        The audit gap R1-4 organ (nomorals/shows/composer.py) had no
        production importer at all — no durable store, no chat
        command, no way to create, keep, or publish a show. This is
        its surface. Shows + composed episodes live in
        <home>/data/shows.json (atomic tmp+replace; a corrupt file is
        quarantined and the load raises instead of silently starting
        empty). Owner-only: the kind is absent from PUBLIC_COMMANDS,
        so caller_may_run denies non-owners before this runs.
        Composing never generates scripts — the caller supplies the
        segments (``kind:text`` fields, kind defaults to script);
        publishing delegates to the composer's publicface gate, so an
        episode stays a draft unless the owner publishes it AND it
        carries no private-data markers. The link a published episode
        gets (/p/show-<id>) is live: publishing also records the page
        in the publicface store, which the API server's /p/ route
        serves.
        """
        from ...shows.composer import Episode, Show, compose_episode, publish_episode

        usage = ("usage: /show list | create <title> [| schedule | "
                 "voices,comma | bed_track] | show <id> | episode "
                 "<show_id> <title> [| kind:text | ...] | episodes "
                 "<show_id> | rss <episode_id> | publish <episode_id> "
                 "| delete <show_id> | remove <episode_id> | tick")
        parts = (tail or "").strip().split(None, 1)
        verb = parts[0].lower() if parts else "list"
        rest = parts[1] if len(parts) > 1 else ""
        try:
            store = self._show_store()
        except ValueError as exc:
            return str(exc)
        try:
            if verb in ("list", ""):
                shows = store.list_shows()
                if not shows:
                    return ("no shows yet — /show create <title> "
                            "[| schedule | voices,comma | bed_track] "
                            "starts one.")
                lines = [f"shows ({len(shows)}):"]
                for show in shows:
                    count = len(store.list_episodes(
                        str(show.get("id", ""))))
                    line = (f"  {show['id']}: {show['title']} "
                            f"({count} episode(s))")
                    if show.get("schedule"):
                        line += f" — {show['schedule']}"
                    lines.append(line)
                return "\n".join(lines)
            if verb == "create":
                fields = [f.strip() for f in rest.split("|")]
                title = fields[0] if fields else ""
                if not title:
                    return ("usage: /show create <title> [| schedule | "
                            "voices,comma | bed_track]")
                schedule = fields[1] if len(fields) > 1 else ""
                voices = ([v.strip() for v in fields[2].split(",")
                           if v.strip()]
                          if len(fields) > 2 and fields[2] else [])
                bed_track = fields[3] if len(fields) > 3 else ""
                show = Show(title=title, schedule=schedule,
                            voices=voices, bed_track=bed_track)
                stored = store.put_show(show.to_dict())
                return (f"show created: {stored['id']} — {stored['title']}"
                        + (f" — {stored['schedule']}"
                           if stored.get("schedule") else ""))
            if verb == "show":
                show = self._resolve_show(store, rest)
                if show is None:
                    return (f"no show matching {rest.strip()!r} — "
                            "/show list shows ids.")
                episodes = store.list_episodes(str(show.get("id", "")))
                lines = [f"{show['title']} — {show['id']}"]
                if show.get("schedule"):
                    lines.append(f"  schedule: {show['schedule']}")
                if show.get("voices"):
                    lines.append("  voices: "
                                 + ", ".join(show["voices"]))
                if show.get("bed_track"):
                    lines.append(f"  bed track: {show['bed_track']}")
                if show.get("sched_last_slot"):
                    lines.append("  last scheduled: "
                                 + str(show["sched_last_slot"]))
                if show.get("sched_note"):
                    lines.append("  schedule note: "
                                 + str(show["sched_note"]))
                if not episodes:
                    lines.append("  no episodes yet — /show episode "
                                 f"{show['id']} <title> | <script text> "
                                 "composes one.")
                else:
                    lines.append(f"  episodes ({len(episodes)}):")
                    for ep in episodes:
                        line = (f"    {ep['id']}: {ep['title']} — "
                                f"{ep.get('word_count', 0)} words, "
                                f"~{ep.get('duration_seconds', 0)}s")
                        if ep.get("published"):
                            line += " [published]"
                        lines.append(line)
                return "\n".join(lines)
            if verb == "episode":
                fields = [f.strip() for f in rest.split("|")]
                head = fields[0].split(None, 1) if fields else []
                if len(head) < 2:
                    return ("usage: /show episode <show_id> <title> "
                            "[| kind:text | ...] — kinds: script, voice, "
                            "bed, ad; a bare field is a script segment")
                show = self._resolve_show(store, head[0])
                if show is None:
                    return (f"no show matching {head[0]!r} — "
                            "/show list shows ids.")
                segments: list[dict[str, Any]] = []
                for field in fields[1:]:
                    if not field:
                        continue
                    kind, sep, value = field.partition(":")
                    head_word = kind.strip()
                    if sep and " " not in head_word and head_word not in (
                            "script", "voice", "bed", "ad"):
                        return (f"unknown segment kind {head_word!r} — "
                                "kinds: script, voice, bed, ad")
                    if not sep:
                        segments.append({"kind": "script", "text": field})
                    elif head_word in ("script", "voice", "ad"):
                        segments.append({"kind": head_word,
                                         "text": value.strip()})
                    elif head_word == "bed":
                        segments.append({"kind": "bed",
                                         "ref": value.strip()})
                    else:
                        segments.append({"kind": "script", "text": field})
                if not segments:
                    return ("an episode needs at least one segment — "
                            "/show episode <show_id> <title> | <script "
                            "text>")
                episode = compose_episode(Show(**show), segments,
                                          title=head[1])
                stored = store.put_episode(episode.to_dict())
                return (f"episode composed: {stored['id']} — "
                        f"{stored['title']} ({stored['word_count']} "
                        f"words, ~{stored['duration_seconds']}s, "
                        f"{show['title']})")
            if verb == "episodes":
                show = self._resolve_show(store, rest)
                if show is None:
                    return (f"no show matching {rest.strip()!r} — "
                            "/show list shows ids.")
                episodes = store.list_episodes(str(show.get("id", "")))
                if not episodes:
                    return (f"no episodes for {show['title']} yet — "
                            "/show episode "
                            f"{show['id']} <title> | <script text> "
                            "composes one.")
                lines = [f"episodes for {show['title']} "
                         f"({len(episodes)}):"]
                for ep in episodes:
                    line = (f"  {ep['id']}: {ep['title']} — "
                            f"{ep.get('word_count', 0)} words, "
                            f"~{ep.get('duration_seconds', 0)}s")
                    if ep.get("published"):
                        line += " [published]"
                    lines.append(line)
                return "\n".join(lines)
            if verb == "rss":
                episode = self._resolve_episode(store, rest)
                if episode is None:
                    return (f"no episode matching {rest.strip()!r} — "
                            "/show episodes <show_id> lists them.")
                return episode.get("rss_item") or "(no RSS item stored)"
            if verb == "publish":
                episode = self._resolve_episode(store, rest)
                if episode is None:
                    return (f"no episode matching {rest.strip()!r} — "
                            "/show episodes <show_id> lists them.")
                # The stored row carries publish state the dataclass
                # does not know — pass only the composer's own fields.
                kept = {k: episode[k] for k in (
                    "id", "show_id", "title", "script_text",
                    "duration_seconds", "word_count", "segments",
                    "rss_item", "created_ts") if k in episode}
                result = publish_episode(Episode(**kept),
                                         owner_approved=True)
                store.set_episode_published(
                    str(episode["id"]), published=result.published,
                    link=(result.link.url_path
                          if result.link is not None else None))
                if not result.published:
                    return (f"left as draft: {episode['title']} — "
                            f"{result.reason}")
                # The gate's page lives only in memory unless it is
                # recorded: the /p/ route reads the publicface store,
                # so a published episode lands there too (one row per
                # slug — a re-publish replaces the previous page).
                self._record_publicface_page(result.page)
                return (f"published: {episode['title']} — live at "
                        f"{result.link.url_path}.")
            if verb == "delete":
                show = self._resolve_show(store, rest)
                if show is None:
                    return (f"no show matching {rest.strip()!r} — "
                            "/show list shows ids.")
                for episode in store.list_episodes(str(show["id"])):
                    self._discard_publicface_slug(
                        f"show-{episode['id']}")
                store.delete_show(str(show["id"]))
                return f"deleted show: {show['title']}"
            if verb == "remove":
                episode = self._resolve_episode(store, rest)
                if episode is None:
                    return (f"no episode matching {rest.strip()!r} — "
                            "/show episodes <show_id> lists them.")
                self._discard_publicface_slug(f"show-{episode['id']}")
                store.delete_episode(str(episode["id"]))
                return f"removed episode: {episode['title']}"
            if verb == "tick":
                # On-demand schedule tick, through the same `shows`
                # brain tool the CLI uses — composes due episodes as
                # drafts, never publishes.
                return self._call_tool("shows", action="tick")
            return usage
        except (ValueError, KeyError) as exc:
            return str(exc)

    def _call_tool(self, name: str, **kwargs: Any) -> str:
        """Call a brain tool by name, returning its text (or its error).

        The chat-to-tool bridge for the thin handlers below: the
        tool owns the logic, chat only parses the verb and renders
        the tool's own words. A tool that cannot run says so — the
        reply is never an empty string or a fake success.
        """
        try:
            outcome = self.context.tools.call(name, **kwargs)
        except Exception as exc:  # noqa: BLE001 — a broken tool is a reply, not a crash
            return f"{name} failed: {type(exc).__name__}: {exc}"
        if not getattr(outcome, "ok", False):
            error = getattr(outcome, "error", None)
            text = getattr(error, "message", None) or str(error)
            return f"{name} failed: {text}"
        value = getattr(outcome, "value", None)
        if isinstance(value, str):
            return value or f"{name} returned nothing."
        if isinstance(value, dict):
            return value.get("text") or value.get("result") or str(value)
        return str(value) if value is not None else f"{name} returned nothing."

    def _control_characters(self, tail: str, *, chat_key: str = "") -> str:
        """Characters: /characters list|cast|talk|direct|scene|podcast|arc|create|failures|learned.

        A thin dispatch to the same ``characters`` tool the brain
        and the CLI use — no organ logic duplicated here, so the
        command's output is the tool's output. Owner-only: the
        kind is absent from PUBLIC_COMMANDS, so caller_may_run
        denies non-owners before this runs. The bank is the
        owner's characters; talking to one journals the lines.
        """
        import shlex

        usage = ("/characters list | cast <purpose> [topic] | talk <name> "
                 "<message> | direct <name> <role> <brief> | scene "
                 "<name,name> <title> | podcast <topic> [guest names...] "
                 "| arc <name> | create <name> <description> | failures "
                 "| learned <name>")
        try:
            words = shlex.split(tail or "")
        except ValueError:
            return "usage: " + usage
        verb = words[0].lower() if words else "list"
        if verb not in ("list", "cast", "talk", "direct", "scene",
                        "podcast", "arc", "create", "failures", "learned"):
            return "usage: " + usage
        target = words[1] if len(words) > 1 else ""
        text = " ".join(words[2:]) if len(words) > 2 else ""
        if verb in ("talk", "direct", "create"):
            # talk/direct/create take a free-form tail after the name.
            target = words[1] if len(words) > 1 else ""
            text = " ".join(words[2:]) if len(words) > 2 else ""
        if verb == "podcast":
            target = " ".join(words[1:]) if len(words) > 1 else ""
            text = ""
        if verb == "cast":
            target = words[1] if len(words) > 1 else ""
            text = " ".join(words[2:]) if len(words) > 2 else ""
        n = 1
        return self._call_tool("characters", action=verb, target=target,
                               text=text, n=n)

    def _control_stream(self, tail: str, *, chat_key: str = "") -> str:
        """Stream: /stream status|dashboard|events [n]|watch [n] [topic].

        A thin dispatch to the same ``stream`` tool the brain and
        the CLI use — the live SSE stream, inspected instead of
        only emitted through. Owner-only: the kind is absent from
        PUBLIC_COMMANDS, so caller_may_run denies non-owners
        before this runs.
        """
        import shlex

        usage = ("/stream status | dashboard | events [n] | "
                 "watch [n] [topic]")
        try:
            words = shlex.split(tail or "")
        except ValueError:
            return "usage: " + usage
        verb = words[0].lower() if words else "status"
        if verb not in ("status", "dashboard", "events", "watch"):
            return "usage: " + usage
        n = 0
        target = ""
        rest = words[1:]
        if rest and rest[0].isdigit():
            n = int(rest[0])
            rest = rest[1:]
        if verb == "watch":
            target = " ".join(rest)
        return self._call_tool("stream", action=verb, target=target, n=n)

    def _control_life(self, tail: str, *, chat_key: str = "") -> str:
        """Life archive: /life list|add|show|search|status|kinds|sources.

        Wave 223: plain words delegate to the one composed
        ``life_query`` brain/CLI/endpoint share, over
        <home>/data/life.sqlite. Owner-only: the kind is absent
        from PUBLIC_COMMANDS, so caller_may_run denies non-owners
        before this runs, and the organ passes owner=True.
        Append-only by design: no delete verb exists. Reads create
        nothing; extra words refuse instead of being ignored; a
        0 list count refuses instead of widening.
        """
        from ...life.query import life_query

        usage = ("usage: /life list [kind] [n] | add <kind> | <text> "
                 "[| source | provenance | YYYY-MM-DD] | show <id> "
                 "| search <query> | status | kinds | sources")
        parts = (tail or "").strip().split(None, 1)
        verb = parts[0].lower() if parts else "list"
        rest = parts[1] if len(parts) > 1 else ""
        fields: dict[str, Any] = {"limit": 10}
        if verb in ("list", ""):
            verb = "list"
            for token in rest.split():
                if token.isdigit():
                    if "limit_set" in fields or int(token) < 1:
                        return usage
                    fields["limit"] = int(token)
                    fields["limit_set"] = True
                elif "kind" not in fields:
                    fields["kind"] = token
                else:
                    return usage
            fields.pop("limit_set", None)
        elif verb == "add":
            split = [f.strip() for f in rest.split("|")]
            if len(split) > 5 or len(split) < 2 \
                    or not split[0] or not split[1]:
                return ("usage: /life add <kind> | <text> [| source | "
                        "provenance | YYYY-MM-DD]")
            fields.update(kind=split[0], text=split[1])
            if len(split) > 2 and split[2]:
                fields["source"] = split[2]
            if len(split) > 3:
                fields["provenance"] = split[3]
            if len(split) > 4 and split[4]:
                fields["date"] = split[4]
        elif verb == "show":
            tokens = rest.split()
            if len(tokens) != 1:
                return usage
            fields["event_id"] = tokens[0]
        elif verb == "search":
            if not rest.strip():
                return "usage: /life search <query>"
            fields["query"] = rest.strip()
        elif verb in ("status", "kinds", "sources", "actions",
                      "home"):
            if rest.strip():
                if verb in ("kinds", "sources", "actions"):
                    fields["query"] = rest.strip()
                else:
                    return usage
        else:
            return usage
        out = life_query(verb, context=self.context, **fields)
        if out.get("ok"):
            return str(out.get("reply") or "")
        if out.get("error_kind") == "not_found":
            return "no event matching — /life list shows ids."
        return str(out.get("error") or "life failed")

    def _control_profile(self, tail: str, *, chat_key: str = "") -> str:
        """Profiles: /profile list|show|switch|create|delete + parity.

        Wave 230: every verb delegates to the one composed
        ``profiles_query``; legacy text shapes are rebuilt here,
        and plain-words parity verbs (status/search/active/
        update/set/home/actions/export/capabilities/doctor/
        health/metrics/learning/lanes/department/qa) speak the
        same query on Telegram and WhatsApp.  The active profile
        is PER CHAT; a chat with nothing stored runs as the
        owner.  ``switch`` refuses an unknown or ambiguous ref
        instead of silently landing on owner.  ``create`` makes
        a custom profile, or a member profile when given
        ``kind=member person_id=<id>``.  Capability is identical
        across profiles — preferences and sizing only.
        Owner-only: the kind is absent from PUBLIC_COMMANDS, so
        caller_may_run denies non-owners before this runs.
        """
        from ...profiles.query import profiles_query

        usage = ("usage: /profile list [kind] | show [id] | "
                 "switch <id> | create <name> [kind=custom|member] "
                 "[person_id=<id>] [locale=..] [timezone=..] "
                 "[provider=..] [verbosity=..] [fallback=a,b] | "
                 "update <id> [name=..] [locale=..] [provider=..] "
                 "... | set <id> <field> <value> | delete <id> | "
                 "status | search <words> | active | actions")
        parts = (tail or "").strip().split(None, 1)
        verb = parts[0].lower().replace("-", "_") if parts else "list"
        rest = parts[1] if len(parts) > 1 else ""
        kv_fields = {"kind", "person_id", "locale", "timezone",
                     "provider", "verbosity", "fallback", "name"}

        def run(qaction: str, **fields: Any) -> dict[str, Any]:
            return profiles_query(
                qaction, context=self.context, limit=1_000_000,
                **fields)

        def failed(out: dict[str, Any], ref: str = "") -> str:
            if out.get("error_kind") == "not_found" and verb in (
                    "show", "switch", "delete"):
                return f"no profile {ref!r} — /profile list."
            error = str(out.get("error") or "profiles failed")
            if out.get("error_kind") == "bad_input":
                return f"{error}\n{usage}"
            return error

        def parse_kv(tokens: list[str]) -> dict[str, Any] | None:
            kwargs: dict[str, Any] = {}
            for token in tokens:
                if "=" not in token:
                    continue
                key, _, value = token.partition("=")
                key = key.strip().lower()
                if key not in kv_fields:
                    return None
                kwargs[key] = value.strip()
            if "fallback" in kwargs:
                kwargs["fallback_chain"] = [
                    c.strip() for c in
                    str(kwargs.pop("fallback")).split(",")
                    if c.strip()]
            return kwargs

        try:
            if verb in ("list", ""):
                fields: dict[str, Any] = {"chat_key": chat_key}
                token = rest.strip()
                if token:
                    if token.lower() in ("owner", "member",
                                         "devon", "custom"):
                        fields["kind"] = token.lower()
                    else:
                        return usage
                out = run("list", **fields)
                return str(out.get("reply") or "") \
                    if out.get("ok") else failed(out)
            if verb == "show":
                tokens = rest.strip().split()
                if len(tokens) > 1:
                    return usage
                pid = tokens[0] if tokens else ""
                out = run("show", ref=pid or None,
                          chat_key=chat_key)
                return str(out.get("reply") or "") \
                    if out.get("ok") else failed(out, pid)
            if verb == "switch":
                tokens = rest.strip().split()
                if len(tokens) != 1:
                    return "usage: /profile switch <id>"
                pid = tokens[0]
                out = run("switch", ref=pid, chat_key=chat_key)
                if not out.get("ok"):
                    return failed(out, pid)
                profile = out["profile"]
                return (f"this chat now runs as {profile['name']} "
                        f"({profile['id']}).\n"
                        + str(out.get("reply") or ""))
            if verb == "create":
                tokens = rest.strip().split()
                if not tokens:
                    return "usage: /profile create <name> [key=value ...]"
                kwargs = parse_kv(tokens[1:])
                if kwargs is None:
                    return usage
                out = run("create", name=tokens[0], **kwargs)
                if not out.get("ok"):
                    return failed(out)
                profile = out["profile"]
                return (f"created {profile['name']} "
                        f"({profile['id']}).\n"
                        + str(out.get("reply") or ""))
            if verb == "update":
                tokens = rest.strip().split()
                if len(tokens) < 2:
                    return usage
                kwargs = parse_kv(tokens[1:])
                if kwargs is None or not kwargs:
                    return usage
                out = run("update", ref=tokens[0], **kwargs)
                return str(out.get("reply") or "") \
                    if out.get("ok") else failed(out, tokens[0])
            if verb == "set":
                tokens = rest.strip().split(None, 2)
                if len(tokens) < 3:
                    return usage
                value: Any = tokens[2]
                if tokens[1].lower() == "fallback_chain":
                    value = [c.strip() for c in value.split(",")
                             if c.strip()]
                out = run("set", ref=tokens[0], field=tokens[1],
                          value=value)
                return str(out.get("reply") or "") \
                    if out.get("ok") else failed(out, tokens[0])
            if verb == "delete":
                tokens = rest.strip().split()
                if len(tokens) != 1:
                    return "usage: /profile delete <id>"
                pid = tokens[0]
                out = run("delete", ref=pid, confirm=True)
                if not out.get("ok"):
                    return failed(out, pid)
                return f"deleted profile {out['deleted']}."
            if verb == "search":
                if not rest.strip():
                    return "usage: /profile search <words>"
                out = run("search", query=rest.strip(),
                          chat_key=chat_key)
                return str(out.get("reply") or "") \
                    if out.get("ok") else failed(out)
            if verb in ("status", "active"):
                if rest.strip():
                    return usage
                out = run(verb, chat_key=chat_key)
                return str(out.get("reply") or "") \
                    if out.get("ok") else failed(out)
            if verb in ("home", "actions", "export",
                        "capabilities", "doctor", "health",
                        "metrics", "learning", "lanes",
                        "department", "qa"):
                fields = {}
                if rest.strip():
                    if verb in ("actions", "capabilities",
                                "department"):
                        fields["query"] = rest.strip()
                    else:
                        return usage
                out = run(verb, **fields)
                return str(out.get("reply") or "") \
                    if out.get("ok") else failed(out)
            return usage
        except Exception as exc:  # noqa: BLE001 - profiles never break chat
            return f"profiles failed: {type(exc).__name__}"

    def _control_prefs(self, tail: str, *, chat_key: str = "") -> str:
        """Preferences: /prefs list|show|like|dislike|rank|signals|learn.

        Wave 229: every verb delegates to the one composed
        ``preferences_query`` over the home's
        data/preferences.sqlite; legacy text shapes are rebuilt
        here, and plain-words parity verbs (status/actions/search/
        weights/adapters/capabilities/config/health/record/score/
        clear) speak the same query on Telegram and WhatsApp.
        Reads create nothing; a like/dislike records an explicit
        signal (approve/disapprove deltas are the owner's
        ``NM_PREFS_*`` knobs, never hardcoded here); weights start
        at zero and only move on real signals.  Owner-only: the
        kind is absent from PUBLIC_COMMANDS, so caller_may_run
        denies non-owners before this runs.
        """
        from ...preferences.query import preferences_query
        from ...preferences.service import parse_pairs

        usage = ("usage: /prefs list | show <domain> | like <domain> "
                 "| axis:value ... | dislike <domain> | axis:value ... "
                 "| rank <domain> | <label>=axis:value,... | ... "
                 "| signals [domain] [n] | learn | status | search "
                 "<words> | weights [domain] | record <domain> "
                 "approve|disapprove | axis:value | score <domain> "
                 "| axis:value | clear <domain> | actions")
        parts = (tail or "").strip().split(None, 1)
        verb = parts[0].lower().replace("-", "_") if parts else "list"
        rest = parts[1] if len(parts) > 1 else ""

        def run(qaction: str, **fields: Any) -> dict[str, Any]:
            return preferences_query(
                qaction, context=self.context, limit=1_000_000,
                **fields)

        def failed(out: dict[str, Any]) -> str:
            if out.get("error_kind") == "not_found":
                return ("unknown domain — known: books, food, "
                        "games, media, music, news, search, travel")
            return str(out.get("error") or "preferences failed")

        if verb in ("list", ""):
            out = run("list")
            if not out.get("ok"):
                return failed(out)
            lines = ["preferences (learned weights):"]
            any_learned = False
            for row in out["domains"]:
                if row["learned_weights"]:
                    any_learned = True
                lines.append(
                    f"  {row['domain']}: {row['learned_weights']} "
                    f"learned weight(s), {row['signals']} signal(s)")
            if not any_learned:
                lines.append("no learned weights yet — /prefs like "
                             "<domain> | axis:value ... teaches it.")
            return "\n".join(lines)
        if verb == "show":
            domain = rest.strip().split()[0] if rest.strip() else ""
            if not domain:
                return usage
            out = run("show", domain=domain)
            if not out.get("ok"):
                return failed(out)
            lines = [f"{out['domain']} — " + ", ".join(out["axes"])]
            shown = False
            for axis in out["axes"]:
                for value, weight in sorted(
                        out["weights"].get(axis, {}).items()):
                    if weight != 0.0:
                        lines.append(f"  {axis}:{value} "
                                     f"{weight:+.1f}")
                        shown = True
            if not shown:
                lines.append("no learned weights yet — /prefs like "
                             f"{out['domain']} | axis:value ... "
                             "teaches it.")
            return "\n".join(lines)
        if verb in ("like", "dislike", "record", "score"):
            fields = [f.strip() for f in rest.split("|")]
            domain = fields[0] if fields else ""
            approve = verb == "like"
            pair_fields = fields[1:]
            if verb == "record":
                head = domain.split()
                if len(head) != 2 or head[1].lower() not in (
                        "approve", "disapprove", "like", "dislike"):
                    return ("usage: /prefs record <domain> "
                            "approve|disapprove | axis:value ...")
                domain = head[0]
                approve = head[1].lower() in ("approve", "like")
            if not domain:
                return usage
            item = parse_pairs(pair_fields)
            if not item:
                return ("usage: /prefs " + verb + " <domain> "
                        "| axis:value [| axis:value ...]")
            # Legacy chat refusal: an axis the domain does not
            # name is refused before anything is recorded (the
            # service/brain noop shape stays theirs).
            from ...preferences.store import DOMAIN_DESCRIPTORS

            if verb in ("like", "dislike", "record") \
                    and domain in DOMAIN_DESCRIPTORS:
                axes = DOMAIN_DESCRIPTORS[domain]["axes"]
                if any(key not in axes for key in item):
                    return ("unknown axis for " + domain
                            + " — known axes: " + ", ".join(axes))
            qfields: dict[str, Any] = {"domain": domain, "item": item}
            if verb == "record":
                qfields.update(approve=approve, source="chat")
            elif verb in ("like", "dislike"):
                qfields["source"] = "chat"
            out = run(verb, **qfields)
            if not out.get("ok"):
                return failed(out)
            if verb == "score":
                return str(out.get("reply") or "")
            lines = [f"recorded: {out['domain']} — "
                     + ("approve" if out["approve"]
                        else "disapprove")
                     + f" ({float(out['delta'] or 0):+.1f})"]
            for axis, values in sorted(out["updates"].items()):
                for value, weight in sorted(values.items()):
                    lines.append(f"  {axis}:{value} now "
                                 f"{weight:+.1f}")
            if not out["updates"]:
                lines.append("no known axes in the item — nothing "
                             "learned (signal logged).")
            return "\n".join(lines)
        if verb == "rank":
            fields = [f.strip() for f in rest.split("|")]
            domain = fields[0] if fields else ""
            if not domain or len(fields) < 2:
                return ("usage: /prefs rank <domain> "
                        "| <label>=axis:value,... | ...")
            candidates: list[dict[str, Any]] = []
            for index, field in enumerate(fields[1:], 1):
                label, sep, axes_text = field.partition("=")
                if not sep:
                    axes_text = label
                    label = f"candidate {index}"
                pairs = [p.strip() for p in axes_text.split(",")
                         if p.strip()]
                item = parse_pairs(pairs)
                if item is None:
                    return ("bad candidate — use "
                            "axis:value,axis:value")
                item["title"] = label.strip()
                candidates.append(item)
            out = run("rank", domain=domain, candidates=candidates)
            if not out.get("ok"):
                return failed(out)
            lines = [f"ranked ({out['domain']}):"]
            for position, row in enumerate(out["ranked"], 1):
                item = row["item"]
                lines.append(f"  {position}. {item.get('title', '?')} "
                             f"— {row['score']:+.1f}")
            return "\n".join(lines)
        if verb == "signals":
            domain = None
            limit = 5
            for token in rest.split():
                if token.isdigit():
                    limit = int(token)
                    if limit < 1:
                        return usage
                elif domain is None:
                    domain = token
                else:
                    return usage
            qfields = {"domain": domain} if domain else {}
            out = run("signals", **qfields)
            if not out.get("ok"):
                return failed(out)
            rows = out["signals"]
            if not rows:
                return "no signals yet — /prefs like teaches it."
            import datetime as _dt
            import json as _json

            wat = _dt.timezone(_dt.timedelta(hours=1))
            lines = [f"signals ({out['total']}"
                     + (f" — {out['domain']}"
                        if out.get("domain") else "") + "):"]
            for row in rows[-limit:][::-1]:
                when = _dt.datetime.fromtimestamp(
                    float(row.get("created_at") or 0),
                    tz=wat).strftime("%Y-%m-%d %H:%M")
                verdict = ("approve" if row.get("approve")
                           else "disapprove")
                item_text = _json.dumps(
                    row.get("item") or {}, ensure_ascii=False)[:120]
                lines.append(f"  {when} {row.get('domain', '')} "
                             f"{verdict} {row.get('delta', 0.0):+.1f} "
                             f"[{row.get('source', '')}] {item_text}")
            return "\n".join(lines)
        if verb == "learn":
            out = run("learn")
            if not out.get("ok"):
                return failed(out)
            text = (f"learned from the representation ledger: "
                    f"recorded {out.get('recorded', 0)}, "
                    f"skipped {out.get('skipped', 0)}.")
            if not out.get("recorded"):
                text += ("\n  nothing carried a preference domain + "
                         "owner feedback yet — the ledger only learns "
                         "once actions carry metadata.domain and "
                         "feedback is recorded on them.")
            return text
        if verb == "clear":
            domain = rest.strip().split()[0] if rest.strip() else ""
            if not domain:
                return usage
            # The chat verb itself is the owner's explicit erase
            # intent; the query still requires confirm.
            out = run("clear", domain=domain, confirm=True)
            if not out.get("ok"):
                return failed(out)
            return str(out.get("reply") or "")
        if verb == "search":
            if not rest.strip():
                return "usage: /prefs search <words>"
            out = run("search", query=rest.strip())
            if not out.get("ok"):
                return failed(out)
            return str(out.get("reply") or "")
        if verb == "weights":
            domain = rest.strip().split()[0] if rest.strip() else ""
            out = run("weights",
                      **({"domain": domain} if domain else {}))
            if not out.get("ok"):
                return failed(out)
            return str(out.get("reply") or "")
        if verb in ("status", "actions", "adapters",
                    "capabilities", "config", "health", "metrics",
                    "learning", "department", "qa", "doctor"):
            out = run(verb, query=rest.strip()) \
                if verb in ("actions", "adapters",
                            "capabilities") else run(verb)
            if not out.get("ok"):
                return failed(out)
            return str(out.get("reply") or "")
        return usage

    def _presence_watch_store(self) -> Any:
        """PresenceWatchStore on the durable home path."""
        from ...social.presence_watch import PresenceWatchStore

        path = (self.context.settings.home_path / "data"
                / "presence_watch.json")
        return PresenceWatchStore(path)

    def _presence_watch_event(self, platform: str, signal: str, *,
                              user_id: str, username: str = "",
                              name: str = "", episode_id: str = "",
                              group: str = "", ts: float | None = None,
                              online: bool | None = None
                              ) -> list[dict[str, Any]]:
        """One observed presence event: check the watches, deliver
        any alert through the notifier, return the alerts delivered.

        A sensor, not a command: it never raises and never replies
        in the room — a failed delivery is ledgered by the
        notifier, never retried into a storm.  With no watch file
        at all it returns before touching the disk.  ``online``
        carries a Telegram presence transition (True = came online,
        False = went offline); for any other signal it is ignored.
        """
        try:
            from ...social.presence_watch import render_alert
            from ..notifier import notify
        except Exception:  # noqa: BLE001 - a sensor must not break intake
            return []
        try:
            store = self._presence_watch_store()
            if not store.path.exists():
                return []
            if signal == "online" and online is False:
                store.note_offline(platform, user_id=user_id,
                                   username=username, name=name)
                return []
            alert = store.check(
                platform, signal, user_id=user_id, username=username,
                name=name, episode_id=episode_id, group=group, ts=ts)
            if alert is None:
                return []
            title, body = render_alert(alert)
            notify(self.context, "presence_watch", title, body,
                   alert_subject=str(alert.get("label") or ""))
            return [alert]
        except Exception:  # noqa: BLE001 - a sensor must not break intake
            return []

    def _triage_log_store(self) -> Any:
        """TriageLogStore on the durable home path.

        NOT ``_triage_store``: RuntimeSystemMixin owns that name
        for the issue-triage TriageStore, and MRO order silently
        shadowed this one — inbound triage recorded into the
        wrong store type (wave-47 queue, parity MRO gate)."""
        from ...social.triage import TriageLogStore

        path = (self.context.settings.home_path / "data"
                / "triage.json")
        return TriageLogStore(path)

    def _triage_tracker(self) -> Any:
        """RelationshipTracker on the durable home path (cached
        on the host: the tracker loads its JSON once and saves
        on every note, so one instance stays current)."""
        tracker = getattr(self, "_triage_tracker_obj", None)
        if tracker is None:
            from ...social.relationships import RelationshipTracker

            tracker = RelationshipTracker(
                path=str(self.context.settings.home_path / "data"
                         / "social_relationships.json"))
            self._triage_tracker_obj = tracker
        return tracker

    def _triage_inbound(self, message: Any) -> dict[str, Any] | None:
        """Score one inbound message, record it durably, buzz
        when the scorer says so (audit gap R1-3).

        A sensor, not a command: it never raises and never
        replies in the room — a failed delivery is ledgered by
        the notifier, never retried into a storm.  The owner's
        own messages are never triaged (his own words don't page
        him); neither are service events, which never reach this
        beat.  Closeness comes from the relationship tracker —
        and the hook feeds it: ``note_inbound`` has no other
        production caller, so a read-only lookup would score
        everyone 0 forever and the "who" signal would be dead.
        A burst refusal from the notifier is the notifier's own
        dedupe/gate, same as presence watch — never worked
        around here.
        """
        try:
            from ...social.triage import triage_message
            from ..notifier import notify
        except Exception:  # noqa: BLE001 - a sensor must not break intake
            return None
        try:
            platform = str(getattr(message.chat, "platform", "") or "")
            sender_id = str(getattr(message, "sender_id", "") or "")
            sender_name = str(getattr(message, "sender", "") or "")
            meta = getattr(message, "meta", None) or {}
            if meta.get("own_message"):
                return None
            if sender_id:
                try:
                    if self._owner_registry().is_owner(platform,
                                                       sender_id):
                        return None
                except Exception:  # noqa: BLE001 - registry fault:
                    # fall through; an unprovable sender is triaged
                    # like a stranger, never skipped silently
                    pass
            kind = str(getattr(message.chat, "kind", "") or "")
            chat_kind = {"group": "group",
                         "channel": "channel"}.get(kind, "dm")
            # Closeness from the relationship tracker (see the
            # docstring: the hook feeds it, or everyone scores 0).
            closeness = 0.0
            if sender_id:
                try:
                    tracker = self._triage_tracker()
                    person_id = (f"{platform}:{sender_id}"
                                 if platform else sender_id)
                    tracker.note_inbound(person_id,
                                         display_name=sender_name)
                    rel = tracker.get(person_id)
                    if rel is not None:
                        closeness = float(
                            getattr(rel, "closeness", 0.0) or 0.0)
                except Exception:  # noqa: BLE001 - tracker fault:
                    # triage degrades to the message alone; the
                    # record below still lands
                    closeness = 0.0
            score = triage_message(
                message, is_owner=False, closeness=closeness,
                kind=chat_kind,
                mentioned=bool(getattr(message, "mentioned", False)),
                # In a 1:1 DM a reply from the peer answers the
                # owner-or-Devon thread; in a group the replied-to
                # message is unprovable without a ledger lookup,
                # so only DMs claim it.
                reply_to_owner=bool(
                    getattr(message, "reply_to", "")
                    and chat_kind == "dm"),
            )
            store = self._triage_log_store()
            store.record(
                str(getattr(message.chat, "key", "") or ""),
                score.tier, score.score,
                sender=sender_name or sender_id)
            if score.buzz:
                who = sender_name or sender_id or "someone"
                snippet = " ".join(
                    (getattr(message, "text", "") or "").split())
                if len(snippet) > 60:
                    snippet = snippet[:57] + "..."
                title = f"{who}: {snippet}" if snippet else who
                body = (f"{score.tier} ({score.score:.0%}) in "
                        f"{chat_kind} — "
                        + "; ".join(score.reasons))
                notify(self.context, "triage", title, body,
                       alert_subject=who)
            return score.to_dict()
        except Exception:  # noqa: BLE001 - a sensor must not break intake
            return None

    def _control_presence(self, tail: str, *, chat_key: str = "") -> str:
        """Presence watch: /presence watch <contact> [signals] | unwatch
        <contact> [signals] | list | status.

        Census §6 superhuman #4: alert the owner when a named contact
        posts a status, comes online, or joins a channel she follows.
        Owner-only: the kind is absent from PUBLIC_COMMANDS, so
        caller_may_run denies non-owners before this runs.  The
        contact may carry an explicit platform prefix (wa: / tg:);
        without one it is the platform the command arrived on.
        Signals default to every signal the platform supports —
        never an unobservable one.  A WhatsApp online watch is
        refused at add time with the wall named: neither bridge
        forwards contact presence, so it could never fire.
        """
        from ...social.presence_watch import (
            PLATFORM_SIGNALS,
            SIGNALS,
            platform_label,
            unsupported_reason,
        )

        usage = ("usage: /presence watch <contact> [status|online|join ...]"
                 " | unwatch <contact> [status|online|join ...] | list"
                 " | status — watch a contact: wa:234... / tg:@name / a"
                 " name on this surface. Signals default to all the"
                 " platform supports.")
        parts = (tail or "").strip().split(None, 1)
        verb = parts[0].lower() if parts else ""
        rest = parts[1] if len(parts) > 1 else ""
        if verb not in ("watch", "unwatch", "list", "status"):
            return usage
        arrival = str(chat_key or "").split(":", 1)[0].lower() or "telegram"
        if verb == "list":
            store = self._presence_watch_store()
            watches = store.list_watches()
            if not watches:
                return ("no presence watches. /presence watch <contact>"
                        " [status|online|join ...] to add one.")
            lines = [f"watching {len(watches)} contact(s):"]
            for watch in watches:
                signals = ", ".join(watch.get("signals") or [])
                lines.append(
                    f"• {watch.get('contact')} "
                    f"({platform_label(str(watch.get('platform') or ''))})"
                    f": {signals}")
            if store.corrupted is not None:
                lines.append(
                    "note: the watch list was reset — a corrupt file "
                    f"was quarantined at {store.corrupted}.")
            lines.append(
                "Telegram story watches fire when status saving is on"
                " (the toggle that preserves stories).")
            return "\n".join(lines)
        if verb == "status":
            lines = ["presence watch — what can fire where:"]
            for platform in ("whatsapp", "telegram"):
                live = ", ".join(PLATFORM_SIGNALS[platform])
                lines.append(
                    f"• {platform_label(platform)}: {live}")
            lines.append(
                "WhatsApp online can't be watched: "
                + unsupported_reason("whatsapp", "online"))
            lines.append(
                "Telegram story watches fire when status saving is on.")
            store = self._presence_watch_store()
            lines.append(
                f"{len(store.list_watches())} watch(es) stored.")
            if store.corrupted is not None:
                lines.append(
                    "note: the watch list was reset — a corrupt file "
                    f"was quarantined at {store.corrupted}.")
            return "\n".join(lines)
        tokens = (rest or "").strip().split()
        if not tokens:
            return usage
        contact = tokens[0]
        platform = arrival
        for prefix, name in (("wa:", "whatsapp"), ("tg:", "telegram"),
                             ("whatsapp:", "whatsapp"),
                             ("telegram:", "telegram")):
            if contact.lower().startswith(prefix):
                platform = name
                contact = contact[len(prefix):]
                break
        if not contact:
            return usage
        signals = [str(t).lower() for t in tokens[1:]]
        unknown = [s for s in signals if s not in SIGNALS]
        if unknown:
            return ("unknown signal(s): " + ", ".join(unknown)
                    + " — signals are " + ", ".join(SIGNALS) + ".")
        store = self._presence_watch_store()
        if verb == "watch":
            watch, refused = store.add_watch(platform, contact, signals)
            if watch is None:
                reasons = "; ".join(
                    f"{sig}: {reason}" for sig, reason in refused)
                return f"can't watch {contact}: {reasons}"
            out = (f"watching {watch['contact']} on "
                   f"{platform_label(platform)} for "
                   f"{', '.join(watch['signals'])}.")
            for sig, reason in refused:
                out += f"\n{sig} not watched: {reason}"
            return out
        removed = store.remove_watch(platform, contact,
                                     signals or None)
        if not removed:
            return f"no watch for {contact} on {platform_label(platform)}."
        if signals:
            return (f"stopped watching {contact} for "
                    f"{', '.join(signals)} on {platform_label(platform)}.")
        return (f"stopped watching {contact} on "
                f"{platform_label(platform)}.")

    def _publicface_store(self) -> Any:
        """PublicPageStore on the resolved home (wave 220: the
        same explicit > context > NM_HOME > ~/.nomorals seam the
        brain tool, CLI and endpoint use — a blank/garbage home
        never becomes a relative or in-memory store)."""
        from ...tools.publicface import publicface_store

        return publicface_store(self.context)

    def _record_publicface_page(self, page: Any) -> None:
        """Persist a published page so the /p/ route serves it.

        One row per slug: a re-publish replaces the previous page
        instead of stacking a second row under the same slug.
        """
        store = self._publicface_store()
        existing = store.get_by_slug(page.slug)
        if existing is not None and existing.id != page.id:
            store.remove(existing.id)
        store.put(page)

    def _discard_publicface_slug(self, slug: str) -> None:
        """Drop the stored page for a slug, if one is there.

        A removed show/episode must stop serving immediately — the
        /p/ route reads this same store, so dropping the row is the
        unpublish. No page under the slug is a no-op.
        """
        store = self._publicface_store()
        existing = store.get_by_slug(slug)
        if existing is not None:
            store.remove(existing.id)

    def _resolve_publicface(self, store: Any, ref: str) -> Any:
        """Exact id, else unique id-prefix, else None.

        An empty ref resolves nothing (wave 220: it used to
        prefix-match the only page)."""
        if not isinstance(ref, str) or not ref.strip():
            return None
        ref = ref.strip()
        if ref in store.pages:
            return store.pages[ref]
        matches = [p for pid, p in store.pages.items()
                   if pid.startswith(ref)]
        return matches[0] if len(matches) == 1 else None

    def _control_publicface(self, tail: str, *, chat_key: str = "") -> str:
        """Public face: /publicface status|home|actions|packs|list|draft|approve|publish|unpublish|remove|show|scan|public.

        Wave 220: every verb delegates to the same
        ``run_publicface``/``publicface_query`` the brain tool,
        ``nm publicface`` CLI and ``/v1/devon/publicface``
        endpoint drive — no second gate, store or wording here.
        Owner-only: the kind is absent from PUBLIC_COMMANDS, so
        caller_may_run denies non-owners before this runs.
        Approving IS the approval — drafting never publishes, and
        the gate still refuses content carrying private-data
        markers. The link a published page gets (/p/<slug>)
        resolves only while the API server runs — ``status``
        probes it and says so, and an approve while the server
        is down says the page is stored public, not live.
        """
        from ...tools.publicface import run_publicface

        usage = ("usage: /publicface status | home | actions | packs "
                 "| list | draft <pack> | <title> | <content> | "
                 "approve <id> | publish <id> | unpublish <id> | "
                 "remove <id> | show <id> | scan <text> | public")
        if not isinstance(tail, str):
            return usage
        parts = tail.strip().split(None, 1)
        verb = parts[0].lower() if parts else "list"
        rest = parts[1] if len(parts) > 1 else ""
        if verb == "draft":
            fields = [f.strip() for f in rest.split("|", 2)]
            pack = fields[0] if fields else ""
            title = fields[1] if len(fields) > 1 else ""
            content = fields[2] if len(fields) > 2 else ""
            if not pack or not title or not content:
                return ("usage: /publicface draft <pack> | <title> | "
                        "<content>")
            return run_publicface(
                self.context, action="draft", target=pack,
                title=title, text=content)
        if verb in ("status", "home", "actions", "packs", "list",
                    "public", "scan"):
            return run_publicface(
                self.context, action=verb, target=rest)
        if verb in ("approve", "publish"):
            # The verb itself is the owner's approval in chat.
            return run_publicface(
                self.context, action=verb, target=rest,
                approve=True)
        if verb in ("unpublish", "remove", "show"):
            return run_publicface(
                self.context, action=verb, target=rest)
        return usage

    def _control_account(self, tail: str, *, chat_key: str = "") -> str:
        """Accounts in chat — the vault/creator/manager, read surface.

        Slice 5 (census #4): the vault, creator and manager had a
        CLI but no chat surface and no brain tool. Chat gets the read
        verbs — status / list / health / pending / default / profiles
        / profile / identity — over the same ``accounts_tool`` Devon
        calls. Mutations (create / rotate / resume / cancel /
        deactivate / delete) are refused here with the exact tool/CLI
        call: chat never takes a password and never mutates an
        account. Owner-only: the kind is absent from PUBLIC_COMMANDS,
        so caller_may_run denies non-owners before this runs. No
        secret is ever rendered.
        """
        from ...tools.accounts import accounts_tool

        usage = ("usage: /account status | list [service] | health | "
                 "pending [service] | default <service> | profiles | "
                 "profile <name> | identity | config [show|cap "
                 "<n|unlimited>|auto-confirm on|off|force-new on|off|"
                 "name-shape realistic|disposable]")
        parts = (tail or "").strip().split(None, 1)
        verb = parts[0].lower() if parts else "status"
        rest = parts[1] if len(parts) > 1 else ""
        # Wave 59: /account config … — the owner's standing account
        # choices (cap incl. unlimited, standing persona
        # authorization, force-new default, persona name shape).
        # Config only: chat still never takes a password and never
        # creates/mutates an account itself.
        from ...social.chat.owner_config_command import (
            OwnerConfigContext, handle_owner_config_command,
            is_account_config_tail)
        if is_account_config_tail(tail):
            _res = handle_owner_config_command(
                "account", tail,
                OwnerConfigContext(
                    is_owner=True,
                    db=getattr(self.context, "db", None)))
            if _res is not None:
                return self._owner_config_reply(_res)
        if verb in ("create", "rotate", "resume", "cancel",
                    "deactivate", "delete", "store", "login"):
            return (f"/account {verb} is not a chat verb — mutations "
                    "stay on the `accounts` brain tool or `nm account` "
                    f"(e.g. accounts {verb} confirm=true). Chat never "
                    "takes a password and never mutates an account.")
        if verb == "status":
            out = accounts_tool("status", {}, self.context)
            if not out.get("unlocked"):
                return ("account vault: locked — "
                        f"{out.get('locked_reason', 'no credential opened it')}")
            stats = out.get("stats") or {}
            return (f"account vault: unlocked — "
                    f"{stats.get('active_credentials', 0)} active "
                    f"credential(s) across "
                    f"{len(stats.get('services', {}))} service(s), "
                    f"{stats.get('expired_credentials', 0)} expired, "
                    f"{out.get('pending_checkpoints', 0)} checkpoint(s) "
                    f"pending, {len(out.get('profiles', []))} profile(s)")
        if verb == "list":
            out = accounts_tool(
                "list", {"service": rest.strip() or None}, self.context)
            if not out.get("ok"):
                return f"account list failed: {out.get('error')}"
            rows = out.get("accounts") or []
            if not rows:
                return "no accounts stored yet."
            lines = [f"accounts ({len(rows)}):"]
            for row in rows:
                lines.append(
                    f"  {row['service']}/{row['username']} "
                    f"({row['credential_type']})"
                    + (" [expired]" if row.get("is_expired") else "")
                    + ("" if row.get("is_active") else " [inactive]"))
            if out.get("truncated"):
                lines.append(f"… truncated — {out.get('note', '')}")
            return "\n".join(lines)
        if verb == "health":
            out = accounts_tool("health", {}, self.context)
            if not out.get("ok"):
                return f"account health failed: {out.get('error')}"
            issues = out.get("issues") or []
            if not issues:
                return "account health: no issues (local checks)."
            lines = [f"account health: {len(issues)} issue(s):"]
            for issue in issues:
                if isinstance(issue, dict):
                    lines.append(
                        f"  - {issue.get('service', '')}/"
                        f"{issue.get('username', '')}: "
                        f"{issue.get('message', issue.get('type', ''))}"
                        f" [{issue.get('severity', '')}]")
                else:
                    lines.append(f"  - {issue}")
            return "\n".join(lines)
        if verb == "pending":
            out = accounts_tool(
                "pending",
                {"service": rest.strip() or None}, self.context)
            if not out.get("ok"):
                return f"account pending failed: {out.get('error')}"
            rows = out.get("pending") or []
            if not rows:
                return "no checkpoints pending."
            lines = [f"pending checkpoints ({len(rows)}):"]
            for row in rows:
                lines.append(f"  {row.get('id')}: {row.get('title', '')} "
                             f"({row.get('kind', '')})")
            return "\n".join(lines)
        if verb == "default":
            service = rest.strip()
            if not service:
                return "usage: /account default <service>"
            out = accounts_tool("default", {"service": service},
                                self.context)
            if not out.get("ok"):
                return f"account default failed: {out.get('error')}"
            current = out.get("default")
            return (f"default for {service}: {current or '(not set)'}")
        if verb == "profiles":
            out = accounts_tool("profiles", {}, self.context)
            if not out.get("ok"):
                return f"account profiles failed: {out.get('error')}"
            rows = out.get("profiles") or []
            if not rows:
                return "no account profiles yet."
            lines = [f"profiles ({len(rows)}):"]
            for row in rows:
                creds = ", ".join(
                    f"{c['service']}/{c['username']}"
                    for c in row.get("credentials") or [])
                lines.append(f"  {row['name']}"
                             + (f" — {creds}" if creds else ""))
            return "\n".join(lines)
        if verb == "profile":
            name = rest.strip()
            if not name:
                return "usage: /account profile <name>"
            out = accounts_tool("profile", {"name": name}, self.context)
            if not out.get("ok"):
                return f"account profile failed: {out.get('error')}"
            creds = out.get("credentials") or []
            lines = [f"profile {out.get('name')}:"]
            for c in creds:
                lines.append(f"  {c['service']}/{c['username']}")
            if not creds:
                lines.append("  (no credentials)")
            return "\n".join(lines)
        if verb == "identity":
            out = accounts_tool("identity", {}, self.context)
            if not out.get("ok"):
                return f"account identity failed: {out.get('error')}"
            ident = out.get("identity") or {}
            if not ident:
                return ("no owner identity recorded yet — account "
                        "creation needs one (accounts identity "
                        "name=… email=…).")
            return (f"owner identity: {ident.get('name', '')} "
                    f"<{ident.get('email', '')}>")
        return usage

    def _control_decisions(self, tail: str, *, chat_key: str = "") -> str:
        """The decision journal: /decisions list|add|resolve|show|review|calibration|whatif|rfc.

        Census #20: delegates to decisions.service (the one
        implementation chat / CLI / brain share); the reply is the
        designed frame with actions, wrapped with tappable
        What-if buttons for open decisions with options. The what-if
        comparison runs through planning.counterfactual against the
        live world graph and never writes.
        """
        from ...decisions.service import (
            DecisionService,
            buttons_for_decisions,
            handle_decisions_command,
        )
        from ...social.chat.tgbot_buttons import actionable

        try:
            svc = DecisionService(
                home=self.context.settings.home_path)
        except Exception:  # noqa: BLE001 - named, never echoed
            return "decisions unavailable"
        text = handle_decisions_command(tail or "", svc)
        verb = (tail or "").strip().split(None, 1) \
            if isinstance(tail, str) else []
        verb = verb[0].lower() if verb else "list"
        if verb in ("list", "open", "", "add", "resolve", "show",
                    "search", "calibration"):
            try:
                rows = [{"id": d.id, "decision": d.decision,
                         "status": d.status,
                         "options": list(d.options)}
                        for d in svc.journal.open_decisions()]
                return actionable(text, buttons_for_decisions("list", rows))
            except Exception:  # noqa: BLE001 — buttons never fail a command
                return text
        return text

    def _control_backup(self, tail: str, *, chat_key: str = "") -> str:
        """Both backup systems, labelled: /backup status | list |
        run [local|coordinator] | ship | drill [id] |
        verify [local|coordinator] [id] | key [show].

        ``coordinator`` (default for run/verify/drill) is the encrypted
        offsite generation pipeline; ``local`` is the BackupManager
        snapshot system. The system is named in every reply so a
        verify can never silently target the wrong one. ``key``
        generates the vault backup key the coordinator needs and
        prints it ONCE for the offline copy; ``key show`` prints the
        stored key. Restore is NOT a chat verb: it replaces live
        data, so it stays with ``nm backup --restore`` (local, safety
        copy) and the coordinator RESTORE.md recipe.
        """
        from ...backup.manifest import (
            MANIFEST_NAME,
            load_manifest,
            verify_manifest_files,
        )
        from ...backup.verify import verify_database_file

        parts = (tail or "").strip().split(None, 1)
        verb = parts[0].lower() if parts else "status"
        rest = parts[1] if len(parts) > 1 else ""
        if verb == "key":
            return self._control_backup_key(rest)
        if verb in ("run", "ship", "list", "drill"):
            return self._control_backup_action(verb, rest)
        if verb == "verify" and rest.strip().lower().startswith("local"):
            return self._control_backup_action("verify", rest)
        if verb not in ("status", "verify"):
            return ("usage: `/backup status` — both systems, labelled\n"
                    "       `/backup list [local|coordinator]`\n"
                    "       `/backup run` — coordinator generation now (encrypted offsite)\n"
                    "       `/backup run local` — local snapshot now\n"
                    "       `/backup drill [id]` — coordinator restore drill\n"
                    "       `/backup verify [local|coordinator] [id]`\n"
                    "       `/backup key` — generate the vault backup key (shown ONCE)\n"
                    "       `/backup key show` — print the stored key")
        backup_dir = self.context.settings.backup_dir
        gens: list[str] = []
        if backup_dir.is_dir():
            gens = sorted(p.name for p in backup_dir.iterdir()
                          if p.is_dir() and p.name.startswith("backup-"))
            _named = rest.strip()
            if verb == "verify" and _named and \
                    _named.lower() != "coordinator":
                gens = [g for g in gens if g == _named]
        latest_manifest: dict[str, Any] | None = None
        latest_error = ""
        if gens:
            try:
                latest_manifest = load_manifest(
                    backup_dir / gens[-1] / MANIFEST_NAME)
            except Exception as exc:  # noqa: BLE001 - bad manifest is a finding
                latest_error = str(exc)
        db_path = self.context.settings.db_path
        try:
            db = verify_database_file(db_path)
        except Exception as exc:  # noqa: BLE001 - unreadable DB is a finding
            db = {"integrity": f"UNREADABLE ({exc})", "tables": -1,
                  "schema_version": -1, "row_counts": {}}
        if verb == "status":
            lines = [f"backups in {backup_dir}: {len(gens)} generation(s) "
                     "[coordinator = encrypted offsite]"]
            if gens:
                lines.append(f"  latest: {gens[-1]}")
            if latest_manifest is not None:
                lines.append(
                    f"  manifest: {latest_manifest.get('backup_id')} · "
                    f"{latest_manifest.get('file_count')} files · "
                    f"{latest_manifest.get('total_encrypted_bytes')} encrypted bytes · "
                    f"{latest_manifest.get('created_utc')}")
            elif latest_error:
                lines.append(f"  latest manifest UNREADABLE: {latest_error}")
            lines.append(
                f"database: integrity={db['integrity']} · "
                f"{db['tables']} tables · schema v{db['schema_version']}")
            try:
                from ...storage.health import _local_backups
                import time as _time

                local = _local_backups(backup_dir, _time.time())
                lines.append(
                    f"local snapshots [BackupManager]: "
                    f"{local['count']} generation(s)"
                    + (f", latest {local['latest']}"
                       if local.get("latest") else ""))
            except Exception:  # noqa: BLE001 - status never crashes
                pass
            lines.append("copyable: `/backup list` · `/backup run` · "
                         "`/backup run local` · `/backup verify` · "
                         "`/backup verify local` · `/storage backups`")
            return "\n".join(lines)
        # verify
        lines = [f"[coordinator] database {db_path}: integrity={db['integrity']} · "
                 f"{db['tables']} tables · schema v{db['schema_version']}"]
        counts = db.get("row_counts") or {}
        if counts:
            lines.append("row counts: " + ", ".join(
                f"{k}={v}" for k, v in list(counts.items())[:12]))
        if latest_manifest is not None and gens:
            problems = verify_manifest_files(
                backup_dir / gens[-1], latest_manifest)
            if problems:
                lines.append("manifest file problems:")
                lines.extend(f"  - {p}" for p in problems[:10])
            else:
                lines.append(
                    f"manifest files OK ({latest_manifest.get('file_count')} files)")
        elif latest_error:
            lines.append(f"latest manifest UNREADABLE: {latest_error}")
        else:
            lines.append("no backup generations to verify yet.")
        return "\n".join(lines)

    def _control_backup_key(self, rest: str) -> str:
        """Generate or show the vault backup key — /backup key [show].

        The daily backup job fails without this key (2026-11-21: the
        job paged every morning with ``BackupKeyError`` and the setup
        path was unreachable from chat — the failure named Python
        functions, not a command).  ``/backup key`` generates the key
        on this box and stores it in the vault, printing the base64
        ONCE for the offline copy.  It REFUSES when a key already
        exists — rotating would orphan every existing generation.
        ``/backup key show`` prints the stored key for that same
        offline copy.  The key itself is never logged; the reply is
        the owner's only copy of it.  Owner-only via the /backup
        gating (caller_may_run) — the verb inherits it.
        """
        import base64

        from ...accounts.vault import open_vault
        from ...backup.errors import KEY_LOSS_WARNING, BackupKeyError
        from ...backup.protect import (
            generate_backup_key,
            load_backup_key,
            store_backup_key,
        )

        words = (rest or "").strip().split(None, 1)
        show = bool(words) and words[0].lower() == "show"
        vault = open_vault(self.context.db, context=self.context,
                           actor="backup")
        if show:
            try:
                key = load_backup_key(vault)
            except BackupKeyError as exc:
                return (f"no backup key in the vault ({exc}). Run "
                        "/backup key to generate one.")
            return ("stored backup key (base64) — keep the offline copy:\n"
                    f"{base64.b64encode(key).decode('ascii')}\n"
                    f"{KEY_LOSS_WARNING}")
        try:
            load_backup_key(vault)
        except BackupKeyError:  # noqa: S110 -- deliberate fallback, value/default below governs
            pass  # absent — generate below
        else:
            return ("a backup key is already stored in the vault — "
                    "refusing to generate a second one. Rotating would "
                    "orphan every existing generation. Use /backup key "
                    "show to print the stored key for your offline copy.")
        key = generate_backup_key()
        store_backup_key(vault, key)
        return ("backup key generated and stored in the vault.\n"
                "key (base64, shown ONCE — copy it now):\n"
                f"{base64.b64encode(key).decode('ascii')}\n"
                f"{KEY_LOSS_WARNING}")

    def _control_backup_action(self, verb: str, rest: str) -> str:
        """``/backup run|ship|list|drill|verify local`` — labelled systems.

        ``run``/``ship``/``drill`` target the coordinator unless the
        word ``local`` is present; ``list`` shows both unless narrowed.
        Restore is intentionally absent (see _control_backup).
        """
        words = (rest or "").strip().split()
        lowered = [w.lower() for w in words]
        system = "local" if "local" in lowered else "coordinator"
        named = next((w for w in words
                      if w.lower() not in ("local", "coordinator")), "")
        settings = self.context.settings
        db = getattr(self.context, "db", None)
        try:
            if verb == "list":
                from ...storage.health import storage_health

                if db is None:
                    return "backup list unavailable: no database here."
                backups = storage_health(db, settings)["backups"]
                lines = ["╭─ 💾 backups (both systems, labelled) ─────"]
                for key in ("coordinator", "local"):
                    if lowered and key not in lowered and \
                            any(w in ("local", "coordinator")
                                for w in lowered):
                        continue
                    info = backups[key]
                    lines.append(
                        f"│ [{key}] {info['count']} generation(s)")
                    for gen in info["generations"][-5:]:
                        lines.append(f"│   {gen['name']} "
                                     f"({gen['size']:,} bytes)")
                lines.append("├─ actions ─────────────")
                for cmd in ("/backup run", "/backup run local",
                            "/backup verify", "/backup verify local",
                            "/storage backups"):
                    lines.append(f"│ `{cmd}`")
                lines.append("╰─────────────────────────────────")
                return "\n".join(lines)
            if verb in ("run", "ship") and system == "local":
                from ...storage.health import local_backup_manager

                if db is None:
                    return "local backup unavailable: no database here."
                # (slice 37) the local snapshot reports itself and
                # stops before it starts on cancel.
                from ...core.jobs import job_hooks

                report, cancelled = job_hooks()
                if cancelled():
                    return ("🛑 stopped — local snapshot not started.")
                report("backup: taking the local snapshot…")
                manager = local_backup_manager(db, settings)
                info = manager.create(label="chat")
                removed = manager.rotate()
                return (f"[local] snapshot created: {info.name} "
                        f"({info.size:,} bytes, schema "
                        f"v{info.schema_version})"
                        + (f"; rotated out {len(removed)}" if removed
                           else "")
                        + "\ncopyable: `/backup verify local` · "
                          "`/backup list local`")
            if verb == "verify" and system == "local":
                from ...storage.health import local_backup_manager

                if db is None:
                    return "local verify unavailable: no database here."
                from ...core.jobs import job_hooks

                report, _cancelled = job_hooks()
                report("backup: verifying the local snapshot…")
                manager = local_backup_manager(db, settings)
                target = None
                if named:
                    target = next((b for b in manager.list()
                                   if b.name == named
                                   or b.snapshot_id == named), None)
                    if target is None:
                        return f"[local] no snapshot named {named!r}."
                problems = manager.verify(target)
                name = target.name if target else (
                    manager.latest().name if manager.latest() else "none")
                if problems:
                    return (f"[local] verify {name}: PROBLEMS\n"
                            + "\n".join(f"  - {p}" for p in problems))
                return f"[local] verify {name}: OK (restore-checked)"
            # coordinator run / ship / drill
            from ...tools.backup import _build_coordinator

            # (slice 37) the coordinator pipeline reports each stage
            # to the running chat job and stops between stages on
            # cancel — see BackupCoordinator.run_backup / run_drill.
            from ...core.jobs import job_hooks

            report, cancelled = job_hooks()
            coordinator = _build_coordinator(self.context)
            if verb == "drill":
                try:
                    report("backup: starting the restore drill…")
                    drill_report = coordinator.run_drill(
                        backup_id=named, progress=report, cancel=cancelled)
                except Exception as exc:  # noqa: BLE001 - a stopped drill is a stop
                    if "stopped before it started" in str(exc):
                        return (f"[coordinator] restore drill 🛑 stopped — "
                                f"{exc}")
                    raise
                mark = "✅" if drill_report.ok else "⛔"
                return (f"[coordinator] restore drill {mark} "
                        f"{drill_report.summary()}\n"
                        "copyable: `/backup status` · `/backup run`")
            report("backup: starting the coordinator generation…")
            result = coordinator.run_backup(label="chat", progress=report,
                                            cancel=cancelled)
            state = ("shipped" if result.get("shipped") else
                     "queued in outbox" if result.get("queued")
                     else "done")
            stopped = ""
            if result.get("cancelled"):
                stopped = (f"\n🛑 stopped after {result.get('stopped_after', '?')} — "
                           f"{result.get('reason', '')}")
            return (f"[coordinator] generation "
                    f"{result.get('backup_id')}: {state} "
                    f"({result.get('total_encrypted_bytes', 0):,} "
                    f"encrypted bytes)"
                    + (f" — {result['reason']}"
                       if result.get("reason") and not result.get("cancelled")
                       else "")
                    + stopped
                    + "\ncopyable: `/backup verify` · `/backup drill` · "
                      "`/backup list`")
        except Exception as exc:  # noqa: BLE001 - report, never crash chat
            hint = ""
            if system == "coordinator" and verb in ("run", "ship", "drill"):
                hint = (" (coordinator needs the vault backup key — "
                        "`/backup key` sets it up; `/backup run local` "
                        "needs no key)")
            return f"[{'local' if system == 'local' else 'coordinator'}] " \
                   f"backup {verb} failed: {exc}{hint}"
