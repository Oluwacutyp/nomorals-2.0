#!/usr/bin/env python3
"""Deterministic file-sharded pytest runner for the full nomorals suite.

Why this exists
---------------
The suite is ~2.7k files / ~57k tests. A single ``pytest tests`` process
gives no partial record if it is killed, no per-shard isolation, and no
resumable campaign state; the CI shape (``NR % 2`` over sorted paths)
balances file *count*, not test *weight*, and its partial progress is
alphabetically biased. This runner is the canonical local campaign tool:

* **Deterministic weighted sharding.** Files are weighted by their
  ``def test_`` count (min 1) and assigned longest-processing-time-first
  (weight desc, path asc tie-break) to the least-loaded shard. Same tree
  + same shard count => byte-identical shard maps, recorded in
  ``plan.json``. Every discovered file lands in exactly one shard.
* **Chunked, resumable execution.** With ``--chunk-files N`` each shard
  is split into weight-balanced chunks (same LPT rule), run sequentially
  within the shard, shards in parallel (``--parallel`` processes max).
  Each chunk writes its own junit + log + summary JSON the moment it
  finishes, so a deadline/kill loses at most the in-flight chunks and
  ``--resume`` continues the same campaign directory to completion.
  ``--chunk-files 0`` is the canonical one-process-per-shard form.
* **Isolated environment.** Each shard process gets a scrubbed
  environment (the ``env -i`` shape): only ``HOME``/``NM_HOME``/
  ``TMPDIR``/XDG dirs under the campaign output, a minimal ``PATH``
  (venv bin first), ``PYTHONHASHSEED=0``, single-threaded BLAS, UTC.
  No credentials, tokens, or ``NM_RUN_INTEGRATION`` are inherited, so a
  campaign cannot touch real traffic by accident.
* **Truthful counts.** Per chunk/shard/campaign: collected (pytest's own
  ``collected N items`` line), executed/passed/failed/errors/skipped
  (junit), wall time, exit code, and a completeness verdict. A campaign
  is ``complete`` only when every planned chunk finished; ``green``
  only when complete with zero failures and zero errors. Partial runs
  say so, with the exact fraction executed. Nothing is extrapolated
  into a pass claim.
* **Failure triage seed.** ``failures.json`` lists every failing/erroring
  node with its exception type and message head; ``campaign.json``
  groups them into classes by (type, normalized message) so root-cause
  queues fall out of the run instead of a log grep.
* **Timeout bisection + slow-file ledger (wave-21).** A chunk that
  times out is not retried whole on resume: it bisects
  (weight-balanced halves, recursively) until the slow file is a
  single-file leaf that times out BY NAME, while every other file
  in the chunk still produces counts. Per-file durations from
  junit feed ``slow_files.json`` (and ``campaign.json``), so the
  next campaign can see exactly which files eat the budget.
  ``--durations`` in each chunk log names the slowest tests too.
* **Post-plan extension + weight-scaled budgets (wave-68).**
  ``--resume --extend-plan`` appends test files gained since the
  plan froze (663 by wave 67) as new weight-balanced chunks after
  the frozen ones — recorded results stay valid, no slug collides,
  re-extending with nothing new is a no-op, and ``campaign.json``
  records ``post_plan_files`` still owed when not extended.  A
  chunk's timeout scales up with its weight relative to the mean
  chunk, so meta-suite/render chunks stop timing out at a budget
  sized for a typical chunk.
* **Runner preflight (wave-39).** The chosen ``--python`` must
  import pytest before any chunk launches; a python without it
  (the system python3 beside the sandbox venv) is runner misuse
  (exit 3), never 145 chunks "failed" with zero executed.  A
  recorded chunk with zero executed is likewise infrastructure,
  not a test result: ``--resume`` retries it.

Usage (full campaign, 4 shards, resumable)::

    python3 scripts/suite_shards.py \
        --root ~/workspace/nomorals-suite-w20 \
        --python ~/workspace/nomorals-sandbox/venv/bin/python \
        --out ~/workspace/suite-runs-w20/campaign \
        --shards 4 --parallel 4 --chunk-files 40 \
        --deadline-seconds 2700
    # continue the same campaign later:
    python3 scripts/suite_shards.py ...same args... --resume

Exit code: 0 only if the campaign is complete and green; 1 if complete
with failures/errors; 2 if incomplete (deadline/timeout/killed chunk);
3 on runner misuse (bad root, plan mismatch on resume, ...).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

TEST_DEF_RE = re.compile(r"^\s*(?:async\s+)?def\s+test_", re.MULTILINE)
COLLECTED_RE = re.compile(r"collected (\d+) items?")
# Message normalization for failure classes: strip addresses, tmp paths,
# numbers and quoted payloads so one root cause groups together.
_NORM_SUBS = [
    (re.compile(r"0x[0-9a-fA-F]+"), "0xADDR"),
    (re.compile(r"/[^\s:'\"]+"), "/PATH"),
    (re.compile(r"\b\d+(?:\.\d+)?\b"), "N"),
    (re.compile(r"\s+"), " "),
]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


#: Explicit weight override for meta-suites whose real cost is the
#: nested suites they spawn, not their own def count
#: (tests/test_infrastructure.py: 2 defs, ~467 nested tests — at
#: weight 2 it landed in a full chunk and its bisect leaf got the
#: 120s floor, timing out every campaign unnamed-by-budget).
SUITE_WEIGHT_RE = re.compile(r"^#\s*nm-suite-weight:\s*(\d+)\s*$",
                             re.MULTILINE)


def file_weight(path: Path) -> int:
    """Weight = number of ``def test_`` in the file, minimum 1.

    Parametrization expands some files beyond their def count; that is a
    known, bounded imbalance (recorded weights make it auditable) and far
    better than balancing raw file count. Unreadable files weigh 1 and
    will surface as collection errors in their chunk, not vanish here.
    A ``# nm-suite-weight: N`` marker raises (never lowers) the weight
    for meta-suites that spawn nested suites in subprocesses.
    """
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return 1
    weight = max(1, len(TEST_DEF_RE.findall(text)))
    marker = SUITE_WEIGHT_RE.search(text)
    if marker:
        weight = max(weight, int(marker.group(1)))
    return weight


def discover_files(root: Path, tests_dir: str = "tests") -> list[str]:
    """Sorted repo-relative ``tests/test_*.py`` paths (flat layout)."""
    base = root / tests_dir
    if not base.is_dir():
        raise SystemExit(f"suite_shards: no tests dir at {base}")
    return sorted(
        f"{tests_dir}/{p.name}" for p in base.glob("test_*.py") if p.is_file()
    )


def assign_lpt(items: list[str], weights: dict[str, int], bins: int) -> list[list[str]]:
    """Longest-processing-time-first assignment into ``bins`` lists.

    Deterministic: items sorted by (-weight, path); each goes to the
    currently lightest bin (lowest index on ties). Files inside a bin
    are returned sorted, so execution order within a chunk is canonical
    alphabetical regardless of assignment order.
    """
    if bins < 1:
        raise ValueError("bins must be >= 1")
    loads = [0] * bins
    out: list[list[str]] = [[] for _ in range(bins)]
    for item in sorted(items, key=lambda p: (-weights.get(p, 1), p)):
        idx = min(range(bins), key=lambda i: (loads[i], i))
        out[idx].append(item)
        loads[idx] += weights.get(item, 1)
    return [sorted(b) for b in out]


@dataclass
class ChunkPlan:
    shard: int
    chunk: int
    files: list[str]
    weight: int
    slug_override: str = ""

    @property
    def slug(self) -> str:
        return self.slug_override or \
            f"shard{self.shard}-chunk{self.chunk:03d}"


@dataclass
class Plan:
    root: str
    shards: int
    chunk_files: int
    files: list[str]
    weights: dict[str, int]
    chunks: list[ChunkPlan] = field(default_factory=list)
    # Wave 68: files the tree gained after this campaign's plan
    # froze (663 of them by wave 67) and the extension record when
    # --extend-plan folded them in.  Recorded in plan/campaign
    # JSON, never only a stdout line a later reader cannot see.
    post_plan_files: list[str] = field(default_factory=list)
    extensions: list[dict] = field(default_factory=list)

    @property
    def total_weight(self) -> int:
        return sum(self.weights.values())

    def to_json(self) -> dict:
        return {
            "root": self.root,
            "shards": self.shards,
            "chunk_files": self.chunk_files,
            "file_count": len(self.files),
            "total_weight": self.total_weight,
            "files": self.files,
            "weights": self.weights,
            "chunks": [
                {"shard": c.shard, "chunk": c.chunk, "slug": c.slug,
                 "files": c.files, "weight": c.weight}
                for c in self.chunks
            ],
            "shard_weights": [
                sum(c.weight for c in self.chunks if c.shard == s)
                for s in range(self.shards)
            ],
            "shard_files": [
                sum(len(c.files) for c in self.chunks if c.shard == s)
                for s in range(self.shards)
            ],
            "post_plan_files": self.post_plan_files,
            "extensions": self.extensions,
        }


def load_duration_weights(path: Path) -> dict[str, int]:
    """Measured per-file seconds from a prior campaign's
    ``slow_files.json`` as LPT weights (wave 38).

    Def-count weight is blind to render-heavy files: the wave-37
    chunk timeout bisected to test_music_composer (66 defs,
    227s alone) sitting in a 301-weight chunk.  A measured
    duration is the truer weight, so the next campaign balances
    by seconds where it has them and def-count elsewhere.
    Malformed rows are skipped, never guessed.
    """
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out: dict[str, int] = {}
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        f, seconds = row.get("file"), row.get("seconds")
        if isinstance(f, str) and isinstance(seconds, (int, float)) \
                and not isinstance(seconds, bool) and seconds > 0:
            out[f] = max(1, int(seconds + 0.999))
    return out


def build_plan(root: Path, shards: int, chunk_files: int,
               files: list[str] | None = None,
               tests_dir: str = "tests",
               duration_weights: dict[str, int] | None = None
               ) -> Plan:
    files = files if files is not None else discover_files(root, tests_dir)
    measured = duration_weights or {}
    weights = {f: max(file_weight(root / f), measured.get(f, 0))
               for f in files}
    shard_lists = assign_lpt(files, weights, shards)
    chunks: list[ChunkPlan] = []
    for shard_idx, shard_files in enumerate(shard_lists):
        if chunk_files and len(shard_files) > chunk_files:
            n_chunks = -(-len(shard_files) // chunk_files)  # ceil
            # LPT into chunks: early chunks are representative across the
            # alphabet (not an a..m prefix), so a partial campaign still
            # samples the whole shard. Files within a chunk stay sorted.
            chunk_lists = assign_lpt(shard_files, weights, n_chunks)
        else:
            chunk_lists = [shard_files] if shard_files else []
        for chunk_idx, chunk in enumerate(chunk_lists):
            chunks.append(ChunkPlan(
                shard=shard_idx, chunk=chunk_idx, files=chunk,
                weight=sum(weights[f] for f in chunk),
            ))
    return Plan(root=str(root), shards=shards, chunk_files=chunk_files,
                files=files, weights=weights, chunks=chunks)


def extension_chunks(existing: list[ChunkPlan], shards: int,
                     chunk_files: int, gained: list[str],
                     weights: dict[str, int]) -> list[ChunkPlan]:
    """Chunks for post-plan files, appended after the frozen plan.

    The frozen chunks keep their files, order and slugs — recorded
    results stay valid — while gained files get fresh chunks whose
    per-shard indices continue past the frozen maximum, so no slug
    can collide with a recorded summary.  Assignment is the same
    LPT rule as a fresh plan (weight-balanced across shards, then
    into ``chunk_files``-sized chunks), deterministic in the
    gained set + weights.  This is the next-campaign inclusion
    mechanism (wave 68): without it the 663 post-plan files were
    named in a stdout line and belonged to a hypothetical future
    campaign that a resumed ``--out`` would never become.
    """
    if not gained:
        return []
    next_index = [
        max((c.chunk for c in existing if c.shard == s), default=-1) + 1
        for s in range(shards)
    ]
    chunks: list[ChunkPlan] = []
    for shard_idx, shard_files in enumerate(
            assign_lpt(gained, weights, shards)):
        if not shard_files:
            continue
        if chunk_files and len(shard_files) > chunk_files:
            n_chunks = -(-len(shard_files) // chunk_files)
            chunk_lists = assign_lpt(shard_files, weights, n_chunks)
        else:
            chunk_lists = [shard_files]
        for chunk in chunk_lists:
            if not chunk:
                continue
            chunks.append(ChunkPlan(
                shard=shard_idx, chunk=next_index[shard_idx],
                files=chunk,
                weight=sum(weights.get(f, 1) for f in chunk)))
            next_index[shard_idx] += 1
    return chunks


def chunk_budget(chunk_timeout: float | None, chunk: ChunkPlan,
                 plan: Plan) -> float | None:
    """Per-chunk timeout scaled by the chunk's weight.

    ``--chunk-timeout`` is the budget for a *typical* chunk; a
    chunk carrying a meta-suite (test_infrastructure, weight 469
    for its nested suites) or a render file weighed by measured
    seconds is not typical, and giving it the typical budget made
    shard0-chunk021/shard4-chunk012 time out every campaign no
    matter how the bisection allocated shares of a too-small
    whole.  Budgets scale up with weight relative to the plan's
    mean chunk weight and never scale down, so no chunk loses
    budget it had before; a genuinely hung file still times out
    and is named by bisection, just at its honest budget.
    """
    if not chunk_timeout or not plan.chunks:
        return chunk_timeout
    mean_weight = plan.total_weight / len(plan.chunks)
    if mean_weight <= 0 or chunk.weight <= mean_weight:
        return chunk_timeout
    return chunk_timeout * chunk.weight / mean_weight


def build_env(out: Path, shard: int, python: Path) -> dict[str, str]:
    """Scrubbed per-shard environment (the ``env -i`` contract)."""
    base = out / f"shard{shard}-env"
    home, nm_home, tmp = base / "home", base / "nm", base / "tmp"
    for d in (home, nm_home, tmp, base / "xdg-cache", base / "xdg-config"):
        d.mkdir(parents=True, exist_ok=True)
    venv_bin = str(python.parent)
    return {
        "HOME": str(home),
        "NM_HOME": str(nm_home),
        "TMPDIR": str(tmp),
        "XDG_CACHE_HOME": str(base / "xdg-cache"),
        "XDG_CONFIG_HOME": str(base / "xdg-config"),
        "PATH": f"{venv_bin}:/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TZ": "UTC",
        "PYTHONHASHSEED": "0",
        "PYTHONUNBUFFERED": "1",
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "NUMEXPR_NUM_THREADS": "1",
        # Deliberately absent: every credential/token and
        # NM_RUN_INTEGRATION. A campaign must not reach real traffic.
    }


def normalize_message(msg: str) -> str:
    head = (msg or "").strip().splitlines()[0] if (msg or "").strip() else ""
    for rx, repl in _NORM_SUBS:
        head = rx.sub(repl, head)
    return head[:200]


def _file_from_classname(classname: str) -> str:
    """tests.test_foo.Bar -> tests/test_foo.py (junit omits file=)."""
    parts = classname.split(".")
    for i, part in enumerate(parts):
        if part.startswith("test_"):
            return "/".join(parts[: i + 1]) + ".py"
    return ""


def parse_junit(path: Path) -> dict | None:
    """Counts + failing nodes from a junit XML, or None if absent/bad.

    Counts testcase *elements*, not testsuite attributes: pytest folds
    unittest subtests into the attribute totals (measured wave-20:
    tests="573" for 527 testcases / 527 collected), which would inflate
    executed/passed beyond collected. Element counts match pytest's
    terminal summary exactly.
    """
    if not path.is_file():
        return None
    try:
        root_el = ET.parse(path).getroot()
    except ET.ParseError:
        return None
    tests = failures = errors = skipped = 0
    nodes: list[dict] = []
    file_durations: dict[str, dict] = {}
    for case in root_el.iter("testcase"):
        tests += 1
        _file = case.get("file", "") or _file_from_classname(
            case.get("classname", ""))
        if _file:
            entry = file_durations.setdefault(
                _file, {"seconds": 0.0, "tests": 0})
            entry["tests"] += 1
            try:
                entry["seconds"] += float(case.get("time") or 0)
            except (TypeError, ValueError):
                pass
        kind = next((k for k in ("failure", "error", "skipped")
                     if case.find(k) is not None), None)
        if kind == "failure":
            failures += 1
        elif kind == "error":
            errors += 1
        elif kind == "skipped":
            skipped += 1
        if kind in ("failure", "error"):
            el = case.find(kind)
            classname = case.get("classname", "")
            nodes.append({
                "node": f"{classname}::{case.get('name', '')}",
                "file": case.get("file", "") or _file_from_classname(classname),
                "kind": kind,
                "type": el.get("type", ""),
                "message": (el.get("message", "") or "")[:500],
                "class": f"{el.get('type', '')}: "
                         f"{normalize_message(el.get('message', ''))}",
            })
    return {
        "executed": tests,
        "passed": tests - failures - errors - skipped,
        "failed": failures,
        "errors": errors,
        "skipped": skipped,
        "failing_nodes": nodes,
        "file_durations": {
            f: {"seconds": round(d["seconds"], 3), "tests": d["tests"]}
            for f, d in sorted(file_durations.items())},
    }


_SUMMARY_PART_RE = re.compile(
    r"(\d+) (passed|failed|skipped|errors?|xfailed|xpassed|deselected)\b")


def parse_log_counts(path: Path) -> dict:
    """Collected + terminal-summary counts from a chunk log.

    ``-q`` suppresses pytest's ``collected N items`` header, so collected
    is derived honestly: the header when present, else the terminal
    summary total (executed outcomes + deselected) when the chunk ran
    to completion, else None (interrupted chunk: collected unknown,
    never guessed).
    """
    out: dict = {"collected": None, "summary": None}
    if not path.is_file():
        return out
    text = path.read_text(encoding="utf-8", errors="replace")
    m = COLLECTED_RE.search(text)
    if m:
        out["collected"] = int(m.group(1))
    for line in reversed(text.splitlines()):
        if (re.search(r"\bin [\d.]+s\b", line) and "passed" in line) or \
                re.search(r"\d+ (failed|error).*\bin [\d.]+s\b", line):
            parts = {k: int(v) for v, k in _SUMMARY_PART_RE.findall(line)}
            if parts:
                out["summary"] = parts
                if out["collected"] is None:
                    out["collected"] = sum(parts.values())
                break
    return out


def parse_log_collected(path: Path) -> int | None:
    return parse_log_counts(path)["collected"]


@dataclass
class ChunkResult:
    slug: str
    shard: int
    chunk: int
    files: int
    weight: int
    status: str  # passed|failed|error|timeout|killed|not-run|resumed
    exit_code: int | None
    wall_seconds: float
    collected: int | None
    executed: int
    passed: int
    failed: int
    errors: int
    skipped: int
    log: str
    junit: str
    failing_nodes: list[dict] = field(default_factory=list)
    # Wave-21: per-file junit durations, single-file timeout
    # leaves named, and the bisection tree when this chunk was
    # split (subchunk summaries as dicts, counts already folded
    # into this result).
    file_durations: dict = field(default_factory=dict)
    slow_files: list[str] = field(default_factory=list)
    subchunks: list[dict] = field(default_factory=list)


def _kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        return
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        proc.wait()


def build_cmd(python: Path, chunk: ChunkPlan, junit_path: Path,
              extra_args: list[str], timeout: float | None) -> list[str]:
    cmd = [
        str(python), "-m", "pytest", *chunk.files,
        # -o addopts= : repo addopts already carries -q; stacking it
        # (-qq) suppresses the terminal summary the counts rely on.
        "-q", "--tb=line", "-p", "no:cacheprovider", "-o", "addopts=",
        "--durations=25",
        f"--junitxml={junit_path}",
    ]
    if timeout:
        # A hung test must identify itself in the log before the chunk
        # timeout kills it: faulthandler dumps every live stack at
        # half the budget (and repeats), naming the stuck test's frame.
        cmd += ["-o", f"faulthandler_timeout={max(60, int(timeout // 2))}"]
    return cmd + list(extra_args)


def run_chunk(plan: Plan, chunk: ChunkPlan, out: Path, python: Path,
              extra_args: list[str], timeout: float | None) -> ChunkResult:
    log_path = out / f"{chunk.slug}.log"
    junit_path = out / f"{chunk.slug}.junit.xml"
    summary_path = out / f"{chunk.slug}.summary.json"
    env = build_env(out, chunk.shard, python)
    cmd = build_cmd(python, chunk, junit_path, extra_args, timeout)
    started = time.monotonic()
    status, exit_code = "error", None
    with log_path.open("w", encoding="utf-8") as log:
        log.write(f"# suite_shards {chunk.slug} started {utc_now()}\n")
        log.write(f"# root={plan.root} files={len(chunk.files)} "
                  f"weight={chunk.weight}\n# cmd={' '.join(cmd)}\n")
        log.flush()
        proc = subprocess.Popen(
            cmd, cwd=plan.root, env=env, stdout=log,
            stderr=subprocess.STDOUT, start_new_session=True,
        )
        try:
            exit_code = proc.wait(timeout=timeout)
            status = "passed" if exit_code == 0 else "failed"
        except subprocess.TimeoutExpired:
            _kill_group(proc)
            exit_code = proc.returncode
            status = "timeout"
    wall = time.monotonic() - started
    junit = parse_junit(junit_path) or {
        "executed": 0, "passed": 0, "failed": 0, "errors": 0,
        "skipped": 0, "failing_nodes": [], "file_durations": {},
    }
    if status == "failed" and junit["executed"] == 0 and exit_code not in (1,):
        status = "error"  # collection error / usage error / crash
    result = ChunkResult(
        slug=chunk.slug, shard=chunk.shard, chunk=chunk.chunk,
        files=len(chunk.files), weight=chunk.weight, status=status,
        exit_code=exit_code, wall_seconds=round(wall, 3),
        collected=parse_log_collected(log_path),
        executed=junit["executed"], passed=junit["passed"],
        failed=junit["failed"], errors=junit["errors"],
        skipped=junit["skipped"], log=str(log_path),
        junit=str(junit_path), failing_nodes=junit["failing_nodes"],
        file_durations=junit.get("file_durations", {}),
        # A single-file chunk that times out or crashes names
        # its file: that is the leaf bisection exists to reach.
        slow_files=(list(chunk.files)
                    if status in ("timeout", "error")
                    and len(chunk.files) == 1
                    else []),
    )
    summary_path.write_text(json.dumps(asdict(result), indent=1) + "\n",
                            encoding="utf-8")
    return result


def bisect_files(files: list[str],
                 weights: dict[str, int]) -> tuple[list[str], list[str]]:
    """Weight-balanced halves of a chunk (LPT into 2 bins).

    Deterministic, disjoint, covering: every file lands in
    exactly one half, each half sorted. A single file bisects
    to (itself, []) — the leaf.
    """
    if len(files) <= 1:
        return list(files), []
    left, right = assign_lpt(files, weights, 2)
    if not left or not right:  # degenerate weights: split by count
        mid = len(files) // 2
        return sorted(files[:mid]), sorted(files[mid:])
    return left, right


def _sub_timeout(parent_timeout: float | None,
                 fraction: float) -> float | None:
    """Timeout for a bisected half: proportional share plus
    headroom, floored so a leaf still gets a real chance and
    capped at the parent budget. Half the weight earns 75% of
    the parent timeout — uniformly-slow chunks finish, a
    single hung file still times out and gets named.
    """
    if not parent_timeout:
        return None
    return min(parent_timeout,
               max(120.0, parent_timeout * (0.5 + 0.5 * fraction)))


def _prior_status(out: Path, chunk: ChunkPlan) -> str:
    summary = out / f"{chunk.slug}.summary.json"
    if not summary.is_file():
        return ""
    try:
        return str(json.loads(
            summary.read_text(encoding="utf-8")).get("status") or "")
    except (OSError, json.JSONDecodeError):
        return ""


def _aggregate_subchunks(chunk: ChunkPlan, subs: list[ChunkResult],
                         out: Path) -> ChunkResult:
    """Fold bisected subchunk results into the parent chunk.

    Counts sum over finished subchunks only; the parent is
    passed/failed only when EVERY subchunk finished — a
    timeout leaf keeps the parent incomplete (never counted
    as executed) while its slow file is named.
    """
    done = [r for r in subs if r.status in ("passed", "failed")]
    # Partial counts fold upward: a bisected subchunk that is
    # itself incomplete still carries its finished leaves'
    # real counts — dropping them would re-lose exactly the
    # work bisection recovered.
    counted = [r for r in subs
               if r.status in ("passed", "failed") or r.subchunks]
    if len(done) == len(subs):
        status = ("failed" if any(r.failed or r.errors for r in subs)
                  else "passed")
        exit_code: int | None = 0 if status == "passed" else 1
    elif any(r.status == "timeout" for r in subs):
        status, exit_code = "timeout", None
    elif any(r.status == "not-run" for r in subs):
        status, exit_code = "not-run", None
    else:
        status, exit_code = "error", None
    collected = (sum(r.collected for r in done)
                 if len(done) == len(subs)
                 and all(r.collected is not None for r in done)
                 else None)
    durations: dict[str, dict] = {}
    for r in counted:
        for f, d in (r.file_durations or {}).items():
            entry = durations.setdefault(
                f, {"seconds": 0.0, "tests": 0})
            entry["seconds"] += float(d.get("seconds") or 0)
            entry["tests"] += int(d.get("tests") or 0)
    result = ChunkResult(
        slug=chunk.slug, shard=chunk.shard, chunk=chunk.chunk,
        files=len(chunk.files), weight=chunk.weight, status=status,
        exit_code=exit_code,
        wall_seconds=round(sum(r.wall_seconds for r in subs), 3),
        collected=collected,
        executed=sum(r.executed for r in counted),
        passed=sum(r.passed for r in counted),
        failed=sum(r.failed for r in counted),
        errors=sum(r.errors for r in counted),
        skipped=sum(r.skipped for r in counted),
        log=str(out / f"{chunk.slug}.log"),
        junit=str(out / f"{chunk.slug}.junit.xml"),
        failing_nodes=[n for r in counted for n in r.failing_nodes],
        file_durations={f: {"seconds": round(d["seconds"], 3),
                            "tests": d["tests"]}
                        for f, d in sorted(durations.items())},
        slow_files=sorted({f for r in subs for f in r.slow_files}),
        subchunks=[asdict(r) for r in subs],
    )
    (out / f"{chunk.slug}.summary.json").write_text(
        json.dumps(asdict(result), indent=1) + "\n", encoding="utf-8")
    return result


def run_chunk_managed(plan: Plan, chunk: ChunkPlan, out: Path,
                      python: Path, extra_args: list[str],
                      timeout: float | None, *,
                      resume: bool = False,
                      deadline: float | None = None,
                      bisect_timeouts: bool = True,
                      depth: int = 0) -> ChunkResult:
    """Run one chunk, bisecting timeouts down to named leaves.

    On resume, a chunk whose recorded status is timeout/error
    with more than one file bisects IMMEDIATELY — retrying the
    whole chunk at the same budget is how shard1-chunk000 /
    shard2-chunk000 / shard0-chunk002 burned two campaigns.
    A fresh timeout bisects in the same invocation (deadline
    permitting). Recursion ends at single-file leaves, which
    time out by name in ``slow_files``.

    Finished subchunks are resumed, not re-run (wave 63): the
    top-level worker already reuses finished chunks, but bisected
    leaves were re-executed on every resume — shard0-chunk021
    burned ~340s per campaign re-running its 14 passed files to
    reach the one timeout leaf. Same trust rule as the top level:
    recorded passed/failed with matching files/weight only.
    """
    if resume:
        resumed = load_resumed(out, chunk)
        if resumed is not None:
            print(f"[resume] {chunk.slug}: {resumed.status} "
                  f"executed={resumed.executed}", flush=True)
            return resumed
    prior = _prior_status(out, chunk) if resume else ""
    if bisect_timeouts and len(chunk.files) > 1 and \
            prior in ("timeout", "error"):
        print(f"[bisect] {chunk.slug}: prior {prior} — splitting "
              f"{len(chunk.files)} files instead of retrying whole",
              flush=True)
        return _run_bisected(plan, chunk, out, python, extra_args,
                             timeout, resume=resume,
                             deadline=deadline, depth=depth)
    result = run_chunk(plan, chunk, out, python, extra_args, timeout)
    # Fresh timeout AND fresh crash (error: segfault / collection
    # death, no junit) bisect in the same invocation — wave-22
    # shard0-chunk000 segfaulted at 603s and, unbisected, named
    # no file and recovered no counts from its other 21 files.
    if bisect_timeouts and result.status in ("timeout", "error") \
            and len(chunk.files) > 1 \
            and (deadline is None or time.monotonic() < deadline):
        print(f"[bisect] {chunk.slug}: {result.status} — splitting "
              f"{len(chunk.files)} files", flush=True)
        return _run_bisected(plan, chunk, out, python, extra_args,
                             timeout, resume=resume,
                             deadline=deadline, depth=depth)
    return result


def _run_bisected(plan: Plan, chunk: ChunkPlan, out: Path,
                  python: Path, extra_args: list[str],
                  timeout: float | None, *, resume: bool,
                  deadline: float | None, depth: int) -> ChunkResult:
    left, right = bisect_files(chunk.files, plan.weights)
    subs: list[ChunkResult] = []
    for idx, files in enumerate((left, right)):
        if not files:
            continue
        weight = sum(plan.weights.get(f, 1) for f in files)
        sub = ChunkPlan(
            shard=chunk.shard, chunk=chunk.chunk, files=files,
            weight=weight,
            slug_override=f"{chunk.slug}.b{idx}")
        if deadline is not None and time.monotonic() >= deadline:
            subs.append(ChunkResult(
                slug=sub.slug, shard=sub.shard, chunk=sub.chunk,
                files=len(files), weight=weight, status="not-run",
                exit_code=None, wall_seconds=0.0, collected=None,
                executed=0, passed=0, failed=0, errors=0, skipped=0,
                log=str(out / f"{sub.slug}.log"),
                junit=str(out / f"{sub.slug}.junit.xml")))
            continue
        fraction = weight / chunk.weight if chunk.weight else 0.5
        subs.append(run_chunk_managed(
            plan, sub, out, python, extra_args,
            _sub_timeout(timeout, fraction),
            resume=resume, deadline=deadline,
            bisect_timeouts=True, depth=depth + 1))
    return _aggregate_subchunks(chunk, subs, out)


def slow_file_ledger(results: list[ChunkResult],
                     threshold_seconds: float = 60.0) -> list[dict]:
    """Files eating the budget, slowest first.

    Two sources: junit per-file durations at/over the
    threshold from finished chunks, and single-file timeout
    leaves (named, with their wall time) from bisected ones.
    """
    entries: dict[str, dict] = {}
    for r in results:
        for f, d in (r.file_durations or {}).items():
            seconds = float(d.get("seconds") or 0)
            if seconds >= threshold_seconds:
                entries[f] = {
                    "file": f, "seconds": round(seconds, 3),
                    "tests": int(d.get("tests") or 0),
                    "chunk": r.slug, "status": "slow"}
        for f in r.slow_files:
            entries[f] = {
                "file": f, "seconds": round(r.wall_seconds, 3),
                "tests": 0, "chunk": r.slug,
                "status": r.status if r.status in ("timeout", "error")
                else "timeout"}
    return sorted(entries.values(),
                  key=lambda e: (-e["seconds"], e["file"]))


def recompute_summaries(plan: Plan, out: Path) -> int:
    """Rebuild chunk summaries from their junit+log artifacts.

    Parser fixes must not require re-running hours of tests: counts and
    failing nodes are re-derived from the recorded artifacts, while
    wall time / exit code / status from the original run are preserved.
    Returns how many summaries were rewritten.
    """
    rewritten = 0
    for chunk in plan.chunks:
        summary_path = out / f"{chunk.slug}.summary.json"
        junit = parse_junit(out / f"{chunk.slug}.junit.xml")
        if junit is None or not summary_path.is_file():
            continue
        data = json.loads(summary_path.read_text(encoding="utf-8"))
        data.update({
            "collected": parse_log_collected(out / f"{chunk.slug}.log"),
            "executed": junit["executed"], "passed": junit["passed"],
            "failed": junit["failed"], "errors": junit["errors"],
            "skipped": junit["skipped"],
            "failing_nodes": junit["failing_nodes"],
            "file_durations": junit.get("file_durations", {}),
        })
        summary_path.write_text(json.dumps(data, indent=1) + "\n",
                                encoding="utf-8")
        rewritten += 1
    return rewritten


def load_resumed(out: Path, chunk: ChunkPlan) -> ChunkResult | None:
    """A previously finished chunk (pass or fail) is never re-run on
    resume; timeout/error chunks are retried, since they produced no
    trustworthy counts."""
    summary = out / f"{chunk.slug}.summary.json"
    if not summary.is_file():
        return None
    try:
        data = json.loads(summary.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if data.get("status") not in ("passed", "failed"):
        return None
    if not data.get("executed"):
        # Zero executed is infrastructure (wrong python, missing
        # pytest, spawn failure), never a test verdict: retry.
        return None
    if data.get("files") != len(chunk.files) or data.get("weight") != chunk.weight:
        return None
    known = {f for f in ChunkResult.__dataclass_fields__}
    return ChunkResult(**{k: v for k, v in data.items() if k in known})


def aggregate(plan: Plan, results: list[ChunkResult], out: Path,
              started_at: str, wall: float, deadline: float | None,
              slow_file_seconds: float = 60.0) -> dict:
    done = [r for r in results if r.status in ("passed", "failed")]
    incomplete = [r for r in results if r.status not in ("passed", "failed")]
    # Finished counts inside an incomplete bisected chunk are
    # real executed tests and count in totals; completeness
    # still requires every chunk done, so green is unaffected.
    counted = [r for r in results
               if r.status in ("passed", "failed") or r.subchunks]
    totals = {
        key: sum(getattr(r, key) for r in counted)
        for key in ("executed", "passed", "failed", "errors", "skipped")
    }
    collected_known = [r.collected for r in done if r.collected is not None]
    totals["collected"] = sum(collected_known) if collected_known else None
    totals["collected_chunks_known"] = len(collected_known)
    complete = not incomplete and len(results) == len(plan.chunks)
    green = complete and totals["failed"] == 0 and totals["errors"] == 0
    classes: dict[str, dict] = {}
    for r in done:
        for node in r.failing_nodes:
            entry = classes.setdefault(node["class"], {
                "class": node["class"], "count": 0, "files": set(),
                "example_node": node["node"],
            })
            entry["count"] += 1
            if node["file"]:
                entry["files"].add(node["file"])
    failure_classes = sorted(
        ({**e, "files": sorted(e["files"])} for e in classes.values()),
        key=lambda e: (-e["count"], e["class"]),
    )
    shards = []
    for s in range(plan.shards):
        rs = [r for r in results if r.shard == s]
        ds = [r for r in rs if r.status in ("passed", "failed")]
        shards.append({
            "shard": s,
            "files_planned": sum(len(c.files) for c in plan.chunks if c.shard == s),
            "chunks_planned": sum(1 for c in plan.chunks if c.shard == s),
            "chunks_done": len(ds),
            "executed": sum(r.executed for r in ds),
            "passed": sum(r.passed for r in ds),
            "failed": sum(r.failed for r in ds),
            "errors": sum(r.errors for r in ds),
            "skipped": sum(r.skipped for r in ds),
            "wall_seconds_sum": round(sum(r.wall_seconds for r in rs), 3),
        })
    return {
        "started_at": started_at,
        "finished_at": utc_now(),
        "root": plan.root,
        "out": str(out),
        "shards": plan.shards,
        "chunk_files": plan.chunk_files,
        "deadline_seconds": deadline,
        "wall_seconds": round(wall, 3),  # this invocation only
        "chunks_wall_seconds_sum": round(
            sum(r.wall_seconds for r in results), 3),
        "files_planned": len(plan.files),
        # Post-plan files still owed (empty once --extend-plan has
        # folded them in) and the extension history: the campaign
        # record itself says what it does not cover.
        "post_plan_files": plan.post_plan_files,
        "extensions": plan.extensions,
        "weight_planned": plan.total_weight,
        "chunks_planned": len(plan.chunks),
        "chunks_done": len(done),
        "chunks_incomplete": [r.slug for r in incomplete],
        "files_in_done_chunks": sum(r.files for r in done),
        "weight_in_done_chunks": sum(r.weight for r in done),
        "totals": totals,
        "complete": complete,
        "green": green,
        "verdict": ("GREEN" if green else
                    "COMPLETE-NOT-GREEN" if complete else "INCOMPLETE"),
        "per_shard": shards,
        "failure_classes": failure_classes,
        "slow_files": slow_file_ledger(results, slow_file_seconds),
        "slow_file_threshold_seconds": slow_file_seconds,
        "chunks": [asdict(r) | {"failing_nodes": len(r.failing_nodes)}
                   for r in sorted(results, key=lambda r: (r.shard, r.chunk))],
    }


def run_campaign(plan: Plan, out: Path, python: Path, parallel: int,
                 extra_args: list[str], chunk_timeout: float | None,
                 deadline_seconds: float | None, resume: bool,
                 bisect_timeouts: bool = True,
                 slow_file_seconds: float = 60.0,
                 extend_plan: bool = False) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    plan_path = out / "plan.json"
    plan_json = plan.to_json()
    if resume and plan_path.is_file():
        old = json.loads(plan_path.read_text(encoding="utf-8"))
        # Frozen-plan resume (wave 42): the stored assignment is the
        # campaign's identity. A refreshed tree (new test files, a
        # file gaining/losing test defs) must not abort the resume
        # or silently reshuffle chunks under recorded results --
        # LPT assignment is weight-sensitive, so one edited file
        # used to mismatch the whole plan. Shard shape still must
        # match, and every stored file must still exist; files the
        # tree gained since are named and left to the next campaign.
        if old.get("shards") != plan.shards or \
                old.get("chunk_files") != plan.chunk_files:
            raise SystemExit(
                "suite_shards: --resume shard shape changed since "
                "campaign start; use a fresh --out")
        root = Path(plan.root)
        missing = [f for f in old.get("files", [])
                   if not (root / f).is_file()]
        if missing:
            raise SystemExit(
                "suite_shards: --resume stored plan names "
                f"{len(missing)} file(s) absent from the tree "
                f"(first: {missing[0]}); use a fresh --out")
        gained = sorted(set(plan.files) - set(old.get("files", [])))
        weights = {f: file_weight(root / f) for f in old["files"]}
        frozen_chunks = [ChunkPlan(
            shard=int(c["shard"]), chunk=int(c["chunk"]),
            files=list(c["files"]),
            weight=sum(weights.get(f, 1) for f in c["files"]))
            for c in old["chunks"]]
        extensions = list(old.get("extensions") or [])
        if gained and extend_plan:
            # Wave 68: fold post-plan files in as appended chunks.
            # Frozen chunks/slugs/results are untouched; the plan
            # file is rewritten with the extension recorded before
            # any new chunk runs, so a kill mid-extension resumes
            # the extended plan (and a second --extend-plan with
            # nothing new gained is a no-op).  Gained weights come
            # from the incoming plan, so --durations-from measured
            # seconds and nm-suite-weight markers apply to them.
            gained_weights = {
                f: plan.weights.get(f) or file_weight(root / f)
                for f in gained}
            weights.update(gained_weights)
            new_chunks = extension_chunks(
                frozen_chunks, plan.shards, plan.chunk_files,
                gained, weights)
            extensions.append({
                "at": utc_now(), "files": gained,
                "chunks": [c.slug for c in new_chunks]})
            plan = Plan(
                root=plan.root, shards=plan.shards,
                chunk_files=plan.chunk_files,
                files=list(old["files"]) + gained,
                weights=weights,
                chunks=frozen_chunks + new_chunks,
                extensions=extensions)
            plan_path.write_text(
                json.dumps(plan.to_json(), indent=1) + "\n",
                encoding="utf-8")
            print(f"[resume] extended plan: {len(gained)} post-plan "
                  f"test file(s) appended as {len(new_chunks)} new "
                  f"chunk(s) (first: {gained[0]}); frozen chunks "
                  "unchanged", flush=True)
        else:
            if gained:
                print(f"[resume] frozen plan: {len(gained)} test "
                      "file(s) added since campaign start are NOT "
                      f"in this campaign (first: {gained[0]}); "
                      "re-run with --extend-plan to append them as "
                      "new chunks, or use a fresh --out", flush=True)
            plan = Plan(
                root=plan.root, shards=plan.shards,
                chunk_files=plan.chunk_files,
                files=list(old["files"]), weights=weights,
                chunks=frozen_chunks, post_plan_files=gained,
                extensions=extensions)
    else:
        plan_path.write_text(json.dumps(plan_json, indent=1) + "\n",
                             encoding="utf-8")
    started_at, started = utc_now(), time.monotonic()
    deadline = (started + deadline_seconds
                if deadline_seconds is not None else None)

    # Work queues: one per shard, chunks in order. At most ``parallel``
    # shard processes at once; a shard's chunks never overlap each other
    # (shared per-shard HOME/NM_HOME/TMPDIR stay single-writer).
    import threading

    results: list[ChunkResult] = []
    lock = threading.Lock()
    semaphore = threading.Semaphore(max(1, parallel))

    def shard_worker(shard: int) -> None:
        with semaphore:
            for chunk in [c for c in plan.chunks if c.shard == shard]:
                resumed = load_resumed(out, chunk) if resume else None
                if resumed is not None:
                    with lock:
                        results.append(resumed)
                    print(f"[resume] {chunk.slug}: {resumed.status} "
                          f"executed={resumed.executed}", flush=True)
                    continue
                if deadline is not None and time.monotonic() >= deadline:
                    with lock:
                        results.append(ChunkResult(
                            slug=chunk.slug, shard=chunk.shard,
                            chunk=chunk.chunk, files=len(chunk.files),
                            weight=chunk.weight, status="not-run",
                            exit_code=None, wall_seconds=0.0, collected=None,
                            executed=0, passed=0, failed=0, errors=0,
                            skipped=0, log=str(out / f"{chunk.slug}.log"),
                            junit=str(out / f"{chunk.slug}.junit.xml")))
                    continue
                print(f"[run] {chunk.slug}: {len(chunk.files)} files "
                      f"weight={chunk.weight}", flush=True)
                result = run_chunk_managed(
                    plan, chunk, out, python, extra_args,
                    chunk_budget(chunk_timeout, chunk, plan),
                    resume=resume, deadline=deadline,
                    bisect_timeouts=bisect_timeouts)
                with lock:
                    results.append(result)
                print(f"[done] {chunk.slug}: {result.status} "
                      f"executed={result.executed} passed={result.passed} "
                      f"failed={result.failed} errors={result.errors} "
                      f"skipped={result.skipped} "
                      f"wall={result.wall_seconds:.0f}s", flush=True)

    threads = [threading.Thread(target=shard_worker, args=(s,), daemon=True)
               for s in range(plan.shards)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    campaign = aggregate(plan, results, out, started_at,
                         time.monotonic() - started, deadline_seconds,
                         slow_file_seconds=slow_file_seconds)
    (out / "campaign.json").write_text(
        json.dumps(campaign, indent=1) + "\n", encoding="utf-8")
    failures = [node | {"chunk": r.slug}
                for r in results for node in r.failing_nodes]
    (out / "failures.json").write_text(
        json.dumps(failures, indent=1) + "\n", encoding="utf-8")
    (out / "slow_files.json").write_text(
        json.dumps(campaign["slow_files"], indent=1) + "\n",
        encoding="utf-8")
    return campaign


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=".", help="repo root to run in")
    ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--out", required=True, help="campaign output dir")
    ap.add_argument("--shards", type=int, default=4)
    ap.add_argument("--parallel", type=int, default=4,
                    help="max shard processes at once")
    ap.add_argument("--chunk-files", type=int, default=0,
                    help="files per chunk within a shard; 0 = one "
                         "process per shard (canonical form)")
    ap.add_argument("--chunk-timeout", type=float, default=None,
                    help="per-chunk timeout seconds")
    ap.add_argument("--deadline-seconds", type=float, default=None,
                    help="stop launching new chunks after this many "
                         "seconds (in-flight chunks finish)")
    ap.add_argument("--resume", action="store_true",
                    help="reuse finished chunks in --out")
    ap.add_argument("--no-bisect-timeouts", action="store_true",
                    help="retry timed-out chunks whole instead of "
                         "bisecting them to named slow-file leaves")
    ap.add_argument("--slow-file-seconds", type=float, default=60.0,
                    help="per-file junit duration at/over which a "
                         "file lands in slow_files.json")
    ap.add_argument("--recompute-summaries", action="store_true",
                    help="rebuild chunk summaries from junit+log "
                         "artifacts in --out, then exit")
    ap.add_argument("--plan-only", action="store_true",
                    help="write plan.json and exit")
    ap.add_argument("--durations-from", default=None,
                    help="prior campaign slow_files.json: measured "
                         "per-file seconds become LPT weights "
                         "(max with def-count), so render-heavy "
                         "files stop hiding in light chunks")
    ap.add_argument("--extend-plan", action="store_true",
                    help="with --resume: append test files gained "
                         "since the plan froze as new chunks "
                         "(frozen chunks/results untouched) instead "
                         "of leaving them to a future campaign")
    ap.add_argument("--files-from", default=None,
                    help="file with one repo-relative test path per line "
                         "(default: discover tests/test_*.py)")
    ap.add_argument("pytest_args", nargs="*",
                    help="extra pytest args after --")
    args = ap.parse_args(argv)

    root = Path(args.root).expanduser().resolve()
    python = Path(args.python).expanduser()
    if not python.is_file():
        print(f"suite_shards: python not found: {python}", file=sys.stderr)
        return 3
    if not (args.plan_only or args.recompute_summaries):
        probe = subprocess.run(
            [str(python), "-c", "import pytest"],
            capture_output=True, text=True, timeout=60)
        if probe.returncode != 0:
            print(f"suite_shards: {python} cannot import pytest "
                  f"({probe.stderr.strip().splitlines()[-1] if probe.stderr.strip() else 'no output'}); "
                  "pass --python <venv>/bin/python. Refusing to "
                  "mark chunks failed for a runner mistake.",
                  file=sys.stderr)
            return 3
    files = None
    if args.files_from:
        files = [ln.strip() for ln in
                 Path(args.files_from).read_text(encoding="utf-8").splitlines()
                 if ln.strip()]
    duration_weights = (load_duration_weights(
        Path(args.durations_from).expanduser())
        if args.durations_from else None)
    plan = build_plan(root, args.shards, args.chunk_files, files,
                      duration_weights=duration_weights)
    out = Path(args.out).expanduser()
    if args.recompute_summaries:
        print(f"recomputed {recompute_summaries(plan, out)} summaries")
        return 0
    if args.plan_only:
        out.mkdir(parents=True, exist_ok=True)
        (out / "plan.json").write_text(
            json.dumps(plan.to_json(), indent=1) + "\n", encoding="utf-8")
        print(json.dumps({k: plan.to_json()[k] for k in
                          ("file_count", "total_weight", "shard_weights",
                           "shard_files")}, indent=1))
        print(f"chunks={len(plan.chunks)}")
        return 0
    campaign = run_campaign(
        plan, out, python, parallel=min(args.parallel, args.shards),
        extra_args=args.pytest_args, chunk_timeout=args.chunk_timeout,
        deadline_seconds=args.deadline_seconds, resume=args.resume,
        bisect_timeouts=not args.no_bisect_timeouts,
        slow_file_seconds=args.slow_file_seconds,
        extend_plan=args.extend_plan)
    t = campaign["totals"]
    print(f"VERDICT {campaign['verdict']}: chunks "
          f"{campaign['chunks_done']}/{campaign['chunks_planned']} "
          f"files {campaign['files_in_done_chunks']}/"
          f"{campaign['files_planned']} executed={t['executed']} "
          f"passed={t['passed']} failed={t['failed']} "
          f"errors={t['errors']} skipped={t['skipped']} "
          f"wall={campaign['wall_seconds']:.0f}s")
    print(f"campaign: {out / 'campaign.json'}")
    if campaign["green"]:
        return 0
    return 1 if campaign["complete"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
