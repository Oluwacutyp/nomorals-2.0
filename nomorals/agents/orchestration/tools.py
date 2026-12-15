"""Tool adapter — exposes Devon's registry tools to the agentic loop.

Does NOT create new tools. Wraps the existing ToolRegistry so the loop's
think step can see what's available and the act step can call them with
capability gating and audit trail intact.

Tool selection is relevance-ranked: the think step sees the tools most
relevant to the current task first, so all 100+ registered tools stay
reachable instead of being cut off by an alphabetical cap.
"""

from __future__ import annotations

import json
import re
from typing import Any

from ...core.limits import register_cap
from ...core.logging_setup import get_logger, scrub_secrets
from ...core.policy import CapabilitySet
from ...core.result import Outcome

_log = get_logger(__name__)

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_STOP_TOKENS = frozenset(
    "a an the to for of on in is it my me i you and or do does with at be "
    "please can could would should will just get set make have has had this "
    "that what when how".split()
)
#: Most tool calls run in parallel through the registry's
#: ``call_many`` (profile ``max_parallel`` wins when set).
#: Registered cap (slice 27); 0 = run every call in parallel
#: (``min(0, n)`` would hand ``call_many`` zero workers).
_MAX_PARALLEL_CALLS = register_cap(
    "NM_AGENTS_ORCHESTRATION_MAX_PARALLEL_CALLS",
    8,
    area="agents",
    what="most tool calls run in parallel by the orchestrator (0 = unlimited)",
)

#: Dict keys whose values are treated as secrets for audit scrubbing.
#: Matched as a whole key segment (snake_case / kebab-case / camelCase
#: aware) so "monkey" or "keyboard" are NOT redacted.
_SECRET_KEY_RE = re.compile(
    r"(?i)(?:^|[^a-z0-9])(password|passwd|pwd|secret|token|api[_-]?key|"
    r"apikey|client[_-]?secret|private[_-]?key|access[_-]?token|"
    r"refresh[_-]?token|auth[_-]?token)(?:[^a-z0-9]|$)"
)

_SCRUBBED_VALUE = "[REDACTED]"


def _scrub_audit_text(text: Any) -> str:
    """Scrub secret-shaped content from audit-bound text. Never raises."""
    try:
        from ...core.text import strip_ansi
        return strip_ansi(scrub_secrets(str(text)))
    except Exception:  # noqa: BLE001 — auditing never breaks a tool call
        try:
            return str(text)
        except Exception:  # noqa: BLE001
            return ""


def _scrub_audit_name(name: Any) -> str:
    """Scrub a tool name for audit records. Never raises."""
    try:
        text = name if isinstance(name, str) else str(name)
    except Exception:  # noqa: BLE001
        return ""
    return _scrub_audit_text(text)


def _scrub_audit_value(value: Any) -> Any:
    """Recursively scrub secret-shaped strings inside an audit value.

    Dict keys that look like credential names (password, api_key, token,
    …) have their whole value redacted; other strings go through
    :func:`scrub_secrets` so embedded shapes (``Bearer …``, ``sk-…``,
    ``password=hunter2``) are caught too. Containers are rebuilt — the
    input is never mutated.
    """
    if isinstance(value, str):
        return scrub_secrets(value)
    if isinstance(value, dict):
        return {
            k: (_SCRUBBED_VALUE if _SECRET_KEY_RE.search(str(k))
                else _scrub_audit_value(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_scrub_audit_value(v) for v in value]
    if isinstance(value, tuple):
        return tuple(_scrub_audit_value(v) for v in value)
    return value


def _scrub_audit_args(args: dict[str, Any] | None) -> dict[str, Any]:
    """Scrubbed COPY of tool-call args for audit records.

    Secret-shaped values become ``[REDACTED]`` markers. The input dict is
    never mutated: the live tool call still receives the real values —
    tools may legitimately need credentials via args (e.g. the
    ``http_api`` connector's ``token`` param) — while anything persisted
    (step records, memory snapshots, audit trails) only ever sees the
    scrubbed copy. Never raises.
    """
    try:
        if not isinstance(args, dict):
            return {}
        return _scrub_audit_value(args)
    except Exception:  # noqa: BLE001 — auditing never breaks a tool call
        return {}


def _tokens(text: str) -> list[str]:
    return _TOKEN_RE.findall((text or "").lower())


def _relevance_score(schema: dict[str, Any], query_tokens: list[str]) -> float:
    """Score how relevant a tool is to the query tokens.

    Name matches weigh most, description matches less. Deterministic and
    cheap — no model call needed.
    """
    name = str(schema.get("name", ""))
    desc = str(schema.get("description", "") or "")
    name_tokens = set(_tokens(name.replace("_", " ")))
    desc_tokens = set(_tokens(desc))
    score = 0.0
    for tok in query_tokens:
        if tok in _STOP_TOKENS or len(tok) < 3:
            continue
        if tok in name_tokens:
            score += 3.0
        elif any(
            (tok in nt or nt in tok)
            for nt in name_tokens
            if len(nt) >= 3
        ):
            score += 1.5
        if tok in desc_tokens:
            score += 1.0
    return score


class ToolAdapter:
    """Bridge between the ReAct loop and Devon's ToolRegistry.

    - ``describe()`` → compact tool listing for the think prompt.
    - ``call(name, args)`` → registry call with audit + capability checks.
    """

    def __init__(
        self,
        registry: Any,
        *,
        actor: str = "owner-loop",
        capabilities: CapabilitySet | None = None,
        max_tools_in_prompt: int | None = None,
        idempotency_scope: str = "",
    ) -> None:
        from ...core.profiles import profile_value
        self.registry = registry
        self.actor = actor
        self.capabilities = capabilities or CapabilitySet.all()
        #: Scope naming the run these calls belong to (set by
        #: AgenticLoop.run from the LoopMemory's durable run_id). When
        #: non-empty, every call derives a registry idempotency key
        #: from it, so a resumed run re-issuing an identical call
        #: replays the recorded result instead of re-applying the
        #: effect. Empty → unkeyed (no run identity to name).
        self.idempotency_scope = str(idempotency_scope or "")
        self._key_support: bool | None = None
        self.max_tools_in_prompt = (
            max_tools_in_prompt if max_tools_in_prompt is not None
            else int(profile_value("max_tools_in_prompt", 40))
        )

    def _registry_takes_keys(self) -> bool:
        """True when the registry's ``call`` declares an explicit
        ``idempotency_key`` parameter (the real ToolRegistry does).

        The key is passed ONLY then: a registry-shaped double whose
        ``call(**kwargs)`` forwards kwargs into the tool function
        would otherwise receive the key as a bogus tool argument.
        """
        if self._key_support is None:
            import inspect

            try:
                params = inspect.signature(self.registry.call).parameters
                self._key_support = "idempotency_key" in params
            except (TypeError, ValueError):
                self._key_support = False
        return self._key_support

    def _key_for(self, name: str, args: dict[str, Any]) -> str:
        if not self.idempotency_scope or not self._registry_takes_keys():
            return ""
        from ...core.idempotency_keys import derive_idempotency_key

        return derive_idempotency_key(self.idempotency_scope, name, args)

    # ── for the think prompt ─────────────────────────────────────────

    def _schemas(self) -> list[dict[str, Any]]:
        try:
            schemas = self.registry.schemas(capabilities=self.capabilities)
        except Exception as exc:
            _log.debug("tools._schemas failed", exc_info=True)
            schemas = []
        return [s for s in schemas if isinstance(s, dict) and s.get("name")]

    def describe(self) -> str:
        """Compact tool listing, formatted for weaker models.

        One line per tool: name(params): description. Capped so the
        prompt stays small.
        """
        return self.describe_for("", limit=self.max_tools_in_prompt)

    def describe_for(self, query: str, limit: int | None = None) -> str:
        """Tool listing ranked by relevance to ``query``.

        The most relevant tools come first, so the think step always sees
        the tools that matter for the current task — every registered tool
        stays reachable regardless of registry size.
        """
        limit = self.max_tools_in_prompt if limit is None else limit
        schemas = self._schemas()
        if query and query.strip():
            qtokens = _tokens(query)
            scored = [(_relevance_score(s, qtokens), s) for s in schemas]
            # Stable: relevance desc, then name asc for ties
            scored.sort(key=lambda p: (-p[0], str(p[1].get("name", ""))))
            ordered = [s for _, s in scored]
        else:
            ordered = schemas
        lines = []
        for schema in ordered[:limit]:
            params = schema.get("parameters") or {}
            if isinstance(params, dict):
                param_names = ", ".join(params.keys())
            else:
                param_names = str(params)
            desc = (schema.get("description") or "")[:120]
            lines.append(f"- {schema['name']}({param_names}): {desc}")
        if len(ordered) > limit:
            lines.append(
                f"… and {len(ordered) - limit} more tools "
                "(ranked lower for this task)"
            )
        return "\n".join(lines) if lines else "(no tools available)"

    def has(self, name: str) -> bool:
        return self.registry.get(name) is not None

    # ── for the act step ─────────────────────────────────────────────

    def call(self, name: str, args: dict[str, Any] | None) -> tuple[bool, str]:
        """Call a tool through the registry.

        Returns (success, observation_text). Failures are returned as
        text, never raised — the loop decides how to recover.
        """
        args = args or {}
        if not isinstance(args, dict):
            return False, f"tool args must be an object, got {type(args).__name__}"
        if not self.has(name):
            return False, f"unknown tool {_scrub_audit_name(name)!r}"

        # A key already on the args (call_many pre-derives per call so
        # its serial fallback lands on the SAME key) wins; otherwise
        # derive from this adapter's run scope. The key goes to the
        # registry as call()'s explicit parameter — never inside the
        # tool's argument dict.
        merged = dict(args)
        key = merged.pop("idempotency_key", None) or self._key_for(
            name, merged)
        try:
            if key:
                outcome: Outcome = self.registry.call(
                    name,
                    actor=self.actor,
                    capabilities=self.capabilities,
                    idempotency_key=key,
                    **merged,
                )
            else:
                outcome = self.registry.call(
                    name,
                    actor=self.actor,
                    capabilities=self.capabilities,
                    **merged,
                )
        except Exception as exc:  # noqa: BLE001 — registry should not raise, but be safe
            return False, (
                f"tool {_scrub_audit_name(name)} raised unexpectedly: "
                f"{_scrub_audit_text(exc)}"
            )

        if outcome.ok:
            return True, self._format_result(outcome.value)
        err = outcome.error
        msg = getattr(err, "message", None) or str(err)
        # Scrub before returning: error text can echo secret-shaped args,
        # and this observation lands in the persisted audit trail.
        return False, (
            f"tool {_scrub_audit_name(name)} failed: {_scrub_audit_text(msg)}"
        )

    def call_many(
        self, calls: list[tuple[str, dict[str, Any]]]
    ) -> list[tuple[bool, str]]:
        """Call several tools, in parallel when the registry supports it.

        ``calls`` is a list of (tool_name, args). Returns a
        ``(success, observation)`` pair per call, in the same order.
        Failures are returned as text, never raised.
        """
        normed: list[tuple[str, dict[str, Any]]] = []
        for name, args in calls:
            name = str(name or "").strip()
            if not isinstance(args, dict):
                args = {}
            key = self._key_for(name, args)
            if key:
                # The registry's call_many forwards per-call kwargs to
                # call(), where idempotency_key binds as the parameter.
                args = dict(args)
                args["idempotency_key"] = key
            normed.append((name, args))
        if not normed:
            return []

        outcomes: list[Outcome] | None = None
        call_many_fn = getattr(self.registry, "call_many", None)
        if callable(call_many_fn):
            from ...core.profiles import profile_value
            _max_par = int(profile_value("max_parallel", _MAX_PARALLEL_CALLS))
            try:
                outcomes = call_many_fn(
                    normed,
                    # Slice 27: 0 = no parallelism cap — every call
                    # runs in parallel instead of zero workers.
                    max_workers=(min(_max_par, len(normed))
                                 if _max_par else len(normed)),
                    actor=self.actor,
                    capabilities=self.capabilities,
                )
            except Exception:  # noqa: BLE001 — fall back to serial
                outcomes = None
        if outcomes is None:
            # Registry without call_many (or it errored): serial fallback
            # through the audited single-call path.
            return [self.call(name, args) for name, args in normed]

        results: list[tuple[bool, str]] = []
        for (name, _args), outcome in zip(normed, outcomes):
            clean_name = _scrub_audit_name(name)
            if outcome is None:
                results.append((False, f"tool {clean_name} returned no outcome"))
            elif outcome.ok:
                results.append((True, self._format_result(outcome.value)))
            else:
                err = outcome.error
                msg = getattr(err, "message", None) or str(err)
                results.append(
                    (False, f"tool {clean_name} failed: {_scrub_audit_text(msg)}")
                )
        return results

    @staticmethod
    def _format_result(value: Any) -> str:
        if value is None:
            return "(no output)"
        if isinstance(value, str):
            return value
        try:
            text = json.dumps(value, default=str)
        except Exception:  # noqa: BLE001
            text = str(value)
        return text


class CodeAdapter:
    """Expose the tool registry as Python functions for code-first calls.

    Each tool becomes ``name(**kwargs) -> str`` — the observation text.
    Capability gating and confirmations still apply because every call
    routes through ``ToolAdapter.call()``.
    """

    def __init__(self, adapter: ToolAdapter) -> None:
        self.adapter = adapter

    def namespace(self) -> dict[str, Any]:
        """{tool_name: callable} for the safe code runner."""
        ns: dict[str, Any] = {}
        for schema in self.adapter._schemas():
            name = schema.get("name")
            if not name or not name.isidentifier():
                continue
            ns[name] = self._make_fn(name)
        return ns

    def _make_fn(self, name: str) -> Any:
        def tool_fn(**kwargs: Any) -> str:
            ok, obs = self.adapter.call(name, kwargs)
            return obs
        tool_fn.__name__ = name
        return tool_fn

    def describe_code(self, limit: int = 30) -> str:
        """Tool signatures formatted for the code-mode think prompt."""
        lines = []
        for schema in self.adapter._schemas()[:limit]:
            name = schema.get("name", "")
            if not name.isidentifier():
                continue
            params = schema.get("parameters") or {}
            if isinstance(params, dict):
                sig = ", ".join(f"{k}=..." for k in params.keys())
            else:
                sig = "..."
            desc = (schema.get("description") or "")[:80]
            lines.append(f"def {name}({sig}) -> str:  # {desc}")
        return "\n".join(lines) if lines else "(no tools available)"
