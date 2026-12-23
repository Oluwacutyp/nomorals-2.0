"""Verification records department: rows + studio charter.

One :class:`Row` per claimed capability with the honest state of
its verification, the four charter statuses, and the studio org
chart (departments/specialists as data). A row never invents
verification: statuses are exactly ``verified_live`` /
``docs_verified`` / ``unverified`` / ``unknown``, and
``unverified`` (a stated absence) vs ``unknown`` (silence) is a
real distinction the whole matrix preserves.
"""

from __future__ import annotations

import copy
import json
from dataclasses import asdict, dataclass, field
from typing import Any

__all__ = ["DEPARTMENTS", "STATUSES", "Row", "org_chart"]

STATUSES = ("verified_live", "docs_verified", "unverified", "unknown")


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
        """Plain dict (deep copy — mutating it never touches the row)."""
        return copy.deepcopy(asdict(self))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Row":
        """Rebuild a row from ``to_dict`` output (extra deep-copied)."""
        if not isinstance(data, dict):
            raise ValueError(f"row must be a dict, got {data!r}")
        known = {f for f in cls.__dataclass_fields__}
        kwargs = {k: copy.deepcopy(v) for k, v in data.items()
                  if k in known}
        return cls(**kwargs)

    def validate(self) -> list[str]:
        """Charter problems with this row (empty = clean)."""
        problems = []
        if not str(self.name).strip():
            problems.append("empty capability name")
        if not str(self.domain).strip():
            problems.append("empty domain")
        if self.status not in STATUSES:
            problems.append(f"status {self.status!r} not in charter")
        if self.status in ("verified_live", "docs_verified") \
                and not str(self.evidence).strip():
            problems.append(f"{self.status} without evidence")
        return problems
