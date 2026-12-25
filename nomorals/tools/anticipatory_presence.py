"""Anticipatory presence + host sovereignty organ (Wave 3).

``anticipatory_presence`` — Devon may *notice* and *propose*; the
host decides. Signals (closed kind set, provenance + freshness on
every row) feed a presence read (active / busy / quiet / away /
unknown — unknown is a real answer, never dressed up) and
proposals (what Devon would like to do, why, at what risk, on what
surface, with what data). A proposal never authorizes itself:
consent is a recorded host decision (approve / deny / revoke),
scoped exact-proposal or standing-with-expiry, kept in a local
hash-chained receipt store so tampering is detectable.
``authorize`` only *checks* — it never executes, sends, or mutates
the host; execution stays with the brain/mission layer under its
own capability gates, presenting the consent receipt.

Host sovereignty rules, enforced in code, not prose:

* only the host principal (``actor_id == host_id``) can consent,
  deny, or revoke — a proposal's author cannot approve it;
* consent is scoped (proposal or category+surface), risk-capped,
  destination- and data-kind-bound, and expiring; standing consent
  is off unless the host policy turns it on;
* the kill switch, quiet hours, surface allowlist, risk ceiling
  and egress allowlist in the host policy outrank any consent;
* high-sensitivity signal summaries are hashed, never echoed;
  secret-shaped payload keys are refused outright;
* presence inference is a closed kind set — no health, emotion or
  other sensitive-attribute inference is representable here.

Plain words: "what's my presence right now", "propose preparing my
morning brief", "approve that proposal", "revoke my consent",
"show my consent receipts". Store: ``NM_PRESENCE_SOVEREIGNTY_STORE``
(default ``~/.nomorals/presence_sovereignty.json``), atomic writes
under a lock, same shape as the card-arena store.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

__all__ = ["register", "anticipatory_presence",
           "format_anticipatory_presence", "validate_signal",
           "presence_state", "make_proposal", "record_consent",
           "authorize", "verify_receipts", "normalize_policy"]

_LOCK = threading.RLock()
_MAX_PAYLOAD_BYTES = 65536
_MAX_SUMMARY = 280
_STANDING_MAX_SECONDS = 30 * 86400

#: Closed signal kinds. Anything outside this set is refused, so a
#: sensitive-attribute inference cannot be smuggled in as a kind.
SIGNAL_KINDS = (
    "user_message", "app_foreground", "app_background", "idle",
    "device_locked", "device_unlocked", "calendar_busy",
    "calendar_free", "do_not_disturb", "routine_window",
    "task_completed", "task_failed", "interest_rising",
    "deadline_near", "host_request",
)
_SIGNAL_TTL = {
    "user_message": 1800, "app_foreground": 900,
    "app_background": 900, "idle": 1800, "device_locked": 3600,
    "device_unlocked": 900, "calendar_busy": 3600,
    "calendar_free": 3600, "do_not_disturb": 3600,
    "routine_window": 7200, "task_completed": 86400,
    "task_failed": 86400, "interest_rising": 604800,
    "deadline_near": 86400, "host_request": 3600,
}
_PRESENCE_OF = {
    "user_message": "active", "app_foreground": "active",
    "device_unlocked": "active", "host_request": "active",
    "calendar_busy": "busy", "do_not_disturb": "quiet",
    "idle": "quiet", "app_background": "quiet",
    "device_locked": "away",
}
SENSITIVITIES = ("public", "personal", "sensitive")
RISK_ORDER = {"low": 0, "medium": 1, "high": 2, "critical": 3}
SURFACES = ("chat", "notification", "email", "host", "external")
CATEGORIES = (
    "prepare", "remind", "research", "draft", "schedule",
    "host_action", "external_send", "purchase", "other",
)
_SECRET_KEY = re.compile(
    r"(password|passwd|secret|token|api[_-]?key|credential|"
    r"private[_-]?key|otp|pin_code)", re.IGNORECASE)
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _err(kind: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": message}


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)


def _hash(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _now_epoch(now: Any) -> int | dict[str, Any]:
    if now is None or now == "":
        return int(time.time())
    parsed = _parse_time(now)
    return parsed if parsed is not None else _err(
        "bad_input", f"now must be epoch seconds or ISO-8601, got {now!r}")


def _parse_time(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str) and value.strip():
        text = value.strip()
        if re.fullmatch(r"-?\d+", text):
            return int(text)
        try:
            parsed = time.strptime(
                text.replace("Z", "+0000"), "%Y-%m-%dT%H:%M:%S%z")
        except ValueError:
            return None
        return int(time.mktime(parsed) - time.timezone)
    return None


def _strict_bool(value: Any, name: str) -> bool | dict[str, Any]:
    if isinstance(value, bool):
        return value
    return _err("bad_input", f"{name} must be a boolean, got {value!r}")


def _str_list(value: Any, name: str,
              allowed: tuple[str, ...] | None = None,
              ) -> list[str] | dict[str, Any]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 32:
        return _err("bad_input", f"{name} must be a list of <=32 strings")
    out: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            return _err("bad_input", f"{name} entries must be strings")
        item = item.strip()
        if allowed is not None and item not in allowed:
            return _err(
                "bad_input",
                f"{name} entry {item!r} not in {', '.join(allowed)}")
        if item not in out:
            out.append(item)
    return out


def _reject_secret_keys(value: Any, path: str = "payload") -> str | None:
    if isinstance(value, dict):
        for key, item in value.items():
            if _SECRET_KEY.search(str(key)):
                return f"{path}.{key}"
            found = _reject_secret_keys(item, f"{path}.{key}")
            if found:
                return found
    elif isinstance(value, list):
        for index, item in enumerate(value):
            found = _reject_secret_keys(item, f"{path}[{index}]")
            if found:
                return found
    return None


def validate_signal(raw: Any, now: Any = None) -> dict[str, Any]:
    """Normalize one signal; provenance + freshness always named."""
    epoch = _now_epoch(now)
    if isinstance(epoch, dict):
        return epoch
    if not isinstance(raw, dict):
        return _err("bad_input", "signal must be an object")
    secret = _reject_secret_keys(raw, "signal")
    if secret:
        return _err("refused",
                    f"secret-shaped key {secret} refused; signals "
                    "carry summaries and hashes, never secrets")
    kind = str(raw.get("kind") or "").strip()
    if kind not in SIGNAL_KINDS:
        return _err("bad_input",
                    f"signal kind {kind!r} not in closed set: "
                    f"{', '.join(SIGNAL_KINDS)}")
    source = str(raw.get("source") or "").strip()
    if not source or len(source) > 80:
        return _err("bad_input", "signal source is required (<=80 chars)")
    observed = _parse_time(raw.get("observed_at"))
    if observed is None:
        return _err("bad_input",
                    "signal observed_at is required (epoch or ISO-8601)")
    if observed > epoch + 300:
        return _err("bad_input",
                    "signal observed_at is in the future; refused "
                    "rather than trusted")
    confidence = raw.get("confidence", 0.5)
    if isinstance(confidence, bool) or not isinstance(
            confidence, (int, float)) or not 0.0 <= confidence <= 1.0:
        return _err("bad_input", "signal confidence must be 0..1")
    sensitivity = str(raw.get("sensitivity") or "personal").strip()
    if sensitivity not in SENSITIVITIES:
        return _err("bad_input",
                    f"sensitivity must be one of {', '.join(SENSITIVITIES)}")
    summary = str(raw.get("summary") or "").strip()
    if len(summary) > _MAX_SUMMARY:
        return _err("bad_input",
                    f"signal summary exceeds {_MAX_SUMMARY} chars")
    ttl = raw.get("ttl_seconds", _SIGNAL_TTL[kind])
    if isinstance(ttl, bool) or not isinstance(ttl, int) \
            or not 60 <= ttl <= 604800:
        return _err("bad_input", "ttl_seconds must be an int 60..604800")
    age = max(0, epoch - observed)
    core = {"kind": kind, "source": source, "observed_at": observed,
            "confidence": round(float(confidence), 4),
            "sensitivity": sensitivity,
            "summary_hash": _hash(summary) if summary else "",
            "ttl_seconds": ttl}
    out: dict[str, Any] = {
        "ok": True, "signal_id": "sig_" + _hash(core)[:24],
        **core, "age_seconds": age, "fresh": age <= ttl,
        "freshness": "fresh" if age <= ttl else "stale",
        "provenance": f"{source} via caller-supplied signal; "
                      "not independently verified by this organ",
    }
    if sensitivity == "sensitive":
        out["summary"] = None
        out["summary_note"] = ("sensitive summary withheld; "
                               "summary_hash only")
    else:
        out["summary"] = summary
    return out


def _validate_signals(raw: Any, epoch: int) -> list[dict[str, Any]] | dict:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > 64:
        return _err("bad_input", "signals must be a list of <=64 objects")
    out = []
    for item in raw:
        checked = validate_signal(item, now=epoch)
        if not checked.get("ok"):
            return checked
        out.append(checked)
    return out


def normalize_policy(raw: Any) -> dict[str, Any]:
    """Host policy: deny-by-default, every widening explicit."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        return _err("bad_input", "policy must be an object")
    host_id = str(raw.get("host_id") or "").strip()
    if not host_id or len(host_id) > 80:
        return _err("bad_input", "policy host_id is required (<=80 chars)")
    kill = _strict_bool(raw.get("kill_switch", False), "kill_switch")
    if isinstance(kill, dict):
        return kill
    standing = _strict_bool(raw.get("standing_consent_allowed", False),
                            "standing_consent_allowed")
    if isinstance(standing, dict):
        return standing
    max_risk = str(raw.get("max_risk") or "low").strip()
    if max_risk not in RISK_ORDER:
        return _err("bad_input", f"max_risk must be one of "
                                 f"{', '.join(RISK_ORDER)}")
    surfaces = _str_list(raw.get("allowed_surfaces", ["chat"]),
                         "allowed_surfaces", SURFACES)
    if isinstance(surfaces, dict):
        return surfaces
    egress = _str_list(raw.get("egress_destinations", []),
                       "egress_destinations")
    if isinstance(egress, dict):
        return egress
    quiet = raw.get("quiet_hours")
    if quiet is not None:
        if not isinstance(quiet, dict) \
                or not _HHMM.match(str(quiet.get("start") or "")) \
                or not _HHMM.match(str(quiet.get("end") or "")):
            return _err("bad_input",
                        "quiet_hours needs start/end as HH:MM")
        quiet = {"start": quiet["start"], "end": quiet["end"]}
    return {"ok": True, "host_id": host_id, "kill_switch": kill,
            "standing_consent_allowed": standing, "max_risk": max_risk,
            "allowed_surfaces": surfaces, "egress_destinations": egress,
            "quiet_hours": quiet,
            "defaults_note": "deny-by-default: low risk, chat only, "
                             "no egress, no standing consent unless "
                             "the host widens each explicitly"}


def _in_quiet_hours(policy: dict[str, Any], epoch: int) -> bool:
    quiet = policy.get("quiet_hours")
    if not quiet:
        return False
    minute = (epoch % 86400) // 60
    start = int(quiet["start"][:2]) * 60 + int(quiet["start"][3:])
    end = int(quiet["end"][:2]) * 60 + int(quiet["end"][3:])
    if start == end:
        return False
    if start < end:
        return start <= minute < end
    return minute >= start or minute < end


def presence_state(signals: Any = None, now: Any = None,
                   policy: Any = None) -> dict[str, Any]:
    """Presence read from fresh signals only; unknown stays unknown."""
    epoch = _now_epoch(now)
    if isinstance(epoch, dict):
        return epoch
    checked = _validate_signals(signals, epoch)
    if isinstance(checked, dict):
        return checked
    scores: dict[str, float] = {}
    reasons: list[str] = []
    for signal in checked:
        state = _PRESENCE_OF.get(signal["kind"])
        if state is None:
            reasons.append(f"{signal['kind']} does not vote on presence")
            continue
        if not signal["fresh"]:
            reasons.append(f"stale {signal['kind']} ignored "
                           f"(age {signal['age_seconds']}s)")
            continue
        decay = 1.0 - (signal["age_seconds"] / signal["ttl_seconds"]) / 2
        weight = signal["confidence"] * decay
        scores[state] = scores.get(state, 0.0) + weight
        reasons.append(f"fresh {signal['kind']} votes {state} "
                       f"({weight:.2f})")
    if not scores or max(scores.values()) < 0.35:
        state, confidence = "unknown", 0.0
        reasons.append("insufficient fresh presence evidence; "
                       "unknown, not guessed")
    else:
        state = max(scores, key=lambda name: scores[name])
        total = sum(scores.values())
        confidence = round(scores[state] / total, 4) if total else 0.0
    interruptibility = {"active": 0.8, "busy": 0.3, "quiet": 0.15,
                        "away": 0.05, "unknown": 0.2}[state]
    quiet_now = False
    if policy is not None:
        normalized = normalize_policy(policy)
        if not normalized.get("ok"):
            return normalized
        quiet_now = _in_quiet_hours(normalized, epoch)
        if quiet_now:
            interruptibility = min(interruptibility, 0.05)
            reasons.append("host quiet hours in effect (UTC clock; "
                           "caller supplies epoch)")
    return {"ok": True, "state": state, "confidence": confidence,
            "interruptibility": interruptibility,
            "quiet_hours_now": quiet_now, "scores": {
                name: round(value, 4) for name, value in scores.items()},
            "signals": checked, "reasons": reasons,
            "inference_note": "closed signal kinds only; no health, "
                              "emotion or sensitive-attribute inference"}


def make_proposal(payload: Any, now: Any = None) -> dict[str, Any]:
    """A proposal: noticed, reasoned, priced — never self-authorized."""
    epoch = _now_epoch(now)
    if isinstance(epoch, dict):
        return epoch
    if not isinstance(payload, dict):
        return _err("bad_input", "proposal payload must be an object")
    secret = _reject_secret_keys(payload, "proposal")
    if secret:
        return _err("refused", f"secret-shaped key {secret} refused")
    category = str(payload.get("category") or "other").strip()
    if category not in CATEGORIES:
        return _err("bad_input",
                    f"category must be one of {', '.join(CATEGORIES)}")
    title = str(payload.get("title") or "").strip()
    if not title or len(title) > 160:
        return _err("bad_input", "proposal title is required (<=160 chars)")
    summary = str(payload.get("action_summary") or "").strip()
    if not summary or len(summary) > 500:
        return _err("bad_input",
                    "action_summary is required (<=500 chars)")
    surface = str(payload.get("surface") or "chat").strip()
    if surface not in SURFACES:
        return _err("bad_input",
                    f"surface must be one of {', '.join(SURFACES)}")
    risk = str(payload.get("risk") or "low").strip()
    if risk not in RISK_ORDER:
        return _err("bad_input", f"risk must be one of {', '.join(RISK_ORDER)}")
    reversible = _strict_bool(payload.get("reversible", True), "reversible")
    if isinstance(reversible, dict):
        return reversible
    external = _strict_bool(payload.get("external", surface == "external"),
                            "external")
    if isinstance(external, dict):
        return external
    host_mutating = _strict_bool(
        payload.get("host_mutating", surface == "host"), "host_mutating")
    if isinstance(host_mutating, dict):
        return host_mutating
    urgency = str(payload.get("urgency") or "normal").strip()
    if urgency not in ("low", "normal", "urgent"):
        return _err("bad_input", "urgency must be low|normal|urgent")
    data_kinds = _str_list(payload.get("data_kinds", []), "data_kinds")
    if isinstance(data_kinds, dict):
        return data_kinds
    destination = str(payload.get("destination") or "").strip()
    if external and not destination:
        return _err("bad_input",
                    "external proposal must name its destination; "
                    "unnamed egress is unconsentable")
    if len(destination) > 200:
        return _err("bad_input", "destination exceeds 200 chars")
    expires_in = payload.get("expires_in_seconds", 86400)
    if isinstance(expires_in, bool) or not isinstance(expires_in, int) \
            or not 60 <= expires_in <= 604800:
        return _err("bad_input",
                    "expires_in_seconds must be an int 60..604800")
    signals = _validate_signals(payload.get("signals"), epoch)
    if isinstance(signals, dict):
        return signals
    fresh = [s for s in signals if s["fresh"]]
    stale = [s for s in signals if not s["fresh"]]
    basis_confidence = (round(sum(s["confidence"] for s in fresh)
                              / len(fresh), 4) if fresh else 0.0)
    core = {"category": category, "title": title,
            "action_summary": summary, "surface": surface, "risk": risk,
            "reversible": reversible, "external": external,
            "host_mutating": host_mutating, "urgency": urgency,
            "data_kinds": data_kinds, "destination": destination,
            "signal_ids": [s["signal_id"] for s in signals]}
    exact_only = bool(host_mutating or external
                      or RISK_ORDER[risk] >= RISK_ORDER["high"]
                      or not reversible or category == "purchase")
    return {"ok": True, "proposal_id": "prop_" + _hash(core)[:24],
            **core, "status": "proposed", "self_authorized": False,
            "created_at": epoch, "expires_at": epoch + expires_in,
            "signals": signals,
            "basis": {
                "fresh_signals": len(fresh), "stale_signals": len(stale),
                "confidence": basis_confidence,
                "note": ("anticipatory basis from fresh signals"
                         if fresh else
                         "no fresh signals: caller-asserted proposal, "
                         "confidence 0, named not hidden")},
            "required_consent": {
                "scope": "exact_proposal" if exact_only
                         else "exact_or_standing",
                "max_risk": risk, "surface": surface,
                "destination": destination, "data_kinds": data_kinds,
                "expires_at": epoch + expires_in,
                "reason": ("host-mutating/external/high-risk/"
                           "irreversible/purchase proposals take "
                           "exact consent only" if exact_only else
                           "low-risk reversible internal proposal; "
                           "standing consent may cover it if the "
                           "host policy allows standing consent")}}


def _store_path(store_path: Any = None) -> Path:
    if store_path:
        return Path(str(store_path))
    return Path(os.environ.get(
        "NM_PRESENCE_SOVEREIGNTY_STORE",
        str(Path.home() / ".nomorals" / "presence_sovereignty.json")))


def _load_store(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"receipts": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return _err("store_failed", f"consent store unreadable: {exc}")
    if not isinstance(data, dict) \
            or not isinstance(data.get("receipts"), list):
        return _err("store_failed", "consent store shape is invalid")
    return data


def _save_store(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True),
                   encoding="utf-8")
    os.replace(tmp, path)


def verify_receipts(receipts: Any = None,
                    store_path: Any = None) -> dict[str, Any]:
    """Recompute the hash chain; any tamper breaks it by name."""
    if receipts is None:
        loaded = _load_store(_store_path(store_path))
        if not loaded.get("receipts") and not loaded.get("ok", True):
            return loaded
        receipts = loaded["receipts"]
    if not isinstance(receipts, list):
        return _err("bad_input", "receipts must be a list")
    prev = ""
    for index, receipt in enumerate(receipts):
        if not isinstance(receipt, dict):
            return {"ok": True, "valid": False, "count": len(receipts),
                    "broken_at": index, "reason": "receipt not an object"}
        body = {k: v for k, v in receipt.items()
                if k not in ("receipt_id", "receipt_hash")}
        if receipt.get("prev_hash") != prev:
            return {"ok": True, "valid": False, "count": len(receipts),
                    "broken_at": index,
                    "reason": "prev_hash does not match chain head"}
        digest = _hash(body)
        if receipt.get("receipt_hash") != digest \
                or receipt.get("receipt_id") != "rcpt_" + digest[:24]:
            return {"ok": True, "valid": False, "count": len(receipts),
                    "broken_at": index,
                    "reason": "receipt hash mismatch: record tampered "
                              "or corrupted"}
        prev = digest
    return {"ok": True, "valid": True, "count": len(receipts),
            "chain_head": prev, "receipts": receipts}


def record_consent(payload: Any, now: Any = None,
                   store_path: Any = None) -> dict[str, Any]:
    """Record a host consent decision as a chained receipt."""
    epoch = _now_epoch(now)
    if isinstance(epoch, dict):
        return epoch
    if not isinstance(payload, dict):
        return _err("bad_input", "consent payload must be an object")
    host_id = str(payload.get("host_id") or "").strip()
    actor_id = str(payload.get("actor_id") or "").strip()
    if not host_id:
        return _err("bad_input", "host_id is required")
    if actor_id != host_id:
        return _err("refused",
                    "only the host principal can consent, deny or "
                    "revoke; a proposal author cannot approve its "
                    "own proposal")
    decision = str(payload.get("decision") or "").strip()
    if decision not in ("approve", "deny", "revoke"):
        return _err("bad_input", "decision must be approve|deny|revoke")
    scope = str(payload.get("scope") or "exact_proposal").strip()
    if scope not in ("exact_proposal", "standing"):
        return _err("bad_input", "scope must be exact_proposal|standing")
    proposal_id = str(payload.get("proposal_id") or "").strip()
    category = str(payload.get("category") or "").strip()
    surface = str(payload.get("surface") or "").strip()
    if scope == "exact_proposal" and not proposal_id:
        return _err("bad_input",
                    "exact_proposal consent needs proposal_id")
    if scope == "standing" and (category not in CATEGORIES
                                or surface not in SURFACES):
        return _err("bad_input",
                    "standing consent needs a known category "
                    "and surface")
    max_risk = str(payload.get("max_risk") or "low").strip()
    if max_risk not in RISK_ORDER:
        return _err("bad_input", f"max_risk must be one of "
                                 f"{', '.join(RISK_ORDER)}")
    if scope == "standing" and RISK_ORDER[max_risk] > RISK_ORDER["medium"]:
        return _err("refused",
                    "standing consent is capped at medium risk; "
                    "high/critical take exact consent each time")
    expires_at = _parse_time(payload.get("expires_at"))
    if expires_at is None:
        expires_at = epoch + (86400 if scope == "exact_proposal"
                              else 7 * 86400)
    if expires_at <= epoch:
        return _err("bad_input", "consent expires_at must be future")
    if expires_at - epoch > _STANDING_MAX_SECONDS:
        return _err("bad_input",
                    "consent expiry exceeds 30 days; consent is "
                    "renewed, never perpetual")
    data_kinds = _str_list(payload.get("data_kinds", []), "data_kinds")
    if isinstance(data_kinds, dict):
        return data_kinds
    destination = str(payload.get("destination") or "").strip()
    target_receipt = str(payload.get("target_receipt_id") or "").strip()
    if decision == "revoke" and not (target_receipt or proposal_id
                                     or scope == "standing"):
        return _err("bad_input",
                    "revoke needs target_receipt_id, proposal_id, "
                    "or standing scope")
    path = _store_path(store_path or payload.get("store_path"))
    with _LOCK:
        loaded = _load_store(path)
        if loaded.get("ok") is False:
            return loaded
        chain = verify_receipts(loaded["receipts"])
        if not chain["valid"]:
            return _err("refused",
                        "existing receipt chain is broken "
                        f"({chain['reason']}); refusing to extend a "
                        "tampered ledger")
        body = {"host_id": host_id, "actor_id": actor_id,
                "decision": decision, "scope": scope,
                "proposal_id": proposal_id, "category": category,
                "surface": surface, "max_risk": max_risk,
                "data_kinds": data_kinds, "destination": destination,
                "target_receipt_id": target_receipt,
                "recorded_at": epoch, "expires_at": expires_at,
                "prev_hash": chain["chain_head"]}
        digest = _hash(body)
        receipt = {**body, "receipt_id": "rcpt_" + digest[:24],
                   "receipt_hash": digest}
        loaded["receipts"].append(receipt)
        try:
            _save_store(path, loaded)
        except OSError as exc:
            return _err("store_failed", f"consent store write: {exc}")
    return {"ok": True, "receipt": receipt,
            "chain_head": digest, "count": len(loaded["receipts"]),
            "note": "consent recorded; nothing was executed"}


def authorize(payload: Any, now: Any = None,
              store_path: Any = None) -> dict[str, Any]:
    """Check proposal + policy + consent. Never executes anything."""
    epoch = _now_epoch(now)
    if isinstance(epoch, dict):
        return epoch
    if not isinstance(payload, dict):
        return _err("bad_input", "authorize payload must be an object")
    proposal = payload.get("proposal")
    if not isinstance(proposal, dict) or not proposal.get("proposal_id"):
        return _err("bad_input",
                    "authorize needs the proposal object from propose")
    policy = normalize_policy(payload.get("policy"))
    if not policy.get("ok"):
        return policy
    blockers: list[str] = []
    if policy["kill_switch"]:
        blockers.append("host kill switch is on")
    if epoch > int(proposal.get("expires_at") or 0):
        blockers.append("proposal expired")
    if proposal.get("surface") not in policy["allowed_surfaces"]:
        blockers.append(
            f"surface {proposal.get('surface')!r} not in host "
            "allowed_surfaces")
    if RISK_ORDER.get(str(proposal.get("risk")), 99) \
            > RISK_ORDER[policy["max_risk"]]:
        blockers.append("proposal risk exceeds host policy max_risk")
    if proposal.get("external") and proposal.get("destination") \
            not in policy["egress_destinations"]:
        blockers.append("external destination not in host egress "
                        "allowlist")
    if _in_quiet_hours(policy, epoch) \
            and proposal.get("urgency") != "urgent":
        blockers.append("host quiet hours; non-urgent proposals wait")
    path = _store_path(store_path or payload.get("store_path"))
    loaded = _load_store(path)
    if loaded.get("ok") is False:
        return loaded
    chain = verify_receipts(loaded["receipts"])
    if not chain["valid"]:
        blockers.append(f"consent receipt chain broken: {chain['reason']}")
    receipts = [r for r in loaded["receipts"]
                if r.get("host_id") == policy["host_id"]]
    revoked_targets = {r.get("target_receipt_id") for r in receipts
                       if r.get("decision") == "revoke"}
    denied = [r for r in receipts if r.get("decision") == "deny"
              and r.get("proposal_id") == proposal["proposal_id"]]
    if denied:
        blockers.append("host denied this exact proposal")
    exact_only = proposal.get("required_consent", {}).get(
        "scope") == "exact_proposal"
    covering = None
    for receipt in receipts:
        if receipt.get("decision") != "approve":
            continue
        if receipt["receipt_id"] in revoked_targets:
            continue
        if any(r.get("decision") == "revoke"
               and r.get("proposal_id") == proposal["proposal_id"]
               and r.get("recorded_at", 0) >= receipt.get("recorded_at", 0)
               for r in receipts):
            continue
        if epoch > int(receipt.get("expires_at") or 0):
            continue
        if RISK_ORDER.get(str(proposal.get("risk")), 99) \
                > RISK_ORDER.get(str(receipt.get("max_risk")), -1):
            continue
        if receipt.get("scope") == "exact_proposal":
            if receipt.get("proposal_id") != proposal["proposal_id"]:
                continue
        else:
            if exact_only:
                continue
            if not policy["standing_consent_allowed"]:
                continue
            if receipt.get("category") != proposal.get("category") \
                    or receipt.get("surface") != proposal.get("surface"):
                continue
        if receipt.get("destination") and receipt["destination"] \
                != proposal.get("destination"):
            continue
        if proposal.get("data_kinds") and not set(
                proposal["data_kinds"]).issubset(
                set(receipt.get("data_kinds") or [])):
            continue
        covering = receipt
    if covering is None:
        blockers.append("no live host consent covers this proposal "
                        "(exact scope, risk, surface, destination "
                        "and data kinds must all match)")
    return {"ok": True, "allowed": not blockers, "blockers": blockers,
            "proposal_id": proposal["proposal_id"],
            "consent_receipt_id": covering["receipt_id"]
            if covering else None,
            "executed": False,
            "note": "authorization check only; execution stays with "
                    "the brain/mission layer under capability gates"}


_ACTIONS = ("signal", "presence", "propose", "consent", "authorize",
            "receipts", "policy")


def anticipatory_presence(action: str = "presence",
                          payload: Any = None,
                          host_id: str = "",
                          actor_id: str = "",
                          now: Any = None) -> dict[str, Any]:
    """The organ as a plain function (payload dict or JSON string)."""
    action = str(action or "presence").strip().lower()
    if action not in _ACTIONS:
        return _err("bad_input",
                    f"unknown action {action!r}; use one of "
                    f"{', '.join(_ACTIONS)}")
    if payload is None or payload == "":
        payload = {}
    if isinstance(payload, str):
        if len(payload.encode("utf-8")) > _MAX_PAYLOAD_BYTES:
            return _err("bad_input", "payload exceeds 64KB cap")
        try:
            payload = json.loads(payload)
        except ValueError:
            return _err("bad_input", "payload must be a JSON object")
    if not isinstance(payload, dict):
        return _err("bad_input", "payload must be a JSON object")
    if len(_canonical(payload).encode("utf-8")) > _MAX_PAYLOAD_BYTES:
        return _err("bad_input", "payload exceeds 64KB cap")
    if host_id and not payload.get("host_id"):
        payload = {**payload, "host_id": host_id}
    if actor_id and not payload.get("actor_id"):
        payload = {**payload, "actor_id": actor_id}
    if action == "signal":
        return validate_signal(payload.get("signal", payload), now=now)
    if action == "presence":
        return presence_state(payload.get("signals"), now=now,
                              policy=payload.get("policy"))
    if action == "propose":
        return make_proposal(payload, now=now)
    if action == "consent":
        return record_consent(payload, now=now)
    if action == "authorize":
        return authorize(payload, now=now)
    if action == "receipts":
        loaded = _load_store(_store_path(payload.get("store_path")))
        if loaded.get("ok") is False:
            return loaded
        receipts = loaded["receipts"]
        if host_id:
            receipts = [r for r in receipts
                        if r.get("host_id") == host_id]
        return verify_receipts(receipts)
    return normalize_policy(payload.get("policy", payload))


def format_anticipatory_presence(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Presence sovereignty: {out.get('error', 'failed')}"
    if "state" in out:
        return (f"Presence: {out['state']} "
                f"(confidence {out['confidence']}, interruptibility "
                f"{out['interruptibility']})")
    if "proposal_id" in out and "required_consent" in out:
        return (f"Proposal {out['proposal_id']}: {out['title']} "
                f"[{out['risk']} risk, {out['surface']}] — proposed, "
                "not authorized; host consent required")
    if "allowed" in out:
        if out["allowed"]:
            return (f"Authorized by consent "
                    f"{out['consent_receipt_id']}; not executed")
        return "Not authorized: " + "; ".join(out["blockers"])
    if "receipt" in out:
        return (f"Consent {out['receipt']['decision']} recorded as "
                f"{out['receipt']['receipt_id']}")
    if "valid" in out:
        return (f"Consent receipts: {out['count']}, chain "
                f"{'valid' if out['valid'] else 'BROKEN'}")
    return "Presence sovereignty: " + _canonical(out)[:300]


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "anticipatory_presence",
        description=(
            "Wave-3 anticipatory presence + host sovereignty: "
            "signals (closed kinds, provenance/freshness), presence "
            "read (active/busy/quiet/away/unknown, interruptibility), "
            "proposals that never self-authorize, host-only consent "
            "receipts (approve/deny/revoke, scoped, expiring, "
            "hash-chained), and an authorize check that never "
            "executes. Plain words: 'what is my presence', 'propose "
            "preparing my brief', 'approve that proposal', 'revoke "
            "consent', 'show consent receipts'. Actions: signal, "
            "presence, propose, consent, authorize, receipts, policy "
            "(payload is a JSON object string)."
        ),
        capability=Capability.DB_WRITE,
        action_capabilities={
            "signal": Capability.MEM_READ,
            "presence": Capability.MEM_READ,
            "propose": Capability.AGENT_PLAN,
            "consent": Capability.DB_WRITE,
            "authorize": Capability.DB_READ,
            "receipts": Capability.DB_READ,
            "policy": Capability.DB_READ,
        },
        needs_brain=False,
        annotations={"idempotent": False, "open_world": False},
        metadata={"graph": {
            "inputs": ["presence.signal", "host.policy",
                       "consent.decision"],
            "outputs": ["presence.state", "presence.proposal",
                        "consent.receipt", "consent.authorization"],
            "cost": ["local"],
            "latency": ["local"],
            "idempotency": "false",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — signal|presence|propose|consent|"
                      "authorize|receipts|policy",
            "payload": "str — JSON object: signals/proposal/consent/"
                       "policy fields per action",
            "host_id": "str — host principal id",
            "actor_id": "str — acting principal; consent requires "
                        "actor_id == host_id",
        },
        examples=["what is my presence right now",
                  "propose preparing my morning brief",
                  "approve that proposal",
                  "show my consent receipts"],
    )
    def anticipatory_presence_tool(action: str = "presence",
                                   payload: str = "",
                                   host_id: str = "",
                                   actor_id: str = "") -> dict[str, Any]:
        return anticipatory_presence(action=action, payload=payload,
                                     host_id=host_id,
                                     actor_id=actor_id)
