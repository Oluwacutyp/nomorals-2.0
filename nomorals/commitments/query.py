"""Wave 225 parity composition: ``commitments_query``.

The commitments organ (the owner's obligation ledger at
``<home>/data/commitments.json`` — explicit promises tracked
until kept or broken, append-only audit, reliability earned from
the ledger alone, plus the read-only household-shared view)
behind one composed query: status/home/actions/list/search/
show/overdue/due/remind/reliability/verify/household/audit
reads (paged, creating nothing) and add/kept/broken/cancel/
extract/supersede/correct/note writes (POST-only, so promise
text, evidence and extracted messages never ride a query
string).  The brain tool, ``nm commitments`` CLI and
``/commitments`` chat verb delegate to this same query, legacy
framed shapes kept.

Validation runs before the store is touched; garbage types,
``"false"`` truthiness and falsy-zero laundering (limit 0
widening to every commitment, hours 0 silently widening a
reminder window, deadline 0 dropped) refuse or are honoured
exactly, and a field that does not belong to an action is
named, never silently ignored.  A corrupt store is named in
status and quarantined by name on the next write, never
silently emptied; garbage/duplicate rows are dropped and
counted; a symlinked store is refused; an ambiguous id prefix
is refused, never guessed; no filesystem path is echoed
outside the explicit ``home`` read, and caller-sent text is
never echoed back in an error.  Reliability is descriptive,
never moral; extraction records only explicit promises.
"""
from __future__ import annotations

import math
import os
import time
from pathlib import Path
from typing import Any

from .ledger import format_deadline, parse_deadline
from .service import CommitmentService, _env_cap, _fmt_row, render_frame

__all__ = ["COMMITMENTS_QUERY_ACTIONS", "commitments_is_write",
           "commitments_query", "format_commitments_query"]

COMMITMENTS_QUERY_ACTIONS = (
    "status", "home", "actions", "list", "search", "show",
    "overdue", "due", "remind", "reliability", "verify",
    "household", "audit", "add", "kept", "broken", "cancel",
    "extract", "supersede", "correct", "note")
_CQ_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "help": "actions", "open": "list", "find": "search",
               "get": "show", "record": "add", "cancelled": "cancel"}
_CQ_WRITE_ACTIONS = frozenset(
    ("add", "kept", "broken", "cancel", "extract", "supersede",
     "correct", "note"))
_CQ_SOURCE = (
    "Devon commitments organ (nomorals.commitments — the owner's "
    "obligation ledger under data/commitments.json, provenance "
    "the owner's own recorded promises; reliability descriptive, "
    "never moral)")
_CQ_FIELDS = {
    "query": ("actions", "list", "search"),
    "promisee": ("list", "search", "reliability", "add",
                 "extract", "supersede", "correct"),
    "state": ("list", "search"),
    "commitment_id": ("show", "kept", "broken", "cancel",
                      "supersede", "correct", "note", "audit"),
    "what": ("add", "supersede", "correct"),
    "evidence": ("kept", "broken", "cancel", "correct"),
    "text": ("extract", "note"),
    "sender": ("extract",),
}
_CQ_TEXT_FIELDS = tuple(_CQ_FIELDS)
_CQ_STATES = ("open", "kept", "broken", "cancelled", "superseded",
              "all")


def commitments_is_write(action: Any) -> bool:
    """True when the action writes the ledger (POST-only)."""
    if not isinstance(action, str):
        return False
    act = action.strip().lower().replace("-", "_")
    return _CQ_ALIASES.get(act, act) in _CQ_WRITE_ACTIONS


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
    """Explicit home, then the context's, then a non-blank
    NM_HOME, then the legacy NOMORALS_HOME, then ~/.nomorals —
    never the cwd."""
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


def _cq_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _CQ_SOURCE, **extra}
    out["reply"] = format_commitments_query(out)
    return out


def _cq_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _store_info(svc: CommitmentService) -> dict[str, Any]:
    ledger = svc.ledger
    try:
        cap = _env_cap("NM_COMMITMENTS_MAX_LIST")
        cap_valid = True
    except ValueError:
        cap, cap_valid = 0, False
    return {
        "store": "data/commitments.json",
        "store_exists": bool(ledger.store_exists),
        "store_corrupt": bool(ledger.store_corrupt),
        "dropped_rows": int(ledger.dropped_rows),
        "quarantined": ledger.quarantined_name,
        "config": {"max_list": cap, "max_list_valid": cap_valid},
    }


def _row(c: Any, now: float) -> dict[str, Any]:
    row = c.to_dict()
    row["source"] = "personal"
    row["overdue"] = bool(c.is_overdue(now))
    row["due_text"] = format_deadline(c.deadline, now) \
        if c.deadline is not None else None
    return row


def commitments_query(action: str = "status", *, query: Any = "",
                      promisee: Any = None, state: Any = None,
                      commitment_id: Any = None, what: Any = None,
                      deadline: Any = None, evidence: Any = None,
                      text: Any = None, sender: Any = None,
                      hours: Any = None, limit: Any = 20,
                      offset: Any = 0, home: Any = None,
                      context: Any = None,
                      service: Any = None) -> dict[str, Any]:
    """Compose the commitments organ exactly.  ``limit``/``offset``
    page every list with count/total/has_more and no repeat or
    skip.  Validation runs before the store is touched; reads
    create nothing; add/kept/broken/cancel/extract/supersede/
    correct/note are the writes (POST-only).  ``deadline`` is
    epoch seconds (0 is a real instant) or free text the organ
    parses ("by Friday"); unparseable text refuses, never
    silently records without one.  ``hours`` bounds remind
    (default 24; 0 = every open item, honoured exactly).
    ``service`` is the internal seam for a caller that already
    holds a CommitmentService; surfaces pass home/context."""
    if action is not None and not isinstance(action, str):
        return _cq_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _CQ_ALIASES.get(raw, raw)
    if action not in COMMITMENTS_QUERY_ACTIONS:
        return _cq_err(
            "unknown commitments action — "
            + " | ".join(COMMITMENTS_QUERY_ACTIONS), action=action)
    for fname, val in (("limit", limit), ("offset", offset)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _cq_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        # limit 0 refuses; it never widens to every commitment.
        return _cq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if home is not None and (not isinstance(
            home, (str, os.PathLike)) or not str(home).strip()):
        return _cq_err("home must be a non-blank path", action=action)
    supplied = {"query": query, "promisee": promisee,
                "state": state, "commitment_id": commitment_id,
                "what": what, "evidence": evidence, "text": text,
                "sender": sender}
    for fname in _CQ_TEXT_FIELDS:
        value = supplied[fname]
        if value is None:
            continue
        if not isinstance(value, str):
            return _cq_err(f"{fname} must be a string",
                           action=action)
        if value.strip() and action not in _CQ_FIELDS[fname]:
            return _cq_err(
                f"{fname} does not belong to commitments {action}",
                action=action)
    query = (query or "").strip()
    promisee = (promisee or "").strip() or None
    state = (state or "").strip().lower()
    commitment_id = (commitment_id or "").strip()
    what = (what or "").strip()
    evidence = evidence or ""
    text = text or ""
    sender = (sender or "").strip()
    if state and state not in _CQ_STATES:
        return _cq_err(
            "state must be open, kept, broken, cancelled, "
            "superseded or all", action=action)
    due: float | None = None
    deadline_given = deadline is not None and not (
        isinstance(deadline, str) and not deadline.strip())
    if deadline_given:
        if action not in ("add", "supersede", "correct"):
            return _cq_err(
                f"deadline does not belong to commitments {action}",
                action=action)
        if isinstance(deadline, bool):
            return _cq_err("deadline must be epoch seconds or "
                           "free text", action=action)
        if isinstance(deadline, (int, float)):
            if not math.isfinite(float(deadline)):
                return _cq_err("deadline must be finite",
                               action=action)
            due = float(deadline)  # 0 is a real instant
        elif isinstance(deadline, str):
            due = parse_deadline(deadline.strip())
            if due is None:
                # Never silently record without the deadline the
                # caller asked for.
                return _cq_err(
                    "deadline not understood — use epoch seconds "
                    "or words like 'by Friday'", action=action)
        else:
            return _cq_err("deadline must be epoch seconds or "
                           "free text", action=action)
    window: float | None = None
    if hours is not None:
        if action != "remind":
            return _cq_err(
                f"hours does not belong to commitments {action}",
                action=action)
        if isinstance(hours, bool) or not isinstance(
                hours, (int, float)) or not math.isfinite(
                float(hours)) or float(hours) < 0:
            # "false"/negative never widens to every open item.
            return _cq_err("hours must be a number >= 0",
                           action=action)
        window = float(hours) * 3600.0
    if action == "search" and not query:
        return _cq_err("search needs a query", action=action)
    if action in ("show", "kept", "broken", "cancel",
                  "supersede", "correct", "note") \
            and not commitment_id:
        return _cq_err(f"{action} needs a commitment_id",
                       action=action)
    if action in ("add", "supersede") and not what:
        return _cq_err(f"{action} needs what (the promise)",
                       action=action)
    if action == "correct" and not (what or promisee
                                    or deadline_given or evidence):
        return _cq_err(
            "correct needs what, promisee, deadline or evidence",
            action=action)
    if action in ("extract", "note") and not text.strip():
        return _cq_err(f"{action} needs text", action=action)
    resolved_home = _resolve_home(context, home)
    needle = query.lower()
    now = time.time()

    def base(**extra: Any) -> dict[str, Any]:
        out = {"ok": True, "action": action,
               "source": _CQ_SOURCE, **extra}
        out["reply"] = format_commitments_query(out)
        return out

    try:
        if action == "home":
            path = Path(resolved_home) / "data" / "commitments.json"
            return base(home=resolved_home,
                        home_exists=Path(resolved_home).is_dir(),
                        store="data/commitments.json",
                        store_exists=path.is_file()
                        and not path.is_symlink())
        if action == "actions":
            rows = [{"name": act,
                     "write": act in _CQ_WRITE_ACTIONS}
                    for act in COMMITMENTS_QUERY_ACTIONS
                    if needle in act]
            page, paging = _cq_page(rows, limit, offset)
            return base(catalogue=page, post_only=sorted(
                _CQ_WRITE_ACTIONS), **paging)
        svc = service if service is not None else CommitmentService(
            home=resolved_home)
        ledger = svc.ledger
        if ledger.store_symlink:
            return _cq_err(
                "commitments store is a symlink — refused",
                kind="refused", action=action)
        info = _store_info(svc)
        if action == "status":
            st = svc.status()
            return base(status=st, **{
                k: st[k] for k in (
                    "open", "kept", "broken", "total",
                    "reliability_rate", "reliability", "overdue",
                    "due_24h", "household_available",
                    "household_open")}, **info)
        if ledger.store_corrupt and action not in _CQ_WRITE_ACTIONS:
            return _cq_err(
                "commitment ledger is damaged — named here and "
                "quarantined by name on the next write, never "
                "silently emptied",
                kind="unavailable", action=action, **info)
        # Writes proceed on a corrupt store: the save quarantines.
        if action in ("list", "search"):
            want = state or ("open" if action == "list" else "all")
            rows = []
            for c in sorted(ledger.commitments.values(),
                            key=lambda c: (c.created_at, c.id)):
                if want != "all" and c.status != want:
                    continue
                if promisee and c.promisee != promisee:
                    continue
                if needle:
                    haystack = " ".join([
                        c.what, c.promisee or "", c.promisor,
                        c.source_text, c.evidence, c.status,
                    ]).lower()
                    if needle not in haystack:
                        continue
                rows.append(_row(c, now))
            household_ok = None
            if action == "list" and want == "open" and not needle \
                    and not promisee:
                # Legacy unified view: household-shared open rows
                # ride along, tagged source=household, read-only.
                try:
                    shared = [r for r in svc.household_commitments()
                              if r.get("status") == "open"]
                    rows.extend(shared)
                    household_ok = True
                except LookupError:
                    household_ok = False
            page, paging = _cq_page(rows, limit, offset)
            return base(commitments=page, open=page, state=want,
                        promisee=promisee,
                        household_available=household_ok,
                        reliability=ledger.reliability_sentence(),
                        **paging, **info)
        if action == "show":
            return base(commitment=_row(
                svc.resolve_strict(commitment_id), now), **info)
        if action in ("overdue", "due"):
            found = ledger.overdue(now) if action == "overdue" \
                else ledger.due_soon(86400, now)
            page, paging = _cq_page(
                [_row(c, now) for c in found], limit, offset)
            return base(commitments=page, **paging, **info)
        if action == "remind":
            # Read-only: listing what is due logs no nag.
            rows = svc.reminders(
                86400.0 if window is None else window)
            page, paging = _cq_page(rows, limit, offset)
            return base(reminders=page,
                        hours=(24.0 if window is None
                               else window / 3600.0),
                        **paging, **info)
        if action == "reliability":
            rel = ledger.reliability(promisee)
            by_person = [{"promisee": person, **stats}
                         for person, stats in sorted(
                             ledger.reliability_by_person().items())]
            page, paging = _cq_page(by_person, limit, offset)
            return base(reliability=rel,
                        sentence=ledger.reliability_sentence(promisee),
                        by_person=page, **paging, **info)
        if action == "verify":
            verdict = ledger.verify()
            return base(verify=verdict, ok_verify=bool(
                verdict.get("ok")), **info)
        if action == "household":
            try:
                rows = svc.household_commitments()
            except LookupError as exc:
                return _cq_err(str(exc)[:400], kind="unavailable",
                               action=action, **info)
            page, paging = _cq_page(rows, limit, offset)
            return base(commitments=page, household_available=True,
                        **paging, **info)
        if action == "audit":
            if commitment_id:
                commitment_id = svc.resolve_strict(
                    commitment_id).id
            entries = ledger.audit_log(commitment_id or None)
            rows = [e.to_dict() for e in reversed(entries)]
            page, paging = _cq_page(rows, limit, offset)
            return base(entries=page, **paging, **info)
        if action == "add":
            c = svc.add(what=what, deadline=due, promisee=promisee,
                        source_text="/commitments add")
            return base(commitment=_row(c, now),
                        **_store_info(svc))
        if action in ("kept", "broken", "cancel"):
            c = svc.mark(action, commitment_id, evidence)
            return base(
                commitment=_row(c, now),
                reliability=ledger.reliability_sentence(),
                **_store_info(svc))
        if action == "extract":
            added = svc.extract(text.strip(),
                                sender=sender or "owner",
                                promisee=promisee)
            return base(
                added=[_row(c, now) for c in added],
                count=len(added), total=len(added),
                has_more=False, **_store_info(svc))
        if action == "supersede":
            old = svc.resolve_strict(commitment_id)
            c = ledger.supersede(old.id, what=what, deadline=due,
                                 promisee=promisee,
                                 reason=evidence)
            svc.sync_graph()
            return base(commitment=_row(c, now),
                        superseded_id=old.id, **_store_info(svc))
        if action == "correct":
            target = svc.resolve_strict(commitment_id)
            fields: dict[str, Any] = {}
            if what:
                fields["what"] = what
            if promisee:
                fields["promisee"] = promisee
            if deadline_given:
                fields["deadline"] = due
            if evidence:
                fields["evidence"] = evidence
            c = ledger.correct(target.id, fields=fields)
            svc.sync_graph()
            return base(commitment=_row(c, now),
                        **_store_info(svc))
        # note
        target = svc.resolve_strict(commitment_id)
        entry = ledger.note(target.id, text.strip())
        return base(commitment=_row(target, now),
                    entry=entry.to_dict(), **_store_info(svc))
    except LookupError:
        return _cq_err(
            "no commitment matching that id — "
            "/commitments list shows ids",
            kind="not_found", action=action)
    except PermissionError:
        return _cq_err("commitments store is a symlink — refused",
                       kind="refused", action=action)
    except ValueError as exc:
        # Organ refusals (ambiguous prefix, already closed) are
        # refused, with the organ's path-free, content-free text.
        return _cq_err(str(exc)[:400] or "commitments refused",
                       kind="refused", action=action)
    except OSError:
        return _cq_err("the commitments store could not be written",
                       kind="unavailable", action=action)
    except Exception:  # noqa: BLE001 - honest report, no echo
        return _cq_err("commitments failed", kind="upstream",
                       action=action)


def _damaged_lines(out: dict[str, Any]) -> list[str]:
    lines = []
    if out.get("store_corrupt"):
        lines.append(
            "ledger: damaged — named here and quarantined by "
            "name on the next write, never silently emptied.")
    dropped = int(out.get("dropped_rows") or 0)
    if dropped:
        lines.append(
            f"store: {dropped} damaged row(s) dropped and "
            "counted, never invented.")
    return lines


_USAGE = [
    "/commitments status · list · search <text> · add <what> "
    "[by <deadline>]",
    "kept|broken|cancel <id> [evidence] · show <id> · overdue · due",
    "remind [hours] · reliability [promisee] · verify · household",
    "extract <text> · audit [n] · supersede <id> <what> · "
    "note <id> <text>",
]


def _rows_frame(title: str, out: dict[str, Any], rows: list,
                empty: str, commands: list[str]) -> str:
    damaged = _damaged_lines(out)
    if not rows:
        return render_frame(title, [empty] + damaged,
                            commands=commands)
    count, total = out.get("count", len(rows)), out.get(
        "total", len(rows))
    lines = [f"{title} ({count} of {total}):" if count < total
             else f"{title} ({total}):"]
    lines.extend(_fmt_row(r) for r in rows)
    if out.get("has_more"):
        lines.append(
            f"… {total - count} more — page with limit/offset"
            + ("; NM_COMMITMENTS_MAX_LIST is set; unset it (0) "
               "for the full list."
               if (out.get("config") or {}).get("max_list")
               else "."))
    lines += damaged
    return render_frame(title, lines, commands=commands)


def format_commitments_query(out: dict[str, Any]) -> str:
    """Plain-words reply for chat/CLI/brain surfaces (legacy
    framed shapes kept)."""
    if not isinstance(out, dict):
        return "commitments: no result"
    if not out.get("ok"):
        return str(out.get("error") or "commitments failed")
    action = out.get("action", "")
    damaged = _damaged_lines(out)
    if action == "status":
        if out.get("total") is None:
            lines = ["commitment ledger — store damaged, named "
                     "here and quarantined by name on the next "
                     "write, never silently emptied."]
        else:
            lines = [
                f"open: {out['open']} · kept: {out['kept']} · "
                f"broken: {out['broken']}",
                f"reliability: {out.get('reliability')}",
                f"overdue: {out['overdue']} · due in 24h: "
                f"{out['due_24h']}",
            ]
            if out.get("household_available"):
                lines.append(
                    "🏠 household shared open: "
                    f"{out.get('household_open', 0)}")
            else:
                lines.append(
                    "🏠 household shared commitments: no household "
                    "yet — personal only here.")
        lines += damaged
        return render_frame(
            "Status", lines,
            commands=["/commitments list",
                      "/commitments overdue",
                      "/commitments reliability"])
    if action == "home":
        return f"commitments home: {out.get('home')}"
    if action == "actions":
        names = ", ".join(r["name"]
                          for r in out.get("catalogue", []))
        return render_frame(
            "Help", _USAGE + [
                f"actions ({out.get('count', 0)} of "
                f"{out.get('total', 0)}): {names}"],
            commands=_USAGE)
    if action in ("list", "search"):
        rows = out.get("commitments", [])
        title = "Open commitments" if out.get("state") == "open" \
            else "Commitments"
        if not rows:
            lines = ["nothing open — record a promise and it is "
                     "tracked until it is kept or broken."
                     if out.get("state") == "open"
                     else "no commitments matching."]
            if out.get("household_available") is False:
                lines.append(
                    "🏠 household shared commitments: no household "
                    "yet — personal only here.")
            return render_frame(
                title, lines + damaged,
                commands=[
                    "/commitments add call Ada back by Friday",
                    "/commitments extract I will send the deck "
                    "by Tuesday"])
        text = _rows_frame(
            title, out, rows, "nothing open.",
            ["/commitments overdue", "/commitments reliability",
             "/commitments household"])
        if out.get("household_available") is False:
            text += ("\n🏠 household shared commitments: no "
                     "household yet — personal only here.")
        return text
    if action == "show":
        row = out.get("commitment") or {}
        lines = [_fmt_row(row).strip()]
        if row.get("evidence"):
            lines.append(f"evidence: {row['evidence']}")
        if row.get("source_text"):
            lines.append(f"source: {row['source_text']}")
        lines += damaged
        return render_frame(
            "Commitment", lines,
            commands=[f"/commitments kept {row.get('id', '')}",
                      "/commitments list"])
    if action in ("overdue", "due", "household"):
        title = {"overdue": "Overdue", "due": "Due soon",
                 "household": "Household shared"}[action]
        empty = {"overdue": "nothing overdue.",
                 "due": "nothing due in the next 24h.",
                 "household": "no shared household "
                              "commitments yet."}[action]
        return _rows_frame(title, out, out.get("commitments", []),
                           empty, ["/commitments list"])
    if action == "remind":
        rows = out.get("reminders", [])
        if not rows:
            return render_frame(
                "Reminders",
                ["nothing due — no reminders to send.",
                 "the hourly nudge producer reminds the owner "
                 "when something comes due."] + damaged,
                commands=["/commitments list"])
        lines = [f"{r['nudge']} [{r['id']}]" for r in rows]
        if out.get("has_more"):
            lines.append(
                f"… {out['total'] - out['count']} more — page "
                "with limit/offset.")
        lines.append("the hourly nudge producer sends these to "
                     "the owner; the brain tool can also arm "
                     "one-shot reminders (commitments remind "
                     "arm=true).")
        lines += damaged
        return render_frame("Reminders", lines,
                            commands=["/commitments list",
                                      "/commitments overdue"])
    if action == "reliability":
        rel = out.get("reliability") or {}
        rate = rel.get("rate")
        rate_txt = f"{rate:.0%}" if rate is not None \
            else "no resolved promises yet"
        lines = [f"{rel.get('kept', 0)} kept / "
                 f"{rel.get('broken', 0)} broken / "
                 f"{rel.get('open', 0)} open (kept rate {rate_txt})"]
        if out.get("sentence"):
            lines.append(f"📊 {out['sentence']}")
        if out.get("by_person"):
            lines.append("by person:")
            for r in out["by_person"]:
                r_rate = r.get("rate")
                lines.append(
                    f"  {r['promisee']}: {r.get('kept', 0)} kept / "
                    f"{r.get('broken', 0)} broken"
                    + (f" ({r_rate:.0%})"
                       if r_rate is not None else ""))
        lines += damaged
        return render_frame("Reliability", lines,
                            commands=["/commitments list"])
    if action == "verify":
        verdict = out.get("verify") or {}
        ok = bool(verdict.get("ok"))
        return render_frame(
            "Ledger verified" if ok else "Ledger mismatch",
            [f"{verdict.get('entries')} entries, "
             f"{verdict.get('commitments')} commitments",
             f"sequence contiguous: "
             f"{verdict.get('seq_contiguous')}",
             f"snapshot matches replay: "
             f"{verdict.get('snapshot_matches_replay')}"]
            + damaged,
            commands=["/commitments list", "/commitments audit"])
    if action == "audit":
        rows = out.get("entries", [])
        if not rows:
            return render_frame("Audit",
                                ["no ledger entries yet."] + damaged,
                                commands=["/commitments list"])
        lines = [f"audit (latest {out.get('count', len(rows))} "
                 f"of {out.get('total', len(rows))}):"]
        for e in rows:
            lines.append(f"  #{e['seq']} {e['kind']} "
                         f"{e['commitment_id']}"
                         + (f" — {e['detail']}"
                            if e.get("detail") else ""))
        lines += damaged
        return render_frame("Audit", lines,
                            commands=["/commitments verify"])
    if action == "add":
        row = out.get("commitment") or {}
        lines = [_fmt_row(row).strip(),
                 "tracked until it is kept or broken."]
        if out.get("quarantined"):
            lines.append(
                f"ledger: damaged bytes quarantined as "
                f"{out['quarantined']}, never emptied.")
        return render_frame(
            "Recorded", lines,
            commands=[f"/commitments kept {row.get('id')}",
                      f"/commitments broken {row.get('id')}",
                      "/commitments list"])
    if action in ("kept", "broken", "cancel"):
        row = out.get("commitment") or {}
        lines = [f"marked {action}: {row.get('what')} "
                 f"[{row.get('id')}]"]
        if out.get("reliability"):
            lines.append(f"📊 {out['reliability']}")
        if out.get("quarantined"):
            lines.append(
                f"ledger: damaged bytes quarantined as "
                f"{out['quarantined']}, never emptied.")
        return render_frame(
            f"Marked {action}", lines,
            commands=["/commitments list",
                      "/commitments reliability"])
    if action == "extract":
        rows = out.get("added", [])
        if not rows:
            return render_frame(
                "Nothing extracted",
                ["no explicit promise found in that text — hedges "
                 "(\"I'll try\"), questions and past tense record "
                 "nothing."] + damaged,
                commands=["/commitments list"])
        lines = [f"recorded {len(rows)} promise(s):"]
        lines.extend(_fmt_row(r) for r in rows)
        return render_frame("Extracted", lines,
                            commands=["/commitments list"])
    if action in ("supersede", "correct", "note"):
        row = out.get("commitment") or {}
        title = {"supersede": "Superseded", "correct": "Corrected",
                 "note": "Noted"}[action]
        lines = [_fmt_row(row).strip()]
        if action == "supersede":
            lines.append("the old promise stays in the audit log "
                         "as superseded, never deleted.")
        lines += damaged
        return render_frame(title, lines,
                            commands=["/commitments list",
                                      "/commitments audit"])
    return "commitments: done"
