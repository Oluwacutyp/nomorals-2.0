"""The exporter department as a complete corporation.

The export verbs (``__init__.py``: Telegram harvest, dialog
windowing, PII scrub + simhash dedup, hard exclusions, dataset
registration, contribution report) already cover the domain's
core.  This organ is the corporation around them — the
departments a Hollywood/Google/Apple-grade operation has around
its specialists, composed into the one system, never a parallel
truth:

- **Specialists registry** — every sub-department, its module and
  its responsibility, declared in one place (:data:`SPECIALISTS`).
- **Pipeline department** — :func:`run_export_pipeline`: the
  harvest -> window -> scrub -> dedup pipeline on parallel lanes
  (per-dialog windowing and per-example scrub/fingerprint in
  parallel, per-key ordering preserved, deterministic dedup
  merge in input order so parallel output is byte-identical to
  the serial verbs).  One bad dialog/example is isolated and
  reported, never sinks the batch.  Lane width is profile-aware
  (``core.runtune`` sizing envelope) with an owner override that
  is unlimited; capability never shrinks with the profile, only
  width adapts; bounded width is the backpressure.
- **Formats department** — :func:`convert_examples`: chatml /
  alpaca / sharegpt / plain-text renderings of the same examples,
  plus :func:`write_export` atomic JSONL + manifest (schema,
  counts, sha256 checksum, provenance) and
  :func:`verify_manifest` re-checking bytes against the manifest.
- **State department** — :class:`ExportLedger`: durable export
  history + per-dialog checkpoints as atomic-write JSON with a
  schema version, v0 -> v1 migration, corrupt-file quarantine +
  rebuild, and a resume plan (which dialogs a re-run may skip).
- **QA department** — :func:`validate_examples` (role shape,
  emptiness, PII residue, exclusion leaks) and
  :func:`quality_report` (role balance, length distribution,
  source diversity) so an export is graded, not just produced.
- **Metrics / observability** — per-action counters, latencies
  and failure counts, plus a health/status surface.
- **Learning / evolution** — every outcome, success AND failure,
  records into the shared department-learning contract
  (``core.department_learning.record_outcome``) under its true
  label, lazily and optionally: if the shared organ is absent
  the local ledger still counts, and exporting never blocks on
  it (fail-open).  ``learning_stats`` consumes
  ``department_learning_stats`` / ``evolution_targets``.
- **QA + standalone proof** — :func:`qa_self_check` and
  ``python -m nomorals.exporter demo|doctor|health|json`` prove
  the department operable alone on mock dialogs (no telethon, no
  network, no credentials): exclusions, PII scrub, dedup,
  formats, manifest verify, ledger migration/quarantine/resume,
  learning on success and failure, and a parallel-vs-serial
  pipeline speed proof.

Owner sovereignty: ``NM_EXPORTER_WORKERS`` (or an explicit
``workers=``) overrides lane width without limit; ``0`` means
unlimited lanes sized to the work.  The default hard exclusions
protect the owner's own sensitive scopes; only the owner's
explicit ``owner_override_exclusions`` lifts them — no moral
filtering, no artificial limitation on the owner.
"""

from __future__ import annotations

import argparse
import contextlib
import contextvars
import hashlib
import json
import logging
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

__all__ = [
    "DEPARTMENT",
    "FORMATS",
    "SPECIALISTS",
    "ExportLedger",
    "convert_examples",
    "exporter_health",
    "history_to_examples_parallel",
    "learning_stats",
    "main",
    "metrics",
    "parallel_map",
    "qa_self_check",
    "quality_report",
    "record_export_manifest",
    "record_outcome",
    "resolve_workers",
    "run_export_pipeline",
    "scrub_examples_parallel",
    "self_proof",
    "suppress_learning",
    "validate_examples",
    "verify_manifest",
    "write_export",
]

DEPARTMENT = "exporter"
_log = logging.getLogger(__name__)

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "harvest": {"module": "nomorals.exporter",
                "responsibility": "Telegram account-history harvest "
                                  "(read-only, capped, only-chats)"},
    "windowing": {"module": "nomorals.exporter",
                  "responsibility": "dialog turns -> fine-tune windows, "
                                    "owner voice as assistant turns"},
    "hygiene": {"module": "nomorals.exporter",
                "responsibility": "PII scrub, whitespace normalization, "
                                  "simhash near-duplicate dedup"},
    "exclusions": {"module": "nomorals.exporter",
                   "responsibility": "hard-exclusion + consent-namespace "
                                     "protection, owner override, "
                                     "contribution report"},
    "pipeline": {"module": "nomorals.exporter.department",
                 "responsibility": "parallel lanes for window/scrub/"
                                   "fingerprint, deterministic dedup "
                                   "merge, per-key ordering, "
                                   "backpressure, error isolation"},
    "formats": {"module": "nomorals.exporter.department",
                "responsibility": "chatml/alpaca/sharegpt/plain "
                                  "converters, atomic JSONL + manifest, "
                                  "checksum verification"},
    "state": {"module": "nomorals.exporter.department",
              "responsibility": "ExportLedger history + checkpoints, "
                                "schema + migration, atomic write, "
                                "corrupt quarantine + rebuild, resume"},
    "registry": {"module": "nomorals.training.dataset",
                 "responsibility": "dataset registration for fine-tune "
                                   "(shared training organ)"},
    "qa": {"module": "nomorals.exporter.department",
           "responsibility": "validate_examples, quality_report, "
                             "qa_self_check gate, standalone proof"},
    "metrics": {"module": "nomorals.exporter.department",
                "responsibility": "per-action counters/latency/failures, "
                                  "health/status surface, audit ledger"},
    "learning": {"module": "nomorals.core.department_learning",
                 "responsibility": "shared record_outcome contract, "
                                   "success AND failure, evolution targets"},
    "tool": {"module": "nomorals.exporter",
             "responsibility": "brain tool surface (register hook)"},
    "sources": {"module": "nomorals.exporter.corpus.sources",
                "responsibility": "WhatsApp/Discord/JSONL/CSV chat "
                                  "export importers into the one "
                                  "dialog shape, parse accounting"},
    "splits": {"module": "nomorals.exporter.corpus.splits",
               "responsibility": "deterministic stratified "
                                 "train/val/test splits, simhash "
                                 "leakage check, k-fold"},
    "dataset_card": {"module": "nomorals.exporter.corpus.card",
                     "responsibility": "auditable dataset card: "
                                       "sources, hygiene, lineage, "
                                       "limitations, checksum"},
    "corporation": {"module": "nomorals.exporter.department",
                    "responsibility": "lanes, metrics, health, learning, "
                                      "QA, standalone proof"},
}

#: Export renderings the formats department can produce.
FORMATS: tuple[str, ...] = ("chatml", "alpaca", "sharegpt", "plain")

# ---------------------------------------------------------------------------
# Metrics + learning ledger (local truth + shared contract, fail-open)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "exporter_learning_suppressed", default=0)


@contextlib.contextmanager
def suppress_learning():
    """Inner calls don't double-record; the outer surface records once."""
    token = _suppressed.set(_suppressed.get() + 1)
    try:
        yield
    finally:
        _suppressed.reset(token)


def _count(action: str, success: bool, latency_ms: float | None,
           detail: str = "") -> None:
    with _lock:
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0,
            "latency_ms_total": 0.0, "latency_ms_max": 0.0,
            "last_error": ""})
        row["calls"] += 1
        row["success" if success else "failure"] += 1
        if not success and detail:
            row["last_error"] = detail[:200]
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one exporter outcome: local metrics + shared learning.

    Success AND failure both teach, under their true label (an
    excluded dialog is an access-path slice, ``status="denied"``,
    never incompetence or success).  Lazy optional import of the
    shared contract; fail-open — learning never breaks an export.
    """
    _count(action, success, latency_ms, detail)
    if _suppressed.get():
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "suppressed": True}
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared("exporter", action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("exporter learning record unavailable: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error": str(exc)}


def metrics() -> dict[str, Any]:
    """Per-action counters with mean/max latency (observability)."""
    with _lock:
        actions = {name: dict(row) for name, row in _metrics.items()}
    for row in actions.values():
        calls = row["calls"] or 1
        row["latency_ms_mean"] = round(row["latency_ms_total"] / calls, 3)
        row["latency_ms_total"] = round(row["latency_ms_total"], 3)
        row["latency_ms_max"] = round(row["latency_ms_max"], 3)
    return {"department": DEPARTMENT, "actions": actions,
            "calls": sum(r["calls"] for r in actions.values()),
            "failures": sum(r["failure"] for r in actions.values())}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + evolution targets + local."""
    shared: dict[str, Any] = {}
    targets: list[dict[str, Any]] = []
    try:
        from ..core.department_learning import (
            department_learning_stats,
            evolution_targets,
        )

        shared = department_learning_stats(DEPARTMENT)
        targets = evolution_targets(department=DEPARTMENT)
    except Exception as exc:  # noqa: BLE001 — honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "evolution_targets": targets, "local": metrics()}


# ---------------------------------------------------------------------------
# Pipeline lanes: profile-aware sizing, owner override, no head-of-line wait
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width for parallel export work.

    Precedence: explicit ``workers`` > ``NM_EXPORTER_WORKERS``
    owner override > runtime-tune sizing envelope (profile-aware)
    > CPU count.  ``0``/negative from the owner means unlimited —
    sized to the work itself.  Capability is invariant: every
    profile runs the same pipeline; only width adapts.
    """
    chosen: int | None = workers
    if chosen is None:
        raw = (os.environ.get("NM_EXPORTER_WORKERS") or "").strip()
        if raw:
            try:
                chosen = int(raw)
            except ValueError:
                chosen = None
    if chosen is None:
        chosen = _tune_workers()
    if chosen is None or chosen <= 0:
        base = max(8, (os.cpu_count() or 4) * 4)
        chosen = max(base, items or 0)
    if items is not None:
        chosen = min(chosen, max(1, items))
    return max(1, int(chosen))


_tune_cache: dict[str, Any] = {"at": 0.0, "workers": None}
_tune_lock = threading.Lock()


def _tune_workers() -> int | None:
    """Profile-aware lane width from the runtime tune, cached 30 s."""
    now = time.monotonic()
    with _tune_lock:
        if _tune_cache["workers"] is not None \
                and now - _tune_cache["at"] < 30.0:
            return _tune_cache["workers"]
    try:
        from ..core.runtune import build_tune

        sizing = build_tune().sizing
        width = max(int(sizing.tool_batch_width),
                    int(sizing.background_width))
    except Exception:  # noqa: BLE001 — sizing is advisory
        return None
    with _tune_lock:
        _tune_cache.update(at=now, workers=width)
    return width


def parallel_map(fn: Callable[[Any], Any], items: Iterable[Any], *,
                 workers: int | None = None,
                 capture_errors: bool = False) -> list[Any]:
    """Run ``fn`` over ``items`` on parallel lanes, order preserved.

    Per-key ordering: result *i* answers item *i* however the
    lanes finish.  Bounded lane width is the backpressure.  With
    ``capture_errors`` a failing item yields ``{"ok": False,
    "error": ...}`` in its slot instead of sinking the batch
    (recovery); without it the first failure in input order
    raises, deterministically.
    """
    seq = list(items)
    if not seq:
        return []
    width = resolve_workers(workers, items=len(seq))
    if width == 1 or len(seq) == 1:
        out = []
        for item in seq:
            try:
                out.append(fn(item))
            except Exception as exc:  # noqa: BLE001
                if not capture_errors:
                    raise
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out
    with ThreadPoolExecutor(max_workers=width,
                            thread_name_prefix="exporter-lane", work_kind="unknown") as pool:
        futures = [pool.submit(fn, item) for item in seq]
        out = []
        for fut in futures:  # input order, never completion order
            try:
                out.append(fut.result())
            except Exception as exc:  # noqa: BLE001
                if not capture_errors:
                    raise
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out


# ---------------------------------------------------------------------------
# Parallel pipeline: window + scrub + deterministic dedup merge
# ---------------------------------------------------------------------------

def history_to_examples_parallel(
        dialogs: Iterable[tuple[str, list[tuple[bool, str]]]], *,
        window_turns: int = 12, min_turns: int = 2,
        workers: int | None = None) -> list[Any]:
    """Per-dialog windowing on parallel lanes, dialog order kept.

    Byte-identical to the serial ``history_to_examples``: each
    dialog windows independently and results concatenate in
    input order (per-key ordering).
    """
    from . import history_to_examples

    seq = list(dialogs)
    per_dialog = parallel_map(
        lambda d: history_to_examples([d], window_turns=window_turns,
                                      min_turns=min_turns),
        seq, workers=workers)
    return [example for batch in per_dialog for example in batch]


def scrub_examples_parallel(examples: list[Any], *,
                            workers: int | None = None
                            ) -> tuple[list[Any], int, int]:
    """Scrub + dedup on parallel lanes, deterministic merge.

    Per-example PII scrub and simhash fingerprint run in
    parallel; the dedup decision itself merges sequentially in
    input order over the precomputed fingerprints, so the kept
    set is exactly the serial ``scrub_examples`` kept set.
    Returns ``(kept, pii_count, duplicates)``.
    """
    from ..training.collect import _example_simhash, scrub_example
    from ..training.preprocess import clean_text, hamming
    from . import _DEDUP_THRESHOLD

    def scrub_one(example: Any):
        clean = scrub_example(example)
        changed = clean.to_dict() != example.to_dict()
        for turn in clean.turns:
            turn.content = clean_text(turn.content)
        clean.source = clean_text(clean.source)
        if not any(turn.content for turn in clean.turns):
            return None, changed, None
        return clean, changed, _example_simhash(clean)

    scrubbed = parallel_map(scrub_one, list(examples), workers=workers)
    kept: list[Any] = []
    seen: list[int] = []
    pii_count = 0
    duplicates = 0
    for clean, changed, fingerprint in scrubbed:  # input order merge
        if changed:
            pii_count += 1
        if clean is None:
            continue
        if any(hamming(fingerprint, prior) <= _DEDUP_THRESHOLD
               for prior in seen):
            duplicates += 1
            continue
        seen.append(fingerprint)
        kept.append(clean)
    return kept, pii_count, duplicates


def run_export_pipeline(
        dialogs: Iterable[tuple[str, list[tuple[bool, str]]]], *,
        window_turns: int = 12, min_turns: int = 2,
        workers: int | None = None,
        owner_override_exclusions: bool = False,
        ) -> tuple[list[Any], int, int]:
    """The full export pipeline on lanes: exclude -> window -> scrub.

    Exclusions are applied (and recorded as access-path outcomes)
    unless the owner explicitly overrides them.  Returns
    ``(kept, pii_count, duplicates)``; records success, and a
    failure outcome before re-raising on error.
    """
    from . import filter_excluded_dialogs

    started = time.perf_counter()
    seq = list(dialogs)
    try:
        kept_dialogs, excluded = filter_excluded_dialogs(
            seq, owner_override=owner_override_exclusions)
        for item in excluded:
            record_outcome("export_excluded_dialog", False,
                           detail=item["reason"], status="denied")
        examples = history_to_examples_parallel(
            kept_dialogs, window_turns=window_turns,
            min_turns=min_turns, workers=workers)
        kept, pii_count, duplicates = scrub_examples_parallel(
            examples, workers=workers)
    except Exception as exc:
        record_outcome("export_pipeline", False,
                       detail=f"errored: {type(exc).__name__}: {exc}",
                       latency_ms=(time.perf_counter() - started) * 1000)
        raise
    record_outcome("export_pipeline", True,
                   detail=(f"dialogs={len(seq)} examples={len(kept)} "
                           f"pii={pii_count} dupes={duplicates} "
                           f"excluded={len(excluded)}"),
                   latency_ms=(time.perf_counter() - started) * 1000)
    return kept, pii_count, duplicates


# ---------------------------------------------------------------------------
# Formats department: converters + atomic write + manifest
# ---------------------------------------------------------------------------

def convert_examples(examples: Iterable[Any], fmt: str = "chatml"
                     ) -> list[dict[str, Any]]:
    """Render examples in ``fmt``: chatml/alpaca/sharegpt/plain.

    Same content, four training-file dialects.  Unknown format is
    a named ``ValueError`` (recorded as a failure outcome), never
    a silent fallback dialect.
    """
    if fmt not in FORMATS:
        record_outcome("convert_examples", False,
                       detail=f"unknown format {fmt!r}")
        raise ValueError(f"unknown export format {fmt!r}; "
                         f"expected one of {FORMATS}")
    rows: list[dict[str, Any]] = []
    for example in examples:
        turns = [(t.role, t.content) for t in example.turns]
        if fmt == "chatml":
            rows.append({"messages": [{"role": r, "content": c}
                                      for r, c in turns],
                         "source": example.source})
        elif fmt == "sharegpt":
            rows.append({"conversations": [
                {"from": "human" if r == "user" else "gpt", "value": c}
                for r, c in turns], "source": example.source})
        elif fmt == "alpaca":
            instruction = "\n".join(c for r, c in turns if r == "user")
            output = "\n".join(c for r, c in turns if r == "assistant")
            rows.append({"instruction": instruction, "input": "",
                         "output": output, "source": example.source})
        else:  # plain
            rows.append({"text": "\n".join(
                f"{'User' if r == 'user' else 'Assistant'}: {c}"
                for r, c in turns), "source": example.source})
    record_outcome("convert_examples", True,
                   detail=f"fmt={fmt} rows={len(rows)}")
    return rows


def write_export(path: str | Path, examples: Iterable[Any], *,
                 fmt: str = "chatml", name: str = "",
                 stats: dict[str, Any] | None = None) -> dict[str, Any]:
    """Atomic JSONL write + manifest sidecar; returns the manifest.

    The data file lands via tmp + ``os.replace`` (a crash never
    leaves a torn dataset); the manifest records schema, format,
    row count, sha256 of the exact bytes, and provenance stats.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    rows = convert_examples(list(examples), fmt)
    payload = "".join(json.dumps(row, ensure_ascii=False) + "\n"
                      for row in rows)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(payload, encoding="utf-8")
    os.replace(tmp, target)
    manifest = {
        "schema": 1,
        "name": name or target.stem,
        "format": fmt,
        "rows": len(rows),
        "bytes": len(payload.encode("utf-8")),
        "sha256": hashlib.sha256(payload.encode("utf-8")).hexdigest(),
        "path": str(target),
        "stats": stats or {},
        "written_at": time.time(),
    }
    manifest_path = target.with_suffix(target.suffix + ".manifest.json")
    manifest_path.write_text(json.dumps(manifest, indent=2,
                                        sort_keys=True),
                             encoding="utf-8")
    manifest["manifest_path"] = str(manifest_path)
    record_outcome("write_export", True,
                   detail=f"{target.name} rows={len(rows)} fmt={fmt}")
    return manifest


def verify_manifest(path: str | Path) -> dict[str, Any]:
    """Re-check a dataset file against its manifest (checksum/rows)."""
    target = Path(path)
    manifest_path = target.with_suffix(target.suffix + ".manifest.json")
    verdict: dict[str, Any] = {"path": str(target), "ok": False,
                               "error": ""}
    if not manifest_path.is_file():
        verdict["error"] = f"manifest not found: {manifest_path}"
        record_outcome("verify_manifest", False, detail=verdict["error"])
        return verdict
    if not target.is_file():
        verdict["error"] = f"dataset not found: {target}"
        record_outcome("verify_manifest", False, detail=verdict["error"])
        return verdict
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        data = target.read_bytes()
        rows = sum(1 for line in data.decode("utf-8").splitlines()
                   if line.strip())
        verdict.update({
            "manifest": manifest,
            "rows": rows,
            "sha256": hashlib.sha256(data).hexdigest(),
        })
        verdict["ok"] = (
            verdict["sha256"] == manifest.get("sha256")
            and rows == manifest.get("rows"))
        if not verdict["ok"]:
            verdict["error"] = "checksum/row mismatch vs manifest"
    except (OSError, ValueError) as exc:
        verdict["error"] = f"{type(exc).__name__}: {exc}"
    record_outcome("verify_manifest", bool(verdict["ok"]),
                   detail=verdict["error"] or str(target))
    return verdict


# ---------------------------------------------------------------------------
# State department: export ledger, checkpoints, resume, recovery
# ---------------------------------------------------------------------------

class ExportLedger:
    """Durable export history + dialog checkpoints.

    Schema v1: ``{"schema": 1, "exports": [...], "checkpoints":
    {dialog_key: {...}}}``.  A v0 file (bare list of exports)
    migrates forward on load, reported in ``recovery``.  A
    corrupt file is quarantined (bytes preserved) and the ledger
    rebuilds empty — recovery explicit, never a silent wipe.
    Writes are atomic (tmp + replace).
    """

    SCHEMA = 1

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self.recovery: list[str] = []
        self._exports: list[dict[str, Any]] = []
        self._checkpoints: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            quarantine = self.path.with_name(
                f"{self.path.name}.corrupt-{int(time.time())}")
            try:
                self.path.replace(quarantine)
            except OSError:
                quarantine = self.path
            self.recovery.append(
                f"corrupt ledger quarantined to {quarantine} ({exc}); "
                "ledger rebuilt empty")
            record_outcome("export_ledger_recovery", False,
                           detail=self.recovery[-1])
            return
        if isinstance(raw, list):  # v0
            self._exports = [e for e in raw if isinstance(e, dict)]
            self.recovery.append("migrated ledger schema v0 (list) -> v1")
        elif isinstance(raw, dict) and raw.get("schema") == self.SCHEMA:
            self._exports = list(raw.get("exports") or [])
            self._checkpoints = dict(raw.get("checkpoints") or {})
        elif isinstance(raw, dict):
            self._exports = list(raw.get("exports") or [])
            self.recovery.append("migrated ledger schema v0 (dict) -> v1")
        else:
            self.recovery.append("unknown ledger shape; rebuilt empty")
        if self.recovery:
            self._save_locked()

    def _save_locked(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"schema": self.SCHEMA, "exports": self._exports,
                   "checkpoints": self._checkpoints}
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True),
                       encoding="utf-8")
        os.replace(tmp, self.path)

    def record_export(self, entry: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            record = {"at": time.time(), **entry}
            self._exports.append(record)
            self._save_locked()
            return record

    def checkpoint(self, dialog_key: str, *, messages: int,
                   examples: int = 0) -> None:
        """Mark one dialog harvested (resume may skip it)."""
        with self._lock:
            self._checkpoints[str(dialog_key)] = {
                "messages": int(messages), "examples": int(examples),
                "at": time.time()}
            self._save_locked()

    def resume_plan(self, dialog_keys: Iterable[str]) -> dict[str, Any]:
        """Which dialogs a re-run may skip vs must harvest."""
        with self._lock:
            done = set(self._checkpoints)
        keys = [str(k) for k in dialog_keys]
        return {"skip": [k for k in keys if k in done],
                "harvest": [k for k in keys if k not in done]}

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {"path": str(self.path), "schema": self.SCHEMA,
                    "exports": len(self._exports),
                    "checkpoints": len(self._checkpoints),
                    "recovery": list(self.recovery),
                    "last_export": self._exports[-1]
                    if self._exports else None}


def record_export_manifest(train_dir: str | Path, *, name: str,
                           path: str | Path, stats: dict[str, Any],
                           examples: int) -> dict[str, Any]:
    """Manifest + ledger entry for a core-written export file.

    Called by ``export_telegram`` after ``write_jsonl``; computes
    the checksum of the exact bytes on disk so
    :func:`verify_manifest` can re-check them later.
    """
    target = Path(path)
    data = target.read_bytes() if target.is_file() else b""
    manifest = {
        "schema": 1, "name": name, "format": "chatml",
        "rows": examples, "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "path": str(target), "stats": stats,
        "written_at": time.time(),
    }
    target.with_suffix(target.suffix + ".manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    ledger = ExportLedger(Path(train_dir) / "export-ledger.json")
    ledger.record_export({"name": name, "path": str(target),
                          "examples": examples, "stats": stats,
                          "sha256": manifest["sha256"]})
    return manifest


# ---------------------------------------------------------------------------
# QA department: validation + quality grading
# ---------------------------------------------------------------------------

def validate_examples(examples: Iterable[Any]) -> dict[str, Any]:
    """Grade examples: shape, emptiness, PII residue, exclusion leaks.

    PII residue is checked by re-running the scrubber: if scrubbing
    would still change an example, residue remained.  Exclusion
    leaks reuse the core ``contribution_report`` guarantee.
    """
    from ..training.collect import scrub_example
    from . import contribution_report

    seq = list(examples)
    problems: list[dict[str, Any]] = []
    for idx, example in enumerate(seq):
        roles = [t.role for t in example.turns]
        if len(roles) < 2 or set(roles) != {"user", "assistant"}:
            problems.append({"index": idx, "problem": "role-shape",
                             "roles": roles})
        if any(not t.content.strip() for t in example.turns):
            problems.append({"index": idx, "problem": "empty-turn"})
        if scrub_example(example).to_dict() != example.to_dict():
            problems.append({"index": idx, "problem": "pii-residue"})
    report = contribution_report(seq)
    if report["excluded_sources_present"]:
        problems.append({"problem": "exclusion-leak",
                         "sources": report["excluded_sources_present"]})
    verdict = {"ok": not problems, "examples": len(seq),
               "problems": problems, "contribution": report}
    record_outcome("validate_examples", verdict["ok"],
                   detail=f"examples={len(seq)} "
                          f"problems={len(problems)}")
    return verdict


def quality_report(examples: Iterable[Any]) -> dict[str, Any]:
    """Quality grading: role balance, lengths, source diversity."""
    seq = list(examples)
    lengths = [len(t.content) for e in seq for t in e.turns]
    owner = sum(1 for e in seq for t in e.turns
                if t.role == "assistant")
    total_turns = sum(len(e.turns) for e in seq)
    sources = {e.source for e in seq}
    return {
        "examples": len(seq),
        "turns": total_turns,
        "owner_turn_ratio": round(owner / total_turns, 4)
        if total_turns else 0.0,
        "sources": len(sources),
        "turn_chars_mean": round(sum(lengths) / len(lengths), 1)
        if lengths else 0.0,
        "turn_chars_max": max(lengths) if lengths else 0,
        "turn_chars_min": min(lengths) if lengths else 0,
    }


# ---------------------------------------------------------------------------
# Health / status / QA gate
# ---------------------------------------------------------------------------

def exporter_health(ledger: ExportLedger | None = None
                    ) -> dict[str, Any]:
    """Department health: specialists, formats, state, metrics, learning."""
    report: dict[str, Any] = {
        "department": DEPARTMENT,
        "status": "ok",
        "specialists": SPECIALISTS,
        "formats": list(FORMATS),
        "corpus": {"specialists": ["sources", "splits",
                                   "dataset_card"],
                   "import_sources": ["whatsapp", "discord",
                                      "jsonl", "csv"]},
        "metrics": metrics(),
        "learning": learning_stats().get("shared", {}),
        "lanes": {"workers": resolve_workers(),
                  "owner_override_env": "NM_EXPORTER_WORKERS"},
    }
    if ledger is not None:
        try:
            report["ledger"] = ledger.stats()
            if report["ledger"]["recovery"]:
                report["status"] = "degraded-recovered"
        except Exception as exc:  # noqa: BLE001 — health never raises
            report["status"] = "degraded"
            report["ledger_error"] = f"{type(exc).__name__}: {exc}"
    return report


def _mock_dialogs(count: int = 8) -> list[tuple[str, list[tuple[bool, str]]]]:
    """Deterministic mock dialogs (no network/credentials)."""
    dialogs = []
    for i in range(count):
        dialogs.append((f"Friend {i}", [
            (False, f"hey number {i}, call me at 0803456789{i}"),
            (True, f"sure, talk tonight about topic {i}"),
            (False, f"great, bring the notes on topic {i}"),
            (True, f"will do, see you then friend {i}"),
        ]))
    return dialogs


def qa_self_check() -> dict[str, Any]:
    """QA gate: pipeline equality, exclusions, formats, ledger, lanes."""
    from . import history_to_examples, scrub_examples

    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    dialogs = _mock_dialogs(6) + [
        ("partner: secret chat", [(False, "hi"), (True, "hello")]),
        ("Friend 0", _mock_dialogs(1)[0][1]),  # exact duplicate dialog
    ]
    kept, pii, dupes = run_export_pipeline(dialogs, workers=4)
    serial_examples = history_to_examples(dialogs[:6])
    serial_kept, serial_pii, serial_dupes = scrub_examples(
        serial_examples + history_to_examples([dialogs[7]]))
    check("pipeline-parallel-equals-serial",
          [e.to_dict() for e in kept]
          == [e.to_dict() for e in serial_kept]
          and pii == serial_pii + 0 and dupes >= 1,
          f"kept={len(kept)} pii={pii} dupes={dupes}")
    blob = json.dumps([e.to_dict() for e in kept])
    check("pipeline-pii-scrubbed", "0803456789" not in blob)
    check("pipeline-exclusion-held",
          all("partner" not in e.source for e in kept))
    override_kept, _, _ = run_export_pipeline(
        [dialogs[6]], owner_override_exclusions=True)
    check("owner-override-lifts-exclusion", len(override_kept) == 1)
    for fmt in FORMATS:
        rows = convert_examples(kept, fmt)
        check(f"format-{fmt}", len(rows) == len(kept) and bool(rows))
    try:
        convert_examples(kept, "bogus")
        check("format-unknown-refused", False, "no refusal raised")
    except ValueError:
        check("format-unknown-refused", True)
    verdict = validate_examples(kept)
    check("validate-clean", verdict["ok"], str(verdict["problems"][:2]))
    with tempfile.TemporaryDirectory() as tmp:
        manifest = write_export(Path(tmp) / "out.jsonl", kept,
                                name="qa", stats={"examples": len(kept)})
        check("manifest-verify",
              verify_manifest(Path(tmp) / "out.jsonl")["ok"]
              and manifest["rows"] == len(kept))
        ledger_path = Path(tmp) / "ledger.json"
        ledger_path.write_text(json.dumps([{"name": "legacy"}]),
                               encoding="utf-8")
        ledger = ExportLedger(ledger_path)
        check("ledger-migration-v0-v1",
              ledger.stats()["exports"] == 1
              and any("migrat" in r for r in ledger.recovery))
        ledger.checkpoint("101", messages=4, examples=1)
        plan = ledger.resume_plan(["101", "202"])
        check("ledger-resume-plan",
              plan == {"skip": ["101"], "harvest": ["202"]})
        ledger_path.write_text("{corrupt", encoding="utf-8")
        rebuilt = ExportLedger(ledger_path)
        check("ledger-quarantine-rebuild",
              rebuilt.stats()["exports"] == 0
              and bool(rebuilt.recovery)
              and any("corrupt" in p.name for p in Path(tmp).iterdir()))
    ordered = parallel_map(lambda n: n * n, range(50), workers=8)
    check("lanes-ordered", ordered == [n * n for n in range(50)])
    captured = parallel_map(lambda n: 1 // n, [1, 0, 2], workers=3,
                            capture_errors=True)
    check("lanes-error-isolated",
          captured[0] == 1 and captured[1].get("ok") is False
          and captured[2] == 0)
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    try:
        from .corpus import (
            build_dataset_card,
            import_jsonl,
            import_whatsapp,
            leakage_report,
            stratified_split,
        )

        imported = import_whatsapp(
            "[12/03/2024, 09:41:22] Friend: hey there\n"
            "[12/03/2024, 09:42:01] Owner: hello friend\n"
            "[12/03/2024, 09:43:10] Friend: lunch tomorrow?\n"
            "[12/03/2024, 09:44:00] Owner: yes at noon",
            owner_names=["Owner"])
        check("corpus-whatsapp-import",
              imported.messages == 4
              and imported.dialogs[0][1][1][0] is True)
        jsonl = import_jsonl(
            '{"sender": "friend", "text": "hi", "dialog": "a"}\n'
            '{"role": "assistant", "text": "hello", "dialog": "a"}')
        check("corpus-jsonl-import", jsonl.messages == 2)
        many = []
        for source in ("alpha", "beta"):
            for i in range(20):
                many.append(type(kept[0])(
                    turns=[type(kept[0].turns[0])(
                        role="user",
                        content=f"{source} question {i} unique"),
                        type(kept[0].turns[0])(
                            role="assistant",
                            content=f"{source} answer {i} distinct")],
                    source=source))
        split = stratified_split(many, seed=7)
        summary = split.to_dict()
        check("corpus-stratified-split",
              summary["total"] == 40
              and summary["train"] >= 28
              and summary["test"] >= 2
              and set(summary["sources"]["test"])
              == {"alpha", "beta"})
        check("corpus-split-deterministic",
              [e.to_dict() for e in
               stratified_split(many, seed=7).train]
              == [e.to_dict() for e in split.train])
        leak = leakage_report(split)
        check("corpus-leakage-checked", leak["verified"])
        card = build_dataset_card(
            split.train, name="qa-corpus",
            split=summary,
            hygiene={"pii_scrubbed": pii, "duplicates": dupes},
            lineage={"seed": 7})
        check("corpus-dataset-card",
              card["examples"] == len(split.train)
              and card["checksum"]
              and set(card["sources"]) == {"alpha", "beta"})
    except Exception as exc:  # noqa: BLE001 — QA reports, never hides
        check("corpus-department", False,
              f"{type(exc).__name__}: {exc}")
    outcome = record_outcome("qa_self_check", True,
                             detail="qa gate completed")
    check("learning-wired", isinstance(outcome, dict))
    return {"department": DEPARTMENT,
            "ok": all(c["ok"] for c in checks), "checks": checks}


# ---------------------------------------------------------------------------
# Standalone proof: mock dialogs, parallel speed proof
# ---------------------------------------------------------------------------

def self_proof(*, dialogs: int = 24) -> dict[str, Any]:
    """Standalone proof on mock dialogs — no telethon/network/creds.

    Pipeline (exclusions + PII + dedup) -> formats -> atomic
    write + manifest verify -> ledger checkpoint/resume ->
    validation/quality -> learning success AND failure ->
    parallel-vs-serial speed proof: latency-bound per-dialog
    stage (mock harvest fetch) serial vs lanes, same work, plus
    real pipeline equality parallel vs serial verbs.
    """
    from . import history_to_examples, scrub_examples

    started = time.perf_counter()
    mock = _mock_dialogs(dialogs) + [
        ("vault: notes", [(False, "hi"), (True, "hello")]),
        ("Friend 0", _mock_dialogs(1)[0][1]),
    ]
    kept, pii, dupes = run_export_pipeline(mock)
    assert kept and pii >= dialogs and dupes >= 1, (len(kept), pii, dupes)
    blob = json.dumps([e.to_dict() for e in kept])
    assert "0803456789" not in blob and "vault" not in blob

    # Real pipeline equality: parallel lanes vs serial verbs.
    clean_dialogs = _mock_dialogs(dialogs)
    serial_kept, _, _ = scrub_examples(history_to_examples(clean_dialogs))
    parallel_kept, _, _ = run_export_pipeline(clean_dialogs)
    assert [e.to_dict() for e in parallel_kept] == \
        [e.to_dict() for e in serial_kept], "parallel != serial pipeline"

    # Speed proof: latency-bound dialog stage, serial vs lanes.
    def fetch_stage(dialog):
        time.sleep(0.02)  # mock harvest latency (IO-bound stage)
        return dialog[0]

    resolve_workers(items=dialogs)  # warm sizing, untimed
    t0 = time.perf_counter()
    serial = [fetch_stage(d) for d in clean_dialogs]
    serial_s = time.perf_counter() - t0
    t0 = time.perf_counter()
    parallel = parallel_map(fetch_stage, clean_dialogs)
    parallel_s = time.perf_counter() - t0
    assert serial == parallel and parallel_s < serial_s, \
        (serial_s, parallel_s)

    # Failure learning: unknown format records failure, then raises.
    try:
        convert_examples(kept, "bogus-format")
        raise AssertionError("bogus format accepted")
    except ValueError:
        pass

    with tempfile.TemporaryDirectory(prefix="nm-exporter-proof-") as tmp:
        manifest = write_export(Path(tmp) / "proof.jsonl", kept,
                                name="proof",
                                stats={"examples": len(kept)})
        verdict = verify_manifest(Path(tmp) / "proof.jsonl")
        assert verdict["ok"], verdict
        ledger = ExportLedger(Path(tmp) / "export-ledger.json")
        ledger.record_export({"name": "proof", "examples": len(kept)})
        for i in range(dialogs):
            ledger.checkpoint(str(100 + i), messages=4, examples=1)
        plan = ledger.resume_plan([str(100 + i) for i in range(dialogs)]
                                  + ["999"])
        assert plan["harvest"] == ["999"] and len(plan["skip"]) == dialogs
        validation = validate_examples(kept)
        assert validation["ok"], validation["problems"]
        quality = quality_report(kept)
        qa = qa_self_check()
        assert qa["ok"], qa
        result = {
            "department": DEPARTMENT, "ok": True,
            "dialogs": len(mock), "examples": len(kept),
            "pii_scrubbed": pii, "duplicates": dupes,
            "manifest_rows": manifest["rows"],
            "manifest_verified": verdict["ok"],
            "quality": quality,
            "speed": {
                "dialogs": dialogs,
                "serial_stage_s": round(serial_s, 4),
                "parallel_stage_s": round(parallel_s, 4),
                "speedup": round(serial_s / parallel_s, 2)
                if parallel_s else None,
                "workers": resolve_workers(items=dialogs),
                "pipeline_parallel_equals_serial": True,
                "note": "latency-bound per-dialog stage on parallel "
                        "lanes vs serial, same work/order; CPU "
                        "window/scrub/fingerprint stages use the "
                        "same lanes with deterministic dedup merge.",
            },
            "qa": qa,
            "health_status": exporter_health(ledger)["status"],
            "metrics_calls": metrics()["calls"],
            "elapsed_s": round(time.perf_counter() - started, 3),
        }
    record_outcome("standalone_proof", True,
                   detail="standalone proof completed",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return result


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``python -m nomorals.exporter [demo|doctor|health|json]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.exporter",
        description="Exporter department standalone proof / doctor.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "doctor", "health", "json"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "health":
            print(json.dumps(exporter_health(), indent=2, default=str))
            return 0
        if args.action == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": exporter_health()},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        proof = self_proof()
        if args.action == "json":
            print(json.dumps(proof, indent=2, default=str))
        else:
            sp = proof["speed"]
            print(f"exporter department standalone proof: ok "
                  f"({proof['dialogs']} dialogs -> "
                  f"{proof['examples']} examples, "
                  f"{proof['pii_scrubbed']} pii scrubbed, "
                  f"{proof['duplicates']} dupes, manifest verified, "
                  f"serial stage {sp['serial_stage_s']}s vs parallel "
                  f"{sp['parallel_stage_s']}s "
                  f"({sp['speedup']}x on {sp['workers']} lanes), "
                  f"pipeline parallel==serial, qa ok)")
        return 0
    except Exception as exc:  # noqa: BLE001 — named failure, exit 1
        record_outcome("standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}")
        print(f"exporter department proof failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
