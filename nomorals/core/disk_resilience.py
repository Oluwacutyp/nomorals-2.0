"""Disk-space resilience department (wave 62).

The live failure this department exists for: on the owner's RDP
(``C:\\devon``) a plain ``git pull`` died OUT OF DISK SPACE mid-write
— ``tmp_pack`` could not be written, 19 files could not be checked
out.  The tree was left partial and nothing had warned anyone: the
existing preflight (``core.diskspace`` + ``UpdateManager``) measured
only the pre-update snapshot (database + blob store, doubled for
headroom) and never counted the git side at all — the incoming pack
and the checkout churn, which on this repo are the BIG terms
(measured 2026-12-24: tracked tree ~385 MB, ``.git`` pack ~742 MB,
history dominated by repeated ``bridge/bin/whatsapp-bridge*``
binaries).  A disk can pass the old preflight and still die in the
pull.  That class — discover the full disk by failing into it,
mid-transaction — is what every leg here closes:

* :func:`preflight` / :func:`update_need_estimate` — BEFORE any
  partial write, estimate the whole need (snapshot + incoming pack
  + checkout churn + headroom) and refuse honestly with the exact
  shortfall, the largest OWN consumers, and a safe-cleanup offer.
  Wired into ``UpdateManager._preflight_disk`` and into
  self-provision (``core.provision.ensure_resource`` /
  ``ensure_package``).
* :func:`own_consumers` / :func:`cleanup_plan` /
  :func:`execute_cleanup` — housekeeping finds the largest things
  DEVON ITSELF wrote (caches, logs, tmp, ``__pycache__``, stale
  ``tmp_pack_*``, artifacts, media caches, snapshots) under
  ``NM_HOME`` and the repo, classifies each safe-to-rotate or
  protected, and rotates only the safe class under profile-aware
  quotas (tiny / standard / large).  NEVER data, state,
  credentials, sessions, config, databases, owner files, or git
  objects.  Dry-run list first; execution is exactly-once per plan
  (a ledger under ``NM_HOME`` records the plan id — replaying the
  same plan deletes nothing twice).
* :func:`diagnose_partial_update` / :func:`recovery_plan` — after a
  partial pull: detect leftover ``tmp_pack_*``, index locks,
  merge state, dirty-checkout counts, run ``git fsck`` /
  ``git status`` diagnosis (injectable runner), and produce a safe
  resume route — stale-tmp_pack removal + re-pull, tree restore, or
  a shallow/sparse re-clone into a SIBLING directory with a state
  carry-over plan.  State is never deleted; the old tree stays
  until the owner says otherwise.
* :class:`LowDiskWatcher` — owner alert BEFORE full: warn/critical
  thresholds with a hysteresis recovery band, exactly once per
  crossing per level (escalation fires, flapping does not spam).
  The housekeeping beat drives it; the journal row is the owner's
  alert surface (``/pair journal disk_low``).
* :func:`sparse_clone_plan` / :func:`sparse_update_need` — the
  small-host route: depth-1, blob-filtered, sparse checkout that
  excludes dev material (``docs/``, ``tests/``, ``examples/``,
  ``evidence/``, root mining notes, videos) while keeping the full
  runtime identical.  Capability is NOT designed down — every
  runtime module, bridge binary and font is present; only
  development material becomes an optional later fetch
  (``git sparse-checkout add docs tests`` / ``git fetch --unshallow``).

Profile-aware sizing, capability identical: quotas and reserves
scale with the host class (tiny = termux/mobile/embedded or a small
volume; standard = pc/vps; large = workstation / a big volume), but
no profile loses a feature — a tiny host rotates its caches sooner
and updates sparse; it runs the same Devon.

Owner sovereignty: ``NM_DISK_RESILIENCE=off`` disables automatic
rotation (preflight and diagnosis still report — measuring never
harms); ``=dry-run`` makes the housekeeping leg list-only.  Cleanup
only ever touches Devon's own classified-safe files; anything
unclassified is treated as the owner's and is never deleted.

Stdlib only, bounded walks everywhere (the wave-49 lesson: measuring
must never BE the outage).  Standalone: ``python -m
nomorals.core.disk_resilience [home] [repo]`` prints the verdict.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import diskspace

__all__ = [
    "SPARSE_EXCLUDES",
    "SPARSE_INCLUDES",
    "CleanupPlan",
    "LowDiskWatcher",
    "Quota",
    "cleanup_plan",
    "diagnose_partial_update",
    "execute_cleanup",
    "git_footprint",
    "main",
    "own_consumers",
    "preflight",
    "quota_for",
    "resolve_repo_dir",
    "recovery_plan",
    "resilience_mode",
    "rotate_own",
    "sparse_clone_plan",
    "sparse_update_need",
    "update_need_estimate",
]

_MB = 1024 * 1024
_GB = 1024 * _MB

#: Dev material a sparse (small-host) checkout leaves unfetched.
#: Everything NOT listed here — the whole runtime — is present, so
#: capability is identical; these return on demand with
#: ``git sparse-checkout add <path>``.
SPARSE_EXCLUDES: tuple[str, ...] = (
    "docs", "tests", "examples", "evidence", "training",
)
#: Sparse-checkout patterns (non-cone): root files + every runtime
#: tree, minus the excludes above and videos. (Root mining
#: notes no longer exist; see docs/MINING_INDEX.md.)
SPARSE_INCLUDES: tuple[str, ...] = (
    "/*",
    "!/docs/", "!/tests/", "!/examples/", "!/evidence/",
    "!/training/",
    "!/**/*.mp4", "!/**/*.mov", "!/**/*.webm",
)


def resilience_mode(env: dict[str, str] | None = None) -> str:
    """``enforce`` (default) | ``dry-run`` | ``off`` — the owner's
    switch for AUTOMATIC rotation.  Preflight/diagnosis are
    read-only and run in every mode."""
    environ = os.environ if env is None else env
    raw = (environ.get("NM_DISK_RESILIENCE") or "").strip().lower()
    if raw in ("off", "0", "no", "disabled"):
        return "off"
    if raw in ("dry-run", "dry_run", "dryrun", "report"):
        return "dry-run"
    return "enforce"


# ── profile-aware quotas (sizing adapts, capability identical) ───

@dataclass(frozen=True)
class Quota:
    """Rotation caps for Devon's own writers, per host class."""

    profile: str            # tiny | standard | large
    cache_bytes: int        # caches + media caches + pycache
    log_bytes: int          # rotated/old logs
    tmp_bytes: int          # tmp/temp + stale tmp_pack
    artifact_bytes: int     # generated artifacts/exports scratch
    reserve_bytes: int      # free-space floor provision/update keep
    grace_seconds: float    # never rotate anything younger (in-flight)

    def cap_for(self, kind: str) -> int:
        return {
            "cache": self.cache_bytes,
            "media_cache": self.cache_bytes,
            "pycache": self.cache_bytes,
            "log": self.log_bytes,
            "tmp": self.tmp_bytes,
            "tmp_pack": self.tmp_bytes,
            "artifact": self.artifact_bytes,
        }.get(kind, 0)  # 0 = no auto-rotation (snapshots, other)

    def to_dict(self) -> dict[str, Any]:
        return {"profile": self.profile,
                "cache_bytes": self.cache_bytes,
                "log_bytes": self.log_bytes,
                "tmp_bytes": self.tmp_bytes,
                "artifact_bytes": self.artifact_bytes,
                "reserve_bytes": self.reserve_bytes,
                "grace_seconds": self.grace_seconds}


_QUOTAS: dict[str, Quota] = {
    # Phone / Pi / small VPS volume: rotate early, keep a real
    # reserve so one update always fits; same features, sooner
    # rotation + sparse updates.
    "tiny": Quota("tiny", cache_bytes=256 * _MB, log_bytes=64 * _MB,
                  tmp_bytes=128 * _MB, artifact_bytes=256 * _MB,
                  reserve_bytes=512 * _MB, grace_seconds=3600.0),
    "standard": Quota("standard", cache_bytes=2 * _GB,
                      log_bytes=256 * _MB, tmp_bytes=512 * _MB,
                      artifact_bytes=2 * _GB,
                      reserve_bytes=1 * _GB, grace_seconds=3600.0),
    "large": Quota("large", cache_bytes=16 * _GB, log_bytes=1 * _GB,
                   tmp_bytes=4 * _GB, artifact_bytes=16 * _GB,
                   reserve_bytes=2 * _GB, grace_seconds=86400.0),
}

_KIND_TO_PROFILE = {
    "termux": "tiny", "mobile": "tiny", "embedded": "tiny",
    "pc": "standard", "vps": "standard",
    "workstation": "large",
}


def quota_for(profile_kind: str = "", *,
              total_bytes: int | None = None,
              env: dict[str, str] | None = None) -> Quota:
    """The quota for this host.  ``NM_DISK_PROFILE=tiny|standard|
    large`` pins it (owner sovereignty); else the environment
    profile kind maps across, and a small VOLUME demotes any kind
    to tiny (a workstation with a 16 GB system drive is a tiny
    disk host whatever its CPU says), a huge volume promotes
    standard to large.  Capability never changes — only caps."""
    environ = os.environ if env is None else env
    pin = (environ.get("NM_DISK_PROFILE") or "").strip().lower()
    if pin in _QUOTAS:
        return _QUOTAS[pin]
    name = _KIND_TO_PROFILE.get((profile_kind or "").strip().lower(),
                                "standard")
    if total_bytes:
        if total_bytes < 32 * _GB:
            name = "tiny"
        elif total_bytes >= 1024 * _GB and name == "standard":
            name = "large"
    return _QUOTAS[name]


def resolve_repo_dir(explicit: str | os.PathLike[str] | None = None,
                     env: dict[str, str] | None = None) -> Path | None:
    """Where the code tree is: explicit, ``$NM_REPO_DIR``, the
    cwd when it is a checkout, else this package's parent tree.
    None when no ``.git`` is found (package install) — callers
    then owe no git term and say so."""
    environ = os.environ if env is None else env
    candidates = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    if (environ.get("NM_REPO_DIR") or "").strip():
        candidates.append(
            Path(environ["NM_REPO_DIR"]).expanduser())
    candidates.append(Path.cwd())
    candidates.append(Path(__file__).resolve().parents[2])
    for cand in candidates:
        try:
            if (cand / ".git").exists():
                return cand
        except OSError:
            continue
    return None


def _volume_total(path: Path) -> int:
    try:
        return int(shutil.disk_usage(
            diskspace._existing_anchor(path)).total)
    except OSError:
        return 0


# ── git footprint + update need estimate ─────────────────────────

def _bounded_walk(root: Path, *, max_entries: int = 250_000,
                  time_budget_s: float = 20.0,
                  skip_top: frozenset[str] = frozenset(),
                  ) -> tuple[dict[str, int], list[tuple[float, int, Path, str]], bool]:
    """One bounded scandir pass.  Returns (per-top-area bytes,
    files as (mtime, size, path, rel), partial).  Symlinked dirs
    are never descended (the diskspace semantics)."""
    areas: dict[str, int] = {}
    files: list[tuple[float, int, Path, str]] = []
    if not root.is_dir():
        return areas, files, False
    budget = diskspace._WalkBudget(max_entries, time_budget_s)
    stack: list[tuple[str, tuple[str, ...]]] = [(str(root), ())]
    while stack and not budget.partial:
        current, rel = stack.pop()
        try:
            entries = os.scandir(current)
        except OSError:
            continue
        for entry in entries:
            if not budget.tick():
                break
            child_rel = rel + (entry.name,)
            if len(child_rel) == 1 and entry.name in skip_top:
                continue
            try:
                if entry.is_dir(follow_symlinks=False):
                    stack.append((entry.path, child_rel))
                    continue
                if entry.is_symlink() and entry.is_dir(
                        follow_symlinks=True):
                    continue
                st = entry.stat(follow_symlinks=True)
            except OSError:
                continue
            size = int(st.st_size)
            top = child_rel[0] if len(child_rel) > 1 else "(root files)"
            areas[top] = areas.get(top, 0) + size
            files.append((float(st.st_mtime), size, Path(entry.path),
                          "/".join(child_rel)))
    return areas, files, budget.partial


def git_footprint(repo_dir: str | os.PathLike[str], *,
                  max_entries: int = 250_000,
                  time_budget_s: float = 20.0) -> dict[str, Any]:
    """What the git side of an update can weigh, measured from the
    repo itself (bounded): pack bytes, loose-object bytes, stale
    ``tmp_pack_*`` leftovers, working-tree (checkout) bytes and its
    per-area split.  A non-repo measures zero — scripted seams and
    package installs owe no git term."""
    repo = Path(repo_dir)
    git_dir = repo / ".git"
    out: dict[str, Any] = {
        "is_repo": git_dir.exists(), "pack_bytes": 0, "pack_count": 0,
        "loose_bytes": 0, "tmp_pack_files": [], "tmp_pack_bytes": 0,
        "checkout_bytes": 0, "checkout_areas": {}, "partial": False,
        "sparse_checkout_bytes": 0,
    }
    if not git_dir.is_dir():
        return out
    pack_dir = git_dir / "objects" / "pack"
    if pack_dir.is_dir():
        try:
            for entry in os.scandir(pack_dir):
                try:
                    size = int(entry.stat().st_size)
                except OSError:
                    continue
                if entry.name.startswith("tmp_pack"):
                    out["tmp_pack_files"].append(
                        {"path": entry.path, "bytes": size})
                    out["tmp_pack_bytes"] += size
                elif entry.name.endswith((".pack", ".idx")):
                    out["pack_bytes"] += size
                    if entry.name.endswith(".pack"):
                        out["pack_count"] += 1
        except OSError:
            pass
    areas, _files, partial = _bounded_walk(
        repo, max_entries=max_entries, time_budget_s=time_budget_s,
        skip_top=frozenset({".git"}))
    out["checkout_areas"] = dict(sorted(
        areas.items(), key=lambda kv: -kv[1]))
    out["checkout_bytes"] = int(sum(areas.values()))
    out["partial"] = bool(partial)
    sparse = out["checkout_bytes"] - sum(
        int(areas.get(name, 0)) for name in SPARSE_EXCLUDES)
    out["sparse_checkout_bytes"] = max(0, sparse)
    return out


def update_need_estimate(*, snapshot_bytes: int,
                         repo_dir: str | os.PathLike[str] | None = None,
                         sparse: bool = False,
                         footprint: dict[str, Any] | None = None,
                         ) -> dict[str, Any]:
    """The WHOLE need of one update, component by component.

    * ``snapshot`` — the pre-update snapshot (db + WAL + blobs);
    * ``pack`` — the incoming pack git writes to ``tmp_pack_*``
      before renaming.  Its exact size is unknowable before the
      fetch (that is precisely how the RDP pull died), so it is
      estimated at the size of the tree it must deliver, capped by
      the pack store already held: a delta pack larger than the
      whole checkout it produces is the pathological case, and
      history bloat (repeated bridge binaries) makes the held pack
      the honest ceiling.  ``min(checkout, pack_store)``.
    * ``checkout`` — files rewritten in place; git writes the new
      content before replacing, so a full-tree rewrite transiently
      needs the tree again.  Estimated at the checkout size (the
      sparse checkout size on the sparse route).
    * ``headroom`` — an equal-to-snapshot margin (the established
      diskspace rule), covering WAL growth, index rewrite and
      migration churn.

    The old need was ``2 x snapshot`` — the pack and checkout terms
    were missing entirely, which is the root cause this closes."""
    fp = footprint
    if fp is None and repo_dir is not None:
        fp = git_footprint(repo_dir)
    fp = fp or {}
    checkout = int(fp.get("sparse_checkout_bytes" if sparse
                          else "checkout_bytes") or 0)
    pack_store = int(fp.get("pack_bytes") or 0)
    pack = min(checkout, pack_store) if (checkout and pack_store) \
        else 0
    snap = max(0, int(snapshot_bytes))
    components = {
        "snapshot_bytes": snap,
        "pack_bytes": int(pack),
        "checkout_bytes": int(checkout),
        "headroom_bytes": snap,
    }
    return {**components,
            "need_bytes": int(sum(components.values())),
            "sparse": bool(sparse),
            "footprint_partial": bool(fp.get("partial"))}


def sparse_update_need(*, snapshot_bytes: int,
                       repo_dir: str | os.PathLike[str] | None = None,
                       footprint: dict[str, Any] | None = None,
                       ) -> dict[str, Any]:
    """The same update on the sparse route — the number a refused
    preflight offers a small host instead of a dead end."""
    return update_need_estimate(snapshot_bytes=snapshot_bytes,
                                repo_dir=repo_dir, sparse=True,
                                footprint=footprint)


# ── own consumers: classify, never touch the owner's ─────────────

#: Path fragments that are ALWAYS protected, wherever they appear:
#: state, data, credentials, sessions, config, databases, vault.
_PROTECTED_PARTS = frozenset({
    "data", "state", "credentials", "credential", "secrets",
    "secret", "sessions", "session", "vault", "config",
    "whatsapp_sessions", "telegram_sessions", "accounts",
    "snapshots",  # listed as a consumer; retention owns deletion
})
_PROTECTED_SUFFIXES = (".db", ".db-wal", ".db-shm", ".sqlite",
                       ".sqlite3", ".toml", ".env", ".key", ".pem")
_PROTECTED_NAMES = frozenset({
    ".env", "config.toml", "credentials.json", "token.json",
})


def _classify(rel_parts: tuple[str, ...], name: str) -> str:
    """Kind for one file under home/repo, or ``protected`` /
    ``other`` (unclassified = the owner's, never rotated)."""
    lower = [p.lower() for p in rel_parts]
    lname = name.lower()
    if lname in _PROTECTED_NAMES or lname.endswith(
            _PROTECTED_SUFFIXES):
        return "protected"
    if any(p in _PROTECTED_PARTS for p in lower[:-1]):
        # …except the media download caches that live beside the
        # sessions they belong to (wa-<n>-media): the established
        # media-cache discipline owns those, and the vault-copy
        # rule means nothing irreplaceable lives there.
        if any(p.endswith("-media") for p in lower[:-1]):
            return "media_cache"
        return "protected"
    if name.startswith("tmp_pack"):
        return "tmp_pack"
    if "__pycache__" in lower[:-1] or lname.endswith((".pyc", ".pyo")):
        return "pycache"
    if any(p in ("cache", ".cache", "caches") or p.endswith("-media")
           or p.endswith("_cache") for p in lower[:-1]):
        return "media_cache" if any(
            p.endswith("-media") for p in lower[:-1]) else "cache"
    if any(p in ("tmp", "temp", ".tmp") for p in lower[:-1]) \
            or lname.endswith((".tmp", ".part")):
        return "tmp"
    if any(p in ("logs", "log") for p in lower[:-1]) \
            or lname.endswith((".log", ".log.1", ".log.gz")):
        return "log"
    if any(p in ("artifacts", "artifact", "generated", "scratch")
           for p in lower[:-1]):
        return "artifact"
    return "other"


def own_consumers(home: str | os.PathLike[str],
                  repo_dir: str | os.PathLike[str] | None = None, *,
                  max_entries: int = 250_000,
                  time_budget_s: float = 20.0,
                  ) -> dict[str, Any]:
    """The largest things Devon itself wrote, classified.

    One bounded pass over ``NM_HOME`` and (when given, and not
    already inside home) the repo.  Returns per-kind totals, the
    largest individual consumers, and the file ledger cleanup
    planning needs.  Protected/other bytes are reported (the owner
    sees the whole picture) but are never cleanup candidates."""
    roots: list[tuple[str, Path]] = [("home", Path(home))]
    if repo_dir is not None:
        repo = Path(repo_dir)
        try:
            inside = repo.resolve().is_relative_to(
                Path(home).resolve())
        except (OSError, ValueError, AttributeError):
            inside = False
        if not inside:
            roots.append(("repo", repo))
    kinds: dict[str, dict[str, int]] = {}
    files: list[dict[str, Any]] = []
    partial = False
    for label, root in roots:
        _areas, found, part = _bounded_walk(
            root, max_entries=max_entries,
            time_budget_s=time_budget_s,
            skip_top=frozenset({".git"}) if label == "repo"
            else frozenset())
        partial = partial or part
        for mtime, size, path, rel in found:
            kind = _classify(tuple(rel.split("/")), path.name)
            bucket = kinds.setdefault(
                kind, {"bytes": 0, "files": 0})
            bucket["bytes"] += size
            bucket["files"] += 1
            files.append({"path": str(path), "rel": rel,
                          "root": label, "kind": kind,
                          "bytes": size, "mtime": mtime})
        if label == "repo":
            # Stale tmp_pack leftovers live inside .git — the one
            # git-internal thing that is Devon's to clear (a dead
            # fetch's temp; git itself never reuses it).
            fp = git_footprint(root, max_entries=1, time_budget_s=1.0)
            for item in fp["tmp_pack_files"]:
                p = Path(item["path"])
                try:
                    mtime = p.stat().st_mtime
                except OSError:
                    mtime = 0.0
                bucket = kinds.setdefault(
                    "tmp_pack", {"bytes": 0, "files": 0})
                bucket["bytes"] += int(item["bytes"])
                bucket["files"] += 1
                files.append({"path": item["path"],
                              "rel": f".git/objects/pack/{p.name}",
                              "root": label, "kind": "tmp_pack",
                              "bytes": int(item["bytes"]),
                              "mtime": float(mtime)})
    files.sort(key=lambda f: -int(f["bytes"]))
    return {
        "kinds": dict(sorted(kinds.items(),
                             key=lambda kv: -kv[1]["bytes"])),
        "largest": files[:20],
        "files": files,
        "partial": partial,
        "total_bytes": int(sum(int(f["bytes"]) for f in files)),
    }


@dataclass
class CleanupPlan:
    """A dry-run-first, exactly-once cleanup: the list IS the
    offer; executing the same plan twice deletes nothing twice."""

    plan_id: str
    entries: list[dict[str, Any]] = field(default_factory=list)
    bytes_total: int = 0
    reason: str = ""
    quota_profile: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"plan_id": self.plan_id, "entries": self.entries,
                "bytes_total": self.bytes_total,
                "reason": self.reason,
                "quota_profile": self.quota_profile,
                "files": len(self.entries)}


def cleanup_plan(consumers: dict[str, Any], quota: Quota, *,
                 target_free_bytes: int = 0,
                 now: float | None = None) -> CleanupPlan:
    """Plan rotation: per kind, oldest safe files beyond the quota
    cap — plus, when ``target_free_bytes`` asks for more (a refused
    preflight's shortfall), further oldest safe files until the
    target is met.  Grace-young files are spared unless the target
    cannot be met without them (the cap is hard, grace is order —
    the evict_cache_dir rule).  Protected/other/snapshot files are
    never entries, whatever the target."""
    stamp = time.time() if now is None else float(now)
    by_kind: dict[str, list[dict[str, Any]]] = {}
    for f in consumers.get("files") or []:
        if quota.cap_for(str(f.get("kind"))) > 0:
            by_kind.setdefault(str(f["kind"]), []).append(f)
    # cache/media_cache/pycache share one cap pool.
    pools: dict[str, list[dict[str, Any]]] = {}
    for kind, rows in by_kind.items():
        pool = "cache" if kind in ("cache", "media_cache",
                                   "pycache") else kind
        pools.setdefault(pool, []).extend(rows)
    chosen: dict[str, dict[str, Any]] = {}
    for pool, rows in pools.items():
        cap = quota.cap_for(pool)
        total = sum(int(r["bytes"]) for r in rows)
        if total <= cap:
            continue
        ordered = sorted(
            rows, key=lambda r: (stamp - float(r["mtime"])
                                 < quota.grace_seconds,
                                 float(r["mtime"])))
        for row in ordered:
            if total <= cap:
                break
            chosen[str(row["path"])] = row
            total -= int(row["bytes"])
    planned = sum(int(r["bytes"]) for r in chosen.values())
    if target_free_bytes > planned:
        rest = [r for rows in pools.values() for r in rows
                if str(r["path"]) not in chosen]
        rest.sort(key=lambda r: (stamp - float(r["mtime"])
                                 < quota.grace_seconds,
                                 float(r["mtime"])))
        for row in rest:
            if planned >= target_free_bytes:
                break
            chosen[str(row["path"])] = row
            planned += int(row["bytes"])
    entries = sorted(chosen.values(),
                     key=lambda r: float(r["mtime"]))
    digest = hashlib.sha256(json.dumps(
        [[e["path"], int(e["bytes"]), float(e["mtime"])]
         for e in entries], sort_keys=True).encode()).hexdigest()[:16]
    return CleanupPlan(
        plan_id=f"disk-cleanup-{digest}",
        entries=[{"path": e["path"], "kind": e["kind"],
                  "bytes": int(e["bytes"]),
                  "mtime": float(e["mtime"])} for e in entries],
        bytes_total=int(planned),
        reason=(f"rotate own cache/log/tmp/artifacts to the "
                f"{quota.profile} quota"
                + (f" and free {diskspace.human_bytes(target_free_bytes)}"
                   if target_free_bytes else "")),
        quota_profile=quota.profile)


_LEDGER_NAME = ".disk_resilience_ledger.jsonl"


def execute_cleanup(plan: CleanupPlan, home: str | os.PathLike[str], *,
                    dry_run: bool = True) -> dict[str, Any]:
    """Execute (or dry-run) a cleanup plan, exactly once.

    Dry-run (the default everywhere a human is offered the list)
    deletes nothing and reports what WOULD go.  A real run records
    the plan id in ``<home>/.disk_resilience_ledger.jsonl`` BEFORE
    deleting; replaying the same plan returns ``already_done`` and
    touches nothing — a retried housekeeping beat or a double-tapped
    confirm can never double-delete.  Each entry is re-classified
    at deletion time (defense in depth: a plan built from a stale
    scan cannot delete a path that has since become protected)."""
    result: dict[str, Any] = {
        "plan_id": plan.plan_id, "dry_run": bool(dry_run),
        "files_deleted": 0, "bytes_freed": 0, "errors": 0,
        "already_done": False,
        "would_delete": len(plan.entries),
        "would_free_bytes": int(plan.bytes_total)}
    if dry_run or not plan.entries:
        return result
    ledger = Path(home) / _LEDGER_NAME
    try:
        if ledger.is_file() and plan.plan_id in ledger.read_text(
                encoding="utf-8", errors="replace"):
            result["already_done"] = True
            return result
        ledger.parent.mkdir(parents=True, exist_ok=True)
        with open(ledger, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(
                {"plan_id": plan.plan_id, "ts": time.time(),
                 "files": len(plan.entries),
                 "bytes": int(plan.bytes_total)}) + "\n")
    except OSError:
        result["errors"] += 1
        return result  # no ledger, no delete: exactly-once first
    for entry in plan.entries:
        path = Path(str(entry["path"]))
        # Re-classify from the path tail: protected shapes refuse.
        tail = tuple(path.parts[-4:])
        if _classify(tail, path.name) in ("protected", "other"):
            result["errors"] += 1
            continue
        try:
            size = path.stat().st_size
            path.unlink()
        except FileNotFoundError:
            continue  # already gone: the goal state, not an error
        except OSError:
            result["errors"] += 1
            continue
        result["files_deleted"] += 1
        result["bytes_freed"] += int(size)
    return result


def rotate_own(home: str | os.PathLike[str],
               repo_dir: str | os.PathLike[str] | None = None, *,
               quota: Quota | None = None,
               profile_kind: str = "",
               target_free_bytes: int = 0,
               dry_run: bool | None = None,
               now: float | None = None,
               max_entries: int = 250_000,
               time_budget_s: float = 20.0) -> dict[str, Any]:
    """One housekeeping rotation cycle: scan own consumers, plan
    against the quota, execute per the owner's mode
    (``NM_DISK_RESILIENCE``; explicit ``dry_run`` wins)."""
    mode = resilience_mode()
    if dry_run is None:
        dry_run = mode != "enforce"
    if quota is None:
        quota = quota_for(profile_kind,
                          total_bytes=_volume_total(Path(home)))
    consumers = own_consumers(home, repo_dir,
                              max_entries=max_entries,
                              time_budget_s=time_budget_s)
    plan = cleanup_plan(consumers, quota,
                        target_free_bytes=target_free_bytes, now=now)
    outcome = execute_cleanup(plan, home, dry_run=dry_run)
    return {"mode": mode, "quota": quota.to_dict(),
            "kinds": consumers["kinds"],
            "largest": consumers["largest"][:5],
            "partial": consumers["partial"],
            "plan": plan.to_dict(), "outcome": outcome}


# ── preflight: refuse BEFORE the partial write ───────────────────

def preflight(operation: str, target: str | os.PathLike[str], *,
              need_bytes: int,
              components: dict[str, Any] | None = None,
              home: str | os.PathLike[str] | None = None,
              repo_dir: str | os.PathLike[str] | None = None,
              free_fn: Callable[[Any], int] | None = None,
              ) -> dict[str, Any]:
    """The generic gate every writer rides: measure free space on
    the TARGET volume, compare with the estimated need, and on
    shortage return the exact shortfall + largest own consumers +
    a safe-cleanup offer (dry-run plan) — before a single byte of
    the operation is written.  A measurement failure is reported
    as such and does not fabricate a refusal."""
    measure = free_fn or diskspace.free_bytes
    try:
        free = int(measure(target))
    except Exception as exc:  # noqa: BLE001 - measure, don't brick
        return {"ok": True, "operation": operation,
                "measured": False, "need_bytes": int(need_bytes),
                "detail": (f"could not measure free disk space "
                           f"({type(exc).__name__}: {exc})")}
    shortfall = max(0, int(need_bytes) - free)
    verdict: dict[str, Any] = {
        "ok": shortfall == 0, "operation": operation,
        "measured": True, "free_bytes": free,
        "need_bytes": int(need_bytes), "shortfall_bytes": shortfall,
        "components": components or {},
    }
    if shortfall:
        offer: dict[str, Any] = {}
        largest: list[dict[str, Any]] = []
        if home is not None:
            try:
                quota = quota_for(
                    total_bytes=_volume_total(Path(home)))
                consumers = own_consumers(home, repo_dir)
                plan = cleanup_plan(consumers, quota,
                                    target_free_bytes=shortfall)
                largest = consumers["largest"][:5]
                offer = {"plan_id": plan.plan_id,
                         "files": len(plan.entries),
                         "bytes": int(plan.bytes_total),
                         "covers_shortfall":
                             plan.bytes_total >= shortfall,
                         "command": "/storage disk cleanup run yes"}
            except Exception:  # noqa: BLE001 - offer is best-effort
                offer = {}
        verdict["largest_own_consumers"] = largest
        verdict["cleanup_offer"] = offer
        verdict["detail"] = (
            f"not enough free disk for {operation} — free "
            f"{diskspace.human_bytes(free)}, needs ~"
            f"{diskspace.human_bytes(int(need_bytes))}, short by "
            f"{diskspace.human_bytes(shortfall)}. Nothing was "
            f"written.")
        if largest:
            verdict["detail"] += " Largest own consumers: " + "; ".join(
                f"{Path(str(c['path'])).name} "
                f"({c['kind']}, "
                f"{diskspace.human_bytes(int(c['bytes']))})"
                for c in largest[:3]) + "."
        if offer.get("bytes"):
            verdict["detail"] += (
                f" Safe cleanup can free ~"
                f"{diskspace.human_bytes(int(offer['bytes']))} of "
                f"Devon's own cache/log/tmp "
                f"({offer['command']} — dry-run list first with "
                f"/storage disk cleanup).")
    else:
        verdict["detail"] = (
            f"free {diskspace.human_bytes(free)} · {operation} "
            f"needs ~{diskspace.human_bytes(int(need_bytes))}")
    return verdict


# ── low-disk watcher: thresholds + hysteresis, exactly once ──────

class LowDiskWatcher:
    """Warn BEFORE full, never spam.

    Levels: ``ok`` → ``warn`` (free below the warn line: twice one
    update's need, or 10% of the volume, whichever is larger) →
    ``critical`` (free below one update's need, or 2% of volume).
    Recovery requires free above the warn line times the hysteresis
    factor (default 1.25) — a disk hovering at the line fires once,
    not per beat.  Escalation warn→critical fires; de-escalation is
    silent until full recovery re-arms the watcher.  State is a
    plain dict so the housekeeping beat can keep it in its service
    bag or persist it."""

    def __init__(self, state: dict[str, Any] | None = None, *,
                 hysteresis: float = 1.25) -> None:
        self.state = state if state is not None else {}
        self.state.setdefault("level", "ok")
        self.hysteresis = float(hysteresis)

    @staticmethod
    def thresholds(need_bytes: int,
                   total_bytes: int = 0) -> tuple[int, int]:
        warn = max(2 * int(need_bytes),
                   int(0.10 * total_bytes) if total_bytes else 0)
        critical = max(int(need_bytes),
                       int(0.02 * total_bytes) if total_bytes else 0)
        return warn, min(critical, warn)

    def observe(self, free_bytes: int, need_bytes: int, *,
                total_bytes: int = 0) -> dict[str, Any] | None:
        """Feed one measurement; returns an alert event dict on a
        crossing (exactly once per crossing per level), else None."""
        warn, critical = self.thresholds(need_bytes, total_bytes)
        free = int(free_bytes)
        if free < critical:
            level = "critical"
        elif free < warn:
            level = "warn"
        elif free >= int(warn * self.hysteresis):
            level = "ok"
        else:
            # Inside the hysteresis band: hold the current level.
            return None
        previous = str(self.state.get("level") or "ok")
        if level == previous:
            return None
        self.state["level"] = level
        rank = {"ok": 0, "warn": 1, "critical": 2}
        if rank[level] < rank[previous] and level != "ok":
            return None  # de-escalation: silent, still armed-down
        return {"level": level, "previous": previous,
                "free_bytes": free, "need_bytes": int(need_bytes),
                "warn_bytes": warn, "critical_bytes": critical,
                "shortfall_bytes": max(0, int(need_bytes) - free),
                "recovered": level == "ok"}


# ── partial-update diagnosis + recovery ──────────────────────────

def _git_runner(repo: Path, git_bin: str = "git",
                ) -> Callable[[list[str]], tuple[int, str, str]]:
    def run(args: list[str]) -> tuple[int, str, str]:
        try:
            proc = subprocess.run(
                [git_bin, "-C", str(repo), *args],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=120)
        except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
            return 1, "", str(exc)
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    return run


def diagnose_partial_update(
        repo_dir: str | os.PathLike[str], *,
        runner: Callable[[list[str]], tuple[int, str, str]] | None = None,
        now: float | None = None,
        stale_tmp_pack_seconds: float = 3600.0) -> dict[str, Any]:
    """Diagnose a tree a failed pull may have left partial.

    Read-only: leftover ``tmp_pack_*`` (and whether each is stale —
    older than the grace, so no live fetch owns it), index lock,
    merge/rebase state, HEAD readability, dirty-tracked count from
    ``git status``, and ``git fsck`` connectivity.  The verdict
    names the damage class; :func:`recovery_plan` turns it into a
    route.  Nothing here deletes or writes."""
    repo = Path(repo_dir)
    git_dir = repo / ".git"
    stamp = time.time() if now is None else float(now)
    run = runner or _git_runner(repo)
    diag: dict[str, Any] = {
        "repo": str(repo), "is_repo": git_dir.exists(),
        "tmp_pack": [], "index_lock": False, "merge_in_progress": False,
        "head": "", "dirty_tracked": 0, "untracked": 0,
        "fsck_ok": None, "fsck_detail": "", "damage": "none",
    }
    if not git_dir.is_dir():
        diag["damage"] = "not_a_repo"
        return diag
    pack_dir = git_dir / "objects" / "pack"
    if pack_dir.is_dir():
        try:
            for entry in os.scandir(pack_dir):
                if not entry.name.startswith("tmp_pack"):
                    continue
                try:
                    st = entry.stat()
                    size, mtime = int(st.st_size), float(st.st_mtime)
                except OSError:
                    size, mtime = 0, 0.0
                diag["tmp_pack"].append({
                    "path": entry.path, "bytes": size,
                    "age_seconds": max(0.0, stamp - mtime),
                    "stale": (stamp - mtime)
                    >= stale_tmp_pack_seconds})
        except OSError:
            pass
    diag["index_lock"] = (git_dir / "index.lock").exists()
    diag["merge_in_progress"] = any(
        (git_dir / name).exists() for name in
        ("MERGE_HEAD", "rebase-merge", "rebase-apply",
         "CHERRY_PICK_HEAD"))
    rc, out, _err = run(["rev-parse", "HEAD"])
    diag["head"] = out.strip() if rc == 0 else ""
    rc, out, _err = run(["status", "--porcelain",
                         "--untracked-files=all"])
    if rc == 0:
        for line in out.splitlines():
            if len(line) < 3:
                continue
            if line[:2] == "??":
                diag["untracked"] += 1
            else:
                diag["dirty_tracked"] += 1
    rc, out, err = run(["fsck", "--connectivity-only", "--no-dangling"])
    diag["fsck_ok"] = rc == 0
    diag["fsck_detail"] = (out + err).strip()[:500]
    if not diag["head"] or diag["fsck_ok"] is False:
        diag["damage"] = "object_store"
    elif diag["merge_in_progress"]:
        diag["damage"] = "merge_in_progress"
    elif diag["dirty_tracked"]:
        diag["damage"] = "partial_checkout"
    elif diag["tmp_pack"] or diag["index_lock"]:
        diag["damage"] = "fetch_leftovers"
    return diag


def sparse_clone_plan(remote_url: str, dest: str | os.PathLike[str], *,
                      branch: str = "main") -> dict[str, Any]:
    """The small-host route as exact commands: depth-1,
    blob-filtered, sparse — full runtime, dev material unfetched.

    ``git clone --depth 1 --filter=blob:none --sparse`` then set
    the sparse patterns (root + runtime trees, minus docs/tests/
    examples/evidence/training, root mining notes, videos).
    Updating later is ``git pull --ff-only`` in that tree (the pack
    and checkout terms shrink with the sparse footprint); dev
    material returns any time with ``git sparse-checkout add docs
    tests`` and history with ``git fetch --unshallow``.  Nothing
    about the runtime is reduced."""
    dest_s = str(dest)
    return {
        "dest": dest_s, "branch": branch,
        "excludes": list(SPARSE_EXCLUDES),
        "commands": [
            ["git", "clone", "--depth", "1", "--filter=blob:none",
             "--sparse", "--branch", branch, remote_url, dest_s],
            ["git", "-C", dest_s, "sparse-checkout", "set",
             "--no-cone", *SPARSE_INCLUDES],
            ["git", "-C", dest_s, "checkout", branch],
        ],
        "update_command": ["git", "-C", dest_s, "pull", "--ff-only"],
        "fetch_dev_material": [
            ["git", "-C", dest_s, "sparse-checkout", "add",
             "docs", "tests"],
            ["git", "-C", dest_s, "fetch", "--unshallow"],
        ],
        "note": ("runtime identical; docs/tests/videos stay "
                 "unfetched until asked for"),
    }


def recovery_plan(diag: dict[str, Any], *,
                  home: str | os.PathLike[str] | None = None,
                  remote_url: str = "",
                  branch: str = "main") -> dict[str, Any]:
    """A safe resume route for the diagnosed damage.  Plan only —
    executing destructive steps stays an explicit owner/update
    action.  State (``NM_HOME`` data/config/credentials) is
    carried over by COPY in the re-clone route and is never
    deleted; the old tree stays until the owner removes it."""
    repo = Path(str(diag.get("repo") or "."))
    damage = str(diag.get("damage") or "none")
    steps: list[dict[str, Any]] = []
    stale = [t for t in diag.get("tmp_pack") or [] if t.get("stale")]
    if stale:
        steps.append({
            "action": "remove_stale_tmp_pack",
            "paths": [t["path"] for t in stale],
            "bytes": sum(int(t["bytes"]) for t in stale),
            "why": "a dead fetch's temp pack; git never reuses it "
                   "and it is past the grace age"})
    if diag.get("index_lock"):
        steps.append({
            "action": "check_index_lock",
            "path": str(repo / ".git" / "index.lock"),
            "why": "remove only when no git process is running"})
    route = "resume_in_place"
    if damage == "none":
        steps.append({"action": "none",
                      "why": "tree is whole; update normally"})
    elif damage == "fetch_leftovers":
        steps.append({
            "action": "retry_update",
            "why": "HEAD and checkout are intact; after clearing "
                   "the leftovers the preflight re-measures and "
                   "the update resumes"})
    elif damage == "partial_checkout":
        steps.append({
            "action": "restore_tree_then_retry",
            "why": f"{diag.get('dirty_tracked')} tracked file(s) "
                   "differ from HEAD — the update's own "
                   "restore-after-failed-pull puts the tree back "
                   "to its pre-pull status, then the preflight "
                   "re-measures before any retry"})
    elif damage in ("object_store", "merge_in_progress",
                    "not_a_repo"):
        route = "sparse_reclone_sibling"
        sibling = repo.with_name(repo.name + "-sparse")
        steps.append({
            "action": "sparse_reclone_sibling",
            "plan": sparse_clone_plan(remote_url or "<remote-url>",
                                      sibling, branch=branch),
            "why": "the object store / merge state cannot be "
                   "trusted in place; a depth-1 sparse clone "
                   "beside the old tree is the smallest safe "
                   "landing, and the old tree is left untouched "
                   "for the owner to inspect or remove"})
        carry = []
        if home is not None:
            carry = [str(Path(home) / name) for name in
                     ("data", "config.toml", ".env", "snapshots")]
        steps.append({
            "action": "state_carry_over",
            "copy": carry,
            "why": "state lives in NM_HOME, not the code tree: "
                   "point the new tree at the same NM_HOME (or "
                   "copy these paths) — never delete state, "
                   "credentials or snapshots during recovery"})
    return {"route": route, "damage": damage, "steps": steps,
            "never_delete": ["NM_HOME data/state/credentials",
                             "snapshots", "the old tree (owner's "
                             "call)"]}



def execute_recovery(diag: dict[str, Any], plan: dict[str, Any], *,
                     runner: Callable[[list[str]],
                                      tuple[int, str, str]] | None = None,
                     remote_url: str = "") -> dict[str, Any]:
    """Execute a recovery plan herself (wave 64).

    The owner says "recover disk" / taps Recover and Devon does
    it — no paste commands, no manual steps. Safe by
    construction: stale tmp_pack leftovers are removed (git
    never reuses them), a stale index.lock is removed only past
    the grace age, a partial checkout's tracked changes are
    STASHED (recoverable, never deleted) so the tree returns to
    HEAD, and an untrusted object store gets the sparse sibling
    re-clone executed beside the untouched old tree with state
    carried by copy. Every step reports what it actually did."""
    repo = Path(str(diag.get("repo") or "."))
    run = runner or _git_runner(repo)
    done: list[str] = []
    errors: list[str] = []
    for step in plan.get("steps") or []:
        action = str(step.get("action") or "")
        try:
            if action == "remove_stale_tmp_pack":
                for raw in step.get("paths") or []:
                    Path(raw).unlink(missing_ok=True)
                    done.append(f"removed stale {Path(raw).name}")
            elif action == "check_index_lock":
                lock = Path(str(step.get("path") or ""))
                if lock.is_file() and \
                        time.time() - lock.stat().st_mtime > 3600:
                    lock.unlink()
                    done.append("removed stale index.lock")
                elif lock.is_file():
                    errors.append("index.lock is fresh — a git "
                                  "process may own it; left alone")
            elif action == "restore_tree_then_retry":
                rc, out, err = run(
                    ["stash", "push", "--keep-index", "-m",
                     "devon disk recovery: partial checkout"])
                if rc == 0:
                    rc2, _o, _e = run(["checkout", "--", "."])
                    done.append(
                        "stashed the partial checkout (recoverable "
                        "in git stash) and restored the tree to HEAD"
                        if rc2 == 0 else
                        "stashed the partial checkout")
                else:
                    errors.append(f"stash failed: {(out + err)[:160]}")
            elif action == "sparse_reclone_sibling":
                url = remote_url
                if not url:
                    rc, out, _e = run(["remote", "get-url", "origin"])
                    url = out.strip() if rc == 0 else ""
                if not url:
                    errors.append("no origin remote to re-clone from")
                    continue
                sibling_plan = sparse_clone_plan(
                    url, (repo.parent
                          / (repo.name + "-sparse")).resolve())
                if Path(sibling_plan["dest"]).exists():
                    done.append("sparse sibling already exists at "
                                + sibling_plan["dest"])
                    continue
                for cmd in sibling_plan["commands"]:
                    rc, out, err = run(cmd[1:] if cmd[:1] == ["git"]
                                       else cmd)
                    if rc != 0:
                        errors.append(
                            f"sparse re-clone step failed: "
                            f"{(out + err)[:160]}")
                        break
                else:
                    done.append("sparse re-clone landed at "
                                + sibling_plan["dest"]
                                + " (old tree untouched)")
            elif action == "state_carry_over":
                done.append("state stays in NM_HOME — nothing to "
                            "move, nothing deleted")
            elif action in ("none", "retry_update"):
                done.append("tree is whole — update can resume")
        except Exception as exc:  # noqa: BLE001 - step named, not fatal
            errors.append(f"{action}: {type(exc).__name__}: {exc}")
    return {"ok": not errors, "done": done, "errors": errors,
            "route": plan.get("route"), "damage": plan.get("damage")}

def main(argv: list[str] | None = None) -> int:
    """Standalone verdict: ``python -m nomorals.core.disk_resilience
    [home] [repo]`` — read-only."""
    import sys

    from .paths import nm_home

    args = list(sys.argv[1:] if argv is None else argv)
    home = Path(args[0]).expanduser() if args else nm_home()
    repo = Path(args[1]).expanduser() if len(args) > 1 else Path.cwd()
    quota = quota_for(total_bytes=_volume_total(home))
    consumers = own_consumers(home, repo)
    fp = git_footprint(repo)
    print(f"disk resilience · home={home} repo={repo} "
          f"profile={quota.profile} mode={resilience_mode()}")
    print(f"free {diskspace.human_bytes(diskspace.free_bytes(home))} "
          f"· reserve {diskspace.human_bytes(quota.reserve_bytes)}")
    for kind, row in consumers["kinds"].items():
        print(f"  own {kind}: "
              f"{diskspace.human_bytes(int(row['bytes']))} "
              f"({row['files']} files)")
    if fp["is_repo"]:
        print(f"git: pack {diskspace.human_bytes(fp['pack_bytes'])} "
              f"· checkout "
              f"{diskspace.human_bytes(fp['checkout_bytes'])} "
              f"· sparse checkout "
              f"{diskspace.human_bytes(fp['sparse_checkout_bytes'])}"
              + (f" · stale tmp_pack "
                 f"{diskspace.human_bytes(fp['tmp_pack_bytes'])}"
                 if fp["tmp_pack_bytes"] else ""))
    diag = diagnose_partial_update(repo)
    print(f"tree damage: {diag['damage']} "
          f"(dirty tracked {diag['dirty_tracked']}, "
          f"fsck {'ok' if diag['fsck_ok'] else diag['fsck_detail'][:80]})")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
