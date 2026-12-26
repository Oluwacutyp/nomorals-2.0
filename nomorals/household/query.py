"""Wave 226 parity composition: ``household_query``.

The household organ (the shared layer over per-person family
state at ``<home>/family`` — shared commitments / calendar /
assets visible to every active member, owner-only append-only
audit, per-person visibility delegated to the family store)
behind one composed query: status/home/actions/commitments/
calendar/assets/members/audit/visible/search reads (paged,
creating nothing) and add/done/reopen/cancel writes
(POST-only, so shared text never rides a query string).  The
brain tool, ``nm household`` CLI and ``/household`` chat verb
delegate to this same query, legacy framed shapes kept.

Owner-context only, exactly like the brain tool: the query
speaks as the roster's first active owner, and an ``actor``
naming anyone else is refused, never honoured (owner
sovereignty / anti-hijack).  The chat handler's owner-gated
``as <person_id>`` viewpoint preview rides the internal
service seam only; endpoint and brain tool never pass it.
Per-person private items are exposed only as the family store
allows the owner to see (``visible``, for audit).

Validation runs before the store is touched; garbage types,
``"false"`` truthiness and falsy-zero laundering (limit 0
widening to every row, due/when 0 dropped as "no date")
refuse or are honoured exactly, and a field that does not
belong to an action is named, never silently ignored.  A
missing household root reads as not-ready and creates
nothing; a symlinked root/store is refused; a damaged store
is named unavailable, never silently emptied; no filesystem
path is echoed outside the explicit ``home`` read, and
caller-sent text is never echoed back in an error.
"""
from __future__ import annotations

import math
import os
import sqlite3
from pathlib import Path
from typing import Any

from .service import (
    HouseholdService, _env_cap, _rows_lines, parse_when,
    render_frame)

__all__ = ["HOUSEHOLD_QUERY_ACTIONS", "household_is_write",
           "household_query", "format_household_query"]

HOUSEHOLD_QUERY_ACTIONS = (
    "status", "home", "actions", "commitments", "calendar",
    "assets", "members", "audit", "visible", "search",
    "add", "done", "reopen", "cancel")
_HQ_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "help": "actions", "list": "commitments",
               "complete": "done", "find": "search"}
_HQ_WRITE_ACTIONS = frozenset(("add", "done", "reopen", "cancel"))
_HQ_SOURCE = (
    "Devon household organ (nomorals.household — the shared "
    "layer over family state under family/, provenance the "
    "household's own shared records; owner-context only)")
_HQ_FIELDS = {
    "query": ("actions", "search"),
    "kind": ("add",),
    "what": ("add",),
    "title": ("add",),
    "name": ("add",),
    "owner_person": ("add",),
    "person_id": ("add", "visible"),
    "commitment_id": ("done", "reopen", "cancel"),
    "actor": HOUSEHOLD_QUERY_ACTIONS,
}
_HQ_TEXT_FIELDS = tuple(_HQ_FIELDS)
_HQ_KINDS = ("commitment", "calendar", "asset")


def household_is_write(action: Any) -> bool:
    """True when the action writes the shared store (POST-only)."""
    if not isinstance(action, str):
        return False
    act = action.strip().lower().replace("-", "_")
    return _HQ_ALIASES.get(act, act) in _HQ_WRITE_ACTIONS


def _home_from_context(context: Any) -> str | None:
    settings = getattr(context, "settings", None) if context else None
    candidates = []
    if settings is not None:
        candidates += [getattr(settings, "home_path", None),
                       getattr(settings, "home", None),
                       getattr(settings, "workspace_dir", None)]
    if context is not None:
        candidates.append(getattr(context, "home", None))
    for home in candidates:
        if isinstance(home, (str, os.PathLike)) \
                and str(home).strip():
            return os.path.expanduser(os.fspath(home).strip())
    return None


def _resolve_home(context: Any, home: Any = None) -> str:
    if isinstance(home, (str, os.PathLike)) and str(home).strip():
        return os.path.expanduser(os.fspath(home).strip())
    from_context = _home_from_context(context)
    if from_context:
        return from_context
    for name in ("NM_HOME", "NOMORALS_HOME"):
        env = (os.environ.get(name) or "").strip()
        if env:
            return os.path.expanduser(env)
    return os.path.expanduser("~/.nomorals")


def _resolve_root(context: Any, home: Any, root: Any) -> Path:
    """Explicit root > NM_HOUSEHOLD_ROOT > <home>/family."""
    if isinstance(root, (str, os.PathLike)) and str(root).strip():
        return Path(os.path.expanduser(os.fspath(root).strip()))
    env = (os.environ.get("NM_HOUSEHOLD_ROOT") or "").strip()
    if env:
        return Path(os.path.expanduser(env))
    return Path(_resolve_home(context, home)) / "family"


def _hq_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _HQ_SOURCE, **extra}
    out["reply"] = format_household_query(out)
    return out


def _hq_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _config() -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, name in (("max_list", "NM_HOUSEHOLD_MAX_LIST"),
                      ("max_audit", "NM_HOUSEHOLD_MAX_AUDIT")):
        try:
            out[key] = _env_cap(name)
            out[key + "_valid"] = True
        except ValueError:
            out[key] = 0
            out[key + "_valid"] = False
    return out


def household_query(action: str = "status", *, query: Any = "",
                    kind: Any = None, what: Any = None,
                    title: Any = None, name: Any = None,
                    owner_person: Any = None,
                    person_id: Any = None,
                    commitment_id: Any = None, due: Any = None,
                    when: Any = None, actor: Any = None,
                    limit: Any = 20, offset: Any = 0,
                    home: Any = None, root: Any = None,
                    context: Any = None, service: Any = None,
                    preview_actor: Any = None) -> dict[str, Any]:
    """Compose the household organ exactly.  ``limit``/``offset``
    page every list with count/total/has_more and no repeat or
    skip.  Validation runs before the store is touched; reads
    create nothing; add/done/reopen/cancel are the writes
    (POST-only).  ``due``/``when`` are epoch seconds (0 is a
    real instant) or ISO text; unparseable text refuses.
    Owner-context only: ``actor`` naming a non-owner refuses.
    ``service`` + ``preview_actor`` are the internal seam for
    the owner-gated chat viewpoint preview; surfaces pass
    home/root/context instead."""
    if action is not None and not isinstance(action, str):
        return _hq_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _HQ_ALIASES.get(raw, raw)
    if action not in HOUSEHOLD_QUERY_ACTIONS:
        return _hq_err(
            "unknown household action — "
            + " | ".join(HOUSEHOLD_QUERY_ACTIONS), action=action)
    for fname, val in (("limit", limit), ("offset", offset)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _hq_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _hq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    for fname, val in (("home", home), ("root", root)):
        if val is not None and (not isinstance(
                val, (str, os.PathLike)) or not str(val).strip()):
            return _hq_err(f"{fname} must be a non-blank path",
                           action=action)
    supplied = {"query": query, "kind": kind, "what": what,
                "title": title, "name": name,
                "owner_person": owner_person,
                "person_id": person_id,
                "commitment_id": commitment_id, "actor": actor}
    for fname in _HQ_TEXT_FIELDS:
        value = supplied[fname]
        if value is None:
            continue
        if not isinstance(value, str):
            return _hq_err(f"{fname} must be a string",
                           action=action)
        if value.strip() and action not in _HQ_FIELDS[fname]:
            return _hq_err(
                f"{fname} does not belong to household {action}",
                action=action)
    query = (query or "").strip()
    kind = (kind or "").strip().lower()
    if kind.endswith("s"):
        kind = kind[:-1]
    what = (what or "").strip()
    title = (title or "").strip()
    name = (name or "").strip()
    owner_person = (owner_person or "").strip() or None
    person_id = (person_id or "").strip() or None
    commitment_id = (commitment_id or "").strip()
    actor = (actor or "").strip() or None
    if preview_actor is not None and service is None:
        return _hq_err("preview is chat-internal", action=action)
    if preview_actor is not None and (
            not isinstance(preview_actor, str)
            or not preview_actor.strip()):
        return _hq_err("preview actor must be an id string",
                       action=action)
    due_ts: float | None = None
    when_ts: float | None = None
    for fname, value in (("due", due), ("when", when)):
        if value is None or (isinstance(value, str)
                             and not value.strip()):
            continue
        if action != "add":
            return _hq_err(
                f"{fname} does not belong to household {action}",
                action=action)
        try:
            parsed = parse_when(value)
        except ValueError:
            return _hq_err(
                f"{fname} not understood — use epoch seconds or "
                "YYYY-MM-DD[ HH:MM]", action=action)
        if fname == "due":
            due_ts = parsed
        else:
            when_ts = parsed
    if action == "search" and not query:
        return _hq_err("search needs a query", action=action)
    if action == "visible" and not person_id:
        return _hq_err("visible needs a person_id", action=action)
    if action in ("done", "reopen", "cancel") \
            and not commitment_id:
        return _hq_err(f"{action} needs a commitment_id",
                       action=action)
    if action == "add":
        kind = kind or "commitment"
        if kind not in _HQ_KINDS:
            return _hq_err(
                "kind must be commitment, calendar or asset",
                action=action)
        text = {"commitment": what or title or name,
                "calendar": title or what or name,
                "asset": name or what or title}[kind]
        if not text:
            return _hq_err(f"add {kind} needs its text",
                           action=action)
        if kind == "calendar" and when_ts is None \
                and due_ts is None:
            return _hq_err(
                "add calendar needs when (ISO or epoch)",
                action=action)
        if kind != "commitment" and due_ts is not None \
                and kind != "calendar":
            return _hq_err(
                f"due does not belong to add {kind}", action=action)
        if kind != "calendar" and when_ts is not None:
            return _hq_err(
                f"when does not belong to add {kind}",
                action=action)
    else:
        text = ""
    resolved_root = _resolve_root(context, home, root)
    needle = query.lower()
    config = _config()

    def base(**extra: Any) -> dict[str, Any]:
        out = {"ok": True, "action": action,
               "source": _HQ_SOURCE, "config": config, **extra}
        out["reply"] = format_household_query(out)
        return out

    svc = service
    own_svc = False
    try:
        if action == "home":
            return base(home=_resolve_home(context, home),
                        root_exists=resolved_root.is_dir()
                        and not resolved_root.is_symlink(),
                        store="family/household_shared.db",
                        store_exists=(
                            resolved_root
                            / "household_shared.db").is_file())
        if action == "actions":
            rows = [{"name": act,
                     "write": act in _HQ_WRITE_ACTIONS}
                    for act in HOUSEHOLD_QUERY_ACTIONS
                    if needle in act]
            page, paging = _hq_page(rows, limit, offset)
            return base(catalogue=page, post_only=sorted(
                _HQ_WRITE_ACTIONS), **paging)
        if svc is None:
            if resolved_root.is_symlink() or (
                    resolved_root / "household_shared.db"
                    ).is_symlink():
                return _hq_err(
                    "household store is a symlink — refused",
                    kind="refused", action=action)
            if not resolved_root.is_dir():
                # Reads create nothing; writes have no household
                # to write to yet.  Honest not-ready either way.
                if action == "status":
                    return base(
                        status={"ready": False, "members": 0,
                                "revoked": 0, "owner": None,
                                "hint": "no household yet — "
                                        "/family add owner "
                                        "<your name> sets up "
                                        "the first owner"},
                        ready=False, members=0, owner=None)
                return _hq_err(
                    "no household yet — /family add owner "
                    "<your name> sets up the first owner, then "
                    "/household works",
                    kind="unavailable", action=action)
            svc = HouseholdService.at_root(resolved_root)
            own_svc = True
        owner = svc.owner_actor()
        if actor is not None and owner is not None \
                and actor != owner:
            return _hq_err(
                "household is owner-context only; a non-owner "
                "actor is refused",
                kind="refused", action=action)
        who = preview_actor.strip() if preview_actor else None
        if action == "status":
            st = svc.status(who)
            st = {k: v for k, v in st.items() if k != "root"}
            return base(status=st, ready=bool(st.get("ready")),
                        members=st.get("members"),
                        owner=st.get("owner"),
                        commitments_open=st.get("commitments_open"),
                        commitments_done=st.get("commitments_done"),
                        calendar=st.get("calendar"),
                        assets=st.get("assets"))
        if action in ("commitments", "calendar", "assets"):
            rows = svc.list_kind(action, who,
                                 limit=1_000_000)["rows"]
            page, paging = _hq_page(rows, limit, offset)
            return base(kind=action, rows=page, **paging)
        if action == "members":
            rows = svc.members(include_revoked=True)
            page, paging = _hq_page(rows, limit, offset)
            return base(members_rows=page, rows=page, **paging)
        if action == "audit":
            rows = svc.audit(who, limit=1_000_000)["rows"]
            page, paging = _hq_page(
                list(reversed(rows)), limit, offset)
            return base(rows=page, **paging)
        if action == "visible":
            rows = svc.visible(person_id, who)
            page, paging = _hq_page(rows, limit, offset)
            return base(person_id=person_id, items=page,
                        rows=page, **paging)
        if action == "search":
            rows = []
            for kind_name in ("commitments", "calendar", "assets"):
                for row in svc.list_kind(
                        kind_name, who, limit=1_000_000)["rows"]:
                    haystack = " ".join(
                        str(row.get(k) or "") for k in (
                            "what", "title", "name", "owner_person",
                            "person_id", "status")).lower()
                    if needle in haystack:
                        rows.append({"kind": kind_name, **row})
            page, paging = _hq_page(rows, limit, offset)
            return base(rows=page, **paging)
        if action == "add":
            if kind == "commitment":
                entry = svc.add_commitment(
                    text, who, owner_person=owner_person,
                    due=due_ts)
            elif kind == "calendar":
                entry = svc.add_calendar(
                    text, when_ts if when_ts is not None else due_ts,
                    who, person_id=person_id)
            else:
                entry = svc.add_asset(
                    text, who, owner_person=owner_person)
            return base(kind=kind, added=entry, entry=entry)
        # done / reopen / cancel
        status = {"done": "done", "reopen": "open",
                  "cancel": "cancelled"}[action]
        entry = svc.set_status(commitment_id, status, who)
        return base(commitment=entry, entry=entry)
    except LookupError as exc:
        return _hq_err(str(exc)[:400] or "not found",
                       kind="not_found", action=action)
    except PermissionError as exc:
        return _hq_err(str(exc)[:400] or "household refused",
                       kind="refused", action=action)
    except ValueError as exc:
        return _hq_err(str(exc)[:400] or "household refused",
                       kind="refused", action=action)
    except (sqlite3.Error, OSError):
        return _hq_err(
            "household store is damaged or unwritable — named "
            "here, never silently emptied",
            kind="unavailable", action=action)
    except Exception:  # noqa: BLE001 - honest report, no echo
        return _hq_err("household failed", kind="upstream",
                       action=action)
    finally:
        if own_svc and svc is not None:
            try:
                svc.close()
            except Exception:  # noqa: BLE001 - close is best-effort
                pass


_USAGE = [
    "status · commitments · calendar · assets · members · "
    "audit [n] · search <text>",
    "add commitment <what> [| owner_person | due YYYY-MM-DD]",
    "add calendar <title> | <YYYY-MM-DD[ HH:MM]> [| person_id]",
    "add asset <name> [| owner_person]",
    "done <id> · reopen <id> · cancel <id> · visible <person_id>",
    "as <person_id> <verb>… — preview that member's view "
    "(owner-only surface)",
]


def format_household_query(out: dict[str, Any]) -> str:
    """Plain-words reply for chat/CLI/brain surfaces (legacy
    framed shapes kept)."""
    if not isinstance(out, dict):
        return "household: no result"
    if not out.get("ok"):
        return render_frame(
            "refused", [str(out.get("error") or "household failed")],
            commands=["/household status", "/household help"])
    action = out.get("action", "")
    if action == "status":
        st = out.get("status") or {}
        if not st.get("ready"):
            return render_frame(
                "status",
                [st.get("hint") or "no household yet."],
                commands=["/family add owner <your name>"])
        return render_frame("status", [
            f"👥 {st['members']} active member(s) · owner "
            f"{st['owner']}",
            f"📋 commitments {st.get('commitments_open', 0)} open / "
            f"{st.get('commitments_done', 0)} done",
            f"🗓 calendar {st.get('calendar', 0)} · 🎒 assets "
            f"{st.get('assets', 0)}",
        ], commands=["/household commitments",
                     "/household calendar", "/household assets",
                     "/household audit"])
    if action == "home":
        return f"household home: {out.get('home')}"
    if action == "actions":
        names = ", ".join(r["name"]
                          for r in out.get("catalogue", []))
        return render_frame(
            "verbs", _USAGE + [
                f"actions ({out.get('count', 0)} of "
                f"{out.get('total', 0)}): {names}"],
            commands=["/household status",
                      "/household commitments",
                      "/household add commitment <what>"])
    if action in ("commitments", "calendar", "assets"):
        rows = out.get("rows", [])
        lines = _rows_lines(action, rows)
        if out.get("has_more"):
            lines.append(
                f"… {out['total'] - out['count']} more — page "
                "with limit/offset"
                + ("; NM_HOUSEHOLD_MAX_LIST is set; unset it (0) "
                   "for the full list."
                   if (out.get("config") or {}).get("max_list")
                   else "."))
        cmds = [f"/household add {action[:-1]} <…>"]
        if action == "commitments":
            cmds += [f"/household done {r['id']}" for r in rows
                     if r.get("status") == "open"]
        return render_frame(action, lines, commands=cmds)
    if action == "members":
        rows = out.get("rows", [])
        lines = [f"  {m['person_id']} — {m['display_name']} "
                 f"({m['role']})"
                 + (" [revoked]"
                    if m.get("status") == "revoked" else "")
                 for m in rows] or ["no members yet."]
        return render_frame("members", lines,
                            commands=["/family list",
                                      "/household status"])
    if action == "audit":
        from .service import _fmt_ts
        rows = list(reversed(out.get("rows", [])))
        lines = [f"  {_fmt_ts(e['ts'])} — {e['actor_id']} "
                 f"{e['action']} {e.get('target', '')} "
                 f"{e.get('detail', '')}".rstrip()
                 for e in rows] or ["audit log is empty."]
        if out.get("has_more"):
            lines.insert(
                0, f"(latest {out['count']} of {out['total']})")
        return render_frame("audit", lines,
                            commands=["/household status"])
    if action == "visible":
        rows = out.get("items", [])
        lines = [f"  {i['id']}: {i['kind']} — {i['title']} "
                 f"({i['visibility']})" for i in rows] \
            or [f"nothing visible for {out.get('person_id')}."]
        return render_frame(
            f"visible · {out.get('person_id')}", lines,
            commands=["/household members"])
    if action == "search":
        rows = out.get("rows", [])
        if not rows:
            return render_frame(
                "search", ["no shared records matching."],
                commands=["/household commitments"])
        lines = []
        for kind_name in ("commitments", "calendar", "assets"):
            part = [r for r in rows if r.get("kind") == kind_name]
            if part:
                lines.extend(_rows_lines(kind_name, part))
        if out.get("has_more"):
            lines.append(
                f"… {out['total'] - out['count']} more — page "
                "with limit/offset.")
        return render_frame("search", lines,
                            commands=["/household commitments"])
    if action == "add":
        from .service import _fmt_ts
        entry = out.get("added") or {}
        kind = out.get("kind")
        if kind == "commitment":
            return render_frame("added", [
                f"📋 {entry['id']} — {entry['what']} "
                f"({entry['owner_person']}, due "
                f"{_fmt_ts(entry.get('due'))})"],
                commands=[f"/household done {entry['id']}",
                          "/household commitments"])
        if kind == "calendar":
            return render_frame("added", [
                f"🗓 {entry['id']} — {entry['title']} "
                f"({_fmt_ts(entry['ts'])}, {entry['person_id']})"],
                commands=["/household calendar"])
        return render_frame("added", [
            f"🎒 {entry['id']} — {entry['name']} "
            f"({entry['owner_person']})"],
            commands=["/household assets"])
    if action in ("done", "reopen", "cancel"):
        entry = out.get("commitment") or {}
        return render_frame(action, [
            f"{entry.get('id')} — {entry.get('what')} is now "
            f"{entry.get('status')}"],
            commands=["/household commitments"])
    return "household: done"
