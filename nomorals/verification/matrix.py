"""Capability verification matrix — what is proven, what is not, honestly.

The organ answers one question across every capability surface the
system claims: *has this actually been verified, and what is the
evidence?*  It seeds rows from real sources already in the repo and
never invents verification:

* **llm** — ``nomorals/llm/STATUS.md`` (the generated provider status
  table) cross-checked against the ``Verification(...)`` records in
  ``nomorals/llm/providers/registry.py``, parsed with :mod:`ast`
  (no provider module is imported).  If the two sources disagree the
  row is demoted to ``unknown`` and the conflict is stated in the
  evidence — a disagreement is not verification.
* **voice** — backend tables parsed from ``nomorals/voice/tts.py``
  (``BACKEND_CAPABILITIES`` / ``_BACKENDS``) and
  ``nomorals/voice/stt.py`` (``_STT_BACKENDS``).  Presence in a table
  proves the backend is *declared*, not that it runs: seeded
  ``unknown``.
* **media** — backend tuples parsed from
  ``nomorals/media/videogen/registry.py``, ``.../directed/lipsync.py``
  and ``nomorals/media/vocals.py``.  Seeded ``unknown`` for the same
  reason.
* **bridge** — binaries actually present under ``bridge/bin/`` plus
  whether their source tree is present.  Presence on disk is measured
  at matrix-build time and stated as such; it is not a functional
  check, so seeded ``unknown``.
* **tools** — the pinned census claim in ``tests/registry_census.py``
  (``TOOL_CENSUS`` and friends, AST-parsed).  The live count is a
  separate field that stays ``None`` / ``unknown-until-measured``
  until someone measures it and records the result; this module does
  not import the tool registry to count it.

Statuses are exactly: ``verified_live`` (real traffic / live probe
recorded), ``docs_verified`` (vendor docs or an offline conformance
suite only — explicitly not live), ``unverified`` (a source states no
verification is recorded), ``unknown`` (no verification record found
at all).  ``unverified`` vs ``unknown`` is a real distinction: the
first is a stated absence, the second is silence.

The organ is run as a verification studio — a small corporation
with explicit departments, each a real stage of the pipeline, each
inspectable in the summary output:

* **Intake & Seeding** — one specialist per domain (llm, voice,
  media, bridge, tools), each owning its sources and its honesty
  rule for what those sources can and cannot prove.
* **Records & Ledger** — owns the NM_HOME ledger: recorded checks
  only, atomic writes, corrupt-ledger refusal.
* **Evidence QA** — the quality bar.  Audits every row after intake
  and records have had their say; a verified mark without evidence
  (or, for live, without a stated date) is demoted to ``unknown``
  and the demotion is reported, never silent.  Source conflicts
  were already demoted at intake; QA is the second gate.
* **Direction & Gaps** — ranks what to verify next (stated-
  unverified before silence before docs-only, weighted by domain
  risk) and names the weakest domains, so effort goes where the
  danger is.

The pipeline — intake → records → evidence QA → direction →
summary — is emitted with per-stage counts in every summary, so
the studio's operation can be audited, not just its conclusions.

Owner/agent-recorded verifications persist to a JSON ledger under
``NM_HOME`` (``<NM_HOME>/verification/ledger.json``).  Recording is
the only write this organ performs, and it is gated: a row may be
marked ``verified_live`` / ``docs_verified`` only when the caller
passes in an explicit check ``result="passed"`` plus a non-empty
evidence note.  A failed check can be recorded (as
``unverified``/``unknown``) but can never mark anything verified.
Nothing here auto-marks, infers, or upgrades a status.
"""

from __future__ import annotations

import ast
import json
import os
import tempfile
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable

__all__ = [
    "STATUSES",
    "DOMAINS",
    "DEPARTMENTS",
    "Row",
    "org_chart",
    "run_evidence_qa",
    "department_report",
    "repo_root",
    "seed_rows",
    "ledger_path",
    "load_ledger",
    "record_verification",
    "build_matrix",
    "summarize",
    "gaps",
    "render_human",
    "render_gaps",
    "register_domain",
    "registered_domains",
    "ledger_history",
    "ledger_stats",
    "compact_ledger",
    "query_rows",
    "diff_matrices",
    "stale_after_days",
    "clear_seed_cache",
]

STATUSES = ("verified_live", "docs_verified", "unverified", "unknown")
DOMAINS = ("llm", "voice", "media", "bridge", "tools")

#: Gap severity: a stated-unverified capability outranks silence,
#: which outranks docs-only.  Verified-live is never a gap.
_SEVERITY = {"unverified": 3, "unknown": 2, "docs_verified": 1,
             "verified_live": 0}

#: How much an unverified row in each domain endangers the whole
#: system (the brain's model rung first, then the bridges that carry
#: owner traffic, then the tool surface claim).
_DOMAIN_WEIGHT = {"llm": 3, "bridge": 2, "tools": 2, "voice": 1,
                  "media": 1}

_RISK = {
    "llm": ("router may select a provider whose auth, model ids, or "
            "wire shape have never survived a real call; failure "
            "surfaces mid-conversation as a dead rung"),
    "voice": ("backend may be uninstalled, model-less, or broken on "
              "this machine; failure surfaces when speech is "
              "requested, not before"),
    "media": ("backend may lack weights, VRAM, or a working pipeline "
              "on this machine; failure surfaces mid-render"),
    "bridge": ("binary presence proves nothing about pairing, "
               "protocol drift, or message round-trips; failure "
               "surfaces as silently dropped owner traffic"),
    "tools": ("the published tool count may have drifted from the "
              "live registry; every surface quoting it inherits "
              "the error"),
}


#: Owner-registered domains: name -> {seeder, risk, weight}.
#: The built-in five are the seeded charter; the owner may teach
#: the studio new domains without limit (truly free), and recorded
#: verifications validate against built-in + registered alike.
_REGISTERED_DOMAINS: dict[str, dict[str, Any]] = {}
_registry_lock = threading.Lock()


def registered_domains() -> tuple[str, ...]:
    """Built-in + owner-registered domain names, charter first."""
    with _registry_lock:
        extra = tuple(_REGISTERED_DOMAINS)
    return DOMAINS + tuple(d for d in extra if d not in DOMAINS)


def register_domain(name: str, seeder: Any, *, risk: str = "",
                    weight: int = 1) -> str:
    """Register (or replace) a verification domain.

    ``seeder(root: Path) -> list[Row]`` runs on the parallel intake
    lanes with error isolation like every built-in specialist.
    """
    name = (name or "").strip().lower()
    if not name or not callable(seeder):
        raise ValueError("register_domain needs a name and a "
                         "callable seeder(root) -> list[Row]")
    with _registry_lock:
        _REGISTERED_DOMAINS[name] = {
            "seeder": seeder, "risk": risk or _RISK.get(name, ""),
            "weight": max(0, int(weight))}
    clear_seed_cache()
    _record("register_domain", True, detail=f"domain={name}")
    return name


def stale_after_days() -> int:
    """Days after which a verified mark needs re-verification.

    ``NM_VERIFICATION_STALE_DAYS`` (default 90; owner ``0`` =
    never stale, unlimited).  A verification from last year is
    evidence about last year — the matrix must say so.
    """
    try:
        return max(0, int(os.environ.get(
            "NM_VERIFICATION_STALE_DAYS", "90")))
    except ValueError:
        return 90


def _record(action: str, success: bool, *, detail: str = "",
            latency_ms: float | None = None,
            status: str | None = None) -> None:
    """Department-learning wiring, fail-open (lazy: no cycle)."""
    try:
        from .department import record_outcome

        record_outcome(action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception:  # noqa: BLE001 — learning never breaks records
        pass


# ── the studio: departments, specialists, quality bar ────────────────
#
# Every specialist names the real code that does its job — the org
# chart is a map of this module, not decoration.  Intake specialists
# own a domain, its sources, and the honesty rule bounding what
# those sources can prove.

DEPARTMENTS: tuple[dict[str, Any], ...] = (
    {
        "id": "intake",
        "name": "Intake & Seeding",
        "mandate": ("seed one row per claimed capability from real "
                    "repo sources only; never import the heavy "
                    "subsystems, never invent verification"),
        "specialists": (
            {
                "role": "llm specialist",
                "domain": "llm",
                "code": "_llm_rows",
                "sources": ("nomorals/llm/STATUS.md",
                            "nomorals/llm/providers/registry.py"),
                "honesty_rule": ("STATUS.md and the providers "
                                 "registry must agree; a conflict "
                                 "demotes the row to unknown"),
            },
            {
                "role": "voice specialist",
                "domain": "voice",
                "code": "_voice_rows",
                "sources": ("nomorals/voice/tts.py",
                            "nomorals/voice/stt.py"),
                "honesty_rule": ("a declared backend table proves "
                                 "declaration, not that the backend "
                                 "runs on this machine"),
            },
            {
                "role": "media specialist",
                "domain": "media",
                "code": "_media_rows",
                "sources": ("nomorals/media/videogen/registry.py",
                            "nomorals/media/directed/lipsync.py",
                            "nomorals/media/vocals.py"),
                "honesty_rule": ("a declared backend tuple proves "
                                 "declaration, not weights, VRAM, "
                                 "or a working pipeline here"),
            },
            {
                "role": "bridge specialist",
                "domain": "bridge",
                "code": "_bridge_rows",
                "sources": ("bridge/bin/", "bridge/gobridge/",
                            "bridge/desktopbridge/"),
                "honesty_rule": ("binary + source presence is "
                                 "measured and stated as presence; "
                                 "it is not a pairing or "
                                 "round-trip verification"),
            },
            {
                "role": "tools specialist",
                "domain": "tools",
                "code": "_tool_rows",
                "sources": ("tests/registry_census.py",),
                "honesty_rule": ("the pinned census is a claim; the "
                                 "live count stays "
                                 "unknown-until-measured"),
            },
        ),
    },
    {
        "id": "records",
        "name": "Records & Ledger",
        "mandate": ("own every recorded check: the only write the "
                    "studio performs, gated on an explicit result "
                    "plus evidence, persisted atomically under "
                    "NM_HOME"),
        "specialists": (
            {
                "role": "ledger keeper",
                "code": "record_verification / load_ledger",
                "sources": ("<NM_HOME>/verification/ledger.json",),
                "honesty_rule": ("verified marks require a passed "
                                 "check passed in by the caller; "
                                 "nothing is auto-marked, and a "
                                 "corrupt ledger blocks appends "
                                 "instead of being emptied"),
            },
            {
                "role": "overlay clerk",
                "code": "_apply_ledger",
                "sources": ("ledger entries", "seeded rows"),
                "honesty_rule": ("latest recorded entry wins, but "
                                 "the seed status it replaced stays "
                                 "on the row for audit"),
            },
        ),
    },
    {
        "id": "evidence_qa",
        "name": "Evidence QA",
        "mandate": ("the quality bar: audit every row after intake "
                    "and records; demote any verified mark that "
                    "cannot show its evidence, and report every "
                    "demotion"),
        "specialists": (
            {
                "role": "no-invention auditor",
                "code": "run_evidence_qa",
                "sources": ("all rows",),
                "honesty_rule": ("verified_live requires evidence "
                                 "and a stated last-verified date; "
                                 "docs_verified requires evidence; "
                                 "anything else is demoted to "
                                 "unknown, loudly"),
            },
            {
                "role": "status classifier",
                "code": "run_evidence_qa",
                "sources": ("all rows",),
                "honesty_rule": ("statuses are exactly verified_live "
                                 "| docs_verified | unverified | "
                                 "unknown; unverified/unknown rows "
                                 "carry no last-verified date"),
            },
        ),
    },
    {
        "id": "direction",
        "name": "Direction & Gaps",
        "mandate": ("decide what the studio verifies next: rank "
                    "every gap by severity and domain risk, name "
                    "the weakest domains, hand each gap its exact "
                    "how-to-verify"),
        "specialists": (
            {
                "role": "gap ranker",
                "code": "gaps",
                "sources": ("QA-passed rows",),
                "honesty_rule": ("stated-unverified outranks "
                                 "silence, silence outranks "
                                 "docs-only; verified_live is "
                                 "never a gap"),
            },
            {
                "role": "summary editor",
                "code": "summarize / render_human",
                "sources": ("QA-passed rows", "department report"),
                "honesty_rule": ("counts are derived from the rows "
                                 "in hand, weakest domains first; "
                                 "the pipeline that produced them "
                                 "is printed with the numbers"),
            },
        ),
    },
)


def org_chart() -> list[dict[str, Any]]:
    """The studio's departments and specialists, as data (a deep
    copy — callers may annotate their copy, never the charter)."""
    return json.loads(json.dumps(DEPARTMENTS))


@dataclass
class Row:
    """One capability and the honest state of its verification."""

    name: str
    domain: str
    status: str  # one of STATUSES
    evidence: str
    last_verified: str = ""  # date as stated by the source, "" if none
    how_to_verify: str = ""
    risk: str = ""
    source: str = ""  # repo-relative file the seed came from
    origin: str = "seed"  # "seed" | "ledger" (owner/agent-recorded)
    extra: dict[str, Any] = field(default_factory=dict)
    age_days: int | None = None  # since last_verified, when dated
    stale: bool = False  # verified, but older than the stale window

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def repo_root() -> Path:
    """The checkout root (this file is ``nomorals/verification/``)."""
    return Path(__file__).resolve().parents[2]


def _record_cmd(domain: str, name: str, status: str = "verified_live") -> str:
    return (f"nm verify-matrix record --domain {domain} --name {name} "
            f"--status {status} --result passed "
            f"--evidence '<what you ran and what you saw>'")


# ── AST helpers (parse, never import the heavy modules) ──────────────


def _parse(path: Path) -> ast.Module | None:
    try:
        return ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError):
        return None


def _assigned_value(tree: ast.Module, varname: str) -> ast.expr | None:
    """The value node of the first module-level ``varname = ...``."""
    for node in tree.body:
        targets: list[ast.expr] = []
        value: ast.expr | None = None
        if isinstance(node, ast.Assign):
            targets, value = list(node.targets), node.value
        elif isinstance(node, ast.AnnAssign):
            targets, value = [node.target], node.value
        if value is not None and any(
                isinstance(t, ast.Name) and t.id == varname
                for t in targets):
            return value
    return None


def _dict_str_keys(value: ast.expr | None) -> list[str]:
    if not isinstance(value, ast.Dict):
        return []
    return [k.value for k in value.keys
            if isinstance(k, ast.Constant) and isinstance(k.value, str)]


def _tuple_strs(value: ast.expr | None) -> list[str]:
    if not isinstance(value, (ast.Tuple, ast.List)):
        return []
    return [e.value for e in value.elts
            if isinstance(e, ast.Constant) and isinstance(e.value, str)]


def _tuple_first_strs(value: ast.expr | None) -> list[str]:
    """First element of each tuple in a tuple-of-tuples table."""
    if not isinstance(value, (ast.Tuple, ast.List)):
        return []
    out: list[str] = []
    for elt in value.elts:
        if isinstance(elt, (ast.Tuple, ast.List)) and elt.elts:
            first = elt.elts[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                out.append(first.value)
    return out


def _subscript_assign_keys(tree: ast.Module, varname: str) -> list[str]:
    """Keys from ``varname["x"] = ...`` module-level statements."""
    out: list[str] = []
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if (isinstance(target, ast.Subscript)
                    and isinstance(target.value, ast.Name)
                    and target.value.id == varname
                    and isinstance(target.slice, ast.Constant)
                    and isinstance(target.slice.value, str)):
                out.append(target.slice.value)
    return out


def _int_constant(tree: ast.Module, varname: str) -> int | None:
    value = _assigned_value(tree, varname)
    if isinstance(value, ast.Constant) and isinstance(value.value, int):
        return value.value
    return None


# ── llm seeding: STATUS.md table × providers registry ────────────────

_STATUS_WORDS = {
    "verified live": "verified_live",
    "docs-verified only": "docs_verified",
    "conformance suite": "docs_verified",  # offline suite, not live
    "not verified": "unverified",
}
_REGISTRY_STATUS = {
    "live": "verified_live",
    "docs": "docs_verified",
    "conformance": "docs_verified",  # offline suite, not live
    "unverified": "unverified",
}


def _parse_status_md(text: str) -> dict[str, dict[str, str]]:
    """Provider rows from the STATUS.md markdown table."""
    rows: dict[str, dict[str, str]] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("|") or "---" in line:
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 9 or cells[0] == "Provider":
            continue
        rows[cells[0]] = {
            "class": cells[1].strip("`"),
            "transport": cells[2],
            "verified": cells[6],
            "when": "" if cells[7] == "—" else cells[7],
            "how": cells[8],
        }
    return rows


def _parse_provider_registry(tree: ast.Module) -> dict[str, dict[str, str]]:
    """``{provider_id: {status, when, how}}`` from ProviderSpec calls."""
    out: dict[str, dict[str, str]] = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "ProviderSpec"):
            continue
        kwargs = {kw.arg: kw.value for kw in node.keywords if kw.arg}

        def _str(key: str, kw: dict[str, ast.expr] = kwargs) -> str:
            value = kw.get(key)
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                return value.value
            return ""

        provider_id = _str("id")
        if not provider_id:
            continue
        verification: dict[str, str] = {}
        vnode = kwargs.get("verification")
        if isinstance(vnode, ast.Call):
            vkwargs = {kw.arg: kw.value for kw in vnode.keywords if kw.arg}
            for key in ("status", "when", "how"):
                value = vkwargs.get(key)
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    verification[key] = value.value
        out[provider_id] = verification
    return out


def _llm_rows(root: Path) -> list[Row]:
    status_path = root / "nomorals" / "llm" / "STATUS.md"
    registry_path = root / "nomorals" / "llm" / "providers" / "registry.py"
    from_md: dict[str, dict[str, str]] = {}
    try:
        from_md = _parse_status_md(status_path.read_text(encoding="utf-8"))
    except OSError:
        from_md = {}
    tree = _parse(registry_path)
    from_registry = _parse_provider_registry(tree) if tree else {}

    rows: list[Row] = []
    for name in sorted(set(from_md) | set(from_registry)):
        md = from_md.get(name)
        reg = from_registry.get(name)
        md_status = _STATUS_WORDS.get(md["verified"]) if md else None
        reg_status = (_REGISTRY_STATUS.get(reg.get("status", ""))
                      if reg else None)
        when = (md or {}).get("when", "") or (reg or {}).get("when", "")
        how = (md or {}).get("how", "") or (reg or {}).get("how", "")
        sources = []
        if md:
            sources.append("nomorals/llm/STATUS.md")
        if reg is not None:
            sources.append("nomorals/llm/providers/registry.py")

        if md_status and reg_status and md_status != reg_status:
            # Sources disagree: that is not verification of anything.
            status = "unknown"
            evidence = (
                f"CONFLICT: STATUS.md says {md['verified']!r} "
                f"({md_status}) but providers/registry.py says "
                f"{reg.get('status')!r} ({reg_status}); demoted to "
                f"unknown until reconciled. Recorded how: {how}")
            when = ""
        else:
            status = md_status or reg_status or "unknown"
            evidence = f"{how} [source: {', '.join(sources)}"
            if when:
                evidence += f"; stated when: {when}"
            evidence += "]"
            if status == "docs_verified" and (
                    "conformance" in (md or {}).get("verified", "")
                    or (reg or {}).get("status") == "conformance"):
                evidence += (" — offline conformance suite only; "
                             "explicitly not a live verification")
        if status != "verified_live":
            when = when if status == "docs_verified" else ""
        rows.append(Row(
            name=name, domain="llm", status=status, evidence=evidence,
            last_verified=when,
            how_to_verify=(
                f"make one real chat call through {name} with its "
                f"credential configured (offline pre-check: "
                f"`python -m pytest "
                f"tests/test_llm_provider_conformance.py -q`), then "
                f"record it: {_record_cmd('llm', name)}"),
            risk=_RISK["llm"],
            source="; ".join(sources),
            extra={"transport": (md or {}).get("transport", ""),
                   "provider_class": (md or {}).get("class", "")},
        ))
    return rows


# ── voice / media seeding: declared backend tables ───────────────────


def _table_rows(root: Path, rel: str, domain: str, prefix: str,
                varnames: Iterable[str], *, first_of_tuples: bool = False,
                check: str) -> list[Row]:
    tree = _parse(root / rel)
    if tree is None:
        return [Row(
            name=f"{prefix}:<unreadable>", domain=domain,
            status="unknown",
            evidence=f"{rel} could not be read/parsed at matrix-build "
                     f"time; no backend table seeded from it",
            how_to_verify=f"restore/read {rel}, then re-run "
                          f"`nm verify-matrix summary`",
            risk=_RISK[domain], source=rel)]
    names: list[str] = []
    for varname in varnames:
        value = _assigned_value(tree, varname)
        found = (_tuple_first_strs(value) if first_of_tuples
                 else _dict_str_keys(value) or _tuple_strs(value))
        found += _subscript_assign_keys(tree, varname)
        for found_name in found:
            if found_name not in names:
                names.append(found_name)
    return [Row(
        name=f"{prefix}:{name}", domain=domain, status="unknown",
        evidence=(f"declared in the backend table in {rel}; no "
                  f"verification record found in that source — "
                  f"declaration is not proof it runs here"),
        how_to_verify=(f"{check.format(name=name)}, then record it: "
                       f"{_record_cmd(domain, f'{prefix}:{name}')}"),
        risk=_RISK[domain], source=rel,
    ) for name in names]


def _voice_rows(root: Path) -> list[Row]:
    rows = _table_rows(
        root, "nomorals/voice/tts.py", "voice", "tts",
        ("BACKEND_CAPABILITIES", "_BACKENDS"),
        check="synthesize one real line with the {name} TTS backend "
              "on this machine and listen to / measure the output")
    rows += _table_rows(
        root, "nomorals/voice/stt.py", "voice", "stt",
        ("_STT_BACKENDS",),
        check="transcribe one real audio clip with the {name} STT "
              "backend on this machine and check the transcript")
    return rows


def _media_rows(root: Path) -> list[Row]:
    rows = _table_rows(
        root, "nomorals/media/videogen/registry.py", "media",
        "videogen", ("BACKENDS",),
        check="render one real clip with the {name} videogen backend "
              "on this machine and inspect the output file")
    rows += _table_rows(
        root, "nomorals/media/directed/lipsync.py", "media",
        "lipsync", ("BACKENDS",),
        check="run one real lip-sync pass with the {name} backend on "
              "this machine and inspect the output")
    rows += _table_rows(
        root, "nomorals/media/vocals.py", "media", "vocals",
        ("VOCAL_BACKENDS",), first_of_tuples=True,
        check="render one real vocal with the {name} backend on this "
              "machine and listen to / measure the output")
    return rows


# ── bridge seeding: binary presence + source presence ────────────────

_BRIDGE_SOURCE = {
    "whatsapp": "bridge/gobridge",
    "desktop": "bridge/desktopbridge",
}


def _bridge_rows(root: Path) -> list[Row]:
    bin_dir = root / "bridge" / "bin"
    try:
        binaries = sorted(p for p in bin_dir.iterdir() if p.is_file())
    except OSError:
        binaries = []
    if not binaries:
        return [Row(
            name="bridge_binaries", domain="bridge", status="unknown",
            evidence="no binaries found under bridge/bin/ at "
                     "matrix-build time (measured this run)",
            how_to_verify="build the bridges (bridge/gobridge/build.sh) "
                          "and complete one real message round-trip, "
                          f"then record it: "
                          f"{_record_cmd('bridge', 'bridge_binaries')}",
            risk=_RISK["bridge"], source="bridge/bin/")]
    rows: list[Row] = []
    for binary in binaries:
        stem = binary.name.split("-")[0]
        source_rel = _BRIDGE_SOURCE.get(stem, "")
        source_present = bool(source_rel) and (root / source_rel).is_dir()
        try:
            size = binary.stat().st_size
            executable = os.access(binary, os.X_OK)
        except OSError:
            size, executable = -1, False
        rows.append(Row(
            name=binary.name, domain="bridge", status="unknown",
            evidence=(
                f"binary present at bridge/bin/{binary.name} "
                f"({size} bytes, executable={executable}; measured "
                f"this run); source tree "
                f"{source_rel or '<unmapped>'} "
                f"{'present' if source_present else 'NOT present'}; "
                f"presence is not a functional verification — no "
                f"pairing/round-trip record found"),
            how_to_verify=(
                f"start bridge/bin/{binary.name}, pair it, and "
                f"complete one real message round-trip end to end, "
                f"then record it: "
                f"{_record_cmd('bridge', binary.name)}"),
            risk=_RISK["bridge"], source=f"bridge/bin/{binary.name}",
            extra={"size_bytes": size, "executable": executable,
                   "source_tree": source_rel,
                   "source_present": source_present},
        ))
    return rows


# ── tools seeding: census claim vs (unmeasured) live count ───────────


def _tool_rows(root: Path) -> list[Row]:
    rel = "tests/registry_census.py"
    tree = _parse(root / rel)
    claims: dict[str, int | None] = {}
    if tree is not None:
        for varname in ("TOOL_CENSUS", "NEEDS_BRAIN_CENSUS",
                        "CONTROL_COMMAND_CENSUS",
                        "PUBLIC_COMMAND_CENSUS", "SCHEMA_VERSION"):
            claims[varname] = _int_constant(tree, varname)
    claimed = claims.get("TOOL_CENSUS")
    evidence = (
        f"pinned census claim TOOL_CENSUS={claimed} in {rel} "
        f"(AST-parsed this run; other claims: "
        + ", ".join(f"{k}={v}" for k, v in claims.items()
                    if k != "TOOL_CENSUS")
        + "); the live registry was NOT built by this organ, so the "
          "live count is unknown-until-measured — the claim is not "
          "treated as verified")
    return [Row(
        name="tool_registry_census", domain="tools", status="unknown",
        evidence=evidence,
        how_to_verify=(
            "measure the live registry on a full machine: "
            "`python -c \"from nomorals.tools.registry import "
            "ToolRegistry; print(len(ToolRegistry()"
            ".register_builtins()._tools))\"` and compare against "
            f"the claim, then record it: "
            f"{_record_cmd('tools', 'tool_registry_census')}"),
        risk=_RISK["tools"], source=rel,
        extra={"claimed_tool_count": claimed,
               "live_tool_count": None,
               "live_count_status": "unknown-until-measured",
               "claims": claims},
    )]


_SEED_SOURCES = (
    "nomorals/llm/STATUS.md", "nomorals/llm/providers/registry.py",
    "nomorals/voice/tts.py", "nomorals/voice/stt.py",
    "nomorals/media/videogen/registry.py",
    "nomorals/media/directed/lipsync.py", "nomorals/media/vocals.py",
    "tests/registry_census.py",
)
_seed_cache: dict[str, Any] = {"signature": None, "rows": None}
_seed_cache_lock = threading.Lock()


def _seed_signature(base: Path) -> tuple:
    parts = []
    for rel in _SEED_SOURCES:
        try:
            stat = (base / rel).stat()
            parts.append((rel, stat.st_mtime_ns, stat.st_size))
        except OSError:
            parts.append((rel, None, None))
    try:
        bridge = tuple(sorted(
            (p.name, p.stat().st_size)
            for p in (base / "bridge" / "bin").iterdir() if p.is_file()))
    except OSError:
        bridge = ()
    with _registry_lock:
        domains = tuple(sorted(_REGISTERED_DOMAINS))
    return (str(base), tuple(parts), bridge, domains)


def clear_seed_cache() -> None:
    """Drop the seed cache (recovery / owner-forced re-seed)."""
    with _seed_cache_lock:
        _seed_cache.update(signature=None, rows=None)


def _intake_specialists() -> list[tuple[str, Any]]:
    specialists: list[tuple[str, Any]] = [
        ("llm", _llm_rows), ("voice", _voice_rows),
        ("media", _media_rows), ("bridge", _bridge_rows),
        ("tools", _tool_rows)]
    with _registry_lock:
        specialists += [(name, spec["seeder"])
                        for name, spec in _REGISTERED_DOMAINS.items()
                        if name not in DOMAINS]
    return specialists


def seed_rows(root: Path | None = None, *,
              use_cache: bool = True) -> list[Row]:
    """All seeded rows from repo sources.  Read-only; no imports of
    the heavy subsystems, no network, no registry build.

    Intake specialists run on parallel lanes (registry order
    preserved — per-key ordering), one specialist's crash becomes
    an honest ``unknown`` row instead of sinking the matrix, and
    results cache on the source files' (mtime, size) signature so
    repeat summaries do not re-parse the repo.  Cached rows are
    deep copies: callers mutate rows (ledger overlay, QA) and must
    never poison the cache.
    """
    base = Path(root) if root is not None else repo_root()
    signature = _seed_signature(base) if use_cache else None
    if use_cache:
        with _seed_cache_lock:
            if _seed_cache["signature"] == signature \
                    and _seed_cache["rows"] is not None:
                return [Row(**{**r.to_dict(),
                               "extra": dict(r.extra)})
                        for r in _seed_cache["rows"]]
    specialists = _intake_specialists()

    def _run(spec: tuple[str, Any]) -> list[Row]:
        domain, seeder = spec
        try:
            return list(seeder(base))
        except Exception as exc:  # noqa: BLE001 — isolation, honest row
            _record("seed_domain", False,
                    detail=f"errored: domain={domain} "
                           f"{type(exc).__name__}: {exc}",
                    status="errored")
            return [Row(
                name=f"{domain}:<seeder-error>", domain=domain,
                status="unknown",
                evidence=f"intake specialist for {domain} failed: "
                         f"{type(exc).__name__}: {exc}; no rows "
                         f"seeded from it this run",
                how_to_verify="fix the seeder/source, then re-run "
                              "`nm verify-matrix summary`",
                risk=_RISK.get(domain, ""), source="intake")]

    try:
        from .department import parallel_map

        per_domain = parallel_map(_run, specialists)
    except Exception:  # noqa: BLE001 — lanes are an accelerator
        per_domain = [_run(spec) for spec in specialists]
    rows = [row for domain_rows in per_domain for row in domain_rows]
    if use_cache:
        with _seed_cache_lock:
            _seed_cache.update(
                signature=signature,
                rows=[Row(**{**r.to_dict(), "extra": dict(r.extra)})
                      for r in rows])
    return rows


# ── the ledger: owner/agent-recorded verifications under NM_HOME ─────


def _nm_home(home: Path | None = None) -> Path:
    if home is not None:
        return Path(home)
    try:
        from ..core.paths import nm_home
        return nm_home()
    except Exception:  # pragma: no cover - core.paths is stdlib-light
        raw = (os.environ.get("NM_HOME") or "").strip() or "~/.nomorals"
        return Path(os.path.expanduser(raw))


def ledger_path(home: Path | None = None) -> Path:
    return _nm_home(home) / "verification" / "ledger.json"


_ledger_thread_lock = threading.Lock()


class _LedgerLock:
    """Cross-process + in-process ledger lock.

    Parallel agents recording verifications read-modify-write the
    same JSON file; without a lock, entries silently vanish.
    ``fcntl.flock`` on a sidecar lockfile where available, the
    thread lock everywhere; never blocks forever on a stale lock
    (flock dies with its holder process).
    """

    def __init__(self, home: Path | None = None) -> None:
        self._path = ledger_path(home).with_suffix(".lock")
        self._handle: Any = None

    def __enter__(self) -> "_LedgerLock":
        _ledger_thread_lock.acquire()
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._handle = open(self._path, "a+", encoding="utf-8")
            try:
                import fcntl

                fcntl.flock(self._handle.fileno(), fcntl.LOCK_EX)
            except (ImportError, OSError):
                pass  # thread lock still applies
        except OSError:
            self._handle = None
        return self

    def __exit__(self, *exc: Any) -> None:
        try:
            if self._handle is not None:
                try:
                    import fcntl

                    fcntl.flock(self._handle.fileno(), fcntl.LOCK_UN)
                except (ImportError, OSError):
                    pass
                self._handle.close()
        finally:
            _ledger_thread_lock.release()


def _write_ledger(entries: list[dict[str, Any]],
                  home: Path | None = None) -> Path:
    """Atomic, fsynced ledger write (schema v2; v1 files upgrade
    in place on the next write, entries preserved verbatim)."""
    path = ledger_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"version": 2, "entries": entries},
                         indent=2, sort_keys=True) + "\n"
    fd, tmp = tempfile.mkstemp(dir=str(path.parent),
                               prefix=".ledger-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
        try:  # directory fsync: the rename itself must survive
            dir_fd = os.open(str(path.parent), os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


def load_ledger(home: Path | None = None) -> tuple[list[dict[str, Any]],
                                                   str | None]:
    """``(entries, error)``.  A corrupt ledger is reported, never
    silently treated as empty."""
    path = ledger_path(home)
    if not path.exists():
        return [], None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [], f"ledger at {path} unreadable: {exc}"
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return [], f"ledger at {path} malformed: no entries list"
    valid = [e for e in entries if isinstance(e, dict)]
    if len(valid) != len(entries):
        return valid, (f"ledger at {path} has "
                       f"{len(entries) - len(valid)} malformed "
                       f"entr(ies) ignored (not dicts)")
    return valid, None


def record_verification(name: str, domain: str, status: str,
                        evidence: str, *, result: str,
                        recorded_by: str = "",
                        home: Path | None = None,
                        when: str | None = None) -> dict[str, Any]:
    """Append one recorded check to the NM_HOME ledger.

    ``result`` is the outcome of the check that was actually run and
    must be passed in explicitly — there is no default, because a
    default would be auto-marking.  ``verified_live`` /
    ``docs_verified`` require ``result="passed"`` and a non-empty
    evidence note; a failed check may be recorded only as
    ``unverified`` / ``unknown``.
    """
    name = (name or "").strip()
    domain = (domain or "").strip().lower()
    status = (status or "").strip().lower()
    evidence = (evidence or "").strip()
    result = (result or "").strip().lower()
    if not name:
        raise ValueError("record requires a capability name")
    if domain not in registered_domains():
        _record("record_verification", False,
                detail=f"denied: unknown domain {domain!r}",
                status="denied")
        raise ValueError(f"unknown domain {domain!r}; "
                         f"known: {', '.join(registered_domains())}")
    if status not in STATUSES:
        raise ValueError(f"unknown status {status!r}; "
                         f"known: {', '.join(STATUSES)}")
    if result not in ("passed", "failed"):
        raise ValueError("record requires the check result that was "
                         "actually observed: result='passed' or "
                         "'failed' (no default — nothing is "
                         "auto-marked verified)")
    if not evidence:
        raise ValueError("record requires an evidence note: what was "
                         "run and what was seen")
    if status in ("verified_live", "docs_verified") and result != "passed":
        raise ValueError(f"a {result} check cannot mark {name!r} "
                         f"{status}; record it as unverified/unknown "
                         f"with the failure as evidence")
    entry = {
        "name": name,
        "domain": domain,
        "status": status,
        "result": result,
        "evidence": evidence,
        "recorded_by": (recorded_by or "").strip(),
        "recorded_at": when or datetime.now(timezone.utc).isoformat(
            timespec="seconds"),
    }
    started = time.perf_counter()
    with _LedgerLock(home):
        entries, error = load_ledger(home)
        # Any ledger error blocks appends: rewriting would drop
        # whatever could not be parsed — recovery is the owner's
        # explicit act, never a silent side effect of recording.
        if error:
            _record("record_verification", False,
                    detail=f"errored: broken ledger: {error}",
                    status="errored")
            raise ValueError(f"refusing to append over a broken "
                             f"ledger: {error}")
        entries.append(entry)
        _write_ledger(entries, home)
    # True labels: a passed check recorded verified is success; a
    # failed check honestly recorded is also the department doing
    # its job — but it teaches as failure of the capability, so it
    # records errored, never dressed as success.
    _record("record_verification", result == "passed",
            detail=f"{domain}/{name} -> {status} (check {result})",
            latency_ms=(time.perf_counter() - started) * 1000,
            status=None if result == "passed" else "errored")
    return entry


def ledger_history(name: str = "", domain: str = "",
                   home: Path | None = None) -> list[dict[str, Any]]:
    """Recorded checks, oldest first, optionally filtered — the
    audit trail behind a row's current status."""
    entries, _error = load_ledger(home)
    return [e for e in entries
            if (not name or e.get("name") == name)
            and (not domain or e.get("domain") == domain)]


def ledger_stats(home: Path | None = None) -> dict[str, Any]:
    """Ledger observability: entries, capabilities, span, errors."""
    entries, error = load_ledger(home)
    keys = {(e.get("domain"), e.get("name")) for e in entries}
    stamps = sorted(str(e.get("recorded_at", "")) for e in entries
                    if e.get("recorded_at"))
    return {"path": str(ledger_path(home)), "entries": len(entries),
            "capabilities": len(keys), "error": error,
            "first_recorded_at": stamps[0] if stamps else None,
            "last_recorded_at": stamps[-1] if stamps else None,
            "by_status": {status: sum(
                1 for e in entries if e.get("status") == status)
                for status in STATUSES}}


def compact_ledger(home: Path | None = None) -> dict[str, Any]:
    """Keep only the latest entry per capability (owner-invoked).

    The full history is preserved in a timestamped backup beside
    the ledger first — compaction is housekeeping, never amnesia.
    """
    with _LedgerLock(home):
        entries, error = load_ledger(home)
        if error:
            raise ValueError(f"refusing to compact a broken "
                             f"ledger: {error}")
        latest: dict[tuple, dict[str, Any]] = {}
        for entry in entries:
            latest[(entry.get("domain"), entry.get("name"))] = entry
        kept = [e for e in entries
                if latest[(e.get("domain"), e.get("name"))] is e]
        backup = None
        if len(kept) != len(entries):
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
            backup_path = ledger_path(home).with_name(
                f"ledger-backup-{stamp}.json")
            backup_path.write_text(
                json.dumps({"version": 2, "entries": entries},
                           indent=2, sort_keys=True) + "\n",
                encoding="utf-8")
            backup = str(backup_path)
            _write_ledger(kept, home)
    result = {"before": len(entries), "after": len(kept),
              "backup": backup}
    _record("compact_ledger", True,
            detail=f"entries {result['before']}->{result['after']}")
    return result


# ── matrix assembly, summary, gaps ───────────────────────────────────


def _apply_ledger(rows: list[Row],
                  entries: list[dict[str, Any]]) -> list[Row]:
    """Latest recorded entry per (domain, name) wins over the seed;
    the seed status is preserved in ``extra`` so the upgrade (or
    downgrade) stays auditable."""
    by_key = {(r.domain, r.name): r for r in rows}
    for entry in entries:
        key = (str(entry.get("domain", "")), str(entry.get("name", "")))
        status = str(entry.get("status", ""))
        if status not in STATUSES or not key[1]:
            continue  # malformed entry: ignored, never upgraded
        row = by_key.get(key)
        if row is None:
            row = Row(name=key[1], domain=key[0], status=status,
                      evidence="", risk=_RISK.get(key[0], ""),
                      source="verification ledger", origin="ledger",
                      how_to_verify=_record_cmd(key[0], key[1]))
            rows.append(row)
            by_key[key] = row
        row.extra["seed_status"] = row.extra.get("seed_status",
                                                 row.status)
        row.status = status
        row.evidence = (
            f"recorded check ({entry.get('result', '?')}) by "
            f"{entry.get('recorded_by') or 'owner/agent'} at "
            f"{entry.get('recorded_at', '?')}: "
            f"{entry.get('evidence', '')} "
            f"[seed was {row.extra['seed_status']}: {row.evidence}]"
            if row.origin == "seed" else
            f"recorded check ({entry.get('result', '?')}) by "
            f"{entry.get('recorded_by') or 'owner/agent'} at "
            f"{entry.get('recorded_at', '?')}: "
            f"{entry.get('evidence', '')}")
        row.last_verified = (str(entry.get("recorded_at", ""))
                             if status in ("verified_live",
                                           "docs_verified") else "")
        row.origin = "ledger"
        row.extra["recorded_result"] = entry.get("result", "")
        row.extra["recorded_by"] = entry.get("recorded_by", "")
    return rows


def summarize(rows: list[Row]) -> dict[str, Any]:
    by_status = {s: 0 for s in STATUSES}
    by_domain: dict[str, dict[str, Any]] = {}
    for row in rows:
        by_status[row.status] = by_status.get(row.status, 0) + 1
        bucket = by_domain.setdefault(
            row.domain,
            {"total": 0, "by_status": {s: 0 for s in STATUSES}})
        bucket["total"] += 1
        bucket["by_status"][row.status] = (
            bucket["by_status"].get(row.status, 0) + 1)
    for bucket in by_domain.values():
        total = bucket["total"] or 1
        bucket["verified_live_fraction"] = round(
            bucket["by_status"]["verified_live"] / total, 3)
        bucket["score"] = round(
            (bucket["by_status"]["verified_live"]
             + 0.5 * bucket["by_status"]["docs_verified"]) / total, 3)
    weakest = sorted(
        by_domain.items(),
        key=lambda kv: (kv[1]["score"],
                        -(kv[1]["by_status"]["unverified"]
                          + kv[1]["by_status"]["unknown"]),
                        kv[0]))
    return {
        "total": len(rows),
        "stale": sum(1 for r in rows if r.stale),
        "stale_after_days": stale_after_days(),
        "by_status": by_status,
        "by_domain": by_domain,
        "weakest_domains": [
            {"domain": domain, "score": bucket["score"],
             "total": bucket["total"],
             "verified_live": bucket["by_status"]["verified_live"],
             "docs_verified": bucket["by_status"]["docs_verified"],
             "unverified": bucket["by_status"]["unverified"],
             "unknown": bucket["by_status"]["unknown"]}
            for domain, bucket in weakest],
    }


def gaps(rows: list[Row], limit: int = 0, *,
         include_stale: bool = True) -> list[dict[str, Any]]:
    """Everything not freshly verified_live, worst first:
    stated-unverified before silence before docs-only before stale
    verified, weighted by domain risk."""
    ranked = [r for r in rows if r.status != "verified_live"
              or (include_stale and r.stale)]

    def _severity(row: Row) -> int:
        if row.status == "verified_live":
            return 0  # stale: re-verify, lowest urgency
        return _SEVERITY.get(row.status, 0)

    def _weight(row: Row) -> int:
        with _registry_lock:
            spec = _REGISTERED_DOMAINS.get(row.domain)
        return spec["weight"] if spec else _DOMAIN_WEIGHT.get(
            row.domain, 0)

    ranked.sort(key=lambda r: (
        -_severity(r) * 10 - _weight(r), r.domain, r.name))
    out = []
    for rank, row in enumerate(ranked, start=1):
        entry = row.to_dict()
        entry["rank"] = rank
        entry["gap_reason"] = (
            f"stale verified_live in {row.domain} "
            f"(age {row.age_days}d > {stale_after_days()}d window; "
            f"re-verify)"
            if row.status == "verified_live" and row.stale else
            f"{row.status} in {row.domain} "
            f"(severity {_SEVERITY.get(row.status, 0)}, "
            f"domain weight {_DOMAIN_WEIGHT.get(row.domain, 0)})")
        out.append(entry)
    return out[:limit] if limit and limit > 0 else out


def query_rows(rows: list[Row], *, domain: str = "", status: str = "",
               text: str = "", stale_only: bool = False,
               limit: int = 0) -> list[dict[str, Any]]:
    """Filter rows by domain/status/free text/staleness (the list
    surface every consumer otherwise re-implements serially)."""
    needle = text.strip().lower()
    out = []
    for row in rows:
        if domain and row.domain != domain:
            continue
        if status and row.status != status:
            continue
        if stale_only and not row.stale:
            continue
        if needle and needle not in (
                f"{row.domain} {row.name} {row.evidence}").lower():
            continue
        out.append(row.to_dict())
        if limit and limit > 0 and len(out) >= limit:
            break
    return out


def diff_matrices(before: dict[str, Any],
                  after: dict[str, Any]) -> dict[str, Any]:
    """What changed between two build_matrix outputs: added,
    removed, status transitions (upgrades AND downgrades named)."""
    def _index(matrix: dict[str, Any]) -> dict[tuple, dict]:
        return {(r["domain"], r["name"]): r
                for r in matrix.get("rows", [])}

    old, new = _index(before), _index(after)
    transitions = []
    for key in sorted(old.keys() & new.keys()):
        if old[key]["status"] != new[key]["status"]:
            transitions.append({
                "domain": key[0], "name": key[1],
                "was": old[key]["status"], "now": new[key]["status"]})
    return {
        "added": [{"domain": k[0], "name": k[1],
                   "status": new[k]["status"]}
                  for k in sorted(new.keys() - old.keys())],
        "removed": [{"domain": k[0], "name": k[1],
                     "status": old[k]["status"]}
                    for k in sorted(old.keys() - new.keys())],
        "transitions": transitions,
        "unchanged": sum(1 for k in old.keys() & new.keys()
                         if old[k]["status"] == new[k]["status"]),
    }


def _parse_date(raw: str) -> date | None:
    """ISO date or datetime -> date; None when unparseable."""
    text = str(raw or "").strip()
    if not text:
        return None
    # Month/year precision is a stated date in the seed sources
    # ("2026-10"); read it as the start of that period.
    if len(text) == 7 and text[4] == "-":
        text += "-01"
    elif len(text) == 4 and text.isdigit():
        text += "-01-01"
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def run_evidence_qa(rows: list[Row]) -> dict[str, Any]:
    """Evidence QA department: audit every row, demote loudly.

    A verified mark that cannot show its evidence does not ship:
    ``verified_live`` without evidence or a stated last-verified
    date, and ``docs_verified`` without evidence, are demoted to
    ``unknown`` with the reason appended to the row's evidence.
    Statuses outside the charter are demoted the same way, and a
    last-verified date on an unverified/unknown row is cleared.
    Mutates ``rows`` in place; returns the QA report.
    """
    violations: list[dict[str, Any]] = []
    known_domains = set(registered_domains())
    window = stale_after_days()
    today = date.today()
    for row in rows:
        problem = ""
        if row.domain not in known_domains:
            problem = f"domain {row.domain!r} is not registered"
        if row.status not in STATUSES:
            problem = f"status {row.status!r} is not in the charter"
        elif row.status == "verified_live" and not row.evidence.strip():
            problem = "verified_live without evidence"
        elif row.status == "verified_live" and not row.last_verified:
            problem = "verified_live without a stated last-verified date"
        elif row.status == "docs_verified" and not row.evidence.strip():
            problem = "docs_verified without evidence"
        elif row.status in ("verified_live", "docs_verified") \
                and row.last_verified:
            parsed = _parse_date(row.last_verified)
            if parsed is None:
                problem = (f"last-verified date "
                           f"{row.last_verified!r} is unparseable")
            elif parsed > today:
                problem = (f"last-verified date "
                           f"{row.last_verified!r} is in the future")
        if problem:
            demote = row.status in ("verified_live", "docs_verified") \
                or row.status not in STATUSES
            violations.append({
                "domain": row.domain, "name": row.name,
                "was": row.status,
                "now": "unknown" if demote else row.status,
                "problem": problem})
            if demote:
                row.evidence = (
                    f"{row.evidence} [Evidence QA demoted "
                    f"{row.status} -> unknown: {problem}]").strip()
                row.status = "unknown"
                row.last_verified = ""
        # Freshness: stamp age/stale on every dated verified row.
        parsed = _parse_date(row.last_verified) \
            if row.last_verified else None
        row.age_days = (today - parsed).days if parsed else None
        row.stale = bool(
            window and row.status in ("verified_live", "docs_verified")
            and row.age_days is not None and row.age_days > window)
        if not problem and row.status in ("unverified", "unknown") \
                and row.last_verified:
            violations.append({
                "domain": row.domain, "name": row.name,
                "was": row.status, "now": row.status,
                "problem": (f"{row.status} row carried a "
                            f"last-verified date "
                            f"({row.last_verified}); cleared")})
            row.last_verified = ""
    return {"checked": len(rows), "violations": violations,
            "demoted": sum(1 for v in violations
                           if v["now"] != v["was"])}


def department_report(rows: list[Row], ledger: dict[str, Any],
                      qa: dict[str, Any],
                      gap_rows: list[dict[str, Any]]
                      ) -> list[dict[str, Any]]:
    """The org chart with this run's real workload per department —
    rows each intake specialist seeded, checks Records applied,
    rows Evidence QA audited and demoted, gaps Direction ranked."""
    report = org_chart()
    seeded = {domain: sum(1 for r in rows
                          if r.domain == domain and r.origin == "seed")
              for domain in DOMAINS}
    for dept in report:
        if dept["id"] == "intake":
            for specialist in dept["specialists"]:
                specialist["rows_seeded"] = seeded.get(
                    specialist["domain"], 0)
            dept["workload"] = {"rows_seeded": sum(seeded.values()),
                                "by_domain": seeded}
        elif dept["id"] == "records":
            dept["workload"] = {
                "ledger_path": ledger["path"],
                "recorded_checks": ledger["entries"],
                "ledger_error": ledger["error"],
                "rows_from_ledger": sum(
                    1 for r in rows if r.origin == "ledger")}
        elif dept["id"] == "evidence_qa":
            dept["workload"] = {"rows_checked": qa["checked"],
                                "violations": len(qa["violations"]),
                                "demoted": qa["demoted"]}
        elif dept["id"] == "direction":
            dept["workload"] = {
                "gaps_ranked": len(gap_rows),
                "next_up": (f"{gap_rows[0]['domain']}/"
                            f"{gap_rows[0]['name']}"
                            if gap_rows else None)}
    return report


def build_matrix(root: Path | None = None,
                 home: Path | None = None) -> dict[str, Any]:
    """Run the studio pipeline: intake → records → evidence QA →
    direction → summary.  Read-only: writes nothing.  The pipeline
    stages and per-department workload are part of the output, so
    the operation is inspectable alongside its conclusions."""
    started = time.perf_counter()
    rows = seed_rows(root)
    seeded_count = len(rows)
    entries, error = load_ledger(home)
    rows = _apply_ledger(rows, entries)
    ledger = {"path": str(ledger_path(home)),
              "entries": len(entries), "error": error}
    qa = run_evidence_qa(rows)
    gap_rows = gaps(rows)
    pipeline = [
        {"stage": 1, "department": "intake",
         "action": "seed rows from repo sources",
         "rows_out": seeded_count},
        {"stage": 2, "department": "records",
         "action": "overlay recorded checks from the ledger",
         "recorded_checks": len(entries),
         "rows_out": len(rows),
         "ledger_error": error},
        {"stage": 3, "department": "evidence_qa",
         "action": "audit evidence; demote unsupported verified "
                   "marks",
         "rows_checked": qa["checked"],
         "violations": len(qa["violations"]),
         "demoted": qa["demoted"]},
        {"stage": 4, "department": "direction",
         "action": "rank gaps; name weakest domains",
         "gaps_ranked": len(gap_rows)},
        {"stage": 5, "department": "direction",
         "action": "publish summary with pipeline",
         "rows_out": len(rows)},
    ]
    elapsed_ms = (time.perf_counter() - started) * 1000
    _record("build_matrix", error is None,
            detail=f"rows={len(rows)} gaps={len(gap_rows)} "
                   f"demoted={qa['demoted']}"
                   + (f" ledger_error={error}" if error else ""),
            latency_ms=elapsed_ms,
            status=None if error is None else "errored")
    return {
        "elapsed_ms": round(elapsed_ms, 2),
        "rows": [r.to_dict() for r in rows],
        "summary": summarize(rows),
        "ledger": ledger,
        "departments": department_report(rows, ledger, qa, gap_rows),
        "pipeline": pipeline,
        "qa": qa,
        "honesty": ("seeded statuses come only from the cited repo "
                    "sources; verified marks beyond the seed exist "
                    "only where a passed check was recorded in the "
                    "ledger with evidence; Evidence QA demotes any "
                    "verified mark that cannot show its evidence"),
    }


# ── human rendering ──────────────────────────────────────────────────


def render_human(matrix: dict[str, Any]) -> str:
    summary = matrix["summary"]
    lines = [
        "Capability verification matrix",
        f"  total {summary['total']}  " + "  ".join(
            f"{status} {count}"
            for status, count in summary["by_status"].items()),
        "",
        "By domain (weakest first):",
    ]
    for bucket in summary["weakest_domains"]:
        lines.append(
            f"  {bucket['domain']:<8} score {bucket['score']:.3f}  "
            f"live {bucket['verified_live']}/{bucket['total']}  "
            f"docs {bucket['docs_verified']}  "
            f"unverified {bucket['unverified']}  "
            f"unknown {bucket['unknown']}")
    ledger = matrix["ledger"]
    lines += ["",
              f"Ledger: {ledger['path']} "
              f"({ledger['entries']} recorded checks)"
              + (f"  ERROR: {ledger['error']}" if ledger["error"]
                 else "")]
    departments = matrix.get("departments") or []
    if departments:
        lines += ["", "Verification studio — departments:"]
        for dept in departments:
            workload = dept.get("workload", {})
            detail = ", ".join(f"{k}={v}" for k, v in workload.items()
                               if k not in ("by_domain", "ledger_path"))
            lines.append(f"  {dept['name']}: {detail}")
            for specialist in dept["specialists"]:
                extra = (f" — seeded {specialist['rows_seeded']} rows"
                         if "rows_seeded" in specialist else "")
                lines.append(f"    - {specialist['role']} "
                             f"({specialist['code']}){extra}")
    pipeline = matrix.get("pipeline") or []
    if pipeline:
        lines += ["", "Pipeline:"]
        for stage in pipeline:
            counts = ", ".join(
                f"{k}={v}" for k, v in stage.items()
                if k not in ("stage", "department", "action")
                and v is not None)
            lines.append(f"  {stage['stage']}. [{stage['department']}] "
                         f"{stage['action']}"
                         + (f" ({counts})" if counts else ""))
    qa = matrix.get("qa") or {}
    if qa.get("violations"):
        lines += ["", "Evidence QA violations:"]
        for violation in qa["violations"]:
            lines.append(f"  {violation['domain']}/{violation['name']}: "
                         f"{violation['was']} -> {violation['now']} "
                         f"({violation['problem']})")
    return "\n".join(lines)


def render_gaps(gap_rows: list[dict[str, Any]]) -> str:
    if not gap_rows:
        return "No gaps: every tracked capability is verified_live."
    lines = [f"Verification gaps ({len(gap_rows)}, worst first):"]
    for row in gap_rows:
        lines.append(f"  {row['rank']:>3}. [{row['domain']}] "
                     f"{row['name']} — {row['status']}")
        lines.append(f"       risk: {row['risk']}")
        lines.append(f"       verify: {row['how_to_verify']}")
    return "\n".join(lines)
