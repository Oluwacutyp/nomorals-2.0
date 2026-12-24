"""Selectable agent modes: adaptive / autonomous / planning (combinable).

The owner asked for all three — not three labels on one path, but three
behaviours that can combine::

    /agent adaptive            learn from outcomes, adjust behaviour
    /agent autonomous          self-initiate work without being poked
    /agent planning            plan first, verify each step, replan on failure
    /agent adaptive+planning   any combination — modes are a SET, not a switch
    /agent +autonomous         add one mode · /agent -planning  remove one
    /agent off                 clear — baseline behaviour
    /agent status              what this chat is running

Natural language works too: "use planning mode", "go autonomous",
"adapt to me", "use autonomous and planning modes".

Each mode is built on systems that already exist — nothing parallel:

* **adaptive** — :class:`AdaptiveLearner` turns outcomes into behaviour:
  per-strategy success rates computed from REAL recorded results
  (Laplace-smoothed against the strategy's global rate), so rotation
  weights shift as evidence arrives; style hints come from the per-chat
  profile (``nomorals.partner.chat_profile`` shape) when one is supplied.
* **autonomous** — :class:`AutonomousEngine` is the self-initiation layer:
  registered sources propose initiatives (initiative lifecycle:
  proposed → running → verified → done/failed), rotation orders sources
  by learned weights (winners rise, failures sink), and proactive
  triggers are just sources — including a bridge over the existing
  ``ProactiveEngine`` suggestion generators.  This sits above the
  organ-level idle coordinator (``nomorals.autonomy``), which keeps
  doing organ maintenance; the engine is the *task* layer that sees
  what needs doing and does it.
* **planning** — :class:`PlanningRunner` is a plan *producer*
  (wave 17): it decomposes into the ONE plan verdict and execution
  runs on the canonical missions TaskGraph substrate
  (``planning.verdict.execute_verdict``) — independent steps in
  parallel, per-mission ordered settlement, owner lane.  The plan
  is emitted via ``on_plan`` BEFORE any step runs; every step is
  verified; a failed verification replans with the failure as
  evidence. No private execution loop remains.

Per-chat defaults live in :class:`ModeStore` (JSON, ``NM_AGENT_MODES_STORE``
or ``<settings-home>/data/agent-modes.json`` — resolved against the
settings data dir, never the working directory) — each chat remembers
its own mode set.

Approval flow: an initiative that needs approval is NOT executed on
tick. It is filed into the proposals queue (``proactive_log``,
kind ``"initiative"``) via the engine's ``proposal_sink`` and held as
``proposed``; ``/proposals`` lists it, ``/approve`` runs its action,
``/deny`` discards it.  When no approval is required the initiative
executes immediately, per the existing policy.  An initiative that
needs approval but has no sink fails closed — it is never executed
past a missing gate.

Scheduled tick: :func:`ensure_agent_modes_tick_job` registers one
durable ``agent modes tick`` job on the SAME scheduler the cognitive
loop / agency shift uses; the ``__agent_modes_tick__`` tool ticks
every chat with the autonomous mode.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..core.ids import new_id
from ..core.jobs import shared_registry
from ..core.logging_setup import get_logger
from ..scheduler.ensure import ensure_job
from .planner import AgentPlanner, Plan, PlanResult, PlanStep

_log = get_logger(__name__)

__all__ = [
    "MODES",
    "ModeStore",
    "AdaptiveLearner",
    "Initiative",
    "AutonomousEngine",
    "PlanningRunner",
    "AgentModes",
    "normalize_modes",
    "parse_agent_command",
    "parse_mode_phrase",
    "proactive_source",
    "file_initiative_proposal",
    "with_production_sources",
    "ensure_agent_modes_tick_job",
    "AGENT_MODES_TICK_JOB",
    "AGENT_MODES_TICK_TOOL",
    "AGENT_MODES_TICK_SPEC",
]

#: The three modes.  A chat runs a SET of these (possibly empty = baseline).
MODES: tuple[str, ...] = ("adaptive", "autonomous", "planning")


# ── parsing ──────────────────────────────────────────────────────────────

def normalize_modes(raw: Any) -> frozenset[str]:
    """Coerce ``"adaptive+planning"`` / ``["adaptive"]`` / ``"adaptive"`` → set."""
    if raw is None:
        return frozenset()
    if isinstance(raw, str):
        parts = re.split(r"[\s,;+&]+", raw.strip().lower())
    elif isinstance(raw, (list, tuple, set, frozenset)):
        parts = [str(p).strip().lower() for p in raw]
    else:
        return frozenset()
    out = {p for p in parts if p in MODES}
    return frozenset(out)


#: Activation patterns per mode for natural-language switching.
#: A mode only matches on an *activation* phrase ("use planning mode",
#: "go autonomous", "adapt to me") — never on a passing mention
#: ("I like planning my day", "autonomous cars").
_MODE_PHRASES: dict[str, tuple[str, ...]] = {
    "adaptive": (
        r"\badapt\b", r"\badaptive mode\b", r"\bbe adaptive\b",
        r"\bswitch to adaptive\b", r"\bturn on adaptive\b",
        r"\badaptive\b.*\bmodes?\b", r"\buse adaptive\b",
    ),
    "autonomous": (
        r"\bgo autonomous\b", r"\bbe autonomous\b",
        r"\bautonomous mode\b", r"\bwork on your own\b",
        r"\bwork autonomously\b", r"\bself-?initiat\w*\b",
        r"\bautonomous\b.*\bmodes?\b", r"\buse autonomous\b",
        r"\bgo auto\b",
    ),
    "planning": (
        r"\bplanning mode\b", r"\bplan first\b",
        r"\bplan before (executing|acting|doing)\b",
        r"\buse planning\b", r"\bplanning\b.*\bmodes?\b",
        r"\bplan-?first\b",
    ),
}


def parse_mode_phrase(text: str) -> frozenset[str] | None:
    """Natural-language mode switch → mode set, or None (not a switch).

    >>> parse_mode_phrase("use planning mode")
    frozenset({'planning'})
    """
    t = (text or "").strip().lower().rstrip(".!? ")
    if not t:
        return None
    if re.search(r"\ball (three|3) modes?\b", t) or re.search(
            r"\ball modes\b", t):
        return frozenset(MODES)
    found = {mode for mode, pats in _MODE_PHRASES.items()
             if any(re.search(p, t) for p in pats)}
    return frozenset(found) if found else None


def parse_agent_command(arg: str) -> dict[str, Any]:
    """Parse ``/agent ...`` args → ``{"op": ..., "modes": ...}``.

    ops: ``set`` (replace the chat's set), ``add`` / ``remove`` (one mode),
    ``clear``, ``status``, ``tick`` (run one autonomous cycle), ``usage``.
    """
    text = (arg or "").strip().lower()
    if text in ("", "status", "show"):
        return {"op": "status", "modes": frozenset()}
    if text in ("off", "clear", "none", "baseline"):
        return {"op": "clear", "modes": frozenset()}
    if text == "tick":
        return {"op": "tick", "modes": frozenset()}
    if text.startswith("+"):
        modes = normalize_modes(text[1:])
        if modes:
            return {"op": "add", "modes": modes}
        return {"op": "usage", "modes": frozenset()}
    if text.startswith("-"):
        modes = normalize_modes(text[1:])
        if modes:
            return {"op": "remove", "modes": modes}
        return {"op": "usage", "modes": frozenset()}
    modes = normalize_modes(text)
    if modes and _covers(text, modes):
        return {"op": "set", "modes": modes}
    return {"op": "usage", "modes": frozenset()}


def _covers(text: str, modes: frozenset[str]) -> bool:
    """True when every token in ``text`` is a mode name / separator."""
    tokens = [t for t in re.split(r"[\s,;+&]+", text.strip()) if t]
    return bool(tokens) and all(t in MODES for t in tokens)


_USAGE = (
    "usage: /agent adaptive|autonomous|planning — set this chat's modes\n"
    "  /agent adaptive+planning — combine modes (a set, not a switch)\n"
    "  /agent +autonomous · /agent -planning — add / remove one mode\n"
    "  /agent status — what this chat runs · /agent off — baseline\n"
    "  /agent tick — run one autonomous cycle now"
)


# ── per-chat store ───────────────────────────────────────────────────────

def _settings_home(settings: Any = None) -> Path:
    """The settings data dir (``NM_HOME`` / ``home``), never the cwd.

    Same resolution the rest of the app uses for persistent state
    (``Settings.home_path``); ``~/.nomorals`` when settings cannot load.
    """
    try:
        if settings is not None:
            return Path(settings.home_path)
        from ..core.config import get_settings

        return Path(get_settings().home_path)
    except Exception:  # noqa: BLE001 - settings failure never breaks the store
        return Path.home() / ".nomorals"


def _default_store_path(settings: Any = None) -> Path:
    """Default store path, resolved against the settings data dir.

    ``NM_AGENT_MODES_STORE`` wins when set: absolute as-is, relative
    resolved against the settings home (like every other relative
    config path).  Otherwise ``<home>/data/agent-modes.json`` — the
    same file from every working directory, so chat and CLI share one
    store.
    """
    override = os.environ.get("NM_AGENT_MODES_STORE", "")
    if override:
        p = Path(os.path.expanduser(override))
        if p.is_absolute():
            return p
        return (_settings_home(settings) / p).resolve()
    try:
        if settings is not None:
            return settings.resolve("data/agent-modes.json")
        from ..core.config import get_settings

        return get_settings().resolve("data/agent-modes.json")
    except Exception:  # noqa: BLE001 - settings failure never breaks the store
        return Path.home() / ".nomorals" / "data" / "agent-modes.json"


class ModeStore:
    """Per-chat mode defaults + adaptive learning records, persisted as JSON.

    File shape: ``{"chats": {chat_key: [modes]}, "learning": {...},
    "pending": {proposal_id: held-record}}`` — the ``pending`` section
    is the durable half of a held initiative (see
    :meth:`AutonomousEngine.restore_pending`): a restart rehydrates
    held work from it instead of orphaning it.  Thread-safe, atomic
    writes (tmp + replace).  A corrupt file starts fresh rather than
    taking chat down.
    """

    def __init__(self, path: str | Path | None = None, *,
                 settings: Any = None) -> None:
        self.path = (Path(path) if path is not None
                     else _default_store_path(settings))
        self._lock = threading.Lock()
        self._data: dict[str, Any] = {"chats": {}, "learning": {},
                                      "pending": {}}
        self._load()

    def _load(self) -> None:
        try:
            raw = self.path.read_text(encoding="utf-8")
        except OSError:
            return
        try:
            data = json.loads(raw)
        except ValueError:
            _log.warning("agent-modes store is not valid JSON — starting fresh")
            return
        if isinstance(data, dict):
            if isinstance(data.get("chats"), dict):
                self._data["chats"] = data["chats"]
            if isinstance(data.get("learning"), dict):
                self._data["learning"] = data["learning"]
            if isinstance(data.get("pending"), dict):
                self._data["pending"] = data["pending"]

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._data, ensure_ascii=False),
                           encoding="utf-8")
            tmp.replace(self.path)
        except OSError as exc:  # noqa: BLE001 — persistence is best-effort
            _log.warning("could not persist agent-modes store: %s", exc)

    # ── mode sets ──

    def get(self, chat_key: str) -> frozenset[str]:
        with self._lock:
            raw = self._data["chats"].get(chat_key or "", [])
        return normalize_modes(raw)

    def set(self, chat_key: str, modes: Any) -> frozenset[str]:
        wanted = normalize_modes(modes)
        with self._lock:
            self._data["chats"][chat_key or ""] = sorted(wanted)
            self._save()
        return wanted

    def add(self, chat_key: str, modes: Any) -> frozenset[str]:
        return self.set(chat_key, self.get(chat_key) | normalize_modes(modes))

    def remove(self, chat_key: str, modes: Any) -> frozenset[str]:
        return self.set(chat_key, self.get(chat_key) - normalize_modes(modes))

    def clear(self, chat_key: str) -> frozenset[str]:
        return self.set(chat_key, frozenset())

    def all_chats(self) -> dict[str, frozenset[str]]:
        with self._lock:
            return {k: normalize_modes(v)
                    for k, v in self._data["chats"].items()}

    # ── learning records ──

    def learning(self) -> dict[str, Any]:
        with self._lock:
            return json.loads(json.dumps(self._data["learning"]))

    def save_learning(self, learning: dict[str, Any]) -> None:
        with self._lock:
            self._data["learning"] = learning
            self._save()

    # ── held initiatives (durable half of the approval queue) ───────────

    def pending_records(self) -> list[dict[str, Any]]:
        """Held initiatives persisted across restarts (deep copies)."""
        with self._lock:
            raw = self._data.get("pending", {})
            if not isinstance(raw, dict):
                return []
            return [json.loads(json.dumps(v)) for v in raw.values()
                    if isinstance(v, dict)]

    def save_pending(self, record: dict[str, Any]) -> None:
        """Persist one held initiative. Best-effort, never raises."""
        if not isinstance(record, dict) or not record.get("id"):
            return
        try:
            clean = json.loads(json.dumps(record))
        except (TypeError, ValueError):
            _log.warning("held record for %s is not JSON-safe — not persisted",
                         record.get("id"))
            return
        with self._lock:
            pending = self._data.setdefault("pending", {})
            if not isinstance(pending, dict):
                pending = self._data["pending"] = {}
            pending[str(record["id"])] = clean
            self._save()

    def drop_pending(self, proposal_id: str) -> None:
        """Forget one persisted held initiative (it was decided)."""
        with self._lock:
            pending = self._data.get("pending", {})
            if isinstance(pending, dict) and str(proposal_id) in pending:
                del pending[str(proposal_id)]
                self._save()


# ── adaptive: outcome → knowledge → adjusted behaviour ───────────────────

class AdaptiveLearner:
    """Learns from outcomes.  Nothing here is a fixed default.

    ``record_outcome(context, strategy, ok)`` feeds real results in;
    ``success_rate`` / ``weights`` / ``choose`` read them back out.
    Rates are Laplace-smoothed against the strategy's *global* rate
    across contexts (prior strength 2), so a strategy that fails
    everywhere is avoided even in a brand-new context — and a fresh
    learner with no evidence has no preference at all (equal weights).
    """

    _PRIOR_STRENGTH = 2.0

    def __init__(self, store: ModeStore | None = None) -> None:
        self._store = store
        self._records: dict[str, dict[str, dict[str, int]]] = {}
        if store is not None:
            try:
                self._records = store.learning() or {}
            except Exception:  # noqa: BLE001 - a bad store never breaks learning
                self._records = {}

    def _persist(self) -> None:
        if self._store is not None:
            self._store.save_learning(self._records)

    def record_outcome(self, context_key: str, strategy: str, ok: bool,
                       *, weight: int = 1) -> None:
        """One real result: ``ok`` True = the strategy worked."""
        ctx = self._records.setdefault(context_key or "default", {})
        rec = ctx.setdefault(strategy, {"ok": 0, "fail": 0})
        rec["ok" if ok else "fail"] += max(1, int(weight))
        self._persist()

    def _counts(self, context_key: str, strategy: str) -> tuple[int, int]:
        rec = self._records.get(context_key or "default", {}).get(strategy, {})
        return int(rec.get("ok", 0)), int(rec.get("fail", 0))

    def _global_rate(self, strategy: str) -> float:
        ok = fail = 0
        for ctx in self._records.values():
            rec = ctx.get(strategy, {})
            ok += int(rec.get("ok", 0))
            fail += int(rec.get("fail", 0))
        if ok + fail == 0:
            return 0.5
        return ok / (ok + fail)

    def success_rate(self, strategy: str, context_key: str = "default") -> float:
        """Learned success rate for ``strategy`` in ``context_key``."""
        ok, fail = self._counts(context_key, strategy)
        prior = self._global_rate(strategy)
        prior_ok = self._PRIOR_STRENGTH * prior
        return (ok + prior_ok) / (ok + fail + self._PRIOR_STRENGTH)

    def weights(self, strategies: list[str],
                context_key: str = "default") -> dict[str, float]:
        """Rotation weights from real results — normalised, sum to 1."""
        rates = {s: self.success_rate(s, context_key) for s in strategies}
        total = sum(rates.values()) or 1.0
        return {s: r / total for s, r in rates.items()}

    def choose(self, strategies: list[str],
               context_key: str = "default") -> list[tuple[str, float]]:
        """Strategies ranked best-first by learned rate (stable on ties)."""
        ranked = [(s, self.success_rate(s, context_key)) for s in strategies]
        ranked.sort(key=lambda kv: -kv[1])
        return ranked

    def learned_summary(self) -> dict[str, Any]:
        total_ok = total_fail = 0
        per: dict[str, dict[str, int]] = {}
        for ctx in self._records.values():
            for strat, rec in ctx.items():
                ok, fail = int(rec.get("ok", 0)), int(rec.get("fail", 0))
                total_ok += ok
                total_fail += fail
                slot = per.setdefault(strat, {"ok": 0, "fail": 0})
                slot["ok"] += ok
                slot["fail"] += fail
        return {"outcomes": total_ok + total_fail, "ok": total_ok,
                "fail": total_fail, "strategies": per}

    @staticmethod
    def style_hints(profile: dict[str, Any]) -> dict[str, Any]:
        """Style hints derived from a per-chat profile (chat_profile shape).

        Only reads fields that are present — an empty profile yields no
        hints, never invented ones.
        """
        hints: dict[str, Any] = {}
        if not profile:
            return hints
        vibe = profile.get("vibe_label") or ""
        if vibe:
            hints["vibe"] = vibe
        activity = profile.get("activity_label") or ""
        if activity:
            hints["pace"] = activity
        topics = profile.get("topics") or []
        if topics:
            hints["topics"] = list(topics)[:5]
        purpose = profile.get("purpose") or ""
        if purpose:
            hints["purpose"] = purpose
        return hints


# ── autonomous: initiative lifecycle + rotation + proactive triggers ─────

@dataclass
class Initiative:
    """One self-initiated unit of work and where it is in its lifecycle."""

    id: str
    label: str
    source: str
    priority: float = 0.5
    # proposed → running → verified → done|failed.  "proposed" also
    # covers an initiative HELD for owner approval (its action has not
    # run yet); "denied" is the terminal state for a held initiative
    # the owner rejected.
    status: str = "proposed"
    created_at: float = field(default_factory=time.time)
    result: Any = None
    error: str = ""
    verified: bool = False
    #: ``proactive_log`` id when this initiative was filed for approval
    #: ("" when it was never held).
    proposal_id: str = ""
    #: Background-job handle when the action parked instead of running
    #: inline. Harvested (and verified) on a later tick.
    job_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "label": self.label, "source": self.source,
                "priority": self.priority, "status": self.status,
                "result": str(self.result)[:400] if self.result is not None
                else None,
                "error": self.error, "verified": self.verified,
                "proposal_id": self.proposal_id, "job_id": self.job_id}


#: Sentinel for a value that cannot live in JSON (a closure, a live
#: object): :func:`_json_safe` drops the leaf instead of stringifying it.
_DROP = object()


def _json_safe(value: Any) -> Any:
    """Recursively keep only JSON-safe leaves; drop the rest.

    Used to persist held initiatives: closures and live objects cannot
    live in the store file, so they are dropped — the action is rebuilt
    from the persisted ``payload`` on restore (see :func:`_rebuild_action`).
    """
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in value.items():
            safe = _json_safe(item)
            if safe is not _DROP:
                out[str(key)] = safe
        return out
    if isinstance(value, (list, tuple)):
        return [safe for safe in (_json_safe(v) for v in value)
                if safe is not _DROP]
    return _DROP


def _held_record(init: Initiative, spec: dict[str, Any],
                 ctx: dict[str, Any]) -> dict[str, Any]:
    """The durable half of a held initiative (JSON-safe throughout)."""
    return {"id": init.id, "label": init.label, "source": init.source,
            "priority": init.priority, "created_at": init.created_at,
            "spec": _json_safe(spec), "ctx": _json_safe(ctx)}


def _rebuild_action(spec: dict[str, Any]) -> Any | None:
    """Rebuild a held initiative's action from persisted data.

    A spec that carries a JSON-safe ``payload`` (the proactive bridge
    puts the suggestion payload there) gets an action that returns it;
    anything else has no rebuildable action and stays orphaned — its
    approval keeps failing honestly, its denial still clears it.
    """
    payload = spec.get("payload")
    if isinstance(payload, dict):
        return lambda c, p=dict(payload): dict(p)
    return None


class AutonomousEngine:
    """Self-initiation: sees what needs doing, does it, verifies, follows up.

    Sources are callables ``fn(ctx) -> initiative-dict | list | None``.
    An initiative dict carries ``label`` + ``action`` (``action(ctx)`` does
    the work) and optionally ``verify(result)``.  Sources that return
    None propose nothing this tick.  ``tick(ctx)`` needs no prompt — it
    is the "shows up and works" entry point.

    Approval: when an initiative needs approval — the spec declares
    ``requires_approval=True``, or the engine-level ``requires_approval``
    callable says so — its action does NOT run on tick.  The initiative
    is filed into the proposals queue via ``proposal_sink`` and held as
    ``proposed``; ``approve_proposal`` runs the action,
    ``deny_proposal`` discards it.  When approval is not required the
    initiative executes immediately, per the existing policy.  When
    approval is required but no sink is configured, the initiative
    fails closed: it is never executed past a missing gate.  A held
    initiative is ALSO persisted (its JSON-safe spec + context) into the
    store's ``pending`` section, so a restart rehydrates it instead of
    orphaning it — see :meth:`restore_pending`.

    Rotation: sources run in learned-weight order (see
    :class:`AdaptiveLearner`) — a source whose initiatives keep failing
    sinks below sources that deliver, so the rotation itself adapts.
    """

    def __init__(self, learner: AdaptiveLearner | None = None, *,
                 proposal_sink: Callable[[Initiative, dict[str, Any],
                                          dict[str, Any]], Any] | None = None,
                 requires_approval: Callable[[dict[str, Any],
                                              dict[str, Any]], bool] | None = None,
                 park_after_s: float = 5.0,
                 pending_store: Any = None,
                 proactive_engine: Any = None,
                 ) -> None:
        self.learner = learner or AdaptiveLearner()
        self.proposal_sink = proposal_sink
        self.requires_approval = requires_approval
        #: Durable half of a held initiative (a :class:`ModeStore`, or
        #: None for a purely in-memory engine): holds persist the
        #: JSON-safe record here so a restart can rehydrate them.
        self.pending_store = pending_store
        #: The proactive engine whose suggestions this engine approves
        #: or denies (None = no learning feedback). Set by the caller
        #: that builds both — the runtime boot and
        #: :func:`with_production_sources` — so approval decisions
        #: feed back into the suggestion patterns.
        self.proactive_engine = proactive_engine
        #: Grace period before a slow action parks as a background job.
        #: Fast actions complete inline (unchanged behavior); slower ones
        #: keep running with heartbeats while the tick moves on. A latency
        #: optimization, not a timeout — nothing is abandoned here.
        self.park_after_s = max(0.0, float(park_after_s))
        #: Background jobs for initiative actions — shared process-wide so
        #: parked initiatives stay visible for debugging.
        self._jobs = shared_registry()
        self._sources: list[dict[str, Any]] = []
        self._history: list[Initiative] = []
        self._ticks = 0
        #: proposal id → (initiative, spec, ctx, executor) for held work.
        #: The live half lives here; the durable half lives in the
        #: pending store (see :meth:`restore_pending`) — a restart
        #: rehydrates what can be rebuilt from persisted data, and what
        #: cannot be rebuilt stays orphaned honestly (approve fails,
        #: deny clears) instead of running something unrecorded.
        self._pending: dict[str, tuple[Initiative, dict[str, Any],
                                        dict[str, Any], Any]] = {}

    def add_source(self, name: str, fn: Callable[[dict[str, Any]], Any],
                   *, priority: float = 0.5) -> None:
        """Register an initiative source (a proactive trigger)."""
        self._sources = [s for s in self._sources if s["name"] != name]
        self._sources.append({"name": name, "fn": fn, "priority": float(priority)})

    def remove_source(self, name: str) -> None:
        self._sources = [s for s in self._sources if s["name"] != name]

    def source_names(self) -> list[str]:
        return [s["name"] for s in self._sources]

    def rotation_order(self, sources: list[str],
                       context_key: str = "autonomous") -> list[str]:
        """Sources ordered by learned weight (winners first)."""
        weights = self.learner.weights(list(sources), context_key)
        reg = {s["name"]: i for i, s in enumerate(self._sources)}
        return sorted(sources,
                      key=lambda s: (-weights.get(s, 0.0), reg.get(s, 1 << 30)))

    def pending(self) -> list[Initiative]:
        return [i for i in self._history
                if i.status in ("proposed", "running")]

    def pending_proposals(self) -> list[Initiative]:
        """Initiatives held for owner approval (action not yet run)."""
        return [init for init, _s, _c, _e in self._pending.values()
                if init.status == "proposed"]

    def _drop_pending_record(self, proposal_id: str) -> None:
        """Best-effort: forget a persisted held record (it was decided).

        Persistence never breaks a decision — a store failure here is
        a warning, and the record is simply re-offered after a restart.
        """
        store = self.pending_store
        if store is None:
            return
        try:
            store.drop_pending(str(proposal_id))
        except Exception:  # noqa: BLE001 - persistence never breaks a decision
            _log.warning("could not drop held record %s", proposal_id)

    def restore_pending(self, records: list[dict[str, Any]] | None) -> None:
        """Rehydrate held initiatives persisted by an earlier process.

        Only records whose action rebuilds from persisted data come back
        (the proactive bridge's ``payload``); anything else stays filed
        in the proposals queue and must be denied to clear — approving
        it keeps failing honestly.  Idempotent: ids already pending
        are left alone.
        """
        for record in records or []:
            if not isinstance(record, dict):
                continue
            pid = str(record.get("id", "") or "")
            if not pid or pid in self._pending:
                continue
            spec = record.get("spec")
            if not isinstance(spec, dict):
                continue
            action = _rebuild_action(spec)
            if action is None:
                continue
            try:
                priority = float(record.get("priority", 0.5))
            except (TypeError, ValueError):
                priority = 0.5
            try:
                created_at = float(record.get("created_at", 0.0) or 0.0)
            except (TypeError, ValueError):
                created_at = 0.0
            ctx = record.get("ctx")
            if not isinstance(ctx, dict):
                ctx = {}
            spec = dict(spec)
            spec["action"] = action
            init = Initiative(id=pid, label=str(record.get("label", pid)),
                              source=str(record.get("source", "")),
                              priority=priority, status="proposed",
                              created_at=created_at, proposal_id=pid)
            self._pending[pid] = (init, spec, ctx, None)
            if init not in self._history:
                self._history.append(init)

    def _record_proactive_outcome(self, init: Initiative,
                                  spec: dict[str, Any] | None, *,
                                  accepted: bool) -> None:
        """Feed an approval decision back into the proactive engine.

        Approving a proactive initiative records its action (the
        pattern gains an occurrence, so it surfaces sooner); denying
        it records a negative signal (the action stops being
        suggested). Learning is a side effect, never a gate: any
        failure here is a warning and the decision itself stands.
        """
        engine = getattr(self, "proactive_engine", None)
        if engine is None or getattr(init, "source", "") != "proactive":
            return
        try:
            payload = spec.get("payload") if isinstance(spec, dict) else None
            if not isinstance(payload, dict):
                return
            action = str(payload.get("action") or "")
            if not action:
                return
            user_id = str(payload.get("user_id") or "owner")
            if accepted:
                engine.record_accepted(user_id, action)
            else:
                engine.record_rejected(user_id, action)
        except Exception as exc:  # noqa: BLE001 - learning never breaks a decision
            _log.warning("proactive learning failed: %s", exc)

    def approve_proposal(self, proposal_id: str) -> Initiative:
        """Owner approved a held initiative — run its action now.

        Raises :class:`KeyError` when nothing is pending under that id
        (unknown, already decided, or orphaned by a restart).
        """
        try:
            init, spec, ctx, executor = self._pending.pop(str(proposal_id))
        except KeyError:
            raise KeyError(
                f"no pending initiative for proposal {proposal_id!r}") from None
        if init.status != "proposed":
            raise KeyError(
                f"no pending initiative for proposal {proposal_id!r}")
        init = self._execute(init, spec, ctx, executor)
        self._record_proactive_outcome(init, spec, accepted=True)
        if init.status == "done":
            # Decided and ran: the persisted record goes away.  A failed
            # run keeps its record, so a restart can offer the retry.
            self._drop_pending_record(proposal_id)
        return init

    def deny_proposal(self, proposal_id: str) -> Initiative:
        """Owner denied a held initiative — discard it, never run it.

        Also clears a record orphaned by a restart: the persisted
        record is dropped and a denied initiative is returned from it,
        so the denial clears the proposal everywhere instead of
        erroring.  Raises :class:`KeyError` only for an id the system
        knows nothing about (neither pending nor persisted).
        """
        pid = str(proposal_id)
        pending_spec: dict[str, Any] | None = None
        try:
            init, _spec, _ctx, _executor = self._pending.pop(pid)
            pending_spec = _spec
        except KeyError:
            init = None
        record = None
        store = self.pending_store
        if store is not None:
            try:
                for rec in store.pending_records():
                    if isinstance(rec, dict) and str(rec.get("id", "")) == pid:
                        record = rec
                        break
            except Exception:  # noqa: BLE001 - a broken store never blocks a denial
                record = None
        self._drop_pending_record(pid)
        if init is None:
            if record is None:
                raise KeyError(
                    f"no pending initiative for proposal {proposal_id!r}"
                    ) from None
            try:
                priority = float(record.get("priority", 0.5))
            except (TypeError, ValueError):
                priority = 0.5
            init = Initiative(
                id=pid, label=str(record.get("label", pid)),
                source=str(record.get("source", "")), priority=priority,
                status="denied", error="denied by owner", proposal_id=pid)
        init.status = "denied"
        init.error = "denied by owner"
        self.learner.record_outcome("autonomous", init.source, False)
        spec = pending_spec
        if spec is None and isinstance(record, dict):
            rec_spec = record.get("spec")
            if isinstance(rec_spec, dict):
                spec = rec_spec
        self._record_proactive_outcome(init, spec, accepted=False)
        return init

    def history(self, *, limit: int = 50) -> list[Initiative]:
        return list(self._history[-limit:])

    def tick(self, ctx: dict[str, Any] | None = None, *,
             executor: Callable[[dict[str, Any], dict[str, Any]], Any] | None = None
             ) -> list[Initiative]:
        """One self-initiated cycle.  No prompt, no user message needed."""
        ctx = dict(ctx or {})
        self._ticks += 1
        # First: harvest parked initiatives whose background jobs finished
        # since the last tick — their results land here, exactly once.
        done: list[Initiative] = self._harvest()
        names = [s["name"] for s in self._sources]
        ordered = self.rotation_order(names, "autonomous")
        by_name = {s["name"]: s for s in self._sources}
        for name in ordered:
            source = by_name[name]
            try:
                raw = source["fn"](ctx)
            except Exception as exc:  # noqa: BLE001 - one bad source never kills the tick
                _log.warning("autonomous source %s raised: %s", name, exc)
                failed = Initiative(id=new_id("init"), label=name,
                                    source=name, priority=source["priority"],
                                    status="failed", error=str(exc)[:300])
                self._history.append(failed)
                done.append(failed)
                self.learner.record_outcome("autonomous", name, False)
                continue
            if raw is None:
                continue
            specs = raw if isinstance(raw, list) else [raw]
            for spec in specs:
                done.append(self._run_one(name, source["priority"], spec,
                                          ctx, executor))
        return done

    def _needs_approval(self, spec: dict[str, Any],
                        ctx: dict[str, Any]) -> bool:
        """True when this initiative must wait for owner approval.

        Precedence: an explicit ``requires_approval`` bool on the spec
        wins; otherwise the engine-level callable decides; default is
        no approval (immediate execution, as before).
        """
        declared = spec.get("requires_approval")
        if isinstance(declared, bool):
            return declared
        if self.requires_approval is not None:
            try:
                return bool(self.requires_approval(spec, ctx))
            except Exception:  # noqa: BLE001 - a broken policy fails closed
                _log.warning("requires_approval check failed — holding")
                return True
        return False

    def _run_one(self, source: str, priority: float, spec: dict[str, Any],
                 ctx: dict[str, Any], executor: Any) -> Initiative:
        init = Initiative(id=new_id("init"),
                          label=str(spec.get("label", source)),
                          source=source, priority=priority,
                          status="proposed")
        self._history.append(init)
        if self._needs_approval(spec, ctx):
            return self._hold_for_approval(init, spec, ctx, executor)
        return self._execute(init, spec, ctx, executor)

    def _hold_for_approval(self, init: Initiative, spec: dict[str, Any],
                           ctx: dict[str, Any], executor: Any) -> Initiative:
        """File the initiative into the proposals queue and hold it.

        The action has NOT run.  Fail closed: a missing sink or a sink
        that cannot file means the initiative fails, never executes.
        """
        if self.proposal_sink is None:
            init.status = "failed"
            init.error = ("initiative requires approval but no proposal "
                          "sink is configured")
            self.learner.record_outcome("autonomous", init.source, False)
            return init
        try:
            proposal_id = self.proposal_sink(init, spec, ctx)
        except Exception as exc:  # noqa: BLE001 - filing failure is data
            init.status = "failed"
            init.error = f"proposal sink failed: {exc}"[:300]
            self.learner.record_outcome("autonomous", init.source, False)
            return init
        if not proposal_id:
            init.status = "failed"
            init.error = "proposal sink did not file the initiative"
            self.learner.record_outcome("autonomous", init.source, False)
            return init
        init.proposal_id = str(proposal_id)
        init.status = "proposed"
        self._pending[init.proposal_id] = (init, spec, ctx, executor)
        # Durable half: the hold survives a restart (the store record
        # is what a fresh engine rehydrates from).  Persistence is
        # best-effort — a store failure never breaks the hold itself.
        if self.pending_store is not None:
            try:
                self.pending_store.save_pending(
                    _held_record(init, spec, ctx))
            except Exception:  # noqa: BLE001 - persistence never breaks a hold
                _log.warning("could not persist held initiative %s", init.id)
        return init

    def _run_action(self, spec: dict[str, Any], ctx: dict[str, Any],
                    executor: Any) -> Any:
        """Run one initiative's action synchronously. Exceptions propagate."""
        if executor is not None:
            return executor(spec, ctx)
        action = spec.get("action")
        if action is None:
            raise ValueError(
                f"initiative {spec.get('label', '?')!r} has no action")
        return action(ctx)

    def _execute(self, init: Initiative, spec: dict[str, Any],
                 ctx: dict[str, Any], executor: Any) -> Initiative:
        """Run one initiative's action now (immediate or approved path).

        Background-job execution (no blunt timeout): the action runs with
        heartbeats; a slow action parks — the initiative stays "running"
        with its job id and the tick moves on to other sources. Fast
        actions complete inline (unchanged behavior). Parked initiatives
        are harvested and verified by :meth:`_harvest` on a later tick.
        """
        init.status = "running"
        job = self._jobs.submit(
            lambda: self._run_action(spec, ctx, executor),
            tool=f"autonomous:{init.source}", args={"label": init.label},
            labels={"owner": "autonomous"})
        init.job_id = job.id
        finished = self._jobs.collect(job.id, timeout=self.park_after_s)
        if finished is not None and finished.done():
            return self._complete_initiative(init, spec, finished)
        return init  # parked — harvested on a later tick

    def _complete_initiative(self, init: Initiative, spec: dict[str, Any],
                             job) -> Initiative:
        """Verify a finished job and close the initiative honestly."""
        status = job.status
        if status == "failed":
            init.status = "failed"
            init.error = str(job.error)[:300]
            self.learner.record_outcome("autonomous", init.source, False)
            return init
        if status == "presumed-dead":
            # The dead-man's switch fired: honest UNKNOWN, never claimed
            # done. A late result is still recorded on the job itself.
            init.status = "failed"
            init.error = str(job.error)[:300]
            self.learner.record_outcome("autonomous", init.source, False)
            return init
        result = job.result
        init.result = result
        init.status = "verified"
        verify = spec.get("verify")
        try:
            if verify is not None:
                ok = bool(verify(result))
            elif isinstance(result, PlanResult):
                ok = bool(result.success)
            else:
                ok = True
        except Exception as exc:  # noqa: BLE001 - a broken verifier fails the initiative
            ok = False
            init.error = f"verify failed: {exc}"[:300]
        init.verified = ok
        init.status = "done" if ok else "failed"
        if not ok and not init.error:
            init.error = "verification failed"
        self.learner.record_outcome("autonomous", init.source, ok)
        return init

    def _harvest(self) -> list[Initiative]:
        """Collect parked initiatives whose jobs finished since last tick.

        Each job is harvested exactly once (collect_ready marks collected).
        Initiatives whose jobs are still running stay parked — visible via
        their job id, never silently dropped.
        """
        done: list[Initiative] = []
        by_job = {i.job_id: i for i in self._history
                  if i.job_id and i.status == "running"}
        for _pid, (init, _spec, _ctx, _exec) in self._pending.items():
            if init.job_id and init.status == "running":
                by_job[init.job_id] = init
        for job in self._jobs.collect_ready(labels={"owner": "autonomous"}):
            init = by_job.get(job.id)
            if init is None:
                continue
            spec = self._spec_for_harvest(init)
            done.append(self._complete_initiative(init, spec, job))
        return done

    def _spec_for_harvest(self, init: Initiative) -> dict[str, Any]:
        """Best-effort spec recovery for a harvested initiative.

        The verifier lives on the spec; for history initiatives the spec
        is not retained, so verification falls back to the PlanResult /
        truthy convention inside ``_complete_initiative``.
        """
        for _pid, (p_init, spec, _ctx, _exec) in self._pending.items():
            if p_init is init:
                return spec
        return {}


def proactive_source(proactive: Any, user_id: str, *,
                     min_confidence: float = 0.5,
                     limit: int = 5) -> Callable[[dict[str, Any]], Any]:
    """Bridge the existing ``ProactiveEngine`` into an autonomous source.

    Each suggestion becomes an initiative whose action returns the
    suggestion payload (delivery stays with the caller's proposal flow).
    Suggestions ALWAYS need approval: the spec carries
    ``requires_approval=True``, so under an approval policy the
    initiative is filed into the proposals queue instead of executing
    — a suggestion must never run past the owner unapproved.
    The engine is async, so the bridge runs it to completion — callers
    that already run an event loop should wrap it themselves.
    """
    def _source(ctx: dict[str, Any]) -> list[dict[str, Any]]:
        try:
            coro = proactive.get_suggestions(
                user_id, limit=limit, min_confidence=min_confidence,
                context=dict(ctx))
            suggestions = asyncio.run(coro)
        except RuntimeError:
            # already inside a running loop — cannot block; skip this tick
            return []
        except Exception as exc:  # noqa: BLE001 - suggestions never break a tick
            _log.warning("proactive source failed: %s", exc)
            return []
        out = []
        for s in suggestions or []:
            payload = {"title": getattr(s, "title", str(s)),
                       "confidence": getattr(s, "confidence", 0.0),
                       # The action name rides the payload: the closure
                       # is the live action, but only the JSON-safe
                       # payload survives a restart — and the approval
                       # path learns from it, so it must name the
                       # action, not just the display text.
                       "action": getattr(s, "action", ""),
                       "user_id": user_id}
            # The ``payload`` is the data twin of the ``action`` closure:
            # a held initiative persists its JSON-safe spec, and a fresh
            # engine rebuilds the action from the payload after a restart
            # (see :func:`_rebuild_action`).  The closure stays as the
            # live action — the payload never replaces it in-process.
            out.append({"label": f"proactive: {payload['title']}",
                        "proposal": payload["title"],
                        "requires_approval": True,
                        "payload": dict(payload),
                        "action": (lambda p: (lambda c: p))(payload)})
        return out

    return _source


def file_initiative_proposal(db: Any, initiative: Initiative,
                             spec: dict[str, Any], ctx: dict[str, Any],
                             *, on_error: Any = None) -> str:
    """File a held initiative into the proposals queue (``proactive_log``).

    ``kind="initiative"`` so ``/proposals`` lists it and approve/deny
    route it to the modes engine instead of the message-send path —
    approving an initiative RUNS its action; sending the proposal text
    as a chat message would be wrong for an action.  Returns the
    proposal id (= the initiative id, so routing is a direct lookup).
    The one filing seam for every engine: the runtime, the CLI and the
    scheduler fallback all file through here, so a held initiative
    lands in the same queue whichever process held it.  ``on_error``
    (if given) is called with a parse failure — the runtime passes its
    failure ledger; without one the failure is a warning and the row
    still files under ``local``.
    """
    chat_key = (ctx or {}).get("chat_key", "")
    platform, chat_id = "local", ""
    try:
        # Same shape as ChatRef.parse ("platform:chat_id").
        platform, _, chat_id = str(chat_key).partition(":")
        if not platform or not chat_id:
            raise ValueError(f"bad chat key: {chat_key!r}")
    except Exception as exc:  # noqa: BLE001 - an unparsable key never blocks filing
        if on_error is not None:
            on_error(exc)
        else:
            _log.warning("initiative proposal chat key unparsable: %s", exc)
        platform, chat_id = "local", ""
    content = str(spec.get("proposal")
                  or f"autonomous initiative: {initiative.label}")
    reason = f"autonomous initiative from {initiative.source}"
    db.execute(
        "INSERT INTO proactive_log (id, kind, platform, chat_id, "
        "content, status, reason, decided_at, acted_at) "
        "VALUES (?, 'initiative', ?, ?, ?, 'pending', ?, ?, NULL)",
        (initiative.id, platform, chat_id, content, reason, time.time()))
    return initiative.id


def _home_from_settings(settings: Any) -> Any:
    """Best-effort Devon home from a settings object (or None).

    Mirrors the runtime boot's resolution (``home_path`` first, then
    the raw ``home`` string): the durable stores live under the home,
    not under ``workspace_dir`` (which is ``<home>/workspace`` — a
    home built from it would strand a second patterns file next to
    the boot's). Never raises — a missing home just means
    memory-only learning.
    """
    try:
        return (getattr(settings, "home_path", None)
                or getattr(settings, "home", None))
    except Exception:  # noqa: BLE001 - home resolution never breaks a tick
        return None


def with_production_sources(modes: AgentModes, *,
                            proposal_sink: Any = None,
                            home: Any = None) -> AgentModes:
    """Attach the production autonomous sources to an engine built
    outside the runtime (the ``nm agent tick`` CLI, the scheduler
    tick-tool fallback).

    A bare ``AgentModes()`` has no sources and no sink, so a tick from
    it proposes nothing and a held initiative fails closed — the CLI
    and the fallback ticked a fresh sourceless engine.  This wires the
    same shape the runtime boot builds: the proactive bridge over the
    ``ProactiveEngine`` suggestion generators, plus a proposal sink
    when one is given (a sink-less engine still ticks, but anything
    needing approval fails closed).  Idempotent by source name.

    ``home`` is the Devon home the proactive engine learns durably
    under (``<home>/data/proactive_patterns.json``, the same store
    the runtime boot uses); None keeps the old memory-only engine.
    """
    if (proposal_sink is not None
            and modes.autonomous.proposal_sink is None):
        modes.autonomous.proposal_sink = proposal_sink
    if "proactive" not in modes.autonomous.source_names():
        from .proactive import ProactiveEngine

        # One engine, retained on the modes engine: the bridge reads
        # its suggestions and the approval path feeds decisions back
        # into it. With a home the engine loads/saves the same
        # durable patterns store the runtime boot uses, so a CLI tick
        # or a scheduler-fallback tick learns durably; without one
        # it stays memory-only, exactly as before. (The no-arg call
        # is kept for the home=None case: it is the same engine the
        # real constructor builds for home=None.)
        engine = (ProactiveEngine(home=home) if home is not None
                  else ProactiveEngine())
        modes.autonomous.add_source(
            "proactive", proactive_source(engine, "owner"))
        modes.autonomous.proactive_engine = engine
    return modes


# ── planning: plan first, verify each step, replan on failure ────────────

async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


def _step_spec_key(step: PlanStep) -> tuple:
    """Fingerprint of the work a step IS (not just its id).

    Two plan versions can reuse the same positional ``step_id`` for
    different work. The replan skip must compare what the step does,
    not the id string.
    """
    try:
        params = json.dumps(getattr(step, "parameters", None) or {},
                            sort_keys=True, default=str)
    except Exception:  # noqa: BLE001 - fingerprinting never breaks a run
        params = repr(getattr(step, "parameters", None))
    return (getattr(step, "action", ""), getattr(step, "name", ""), params)


class PlanningRunner:
    """Plan producer + canonical TaskGraph execution (wave 17).

    Decomposes into the ONE plan verdict; execution is redirected
    to the missions substrate (``execute_verdict`` on the core
    TaskGraph): independent steps parallel, dependents gated,
    owner lane available, true-label failures, learning on success
    and failure. The heartbeat-job step phases below are preserved
    capability (no per-step timeout, presumed-dead honesty,
    idempotency scopes), now driven by the shared executor.

    ``decompose(goal, evidence)`` produces step specs (``name``,
    ``description``, ``action``, ``parameters``, ``depends_on``);
    ``execute_step(step, ctx)`` does one step; ``verify_step(step, result)``
    checks it.  The plan is handed to ``on_plan`` BEFORE anything runs;
    a failed verification replans with the failure as evidence
    (``max_replans`` caps it).  An invalid plan (unknown dep, cycle,
    unknown action) raises :class:`ValueError` and NOTHING executes.

    Heartbeat + background jobs: every step (execute AND verify) runs
    as a background job with heartbeats — there is NO per-step timeout.
    A slow step keeps running while the run waits cancel-aware; only
    the dead-man's switch (heartbeat silence) stops a step, marking it
    ``presumed-dead`` with an honest UNKNOWN outcome — never claimed
    done — and the run stops with ``cancelled=True`` (presumed-dead is
    terminal, NOT a replan trigger, because re-running blindly could
    duplicate side effects).  ``cancel`` (a ``threading.Event`` or a
    callable returning bool) is honoured before the run and between
    steps: the run stops cleanly, finished steps keep their results,
    later steps never run.
    """

    def __init__(self, planner: AgentPlanner | None = None) -> None:
        self.planner = planner or AgentPlanner()
        #: Background jobs for plan steps — shared process-wide so parked
        #: steps stay visible for debugging.
        self._jobs = shared_registry()

    @staticmethod
    def _cancel_requested(cancel: Any) -> bool:
        """True when the cancel signal (Event or callable) has fired."""
        if cancel is None:
            return False
        try:
            if hasattr(cancel, "is_set"):
                return bool(cancel.is_set())
            if callable(cancel):
                return bool(cancel())
        except Exception:  # noqa: BLE001 - a broken cancel signal reads as "stop"
            return True
        return False

    @staticmethod
    def _run_step_sync(fn: Callable[..., Any], step: PlanStep,
                       ctx: dict[str, Any]) -> Any:
        """Run a step function to completion (job worker thread).

        Sync or async: an async function gets a fresh event loop in the
        worker thread; a sync function runs inline.  Exceptions
        propagate — the job records them as ``failed``.
        """
        value = fn(step, ctx)
        if inspect.isawaitable(value):
            async def _await_it() -> Any:
                return await value
            return asyncio.run(_await_it())
        return value

    def _submit_step_job(self, fn: Callable[..., Any], step: PlanStep,
                         ctx: dict[str, Any], phase: str):
        """Run a step phase (execute/verify) as a background job.

        When the run carries an idempotency identity (``run()`` mints
        one per run), the step job is submitted under the step's
        idempotency scope — run id + phase + the pass-#15 step
        fingerprint — so a replanned identical step replays the tool
        effects it already landed instead of re-applying them, while
        different work (different fingerprint) gets a different scope
        and executes. The scope is set only for the submission: the job
        registry copies the context at submit time, so the worker runs
        under it and this thread's context is restored immediately.
        """
        run_id = str((ctx or {}).get("idempotency_run") or "")
        if not run_id:
            return self._jobs.submit(
                lambda: self._run_step_sync(fn, step, ctx),
                tool=f"plan:{step.name}:{phase}",
                args={"step_id": step.step_id},
                labels={"owner": "planning"})
        from ..core.idempotency_keys import (
            reset_idempotency_scope,
            set_idempotency_scope,
        )

        fingerprint = json.dumps(_step_spec_key(step), default=str)
        token = set_idempotency_scope(
            f"plan:{run_id}:{phase}:{fingerprint}")
        try:
            return self._jobs.submit(
                lambda: self._run_step_sync(fn, step, ctx),
                tool=f"plan:{step.name}:{phase}",
                args={"step_id": step.step_id},
                labels={"owner": "planning"})
        finally:
            reset_idempotency_scope(token)

    async def _collect_cancel_aware(self, job_id: str,
                                    cancel: Any):
        """Wait for a step job, honouring cancellation; never times out.

        Returns the job when done, or None when the run was cancelled.
        A finished job wins over a pending cancel (in-flight work is
        kept, mirroring the old between-steps cancel check). A cancelled
        wait leaves the job parked — it keeps running with heartbeats
        and stays visible in the registry.
        """
        while True:
            job = self._jobs.poll(job_id)
            if job is not None and job.done():
                return job
            if self._cancel_requested(cancel):
                return None
            # 10ms poll: a 100ms poll added up to 100ms of pure
            # latency to EVERY step phase (wave-17 timing proof).
            await asyncio.sleep(0.01)

    @staticmethod
    def _job_failure(job) -> str:
        """Honest failure text for a finished step job ("" when done)."""
        if job.status == "done":
            return ""
        if job.status == "failed":
            return str(job.error)[:300] or "step failed"
        # presumed-dead: the dead-man's switch fired — honest UNKNOWN.
        return str(job.error)[:300] or "outcome unknown"

    async def run_step_job(self, fn: Callable[..., Any], step: PlanStep,
                           ctx: dict[str, Any], *, phase: str,
                           cancel: Any = None):
        """Run one step phase as a background job with heartbeats.

        No timeout — the wait is cancel-aware only. Returns the finished
        job (inspect ``status``/``result``/``error``), or None when the
        run was cancelled while waiting; the job then stays parked in
        the registry, still running and visible.
        """
        job = self._submit_step_job(fn, step, ctx, phase)
        return await self._collect_cancel_aware(job.id, cancel)

    async def plan(self, goal: str, decompose: Callable[..., Any], *,
                   evidence: dict[str, Any] | None = None) -> Plan:
        specs = await _maybe_await(decompose(goal, evidence))
        steps: list[PlanStep] = []
        for i, spec in enumerate(specs or []):
            if not isinstance(spec, dict):
                raise ValueError(f"decompose returned a non-dict step: {spec!r}")
            steps.append(PlanStep(
                step_id=str(spec.get("step_id", f"step_{i + 1}")),
                name=str(spec.get("name", f"step {i + 1}")),
                description=str(spec.get("description", "")),
                action=str(spec.get("action", "wait")),
                parameters=dict(spec.get("parameters") or {}),
                depends_on=list(spec.get("depends_on") or []),
            ))
        plan = Plan(plan_id=new_id("plan"), goal=goal, steps=steps)
        problems = self.planner.validate_plan(plan)
        if problems:
            raise ValueError("invalid plan: " + "; ".join(problems))
        plan.verdict = self._verdict_for(plan)
        return plan

    @staticmethod
    def _verdict_for(plan: Plan, *, owner_override: Any = None):
        from ..planning.verdict import verdict_from_steps
        return verdict_from_steps(
            "planning-runner", plan.goal, plan.steps,
            plan_error=plan.plan_error, plan_id=plan.plan_id,
            owner_override=owner_override)

    async def produce_verdict(self, goal: str,
                              decompose: Callable[..., Any], *,
                              evidence: dict[str, Any] | None = None,
                              owner_override: dict[str, Any] | None = None):
        """Producer contract: goal -> ONE plan verdict.

        Same shape the orchestrator and planner subagent emit;
        missions execute it on the canonical TaskGraph.
        """
        plan = await self.plan(goal, decompose, evidence=evidence)
        verdict = self._verdict_for(plan, owner_override=owner_override)
        plan.verdict = verdict
        return verdict

    async def _run_step_phases(self, step: PlanStep, ctx: dict[str, Any],
                               execute_step: Callable[..., Any],
                               verify_step: Callable[..., Any] | None,
                               cancel: Any) -> tuple[bool, Any, str]:
        """Execute + verify one step as heartbeat jobs.

        Returns (ok, value_or_detail, failure_label). Preserved
        capability: no per-step timeout, cancel-aware wait,
        presumed-dead = honest UNKNOWN, idempotency-scoped jobs.
        """
        finished = await self.run_step_job(
            execute_step, step, ctx, phase="execute", cancel=cancel)
        if finished is None:
            return False, "run cancelled", "cancelled"
        failure = self._job_failure(finished)
        if finished.status == "presumed-dead":
            return False, failure, "presumed_dead"
        if failure:
            return False, failure, "step_failed"
        result = finished.result
        if verify_step is not None:
            vfinished = await self.run_step_job(
                verify_step, step, ctx, phase="verify", cancel=cancel)
            if vfinished is None:
                return False, "run cancelled", "cancelled"
            if vfinished.status == "presumed-dead":
                return (False, f"verify {self._job_failure(vfinished)}",
                        "presumed_dead")
            if vfinished.status == "failed":
                return (False, f"verify raised: {vfinished.error}"[:300],
                        "verification_failed")
            if not vfinished.result:
                return False, "verification failed", "verification_failed"
        return True, result, ""

    async def run(self, goal: str, *, decompose: Callable[..., Any],
                  execute_step: Callable[..., Any],
                  verify_step: Callable[..., Any] | None = None,
                  on_plan: Callable[[Plan], Any] | None = None,
                  max_replans: int = 2, account: str = "",
                  cancel: Any = None, owner: bool = False,
                  owner_override: dict[str, Any] | None = None,
                  max_parallel: int = 0) -> PlanResult:
        """Produce a verdict and execute it on the canonical graph.

        Independent steps run in parallel (ready-set scheduling);
        settlement is ordered per mission; ``owner=True`` puts the
        run on the reserved owner lane. Verify/replan, cancellation,
        presumed-dead and idempotency semantics are preserved from
        the historical runner — the private sequential loop is not.
        """
        from ..planning.verdict import execute_verdict
        started = time.monotonic()
        if self._cancel_requested(cancel):
            return PlanResult(
                plan_id=new_id("plan"), success=False, cancelled=True,
                steps_completed=0, steps_total=0, results={},
                errors=["run cancelled before start"],
                duration_seconds=time.monotonic() - started,
                summary="cancelled before start",
            )
        results: dict[str, Any] = {}
        errors: list[str] = []
        replans = 0
        halted = ""  # "presumed_dead" | "cancelled" — never a replan
        # Fingerprint of the work each completed step_id actually did.
        done_specs: dict[str, tuple] = {}
        ctx: dict[str, Any] = {"goal": goal, "account": account,
                               "results": results,
                               "idempotency_run": new_id("planrun")}
        evidence: dict[str, Any] | None = None
        plan: Plan | None = None
        verdict = None
        while True:
            plan = await self.plan(goal, decompose, evidence=evidence)
            if on_plan is not None:
                await _maybe_await(on_plan(plan))
            verdict = self._verdict_for(
                plan, owner_override=owner_override)
            plan.verdict = verdict
            by_id = {s.step_id: s for s in plan.steps}
            # Identical completed work is carried, never re-run;
            # same id with different work re-runs (pass-15 rule).
            precompleted = {
                s.step_id: results[s.step_id]
                for s in plan.steps
                if s.step_id in results
                and done_specs.get(s.step_id) == _step_spec_key(s)}
            for sid in list(results):
                if sid in by_id and sid not in precompleted:
                    del results[sid]
                    done_specs.pop(sid, None)

            def handler(vstep, _by_id=by_id):
                step = _by_id[vstep.id]
                step.status = "running"
                step.started_at = time.time()
                ok, value, label = asyncio.run(self._run_step_phases(
                    step, ctx, execute_step, verify_step, cancel))
                if not ok:
                    return {"ok": False, "error": value,
                            "failure_label": label}
                return value

            out = await asyncio.to_thread(
                execute_verdict, verdict, handler,
                max_parallel=max_parallel, department="planning",
                owner=owner,
                cancel_check=lambda: self._cancel_requested(cancel),
                precompleted=precompleted)
            halted = str(out.get("halted") or "")
            for step in plan.steps:
                vstep = verdict.step(step.step_id)
                if vstep is None:
                    continue
                if vstep.status == "done":
                    step.status = "completed"
                    step.result = out["results"].get(step.step_id)
                    step.completed_at = time.time()
                    results[step.step_id] = step.result
                    done_specs[step.step_id] = _step_spec_key(step)
                elif vstep.status == "failed":
                    step.status = ("presumed-dead"
                                   if vstep.failure_label == "presumed_dead"
                                   else "failed")
                    step.error = next(
                        (f.detail for f in verdict.failure_labels
                         if f.step_id == step.step_id), "step failed")
                    step.completed_at = time.time()
                elif vstep.status == "skipped":
                    step.status = "skipped"
                    step.error = vstep.failure_label
            if halted:
                errors.extend(out["errors"] or [f"run {halted}"])
                break
            failed_steps = [s for s in plan.steps
                            if s.status == "failed"]
            if failed_steps and replans < max_replans:
                replans += 1
                first = failed_steps[0]
                evidence = {"failed_step": first.name,
                            "failed_step_id": first.step_id,
                            "error": first.error or "step failed",
                            "completed": sorted(results)}
                continue
            errors.extend(out["errors"])
            break
        completed = sum(
            1 for s in (plan.steps if plan else [])
            if s.step_id in results
            and done_specs.get(s.step_id) == _step_spec_key(s))
        total = len(plan.steps) if plan else 0
        if halted:
            summary = (f"cancelled ({halted}): {completed}/"
                       f"{total} steps, {replans} replan(s); "
                       f"errors: {errors[0]}" if errors else
                       f"cancelled ({halted})")
        else:
            summary = (f"{completed}/{total} steps, "
                       f"{replans} replan(s)" + (f"; errors: {errors[0]}"
                                                 if errors else ""))
        return PlanResult(
            plan_id=plan.plan_id if plan else new_id("plan"),
            success=not errors and not halted,
            cancelled=bool(halted),
            steps_completed=completed,
            steps_total=total,
            results=results,
            errors=errors,
            duration_seconds=time.monotonic() - started,
            summary=summary,
            verdict=verdict.to_dict() if verdict is not None else None,
        )

    def run_sync(self, goal: str, **kwargs: Any) -> PlanResult:
        """Synchronous wrapper for CLI / chat handlers (no running loop)."""
        return asyncio.run(self.run(goal, **kwargs))


# ── facade: one chat's mode set + the behaviours it switches on ──────────

class AgentModes:
    """Owns a chat's mode set and routes work through the modes it holds.

    * planning on → :meth:`handle_task` / autonomous initiatives go
      through :class:`PlanningRunner` (plan → verify → replan).
    * adaptive on → the strategy for a task is picked by the learner
      from recorded outcomes, and the outcome is recorded back.
    * autonomous on → :meth:`tick` runs the self-initiation engine.
    * no modes → baseline: direct single-step execution, no plan event,
      no learning, no self-initiation.
    """

    def __init__(self, store: ModeStore | None = None,
                 learner: AdaptiveLearner | None = None,
                 autonomous: AutonomousEngine | None = None,
                 planner_runner: PlanningRunner | None = None, *,
                 proposal_sink: Callable[[Initiative, dict[str, Any],
                                          dict[str, Any]], Any] | None = None,
                 requires_approval: Callable[[dict[str, Any],
                                              dict[str, Any]], bool] | None = None,
                 settings: Any = None) -> None:
        self.store = store or ModeStore(settings=settings)
        self.learner = learner or AdaptiveLearner(store=self.store)
        # proposal_sink / requires_approval configure the engine we
        # build; an explicitly passed engine already owns its own.
        self.autonomous = autonomous or AutonomousEngine(
            learner=self.learner, proposal_sink=proposal_sink,
            requires_approval=requires_approval,
            pending_store=self.store)
        # The durable half of a held initiative lives in the store:
        # wire it into whatever engine we ended up with, then rehydrate
        # holds an earlier process persisted (a restart, or a CLI tick).
        if getattr(self.autonomous, "pending_store", None) is None:
            self.autonomous.pending_store = self.store
        self.autonomous.restore_pending(self.store.pending_records())
        self.planner = planner_runner or PlanningRunner()

    # ── selection ──

    def modes_for(self, chat_key: str) -> frozenset[str]:
        return self.store.get(chat_key or "")

    def set_modes(self, chat_key: str, modes: Any) -> frozenset[str]:
        return self.store.set(chat_key or "", modes)

    def add_modes(self, chat_key: str, modes: Any) -> frozenset[str]:
        return self.store.add(chat_key or "", modes)

    def remove_modes(self, chat_key: str, modes: Any) -> frozenset[str]:
        return self.store.remove(chat_key or "", modes)

    def clear_modes(self, chat_key: str) -> frozenset[str]:
        return self.store.clear(chat_key or "")

    def describe(self, chat_key: str) -> str:
        modes = self.modes_for(chat_key)
        if modes:
            lines = [f"agent modes: {', '.join(sorted(modes))}"]
        else:
            lines = ["agent modes: none (baseline behaviour)"]
        if "adaptive" in modes:
            summary = self.learner.learned_summary()
            lines.append(f"adaptive: {summary['outcomes']} recorded outcome(s) "
                         f"({summary['ok']} ok / {summary['fail']} fail)")
        if "autonomous" in modes:
            done = [i for i in self.autonomous.history()
                    if i.status == "done"]
            failed = [i for i in self.autonomous.history()
                      if i.status == "failed"]
            pending = self.autonomous.pending_proposals()
            lines.append(f"autonomous: {len(done)} initiative(s) done, "
                         f"{len(failed)} failed, "
                         f"{len(pending)} awaiting approval, "
                         f"{len(self.autonomous.source_names())} source(s)")
        if "planning" in modes:
            lines.append("planning: plan first, verify each step, "
                         "replan on failure")
        return "\n".join(lines)

    def apply_command(self, arg: str, chat_key: str) -> str:
        """Handle ``/agent ...`` args for one chat.  Returns the reply."""
        parsed = parse_agent_command(arg)
        op, modes = parsed["op"], parsed["modes"]
        if op == "set":
            self.set_modes(chat_key, modes)
            return f"agent modes: {', '.join(sorted(modes))}"
        if op == "add":
            now = self.add_modes(chat_key, modes)
            return f"agent modes: {', '.join(sorted(now))}"
        if op == "remove":
            now = self.remove_modes(chat_key, modes)
            return (f"agent modes: {', '.join(sorted(now)) or 'none'}")
        if op == "clear":
            self.clear_modes(chat_key)
            return "agent modes cleared — baseline behaviour."
        if op == "tick":
            done = self.tick(chat_key, {})
            if not done:
                return "autonomous tick: nothing to do."
            lines = [f"autonomous tick: {len(done)} initiative(s)"]
            for init in done:
                mark = ("✓" if init.status == "done"
                        else "…" if init.status == "proposed"
                        else "✗")
                extra = (" — awaiting approval: /proposals"
                         if init.status == "proposed" else "")
                lines.append(f"  {mark} {init.label} [{init.status}]{extra}")
            return "\n".join(lines)
        if op == "status":
            return self.describe(chat_key)
        return _USAGE

    # ── work ──

    async def handle_task(self, goal: str, chat_key: str, *,
                          decompose: Callable[..., Any] | None = None,
                          execute_step: Callable[..., Any],
                          verify_step: Callable[..., Any] | None = None,
                          on_plan: Callable[[Plan], Any] | None = None,
                          strategies: list[str] | None = None,
                          strategy_context: str = "default",
                          cancel: Any = None) -> PlanResult:
        """Run one task through this chat's mode set."""
        modes = self.modes_for(chat_key)
        strategy: str | None = None
        if "adaptive" in modes and strategies:
            strategy = self.learner.choose(list(strategies),
                                           strategy_context)[0][0]
        ctx = {"chat_key": chat_key, "modes": modes, "strategy": strategy,
               "goal": goal}
        if "planning" in modes:
            if decompose is None:
                raise ValueError(
                    "planning mode needs a decompose(goal, evidence) function")
            result = await self.planner.run(
                goal, decompose=decompose, execute_step=execute_step,
                verify_step=verify_step, on_plan=on_plan, cancel=cancel)
            if "adaptive" in modes and strategy is not None:
                self.learner.record_outcome(strategy_context, strategy,
                                            result.success)
            return result
        # baseline / adaptive-only: direct single-step execution — as a
        # background job with heartbeats (no blunt timeout; the wait is
        # cancel-aware only).
        step = PlanStep(step_id="step_1", name=goal, description=goal,
                        action="run")
        finished = await self.planner.run_step_job(
            execute_step, step, ctx, phase="direct", cancel=cancel)
        if finished is None:
            result_val, ok, failure = None, False, "run cancelled"
        else:
            failure = self.planner._job_failure(finished)
            result_val = finished.result if not failure else None
            ok = not failure
            if ok and verify_step is not None:
                # The direct path honors the documented contract
                # verify_step(step, result) — wrap so the job target
                # receives the result, not the ctx.
                def _verify_with_result(s, c, _v=verify_step,
                                        _r=result_val):
                    return _v(s, _r)

                vfinished = await self.planner.run_step_job(
                    _verify_with_result, step, ctx, phase="verify",
                    cancel=cancel)
                if vfinished is None:
                    result_val, ok, failure = None, False, "run cancelled"
                else:
                    vfailure = self.planner._job_failure(vfinished)
                    if vfailure:
                        ok, failure = False, vfailure
                    elif not vfinished.result:
                        ok, failure = False, "verification failed"
        if "adaptive" in modes and strategy is not None:
            self.learner.record_outcome(strategy_context, strategy, ok)
        return PlanResult(
            plan_id=new_id("plan"), success=ok,
            steps_completed=1 if ok else 0, steps_total=1,
            results={"step_1": result_val} if ok else {},
            errors=[] if ok else [f"{goal}: {failure}"],
            summary=f"direct: {'ok' if ok else 'failed'}",
        )

    def tick(self, chat_key: str, ctx: dict[str, Any] | None = None
             ) -> list[Initiative]:
        """One autonomous cycle for this chat — no prompt needed."""
        modes = self.modes_for(chat_key)
        if "autonomous" not in modes:
            return []
        base = dict(ctx or {})
        base.setdefault("chat_key", chat_key)
        # Real wall-clock for the sources: the proactive bridge's
        # time-based suggestions read hour / day / month from the tick
        # context — without these they ran on a hardcoded noon default
        # and the lunch suggestion fired on every scheduled tick.
        now = time.localtime()
        base.setdefault("hour", now.tm_hour)
        base.setdefault("day_of_week", time.strftime("%A", now).lower())
        base.setdefault("month", now.tm_mon)
        if "planning" in modes:
            def _executor(spec: dict[str, Any], c: dict[str, Any]) -> Any:
                decompose = spec.get("decompose")
                if decompose is None:
                    label = str(spec.get("label", "initiative"))
                    decompose = (lambda g, e=None, _l=label: [
                        {"name": _l, "description": _l, "action": "run",
                         "parameters": {}, "depends_on": []}])
                execute_step = spec.get("execute_step")
                if execute_step is None:
                    action = spec.get("action")
                    if action is None:
                        raise ValueError("initiative has no action")
                    execute_step = (lambda s, cc, _a=action: _a(cc))
                # The planning path IS handle_task (the facade's
                # documented planning entry point) — the executor runs
                # in a job worker thread, so the async call is driven
                # with asyncio.run.  This also picks up handle_task's
                # adaptive strategy choice for the run.
                return asyncio.run(self.handle_task(
                    str(spec.get("goal", spec.get("label", "initiative"))),
                    str(c.get("chat_key", chat_key)),
                    decompose=decompose, execute_step=execute_step,
                    verify_step=spec.get("verify_step"),
                    on_plan=spec.get("on_plan")))
            return self.autonomous.tick(base, executor=_executor)
        return self.autonomous.tick(base)

    # ── approval queue ──

    def pending_proposals(self) -> list[Initiative]:
        """Initiatives held for owner approval (action not yet run)."""
        return self.autonomous.pending_proposals()

    def approve_proposal(self, proposal_id: str) -> Initiative:
        """Owner approved a held initiative — run its action now."""
        return self.autonomous.approve_proposal(proposal_id)

    def deny_proposal(self, proposal_id: str) -> Initiative:
        """Owner denied a held initiative — discard it, never run it."""
        return self.autonomous.deny_proposal(proposal_id)

    def tick_all(self, ctx: dict[str, Any] | None = None
                 ) -> dict[str, list[Initiative]]:
        """One autonomous cycle for EVERY chat running autonomous mode.

        The scheduled-tick entry point: the ``__agent_modes_tick__``
        tool calls this, so chats that enabled autonomous mode keep
        getting cycles without anyone poking them.  Chats without the
        autonomous mode are skipped, never ticked.
        """
        out: dict[str, list[Initiative]] = {}
        for chat_key, modes in self.store.all_chats().items():
            if "autonomous" not in modes:
                continue
            out[chat_key] = self.tick(chat_key, ctx)
        return out


# ── scheduled autonomous tick ──────────────────────────────────────────────

#: Durable tick job: name, tool payload, default cadence.  Same scheduler
#: the cognitive loop / agency shift uses — never a parallel scheduler.
AGENT_MODES_TICK_JOB = "agent modes tick"
AGENT_MODES_TICK_TOOL = "__agent_modes_tick__"
AGENT_MODES_TICK_SPEC = "every 30m"

#: Generous wall-clock cap for the tick job — same reasoning as the
#: agency shift (see agency.wiring.SHIFT_RUN_TIMEOUT_S): the
#: scheduler's 300s default is a blunt timeout with thread
#: abandonment, wrong for the autonomy core.
TICK_RUN_TIMEOUT_S = 1800.0

_INTERVAL_UNITS = {
    "s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1,
    "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60,
    "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
    "d": 86400, "day": 86400, "days": 86400,
}


def _interval_seconds(spec: str) -> float | None:
    """``"every 30m"`` / ``"every 1800s"`` / ``"1800"`` → seconds, else None."""
    s = str(spec or "").strip()
    if re.fullmatch(r"\d+(?:\.\d+)?", s):
        return float(s)
    m = re.fullmatch(r"every\s+(\d+(?:\.\d+)?)\s*([a-z]+)", s,
                     re.IGNORECASE)
    if not m:
        return None
    unit = m.group(2).lower()
    if unit not in _INTERVAL_UNITS:
        return None
    return float(m.group(1)) * _INTERVAL_UNITS[unit]


def _spec_matches(stored: Any, spec: str) -> bool:
    """True when a stored job spec is the requested one.

    ``every``-kind jobs store the interval as plain seconds or as
    ``"every 1800s"`` (via the scheduler's job formatter), so those
    compare numerically; every other kind compares verbatim.
    """
    if str(stored or "") == spec:
        return True
    want = _interval_seconds(spec)
    have = _interval_seconds(stored)
    return want is not None and have is not None and want == have


def ensure_agent_modes_tick_job(scheduler: Any, *,
                                spec: str = AGENT_MODES_TICK_SPEC) -> Any:
    """Register the durable agent-modes tick job. Idempotent by name.

    Mirrors :func:`nomorals.agency.wiring.ensure_agency_shift_job`: a
    job with the name already at the requested cadence is returned
    as-is; a stale one is replaced.  Best-effort: never raises (a
    missing scheduler just means no scheduled ticks — ``/agent tick``
    still works).
    """
    if scheduler is None:
        return None
    try:
        return ensure_job(scheduler, AGENT_MODES_TICK_JOB, spec, "tool",
                             {"tool": AGENT_MODES_TICK_TOOL, "args": {}},
                             run_timeout_s=TICK_RUN_TIMEOUT_S, routine=True)
    except Exception:  # noqa: BLE001 - scheduling is best-effort
        return None
