"""Live-schedule readiness: daily ladder run + velocity alert.

Wave 20 made a static system a named ``static_regression`` -- but
only if somebody runs the ladder and records history.  This module
is the code side of running it daily, without installing anything
or generating traffic:

* :func:`build_daily_job_spec` -- a scheduler job spec (cron
  expression + systemd user-timer rendering + exact argv) for a
  daily ``daily-run``: ladder with ``--record-history`` semantics,
  tech-radar stale/lag inputs fed in when present, then a velocity
  verdict.  Exit 0 only when ``evolving``; exit 2 is the alert
  (static/regressing/insufficient history -- silence is not
  evolution, and neither is a schedule that was never installed).
* :func:`install_schedule` -- installer, **dry-run by default**:
  returns the plan and writes nothing.  Even with ``apply=True``
  it only writes unit/snippet files into an explicitly passed
  target dir; it never invokes ``crontab``/``systemctl`` and never
  touches a real scheduler.  Installing for real is an operator /
  integrator step on the deployment host.
* :func:`daily_run` -- what the scheduled job executes.  Records
  the run in the evolution ledger, feeds tech-radar inputs if a
  producer has written them (absent inputs are recorded as absent,
  never invented), writes ``velocity_alert.json`` in the state
  dir on alert, and returns exit 2 so any scheduler/monitor sees
  the failure.  Claim stays ``local_slice_only``: a schedule
  running local slices is not live proof.
"""

from __future__ import annotations

import json
import os
import shlex
import sys
import time
from pathlib import Path
from typing import Any, Mapping, Sequence

from .evolution import DEFAULT_WINDOW_DAYS, default_state_dir
from .runner import run_ladder

SCHEDULE_SCHEMA = "nomorals.capability_ladder.schedule/v1"
ALERT_FILENAME = "velocity_alert.json"
TECH_RADAR_FILENAME = "tech_radar_inputs.json"
DEFAULT_HOUR = 3
DEFAULT_MINUTE = 17  # off-peak, off the top of the hour


# ------------------------------------------------------- tech-radar inputs

def _parse_tech_radar_payload(payload: Any) -> dict[str, Any]:
    """Normalise tech-radar inputs from either shape a producer may
    write: direct ``{stale_assumptions, adoption_lags_days}`` or raw
    ``{assumptions: [{status}], signals: [{maturity,
    available_days_ago, adopted}]}``.  Unknown/absent fields stay
    ``None`` -- inputs are never invented."""
    stale: int | None = None
    lags: list[float] | None = None
    if not isinstance(payload, Mapping):
        return {"stale_assumptions": None, "adoption_lags_days": None}
    if payload.get("stale_assumptions") is not None:
        stale = int(payload["stale_assumptions"])
    elif isinstance(payload.get("assumptions"), Sequence):
        stale = sum(1 for a in payload["assumptions"]
                    if isinstance(a, Mapping)
                    and a.get("status") in ("stale", "contradicted"))
    if payload.get("adoption_lags_days") is not None:
        lags = [float(x) for x in payload["adoption_lags_days"]]
    elif isinstance(payload.get("signals"), Sequence):
        lags = [float(s["available_days_ago"])
                for s in payload["signals"]
                if isinstance(s, Mapping)
                and s.get("maturity") in ("stable", "ga")
                and not s.get("adopted")
                and s.get("available_days_ago") is not None]
    return {"stale_assumptions": stale, "adoption_lags_days": lags}


def tech_radar_candidate_paths(
        explicit: Path | str | None = None,
        state_dir: Path | str | None = None,
        nm_home: Path | str | None = None) -> list[Path]:
    if explicit:
        return [Path(explicit)]
    paths: list[Path] = []
    if state_dir:
        paths.append(Path(state_dir) / TECH_RADAR_FILENAME)
    home = Path(nm_home) if nm_home else Path(
        os.environ.get("NM_HOME") or (Path.home() / ".nomorals"))
    paths.append(home / "state" / "tech_radar" / "inputs.json")
    paths.append(home / "state" / "capability_ladder"
                 / TECH_RADAR_FILENAME)
    return paths


def load_tech_radar_inputs(
        explicit: Path | str | None = None,
        state_dir: Path | str | None = None,
        nm_home: Path | str | None = None) -> dict[str, Any]:
    """First present tech-radar inputs file wins; none present is a
    recorded absence (``present: False``), not zeroes."""
    candidates = tech_radar_candidate_paths(explicit, state_dir, nm_home)
    for path in candidates:
        if path.exists():
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                return {"present": False, "source": str(path),
                        "error": f"unreadable tech-radar inputs: {exc}",
                        "stale_assumptions": None,
                        "adoption_lags_days": None}
            parsed = _parse_tech_radar_payload(payload)
            return {"present": True, "source": str(path), "error": None,
                    **parsed}
    return {"present": False, "source": None, "error": None,
            "stale_assumptions": None, "adoption_lags_days": None,
            "searched": [str(p) for p in candidates]}


# ------------------------------------------------------------ job spec

def build_daily_job_spec(*, seed: int = 17, hour: int = DEFAULT_HOUR,
                         minute: int = DEFAULT_MINUTE,
                         state_dir: Path | str | None = None,
                         tech_radar_json: Path | str | None = None,
                         python: str | None = None,
                         repo_root: Path | str | None = None,
                         window_days: float = DEFAULT_WINDOW_DAYS,
                         ) -> dict[str, Any]:
    """The daily job, as data.  Building a spec installs nothing."""
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise TypeError("seed must be an integer (0 honoured)")
    if any(isinstance(v, bool) or not isinstance(v, int)
           for v in (hour, minute)):
        raise TypeError("hour and minute must be integers "
                        "(0 honoured)")
    if isinstance(window_days, bool) or not isinstance(
            window_days, (int, float)) or window_days <= 0:
        raise ValueError("window_days must be a positive number")
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("hour must be 0-23 and minute 0-59")
    state = Path(state_dir) if state_dir else default_state_dir()
    argv = [python or sys.executable, "-m", "nomorals.capability_ladder",
            "daily-run", "--seed", str(seed),
            "--state-dir", str(state),
            "--window-days", str(window_days)]
    if tech_radar_json:
        argv += ["--tech-radar-json", str(tech_radar_json)]
    return {
        "schema": SCHEDULE_SCHEMA,
        "name": "nomorals-capability-ladder-daily",
        "description": "Daily capability-ladder run with history "
                       "recording and evolution-velocity alert",
        "schedule": {
            "cron": f"{minute} {hour} * * *",
            "systemd_on_calendar": f"*-*-* {hour:02d}:{minute:02d}:00",
            "cadence": "daily",
        },
        "argv": argv,
        "command": shlex.join(argv),
        "working_directory": str(repo_root) if repo_root else None,
        "state_dir": str(state),
        "tech_radar_json": (str(tech_radar_json)
                            if tech_radar_json else None),
        "exit_codes": {
            "0": "velocity verdict evolving",
            "2": "velocity alert: static_regression / regressing / "
                 "no_improvement_yet / insufficient_history, or "
                 "missions not all passed -- page, do not ignore",
            "1": "ladder run itself failed",
        },
        "alert_file": str(state / ALERT_FILENAME),
        "claim_level": "local_slice_only",
        "claim_note": "a daily schedule running local slices is "
                      "readiness, not live proof; live claims still "
                      "require the live-proof gates",
        "installed": False,
        "note": "spec only -- nothing is installed by building or "
                "printing this; see install_schedule (dry-run "
                "default)",
    }


def render_crontab_line(spec: Mapping[str, Any]) -> str:
    line = f"{spec['schedule']['cron']} {spec['command']}"
    if spec.get("working_directory"):
        line = (f"{spec['schedule']['cron']} cd "
                f"{shlex.quote(spec['working_directory'])} && "
                f"{spec['command']}")
    return line + f"  # {spec['name']}: exit 2 = velocity alert"


def render_systemd_units(spec: Mapping[str, Any]) -> dict[str, str]:
    service = (
        "[Unit]\n"
        f"Description={spec['description']}\n\n"
        "[Service]\n"
        "Type=oneshot\n"
        + (f"WorkingDirectory={spec['working_directory']}\n"
           if spec.get("working_directory") else "")
        + f"ExecStart={spec['command']}\n"
        "# Exit 2 = velocity alert (static/regressing): surface it, "
        "do not swallow.\n")
    timer = (
        "[Unit]\n"
        f"Description=Daily timer for {spec['name']}\n\n"
        "[Timer]\n"
        f"OnCalendar={spec['schedule']['systemd_on_calendar']}\n"
        "Persistent=true\n"
        f"Unit={spec['name']}.service\n\n"
        "[Install]\n"
        "WantedBy=timers.target\n")
    return {f"{spec['name']}.service": service,
            f"{spec['name']}.timer": timer}


def install_schedule(spec: Mapping[str, Any], *,
                     target_dir: Path | str | None = None,
                     apply: bool = False) -> dict[str, Any]:
    """Installer plan.  Dry-run by default: writes nothing, invokes
    no scheduler.  ``apply=True`` requires an explicit target dir
    and writes only unit/snippet files there -- enabling the timer
    / installing the crontab line remains an operator step, so no
    real schedule is ever installed from here."""
    if not isinstance(spec, Mapping):
        raise TypeError("spec must be a mapping")
    if not isinstance(apply, bool):
        raise TypeError("apply must be a boolean "
                        "('false' is never truthy)")
    units = render_systemd_units(spec)
    crontab = render_crontab_line(spec)
    filenames = [*units, f"{spec['name']}.crontab"]
    plan: dict[str, Any] = {
        "schema": SCHEDULE_SCHEMA,
        "name": spec["name"],
        "dry_run": not apply,
        "installed": False,
        "target_dir": str(target_dir) if target_dir else None,
        "would_write": filenames,
        "written": [],
        "crontab_line": crontab,
        "systemd_units": units,
        "operator_steps": [
            "copy the .service/.timer into ~/.config/systemd/user/ "
            "and run: systemctl --user enable --now "
            f"{spec['name']}.timer",
            "or add the crontab line with: crontab -e",
            "confirm the first daily-run records history and that "
            "exit 2 reaches a human/monitor",
        ],
        "note": "no real schedule installed; crontab/systemctl are "
                "never invoked by this installer",
    }
    if not apply:
        return plan
    if not target_dir:
        raise ValueError(
            "apply=True requires an explicit target_dir; refusing to "
            "guess a real scheduler location")
    target = Path(target_dir)
    target.mkdir(parents=True, exist_ok=True)
    for filename, text in units.items():
        (target / filename).write_text(text, encoding="utf-8")
        plan["written"].append(str(target / filename))
    snippet = target / f"{spec['name']}.crontab"
    snippet.write_text(crontab + "\n", encoding="utf-8")
    plan["written"].append(str(snippet))
    return plan


# ------------------------------------------------------------ daily run

def daily_run(*, seed: int = 17,
              state_dir: Path | str | None = None,
              tech_radar_json: Path | str | None = None,
              window_days: float = DEFAULT_WINDOW_DAYS,
              missions: Sequence[str] | None = None,
              root: Path | str | None = None,
              repo_root: Path | str | None = None,
              recorded_at: float | None = None,
              ) -> tuple[dict[str, Any], int]:
    """Execute one scheduled run: ladder + record-history + velocity
    alert.  Returns ``(payload, exit_code)``; exit 2 on any alert
    condition so the scheduler surfaces it."""
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise TypeError("seed must be an integer (0 honoured)")
    if isinstance(window_days, bool) or not isinstance(
            window_days, (int, float)) or window_days <= 0:
        raise ValueError("window_days must be a positive number")
    if missions is not None and (isinstance(missions, (str, bytes))
                                 or not isinstance(missions, Sequence)
                                 or any(not isinstance(m, str)
                                        for m in missions)):
        raise TypeError("missions must be a sequence of names "
                        "(a bare string is never char-split)")
    state = Path(state_dir) if state_dir else default_state_dir()
    inputs = load_tech_radar_inputs(tech_radar_json, state_dir=state)
    kwargs: dict[str, Any] = {}
    if missions is not None:
        kwargs["missions"] = missions
    report = run_ladder(
        seed=seed, root=Path(root) if root else None,
        repo_root=Path(repo_root) if repo_root else None,
        history_state_dir=state,
        stale_assumptions=inputs["stale_assumptions"],
        adoption_lags_days=inputs["adoption_lags_days"],
        recorded_at=recorded_at,
        evolution_window_days=window_days, **kwargs)
    velocity = report["evolution"]["velocity"]
    baseline = report["baseline"]
    alert_reasons: list[str] = []
    if velocity["verdict"] != "evolving":
        alert_reasons.append(
            f"velocity verdict {velocity['verdict']}: "
            + "; ".join(velocity.get("reasons") or []))
    if baseline["missions_passed_heldout"] != baseline["missions_total"]:
        alert_reasons.append(
            f"missions passed held-out "
            f"{baseline['missions_passed_heldout']}/"
            f"{baseline['missions_total']}")
    if inputs.get("error"):
        alert_reasons.append(inputs["error"])
    payload: dict[str, Any] = {
        "schema": SCHEDULE_SCHEMA,
        "ran_at": recorded_at if recorded_at is not None else time.time(),
        "seed": seed,
        "state_dir": str(state),
        "tech_radar_inputs": inputs,
        "baseline": baseline,
        # Wave 22: per-mission failure detail so the daily tick can
        # write a failure-learning record (causal categories +
        # strategy change) on regression, not just an alert flag.
        "mission_failures": [
            {"mission": m["mission"],
             "passed_heldout": m["passed_heldout"],
             "score": m["after_heldout_variant"]["score"],
             "failure_categories":
                 m["failure_record"].get("categories"),
             "strategy_change": m["failure_record"].get("change")}
            for m in report["missions"]
            if not m["passed_heldout"]
            or m["after_heldout_variant"]["score"] < 1.0],
        "velocity": velocity,
        "alert": bool(alert_reasons),
        "alert_reasons": alert_reasons,
        "claim_level": baseline["claim_level"],
    }
    alert_path = state / ALERT_FILENAME
    if alert_reasons:
        state.mkdir(parents=True, exist_ok=True)
        alert_path.write_text(json.dumps(payload, indent=2) + "\n",
                              encoding="utf-8")
        payload["alert_file"] = str(alert_path)
        return payload, 2
    if alert_path.exists():
        alert_path.unlink()  # resolved: a stale alert must not page
    payload["alert_file"] = None
    return payload, 0
