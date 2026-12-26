"""Chat control for /iddocs — one front door over nomorals.identity.

Wave 231: every verb delegates to the one composed
``identity_query`` (the same query the brain ``iddocs`` tool,
``nm iddocs`` and ``GET/POST /v1/devon/identity`` use); legacy
text shapes are rebuilt here, and plain-words parity verbs
(show/search/status/actions/home/config/capabilities/doctor/
health/metrics/learning/lanes/department/qa/update/delete/
remind) speak the same query on Telegram and WhatsApp, which
share this handler.

Never raises. Owner-only (the runtime gates the command; the
tracker itself also refuses non-owner calls).

Usage:
    /iddocs list
    /iddocs add <type> <expiry YYYY-MM-DD> <vault:ref> [country]
    /iddocs expiring [days]
    /iddocs overdue
    /iddocs renew <id>
    /iddocs show <id> · /iddocs search <words> · /iddocs status
    /iddocs update <id> expiry=YYYY-MM-DD [country=..] [notes=..]
    /iddocs delete <id> · /iddocs remind [days] · /iddocs actions

Only vault *references* are stored (``vault:...``) — never a raw
document number; the query refuses anything else before the
store is touched and never echoes it. Document ids are printed
because the owner must quote one back to act on it (renew) —
the designed quote-back exception to the no-internal-ids rule.
"""

from __future__ import annotations

from typing import Any

from ..core.logging_setup import get_logger
from ..core.tool_render import describe_exc

_log = get_logger(__name__)

__all__ = ["control_iddocs", "IDDOCS_USAGE"]


def IDDOCS_USAGE() -> str:
    return (
        "🪪 /iddocs — identity document expiry tracker (owner-only)\n"
        "  /iddocs list — every tracked document, soonest expiry first\n"
        "  /iddocs add <passport|visa|licence|id_card|permit|other> "
        "<expiry YYYY-MM-DD> <vault:reference> [country]\n"
        "  /iddocs expiring [days] — what needs action soon (default 90)\n"
        "  /iddocs overdue — already expired\n"
        "  /iddocs renew <id> — the renewal checklist for a document\n"
        "  /iddocs show <id> · /iddocs search <words> · "
        "/iddocs status · /iddocs actions\n"
        "  /iddocs update <id> expiry=YYYY-MM-DD [country=..] "
        "[notes=..] · /iddocs delete <id> · /iddocs remind [days]\n"
        "Only the vault reference is stored — never the document number."
    )


def _fmt_doc(doc: dict[str, Any]) -> str:
    if doc["state"] == "overdue":
        when = f"EXPIRED {-doc['days_left']}d ago"
    elif doc["state"] == "expires_today":
        when = "expires today"
    else:
        when = f"{doc['days_left']}d left"
    country = (f" · {doc['issuing_country']}"
               if doc.get("issuing_country") else "")
    return (f"  {doc['id']}: {doc['doc_type']}{country} — expires "
            f"{doc['expiry_date']} ({when}) · {doc['number_ref']}")


def _owner_id(context: Any, platform: str, sender_id: str) -> str:
    """The OwnerRegistry identity for a verified owner sender.

    When the sender is a verified owner on this platform, the
    document binds to the registry's canonical stored identity for
    them (e.g. the telegram id on file) instead of the literal
    ``"owner"``; otherwise the literal stays (no registry identity
    on file, or the sender is not verified — the runtime already
    gates ``/iddocs`` to operators, so this is a binding, not a
    gate). Legacy rows stored under ``"owner"`` stay readable: the
    list verbs read the whole owner-only tracker, they never filter
    by id.
    """
    try:
        from ..social.chat.owner_system import (
            canon_platform, default_registry, same_person)
        settings = getattr(context, "settings", None)
        home = (getattr(settings, "home_path", None)
                or getattr(settings, "workspace_dir", None))
        if not home or not platform or not sender_id:
            return "owner"
        registry = default_registry(home)
        plat = canon_platform(platform)
        for bound in registry.identities(plat):
            if same_person(plat, bound, sender_id):
                return str(bound)
        return "owner"
    except Exception:  # noqa: BLE001 - binding never breaks the surface
        return "owner"


def control_iddocs(tail: str, context: Any = None, chat: Any = None,
                   sender_id: str = "", sender: str = "",
                   chat_key: str = "", platform: str = "") -> str:
    """``/iddocs`` — identity document tracker surface. Never raises."""
    try:
        if tail is not None and not isinstance(tail, str):
            return IDDOCS_USAGE()
        return _control_iddocs(
            tail or "", context,
            owner_id=_owner_id(context, platform, sender_id))
    except Exception as exc:  # noqa: BLE001 — never raise from chat
        _log.warning("iddocs failed", exc_info=True)
        return f"Identity documents hit an error ({describe_exc(exc)})."


def _control_iddocs(tail: str, context: Any, *,
                    owner_id: str = "owner") -> str:
    from .query import identity_query

    raw = tail.strip()
    if not raw or raw.lower() == "help":
        return IDDOCS_USAGE()
    verb, _, rest = raw.partition(" ")
    verb = verb.lower().replace("-", "_")
    rest = rest.strip()

    def run(qaction: str, **fields: Any) -> dict[str, Any]:
        return identity_query(qaction, context=context,
                              limit=1_000_000, **fields)

    def failed(out: dict[str, Any], ref: str = "") -> str:
        if out.get("error_kind") == "not_found" and ref:
            return f"no identity document matches {ref!r} — /iddocs list."
        return str(out.get("error") or "identity failed")

    if verb in ("list", ""):
        out = run("list")
        if not out.get("ok"):
            return failed(out)
        docs = out.get("documents", [])
        if not docs:
            return ("no identity documents tracked yet.\n"
                    + IDDOCS_USAGE())
        lines = [f"🪪 identity documents ({len(docs)}):"]
        lines.extend(_fmt_doc(d) for d in docs)
        return "\n".join(lines)
    if verb == "add":
        parts = rest.split(None, 3)
        if len(parts) < 3:
            return ("usage: /iddocs add <type> <expiry YYYY-MM-DD> "
                    "<vault:reference> [country]")
        doc_type, date_text, number_ref = parts[0], parts[1], parts[2]
        country = parts[3] if len(parts) > 3 else ""
        out = run("add", doc_type=doc_type, expiry=date_text,
                  number_ref=number_ref, country=country,
                  owner_id=owner_id)
        if not out.get("ok"):
            if "expiry" in str(out.get("error")):
                return "expiry must be YYYY-MM-DD."
            return f"couldn't track that document: {out.get('error')}"
        doc = out["document"]
        return (f"tracked 🪪 {doc['doc_type']} (id {doc['id']}) — "
                f"expires {doc['expiry_date']}. "
                "/iddocs expiring watches it from here.")
    if verb in ("expiring", "remind"):
        days = None
        if rest:
            try:
                days = float(rest.split()[0])
            except ValueError:
                return f"usage: /iddocs {verb} [days]"
            if days != days or days in (float("inf"), float("-inf")) \
                    or days < 0:
                return f"usage: /iddocs {verb} [days]"
        if verb == "remind":
            out = run("remind", days=days)
            return str(out.get("reply") or "") \
                if out.get("ok") else failed(out)
        out = run("expiring", days=90.0 if days is None else days)
        if not out.get("ok"):
            return failed(out)
        shown_days = days if days is not None else 90.0
        docs = out.get("documents", [])
        if not docs:
            return f"nothing expires within {shown_days:.0f} days. ✅"
        lines = [f"⏰ expiring within {shown_days:.0f} days "
                 f"({len(docs)}):"]
        lines.extend(_fmt_doc(d) for d in docs)
        lines.append("/iddocs renew <id> for a renewal checklist.")
        return "\n".join(lines)
    if verb == "overdue":
        out = run("overdue")
        if not out.get("ok"):
            return failed(out)
        docs = out.get("documents", [])
        if not docs:
            return "nothing overdue. ✅"
        lines = [f"🔴 overdue documents ({len(docs)}):"]
        lines.extend(_fmt_doc(d) for d in docs)
        return "\n".join(lines)
    if verb in ("renew", "show", "delete"):
        ref = rest.strip()
        if not ref or len(ref.split()) > 1:
            return f"usage: /iddocs {verb} <id> (ids are in /iddocs list)"
        fields: dict[str, Any] = {"ref": ref}
        if verb == "delete":
            fields["confirm"] = True
        out = run(verb, **fields)
        if not out.get("ok"):
            return failed(out, ref)
        if verb == "delete":
            return f"deleted document {out['deleted']}."
        return str(out.get("reply") or "")
    if verb == "search":
        if not rest:
            return "usage: /iddocs search <words>"
        out = run("search", query=rest)
        return str(out.get("reply") or "") \
            if out.get("ok") else failed(out)
    if verb == "update":
        tokens = rest.split()
        if len(tokens) < 2:
            return ("usage: /iddocs update <id> expiry=YYYY-MM-DD "
                    "[country=..] [notes=..] [doc_type=..] "
                    "[number_ref=vault:..] [issued=YYYY-MM-DD]")
        fields = {}
        for token in tokens[1:]:
            key, sep, value = token.partition("=")
            key = key.strip().lower()
            if not sep or key not in (
                    "expiry", "issued", "country", "notes",
                    "doc_type", "number_ref"):
                return ("usage: /iddocs update <id> "
                        "expiry=YYYY-MM-DD [country=..] [notes=..]")
            fields[key] = value.strip()
        out = run("update", ref=tokens[0], **fields)
        return str(out.get("reply") or "") \
            if out.get("ok") else failed(out, tokens[0])
    if verb in ("status", "home", "actions", "config",
                "capabilities", "doctor", "health", "metrics",
                "learning", "lanes", "department", "qa"):
        if rest:
            return IDDOCS_USAGE()
        out = run(verb)
        return str(out.get("reply") or "") \
            if out.get("ok") else failed(out)
    return IDDOCS_USAGE()
