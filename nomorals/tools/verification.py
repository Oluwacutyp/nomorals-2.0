"""Verification matrix tool: the ``verification_matrix`` surface.

Over :mod:`nomorals.verification.matrix` — what is proven verified
across LLM providers, voice/media backends, bridges, and the tool
census, and what is not, with evidence for every claim.  Nothing is
auto-marked verified: a ``record`` must carry the check result that
was actually observed plus an evidence note.

Wave 189 composes the whole studio organ into one validated query
surface — ``verification_query`` + ``format_verification_query`` —
for endpoint / brain / CLI / plain-words parity.  No second matrix
or ledger: summary/list/domain/row/gaps/departments/qa/report read
the organ's pipeline exactly, history/stats/export read its ledger,
record/compact/import write through it, diff compares two matrix
builds through it.  Reads are paged and create nothing on a fresh
home; record/compact/import/diff are POST-only so evidence text and
ledger bundles never ride a query string.  The store is the one
shared ledger (``$NM_HOME/verification/ledger.json``) the brain
tool, ``nm verify-matrix`` and the endpoint all drive — no
per-surface home.  A corrupt ledger is named and refused, never
read as empty or appended over.

Also provides ``main(argv)`` for the coordinator CLI:
``nm verify-matrix [action] [--json]``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

VERIFICATION_QUERY_ACTIONS = (
    "status", "home", "actions", "summary", "domains", "list",
    "domain", "row", "gaps", "departments", "qa", "history",
    "stats", "export", "report", "diff", "record", "compact",
    "import")
_ACTIONS = VERIFICATION_QUERY_ACTIONS
_VERIFICATION_ALIASES = {
    "catalogue": "actions", "catalog": "actions",
    "entries": "history", "ledger": "stats",
    "capability": "row", "weakest": "summary",
}
_VERIFICATION_WRITE_ACTIONS = frozenset(("record", "compact",
                                         "import"))
# diff writes nothing, but its before/after matrix payloads (with
# evidence text) are POST-body only, like the writes.
_VERIFICATION_POST_ONLY = _VERIFICATION_WRITE_ACTIONS | {"diff"}
_VERIFICATION_FORMATS = ("human", "markdown", "csv")
_VERIFICATION_SOURCE = (
    "Devon verification studio organ (seeded from the cited repo "
    "sources — provider STATUS/registry, backend tables, bridge "
    "binaries present, pinned tool census — overlaid with recorded "
    "checks from the NM_HOME ledger; Evidence QA demotes any "
    "verified mark that cannot show passed-result evidence, and "
    "nothing is auto-marked or invented)")

__all__ = ["register", "main", "VERIFICATION_QUERY_ACTIONS",
           "verification_is_write", "verification_query",
           "format_verification_query"]


def verification_is_write(action: Any) -> bool:
    """True when the action is POST-only (writes, plus diff)."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _VERIFICATION_ALIASES.get(act, act) \
        in _VERIFICATION_POST_ONLY


def _vf_err(message: str, kind: str = "bad_input",
            action: str = "") -> dict[str, Any]:
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "reply": message, "text": message,
            "source": _VERIFICATION_SOURCE}


def _vf_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _vf_row_line(row: dict[str, Any]) -> str:
    line = (f"• [{row.get('domain')}] {row.get('name')} — "
            f"{row.get('status')}")
    if row.get("last_verified"):
        line += f" (last verified {row['last_verified']})"
    if row.get("stale"):
        line += f" [stale, age {row.get('age_days')}d]"
    return line


def verification_query(action: str = "status", *, query: str = "",
                       domain: str = "", name: str = "",
                       status: str = "", result: str = "",
                       evidence: str = "", recorded_by: str = "",
                       when: str = "", format: str = "human",
                       stale_only: Any = False,
                       include_stale: Any = True,
                       replace: Any = False,
                       bundle: Any = None, before: Any = None,
                       after: Any = None, limit: Any = 20,
                       offset: Any = 0, home: Any = None,
                       context: Any = None) -> dict[str, Any]:
    """Compose the verification studio exactly.  All validation
    (unknown action/status/format, bool or non-int paging,
    non-string fields, non-bool flags, a missing domain/name/
    evidence/result/bundle/before/after for the action that needs
    it, a verified mark on a failed check, a future recorded_at)
    runs before any matrix build or ledger touch; an unknown
    domain/row is not_found, an ambiguous row name or a broken
    ledger is refused, and a ledger write failure is unavailable
    — never an invented verification."""
    if action is not None and not isinstance(action, str):
        return _vf_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _VERIFICATION_ALIASES.get(raw, raw)
    if action not in VERIFICATION_QUERY_ACTIONS:
        return _vf_err(
            f"unknown action {action!r} — one of "
            f"{', '.join(VERIFICATION_QUERY_ACTIONS)}; I can tell "
            "you what is actually verified, rank the gaps, or "
            "record a check you ran with its evidence",
            action=action)
    for label, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _vf_err(f"{label} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _vf_err("limit must be >= 1 and offset >= 0",
                       action=action)
    for label, value in (("query", query), ("domain", domain),
                         ("name", name), ("status", status),
                         ("result", result),
                         ("evidence", evidence),
                         ("recorded_by", recorded_by),
                         ("when", when), ("format", format)):
        if value is not None and not isinstance(value, str):
            return _vf_err(f"{label} must be a string",
                           action=action)
    for label, value in (("stale_only", stale_only),
                         ("include_stale", include_stale),
                         ("replace", replace)):
        if not isinstance(value, bool):
            return _vf_err(f"{label} must be true or false",
                           action=action)
    if home is not None and not isinstance(home, (str, Path)):
        return _vf_err("home must be a string", action=action)
    for label, value in (("bundle", bundle), ("before", before),
                         ("after", after)):
        if value is not None and not isinstance(value, dict):
            return _vf_err(f"{label} must be an object",
                           action=action)
    query = (query or "").strip()
    domain = (domain or "").strip().lower()
    name = (name or "").strip()
    status = (status or "").strip().lower()
    result = (result or "").strip().lower()
    evidence = (evidence or "").strip()
    recorded_by = (recorded_by or "").strip()
    when = (when or "").strip()
    format = (format or "human").strip().lower()

    from ..verification.matrix import STATUSES, registered_domains

    if status and status not in STATUSES:
        return _vf_err(
            f"status must be one of {', '.join(STATUSES)}, "
            f"not {status!r}", action=action)
    if result and result not in ("passed", "failed"):
        return _vf_err("result must be passed or failed — the "
                       "check outcome actually observed",
                       action=action)
    if format not in _VERIFICATION_FORMATS:
        return _vf_err(
            f"format must be one of "
            f"{', '.join(_VERIFICATION_FORMATS)}, not {format!r}",
            action=action)
    if action == "domain" and not domain:
        return _vf_err("domain needs domain=<domain> — one of "
                       + ", ".join(registered_domains()),
                       action=action)
    if action == "row" and not name:
        return _vf_err("row needs name=<capability> "
                       "(domain=<domain> disambiguates)",
                       action=action)
    if action == "record":
        missing = [label for label, value in
                   (("name", name), ("domain", domain),
                    ("status", status), ("result", result),
                    ("evidence", evidence)) if not value]
        if missing:
            return _vf_err(
                "record needs " + ", ".join(
                    f"{label}=<...>" for label in missing)
                + " — a recorded check names its capability, "
                  "the status it earns, the result actually "
                  "observed and the evidence seen; nothing is "
                  "auto-marked verified", action=action)
        if domain not in registered_domains():
            return _vf_err(
                f"unknown domain {domain!r}; known: "
                + ", ".join(registered_domains()), action=action)
        if status in ("verified_live", "docs_verified") \
                and result != "passed":
            return _vf_err(
                f"a {result} check cannot mark {name!r} {status}; "
                "record it as unverified/unknown with the "
                "failure as evidence", action=action)
        if when:
            from datetime import date

            try:
                parsed = date.fromisoformat(when[:10])
            except ValueError:
                return _vf_err(
                    f"recorded_at {when!r} is not an ISO "
                    "date/datetime", action=action)
            if parsed > date.today():
                return _vf_err(
                    f"recorded_at {when!r} is in the future; a "
                    "check cannot be recorded before it was run",
                    action=action)
    if action == "import":
        if bundle is None:
            return _vf_err("import needs bundle=<exported ledger "
                           "bundle with an entries list>",
                           action=action)
        if not isinstance(bundle.get("entries"), list):
            return _vf_err("ledger bundle needs an entries list",
                           action=action)
        schema = bundle.get("schema", 2)
        if not isinstance(schema, int) \
                or isinstance(schema, bool) or schema < 1 \
                or schema > 2:
            return _vf_err(f"ledger bundle schema {schema!r} "
                           "outside 1..2", action=action)
    if action == "diff" and (before is None or after is None):
        return _vf_err("diff needs before=<matrix> and "
                       "after=<matrix> (two build_matrix outputs)",
                       action=action)

    from ..verification.matrix import (
        Row,
        build_matrix,
        compact_ledger,
        diff_matrices,
        domain_risk,
        domain_weight,
        export_ledger,
        import_ledger,
        ledger_history,
        ledger_path,
        ledger_stats,
        load_ledger,
        query_rows,
        record_verification,
        render_csv,
        render_gaps,
        render_human,
        render_markdown,
        stale_after_days,
    )
    from ..verification.matrix import (
        gaps as organ_gaps,
    )

    # The one shared store: explicit home (tests / standalone
    # proof) or the organ's NM_HOME ledger.  Context never forks
    # a second ledger for one surface.
    home_path = Path(str(home).strip()).expanduser() \
        if home and str(home).strip() else None
    path = ledger_path(home_path)
    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(VERIFICATION_QUERY_ACTIONS),
        "post_only": [a for a in VERIFICATION_QUERY_ACTIONS
                      if verification_is_write(a)],
        "source": _VERIFICATION_SOURCE}
    ledger_meta = {"ledger_path": str(path),
                   "ledger_present": path.is_file()}

    def done(out: dict[str, Any]) -> dict[str, Any]:
        out.setdefault("text", out.get("reply", ""))
        return out

    try:
        if action in ("history", "stats", "export"):
            _entries, error = load_ledger(home_path)
            if error:
                return {**_vf_err(
                    f"verification ledger is broken: {error} — "
                    "recovery is the owner's explicit act, never "
                    "a silent empty read", kind="refused",
                    action=action), **ledger_meta}
            if action == "history":
                rows = ledger_history(name=name, domain=domain,
                                      home=home_path)
                if status:
                    rows = [r for r in rows
                            if str(r.get("status") or "").lower()
                            == status]
                if query:
                    needle = query.lower()
                    rows = [r for r in rows if needle in " ".join(
                        str(r.get(key) or "") for key in
                        ("name", "domain", "status", "result",
                         "evidence", "recorded_by")).lower()]
                page, meta = _vf_page(rows, limit, offset)
                lines = [f"Recorded checks ({meta['total']}, "
                         "oldest first):"] + [
                    f"• [{r.get('domain')}] {r.get('name')} — "
                    f"{r.get('status')} (check {r.get('result')}, "
                    f"{r.get('recorded_at') or 'undated'})"
                    for r in page]
                return done({**base, "entries": page, **meta,
                             **ledger_meta,
                             "reply": "\n".join(lines)})
            if action == "stats":
                stats = ledger_stats(home_path)
                return done({**base, "stats": stats, "count": 1,
                             "total": 1, "has_more": False,
                             **ledger_meta,
                             "reply": (
                                 f"Ledger: {stats['entries']} "
                                 f"recorded check(s) over "
                                 f"{stats['capabilities']} "
                                 f"capability(ies) at "
                                 f"{stats['path']}"
                                 + (f"; last {stats['last_recorded_at']}"
                                    if stats["last_recorded_at"]
                                    else "; nothing recorded yet"))})
            bundle_out = export_ledger(home_path)
            rows = bundle_out.pop("entries")
            page, meta = _vf_page(rows, limit, offset)
            return done({**base, "bundle": {**bundle_out,
                                            "entries": page},
                         "entries": page, **meta, **ledger_meta,
                         "note": ("entries are paged; export with "
                                  "a limit covering the total for "
                                  "a complete import bundle"),
                         "reply": (f"Ledger export: {meta['total']} "
                                   f"entr(ies), schema "
                                   f"{bundle_out['schema']}")})

        if action == "diff":
            diff = diff_matrices(before, after)
            out = {**base, **ledger_meta, "unchanged":
                   diff["unchanged"]}
            for key in ("added", "removed", "transitions",
                        "evidence_changes"):
                page, meta = _vf_page(diff[key], limit, offset)
                out[key] = page
                out[f"{key}_total"] = meta["total"]
            out.update({"count": len(out["transitions"]),
                        "total": out["transitions_total"],
                        "has_more": offset + len(out["transitions"])
                        < out["transitions_total"]})
            out["reply"] = (
                f"Matrix diff: {out['added_total']} added, "
                f"{out['removed_total']} removed, "
                f"{out['transitions_total']} status "
                f"transition(s), "
                f"{out['evidence_changes_total']} evidence "
                f"change(s), {diff['unchanged']} unchanged")
            return done(out)

        if action in _VERIFICATION_WRITE_ACTIONS:
            try:
                if action == "record":
                    entry = record_verification(
                        name, domain, status, evidence,
                        result=result, recorded_by=recorded_by,
                        home=home_path, when=when or None)
                    matrix = build_matrix(home=home_path)
                    row = next(
                        (r for r in matrix["rows"]
                         if r["domain"] == entry["domain"]
                         and r["name"] == entry["name"]), None)
                    return done({
                        **base, "recorded": entry, "row": row,
                        "rows": [row] if row else [], "count": 1,
                        "total": 1, "has_more": False,
                        **ledger_meta, "ledger_present": True,
                        "ledger": matrix["ledger"],
                        "reply": (
                            f"recorded {entry['domain']}/"
                            f"{entry['name']} as {entry['status']} "
                            f"(check {entry['result']}) in {path}")})
                if action == "compact":
                    compacted = compact_ledger(home_path)
                    return done({
                        **base, "compacted": compacted,
                        "stats": ledger_stats(home_path),
                        "count": 1, "total": 1, "has_more": False,
                        **ledger_meta,
                        "ledger_present": path.is_file(),
                        "reply": (
                            f"ledger compacted "
                            f"{compacted['before']} -> "
                            f"{compacted['after']} entr(ies)"
                            + (f"; full history backed up to "
                               f"{compacted['backup']}"
                               if compacted.get("backup")
                               else "; already compact"))})
                imported = import_ledger(bundle, home=home_path,
                                         replace=replace)
                return done({
                    **base, "imported": imported,
                    "stats": ledger_stats(home_path), "count": 1,
                    "total": 1, "has_more": False, **ledger_meta,
                    "ledger_present": True,
                    "reply": (
                        f"ledger import: {imported['added']} "
                        f"added, {imported['malformed']} malformed "
                        f"skipped, {imported['total']} total"
                        + (" (replaced)" if replace else ""))})
            except ValueError as exc:
                kind = "refused" if "broken ledger" in str(exc) \
                    else "bad_input"
                return {**_vf_err(str(exc), kind=kind,
                                  action=action), **ledger_meta}
            except OSError as exc:
                return {**_vf_err(
                    f"verification ledger write failed: {exc}",
                    kind="unavailable", action=action),
                    **ledger_meta}

        matrix = build_matrix(home=home_path)
        rows = matrix["rows"]
        ledger = matrix["ledger"]
        common = {**base, **ledger_meta, "ledger": ledger,
                  "summary": matrix["summary"]}

        if action in ("status", "home", "actions"):
            catalogue = [{"name": a,
                          "write": a in
                          _VERIFICATION_WRITE_ACTIONS,
                          "post_only": verification_is_write(a)}
                         for a in VERIFICATION_QUERY_ACTIONS]
            if query:
                catalogue = [r for r in catalogue
                             if query.lower() in r["name"]]
            page, meta = _vf_page(catalogue, limit, offset)
            summary = matrix["summary"]
            return done({**common, "catalogue": page, **meta,
                         "domains": list(registered_domains()),
                         "statuses": list(STATUSES),
                         "stale_after_days": stale_after_days(),
                         "note": (
                             "summary/list/domain/row/gaps page "
                             "the matrix; history/stats/export "
                             "read the ledger; record/compact/"
                             "import/diff are POST-only"
                             + ("" if ledger_meta["ledger_present"]
                                else "; no ledger yet — seeded "
                                     "statuses answer until the "
                                     "first record lands it")
                             + (f"; LEDGER ERROR: {ledger['error']}"
                                if ledger.get("error") else "")),
                         "reply": (
                             "Verification actions: " + ", ".join(
                                 r["name"] + (" (POST-only)"
                                              if r["post_only"]
                                              else "")
                                 for r in page)
                             + f"\nMatrix: {summary['total']} "
                               f"capability(ies), "
                               f"{summary['by_status'].get('verified_live', 0)} "
                               f"verified_live, "
                               f"{ledger['entries']} recorded "
                               "check(s).")})
        if action == "summary":
            return done({**common,
                         "departments": matrix["departments"],
                         "pipeline": matrix["pipeline"],
                         "qa": matrix["qa"],
                         "honesty": matrix["honesty"],
                         "count": 1, "total": 1, "has_more": False,
                         "reply": render_human(matrix)})
        if action == "domains":
            buckets = matrix["summary"]["by_domain"]
            domain_rows = []
            for domain_name in registered_domains():
                bucket = buckets.get(domain_name, {})
                domain_rows.append({
                    "domain": domain_name,
                    "total": bucket.get("total", 0),
                    "by_status": bucket.get("by_status", {}),
                    "score": bucket.get("score", 0),
                    "verified_live_fraction": bucket.get(
                        "verified_live_fraction", 0),
                    "risk": domain_risk(domain_name),
                    "weight": domain_weight(domain_name)})
            # Ledger-only domains (imported, not registered here)
            # are named too — never silently dropped.
            for domain_name in sorted(set(buckets)
                                      - set(registered_domains())):
                bucket = buckets[domain_name]
                domain_rows.append({
                    "domain": domain_name,
                    "total": bucket.get("total", 0),
                    "by_status": bucket.get("by_status", {}),
                    "score": bucket.get("score", 0),
                    "verified_live_fraction": bucket.get(
                        "verified_live_fraction", 0),
                    "risk": domain_risk(domain_name),
                    "weight": domain_weight(domain_name),
                    "registered": False})
            if query:
                domain_rows = [r for r in domain_rows
                               if query.lower() in r["domain"]]
            page, meta = _vf_page(domain_rows, limit, offset)
            lines = [f"Verification domains ({meta['total']}):"] + [
                f"• {r['domain']} — {r['total']} capability(ies), "
                f"score {r['score']}" for r in page]
            return done({**common, "domains": page, **meta,
                         "stale_after_days": stale_after_days(),
                         "reply": "\n".join(lines)})
        if action in ("list", "report"):
            filtered = query_rows(
                [Row(**r) for r in rows], domain=domain,
                status=status, text=query,
                stale_only=stale_only)
            if name:
                filtered = [r for r in filtered
                            if name.lower() in r["name"].lower()]
            page, meta = _vf_page(filtered, limit, offset)
            if action == "report":
                if format == "human":
                    text = render_human(matrix)
                elif format == "markdown":
                    text = render_markdown({"rows": page})
                else:
                    text = render_csv({"rows": page})
                return done({**common, "format": format,
                             "rows": page, **meta,
                             "report": text, "reply": text})
            lines = [f"Verification rows ({meta['total']}):"] + [
                _vf_row_line(r) for r in page]
            return done({**common, "rows": page, **meta,
                         "reply": "\n".join(lines)
                         if page else "no rows match"})
        if action == "domain":
            domain_rows = [r for r in rows
                           if r["domain"] == domain]
            if status:
                domain_rows = [r for r in domain_rows
                               if r["status"] == status]
            if query:
                needle = query.lower()
                domain_rows = [r for r in domain_rows
                               if needle in (
                                   f"{r['name']} {r['evidence']}")
                               .lower()]
            if not domain_rows and domain not in \
                    registered_domains():
                return {**_vf_err(
                    f"unknown domain {domain!r}; known: "
                    + ", ".join(registered_domains()),
                    kind="not_found", action=action),
                    **ledger_meta, "ledger": ledger}
            bucket = matrix["summary"]["by_domain"].get(domain, {})
            page, meta = _vf_page(domain_rows, limit, offset)
            lines = [f"{domain}: {bucket.get('total', 0)} "
                     f"capabilities, score "
                     f"{bucket.get('score', 0)}"] + [
                _vf_row_line(r)
                + f"\n    evidence: {r['evidence']}"
                for r in page]
            return done({**common, "domain": domain,
                         "rows": page, "bucket": bucket,
                         "risk": domain_risk(domain),
                         "weight": domain_weight(domain), **meta,
                         "reply": "\n".join(lines)})
        if action == "row":
            matches = [r for r in rows
                       if r["name"] == name
                       and (not domain
                            or r["domain"] == domain)]
            if not matches:
                near = [r for r in rows
                        if name.lower() in r["name"].lower()
                        and (not domain
                             or r["domain"] == domain)]
                if len(near) == 1:
                    matches = near
                elif len(near) > 1:
                    candidates = sorted(
                        f"{r['domain']}/{r['name']}" for r in near)
                    return {**_vf_err(
                        f"{name!r} is ambiguous — "
                        + ", ".join(candidates[:10])
                        + "; name one exactly (domain= "
                          "disambiguates)", kind="refused",
                        action=action), **ledger_meta,
                        "candidates": candidates}
                else:
                    return {**_vf_err(
                        f"no capability {name!r} on record"
                        + (f" in {domain}" if domain else "")
                        + " — nothing invented; record a check "
                          "to put it on the matrix",
                        kind="not_found", action=action),
                        **ledger_meta, "ledger": ledger}
            if len(matches) > 1:
                candidates = sorted(
                    f"{r['domain']}/{r['name']}" for r in matches)
                return {**_vf_err(
                    f"{name!r} is ambiguous — "
                    + ", ".join(candidates)
                    + "; pass domain= to disambiguate",
                    kind="refused", action=action), **ledger_meta,
                    "candidates": candidates}
            row = matches[0]
            return done({**common, "row": row, "rows": [row],
                         "count": 1, "total": 1, "has_more": False,
                         "reply": (
                             _vf_row_line(row)
                             + f"\n    evidence: {row['evidence']}"
                             + f"\n    verify: "
                               f"{row['how_to_verify']}")})
        if action == "gaps":
            gap_rows = organ_gaps(
                [Row(**r) for r in rows],
                include_stale=include_stale)
            if domain:
                gap_rows = [r for r in gap_rows
                            if r["domain"] == domain]
            if status:
                gap_rows = [r for r in gap_rows
                            if r["status"] == status]
            if query:
                needle = query.lower()
                gap_rows = [r for r in gap_rows
                            if needle in (
                                f"{r['domain']} {r['name']} "
                                f"{r['evidence']}").lower()]
            page, meta = _vf_page(gap_rows, limit, offset)
            return done({**common, "gaps": page, "rows": page,
                         **meta, "reply": render_gaps(page)
                         if page else
                         "No gaps match: every tracked "
                         "capability in scope is verified_live."})
        if action == "departments":
            dept_rows = matrix["departments"]
            if query:
                dept_rows = [d for d in dept_rows
                             if query.lower() in (
                                 f"{d.get('id', '')} "
                                 f"{d.get('name', '')}").lower()]
            page, meta = _vf_page(dept_rows, limit, offset)
            lines = ["Verification studio — departments:"] + [
                f"• {d.get('name')} ({d.get('id')})"
                for d in page]
            return done({**common, "departments": page,
                         "pipeline": matrix["pipeline"], **meta,
                         "reply": "\n".join(lines)})
        # qa
        violations = matrix["qa"]["violations"]
        if query:
            needle = query.lower()
            violations = [v for v in violations
                          if needle in json.dumps(
                              v, default=str).lower()]
        page, meta = _vf_page(violations, limit, offset)
        return done({**common, "qa": matrix["qa"],
                     "violations": page, **meta,
                     "reply": (
                         f"Evidence QA: {matrix['qa']['checked']} "
                         f"row(s) checked, "
                         f"{matrix['qa']['demoted']} demoted, "
                         f"{meta['total']} violation(s)")})
    except Exception as exc:  # noqa: BLE001 — named, not faked
        return _vf_err(f"verification {action} failed: {exc}",
                       kind="upstream", action=action)


def format_verification_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity."""
    if not isinstance(out, dict) or not out.get("ok"):
        error = out.get("error") if isinstance(out, dict) else ""
        return f"Verification: {error or 'failed'}"
    lines: list[str] = []
    action = out.get("action")
    if action in ("status", "home", "actions"):
        lines.append("Verification actions:")
        lines += [f"• {r['name']}"
                  + (" (POST-only)" if r.get("post_only") else "")
                  for r in out.get("catalogue") or []]
        summary = out.get("summary") or {}
        lines.append(
            f"Matrix: {summary.get('total')} capability(ies), "
            f"{(summary.get('by_status') or {}).get('verified_live', 0)} "
            "verified_live"
            + ("" if out.get("ledger_present")
               else " (seeded statuses — no ledger yet)") + ".")
        if out.get("note"):
            lines.append(str(out["note"]))
    elif out.get("reply"):
        lines.append(str(out["reply"]))
    if out.get("has_more"):
        lines.append("…more — ask for the next page.")
    lines.append(f"Provenance: {out.get('source')}")
    return "\n".join(lines)


def _run(action: str, *, domain: str = "", name: str = "",
         status: str = "", result: str = "", evidence: str = "",
         recorded_by: str = "", limit: int = 0,
         **extra: Any) -> dict[str, Any]:
    """Brain/CLI compat surface over verification_query.

    The historic shapes are preserved (summary/list/domain/gaps/
    record); ``limit=0`` keeps its historic meaning (all rows)
    here, while the query surface pages with limit >= 1.
    Garbage limits/actions/fields are refused, never coerced or
    crashed on, and a registered owner domain is a real domain
    on every action.
    """
    if isinstance(limit, bool) or not isinstance(limit, int) \
            or limit < 0:
        return {"ok": False,
                "error": f"limit must be a non-negative int "
                         f"(0 = all), got {limit!r}",
                "error_kind": "bad_input"}
    out = verification_query(
        action if action else "summary", domain=domain, name=name,
        status=status, result=result, evidence=evidence,
        recorded_by=recorded_by,
        limit=limit if limit > 0 else 100000, **extra)
    if not out.get("ok"):
        return out
    act = out["action"]
    if act == "summary":
        return {"ok": True, "summary": out["summary"],
                "ledger": out["ledger"],
                "departments": out["departments"],
                "pipeline": out["pipeline"], "qa": out["qa"],
                "text": out["reply"]}
    if act == "list":
        return {"ok": True, "rows": out["rows"],
                "count": out["count"], "total": out["total"],
                "text": out["reply"]}
    if act == "domain":
        return {"ok": True, "domain": out["domain"],
                "rows": out["rows"], "bucket": out["bucket"],
                "count": out["count"], "total": out["total"],
                "text": out["reply"]}
    if act == "gaps":
        return {"ok": True, "gaps": out["gaps"],
                "count": out["count"], "total": out["total"],
                "text": out["reply"]}
    if act == "record":
        return {"ok": True, "recorded": out["recorded"],
                "row": out["row"], "text": out["reply"]}
    return out


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "verification_matrix",
        description=(
            "Capability verification matrix, run as a verification "
            "studio (Intake specialists per domain, Records & "
            "Ledger, Evidence QA quality bar, Direction & Gaps): "
            "what is actually verified across LLM providers, "
            "voice/media backends, bridges, and the tool census — "
            "with evidence, never invented. "
            "action=<status|home|actions|summary|domains|list|"
            "domain|row|gaps|departments|qa|history|stats|export|"
            "report|diff|record|compact|import>; 'summary' counts "
            "by status/domain + weakest domains + departments/"
            "pipeline/qa; 'list' rows paged (domain/status/query/"
            "stale_only filters); 'domain' one domain in full "
            "(domain=llm|voice|media|bridge|tools or a registered "
            "owner domain); 'row' one capability by name; 'gaps' "
            "everything not freshly verified_live, worst first, "
            "each with how to verify; 'history'/'stats'/'export' "
            "read the ledger; 'report' format=human|markdown|csv; "
            "'diff' before/after matrix objects; 'record' "
            "persists a check you actually ran (name, domain, "
            "status, result=passed|failed, evidence note) to the "
            "NM_HOME ledger — verified marks require a passed "
            "result plus evidence; 'compact' keeps the latest "
            "entry per capability with a full-history backup; "
            "'import' merges/replaces an exported bundle under "
            "the same evidence gate. Read actions write nothing; "
            "record/compact/import write only that ledger."
        ),
        capability=Capability.FS_WRITE,
        annotations={"read_only": False, "destructive": False,
                     "open_world": False},
        result_protocol="dict_ok",
    )
    def verification_matrix(action: str = "summary", *,
                            domain: str = "", name: str = "",
                            status: str = "", result: str = "",
                            evidence: str = "",
                            recorded_by: str = "",
                            limit: int = 0, query: str = "",
                            offset: int = 0, when: str = "",
                            format: str = "human",
                            stale_only: bool = False,
                            include_stale: bool = True,
                            replace: bool = False,
                            bundle: Any = None, before: Any = None,
                            after: Any = None) -> dict[str, Any]:
        if isinstance(offset, bool) \
                or not isinstance(offset, int) or offset < 0:
            return {"ok": False,
                    "error": f"offset must be a non-negative "
                             f"int, got {offset!r}",
                    "error_kind": "bad_input"}
        return _run(action, domain=domain, name=name,
                    status=status, result=result,
                    evidence=evidence, recorded_by=recorded_by,
                    limit=limit, query=query, offset=offset,
                    when=when, format=format,
                    stale_only=stale_only,
                    include_stale=include_stale, replace=replace,
                    bundle=bundle, before=before, after=after)


def _load_json_file(path: str) -> Any:
    return json.loads(Path(path).expanduser().read_text(
        encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    """Coordinator CLI: ``nm verify-matrix ...``."""
    parser = argparse.ArgumentParser(
        prog="nm verify-matrix",
        description="Capability verification matrix: verified vs "
                    "unverified across providers, backends, bridges, "
                    "and the tool census — evidence or it didn't "
                    "happen.")
    parser.add_argument("action", nargs="?", default="summary",
                        choices=_ACTIONS + tuple(
                            _VERIFICATION_ALIASES))
    parser.add_argument("--domain", default="")
    parser.add_argument("--name", default="")
    parser.add_argument("--status", default="")
    parser.add_argument("--result", default="",
                        help="passed|failed — the check outcome "
                             "actually observed (record only)")
    parser.add_argument("--evidence", default="",
                        help="what was run and what was seen "
                             "(record only)")
    parser.add_argument("--by", default="", dest="recorded_by")
    parser.add_argument("--when", default="",
                        help="ISO recorded_at (record only)")
    parser.add_argument("--query", default="")
    parser.add_argument("--format", default="human",
                        choices=_VERIFICATION_FORMATS)
    parser.add_argument("--stale-only", action="store_true")
    parser.add_argument("--replace", action="store_true",
                        help="import replaces the ledger")
    parser.add_argument("--bundle", default="",
                        help="JSON bundle file (import only)")
    parser.add_argument("--before", default="",
                        help="JSON matrix file (diff only)")
    parser.add_argument("--after", default="",
                        help="JSON matrix file (diff only)")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--json", action="store_true",
                        help="emit the full result as JSON")
    args = parser.parse_args(argv)

    extra: dict[str, Any] = {}
    try:
        if args.bundle:
            extra["bundle"] = _load_json_file(args.bundle)
        if args.before:
            extra["before"] = _load_json_file(args.before)
        if args.after:
            extra["after"] = _load_json_file(args.after)
    except (OSError, ValueError) as exc:
        print(f"error: cannot read JSON input: {exc}",
              file=sys.stderr)
        return 1
    outcome = _run(args.action, domain=args.domain, name=args.name,
                   status=args.status, result=args.result,
                   evidence=args.evidence,
                   recorded_by=args.recorded_by, limit=args.limit,
                   query=args.query, offset=args.offset,
                   when=args.when, format=args.format,
                   stale_only=args.stale_only, replace=args.replace,
                   **extra)
    if args.json:
        print(json.dumps(outcome, indent=2, sort_keys=True,
                         default=str))
    elif outcome.get("ok"):
        print(outcome.get("text") or outcome.get("reply", ""))
    else:
        print(f"error: {outcome.get('error', 'unknown error')}",
              file=sys.stderr)
    return 0 if outcome.get("ok") else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
