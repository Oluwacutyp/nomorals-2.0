"""Devon — the autonomous development & investigation agent.

``/devon <free text>`` hands a natural-language task to Devon. He breaks the
task down into tool calls — reads code, greps the repo, queries the live
database, runs tests, tails the log, checks her mood and the chat flow, does
web research, and can even kick off a durable background mission — executes
them within a step budget, writes every step into his own memory box (the
``devon_memory`` table), and digests what he found into a plain-English reply
that lands back in the chat.

Design notes
------------
* **Two brains, one purpose.** The *planner* (an LLM when one is reachable, a
  keyword heuristic otherwise) decides *which* tools to call and in what
  order. The *digest* (again LLM-first, mechanical fallback) turns the raw
  observations into a short answer a person can read in a chat bubble.
* **Durable by construction.** Every step is persisted as it happens, so a
  crash mid-investigation keeps the findings, and the *next* ``/devon`` call
  starts with his last few digests as context instead of amnesia.
* **Read-mostly on purpose.** Every tool is a read, a count, a test run, or a
  background-start. Nothing here mutates partner state or the owner's chats
  outside of Devon's own memory box.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..core.errors import ToolError
from ..core.limits import register_cap, take
from ..core.policy import CapabilitySet
from ..core.ids import new_short_id
from ..core.jobs import shared_registry
from ..core.logging_setup import get_logger
from ..core.tool_render import (
    describe_exc,
    emit_progress,
    outcome_message,
    render_tool_value,
)
from ..llm.base import Message, SamplingParams
from ..llm.brain import brain_for

__all__ = ["DevonAgent", "DevonResult", "StepOutcome", "TOOL_CATALOG", "summarize_test_run"]

_log = get_logger(__name__)

# Repository root: this file is <root>/nomorals/agents/devon.py
_REPO_ROOT = Path(__file__).resolve().parents[2]

# Hard budgets. Kept small so a single /devon call can never hold the chat
# thread hostage or burn the model budget on one question.
#: Registered cap (slice 27); 0 = plan/execute every step the
#: planner produced (the run's wall-clock budget —
#: ``step_timeout * max(2, max_steps)`` — still bounds it).
_DEFAULT_MAX_STEPS = register_cap(
    "NM_AGENTS_DEVON_DEFAULT_MAX_STEPS",
    6,
    area="agents",
    what="most steps one /devon run plans and executes (0 = unlimited)",
)
_STEP_TIMEOUT = 90.0
_OBSERVATION_CHARS = 1400  # how much of each tool's output the planner sees
_DIGEST_MEMORY = 3          # prior digests carried forward as context


# (tool name, one-line description the planner sees)
TOOL_CATALOG: tuple[tuple[str, str], ...] = (
    ("read_code", "read one file from this repo (args: path, grep, max_lines)"),
    ("find_code", "regex search across the repo (args: grep, path, max_hits)"),
    ("db_query", "SELECT-only query against the live state (args: sql)"),
    ("message_flow", "recent chat flow: who sent what, did the brain reply, which model (args: limit)"),
    ("run_tests", "run tests (args: pattern, timeout, chunk; no pattern = "
     "targeted run over tests touching changed files; pattern='tests' runs "
     "the full suite in chunks)"),
    ("git_status", "current branch, commit, dirty files (no args)"),
    ("git_diff", "diff between two commits/refs, line-capped (args: ref_a, ref_b, path)"),
    ("logs_tail", "tail of the running log file (args: n)"),
    ("mood", "partner's current mood + relationship stage (no args)"),
    ("chat_stats", "gateway / per-platform stats + live games (no args)"),
    ("models", "LLM provider chain: names, models, liveness (no args)"),
    ("env", "live config snapshot: provider, model, power mode, features, limits (no args)"),
    ("history", "his earlier investigations for a similar task (args: task)"),
    ("trace", "full trace of one chat's turns: inbound, mood, model, reply (args: chat_key, limit)"),
    ("research", "quick web research with citations (args: query)"),
    ("code", "run Python in the sandbox, get stdout/stderr + last-expression value (args: code, session)"),
    ("browser", "browse the web: open a page, read text/links, click, fill+submit forms (args: action, url, target, name, value)"),
    ("watch", "re-run an investigation on a schedule in the background (args: task, interval_minutes, passes)"),
    ("mission", "start a durable background mission for long work (args: goal, name)"),
    ("api", "call an external API connector: weather, fx, ip_info, github, wikipedia, http_api (args: name, params)"),
    ("connector", "Devon's own service integrations: list them, show how to link one, live status (args: action=list|info|status, id e.g. spotify)"),
    ("db_tables", "list every table in the state database with row counts (no args)"),
    ("db_schema", "columns of one table (args: table)"),
    ("db_counts", "largest tables + total (no args)"),
    ("speak", "speak text aloud — sends the audio file to the user (args: text)"),
    ("swarm", "parallel devon sub-agents on a goal, fused answer (args: goal, workers)"),
    ("build_swarm", "multi-worker build swarm: split a build job into single-job workers in python/rust/go, verify each by running its tests, merged report (args: goal, workers, language)"),
    # power layer — backed by the shared tool registry
    ("dns_lookup", "live DNS records for a domain: A/AAAA/NS/MX/TXT/SPF/CAA (args: domain, record)"),
    ("whois_lookup", "domain registration data: registrar, dates, nameservers (args: domain)"),
    ("local_services", "TCP listeners on this machine: port, address, pid (no args)"),
    ("osint_report", "read-only public-intel report for a domain/ip/url/email (args: target)"),
    ("proxy_status", "current outbound proxy routing + known proxy list (no args)"),
    ("proxy_set", "route outbound traffic through one of your proxies, live-checked (args: proxy)"),
    ("script_gen", "generate a validated automation script: backup, cron, termux service, webhook... (args: kind, name, config)"),
    ("macro_run", "replay a recorded macro of tool steps (args: name, overrides)"),
    ("username_check", "public handle existence across profile sites: github, gitlab, reddit, npm, pypi, t.me... (args: handle, sites)"),
    ("email_investigate", "passive email investigation: domain MX/SPF/DMARC + breach awareness (args: email)"),
    ("phone_investigate", "E.164 + country-code intelligence for a phone number (args: phone)"),
    ("phone_lookup", "the unified phone dossier for one number: carrier, Numverify, caller id, HLR, Telegram, WhatsApp, breach rungs, consent-gated NIN + enterprise-gated activation date (args: phone, consent)"),
    ("breach_check", "is an email/domain in known breaches (official HIBP API, key-gated) (args: target)"),
    ("osint_graph", "persistent identity correlation graph: ingest text, clusters with confidence, node neighborhoods, alias merge, timeline (args: action, text, source, node, a, b)"),
    ("osint_campaign", "automated investigation walk from a seed: runs the OSINT toolkit over the whole discovered web, ingests everything into the identity graph, returns the dossier (args: seeds, max_steps, max_entities, time_budget)"),
    ("attacker", "network credential brute for security testing: http_form | http_basic | ssh | ftp — threaded worker pool, rate limit, human-paced delays, found credentials to a file (args: host, protocol, usernames, wordlist, port, path, fail_string, workers, rate, delay, out_file)"),
    ("osint_people", "multi-seed identity investigation + relationship map (args: seeds)"),
    ("metadata_extract", "offline file forensics: EXIF, PNG/PDF/DOCX properties, ID3 tags, sha256 (args: source)"),
    ("file_create", "format research/results into md, txt, json, html, or pdf (args: name, content, format, title)"),
    ("file_send", "send a file to any active chat platform (args: platform, chat_id, path, caption)"),
    ("train_mine", "mine the chat history into quality-scored training bundles (args: name, min_score, limit)"),
    ("train_datasets", "list registered training datasets + free HF catalog (args: limit)"),
    ("dataset_fetch", "download a free HuggingFace dataset into the training data dir (args: ref, max_rows)"),
    ("tts_say", "neural text-to-speech: Bark/XTTS/Kokoro voice note with emotion tags (args: text, voice, backend, mood)"),
    ("tts_voices", "manage TTS voice profiles: list/add/preset/remove (args: action, name, path, preset_id, consent)"),
    ("evolve_plan", "framework self-improvement: plan concrete repo edits for an instruction (args: instruction, research_id, focus)"),
    ("evolve_apply", "apply a planned evolution with the full test gate (args: proposal_id, commit)"),
    ("evolve_list", "list recent evolution proposals + status (args: limit)"),
    ("evolve_research", "deep research on improving the system (args: topic)"),
    ("evolve_audit", "scan the framework for weaknesses: markers, stubs, untested modules (args: max_findings)"),
    ("evolve_revert", "cleanly roll back an applied evolution (args: proposal_id)"),
    ("evolve_queue", "manage the autopilot goal queue (args: action, instruction)"),
    ("evolve_git", "evolution git policy: status or publish (FF-only merge + optional push) (args: action, branch, push)"),
    ("proxy_scrape", "scrape free public proxies from multiple sources, concurrent, deduped (args: schemes, limit)"),
    ("proxy_file", "write a CLEAN file of the currently working proxies (one URL per line, fastest first); returns the path (args: limit, max_age_hours)"),
    ("proxy_refresh", "test stored proxy candidates (liveness/latency/egress/anonymity/country) and store the working pool (args: limit, schemes, detect_country)"),
    ("proxy_pool", "working proxies on demand, ranked + TTL-filtered (args: action, scheme, country, anonymity, max_age_hours, limit)"),
    ("proxy_lab_status", "proxy lab state: pool size, freshness, best-5 (no args)"),
    ("proxy_schedule", "scheduled proxy re-checks on/off (args: enabled, every_minutes)"),
    ("proxy_rotate", "rotate the working proxy pool across requests: start/stop/status/next with failover+cooldown (args: action, strategy, cooldown_seconds, failover_seconds, max_age_hours)"),
    ("ssh_socks", "SSH server -> local SOCKS5 proxy: start/stop/status/list/urls/remove (args: action, name, host, port, user, password, key, local_port, auto_reconnect)"),
    # media editing — use these, NEVER raw PIL/OpenCV scripts
    ("media_edit", "edit an image from plain language: 'make it square', 'rotate 90', 'blur faces', 'caption ...' (args: source, instruction)"),
    ("media_edit_video", "edit a video from plain language: 'trim the first 30s', 'extract the audio' (args: source, instruction)"),
    ("media_probe", "probe an image/video file or URL: dimensions, duration, codec, format (args: source)"),
    ("media_convert", "convert image/video to another format: webp, mp4, ... (args: source, format)"),
    ("media_capability", "what this machine can do with media right now: backends, codecs, GPU (no args)"),
    # reasoning — explicit, auditable multi-step thought
    ("reason", "multi-strategy reasoning with a full auditable trace: cot | decompose | hypothesize | critique | tree | auto (args: goal, strategy, depth, use_tools, context, show_trace)"),
    ("reasoning_eval", "run the built-in reasoning eval (fixed task set) and score the active model 0-1 (args: limit)"),
    ("benchmark", "run the agent benchmark: reasoning + planning + tool_use + self_correction, scored 0-1, hermetic — what the evolution gate uses (args: dimensions, limit)"),
)


@dataclass
class StepOutcome:
    """One executed tool call."""

    tool: str
    args: dict[str, Any]
    ok: bool
    observation: str
    seconds: float
    error: str = ""
    #: Background-job handle when this step was parked instead of run
    #: inline (see _execute). The job keeps running with heartbeats while
    #: the run moves on; its result is collected later.
    job_id: str = ""
    parked: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "args": self.args,
            "ok": self.ok,
            "observation": self.observation,
            "seconds": round(self.seconds, 3),
            "error": self.error,
            "job_id": self.job_id,
            "parked": self.parked,
        }


@dataclass
class DevonResult:
    """The whole investigation."""

    task: str
    steps: list[StepOutcome]
    digest: str
    planned_by: str  # "llm" | "reasoning" | "heuristic"
    model: str
    seconds: float
    run_id: str
    chat_key: str = ""
    #: wave 68: WHY the plan degraded ("" when planned straight by the
    #: model) — makes "planned by heuristic" honest: the owner can tell
    #: "the model was down" from "the model answered in prose".
    plan_error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "task": self.task,
            "run_id": self.run_id,
            "planned_by": self.planned_by,
            "model": self.model,
            "plan_error": self.plan_error,
            "seconds": round(self.seconds, 2),
            "steps": [s.to_dict() for s in self.steps],
            "digest": self.digest,
        }



def _body_suffix(context: Any) -> str:
    """Embodiment block (live body) for Devon-agent prompts."""
    try:
        from .embodiment import body_block
        text = body_block(context)
        return "\n\n" + text if text else ""
    except Exception:  # noqa: BLE001 — body never breaks planning
        return ""


class DevonAgent:
    """Plan → run tools → persist each step → digest → reply.

    ``context`` is the dependency container. ``brain`` (the partner brain) and
    ``gateway`` (the chat gateway) are optional; when supplied Devon can read
    live mood and per-platform stats directly instead of falling back to the
    database. Either may be ``None`` in a bare test context.
    """

    # CR-8 tool-routing modes (all options, safe default):
    #   "registry" (default) — every step goes through
    #     context.tools.call(name, actor="devon", ...) with capability,
    #     audit, lease, confirmation and idempotency enforcement.
    #     Devon-only tools (no registry entry) are registered as shims
    #     with a real capability at init, so they are gated too.
    #   "legacy" — the old direct _tool_* dispatch (no registry gate);
    #     opt-in only, for debugging.
    TOOL_ROUTE_MODES = ("registry", "legacy")

    def __init__(
        self,
        context: Any,
        *,
        brain: Any = None,
        gateway: Any = None,
        max_steps: int = _DEFAULT_MAX_STEPS,
        step_timeout: float = _STEP_TIMEOUT,
        repo_root: Path | None = None,
        tool_route_mode: str = "registry",
    ) -> None:
        self.context = context
        self.brain = brain
        self.gateway = gateway
        self.max_steps = max(0, int(max_steps))
        # NOTE: ``step_timeout`` is NOT a per-step timeout anymore — steps
        # run as background jobs with heartbeats and are never timed out.
        # It survives as the run's wall-clock budget basis
        # (``step_timeout * max(2, max_steps)``), kept under its old name
        # for backward compatibility.
        self.step_timeout = float(step_timeout)
        self.repo_root = Path(repo_root) if repo_root else _REPO_ROOT
        # Background jobs for tool steps: slow tools park here with
        # heartbeats while the run moves on to other steps. Shared
        # process-wide so parked jobs stay visible for debugging.
        self.jobs = shared_registry()
        if tool_route_mode not in self.TOOL_ROUTE_MODES:
            raise ValueError(
                f"tool_route_mode must be one of {self.TOOL_ROUTE_MODES}; "
                f"got {tool_route_mode!r}")
        self.tool_route_mode = tool_route_mode
        # CR-8: the parallel _tools dict is DERIVED from the registry,
        # not a second dispatch path. Each entry is a wrapper that routes
        # through context.tools.call(name, actor="devon", ...); Devon-only
        # tools are registered into the registry as gated shims first.
        self._register_devon_shims()
        self._tools: dict[str, Callable[[dict[str, Any]], str]] = {
            name: self._registry_tool_fn(name)
            for name, _ in TOOL_CATALOG
        }

    #: Devon-only tool -> real capability (CR-7/CR-8). Read-only tools
    #: use capability "none" + read_only; destructive ones get confirm.
    _DEVON_CAPS: dict[str, tuple[str, bool]] = {
        "read_code": ("fs.read", False), "find_code": ("fs.read", False),
        "db_query": ("db.read", False), "message_flow": ("mem.read", False),
        "run_tests": ("exec.shell", False), "git_status": ("fs.read", False),
        "git_diff": ("fs.read", False), "logs_tail": ("fs.read", False),
        "mood": ("mem.read", False), "chat_stats": ("mem.read", False),
        "models": ("model.call", False), "env": ("sys.config", False),
        "history": ("mem.read", False), "trace": ("mem.read", False),
        "research": ("net.out", False), "code": ("exec.code", False),
        "browser": ("net.browser", False), "watch": ("sys.config", False),
        "mission": ("mission.start", False), "api": ("net.out", False),
        "connector": ("sys.config", False), "db_tables": ("db.read", False),
        "db_schema": ("db.read", False), "db_counts": ("db.read", False),
        "speak": ("media.gen", False), "swarm": ("agent.spawn", False),
        "build_swarm": ("agent.spawn", False),
        "dns_lookup": ("net.out", False), "whois_lookup": ("net.out", False),
        "local_services": ("sys.config", False),
        "osint_report": ("net.out", False),
        "osint_graph": ("db.write", False),
        "osint_campaign": ("net.out", False),
        "attacker": ("exec.shell", True),
        "osint_people": ("net.out", False),
        "metadata_extract": ("fs.read", False),
        "file_create": ("fs.write", False),
        "file_send": ("social.post", False),
        "train_mine": ("train.run", False),
        "train_datasets": ("db.read", False),
        "dataset_fetch": ("net.download", False),
        "tts_say": ("media.gen", False), "tts_voices": ("sys.config", False),
        "evolve_plan": ("sys.config", False),
        "evolve_apply": ("sys.config", True),
        "evolve_list": ("sys.config", False),
        "evolve_research": ("net.out", False),
        "evolve_audit": ("sys.config", False),
        "evolve_revert": ("sys.config", True),
        "evolve_queue": ("sys.config", False),
        "evolve_git": ("sys.config", False),
        "proxy_file": ("fs.write", False),
        "proxy_scrape": ("net.out", False),
        "proxy_refresh": ("net.out", False),
        "proxy_pool": ("net.out", False),
        "proxy_lab_status": ("net.out", False),
        "proxy_schedule": ("sys.config", False),
        "proxy_rotate": ("sys.config", False),
        "proxy_status": ("net.out", False),
        "proxy_set": ("sys.config", False),
        "ssh_socks": ("sys.config", False),
        "script_gen": ("fs.write", False), "macro_run": ("sys.config", False),
        "username_check": ("net.out", False),
        "email_investigate": ("net.out", False),
        "phone_investigate": ("net.out", False),
        "phone_lookup": ("net.out", False),
        "breach_check": ("net.out", False),
        "media_edit": ("media.gen", False),
        "media_edit_video": ("media.gen", False),
        "media_probe": ("media.gen", False),
        "media_convert": ("media.gen", False),
        "media_capability": ("media.gen", False),
        "reason": ("model.call", False),
        "reasoning_eval": ("model.call", False),
        "benchmark": ("sys.config", False),
    }

    def _register_devon_shims(self) -> None:
        """Register Devon-only tools into the shared registry as gated
        shims, so _execute can route every tool through registry.call.
        Tools already in the registry are left alone. Best-effort: a
        registry that refuses a shim (strict capability mode, missing
        context.tools) leaves that tool to the legacy path for this run.
        """
        tools = getattr(self.context, "tools", None)
        if tools is None or self.tool_route_mode == "legacy":
            return
        for name, _desc in TOOL_CATALOG:
            if not hasattr(self, f"_tool_{name}"):
                continue
            try:
                if name in tools.names():
                    continue
            except Exception:  # noqa: BLE001 - names() must never break init
                continue
            cap, confirm = self._DEVON_CAPS.get(name, ("sys.config", False))
            method = getattr(self, f"_tool_{name}")
            def _shim(*, _method: Any = method, **kwargs: Any) -> str:
                return str(_method(dict(kwargs)))
            try:
                tools.register(
                    name, _shim,
                    description=f"[devon] {_desc}",
                    capability=cap, confirm=confirm,
                    annotations={"read_only": cap in ("fs.read", "db.read", "mem.read", "net.out", "model.call")},
                )
            except Exception as exc:  # noqa: BLE001 - shim failure is logged, not fatal
                _log.warning("devon shim registration failed for %r: %s", name, exc)

    def _registry_tool_fn(self, name: str) -> Callable[[dict[str, Any]], str]:
        """One _tools entry, derived from the registry: calling it routes
        through context.tools.call(name, actor="devon", ...). In legacy
        mode it is the old direct _tool_* method."""
        method = getattr(self, f"_tool_{name}", None)
        def _fn(args: dict[str, Any]) -> str:
            if self.tool_route_mode == "legacy" and method is not None:
                return str(method(dict(args or {})))
            tools = getattr(self.context, "tools", None)
            if tools is None:
                if method is not None:
                    return str(method(dict(args or {})))
                raise ToolError(f"tool {name!r} unavailable (no registry)")
            # Devon is the owner's agent: its grant is the owner
            # grant (all), explicitly — the registry still enforces
            # capability, policy, confirm, health and lease gates on
            # every call; the grant only says *which* capabilities the
            # owner principal holds.
            outcome = tools.call(name, actor="devon",
                                 capabilities=CapabilitySet.all(),
                                 **(dict(args or {})))
            if getattr(outcome, "ok", False):
                value = getattr(outcome, "value", outcome)
                return value if isinstance(value, str) else render_tool_value(value)
            err = getattr(outcome, "error", outcome)
            raise ToolError(str(getattr(err, "message", err)))
        return _fn

    # ── public API ───────────────────────────────────────────────────────────

    def run(self, task: str, chat_key: str = "",
            on_progress: Callable[[int, int, str, str], None] | None = None) -> DevonResult:
        """Run one investigation to completion. Never raises: a failure is a
        result whose digest says what went wrong.

        ``on_progress(step, total, tool, status)`` fires per step
        (``status``: "start" | "parked" | "done" | "failed") so a chat
        caller can show progress instead of silence on a multi-step run. A
        misbehaving callback can never break the run.

        Steps run as background jobs: a slow tool parks and the run moves
        on to the next step instead of blocking. Results are collected in
        the end-of-run drain (bounded by the run's wall-clock budget) or
        by a later run — parked jobs stay visible in the job registry and
        are never silently dropped.
        """
        started = time.monotonic()
        run_id = new_short_id("devon")
        self._last_chat_key = chat_key
        # Progress callback for this run (forwarded to nested long-running
        # tools such as swarm so the chat caller sees per-step progress).
        self._on_progress = on_progress
        task = (task or "").strip()
        if not task:
            return DevonResult(task="", steps=[], digest="no task given — tell me what to check.",
                               planned_by="heuristic", model="", seconds=0.0, run_id=run_id,
                               chat_key=chat_key,
                               plan_error="no task given — nothing planned")

        memory = self._prior_memory()
        steps_plan, planned_by, model, plan_error = self._plan(task, memory)
        if planned_by in ("llm", "reasoning"):
            steps_plan = self._reason_review_plan(task, steps_plan)
        observations: list[StepOutcome] = []
        # Jobs parked by previous runs: harvest what finished so their
        # results are never silently dropped. They preface this run's
        # digest as background completions.
        background: list[StepOutcome] = []
        for job in self.jobs.collect_ready(labels={"owner": "devon"}):
            background.append(self._job_outcome(job, background=True))

        parked: list[tuple[str, int]] = []  # (memory id, observations index)
        # Slice 27: take() honours max_steps 0 = every planned step
        # (a plain [:0] would execute nothing).
        steps_plan = take(steps_plan, self.max_steps)
        for idx, step in enumerate(steps_plan, start=1):
            name = str(step.get("tool") or "").strip()
            args = step.get("args") or {}
            if not isinstance(args, dict):
                args = {}
            if name not in self._tools:
                outcome = StepOutcome(name or "(none)", args, False,
                                      f"unknown tool {name!r}", 0.0, error="not a valid tool")
                mem_id = self._remember(run_id, chat_key, task, idx, outcome)
            else:
                emit_progress(on_progress, idx, len(steps_plan),
                              name, "start")
                outcome = self._execute(name, args)
                emit_progress(on_progress, idx, len(steps_plan),
                              name, "parked")
                mem_id = self._remember(run_id, chat_key, task, idx, outcome)
                if outcome.parked:
                    parked.append((mem_id, len(observations)))
            observations.append(outcome)
            if time.monotonic() - started > self.step_timeout * max(2, self.max_steps):
                _log.info("devon wall-clock budget hit after %d steps", idx)
                break

        # Drain: collect parked jobs within the remaining run budget. Jobs
        # still running afterwards stay parked — visible in the registry,
        # harvested by a later run. There is no per-step timeout: a job
        # that keeps heartbeating runs as long as it needs; only a silent
        # job is presumed dead (honest UNKNOWN via the dead-man's switch).
        deadline = started + self.step_timeout * max(2, self.max_steps)
        total_steps = len(steps_plan)
        for mem_id, pos in parked:
            outcome = observations[pos]
            remaining = max(0.0, deadline - time.monotonic())
            job = self.jobs.collect(outcome.job_id, timeout=remaining)
            if job is None or not job.done():
                continue  # still parked; a later run collects it
            final = self._job_outcome(job)
            observations[pos] = final
            self._update_memory(mem_id, final)
            emit_progress(on_progress, pos + 1, total_steps,
                          final.tool, "done" if final.ok else "failed")

        digest = self._digest(task, background + observations, memory, model,
                              plan_error=plan_error)
        self._finish(run_id, chat_key, task, digest, ok=bool(observations))
        return DevonResult(
            task=task,
            steps=observations,
            digest=digest,
            planned_by=planned_by,
            model=model,
            seconds=time.monotonic() - started,
            run_id=run_id,
            chat_key=chat_key,
            plan_error=plan_error,
        )

    #: What "deeper" means per tool: the stored step ran with
    #: summary args; a dive re-runs it with the full read.
    _DEEP_ARGS: dict[str, dict[str, Any]] = {
        "logs_tail": {"n": 200},
        "git_status": {"full": True},
        "env": {"all": True},
    }

    def _collect_deep(self, outcome: StepOutcome) -> StepOutcome:
        """A dive is one tool and the owner is waiting on it:
        collect the parked job within the step budget instead of
        handing back the parked notice. A job still running
        afterwards stays parked honestly — the observation says
        so, never a fake result."""
        if not outcome.parked or not outcome.job_id:
            return outcome
        job = self.jobs.collect(outcome.job_id,
                                timeout=self.step_timeout)
        if job is None or not job.done():
            return outcome
        return self._job_outcome(job)

    def run_tool_deep(self, run_id: str, tool: str,
                      chat_key: str = "") -> dict[str, Any]:
        """Dive deeper into one step of a stored run: re-run the
        step's tool with deepened args and return the fuller
        observation. With no run id the tool runs deep fresh
        under a NEW run id, so the dive itself is a run the
        owner can come back to. The deep step is journaled into
        the run (step band 1000+ for a stored run, step 1 for a
        fresh one) — every step stays on record. Never raises:
        an unknown run or tool is an honest ``ok: False`` with
        the reason in words.
        """
        tool = (tool or "").strip()
        if not tool or tool not in self._tools:
            return {"ok": False, "tool": tool, "run_id": run_id,
                    "observation": (
                        f"no such tool {tool!r} — the dive runs "
                        "one of Devon's tools deeper; try "
                        "logs_tail, git_status or env.")}
        if not run_id:
            # No run to dive into: run the tool deep fresh and
            # journal the dive as its own one-step run.
            fresh_id = new_short_id("devon")
            deep_args = dict(self._DEEP_ARGS.get(tool, {}))
            outcome = self._collect_deep(self._execute(tool, deep_args))
            try:
                self._remember(fresh_id, chat_key,
                               f"deep dive: {tool}", 1, outcome)
            except Exception:  # noqa: BLE001 - the dive still counts
                _log.debug("devon deep-dive journal write failed",
                           exc_info=True)
            return {"ok": bool(outcome.ok), "tool": tool,
                    "run_id": fresh_id,
                    "observation": outcome.observation,
                    "args": deep_args}
        try:
            rows = self.context.db.query(
                "SELECT task, chat_key, step, args FROM devon_memory "
                "WHERE run_id = ? AND status = 'step' AND tool = ? "
                "ORDER BY step ASC LIMIT 1",
                (run_id, tool),
            )
        except Exception:  # noqa: BLE001 - no box yet on a fresh db
            _log.debug("devon_memory not readable for deep dive",
                       exc_info=True)
            return {"ok": False, "tool": tool, "run_id": run_id,
                    "observation": (
                        "the memory box is not readable right now — "
                        "the run's steps cannot be found.")}
        if not rows:
            return {"ok": False, "tool": tool, "run_id": run_id,
                    "observation": (
                        f"no step {tool!r} in that run — the run "
                        "never used that tool.")}
        row = rows[0]
        try:
            args = json.loads(row["args"] or "{}")
            if not isinstance(args, dict):
                args = {}
        except (TypeError, ValueError):
            args = {}
        deep_args = dict(args)
        deep_args.update(self._DEEP_ARGS.get(tool, {}))
        outcome = self._collect_deep(self._execute(tool, deep_args))
        try:
            self._remember(run_id, row["chat_key"], row["task"],
                           int(row["step"] or 0) + 1000, outcome)
        except Exception:  # noqa: BLE001 - the dive still counts
            _log.debug("devon deep-dive journal write failed",
                       exc_info=True)
        return {"ok": bool(outcome.ok), "tool": tool,
                "run_id": run_id,
                "observation": outcome.observation,
                "args": deep_args}

    def redigest_run(self, run_id: str) -> dict[str, Any]:
        """Re-render a stored run from the memory box: its digest
        plus one detail line per step. No model call — the digest
        on record is the answer; the dive buttons do the fresh
        work. A run with steps but no digest yet (a lone deep
        dive) renders from its steps. Honest when the run is not
        on record.
        """
        run_id = (run_id or "").strip()
        try:
            digest_rows = self.context.db.query(
                "SELECT task, digest FROM devon_memory "
                "WHERE run_id = ? AND status IN ('done', 'failed') "
                "AND digest != '' ORDER BY ts DESC LIMIT 1",
                (run_id,),
            )
            step_rows = self.context.db.query(
                "SELECT tool, observation FROM devon_memory "
                "WHERE run_id = ? AND status = 'step' "
                "ORDER BY step ASC",
                (run_id,),
            )
        except Exception:  # noqa: BLE001 - no box yet on a fresh db
            _log.debug("devon_memory not readable for redigest",
                       exc_info=True)
            return {"ok": False, "run_id": run_id,
                    "observation": (
                        "the memory box is not readable right now.")}
        if not digest_rows and not step_rows:
            return {"ok": False, "run_id": run_id,
                    "observation": (
                        f"no such run {run_id!r} on record.")}
        task = (str(digest_rows[0]["task"]) if digest_rows
                else f"deep dive: {step_rows[0]['tool']}"
                if step_rows else "")
        digest = str(digest_rows[0]["digest"]) if digest_rows else ""
        lines = [f"🔧 devon — {task} (run {run_id})"]
        if digest:
            lines.append(digest)
        tools: list[str] = []
        detail: list[str] = []
        for row in step_rows:
            tool = str(row["tool"] or "")
            if tool and tool not in tools:
                tools.append(tool)
            obs = str(row["observation"] or "").replace("\n", " ").strip()
            detail.append(f"· {tool}: {obs[:160]}"
                          + ("…" if len(obs) > 160 else ""))
        if detail:
            lines.append("")
            lines.append("Detail — one line per tool:")
            lines.extend(detail)
        return {"ok": True, "run_id": run_id, "task": task,
                "tools": tools, "text": "\n".join(lines)}

    def recent_digests(self, limit: int = _DIGEST_MEMORY) -> list[dict[str, Any]]:
        """His last digested answers — the short-form of his memory box."""
        limit = max(1, int(limit))
        try:
            rows = self.context.db.query(
                "SELECT ts, task, digest, status FROM devon_memory "
                "WHERE status IN ('done','failed') AND digest != '' "
                "ORDER BY ts DESC LIMIT ?",
                (limit,),
            )
        except Exception:  # noqa: BLE001 - no box yet on a fresh db
            _log.debug("devon_memory not present yet", exc_info=True)
            return []
        return [
            {"task": r["task"], "digest": r["digest"], "status": r["status"], "ts": r["ts"]}
            for r in rows
        ]

    # ── planner ─────────────────────────────────────────────────────────────

    def _plan(
        self, task: str, memory: str
    ) -> tuple[list[dict[str, Any]], str, str, str]:
        """Plan ladder (wave 68): the raw model plans first; if it
        answered but didn't parse, ONE strict-format retry; if the model
        is down or still won't parse, the REASONING engine plans with a
        trace behind it; only then — a last resort, with the reason
        recorded for an honest digest — the keyword heuristic.

        Returns (steps, planned_by, model, plan_error).
        """
        steps, model, err = self._llm_plan(task, memory)
        if steps:
            return steps, "llm", model, ""
        if err.startswith("unparseable"):
            steps, model2, err2 = self._llm_plan(task, memory, strict_retry=True)
            if steps:
                return steps, "llm", model2, ""
            err = f"unparseable (twice): {err2 or err}"
        try:
            from .reasoning import ReasoningAgent

            rsteps = ReasoningAgent(self.context).plan_tools(
                task, list(TOOL_CATALOG), limit=self.max_steps)
            if rsteps:
                return rsteps, "reasoning", "reasoning-engine", err
        except Exception as exc:  # noqa: BLE001 - reasoning is best-effort
            err = err or f"reasoning unavailable: {describe_exc(exc)}"
        # last resort: keyword heuristic. plan_error must ALWAYS be non-empty
        # here — a heuristic plan is a degradation and must never look like a
        # clean success.
        return (self._heuristic_plan(task), "heuristic", "",
                err or "model and reasoning engine both unavailable")

    def _reason_review_plan(
        self, task: str, steps: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """The reasoning pre-flight for his tool sequences: a harsh
        reviewer reads the plan; if it finds real flaws the plan is
        revised and re-parsed once. A revision that doesn't yield valid
        known tools keeps the original plan. Gated only by the owner's
        reasoning mode (NM_REASONING_MODE); power mode reviews with a
        relaxed budget.  Pass #67: EVERY non-empty plan is reviewed —
        the old gate (prompt "looks complex" or >= 3 steps) silently
        skipped the pre-flight for exactly the plans that look
        innocuous, e.g. a one-step delete from a three-word prompt."""
        if not steps:
            return steps
        from .reasoning import (reasoning_permitted, revise_text,
                                review_text)

        if not reasoning_permitted(self.context):
            return steps
        rendered = (f"Task: {task}\nPlanned tool calls:\n" +
                    "\n".join(f"- {s['tool']} {json.dumps(s['args'], default=str)}"
                              f"  (why: {s.get('why', '')})"
                              for s in steps))
        flaws = review_text(
            self.context, rendered,
            focus="a sequence of tool calls: wrong tool choice, missing "
                  "steps, steps in an order that cannot work")
        if not flaws:
            return steps
        _log.info("devon plan review found %d flaw(s); revising", len(flaws))
        raw = json.dumps({"steps": steps})
        revised = revise_text(
            self.context, raw, flaws,
            focus="the SAME JSON shape: {\"steps\": "
                  "[{\"tool\": \"<name>\", \"args\": {...}, \"why\": \"...\"}]}")
        if revised == raw:
            return steps
        data = self._extract_json(revised)
        if not data:
            return steps
        raw_steps = data.get("steps")
        if not isinstance(raw_steps, list):
            return steps
        cleaned: list[dict[str, Any]] = []
        for item in raw_steps:
            if not isinstance(item, dict):
                continue
            tool = str(item.get("tool") or "").strip()
            if tool not in self._tools:
                continue
            args = item.get("args")
            if not isinstance(args, dict):
                args = {}
            cleaned.append({"tool": tool, "args": args,
                            "why": str(item.get("why") or "")})
        if cleaned:
            return take(cleaned, self.max_steps)
        return steps

    def _llm_plan(self, task: str, memory: str,
                  strict_retry: bool = False
                  ) -> tuple[list[dict[str, Any]], str, str]:
        """The raw model plan. Returns (steps, model, error) where error
        is "", "no-router", "model-error: ..." or "unparseable: ..." —
        the plan ladder uses the kind to decide whether a strict-format
        retry is worth one more call."""
        router = getattr(self.context, "router", None)
        if router is None:
            return [], "", "no-router"
        catalog = "\n".join(f"- {name}: {desc}" for name, desc in TOOL_CATALOG)
        try:
            from .orientation import repo_orientation_block
            orientation = repo_orientation_block()
        except Exception:  # noqa: BLE001 - orientation is a bonus
            orientation = ""
        system = (
            "You are Devon, an autonomous engineering & debug agent running inside "
            "the NoMorals repo. You plan a short sequence of tool calls to answer the "
            "owner's question. Pick only tools that fit, in the order you'd run them, "
            "and keep it to a handful. "
            "Reply with ONLY JSON of the form "
            '{"steps":[{"tool":"<name>","args":{...},"why":"<short>"}]}. '
            "No prose outside the JSON."
            + ("\n\n" + orientation if orientation else "")
            + _body_suffix(self.context)
        )
        mem_block = f"Prior memory (his earlier digests):\n{memory}\n\n" if memory else ""
        # task-type pre-classification (wave 65): tells the planner what KIND
        # of task this is so it picks the right tools (build -> mission).
        type_hint = ""
        try:
            from .task_type import classify_task

            tt = classify_task(self.context, task, use_model=False)
            if tt.kind != "chat":
                type_hint = (
                    f"Task type (pre-classified): {tt.kind} — {tt.reason}. "
                    "Route to the tools that fit this kind: build work goes "
                    "to the mission tool; investigate uses logs/diagnostics; "
                    "research uses web/research tools.\n\n")
        except Exception:  # noqa: BLE001 - hint is a bonus, never fatal
            pass
        retry_note = ""
        if strict_retry:
            retry_note = (
                "\n\nIMPORTANT: your previous answer was not valid JSON. "
                "This time reply with ONLY the JSON object — no prose, "
                "no code fences, no commentary.")
        user = (f"Available tools:\n{catalog}\n\n{mem_block}"
                f"{type_hint}Task from the owner: {task}{retry_note}")
        try:
            response = brain_for(self.context).chat(
                [Message.system(system), Message.user(user)],
                SamplingParams(temperature=0.0, max_tokens=600),
            task_kind="chat")
        except Exception as exc:  # noqa: BLE001 - planner must never kill the run
            _log.warning("devon planner LLM failed: %s", exc)
            return [], "", f"model-error: {describe_exc(exc)}"
        if not getattr(response, "ok", False) or not getattr(response, "text", ""):
            return [], "", (f"model-error: "
                            f"{getattr(response, 'error', 'empty reply')}")
        data = self._extract_json(response.text)
        if not data:
            return [], "", f"unparseable: {(response.text or '')[:120]}"
        raw_steps = data.get("steps")
        if not isinstance(raw_steps, list):
            return [], "", "unparseable: reply had no steps list"
        cleaned: list[dict[str, Any]] = []
        for item in raw_steps:
            if not isinstance(item, dict):
                continue
            tool = str(item.get("tool") or "").strip()
            if tool not in self._tools:
                continue
            args = item.get("args")
            if not isinstance(args, dict):
                args = {}
            cleaned.append({"tool": tool, "args": args, "why": str(item.get("why") or "")})
        if not cleaned:
            return [], "", "unparseable: no known tools in reply"
        return take(cleaned, self.max_steps), getattr(response, "model", "") or "", ""

    @staticmethod
    def _extract_json(text: str) -> dict[str, Any] | None:
        """Pull the first balanced JSON object out of an LLM reply."""
        from ..core.jsonutil import extract_json

        return extract_json(text)

    def _heuristic_plan(self, task: str) -> list[dict[str, Any]]:
        """No model (or a model that didn't parse) — route by keywords.

        This is what makes /devon work offline and in tests: a deterministic
        mapping from the *kind* of question to the tools that answer it.
        """
        t = (task or "").lower()

        def has(*words: str) -> bool:
            """Single words match on WORD BOUNDARIES — substring matching
            made "uncensored" trip the "red" keyword and "already" trip
            "read". Multi-word phrases match as substrings."""
            for w in words:
                if " " in w:
                    if w in t:
                        return True
                elif re.search(rf"\b{re.escape(w)}\b", t):
                    return True
            return False

        plan: list[dict[str, Any]] = []
        add = lambda tool, **args: plan.append({"tool": tool, "args": args, "why": "heuristic"})  # noqa: E731

        # task-type routing (wave 65): a BUILD task escalates to the
        # mission path — decided by the shared classifier, deterministically,
        # BEFORE the keyword groups below (so "build a test script" goes to
        # the builder, not the test runner).
        try:
            from .task_type import classify_task

            tt = classify_task(self.context, task, use_model=False)
            if tt.kind == "build":
                return [{"tool": "mission",
                         "args": {"goal": (task or "").strip(),
                                  "name": "devon-mission"},
                         "why": tt.reason}]
        except Exception:  # noqa: BLE001 - classifier is a bonus, never fatal
            pass

        if has("test", "suite", "broken", "fail", "failing", "red"):
            add("run_tests", pattern="tests")
            add("git_status")
        elif has("message", "reply", "replied", "workflow", "brain", "chat flow", "sent to", "drop", "dropped"):
            add("message_flow", limit=14)
            add("find_code", grep="def handle_message|def deliver_reply|def _send_reply", path="nomorals/agents")
            add("read_code", path="nomorals/agents/partner/runtime.py", grep="def _process")
        elif has("log", "logs", "crash", "error", "exception", "traceback", "stack"):
            add("logs_tail", n=60)
            add("find_code", grep="Traceback|Exception", path="logs")
        elif has("trace", "turn-by-turn"):
            add("trace", limit=10)
        elif has("mood", "feeling", "feel", "relationship", "stage", "trust"):
            add("mood")
            add("db_query", sql="SELECT id, label, dims, updated_at FROM mood_state")
        elif has("uncensored", "censored", "moral", "restrict", "identity", "persona",
                 "who are you", "are you", "your name"):
            # A question about who/what she is — answer from the actual
            # source of truth: the persona definition, not a shrug.
            add("read_code", path="nomorals/partner/persona.py",
                grep="name|disclosure|occupation|location|boundaries")
            add("mood")
            add("git_status")
        elif has("model", "provider", "hugging", "hf", "groq", "mock"):
            add("models")
            add("logs_tail", n=30)
        elif has("config", "setting", "env", "power mode", "feature", "limit", "key"):
            add("env")
        elif has("history", "last time", "previous", "earlier", "before"):
            add("history", task=task.strip())
            add("message_flow", limit=8)
        elif has("diff", "compare", "changes between", "what changed"):
            add("git_diff", ref_a="HEAD~1", ref_b="HEAD")
            add("git_status")
        elif has("watch", "monitor", "every hour", "periodic", "recurring", "keep checking"):
            # "every 30 min" style intervals in the task itself
            minutes = 60
            m = re.search(r"every\s+(\d+)\s*(minute|min|hour|hr)s?", t)
            if m:
                minutes = int(m.group(1)) * (60 if m.group(2).startswith("h") else 1)
            add("watch", task=task.strip(), interval_minutes=minutes, passes=6)
        elif has("platform", "telegram", "whatsapp", "discord", "send", "stat", "stats",
                 "rate", "gateway", "games"):
            add("chat_stats")
            add("git_status")
        elif has("research", "look up", "what is", "who is", "latest", "news", "web"):
            add("research", query=task.strip())
        elif has("mission", "background job", "long work", "big build"):
            add("mission", goal=task.strip(), name="devon-mission")
        elif has("code", "read", "show", "file", "function", "class", "grep", "find", "where"):
            add("find_code", grep=r"def |class ", path="nomorals")
            add("git_status")
        else:
            # Default: orient (where are we?) then look at the most relevant
            # live state, so the answer is grounded instead of a shrug.
            add("git_status")
            add("message_flow", limit=8)
            add("mood")
        # Always cap at the budget (take() honours 0 = all).
        return take(plan, self.max_steps)

    # ── executor ────────────────────────────────────────────────────────────

    def _execute(self, name: str, args: dict[str, Any]) -> StepOutcome:
        started = time.perf_counter()
        # Automation recorder: if a /record session is active, capture this
        # step (only registry-callable tools — that is what macros replay).
        tools = getattr(self.context, "tools", None)
        if tools is not None and name in tools.names():
            try:
                from ..tools.macros import record_step
                record_step(name, args)
            except Exception:  # noqa: BLE001 - recording is best-effort
                pass
        # Background-job execution (no blunt timeout): the tool runs on a
        # daemon worker thread with a heartbeat thread beside it. The run
        # never blocks on a slow tool — it parks the job handle, moves on
        # to the next step, and collects the result in the end-of-run
        # drain (or on a later run). A job that goes silent is presumed
        # dead by the registry's dead-man's switch: honest UNKNOWN, never
        # a fake failure, and a late result is still recorded.
        # CR-8: no direct tool_fn call — the job runs the registry
        # wrapper (which calls context.tools.call(name, actor="devon")).
        tool_fn = self._tools[name]
        job = self.jobs.submit(lambda: tool_fn(args), tool=name,
                               args=args, labels={"owner": "devon"})
        return StepOutcome(
            name, args, False,
            f"[job {job.id}] tool '{name}' parked — running in the "
            f"background with heartbeats; the run moves on and collects "
            f"the result when it completes.",
            time.perf_counter() - started, job_id=job.id, parked=True)

    def _job_outcome(self, job: Any, background: bool = False) -> StepOutcome:
        """Turn a collected job into the step outcome it earned."""
        prefix = "[background] " if background else ""
        status = job.status
        if status == "done":
            return StepOutcome(
                job.tool, job.args, True,
                prefix + _clip(str(job.result), _OBSERVATION_CHARS),
                job.elapsed, job_id=job.id)
        if status == "failed":
            err = f"tool error: {job.error}"
            return StepOutcome(job.tool, job.args, False, prefix + err,
                               job.elapsed, error=err, job_id=job.id)
        # presumed-dead: the dead-man's switch fired — honest UNKNOWN.
        # The job may still finish; a late result is recorded, never
        # presented as a fresh success.
        err = (f"[job {job.id}] {job.error}"
               + (" (finished late — recorded, not a fresh success)"
                  if job.late_result else ""))
        return StepOutcome(job.tool, job.args, False, prefix + err,
                           job.elapsed, error="outcome_unknown",
                           job_id=job.id)

    # ── memory box ───────────────────────────────────────────────────────────

    def _remember(self, run_id: str, chat_key: str, task: str, step: int, outcome: StepOutcome) -> str:
        """Persist one step. Returns the memory row id ("" when not stored).

        Parked steps are stored with their parked observation; when the
        end-of-run drain collects the job, :meth:`_update_memory` rewrites
        the row with the real outcome so the journal never claims a
        parked step as the final word.
        """
        mem_id = new_short_id("devon")
        try:
            with self.context.db.transaction():
                self.context.db.execute(
                    """INSERT INTO devon_memory
                       (id, ts, chat_key, run_id, task, step, tool, args, observation, digest, status)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '', 'step')""",
                    (
                        mem_id,
                        time.time(),
                        chat_key,
                        run_id,
                        task,
                        step,
                        outcome.tool,
                        json.dumps(outcome.args, default=str),
                        outcome.observation,
                    ),
                )
        except Exception:  # noqa: BLE001 - a memory failure must not kill the run
            _log.warning("devon memory step write failed", exc_info=True)
            return ""
        return mem_id

    def _update_memory(self, mem_id: str, outcome: StepOutcome) -> None:
        """Rewrite a parked step's memory row with its collected outcome."""
        if not mem_id:
            return
        try:
            with self.context.db.transaction():
                self.context.db.execute(
                    "UPDATE devon_memory SET observation = ? WHERE id = ?",
                    (outcome.observation, mem_id),
                )
        except Exception:  # noqa: BLE001 - a memory failure must not kill the run
            _log.warning("devon memory step update failed", exc_info=True)

    def _finish(self, run_id: str, chat_key: str, task: str, digest: str, ok: bool) -> None:
        try:
            with self.context.db.transaction():
                self.context.db.execute(
                    """INSERT INTO devon_memory
                       (id, ts, chat_key, run_id, task, step, tool, args, observation, digest, status)
                       VALUES (?, ?, ?, ?, ?, 0, '', '', '', ?, ?)""",
                    (
                        new_short_id("devon"),
                        time.time(),
                        chat_key,
                        run_id,
                        task,
                        digest,
                        "done" if ok else "failed",
                    ),
                )
        except Exception:  # noqa: BLE001
            _log.warning("devon memory digest write failed", exc_info=True)

    def _prior_memory(self) -> str:
        digests = self.recent_digests(_DIGEST_MEMORY)
        if not digests:
            return ""
        lines = [f"- {d['task'][:80]}: {d['digest'][:220]}" for d in reversed(digests)]
        return "\n".join(lines)

    # ── digest ───────────────────────────────────────────────────────────────

    def _digest(self, task: str, steps: list[StepOutcome], memory: str,
                model: str, plan_error: str = "") -> str:
        if not steps:
            return "I didn't run anything — that task didn't match a tool I can use. Rephrase it?"
        observations = "\n\n".join(
            f"[{i}] {s.tool} {json.dumps(s.args, default=str)}\n"
            f"{'OK' if s.ok else 'FAILED: ' + outcome_message(s.error)}\n{s.observation}"
            for i, s in enumerate(steps, start=1)
        )
        llm_digest, _ = self._llm_digest(task, observations, memory, model)
        if llm_digest:
            return llm_digest
        # Mechanical fallback (model down or unparsable): still a useful,
        # honest answer — one line per step, failures expanded.
        bits = []
        for s in steps:
            lines = [ln.strip() for ln in s.observation.strip().splitlines() if ln.strip()]
            if s.ok:
                bits.append(f"{s.tool}: {lines[0][:160] if lines else '(empty)'}")
            else:
                fail_lines = lines[:4] or ["(no output)"]
                bits.append(f"{s.tool} FAILED: " + " | ".join(x[:80] for x in fail_lines))
        note = ""
        if not model:
            note = " (mechanical summary — model unreachable this run)"
        if plan_error:
            # honest degradation: the owner sees WHY this run used the
            # fallback plan, so "planned by heuristic" is diagnosable
            note += f" (fallback plan — {plan_error[:140]})"
        return "What I found:\n" + "\n".join(f"- {b}" for b in bits) + note

    def _llm_digest(
        self, task: str, observations: str, memory: str, model: str
    ) -> tuple[str, str]:
        router = getattr(self.context, "router", None)
        if router is None:
            return "", ""
        mem_block = f"Your earlier digests:\n{memory}\n\n" if memory else ""
        try:
            from .orientation import repo_orientation_block
            orientation = repo_orientation_block()
        except Exception:  # noqa: BLE001 - orientation is a bonus
            orientation = ""
        system = (
            "You are Devon, an autonomous dev agent. Summarize the tool output below into a "
            "short, plain-English answer (2-6 sentences, no markdown, no code blocks) that a "
            "person reading a chat bubble understands. State concretely what you checked and "
            "what you found. If something failed or you couldn't verify it, say so. No filler. "
            "When the question is about Devon's own capabilities or integrations, ground your "
            "answer in the repo orientation below — never claim a connector doesn't exist."
            + ("\n\n" + orientation if orientation else "")
            + _body_suffix(self.context)
        )
        user = f"{mem_block}Task: {task}\n\nTool output:\n{observations[:6000]}"
        try:
            response = brain_for(self.context).chat(
                [Message.system(system), Message.user(user)],
                SamplingParams(temperature=0.2, max_tokens=500),
            task_kind="chat")
        except Exception as exc:  # noqa: BLE001
            _log.warning("devon digest LLM failed: %s", exc)
            return "", ""
        if not getattr(response, "ok", False) or not getattr(response, "text", ""):
            return "", ""
        text = getattr(response, "text", "").strip()
        return text, getattr(response, "model", "") or ""

    # ── tools ───────────────────────────────────────────────────────────────

    def _tool_read_code(self, args: dict[str, Any]) -> str:
        path = str(args.get("path") or "").strip()
        if not path:
            return "read_code needs a 'path'"
        grep = str(args.get("grep") or "")
        max_lines = _as_int(args.get("max_lines"), 80, lo=1, hi=500)
        target = self._safe_path(path)
        if target is None or not target.is_file():
            return f"no such file in repo: {path}"
        try:
            lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError as exc:
            return f"could not read {path}: {describe_exc(exc)}"
        if grep:
            try:
                rx = re.compile(grep)
                lines = [ln for ln in lines if rx.search(ln)]
            except re.error as exc:
                return f"bad grep pattern: {describe_exc(exc)}"
        head = lines[:max_lines]
        if not head:
            return f"{path}: (no lines matched)"
        return f"{path} ({len(lines)} lines total, showing {len(head)}):\n" + "\n".join(head)

    def _tool_find_code(self, args: dict[str, Any]) -> str:
        grep = str(args.get("grep") or "").strip()
        if not grep:
            return "find_code needs a 'grep' regex"
        sub = str(args.get("path") or "nomorals").strip() or "nomorals"
        max_hits = _as_int(args.get("max_hits"), 20, lo=1, hi=100)
        base = self._safe_path(sub)
        if base is None:
            return f"no such path in repo: {sub}"
        try:
            rx = re.compile(grep)
        except re.error as exc:
            return f"bad grep pattern: {describe_exc(exc)}"
        hits: list[str] = []
        start = base if base.is_file() else None
        files = [start] if start else (
            sorted(p for p in base.rglob("*") if p.is_file() and p.suffix in {".py", ".mjs", ".js", ".c", ".h"})
            if base.is_dir() else []
        )
        for p in files:
            if len(hits) >= max_hits:
                break
            try:
                rel = p.relative_to(self.repo_root)
            except ValueError:
                continue
            try:
                text = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for lineno, line in enumerate(text.splitlines(), start=1):
                if rx.search(line):
                    hits.append(f"{rel}:{lineno}: {line.strip()[:120]}")
                    if len(hits) >= max_hits:
                        break
        if not hits:
            return f"no matches for {grep!r} under {sub}"
        return f"{len(hits)} match(es) for {grep!r} under {sub}:\n" + "\n".join(hits)

    def _tool_db_query(self, args: dict[str, Any]) -> str:
        sql = str(args.get("sql") or "").strip().rstrip(";")
        if not sql:
            return "db_query needs a 'sql'"
        if not _is_select(sql):
            return "refused: only SELECT / WITH ... SELECT queries are allowed"
        # Force a row cap even if the caller forgot one.
        if not re.search(r"\blimit\s+\d+", sql, re.IGNORECASE):
            sql += " LIMIT 50"
        rows = self.context.db.query(sql)
        if not rows:
            return "(no rows)"
        cols = list(rows[0].keys())
        lines = ["\t".join(cols)]
        for r in rows[:50]:
            lines.append("\t".join(str(r.get(c, ""))[:80] for c in cols))
        return f"{len(rows)} row(s):\n" + "\n".join(lines)

    def _tool_message_flow(self, args: dict[str, Any]) -> str:
        limit = _as_int(args.get("limit"), 14, lo=1, hi=60)
        from ..storage.conversations import ConversationLog
        log = ConversationLog(self.context.db)
        rows = []
        for m in log.recent_messages(limit=limit * 3):
            conv = log.get_conversation(m["conversation_id"])
            if conv is None:
                continue  # the JOIN drops messages with no conversation row
            rows.append({
                "chat": conv["id"], "channel": conv.get("channel"),
                "title": conv.get("title"), "role": m.get("role"),
                "name": m.get("name"), "model": m.get("model"),
                "content": (m.get("content") or "")[:90],
                "created_at": m.get("created_at"),
            })
        if not rows:
            return "no messages recorded yet (brain has not persisted any chat)"
        # Group by chat, most recent chat first.
        by_chat: dict[str, list[dict[str, Any]]] = {}
        order: list[str] = []
        for r in rows:
            label = r["title"] or r["chat"]
            key = f"{label} ({r['chat']}, channel={r['channel']})"
            if key not in by_chat:
                by_chat[key] = []
                order.append(key)
            by_chat[key].append(r)
        lines = [f"recent flow across {len(order)} chat(s):"]
        for key in order:
            msgs = list(reversed(by_chat[key]))  # chronological
            lines.append(f"\n{key}:")
            for m in msgs:
                who = m["name"] or m["role"]
                model = f" [model={m['model']}]" if m["model"] else ""
                lines.append(f"  {m['role']:<9} {who[:18]:<18} {m['content']!r}{model}")
        return "\n".join(lines[:60])

    @staticmethod
    def _test_cmd(pattern: str) -> list[str]:
        """The unittest invocation for a pattern.

        A bare package name (like "tests") does NOT recurse: it imports
        tests/__init__.py, finds no cases, and exits 5 ("no tests found")
        — exactly what the phone hit. Directories and bare package names
        must use DISCOVERY; dotted module names use the plain form.
        """
        cmd = [sys.executable, "-m", "unittest"]
        if pattern.endswith(".py"):
            cmd.append(pattern[:-3].replace("/", ".").replace("\\", "."))
        elif "." in pattern:
            cmd.append(pattern)
        else:
            cmd += ["discover", "-s", pattern, "-p", "test_*.py", "-t", "."]
        cmd.append("-v")
        return cmd

    @staticmethod
    def _test_cmd_many(patterns: list[str]) -> list[str]:
        """The unittest invocation for a list of test-file paths."""
        cmd = [sys.executable, "-m", "unittest"]
        for pattern in patterns:
            if pattern.endswith(".py"):
                cmd.append(pattern[:-3].replace("/", ".").replace("\\", "."))
            elif "." in pattern:
                cmd.append(pattern)
            else:
                cmd += ["discover", "-s", pattern, "-p", "test_*.py", "-t", "."]
        cmd.append("-v")
        return cmd

    @staticmethod
    def _parse_unittest_counts(output: str) -> tuple[int, bool]:
        """(tests ran, ok) from ``python -m unittest`` output."""
        m = re.search(r"Ran (\d+) tests?", output or "")
        ran = int(m.group(1)) if m else 0
        ok = bool(re.search(r"^OK$", output or "", re.MULTILINE))
        return ran, ok

    def _run_one_unittest(self, cmd: list[str], timeout: float):
        """Run one unittest command; returns (returncode, output, timed_out)."""
        try:
            proc = subprocess.run(
                cmd, cwd=str(self.repo_root), capture_output=True, text=True,
                timeout=timeout, check=False,
            )
        except subprocess.TimeoutExpired:
            return None, "", True
        return proc.returncode, (proc.stdout or "") + (proc.stderr or ""), False

    def _tool_run_tests(self, args: dict[str, Any]) -> str:
        # The full suite is ~815 files / ~85 min in this repo. The old
        # defaults — pattern "tests" + 120s cap (hard-capped at 300s) —
        # guaranteed a timeout that read as "the tests hang". New shape:
        # no pattern → targeted run (tests touching changed files);
        # pattern "tests" → chunked full suite with partial results;
        # a timeout says the suite was STILL RUNNING and how to resume.
        pattern = str(args.get("pattern") or "").strip()
        timeout = _as_int(args.get("timeout"), 600, lo=5, hi=7200)
        chunk = str(args.get("chunk") or "").strip()
        try:
            return self._tool_run_tests_inner(pattern, timeout, chunk)
        except OSError as exc:
            return f"could not run tests: {describe_exc(exc)}"

    def _tool_run_tests_inner(self, pattern: str, timeout: int,
                              chunk: str) -> str:
        if not pattern:
            from ..tools.pytest_runner import select_changed_tests

            selected = select_changed_tests(str(self.repo_root))
            if not selected:
                return ("no tests matched the changed files — nothing ran. "
                        "Pass pattern='tests' for the full suite "
                        "(chunk='i/4' slices, ~85 min total) or "
                        "pattern=<file> for one file.")
            _rc, output, timed_out = self._run_one_unittest(
                self._test_cmd_many(selected), timeout)
            if timed_out:
                return (f"stopped after {timeout}s — targeted run was still "
                        "running (not necessarily hung). Rerun with a larger "
                        "timeout or pattern='tests' chunk='i/4'.")
            return ("targeted (tests touching changed files):\n"
                    + summarize_test_run(",".join(selected), _rc or 0, output))
        suite_dir = self.repo_root / pattern
        if suite_dir.is_dir():
            files = sorted(
                str(p.relative_to(self.repo_root))
                for p in suite_dir.rglob("test_*.py"))
            return self._run_chunked_suite(files, timeout, chunk,
                                           label=pattern)
        # Single file / module / dotted pattern: one run, honest timeout.
        _rc, output, timed_out = self._run_one_unittest(
            self._test_cmd(pattern), timeout)
        if timed_out:
            return (f"stopped after {timeout}s — test run was still running "
                    "(not necessarily hung). Rerun with a larger timeout, "
                    "or chunk='i/n' for the full suite.")
        return summarize_test_run(pattern, _rc or 0, output)

    def _run_chunked_suite(self, files: list[str], timeout: float,
                           chunk: str, *, label: str) -> str:
        """Run a suite directory in chunks, reporting partial progress.

        ``chunk="i/n"`` runs one slice; no chunk runs every slice in
        order inside the timeout budget. A timeout mid-suite returns the
        completed chunks + how to resume — never a bare "timed out" that
        reads as a hang.
        """
        from ..tools.pytest_runner import parse_chunk, slice_chunk

        total_chunks = 4
        parsed = parse_chunk(chunk) if chunk else None
        if parsed is not None:
            slices = [(parsed[0], slice_chunk(files, chunk))]
        else:
            slices = [(i, slice_chunk(files, f"{i}/{total_chunks}"))
                      for i in range(1, total_chunks + 1)]
        started = time.monotonic()
        ran_total = 0
        failed_chunks: list[int] = []
        done = 0
        for cid, slice_files in slices:
            if not slice_files:
                done += 1
                continue
            remaining = timeout - (time.monotonic() - started)
            if remaining <= 0:
                elapsed = round(time.monotonic() - started, 1)
                return (f"unittest {label} → PARTIAL after {elapsed}s — "
                        "suite was still running (not necessarily hung). "
                        f"Chunks done: {done}/{total_chunks} "
                        f"({ran_total} tests). Resume with chunk="
                        f"'{cid}/{total_chunks}' (same pattern, "
                        f"timeout={timeout}).")
            _rc, output, timed_out = self._run_one_unittest(
                self._test_cmd_many(slice_files), max(1.0, remaining))
            if timed_out:
                elapsed = round(time.monotonic() - started, 1)
                return (f"unittest {label} → PARTIAL after {elapsed}s — "
                        "suite was still running (not necessarily hung). "
                        f"Chunks done: {done}/{total_chunks} "
                        f"({ran_total} tests). Resume with chunk="
                        f"'{cid}/{total_chunks}' (same pattern, "
                        f"timeout={timeout}).")
            ran, ok = self._parse_unittest_counts(output)
            ran_total += ran
            done += 1
            if not ok:
                failed_chunks.append(cid)
        status = ("PASS" if not failed_chunks
                  else f"FAIL (chunks {failed_chunks})")
        if parsed is not None:
            return (f"unittest {label} → {status} — full suite "
                    f"({len(files)} test files, ~85 min in this repo), "
                    f"chunk {chunk}: {ran_total} tests")
        return (f"unittest {label} → {status} — full suite "
                f"({len(files)} test files, ~85 min in this repo) ran in "
                f"{done} chunk(s): {ran_total} tests")

    def _tool_git_status(self, args: dict[str, Any]) -> str:
        try:
            branch = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"],
                                    cwd=str(self.repo_root), capture_output=True, text=True, timeout=15)
            commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"],
                                    cwd=str(self.repo_root), capture_output=True, text=True, timeout=15)
            dirty = subprocess.run(["git", "status", "--porcelain"],
                                   cwd=str(self.repo_root), capture_output=True, text=True, timeout=15)
        except (OSError, subprocess.SubprocessError) as exc:
            return f"git unavailable: {describe_exc(exc)}"
        dirty_lines = [ln for ln in (dirty.stdout or "").splitlines() if ln.strip()]
        full = bool(args.get("full"))
        shown = dirty_lines if full else dirty_lines[:20]
        out = (
            f"branch: {branch.stdout.strip()}\n"
            f"commit: {commit.stdout.strip()}\n"
            f"dirty files: {len(dirty_lines)}"
            + (f"\n{chr(10).join(shown)}" if shown else " (clean)")
        )
        if full:
            # The deep read: how much each file actually changed,
            # not just that it changed.
            try:
                stat = subprocess.run(["git", "diff", "--stat"],
                                      cwd=str(self.repo_root), capture_output=True, text=True, timeout=15)
                stat_text = (stat.stdout or "").strip()
            except (OSError, subprocess.SubprocessError):
                stat_text = ""
            out += "\n" + (stat_text or "(no diff stat — nothing unstaged)")
        return out

    def _tool_logs_tail(self, args: dict[str, Any]) -> str:
        n = _as_int(args.get("n"), 40, lo=1, hi=200)
        log_file = self.context.settings.resolve(self.context.settings.log.file)
        if not log_file or not Path(log_file).is_file():
            return f"no log file at {log_file}"
        try:
            lines = Path(log_file).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError as exc:
            return f"could not read log: {describe_exc(exc)}"
        return f"tail of {log_file} ({len(lines)} lines total):\n" + "\n".join(lines[-n:])

    def _tool_mood(self, args: dict[str, Any]) -> str:
        brain = self.brain
        if brain is not None:
            mood = brain.mood.current()
            rel = brain.relationship
            return (
                f"mood: {mood.label} (energy {mood.values.get('energy', 0):.0f}, "
                f"openness {mood.values.get('openness', 0):.0f})\n"
                f"relationship: stage={rel.stage}, trust={rel.trust:.0f}"
            )
        # No live brain — fall back to the persisted row.
        row = self.context.db.query_one("SELECT label, dims, updated_at FROM mood_state WHERE id = 'default'")
        if not row:
            return "no mood state recorded"
        try:
            dims = json.loads(row["dims"]) if row["dims"] else {}
        except json.JSONDecodeError:
            dims = {}
        dims_txt = ", ".join(f"{k}={v}" for k, v in sorted(dims.items())) or "—"
        return (f"mood (persisted): {row['label']}, dims: {dims_txt}, "
                f"updated_at={row['updated_at']}")

    def _tool_chat_stats(self, args: dict[str, Any]) -> str:
        parts: list[str] = []
        gateway = self.gateway
        if gateway is not None:
            try:
                status = gateway.status()
                parts.append(render_tool_value(status))
            except Exception as exc:  # noqa: BLE001
                parts.append(f"gateway status failed: {describe_exc(exc)}")
        try:
            rows = self.context.db.query(
                "SELECT platform, kind, COUNT(*) AS n, MAX(last_active) AS last "
                "FROM chats GROUP BY platform, kind ORDER BY last DESC"
            )
            if rows:
                parts.append("chats by platform: " + ", ".join(
                    f"{r['platform']}:{r['kind']}={r['n']}" for r in rows
                ))
            games = self.context.db.query(
                "SELECT game, chat_key, updated_at FROM game_sessions WHERE status = 'active'"
            )
            if games:
                parts.append("live games: " + ", ".join(
                    f"{r['game']} in {r['chat_key']}" for r in games
                ))
            else:
                parts.append("live games: none")
        except Exception as exc:  # noqa: BLE001 - surface DB failures
            # Convert (tail-21): the old fall-through returned
            # "no chats recorded" on ANY db failure when no gateway was
            # wired — a false empty indistinguishable from a fresh DB.
            # The gateway block above already surfaces its failures;
            # this one now does the same.
            parts.append(f"chat stats failed: {describe_exc(exc)}")
        return "\n".join(parts) if parts else "no chats recorded"

    def _tool_models(self, args: dict[str, Any]) -> str:
        router = getattr(self.context, "router", None)
        if router is None:
            return "no router built in this context"
        names = []
        try:
            names = list(router.providers())
        except AttributeError:  # minimal/router stand-ins in tests
            names = []
        if not names:
            return (f"router present but no introspectable provider chain "
                    f"(model: {getattr(router, 'model', '?')})")
        lines: list[str] = []
        primary = getattr(router, "primary", None)
        for name in names:
            provider = router.get(name)
            if provider is None:
                lines.append(f"  {name}: (unknown)")
                continue
            try:
                healthy = provider.health()
            except Exception as exc:  # noqa: BLE001 - a probe must not kill the run
                healthy = f"probe error: {describe_exc(exc)}"
            model = getattr(provider, "model_id", "") or ""
            tag = " ← PRIMARY" if name == primary else ""
            lines.append(f"  {name}: model={model or '?'} health={healthy}{tag}")
        head = f"provider chain: {' → '.join(names)}"
        return head + "\n" + "\n".join(lines)

    def _tool_env(self, args: dict[str, Any]) -> str:
        settings = self.context.settings
        llm = settings.llm
        from .features import FeatureRegistry
        from .power import power_mode_for

        feats = FeatureRegistry(self.context.db)
        on = [f["name"] for f in feats.list() if f["on"]]
        try:
            power = power_mode_for(self.context)
            power_line = f"power mode: {'ACTIVE' if power.active else 'locked'}"
        except Exception as exc:  # noqa: BLE001
            power_line = f"power mode: ? ({describe_exc(exc)})"
        chain = [llm.provider] + [c for c in (llm.fallback_chain or []) if c and c != llm.provider]
        if args.get("all"):
            # The deep read: every feature with its state, not
            # just the ones that are on.
            all_feats = feats.list()
            feat_line = (", ".join(
                f"{f['name']}: {'on' if f['on'] else 'off'}"
                for f in all_feats) or "(none)")
            features_part = f"features: {feat_line}"
        else:
            features_part = f"features on: {', '.join(on) or '(defaults)'}"
        return (
            f"home: {settings.home}\n"
            f"profile: {settings.profile}\n"
            f"provider chain: {' → '.join(chain) or '(none)'}\n"
            f"model: {llm.openai_model or llm.groq_model or llm.hf_model or llm.local_model or '?'}\n"
            f"autonomy: {settings.partner.autonomy_mode}\n"
            f"{power_line}\n"
            f"rate limit: {settings.chat.max_per_hour}/h per chat\n"
            f"{features_part}"
        )

    def _tool_history(self, args: dict[str, Any]) -> str:
        task = str(args.get("task") or "").strip()
        rows = self.context.db.query(
            "SELECT ts, task, digest, status FROM devon_memory "
            "WHERE status IN ('done','failed') AND digest != '' "
            "ORDER BY ts DESC LIMIT 12",
        )
        if not rows:
            return "no prior investigations stored"
        if task:
            wanted = [w for w in task.lower().split() if len(w) > 4][:4]
            if wanted:
                matches = [r for r in rows if any(w in r["task"].lower() for w in wanted)]
                if matches:
                    rows = matches[:5]
        lines = []
        for r in rows:
            when = time.strftime("%m-%d %H:%M", time.localtime(r["ts"]))
            lines.append(f"[{when}] {r['task'][:70]}\n    → {r['digest'][:300]}")
        return f"{len(rows)} prior run(s):\n" + "\n".join(lines)

    def _tool_trace(self, args: dict[str, Any]) -> str:
        chat_key = str(args.get("chat_key") or "").strip()
        limit = _as_int(args.get("limit"), 8, lo=1, hi=30)
        from ..storage.conversations import ConversationLog
        log = ConversationLog(self.context.db)
        if not chat_key:
            # Latest chat if none given.
            row = log.latest_chat()
            if not row:
                return "no chats recorded"
            chat_key = row["id"]
        rows = log.history(chat_key, limit=limit * 2)
        for m in rows:
            m["content"] = (m.get("content") or "")[:120]
        if not rows:
            return f"no messages recorded for {chat_key}"
        rows = list(reversed(rows))
        lines = [f"trace of {chat_key} (last {len(rows)} messages):"]
        for m in rows:
            when = time.strftime("%H:%M:%S", time.localtime(m["created_at"]))
            model = f" model={m['model']}" if m["model"] else ""
            lines.append(f"  {when} {m['role']:<9} {m['name'][:14]:<14} {m['content']!r}{model}")
        # Mood movements in the same window.
        try:
            mood_rows = self.context.db.query(
                "SELECT ts, label, event FROM mood_history ORDER BY ts DESC LIMIT 6"
            )
            if mood_rows:
                lines.append("recent mood:")
                for m in mood_rows:
                    when = time.strftime("%H:%M", time.localtime(m["ts"]))
                    lines.append(f"  {when} [{m['label']}] {m['event'] or '-'}")
        except Exception:  # noqa: BLE001
            pass
        return "\n".join(lines)

    def _tool_git_diff(self, args: dict[str, Any]) -> str:
        ref_a = str(args.get("ref_a") or "HEAD~1").strip() or "HEAD~1"
        ref_b = str(args.get("ref_b") or "HEAD").strip() or "HEAD"
        path = str(args.get("path") or "").strip()
        try:
            stat = subprocess.run(
                ["git", "diff", "--stat", ref_a, ref_b] + ([path] if path else []),
                cwd=str(self.repo_root), capture_output=True, text=True, timeout=30,
            )
            diff = subprocess.run(
                ["git", "diff", "-U2", ref_a, ref_b] + ([path] if path else []),
                cwd=str(self.repo_root), capture_output=True, text=True, timeout=30,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return f"git diff failed: {describe_exc(exc)}"
        text = diff.stdout or diff.stderr or ""
        lines = text.splitlines()
        capped = lines[:150]
        return (stat.stdout.strip()[:600] + "\n---\n" + "\n".join(capped)
                + (f"\n… (+{len(lines) - 150} more lines)" if len(lines) > 150 else ""))

    def _tool_watch(self, args: dict[str, Any]) -> str:
        task = str(args.get("task") or "").strip()
        if not task:
            return "watch needs a 'task'"
        interval = _as_int(args.get("interval_minutes"), 60, lo=2, hi=1440)
        passes = _as_int(args.get("passes"), 6, lo=1, hi=24)
        context = self.context
        chat_key_holder = {"key": ""}

        def _job() -> None:
            agent = DevonAgent(context, brain=self.brain, gateway=self.gateway)
            for i in range(1, passes + 1):
                try:
                    result = agent.run(f"[watch {i}/{passes}] {task}", chat_key=chat_key_holder["key"])
                    _log.info("devon watch pass %d/%d done: %s", i, passes, result.digest[:120])
                except Exception as exc:  # noqa: BLE001 - one bad pass must not kill the watch
                    _log.exception("devon watch pass %d failed: %s", i, exc)
                time.sleep(interval * 60)

        threading.Thread(target=_job, name=f"devon-watch-{len(task) % 1000}", daemon=True).start()
        return (f"watch started: re-checks {task[:80]!r} every {interval} min, "
                f"{passes} passes — each pass journals into my memory box "
                f"(/devon shows the latest digest)")

    def _tool_research(self, args: dict[str, Any]) -> str:
        query = str(args.get("query") or "").strip()
        if not query:
            return "research needs a 'query'"
        from .search.engine import SearchEngine

        report = SearchEngine(self.context).run(query, mode="quick", pages=2)
        summary = report.get("summary") or "(no summary)"
        cites = "; ".join(r.get("url", "") for r in report.get("results", [])[:3])
        return f"research({query}): {summary[:600]}\nsource(s): {cites}"

    def _tool_code(self, args: dict[str, Any]) -> str:
        code = str(args.get("code") or "").strip()
        if not code:
            return "code needs a 'code' argument (python source)"
        session = str(args.get("session") or "devon").strip() or "devon"
        from ..tools.sandbox_code import CodeInterpreter

        result = CodeInterpreter().run(code, session=session, timeout=min(60.0, self.step_timeout))
        parts = []
        if result.get("result") is not None:
            parts.append(f"result: {str(result['result'])[:400]}")
        if result.get("stdout"):
            parts.append(f"stdout:\n{result['stdout'][:800]}")
        if result.get("stderr"):
            parts.append(f"stderr:\n{result['stderr'][:600]}")
        if not parts:
            parts.append("(no output)")
        state = f"exit={result.get('exit_code')}" + (
            f" timed_out={result['timed_out']}" if result.get("timed_out") else "")
        return f"{state}\n" + "\n".join(parts)

    def _tool_browser(self, args: dict[str, Any]) -> str:
        action = str(args.get("action") or "state").strip() or "state"
        from ..core.errors import ToolError
        from ..tools.browser import get_session

        session = str(args.get("session") or "devon").strip() or "devon"
        try:
            result = get_session(session).do(
                action,
                url=str(args.get("url") or ""),
                target=str(args.get("target") or ""),
                name=str(args.get("name") or ""),
                value=str(args.get("value") or ""),
            )
        except ToolError as exc:
            return f"browser: {describe_exc(exc)}"
        return _format_browser_result(result, limit=2500)

    def _tool_mission(self, args: dict[str, Any]) -> str:
        goal = str(args.get("goal") or "").strip()
        name = str(args.get("name") or "devon-mission").strip() or "devon-mission"
        if not goal:
            return "mission needs a 'goal'"
        context = self.context
        # wave 68: a status/progress QUERY is not a new mission — report
        # the REAL state of the named (or most recent) missions.
        # Pass #70: WHICH of the two this message is gets decided by
        # _mission_route (structure, then the brain's judgment) — the
        # wave-68 keyword list + 120-char cap that used to decide it
        # here sent every long status question to spawn a duplicate
        # mission (the #67 swept lead, site #14).
        route, name_filter = self._mission_route(goal, name)
        if route == "status":
            return self._mission_progress_report(name_filter)
        # wave 68: structure the request into a mission spec BEFORE it
        # runs (the brief agent), persist the spec with the mission, and
        # run unlimited (the budget, not an iteration guess, stops it).
        structured = goal
        brief_meta: dict[str, Any] = {}
        try:
            from .brief import BriefAgent

            # pass #67: EVERY goal is structured + persisted — a short
            # goal is not a small mission, and the raw prose used to
            # run unspec'd whenever should_brief's length guess said so.
            brief = BriefAgent(context).refine(goal, kind="mission")
            structured = brief.as_goal()
            brief_meta["brief"] = brief.to_dict()
        except Exception as exc:  # noqa: BLE001 — structuring is best-effort
            _log.debug("brief agent failed: %s", exc)

        def _job() -> None:
            try:
                from ..missions.mission import MissionStore
                from ..missions.wiring import wired_runner

                store = MissionStore(context.db)
                mission = store.create_new(structured, name=name,
                                           metadata=brief_meta)
                wired_runner(context, store=store).run(
                    mission, max_iterations=0)
            except Exception as exc:  # noqa: BLE001 - a mission must not crash the thread
                _log.exception("devon-spawned mission failed: %s", exc)

        threading.Thread(target=_job, name=f"devon-mission-{name}",
                         daemon=True).start()
        return (f"mission started in background: {name} — {goal[:120]} "
                f"(unlimited iterations; query it any time: "
                f"\'/devon progress on {name}\')")

    def _mission_route(self, goal: str,
                       name: str) -> tuple[str, str]:
        """Decide whether a mission-tool message asks about existing
        missions (``"status"``) or asks for new work (``"new"``).

        Returns ``(route, progress_filter)``.  Structure first — the
        store is a fact: when NO missions exist, the message cannot
        be a status query, and no model call is spent pretending
        otherwise.  When missions exist and the message could be
        either, the brain judges (``_mission_route_verdict``: one
        bounded structured call over the roster, the #67 brief-call
        pattern).  When no judgment is available (no router, call
        failed, reply unparseable), the fallback is REPORT, not
        spawn: a wrong report costs the owner one re-issued message,
        while a wrong spawn starts an unlimited autonomous mission
        (this tool spawns with max_iterations=0) that nobody asked
        for.  Failing to act is recoverable; acting unasked is not.
        """
        name_arg = name if name != "devon-mission" else ""
        try:
            from ..missions.mission import MissionStore

            rows = MissionStore(self.context.db).list(limit=10)
        except Exception as exc:  # noqa: BLE001 - an unreadable store
            # reads as an empty one; the spawn path will surface the
            # real failure when it tries to persist.
            _log.debug("mission roster unreadable: %s", exc)
            rows = []
        if not rows:
            return "new", ""
        verdict = self._mission_route_verdict(goal, name_arg, rows)
        if verdict is not None:
            intent, mission_name = verdict
            if intent == "status":
                return "status", mission_name or name_arg
            return "new", ""
        return "status", name_arg

    def _mission_route_verdict(self, goal: str, name_arg: str,
                               rows: list[Any]) -> tuple[str, str] | None:
        """The brain's routing judgment, or None when unavailable.

        One bounded call (temperature 0, strict JSON) through
        ``brain_for`` — the same metered funnel every other call in
        this agent uses (task-kind threading + router telemetry);
        the response's usage counters are logged with the decision,
        the way the brief agent surfaces its call's usage (#67).
        The brain may only name a mission that actually exists —
        structure checks the claim before it becomes the report
        filter.
        """
        if getattr(self.context, "router", None) is None:
            return None
        roster = "\n".join(
            f"- {m.name} [{m.status}] — {str(m.goal)[:120]}"
            for m in rows)
        system = (
            "You route one owner message for an autonomous agent. "
            "The owner either asks about the state of an existing "
            "mission (status_query) or asks for new work to be "
            "started as a mission (new_mission). Decide from the "
            "message and the existing missions below. A question "
            "about how a mission is doing, what it finished, or "
            "whether it is stuck is a status_query however long it "
            "is; an instruction to do, build, gather, fix, or "
            "produce something new is a new_mission however it is "
            "phrased. Reply with ONLY the JSON object: "
            '{"intent": "status_query" | "new_mission", '
            '"mission": "<existing mission name, or empty>"}'
        )
        user = (f"Existing missions:\n{roster}\n\n"
                f"Owner message: {goal}"
                + (f"\nThe message was addressed with the name: "
                   f"{name_arg}" if name_arg else ""))
        try:
            response = brain_for(self.context).chat(
                [Message.system(system), Message.user(user)],
                SamplingParams(temperature=0.0, max_tokens=120,
                               json_mode=True),
                task_kind="chat")
        except Exception as exc:  # noqa: BLE001 - judgment is a bonus
            _log.debug("mission route judgment failed: %s", exc)
            return None
        if not getattr(response, "ok", False):
            return None
        usage = getattr(response, "usage", None)
        _log.info("mission route judgment for %r: usage %s tokens",
                  goal[:60],
                  getattr(usage, "total_tokens", None))
        data = self._extract_json(getattr(response, "text", "") or "")
        if not data:
            return None
        intent = str(data.get("intent") or "")
        if intent not in ("status_query", "new_mission"):
            return None
        mission_name = str(data.get("mission") or "")
        if mission_name and not any(
                mission_name.lower() in str(m.name).lower()
                or str(m.name).lower() in mission_name.lower()
                for m in rows):
            mission_name = ""
        return ("status" if intent == "status_query" else "new",
                mission_name)

    def _mission_progress_report(self, name_filter: str) -> str:
        """The real, persisted state of missions — never a guess."""
        from ..missions.mission import MissionStore

        store = MissionStore(self.context.db)
        rows = store.list(limit=25)
        if name_filter:
            nf = name_filter.lower()
            rows = [m for m in rows
                    if nf in m.name.lower() or nf in m.goal.lower()]
        if not rows:
            return (f"no mission matching {name_filter!r} — "
                    f"active missions: "
                    + (", ".join(m.name for m in store.list(limit=5))
                       or "none"))
        lines = []
        for m in rows[:5]:
            d = store.detail(m.id)
            p = d.get("progress", {})
            cps = d.get("recent_checkpoints") or []
            last_cp = cps[0].get("label") if cps else ""
            lines.append(
                f"{m.name} [{m.status}] — "
                f"{p.get('steps_done', 0)}/{p.get('total_steps', 0)} steps "
                f"({p.get('percent', 0):.0f}%), "
                f"{m.iterations} iteration(s), "
                f"wall {p.get('spent_wall_seconds', 0):.0f}s, "
                f"tokens {p.get('spent_tokens', 0)}"
                + (f", current: {p['current_step']}" if p.get("current_step") else "")
                + (f", last checkpoint: {last_cp}" if last_cp else "")
                + (f", last error: {p['last_error'][:120]}" if p.get("last_error") else "")
            )
        return "mission progress:\n" + "\n".join(f"· {ln}" for ln in lines)

    # ── power layer tools (delegated to the shared registry) ────────────────

    def _registry_tool(self, tool: str, **kwargs: Any) -> str:
        """Run one registry tool with full capability checks + auditing."""
        from ..core.errors import ToolError

        tools = getattr(self.context, "tools", None)
        if tools is None:
            raise ToolError("tool registry unavailable")
        outcome = tools.call(tool, **kwargs)
        if not outcome.ok:
            raise ToolError(outcome_message(outcome.error))
        # Formatting F7: registry results reach the chat through the
        # presentation layer's generic Doc treatment (job_reports),
        # not the raw render_tool_value dump.
        from ..social.chat.present import canonical_text
        from .job_reports import tool_result_doc

        return canonical_text(tool_result_doc(tool, outcome.value))

    def _tool_dns_lookup(self, args: dict[str, Any]) -> str:
        return self._registry_tool(
            "dns_lookup",
            domain=str(args.get("domain") or ""),
            record=str(args.get("record") or "A"),
        )

    def _tool_whois_lookup(self, args: dict[str, Any]) -> str:
        return self._registry_tool("whois_lookup", domain=str(args.get("domain") or ""))

    def _tool_local_services(self, args: dict[str, Any]) -> str:
        return self._registry_tool("local_services")

    def _tool_osint_report(self, args: dict[str, Any]) -> str:
        return self._registry_tool("osint_report", target=str(args.get("target") or ""))

    def _tool_osint_graph(self, args: dict[str, Any]) -> str:
        return self._registry_tool(
            "osint_graph",
            action=str(args.get("action") or "stats"),
            text=str(args.get("text") or ""),
            source=str(args.get("source") or ""),
            node=str(args.get("node") or ""),
            a=str(args.get("a") or ""),
            b=str(args.get("b") or ""),
        )

    def _tool_osint_campaign(self, args: dict[str, Any]) -> str:
        return self._registry_tool(
            "osint_campaign",
            seeds=str(args.get("seeds") or ""),
            max_steps=str(args.get("max_steps") or ""),
            max_entities=str(args.get("max_entities") or ""),
            time_budget=str(args.get("time_budget") or ""),
        )

    def _tool_attacker(self, args: dict[str, Any]) -> str:
        return self._registry_tool(
            "attacker",
            host=str(args.get("host") or ""),
            port=str(args.get("port") or ""),
            protocol=str(args.get("protocol") or "http_form"),
            usernames=str(args.get("usernames") or ""),
            passwords=str(args.get("passwords") or ""),
            wordlist=str(args.get("wordlist") or ""),
            path=str(args.get("path") or "/"),
            method=str(args.get("method") or "POST"),
            form_user=str(args.get("form_user") or "username"),
            form_pass=str(args.get("form_pass") or "password"),
            fail_string=str(args.get("fail_string") or ""),
            workers=str(args.get("workers") or ""),
            rate=str(args.get("rate") or ""),
            delay=str(args.get("delay") or ""),
            jitter=str(args.get("jitter") or ""),
            timeout=str(args.get("timeout") or ""),
            max_attempts=str(args.get("max_attempts") or ""),
            out_file=str(args.get("out_file") or ""),
        )

    def _tool_reason(self, args: dict[str, Any]) -> str:
        return self._registry_tool(
            "reason",
            goal=str(args.get("goal") or ""),
            strategy=str(args.get("strategy") or "auto"),
            depth=str(args.get("depth") or "1"),
            use_tools=str(args.get("use_tools") or ""),
            context=str(args.get("context") or ""),
            show_trace=str(args.get("show_trace") or "true"),
        )

    def _tool_reasoning_eval(self, args: dict[str, Any]) -> str:
        return self._registry_tool("reasoning_eval",
                                   limit=str(args.get("limit") or ""))

    def _tool_benchmark(self, args: dict[str, Any]) -> str:
        return self._registry_tool(
            "benchmark",
            dimensions=str(args.get("dimensions") or ""),
            limit=str(args.get("limit") or ""),
        )

    def _tool_proxy_status(self, args: dict[str, Any]) -> str:
        return self._registry_tool("proxy_status")

    def _tool_proxy_set(self, args: dict[str, Any]) -> str:
        return self._registry_tool("proxy_set", proxy=str(args.get("proxy") or ""))

    def _tool_script_gen(self, args: dict[str, Any]) -> str:
        return self._registry_tool(
            "script_gen",
            kind=str(args.get("kind") or ""),
            name=str(args.get("name") or ""),
            config=str(args.get("config") or ""),
        )

    def _tool_macro_run(self, args: dict[str, Any]) -> str:
        return self._registry_tool(
            "macro_run",
            name=str(args.get("name") or ""),
            overrides=str(args.get("overrides") or ""),
        )

    def _tool_username_check(self, args: dict[str, Any]) -> str:
        return self._registry_tool(
            "username_check",
            handle=str(args.get("handle") or ""),
            sites=str(args.get("sites") or "auto"),
        )

    def _tool_email_investigate(self, args: dict[str, Any]) -> str:
        return self._registry_tool("email_investigate",
                                   email=str(args.get("email") or ""))

    def _tool_phone_investigate(self, args: dict[str, Any]) -> str:
        return self._registry_tool("phone_investigate",
                                   phone=str(args.get("phone") or ""))

    def _tool_phone_lookup(self, args: dict[str, Any]) -> str:
        return self._registry_tool(
            "phone_lookup",
            phone=str(args.get("phone") or ""),
            consent=bool(args.get("consent") or False))

    def _tool_breach_check(self, args: dict[str, Any]) -> str:
        return self._registry_tool("breach_check",
                                   target=str(args.get("target") or ""))

    def _tool_osint_people(self, args: dict[str, Any]) -> str:
        return self._registry_tool("osint_people",
                                   seeds=str(args.get("seeds") or "{}"))

    def _tool_metadata_extract(self, args: dict[str, Any]) -> str:
        return self._registry_tool("metadata_extract",
                                   source=str(args.get("source") or ""))

    def _tool_file_create(self, args: dict[str, Any]) -> str:
        return self._registry_tool(
            "file_create",
            name=str(args.get("name") or ""),
            content=str(args.get("content") or ""),
            format=str(args.get("format") or "md"),
            title=str(args.get("title") or ""),
        )

    def _tool_file_send(self, args: dict[str, Any]) -> str:
        # Default to the current chat when platform/chat_id not specified —
        # the agent should "just know" where to send, like _tool_speak does.
        platform = str(args.get("platform") or "")
        chat_id = str(args.get("chat_id") or "")
        if not platform or not chat_id:
            chat_key = getattr(self, "_last_chat_key", "") or ""
            if chat_key and ":" in chat_key:
                default_platform, _, default_chat_id = chat_key.partition(":")
                platform = platform or default_platform
                chat_id = chat_id or default_chat_id
        return self._registry_tool(
            "file_send",
            platform=platform,
            chat_id=chat_id,
            path=str(args.get("path") or ""),
            caption=str(args.get("caption") or ""),
        )

    def _tool_train_mine(self, args: dict[str, Any]) -> str:
        return self._registry_tool(
            "train_mine",
            name=str(args.get("name") or ""),
            min_score=str(args.get("min_score") or ""),
            limit=str(args.get("limit") or ""),
        )

    def _tool_train_datasets(self, args: dict[str, Any]) -> str:
        return self._registry_tool("train_datasets",
                                   limit=str(args.get("limit") or ""))

    def _tool_dataset_fetch(self, args: dict[str, Any]) -> str:
        return self._registry_tool(
            "dataset_fetch",
            ref=str(args.get("ref") or ""),
            max_rows=str(args.get("max_rows") or ""),
        )

    def _tool_tts_say(self, args: dict[str, Any]) -> str:
        return self._registry_tool(
            "tts_say",
            text=str(args.get("text") or ""),
            voice=str(args.get("voice") or ""),
            backend=str(args.get("backend") or ""),
            mood=str(args.get("mood") or ""),
        )

    def _tool_tts_voices(self, args: dict[str, Any]) -> str:
        return self._registry_tool(
            "tts_voices",
            action=str(args.get("action") or "list"),
            name=str(args.get("name") or ""),
            path=str(args.get("path") or ""),
            preset_id=str(args.get("preset_id") or ""),
            consent=str(args.get("consent") or ""),
        )

    def _tool_evolve_plan(self, args: dict[str, Any]) -> str:
        return self._registry_tool("evolve_plan",
                                   instruction=str(args.get("instruction") or ""))

    def _tool_evolve_apply(self, args: dict[str, Any]) -> str:
        return self._registry_tool(
            "evolve_apply",
            proposal_id=str(args.get("proposal_id") or ""),
            commit=str(args.get("commit") or ""),
        )

    def _tool_evolve_list(self, args: dict[str, Any]) -> str:
        return self._registry_tool("evolve_list",
                                   limit=str(args.get("limit") or ""))

    def _tool_evolve_research(self, args: dict[str, Any]) -> str:
        return self._registry_tool("evolve_research",
                                   topic=str(args.get("topic") or ""))

    def _tool_evolve_audit(self, args: dict[str, Any]) -> str:
        return self._registry_tool("evolve_audit",
                                   max_findings=str(args.get("max_findings") or ""))

    def _tool_evolve_revert(self, args: dict[str, Any]) -> str:
        return self._registry_tool("evolve_revert",
                                   proposal_id=str(args.get("proposal_id") or ""))

    def _tool_evolve_queue(self, args: dict[str, Any]) -> str:
        return self._registry_tool(
            "evolve_queue",
            action=str(args.get("action") or "list"),
            instruction=str(args.get("instruction") or ""),
        )

    def _tool_evolve_git(self, args: dict[str, Any]) -> str:
        return self._registry_tool(
            "evolve_git",
            action=str(args.get("action") or "status"),
            branch=str(args.get("branch") or ""),
            push=str(args.get("push") or ""),
        )

    def _tool_proxy_file(self, args: dict[str, Any]) -> str:
        import json
        try:
            raw = self._registry_tool(
                "proxy_file",
                limit=str(args.get("limit") or ""),
                max_age_hours=str(args.get("max_age_hours") or ""),
            )
            v = json.loads(raw) if isinstance(raw, str) else raw
        except Exception as exc:  # noqa: BLE001
            return f"proxy_file failed: {describe_exc(exc)}"
        if not isinstance(v, dict):
            return "proxy_file failed"
        if not v.get("written"):
            return f"no working proxies: {v.get('note', 'refresh first')}"
        return f"clean proxy file: {v['path']} ({v['count']} proxies, fastest: {v.get('fastest', '?')})"

    def _tool_proxy_scrape(self, args: dict[str, Any]) -> str:
        return self._registry_tool(
            "proxy_scrape",
            schemes=str(args.get("schemes") or ""),
            limit=str(args.get("limit") or ""),
        )

    def _tool_proxy_refresh(self, args: dict[str, Any]) -> str:
        return self._registry_tool(
            "proxy_refresh",
            limit=str(args.get("limit") or ""),
            schemes=str(args.get("schemes") or ""),
            detect_country=str(args.get("detect_country") or ""),
        )

    def _tool_proxy_pool(self, args: dict[str, Any]) -> str:
        return self._registry_tool(
            "proxy_pool",
            action=str(args.get("action") or "list"),
            scheme=str(args.get("scheme") or ""),
            country=str(args.get("country") or ""),
            anonymity=str(args.get("anonymity") or ""),
            max_age_hours=str(args.get("max_age_hours") or ""),
            limit=str(args.get("limit") or ""),
        )

    def _tool_proxy_lab_status(self, args: dict[str, Any]) -> str:
        return self._registry_tool("proxy_lab_status")

    def _tool_proxy_schedule(self, args: dict[str, Any]) -> str:
        return self._registry_tool(
            "proxy_schedule",
            enabled=str(args.get("enabled") or "true"),
            every_minutes=str(args.get("every_minutes") or ""),
        )

    def _tool_proxy_rotate(self, args: dict[str, Any]) -> str:
        return self._registry_tool(
            "proxy_rotate",
            action=str(args.get("action") or "status"),
            strategy=str(args.get("strategy") or ""),
            cooldown_seconds=str(args.get("cooldown_seconds") or ""),
            failover_seconds=str(args.get("failover_seconds") or ""),
            max_age_hours=str(args.get("max_age_hours") or ""),
        )

    def _tool_ssh_socks(self, args: dict[str, Any]) -> str:
        return self._registry_tool(
            "ssh_socks",
            action=str(args.get("action") or "list"),
            name=str(args.get("name") or ""),
            host=str(args.get("host") or ""),
            port=str(args.get("port") or ""),
            user=str(args.get("user") or ""),
            password=str(args.get("password") or ""),
            key=str(args.get("key") or ""),
            local_port=str(args.get("local_port") or ""),
            auto_reconnect=str(args.get("auto_reconnect") or ""),
            max_reconnects=str(args.get("max_reconnects") or ""),
        )

    # ── wave-40 tools: api, database, voice, swarm ───────────────────────────

    def _tool_api(self, args: dict[str, Any]) -> str:
        name = str(args.get("name") or "").strip()
        params = args.get("params")
        params_json = json.dumps(params) if isinstance(params, (dict, list)) else str(params or "")
        tools = self.context.tools
        result = tools.call("api_call", connector=name, params=params_json)
        if not result.ok:
            return f"api: {outcome_message(result.error)}"
        from ..social.chat.present import canonical_text
        from .job_reports import tool_result_doc

        return canonical_text(
            tool_result_doc(f"api {name}", result.value))

    def _tool_connector(self, args: dict[str, Any]) -> str:
        """Devon's own service integrations — the planner's answer to
        "how do I link X" / "does Devon support Y".  Reads the live
        connector registry, never the filesystem, so it can never claim
        a connector doesn't exist."""
        from ..connectors import list_connectors, get_connector

        action = str(args.get("action") or "list").strip().lower()
        if action == "list":
            infos = list_connectors()
            lines = [f"{i['id']}: {i['name']} "
                     f"[{'/'.join(i.get('auth_methods') or ['?'])}]"
                     for i in infos]
            return (f"{len(lines)} connectors "
                    f"(nomorals/connectors/<id>.py):\n" + "\n".join(lines))
        cid = str(args.get("id") or "").strip().lower()
        if not cid:
            return "connector needs an 'id' (e.g. spotify). action=list shows all."
        try:
            cls = get_connector(cid)
        except Exception as exc:  # noqa: BLE001
            return f"unknown connector {cid!r}: {describe_exc(exc)}"
        if action == "info":
            desc = (cls.description or "").strip()
            auth = ", ".join(m.value for m in cls.auth_methods)
            prov = ", ".join(cls.PROVISIONABLE) or "nothing"
            out = [f"{cls.name} ({cid}) — nomorals/connectors/{cid}.py",
                   f"what: {desc[:400]}",
                   f"auth: {auth}",
                   f"can provision: {prov}"]
            guide = ""
            if hasattr(cls, "connect_instructions"):
                try:
                    guide = str(cls.connect_instructions(cls.__new__(cls))
                                or "")
                except Exception:  # noqa: BLE001
                    guide = ""
            if guide:
                out.append(f"how to link:\n{guide[:1500]}")
            else:
                out.append(
                    "how to link: say \"link {}\" — Devon drives the real "
                    "{} flow and stores the credential in the vault "
                    "(never ask for raw tokens in chat).".format(cid, auth))
            return "\n".join(out)
        if action == "status":
            try:
                from ..accounts.vault import open_vault
                vault = open_vault(getattr(self.context, "db", None),
                                   context=self.context,
                                   actor="connector-status")
                inst = cls(vault)
                st = inst.status()
                return (f"{cid} status: "
                        + render_tool_value(st))
            except Exception as exc:  # noqa: BLE001
                return f"{cid} status check failed: {describe_exc(exc)}"
        return f"unknown connector action {action!r} — use list|info|status"

    def _tool_db_tables(self, args: dict[str, Any]) -> str:
        result = self.context.tools.call("db_tables")
        if not result.ok:
            return f"db: {outcome_message(result.error)}"
        value = result.value
        return f"tables ({value['count']}): " + ", ".join(
            f"{t['name']}({t['rows']})" for t in value["tables"][:40]
        )

    def _tool_db_schema(self, args: dict[str, Any]) -> str:
        table = str(args.get("table") or "").strip()
        if not table:
            return "db_schema needs a 'table'"
        result = self.context.tools.call("db_schema", table=table)
        if not result.ok:
            return f"db: {outcome_message(result.error)}"
        value = result.value
        cols = ", ".join(
            f"{c['name']} {c['type']}" + (" PK" if c["pk"] else "") for c in value["columns"]
        )
        return f"{value['table']} ({value['rows']} rows): {cols}"

    def _tool_db_counts(self, args: dict[str, Any]) -> str:
        result = self.context.tools.call("db_counts")
        if not result.ok:
            return f"db: {outcome_message(result.error)}"
        value = result.value
        top = ", ".join(f"{t['name']}={t['rows']}" for t in value["tables"][:10])
        return f"database: {value['total_tables']} tables. largest: {top}"

    def _tool_speak(self, args: dict[str, Any]) -> str:
        text = str(args.get("text") or "").strip()
        if not text:
            return "speak needs a 'text'"
        result = self.context.tools.call("speak", text=text[:4000])
        if not result.ok:
            return f"speak: {outcome_message(result.error)}"
        info = result.value
        sent = ""
        chat_key = getattr(self, "_last_chat_key", "") or ""
        if self.gateway is not None and chat_key:
            try:
                from ..social.chat.base import ChatRef

                platform, _, chat_id = chat_key.partition(":")
                ref = ChatRef(platform=platform, chat_id=chat_id)
                outcome = self.gateway.send_file(platform, ref, info["path"],
                                                 caption=f"[{info.get('engine')}]")
                sent = " (sent to you)" if getattr(outcome, "ok", False) else ""
            except Exception:  # noqa: BLE001 - the file is still on disk
                pass
        return f"spoken with {info.get('engine')}: {info.get('path')}{sent}"

    def _tool_media_edit(self, args: dict[str, Any]) -> str:
        """Image editing via the real media_edit organ — never raw PIL."""
        source = str(args.get("source") or "").strip()
        instruction = str(args.get("instruction") or "").strip()
        if not source or not instruction:
            return "media_edit needs 'source' (image path/URL) and 'instruction'"
        result = self.context.tools.call(
            "media_edit", image_path=source, instruction=instruction)
        if not result.ok:
            return f"media_edit: {outcome_message(result.error)}"
        info = result.value or {}
        return (f"edited → {info.get('output') or info.get('path') or '?'} "
                f"[{info.get('summary') or info.get('ops') or ''}]")

    def _tool_media_edit_video(self, args: dict[str, Any]) -> str:
        source = str(args.get("source") or "").strip()
        instruction = str(args.get("instruction") or "").strip()
        if not source or not instruction:
            return "media_edit_video needs 'source' and 'instruction'"
        result = self.context.tools.call(
            "media_edit_video", video_path=source, instruction=instruction)
        if not result.ok:
            return (f"media_edit_video: "
                    f"{outcome_message(result.error)}")
        info = result.value or {}
        return f"edited video → {info.get('output') or info.get('path') or '?'}"

    def _tool_media_probe(self, args: dict[str, Any]) -> str:
        source = str(args.get("source") or "").strip()
        if not source:
            return "media_probe needs a 'source'"
        result = self.context.tools.call("media_edit_probe", path=source)
        if not result.ok:
            return f"media_probe: {outcome_message(result.error)}"
        from ..social.chat.present import canonical_text
        from .job_reports import tool_result_doc

        return canonical_text(tool_result_doc("media_probe", result.value))

    def _tool_media_convert(self, args: dict[str, Any]) -> str:
        source = str(args.get("source") or "").strip()
        fmt = str(args.get("format") or "").strip()
        if not source or not fmt:
            return "media_convert needs 'source' and 'format'"
        result = self.context.tools.call(
            "media_convert", path=source, format=fmt)
        if not result.ok:
            return (f"media_convert: "
                    f"{outcome_message(result.error)}")
        info = result.value or {}
        return f"converted → {info.get('output') or info.get('path') or '?'}"

    def _tool_media_capability(self, args: dict[str, Any]) -> str:
        result = self.context.tools.call("media_capability")
        if not result.ok:
            return (f"media_capability: "
                    f"{outcome_message(result.error)}")
        from ..social.chat.present import canonical_text
        from .job_reports import tool_result_doc

        return canonical_text(
            tool_result_doc("media_capability", result.value))

    def _tool_swarm(self, args: dict[str, Any]) -> str:
        from .swarm import SwarmAgent

        goal = str(args.get("goal") or "").strip()
        if not goal:
            return "swarm needs a 'goal'"
        workers = 3
        try:
            workers = max(1, min(int(args.get("workers") or 3), 5))
        except (TypeError, ValueError):
            workers = 3
        result = SwarmAgent(self.context, brain=self.brain, gateway=self.gateway).run(
            goal, workers=workers,
            on_progress=getattr(self, "_on_progress", None))
        if not result.ok:
            return f"swarm: all legs failed — {result.synthesis[:600]}"
        return f"swarm ({sum(1 for l in result.legs if l['ok'])}/{len(result.legs)} legs, " \
               f"{result.seconds:.0f}s): " + result.synthesis[:2500]

    def _tool_build_swarm(self, args: dict[str, Any]) -> str:
        from .build_swarm import BuildSwarm, render_build_swarm

        goal = str(args.get("goal") or "").strip()
        if not goal:
            return "build_swarm needs a 'goal'"
        workers = 3
        try:
            workers = max(1, min(int(args.get("workers") or 3), 5))
        except (TypeError, ValueError):
            workers = 3
        language = str(args.get("language") or "python").strip().lower()
        try:
            result = BuildSwarm(self.context, brain=self.brain,
                                gateway=self.gateway).run(
                goal, workers=workers, language=language,
                on_progress=getattr(self, "_on_progress", None))
        except ValueError as exc:
            return f"build_swarm: {exc}"
        return render_build_swarm(result)

    # ── helpers ──────────────────────────────────────────────────────────────

    def _safe_path(self, raw: str) -> Path | None:
        """Resolve a repo-relative path, refusing anything that escapes the repo."""
        candidate = (raw or "").strip().lstrip("/")
        if not candidate:
            return None
        target = (self.repo_root / candidate).resolve()
        try:
            target.relative_to(self.repo_root.resolve())
        except ValueError:
            return None  # path traversal — refused
        return target


# ── module helpers ─────────────────────────────────────────────────────────────

def _format_browser_result(result: dict[str, Any], *, limit: int = 2500) -> str:
    """Render a browser tool result compactly for a digest/step."""
    lines: list[str] = []
    if "url" in result:
        lines.append(f"url: {result.get('url', '')}")
    if result.get("title"):
        lines.append(f"title: {result['title']}")
    if "status" in result:
        lines.append(f"status: {result.get('status')}")
    for key in ("links", "forms", "cookies", "requests"):
        if key in result:
            lines.append(f"{key}: {result[key]}")
    body = ""
    if "text" in result:
        body = result.get("text") or ""
    elif "markdown" in result:
        body = result.get("markdown") or ""
    elif "links" in result and isinstance(result.get("links"), list):
        body = "\n".join(f"  {l.get('text', '')} -> {l.get('url', '')}"
                         for l in result["links"][:30])
    elif "matches" in result:
        body = "\n".join(f"  - {m}" for m in result["matches"][:20])
    elif "pending" in result:
        body = "pending fields: " + ", ".join(result.get("pending") or [])
    elif "note" in result:
        body = result["note"]
    elif "session" in result and "closed" in result:
        body = f"session {result.get('closed', '')} closed"
    if body:
        lines.append(body.strip())
    out = "\n".join(lines)
    return out[:limit] + ("\n…" if len(out) > limit else "")


def summarize_test_run(pattern: str, returncode: int, output: str) -> str:
    """Turn raw ``python -m unittest`` output into something a chat digest
    can use: status + summary line + the NAMES of the failing tests first,
    then a short raw tail. (A bare tail buries the answer under tracebacks.)
    """
    lines = output.splitlines()
    status = "PASS" if returncode == 0 else f"FAIL (exit {returncode})"
    summary = next((ln.strip() for ln in reversed(lines)
                    if re.match(r"^(OK|FAILED)", ln.strip())), "")
    failures = [ln.strip() for ln in lines if re.match(r"^(FAIL|ERROR): ", ln.strip())]
    head = f"unittest {pattern} → {status}" + (f" — {summary}" if summary else "")
    if failures:
        head += "\nfailing:\n" + "\n".join(failures[:10])
    return head + "\n" + "\n".join(lines[-8:])


def _clip(text: str, limit: int) -> str:
    text = text or ""
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n… (+{len(text) - limit} chars clipped)"


def _as_int(value: Any, default: int, *, lo: int, hi: int) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, n))


def _is_select(sql: str) -> bool:
    first = re.split(r"\s+", sql.lstrip(), maxsplit=1)
    return bool(first) and first[0].upper() in {"SELECT", "WITH"}
