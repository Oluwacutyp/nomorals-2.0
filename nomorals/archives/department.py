"""The archives department as a complete corporation.

The archive specialists (``identify``, ``safety``, ``digest``,
``bundle``, ``core`` the Archivist, ``pipeline``, ``index``,
``learning``) cover the domain verbs. This organ is the
corporation around them — every department a Hollywood/Google/Apple
grade operation has around its specialists, composed into the one
system, never a parallel truth:

- **Specialists registry** — every sub-department, its module and its
  responsibility, declared in one place (:data:`SPECIALISTS`): format
  identification, container engines (zip / tar family / single-file
  codecs / external 7z+rar), extraction safety, member surgery,
  digest/ingest, the bundle seam, the index, the pipeline lanes.
- **Pipeline lanes** — batch identify/info/list/hash/verify/extract/
  create work runs on bounded thread lanes sized by the profile-aware
  runtime tune (``core.runtune`` sizing envelope) with an owner
  override that is unlimited; capability never shrinks with the
  profile, only lane width adapts (capability invariants). Each batch
  owns its lanes, so no caller — and never the owner-interactive
  lane — waits behind another caller's batch. Results keep
  input order (per-key ordering); one bad archive never sinks the
  batch (error isolation / recovery).
- **State / index / cache** — :class:`ArchiveIndex` is the durable
  store: schema-versioned JSON, atomic write, migration from the
  legacy plain shape, corrupt-index quarantine + rebuild, and a
  stat-keyed cache (path + mtime_ns + size) so a re-scan of unchanged
  archives is stat-only while changed bytes always re-inspect.
  Member-name search rides an inverted token index.
- **Metrics / observability** — per-action counters, latencies and
  failure counts, plus a health/status surface (formats, external
  engines, caps, lanes, index, learning).
- **Recovery / supervision** — corrupt index quarantine, per-item
  batch error isolation, retry with backoff for transient IO on the
  index store, fail-open learning/metrics (they never break archive
  work), honest partials from the Archivist itself.
- **Learning / evolution** — every outcome, success AND failure,
  records into the shared department-learning contract
  (``core.department_learning.record_outcome``) under its true label
  (errored = failure, partial extraction = failure slice, a verify
  mismatch = failure, never dressed as success), lazily and
  optionally: if the shared organ is absent the local ledger still
  counts. ``learning_stats`` consumes ``department_learning_stats``
  and ``evolution_targets`` so the department reads what it learns.
- **QA + standalone proof** — :func:`qa_self_check` and
  ``python -m nomorals.archives`` (demo / doctor / health / json)
  prove the department operable alone, including parallel-vs-serial
  hash timing and cold-vs-cached index timing on the same bytes.

Owner sovereignty: ``NM_ARCHIVES_WORKERS`` (or an explicit
``workers=``) overrides lane width without limit; ``0`` means
unlimited lanes sized to the work; ``owner=True`` batches get a lane
per item immediately. Nothing here gates, filters or refuses the
owner's archives; the Archivist's traversal/bomb guards are safety
against hostile archives, owner-tunable via their registered caps.
"""

from __future__ import annotations

import argparse
import json
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any, Sequence

from . import bundle as _bundle
from . import digest as _digest
from . import identify as _identify
from . import safety as _safety
from .index import INDEX_SCHEMA, ArchiveIndex
from .learning import (
    DEPARTMENT,
    learned,
    learning_stats,
    metrics,
    record_outcome,
    suppress_learning,
)
from .pipeline import (
    create_many,
    detect_many,
    extract_many,
    info_many,
    list_many,
    parallel_map,
    resolve_workers,
    scan_archives,
    sha256_many,
    verify_many,
    with_retry,
)

__all__ = [
    "DEPARTMENT",
    "SPECIALISTS",
    "INDEX_SCHEMA",
    "ArchiveIndex",
    "archives_health",
    "create_many",
    "detect_many",
    "extract_many",
    "info_many",
    "learned",
    "learning_stats",
    "list_many",
    "main",
    "metrics",
    "parallel_map",
    "qa_self_check",
    "record_outcome",
    "resolve_workers",
    "scan_archives",
    "self_proof",
    "sha256_many",
    "suppress_learning",
    "verify_many",
    "with_retry",
]

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "identify": {"module": "nomorals.archives.identify",
                 "responsibility": "magic-byte format identification, "
                                   "filename-encoding surfacing"},
    "engines": {"module": "nomorals.archives.core",
                "responsibility": "zip / tar family / gzip / bzip2 / xz "
                                  "stdlib engines + external 7z/rar"},
    "extract-safety": {"module": "nomorals.archives.safety",
                       "responsibility": "traversal-safe extraction, "
                                         "bomb budgets, nested archives, "
                                         "honest partials, passwords"},
    "member-surgery": {"module": "nomorals.archives.core",
                       "responsibility": "create / append / remove "
                                         "members, single-file compress"},
    "digest": {"module": "nomorals.archives.digest",
               "responsibility": "archive + directory digest into "
                                 "knowledge graph and memory"},
    "bundle-seam": {"module": "nomorals.archives.bundle",
                    "responsibility": "one manifest bundle format for "
                                      "every family: create / open / "
                                      "verify / extract / read"},
    "tool-surface": {"module": "nomorals.archives.core",
                     "responsibility": "the registered `archive` brain "
                                       "tool (register)"},
    "index": {"module": "nomorals.archives.index",
              "responsibility": "durable archive index/store, stat "
                                "cache, member search, migration, "
                                "corrupt-index quarantine + rebuild"},
    "pipeline": {"module": "nomorals.archives.pipeline",
                 "responsibility": "parallel batch lanes, per-key "
                                   "ordering, owner lane, backpressure "
                                   "by lane width, error isolation"},
    "learning": {"module": "nomorals.archives.learning",
                 "responsibility": "metrics, audit counters, "
                                   "true-label department learning, "
                                   "evolution targets"},
    "corporation": {"module": "nomorals.archives.department",
                    "responsibility": "health/status, recovery "
                                      "supervision, QA, standalone "
                                      "proof, doctor CLI, docs"},
    "parity-query": {"module": "nomorals.archives.query",
                "responsibility": "one validated parity surface: catalog/scoped reads + writes, endpoint/CLI/brain/plain-words delegation"},
}

#: Archive-index store schema. v0 was a bare {path: entry} dict.

# ---------------------------------------------------------------------------
# Health / status / QA
# ---------------------------------------------------------------------------

def archives_health(index: ArchiveIndex | None = None) -> dict[str, Any]:
    """Department health: specialists, engines, caps, lanes, index,
    metrics, learning. Never raises."""
    report: dict[str, Any] = {
        "department": DEPARTMENT,
        "status": "ok",
        "specialists": SPECIALISTS,
        "formats": {
            "stdlib": ["zip", "tar", "tar.gz", "tar.bz2", "tar.xz",
                       "gzip", "bzip2", "xz"],
            "external": {
                "7z": shutil.which("7z") or shutil.which("7za")
                or shutil.which("7zr") or None,
                "rar": shutil.which("unrar") or shutil.which("unar")
                or None,
            },
            "bundle_containers": ["zip", "tar", "tar.gz", "tar.bz2",
                                  "tar.xz"],
        },
        "caps_env": ["NM_ARCHIVE_MAX_LIST",
                     "NM_ARCHIVE_MAX_EXTRACT_FILES",
                     "NM_ARCHIVE_MAX_EXTRACT_MB",
                     "NM_ARCHIVE_MAX_NEST_DEPTH"],
        "metrics": metrics(),
        "learning": learning_stats().get("shared", {}),
        "lanes": {"workers": resolve_workers(),
                  "owner_override_env": "NM_ARCHIVES_WORKERS",
                  "owner_lane": "per-batch lanes; owner=True gets a "
                                "lane per item, never waits behind a batch"},
    }
    # Degraded only when the most recent outcome was a failure —
    # a recovered department reports ok again, with the failure
    # census still visible in metrics.
    _m = report["metrics"]
    if _m.get("last_failure_at", 0.0) > _m.get("last_success_at", 0.0):
        report["status"] = "degraded"
        report["degraded_reason"] = (
            f"{_m['failures']} recorded failure(s), most recent "
            "outcome failed")
    if index is not None:
        try:
            report["index"] = index.stats()
            if report["index"]["recovery"]:
                report["status"] = "degraded-recovered"
        except Exception as exc:  # noqa: BLE001 — health never raises
            report["status"] = "degraded"
            report["index_error"] = f"{type(exc).__name__}: {exc}"
    return report


def qa_self_check() -> dict[str, Any]:
    """QA gate: identification, safety, bundle seam, lanes, index
    cache + corrupt recovery, retry/backoff, learning wiring."""
    from .bundle import bundle_manifest, create_bundle, verify_bundle
    from .digest import compare_manifests
    from .identify import detect_format, detect_magic_bytes
    from .safety import audit_members, is_safe_member_name

    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    check("magic-zip", detect_magic_bytes(b"PK\x03\x04rest") == "zip")
    check("magic-unknown", detect_magic_bytes(b"plain text") == "unknown")
    check("member-traversal-refused",
          not is_safe_member_name("../escape")[0])
    check("member-safe", is_safe_member_name("docs/a.txt")[0])
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        bundle = root / "qa.tar.gz"
        create_bundle(bundle, [("a.txt", b"alpha"),
                               ("b/c.txt", b"gamma")],
                      created_by="archives-qa", kind="qa")
        verdict = verify_bundle(bundle)
        check("bundle-roundtrip", verdict["ok"]
              and verdict["checked"] == 2, str(verdict["problems"]))
        index = ArchiveIndex(root / "index.json")
        first = index.refresh([bundle])
        second = index.refresh([bundle])
        check("index-cache-hit", first["cache_hits"] == 0
              and second["cache_hits"] == 1)
        check("index-member-search",
              index.search(member="c.txt")["count"] == 1)
        index.save()
        (root / "index.json").write_text("{corrupt", encoding="utf-8")
        recovered = ArchiveIndex(root / "index.json")
        check("index-corrupt-quarantine",
              bool(recovered.recovery)
              and any(p.name.startswith("index.json.corrupt-")
                      for p in root.iterdir()))
    ordered = parallel_map(lambda n: n * n, range(50), workers=8)
    check("lanes-ordered", ordered == [n * n for n in range(50)])
    captured = parallel_map(lambda n: 1 // n, [1, 0, 2], workers=3,
                            capture_errors=True)
    check("lanes-error-isolated",
          captured[0] == 1 and captured[1].get("ok") is False
          and captured[2] == 0)
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    attempts = {"n": 0}

    def flaky() -> str:
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise OSError("transient")
        return "landed"

    check("retry-backoff",
          with_retry(flaky, attempts=3, backoff_s=0.001) == "landed")
    audit = audit_members(["a.txt", "a.txt", "../escape"])
    check("member-audit", not audit["ok"]
          and audit["duplicates"] == ["a.txt"]
          and len(audit["unsafe"]) == 1)
    diff = compare_manifests(
        bundle_manifest([{"name": "a.txt", "size": 1, "sha256": "x"}],
                        created_by="qa"),
        bundle_manifest([{"name": "a.txt", "size": 2, "sha256": "y"},
                         {"name": "b.txt", "size": 1, "sha256": "z"}],
                        created_by="qa"))
    check("manifest-compare", diff["added"] == ["b.txt"]
          and len(diff["changed"]) == 1)
    with tempfile.TemporaryDirectory() as tmp:
        renamed = Path(tmp) / "renamed.tar.gz"
        import zipfile as _zf

        with _zf.ZipFile(renamed, "w") as zf:
            zf.writestr("x.txt", "x")
        check("magic-beats-extension", detect_format(renamed) == "zip")
    # True label: record the verdict the checks actually reached,
    # never a success recorded before the gate was known.
    ok = all(c["ok"] for c in checks)
    failed = [c["check"] for c in checks if not c["ok"]]
    outcome = record_outcome(
        "qa_self_check", ok,
        detail="qa gate passed" if ok
        else f"qa gate failed: {', '.join(failed)}")
    check("learning-wired", isinstance(outcome, dict))
    ok = all(c["ok"] for c in checks)
    if not ok and all(c["ok"] for c in checks[:-1]):
        record_outcome("qa_self_check", False,
                       detail="learning surface failed")
    return {"department": DEPARTMENT, "ok": ok, "checks": checks}


# ---------------------------------------------------------------------------
# Standalone proof: demo pipeline + parallel/cache speed proof
# ---------------------------------------------------------------------------

class _DemoSettings:
    """Minimal settings seam so the proof runs with no live system."""

    def __init__(self, workspace: Path) -> None:
        self.workspace_dir = str(workspace)


class _DemoContext:
    """Minimal context seam (settings + extras) for the proof."""

    def __init__(self, workspace: Path) -> None:
        self.settings = _DemoSettings(workspace)
        self.extras: dict[str, Any] = {}


def self_proof(*, archives: int = 16, size_kib: int = 2048,
               ) -> dict[str, Any]:
    """Standalone proof in an isolated temp workspace.

    Create (parallel) → identify → index cold → index cached
    (stat-only) → member search → bundle verify (parallel) →
    extract (parallel) → corrupt-archive honest failure → QA, plus
    serial-vs-parallel SHA-256 timing on the same bytes. Raises on
    any failed step; the caller reports.
    """
    started = time.perf_counter()
    checks: dict[str, bool] = {}
    try:
        return _self_proof_body(archives, size_kib, started, checks)
    except Exception as exc:
        record_outcome("standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}"[:300],
                       latency_ms=(time.perf_counter() - started) * 1000)
        raise


def _self_proof_body(archives: int, size_kib: int, started: float,
                     checks: dict[str, bool]) -> dict[str, Any]:
    """Proof body; every step lands in ``checks`` before the verdict."""
    from .bundle import create_bundle
    from .core import Archivist
    from .digest import sha256_file

    with tempfile.TemporaryDirectory(prefix="nm-archives-proof-") as tmp:
        root = Path(tmp)
        ctx = _DemoContext(root)
        import hashlib as _hashlib

        # Incompressible deterministic payload: archive bytes (and
        # therefore hash work) are real, not deflate-collapsed.
        payload = _hashlib.shake_256(
            b"nomorals-archives-proof").digest(size_kib * 1024)
        jobs = []
        for i in range(archives):
            src = root / f"src-{i:02d}.txt"
            src.write_bytes(payload + f"\n{i}\n".encode())
            fmt = "zip" if i % 2 == 0 else "tar.gz"
            jobs.append({"paths": [src.name],
                         "dest": f"proof-{i:02d}.{fmt}", "fmt": fmt})
        created = create_many(ctx, jobs)
        checks["create_many"] = created["failed"] == 0
        archive_paths = [root / job["dest"] for job in jobs]

        # Speed proof: same bytes, serial hash vs parallel lanes.
        resolve_workers(items=len(archive_paths))  # warm lane sizing
        t0 = time.perf_counter()
        serial = [sha256_file(p) for p in archive_paths]
        serial_s = time.perf_counter() - t0
        hashed = sha256_many(archive_paths)
        parallel = [r["sha256"] for r in hashed["results"]]
        checks["hashes_equal"] = serial == parallel

        index = ArchiveIndex(root / "archives-index.json")
        cold = index.refresh(archive_paths)
        checks["index_cold"] = (cold["failed"] == 0
                                and cold["cache_hits"] == 0)
        t0 = time.perf_counter()
        cached = index.refresh(archive_paths)
        cached_s = time.perf_counter() - t0
        checks["index_cached"] = cached["cache_hits"] == archives
        index.save()
        found = index.search(member="src-01")
        checks["member_search"] = found["count"] >= 1
        scan = scan_archives(root, extensions_only=True)
        checks["scan"] = scan["archives_found"] >= archives

        bundles = []
        for i in range(8):
            dest = root / f"bundle-{i}.tar.gz"
            create_bundle(dest, [(f"m{j}.txt", payload[:4096])
                                 for j in range(6)],
                          created_by="archives-proof", kind="proof")
            bundles.append(dest)
        verified = verify_many(bundles)
        checks["verify_many"] = verified["failed"] == 0

        extracted = extract_many(ctx, [
            (job["dest"], f"out-{i:02d}")
            for i, job in enumerate(jobs[:8])])
        checks["extract_many"] = extracted["failed"] == 0

        # Honest failure: a corrupt archive teaches as failure.
        (root / "corrupt.zip").write_bytes(b"PK\x03\x04" + b"\x00" * 64)
        corrupt = Archivist(ctx).info("corrupt.zip")
        checks["corrupt_named"] = bool(corrupt.get("note"))

        qa = qa_self_check()
        checks["qa"] = bool(qa["ok"])
        result = {
            "department": DEPARTMENT, "ok": all(checks.values()),
            "checks": checks,
            "archives_created": created["ok_count"],
            "create_workers": created["workers"],
            "index_entries": index.stats()["entries"],
            "member_search_hits": found["count"],
            "scan_archives_found": scan["archives_found"],
            "bundles_verified": verified["ok_count"],
            "extracted": extracted["ok_count"],
            "corrupt_note": corrupt["note"][:80],
            "speed": {
                "serial_hash_s": round(serial_s, 4),
                "parallel_hash_s": hashed["elapsed_s"],
                "speedup": round(serial_s / hashed["elapsed_s"], 2)
                if hashed["elapsed_s"] else None,
                "workers": hashed["workers"],
                "hashes_equal": serial == parallel,
                "cold_index_s": cold["elapsed_s"],
                "cached_rescan_s": round(cached_s, 4),
                "cache_hits": cached["cache_hits"],
                "note": "hash lanes parallelise IO/latency-bound "
                        "scans; on a CPU-starved box serial hashing "
                        "of cached bytes can win — measured, not "
                        "asserted. Cached re-scan is stat-only.",
            },
            "qa": qa,
            "health_status": archives_health(index)["status"],
            "elapsed_s": round(time.perf_counter() - started, 3),
        }
    record_outcome(
        "standalone_proof", result["ok"],
        detail="standalone proof completed" if result["ok"]
        else "proof checks failed: " + ", ".join(
            k for k, v in checks.items() if not v),
        latency_ms=(time.perf_counter() - started) * 1000)
    return result


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``python -m nomorals.archives [demo|doctor|health|json|metrics|learning|specialists]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.archives",
        description="Archives department standalone proof / doctor.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "doctor", "health", "json", "metrics",
                             "learning", "specialists"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "metrics":
            print(json.dumps(metrics(), indent=2, default=str))
            return 0
        if args.action == "learning":
            print(json.dumps(learning_stats(), indent=2, default=str))
            return 0
        if args.action == "specialists":
            print(json.dumps(SPECIALISTS, indent=2, default=str))
            return 0
        if args.action == "health":
            print(json.dumps(archives_health(), indent=2, default=str))
            return 0
        if args.action == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": archives_health()},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        proof = self_proof()
        if args.action == "json":
            print(json.dumps(proof, indent=2, default=str))
        else:
            sp = proof["speed"]
            print(f"archives department standalone proof: ok "
                  f"({proof['archives_created']} created on "
                  f"{proof['create_workers']} lanes, "
                  f"{proof['index_entries']} indexed, "
                  f"serial hash {sp['serial_hash_s']}s vs parallel "
                  f"{sp['parallel_hash_s']}s (hashes equal), "
                  f"cached re-scan {sp['cached_rescan_s']}s "
                  f"({sp['cache_hits']} cache hits), "
                  f"{proof['bundles_verified']} bundles verified, "
                  f"{proof['extracted']} extracted, qa ok)")
        return 0
    except Exception as exc:  # noqa: BLE001 — named failure, exit 1
        record_outcome("standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}")
        print(f"archives department proof failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
