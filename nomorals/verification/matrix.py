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
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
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


def seed_rows(root: Path | None = None) -> list[Row]:
    """All seeded rows from repo sources.  Read-only; no imports of
    the heavy subsystems, no network, no registry build."""
    base = Path(root) if root is not None else repo_root()
    rows: list[Row] = []
    rows += _llm_rows(base)
    rows += _voice_rows(base)
    rows += _media_rows(base)
    rows += _bridge_rows(base)
    rows += _tool_rows(base)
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
    return [e for e in entries if isinstance(e, dict)], None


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
    if domain not in DOMAINS:
        raise ValueError(f"unknown domain {domain!r}; "
                         f"known: {', '.join(DOMAINS)}")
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
    entries, error = load_ledger(home)
    if error:
        raise ValueError(f"refusing to append over a broken ledger: "
                         f"{error}")
    entries.append(entry)
    path = ledger_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"version": 1, "entries": entries},
                         indent=2, sort_keys=True) + "\n"
    fd, tmp = tempfile.mkstemp(dir=str(path.parent),
                               prefix=".ledger-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return entry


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


def gaps(rows: list[Row], limit: int = 0) -> list[dict[str, Any]]:
    """Everything not verified_live, worst first: stated-unverified
    before silence before docs-only, weighted by domain risk."""
    ranked = [r for r in rows if r.status != "verified_live"]
    ranked.sort(key=lambda r: (
        -_SEVERITY.get(r.status, 0) * 10
        - _DOMAIN_WEIGHT.get(r.domain, 0),
        r.domain, r.name))
    out = []
    for rank, row in enumerate(ranked, start=1):
        entry = row.to_dict()
        entry["rank"] = rank
        entry["gap_reason"] = (
            f"{row.status} in {row.domain} "
            f"(severity {_SEVERITY.get(row.status, 0)}, "
            f"domain weight {_DOMAIN_WEIGHT.get(row.domain, 0)})")
        out.append(entry)
    return out[:limit] if limit and limit > 0 else out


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
    for row in rows:
        problem = ""
        if row.status not in STATUSES:
            problem = f"status {row.status!r} is not in the charter"
        elif row.status == "verified_live" and not row.evidence.strip():
            problem = "verified_live without evidence"
        elif row.status == "verified_live" and not row.last_verified:
            problem = "verified_live without a stated last-verified date"
        elif row.status == "docs_verified" and not row.evidence.strip():
            problem = "docs_verified without evidence"
        if problem:
            violations.append({
                "domain": row.domain, "name": row.name,
                "was": row.status, "now": "unknown",
                "problem": problem})
            row.evidence = (
                f"{row.evidence} [Evidence QA demoted "
                f"{row.status} -> unknown: {problem}]").strip()
            row.status = "unknown"
            row.last_verified = ""
        elif row.status in ("unverified", "unknown") and row.last_verified:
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
    return {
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
