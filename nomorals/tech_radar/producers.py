"""Code-side radar producers (wave 22): real signals, no network.

Wave 17 built the radar organ around *injected* fetchers -- which
meant, in production, no fetchers and therefore no signals: a radar
that only sees what somebody remembered to wire.  This module is the
producer layer that feeds it from signals already on the box:

* :class:`StaleAssumptionProducer` -- audits the codebase itself for
  designs built on old limits: hardcoded ``MAX_*``/``*_LIMIT``
  constants, "cannot / not supported / workaround" claims in comments,
  and magic platform limits.  Every cluster becomes a signal naming
  the assumption to re-verify, with ``file:line`` evidence.  Existence
  proof beats an assumed API limit; this finds the assumptions.
* :class:`DependencyDriftProducer` -- declared bounds in
  ``pyproject.toml`` vs what is actually installed
  (``importlib.metadata``, local only): out-of-bound installs are
  breaking drift, unbounded-above declarations are tomorrow's break,
  declared-but-absent extras are self-provisioning candidates.
* :class:`PlatformMatrixProducer` -- capability x surface gaps: a
  capability one surface has and another lacks is a parity signal
  (small platform changes are exactly what gets missed).  Matrix may
  be injected (parity tooling) or derived from the code layout,
  labelled as the heuristic it is.
* :class:`DepartmentBenchmarkProducer` -- department wants with no
  covering capability, and injected benchmark gaps (ours vs best
  existing): be-first missions in signal form.  No precedent needed.

Producer interface: anything with ``name``, ``provenance`` and
``produce(ctx) -> Iterable[Signal]``.  Live fetchers (changelogs,
MTProto layer trackers, provider pages) plug into the same interface
via :class:`LiveFetcherProducer` when the integrator wires them --
they are never auto-registered and nothing here opens a socket.

Every signal carries labelled provenance (``source`` +
``raw`` tuples: producer, provenance class, evidence).  Dedupe is the
radar ledger's job; :func:`run_producers` reports emitted / new /
duplicate / error counts per producer and surfaces producer failures
instead of swallowing them.  An eval-gate hook may inspect each new
signal+evaluation (e.g. attach gate specs or queue a prototype).

Budgets: a finite per-producer signal budget protects the idle lane
by default; ``budget=None`` (or ``owner_override=True``) is
unlimited -- the owner is never capped by the radar.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Mapping, Optional

from .models import Maturity, Signal, SignalKind, Verdict
from .radar import TechRadar

__all__ = [
    "ProducerContext", "StaleAssumptionProducer",
    "DependencyDriftProducer", "PlatformMatrixProducer",
    "DepartmentBenchmarkProducer", "LiveFetcherProducer",
    "default_producers", "run_producers", "run_local_producers",
    "write_ladder_inputs", "ladder_inputs", "default_state_dir",
    "producer_idle_schedule", "PROVENANCE_LOCAL", "PROVENANCE_LIVE",
]

PROVENANCE_LOCAL = "local_code_side"
PROVENANCE_LIVE = "live_fetcher"

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SKIP_DIRS = {"__pycache__", ".git", "node_modules", ".venv", "venv"}


def default_state_dir(nm_home: Optional[Path | str] = None) -> Path:
    """``<NM_HOME>/state/tech_radar`` -- where the durable radar
    ledger and the ladder inputs file live (the path
    ``capability_ladder.schedule`` already reads)."""
    if nm_home:
        home = Path(nm_home).expanduser()
    else:
        raw = (os.environ.get("NM_HOME") or "").strip()
        home = Path(raw).expanduser() if raw else Path.home() / ".nomorals"
    return home / "state" / "tech_radar"


@dataclass
class ProducerContext:
    """What a producer may look at.  ``budget`` caps signals per
    producer per run (idle-lane protection); ``None`` = unlimited,
    and ``owner_override`` lifts any budget -- owner sovereignty."""

    repo_root: Path = field(default_factory=lambda: _REPO_ROOT)
    clock: Callable[[], float] = time.time
    radar: Optional[TechRadar] = None
    known_capabilities: frozenset = frozenset()
    budget: Optional[int] = 200
    owner_override: bool = False

    def cap(self, signals: list[Signal]) -> list[Signal]:
        if self.owner_override or self.budget is None:
            return signals
        return signals[: max(0, self.budget)]


def _signal(*, producer: str, provenance: str, now: float,
            evidence_detail: str = "", **kw: Any) -> Signal:
    raw = (("producer", producer), ("provenance", provenance))
    if evidence_detail:
        raw += (("evidence_detail", evidence_detail[:500]),)
    kw.setdefault("source", f"producer:{producer}")
    kw.setdefault("discovered_at", now)
    return Signal(raw=raw, **kw)


# ------------------------------------------------- stale assumptions

_LIMIT_CONST_RE = re.compile(
    r"^\s*(_?[A-Z][A-Z0-9_]*)\s*(?::[^=]+)?=\s*(\d[\d_]*)\b")
_LIMIT_TOKENS = {"MAX", "LIMIT", "CAP", "CEILING", "MAXIMUM"}
_CANNOT_RE = re.compile(
    r"(cannot|can'?t|not supported|unsupported|workaround|"
    r"no way to|impossible|doesn'?t (?:support|allow|expose)|"
    r"no (?:api|endpoint|method) (?:to|for))", re.IGNORECASE)
_MAGIC_RE = re.compile(r"\b(4096|1024|2000|5000|10000|65536)\b")
_MAGIC_DIGITS = ("4096", "1024", "2000", "5000", "10000", "65536")
_CANNOT_GATE = ("cannot", "can't", "not supported", "unsupported",
                "workaround", "impossible", "doesn't", "no way",
                "no api", "no endpoint", "no method")


def _cannot_gate(line: str) -> bool:
    low = line.lower()
    return any(g in low for g in _CANNOT_GATE)


_PLATFORM_WORDS = ("telegram", "whatsapp", "discord", "slack",
                   "bot api", "mtproto", "instagram", "twitter")
_DEPT_HINTS = (("telegram", "community"), ("whatsapp", "community"),
               ("mtproto", "community"), ("model", "llm"),
               ("provider", "llm"), ("browser", "browser"),
               ("voice", "voice"), ("memory", "memory"))


def _dept_hints(text: str) -> tuple[str, ...]:
    low = text.lower()
    return tuple(sorted({d for w, d in _DEPT_HINTS if w in low}))


class StaleAssumptionProducer:
    """Audit the codebase for old-limit assumptions.  Aggregated per
    (category, top package) so one run emits a reviewable set, each
    signal carrying the real count and sample ``file:line`` evidence.
    """

    name = "stale_assumption_audit"
    provenance = PROVENANCE_LOCAL

    def __init__(self, *, max_file_bytes: int = 512_000,
                 sample_evidence: int = 5) -> None:
        self.max_file_bytes = max_file_bytes
        self.sample_evidence = sample_evidence
        self.last_scan: dict[str, Any] = {}

    def _iter_py_files(self, root: Path) -> Iterator[Path]:
        pkg = root / "nomorals"
        base = pkg if pkg.is_dir() else root
        for path in sorted(base.rglob("*.py")):
            if _SKIP_DIRS & set(path.parts):
                continue
            yield path

    _TRIGGERS = (b"max", b"limit", b"cap", b"ceiling", b"cannot",
                 b"can't", b"not supported", b"unsupported",
                 b"workaround", b"impossible", b"4096", b"1024",
                 b"2000", b"5000", b"10000", b"65536",
                 b"no way to", b"doesn't support", b"doesn't allow",
                 b"doesn't expose")

    def produce(self, ctx: ProducerContext) -> list[Signal]:
        root = Path(ctx.repo_root)
        clusters: dict[tuple[str, str], dict[str, Any]] = {}
        files = lines = 0
        for path in self._iter_py_files(root):
            try:
                if path.stat().st_size > self.max_file_bytes:
                    continue
                raw = path.read_bytes()
            except OSError:
                continue
            files += 1
            lowered = raw.lower()
            if not any(t in lowered for t in self._TRIGGERS):
                continue  # fast path: no assumption-shaped text
            text = raw.decode("utf-8", errors="ignore")
            posix = path.as_posix()
            root_posix = root.as_posix().rstrip("/") + "/"
            rel = posix[len(root_posix):] \
                if posix.startswith(root_posix) else posix
            parts = rel.split("/")
            package = parts[1] if len(parts) > 2 else parts[0]
            for lineno, line in enumerate(text.splitlines(), 1):
                lines += 1
                category = None
                detail = ""
                m = _LIMIT_CONST_RE.match(line) if (
                    "MAX" in line or "LIMIT" in line or "CAP" in line
                    or "CEILING" in line) else None
                if m and _LIMIT_TOKENS & set(
                        m.group(1).strip("_").split("_")):
                    category, detail = "limit_constant", \
                        f"{m.group(1)}={m.group(2)}"
                elif ("#" in line or '"""' in line
                        or "'''" in line) and _cannot_gate(line) \
                        and _CANNOT_RE.search(line):
                    category = "cannot_claim"
                    detail = line.strip()[:160]
                elif any(d in line for d in _MAGIC_DIGITS) \
                        and _MAGIC_RE.search(line) and any(
                        w in line.lower() for w in _PLATFORM_WORDS):
                    category = "magic_platform_limit"
                    detail = line.strip()[:160]
                if category is None:
                    continue
                slot = clusters.setdefault(
                    (category, package),
                    {"count": 0, "evidence": [], "samples": []})
                slot["count"] += 1
                if len(slot["evidence"]) < self.sample_evidence:
                    slot["evidence"].append(f"{rel}:{lineno}")
                    slot["samples"].append(detail)
        self.last_scan = {"files_scanned": files, "lines_scanned": lines,
                          "clusters": len(clusters),
                          "findings": sum(c["count"]
                                          for c in clusters.values())}
        now = ctx.clock()
        titles = {
            "limit_constant": "hardcoded limit constants to re-verify",
            "cannot_claim": "'cannot / not supported / workaround' "
                            "claims to re-verify",
            "magic_platform_limit": "magic platform limits to re-verify",
        }
        # Fold tiny clusters into a per-category long-tail signal so
        # the radar gets reviewable items, not 100 one-offs.
        folded: dict[tuple[str, str], dict[str, Any]] = {}
        for (category, package), slot in clusters.items():
            key = (category, package) if slot["count"] >= 3 \
                else (category, "_long_tail")
            agg = folded.setdefault(key, {"count": 0, "evidence": [],
                                          "samples": []})
            agg["count"] += slot["count"]
            for ev in slot["evidence"]:
                if len(agg["evidence"]) < self.sample_evidence:
                    agg["evidence"].append(ev)
            for sample in slot["samples"]:
                if len(agg["samples"]) < self.sample_evidence:
                    agg["samples"].append(sample)
        clusters = folded
        signals = []
        for (category, package), slot in sorted(
                clusters.items(), key=lambda kv: -kv[1]["count"]):
            signals.append(_signal(
                producer=self.name, provenance=self.provenance, now=now,
                name=f"stale-assumption audit: {slot['count']} "
                     f"{titles[category]} in nomorals/{package}",
                kind=SignalKind.TECHNIQUE,
                external_id=f"stale:{category}:{package}:"
                            f"{slot['count']}",
                summary=(f"{slot['count']} {category} findings in "
                         f"nomorals/{package}; technology moves daily "
                         f"-- re-verify each against the current "
                         f"platform before trusting designs built on "
                         f"it. Samples: "
                         + " | ".join(slot["samples"][:3])),
                capabilities=(f"re-verify {category} assumptions",
                              "stale assumption audit"),
                departments=_dept_hints(package + " "
                                        + " ".join(slot["samples"])),
                evidence=tuple(slot["evidence"]),
                maturity=Maturity.STABLE, trust=0.9, cost=0.2,
                evidence_detail=f"count={slot['count']} "
                                f"category={category} "
                                f"package={package}"))
        return ctx.cap(signals)


# -------------------------------------------------- dependency drift

_REQ_RE = re.compile(
    r"^\s*([A-Za-z0-9_.\-]+)\s*(?:\[[^\]]*\])?\s*(.*?)\s*(?:;.*)?$")
_SPEC_RE = re.compile(r"(>=|<=|==|!=|~=|>|<)\s*([0-9][0-9A-Za-z.\-]*)")


def _version_tuple(text: str) -> tuple[int, ...]:
    parts = []
    for chunk in re.split(r"[.\-]", str(text)):
        digits = re.match(r"\d+", chunk)
        parts.append(int(digits.group()) if digits else 0)
    return tuple(parts) or (0,)


def _installed_version(name: str) -> Optional[str]:
    from importlib import metadata
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


class DependencyDriftProducer:
    """pyproject bounds vs installed reality (local metadata only)."""

    name = "dependency_drift"
    provenance = PROVENANCE_LOCAL

    def __init__(self, *, installed: Optional[Callable[[str],
                 Optional[str]]] = None) -> None:
        # Injectable for tests; default reads local package metadata.
        self._installed = installed or _installed_version
        self.last_scan: dict[str, Any] = {}

    def produce(self, ctx: ProducerContext) -> list[Signal]:
        root = Path(ctx.repo_root)
        pyproject = root / "pyproject.toml"
        if not pyproject.exists():
            self.last_scan = {"error": "pyproject.toml not found"}
            return []
        try:
            import tomllib
            data = tomllib.loads(
                pyproject.read_text(encoding="utf-8"))
        except Exception as exc:  # surfaced via last_scan + no signals
            self.last_scan = {"error": f"pyproject unparseable: {exc!r}"}
            return []
        project = data.get("project", {})
        declared: dict[str, dict[str, Any]] = {}
        groups = {"core": project.get("dependencies", [])}
        groups.update(project.get("optional-dependencies", {}))
        for group, reqs in groups.items():
            for req in reqs or []:
                m = _REQ_RE.match(str(req))
                if not m:
                    continue
                name = m.group(1).lower().replace("_", "-")
                specs = _SPEC_RE.findall(m.group(2) or "")
                slot = declared.setdefault(
                    name, {"specs": [], "groups": set()})
                slot["specs"].extend(specs)
                slot["groups"].add(group)
        now = ctx.clock()
        signals: list[Signal] = []
        unbounded: list[str] = []
        absent: dict[str, list[str]] = {}
        counts = {"declared": len(declared), "installed": 0,
                  "out_of_bound": 0, "unbounded": 0, "absent": 0}
        for name, slot in sorted(declared.items()):
            specs = slot["specs"]
            has_upper = any(op in ("<", "<=", "~=", "==")
                            for op, _ in specs)
            version = self._installed(name)
            if version is None:
                counts["absent"] += 1
                for group in slot["groups"]:
                    absent.setdefault(group, []).append(name)
                continue
            counts["installed"] += 1
            vt = _version_tuple(version)
            broken = []
            for op, bound in specs:
                bt = _version_tuple(bound)
                ok = {">=": vt >= bt, ">": vt > bt, "<=": vt <= bt,
                      "<": vt < bt, "==": vt == bt, "!=": vt != bt,
                      "~=": vt >= bt and vt[:1] == bt[:1]}[op]
                if not ok:
                    broken.append(f"{op}{bound}")
            if broken:
                counts["out_of_bound"] += 1
                signals.append(_signal(
                    producer=self.name, provenance=self.provenance,
                    now=now,
                    name=f"dependency drift: {name} {version} outside "
                         f"declared bounds {', '.join(broken)}",
                    kind=SignalKind.LIBRARY, external_id=f"drift:{name}",
                    version=version,
                    summary=(f"installed {name} {version} violates "
                             f"pyproject bounds "
                             f"{', '.join(broken)} (groups: "
                             f"{', '.join(sorted(slot['groups']))}); "
                             f"fix the bound or the install -- do not "
                             f"quarantine the symptom"),
                    capabilities=(f"upgrade {name}",
                                  "dependency drift repair"),
                    departments=("core",),
                    evidence=("pyproject.toml",),
                    maturity=Maturity.STABLE, trust=0.95,
                    breaking=True, cost=0.3))
            elif not has_upper:
                counts["unbounded"] += 1
                unbounded.append(f"{name} {version}")
        if unbounded:
            signals.append(_signal(
                producer=self.name, provenance=self.provenance, now=now,
                name=f"dependency drift: {len(unbounded)} installed "
                     f"packages declared without an upper bound",
                kind=SignalKind.LIBRARY,
                external_id=f"unbounded:{len(unbounded)}",
                summary=("unbounded-above declarations resolve to "
                         "whatever is newest on the next install: "
                         + ", ".join(unbounded[:12])),
                capabilities=("pin dependency ceilings",
                              "dependency drift repair"),
                departments=("core",), evidence=("pyproject.toml",),
                maturity=Maturity.STABLE, trust=0.9, cost=0.2))
        for group, names in sorted(absent.items()):
            signals.append(_signal(
                producer=self.name, provenance=self.provenance, now=now,
                name=f"self-provisioning candidate: extra '{group}' "
                     f"declared but {len(names)} packages not installed",
                kind=SignalKind.LIBRARY,
                external_id=f"absent:{group}:{len(names)}",
                summary=(f"pyproject extra '{group}' declares "
                         f"{', '.join(sorted(names))} but they are not "
                         f"installed on this box; Devon can provision "
                         f"them when a department needs the capability"),
                capabilities=(f"provision {group} extra",),
                departments=("core",), evidence=("pyproject.toml",),
                maturity=Maturity.STABLE, trust=0.9, cost=0.4))
        requires_python = str(project.get("requires-python") or "")
        if requires_python:
            floor = _SPEC_RE.findall(requires_python)
            running = sys.version_info[:3]
            for op, bound in floor:
                if op == ">=" and running < _version_tuple(bound)[:3]:
                    signals.append(_signal(
                        producer=self.name, provenance=self.provenance,
                        now=now,
                        name=f"runtime drift: python "
                             f"{'.'.join(map(str, running))} below "
                             f"requires-python {requires_python}",
                        kind=SignalKind.PLATFORM,
                        external_id="python-floor", breaking=True,
                        summary="running interpreter is below the "
                                "declared floor",
                        departments=("core",),
                        evidence=("pyproject.toml",),
                        maturity=Maturity.STABLE, trust=0.95))
        self.last_scan = counts
        return ctx.cap(signals)


# --------------------------------------------------- platform matrix

_DEFAULT_SURFACES = ("telegram", "whatsapp", "discord", "slack",
                     "email", "web")
_CAPABILITY_TOKENS = {
    "list members": ("members", "participants", "roster", "census"),
    "group moderation": ("moderation", "moderate"),
    "status viewing": ("status",),
    "voice notes": ("voice",),
    "reactions": ("reactions", "react"),
    "polls": ("polls", "poll"),
    "threads": ("threads", "thread"),
    "file transfer": ("files", "upload", "download"),
}


class PlatformMatrixProducer:
    """Capability x surface parity gaps.

    ``matrix`` injected: ``{capability: {surface: bool}}`` (parity
    tooling is the authority when wired).  Without it, a labelled
    code-derived heuristic: a capability counts as present on a
    surface when a module path names both the surface and a capability
    token.  Heuristic gaps are signals to verify, not verdicts.
    """

    name = "platform_matrix_gaps"
    provenance = PROVENANCE_LOCAL

    def __init__(self, matrix: Optional[Mapping[str, Mapping[str, bool]]]
                 = None, *, surfaces: Iterable[str] = _DEFAULT_SURFACES
                 ) -> None:
        self._matrix = matrix
        self._surfaces = tuple(surfaces)
        self.last_scan: dict[str, Any] = {}

    def _derive(self, root: Path) -> dict[str, dict[str, bool]]:
        """Surface capability presence from the surface modules
        themselves: a capability counts present when its tokens appear
        in a module whose path names the surface (e.g.
        ``social/chat/whatsapp.py`` mentioning polls).  Bounded reads;
        labelled heuristic -- the injected parity matrix is authority.
        """
        pkg = root / "nomorals"
        base = pkg if pkg.is_dir() else root
        surface_text: dict[str, list[str]] = {
            s: [] for s in self._surfaces}
        for path in base.rglob("*.py"):
            if _SKIP_DIRS & set(path.parts):
                continue
            lowered = path.as_posix().lower()
            for surface in self._surfaces:
                if surface in lowered:
                    try:
                        if path.stat().st_size <= 2_000_000:
                            surface_text[surface].append(
                                path.read_bytes().lower()
                                .decode("utf-8", errors="ignore"))
                    except OSError:
                        pass
                    break
        joined = {s: "\n".join(chunks)
                  for s, chunks in surface_text.items()}
        return {capability: {
                    surface: any(t in joined[surface] for t in tokens)
                    for surface in self._surfaces}
                for capability, tokens in _CAPABILITY_TOKENS.items()}

    def produce(self, ctx: ProducerContext) -> list[Signal]:
        injected = self._matrix is not None
        matrix = ({k: dict(v) for k, v in self._matrix.items()}
                  if injected else self._derive(Path(ctx.repo_root)))
        now = ctx.clock()
        signals = []
        gaps = 0
        for capability, row in sorted(matrix.items()):
            have = sorted(s for s, ok in row.items() if ok)
            missing = sorted(s for s in self._surfaces
                             if s in row and not row[s]) \
                if injected else sorted(
                    s for s, ok in row.items() if not ok)
            if not have or not missing:
                continue
            gaps += 1
            signals.append(_signal(
                producer=self.name, provenance=self.provenance, now=now,
                name=f"platform parity gap: '{capability}' on "
                     f"{', '.join(have)} but missing on "
                     f"{', '.join(missing)}",
                kind=SignalKind.PLATFORM,
                external_id=f"parity:{capability}:"
                            f"{'-'.join(missing)}",
                summary=(f"capability '{capability}' exists on "
                         f"{', '.join(have)} and is missing on "
                         f"{', '.join(missing)}; surface parity is a "
                         f"gate -- find the real route on each missing "
                         f"surface (small platform changes included) "
                         f"or invent it"
                         + ("" if injected else
                            " [code-derived heuristic: verify against "
                            "the live parity matrix]")),
                capabilities=(capability, "surface parity"),
                departments=_dept_hints(" ".join(have + missing)),
                evidence=(("injected parity matrix",) if injected
                          else ("code layout heuristic",)),
                maturity=Maturity.STABLE, trust=0.85 if injected else 0.5,
                cost=0.4,
                evidence_detail=f"matrix_source="
                                f"{'injected' if injected else 'code_derived_heuristic'}"))
        self.last_scan = {"capabilities": len(matrix), "gaps": gaps,
                          "matrix_source": "injected" if injected
                          else "code_derived_heuristic"}
        return ctx.cap(signals)


# ---------------------------------------------- department benchmarks

class DepartmentBenchmarkProducer:
    """Department wants nobody covers yet + benchmark gaps.

    ``benchmarks`` injected: ``{department: {metric, ours, best,
    best_name}}``.  Wants-coverage uses the radar's known capabilities
    (ctx) -- an uncovered want is a be-first signal: benchmark the
    best existing thing, invent the route if none exists.
    """

    name = "department_benchmark_gaps"
    provenance = PROVENANCE_LOCAL

    def __init__(self, benchmarks: Optional[Mapping[str, Mapping[str, Any]]]
                 = None) -> None:
        self._benchmarks = benchmarks or {}
        self.last_scan: dict[str, Any] = {}

    def produce(self, ctx: ProducerContext) -> list[Signal]:
        now = ctx.clock()
        signals = []
        radar = ctx.radar
        known = {c.lower() for c in ctx.known_capabilities}
        if radar is not None:
            known |= {c.lower() for s in radar.signals.values()
                       for c in s.capabilities}
        if radar is not None:
            departments = list(radar.departments.values())
        else:
            from .radar import default_departments
            departments = default_departments()
        uncovered_total = 0
        for dept in departments:
            uncovered = [w for w in dept.wants
                         if w.lower() not in known]
            if not uncovered:
                continue
            uncovered_total += len(uncovered)
            signals.append(_signal(
                producer=self.name, provenance=self.provenance, now=now,
                name=f"be-first gap: {dept.name} wants "
                     f"{len(uncovered)} uncovered capabilities",
                kind=SignalKind.INVENTION,
                external_id=f"wants:{dept.name}:{len(uncovered)}",
                summary=(f"{dept.name} wants {', '.join(uncovered)}; "
                         f"no known signal covers them. Benchmark the "
                         f"best existing thing, name the gap, invent "
                         f"the route if no precedent exists -- absence "
                         f"of precedent is not a limit. Pain: "
                         f"{'; '.join(dept.pain_points) or 'n/a'}"),
                capabilities=tuple(uncovered),
                departments=(dept.name,),
                maturity=Maturity.EXPERIMENTAL, trust=0.8, cost=0.5))
        for dept_name, bench in sorted(self._benchmarks.items()):
            ours = float(bench.get("ours", 0.0))
            best = float(bench.get("best", 0.0))
            higher = bool(bench.get("higher_is_better", True))
            behind = ours < best if higher else ours > best
            if not behind:
                continue
            signals.append(_signal(
                producer=self.name, provenance=self.provenance, now=now,
                name=f"benchmark gap: {dept_name} "
                     f"{bench.get('metric', 'score')} {ours:g} vs best "
                     f"{best:g} ({bench.get('best_name', 'best existing')})",
                kind=SignalKind.TECHNIQUE,
                external_id=f"bench:{dept_name}:"
                            f"{bench.get('metric', 'score')}",
                summary=(f"{dept_name} trails the best existing thing "
                         f"on {bench.get('metric', 'score')}: ours "
                         f"{ours:g}, best {best:g}. Surpass it, do not "
                         f"match it."),
                capabilities=(f"surpass {bench.get('metric', 'score')}",),
                departments=(dept_name,),
                evidence=tuple(bench.get("evidence", ())),
                maturity=Maturity.STABLE, trust=0.85, cost=0.5))
        self.last_scan = {"uncovered_wants": uncovered_total,
                          "benchmarks": len(self._benchmarks)}
        return ctx.cap(signals)


# ------------------------------------------------------ live plug-in

class LiveFetcherProducer:
    """Adapter: a live fetcher (changelog / layer tracker / provider
    page) plugs into the producer interface.  The integrator supplies
    ``fetch``; nothing registers this automatically and the radar
    itself never opens a socket."""

    provenance = PROVENANCE_LIVE

    def __init__(self, name: str,
                 fetch: Callable[[], Iterable[Signal | Mapping[str, Any]]],
                 *, trust: float = 0.6) -> None:
        self.name = f"live:{name}"
        self._fetch = fetch
        self._trust = trust
        self.last_scan: dict[str, Any] = {}

    def produce(self, ctx: ProducerContext) -> list[Signal]:
        now = ctx.clock()
        out = []
        for item in self._fetch():
            signal = item if isinstance(item, Signal) else Signal.from_dict(
                dict(item), source=self.name, now=now)
            out.append(signal)
        # Wave 23: concrete fetchers report their own scan counts /
        # per-item errors; surface them instead of flattening to a
        # fetched count (partial failure must stay visible).
        scan = dict(getattr(self._fetch, "last_scan", {}) or {})
        scan["fetched"] = len(out)
        errors = getattr(self._fetch, "errors", None)
        if errors:
            scan.setdefault("errors_detail", list(errors))
        self.last_scan = scan
        return ctx.cap(out)


def default_producers() -> list[Any]:
    """The code-side producer set.  Live fetchers are added by the
    integrator, never by default."""
    return [StaleAssumptionProducer(), DependencyDriftProducer(),
            PlatformMatrixProducer(), DepartmentBenchmarkProducer()]


# ------------------------------------------------------------- runner

def run_producers(radar: TechRadar, producers: Iterable[Any], *,
                  ctx: Optional[ProducerContext] = None,
                  gate_hook: Optional[Callable[[Signal, Any],
                                               Optional[Mapping[str, Any]]]]
                  = None,
                  auto_prototype: bool = False) -> dict[str, Any]:
    """Run producers into the radar: dedupe via the ledger, evaluate,
    audit assumptions, optional eval-gate hook per new signal.
    Producer failures are reported, never swallowed, and never stop
    the other producers."""
    ctx = ctx or ProducerContext(radar=radar)
    if ctx.radar is None:
        ctx.radar = radar
    report: dict[str, Any] = {"producers": {}, "new": 0,
                              "duplicates": 0, "emitted": 0,
                              "errors": [], "gate_hook": []}
    for producer in producers:
        entry: dict[str, Any] = {"emitted": 0, "new": 0,
                                 "duplicates": 0, "error": None,
                                 "provenance": getattr(
                                     producer, "provenance", "unknown"),
                                 "scan": {}}
        try:
            signals = list(producer.produce(ctx))
        except Exception as exc:  # surfaced, other producers continue
            entry["error"] = repr(exc)
            report["errors"].append({"producer": producer.name,
                                     "error": repr(exc)})
            radar.ledger.append("producer_error",
                                {"producer": producer.name,
                                 "error": repr(exc)})
            report["producers"][producer.name] = entry
            continue
        entry["scan"] = dict(getattr(producer, "last_scan", {}) or {})
        for signal in signals:
            entry["emitted"] += 1
            outcome = radar.ingest(signal,
                                   auto_prototype=auto_prototype)
            if outcome["duplicate"]:
                entry["duplicates"] += 1
            else:
                entry["new"] += 1
                if gate_hook is not None:
                    verdict = gate_hook(signal, outcome["evaluation"])
                    if verdict is not None:
                        record = {"signal_id": signal.id,
                                  "producer": producer.name,
                                  **dict(verdict)}
                        report["gate_hook"].append(record)
                        radar.ledger.append("producer_gate_hook", record)
        radar.ledger.append("producer_run",
                            {"producer": producer.name, **entry})
        report["producers"][producer.name] = entry
        report["emitted"] += entry["emitted"]
        report["new"] += entry["new"]
        report["duplicates"] += entry["duplicates"]
    return report


# ------------------------------------------- ladder inputs + one-shot

def ladder_inputs(radar: TechRadar, *, now: Optional[float] = None
                  ) -> dict[str, Any]:
    """The tech-radar inputs the capability ladder's velocity verdict
    consumes: open stale/contradicted assumptions + adoption lags of
    stable/GA signals not yet adopted.  Real counts from this radar,
    never invented."""
    now = time.time() if now is None else now
    radar.audit_assumptions(now=now)
    stale = sum(1 for a in radar.assumptions.all()
                if a.status in ("stale", "contradicted"))
    lags = []
    for signal in radar.signals.values():
        if signal.maturity not in (Maturity.STABLE, Maturity.GA):
            continue
        evaluation = radar.evaluations.get(signal.id)
        if evaluation is not None and \
                evaluation.verdict is Verdict.ADOPTED:
            continue
        # Only externally-dated availability counts as adoption lag;
        # a local producer signal discovered just now has no lag --
        # inventing 0.0 samples would dilute the velocity verdict.
        since = signal.published_at
        if since:
            lags.append(round(max(0.0, (now - since) / 86400.0), 4))
    return {"stale_assumptions": stale,
            "adoption_lags_days": lags,
            "signals": len(radar.signals),
            "generated_at": now,
            "provenance": PROVENANCE_LOCAL}


def write_ladder_inputs(radar: TechRadar, path: Path | str, *,
                        now: Optional[float] = None) -> dict[str, Any]:
    payload = ladder_inputs(radar, now=now)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2) + "\n",
                   encoding="utf-8")
    tmp.replace(target)  # atomic: ladder never reads a torn file
    return payload


def run_local_producers(*, repo_root: Optional[Path | str] = None,
                        nm_home: Optional[Path | str] = None,
                        state_dir: Optional[Path | str] = None,
                        radar: Optional[TechRadar] = None,
                        producers: Optional[Iterable[Any]] = None,
                        budget: Optional[int] = 200,
                        owner_override: bool = False,
                        gate_hook: Optional[Callable] = None,
                        clock: Callable[[], float] = time.time,
                        ) -> dict[str, Any]:
    """One full code-side producer cycle against the durable radar:
    produce -> dedupe/evaluate/audit -> write ladder inputs.  This is
    what the idle job and the daily ladder tick call."""
    state = Path(state_dir) if state_dir else default_state_dir(nm_home)
    radar = radar or TechRadar(ledger_path=state / "ledger.jsonl",
                               clock=clock)
    ctx = ProducerContext(
        repo_root=Path(repo_root) if repo_root else _REPO_ROOT,
        clock=clock, radar=radar, budget=budget,
        owner_override=owner_override)
    report = run_producers(radar, producers or default_producers(),
                           ctx=ctx, gate_hook=gate_hook)
    inputs = write_ladder_inputs(radar, state / "inputs.json",
                                 now=clock())
    report["ladder_inputs"] = inputs
    report["state_dir"] = str(state)
    report["health"] = radar.health()
    return report


# ------------------------------------------------------------ idle

def producer_idle_schedule(*, repo_root: Optional[Path | str] = None,
                           nm_home: Optional[Path | str] = None,
                           interval_s: float = 86400.0) -> list[Any]:
    """Labelled idle-farm spec for the producer cycle: daily-cadence
    learning work, cooperative (yields between producers), preemptible
    for owner work.  Labelled useful work only -- it produces real
    signals and the ladder inputs file."""
    from .idle import IdleScheduleSpec

    def make_work() -> Iterator[dict[str, Any]]:
        yield {"job": "tech_radar_producers", "stage": "start"}
        state = default_state_dir(nm_home)
        radar = TechRadar(ledger_path=state / "ledger.jsonl")
        ctx = ProducerContext(
            repo_root=Path(repo_root) if repo_root else _REPO_ROOT,
            radar=radar)
        for producer in default_producers():
            yield {"job": "tech_radar_producers",
                   "stage": f"producer:{producer.name}"}
            sub = run_producers(radar, [producer], ctx=ctx)
            yield {"job": "tech_radar_producers",
                   "stage": f"done:{producer.name}",
                   "new": sub["new"], "duplicates": sub["duplicates"]}
        inputs = write_ladder_inputs(radar, state / "inputs.json")
        yield {"job": "tech_radar_producers", "stage": "done",
               "ladder_inputs": inputs}

    return [IdleScheduleSpec(
        name="tech_radar_producers", category="learning",
        label="idle:learning:tech_radar:producers",
        interval_s=interval_s,
        description="tech radar code-side producers: stale-assumption "
                    "audit, dependency drift, platform matrix gaps, "
                    "department benchmark gaps -> signals + ladder "
                    "inputs",
        make_work=make_work)]
