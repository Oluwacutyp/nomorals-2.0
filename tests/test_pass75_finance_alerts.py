"""PASS #75: the finance alerts job actually runs — job→tool bindings pinned.

The defect (owner's EC2 jobs dump, 2026-10-21): the "finance alerts"
job failed EVERY run (every 900s) with "tool finance_alert failed".

Both sides of the mismatch:

* Job side (``agents/partner/runtime.py``, now ``finance/jobs.py``)::

      {"tool": "finance_alert",
       "args": {"action": "check", "deliver": True}}

  driven by the scheduler (``agents/scheduler.py::_run_tool``)::

      tools.call(tool, capabilities=CapabilitySet.all(), **args)

* Tool side (``finance/tools.py``)::

      def finance_alert(context: Any, action: str = "list", ...,
                        deliver: bool = False)

  The registry's dispatch (``tools/registry.py::_call_inner``) is
  ``spec.fn(**kwargs)`` — it NEVER supplies a ``context`` argument.
  The codebase's documented convention (``tools/autonomy.py``) is that
  scheduler-bound tools close over ``registry.context`` instead of
  taking it as a parameter. The finance family — 19 context-first
  tools registered through ``tools/finance.py`` — never got that
  binding, so every registry call raised::

      TypeError: finance_alert() missing 1 required positional
      argument: 'context'

  ``finance_digest`` (``def finance_digest(context)``) shared the
  defect: the Sunday digest job had never run either. Of all 27
  built-in job→tool binding instances, these two were the only ones
  that did not bind.

The fix binds the registry's context into the finance family's
functions at the ``tools/finance.py`` registration seam (the same
closure-over-``registry.context`` pattern ``pulse``/``briefing`` and
the ``__*_`` scheduler bridges already use), extracts the finance job
registrations into ``finance/jobs.py::ensure_finance_jobs`` like every
other job family, and nests proxylab's ``proxy_refresh`` job argument
under ``"args"`` (it sat at payload top level, where ``_run_tool``
never looks — the limit was silently dropped).

This suite pins the whole class: every built-in job→tool binding is
enumerated (ensure functions executed against a scratch scheduler +
the partner-runtime inline registrations) and verified against the
registered tool's real signature, and an AST guard watches the source
so a future literal registration cannot drift in unexamined.
"""

from __future__ import annotations

import ast
import inspect
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.agents.scheduler import Scheduler
from nomorals.core.policy import CapabilitySet
from nomorals.storage.db import Database
from nomorals.tools.registry import ToolRegistry


# ── harness ──────────────────────────────────────────────────────────

class _SchedNotifier:
    """The scheduler's own alert channel — recorded, not under test."""

    def __init__(self):
        self.calls = []

    def publish(self, kind, title, body="", **kw):
        self.calls.append({"kind": kind, "title": title, "body": body})
        return {"delivered": True, "channel": "test"}


class _ToolNotifier:
    """Replacement for ``agents.notifier.Notifier`` — the finance
    tools' delivery path (``Notifier(context).publish(...)``)."""

    published: list = []

    def __init__(self, context):
        self.context = context

    def publish(self, kind, title, body="", **kw):
        type(self).published.append(
            {"kind": kind, "title": title, "body": body})
        return {"delivered": True, "channel": "test"}


def _ctx(tmp_path, *, with_tools=True):
    db = Database(":memory:")
    db.migrate()
    ctx = SimpleNamespace(
        db=db,
        settings=SimpleNamespace(home_path=tmp_path,
                                 workspace_dir=str(tmp_path)),
        extras={},
        tools=None,
    )
    if with_tools:
        registry = ToolRegistry(ctx)
        registry.register_builtins()
        ctx.tools = registry
    return ctx


def _sched(ctx):
    sched = Scheduler(ctx)
    sched.notifier = _SchedNotifier()
    return sched


def _job_row(sched, name):
    rows = [j for j in sched.list_jobs() if j.get("name") == name]
    assert len(rows) == 1, f"expected one job named {name!r}, got {rows}"
    return rows[0]


def _runs(ctx, job_id):
    return ctx.db.query(
        "SELECT ok, result FROM schedule_runs WHERE job_id = ?",
        (job_id,))


def _payload(ctx, name):
    """The job's stored payload, read from the table the scheduler
    itself reads (list_jobs does not expose it)."""
    row = ctx.db.query_one(
        "SELECT payload FROM schedule_jobs WHERE name = ?", (name,))
    assert row is not None, f"no schedule_jobs row named {name!r}"
    return json.loads(row["payload"] or "{}")


def _last_result(ctx, job_id):
    """The full stored last_result (list_jobs truncates it to 300)."""
    row = ctx.db.query_one(
        "SELECT last_result FROM schedule_jobs WHERE id = ?", (job_id,))
    assert row is not None
    return row["last_result"] or ""


def _finance_env(monkeypatch, tmp_path, price_fn):
    """Point the alerts engine at a tmp store + a stubbed price source,
    and capture the tools' Notifier. Returns the tmp AlertStore."""
    from nomorals.finance import alerts as alerts_mod

    store = alerts_mod.AlertStore(tmp_path / "alerts.json")
    monkeypatch.setattr(alerts_mod, "AlertStore", lambda path=None: store)
    monkeypatch.setattr(alerts_mod, "_default_price_fn", price_fn)
    _ToolNotifier.published = []
    monkeypatch.setattr("nomorals.agents.notifier.Notifier", _ToolNotifier)
    return store


# ── (a) the alerts job runs end-to-end through the real scheduler ────

def test_finance_alerts_job_runs_and_records_ok(tmp_path, monkeypatch):
    _finance_env(monkeypatch, tmp_path, lambda s, m: {"price": 1.0})
    ctx = _ctx(tmp_path)
    sched = _sched(ctx)
    from nomorals.finance.jobs import ensure_finance_jobs

    ensure_finance_jobs(sched)
    row = _job_row(sched, "finance alerts")
    out = sched.run_now(row["id"])
    assert out["ok"] is True, out
    last = _last_result(ctx, row["id"])
    assert not last.startswith("job failed"), last
    assert last.startswith("finance_alert:"), last
    runs = _runs(ctx, row["id"])
    assert len(runs) == 1 and runs[0]["ok"] == 1, runs


def test_finance_jobs_registered_with_the_runtime_specs(tmp_path):
    ctx = _ctx(tmp_path, with_tools=False)
    sched = _sched(ctx)
    from nomorals.finance.jobs import ensure_finance_jobs

    out = ensure_finance_jobs(sched)
    assert {o["name"] for o in out} == {"finance alerts", "finance digest"}
    alerts = _job_row(sched, "finance alerts")
    assert alerts["spec"] == "every 900s", alerts["spec"]
    assert _payload(ctx, "finance alerts") == {
        "tool": "finance_alert",
        "args": {"action": "check", "deliver": True},
    }
    digest = _job_row(sched, "finance digest")
    assert digest["spec"] == "cron 0 9 * * SUN", digest["spec"]
    assert _payload(ctx, "finance digest") == {
        "tool": "finance_digest", "args": {},
    }
    # idempotent: a second registration changes nothing
    ensure_finance_jobs(sched)
    assert len([j for j in sched.list_jobs()
                if j["name"].startswith("finance ")]) == 2


# ── (b) a met condition delivers exactly one alert via the Notifier ──

def test_alert_condition_met_publishes_once_via_notifier(
        tmp_path, monkeypatch):
    store = _finance_env(
        monkeypatch, tmp_path,
        lambda s, m: {"price": 150.0, "change_pct_24h": 2.0})
    from nomorals.finance.alerts import add_alert

    add_alert("price_above", "BTC", 100.0, store=store)
    ctx = _ctx(tmp_path)
    sched = _sched(ctx)
    from nomorals.finance.jobs import ensure_finance_jobs

    ensure_finance_jobs(sched)
    out = sched.run_now(_job_row(sched, "finance alerts")["id"])
    assert out["ok"] is True, out
    assert len(_ToolNotifier.published) == 1, _ToolNotifier.published
    note = _ToolNotifier.published[0]
    assert note["kind"] == "price_alert", note
    assert "BTC" in note["title"], note
    row = _job_row(sched, "finance alerts")
    last = _last_result(ctx, row["id"])
    assert "fired: 1" in last, last


# ── (c) no condition met / no data = honest quiet success ────────────

def test_no_condition_met_is_quiet_success(tmp_path, monkeypatch):
    store = _finance_env(
        monkeypatch, tmp_path,
        lambda s, m: {"price": 50.0, "change_pct_24h": 0.5})
    from nomorals.finance.alerts import add_alert

    add_alert("price_above", "BTC", 100.0, store=store)
    ctx = _ctx(tmp_path)
    sched = _sched(ctx)
    from nomorals.finance.jobs import ensure_finance_jobs

    ensure_finance_jobs(sched)
    out = sched.run_now(_job_row(sched, "finance alerts")["id"])
    assert out["ok"] is True, out
    assert _ToolNotifier.published == []
    row = _job_row(sched, "finance alerts")
    last = _last_result(ctx, row["id"])
    assert "fired: 0" in last, last


def test_price_source_unavailable_is_quiet_success(tmp_path, monkeypatch):
    # The alerts engine's documented contract: a dead source is
    # "no data", not a crash — the run records a clean no-fire success.
    store = _finance_env(monkeypatch, tmp_path, lambda s, m: None)
    from nomorals.finance.alerts import add_alert

    add_alert("price_above", "BTC", 100.0, store=store)
    ctx = _ctx(tmp_path)
    sched = _sched(ctx)
    from nomorals.finance.jobs import ensure_finance_jobs

    ensure_finance_jobs(sched)
    out = sched.run_now(_job_row(sched, "finance alerts")["id"])
    assert out["ok"] is True, out
    assert _ToolNotifier.published == []


# ── (e) the digest job shared the defect — it runs now too ───────────

def test_finance_digest_job_runs_and_publishes(tmp_path, monkeypatch):
    _ToolNotifier.published = []
    monkeypatch.setattr("nomorals.agents.notifier.Notifier", _ToolNotifier)
    ctx = _ctx(tmp_path)
    sched = _sched(ctx)
    from nomorals.finance.jobs import ensure_finance_jobs

    ensure_finance_jobs(sched)
    row = _job_row(sched, "finance digest")
    out = sched.run_now(row["id"])
    assert out["ok"] is True, out
    last = _last_result(ctx, row["id"])
    assert not last.startswith("job failed"), last
    kinds = [p["kind"] for p in _ToolNotifier.published]
    assert kinds == ["finance_digest"], _ToolNotifier.published


# ── (d) the binding contract over every built-in job ─────────────────

#: The partner runtime's inline tool-job registrations (its boot block
#: has no ensure function): job name → (tool, args). Everything else
#: built-in registers through an ensure_* function and is collected by
#: executing them, below.
INLINE_RUNTIME_BINDINGS = {
    "improvement tick": ("improve", {"action": "cycle"}),
    "mining session": ("train_mine", {}),
    "research organ tick": ("research_organ_tick", {}),
    "wisdom organ tick": ("wisdom_organ_tick", {}),
    # NOTE: there is deliberately no "memory consolidation (organ loop)"
    # entry — that duplicate registration was removed; consolidation has
    # exactly one registration, the cadence job, collected above via
    # ensure_consolidation_job (tool "memory", action "consolidate").
    "cognitive loop": ("autonomy", {"action": "tick"}),
    "monitor tick": ("monitor", {"action": "tick"}),
    # social/drafts.py schedule_post arms a one-shot __draft_post__
    # job per draft (tool-created class, like proxy_refresh).
    "draft post (one-shot)": (
        "__draft_post__", {"draft_id": "probe", "platforms": []}),
}


def _collect_ensure_bindings(ctx, sched):
    """Execute every built-in ensure_* job registration against the
    scratch scheduler; return ({(tool, args-json): job name}, errors)."""
    from nomorals.agency.wiring import ensure_agency_shift_job
    from nomorals.agents.dayrecord import ensure_day_derivation_job
    from nomorals.agents.delegation_manager import (
        ensure_delegation_manager_job)
    from nomorals.agents.group_rhythm import ensure_group_rhythm_job
    from nomorals.agents.modes import ensure_agent_modes_tick_job
    from nomorals.agents.morning_briefing import ensure_briefing_job
    from nomorals.agents.morning_pulse import (
        ensure_pulse_job, ensure_pulse_jobs)
    from nomorals.agents.news_jobs import ensure_news_jobs
    from nomorals.agents.betdesk.jobs import ensure_betdesk_jobs
    from nomorals.agents.marketdesk.jobs import ensure_marketdesk_jobs
    from nomorals.agents.afternoon_pulse import ensure_afternoon_pulse_job
    from nomorals.agents.evening_pulse import ensure_evening_pulse_job
    from nomorals.agents.offline_host import ensure_offline_sync_job
    from nomorals.agents.outcome_steward import ensure_outcome_steward_job
    from nomorals.agents.research_loop import ensure_research_job
    from nomorals.agents.scheduler import ensure_persona_jobs
    from nomorals.agents.shorts_publisher import ensure_shorts_publisher_job
    from nomorals.agents.skill_evolution import ensure_improvement_schedule
    from nomorals.agents.swarm_board import ensure_swarm_board_job
    from nomorals.agents.watcher import ensure_watch_loop_job
    from nomorals.agents.watchers import ensure_sweeper_job
    from nomorals.agents.workflow.runner import ensure_workflow_job
    from nomorals.autonomy.presence import ensure_heartbeat_job
    from nomorals.autonomy.unified import ensure_unified_scheduler_job
    from nomorals.backup.jobs import ensure_backup_jobs
    from nomorals.cognition.calibration_loop import (
        ensure_calibration_loop_job)
    from nomorals.cognition.failure_loop import ensure_failure_loop_job
    from nomorals.commerce.dunning import ensure_dunning_job
    from nomorals.community.digest import ensure_group_ritual_job
    from nomorals.community.orchestration import ensure_orchestration_job
    from nomorals.finance.jobs import ensure_finance_jobs
    from nomorals.games.tournaments_seasons import ensure_season_tick_job
    from nomorals.health.drift import ensure_health_drift_job
    from nomorals.immune.wiring import ensure_immune_sampler_job
    from nomorals.media.explore.jobs import ensure_explore_jobs
    from nomorals.media.source_jobs import ensure_source_health_jobs
    from nomorals.memory.cadence import ensure_consolidation_job
    from nomorals.agents.improvement import ensure_braineval_job
    from nomorals.agents.motivation import ensure_motivation_jobs
    from nomorals.missions.golden import (
        ensure_golden_job, ensure_mission_health_job)
    from nomorals.tools.models_provision import ensure_provisioning_job
    # Wave-12E second layer: variable-tool registrars that landed
    # after the contract; executed here so their bindings are
    # bind-checked like every other family, not waived.
    from nomorals.agents.cognition import ensure_cognitive_loop_job
    from nomorals.books.jobs import ensure_story_jobs
    from nomorals.learn.jobs import ensure_learn_due_job
    from nomorals.legacy.jobs import ensure_legacy_watch_job
    from nomorals.legal.jobs import ensure_legal_jobs
    from nomorals.marketing.jobs import ensure_marketing_jobs
    from nomorals.power.jobs import ensure_power_tick_job
    from nomorals.storage.health import ensure_housekeeping_job
    from nomorals.sync.jobs import ensure_sync_job
    from nomorals.tools.autonomy import ensure_organ_bus_drain_job
    from nomorals.travel.watchers import (
        ensure_schedule as ensure_price_watch_schedule)
    from nomorals.missions.render_driver import ensure_render_tick_job
    from nomorals.shows.scheduling import ensure_show_schedule_job
    from nomorals.social.chat.group_backup import ensure_group_backup_job
    from nomorals.social.chat.group_roster_diff import (
        ensure_group_roster_diff_job)
    from nomorals.social.chat.whatsapp_digest import ensure_group_digest_job
    from nomorals.storage.parity import ensure_shadow_parity_job
    from nomorals.training.continual_driver import ensure_continual_update_job
    from nomorals.workspace.rooms import ensure_rooms_tick_job

    calls = [
        ("agency shift", lambda: ensure_agency_shift_job(sched)),
        ("agent modes tick", lambda: ensure_agent_modes_tick_job(sched)),
        ("immune sampler", lambda: ensure_immune_sampler_job(sched)),
        ("rooms tick", lambda: ensure_rooms_tick_job(ctx)),
        ("watchers sweep", lambda: ensure_sweeper_job(ctx)),
        ("memory cadence", lambda: ensure_consolidation_job(
            ctx, scheduler_factory=Scheduler)),
        ("persona jobs", lambda: ensure_persona_jobs(ctx)),
        ("presence heartbeat", lambda: ensure_heartbeat_job(sched)),
        ("briefing", lambda: ensure_briefing_job(ctx)),
        ("pulse jobs", lambda: ensure_pulse_jobs(ctx)),
        ("pulse (legacy single)", lambda: ensure_pulse_job(ctx)),
        ("afternoon pulse", lambda: ensure_afternoon_pulse_job(ctx)),
        ("evening pulse", lambda: ensure_evening_pulse_job(ctx)),
        ("research loop", lambda: ensure_research_job(ctx)),
        ("improvement schedule", lambda: ensure_improvement_schedule(ctx)),
        ("finance jobs", lambda: ensure_finance_jobs(sched)),
        ("news jobs", lambda: ensure_news_jobs(sched)),
        ("motivation jobs", lambda: ensure_motivation_jobs(ctx)),
        ("betdesk jobs", lambda: ensure_betdesk_jobs(sched)),
        ("marketdesk jobs", lambda: ensure_marketdesk_jobs(sched)),
        ("download source health", lambda: ensure_source_health_jobs(sched)),
        ("day derivation", lambda: ensure_day_derivation_job(sched)),
        ("outcome steward sweep",
         lambda: ensure_outcome_steward_job(sched)),
        ("shorts publisher", lambda: ensure_shorts_publisher_job(sched)),
        ("orchestration tick", lambda: ensure_orchestration_job(sched)),
        ("exploration sweeps", lambda: ensure_explore_jobs(sched)),
        ("shadow parity", lambda: ensure_shadow_parity_job(
            ctx, scheduler_factory=Scheduler)),
        ("delegation manager tick",
         lambda: ensure_delegation_manager_job(sched)),
        ("group rhythm tick", lambda: ensure_group_rhythm_job(sched)),
        ("offline sync tick", lambda: ensure_offline_sync_job(sched)),
        ("swarm board tick", lambda: ensure_swarm_board_job(sched)),
        ("watch loop tick", lambda: ensure_watch_loop_job(sched)),
        ("workflow tick", lambda: ensure_workflow_job(sched)),
        ("unified scheduler tick",
         lambda: ensure_unified_scheduler_job(sched)),
        ("backup jobs", lambda: ensure_backup_jobs(sched)),
        ("calibration loop tick",
         lambda: ensure_calibration_loop_job(sched)),
        ("failure loop tick", lambda: ensure_failure_loop_job(sched)),
        ("dunning tick", lambda: ensure_dunning_job(sched)),
        ("group ritual tick", lambda: ensure_group_ritual_job(sched)),
        ("season tick", lambda: ensure_season_tick_job(sched)),
        ("health drift tick", lambda: ensure_health_drift_job(sched)),
        ("render tick", lambda: ensure_render_tick_job(sched)),
        ("show schedule tick", lambda: ensure_show_schedule_job(sched)),
        ("group backup tick", lambda: ensure_group_backup_job(sched)),
        ("group roster diff tick",
         lambda: ensure_group_roster_diff_job(sched)),
        ("group digest tick", lambda: ensure_group_digest_job(sched)),
        ("continual update tick",
         lambda: ensure_continual_update_job(sched)),
        # Wave-12E classification: these four registrars landed after
        # the contract was written and were never enumerated, which
        # is the whole pre-existing failure — the bindings themselves
        # bind (cognition actions braineval_feed/golden_run/
        # mission_health, __provisioning_tick__ ()). Executing the
        # real ensure functions keeps them bind-checked, not waived.
        ("braineval feed", lambda: ensure_braineval_job(sched)),
        ("golden missions", lambda: ensure_golden_job(sched)),
        ("mission health", lambda: ensure_mission_health_job(sched)),
        ("provisioning health", lambda: ensure_provisioning_job(sched)),
        ("cognitive loop job",
         lambda: ensure_cognitive_loop_job(ctx, sched, force=True)),
        ("story jobs", lambda: ensure_story_jobs(sched)),
        ("learn due", lambda: ensure_learn_due_job(sched)),
        ("legacy watch", lambda: ensure_legacy_watch_job(sched)),
        ("legal jobs", lambda: ensure_legal_jobs(sched)),
        ("marketing jobs", lambda: ensure_marketing_jobs(sched)),
        ("power tick", lambda: ensure_power_tick_job(sched)),
        ("storage housekeeping",
         lambda: ensure_housekeeping_job(ctx, scheduler=sched)),
        ("sync tick", lambda: ensure_sync_job(sched)),
        ("organ bus drain", lambda: ensure_organ_bus_drain_job(sched)),
        ("price watch", lambda: ensure_price_watch_schedule(sched)),
    ]
    errors = {}
    for label, fn in calls:
        try:
            fn()
        except Exception as exc:  # noqa: BLE001 - collected, asserted below
            errors[label] = f"{type(exc).__name__}: {exc}"
    bindings = {}
    for row in ctx.db.query(
            "SELECT name, payload_kind, payload FROM schedule_jobs"):
        if row.get("payload_kind") != "tool":
            continue
        try:
            payload = json.loads(row.get("payload") or "{}")
        except ValueError:
            continue
        tool = payload.get("tool")
        if not tool:
            continue
        args = payload.get("args") or {}
        bindings[(tool, json.dumps(args, sort_keys=True))] = row["name"]
    return bindings, errors


def test_every_builtin_job_tool_binding_binds(tmp_path):
    ctx = _ctx(tmp_path, with_tools=False)
    sched = _sched(ctx)
    bindings, errors = _collect_ensure_bindings(ctx, sched)
    assert errors == {}, f"ensure registrations failed: {errors}"
    for job_name, (tool, args) in INLINE_RUNTIME_BINDINGS.items():
        bindings[(tool, json.dumps(args, sort_keys=True))] = job_name
    # coverage sanity: the enumeration must actually see the families
    tools_seen = {tool for tool, _ in bindings}
    for expected in ("finance_alert", "finance_digest", "pulse", "briefing",
                     "memory", "room", "watch", "research_loop", "improve",
                     "skill_evolve", "skill_synthesize",
                     "__presence_heartbeat__", "__agency_shift__",
                     "__agent_modes_tick__", "__immune_sampler__"):
        assert expected in tools_seen, \
            f"enumeration missed {expected!r}; saw {sorted(tools_seen)}"
    assert len(bindings) >= 24, f"only {len(bindings)} bindings enumerated"

    registry = ToolRegistry(SimpleNamespace(db=None, settings=None))
    registry.register_builtins()
    failures = []
    for (tool, args_json), job_name in sorted(bindings.items()):
        args = json.loads(args_json)
        spec = registry._tools.get(tool)
        if spec is None:
            failures.append(f"{job_name}: tool {tool!r} not in registry")
            continue
        try:
            # The scheduler's exact call shape: registry dispatch calls
            # spec.fn(**args) — bind exactly that against the real
            # (post-binding) signature.
            inspect.signature(spec.fn).bind(**args)
        except Exception as exc:  # noqa: BLE001 - collected per binding
            failures.append(f"{job_name} → {tool}{args}: {exc}")
    assert failures == [], "unbindable job→tool bindings:\n" + "\n".join(
        failures)


#: Files whose scheduler.add payload names its tool through a variable
#: (a module constant or a loop variable) — the AST guard below cannot
#: read those statically; they are covered by executing their ensure
#: functions / the inline table above. A NEW file appearing here fails
#: the guard until a human classifies its registration.
_VARIABLE_TOOL_FILES = {
    # Wave-12E reclassification: the AST guard sees only scheduler
    # .add(...) calls whose payload dict is a direct argument. The
    # 24 files formerly listed here refactored to helper-built
    # payloads (invisible to the guard) — they remain covered by
    # executing their ensure functions in the enumeration above.
    # These 12 are the variable-tool registrations the guard can
    # still see; each is likewise executed in the enumeration
    # (social/drafts via the inline table). A NEW file appearing
    # here fails the guard until classified.
    "agents/cognition.py",       # {"tool": COGNITIVE_LOOP_TOOL}
    "books/jobs.py",             # {"tool": entry.get("tool") or ...}
    "learn/jobs.py",             # {"tool": LEARN_DUE_TOOL}
    "legacy/jobs.py",            # {"tool": LEGACY_WATCH_TOOL}
    "legal/jobs.py",             # loop {"tool": tool}
    "marketing/jobs.py",         # job-def dicts {"tool": *_TICK_TOOL}
    "power/jobs.py",             # {"tool": POWER_TOOL}
    "social/drafts.py",          # {"tool": DRAFT_POST_TOOL}
    "storage/health.py",         # {"tool": HOUSEKEEPING_TOOL}
    "sync/jobs.py",              # {"tool": SYNC_TOOL}
    "tools/autonomy.py",         # {"tool": ORGAN_BUS_DRAIN_TOOL}
    "travel/watchers.py",        # {"tool": PRICE_WATCH_TOOL}
}


def _literal_tool_payloads():
    """AST-scan nomorals/ for scheduler.add(...) calls whose payload
    dict literal carries a "tool" key. Yields (relpath, tool, keys)."""
    root = Path(__file__).resolve().parent.parent / "nomorals"
    found = []
    for path in sorted(root.rglob("*.py")):
        rel = str(path.relative_to(root))
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if not (isinstance(func, ast.Attribute) and func.attr == "add"):
                continue
            dicts = [a for a in node.args if isinstance(a, ast.Dict)]
            dicts += [k.value for k in node.keywords
                      if isinstance(k.value, ast.Dict)]
            for d in dicts:
                keys = {}
                for k, v in zip(d.keys, d.values):
                    if isinstance(k, ast.Constant) \
                            and isinstance(k.value, str):
                        keys[k.value] = v
                if "tool" not in keys:
                    continue
                tool_v = keys["tool"]
                tool = tool_v.value if isinstance(tool_v, ast.Constant) \
                    else None
                found.append((rel, tool, sorted(keys)))
    return found


def test_literal_job_payloads_are_wellformed_and_covered(tmp_path):
    ctx = _ctx(tmp_path, with_tools=False)
    sched = _sched(ctx)
    bindings, errors = _collect_ensure_bindings(ctx, sched)
    assert errors == {}
    covered_tools = {tool for tool, _ in bindings}
    covered_tools |= {tool for tool, _ in INLINE_RUNTIME_BINDINGS.values()}
    covered_tools.add("proxy_refresh")  # created by the proxy_schedule
    # tool, verified end-to-end in test_proxy_schedule_job_payload below
    covered_tools.add("novel_write")  # created by the novel_cadence
    # tool, verified end-to-end in
    # test_novel_cadence_job_payload_binds below

    problems = []
    variable_files = set()
    for rel, tool, keys in _literal_tool_payloads():
        if set(keys) - {"tool", "args"}:
            problems.append(
                f"{rel}: payload keys {keys} — arguments outside 'args' "
                "are silently dropped by the scheduler's _run_tool")
        if tool is None:
            variable_files.add(rel)
        elif tool not in covered_tools:
            problems.append(
                f"{rel}: job binds tool {tool!r}, which the binding "
                "contract does not enumerate — classify it in "
                "test_pass75_finance_alerts.py")
    assert problems == [], "\n".join(problems)
    assert variable_files == _VARIABLE_TOOL_FILES, (
        f"variable-tool registration files changed: "
        f"{sorted(variable_files)} != {sorted(_VARIABLE_TOOL_FILES)} — "
        "classify the new registration in the contract enumeration")


def test_proxy_schedule_job_payload_nests_its_args(tmp_path):
    # The proxy_schedule TOOL creates the proxy_refresh job; its limit
    # must sit under "args" where _run_tool looks for it.
    ctx = _ctx(tmp_path)
    registry = ctx.tools
    # Scheduler call shape: _run_tool passes CapabilitySet.all();
    # a bare call is deny-closed for sys.config (wave-12E root
    # cause of this test's second pre-existing failure).
    outcome = registry.call("proxy_schedule", enabled="true",
                            every_minutes="30",
                            capabilities=CapabilitySet.all())
    assert outcome.ok, getattr(outcome.error, "message", outcome.error)
    payload = _payload(ctx, "proxy_refresh")
    assert payload == {"tool": "proxy_refresh",
                       "args": {"limit": "150"}}, payload


def test_novel_cadence_job_payload_binds(tmp_path):
    # The novel_cadence TOOL creates the novel_write job (books/
    # tools.py, re-registered at boot by books/jobs.py): its payload
    # must sit under "args" and bind novel_write(slug, n=...) — the
    # same tool-created-job class as proxy_refresh above.
    ctx = _ctx(tmp_path)
    sched = _sched(ctx)
    ctx.scheduler = sched
    outcome = ctx.tools.call("novel_cadence", slug="wave12e-probe",
                             cadence="daily",
                             capabilities=CapabilitySet.all())
    assert outcome.ok, getattr(outcome.error, "message", outcome.error)
    payload = _payload(ctx, "novel cadence wave12e-probe")
    assert payload == {"tool": "novel_write",
                       "args": {"slug": "wave12e-probe", "n": 1}}, payload
    spec = ctx.tools._tools.get("novel_write")
    assert spec is not None
    inspect.signature(spec.fn).bind(**payload["args"])
