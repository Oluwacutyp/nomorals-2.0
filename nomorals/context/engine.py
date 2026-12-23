"""ContextEngine: token-budgeted assembly of model-call context.

The engine assembles the canonical sections — system, user profile, project,
mission state, artifacts (summaries + provenance links), tools (manifests),
history — then fits them to a :class:`ContextBudget` and compresses each
survivor.  Load-bearing content (acceptance criteria, required artifacts,
active mission state) is pinned and never dropped.

Assembly ordering modes (``ordering``):

* ``"priority"`` — canonical order (system, mission, memory, artifacts,
  tools, project, user, history).  The default; byte-stable with history.
* ``"cache"`` — stable sections first, volatile tail last.  Keeps the
  provider prompt-cache prefix byte-identical across calls so cache hits
  survive turn-to-turn growth.
* ``"rot"`` — load-bearing sections first, then the rest by priority, with
  the pinned key facts echoed in a compact footer.  Mitigates the
  "lost in the middle" attention decay (primacy + recency dominate).

Every input is duck-typed: missions may be dataclasses or dicts, artifacts
may be :class:`nomorals.storage.artifacts.Artifact` or plain dicts, tools may
be a :class:`nomorals.tools.registry.ToolRegistry` or a plain list.  The
package never imports above its own layer; shapes are structural, not nominal.
"""

from __future__ import annotations

import contextvars
import copy as _copy
import hashlib
import math
import os
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .budget import ContextBudget
from .cache import CachePlan, cache_plan, stable_fingerprint
from .compress import (
    Summarizer,
    _truncate_to,
    compress_section,
    extractive_summary,
)
from .scope import ContextScope, filter_sections, record_visible
from .sections import (
    Section,
    priority_for,
    scoped_token_counter,
    token_count,
    try_tiktoken_counter,
)

__all__ = [
    "BuiltContext",
    "ContextEngine",
    "DEFAULT_PREAMBLE",
    "ORDERING_MODES",
]

DEFAULT_PREAMBLE = (
    "You are Devon, a universal agent OS. Be direct, capable, and precise. "
    "Use the tools and context below; never invent facts the context does not support."
)

#: Assembly ordering modes accepted by :meth:`ContextEngine.build`.
ORDERING_MODES = ("priority", "cache", "rot")


def _get(obj: Any, name: str, default: Any = None) -> Any:
    """Attribute-or-key access for duck-typed mission/step/artifact shapes."""
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _env_cap(name: str, default: int) -> int:
    """Read an ``NM_CONTEXT_*`` cap from the environment *at call time*.

    Direct ``os.environ`` reads (no settings layer, no caching) so the
    operator can change caps without restarting or rebuilding the engine.
    Unparseable values fall back to ``default``.  For most caps ``0``
    means unlimited; the exceptions are documented at their call sites.
    """
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _resolve_cap(param: int | None, env_name: str, default: int) -> int:
    """Explicit param wins; otherwise env at call time; else default."""
    return param if param is not None else _env_cap(env_name, default)


def _capped(items: list, cap: int) -> list:
    """First ``cap`` items; ``cap == 0`` means unlimited, negative = none."""
    if cap == 0:
        return list(items)
    return list(items[: max(0, cap)])


def _capped_text(text: str, cap: int) -> str:
    """``text`` truncated to ``cap`` chars; ``cap == 0`` means unlimited."""
    if cap == 0:
        return text
    return text[: max(0, cap)]


def _sparkbar(ratio: float, width: int = 16) -> str:
    filled = max(0, min(width, int(round(ratio * width))))
    return "█" * filled + "░" * (width - filled)


@dataclass
class BuiltContext:
    """The result of one :meth:`ContextEngine.build` call."""

    text: str
    sections: list[Section] = field(default_factory=list)
    total_tokens: int = 0
    over_budget: bool = False
    budget_total: int = 0
    dropped: list[str] = field(default_factory=list)
    truncated: list[str] = field(default_factory=list)
    #: section name -> ``keep`` strings absent from the source content
    #: (still pinned into the output, but reported — never silent).
    missing_keep: dict[str, list[str]] = field(default_factory=dict)
    #: sections whose pinned ``keep`` text alone exceeded their allocation.
    over_allocation: list[str] = field(default_factory=list)
    #: tokens by which load-bearing content alone exceeded the total
    #: budget (0 when it fit).  Nonzero always implies ``over_budget``.
    load_bearing_overrun: int = 0
    #: the engine's instance token counter, so report/dashboard token
    #: counts stay consistent with the build that produced this context.
    token_counter: Callable[[str], int] | None = field(
        default=None, repr=False, compare=False)

    #: Free-form build metadata: ordering mode, cache fingerprints,
    #: compaction boundary info, rot analysis, ...
    meta: dict[str, Any] = field(default_factory=dict)

    def report(self) -> dict[str, Any]:
        with scoped_token_counter(self.token_counter):
            return {
                "total_tokens": self.total_tokens,
                "budget_total": self.budget_total,
                "over_budget": self.over_budget,
                "sections": [
                    {
                        "name": s.name,
                        "tokens": s.tokens,
                        "priority": s.priority,
                        "load_bearing": s.load_bearing,
                        "volatile": s.volatile,
                        "truncated": s.truncated,
                        "dropped": s.dropped,
                        "missing_keep": list(s.missing_keep),
                        "over_allocation": s.over_allocation,
                        "fingerprint": s.fingerprint(),
                    }
                    for s in self.sections
                ],
                "dropped": self.dropped,
                "truncated": self.truncated,
                "missing_keep": self.missing_keep,
                "over_allocation": self.over_allocation,
                "load_bearing_overrun": self.load_bearing_overrun,
                "meta": self.meta,
            }

    def section(self, name: str) -> Section | None:
        for section in self.sections:
            if section.name == name:
                return section
        return None

    def render_dashboard(self, *, style: str = "plain") -> str:
        """Styled budget dashboard for this built context.

        ``style`` is ``"plain"`` (ASCII) or ``"fancy"`` (unicode bars and
        markers; still no color codes, safe on any terminal).
        """
        with scoped_token_counter(self.token_counter):
            return self._render_dashboard(style=style)

    def _render_dashboard(self, *, style: str = "plain") -> str:
        fancy = style == "fancy"
        lines = []
        title = "Context dashboard" if not fancy else "◆ Context dashboard"
        lines.append(title)
        status = "OVER BUDGET" if self.over_budget else "within budget"
        lines.append(
            f"  tokens: ~{self.total_tokens} / {self.budget_total} ({status})"
        )
        ordering = self.meta.get("ordering", "?")
        lines.append(f"  ordering: {ordering}")
        lines.append("  " + "-" * 56)
        peak = max((s.tokens for s in self.sections), default=1)
        for section in self.sections:
            ratio = section.tokens / peak if peak else 0.0
            bar = _sparkbar(ratio) if fancy else "#" * max(1, int(round(ratio * 16)))
            flags: list[str] = []
            if section.load_bearing:
                flags.append("pinned")
            if section.truncated:
                flags.append("truncated")
            if section.volatile:
                flags.append("volatile")
            flag_text = f" [{', '.join(flags)}]" if flags else ""
            lines.append(
                f"  {section.name:<14} {bar} ~{section.tokens:>6}{flag_text}"
            )
        if self.dropped:
            lines.append(f"  dropped: {', '.join(self.dropped)}")
        if self.over_allocation:
            lines.append(
                f"  over allocation (pinned keep): "
                f"{', '.join(self.over_allocation)}")
        if self.missing_keep:
            lines.append(
                f"  missing keep (absent from source, pinned in): "
                f"{', '.join(sorted(self.missing_keep))}")
        if self.load_bearing_overrun:
            lines.append(
                f"  load-bearing overrun: +{self.load_bearing_overrun} tokens")
        rot = self.meta.get("rot") or {}
        buried = rot.get("buried") or []
        if buried:
            lines.append(f"  buried load-bearing: {', '.join(buried)}")
        fp = self.meta.get("stable_fingerprint")
        if fp:
            lines.append(f"  stable prefix fingerprint: {fp}")
        return "\n".join(lines)


class ContextEngine:
    """Assemble token-budgeted context for a model call."""

    def __init__(
        self,
        budget: ContextBudget | None = None,
        *,
        summarizer: Summarizer | None = None,
        system_preamble: str | None = None,
        token_counter: Callable[[str], int] | None = None,
        use_tiktoken: bool = False,
        ordering: str = "priority",
        include_skills: bool = False,
        goals_max: int | None = None,
        skills_route_limit: int | None = None,
        outputs_kept: int | None = None,
        output_chars: int | None = None,
        artifact_summary_chars: int | None = None,
        compact_keep_last_n: int | None = None,
        cache_breakpoints: int | None = None,
        echo_max_tokens: int | None = None,
    ) -> None:
        """Caps: explicit params win; ``None`` reads the matching
        ``NM_CONTEXT_*`` env var at call time (``0`` = unlimited where
        sensible); defaults are the historical values.  See ``build``.

        ``token_counter`` / ``use_tiktoken`` are instance-scoped: they are
        applied via a contextvar for the duration of each engine call and
        never mutate the module-global counter other engines rely on.

        ``include_skills`` defaults to False: the skills section is opt-in
        per engine or per ``build(include_skills=True)`` call, so plain
        context assembly has no skill-routing/journaling side effects.
        """
        self.budget = budget or ContextBudget.default()
        self.summarizer = summarizer
        self.system_preamble = system_preamble or DEFAULT_PREAMBLE
        self._token_counter: Callable[[str], int] | None = token_counter
        if self._token_counter is None and use_tiktoken:
            self._token_counter = try_tiktoken_counter()
        if ordering not in ORDERING_MODES:
            raise ValueError(
                f"unknown ordering {ordering!r} (modes: {', '.join(ORDERING_MODES)})")
        self.ordering = ordering
        self.include_skills = include_skills
        self._goals_max = goals_max
        self._skills_route_limit = skills_route_limit
        self._outputs_kept = outputs_kept
        self._output_chars = output_chars
        self._artifact_summary_chars = artifact_summary_chars
        self._compact_keep_last_n = compact_keep_last_n
        self._cache_breakpoints = cache_breakpoints
        self._echo_max_tokens = echo_max_tokens
        #: (library, loaded_ids, mission_id) awaiting journaling — written
        #: only if the skills section actually survives the budget.
        #: A contextvar, not an instance attribute: parallel builds on
        #: one engine (many rooms at once) must never journal each
        #: other's skill loads or lose their own.
        self._pending_skill_journal: contextvars.ContextVar = (
            contextvars.ContextVar(
                f"nm_context_skill_journal_{id(self)}", default=None))
        self._skillbook: Any = None

    # ── cap resolution (param > NM_CONTEXT_* env at call time > default) ──
    def _cap_goals_max(self, param: int | None = None) -> int:
        return _resolve_cap(
            param if param is not None else self._goals_max,
            "NM_CONTEXT_GOALS_MAX", 8)

    def _cap_skills_route_limit(self, param: int | None = None) -> int:
        return _resolve_cap(
            param if param is not None else self._skills_route_limit,
            "NM_CONTEXT_SKILLS_ROUTE_LIMIT", 2)

    def _cap_outputs_kept(self) -> int:
        return _resolve_cap(self._outputs_kept,
                            "NM_CONTEXT_OUTPUTS_KEPT", 3)

    def _cap_output_chars(self) -> int:
        return _resolve_cap(self._output_chars,
                            "NM_CONTEXT_OUTPUT_CHARS", 200)

    def _cap_artifact_summary_chars(self) -> int:
        return _resolve_cap(self._artifact_summary_chars,
                            "NM_CONTEXT_ARTIFACT_SUMMARY_CHARS", 240)

    def _cap_cache_breakpoints(self) -> int | None:
        if self._cache_breakpoints is not None:
            return self._cache_breakpoints
        return None  # cache_plan reads NM_CONTEXT_CACHE_BREAKPOINTS itself

    def _cap_echo_max_tokens(self) -> int:
        return _resolve_cap(self._echo_max_tokens,
                            "NM_CONTEXT_ECHO_MAX_TOKENS", 200)

    # ── public API ──────────────────────────────────────────────────────────
    def build(
        self,
        *,
        system: str | None = None,
        user_profile: Any = None,
        project: Any = None,
        mission: Any = None,
        artifacts: Any = None,
        tools: Any = None,
        goals: Any = None,
        history: Any = None,
        memory: Any = None,
        memory_query: str = "",
        budget: ContextBudget | None = None,
        extra_sections: list[Section] | None = None,
        ordering: str | None = None,
        tagged: bool = False,
        include_skills: bool | None = None,
        goals_max: int | None = None,
        skills_route_limit: int | None = None,
        scope: ContextScope | dict | None = None,
    ) -> BuiltContext:
        """Assemble, compress, budget, and render every requested section.

        Order matters: each section is first compressed to its allocation
        (slack from under-full or absent sections is redistributed to
        over-full ones by priority), and only then does
        :meth:`ContextBudget.fit` drop lowest-priority sections — and only
        if the compressed total still exceeds the budget.  Dropping whole
        sections on raw pre-compression sizes (the old order) threw away
        sections that would have fit compressed.

        ``include_skills`` (default: the engine's, itself default False)
        opts into skill routing; loads are journaled only when the skills
        section survives the budget.  ``goals_max`` /
        ``skills_route_limit`` override the ``NM_CONTEXT_*`` caps for this
        call (``0`` = unlimited).

        ``scope`` (a :class:`nomorals.context.scope.ContextScope` or
        scope dict) is the isolation gate: sections tagged via
        ``meta`` (``chat_key`` / ``owner_private``) and history
        entries tagged the same way are dropped unless the scope
        may see them — own-room only for group/gated/stranger,
        owner-private only in an owner ungated DM.  Untagged
        content is the caller's assertion it is in-scope.  The
        scope is stamped into ``built.meta["scope"]`` so snapshots
        carry their room and refuse cross-room restore.
        """
        budget = budget or self.budget
        ordering = ordering or self.ordering
        if ordering not in ORDERING_MODES:
            raise ValueError(
                f"unknown ordering {ordering!r} (modes: {', '.join(ORDERING_MODES)})")
        if include_skills is None:
            include_skills = self.include_skills

        with scoped_token_counter(self._token_counter):
            self._pending_skill_journal.set(None)
            scope_obj = (scope if isinstance(scope, ContextScope)
                         else ContextScope.from_dict(scope)
                         if scope is not None else None)
            sections = self._assemble_sections(
                system=system,
                user_profile=user_profile,
                project=project,
                mission=mission,
                artifacts=artifacts,
                tools=tools,
                goals=goals,
                history=history,
                memory=memory,
                memory_query=memory_query,
                extra_sections=extra_sections,
                include_skills=include_skills,
                goals_max=goals_max,
                skills_route_limit=skills_route_limit,
                scope=scope_obj,
            )
            scope_dropped: list[str] = []
            if scope_obj is not None:
                sections, scope_dropped = filter_sections(
                    sections, scope_obj)
            ordered = self._apply_ordering(sections, ordering)
            echo = self._echo_footer(ordered) if ordering == "rot" else ""

            # 1. Compress to allocation (with slack redistribution).
            self._compress_to_budget(ordered, budget, tagged=tagged,
                                     echo_tokens=token_count(echo))
            # 2. Only now drop, lowest priority first, if still over.
            survivors = budget.fit(ordered)

            dropped = [s.name for s in ordered if s.dropped]
            truncated = [s.name for s in survivors if s.truncated]
            missing_keep = {
                s.name: list(s.missing_keep)
                for s in ordered if s.missing_keep
            }
            over_allocation = [s.name for s in survivors if s.over_allocation]
            dropped_keep = {
                s.name: [k for k in s.keep if k]
                for s in ordered if s.dropped and any(s.keep)
            }
            if tagged:
                text = "\n\n".join(s.render_tagged() for s in survivors)
            else:
                text = "\n\n".join(s.render() for s in survivors)
            if echo and any(s.load_bearing for s in survivors):
                text += echo
            total = token_count(text)
            load_tokens = sum(s.tokens for s in survivors if s.load_bearing)
            # Computed locally, never read back from the (possibly
            # shared) budget object: parallel builds sharing one
            # budget must not report each other's overrun.
            load_overrun = max(0, load_tokens - budget.total)
            built = BuiltContext(
                text=text,
                sections=survivors,
                total_tokens=total,
                # Honest: over budget iff the rendered text actually is,
                # or load-bearing content alone exceeded the total.
                over_budget=total > budget.total or load_overrun > 0,
                budget_total=budget.total,
                dropped=dropped,
                truncated=truncated,
                missing_keep=missing_keep,
                over_allocation=over_allocation,
                load_bearing_overrun=load_overrun,
                token_counter=self._token_counter,
            )
            # Journal skill loads only for a skills section that survived:
            # a dropped (or never-requested) section must not record usage
            # the model never saw.
            journal = self._pending_skill_journal.get()
            self._pending_skill_journal.set(None)
            if journal is not None and any(
                    s.name == "skills" for s in survivors):
                library, loaded, mission_id = journal
                if mission_id:
                    try:
                        library.record_load(loaded, mission_id=mission_id)
                    except Exception:  # noqa: BLE001 - journaling never gates
                        pass
                built.meta["skills_loaded"] = list(loaded)
            if scope_obj is not None:
                built.meta["scope"] = scope_obj.to_dict()
                if scope_dropped:
                    built.meta["scope_dropped"] = scope_dropped
            built.meta["ordering"] = ordering
            built.meta["tagged"] = tagged
            built.meta["include_skills"] = include_skills
            built.meta["missing_keep"] = missing_keep
            built.meta["over_allocation"] = over_allocation
            built.meta["load_bearing_overrun"] = load_overrun
            if dropped_keep:
                built.meta["dropped_keep"] = dropped_keep
            built.meta["stable_fingerprint"] = stable_fingerprint(survivors)
            built.meta["cache_plan"] = cache_plan(
                survivors,
                max_breakpoints=self._cap_cache_breakpoints()).to_dict()
            built.meta["rot"] = self.rot_report_for(survivors, text)
            return built

    def _compress_to_budget(
        self,
        ordered: list[Section],
        budget: ContextBudget,
        *,
        tagged: bool,
        echo_tokens: int = 0,
    ) -> None:
        """Compress every section to its allocation, redistributing slack.

        Render overhead (section titles, the rot echo) is reserved up
        front so the rendered total — not just the content sum — fits.
        Slack from under-full and absent sections flows to over-full
        sections weighted by priority, so a lone oversized history can use
        the whole budget instead of being cut to its nominal share while
        the rest of the budget sits empty.  Load-bearing pinned ``keep``
        text that exceeds its allocation is accommodated by shrinking
        flexible caps first; if it still cannot fit, the section is
        flagged ``over_allocation`` and ``fit``/the report say so.
        """
        if not ordered:
            return
        overhead = echo_tokens
        for section in ordered:
            title = section.name.replace("_", " ").title()
            if tagged:
                overhead += token_count(
                    f'<section name="{section.name}">\n\n</section>')
            else:
                overhead += token_count(f"## {title}\n")
            if not section.content:
                overhead += token_count("(empty)")
        content_budget = max(0, budget.total - overhead)

        caps: dict[int, float] = {
            id(s): float(budget.allocation_for(s.name)) for s in ordered
        }
        raw: dict[int, int] = {}
        for section in ordered:
            absent = sum(token_count(k) for k in section.keep
                         if k and k not in section.content)
            raw[id(section)] = section.tokens + absent

        # If nominal caps already exceed the content budget (all sections
        # present, title overhead, allocation floors), scale them down
        # proportionally so compression alone can reach the budget.
        cap_total = sum(caps.values())
        if cap_total > content_budget and cap_total > 0:
            scale = content_budget / cap_total
            caps = {k: v * scale for k, v in caps.items()}

        # Accommodate load-bearing pinned text: shrink flexible caps to
        # free the excess before anyone gets dropped for it.
        keep_excess = 0.0
        for section in ordered:
            if section.load_bearing and section.keep:
                keep_tokens = token_count(section.keep_text())
                keep_excess += max(0.0, keep_tokens - caps[id(section)])
        if keep_excess > 0:
            flexible = [s for s in ordered if not s.load_bearing]
            flex_total = sum(caps[id(s)] for s in flexible)
            if flex_total > 0:
                shrink = min(keep_excess, flex_total)
                for section in flexible:
                    caps[id(section)] -= shrink * caps[id(section)] / flex_total

        # Redistribute slack (under-full + absent sections) to over-full
        # sections, weighted by priority, water-filling up to raw size.
        for _ in range(len(ordered) + 1):
            # Pinned keep text is a floor on actual usage even when it
            # exceeds the cap — slack must not be redistributed twice.
            used = sum(
                max(min(raw[id(s)], caps[id(s)]),
                    min(float(token_count(s.keep_text())), raw[id(s)]))
                if s.keep else min(raw[id(s)], caps[id(s)])
                for s in ordered)
            slack = content_budget - used
            hungry = [s for s in ordered if raw[id(s)] > caps[id(s)]]
            if slack <= 0 or not hungry:
                break
            weight_total = sum(max(1.0, s.priority) for s in hungry)
            progressed = False
            for section in hungry:
                share = slack * max(1.0, section.priority) / weight_total
                new_cap = min(float(raw[id(section)]),
                              caps[id(section)] + share)
                if new_cap > caps[id(section)]:
                    progressed = True
                caps[id(section)] = new_cap
            if not progressed:
                break

        for section in ordered:
            compress_section(
                section,
                max(0, int(caps[id(section)])),
                summarizer=self.summarizer,
                keep_tail=section.name == "history",
            )

    def preview(
        self,
        *,
        budget: ContextBudget | None = None,
        **kwargs: Any,
    ) -> str:
        """Show the budget table and cache plan *before* building.

        Assembles sections without fitting or compressing — the operator
        sees where tokens would go and whether the stable prefix is
        cache-safe, then calls :meth:`build` for real.
        """
        budget = budget or self.budget
        kwargs.setdefault("include_skills", self.include_skills)
        with scoped_token_counter(self._token_counter):
            self._pending_skill_journal.set(None)
            try:
                sections = self._assemble_sections(**kwargs)
            finally:
                # Preview is side-effect free: never journal skill loads.
                self._pending_skill_journal.set(None)
            ordered = self._apply_ordering(sections, self.ordering)
            parts = [budget.render_table(ordered, style="fancy"), "",
                     cache_plan(
                         ordered,
                         max_breakpoints=self._cap_cache_breakpoints(),
                     ).render(style="fancy")]
            return "\n".join(parts)

    def cache_plan_for(self, built: BuiltContext) -> CachePlan:
        """Compute the prompt-cache plan for an already-built context."""
        with scoped_token_counter(
                built.token_counter or self._token_counter):
            return cache_plan(
                built.sections,
                max_breakpoints=self._cap_cache_breakpoints())

    def rot_report_for(
        self, sections: list[Section], text: str | None = None
    ) -> dict[str, Any]:
        """Lost-in-the-middle analysis for assembled sections.

        For each load-bearing section, reports the percentile position of
        its content in the rendered text (0.0 = start, 1.0 = end).
        Sections landing in the 0.25–0.75 band are flagged ``buried`` —
        that is where attention decays.
        """
        rendered = text if text is not None else "\n\n".join(
            s.render() for s in sections if not s.dropped)
        total = max(1, len(rendered))
        positions: dict[str, float] = {}
        cursor = 0
        for section in sections:
            if section.dropped:
                continue
            block = section.render()
            idx = rendered.find(block, cursor)
            if idx >= 0:
                cursor = idx + len(block)
                mid = idx + len(block) / 2
                positions[section.name] = round(mid / total, 3)
        buried = [
            name for name, pos in positions.items()
            if 0.25 <= pos <= 0.75
            and (next((s for s in sections if s.name == name), None)
                 or Section(name=name)).load_bearing
        ]
        return {"positions": positions, "buried": buried}

    def compact_history(
        self,
        history: Any,
        *,
        keep_last_n: int | None = None,
        focus: str = "",
        boundary: dict[str, Any] | None = None,
        summary_tokens: int | None = None,
    ) -> tuple[list[tuple[str, str]], dict[str, Any]]:
        """Incrementally compact a history list with a boundary marker.

        Keeps the most recent ``keep_last_n`` entries verbatim and condenses
        the older span into one summary entry via the engine's summarizer
        (or :func:`extractive_summary` by default).  ``boundary`` is the
        ``boundary_info`` returned by a previous call: entries it already
        covered are never re-summarized — the new compaction resumes after
        the previous boundary, exactly like Claude Code's compact boundary.

        Returns ``(compacted_entries, boundary_info)``; the entries feed
        straight back into :meth:`build` as ``history=``.

        The boundary marker embedded in the returned entries is
        authoritative: a later call scans for the last ``[compact boundary]``
        marker and resumes after it, so an already-summarized span is never
        re-summarized.  ``boundary_info["end_index"]`` is the marker's
        position in the *returned* list.

        ``keep_last_n=None`` resolves from the constructor param, then
        ``NM_CONTEXT_COMPACT_KEEP_LAST_N`` at call time, then 6
        (``0`` keeps nothing verbatim).  ``summary_tokens`` (or
        ``NM_CONTEXT_COMPACT_SUMMARY_TOKENS``) bounds the summary; the
        default room is a quarter of the older span, min 64.  The summary
        is always enforced to its room — a summarizer that returns more
        (or a single-paragraph span the old extractive summary returned
        whole) is condensed further, never shipped oversized.
        """
        if keep_last_n is None:
            keep_last_n = _resolve_cap(
                self._compact_keep_last_n,
                "NM_CONTEXT_COMPACT_KEEP_LAST_N", 6)
        if keep_last_n < 0:
            raise ValueError("keep_last_n must be non-negative")
        with scoped_token_counter(self._token_counter):
            return self._compact_history(
                history, keep_last_n=keep_last_n, focus=focus,
                boundary=boundary, summary_tokens=summary_tokens)

    def _compact_history(
        self,
        history: Any,
        *,
        keep_last_n: int,
        focus: str,
        boundary: dict[str, Any] | None,
        summary_tokens: int | None,
    ) -> tuple[list[tuple[str, str]], dict[str, Any]]:
        entries = self._normalize_history(history)

        def _fingerprint(span: list[tuple[str, str]]) -> str:
            digest = hashlib.sha256()
            for role, text in span:
                digest.update(role.encode("utf-8"))
                digest.update(b"\x00")
                digest.update(text.encode("utf-8"))
                digest.update(b"\x01")
            return digest.hexdigest()[:24]

        # A boundary dict is trusted only when it provably belongs
        # to THIS entry list: a marker at end_index-1, or a prefix
        # fingerprint matching entries[:end_index].  A stale
        # boundary from another conversation used to silently skip
        # (never summarize, never drop) that many fresh entries.
        start = 0
        claimed = int((boundary or {}).get("end_index", 0) or 0)
        if 0 < claimed <= len(entries):
            marker_at_claim = (
                entries[claimed - 1][0] == "system"
                and "[compact boundary]" in entries[claimed - 1][1])
            claimed_fp = str((boundary or {}).get("fingerprint", ""))
            if marker_at_claim or (
                    claimed_fp
                    and claimed_fp == _fingerprint(entries[:claimed])):
                start = claimed
        # An embedded boundary marker is authoritative: resume after it.
        for idx, (role, text) in enumerate(entries):
            if role == "system" and "[compact boundary]" in text:
                start = idx + 1
        fresh = entries[max(0, start):]
        if len(fresh) <= keep_last_n:
            info = {
                "end_index": len(entries),
                "compacted": False,
                "summary_tokens": 0,
                "fingerprint": _fingerprint(entries),
                "at": time.time(),
            }
            return entries, info

        older = fresh[: len(fresh) - keep_last_n] if keep_last_n else fresh
        recent = fresh[len(fresh) - keep_last_n:] if keep_last_n else []
        older_text = "\n".join(f"[{role}] {text}" for role, text in older)
        room = _resolve_cap(summary_tokens,
                            "NM_CONTEXT_COMPACT_SUMMARY_TOKENS", 0)
        if room <= 0:
            room = max(64, sum(token_count(t) for _, t in older) // 4)
        summarizer = self.summarizer or extractive_summary
        try:
            summary = summarizer(older_text, room)
        except Exception:  # noqa: BLE001 - summarizer must never break this
            summary = extractive_summary(older_text, room)
        if token_count(summary) > room:
            # Enforce the room even if the summarizer overshot it.
            summary = extractive_summary(summary, room)
        if token_count(summary) > room:  # pragma: no cover - belt & braces
            summary = _truncate_to(summary, room)

        header = (
            f"[compact boundary] {len(older)} older entr"
            f"{'y' if len(older) == 1 else 'ies'} summarized "
            f"(~{token_count(summary)} tokens)"
        )
        if focus:
            header += f"; focus: {focus}"
        marker = ("system", f"{header}\n{summary}")
        compacted = entries[: max(0, start)] + [marker] + recent
        info = {
            "end_index": len(compacted) - len(recent),
            "fingerprint": _fingerprint(
                compacted[:len(compacted) - len(recent)]),
            "compacted": True,
            "summary_tokens": token_count(summary),
            "summary_room": room,
            "entries_summarized": len(older),
            "focus": focus,
            "at": time.time(),
        }
        return compacted, info

    def build_step_prompt(self, mission: Any, step: Any, *, rich: bool = False,
                          **kwargs: Any) -> str:
        """Prompt for one mission step.

        Default (``rich=False``) is the legacy-compatible assembly the
        missions runner has always used — byte-identical output.  With
        ``rich=True`` the step is assembled through the full budgeted engine
        (mission state, acceptance criteria, artifacts, tools, history).
        """
        if not rich:
            return _legacy_step_prompt(mission, step)
        outputs = (_get(mission, "state") or {}).get("outputs") or {}
        history = [(str(name), str(value)) for name, value in outputs.items()]
        step_goal = _get(step, "goal") or _get(step, "name") or ""
        system = (
            f"Current step: {_get(step, 'name') or 'step'}\n"
            f"Step goal: {step_goal}\n"
            "Execute this step now, using the mission context below."
        )
        built = self.build(
            system=system, mission=mission, history=history, **kwargs,
        )
        return built.text

    # ── assembly ────────────────────────────────────────────────────────────
    def _assemble_sections(
        self,
        *,
        system: str | None = None,
        user_profile: Any = None,
        project: Any = None,
        mission: Any = None,
        artifacts: Any = None,
        tools: Any = None,
        goals: Any = None,
        history: Any = None,
        memory: Any = None,
        memory_query: str = "",
        extra_sections: list[Section] | None = None,
        include_skills: bool = False,
        goals_max: int | None = None,
        skills_route_limit: int | None = None,
        scope: ContextScope | None = None,
    ) -> list[Section]:
        sections: list[Section] = [self._system_section(system)]
        if mission is not None:
            sections.append(self._mission_section(mission))
        if include_skills:
            skills_section = self._skills_section(
                mission, memory_query, route_limit=skills_route_limit)
            if skills_section is not None:
                sections.append(skills_section)
        if memory is not None:
            sections.append(self._memory_section(memory, memory_query))
        if artifacts:
            sections.append(self._artifacts_section(artifacts))
        if tools is not None:
            sections.append(self._tools_section(tools))
        goals_section = self._goals_section(goals, goals_max=goals_max)
        if goals_section is not None:
            sections.append(goals_section)
        if project is not None:
            sections.append(self._project_section(project))
        if user_profile is not None:
            sections.append(self._user_section(user_profile))
        if history:
            sections.append(self._history_section(history, scope=scope))
        if extra_sections:
            # Copy caller sections: compression/fit mutate in place,
            # and a section reused across builds (or rooms) must
            # never carry a previous build's truncation/drop state
            # — or its content decisions — into the next prompt.
            sections.extend(_copy.deepcopy(s) for s in extra_sections)
        return sections

    def _apply_ordering(
        self, sections: list[Section], ordering: str
    ) -> list[Section]:
        if ordering == "cache":
            # Stable prefix first (canonical order), volatile tail last:
            # byte-identical prefixes across calls keep prompt caches hot.
            stable = [s for s in sections if not s.volatile]
            volatile = [s for s in sections if s.volatile]
            return stable + volatile
        if ordering == "rot":
            # Load-bearing first (primacy), then the rest by priority;
            # the pinned key facts are echoed again at the tail (recency).
            bearing = [s for s in sections if s.load_bearing]
            rest = sorted(
                (s for s in sections if not s.load_bearing),
                key=lambda s: s.priority,
                reverse=True,
            )
            return bearing + rest
        return list(sections)  # "priority": canonical assembly order

    def _echo_footer(self, survivors: list[Section]) -> str:
        """Compact recency echo of pinned load-bearing facts."""
        pins: list[str] = []
        seen: set[str] = set()
        for section in survivors:
            if not section.load_bearing or section.dropped:
                continue
            for keep_str in section.keep:
                keep_str = keep_str.strip()
                if keep_str and keep_str not in seen:
                    seen.add(keep_str)
                    pins.append(keep_str)
        if not pins:
            return ""
        echo = "\n".join(pins)
        # Keep the echo cheap: NM_CONTEXT_ECHO_MAX_TOKENS (default 200,
        # 0 = unlimited).
        cap = self._cap_echo_max_tokens()
        if cap > 0 and token_count(echo) > cap:
            echo = _truncate_to(echo, cap)
        return "\n\n## Key facts (echo — do not lose sight of these)\n" + echo

    @staticmethod
    def _normalize_history(history: Any) -> list[tuple[str, str]]:
        if isinstance(history, str):
            return [("history", history)]
        entries: list[tuple[str, str]] = []
        for item in history:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                entries.append((str(item[0]), str(item[1])))
            elif isinstance(item, dict):
                role = str(item.get("role", "?"))
                text = str(item.get("content", item.get("text", "")))
                entries.append((role, text))
            else:
                entries.append(("history", str(item)))
        return entries

    # ── sections ────────────────────────────────────────────────────────────
    def _system_section(self, system: str | None) -> Section:
        text = system or self.system_preamble
        return Section(
            name="system",
            content=text,
            priority=priority_for("system"),
            load_bearing=True,
            keep=(text,),
        )

    def _skillbook_lazy(self) -> Any:
        """The process skillbook, built once per engine (guarded: a
        broken skillbook must never break context assembly)."""
        if self._skillbook is None:
            from ..skills.filebook import default_library

            self._skillbook = default_library()
        return self._skillbook

    def _skills_section(self, mission: Any, memory_query: str = "",
                        *, route_limit: int | None = None
                        ) -> Section | None:
        """Route the task text through the skill index and load the
        matching skill files on demand (the SKILLS router seam).

        Only called when the caller opted in (``include_skills=True``).
        Journaling is deferred: the load is recorded by :meth:`build`
        only if the skills section survives the budget, so a dropped
        section never records usage the model never saw.  Any failure
        returns ``None`` — skills enrich context, they never gate it.

        Routed docs load WHOLE: there is no local char ceiling here
        (power mode, owner directive 2026-11-10 — a hardcoded pool
        silently amputated skill docs before the engine's own budget
        layer ever saw them).  Overflow is governed by the caller's
        :class:`ContextBudget` in :meth:`build` (fit/compress), which
        is the assembly's declared budget seam.
        """
        goal = _get(mission, "goal") if mission is not None else ""
        query = " ".join(p for p in (str(goal or ""), memory_query or "")
                         if p).strip()
        if not query:
            return None
        try:
            library = self._skillbook_lazy()
            limit = self._cap_skills_route_limit(route_limit)
            # 0 = unlimited: route() slices [:max(0, limit)], so pass a
            # bound larger than any library instead of 0 (which is none).
            routed = library.route(
                query, limit=limit if limit > 0 else 1_000_000)
            if not routed:
                return None
            mission_id = str(_get(mission, "id") or "") \
                if mission is not None else ""
            parts: list[str] = []
            loaded: list[str] = []
            for doc, _score in routed:
                body = doc.body.strip()
                if not body:
                    continue
                parts.append(f"## {doc.header()}\n{body}")
                loaded.append(doc.id)
            if not loaded:
                return None
            # Deferred: build() journals this only if the section survives.
            self._pending_skill_journal.set((library, loaded, mission_id))
            return Section(
                name="skills",
                content="\n\n".join(parts),
                priority=priority_for("skills"),
                meta={"skill_ids": list(loaded)},
            )
        except Exception:  # noqa: BLE001 - enrichment, never a gate
            return None

    def _mission_section(self, mission: Any) -> Section:
        goal = _get(mission, "goal") or ""
        mid = _get(mission, "id") or ""
        status = _get(mission, "status") or ""
        criteria = _get(mission, "acceptance_criteria") or _get(mission, "acceptance") or []
        if isinstance(criteria, str):
            criteria = [criteria]
        required = _get(mission, "required_artifacts") or []
        if isinstance(required, str):
            required = [required]
        state = _get(mission, "state") or {}
        outputs = state.get("outputs") or {} if isinstance(state, dict) else {}

        header = f"Mission {mid} [{status}]: {goal}".strip()
        lines = [header]
        keep: list[str] = [header]
        if criteria:
            crit_block = "Acceptance criteria:\n" + "\n".join(
                f"- {c}" for c in criteria)
            lines.append(crit_block)
            keep.append(crit_block)
        if required:
            req_line = "Required artifacts: " + ", ".join(
                r if str(r).startswith("artifact://") else f"artifact://{r}"
                for r in required)
            lines.append(req_line)
            keep.append(req_line)
        plan = state.get("plan") if isinstance(state, dict) else None
        if plan:
            done = sum(1 for p in plan if isinstance(p, dict) and p.get("done"))
            lines.append(f"Plan: {len(plan)} steps, {done} done")
        if outputs:
            lines.append(f"Prior outputs: {len(outputs)} produced")
            # NM_CONTEXT_OUTPUTS_KEPT / NM_CONTEXT_OUTPUT_CHARS
            # (defaults 3 / 200; 0 = unlimited).  The legacy step prompt
            # keeps its own historical caps byte-for-byte.
            kept_cap = self._cap_outputs_kept()
            items = list(outputs.items())
            last = items if kept_cap == 0 else items[-max(0, kept_cap):] \
                if kept_cap > 0 else []
            chars_cap = self._cap_output_chars()
            for name, value in last:
                lines.append(
                    f"- {name}: {_capped_text(str(value), chars_cap)}")
        return Section(
            name="mission",
            content="\n".join(lines),
            priority=priority_for("mission"),
            load_bearing=True,
            keep=tuple(keep),
            meta={"mission_id": mid, "status": status},
        )

    def _memory_section(self, memory: Any, query: str) -> Section:
        """Build a memory section from a MemoryManager.

        Uses MemoryManager.build_context() so there's one unified path
        for memory → context (not a parallel implementation).
        """
        try:
            text = memory.build_context(query or "current task")
        except Exception:  # noqa: BLE001 - memory is best-effort, never breaks context
            text = ""
        return Section(
            name="memory",
            content=text,
            priority=priority_for("memory"),
            load_bearing=False,
        )

    def _artifacts_section(self, artifacts: Any) -> Section:
        lines: list[str] = []
        for art in artifacts:
            uri = _get(art, "uri") or f"artifact://{_get(art, 'id') or '?'}"
            atype = _get(art, "type") or ""
            creator = _get(art, "creator") or ""
            meta = _get(art, "metadata") or {}
            summary = (
                _get(art, "summary")
                or (meta.get("summary") if isinstance(meta, dict) else "")
                or (meta.get("description") if isinstance(meta, dict) else "")
                or ""
            )
            line = f"- {uri} ({atype}) by {creator or 'unknown'}"
            if summary:
                # NM_CONTEXT_ARTIFACT_SUMMARY_CHARS (default 240, 0 = all).
                line += ": " + _capped_text(
                    str(summary), self._cap_artifact_summary_chars())
            prov = _get(art, "provenance")
            derived = _get(prov, "derived_from") if prov is not None else None
            if derived:
                line += f" [derived from: {', '.join(str(d) for d in derived)}]"
            lines.append(line)
        return Section(
            name="artifacts",
            content="Artifact summaries (full content via artifact:// URIs):\n"
                    + "\n".join(lines),
            priority=priority_for("artifacts"),
        )

    def _tools_section(self, tools: Any) -> Section:
        content = ""
        # The grouped listing first (doc 18 P6; consumed since
        # public-surface fix 5): the context's tool view groups the
        # registry by actual state and carries each ToolSpec's
        # cancellation mechanism + lease declarations — the flat
        # prompt listing remains the fallback for registries
        # without grouping.
        if hasattr(tools, "grouped_listing"):
            try:
                content = str(tools.grouped_listing())
            except Exception:  # noqa: BLE001 - fall back below
                content = ""
        if not content and hasattr(tools, "prompt_listing"):
            try:
                content = str(tools.prompt_listing())
            except Exception:  # noqa: BLE001 - fall back to schemas below
                content = ""
        if not content and hasattr(tools, "schemas"):
            try:
                schemas = tools.schemas()
            except Exception:  # noqa: BLE001
                schemas = []
            content = "\n".join(
                f"- {s.get('name')}: {s.get('description', '')}"
                for s in schemas if isinstance(s, dict))
        if not content and isinstance(tools, (list, tuple)):
            parts = []
            for tool in tools:
                if isinstance(tool, dict):
                    parts.append(
                        f"- {tool.get('name')}: {tool.get('description', '')}")
                elif isinstance(tool, str):
                    parts.append(f"- {tool}")
                else:
                    parts.append(
                        f"- {_get(tool, 'name')}: {_get(tool, 'description', '')}")
            content = "\n".join(parts)
        if not content:
            content = str(tools)
        return Section(
            name="tools",
            content="Available tools:\n" + content,
            priority=priority_for("tools"),
        )

    #: Default cap on goal lines in the goals section — the snapshot
    #: supplier (goals.surface.goals_context_snapshot) already bounds
    #: by focus score; this cap keeps a hand-built snapshot honest.
    #: Overridable per engine/call or via NM_CONTEXT_GOALS_MAX (0 = all).
    _GOALS_SECTION_MAX = 8

    def _goals_section(self, goals: Any, *,
                       goals_max: int | None = None) -> Section | None:
        """The owner's user goals, grouped by class (WS2).

        ``goals`` is a snapshot: an iterable of entries (mappings or
        objects) shaped like
        ``goals.surface.goals_context_snapshot``'s output — title,
        goal_class / class_title, percent, basis, source, optional
        pace verdict / overdue flag — or a zero-arg callable
        returning one.  Entries render grouped by class with the
        progress basis attached verbatim: a measured number names
        its source, a manual one says self-reported — the brain
        must never mistake one for the other.  Bounded to the top
        ``_GOALS_SECTION_MAX`` entries.  Returns None when there
        are no goals (the section is present only when goals
        exist).  Any failure returns None — goals enrich context,
        they never gate it (the _skills_section discipline).
        """
        if goals is None:
            return None
        try:
            if callable(goals):
                goals = goals()
            entries = [e for e in (goals or []) if e is not None]
            if not entries:
                return None
            total = len(entries)
            shown = _capped(entries, self._cap_goals_max(goals_max))
            grouped: dict[str, list[str]] = {}
            order: list[str] = []
            for entry in shown:
                class_id = str(_get(entry, "goal_class")
                               or _get(entry, "class_id") or "general")
                class_title = str(_get(entry, "class_title") or class_id)
                if class_title not in grouped:
                    grouped[class_title] = []
                    order.append(class_title)
                title = str(_get(entry, "title") or "untitled goal")
                basis = str(_get(entry, "basis") or "self-reported")
                source = str(_get(entry, "source") or "")
                percent = _get(entry, "percent")
                if isinstance(percent, bool) or (
                        isinstance(percent, float)
                        and not math.isfinite(percent)):
                    percent = None  # nan/inf/bool is not a measurement
                if basis == "measured":
                    if percent is None:
                        reading = f"not measured yet (provider: {source})"
                    else:
                        reading = f"{float(percent):.0f}% (measured · {source})"
                else:
                    pct = float(percent) if percent is not None else 0.0
                    reading = f"{pct:.0f}% (self-reported)"
                line = f"- {title} — {reading}"
                pace = str(_get(entry, "pace") or "")
                if pace:
                    line += f" · pace: {pace.replace('_', ' ')}"
                if _get(entry, "overdue"):
                    line += " · overdue"
                grouped[class_title].append(line)
            lines = [
                "The owner's goals by class (progress basis shown: "
                "measured = computed by the class's organ from its "
                "real store; self-reported = the owner's own %):",
            ]
            for class_title in order:
                lines.append(f"{class_title}:")
                lines.extend(grouped[class_title])
            if total > len(shown):
                lines.append(f"(+{total - len(shown)} more goals not shown)")
            return Section(
                name="goals",
                content="\n".join(lines),
                priority=priority_for("goals"),
                meta={"goal_count": total,
                      "classes": list(order)},
            )
        except Exception:  # noqa: BLE001 - enrichment, never a gate
            return None

    def _project_section(self, project: Any) -> Section:
        if isinstance(project, str):
            content = project
        elif isinstance(project, dict):
            lines = [f"Project {project.get('name', '')}: "
                     f"{project.get('goal', '')}".strip()]
            state = project.get("state") or {}
            if isinstance(state, dict):
                entries_cap = _env_cap("NM_CONTEXT_PROJECT_ENTRIES_MAX", 8)
                chars_cap = _env_cap("NM_CONTEXT_PROJECT_VALUE_CHARS", 160)
                for key, value in _capped(list(state.items()), entries_cap):
                    lines.append(
                        f"- {key}: {_capped_text(str(value), chars_cap)}")
            content = "\n".join(lines)
        else:
            name = _get(project, "name") or ""
            goal = _get(project, "goal") or ""
            content = f"Project {name}: {goal}".strip()
        return Section(
            name="project",
            content=content,
            priority=priority_for("project"),
        )

    def _user_section(self, user_profile: Any) -> Section:
        if isinstance(user_profile, str):
            content = user_profile
        elif isinstance(user_profile, dict):
            lines = ["User profile:"]
            for key, value in user_profile.items():
                lines.append(f"- {key}: {value}")
            content = "\n".join(lines)
        else:
            content = str(user_profile)
        return Section(
            name="user_profile",
            content=content,
            priority=priority_for("user_profile"),
        )

    def _history_section(self, history: Any,
                         scope: ContextScope | None = None) -> Section:
        lines = ["Recent history (oldest to newest):"]
        if isinstance(history, str):
            lines.append(history)
        else:
            for item in history:
                if scope is not None and isinstance(item, dict) and (
                        "chat_key" in item or "owner_private" in item):
                    # Tagged history is gated by the scope rule:
                    # another room's line cannot enter however it
                    # was fetched.
                    if not record_visible(item, scope):
                        continue
                if isinstance(item, (list, tuple)) and len(item) == 2:
                    role, text = item
                    lines.append(f"- [{role}] {text}")
                elif isinstance(item, dict):
                    role = item.get("role", "?")
                    text = item.get("content", item.get("text", ""))
                    lines.append(f"- [{role}] {text}")
                else:
                    lines.append(f"- {item}")
        return Section(
            name="history",
            content="\n".join(lines),
            priority=priority_for("history"),
            volatile=True,
        )


def _legacy_step_prompt(mission: Any, step: Any) -> str:
    """The missions runner's original ad-hoc assembly, preserved exactly.

    ``Mission goal: ...`` / ``Current step: ...`` / ``Already produced: ...``
    — this is the compatibility path the runner's ``_step_prompt`` wrapper
    delegates to, so existing callers see byte-identical output.
    """
    state = _get(mission, "state") or {}
    outputs = state.get("outputs") or {}
    prior = "\n".join(
        f"- {name}: {str(value)[:300]}" for name, value in list(outputs.items())[-4:]
    )
    parts = [
        f"Mission goal: {_get(mission, 'goal')}",
        f"Current step: {_get(step, 'goal') or _get(step, 'name')}",
    ]
    if prior:
        parts.append(f"Already produced:\n{prior}")
    return "\n\n".join(parts)
