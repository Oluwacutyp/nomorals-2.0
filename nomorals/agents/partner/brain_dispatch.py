"""Brain-in-front-of-dispatch: the seam between commands and the brain.

Every slash command passes through one gate in
``_handle_control_inner`` (``nomorals/agents/partner/runtime.py``)
before the dispatch chain (499 kind branches / 675 kinds /
481 distinct handlers measured 2026-12-12 at 95452d6 — the chain
itself is the table, parsed live by ``dispatch_kind_handlers``). The gate classifies the command
and, for the kinds that need it, puts the brain in front of the handler
— so a command's result is the brain's judgment over the handler's
deterministic work, never a raw dump from a tool left unguided.

Classification is DERIVED, never a pasted table:

* the kind → handler map is parsed live from the dispatch chain's own
  source (``dispatch_kind_handlers`` — the chain IS the dispatch
  table);
* a handler needs the brain when the §4 rule says so — a direct model
  call, a model-backed organ, or a needs-brain tool it invokes — checked
  against the live implementation by
  ``nomorals.tools.registry._fn_model_backed`` / ``derive_tool_needs_brain``
  (see the survey, ``~/workspace/braindispatch-verify/SURVEY.md`` §4–§5);
* rule 4 (undigested serving) is a command-level check: a handler that
  serves retrieved/source lines as its answer needs the brain to digest
  them, even when its own code never calls a model. The same shape
  covers a live session (``LIVE_SESSION_KINDS``): a handler that opens
  Devon's live video session needs the brain because the session IS
  the brain's work, even though the session tools are not model-backed.

Modes:

* ``standalone`` — the handler runs unchanged; the gate makes ZERO
  model calls.
* ``needs_brain`` — the brain passes around the handler (repair /
  digest). Slice 1 proves the pass on ``/wisdom ask``; the remaining
  needs-brain handlers get their pass in follow-up slices (F2) — the
  gate classifies them all now, the pass rolls out per handler.
* ``brain_adjacent`` — the handler already routes through the brain;
  the gate passes the brain through untouched.
* ``brain_admin`` — brain-admin commands (``/model`` etc.) are exempt
  by construction: they ARE the control plane for the brain itself.

NO-MODEL RULE (owner, 2026-11-25 06:53, his tap on the open call):
a solicited needs-brain command with no model up answers with the
deterministic part + an honest note — never silence, never a faked
answer, never mock text. The silent-hold rule stays only for
unsolicited personal-surface replies. The switch is
:const:`NO_MODEL_BEHAVIOUR`: ``"answer"`` (the ruling) or ``"hold"``
(silence) — one line flips it.

MOCK: a mock-only router is NO brain. MockProvider's canned text must
never satisfy a needs-brain consult (the gapfix140 ack defect is the
proof of what happens when it does).
"""
from __future__ import annotations

import ast
import inspect
import json
import os
import pathlib
import textwrap
import tokenize
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ...core.logging_setup import get_logger

_log = get_logger(__name__)

#: No-model behaviour for a solicited needs-brain command.
#: ``"answer"`` — deterministic part + honest note (owner ruling,
#: 2026-11-25 06:53). ``"hold"`` — silence. ONE named switch: flip
#: this single constant and the whole gate follows.
NO_MODEL_BEHAVIOUR = "answer"

#: Brain-admin commands: the control plane for the brain itself.
#: Exempt from the gate by construction — they must run with no brain
#: up, because they are how a brain gets back up.
BRAIN_ADMIN_KINDS = frozenset({
    "model", "providers", "doctor", "llmguard", "prompt",
    # Plugin + skill-package control is system administration: it
    # must run with no brain up (a broken plugin/skill must never be
    # able to lock the owner out of disabling it).
    "plugin", "plugins", "skills",
})

#: Brain-adjacent kinds (survey §3): handlers that already route
#: through the brain — the gate passes the brain through, it does not
#: add a second pass.
BRAIN_ADJACENT_KINDS = frozenset({
    "swarm", "swarm_build", "devon", "general", "mode", "mind",
})

#: Rule-4 kinds: the handler serves retrieved/source lines as its
#: answer, so the brain must digest them before they reach the user —
#: even though the handler's own code never calls a model.
#: ``wisdom``: /wisdom ask returns keeper.ask's stub synthesis plus
#: the raw passages verbatim (Answer.synthesis is a thin deterministic
#: stub by design — wisdom/corpus.py:143-146). The digest pass
#: (``digest_passages``) replaces the stub with the brain's digested
#: answer; the passages stay below as provenance, never as the answer.
UNDIGESTED_SERVING_KINDS = frozenset({
    "wisdom",
})

#: Kinds whose digest pass is already wired (not pending): ``wisdom``
#: digests via ``digest_passages`` in runtime_wisdom.py and
#: ``motivation`` digests in agents/motivation.py.
DIGESTED_KINDS = frozenset({"wisdom", "motivation"})

#: Highest-risk needs-brain kinds with a generic digest/repair pass
#: wired centrally in ``PartnerRuntime.handle_control`` (via
#: :func:`apply_brain_pass`): search / research / download / play.
#: The pass asks the brain to digest/repair the handler's raw output
#: instead of returning it verbatim; a failed pass falls back to the
#: raw output plus :func:`digest_failed_note`.
DIGEST_PASS_KINDS = frozenset({"search", "research", "download", "play"})

#: Live-session kinds (slice 2, gap 7): the handler opens/controls
#: Devon's live video session, and the session IS the brain's work —
#: the brain in the room with the user. The handler forwards to
#: ``video_live_*`` / ``voice_live_*`` tools, which are session
#: infrastructure, not model-backed, so the §4 rule alone would call
#: the handler standalone — but a live session exists to put the
#: brain there, so the kind needs the brain by construction. This
#: was explicitly NOT silently added in slice 1; it is a deliberate
#: rule-4-style set with a named reason, like
#: UNDIGESTED_SERVING_KINDS above. ``videocall`` is the only handler
#: that dispatches to the video_live_* / voice_live_* tools.
LIVE_SESSION_KINDS = frozenset({
    "videocall",
})

#: A mock-only router is no brain. Provider names that are stand-ins,
#: never a model.
_MOCK_PROVIDER_NAMES = frozenset({"mock"})

# ── configurable options (new user rule: every decision point is an
# option with a safe default, never a unilateral pick) ──────────────
# * Brain-gate mode — ``NM_BRAIN_GATE_MODE`` / settings
#   ``brain_gate_mode``: ``"enforce"`` (default) wires the digest /
#   repair pass for DIGEST_PASS_KINDS; ``"classify_only"`` is the
#   docs-downgrade posture — the gate still classifies every kind and
#   the pending list is still surfaced (``brain_gate_status``), but no
#   pass runs and handlers return raw output (with the no-model note
#   when there is no model). Both postures exist; the user chooses.
# * Digest kinds — ``NM_BRAIN_DIGEST_KINDS`` / settings
#   ``brain_digest_kinds``: comma-separated kinds, ``"default"``
#   (DIGEST_PASS_KINDS), ``"none"`` (no pass for any kind), or
#   ``"all"`` (DIGEST_PASS_KINDS plus every other needs-brain kind —
#   the pass then runs for any needs-brain kind, not just the
#   high-risk four).
BRAIN_GATE_MODES = frozenset({"enforce", "classify_only"})


def brain_gate_mode(context: Any = None) -> str:
    """Effective brain-gate mode: ``"enforce"`` (default) or ``"classify_only"``."""
    raw = ""
    try:
        settings = getattr(context, "settings", None) if context is not None else None
        raw = str(getattr(settings, "brain_gate_mode", "") or "")
    except Exception:  # noqa: BLE001 - settings read never breaks the gate
        raw = ""
    if not raw:
        raw = os.environ.get("NM_BRAIN_GATE_MODE", "")
    mode = (raw or "enforce").strip().lower()
    return mode if mode in BRAIN_GATE_MODES else "enforce"


def digest_pass_kinds(context: Any = None) -> frozenset[str]:
    """Effective digest-pass kinds for this turn (see module options)."""
    raw = ""
    try:
        settings = getattr(context, "settings", None) if context is not None else None
        value = getattr(settings, "brain_digest_kinds", None)
        if value is not None:
            raw = ",".join(value) if isinstance(value, (list, tuple, set)) else str(value)
    except Exception:  # noqa: BLE001 - settings read never breaks the gate
        raw = ""
    if not raw:
        raw = os.environ.get("NM_BRAIN_DIGEST_KINDS", "")
    text = (raw or "default").strip().lower()
    if text in ("none", "off", ""):
        return frozenset()
    if text == "all":
        # Every needs-brain kind gets the generic pass, not just the
        # high-risk four. DIGESTED_KINDS already have their own pass.
        try:
            return frozenset(derived_kind_sets().get("needs_brain") or []) | DIGEST_PASS_KINDS
        except Exception:  # noqa: BLE001 - derivation never breaks the gate
            return DIGEST_PASS_KINDS
    if text == "default":
        return DIGEST_PASS_KINDS
    kinds = {k.strip() for k in text.split(",") if k.strip()}
    return frozenset(kinds)

#: Reply shapes that are already the designed surface (cards,
#: menus, stamped outputs) — digesting them would destroy the
#: design the owner ordered, so the general pass leaves them.
_CARD_MARKERS = ("Powered by peacethefirst", "<footer>", "🪙")


def reply_is_raw_serving(reply: str) -> bool:
    """True when a handler reply reads as raw served material —
    long prose the brain should digest — rather than a designed
    card/menu or a short deterministic answer."""
    text = (reply or "").strip()
    if len(text) < 400:
        return False
    if any(marker in text for marker in _CARD_MARKERS):
        return False
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return False
    # Mostly short structured rows = a listing/card, not prose.
    structured = sum(
        1 for ln in lines
        if len(ln) < 90 and (ln.lstrip()[:1] in "-•·0123456789"
                             or ":" in ln[:40]))
    return structured < len(lines) * 0.6


def digest_applies(kind: str, reply: str, context: Any = None,
                   *, mode: str = "") -> bool:
    """The general digest rule (embodiment doctrine): EVERY
    needs-brain kind's raw-serving reply gets the brain's digest
    pass — sorted generally by the live classification + reply
    shape, never a hand-picked kind list. Kinds with their own
    wired pass (DIGESTED_KINDS) and designed-card replies are
    exempt by construction. Explicit NM_BRAIN_DIGEST_KINDS still
    overrides: "none" disables, a kind list restricts to it,
    "all"/"default" both mean the general rule (the old default
    of four named kinds was the gap this closes)."""
    if kind in DIGESTED_KINDS:
        return False
    raw = ""
    try:
        settings = getattr(context, "settings", None) \
            if context is not None else None
        value = getattr(settings, "brain_digest_kinds", None)
        if value is not None:
            raw = ",".join(value) if isinstance(
                value, (list, tuple, set)) else str(value)
    except Exception:  # noqa: BLE001
        raw = ""
    if not raw:
        raw = os.environ.get("NM_BRAIN_DIGEST_KINDS", "")
    text = (raw or "default").strip().lower()
    if text in ("none", "off", ""):
        return False
    if text not in ("all", "default"):
        kinds = {k.strip() for k in text.split(",") if k.strip()}
        return kind in kinds and reply_is_raw_serving(reply)
    if mode and mode != "needs_brain":
        return False
    return reply_is_raw_serving(reply)


#: Verbatim-guard window: a passage counts as quoted when a stretch
#: this long appears verbatim in the digested output.
_VERBATIM_WINDOW = 60


@dataclass
class BrainGateDecision:
    """What the gate decided for one command turn."""

    kind: str
    mode: str  # "standalone" | "needs_brain" | "brain_adjacent" | "brain_admin"
    brain_available: bool = False
    #: Why this mode (evidence string, not a slogan).
    reason: str = ""
    #: The handler the chain would run ("" when the chain has none).
    handler: str = ""
    #: True when the turn should stay silent (only under HOLD).
    hold: bool = False
    #: Extra notes for the log, never the user.
    notes: list[str] = field(default_factory=list)


# ── kind → handler, parsed live from the dispatch chain ─────────────

_KIND_HANDLERS_CACHE: dict[str, str] | None = None
_KIND_HANDLERS_MTIME: float | None = None


def dispatch_kind_handlers() -> dict[str, str]:
    """Map every control kind to the handler the chain would run.

    Parsed live from ``_handle_control_inner``'s own source — the
    chain IS the dispatch table, so this can never drift from it.
    ``if kind == "x": return self._control_x(...)`` and
    ``if kind in {"a", "b"}: return self._control_y(...)`` shapes;
    the first ``self.*`` call in the branch is the handler. Branches
    that call a module function (``control_email(...)``) record that
    name instead. Cached per file mtime; never raises — a parse
    failure returns the (possibly empty) map built so far.
    """
    global _KIND_HANDLERS_CACHE, _KIND_HANDLERS_MTIME
    try:
        path = Path(__file__).resolve().parent / "runtime.py"
        mtime = path.stat().st_mtime
    except OSError:
        return dict(_KIND_HANDLERS_CACHE or {})
    if _KIND_HANDLERS_CACHE is not None \
            and mtime == _KIND_HANDLERS_MTIME:
        return _KIND_HANDLERS_CACHE
    # Cross-process cache: parsing the ~1 MB runtime.py and walking
    # its 751-branch chain cost seconds in every fresh process
    # (every PartnerRuntime construction warms this gate — wave 67).
    # The cached map is keyed by the file's stat/content hash, so a
    # changed chain always reparses; the chain remains the table.
    try:
        from ...core.source_index import cached_file_facts

        facts = cached_file_facts(
            "kind-handlers", path.parent, [path], prefilter=None,
            extract=lambda _p, raw: _parse_kind_handlers(raw))
        cached = facts.get(path.name)
        if isinstance(cached, dict) and cached:
            _KIND_HANDLERS_CACHE = dict(cached)
            _KIND_HANDLERS_MTIME = mtime
            return _KIND_HANDLERS_CACHE
    except Exception:  # noqa: BLE001 - cache is an optimisation
        _log.debug("brain_dispatch: kind-handler cache miss",
                   exc_info=True)
    mapping = _parse_kind_handlers(path.read_bytes()) or {}
    _KIND_HANDLERS_CACHE = mapping
    _KIND_HANDLERS_MTIME = mtime
    return mapping


def _parse_kind_handlers(raw: bytes) -> dict[str, str] | None:
    try:
        tree = ast.parse(textwrap.dedent(raw.decode("utf-8")))
    except (UnicodeDecodeError, SyntaxError) as exc:
        _log.warning("brain_dispatch: cannot parse runtime.py: %s", exc)
        return None
    mapping: dict[str, str] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef) \
                or node.name != "_handle_control_inner":
            continue
        # Walk EVERY If in the function, not just top-level statements:
        # ``elif`` chains live in ``orelse`` (an If node nested in the
        # previous branch's orelse), so a body-only scan silently drops
        # every kind after the first ``if`` in a chain. Nested Ifs whose
        # test is not a kind test return [] from _kinds_in_test and are
        # skipped, so walking the whole function is safe.
        for stmt in ast.walk(node):
            if not isinstance(stmt, ast.If):
                continue
            kinds = _kinds_in_test(stmt.test)
            if not kinds:
                continue
            handler = _first_handler_call(stmt)
            if handler is None:
                continue
            for kind in kinds:
                mapping.setdefault(kind, handler)
    return mapping


def warm_brain_gate() -> None:
    """Pre-build the gate's shared one-time structures (slice 76).

    The dispatch map is parsed live from ``runtime.py`` (``ast`` over
    ~900KB) on first use, and the first :func:`consult_brain` in a
    process pays that parse plus the first handler classification:
    ~0.8s unloaded, 5–8s under load in the slice-76 probe — enough
    to blow the 2s reply bound the /tour ack test used to carry, and
    enough that a real first turn after a restart answers seconds
    late. Warming here moves that shared cost to runtime
    construction, where a few hundred ms is invisible, so no first
    chat turn ever pays it. Per-kind handler classification stays
    lazy (bounded, cached per handler after first use) — warming
    every handler is the survey's job, not this one's. Never raises.
    """
    try:
        dispatch_kind_handlers()
    except Exception:  # noqa: BLE001 - warm-up never breaks boot
        _log.debug("brain gate warm-up failed", exc_info=True)


def _kinds_in_test(test: ast.AST) -> list[str]:
    """The kind names a chain ``if`` tests, or [] when it tests none."""
    if not isinstance(test, ast.Compare) or len(test.ops) != 1 \
            or len(test.comparators) != 1:
        return []
    left = test.left
    if not isinstance(left, ast.Name) or left.id != "kind":
        return []
    op, right = test.ops[0], test.comparators[0]
    if isinstance(op, ast.Eq) and isinstance(right, ast.Constant) \
            and isinstance(right.value, str):
        return [right.value]
    if isinstance(op, ast.In) and isinstance(right, (ast.Set, ast.Tuple)):
        return [e.value for e in right.elts
                if isinstance(e, ast.Constant)
                and isinstance(e.value, str)]
    return []


def _first_handler_call(stmt: ast.If) -> str | None:
    """The first ``self._control_*`` (or module-function) call in a branch.

    Breadth-first over the branch body only: BFS finds the shallow
    ``return self._control_x(...)`` before deeper guard calls
    (``self._is_operator(...)``), and staying out of ``orelse``
    keeps the scan linear in chain length instead of re-walking
    every later branch for each kind (wave 67; mapping verified
    identical on the live chain).
    """
    from collections import deque

    queue: deque[ast.AST] = deque(stmt.body)
    while queue:
        node = queue.popleft()
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) \
                    and isinstance(func.value, ast.Name) \
                    and func.value.id == "self":
                return func.attr
            if isinstance(func, ast.Name):
                return func.id
        queue.extend(ast.iter_child_nodes(node))
    return None


def resolve_handler(handler_name: str) -> Any | None:
    """The live handler callable for a chain-recorded name, or None.

    Methods resolve through PartnerRuntime (mixins included); module
    functions through the runtime module's globals — and, for the
    branch-local imports (``from ...travel.groups import control_gtrip``
    inside the ``gtrip`` branch), through ``_handle_control_inner``'s
    own local-import map. Never raises.
    """
    if not handler_name:
        return None
    try:
        from . import runtime as _runtime_mod
    except Exception:  # noqa: BLE001 - classification never breaks dispatch
        return None
    target = getattr(_runtime_mod, "PartnerRuntime", None)
    if target is not None:
        fn = getattr(target, handler_name, None)
        if fn is not None:
            return fn
    fn = getattr(_runtime_mod, handler_name, None)
    if fn is not None:
        return fn
    # Branch-local import: the name lives in _handle_control_inner's
    # own import statements, never at module level.
    try:
        from ...tools.registry import _dedent_source, _local_import_map
        chain_fn = getattr(target, "_handle_control_inner", None) \
            if target is not None else None
        if chain_fn is None:
            return None
        tree = ast.parse(_dedent_source(inspect.getsource(chain_fn)))
        return _local_import_map(chain_fn, tree).get(handler_name)
    except Exception:  # noqa: BLE001 - classification never breaks dispatch
        return None


# ── brain availability ───────────────────────────────────────────────

def model_is_mock(context: Any) -> bool:
    """True when the router serves only mock providers (or none).

    Delegates to the llm-layer canonical check
    (:func:`nomorals.llm.brain.model_is_mock`, wave-14M): the
    copy that lived here read ``router.providers`` as a list
    while the real router exposes a method, so a live router
    read as mock. One check, every layer.
    """
    from ...llm.brain import model_is_mock as _canonical

    return _canonical(context)


def probe_brain_liveness(context: Any) -> bool | None:
    """Liveness probe for the router behind ``context`` (not just a name check).

    Returns True when at least one non-mock provider reports live,
    False when every provider reports dead/cooling, and None when no
    provider exposes any liveness signal (unknown — the caller falls
    back to the name check). Best-effort and never raises; it makes
    NO model call (no ``verify()`` ping) — it only reads provider
    health attributes / the router's cooling state that are already
    maintained in-process.
    """
    router = getattr(context, "router", None) if context is not None else None
    if router is None:
        return None
    providers = getattr(router, "_providers", None)
    if not providers:
        providers = getattr(router, "providers", None)
    seen = False
    live = False
    if providers:
        for prov in providers:
            obj = prov if not isinstance(prov, str) else None
            if obj is None:
                continue
            seen = True
            for attr in ("healthy", "available", "is_live", "up"):
                if hasattr(obj, attr):
                    try:
                        if bool(getattr(obj, attr)):
                            live = True
                    except Exception:  # noqa: BLE001 - one bad attr is no signal
                        pass
            for meth in ("is_available", "is_healthy", "ping"):
                fn = getattr(obj, meth, None)
                if callable(fn):
                    try:
                        if bool(fn()):
                            live = True
                    except Exception:  # noqa: BLE001 - a failed probe is no signal
                        pass
    cooling = getattr(router, "_cooling", None)
    if isinstance(cooling, dict) and providers:
        try:
            names = [getattr(p, "name", p) for p in providers]
            if names and all(str(n) in cooling for n in names):
                return False
        except Exception:  # noqa: BLE001 - cooling state is advisory only
            pass
    return live if seen else None


def brain_available(context: Any, *, probe: bool = False) -> bool:
    """True when a real (non-mock) model is up behind the router.

    With ``probe=True`` a provider that reports dead/cooling via
    :func:`probe_brain_liveness` counts as unavailable even when its
    name is not ``"mock"`` — a configured-but-dead provider is no
    brain. When the probe has no signal (None) the name check decides.
    """
    if model_is_mock(context):
        return False
    if probe:
        live = probe_brain_liveness(context)
        if live is not None:
            return live
    return True


# ── classification ───────────────────────────────────────────────────

def classify_handler(handler: Any | None, *,
                     registry: Any | None = None) -> BrainGateDecision:
    """Classify one handler function by the §4 rule, kind-blind.

    The core of :func:`classify_command` without the kind sets: rule 1
    (direct model call), rule 2 (model-backed organ, resolved through
    the live objects), rule 3 (a needs-brain tool invoked by literal
    name). Rule 4 lives in :func:`classify_command` — it is a
    command-level judgment about what the handler serves, not a
    property of the handler's own calls.
    """
    handler_name = getattr(handler, "__qualname__", "") or ""
    if handler is None:
        return BrainGateDecision(
            kind="", mode="standalone",
            reason="no handler resolved for this kind — nothing to consult")
    from ...tools.registry import (
        _dedent_source,
        _fn_model_backed,
        _tool_call_names_in_tree,
    )
    backed, evidence = _fn_model_backed(handler)
    if backed:
        return BrainGateDecision(
            kind="", mode="needs_brain", handler=handler_name,
            reason=f"handler needs the brain: {evidence}")
    if evidence in ("source-unavailable", "source-unparseable"):
        # Fail-closed (H-3): a handler whose source cannot be read or
        # parsed cannot be proven standalone, so it needs the brain.
        # The old code fell through to "standalone" here.
        return BrainGateDecision(
            kind="", mode="needs_brain", handler=handler_name,
            reason=f"handler source {evidence} — fail-closed to "
                   "needs_brain")
    # Rule 3: the handler invokes a needs-brain tool by literal name.
    try:
        tree = ast.parse(_dedent_source(inspect.getsource(handler)))
    except (OSError, TypeError, SyntaxError,
            tokenize.TokenError):
        # Fail-closed (H-3): unparseable handler source is needs_brain,
        # never standalone.
        return BrainGateDecision(
            kind="", mode="needs_brain", handler=handler_name,
            reason="handler source unavailable/unparseable — "
                   "fail-closed to needs_brain")
    if tree is not None and registry is not None:
        names = _tool_call_names_in_tree(tree)
        for name in sorted(names):
            try:
                if registry.derived_needs_brain(name):
                    return BrainGateDecision(
                        kind="", mode="needs_brain",
                        handler=handler_name,
                        reason=f"handler invokes needs-brain tool {name!r}")
            except Exception:  # noqa: BLE001 - one bad tool never sinks the gate
                continue
    return BrainGateDecision(
        kind="", mode="standalone", handler=handler_name,
        reason=f"handler needs no brain ({evidence})")


def _kind_set_decision(kind: str,
                       handler_name: str) -> BrainGateDecision | None:
    """The kind-set verdicts (admin / adjacent / rule 4), or None.

    Shared by :func:`classify_command` and :func:`classify_subverb`
    so the sets apply identically at both levels.
    """
    if kind in BRAIN_ADMIN_KINDS:
        return BrainGateDecision(
            kind=kind, mode="brain_admin",
            reason="brain-admin command: the control plane for the brain "
                   "itself — exempt by construction")
    if kind in BRAIN_ADJACENT_KINDS:
        return BrainGateDecision(
            kind=kind, mode="brain_adjacent",
            reason="handler already routes through the brain")
    if kind in UNDIGESTED_SERVING_KINDS:
        return BrainGateDecision(
            kind=kind, mode="needs_brain", handler=handler_name,
            reason="rule 4: handler serves retrieved/source lines as "
                   "its answer — the brain must digest them first")
    if kind in LIVE_SESSION_KINDS:
        return BrainGateDecision(
            kind=kind, mode="needs_brain", handler=handler_name,
            reason="rule 4: handler opens Devon's live video session — "
                   "the session is the brain's work")
    return None


def classify_subverb(kind: str, verb: str, handler: Any | None = None, *,
                     registry: Any | None = None) -> BrainGateDecision:
    """Classify one sub-verb of a GENERIC handler (slice 2, gap 5).

    GENERIC handlers (``game``, ``hub``) fan out to sub-verbs with
    different brain needs; the top-level handler class is not enough.
    The branch for *verb* is analyzed alone (rules 1–3 on that branch
    only). An unknown verb with no branch is FAIL-CLOSED to
    needs_brain — an unrecognized sub-verb must not silently run
    standalone; a verb with no branch but an ``else`` takes the else
    path, which is what the handler would actually run. The gate
    itself still takes kind only (``consult_brain`` is unchanged);
    this is exposed for the probe and for a future gate that carries
    the verb.
    """
    handler_name = getattr(handler, "__qualname__", "") or ""
    set_decision = _kind_set_decision(kind, handler_name)
    if set_decision is not None:
        return set_decision
    if handler is None:
        return BrainGateDecision(
            kind=kind, mode="standalone",
            reason="no handler resolved for this kind — nothing to consult")
    from ...tools.registry import (
        _fn_model_backed_branch,
        _tool_call_names_in_tree,
        _verb_branches,
    )
    result = _fn_model_backed_branch(handler, verb)
    if result is None:
        return BrainGateDecision(
            kind=kind, mode="needs_brain", handler=handler_name,
            reason=f"unknown sub-verb {verb!r} for {kind!r} — "
                   "fail-closed to needs_brain")
    backed, evidence = result
    if backed:
        return BrainGateDecision(
            kind=kind, mode="needs_brain", handler=handler_name,
            reason=f"sub-verb {verb!r} needs the brain: {evidence}")
    # Rule 3 on the branch only: the tool names the branch invokes.
    _var, branches, else_body = _verb_branches(handler)
    if verb in branches:
        nodes = branches[verb]
    elif "*" in branches:
        nodes = branches["*"]
    else:
        nodes = else_body or []
    if registry is not None:
        tree = ast.Module(body=list(nodes), type_ignores=[])
        names = _tool_call_names_in_tree(tree)
        for name in sorted(names):
            try:
                if registry.derived_needs_brain(name):
                    return BrainGateDecision(
                        kind=kind, mode="needs_brain",
                        handler=handler_name,
                        reason=f"sub-verb {verb!r} invokes needs-brain "
                               f"tool {name!r}")
            except Exception:  # noqa: BLE001 - one bad tool never sinks the gate
                continue
    return BrainGateDecision(
        kind=kind, mode="standalone", handler=handler_name,
        reason=f"sub-verb {verb!r} needs no brain ({evidence})")


def classify_command(kind: str, handler: Any | None = None, *,
                     registry: Any | None = None,
                     verb: str | None = None) -> BrainGateDecision:
    """Classify one command kind, from the live code.

    ``handler`` is the callable the chain would run (resolved by the
    caller via :func:`dispatch_kind_handlers` +
    :func:`resolve_handler`); when it is None only the kind sets
    apply. ``registry`` is the live ToolRegistry (for rule 3).
    ``verb`` classifies one sub-verb of a GENERIC handler instead of
    the whole handler (see :func:`classify_subverb`); the gate itself
    still takes kind only.
    """
    handler_name = getattr(handler, "__qualname__", "") or ""
    set_decision = _kind_set_decision(kind, handler_name)
    if set_decision is not None:
        return set_decision
    if verb is not None:
        decision = classify_subverb(kind, verb, handler,
                                    registry=registry)
        decision.kind = kind
        return decision
    # Cached per (handler, registry): classification walks the
    # handler call graph (~seconds cold, wave-40 profile) and the
    # owner lane must not repay it on every dispatch of a kind.
    decision = _classify_handler_cached(handler, registry=registry)
    decision.kind = kind
    return decision


def consult_brain(kind: str, runtime: Any, context: Any, *,
                  registry: Any | None = None) -> BrainGateDecision:
    """The gate entry point, called from ``_handle_control_inner``.

    Classifies the kind from the live chain + live registry, checks
    whether a real model is up, and records the decision on
    ``context.extras["brain_gate"]`` for the handler to read. The
    gate itself makes ZERO model calls and never changes what the
    handler returns for a standalone kind. For a needs-brain kind
    with no model, the decision carries the owner's no-model ruling
    (see :const:`NO_MODEL_BEHAVIOUR`).

    ``context`` may be ``None`` (a runtime assembled without
    ``__init__`` has no context to pass): that reads exactly as no
    router / no model, and the decision simply isn't recorded.
    """
    if registry is None:
        registry = getattr(context, "tools", None) \
            if context is not None else None
    handler_name = dispatch_kind_handlers().get(kind, "")
    handler = resolve_handler(handler_name) if handler_name else None
    decision = classify_command(kind, handler, registry=registry)
    # Living-learning policy: a command slice graded weak/failing on
    # its own journaled outcomes earns a brain pass.  Derived from
    # the journal live — no hardcoded routing; inert below the
    # evidence floor and never demotes a needs-brain kind.
    if decision.mode == "standalone":
        try:
            from ...cognition.living_learning import (
                policy_promotes_brain,
            )
            _promote, _why = policy_promotes_brain(
                context, kind="command", name=kind)
            if _promote:
                decision.mode = "needs_brain"
                decision.notes.append(_why)
        except Exception:  # noqa: BLE001 - policy never breaks dispatch
            pass
    decision.brain_available = brain_available(context)
    if decision.mode == "needs_brain" and not decision.brain_available:
        if NO_MODEL_BEHAVIOUR == "hold":
            decision.hold = True
            decision.notes.append(
                "no model up; NO_MODEL_BEHAVIOUR=hold — stay silent")
        else:
            decision.notes.append(
                "no model up; NO_MODEL_BEHAVIOUR=answer — deterministic "
                "part + honest note")
    try:
        extras = getattr(context, "extras", None)
        if isinstance(extras, dict):
            extras["brain_gate"] = decision
    except Exception:  # noqa: BLE001 - recording never breaks dispatch
        pass
    return decision


def consult_tool(tool: str, context: Any, *,
                 registry: Any | None = None) -> BrainGateDecision:
    """The gate entry point for a scheduled job's tool payload (F4).

    The job twin of :func:`consult_brain`: a job has no slash kind,
    so the chain lookup has nothing to resolve — the classification
    is the tool's own derived needs-brain flag (rule 3: the job
    invokes a registry tool by name). An unregistered tool classifies
    standalone (the call fails as it always has — the failure is the
    tool's, not the gate's). Mock never satisfies the consult; the
    no-model ruling (NO_MODEL_BEHAVIOUR) rides the decision the same
    way. Records on ``context.extras["brain_gate"]``.
    """
    if registry is None:
        registry = getattr(context, "tools", None) \
            if context is not None else None
    needs = False
    unregistered = False
    if registry is not None:
        try:
            getter = getattr(registry, "get", None)
            if callable(getter) and getter(tool) is None:
                unregistered = True
            needs = bool(registry.derived_needs_brain(tool))
        except Exception:  # noqa: BLE001 - one bad tool never sinks the gate
            needs = False
    if unregistered:
        # Fail-closed (H-3): a tool the registry does not know cannot
        # be proven standalone; the call fails as it always has, but
        # the gate must not bless it as standalone first.
        needs = True
    reason = (f"job invokes needs-brain tool {tool!r}" if needs else
              f"job tool {tool!r} is standalone")
    if unregistered:
        reason = f"job tool {tool!r} is unregistered — fail-closed to needs_brain"
    decision = BrainGateDecision(
        kind=tool,
        mode="needs_brain" if needs else "standalone",
        handler=tool, reason=reason)
    decision.brain_available = brain_available(context)
    if decision.mode == "needs_brain" and not decision.brain_available:
        if NO_MODEL_BEHAVIOUR == "hold":
            decision.hold = True
            decision.notes.append(
                "no model up; NO_MODEL_BEHAVIOUR=hold — stay silent")
        else:
            decision.notes.append(
                "no model up; NO_MODEL_BEHAVIOUR=answer — deterministic "
                "part + honest note")
    try:
        extras = getattr(context, "extras", None)
        if isinstance(extras, dict):
            extras["brain_gate"] = decision
    except Exception:  # noqa: BLE001 - recording never breaks the job
        pass
    return decision


def gate_decision(context: Any) -> BrainGateDecision | None:
    """The decision the gate recorded for this turn, if any."""
    try:
        extras = getattr(context, "extras", None)
        if isinstance(extras, dict):
            decision = extras.get("brain_gate")
            if isinstance(decision, BrainGateDecision):
                return decision
    except Exception:  # noqa: BLE001
        pass
    return None


def intent_command_kind(intent: Any) -> str | None:
    """The slash-command kind a CoreMind Intent maps to, or None.

    The intent kind IS its slash twin when the dispatch chain serves
    it (game, research, mission, music, play, download, status,
    owner, ... — checked live against :func:`dispatch_kind_handlers`,
    so the mapping can never drift from the chain). None means the
    intent has no slash twin (chat, multi, drive, browse, ...)
    and the gate has nothing to front — CoreMind's hands run as
    today. No route table: the intent kinds that have a twin ARE the
    twin, and the rest have no slash handler to map to.
    """
    kind = getattr(intent, "kind", "") or ""
    if kind and kind in dispatch_kind_handlers():
        return kind
    return None


#: Per-handler classification cache (wave-40: consult path too).
#: ``_fn_model_backed`` walks the handler's call graph the first time
#: it sees a handler (~seconds for a big handler) and caches inside
#: the registry module afterwards — but the survey classifies ~480
#: distinct handlers, so the first pass is still minutes unless the
#: survey also reuses one classification per handler. This cache is
#: keyed by the handler object itself (strong ref, so no id-reuse)
#: and only for the registry-free classification, which is a pure
#: function of the handler's source; a registry-backed classification
#: (rule 3 depends on the live registry) is never cached here.
#: Bounded: the chain has < 1000 handlers; the cache is cleared if
#: it ever grows past 2000 entries.
_CLASSIFY_CACHE: dict[Any, BrainGateDecision] = {}


def _copy_decision(decision: BrainGateDecision) -> BrainGateDecision:
    return BrainGateDecision(
        kind=decision.kind, mode=decision.mode,
        brain_available=decision.brain_available,
        reason=decision.reason, handler=decision.handler,
        hold=decision.hold, notes=list(decision.notes))


# ── per-handler disk cache (wave 40) ─────────────────────────────
# Cold classification walks a handler's call graph (~seconds for
# big handlers; 28 surface dispatches measured 47s, most of it
# first-touch classification). The verdict is a pure function of
# the handler's source (rules 1-2) plus, for rule 3, the live
# registry — so the base verdict is cached on disk under
# $NM_HOME/cache keyed by (module, qualname, source sha256): an
# edited handler misses and reclassifies, a warm process (or the
# next suite chunk in the same shard home) never repays the
# walk. Rule 3 is rechecked live on every registry-backed call
# from the handler's tool-call names, so a registry change can
# never hide behind the disk cache.
_HANDLER_CACHE_VERSION = 1
_HANDLER_DISK: dict[str, Any] | None = None
_HANDLER_DISK_MTIME: float | None = None


def _handler_cache_path() -> Any | None:
    raw = os.environ.get("NM_BRAIN_GATE_HANDLER_CACHE", "")
    if raw.strip().lower() in ("off", "false", "0", "no"):
        return None
    if raw.strip():
        return pathlib.Path(raw.strip()).expanduser()
    home = os.environ.get("NM_HOME", "") \
        or str(pathlib.Path.home() / ".nomorals")
    return pathlib.Path(home) / "cache" / \
        "brain_gate_handlers_v1.json"


def _handler_source_key(handler: Any) -> tuple[str, str] | None:
    import hashlib
    module = getattr(handler, "__module__", "") or ""
    qualname = getattr(handler, "__qualname__", "") or ""
    if not module or not qualname:
        return None
    try:
        src = inspect.getsource(handler)
    except (OSError, TypeError):
        return None
    digest = hashlib.sha256(
        src.encode("utf-8", "replace")).hexdigest()
    return f"{module}:{qualname}", digest


def _load_handler_disk() -> dict[str, Any]:
    global _HANDLER_DISK, _HANDLER_DISK_MTIME
    path = _handler_cache_path()
    if path is None:
        return {}
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return _HANDLER_DISK or {}
    if _HANDLER_DISK is not None and mtime == _HANDLER_DISK_MTIME:
        return _HANDLER_DISK
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict) \
            or raw.get("version") != _HANDLER_CACHE_VERSION \
            or not isinstance(raw.get("handlers"), dict):
        return {}
    _HANDLER_DISK = raw["handlers"]
    _HANDLER_DISK_MTIME = mtime
    return _HANDLER_DISK


def _save_handler_disk(handlers: dict[str, Any]) -> None:
    global _HANDLER_DISK, _HANDLER_DISK_MTIME
    path = _handler_cache_path()
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        import tempfile
        fd, tmp = tempfile.mkstemp(
            dir=str(path.parent), prefix=path.name + ".",
            suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"version": _HANDLER_CACHE_VERSION,
                       "handlers": handlers}, fh, sort_keys=True)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
        _HANDLER_DISK = handlers
        _HANDLER_DISK_MTIME = path.stat().st_mtime
    except OSError:  # noqa: S110 -- cache is an optimisation
        pass


def _disk_base_decision(handler: Any) -> BrainGateDecision | None:
    """Rules 1-2 verdict from disk, or None on miss/edit."""
    key = _handler_source_key(handler)
    if key is None:
        return None
    entry = _load_handler_disk().get(key[0])
    if not isinstance(entry, dict) \
            or entry.get("sha256") != key[1] \
            or entry.get("mode") not in ("standalone",
                                         "needs_brain"):
        return None
    return BrainGateDecision(
        kind="", mode=entry["mode"],
        reason=str(entry.get("reason") or ""),
        handler=str(entry.get("handler") or ""))


def _store_disk_base(handler: Any,
                     decision: BrainGateDecision) -> None:
    key = _handler_source_key(handler)
    if key is None or decision.mode not in ("standalone",
                                            "needs_brain"):
        return
    handlers = dict(_load_handler_disk())
    handlers[key[0]] = {"sha256": key[1], "mode": decision.mode,
                        "reason": decision.reason,
                        "handler": decision.handler}
    if len(handlers) > 2000:
        handlers = {key[0]: handlers[key[0]]}
    _save_handler_disk(handlers)


def _rule3_recheck(handler: Any, registry: Any,
                   base: BrainGateDecision) -> BrainGateDecision:
    """Live rule-3 over a disk-cached standalone base."""
    if registry is None or base.mode != "standalone":
        return base
    try:
        from ...tools.registry import (
            _cached_ast, _tool_call_names_in_tree)
        tree = _cached_ast(handler)
        if tree is None:
            return BrainGateDecision(
                kind="", mode="needs_brain",
                handler=base.handler,
                reason="handler source unavailable/unparseable "
                       "— fail-closed to needs_brain")
        for name in sorted(_tool_call_names_in_tree(tree)):
            try:
                if registry.derived_needs_brain(name):
                    return BrainGateDecision(
                        kind="", mode="needs_brain",
                        handler=base.handler,
                        reason=f"handler invokes needs-brain "
                               f"tool {name!r}")
            except Exception:  # noqa: BLE001 - one bad tool
                continue
    except Exception:  # noqa: BLE001 - fall back to full walk
        return classify_handler(handler, registry=registry)
    return base


def _classify_handler_cached(handler: Any, *,
                             registry: Any | None = None
                             ) -> BrainGateDecision:
    """One classification per (handler, registry), copy on return.

    Callers mutate the decision (kind, mode promotion, notes,
    brain_available), so the cache stores a template and every
    caller gets its own copy — a shared decision would leak one
    turn's promotion into every later turn. Registry-backed
    verdicts key on the registry object itself (rule 3 depends on
    it); an unhashable registry simply bypasses the cache.
    """
    try:
        key = (handler, registry)
        hash(key)
    except TypeError:
        return classify_handler(handler, registry=registry)
    cached = _CLASSIFY_CACHE.get(key)
    if cached is not None:
        return _copy_decision(cached)
    base = _disk_base_decision(handler)
    if base is not None:
        decision = _rule3_recheck(handler, registry, base)
    else:
        decision = classify_handler(handler, registry=registry)
        # Store the rules 1-2 base: a registry-backed needs_brain
        # from rule 3 alone must not poison the base verdict.
        if registry is None:
            _store_disk_base(handler, decision)
        elif decision.mode == "standalone":
            _store_disk_base(handler, decision)
    if len(_CLASSIFY_CACHE) > 2000:
        _CLASSIFY_CACHE.clear()
    _CLASSIFY_CACHE[key] = _copy_decision(decision)
    return decision


# ── derived survey: kind sets live in one place ────────────────────

#: Disk cache for the derived survey (H-1): the survey is a pure
#: function of the dispatch chain + handler sources, but classifying
#: ~480 distinct handlers cold costs minutes (the walker's call-graph
#: walk per handler), which would make ``nm doctor`` unusable in a
#: fresh process. So the survey is cached under
#: ``$NM_HOME/cache/brain_gate_survey_v1.json`` keyed by a fingerprint
#: of exactly its inputs (chain map + every distinct handler's source
#: + the kind sets). A fingerprint mismatch — any handler edited —
#: recomputes from scratch, so a new rule-4 handler can never hide
#: behind a stale cache. ``NM_BRAIN_GATE_SURVEY_CACHE=off`` disables
#: the disk cache (always recompute); a path overrides the location.
_SURVEY_CACHE_VERSION = 1


def _survey_cache_path() -> Any | None:
    raw = os.environ.get("NM_BRAIN_GATE_SURVEY_CACHE", "")
    if raw.strip().lower() in ("off", "false", "0", "no"):
        return None
    if raw.strip():
        return pathlib.Path(raw.strip()).expanduser()
    home = os.environ.get("NM_HOME", "") or str(pathlib.Path.home() / ".nomorals")
    return pathlib.Path(home) / "cache" / "brain_gate_survey_v1.json"


def _survey_fingerprint(chain: dict[str, str]) -> str:
    """Fingerprint of the survey's inputs (cheap: linecached sources)."""
    import hashlib
    digest = hashlib.sha256()
    digest.update(f"v{_SURVEY_CACHE_VERSION}\n".encode())
    for kind in sorted(chain):
        digest.update(f"{kind}={chain[kind]}\n".encode())
    seen: set[str] = set()
    for handler_name in sorted(set(chain.values())):
        if not handler_name or handler_name in seen:
            continue
        seen.add(handler_name)
        handler = resolve_handler(handler_name)
        if handler is None:
            digest.update(f"{handler_name}:<unresolved>\n".encode())
            continue
        try:
            src = inspect.getsource(handler)
        except (OSError, TypeError, tokenize.TokenError):
            src = "<source-unavailable>"
        digest.update(f"{handler_name}:{hashlib.sha256(src.encode('utf-8', 'replace')).hexdigest()}\n".encode())
    for name, kinds in (
            ("admin", BRAIN_ADMIN_KINDS), ("adjacent", BRAIN_ADJACENT_KINDS),
            ("undigested", UNDIGESTED_SERVING_KINDS),
            ("live", LIVE_SESSION_KINDS), ("digested", DIGESTED_KINDS),
            ("digest_pass", DIGEST_PASS_KINDS)):
        digest.update(f"{name}={','.join(sorted(kinds))}\n".encode())
    return digest.hexdigest()


def _load_cached_survey(fingerprint: str) -> dict[str, list[str]] | None:
    path = _survey_cache_path()
    if path is None:
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict) or raw.get("fingerprint") != fingerprint:
        return None
    survey = raw.get("survey")
    if not isinstance(survey, dict):
        return None
    out: dict[str, list[str]] = {}
    for key, value in survey.items():
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            return None
        out[str(key)] = list(value)
    return out


def _save_cached_survey(fingerprint: str, survey: dict[str, list[str]]) -> None:
    path = _survey_cache_path()
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        import tempfile
        fd, tmp = tempfile.mkstemp(dir=str(path.parent),
                                   prefix=path.name + ".", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"version": _SURVEY_CACHE_VERSION,
                       "fingerprint": fingerprint,
                       "survey": survey}, fh, sort_keys=True)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except OSError:  # noqa: S110 -- deliberate fallback, value/default below governs
        pass


def derived_kind_sets(*, registry: Any | None = None,
                      refresh: bool = False) -> dict[str, list[str]]:
    """The brain-gate kind survey, derived from the live dispatch chain.

    Every kind in :func:`dispatch_kind_handlers` is classified with
    :func:`classify_command`; the hard-coded sets
    (``BRAIN_ADMIN_KINDS`` / ``BRAIN_ADJACENT_KINDS`` /
    ``UNDIGESTED_SERVING_KINDS`` / ``LIVE_SESSION_KINDS``) are
    reported alongside so a new rule-4 handler shows up here as a
    needs-brain kind that is in none of the sets — see
    :func:`rule4_candidates` and the census test in
    ``tests/test_audit_fix_agents.py``.

    With ``registry=None`` (the ``nm doctor`` path) the result is
    cached on disk keyed by a fingerprint of the chain + handler
    sources (see ``_survey_fingerprint``); ``refresh=True`` forces a
    recompute. A registry-backed survey is never disk-cached — rule 3
    depends on the live registry, which the fingerprint cannot see.
    """
    out: dict[str, list[str]] = {
        "needs_brain": [], "standalone": [], "brain_adjacent": [],
        "brain_admin": [], "undigested_serving": sorted(UNDIGESTED_SERVING_KINDS),
        "live_session": sorted(LIVE_SESSION_KINDS),
        "digested": sorted(DIGESTED_KINDS),
        "digest_pass": sorted(DIGEST_PASS_KINDS),
    }
    # One dispatch-map parse for the whole survey (675 kinds at
    # 95452d6); one resolution + one classification per DISTINCT
    # handler (481 there) — the kind-set verdicts are cheap and kind-
    # specific, the handler classification is the expensive part and
    # is shared by every kind that handler serves. Semantics are
    # identical to classifying each kind separately: the kind-set
    # check runs per kind first, and only kinds that miss the sets
    # take the (shared) handler verdict.
    chain = dispatch_kind_handlers()
    fingerprint = None
    if registry is None:
        # The fingerprint is computed (and the fresh result saved)
        # whether or not the load is skipped: refresh=True means
        # "recompute and re-save", not "never cache".
        fingerprint = _survey_fingerprint(chain)
        if not refresh:
            cached = _load_cached_survey(fingerprint)
            if cached is not None:
                return cached
    resolved: dict[str, Any] = {}
    for kind in sorted(chain):
        handler_name = chain.get(kind, "")
        if handler_name not in resolved:
            resolved[handler_name] = (
                resolve_handler(handler_name) if handler_name else None)
        handler = resolved[handler_name]
        set_decision = _kind_set_decision(
            kind, getattr(handler, "__qualname__", "") or "")
        if set_decision is not None:
            decision = set_decision
        elif registry is None:
            decision = _classify_handler_cached(handler)
            decision = BrainGateDecision(
                kind=kind, mode=decision.mode, brain_available=False,
                reason=decision.reason, handler=decision.handler,
                hold=decision.hold, notes=list(decision.notes))
        else:
            decision = classify_command(kind, handler, registry=registry)
        out.setdefault(decision.mode, []).append(kind)
    for key in ("needs_brain", "standalone", "brain_adjacent", "brain_admin"):
        out[key] = sorted(set(out.get(key) or []))
    if fingerprint is not None:
        _save_cached_survey(fingerprint, out)
    return out


def rule4_candidates() -> list[str]:
    """Kinds whose handler serves retrieved/source lines as its answer.

    A handler is a candidate when its source mentions serving
    retrieved text (``passages`` / ``snippet`` / ``retrieved``) and
    its kind is not already listed in ``UNDIGESTED_SERVING_KINDS``.
    The census test fails on any candidate: a new rule-4 handler
    must be listed (or proven not to serve raw lines) before it can
    ship as standalone.
    """
    found: list[str] = []
    markers = ("passages", "snippet", "retrieved")
    for kind, handler_name in sorted(dispatch_kind_handlers().items()):
        if kind in UNDIGESTED_SERVING_KINDS:
            continue
        handler = resolve_handler(handler_name) if handler_name else None
        if handler is None:
            continue
        try:
            src = inspect.getsource(handler)
        except (OSError, TypeError, tokenize.TokenError):
            continue
        lowered = src.lower()
        if any(m in lowered for m in markers):
            found.append(kind)
    return found


def pending_brain_kinds(*, registry: Any | None = None) -> list[str]:
    """Needs-brain kinds with NO digest/repair pass wired yet (H-1).

    ``nm doctor`` surfaces this list (via :func:`brain_gate_status`);
    the doc change for doctor itself lives outside this module — see
    the worker report. A kind leaves this list only when a pass is
    wired (``DIGESTED_KINDS`` / ``DIGEST_PASS_KINDS``).
    """
    survey = derived_kind_sets(registry=registry)
    # The general digest rule covers every needs-brain kind's
    # raw-serving reply; DIGESTED_KINDS carry their own pass.
    # Nothing is pending unless the owner disabled the pass.
    raw = os.environ.get("NM_BRAIN_DIGEST_KINDS", "").strip().lower()
    if raw in ("none", "off"):
        return list(survey["needs_brain"])
    return []


def brain_gate_status(*, registry: Any | None = None,
                      refresh: bool = False) -> dict[str, Any]:
    """One dict for ``nm doctor``: counts + the pending list (H-1)."""
    survey = derived_kind_sets(registry=registry, refresh=refresh)
    # Pending is derived from THIS survey, not a second one — the
    # survey is the expensive part (hundreds of handler walks).
    _raw = os.environ.get(
        "NM_BRAIN_DIGEST_KINDS", "").strip().lower()
    pending = (list(survey["needs_brain"])
               if _raw in ("none", "off") else [])
    return {
        "mode": brain_gate_mode(),
        "effective_digest_pass_kinds": sorted(digest_pass_kinds()),
        "needs_brain": len(survey["needs_brain"]),
        "standalone": len(survey["standalone"]),
        "brain_adjacent": len(survey["brain_adjacent"]),
        "brain_admin": len(survey["brain_admin"]),
        "digested_kinds": survey["digested"],
        "digest_pass_kinds": survey["digest_pass"],
        "pending_brain_kinds": pending,
        "pending_count": len(pending),
        "rule4_candidates_unlisted": rule4_candidates(),
    }


def _digest_message(prompt: str, *, message: Any = None,
                    chat: Any = None) -> Any:
    """Build the digest turn from the REAL message (claim #16).

    Audience is threaded, never reconstructed: chat kind, sender and
    message_id come from the originating turn, and an
    ``owner_context_override`` granted for the handler turn is
    stripped — it must not widen a public-room digest whose answer
    lands in the room. With no message the turn is a named
    restricted local surface, never a laundered DM.
    """
    from ...social.chat.base import ChatKind, ChatMessage, ChatRef
    if message is not None:
        meta = dict(getattr(message, "meta", None) or {})
        meta.pop("owner_context_override", None)
        meta["digest_pass"] = True
        return ChatMessage(
            chat=message.chat, incoming=True, text=prompt,
            sender=str(getattr(message, "sender", "") or ""),
            sender_id=str(getattr(message, "sender_id", "") or ""),
            sender_username=str(
                getattr(message, "sender_username", "") or ""),
            reply_to=str(getattr(message, "reply_to", "") or ""),
            message_id=str(getattr(message, "message_id", "") or ""),
            meta=meta)
    return ChatMessage(
        chat=chat if chat is not None else ChatRef(
            platform="local", chat_id="digest", kind=ChatKind.GROUP),
        incoming=True, text=prompt, meta={"digest_pass": True})


def _private_audience(is_owner: bool, chat: Any) -> bool:
    """Owner capabilities require a private audience (claim #16):
    owner identity in a group/channel is still a public room."""
    return bool(is_owner
                and str(getattr(chat, "kind", "") or "") == "dm")


def apply_brain_pass(kind: str, runtime: Any, context: Any, reply: str, *,
                     message: Any = None, chat: Any = None,
                     question: str = "",
                     is_owner: bool = False) -> tuple[str | None, bool]:
    """Generic digest/repair pass for ``DIGEST_PASS_KINDS`` (H-1).

    Returns ``(digested_or_None, attempted)``. ``attempted`` is False
    when the pass never ran (wrong kind, no brain, no model) — the
    caller keeps the raw reply silently. When attempted and the brain
    fails / quotes the raw output verbatim, the caller keeps the raw
    reply plus :func:`digest_failed_note`.
    """
    if not digest_applies(kind, reply, context,
                          mode="needs_brain"):
        return None, False
    if brain_gate_mode(context) != "enforce":
        return None, False
    brain = getattr(runtime, "brain", None) if runtime is not None else None
    if brain is None or not hasattr(brain, "generate_with_tools"):
        return None, False
    if not brain_available(context):
        return None, False
    try:
        prompt = (
            "Digest/repair the handler output below into the answer: "
            "read it, extract what it means, and rework it into a "
            "reply in your own words. Never quote a raw line verbatim. "
            "If it does not answer the question, say so plainly "
            "instead of inventing an answer.\n\n"
            f"Question/command: {(question or kind).strip()}\n\n"
            f"Handler output:\n{reply}")
        digest_message = _digest_message(
            prompt, message=message, chat=chat)
        # No message = no owner standing (fail closed); a group
        # message keeps the answer in the room on public caps.
        private = _private_audience(
            is_owner if message is not None else False,
            digest_message.chat)
        result = brain.generate_with_tools(
            digest_message, context_lines=[reply], is_owner=private,
            restricted_grant="digest")
    except Exception as exc:  # noqa: BLE001 - a failed pass never sinks the turn
        from ...core.errors import record_failure
        record_failure("brain_dispatch.apply_brain_pass", exc)
        return None, True
    answer = (getattr(result, "answer", "") or "").strip()
    if not answer:
        return None, True
    if contains_verbatim(answer, [reply]):
        _log.warning("brain_dispatch: digest pass quoted raw output verbatim (%s)", kind)
        return None, True
    return answer, True


# ── the digest pass ──────────────────────────────────────────────────

def _normalize(text: str) -> str:
    return " ".join((text or "").split()).lower()


def contains_verbatim(text: str, sources: list[str]) -> bool:
    """True when *text* quotes any ≥60-char stretch of a source verbatim.

    The digest rule: the brain reads and digests a source line, it
    never dumps the raw line as the output. A short shared phrase is
    not a quote; a 60-char stretch is.
    """
    haystack = _normalize(text)
    if not haystack:
        return False
    for source in sources:
        needle = _normalize(source)
        if len(needle) < _VERBATIM_WINDOW:
            if needle and needle in haystack:
                return True
            continue
        for start in range(0, len(needle) - _VERBATIM_WINDOW + 1, 30):
            if needle[start:start + _VERBATIM_WINDOW] in haystack:
                return True
    return False


def no_model_note(kind: str) -> str:
    """The honest note for a needs-brain turn with no model up (option A).

    Names what's missing and what the solid part is — never silence,
    never a faked answer, never mock text.
    """
    if kind in ("wisdom", "wis"):
        return ("no model is up right now, so I can't digest these into "
                "an answer — the brain's part is missing. Here are the "
                "passages themselves, undigested; read the full texts "
                "with the links below.")
    if kind == "motivation":
        return ("no model is up right now, so I can't digest this into "
                "a piece in my voice — the brain's part is missing. "
                "Here is the passage itself, undigested.")
    return ("no model is up right now, so the brain's part is missing — "
            "here's the solid part I can give you without it.")


def digest_failed_note() -> str:
    """The honest note when the brain was up but the digest failed."""
    return ("the brain couldn't turn these passages into an answer — "
            "here they are undigested instead, with their sources.")


def digest_passages(brain: Any, chat: Any, *, question: str,
                    passages: list[Any], is_owner: bool = False,
                    message: Any = None,
                    ) -> str | None:
    """Digest retrieved passages into an answer, via the existing loop.

    Routes the question + passages through
    ``PartnerBrain.generate_with_tools`` — the existing tool-calling
    loop, no new invocation mechanism. The brain reads each passage,
    extracts what it means, and reworks it into an answer in its own
    words; a passage is never quoted verbatim and sources are cited
    as ``[work — section]``. Returns the digested answer, or None
    when the loop errored, answered empty, or quoted a passage twice
    (one stricter retry, then the caller falls back deterministically
    with an honest note — the step fails, never the turn).
    """
    if brain is None or not passages:
        return None

    snippets = [(getattr(p, "snippet", "") or "") for p in passages]
    numbered = []
    for i, p in enumerate(passages, 1):
        work = getattr(p, "work", "") or ""
        section = getattr(p, "section", "") or ""
        numbered.append(f"[{i}] {work} — {section}: "
                        f"{(getattr(p, 'snippet', '') or '').strip()}")
    base_instruction = (
        "Answer the question below by DIGESTING the passages: read each "
        "one, extract what it means, and rework it into an answer in "
        "your own words so the message lands. Never quote a passage "
        "verbatim — no raw line is the output. Cite the passages you "
        "drew on as [work — section]. If the passages do not answer "
        "the question, say so plainly instead of inventing an answer.")
    prompt = (f"{base_instruction}\n\nQuestion: {question.strip()}\n\n"
              f"Passages:\n" + "\n".join(numbered))
    for attempt in range(2):
        text = prompt if attempt == 0 else (
            f"{base_instruction} STRICT: do not reproduce any passage "
            f"text at all — paraphrase only.\n\nQuestion: "
            f"{question.strip()}\n\nPassages:\n" + "\n".join(numbered))
        try:
            digest_message = _digest_message(
                text, message=message, chat=chat)
            private = _private_audience(
                is_owner if message is not None else False,
                digest_message.chat)
            result = brain.generate_with_tools(
                digest_message, context_lines=numbered,
                is_owner=private, restricted_grant="digest")
        except Exception as exc:  # noqa: BLE001 - a failed digest never sinks the turn
            from ...core.errors import record_failure
            record_failure("brain_dispatch.digest_passages", exc)
            return None
        answer = (getattr(result, "answer", "") or "").strip()
        if not answer:
            return None
        if not contains_verbatim(answer, snippets):
            return answer
        _log.warning("brain_dispatch: digest quoted a passage verbatim "
                     "(attempt %d)", attempt + 1)
    return None
