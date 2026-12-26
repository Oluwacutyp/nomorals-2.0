"""Profile-aware runtime sizing (wave-3): same system, every machine.

Stephanie's rule pinned here: fast never means design down.
Capability fields are invariant across profiles and immune to live
pressure; only scheduling widths adapt.  Owner/env/settings overrides
always win over profile + live signals.  Auto sizing never breaches
the fairness floor (owner reserve >= 1, command lane >= 1, groups
parallel-fair), and big hardware scales widths up generously.
"""
from types import SimpleNamespace

from nomorals.core.lanes import (
    PriorityLaneExecutor,
    default_reserve,
    default_workers,
)
from nomorals.core.profile import EnvironmentProfile, detect_live_signals
from nomorals.core.profile_visible import (
    profile_runtime_report,
    profile_summary,
    profile_truth,
)
from nomorals.core.runtune import (
    CAPABILITY_INVARIANTS,
    FAIRNESS_FLOORS,
    KNOWN_KINDS,
    SIZING_KNOBS,
    build_tune,
    profile_department_gap,
)

CANONICAL = {  # kind -> (cpu, ram_mb, vcpu envelope)
    "embedded": (1, 1024, (1, 1, 2)),
    "termux": (4, 4096, (1, 2, 3)),
    "mobile": (4, 4096, (1, 2, 3)),
    "vps": (4, 8192, (2, 4, 8)),
    "pc": (8, 16384, (2, 4, 8)),
    "workstation": (16, 65536, (4, 8, 16)),
}
ORDER = ["embedded", "termux", "vps", "pc", "workstation"]


def _profile(kind, cpu=None, mem=None):
    c, m, (lo, mid, hi) = CANONICAL[kind]
    return EnvironmentProfile(
        kind=kind, min_vcpus=lo, target_vcpus=mid, max_vcpus=hi,
        cpu=cpu or c, memory_mb=mem or m, detail=f"canonical {kind}")


def _calm(prof, **kw):
    cpu, mem, _ = CANONICAL[prof.kind]
    pins = dict(cpu=prof.cpu or cpu, load=0.1,
                ram_total_mb=prof.memory_mb or mem,
                ram_available_mb=(prof.memory_mb or mem) // 2,
                battery_percent=None, charging=None, thermal_c=None,
                gpu=False)
    pins.update(kw)
    return detect_live_signals(prof, **pins)


def _tune(kind, settings=None, environ=None, live=None, **prof_kw):
    prof = _profile(kind, **prof_kw)
    return build_tune(settings, profile=prof,
                      live=live if live is not None else _calm(prof),
                      environ={} if environ is None else environ)


# ── capability invariance (Stephanie rule) ───────────────────────────

def test_capability_invariant_across_all_profiles():
    caps = {kind: _tune(kind).capability_dict() for kind in KNOWN_KINDS}
    for kind, cap in caps.items():
        assert cap == CAPABILITY_INVARIANTS, (kind, cap)
    # context quality / model depth / autonomy never design down
    assert caps["embedded"]["context_budget_tokens"] == \
        caps["workstation"]["context_budget_tokens"]
    assert caps["termux"]["model_pref"] == caps["workstation"]["model_pref"]


def test_capability_immune_to_live_pressure():
    prof = _profile("termux")
    heavy = _calm(prof, load=40.0, ram_available_mb=64,
                  battery_percent=5.0, charging=False, thermal_c=95.0)
    assert heavy.pressure == "heavy"
    tune = build_tune(None, profile=prof, live=heavy, environ={})
    assert tune.capability_dict() == CAPABILITY_INVARIANTS


# ── sizing monotonic + floors + scale-up ─────────────────────────────

def test_sizing_monotonic_embedded_to_workstation():
    tunes = {k: _tune(k) for k in ORDER}
    for knob in SIZING_KNOBS:
        seq = [tunes[k].sizing.width(knob) for k in ORDER]
        assert seq == sorted(seq), (knob, seq)
    # chats/downloads/missions scheduling widths also grow
    for attr in ("max_parallel_chats", "max_concurrent_downloads",
                 "mission_max_concurrent", "threads"):
        seq = [getattr(tunes[k], attr) for k in ORDER]
        assert seq == sorted(seq), (attr, seq)


def test_fairness_floors_on_smallest_profile():
    for kind in ("embedded", "termux", "mobile"):
        sizing = _tune(kind).sizing
        for knob, floor in FAIRNESS_FLOORS.items():
            assert sizing.width(knob) >= floor, (kind, knob)
        assert sizing.owner_reserve >= 1
        assert sizing.command_fast_lane_width >= 1
        assert sizing.group_actor_parallelism >= 2
        assert sizing.lane_workers > sizing.owner_reserve


def test_big_hardware_scales_up_generously():
    base = _tune("workstation")
    big = _tune("workstation", cpu=64, mem=262144)
    assert big.sizing.lane_workers > base.sizing.lane_workers
    assert big.sizing.group_actor_parallelism > \
        base.sizing.group_actor_parallelism
    assert big.threads > base.threads
    gpu = _tune("pc", live=_calm(_profile("pc"), gpu={
        "has_gpu": True, "name": "TestGPU", "vram_gb": 24.0,
        "path": "local"}))
    assert gpu.live.gpu_present
    assert gpu.sizing.tool_batch_width >= _tune("pc").sizing.tool_batch_width


# ── live pressure sheds background only ──────────────────────────────

def test_pressure_shrinks_background_not_owner_or_command():
    calm = _tune("workstation")
    prof = _profile("workstation")
    heavy = _calm(prof, load=200.0, ram_available_mb=1024,
                  thermal_c=92.0)
    assert heavy.pressure == "heavy"
    shed = build_tune(None, profile=prof, live=heavy, environ={})
    assert shed.sizing.owner_reserve == calm.sizing.owner_reserve
    assert shed.sizing.command_fast_lane_width == \
        calm.sizing.command_fast_lane_width
    assert shed.sizing.background_width < calm.sizing.background_width
    assert shed.sizing.scheduler_concurrency < \
        calm.sizing.scheduler_concurrency
    assert shed.max_concurrent_downloads < calm.max_concurrent_downloads
    assert shed.mission_max_concurrent < calm.mission_max_concurrent
    for knob, floor in FAIRNESS_FLOORS.items():
        assert shed.sizing.width(knob) >= floor, knob
    assert any("live pressure heavy" in n for n in shed.notes)


def test_battery_and_thermal_pressure_on_termux():
    prof = _profile("termux")
    low = _calm(prof, battery_percent=10.0, charging=False)
    assert low.pressure == "heavy"
    charging = _calm(prof, battery_percent=10.0, charging=True)
    assert charging.pressure == "none"
    hot = _calm(prof, thermal_c=80.0)
    assert hot.pressure == "moderate"


def test_live_signals_unknown_is_graceful():
    live = detect_live_signals(
        _profile("pc"), cpu=8, load=None, ram_total_mb=0,
        ram_available_mb=0, battery_percent=None, charging=None,
        thermal_c=None, gpu=None)
    assert live.pressure == "none"
    assert live.load_per_cpu is None
    assert live.to_dict()["battery_percent"] is None


# ── owner override always wins ───────────────────────────────────────

def test_env_override_wins_over_profile_and_pressure():
    prof = _profile("embedded")
    heavy = _calm(prof, load=50.0, ram_available_mb=32)
    tune = build_tune(None, profile=prof, live=heavy, environ={
        "NM_LANES_WORKERS": "99",
        "NM_RUNTIME_COMMAND_FAST_LANE_WIDTH": "7",
        "NM_SCHEDULER_MAX_CONCURRENT": "33",
        "NM_RUNTIME_THREADS": "3",
        "NM_RUNTIME_CONTEXT_BUDGET_TOKENS": "64000",
    })
    assert tune.sizing.lane_workers == 99
    assert tune.sizing.command_fast_lane_width == 7
    assert tune.sizing.scheduler_concurrency == 33
    assert tune.threads == 3
    assert tune.context_budget_tokens == 64000  # owner may raise capability
    assert any("NM_LANES_WORKERS" in n for n in tune.notes)


def test_runtime_override_wins_and_provenance_names_source():
    settings = SimpleNamespace(runtime=SimpleNamespace(
        profile="", lane_workers=17, provider_gate_width=5,
        threads=11))
    tune = _tune("termux", settings=settings)
    assert tune.sizing.lane_workers == 17
    assert tune.sizing.provider_gate_width == 5
    assert tune.threads == 11
    assert any("lane_workers = 17 (explicit runtime.lane_workers" in n
               for n in tune.notes)


def test_deliberate_settings_value_wins():
    from nomorals.core.config import Settings

    settings = Settings()
    settings.partner.max_parallel_chats = 9  # differs from default 4
    tune = _tune("termux", settings=settings)
    assert tune.max_parallel_chats == 9
    assert any("settings partner.max_parallel_chats" in n
               for n in tune.notes)


def test_every_sizing_knob_has_provenance():
    tune = _tune("vps")
    for knob in SIZING_KNOBS:
        assert any(n.startswith(f"{knob} = ") for n in tune.notes), knob
    assert tune.to_dict()["sizing"]["lane_workers"] == \
        tune.sizing.lane_workers
    assert tune.lane_workers == tune.sizing.lane_workers
    assert tune.owner_reserve == tune.sizing.lane_interactive_reserve


# ── lanes sized from tune ────────────────────────────────────────────

def test_lanes_default_sizing_from_tune(monkeypatch):
    monkeypatch.delenv("NM_LANES_WORKERS", raising=False)
    monkeypatch.delenv("NM_LANES_INTERACTIVE_RESERVE", raising=False)
    tune = _tune("workstation")
    assert default_workers(tune) == tune.sizing.lane_workers
    assert default_reserve(tune) == tune.sizing.owner_reserve
    with PriorityLaneExecutor(tune=tune) as ex:
        assert ex.workers == tune.sizing.lane_workers
        assert ex.interactive_reserve == tune.sizing.owner_reserve
        assert ex.stats()["sizing_source"] == \
            "runtime tune sizing envelope"


def test_lanes_env_and_explicit_args_win(monkeypatch):
    tune = _tune("embedded")
    monkeypatch.setenv("NM_LANES_WORKERS", "13")
    assert default_workers(tune) == 13
    with PriorityLaneExecutor(workers=3, interactive_reserve=1,
                              tune=tune) as ex:
        assert ex.workers == 3 and ex.interactive_reserve == 1
        assert ex.stats()["sizing_source"] == "explicit constructor"
    monkeypatch.delenv("NM_LANES_WORKERS")
    with PriorityLaneExecutor(tune=tune) as ex:
        assert ex.workers == tune.sizing.lane_workers == 4
        assert ex.interactive_reserve == 1  # fairness floor on embedded


# ── profile surface + department gap truth ───────────────────────────

def test_profile_summary_shows_tune_live_provenance_truth():
    prof = _profile("termux")
    summary = profile_summary(prof, shed="none", live=_calm(prof))
    assert summary["tune"]["profile_kind"] == "termux"
    assert summary["live"]["pressure"] == "none"
    assert summary["sizing"]["owner_reserve"] >= 1
    assert summary["provenance"]
    assert summary["capability"] == CAPABILITY_INVARIANTS
    truth = summary["truth"]
    assert truth["switchable_per_person_profile"]["exists"] is True
    assert "environment profile" in truth["line"]


def test_describe_and_report_show_truth_and_sizing():
    tune = _tune("pc")
    text = tune.describe(color=False)
    for needle in ("LIVE SIGNALS", "SIZING ENVELOPE", "PROVENANCE",
                   "environment profile", "switchable per chat",
                   "CAPABILITY (INVARIANT"):
        assert needle in text, needle
    report = profile_runtime_report(tune=tune, color=False)
    assert "SIZING ENVELOPE" in report


def test_department_gap_names_five_meanings_and_current_truth():
    gap = profile_department_gap()
    ids = [m["id"] for m in gap["meanings"]]
    for expected in ("environment_envelope", "per_chat_mined",
                     "family_per_person", "people_spine",
                     "browser_vault_game"):
        assert expected in ids
    # census gap is closed; flag must not claim it is still absent
    assert gap["switchable_per_person_profile"]["exists"] is True
    assert "absent at census" in \
        gap["switchable_per_person_profile"]["census_status"]
    assert gap["gaps"]  # remaining wiring gaps for godtier organ
    assert "design down" in gap["capability_rule"]
    assert profile_truth()["meanings"] == gap["meanings"]


def test_nm_profile_env_pin_wins_for_environment_kind(monkeypatch):
    # NM_PROFILE pins the environment kind when nothing else does;
    # an explicit profile argument still beats it.
    tune = build_tune(None, live=_calm(_profile("termux")),
                      environ={"NM_PROFILE": "termux"})
    assert tune.profile.kind == "termux"
    assert any("env NM_PROFILE" in n for n in tune.notes)
