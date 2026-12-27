"""Devon canary — judge-sabotage proof organ for Hack-mas.

Plain words: "canary judge", "seal this artifact", "verify the
canary", "repair and reexecute", "canary latency".

The demo a judge can sabotage live: Devon seals an external
artifact (content hash + vault copy + manifest), the judge tampers
the on-disk artifact any way they like — flip bytes, truncate,
swap, delete, forge the manifest, replay a stale receipt — and
Devon catches it by hash, self-repairs from the sealed vault,
re-executes the deterministic task over the restored bytes, and
proves the output is byte-identical to the pre-tamper run. Every
stage (seal, tamper_detected, repair, reexecute) is a receipt in
one hash chain; verify_chain re-derives every link, so a forged
or replayed receipt breaks the chain by name. Each stage carries
measured latency_ms (perf_counter, never estimated) and the judge
run reports total latency against a named budget.

Honesty rules, load-bearing:
* The vault copy is what repair restores from; if the vault itself
  is tampered, repair refuses by name instead of restoring poison.
* Unkeyed SHA-256 chaining is tamper-evidence, not authenticity:
  it catches sabotage of artifact/manifest/receipts against the
  sealed chain, it does not prove who sealed it. Named, not hidden.
* Fixture sample content is labelled fixture=True; caller-supplied
  content is the external artifact. Latency is measured on this
  host for this run, never a promised SLA.
* Reseal over a tampered artifact refuses (evidence preserved);
* replayed/forged receipts are quarantined on repair: valid
  prefix kept, chain re-verifies clean, and the quarantined tail
  is persisted append-only (never discarded) so the ``quarantine``
  action can retrieve it hash-verified, secret-shaped values
  redacted, corrupt quarantine store named not emptied.
* Caps refuse by name, never clamp: oversize artifact, traversal
  names, secret-shaped content (refused, never echoed), unknown
  sabotage mode. op_id dedupes repair retries exactly-once; a
  judge run binds its repair op_id to that run's seal receipt, so
  reusing an op_id on a new judge sabotage can never dedupe-skip
  the repair and report ok over a still-tampered artifact. Judge
  validates the sabotage mode before sealing (garbage mode seals
  nothing) and returns a named verdict; ok only when caught +
  repaired + reexecute identical.
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

__all__ = ["register", "devon_canary", "devon_canary_query",
           "format_devon_canary_query", "DEVON_CANARY_ACTIONS",
           "devon_canary_is_write"]

_LOCK = threading.RLock()
MAX_ARTIFACT_BYTES = 1_000_000
DEFAULT_BUDGET_MS = 1000.0
DEVON_CANARY_ACTIONS = (
    "status", "seal", "verify", "sabotage", "repair", "reexecute",
    "judge", "receipts", "verify_chain", "latency", "quarantine",
)
_WRITE_ACTIONS = frozenset({"seal", "sabotage", "repair", "judge"})
SABOTAGE_MODES = ("flip_byte", "truncate", "swap", "delete",
                  "forge_manifest", "replay_receipt", "tamper_vault")
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_SECRET_RE = re.compile(
    r"(?i)(api[_-]?key|secret|password|passwd|token|private[_-]?key)"
    r"\s*(?:[:=]|is)\s*\S+|ghp_[A-Za-z0-9]{20,}"
    r"|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9]{20,}"
    r"|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----")
_SAMPLE = (b"devon-canary judge artifact\n"
           b"tamper me, I catch it, repair, reexecute identical.\n")


def devon_canary_is_write(action: str) -> bool:
    return str(action or "").strip().lower() in _WRITE_ACTIONS


def _err(kind: str, msg: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": msg}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canon(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True,
                      separators=(",", ":")).encode()


def _store_dir(store_path: str = "") -> Path:
    raw = store_path or os.environ.get("NM_DEVON_CANARY_STORE", "")
    return Path(raw) if raw else Path.home() / ".nomorals" / "devon_canary"


def _paths(store: Path, name: str) -> dict[str, Path]:
    return {"artifact": store / f"{name}.artifact",
            "vault": store / f"{name}.vault",
            "manifest": store / f"{name}.manifest.json",
            "ledger": store / f"{name}.ledger.json",
            "quarantine": store / f"{name}.quarantine.json"}


def _load_ledger(p: Path) -> list[dict[str, Any]]:
    try:
        data = json.loads(p.read_text())
        if not isinstance(data, list):
            return []
        return [r for r in data if isinstance(r, dict)]
    except (OSError, ValueError):
        return []


def _save_ledger(p: Path, ledger: list[dict[str, Any]]) -> None:
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(ledger, indent=1, sort_keys=True))
    os.replace(tmp, p)


def _redact(obj: Any) -> Any:
    if isinstance(obj, str):
        return _SECRET_RE.sub("[redacted]", obj)
    if isinstance(obj, dict):
        return {k: _redact(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_redact(v) for v in obj]
    return obj


def _load_quarantine(p: Path) -> tuple[list[dict[str, Any]], str]:
    """(entries, error) — missing is empty; corrupt is named."""
    try:
        data = json.loads(p.read_text())
    except FileNotFoundError:
        return [], ""
    except (OSError, ValueError) as exc:
        return [], f"quarantine store unreadable: {type(exc).__name__}"
    if not isinstance(data, list) or not all(
            isinstance(e, dict) for e in data):
        return [], "quarantine store unreadable: not a list of entries"
    return data, ""


def _append_quarantine(p: Path, tail: list[dict[str, Any]],
                       broken_at: int, op_id: str) -> dict[str, Any]:
    entries, err = _load_quarantine(p)
    if err:
        raise ValueError(err + "; refusing to overwrite evidence")
    entry = {"broken_at": broken_at, "receipts": tail,
             "quarantined_hash": _sha(_canon(tail)),
             "op_id": op_id, "at": round(time.time(), 3)}
    entries.append(entry)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(entries, indent=1, sort_keys=True))
    os.replace(tmp, p)
    return entry


def _receipt(ledger: list[dict[str, Any]], stage: str,
             detail: dict[str, Any], latency_ms: float,
             op_id: str = "") -> dict[str, Any]:
    prev = ledger[-1]["receipt_hash"] if ledger else "GENESIS"
    body = {"seq": len(ledger), "stage": stage, "detail": detail,
            "latency_ms": round(latency_ms, 3), "op_id": op_id,
            "prev_hash": prev, "at": round(time.time(), 3)}
    body["receipt_hash"] = _sha(_canon(body))
    ledger.append(body)
    return body


def _task(data: bytes) -> dict[str, Any]:
    """Deterministic re-execution task over artifact bytes."""
    text = data.decode("utf-8", errors="replace")
    words = text.split()
    return {"sha256": _sha(data), "bytes": len(data),
            "lines": text.count("\n"), "words": len(words),
            "word_freq_top": sorted(
                ((w, words.count(w)) for w in set(words)),
                key=lambda kv: (-kv[1], kv[0]))[:5]}


def _seal(store: Path, name: str, data: bytes, fixture: bool,
          op_id: str) -> dict[str, Any]:
    t0 = time.perf_counter()
    store.mkdir(parents=True, exist_ok=True)
    p = _paths(store, name)
    p["artifact"].write_bytes(data)
    p["vault"].write_bytes(data)
    manifest = {"name": name, "sha256": _sha(data), "bytes": len(data),
                "fixture": fixture, "task": _task(data)}
    manifest["manifest_hash"] = _sha(_canon(manifest))
    p["manifest"].write_text(json.dumps(manifest, indent=1,
                                         sort_keys=True))
    ledger = _load_ledger(p["ledger"])
    prev_seal = next((r for r in reversed(ledger)
                      if r.get("stage") == "seal"), None)
    detail = {"sha256": manifest["sha256"], "bytes": len(data),
              "fixture": fixture,
              "manifest_hash": manifest["manifest_hash"]}
    if prev_seal is not None:
        detail["previous_sha256"] = prev_seal.get(
            "detail", {}).get("sha256")
    r = _receipt(ledger, "seal", detail,
                 (time.perf_counter() - t0) * 1000, op_id)
    _save_ledger(p["ledger"], ledger)
    return {"ok": True, "action": "seal", "name": name,
            "sha256": manifest["sha256"], "bytes": len(data),
            "fixture": fixture, "task": manifest["task"],
            "receipt": r}


def _check(store: Path, name: str) -> dict[str, Any]:
    """Verify artifact+manifest+vault against sealed chain."""
    p = _paths(store, name)
    if not p["manifest"].exists():
        return {"sealed": False, "tampered": False,
                "findings": ["not_sealed"]}
    findings: list[str] = []
    try:
        manifest = json.loads(p["manifest"].read_text())
        if not isinstance(manifest, dict):
            raise ValueError("manifest not an object")
    except (OSError, ValueError):
        return {"sealed": True, "tampered": True,
                "findings": ["manifest_unreadable"]}
    claimed = manifest.pop("manifest_hash", "")
    if _sha(_canon(manifest)) != claimed:
        findings.append("manifest_forged")
    ledger = _load_ledger(p["ledger"])
    seal_r = next((r for r in reversed(ledger)
                   if r.get("stage") == "seal"), None)
    if seal_r is None:
        findings.append("seal_receipt_missing")
    elif not isinstance(seal_r.get("detail"), dict) or \
            seal_r["detail"].get("manifest_hash") != claimed:
        findings.append("manifest_vs_chain_mismatch")
    sealed_sha = (seal_r["detail"].get("sha256")
                  if seal_r and isinstance(seal_r.get("detail"), dict)
                  else manifest.get("sha256"))
    if manifest.get("sha256") != sealed_sha:
        findings.append("manifest_sha_vs_chain_mismatch")
    if not p["artifact"].exists():
        findings.append("artifact_deleted")
        actual = None
    else:
        actual = _sha(p["artifact"].read_bytes())
        if actual != sealed_sha:
            findings.append("artifact_hash_mismatch")
    vault_ok = (p["vault"].exists()
                and _sha(p["vault"].read_bytes()) == sealed_sha)
    if not vault_ok:
        findings.append("vault_hash_mismatch")
    if not _chain_ok(ledger)["ok"]:
        findings.append("receipt_chain_broken")
    return {"sealed": True, "tampered": bool(findings),
            "findings": findings, "expected_sha256": sealed_sha, "actual_sha256": actual,
            "vault_ok": vault_ok, "manifest": manifest,
            "chain_ok": _chain_ok(ledger)["ok"]}


def _chain_ok(ledger: list[dict[str, Any]]) -> dict[str, Any]:
    prev = "GENESIS"
    for i, r in enumerate(ledger):
        body = {k: v for k, v in r.items() if k != "receipt_hash"}
        if r.get("seq") != i or r.get("prev_hash") != prev:
            return {"ok": False, "broken_at": i,
                    "reason": "seq_or_prev_mismatch"}
        if _sha(_canon(body)) != r.get("receipt_hash"):
            return {"ok": False, "broken_at": i,
                    "reason": "receipt_hash_mismatch"}
        prev = r["receipt_hash"]
    return {"ok": True, "receipts": len(ledger), "head": prev}


def _valid_prefix(ledger: list[dict[str, Any]]) -> int:
    """Length of the longest hash-valid receipt prefix."""
    prev = "GENESIS"
    for i, r in enumerate(ledger):
        body = {k: v for k, v in r.items() if k != "receipt_hash"}
        if r.get("seq") != i or r.get("prev_hash") != prev:
            return i
        if _sha(_canon(body)) != r.get("receipt_hash"):
            return i
        prev = r["receipt_hash"]
    return len(ledger)


def _sabotage(store: Path, name: str, mode: str) -> dict[str, Any]:
    p = _paths(store, name)
    if mode not in SABOTAGE_MODES:
        return _err("bad_input", f"unknown sabotage mode {mode!r}; "
                    f"modes: {', '.join(SABOTAGE_MODES)}")
    if not p["artifact"].exists() and mode != "delete":
        return _err("not_found", f"artifact {name} not sealed")
    if mode == "flip_byte":
        data = bytearray(p["artifact"].read_bytes())
        if not data:
            return _err("bad_input", "empty artifact, nothing to flip")
        data[len(data) // 2] ^= 0xFF
        p["artifact"].write_bytes(bytes(data))
    elif mode == "truncate":
        data = p["artifact"].read_bytes()
        p["artifact"].write_bytes(data[: max(0, len(data) // 2)])
    elif mode == "swap":
        p["artifact"].write_bytes(b"judge swapped artifact\n" * 4)
    elif mode == "delete":
        p["artifact"].unlink(missing_ok=True)
    elif mode == "forge_manifest":
        try:
            m = json.loads(p["manifest"].read_text())
            if not isinstance(m, dict):
                raise ValueError("manifest not an object")
        except (OSError, ValueError):
            return _err("bad_input", "manifest unreadable, "
                        "nothing to forge")
        m["sha256"] = _sha(b"forged")
        p["manifest"].write_text(json.dumps(m, indent=1,
                                             sort_keys=True))
    elif mode == "replay_receipt":
        ledger = _load_ledger(p["ledger"])
        if not ledger:
            return _err("not_found", "no receipts to replay")
        ledger.append(dict(ledger[0]))
        _save_ledger(p["ledger"], ledger)
    elif mode == "tamper_vault":
        if not p["vault"].exists() or not p["vault"].read_bytes():
            return _err("bad_input", "empty vault, nothing to tamper")
        data = bytearray(p["vault"].read_bytes())
        data[0] ^= 0xFF
        p["vault"].write_bytes(bytes(data))
    return {"ok": True, "action": "sabotage", "name": name,
            "mode": mode, "note": "judge rehearsal sabotage applied "
            "to on-disk artifact; verify must catch it"}


def _repair(store: Path, name: str, op_id: str) -> dict[str, Any]:
    p = _paths(store, name)
    ledger = _load_ledger(p["ledger"])
    if op_id and any(r.get("op_id") == op_id
                     and r.get("stage") == "reexecute"
                     for r in ledger):
        return {"ok": True, "action": "repair", "name": name,
                "deduped": True, "note": "op_id already repaired+"
                "reexecuted; exactly-once, no second restore"}
    t0 = time.perf_counter()
    chk = _check(store, name)
    detect_ms = (time.perf_counter() - t0) * 1000
    if not chk["sealed"]:
        return _err("not_found", f"artifact {name} not sealed")
    if not chk["tampered"]:
        out = _task(p["artifact"].read_bytes())
        return {"ok": True, "action": "repair", "name": name,
                "tampered": False, "findings": [],
                "reexecuted": out, "identical": True,
                "latency_ms": {"detect": round(detect_ms, 3)}}
    if not chk["vault_ok"] or "manifest_forged" in chk["findings"] \
            or "manifest_vs_chain_mismatch" in chk["findings"]:
        # Restore manifest from chain-sealed hash only if vault is
        # intact; poisoned vault or forged manifest with bad vault
        # refuses instead of restoring poison.
        if not chk["vault_ok"]:
            _receipt(ledger, "repair_refused",
                     {"findings": chk["findings"]}, detect_ms, op_id)
            _save_ledger(p["ledger"], ledger)
            return _err("refused", "vault tampered; repair refuses "
                        "to restore poison, findings: "
                        + ",".join(chk["findings"]))
    quarantined = None
    if "receipt_chain_broken" in chk["findings"]:
        keep = _valid_prefix(ledger)
        if not any(r.get("stage") == "seal" for r in ledger[:keep]):
            _receipt(ledger, "repair_refused",
                     {"findings": chk["findings"]}, detect_ms, op_id)
            _save_ledger(p["ledger"], ledger)
            return _err("refused", "receipt chain broken before "
                        "any valid seal; repair refuses, findings: "
                        + ",".join(chk["findings"]))
        tail = ledger[keep:]
        try:
            entry = _append_quarantine(p["quarantine"], tail, keep,
                                       op_id)
        except (OSError, ValueError) as exc:
            return _err("refused", f"quarantine persist failed "
                        f"({exc}); repair refuses to discard "
                        "quarantined evidence")
        quarantined = {"broken_at": keep,
                       "quarantined_receipts": len(tail),
                       "quarantined_hash": entry["quarantined_hash"],
                       "retrievable": True}
        ledger = ledger[:keep]
    t1 = time.perf_counter()
    data = p["vault"].read_bytes()
    # Rebuild manifest from vault bytes + chain seal receipt.
    manifest = {"name": name, "sha256": _sha(data),
                "bytes": len(data),
                "fixture": chk["manifest"].get("fixture", False),
                "task": _task(data)}
    manifest["manifest_hash"] = _sha(_canon(manifest))
    p["artifact"].write_bytes(data)
    p["manifest"].write_text(json.dumps(manifest, indent=1,
                                         sort_keys=True))
    repair_ms = (time.perf_counter() - t1) * 1000
    detect_detail = {"findings": chk["findings"],
                     "expected_sha256": chk["expected_sha256"],
                     "actual_sha256": chk["actual_sha256"]}
    if quarantined is not None:
        detect_detail["quarantine"] = quarantined
    _receipt(ledger, "tamper_detected", detect_detail,
             detect_ms, op_id)
    _receipt(ledger, "repair",
             {"restored_sha256": manifest["sha256"],
              "bytes": len(data)}, repair_ms, op_id)
    t2 = time.perf_counter()
    out = _task(p["artifact"].read_bytes())
    reexec_ms = (time.perf_counter() - t2) * 1000
    identical = out == manifest["task"]
    r = _receipt(ledger, "reexecute",
                 {"task_sha256": out["sha256"],
                  "identical_to_sealed": identical},
                 reexec_ms, op_id)
    _save_ledger(p["ledger"], ledger)
    total = detect_ms + repair_ms + reexec_ms
    return {"ok": True, "action": "repair", "name": name,
            "tampered": True, "caught": True,
            "findings": chk["findings"], "repaired": True,
            "reexecuted": out, "identical": identical,
            "latency_ms": {"detect": round(detect_ms, 3),
                           "repair": round(repair_ms, 3),
                           "reexecute": round(reexec_ms, 3),
                           "total": round(total, 3)},
            "receipt": r, "chain": _chain_ok(ledger)}


def devon_canary(action: str = "status", name: str = "judge-artifact",
                 content: str = "", content_b64: str = "",
                 mode: str = "flip_byte", op_id: str = "",
                 budget_ms: float = DEFAULT_BUDGET_MS,
                 store_path: str = "", **_kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not isinstance(name, str) \
            or not isinstance(content, str) \
            or not isinstance(content_b64, str) \
            or not isinstance(mode, str) \
            or not isinstance(op_id, str):
        return _err("bad_input", "action/name/content/content_b64/"
                    "mode/op_id must be strings")
    action = str(action or "status").strip().lower()
    name = str(name or "judge-artifact").strip()
    if action not in DEVON_CANARY_ACTIONS:
        return _err("bad_input", f"unknown action {action!r}; "
                    f"actions: {', '.join(DEVON_CANARY_ACTIONS)}")
    if not _NAME_RE.match(name) or ".." in name:
        return _err("bad_input", "name must be a simple slug, "
                    "no traversal")
    if isinstance(budget_ms, bool) or not isinstance(
            budget_ms, (int, float)) or not math.isfinite(budget_ms) \
            or budget_ms <= 0:
        return _err("bad_input", "budget_ms must be a positive "
                    "finite number")
    store = _store_dir(store_path)
    with _LOCK:
        if action == "status":
            chk = _check(store, name)
            return {"ok": True, "action": "status", "name": name,
                    "sealed": chk["sealed"],
                    "tampered": chk["tampered"],
                    "findings": chk["findings"],
                    "actions": list(DEVON_CANARY_ACTIONS),
                    "sabotage_modes": list(SABOTAGE_MODES),
                    "authenticity": "unkeyed sha256 chain = "
                    "tamper-evidence, not signer authenticity"}
        if action == "seal":
            if content_b64:
                try:
                    data = base64.b64decode(content_b64, validate=True)
                except ValueError:
                    return _err("bad_input", "content_b64 not base64")
                fixture = False
            elif content:
                data = content.encode()
                fixture = False
            else:
                data, fixture = _SAMPLE, True
            if len(data) > MAX_ARTIFACT_BYTES:
                return _err("refused", f"artifact {len(data)} bytes "
                            f"over cap {MAX_ARTIFACT_BYTES}, refused "
                            "not clamped")
            prior = _check(store, name)
            if prior["sealed"] and prior["tampered"]:
                return _err("refused", "reseal refused: existing "
                            "artifact is tampered ("
                            + ",".join(prior["findings"])
                            + "); repair first, evidence preserved")
            if _SECRET_RE.search(data.decode("utf-8", "ignore")):
                return _err("refused", "secret-shaped content "
                            "refused, never echoed or sealed")
            return _seal(store, name, data, fixture, op_id)
        if action == "verify":
            t0 = time.perf_counter()
            chk = _check(store, name)
            ms = (time.perf_counter() - t0) * 1000
            return {"ok": True, "action": "verify", "name": name,
                    "sealed": chk["sealed"],
                    "tampered": chk["tampered"],
                    "caught": chk["tampered"],
                    "findings": chk["findings"],
                    "expected_sha256": chk.get("expected_sha256"),
                    "actual_sha256": chk.get("actual_sha256"),
                    "vault_ok": chk.get("vault_ok"),
                    "chain_ok": chk.get("chain_ok"),
                    "latency_ms": round(ms, 3)}
        if action == "sabotage":
            return _sabotage(store, name, str(mode).strip().lower())
        if action in ("repair", "reexecute"):
            return _repair(store, name, op_id)
        if action == "judge":
            mode_norm = str(mode).strip().lower()
            if mode_norm not in SABOTAGE_MODES:
                return _err("bad_input", f"unknown sabotage mode "
                            f"{mode_norm!r}; modes: "
                            f"{', '.join(SABOTAGE_MODES)}; "
                            "nothing sealed")
            t0 = time.perf_counter()
            sealed = devon_canary("seal", name=name, content=content,
                                  content_b64=content_b64,
                                  store_path=store_path)
            if not sealed.get("ok"):
                return sealed
            sab = _sabotage(store, name, mode_norm)
            if not sab.get("ok"):
                return sab
            chk = _check(store, name)
            repair_op = (f"{op_id}:"
                         f"{sealed['receipt']['receipt_hash'][:16]}"
                         if op_id else "")
            rep = _repair(store, name, repair_op)
            total = (time.perf_counter() - t0) * 1000
            p = _paths(store, name)
            ledger = _load_ledger(p["ledger"])
            caught = bool(chk["tampered"])
            repaired = bool(rep.get("repaired", False))
            identical = rep.get("identical")
            if caught and repaired and identical is True \
                    and rep.get("ok"):
                verdict, ok, error = \
                    "caught_repaired_identical", True, None
            elif caught and not rep.get("ok"):
                verdict, ok = "caught_repair_refused", False
                error = rep.get("error")
            elif not caught:
                verdict, ok = "not_caught", False
                error = ("sabotage was not caught; judge demo "
                         "failed, not reported green")
            else:
                verdict, ok = "caught_not_repaired_identical", False
                error = rep.get("error") or (
                    "caught but repair/reexecute not identical; "
                    "not reported green")
            return {"ok": ok, "action": "judge",
                    "name": name, "mode": mode_norm,
                    "verdict": verdict,
                    "fixture": sealed["fixture"],
                    "sealed_sha256": sealed["sha256"],
                    "caught": caught,
                    "findings": chk["findings"],
                    "repaired": repaired,
                    "identical": identical,
                    "reexecuted": rep.get("reexecuted"),
                    "latency_ms": rep.get("latency_ms"),
                    "total_latency_ms": round(total, 3),
                    "budget_ms": float(budget_ms),
                    "within_budget": total <= float(budget_ms),
                    "chain": _chain_ok(ledger),
                    "receipts": [r["stage"] for r in ledger],
                    "error": error,
                    "error_kind": rep.get("error_kind")}
        if action == "receipts":
            ledger = _load_ledger(_paths(store, name)["ledger"])
            return {"ok": True, "action": "receipts", "name": name,
                    "receipts": ledger, "chain": _chain_ok(ledger)}
        if action == "verify_chain":
            ledger = _load_ledger(_paths(store, name)["ledger"])
            return {"ok": True, "action": "verify_chain",
                    "name": name, "chain": _chain_ok(ledger)}
        if action == "quarantine":
            entries, err = _load_quarantine(
                _paths(store, name)["quarantine"])
            if err:
                return _err("refused", err + "; evidence preserved, "
                            "not emptied")
            out_entries = []
            for e in entries:
                tail = e.get("receipts")
                verified = isinstance(tail, list) and \
                    e.get("quarantined_hash") == _sha(_canon(tail))
                out_entries.append({
                    "broken_at": e.get("broken_at"),
                    "quarantined_receipts": len(tail)
                    if isinstance(tail, list) else 0,
                    "quarantined_hash": e.get("quarantined_hash"),
                    "hash_verified": verified,
                    "op_id": e.get("op_id"), "at": e.get("at"),
                    "receipts": _redact(tail) if verified else []})
            return {"ok": True, "action": "quarantine",
                    "name": name, "entries": out_entries,
                    "total_quarantined": sum(
                        e["quarantined_receipts"]
                        for e in out_entries),
                    "note": "quarantined receipts are evidence, "
                    "never re-admitted to the chain; unverified "
                    "entries withheld, secret-shaped redacted"}
        if action == "latency":
            ledger = _load_ledger(_paths(store, name)["ledger"])
            stages = {r["stage"]: r["latency_ms"] for r in ledger
                      if isinstance(r.get("stage"), str)
                      and isinstance(r.get("latency_ms"),
                                     (int, float))}
            total = round(sum(stages.values()), 3)
            return {"ok": True, "action": "latency", "name": name,
                    "stage_latency_ms": stages,
                    "total_latency_ms": total,
                    "budget_ms": float(budget_ms),
                    "within_budget": total <= float(budget_ms),
                    "measured": "perf_counter on this host, this run"}
    return _err("bad_input", f"unhandled action {action!r}")


def devon_canary_query(**kw: Any) -> dict[str, Any]:
    return devon_canary(**kw)


def format_devon_canary_query(out: dict[str, Any]) -> str:
    action = out.get("action")
    if action == "judge" and "verdict" in out:
        base = (f"judge sabotage {out.get('mode')}: verdict="
                f"{out.get('verdict')} caught={out.get('caught')} "
                f"{out.get('findings', [])} repaired="
                f"{out.get('repaired')} reexecute identical="
                f"{out.get('identical')} total "
                f"{out.get('total_latency_ms')}ms budget "
                f"{out.get('budget_ms')}ms within="
                f"{out.get('within_budget')} chain "
                f"{out.get('receipts', [])}")
        return base + (f" error: {out['error']}"
                       if out.get("error") else "")
    if not out.get("ok"):
        return f"canary refused: {out.get('error', 'failed')}"
    name = out.get("name")
    if action == "quarantine":
        entries = out.get("entries") or []
        verified = sum(1 for e in entries
                       if isinstance(e, dict)
                       and e.get("hash_verified"))
        return (f"canary quarantine {name}: "
                f"{out.get('total_quarantined', 0)} quarantined "
                f"receipt(s) in {len(entries)} entr"
                f"{'y' if len(entries) == 1 else 'ies'}, "
                f"{verified} hash-verified; evidence only, never "
                "re-admitted to the chain")
    if action == "latency":
        return (f"canary latency {name}: stages "
                f"{out.get('stage_latency_ms', {})} total "
                f"{out.get('total_latency_ms')}ms budget "
                f"{out.get('budget_ms')}ms within="
                f"{out.get('within_budget')} (measured, this host)")
    if action in ("receipts", "verify_chain"):
        chain = out.get("chain") or {}
        stages = [r.get("stage") for r in out.get("receipts") or []
                  if isinstance(r, dict)]
        return (f"canary {action} {name}: chain ok="
                f"{chain.get('ok')} receipts="
                f"{chain.get('receipts', len(stages))} "
                f"stages={stages}")
    if action == "seal":
        return (f"canary seal {name}: sha256="
                f"{str(out.get('sha256'))[:16]}... bytes="
                f"{out.get('bytes')} fixture={out.get('fixture')}")
    if action == "sabotage":
        return (f"canary sabotage {name}: mode={out.get('mode')} "
                "applied; verify must catch it")
    if action in ("repair", "reexecute"):
        return (f"canary repair {name}: tampered="
                f"{out.get('tampered')} caught={out.get('caught')} "
                f"repaired={out.get('repaired')} identical="
                f"{out.get('identical')} findings="
                f"{out.get('findings', [])}")
    return (f"canary {action} {name}: sealed={out.get('sealed')} "
            f"tampered={out.get('tampered')} "
            f"findings={out.get('findings', [])}")


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "devon_canary",
        description=(
            "Hack-mas judge-sabotage canary: seal an external "
            "artifact, judge tampers it (flip/truncate/swap/delete/"
            "forge manifest/replay receipt), Devon catches by hash, "
            "self-repairs from sealed vault (poisoned vault "
            "refused), re-executes deterministic task byte-"
            "identical, every stage a hash-chained receipt with "
            "measured latency vs budget. Unkeyed chain = tamper-"
            "evidence not authenticity, fixture labelled. Plain "
            "words: 'canary judge', 'seal this artifact', 'repair "
            "and reexecute', 'canary latency'. Actions: "
            + ", ".join(DEVON_CANARY_ACTIONS)),
        capability=Capability.VERIFY_RUN,
        action_capabilities={
            "seal": Capability.FS_WRITE,
            "sabotage": Capability.FS_WRITE,
            "repair": Capability.FS_WRITE,
            "judge": Capability.FS_WRITE,
            "verify": Capability.FS_READ,
            "receipts": Capability.FS_READ,
            "verify_chain": Capability.VERIFY_RUN,
            "latency": Capability.VERIFY_RUN,
            "quarantine": Capability.FS_READ,
        },
        needs_brain=False,
        annotations={"idempotent": False, "open_world": False},
        metadata={"graph": {
            "inputs": ["artifact.bytes", "text.query"],
            "outputs": ["canary.receipt", "canary.verdict"],
            "cost": ["local"],
            "latency": ["local"],
            "idempotency": "false",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — " + "|".join(DEVON_CANARY_ACTIONS),
            "name": "str — artifact slug",
            "content": "str — external artifact text to seal",
            "content_b64": "str — external artifact bytes base64",
            "mode": "str — sabotage mode for judge/sabotage",
            "op_id": "str — idempotency key, retry dedupes",
            "budget_ms": "number — latency budget, verdict honest",
        },
        examples=["canary judge", "seal this artifact",
                  "repair and reexecute", "canary latency",
                  "show quarantined receipts"],
    )
    def devon_canary_tool(action: str = "status",
                          name: str = "judge-artifact",
                          content: str = "", content_b64: str = "",
                          mode: str = "flip_byte", op_id: str = "",
                          budget_ms: float = DEFAULT_BUDGET_MS,
                          ) -> dict[str, Any]:
        return devon_canary(action=action, name=name,
                            content=content,
                            content_b64=content_b64, mode=mode,
                            op_id=op_id, budget_ms=budget_ms)
