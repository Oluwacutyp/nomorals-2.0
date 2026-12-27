"""Capability ladder: vertical mission proof, not score theatre.

Twenty-four unsupervised missions Devon must complete end-to-end --
research-build-test, multi-group ops, self-improve own module,
long-horizon recovery, wave-19's harder combinations (novel-fault
anticipation/heal, multi-tenant stranger onboarding,
research-build-ship with rollback), and wave-20's (multi-route
parity exactly-once under route failure + live-edit limits,
polyglot/work-kind routing under GIL/blocking wedge + owner latency,
tech-radar stale-assumption adoption with canary/rollback), and
wave-21's (stranger roster/moderation parity with silent members
and duplicate delivery, deployment crash/rollback with honest
velocity, suite-failure causal heal that must generalise), and wave-23's
(multi-surface command parity: same personal command end-to-end on
Telegram/WhatsApp/CLI through the real parity dispatcher, long
lossless-chunked reply, private-lane remedy, non-delivering
gateway honesty + exactly-once recovery), and wave-24's
(adversarial group economy + moderation: canonical identity across
spellings without LID false-merge, exactly-once ledger under
duplicates/concurrency, sanitizer-collision tenant isolation,
caps/mining decay, prize funding, tenant-scoped identity history
through the real economy/registry departments), and wave-28's
(arena living world + governance: tenant-local day/night economy,
referendum laws bending tax per tenant, generated NPCs/news with
novelty, exactly-once tick under duplicate/concurrent firing
through the real arena; home automation: presence hysteresis,
safety interlocks with owner sovereignty, scene partial-failure
reporting, away-queue TTL/idempotency, tariff energy budget +
critical-protected load shed through the real home hub), and wave-31's
(arena full season: season lifecycle/rewards/archive/reset composing
quests, land, combat, justice, markets, referendum governance and
generated living events over one canonical economy in two tenants,
exactly-once tick + department command hub), and wave-34's
(design/fun: rotating themed generative identities, rich cards,
platform parity, WCAG contrast and engineered delight against the
Empire/LifeSim/RichCards aesthetics benchmark), and wave-35's
(multi-tenant living world adversarial: four tenants incl. a
sanitizer-collision pair, cross-tenant citizen/config attacks,
concurrent exactly-once money/tick, restart durability; home/away
automation failure: dead backend, jammed route behind the owner
gate, adversarial geofence fixes, away-plan partial verify, hazard
egress, offline queue vs gate revocation, sync conflict, share
expiry, optimizer/demand response), and wave-55's
(anticipation composed tail: generated curriculum over every
mechanism/tier, disjoint train/eval, discriminative teaching,
catastrophic-hold pre-mortem, labelled idle; self-evolution gate:
held-out evidence, canary abort/healthy, exact rollback, owner
override recorded, velocity fed with static named, curriculum
cycle proposing its own teaching; host takeover zero-config:
five fake hosts, one-command permission with no self-grant,
per-flavor provisioning, natural language, headed/headless same
profile, clarify-never-guess, discovery refresh, scoped
degradation, owner stop/resume) -- each
with seeded held-out variants, an independent verifier, before/after
scoring, a failure record that must cause a changed strategy before
any learning delta is claimed, and time/cost/intervention accounting.
Mock/local execution is labelled unverified; department scores are
substrate context with weight 0 in every capability number.  Live
claims are capped by the live-proof harness (provider+deployment+
surface probe records, validated only -- no traffic, no credentials).

Wave 20 also tracks evolution velocity over a durable append-only
run-history ledger: a static system is a named ``static_regression``,
never silent, and velocity never raises the claim ceiling.  Wave 21
adds live-schedule readiness (``schedule.py``): a daily job spec and
dry-run installer for record-history runs with a velocity alert
(exit 2), feeding tech-radar stale/lag inputs when present.  No real
schedule is installed from here.

Standalone: ``python -m nomorals.capability_ladder run --seed 17``
"""

from .core import SCHEMA, ClaimError, Ledger, deployment_smoke_gate, provider_gate, validate_claims
from .daily import (
                   DAILY_JOB,
                   TICK_TOOL,
                   ensure_daily_ladder,
                   ensure_daily_ladder_job,
                   register_daily_tick_tool,
                   run_daily_tick,
)
from .evolution import (
                   EvolutionError,
                   default_state_dir,
                   ledger_path,
                   load_history,
                   record_run,
                   velocity_report,
)
from .live_proof import LIVE_ORDER_STEPS, aggregate_live_proof_evidence, evaluate_live_order_sequence, make_probe_record, validate_live_proof, validate_probe_record
from .query import (
                   CAPABILITY_LADDER_QUERY_ACTIONS,
                   capability_ladder_is_write,
                   capability_ladder_query,
                   format_capability_ladder_query,
)
from .runner import run_ladder, run_mission, write_report
from .schedule import build_daily_job_spec, daily_run, install_schedule, load_tech_radar_inputs
from .variants import (
                   HARDER_MISSIONS,
                   MISSIONS,
                   WAVE20_MISSIONS,
                   WAVE21_MISSIONS,
                   WAVE23_MISSIONS,
                   WAVE24_MISSIONS,
                   WAVE28_MISSIONS,
                   WAVE31_MISSIONS,
                   WAVE34_MISSIONS,
                   WAVE35_MISSIONS,
                   WAVE55_MISSIONS,
)

__all__ = [
    "SCHEMA", "MISSIONS", "HARDER_MISSIONS", "WAVE20_MISSIONS",
    "WAVE21_MISSIONS", "WAVE23_MISSIONS", "WAVE24_MISSIONS",
    "WAVE28_MISSIONS", "WAVE31_MISSIONS", "WAVE34_MISSIONS",
    "WAVE35_MISSIONS", "WAVE55_MISSIONS",
    "ClaimError", "Ledger",
    "deployment_smoke_gate", "provider_gate", "validate_claims",
    "make_probe_record", "validate_live_proof", "validate_probe_record",
    "aggregate_live_proof_evidence", "evaluate_live_order_sequence",
    "LIVE_ORDER_STEPS",
    "run_ladder", "run_mission", "write_report",
    "EvolutionError", "default_state_dir", "ledger_path",
    "load_history", "record_run", "velocity_report",
    "build_daily_job_spec", "daily_run", "install_schedule",
    "load_tech_radar_inputs",
    # wave 22 daily wiring
    "DAILY_JOB", "TICK_TOOL", "ensure_daily_ladder",
    "ensure_daily_ladder_job", "register_daily_tick_tool",
    "run_daily_tick",
    # wave 269 parity query
    "CAPABILITY_LADDER_QUERY_ACTIONS", "capability_ladder_is_write",
    "capability_ladder_query", "format_capability_ladder_query",
]
