"""Validate a ratchet-ceiling pin against its measurement artifact.

A ceiling pin is only as honest as the artifact it was read from.
The delegated-schema paydown (PR #87) leaves
``SCHEMA_HANDLER_CEILING["undeclared_delegated"]`` at ``None``
until the exact-head CI measurement artifact lands, because pinning
it from the 16-tool local baseline or a predicted residual would be
a blind re-record. This module is the gate that pin must pass when
the artifact arrives — and the reason it cannot be waved through
before then:

* the artifact must parse strictly (required keys exactly once,
  category/status shapes exact, counts cross-checked against the
  findings list the same artifact carries, so a hand-edited count
  line disagrees with its own evidence);
* the run that produced it must be bound to the expected head —
  run metadata (and in-artifact provenance, when present) naming a
  different head is a stale/wrong-head artifact, refused by name;
* the run must have completed successfully — a queued, running, or
  red run measures nothing a pin may rest on;
* the proposed pin must sit at or below the measured residual, at
  or below the pre-paydown baseline, and never above a ceiling
  already pinned (ceilings only shrink).

Every refusal is a named blocker on a receipt, never a bare
``False`` and never an exception the caller can mistake for a pass.
The receipt carries the artifact digest and its own canonical
digest, so the commit that finally pins the ceiling can cite
exactly what was validated.

CLI (the day the artifact lands)::

    python3 -m nomorals.tools.ceiling_pin registry-measurement.txt \
        --proposed <measured> --expected-head <40-hex> \
        --run-id <id> --run-head <40-hex> \
        --run-status completed --run-conclusion success \
        --baseline 16 --expected-tools 1187

Exit 0 with an ``ok`` receipt, exit 2 with the named blockers.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from typing import Any

from nomorals.tools.schema_handler_guard import SCHEMA_HANDLER_CATEGORIES

__all__ = [
    "CeilingPinError",
    "CeilingPinReceipt",
    "MeasurementArtifact",
    "exact_pin_candidate",
    "main",
    "parse_measurement_artifact",
    "render_receipt",
    "validate_ceiling_pin",
]

#: The category this gate was built for; other schema-handler
#: categories validate through the same path.
DEFAULT_CATEGORY = "undeclared_delegated"

_STATUSES = ("clean", "flagged", "unknown")
_REQUIRED_KEYS = (
    "schema_handler_status",
    "schema_handler_category_tools",
    "schema_handler_category_params",
)
_HEX40 = re.compile(r"^[0-9a-f]{40}$")
_TOOLS_LINE = re.compile(r"^tools=(\d+) expected=(\d+)$")


class CeilingPinError(ValueError):
    """Artifact refused; ``blockers`` names every reason."""

    def __init__(self, blockers: tuple[str, ...]) -> None:
        super().__init__("; ".join(blockers))
        self.blockers = blockers


@dataclass(frozen=True)
class MeasurementArtifact:
    tools: int
    expected_tools: int
    status: dict[str, int]
    category_tools: dict[str, int]
    category_params: dict[str, int]
    findings: tuple[str, ...]
    unknown_tools: tuple[str, ...]
    provenance: dict[str, str]
    sha256: str


@dataclass(frozen=True)
class CeilingPinReceipt:
    ok: bool
    blockers: tuple[str, ...]
    category: str
    proposed: Any
    measured_tools: int | None
    measured_params: int | None
    baseline: int | None
    current_ceiling: int | None
    expected_head: str | None
    run_id: Any
    run_head: str | None
    artifact_sha256: str | None

    def as_dict(self) -> dict[str, Any]:
        body = {
            "ok": self.ok,
            "blockers": list(self.blockers),
            "category": self.category,
            "proposed": self.proposed,
            "measured_tools": self.measured_tools,
            "measured_params": self.measured_params,
            "baseline": self.baseline,
            "current_ceiling": self.current_ceiling,
            "expected_head": self.expected_head,
            "run_id": self.run_id,
            "run_head": self.run_head,
            "artifact_sha256": self.artifact_sha256,
        }
        canonical = json.dumps(body, sort_keys=True,
                               separators=(",", ":")).encode()
        body["receipt_sha256"] = hashlib.sha256(canonical).hexdigest()
        return body


def _is_count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) \
        and value >= 0


def _parse_count_dict(raw: str, key: str, expected_keys: tuple[str, ...],
                      blockers: list[str]) -> dict[str, int]:
    try:
        value = ast.literal_eval(raw)
    except (SyntaxError, ValueError):
        blockers.append(f"malformed_artifact_value:{key}")
        return {}
    if not isinstance(value, dict) \
            or set(value) != set(expected_keys) \
            or not all(_is_count(v) for v in value.values()):
        blockers.append(f"malformed_artifact_value:{key}")
        return {}
    return {k: value[k] for k in expected_keys}


def parse_measurement_artifact(text: str) -> MeasurementArtifact:
    """Parse ``registry-measurement.txt`` strictly or refuse by name.

    Cross-checks the count lines against the findings/unknown lists
    in the same artifact: a count that disagrees with its own
    evidence is tampered or truncated, not a measurement.
    """
    if not isinstance(text, str) or not text.strip():
        raise CeilingPinError(("empty_artifact",))
    blockers: list[str] = []
    values: dict[str, str] = {}
    findings: list[str] = []
    unknown_tools: list[str] = []
    section: str | None = None
    tools_match: re.Match[str] | None = None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped == "schema_handler_findings:":
            section = "findings"
            continue
        if stripped == "schema_handler_unknown_tools:":
            section = "unknown"
            continue
        if section == "findings" and stripped \
                and "=" not in stripped.split(":", 1)[0]:
            findings.append(stripped)
            continue
        if section == "unknown" and stripped and "=" not in stripped:
            unknown_tools.append(stripped)
            continue
        section = None
        match = _TOOLS_LINE.match(stripped)
        if match:
            if tools_match is not None:
                blockers.append("duplicate_artifact_key:tools")
            tools_match = match
            continue
        if "=" in stripped:
            key, _, raw = stripped.partition("=")
            key = key.strip()
            if key in _REQUIRED_KEYS or key.startswith("measurement_"):
                if key in values:
                    blockers.append(f"duplicate_artifact_key:{key}")
                values[key] = raw.strip()
    if tools_match is None:
        blockers.append("missing_artifact_key:tools")
        tools = expected = 0
    else:
        tools, expected = (int(tools_match.group(1)),
                           int(tools_match.group(2)))
        if tools != expected:
            blockers.append("artifact_tools_expected_mismatch")
    for key in _REQUIRED_KEYS:
        if key not in values:
            blockers.append(f"missing_artifact_key:{key}")
    status = _parse_count_dict(values.get("schema_handler_status", ""),
                               "schema_handler_status", _STATUSES,
                               blockers) \
        if "schema_handler_status" in values else {}
    category_tools = _parse_count_dict(
        values.get("schema_handler_category_tools", ""),
        "schema_handler_category_tools", SCHEMA_HANDLER_CATEGORIES,
        blockers) if "schema_handler_category_tools" in values else {}
    category_params = _parse_count_dict(
        values.get("schema_handler_category_params", ""),
        "schema_handler_category_params", SCHEMA_HANDLER_CATEGORIES,
        blockers) if "schema_handler_category_params" in values else {}
    if status and sum(status.values()) != tools:
        blockers.append("artifact_status_sum_mismatch")
    for category in SCHEMA_HANDLER_CATEGORIES:
        if category in category_tools and category in category_params:
            if category_params[category] < category_tools[category]:
                blockers.append(
                    f"artifact_params_below_tools:{category}")
            if category_tools[category] > tools:
                blockers.append(
                    f"artifact_category_above_census:{category}")
    # Findings cross-check: per category, param count and distinct
    # tool count must equal the count lines they supposedly came from.
    if category_tools and category_params:
        seen_tools: dict[str, set[str]] = {
            c: set() for c in SCHEMA_HANDLER_CATEGORIES}
        seen_params: dict[str, int] = {
            c: 0 for c in SCHEMA_HANDLER_CATEGORIES}
        for finding in findings:
            parts = finding.split(":")
            hit = [i for i, p in enumerate(parts)
                   if p in SCHEMA_HANDLER_CATEGORIES]
            if len(hit) != 1 or hit[0] == 0 or hit[0] == len(parts) - 1:
                blockers.append("malformed_artifact_finding")
                break
            idx = hit[0]
            category = parts[idx]
            seen_tools[category].add(":".join(parts[:idx]))
            seen_params[category] += 1
        else:
            for category in SCHEMA_HANDLER_CATEGORIES:
                if seen_params[category] != category_params[category] \
                        or len(seen_tools[category]) \
                        != category_tools[category]:
                    blockers.append(
                        f"artifact_findings_mismatch:{category}")
    if status and len(unknown_tools) != status.get("unknown", -1):
        blockers.append("artifact_unknown_tools_mismatch")
    provenance = {k[len("measurement_"):]: v for k, v in values.items()
                  if k.startswith("measurement_")}
    if "head_sha" in provenance \
            and not _HEX40.match(provenance["head_sha"]):
        blockers.append("malformed_artifact_provenance:head_sha")
    if "run_id" in provenance and not provenance["run_id"].isdigit():
        blockers.append("malformed_artifact_provenance:run_id")
    if blockers:
        raise CeilingPinError(tuple(dict.fromkeys(blockers)))
    return MeasurementArtifact(
        tools=tools, expected_tools=expected, status=status,
        category_tools=category_tools,
        category_params=category_params,
        findings=tuple(findings), unknown_tools=tuple(unknown_tools),
        provenance=provenance,
        sha256=hashlib.sha256(text.encode()).hexdigest())


def validate_ceiling_pin(
        proposed: Any,
        artifact_text: str | None,
        *,
        expected_head: str | None,
        run: dict[str, Any] | None = None,
        category: str = DEFAULT_CATEGORY,
        baseline: int | None = None,
        current_ceiling: int | None = None,
        expected_tools: int | None = None) -> CeilingPinReceipt:
    """Receipt for ``proposed`` as the new ceiling, or its blockers.

    ``run`` is the producing run's metadata (``id``, ``head_sha``,
    ``status``, ``conclusion``) as the GitHub API reports it; an
    artifact without that binding cannot prove which head it
    measured, so it is refused rather than trusted.
    """
    blockers: list[str] = []
    artifact: MeasurementArtifact | None = None
    if artifact_text is None:
        blockers.append("missing_artifact")
    else:
        try:
            artifact = parse_measurement_artifact(artifact_text)
        except CeilingPinError as exc:
            blockers.extend(exc.blockers)
    if category not in SCHEMA_HANDLER_CATEGORIES:
        blockers.append(f"unknown_category:{category}")
    if proposed is None:
        blockers.append("pin_missing")
    elif not _is_count(proposed):
        blockers.append("pin_not_a_count")
    if baseline is not None and not _is_count(baseline):
        blockers.append("baseline_not_a_count")
        baseline = None
    if current_ceiling is not None and not _is_count(current_ceiling):
        blockers.append("current_ceiling_not_a_count")
        current_ceiling = None
    if not expected_head or not _HEX40.match(str(expected_head)):
        blockers.append("expected_head_not_a_sha")
    run = run or {}
    run_head = run.get("head_sha")
    if not run:
        blockers.append("missing_run_binding")
    else:
        if run.get("status") != "completed":
            blockers.append(
                f"run_not_completed:{run.get('status') or 'unknown'}")
        elif run.get("conclusion") != "success":
            blockers.append(
                f"run_not_successful:{run.get('conclusion') or 'unknown'}")
        if not run_head or not _HEX40.match(str(run_head)):
            blockers.append("run_head_not_a_sha")
        elif expected_head and run_head != expected_head:
            blockers.append("wrong_head_artifact")
    measured_tools = measured_params = None
    if artifact is not None:
        if expected_tools is not None \
                and artifact.tools != expected_tools:
            blockers.append("census_mismatch")
        prov_head = artifact.provenance.get("head_sha")
        if prov_head and expected_head and prov_head != expected_head:
            blockers.append("stale_artifact_provenance_head")
        if prov_head and run_head and prov_head != run_head:
            blockers.append("artifact_run_head_mismatch")
        prov_run = artifact.provenance.get("run_id")
        if prov_run and run.get("id") is not None \
                and prov_run != str(run["id"]):
            blockers.append("artifact_run_id_mismatch")
        if category in artifact.category_tools:
            measured_tools = artifact.category_tools[category]
            measured_params = artifact.category_params[category]
    if measured_tools is not None:
        if baseline is not None and measured_tools > baseline:
            blockers.append("measured_above_baseline")
        if _is_count(proposed) and proposed > measured_tools:
            blockers.append("pin_above_measured")
    if _is_count(proposed):
        if baseline is not None and proposed > baseline:
            blockers.append("pin_above_baseline")
        if current_ceiling is not None and proposed > current_ceiling:
            blockers.append("pin_raises_current_ceiling")
    blockers = list(dict.fromkeys(blockers))
    return CeilingPinReceipt(
        ok=not blockers, blockers=tuple(blockers), category=category,
        proposed=proposed, measured_tools=measured_tools,
        measured_params=measured_params, baseline=baseline,
        current_ceiling=current_ceiling,
        expected_head=expected_head, run_id=run.get("id"),
        run_head=run_head,
        artifact_sha256=artifact.sha256 if artifact else None)


def exact_pin_candidate(artifact_text: str | None, **kwargs: Any
                        ) -> CeilingPinReceipt:
    """Receipt for pinning exactly at the measured residual.

    The candidate is read from the artifact, never supplied, so the
    only way this returns ``ok`` is a well-formed artifact bound to
    the expected head by a successful run.
    """
    proposed: Any = None
    if artifact_text is not None:
        try:
            artifact = parse_measurement_artifact(artifact_text)
            proposed = artifact.category_tools.get(
                kwargs.get("category", DEFAULT_CATEGORY))
        except CeilingPinError:
            proposed = None
    return validate_ceiling_pin(proposed, artifact_text, **kwargs)


def render_receipt(receipt: CeilingPinReceipt) -> str:
    body = receipt.as_dict()
    lines = [
        f"ceiling_pin_ok={str(body['ok']).lower()}",
        f"category={body['category']}",
        f"proposed={body['proposed']}",
        f"measured_tools={body['measured_tools']}",
        f"measured_params={body['measured_params']}",
        f"baseline={body['baseline']}",
        f"current_ceiling={body['current_ceiling']}",
        f"expected_head={body['expected_head']}",
        f"run_id={body['run_id']}",
        f"run_head={body['run_head']}",
        f"artifact_sha256={body['artifact_sha256']}",
        f"receipt_sha256={body['receipt_sha256']}",
    ]
    lines += [f"blocker={b}" for b in body["blockers"]]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate a ceiling pin against its "
                    "registry-measurement artifact.")
    parser.add_argument("artifact", help="registry-measurement.txt path")
    parser.add_argument("--proposed", type=int, default=None,
                        help="proposed ceiling (default: exact "
                             "measured residual)")
    parser.add_argument("--category", default=DEFAULT_CATEGORY)
    parser.add_argument("--expected-head", required=True)
    parser.add_argument("--run-id", type=int, default=None)
    parser.add_argument("--run-head", default=None)
    parser.add_argument("--run-status", default=None)
    parser.add_argument("--run-conclusion", default=None)
    parser.add_argument("--baseline", type=int, default=None)
    parser.add_argument("--current-ceiling", type=int, default=None)
    parser.add_argument("--expected-tools", type=int, default=None)
    args = parser.parse_args(argv)
    try:
        with open(args.artifact, encoding="utf-8") as fh:
            text: str | None = fh.read()
    except OSError:
        text = None
    run = None
    if args.run_status is not None or args.run_head is not None:
        run = {"id": args.run_id, "head_sha": args.run_head,
               "status": args.run_status,
               "conclusion": args.run_conclusion}
    kwargs = dict(expected_head=args.expected_head, run=run,
                  category=args.category, baseline=args.baseline,
                  current_ceiling=args.current_ceiling,
                  expected_tools=args.expected_tools)
    receipt = validate_ceiling_pin(args.proposed, text, **kwargs) \
        if args.proposed is not None \
        else exact_pin_candidate(text, **kwargs)
    print(render_receipt(receipt))
    return 0 if receipt.ok else 2


if __name__ == "__main__":
    sys.exit(main())
