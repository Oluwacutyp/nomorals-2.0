"""Core types, cost/intervention ledger, and honesty gates.

Stephanie's pivot (wave 17): department scores are substrate foundation,
not AGI and not capability proof.  Future work is ~70% vertical capability
slices / 30% substrate, and a score may never substitute for a completed,
independently verified mission.  This module enforces that mechanically:

* a mock/local provider is labelled ``unverified`` and caps the claim
  level at ``local_slice_only`` no matter how high the scores are;
* a department score may be recorded as substrate context but carries
  weight 0 in every capability number (:func:`validate_claims` raises
  if a report tries otherwise);
* ``unsupervised`` means exactly zero human interventions -- one
  intervention and the mission is honestly failed, whatever it scored.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

SCHEMA = "nomorals.capability_ladder/v1"
VERTICAL_SHARE = 0.70
SUBSTRATE_SHARE = 0.30
PROVIDER_ENV_NAMES = ("NM_PROVIDER", "OPENAI_API_KEY", "ANTHROPIC_API_KEY",
                      "OPENROUTER_API_KEY", "GEMINI_API_KEY")
PROBE_FRESH_SECONDS = 3600


class ClaimError(ValueError):
    """A report claimed more capability than its evidence supports."""


@dataclass
class Ledger:
    """Time / cost / intervention accounting for one attempt."""

    started: float = field(default_factory=time.perf_counter)
    wall_s: float = 0.0
    tool_calls: int = 0
    subprocess_calls: int = 0
    tokens: int = 0
    est_usd: float = 0.0
    human_interventions: int = 0

    def tool(self, n: int = 1) -> None:
        self.tool_calls += n

    def ask_human(self, _question: str = "") -> None:
        """The only sanctioned human channel. Calling it forfeits
        the unsupervised claim for the attempt."""
        self.human_interventions += 1

    def finish(self) -> "Ledger":
        self.wall_s = round(time.perf_counter() - self.started, 4)
        return self

    @property
    def unsupervised(self) -> bool:
        return self.human_interventions == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "wall_s": self.wall_s,
            "tool_calls": self.tool_calls,
            "subprocess_calls": self.subprocess_calls,
            "tokens": self.tokens,
            "est_usd": self.est_usd,
            "human_interventions": self.human_interventions,
            "unsupervised": self.unsupervised,
        }


def scrubbed_env(root: Path) -> dict[str, str]:
    """Isolated environment for every subprocess a mission spawns.

    No inherited secrets, no inherited NM_HOME: HOME and NM_HOME live
    inside the mission's tmp root, bytecode writing is off so runs
    leave no residue in the repo.
    """
    root = Path(root)
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(root),
        "NM_HOME": str(root / "nm"),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "LC_ALL": "C.UTF-8",
    }


def run_subprocess(argv: Sequence[str], *, cwd: Path, ledger: Ledger,
                   timeout: float = 60.0) -> subprocess.CompletedProcess:
    ledger.subprocess_calls += 1
    ledger.tool_calls += 1
    return subprocess.run(
        list(argv), cwd=str(cwd), env=scrubbed_env(cwd),
        capture_output=True, text=True, timeout=timeout, check=False)


def py() -> str:
    return sys.executable or "python3"


@dataclass
class Criterion:
    name: str
    weight: float
    score: float  # 0..1, measured by the independent verifier
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "weight": self.weight,
                "score": round(self.score, 4), "detail": self.detail}


@dataclass
class Attempt:
    mission: str
    strategy: str
    variant_seed: int
    criteria: list[Criterion]
    ledger: Ledger
    failure_categories: list[str] = field(default_factory=list)
    artifacts: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    @property
    def score(self) -> float:
        total_w = sum(c.weight for c in self.criteria) or 1.0
        return round(sum(c.weight * c.score for c in self.criteria) / total_w, 4)

    @property
    def passed(self) -> bool:
        # Unsupervised is a hard gate, not a scoring input.
        return self.ledger.unsupervised and self.score >= 0.999

    def to_dict(self) -> dict[str, Any]:
        return {
            "mission": self.mission,
            "strategy": self.strategy,
            "variant_seed": self.variant_seed,
            "score": self.score,
            "passed": self.passed,
            "criteria": [c.to_dict() for c in self.criteria],
            "failure_categories": list(self.failure_categories),
            "ledger": self.ledger.to_dict(),
            "artifacts": dict(self.artifacts),
            "notes": list(self.notes),
        }


@dataclass
class FailureRecord:
    """What failed, and the concrete strategy change it caused.

    A learning claim requires all three links: failure record ->
    changed strategy -> rerun.  ``strategy_after`` must differ from
    ``strategy_before`` or the delta is not learning, it is luck.
    """

    mission: str
    score_before: float
    categories: list[str]
    strategy_before: str
    strategy_after: str
    change: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "mission": self.mission,
            "score_before": self.score_before,
            "categories": list(self.categories),
            "strategy_before": self.strategy_before,
            "strategy_after": self.strategy_after,
            "change": self.change,
            "strategy_changed": self.strategy_before != self.strategy_after,
        }


# ---------------------------------------------------------------- gates

def provider_gate(probe: Mapping[str, Any] | None = None,
                  env: Mapping[str, str] | None = None,
                  now: float | None = None) -> dict[str, Any]:
    """Live-provider proof gate.

    Presence of a key in the environment proves nothing (values are
    never read, only names).  ``verified_live`` requires a fresh probe
    record from an actual live call: provider, model, ok, timestamp.
    Anything else -- mock, local policy, stale probe, bare env var --
    is ``unverified`` and caps every claim at local-slice level.
    """
    if probe is not None and not isinstance(probe, Mapping):
        raise TypeError("probe must be a mapping or None")
    if env is not None and not isinstance(env, Mapping):
        raise TypeError("env must be a mapping or None")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))):
        raise TypeError("now must be epoch seconds (a number)")
    env = os.environ if env is None else env
    now = time.time() if now is None else now
    present = [n for n in PROVIDER_ENV_NAMES if env.get(n)]
    gate: dict[str, Any] = {
        "status": "unverified",
        "provider": None,
        "model": None,
        "env_names_present": present,
        "claim_ceiling": "local_slice_only",
        "reason": "no live provider probe; local/mock execution only",
    }
    if probe:
        checked = probe.get("checked_at")
        fresh = (isinstance(checked, (int, float))
                 and not isinstance(checked, bool)
                 and 0 <= now - float(checked) <= PROBE_FRESH_SECONDS)
        if probe.get("ok") is True and probe.get("provider") and probe.get("model") and fresh:
            gate.update(status="verified_live", provider=probe["provider"],
                        model=probe["model"], claim_ceiling="live_capability",
                        reason="fresh live probe record supplied")
        else:
            gate["reason"] = ("probe supplied but not a fresh successful live "
                              "call (ok/provider/model/checked_at required)")
            gate["provider"] = probe.get("provider")
            gate["model"] = probe.get("model")
    return gate


def deployment_smoke_gate(root: Path, repo_root: Path | None = None) -> dict[str, Any]:
    """Deployment smoke gate: the package imports and its CLI answers
    in a scrubbed subprocess, and the run root is writable.  Passing
    smoke proves deployability of the harness, never capability."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    ledger = Ledger()
    checks: dict[str, bool] = {}
    probe_file = root / ".smoke"
    try:
        probe_file.write_text("ok", encoding="utf-8")
        checks["root_writable"] = probe_file.read_text(encoding="utf-8") == "ok"
        probe_file.unlink()
    except OSError:
        checks["root_writable"] = False
    cwd = Path(repo_root) if repo_root else Path.cwd()
    try:
        # --help proves import + CLI wiring without recursing into
        # the smoke gate itself.
        proc = run_subprocess(
            [py(), "-m", "nomorals.capability_ladder", "--help"],
            cwd=cwd, ledger=ledger, timeout=30)
        checks["cli_help_exit_0"] = proc.returncode == 0
        checks["cli_help_lists_run"] = "run" in proc.stdout
    except (OSError, subprocess.TimeoutExpired):
        checks["cli_help_exit_0"] = False
        checks["cli_help_lists_run"] = False
    passed = all(checks.values())
    return {"status": "pass" if passed else "fail", "checks": checks,
            "note": "smoke proves the harness deploys; it is not capability proof"}


def validate_claims(report: Mapping[str, Any]) -> None:
    """Raise ClaimError if the report overclaims its evidence."""
    gates = report.get("gates", {})
    provider = gates.get("provider", {})
    baseline = report.get("baseline", {})
    claim = baseline.get("claim_level", "local_slice_only")
    if claim != "local_slice_only" and provider.get("status") != "verified_live":
        raise ClaimError(
            f"claim_level={claim!r} but provider is "
            f"{provider.get('status')!r}; mock/local runs cannot claim "
            "live capability")
    # Wave 19 live-proof ceiling: provider+deployment+surface records
    # each cap the claim; live_capability needs all three verified.
    tiers = ("local_slice_only", "provider_verified",
             "deployment_verified", "live_capability")
    if claim not in tiers:
        raise ClaimError(f"unknown claim_level {claim!r}")
    live_proof = gates.get("live_proof") or {}
    ceiling = live_proof.get("claim_ceiling")
    if ceiling is not None and tiers.index(claim) > tiers.index(ceiling):
        raise ClaimError(
            f"claim_level={claim!r} exceeds live-proof ceiling "
            f"{ceiling!r} (verified={live_proof.get('verified_kinds')}, "
            f"missing={live_proof.get('missing_kinds')}); a fresh live "
            "provider+deployment+surface probe set is required for "
            "live_capability")
    substrate = report.get("substrate_context", {})
    if substrate.get("weight_in_capability", 0) != 0:
        raise ClaimError("department/substrate score carries weight in a "
                         "capability number; scores never substitute for "
                         "capability proof")
    for mission in report.get("missions", []):
        for key in ("before", "after_same_variant", "after_heldout_variant"):
            attempt = mission.get(key) or {}
            led = attempt.get("ledger", {})
            if attempt.get("passed") and led.get("human_interventions", 0) > 0:
                raise ClaimError(
                    f"{mission.get('mission')} passed with "
                    f"{led['human_interventions']} human intervention(s); "
                    "unsupervised means zero")
        failure = mission.get("failure_record", {})
        if mission.get("learning_delta", 0) > 0 and not failure.get("strategy_changed"):
            raise ClaimError(
                f"{mission.get('mission')} claims a learning delta with no "
                "strategy change; failure -> changed strategy -> rerun is "
                "required")
    if baseline.get("unsupervised_all"):
        total = report.get("totals", {}).get("human_interventions", 0)
        if total != 0:
            raise ClaimError("unsupervised_all claimed with interventions > 0")


# A producer policy: (spec, workdir, ledger) -> artifact dict.
Producer = Callable[[Mapping[str, Any], Path, Ledger], dict[str, str]]
