"""Tool-birth parity query: one validated composition for every surface.

Slice 1 of the tool-birth runtime: need ledger with dedupe/ranking,
the spec gate (manifest + six graph dimensions, zero unknowns,
tap-walk required) and the provenance receipt chain. Generation,
sandbox proof, held-out eval and deploy ride existing organs in
later slices; nothing here claims a tool was born, only that its
need, spec and receipts are recorded honestly.

Catalog reads (status/home/actions/help) create nothing and carry
counts only. Scoped reads and every write are POST-only at the
endpoint and fail closed without tenant_id + owner_id; records are
tenant-stamped and cross-tenant lookups answer not-found. A corrupt
ledger is named unavailable, never emptied; a symlinked store is
refused; blank NM_HOME never means the working directory. No path,
supplied id or secret is echoed. Controls are owner sovereignty,
anti-hijack and reliability only -- no moral filtering, no category
whitelist, no artificial limits; owner-direct needs are always
allowed and rank on the owner lane, which background births never
queue ahead of. Capability is identical across profiles; only
sizing adapts.
"""
from __future__ import annotations

import math
import os
import re
from pathlib import Path
from typing import Any

from .need import (
    LANES,
    NEED_STATUSES,
    LedgerError,
    find_need,
    load_ledger,
    ranked,
    record_need,
    save_ledger,
    scrub_details,
)
from .detect import (LANGUAGES, compose_graph, detect_needs, eval_gate,
                     generate_stub)
from .effects import (effect_signature, fake_provide,
                      provision_check)
from .receipt import STAGES, append_receipt, verify_chain
from .registry import (deploy as registry_deploy, get_deployment,
                       graph_entries, list_public_views,
                       register_candidate,
                       rollback as registry_rollback)
from .runner import run_candidate, source_hash
from .scenario import evaluate_candidate
from .spec import GRAPH_DIMENSIONS, spec_hash, validate_spec

READS = ("status", "home", "actions", "help", "needs", "need",
         "specs", "receipts", "verify", "registry", "deployments",
         "compose", "effects")
WRITES = ("record_need", "submit_spec", "record_receipt",
          "resolve_need", "command", "run_sandbox", "evaluate",
          "register", "deploy", "rollback", "detect", "generate",
          "birth")
TOOLBIRTH_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help")
_ALIASES = {"list": "needs", "ls": "needs", "show": "need",
            "learn": "record_need", "need_add": "record_need",
            "spec": "submit_spec", "receipt": "record_receipt",
            "resolve": "resolve_need", "chain": "verify"}
_FIELDS = {"text", "args", "capability", "evidence", "source", "lane",
           "priority", "tenant_id", "owner_id", "actor_id", "need_id",
           "spec", "stage", "subject", "details", "resolution",
           "status_filter", "limit", "offset", "root", "name",
           "version", "code", "payload", "cases", "baseline",
           "sandbox", "eval", "owner_override", "timeout_s",
           "signals", "language", "want", "have", "provided",
           "fixtures"}
_STR = {"text", "args", "capability", "source", "lane", "tenant_id",
        "owner_id", "actor_id", "need_id", "stage", "subject",
        "resolution", "status_filter", "root", "name", "version",
        "code", "language"}
_SCOPED = {"needs", "need", "specs", "receipts", "verify",
           "compose"} | set(WRITES)
_HELP = ("Tool-birth: Devon births the tool she does not have. "
         "Say 'learn to <capability>' to record a need, 'toolbirth "
         "needs' to see ranked needs, 'toolbirth status' for counts. "
         "A spec must declare inputs, outputs, cost, latency, "
         "idempotency and surfaces with zero unknowns, plus its "
         "tap-walk, before any code. Every stage leaves a receipt.")


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower().replace("-", "_")
    return _ALIASES.get(act, act)


def toolbirth_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "toolbirth", "error_kind": kind,
            "error": message, "provenance": "toolbirth organ", **extra}


def _page(items: list, limit: int, offset: int) -> dict[str, Any]:
    return {"items": items[offset:offset + limit], "total": len(items),
            "limit": limit, "offset": offset,
            "has_more": offset + limit < len(items)}


def _home(context: Any, root: Any) -> Path | dict[str, Any]:
    if root is not None:
        if not isinstance(root, (str, os.PathLike)):
            return _err("bad_input", "root must be a path string")
        if not str(root).strip():
            return _err("bad_input", "root must not be blank")
        return Path(str(root).strip()).expanduser()
    settings = getattr(context, "settings", None) if context else None
    hp = getattr(settings, "home_path", None) if settings else None
    if hp is not None and not isinstance(hp, (str, os.PathLike)):
        return _err("bad_input", "home_path must be a path string")
    raw = str(hp).strip() if hp and str(hp).strip() else (
        (os.environ.get("NM_HOME") or "").strip()
        or (os.environ.get("NOMORALS_HOME") or "").strip()
        or "~/.nomorals")
    return Path(raw).expanduser()


def _public_need(need: dict[str, Any]) -> dict[str, Any]:
    return {k: need.get(k) for k in
            ("need_id", "capability", "source", "lane", "priority",
             "evidence", "status", "seen_count", "rank", "score",
             "created_at", "updated_at") if k in need}


def _public_receipt(receipt: dict[str, Any]) -> dict[str, Any]:
    return {k: receipt.get(k) for k in
            ("seq", "stage", "subject", "details", "prev_hash", "hash",
             "created_at")}


def toolbirth_query(action: Any = "status", *, context: Any = None,
                    **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in TOOLBIRTH_QUERY_ACTIONS:
        return _err("bad_input", "unknown toolbirth action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input", f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    for key in ("limit", "offset"):
        if kw.get(key) is not None and (isinstance(kw[key], bool)
                                        or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    priority = kw.get("priority")
    if priority is not None and (isinstance(priority, bool)
                                 or not isinstance(priority, (int, float))
                                 or not math.isfinite(priority)
                                 or priority < 0):
        return _err("bad_input", "priority must be a finite number >= 0")
    evidence = kw.get("evidence")
    if evidence is not None and (isinstance(evidence, str)
                                 or not isinstance(evidence, (list, tuple))
                                 or any(not isinstance(e, str) or not e.strip()
                                        for e in evidence)):
        return _err("bad_input",
                    "evidence must be a list of non-empty strings")
    if kw.get("spec") is not None and not isinstance(kw["spec"], dict):
        return _err("bad_input", "spec must be an object")
    if kw.get("details") is not None and not isinstance(kw["details"], dict):
        return _err("bad_input", "details must be an object")
    limit = kw.pop("limit", 20)
    offset = kw.pop("offset", 0)
    limit = 20 if limit is None else limit
    offset = 0 if offset is None else offset
    if limit < 1:
        return _err("bad_input", "limit must be at least 1")
    if offset < 0:
        return _err("bad_input", "offset must be at least 0")

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    capability = s("capability")
    source = s("source") or "owner_ask"
    lane = s("lane").lower() or "background"
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    need_id = s("need_id")
    stage = s("stage").lower()
    subject = s("subject")
    resolution = s("resolution")
    status_filter = s("status_filter").lower()
    spec = kw.pop("spec", None)
    details = kw.pop("details", None) or {}
    priority = kw.pop("priority", None)
    priority = 0.0 if priority is None else float(priority)
    evidence = [e.strip() for e in (kw.pop("evidence", None) or [])]

    # Plain-words command resolves before any store is touched.
    if act == "command":
        if not text:
            return _err("bad_input", "command needs text")
        lowered = text.lower()
        learn = re.match(r"^(?:devon[, ]+)?(?:learn to|learn|need|"
                         r"birth a tool to|make a tool to)\s+(.+)$",
                         lowered)
        if learn:
            act = "record_need"
            capability = capability or text[learn.start(1):].strip()
            source = "owner_ask"
            lane = "owner"
        elif lowered in ("needs", "toolbirth needs", "list needs"):
            act = "needs"
        elif lowered in ("status", "toolbirth status"):
            act = "status"
        elif lowered in ("help", "toolbirth help"):
            act = "help"
        else:
            return _err("bad_input",
                        "not a toolbirth command; try 'learn to ...'")

    # Validate everything before touching the ledger.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input",
                    f"{act} needs tenant_id and owner_id")
    for label, value in (("tenant_id", tenant_id), ("owner_id", owner_id)):
        if value and (len(value) > 256
                      or any(c in value for c in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")
    if lane not in LANES:
        return _err("bad_input", "lane must be owner, interactive or background")
    if len(source) > 64 or any(ord(c) < 32 for c in source):
        return _err("bad_input", "source is not valid")
    if status_filter and status_filter not in NEED_STATUSES:
        return _err("bad_input", "status_filter is not a need status")
    if act == "record_need":
        capability = capability or text
        if not capability:
            return _err("bad_input", "record_need needs capability")
        if len(capability) > 512 or any(ord(c) < 32 for c in capability):
            return _err("bad_input", "capability is not valid")
    if act == "submit_spec":
        if spec is None:
            return _err("bad_input", "submit_spec needs spec")
        errors = validate_spec(spec)
        if errors:
            return _err("bad_input",
                        "spec gate refused: " + "; ".join(errors))
    if act == "record_receipt":
        if stage not in STAGES:
            return _err("bad_input", "stage is not a toolbirth stage")
        if not subject or len(subject) > 256:
            return _err("bad_input", "record_receipt needs subject")
        problem = scrub_details(details)
        if problem:
            return _err("bad_input", problem)
    if act in ("need", "resolve_need") and not need_id:
        return _err("bad_input", f"{act} needs need_id")
    if act == "resolve_need" and not resolution:
        return _err("bad_input", "resolve_need needs resolution")
    code = kw.pop("code", None) or ""
    payload = kw.pop("payload", None)
    cases = kw.pop("cases", None)
    baseline = kw.pop("baseline", None)
    sandbox_proof = kw.pop("sandbox", None)
    eval_proof = kw.pop("eval", None)
    owner_override = kw.pop("owner_override", None)
    timeout_s = kw.pop("timeout_s", None)
    name = s("name")
    version = s("version")
    if timeout_s is not None and (isinstance(timeout_s, bool)
            or not isinstance(timeout_s, (int, float))
            or not math.isfinite(timeout_s) or timeout_s <= 0):
        return _err("bad_input", "timeout_s must be a finite number > 0")
    if act in ("run_sandbox", "evaluate", "register") and not code.strip():
        return _err("bad_input", f"{act} needs code")
    if act == "evaluate" and not isinstance(cases, list):
        return _err("bad_input", "evaluate needs cases list")
    if act == "register" and spec is None:
        return _err("bad_input", "register needs spec")
    if act in ("deploy", "rollback") and not name:
        return _err("bad_input", f"{act} needs name")
    if act == "deploy" and not version:
        return _err("bad_input", "deploy needs version")
    for label, val in (("sandbox", sandbox_proof), ("eval", eval_proof),
                       ("baseline", baseline)):
        if val is not None and not isinstance(val, dict):
            return _err("bad_input", f"{label} must be an object")
    if owner_override is not None and not isinstance(
            owner_override, (bool, str, dict)):
        return _err("bad_input", "owner_override must be bool, string or object")
    provided = kw.pop("provided", None)
    fixtures = kw.pop("fixtures", None)
    if fixtures is not None and not isinstance(fixtures, dict):
        return _err("bad_input", "fixtures must be an object")
    signals = kw.pop("signals", None)
    language = s("language").lower()
    want = kw.pop("want", None)
    have = kw.pop("have", None)
    if act == "detect" and not isinstance(signals, list):
        return _err("bad_input", "detect needs signals list")
    if act == "generate" and spec is None:
        return _err("bad_input", "generate needs spec")
    if language and language not in LANGUAGES:
        return _err("bad_input",
                    "language must be one of " + ", ".join(LANGUAGES))
    if act == "birth" and spec is None:
        return _err("bad_input", "birth needs spec")
    if act == "effects" and spec is None:
        return _err("bad_input", "effects needs spec")
    if act == "birth" and not isinstance(cases, list):
        return _err("bad_input", "birth needs held-out cases list")
    for label, val in (("want", want), ("have", have),
                       ("provided", provided)):
        if val is not None and (isinstance(val, str)
                or not isinstance(val, (list, tuple))
                or any(not isinstance(v, str) or not v.strip()
                       for v in val)):
            return _err("bad_input",
                        f"{label} must be a list of non-empty strings")

    home = _home(context, kw.pop("root", None))
    if isinstance(home, dict):
        return home
    base = {"ok": True, "department": "toolbirth", "action": act,
            "provenance": "toolbirth organ"}
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in TOOLBIRTH_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["toolbirth status", "toolbirth needs",
                             "learn to <capability>",
                             "python -m nomorals.toolbirth status"]}
    if act == "help":
        return {**base, "reply": _HELP}
    try:
        data = load_ledger(home)
        if act in ("status", "home"):
            needs = data["needs"]
            ok_chain, chain_note = verify_chain(data["receipts"])
            return {**base, "stats": {
                "needs": len(needs),
                "open_needs": sum(1 for n in needs
                                  if n.get("status") == "open"),
                "specs": len(data["specs"]),
                "candidates": len(data.get("candidates") or []),
                "deployments": len(data.get("deployments") or []),
                "receipts": len(data["receipts"]),
                "chain_ok": ok_chain,
                "graph_dimensions": list(GRAPH_DIMENSIONS),
                "owner_lane": "owner needs rank first; background "
                              "births never queue ahead of the owner",
                "profile": "capability identical across profiles; "
                           "only sizing adapts",
                "verification": "sandbox + held-out eval + registry "
                                "+ deploy/rollback recorded with "
                                "receipts; unverified labelled, "
                                "never live-proven here"}}
        if act == "needs":
            mine = [n for n in data["needs"]
                    if n.get("tenant_id") == tenant_id
                    and (not status_filter
                         or n.get("status") == status_filter)]
            items = [_public_need(n) for n in ranked(mine)]
            return {**base, **_page(items, limit, offset)}
        if act == "need":
            need = find_need(data, tenant_id=tenant_id, need_id=need_id)
            if need is None:
                return _err("not_found", "no such need in this tenant")
            return {**base, "need": _public_need(need)}
        if act == "specs":
            mine = [{k: sp.get(k) for k in
                     ("name", "version", "description", "spec_hash",
                      "need_id", "created_at")}
                    for sp in data["specs"]
                    if sp.get("tenant_id") == tenant_id]
            return {**base, **_page(mine, limit, offset)}
        if act == "receipts":
            mine = [_public_receipt(r) for r in data["receipts"]
                    if r.get("tenant_id") == tenant_id]
            return {**base, **_page(mine, limit, offset)}
        if act == "verify":
            ok_chain, note = verify_chain(data["receipts"])
            if not ok_chain:
                return _err("unavailable", note)
            return {**base, "chain_ok": True,
                    "receipts": len(data["receipts"]), "reply": note}
        if act == "record_need":
            need, created = record_need(
                data, tenant_id=tenant_id, owner_id=owner_id,
                capability=capability, source=source, lane=lane,
                priority=priority, evidence=evidence)
            append_receipt(
                data["receipts"],
                stage="need_recorded" if created else "need_deduped",
                subject=need["need_id"], tenant_id=tenant_id,
                details={"source": source, "lane": need["lane"],
                         "seen_count": need["seen_count"]})
            save_ledger(home, data)
            return {**base, "created": created,
                    "need": _public_need(need),
                    "reply": ("Need recorded and ranked; Devon will "
                              "birth this tool." if created else
                              "Same need already open; evidence "
                              "merged, never birthed twice.")}
        if act == "submit_spec":
            digest = spec_hash(spec)
            for existing in data["specs"]:
                if (existing.get("tenant_id") == tenant_id
                        and existing.get("name") == spec["name"]
                        and existing.get("version") == spec["version"]):
                    if existing.get("spec_hash") == digest:
                        return {**base, "created": False,
                                "spec_hash": digest,
                                "reply": "Identical spec already "
                                         "accepted; deduped."}
                    return _err("refused",
                                "spec name+version already accepted "
                                "with different bytes; bump the "
                                "version (rug-pull defense)")
            import time as _time
            record = {**spec, "tenant_id": tenant_id,
                      "owner_id": owner_id, "spec_hash": digest,
                      "created_at": _time.time()}
            data["specs"].append(record)
            append_receipt(data["receipts"], stage="spec_accepted",
                           subject=f"{spec['name']}@{spec['version']}",
                           tenant_id=tenant_id,
                           details={"spec_hash": digest,
                                    "unknowns": 0})
            save_ledger(home, data)
            return {**base, "created": True, "spec_hash": digest,
                    "unknowns": 0,
                    "reply": "Spec gate passed: six graph dimensions "
                             "declared, zero unknowns, tap-walk set."}
        if act == "record_receipt":
            receipt = append_receipt(data["receipts"], stage=stage,
                                     subject=subject,
                                     tenant_id=tenant_id,
                                     details=details)
            save_ledger(home, data)
            return {**base, "receipt": _public_receipt(receipt)}
        if act == "registry":
            return {**base, **list_public_views(
                data, tenant_id=tenant_id, limit=limit, offset=offset)}
        if act == "deployments":
            mine = [d for d in (data.get("deployments") or [])
                    if d.get("tenant_id") == tenant_id]
            items = []
            for d in mine:
                view = get_deployment(data, tenant_id=tenant_id,
                                      name=str(d.get("name") or ""))
                if view:
                    items.append(view)
            return {**base, **_page(items, limit, offset)}
        if act == "run_sandbox":
            out_run = run_candidate(code, payload,
                                    timeout_s=timeout_s or 5.0)
            append_receipt(data["receipts"], stage="sandbox_proof",
                           subject=out_run["source_hash"][:16],
                           tenant_id=tenant_id,
                           details={"ok": out_run["ok"],
                                    "failure": out_run["failure"],
                                    "source_hash": out_run["source_hash"]})
            save_ledger(home, data)
            return {**base, "sandbox": out_run,
                    "reply": ("Sandbox proof passed (unverified live)."
                              if out_run["ok"] else
                              f"Sandbox failed: {out_run['failure']}")}
        if act == "evaluate":
            try:
                out_eval = evaluate_candidate(
                    code, cases, timeout_s=timeout_s or 5.0,
                    baseline=baseline)
            except ValueError as exc:
                return _err("bad_input", str(exc)[:300])
            append_receipt(data["receipts"], stage="held_out_eval",
                           subject=out_eval["source_hash"][:16],
                           tenant_id=tenant_id,
                           details={"passed": out_eval["passed"],
                                    "total": out_eval["total"],
                                    "commitment": out_eval["commitment"],
                                    "regression": out_eval["regression"]})
            save_ledger(home, data)
            return {**base, "eval": out_eval,
                    "reply": (f"Held-out eval {out_eval['passed']}/"
                              f"{out_eval['total']} passed "
                              "(unverified live).")}
        if act == "register":
            errors = validate_spec(spec)
            if errors:
                return _err("bad_input",
                            "spec gate refused: " + "; ".join(errors))
            if not owner_override:
                digest_code = source_hash(code)
                for label, proof in (("sandbox", sandbox_proof),
                                     ("eval", eval_proof)):
                    if not isinstance(proof, dict) or proof.get(
                            "source_hash") != digest_code:
                        return _err("refused",
                                    f"{label} proof must bind this "
                                    "exact code (source_hash); run "
                                    "run_sandbox/evaluate first or "
                                    "record owner_override unverified")
            candidate = {"tenant_id": tenant_id, "owner_id": owner_id,
                         "spec": spec, "source": code,
                         "sandbox": sandbox_proof, "eval": eval_proof,
                         "owner_override": owner_override}
            try:
                out_reg = register_candidate(data, candidate)
            except ValueError as exc:
                return _err("refused", str(exc)[:300])
            save_ledger(home, data)
            return {**base, "created": out_reg["created"],
                    "verification": out_reg["verification"],
                    "candidate": out_reg["candidate"],
                    "census": out_reg["census"],
                    "graph": out_reg["graph"],
                    "reply": (f"Registered {spec['name']}@"
                              f"{spec['version']} "
                              f"({out_reg['verification']}).")}
        if act == "deploy":
            try:
                out_dep = registry_deploy(data, tenant_id=tenant_id,
                                          name=name, version=version)
            except ValueError as exc:
                return _err("refused", str(exc)[:300])
            save_ledger(home, data)
            return {**base, **out_dep,
                    "reply": f"Deployed {name}@{version} (pinned)."}
        if act == "rollback":
            try:
                out_rb = registry_rollback(data, tenant_id=tenant_id,
                                           name=name)
            except ValueError as exc:
                return _err("refused", str(exc)[:300])
            save_ledger(home, data)
            return {**base, **out_rb,
                    "reply": f"Rolled back {name} to {out_rb['version']}."}
        if act == "detect":
            try:
                proposals = detect_needs(signals)
            except ValueError as exc:
                return _err("bad_input", str(exc)[:300])
            items = []
            for proposal in proposals:
                need, created = record_need(
                    data, tenant_id=tenant_id, owner_id=owner_id,
                    capability=proposal["capability"],
                    source=proposal["source"], lane=proposal["lane"],
                    priority=proposal["priority"],
                    evidence=proposal["evidence"])
                append_receipt(
                    data["receipts"], stage="need_detected",
                    subject=need["need_id"], tenant_id=tenant_id,
                    details={"kinds": proposal["signal_kinds"],
                             "created": created,
                             "seen_count": need["seen_count"]})
                items.append({**_public_need(need),
                              "created": created,
                              "signal_kinds": proposal["signal_kinds"]})
            save_ledger(home, data)
            return {**base, **_page(items, limit, offset),
                    "detected": len(items),
                    "reply": (f"Detected {len(items)} need(s); "
                              "deduped into the ranked ledger.")}
        if act == "generate":
            try:
                stub = generate_stub(spec, language or "python")
            except ValueError as exc:
                return _err("bad_input", str(exc)[:300])
            append_receipt(
                data["receipts"], stage="generated",
                subject=f"{stub['name']}@{stub['version']}",
                tenant_id=tenant_id,
                details={"language": stub["language"],
                         "source_hash": stub["source_hash"],
                         "runnable_in_sandbox":
                             stub["runnable_in_sandbox"]})
            save_ledger(home, data)
            return {**base, "stub": stub,
                    "reply": (f"Generated {stub['language']} stub for "
                              f"{stub['name']}@{stub['version']} "
                              "(unverified until proven).")}
        if act == "effects":
            try:
                signature = effect_signature(spec)
                check = provision_check(signature["needs"],
                                        provided)
                fake = None
                if signature["needs"]:
                    fake = fake_provide(
                        signature["needs"],
                        fixtures).receipt()
            except ValueError as exc:
                return _err("bad_input", str(exc)[:300])
            return {**base, "effects": signature,
                    "provision": check, "fake_harness": fake,
                    "reply": ("Pure tool: no services needed."
                              if signature["pure"] else
                              "Needs " + ", ".join(
                                  signature["needs"]) + "; "
                              + ("all provided." if check["ok"]
                                 else check["refusal"] + "."))}
        if act == "compose":
            try:
                graph = compose_graph(
                    graph_entries(data, tenant_id=tenant_id),
                    want=want, have=have, provided=provided)
            except ValueError as exc:
                return _err("bad_input", str(exc)[:300])
            return {**base, "graph": graph,
                    "reply": (f"Graph: {len(graph['nodes'])} born "
                              f"tool(s), {len(graph['edges'])} "
                              "composition edge(s).")}
        if act == "birth":
            errors = validate_spec(spec)
            if errors:
                return _err("bad_input",
                            "spec gate refused: " + "; ".join(errors))
            signature = effect_signature(spec)
            check = provision_check(signature["needs"], provided)
            fake_receipt = None
            if signature["needs"] and not check["ok"]:
                try:
                    fake_receipt = fake_provide(
                        signature["needs"], fixtures).receipt()
                except ValueError as exc:
                    append_receipt(
                        data["receipts"], stage="effects_checked",
                        subject=f"{spec['name']}@{spec['version']}",
                        tenant_id=tenant_id,
                        details={"needs": signature["needs"],
                                 "unprovided": check["unprovided"],
                                 "fake": False})
                    append_receipt(
                        data["receipts"], stage="birth_failed",
                        subject=f"{spec['name']}@{spec['version']}",
                        tenant_id=tenant_id,
                        details={"reasons": [check["refusal"]]})
                    save_ledger(home, data)
                    return {**_err(
                        "refused",
                        "graph refusal: " + check["refusal"]
                        + "; " + str(exc)[:200]),
                        "effects": signature, "provision": check}
            append_receipt(
                data["receipts"], stage="effects_checked",
                subject=f"{spec['name']}@{spec['version']}",
                tenant_id=tenant_id,
                details={"needs": signature["needs"],
                         "fails": signature["fails"],
                         "provides": signature["provides"],
                         "pure": signature["pure"],
                         "unprovided": check["unprovided"],
                         "fake_harness": bool(fake_receipt)})
            born_code = code
            generated = None
            if not born_code.strip():
                generated = generate_stub(spec, "python")
                born_code = generated["source"]
                append_receipt(
                    data["receipts"], stage="generated",
                    subject=f"{spec['name']}@{spec['version']}",
                    tenant_id=tenant_id,
                    details={"language": "python",
                             "source_hash": generated["source_hash"],
                             "runnable_in_sandbox": True})
            out_run = run_candidate(born_code, payload,
                                    timeout_s=timeout_s or 5.0)
            append_receipt(data["receipts"], stage="sandbox_proof",
                           subject=out_run["source_hash"][:16],
                           tenant_id=tenant_id,
                           details={"ok": out_run["ok"],
                                    "failure": out_run["failure"],
                                    "source_hash": out_run["source_hash"]})
            try:
                out_eval = evaluate_candidate(
                    born_code, cases, timeout_s=timeout_s or 5.0,
                    baseline=baseline)
            except ValueError as exc:
                save_ledger(home, data)
                return _err("bad_input", str(exc)[:300])
            append_receipt(data["receipts"], stage="held_out_eval",
                           subject=out_eval["source_hash"][:16],
                           tenant_id=tenant_id,
                           details={"passed": out_eval["passed"],
                                    "total": out_eval["total"],
                                    "commitment": out_eval["commitment"],
                                    "regression": out_eval["regression"]})
            gate = eval_gate(sandbox=out_run, eval_proof=out_eval,
                             code=born_code,
                             owner_override=owner_override)
            append_receipt(data["receipts"], stage="eval_gate",
                           subject=f"{spec['name']}@{spec['version']}",
                           tenant_id=tenant_id,
                           details={"decision": gate["decision"],
                                    "reasons": gate["reasons"],
                                    "owner_override":
                                        gate["owner_override"]})
            if gate["decision"] == "blocked":
                append_receipt(
                    data["receipts"], stage="birth_failed",
                    subject=f"{spec['name']}@{spec['version']}",
                    tenant_id=tenant_id,
                    details={"reasons": gate["reasons"]})
                save_ledger(home, data)
                return {**_err("refused",
                                "eval gate blocked birth: "
                                + ", ".join(gate["reasons"])),
                        "gate": gate, "sandbox": out_run,
                        "eval": out_eval}
            candidate = {"tenant_id": tenant_id, "owner_id": owner_id,
                         "spec": spec, "source": born_code,
                         "sandbox": out_run, "eval": out_eval,
                         "owner_override": owner_override}
            try:
                out_reg = register_candidate(data, candidate)
            except ValueError as exc:
                save_ledger(home, data)
                return _err("refused", str(exc)[:300])
            graph = compose_graph(
                graph_entries(data, tenant_id=tenant_id),
                want=[str(o).strip() for o in spec["outputs"]],
                have=[str(i).strip() for i in spec["inputs"]],
                provided=(provided or []) + signature["needs"]
                if fake_receipt else provided)
            append_receipt(data["receipts"], stage="graph_composed",
                           subject=f"{spec['name']}@{spec['version']}",
                           tenant_id=tenant_id,
                           details={"plan": graph["plan"],
                                    "satisfied": graph["satisfied"],
                                    "edges": len(graph["edges"])})
            try:
                out_dep = registry_deploy(
                    data, tenant_id=tenant_id, name=spec["name"].strip(),
                    version=spec["version"].strip())
            except ValueError as exc:
                save_ledger(home, data)
                return _err("refused", str(exc)[:300])
            save_ledger(home, data)
            return {**base, "gate": gate,
                    "effects": signature, "provision": check,
                    "fake_harness": fake_receipt,
                    "generated": generated is not None,
                    "verification": out_reg["verification"],
                    "candidate": out_reg["candidate"],
                    "census": out_reg["census"],
                    "graph": graph, "deployment": out_dep,
                    "reply": (f"Born {spec['name']}@{spec['version']} "
                              f"({out_reg['verification']}), composed "
                              "into the graph and pinned; rollback "
                              "moves the pin back. Not live-proven.")}
        if act == "resolve_need":
            need = find_need(data, tenant_id=tenant_id, need_id=need_id)
            if need is None:
                return _err("not_found", "no such need in this tenant")
            import time as _time
            need["status"] = "resolved"
            need["resolution"] = resolution
            need["updated_at"] = _time.time()
            append_receipt(data["receipts"], stage="need_resolved",
                           subject=need["need_id"], tenant_id=tenant_id,
                           details={"resolution": resolution[:256]})
            save_ledger(home, data)
            return {**base, "need": _public_need(need)}
    except LedgerError as exc:
        return _err(exc.kind, str(exc))
    except OSError:
        return _err("unavailable", "toolbirth ledger is unwritable")
    return _err("bad_input", "unknown toolbirth action")


def format_toolbirth_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Toolbirth: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Toolbirth {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("capability") or item.get("name")
                         or item.get("stage") or item.get("action")
                         or item)
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out:
        stats = out["stats"]
        return (f"Toolbirth: {stats['open_needs']} open need(s), "
                f"{stats['specs']} spec(s), {stats['receipts']} "
                f"receipt(s), chain ok={stats['chain_ok']}")
    return f"Toolbirth {act}: ok"


__all__ = ["GET_READS", "READS", "TOOLBIRTH_QUERY_ACTIONS", "WRITES",
           "format_toolbirth_query", "toolbirth_is_write",
           "toolbirth_query"]
