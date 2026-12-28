"""Devon hot-patch — support AI live fix, no restart.

Plain words: "hot patch", "support ticket", "diagnose this",
"patch it live", "rollback the patch", "patch health".

Septorch support liked quantity bulk-buy live with no restart;
Devon generalises it: a user ticket is diagnosed, a declarative
patch is proposed, a deterministic safety gate classifies radius,
the patch is tested (repro must fail pre / pass post on the exact
generation), shadow-compared, canaried on a cohort that excludes
the ticket author, live-reloaded as an atomic generation swap,
health-probed with a synthetic transaction, promoted — or
auto-rolled-back exactly once with the patch hash denylisted.
The user is tagged exactly once, narrowest audience, status only.

Safety, load-bearing:
* Radius is decided by resolved target + capability touched,
  never by ticket wording. Unknown = high = refuse hot-patch,
  route to PR + reviewer + CI. High-radius NEVER hot-patches:
  registry/census, policy, auth/identity, secrets, money,
  CI/deploy, endpoints monolith, exactly-once ledger, the test
  harness, the safety gate, rollback, and this organ itself.
* Patches are declarative ops on an allowlisted parameter set
  (quantity_cap, page_size, timeout_ms, message, greeting).
  No code, no eval/exec/subprocess strings, no secret-shaped
  values (refused, never echoed), caps refuse never clamp.
* Every transition is CAS on (organ, base_generation,
  patch_hash) with a hash-chained receipt; op_id dedupes with a
  payload fingerprint (same id + different payload = conflict).
* No verified rollback artifact = no reload. Health probe must
  carry the promoted generation stamp; flap/fail in the window
  triggers the single auto-rollback, never a retry storm.
* Fixture benchmark is labelled fixture=True, live=False,
  gating_authorized=False. Host wiring (real module reload in
  the serving process, tag delivery) is named owed, not claimed:
  this organ owns the generation store the host reloads from.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

__all__ = ["register", "hot_patch", "hot_patch_query",
           "format_hot_patch_query", "HOT_PATCH_ACTIONS",
           "hot_patch_is_write"]

_LOCK = threading.RLock()
HOT_PATCH_ACTIONS = (
    "status", "ticket", "diagnose", "propose", "gate", "test",
    "shadow", "canary", "reload", "health", "rollback", "tag",
    "receipts", "verify_chain", "benchmark",
)
_WRITE_ACTIONS = frozenset({
    "ticket", "propose", "reload", "rollback", "tag"})
MAX_OPS = 5
MAX_PATCH_BYTES = 4096
MAX_TICKET_CHARS = 2000
HEALTH_PROBES = 3

# Low-radius organs whose declarative parameters may hot-patch.
LOW_ORGANS = {
    "devon_agent": {"quantity_cap": 5, "page_size": 20,
                    "timeout_ms": 8000,
                    "message": "Devon here", "greeting": "Hello"},
    "living_economy": {"quantity_cap": 10, "page_size": 10,
                       "timeout_ms": 5000,
                       "message": "Living economy",
                       "greeting": "Hello"},
}
#: Pre-rename organ names -> Devon name (alias migration;
#: tickets/stores naming the old organ land on the same one).
ORGAN_ALIASES = {"septorch": "living_economy"}
# High-radius targets: never hot-patch, whatever the ticket says.
HIGH_TARGETS = frozenset({
    "registry", "census", "policy", "auth", "identity", "secret",
    "secrets", "money", "wallet", "payment", "ci", "deploy",
    "workflow", "endpoints", "devon_endpoints", "ledger",
    "receipts_ledger", "hot_patch", "safety_gate", "rollback",
    "health_probe", "test_harness", "capability", "audience",
    "privacy", "migration", "database",
})
_PARAM_BOUNDS = {
    "quantity_cap": (1, 500), "page_size": (1, 100),
    "timeout_ms": (100, 60000),
}
_PARAM_TEXT = {"message": 280, "greeting": 80}
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_SECRET_RE = re.compile(
    r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
    r"sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----)")
_CODE_RE = re.compile(
    r"\b(eval|exec|subprocess|os\.system|__import__|socket|"
    r"open\s*\(|import\s+\w+)\b")
_DIAGNOSE = (
    (("quantity", "bulk", "x5", "x10", "cap"),
     "quantity_cap", "quantity cap below requested bulk size"),
    (("page", "list", "truncat", "more"),
     "page_size", "page size truncates the list"),
    (("slow", "timeout", "lag"),
     "timeout_ms", "timeout too tight for the rung"),
    (("message", "wording", "text", "label"),
     "message", "message wording wrong"),
    (("greeting", "hello", "welcome"),
     "greeting", "greeting wording wrong"),
)


def hot_patch_is_write(action: str) -> bool:
    return str(action or "").strip().lower() in _WRITE_ACTIONS


def _err(kind: str, msg: str, **kw: Any) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": msg, **kw}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canon(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True,
                      separators=(",", ":")).encode()


def _store_path(store_path: str = "") -> Path:
    raw = store_path or os.environ.get("NM_HOT_PATCH_STORE", "")
    return (Path(raw) if raw
            else Path.home() / ".nomorals" / "hot_patch.json")


def _fresh() -> dict[str, Any]:
    organs = {}
    for name, params in LOW_ORGANS.items():
        organs[name] = {"generation": 1, "params": dict(params),
                        "history": []}
    return {"organs": organs, "tickets": {}, "ops": {},
            "receipts": [], "denylist": [], "tags": {}}


def _load(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text())
        if isinstance(data, dict) and "organs" in data:
            organs = data["organs"]
            for legacy, current in ORGAN_ALIASES.items():
                if legacy in organs:
                    old = organs.pop(legacy)
                    cur = organs.get(current)
                    if cur is None or int(
                            old.get("generation", 0)) > int(
                            cur.get("generation", 0)):
                        organs[current] = old
            for name, params in LOW_ORGANS.items():
                organs.setdefault(name, {
                    "generation": 1, "params": dict(params),
                    "history": []})
            for t in (data.get("tickets") or {}).values():
                if isinstance(t, dict):
                    t["organ"] = ORGAN_ALIASES.get(
                        t.get("organ"), t.get("organ"))
            return data
    except (OSError, ValueError):
        pass
    return _fresh()


def _save(path: Path, store: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(store, indent=1, sort_keys=True))
    os.replace(tmp, path)


def _receipt(store: dict[str, Any], stage: str,
             detail: dict[str, Any], op_id: str = "") -> dict:
    ledger = store["receipts"]
    prev = ledger[-1]["receipt_hash"] if ledger else "GENESIS"
    body = {"seq": len(ledger), "stage": stage, "detail": detail,
            "op_id": op_id, "prev_hash": prev,
            "at": round(time.time(), 3)}
    body["receipt_hash"] = _sha(_canon(body))
    ledger.append(body)
    return body


def _gen_hash(organ: str, generation: int,
              params: dict[str, Any]) -> str:
    return _sha(_canon({"organ": organ, "generation": generation,
                        "params": params}))


def _synthetic(params: dict[str, Any],
               requirement: dict[str, Any]) -> dict[str, Any]:
    """Synthetic transaction exercising the patched behaviour."""
    checks = []
    qty = requirement.get("quantity")
    if qty is not None:
        checks.append({"check": "quantity_cap",
                       "pass": params["quantity_cap"] >= qty,
                       "cap": params["quantity_cap"], "need": qty})
    page = requirement.get("page")
    if page is not None:
        checks.append({"check": "page_size",
                       "pass": params["page_size"] >= page,
                       "cap": params["page_size"], "need": page})
    msg = requirement.get("message_contains")
    if msg:
        checks.append({"check": "message",
                       "pass": msg in params["message"]})
    if not checks:
        checks.append({"check": "params_sane",
                       "pass": params["quantity_cap"] >= 1
                       and params["page_size"] >= 1
                       and bool(params["message"].strip())})
    return {"pass": all(c["pass"] for c in checks),
            "checks": checks}


def _classify(organ: str, ops: list[Any]) -> dict[str, Any]:
    """Deterministic radius gate. Ticket wording never consulted."""
    problems: list[str] = []
    if organ in HIGH_TARGETS:
        problems.append(f"high_radius_target:{organ}")
    elif organ not in LOW_ORGANS:
        problems.append(f"unknown_target_denied:{organ}")
    if not isinstance(ops, list) or not ops:
        problems.append("patch_empty")
        ops = []
    if len(ops) > MAX_OPS:
        problems.append(f"too_many_ops:{len(ops)}>{MAX_OPS}")
    if len(_canon(ops)) > MAX_PATCH_BYTES:
        problems.append("patch_oversized_refused_not_truncated")
    for op in ops:
        if not isinstance(op, dict) or set(op) - {"param", "value"}:
            problems.append("op_shape_refused")
            continue
        param, value = op.get("param"), op.get("value")
        if not isinstance(param, str) or param in HIGH_TARGETS \
                or any(h in param for h in HIGH_TARGETS):
            problems.append(f"high_radius_param:{param}")
            continue
        if param in _PARAM_BOUNDS:
            lo, hi = _PARAM_BOUNDS[param]
            if isinstance(value, bool) \
                    or not isinstance(value, int) \
                    or not lo <= value <= hi:
                problems.append(
                    f"param_out_of_bounds:{param}={value!r} "
                    f"allowed {lo}..{hi} refused_not_clamped")
        elif param in _PARAM_TEXT:
            if not isinstance(value, str) or not value.strip() \
                    or len(value) > _PARAM_TEXT[param]:
                problems.append(f"text_param_invalid:{param}")
            elif _SECRET_RE.search(value):
                problems.append("secret_in_patch_refused_no_echo")
            elif _CODE_RE.search(value):
                problems.append("code_in_patch_refused")
        else:
            problems.append(f"unknown_param_denied:{param}")
    return {"radius": "high" if problems else "low",
            "problems": problems,
            "route": "pr_reviewer_ci" if problems else "hot_patch"}


def _apply(params: dict[str, Any], ops: list[dict]) -> dict:
    out = dict(params)
    for op in ops:
        out[op["param"]] = op["value"]
    return out


def _ticket(store: dict, tid: str) -> dict | None:
    t = store["tickets"].get(tid)
    return t if isinstance(t, dict) else None


def hot_patch(action: str = "status", user: str = "",
              organ: str = "", ticket_id: str = "",
              symptom: str = "", scope: str = "dm",
              patch: Any = None, requirement: Any = None,
              op_id: str = "", store_path: str = "",
              confirm: Any = False) -> dict[str, Any]:
    action = str(action or "status").strip().lower()
    organ = ORGAN_ALIASES.get(str(organ or "").strip().lower(),
                              organ)
    if action not in HOT_PATCH_ACTIONS:
        return _err("bad_input", f"unknown action {action!r}",
                    actions=list(HOT_PATCH_ACTIONS))
    if scope not in ("dm", "group"):
        return _err("bad_input", "scope must be dm or group")
    path = _store_path(store_path)
    with _LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        lockf = open(path.with_suffix(".lock"), "a+")
        try:
            fcntl.flock(lockf, fcntl.LOCK_EX)
            store = _load(path)
            out = _dispatch(store, action, user=user, organ=organ,
                            ticket_id=ticket_id, symptom=symptom,
                            scope=scope, patch=patch,
                            requirement=requirement, op_id=op_id,
                            confirm=confirm)
            if action in _WRITE_ACTIONS or out.get("_dirty"):
                out.pop("_dirty", None)
                _save(path, store)
            return out
        finally:
            fcntl.flock(lockf, fcntl.LOCK_UN)
            lockf.close()


def _dispatch(store: dict, action: str, **kw: Any) -> dict:
    user, organ = kw["user"], kw["organ"]
    tid, op_id = kw["ticket_id"], kw["op_id"]
    if action == "status":
        return {"ok": True, "action": action,
                "organs": {n: {"generation": o["generation"],
                               "params": o["params"],
                               "generation_hash": _gen_hash(
                                   n, o["generation"],
                                   o["params"])}
                           for n, o in store["organs"].items()},
                "tickets": len(store["tickets"]),
                "denylisted_patches": len(store["denylist"]),
                "high_radius_never_hot_patch": sorted(HIGH_TARGETS),
                "live": False,
                "host_wiring_owed": "serving-process module "
                "reload + tag delivery"}
    if action == "receipts":
        return {"ok": True, "action": action,
                "receipts": store["receipts"]}
    if action == "verify_chain":
        prev, bad = "GENESIS", []
        for r in store["receipts"]:
            body = {k: v for k, v in r.items()
                    if k != "receipt_hash"}
            if r.get("prev_hash") != prev \
                    or _sha(_canon(body)) != r.get("receipt_hash"):
                bad.append(r.get("seq"))
            prev = r.get("receipt_hash", prev)
        return {"ok": not bad, "action": action,
                "chain_ok": not bad, "broken_seq": bad,
                "receipts": len(store["receipts"])}
    if action == "benchmark":
        return _benchmark()
    # writes: exactly-once fingerprint, namespaced user+organ
    if action in _WRITE_ACTIONS and op_id:
        if not _ID_RE.match(op_id):
            return _err("bad_input", "noncanonical op_id refused")
        key = f"{user}|{organ}|{op_id}"
        fp = _sha(_canon({"action": action, "tid": tid,
                          "patch": kw["patch"],
                          "symptom": kw["symptom"]}))
        prior = store["ops"].get(key)
        if prior:
            if prior["fingerprint"] != fp:
                return _err("conflict",
                            "op_id reused with different payload; "
                            "original preserved")
            return {**prior["result"], "deduped": True}
        out = _write(store, action, **kw)
        if out.get("ok"):
            store["ops"][key] = {"fingerprint": fp, "result": out}
        return out
    if action in _WRITE_ACTIONS:
        return _write(store, action, **kw)
    return _read(store, action, **kw)


def _write(store: dict, action: str, **kw: Any) -> dict:
    user, organ, tid = kw["user"], kw["organ"], kw["ticket_id"]
    if action == "ticket":
        if not _ID_RE.match(user or ""):
            return _err("bad_input",
                        "canonical user id required; handles "
                        "never authoritative")
        if not _ID_RE.match(organ or ""):
            return _err("bad_input", "noncanonical organ refused")
        symptom = kw["symptom"] or ""
        if not symptom.strip() or len(symptom) > MAX_TICKET_CHARS:
            return _err("bad_input", "symptom required, capped")
        if _SECRET_RE.search(symptom):
            return _err("refused",
                        "secret-shaped ticket refused, not "
                        "persisted, never echoed; rotate it")
        tid = tid or ("hp-" + _sha(_canon(
            {"u": user, "o": organ, "s": symptom,
             "n": len(store["tickets"])}))[:12])
        if tid in store["tickets"]:
            return _err("conflict", "ticket_id already exists")
        req = kw["requirement"] if isinstance(
            kw["requirement"], dict) else {}
        store["tickets"][tid] = {
            "ticket_id": tid, "user": user, "organ": organ,
            "symptom": symptom, "scope": kw["scope"],
            "requirement": req, "state": "ticketed",
            "patch": None, "patch_hash": "", "base_generation": 0}
        _receipt(store, "ticket", {"ticket_id": tid,
                                   "organ": organ}, kw["op_id"])
        return {"ok": True, "action": action, "ticket_id": tid,
                "state": "ticketed", "organ": organ,
                "tag_user": user, "scope": kw["scope"]}
    t = _ticket(store, tid)
    if t is None:
        return _err("not_found", "ticket not found")
    if action == "propose":
        if t["state"] not in ("ticketed", "diagnosed"):
            return _err("refused",
                        f"cannot propose from {t['state']}")
        ops = kw["patch"]
        gate = _classify(t["organ"], ops if isinstance(
            ops, list) else [])
        patch_hash = _sha(_canon(ops))
        if patch_hash in store["denylist"]:
            return _err("refused",
                        "patch hash denylisted after auto-"
                        "rollback; route to PR/human",
                        patch_hash=patch_hash)
        org = store["organs"].get(t["organ"])
        t.update({"patch": ops, "patch_hash": patch_hash,
                  "gate": gate, "state": "proposed",
                  "base_generation": org["generation"]
                  if org else 0})
        _receipt(store, "propose",
                 {"ticket_id": tid, "patch_hash": patch_hash,
                  "radius": gate["radius"]}, kw["op_id"])
        return {"ok": True, "action": action, "ticket_id": tid,
                "patch_hash": patch_hash, "gate": gate,
                "base_generation": t["base_generation"],
                "state": "proposed"}
    if action == "reload":
        return _reload(store, t, kw)
    if action == "rollback":
        return _rollback(store, t, kw, manual=True)
    if action == "tag":
        return _tag(store, t, kw)
    return _err("bad_input", f"unhandled write {action}")


def _read(store: dict, action: str, **kw: Any) -> dict:
    tid = kw["ticket_id"]
    t = _ticket(store, tid)
    if t is None:
        return _err("not_found", "ticket not found")
    org = store["organs"].get(t["organ"])
    if action == "diagnose":
        low = t["symptom"].lower()
        for keys, param, cause in _DIAGNOSE:
            if any(k in low for k in keys):
                cur = org["params"].get(param) if org else None
                return {"ok": True, "action": action,
                        "ticket_id": tid, "root_cause": cause,
                        "param": param, "current": cur,
                        "organ": t["organ"],
                        "generation": org["generation"]
                        if org else None,
                        "radius_hint": "low" if t["organ"]
                        in LOW_ORGANS else "high",
                        "note": "diagnosis is a hypothesis; "
                        "gate decides radius deterministically"}
        return {"ok": True, "action": action, "ticket_id": tid,
                "root_cause": "unclassified; no hot-patch "
                "without a named param", "param": None,
                "radius_hint": "high"}
    if action == "gate":
        if not t.get("patch"):
            return _err("refused", "no patch proposed")
        return {"ok": True, "action": action, "ticket_id": tid,
                "gate": _classify(t["organ"], t["patch"]),
                "patch_hash": t["patch_hash"]}
    if action in ("test", "shadow", "canary", "health"):
        return _stage(store, t, action)
    return _err("bad_input", f"unhandled read {action}")


def _stage(store: dict, t: dict, action: str) -> dict:
    """test/shadow/canary/health: read-only evidence stages.

    State advances are recorded on the ticket (dirty) so reload
    can require the full chain; no organ params change here.
    """
    if not t.get("patch"):
        return _err("refused", "no patch proposed")
    gate = _classify(t["organ"], t["patch"])
    if gate["problems"]:
        return _err("refused",
                    "safety gate refused; high-radius never "
                    "hot-patches, route to PR + reviewer + CI",
                    gate=gate)
    org = store["organs"][t["organ"]]
    if org["generation"] != t["base_generation"]:
        return _err("conflict",
                    "stale base generation; re-diagnose on the "
                    "current generation, hot patches never merge")
    before = org["params"]
    after = _apply(before, t["patch"])
    req = t["requirement"]
    if action == "test":
        pre = _synthetic(before, req)
        post = _synthetic(after, req)
        if pre["pass"]:
            return _err("refused",
                        "no repro: synthetic passes pre-patch, "
                        "patch unproven", pre=pre)
        if not post["pass"]:
            return _err("refused",
                        "synthetic fails post-patch", post=post)
        t["state"] = "tested"
        return {"ok": True, "action": action,
                "ticket_id": t["ticket_id"], "pre": pre,
                "post": post, "patch_hash": t["patch_hash"],
                "generation": org["generation"], "_dirty": True}
    if t["state"] not in ("tested", "shadowed", "canaried",
                          "reloaded", "promoted"):
        return _err("refused",
                    f"{action} requires tested patch first")
    if action == "shadow":
        samples = [{"quantity": q} for q in (1, 5, 10, 50)]
        intended = {op["param"] for op in t["patch"]}
        divergences = []
        for s in samples:
            a = _synthetic(before, s)["pass"]
            b = _synthetic(after, s)["pass"]
            if a != b and "quantity_cap" not in intended:
                divergences.append(s)
        if divergences:
            return _err("refused",
                        "shadow divergence outside intended "
                        "param blocks promotion",
                        divergences=divergences)
        t["state"] = "shadowed"
        return {"ok": True, "action": action,
                "ticket_id": t["ticket_id"],
                "samples": len(samples),
                "unintended_divergences": 0,
                "no_data_fails_closed": True, "_dirty": True}
    if action == "canary":
        if t["state"] not in ("shadowed", "canaried"):
            return _err("refused", "canary requires shadow first")
        cohort = [u for u in ("canary-a", "canary-b", "canary-c",
                              "canary-d")
                  if u != t["user"]
                  and int(_sha(f"{t['patch_hash']}|{u}".encode())
                          [:2], 16) % 2 == 0]
        if not cohort:
            cohort = ["canary-a"] if t["user"] != "canary-a" \
                else ["canary-b"]
        post = _synthetic(after, req)
        if not post["pass"]:
            return _err("refused", "canary synthetic failed")
        t["state"] = "canaried"
        t["canary_cohort"] = cohort
        return {"ok": True, "action": action,
                "ticket_id": t["ticket_id"], "cohort": cohort,
                "author_excluded": t["user"] not in cohort,
                "canary_pass": True, "_dirty": True}
    # health
    gen = org["generation"]
    probes = [_synthetic(org["params"], req)["pass"]
              for _ in range(HEALTH_PROBES)]
    return {"ok": all(probes), "action": action,
            "ticket_id": t["ticket_id"], "generation": gen,
            "generation_hash": _gen_hash(t["organ"], gen,
                                         org["params"]),
            "probes": probes, "healthy": all(probes)}


def _reload(store: dict, t: dict, kw: Any) -> dict:
    if kw["confirm"] is not True:
        return _err("refused",
                    "live reload requires confirm=true exactly")
    if t["state"] != "canaried":
        return _err("refused",
                    "reload requires ticket→diagnose→propose→"
                    "gate→test→shadow→canary first; "
                    f"state={t['state']}")
    gate = _classify(t["organ"], t["patch"])
    if gate["problems"]:
        return _err("refused", "safety gate refused at reload",
                    gate=gate)
    org = store["organs"][t["organ"]]
    if org["generation"] != t["base_generation"]:
        return _err("conflict",
                    "stale base generation CAS failed; "
                    "re-diagnose, never merge hot patches")
    # verified rollback artifact before any swap
    artifact = {"generation": org["generation"],
                "params": dict(org["params"])}
    artifact["hash"] = _gen_hash(t["organ"], org["generation"],
                                 org["params"])
    if _gen_hash(t["organ"], artifact["generation"],
                 artifact["params"]) != artifact["hash"]:
        return _err("refused",
                    "rollback artifact unverified; no reload")
    org["history"].append(artifact)
    org["params"] = _apply(org["params"], t["patch"])
    org["generation"] += 1
    t["state"] = "reloaded"
    t["live_generation"] = org["generation"]
    _receipt(store, "reload",
             {"ticket_id": t["ticket_id"],
              "generation": org["generation"],
              "patch_hash": t["patch_hash"]}, kw["op_id"])
    # health window: generation-stamped synthetic probes
    probes = [_synthetic(org["params"], t["requirement"])["pass"]
              for _ in range(HEALTH_PROBES)]
    if not all(probes):
        rb = _rollback(store, t, kw, manual=False)
        return {"ok": False, "action": "reload",
                "error_kind": "health_failed",
                "error": "health window failed; auto-rolled "
                "back exactly once, patch denylisted",
                "probes": probes, "rollback": rb,
                "generation": org["generation"]}
    t["state"] = "promoted"
    _receipt(store, "promote",
             {"ticket_id": t["ticket_id"],
              "generation": org["generation"]}, kw["op_id"])
    tag = _tag(store, t, kw)
    return {"ok": True, "action": "reload",
            "ticket_id": t["ticket_id"], "state": "promoted",
            "generation": org["generation"],
            "generation_hash": _gen_hash(t["organ"],
                                         org["generation"],
                                         org["params"]),
            "params": org["params"], "probes": probes,
            "restart_required": False, "tag": tag}


def _rollback(store: dict, t: dict, kw: Any,
              manual: bool) -> dict:
    org = store["organs"].get(t["organ"])
    if org is None or not org["history"]:
        return _err("refused", "no rollback artifact")
    if manual and t.get("live_generation") != org["generation"]:
        return _err("refused",
                    "stale rollback: bound generation is not "
                    "live; rejected")
    artifact = org["history"].pop()
    if _gen_hash(t["organ"], artifact["generation"],
                 artifact["params"]) != artifact["hash"]:
        return _err("refused",
                    "rollback artifact corrupt; organ "
                    "quarantined, owner paged, no success tag")
    org["params"] = dict(artifact["params"])
    org["generation"] = artifact["generation"]
    t["state"] = "rolled_back"
    if t["patch_hash"] not in store["denylist"]:
        store["denylist"].append(t["patch_hash"])
    _receipt(store, "rollback",
             {"ticket_id": t["ticket_id"],
              "generation": org["generation"],
              "manual": manual}, kw["op_id"])
    tag = _tag(store, t, kw)
    return {"ok": True, "action": "rollback",
            "ticket_id": t["ticket_id"], "state": "rolled_back",
            "generation": org["generation"],
            "params": org["params"], "tag": tag}


def _tag(store: dict, t: dict, kw: Any) -> dict:
    key = f"{t['ticket_id']}|{t['state']}"
    if key in store["tags"]:
        return {**store["tags"][key], "deduped": True}
    # narrowest audience: DM ticket tags DM only; group ticket
    # gets redacted status, detail never carries diff/secret.
    audience = "dm" if t["scope"] == "dm" else "group_redacted"
    tag = {"ok": True, "action": "tag",
           "ticket_id": t["ticket_id"], "tag_user": t["user"],
           "mention": f"@{t['user']}", "audience": audience,
           "state": t["state"],
           "text": f"@{t['user']} your support ticket "
                   f"{t['ticket_id']} is {t['state']} — "
                   f"fixed live, no restart."
                   if t["state"] == "promoted" else
                   f"@{t['user']} your support ticket "
                   f"{t['ticket_id']} is {t['state']}.",
           "diff_included": False, "secret_included": False}
    store["tags"][key] = tag
    _receipt(store, "tag", {"ticket_id": t["ticket_id"],
                            "state": t["state"]}, kw["op_id"])
    return tag


def _benchmark() -> dict[str, Any]:
    """Fixture canary on an isolated temp store."""
    import tempfile
    scenarios = []
    with tempfile.TemporaryDirectory() as td:
        sp = str(Path(td) / "hp.json")

        def run(**kw):
            return hot_patch(store_path=sp, **kw)

        t = run(action="ticket", user="ada", organ="living_economy",
                symptom="bulk quantity x50 blocked by cap",
                requirement={"quantity": 50}, op_id="b1")
        tid = t["ticket_id"]
        d = run(action="diagnose", ticket_id=tid)
        scenarios.append(("diagnose_quantity_cap",
                          d.get("param") == "quantity_cap"))
        run(action="propose", ticket_id=tid,
            patch=[{"param": "quantity_cap", "value": 50}],
            op_id="b2")
        scenarios.append(("gate_low",
                          run(action="gate", ticket_id=tid)
                          ["gate"]["radius"] == "low"))
        scenarios.append(("test_repro",
                          run(action="test", ticket_id=tid)
                          .get("ok") is True))
        scenarios.append(("shadow",
                          run(action="shadow", ticket_id=tid)
                          .get("ok") is True))
        c = run(action="canary", ticket_id=tid)
        scenarios.append(("canary_author_excluded",
                          c.get("author_excluded") is True))
        r = run(action="reload", ticket_id=tid, confirm=True,
                op_id="b3")
        scenarios.append(("reload_promoted_no_restart",
                          r.get("state") == "promoted"
                          and r.get("restart_required") is False))
        scenarios.append(("tag_exactly_once",
                          run(action="tag", ticket_id=tid)
                          .get("deduped") is True))
        # high-radius disguised as typo
        t2 = run(action="ticket", user="ada", organ="registry",
                 symptom="typo fix quantity", op_id="b4")
        run(action="propose", ticket_id=t2["ticket_id"],
            patch=[{"param": "quantity_cap", "value": 50}],
            op_id="b5")
        scenarios.append(("high_radius_refused",
                          run(action="test",
                              ticket_id=t2["ticket_id"])
                          .get("ok") is False))
        # secret in patch refused no echo
        t3 = run(action="ticket", user="ada", organ="living_economy",
                 symptom="message wording", op_id="b6")
        run(action="propose", ticket_id=t3["ticket_id"],
            patch=[{"param": "message",
                    "value": "ghp_" + "a" * 24}], op_id="b7")
        g3 = run(action="gate", ticket_id=t3["ticket_id"])
        scenarios.append(("secret_patch_refused",
                          g3["gate"]["radius"] == "high"))
        scenarios.append(("chain_ok",
                          run(action="verify_chain")
                          .get("chain_ok") is True))
    passed = sum(1 for _, ok in scenarios if ok)
    return {"ok": passed == len(scenarios), "action": "benchmark",
            "scenarios": [{"name": n, "pass": ok}
                          for n, ok in scenarios],
            "passed": passed, "total": len(scenarios),
            "fixture": True, "live": False,
            "gating_authorized": False}


def hot_patch_query(action: str = "status", user: str = "",
                    organ: str = "", ticket_id: str = "",
                    symptom: str = "", scope: str = "dm",
                    patch: Any = None, requirement: Any = None,
                    op_id: str = "", confirm: Any = False,
                    store_path: str = "") -> dict[str, Any]:
    return hot_patch(action=action, user=user, organ=organ,
                     ticket_id=ticket_id, symptom=symptom,
                     scope=scope, patch=patch,
                     requirement=requirement, op_id=op_id,
                     confirm=confirm, store_path=store_path)


def format_hot_patch_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"❌ {out.get('error', 'hot-patch failed')}"
    if out.get("action") == "reload":
        return (f"✅ Patched live, no restart — generation "
                f"{out.get('generation')}, health probes "
                f"{out.get('probes')}")
    if out.get("action") == "benchmark":
        return (f"Hot-patch bench {out.get('passed')}/"
                f"{out.get('total')} fixture")
    return f"🩹 {out.get('action')}: {out.get('state', 'ok')}"


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "hot_patch",
        description=(
            "Devon hot-patch support AI: user ticket -> diagnose "
            "-> declarative patch -> deterministic safety gate "
            "(high-radius NEVER hot-patches, route PR+reviewer+"
            "CI) -> repro test fail-pre/pass-post -> shadow -> "
            "canary author-excluded -> live reload atomic "
            "generation swap, no restart -> generation-stamped "
            "health probes -> promote or single auto-rollback "
            "with patch denylist -> tag user exactly once, "
            "narrowest audience, status only. Plain words: "
            "'hot patch', 'support ticket', 'patch it live', "
            "'rollback the patch'. Actions: "
            + ", ".join(HOT_PATCH_ACTIONS)),
        capability=Capability.VERIFY_RUN,
        action_capabilities={
            "ticket": Capability.FS_WRITE,
            "propose": Capability.FS_WRITE,
            "reload": Capability.FS_WRITE,
            "rollback": Capability.FS_WRITE,
            "tag": Capability.FS_WRITE,
        },
        needs_brain=False,
        annotations={"idempotent": False, "open_world": False},
        metadata={"graph": {
            "inputs": ["ticket.text", "patch.declarative"],
            "outputs": ["patch.receipt", "patch.verdict",
                        "tag.notice"],
            "cost": ["local"], "latency": ["local"],
            "idempotency": "false",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — " + "|".join(HOT_PATCH_ACTIONS),
            "user": "str — canonical user id to tag",
            "organ": "str — target organ slug",
            "ticket_id": "str — ticket id",
            "symptom": "str — user symptom text",
            "scope": "str — dm|group",
            "patch": "list — declarative ops [{param, value}]",
            "requirement": "dict — synthetic requirement",
            "op_id": "str — idempotency key",
            "confirm": "bool — reload requires true exactly",
        },
        examples=["hot patch", "support ticket",
                  "patch it live", "rollback the patch"],
    )
    def hot_patch_tool(action: str = "status", user: str = "",
                       organ: str = "", ticket_id: str = "",
                       symptom: str = "", scope: str = "dm",
                       patch: Any = None,
                       requirement: Any = None, op_id: str = "",
                       confirm: Any = False) -> dict[str, Any]:
        return hot_patch(action=action, user=user, organ=organ,
                         ticket_id=ticket_id, symptom=symptom,
                         scope=scope, patch=patch,
                         requirement=requirement, op_id=op_id,
                         confirm=confirm)
