"""Capability-ledger baseline persistence (OCR/capability slice 4).

Slice 2 wired ``capability_gap.check_ledger`` through
``merge_gate capability_ledger``, but the caller still had to
supply both verdict maps on every call: there was no persisted
baseline document, no provenance, and no update rule, so a
regression could be laundered by simply re-baselining at the
lower verdict.  This module is the missing persistence slice.

A baseline is one canonical JSON document::

    {"schema": "capability-ledger/1", "head_sha": "<hex|''>",
     "source": "<short label>", "entries": {identity: verdict},
     "digest": "<sha256 of the canonical document sans digest>"}

Rules, all named, never silent:

- garbage is ``bad_input`` by field, values never echoed;
- an empty baseline is ``no_sites``, never clean;
- a tampered document fails its digest by name;
- checking reuses ``check_ledger`` (tighten-only ratchet);
- proposing an update accepts improvements and new identities
  (both named), retains identities missing from ``current``
  (named, never dropped), and *refuses* any regression -- an
  update can never launder a compose -> blocker fall;
- the file door (``load_baseline`` / ``save_baseline`` /
  ``update_baseline_file``) is library-only, like the semantic
  merge writing door: the brain/http surface stays read-only
  (check / propose).  Missing and corrupt files are named
  verdicts, never an empty-clean baseline, and saves are atomic
  (temp file in the same directory, fsync, ``os.replace``), so a
  crash cannot leave a half-written baseline that reads clean.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from .capability_gap import VERDICT_RANK, check_ledger

__all__ = [
    "BASELINE_SCHEMA", "make_baseline", "validate_baseline",
    "check_baseline", "propose_baseline_update",
    "load_baseline", "save_baseline", "update_baseline_file",
]

BASELINE_SCHEMA = "capability-ledger/1"
_MAX_BASELINE_BYTES = 1_000_000
_IDENTITY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
_HEAD_SHA = re.compile(r"^[0-9a-f]{7,64}$")
_DOC_KEYS = {"schema", "head_sha", "source", "entries", "digest"}


def _bad(field: str, detail: str) -> dict[str, Any]:
    return {"verdict": "bad_input", "field": field, "detail": detail}


def _validate_entries(entries: Any, field: str) -> dict | None:
    if not isinstance(entries, dict):
        return _bad(field, "entries must map identity to verdict")
    if not entries:
        return {"verdict": "no_sites", "field": field,
                "detail": "empty baseline is never clean"}
    for identity, verdict in entries.items():
        if not isinstance(identity, str) or not _IDENTITY.match(
                identity):
            return _bad(field, "identity must match "
                               "[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}")
        if verdict not in VERDICT_RANK:
            return _bad(f"{field}.{identity}",
                        "unknown verdict; expected one of "
                        + "|".join(sorted(VERDICT_RANK)))
    return None


def _validate_head(head_sha: Any) -> dict | None:
    if not isinstance(head_sha, str) or (
            head_sha and not _HEAD_SHA.match(head_sha)):
        return _bad("head_sha", "head_sha must be '' or 7-64 "
                                "lowercase hex chars")
    return None


def _validate_source(source: Any) -> dict | None:
    if not isinstance(source, str) or len(source) > 120 or any(
            ord(c) < 32 for c in source):
        return _bad("source", "source must be a short printable "
                              "label (<=120 chars)")
    return None


def _digest(schema: str, head_sha: str, source: str,
            entries: dict) -> str:
    canon = {"schema": schema, "head_sha": head_sha,
             "source": source,
             "entries": {k: entries[k] for k in sorted(entries)}}
    blob = json.dumps(canon, sort_keys=True,
                      separators=(",", ":")).encode()
    return hashlib.sha256(blob).hexdigest()


def make_baseline(entries: Any, head_sha: str = "",
                  source: str = "") -> dict[str, Any]:
    """Canonical baseline document, or a named refusal."""
    err = (_validate_entries(entries, "entries")
           or _validate_head(head_sha)
           or _validate_source(source))
    if err:
        return err
    clean = {k: entries[k] for k in sorted(entries)}
    return {"schema": BASELINE_SCHEMA, "head_sha": head_sha,
            "source": source, "entries": clean,
            "digest": _digest(BASELINE_SCHEMA, head_sha, source,
                              clean)}


def validate_baseline(doc: Any) -> dict[str, Any]:
    """Normalized baseline document, or a named refusal.

    Unknown keys, a wrong schema, garbage entries and a digest
    mismatch are all refused by field; nothing is defaulted.
    """
    if not isinstance(doc, dict):
        return _bad("baseline", "baseline must be a JSON object")
    unknown = sorted(set(doc) - _DOC_KEYS)
    if unknown:
        return _bad("baseline", f"unknown baseline keys: {unknown}")
    if doc.get("schema") != BASELINE_SCHEMA:
        return _bad("schema", f"schema must be {BASELINE_SCHEMA!r}")
    err = (_validate_entries(doc.get("entries"), "entries")
           or _validate_head(doc.get("head_sha"))
           or _validate_source(doc.get("source")))
    if err:
        return err
    entries = {k: doc["entries"][k] for k in sorted(doc["entries"])}
    expected = _digest(BASELINE_SCHEMA, doc["head_sha"],
                       doc["source"], entries)
    if doc.get("digest") != expected:
        return {"verdict": "baseline_digest_mismatch",
                "field": "digest",
                "detail": "baseline digest does not match its "
                          "contents; refusing a tampered or "
                          "hand-edited baseline"}
    return {"schema": BASELINE_SCHEMA, "head_sha": doc["head_sha"],
            "source": doc["source"], "entries": entries,
            "digest": expected}


def _is_refusal(value: dict) -> bool:
    return value.get("verdict") in (
        "bad_input", "no_sites", "baseline_digest_mismatch")


def check_baseline(doc: Any, current: Any) -> dict[str, Any]:
    """Tighten-only ratchet of ``current`` against a baseline doc."""
    baseline = validate_baseline(doc)
    if _is_refusal(baseline):
        return baseline
    result = check_ledger(baseline["entries"], current)
    return {**result,
            "baseline_head_sha": baseline["head_sha"],
            "baseline_digest": baseline["digest"]}


def propose_baseline_update(doc: Any, current: Any,
                            head_sha: str = "") -> dict[str, Any]:
    """Tighten-only baseline update proposal; writes nothing.

    Improvements and new identities are accepted and named,
    identities missing from ``current`` are retained and named,
    and any regression refuses the whole update with
    ``proposed: None`` -- re-baselining can never launder a fall.
    """
    baseline = validate_baseline(doc)
    if _is_refusal(baseline):
        return {**baseline, "proposed": None}
    err = _validate_entries(current, "current") or _validate_head(
        head_sha)
    if err:
        return {**err, "proposed": None}
    entries = baseline["entries"]
    regressions, improvements, added = [], [], []
    for identity in sorted(current):
        if identity not in entries:
            added.append(identity)
        elif VERDICT_RANK[current[identity]] < VERDICT_RANK[
                entries[identity]]:
            regressions.append({"identity": identity,
                                "from": entries[identity],
                                "to": current[identity]})
        elif VERDICT_RANK[current[identity]] > VERDICT_RANK[
                entries[identity]]:
            improvements.append(identity)
    retained = sorted(set(entries) - set(current))
    if regressions:
        return {"verdict": "ledger_regression",
                "detail": "update refused: a baseline update may "
                          "tighten only, never launder a "
                          "regression",
                "regressions": regressions,
                "improvements": improvements, "added": added,
                "retained_missing": retained, "proposed": None,
                "baseline_digest": baseline["digest"]}
    merged = dict(entries)
    for identity in improvements + added:
        merged[identity] = current[identity]
    proposed = make_baseline(
        merged, head_sha=head_sha or baseline["head_sha"],
        source=baseline["source"])
    unchanged = proposed["digest"] == baseline["digest"]
    return {"verdict": "baseline_unchanged" if unchanged
            else "baseline_update_ready",
            "improvements": improvements, "added": added,
            "retained_missing": retained,
            "proposed": proposed,
            "baseline_digest": baseline["digest"]}


def load_baseline(path: str | Path) -> dict[str, Any]:
    """Load + validate a baseline file; absence is never clean."""
    target = Path(path)
    try:
        raw = target.read_bytes()
    except FileNotFoundError:
        return {"verdict": "baseline_missing",
                "detail": "no baseline file; a missing baseline "
                          "is never clean -- create one "
                          "explicitly with make_baseline + "
                          "save_baseline"}
    except OSError as exc:
        return {"verdict": "baseline_unreadable",
                "error_kind": type(exc).__name__}
    if len(raw) > _MAX_BASELINE_BYTES:
        return {"verdict": "baseline_too_large",
                "detail": f"baseline exceeds "
                          f"{_MAX_BASELINE_BYTES} bytes; refused "
                          "before parse, not echoed"}
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        return {"verdict": "baseline_corrupt",
                "detail": "baseline file is not valid JSON; "
                          "refusing to treat corruption as an "
                          "empty baseline"}
    baseline = validate_baseline(doc)
    if _is_refusal(baseline):
        return {**baseline, "verdict": baseline["verdict"]
                if baseline["verdict"] == "baseline_digest_mismatch"
                else "baseline_invalid"}
    return {"verdict": "baseline_loaded", "baseline": baseline}


def save_baseline(path: str | Path, doc: Any) -> dict[str, Any]:
    """Atomically persist a validated baseline document."""
    baseline = validate_baseline(doc)
    if _is_refusal(baseline):
        return baseline
    target = Path(path)
    payload = (json.dumps(baseline, indent=2, sort_keys=True)
               + "\n").encode()
    tmp_name = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=str(target.parent), prefix=target.name + ".",
            suffix=".tmp")
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, target)
        tmp_name = None
    except OSError as exc:
        return {"verdict": "baseline_save_failed",
                "error_kind": type(exc).__name__}
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
    return {"verdict": "baseline_saved", "path": str(target),
            "digest": baseline["digest"],
            "entries": len(baseline["entries"])}


def update_baseline_file(path: str | Path, current: Any,
                         head_sha: str = "") -> dict[str, Any]:
    """Load, propose tighten-only, and persist iff it tightens.

    A missing/corrupt baseline, garbage ``current`` and any
    regression all refuse with the file untouched (or still
    absent); an unchanged proposal writes nothing, by name.
    """
    loaded = load_baseline(path)
    if loaded["verdict"] != "baseline_loaded":
        return loaded
    proposal = propose_baseline_update(
        loaded["baseline"], current, head_sha=head_sha)
    if proposal["verdict"] != "baseline_update_ready":
        return proposal
    saved = save_baseline(path, proposal["proposed"])
    if saved["verdict"] != "baseline_saved":
        return saved
    return {**proposal, "verdict": "baseline_updated",
            "path": saved["path"], "digest": saved["digest"]}
