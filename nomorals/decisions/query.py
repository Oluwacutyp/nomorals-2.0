"""Wave 224 parity composition: ``decisions_query``.

The decisions organ (the owner's decision journal at
``<home>/data/decisions.json`` — predictions recorded before
outcomes, append-only outcome history, honest calibration — plus
its RFC store at ``<home>/data/rfcs.json`` and the read-only
what-if comparison against the world graph) behind one composed
query: status/home/actions/list/search/show/tags/review/
calibration/whatif reads (paged, creating nothing) and
add/resolve/rfc writes (POST-only, so decision text, outcomes and
RFC tails never ride a query string).  The brain tool, ``nm
decisions`` CLI and ``/decisions`` chat verb delegate to this same
query, legacy framed shapes kept.

Validation runs before either store is touched; garbage types, a
bare-string options/tags list (never char-split), ``"false"``
truthiness and falsy-zero laundering (limit 0 widening to every
decision, confidence 0 dropped) all refuse or are honoured
exactly, and a field that does not belong to an action is named,
never silently ignored.  A corrupt store is named in status and
quarantined by name on the next write, never silently emptied;
garbage/duplicate rows are dropped and counted; a symlinked store
is refused; an ambiguous id prefix is refused, never guessed; no
filesystem path is echoed outside the explicit ``home`` read, and
caller-sent text is never echoed back in an error.
"""
from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any

from .rfc import RfcError, RfcUsageError, handle_rfc
from .service import (
    DecisionService,
    _env_cap,
    _fmt_row,
    render_frame,
)

__all__ = ["DECISIONS_QUERY_ACTIONS", "decisions_is_write",
           "decisions_query", "format_decisions_query"]

DECISIONS_QUERY_ACTIONS = (
    "status", "home", "actions", "list", "search", "show", "tags",
    "review", "calibration", "whatif", "add", "resolve", "rfc")
_DQ_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "help": "actions", "open": "list", "find": "search",
               "get": "show", "record": "add"}
_DQ_WRITE_ACTIONS = frozenset(("add", "resolve", "rfc"))
_DQ_SOURCE = (
    "Devon decisions organ (nomorals.decisions — the owner's "
    "decision journal under data/decisions.json plus the RFC "
    "store under data/rfcs.json, provenance the owner's own "
    "recorded decisions; calibration descriptive, never moral)")
_DQ_FIELDS = {
    "query": ("actions", "list", "search", "tags"),
    "tag": ("list", "search"),
    "state": ("list", "search"),
    "decision_id": ("show", "whatif", "resolve"),
    "decision": ("add", "whatif"),
    "chosen": ("add",),
    "prediction": ("add",),
    "predicted_outcome": ("add",),
    "decision_context": ("add",),
    "stakes": ("add",),
    "outcome": ("resolve",),
    "note": ("resolve",),
    "period": ("review",),
    "text": ("rfc",),
}
_DQ_TEXT_FIELDS = tuple(_DQ_FIELDS)
_DQ_RFC_READ_VERBS = frozenset(
    ("list", "show", "module", "maintainers", ""))


def decisions_is_write(action: Any) -> bool:
    """True when the action writes a store (POST-only)."""
    if not isinstance(action, str):
        return False
    act = action.strip().lower().replace("-", "_")
    return _DQ_ALIASES.get(act, act) in _DQ_WRITE_ACTIONS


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


def _dq_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _DQ_SOURCE, **extra}
    out["reply"] = format_decisions_query(out)
    return out


def _dq_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _store_info(svc: DecisionService) -> dict[str, Any]:
    journal, rfc = svc.journal, svc.rfc_store
    try:
        cap = _env_cap("NM_DECISIONS_MAX_LIST")
        cap_valid = True
    except ValueError:
        cap, cap_valid = 0, False
    return {
        "store": "data/decisions.json",
        "store_exists": bool(journal.store_exists),
        "store_corrupt": bool(journal.store_corrupt),
        "dropped_rows": int(journal.dropped_rows),
        "quarantined": journal.quarantined_name,
        "rfc_store": "data/rfcs.json",
        "rfc_store_exists": bool(rfc.store_exists),
        "rfc_store_corrupt": bool(rfc.store_corrupt),
        "rfc_dropped_rows": int(rfc.dropped_rows),
        "rfc_quarantined": rfc.quarantined_name,
        "config": {"max_list": cap, "max_list_valid": cap_valid},
    }


def decisions_query(action: str = "status", *, query: Any = "",
                    tag: Any = None, state: Any = None,
                    decision_id: Any = None, decision: Any = None,
                    chosen: Any = None, prediction: Any = None,
                    predicted_outcome: Any = None,
                    decision_context: Any = None, stakes: Any = None,
                    options: Any = None, tags: Any = None,
                    confidence: Any = None, outcome: Any = None,
                    success: Any = None, note: Any = None,
                    period: Any = None, text: Any = None,
                    limit: Any = 20, offset: Any = 0,
                    home: Any = None, context: Any = None,
                    service: Any = None) -> dict[str, Any]:
    """Compose the decisions organ exactly.  ``limit``/``offset``
    page every list with count/total/has_more and no repeat or
    skip.  Validation runs before either store is touched; reads
    create nothing; add/resolve/rfc are the writes (POST-only).
    ``options``/``tags`` are lists of strings here — surfaces parse
    their legacy ``;``/``,`` strings before delegating.
    ``confidence`` is 0..1, or a percent in (1, 100]; 0 is real.
    ``service`` is the internal seam for a caller that already
    holds a DecisionService; surfaces pass home/context instead."""
    if action is not None and not isinstance(action, str):
        return _dq_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _DQ_ALIASES.get(raw, raw)
    if action not in DECISIONS_QUERY_ACTIONS:
        return _dq_err(
            "unknown decisions action — "
            + " | ".join(DECISIONS_QUERY_ACTIONS), action=action)
    for fname, val in (("limit", limit), ("offset", offset)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _dq_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        # limit 0 refuses; it never widens to every decision.
        return _dq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if home is not None and (not isinstance(
            home, (str, os.PathLike)) or not str(home).strip()):
        return _dq_err("home must be a non-blank path", action=action)
    supplied = {"query": query, "tag": tag, "state": state,
                "decision_id": decision_id, "decision": decision,
                "chosen": chosen, "prediction": prediction,
                "predicted_outcome": predicted_outcome,
                "decision_context": decision_context,
                "stakes": stakes, "outcome": outcome, "note": note,
                "period": period, "text": text}
    for fname in _DQ_TEXT_FIELDS:
        value = supplied[fname]
        if value is None:
            continue
        if not isinstance(value, str):
            return _dq_err(f"{fname} must be a string",
                           action=action)
        if value.strip() and action not in _DQ_FIELDS[fname]:
            return _dq_err(
                f"{fname} does not belong to decisions {action}",
                action=action)
    query = (query or "").strip()
    tag = (tag or "").strip()
    state = (state or "").strip().lower()
    decision_id = (decision_id or "").strip()
    decision = (decision or "").strip()
    period = (period or "").strip().lower()
    text = text or ""
    if state and state not in ("open", "resolved", "all"):
        return _dq_err("state must be open, resolved or all",
                       action=action)
    if period and period not in ("weekly", "monthly"):
        return _dq_err("period must be weekly or monthly",
                       action=action)
    clean_options: list[str] = []
    clean_tags: list[str] = []
    for fname, value in (("options", options), ("tags", tags)):
        if value is None:
            continue
        allowed = ("add", "whatif") if fname == "options" \
            else ("add",)
        if isinstance(value, str) or not isinstance(
                value, (list, tuple)):
            # A bare string is never char-split into options/tags.
            return _dq_err(f"{fname} must be a list of strings",
                           action=action)
        if value and action not in allowed:
            return _dq_err(
                f"{fname} does not belong to decisions {action}",
                action=action)
        for item in value:
            if not isinstance(item, str):
                return _dq_err(
                    f"{fname} must be a list of strings",
                    action=action)
            if item.strip():
                (clean_options if fname == "options"
                 else clean_tags).append(item.strip())
    conf: float | None = None
    if confidence is not None:
        if action != "add":
            return _dq_err(
                f"confidence does not belong to decisions {action}",
                action=action)
        if isinstance(confidence, bool) or not isinstance(
                confidence, (int, float)) \
                or not math.isfinite(float(confidence)):
            return _dq_err("confidence must be a number",
                           action=action)
        conf = float(confidence)
        if conf < 0 or conf > 100:
            return _dq_err(
                "confidence must be 0..1 or a percent up to 100",
                action=action)
        if conf > 1.0:
            conf = conf / 100.0
    if success is not None:
        if action != "resolve":
            return _dq_err(
                f"success does not belong to decisions {action}",
                action=action)
        if not isinstance(success, bool):
            # "false"/0/1 is not a boolean.
            return _dq_err("success must be a boolean",
                           action=action)
    if action == "search" and not query:
        return _dq_err("search needs a query", action=action)
    if action in ("show", "resolve") and not decision_id:
        return _dq_err(f"{action} needs a decision_id",
                       action=action)
    if action == "add" and not decision:
        return _dq_err("add needs a decision", action=action)
    if action == "whatif" and not decision_id and not (
            decision and clean_options):
        return _dq_err(
            "whatif needs a decision_id, or a decision + options",
            action=action)
    if action == "whatif" and decision_id and (
            decision or clean_options):
        return _dq_err(
            "whatif takes a decision_id or a decision + options, "
            "not both", action=action)
    if action == "rfc" and not text.strip():
        return _dq_err(
            "rfc needs a tail — list · show <n> · open <title> | "
            "<kind> | <modules> · period · comment · approve · "
            "object · resolve · accept · close · supersede · "
            "maintainers · module", action=action)
    resolved_home = _resolve_home(context, home)
    needle = query.lower()

    def base(**extra: Any) -> dict[str, Any]:
        out = {"ok": True, "action": action,
               "source": _DQ_SOURCE, **extra}
        out["reply"] = format_decisions_query(out)
        return out

    try:
        if action == "home":
            stores = {}
            for key, name in (("store", "decisions.json"),
                              ("rfc_store", "rfcs.json")):
                path = Path(resolved_home) / "data" / name
                stores[key] = f"data/{name}"
                stores[key + "_exists"] = path.is_file() \
                    and not path.is_symlink()
            return base(home=resolved_home,
                        home_exists=Path(resolved_home).is_dir(),
                        **stores)
        if action == "actions":
            rows = [{"name": act,
                     "write": act in _DQ_WRITE_ACTIONS}
                    for act in DECISIONS_QUERY_ACTIONS
                    if needle in act]
            page, paging = _dq_page(rows, limit, offset)
            return base(catalogue=page, post_only=sorted(
                _DQ_WRITE_ACTIONS), **paging)
        svc = service if service is not None else DecisionService(
            home=resolved_home)
        journal, rfc_store = svc.journal, svc.rfc_store
        if journal.store_symlink or rfc_store.store_symlink:
            return _dq_err(
                "decisions store is a symlink — refused",
                kind="refused", action=action)
        info = _store_info(svc)
        if action == "status":
            corrupt = journal.store_corrupt
            return base(
                status={
                    "open": None if corrupt else len(
                        journal.open_decisions()),
                    "resolved": None if corrupt else len(
                        journal.resolved()),
                    "total": None if corrupt else len(
                        journal.decisions),
                    "calibration": None if corrupt else
                    journal.calibration_sentence(),
                    "rfcs": None if rfc_store.store_corrupt
                    else len(rfc_store.rfcs),
                    "open_rfcs": None if rfc_store.store_corrupt
                    else len(rfc_store.open_rfcs()),
                    **info},
                open=None if corrupt else len(
                    journal.open_decisions()),
                resolved=None if corrupt else len(journal.resolved()),
                total=None if corrupt else len(journal.decisions),
                calibration=None if corrupt else
                journal.calibration_sentence(),
                **info)
        if journal.store_corrupt and action != "rfc":
            if action not in ("add", "resolve"):
                return _dq_err(
                    "decision journal is damaged — named here and "
                    "quarantined by name on the next add, never "
                    "silently emptied",
                    kind="unavailable", action=action,
                    **info)
            # add/resolve proceed: the save quarantines by name.
        if action in ("list", "search"):
            want = state or ("open" if action == "list" else "all")
            rows_all = sorted(
                journal.decisions.values(),
                key=lambda d: (d.created_at, d.id))
            rows = []
            for d in rows_all:
                if want != "all" and d.status != want:
                    continue
                if tag and tag not in d.tags:
                    continue
                if needle:
                    haystack = " ".join([
                        d.decision, d.chosen, d.prediction,
                        d.context, d.stakes, d.outcome,
                        " ".join(d.options), " ".join(d.tags),
                    ]).lower()
                    if needle not in haystack:
                        continue
                rows.append(d.to_dict())
            page, paging = _dq_page(rows, limit, offset)
            return base(decisions=page, open=page,
                        state=want, tag=tag or None,
                        calibration=journal.calibration_sentence(),
                        **paging, **info)
        if action == "show":
            row = svc.show(decision_id)
            return base(decision=row, **info)
        if action == "tags":
            counts: dict[str, dict[str, int]] = {}
            for d in journal.decisions.values():
                for name in d.tags:
                    bucket = counts.setdefault(
                        name, {"decisions": 0, "open": 0,
                               "resolved": 0})
                    bucket["decisions"] += 1
                    bucket[d.status] += 1
            rows = [{"name": name, **bucket}
                    for name, bucket in sorted(
                        counts.items(),
                        key=lambda kv: (-kv[1]["decisions"],
                                        kv[0]))
                    if needle in name.lower()]
            page, paging = _dq_page(rows, limit, offset)
            return base(tags=page, **paging, **info)
        if action == "review":
            data = journal.review(period or "weekly")
            open_page, open_paging = _dq_page(
                data["open_decisions"], limit, offset)
            resolved_page, resolved_paging = _dq_page(
                data["resolved_this_period"], limit, offset)
            data = {**data, "open_decisions": open_page,
                    "resolved_this_period": resolved_page}
            return base(review=data, period=data["period"],
                        open_count=open_paging["count"],
                        open_total=open_paging["total"],
                        open_has_more=open_paging["has_more"],
                        resolved_count=resolved_paging["count"],
                        resolved_total=resolved_paging["total"],
                        resolved_has_more=resolved_paging["has_more"],
                        **open_paging, **info)
        if action == "calibration":
            data = svc.calibration()
            buckets, paging = _dq_page(
                list(data.get("buckets") or []), limit, offset)
            return base(calibration={**data, "buckets": buckets},
                        sentence=data.get("sentence"),
                        **paging, **info)
        if action == "whatif":
            if decision_id:
                row = svc.show(decision_id)
                if not row.get("options"):
                    return _dq_err(
                        "no options recorded for that decision — "
                        "record them with /decisions add "
                        "<decision> | chosen | prediction | conf% "
                        "| opt1; opt2",
                        kind="refused", action=action, **info)
                decision, clean_options = row["decision"], list(
                    row["options"])
            try:
                result = svc.whatif(decision, clean_options)
            except Exception:  # noqa: BLE001 - honest, no echo
                return _dq_err(
                    "what-if unavailable — the world graph could "
                    "not simulate those options",
                    kind="unavailable", action=action, **info)
            opts, paging = _dq_page(
                list(result.get("options") or []), limit, offset)
            return base(whatif={**result, "options": opts},
                        decision_text=decision,
                        recommendation=result.get("recommendation"),
                        **paging, **info)
        if action == "add":
            entry = svc.record(
                decision, chosen=(chosen or "").strip(),
                prediction=(prediction or "").strip(),
                confidence=conf, options=clean_options,
                context=decision_context or "",
                stakes=(stakes or "").strip(), tags=clean_tags,
                predicted_outcome=(predicted_outcome or "").strip())
            extra: dict[str, Any] = {}
            if clean_options:
                extra["whatif"] = svc.whatif_block(
                    entry.decision, clean_options)
            return base(decision=entry.to_dict(), **extra,
                        **_store_info(svc))
        if action == "resolve":
            entry = svc.resolve(
                decision_id, outcome=(outcome or "").strip(),
                success=success, note=(note or "").strip())
            return base(
                decision=entry.to_dict(),
                calibration=journal.calibration_sentence(),
                **_store_info(svc))
        # rfc — the tail is content/write-capable, POST-only.
        parts = text.strip().split()
        verb = parts[0].lower() if parts else ""
        if rfc_store.store_corrupt and verb in _DQ_RFC_READ_VERBS \
                and not (verb == "maintainers" and len(parts) > 1):
            return _dq_err(
                "RFC store is damaged — named here and quarantined "
                "by name on the next RFC write, never silently "
                "emptied", kind="unavailable", action=action,
                **info)
        try:
            reply = handle_rfc(rfc_store, parts, actor="owner")
        except RfcUsageError as exc:
            return _dq_err(str(exc)[:400], action=action, **info)
        except RfcError as exc:
            return _dq_err(str(exc)[:400] or "rfc refused",
                           kind="refused", action=action, **info)
        return base(rfc_reply=reply, rfcs=len(rfc_store.rfcs),
                    open_rfcs=len(rfc_store.open_rfcs()),
                    **_store_info(svc))
    except LookupError:
        return _dq_err(
            "no decision matching that id — /decisions list shows ids",
            kind="not_found", action=action)
    except PermissionError:
        return _dq_err("decisions store is a symlink — refused",
                       kind="refused", action=action)
    except ValueError as exc:
        # Organ refusals (ambiguous prefix) are refused, with the
        # organ's path-free, content-free message.
        return _dq_err(str(exc)[:400] or "decisions refused",
                       kind="refused", action=action)
    except OSError:
        return _dq_err("the decisions store could not be written",
                       kind="unavailable", action=action)
    except Exception:  # noqa: BLE001 - honest report, no echo
        return _dq_err("decisions failed", kind="upstream",
                       action=action)


def _damaged_lines(out: dict[str, Any]) -> list[str]:
    lines = []
    if out.get("store_corrupt"):
        lines.append(
            "journal: damaged — named here and quarantined by "
            "name on the next add, never silently emptied.")
    if out.get("rfc_store_corrupt"):
        lines.append(
            "rfc store: damaged — named here and quarantined by "
            "name on the next RFC write, never silently emptied.")
    dropped = int(out.get("dropped_rows") or 0) \
        + int(out.get("rfc_dropped_rows") or 0)
    if dropped:
        lines.append(
            f"store: {dropped} damaged row(s) dropped and "
            "counted, never invented.")
    return lines


_USAGE = [
    "/decisions status · list · search <text> · tags · add "
    "<decision> [| chosen | prediction | conf% | opt1; opt2; ...]",
    "resolve <id> [good|bad] <outcome> · show <id>",
    "review [weekly|monthly] · calibration · whatif <id>",
    "rfc list · show <n> · open <title> | <kind> | <mod1; mod2> · "
    "period <n> · approve <n> · object <n> | <reason> | <resolves> "
    "· accept <n> · close <n> | <reason> · supersede <n> <title> | "
    "<kind> | <modules>",
]


def format_decisions_query(out: dict[str, Any]) -> str:
    """Plain-words reply for chat/CLI/brain surfaces (legacy
    framed shapes kept)."""
    if not isinstance(out, dict):
        return "decisions: no result"
    if not out.get("ok"):
        return str(out.get("error") or "decisions failed")
    action = out.get("action", "")
    damaged = _damaged_lines(out)
    if action == "status":
        if out.get("total") is None:
            lines = ["decision journal — store damaged, named "
                     "here and quarantined by name on the next "
                     "add, never silently emptied."]
        else:
            lines = [f"open: {out['open']} · resolved: "
                     f"{out['resolved']}"]
            if out.get("calibration"):
                lines.append(f"🧭 {out['calibration']}")
        lines += damaged
        return render_frame(
            "Status", lines,
            commands=["/decisions list", "/decisions calibration",
                      "/decisions review"])
    if action == "home":
        return f"decisions home: {out.get('home')}"
    if action == "actions":
        names = ", ".join(r["name"]
                          for r in out.get("catalogue", []))
        return render_frame(
            "Help", _USAGE + [
                f"actions ({out.get('count', 0)} of "
                f"{out.get('total', 0)}): {names}"],
            commands=_USAGE)
    if action in ("list", "search"):
        rows = out.get("decisions", [])
        title = "Open decisions" if out.get("state") == "open" \
            else "Decisions"
        lines: list[str] = []
        if out.get("calibration"):
            lines.append(f"🧭 {out['calibration']}")
        if not rows:
            lines.append(
                "no open decisions — record one with its "
                "prediction, before the outcome."
                if out.get("state") == "open"
                else "no decisions matching.")
            lines += damaged
            return render_frame(
                title, lines,
                commands=["/decisions add Ship the trading bot | "
                          "Paper-trade a month | Paper trading "
                          "will reveal one real bug | 70%"])
        count, total = out.get("count", 0), out.get("total", 0)
        label = "open decisions" if out.get("state") == "open" \
            else "decisions"
        lines.append(f"{label} ({count} of {total}):"
                     if count < total
                     else f"{label} ({total}):")
        lines.extend(_fmt_row(r) for r in rows)
        if out.get("has_more"):
            lines.append(
                f"… {total - count} more — page with limit/offset"
                + ("; NM_DECISIONS_MAX_LIST is set; unset it (0) "
                   "for the full list."
                   if (out.get("config") or {}).get("max_list")
                   else "."))
        lines += damaged
        return render_frame(
            title, lines,
            commands=["/decisions calibration",
                      "/decisions review"])
    if action == "show":
        row = out.get("decision") or {}
        lines = [f"{row.get('decision', '')} "
                 f"[{row.get('status', '')}]"]
        if row.get("chosen"):
            lines.append(f"chosen: {row['chosen']}")
        if row.get("prediction"):
            lines.append(f"predicted: {row['prediction']}")
        if row.get("confidence") is not None:
            lines.append(f"confidence: {row['confidence']:.0%}")
        if row.get("options"):
            lines.append("options: " + "; ".join(row["options"]))
        if row.get("outcome"):
            lines.append(f"outcome: {row['outcome']}")
        for h in row.get("history", []):
            lines.append(
                f"  · {h.get('outcome', '')}"
                + (f" ({'good' if h.get('success') else 'bad'})"
                   if h.get("success") is not None else ""))
        lines += damaged
        return render_frame(
            "Decision", lines,
            commands=[f"/decisions whatif {row.get('id', '')}",
                      "/decisions list"])
    if action == "tags":
        rows = out.get("tags", [])
        if not rows:
            return render_frame(
                "Tags", ["no decision tags yet."] + damaged,
                commands=["/decisions list"])
        lines = [f"tags ({out.get('count', 0)} of "
                 f"{out.get('total', 0)}):"]
        lines += [f"  {r['name']}×{r['decisions']} "
                  f"({r['open']} open)" for r in rows]
        lines += damaged
        return render_frame("Tags", lines,
                            commands=["/decisions list"])
    if action == "review":
        # Legacy plain review rendering, over the paged rows.
        data = out.get("review") or {}
        lines = [f"🧭 Decision review ({data.get('period', '')})"]
        if data.get("calibration_sentence"):
            lines.append(data["calibration_sentence"])
        else:
            lines.append("No resolved decisions this period — "
                         "nothing to calibrate yet.")
        resolved = data.get("resolved_this_period") or []
        if resolved:
            lines.append(
                f"Resolved: {out.get('resolved_count', 0)} of "
                f"{out.get('resolved_total', len(resolved))}")
            for row in resolved:
                mark = ("✅" if row.get("success") is True
                        else "❌" if row.get("success") is False
                        else "❔")
                lines.append(
                    f"  {mark} {row.get('decision', '')} → "
                    f"{row.get('chosen', '')} — "
                    f"{row.get('outcome') or 'no outcome noted'}")
        open_rows = data.get("open_decisions") or []
        if open_rows:
            for row in open_rows:
                lines.append(
                    f"  ⏳ {row.get('decision', '')} → "
                    f"{row.get('chosen') or 'undecided'}")
        lines += damaged
        return "\n".join(lines)
    if action == "calibration":
        data = out.get("calibration") or {}
        if not out.get("sentence"):
            return render_frame(
                "Calibration",
                ["no resolved decisions yet — nothing to "
                 "calibrate. Record one, then resolve it when "
                 "the outcome lands."] + damaged,
                commands=["/decisions add <decision> | chosen | "
                          "prediction | conf%"])
        lines = [f"🧭 {out['sentence']}"]
        for b in data.get("buckets") or []:
            if b.get("n"):
                hit = b.get("hit_rate")
                lines.append(
                    f"  {b['bucket']}: {b['n']} call(s)"
                    + (f", {hit:.0%} hit" if hit is not None
                       else ""))
        lines += damaged
        return render_frame(
            "Calibration", lines,
            commands=["/decisions review", "/decisions list"])
    if action == "whatif":
        return str((out.get("whatif") or {}).get("text")
                   or "what-if unavailable")
    if action == "add":
        entry = out.get("decision") or {}
        lines = [f"recorded: {entry.get('id')}: "
                 f"{entry.get('decision')}"
                 + (f" → {entry['chosen']}"
                    if entry.get("chosen") else "")
                 + " — resolve it when the outcome lands."]
        if out.get("whatif"):
            lines.append(str(out["whatif"]))
        if out.get("quarantined"):
            lines.append(
                f"journal: damaged bytes quarantined as "
                f"{out['quarantined']}, never emptied.")
        return render_frame(
            "Recorded", lines,
            commands=[
                f"/decisions resolve {entry.get('id')} "
                "[good|bad] <outcome>",
                f"/decisions whatif {entry.get('id')}",
                "/decisions list"])
    if action == "resolve":
        entry = out.get("decision") or {}
        outcome = ""
        history = entry.get("history") or []
        if history:
            outcome = history[-1].get("outcome", "")
        lines = [f"resolved: {entry.get('decision')} → "
                 f"{outcome or 'no outcome noted'}"]
        if out.get("calibration"):
            lines.append(f"🧭 {out['calibration']}")
        if out.get("quarantined"):
            lines.append(
                f"journal: damaged bytes quarantined as "
                f"{out['quarantined']}, never emptied.")
        return render_frame(
            "Resolved", lines,
            commands=["/decisions calibration",
                      "/decisions list"])
    if action == "rfc":
        lines = [str(out.get("rfc_reply") or "")]
        if out.get("rfc_quarantined"):
            lines.append(
                f"rfc store: damaged bytes quarantined as "
                f"{out['rfc_quarantined']}, never emptied.")
        return "\n".join(lines)
    return "decisions: done"
