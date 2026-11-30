"""Brain-in-front-of-dispatch: the seam between commands and the brain.

Every slash command passes through one gate in
``_handle_control_inner`` (``nomorals/agents/partner/runtime.py``)
before the 446-branch dispatch chain. The gate classifies the command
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
import textwrap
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
})

#: Brain-adjacent kinds (survey §3): handlers that already route
#: through the brain — the gate passes the brain through, it does not
#: add a second pass.
BRAIN_ADJACENT_KINDS = frozenset({
    "swarm", "swarm_build", "devon", "mode", "mind",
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
    mapping: dict[str, str] = {}
    try:
        tree = ast.parse(textwrap.dedent(path.read_text(encoding="utf-8")))
    except (OSError, SyntaxError) as exc:
        _log.warning("brain_dispatch: cannot parse runtime.py: %s", exc)
        return dict(_KIND_HANDLERS_CACHE or {})
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef) \
                or node.name != "_handle_control_inner":
            continue
        for stmt in node.body:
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
    _KIND_HANDLERS_CACHE = mapping
    _KIND_HANDLERS_MTIME = mtime
    return mapping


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
    """The first ``self._control_*`` (or module-function) call in a branch."""
    for node in ast.walk(stmt):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute) \
                and isinstance(func.value, ast.Name) \
                and func.value.id == "self":
            return func.attr
        if isinstance(func, ast.Name):
            return func.id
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
    """True when the router serves only mock providers (or none at all).

    Mock is a stand-in, never a brain: a mock-only router must never
    satisfy a needs-brain consult.
    """
    router = getattr(context, "router", None) if context is not None else None
    if router is None:
        return True
    try:
        names = list(router.providers)
    except Exception:  # noqa: BLE001 - an unreadable router is no brain
        return True
    if not names:
        return True
    return all(str(n).lower() in _MOCK_PROVIDER_NAMES for n in names)


def brain_available(context: Any) -> bool:
    """True when a real (non-mock) model is up behind the router."""
    return not model_is_mock(context)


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
    # Rule 3: the handler invokes a needs-brain tool by literal name.
    try:
        tree = ast.parse(_dedent_source(inspect.getsource(handler)))
    except (OSError, TypeError, SyntaxError):
        tree = None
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
    decision = classify_handler(handler, registry=registry)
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
    """
    if registry is None:
        registry = getattr(context, "tools", None) \
            if context is not None else None
    handler_name = dispatch_kind_handlers().get(kind, "")
    handler = resolve_handler(handler_name) if handler_name else None
    decision = classify_command(kind, handler, registry=registry)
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
    if registry is not None:
        try:
            needs = bool(registry.derived_needs_brain(tool))
        except Exception:  # noqa: BLE001 - one bad tool never sinks the gate
            needs = False
    reason = (f"job invokes needs-brain tool {tool!r}" if needs else
              f"job tool {tool!r} is standalone")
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
    intent has no slash twin (chat, multi, drive, browse, build, ...)
    and the gate has nothing to front — CoreMind's hands run as
    today. No route table: the intent kinds that have a twin ARE the
    twin, and the rest have no slash handler to map to.
    """
    kind = getattr(intent, "kind", "") or ""
    if kind and kind in dispatch_kind_handlers():
        return kind
    return None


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
                    passages: list[Any], is_owner: bool = True,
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
    from ...social.chat.base import ChatMessage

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
            message = ChatMessage(chat=chat, incoming=True, text=text)
            result = brain.generate_with_tools(
                message, context_lines=numbered, is_owner=is_owner)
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
