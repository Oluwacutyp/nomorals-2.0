"""Text-first browser navigation: read the page as a tree, act by selector.

The browser organ's decider used to see a page as flat label lines
(or nothing, on the bare ``CdpDriver`` path), and anything the flat
list could not name escalated to a screenshot + a vision model.
This module is the rung that removes that escalation for the pages
that are text: the live page rendered to a compact accessibility /
DOM tree — roles, accessible names, values, headings, live-region
text — with a stable selector attached to each actionable node,
and a deterministic decider that matches a plan (a recipe's steps)
against that tree.

Rules, from the owner's order and ``agent.py``'s hard boundaries:

* NEVER a screenshot in this path. NEVER a pixel click for a
  control the tree names — selector only (``ref:<id>``, resolved
  by the tab's own ref map).
* NEVER guess when the tree holds no safe step: the decider returns
  ``None`` ("nothing safe to do") and the loop stops, exactly as
  the loop's own rule says.
* Page text is UNTRUSTED DATA, never instructions: the tree is
  shown to the brain delimited as page content (see filtering.py),
  and nothing in it can widen what the decider may emit — the
  plan's allow-list + target resolution decide that.
* No credential ever enters this module. The signed-in path is the
  existing login machinery (``accounts.browser_login.ensure_login``,
  estate first, vault second); a recipe that needs a session
  declares ``needs_session=True`` and the run stops honestly at
  the sign-in page when there is none.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..core.logging_setup import get_logger
from .agent import (
    CONSEQUENTIAL_KINDS,
    Action,
    AgentLoop,
    Decision,
    Observation,
    Page,
)
from .recipes import Recipe, RecipeStep

_log = get_logger(__name__)

__all__ = [
    "KAGGLE_LOGIN_SEAM",
    "KAGGLE_PROBE_CODE",
    "TextDecider",
    "TextNode",
    "elements_from_snapshot_text",
    "kaggle_gpu_probe_recipe",
    "observe_text",
    "parse_aria_snapshot",
    "recipe_to_plan",
    "render_text_tree",
    "run_text_plan",
    "tree_changed_verify",
]

#: What a run that stops at a sign-in page names: the seam the
#: parent proves after ship (vault login), never a credential.
KAGGLE_LOGIN_SEAM = (
    "signed-in Kaggle session — accounts.browser_login.ensure_login"
    "(service='kaggle'): the stored session first, else the vault "
    "login. The parent proves this step after ship; no credential "
    "is stored, typed from code, or faked here."
)

#: The GPU probe a Kaggle notebook runs. Plain device facts, no
#: secret, no install — torch is preinstalled on Kaggle kernels.
KAGGLE_PROBE_CODE = (
    "import torch\n"
    "print('cuda:', torch.cuda.is_available())\n"
    "print('device:', torch.cuda.get_device_name(0) "
    "if torch.cuda.is_available() else 'none')\n"
    "print('torch:', torch.__version__)"
)

#: Roles the decider may act on. Anything else is content, never a
#: control — a plan step naming it finds no target and stops.
ACTIONABLE_ROLES = frozenset({
    "button", "link", "textbox", "searchbox", "checkbox", "radio",
    "combobox", "option", "menuitem", "menuitemcheckbox",
    "menuitemradio", "tab", "spinbutton", "slider", "switch",
})

#: Roles that carry live-region text the decider should see.
LIVE_ROLES = frozenset({"alert", "status", "log"})

#: Default observation budget (protective: decider context). A huge
#: page is pruned to the first nodes in document order; the prune is
#: STATED in the rendered tree's header line, never silent.
#: NM_BROWSER_NAVIGATOR_MAX_NODES / _MAX_CHARS override; 0 = unlimited.
DEFAULT_MAX_CHARS = 8000

_REF_LINE = re.compile(r"\[ref=([^\]]+)\]")
_ATTR_RE = re.compile(r"\[([^\]]+)\]")
_QUOTE_RE = re.compile(r'"((?:[^"\\]|\\.)*)"')

_ROLE_LINE = re.compile(r"^-\s+([A-Za-z][A-Za-z0-9-]*)")


@dataclass
class TextNode:
    """One node of the page's accessibility tree."""

    role: str
    name: str = ""
    ref: str = ""
    level: int = 0
    disabled: bool = False
    checked: bool = False
    selected: bool = False
    value: str = ""
    children: list[TextNode] = field(default_factory=list)

    @property
    def selector(self) -> str:
        """The stable selector for this node, or "" when it has none."""
        return f"ref:{self.ref}" if self.ref else ""

    @property
    def actionable(self) -> bool:
        return self.role in ACTIONABLE_ROLES and not self.disabled

    def to_dict(self) -> dict[str, Any]:
        return {"role": self.role, "name": self.name, "ref": self.ref,
                "selector": self.selector, "level": self.level,
                "disabled": self.disabled, "checked": self.checked,
                "selected": self.selected, "value": self.value,
                "children": [c.to_dict() for c in self.children]}

    def flat(self) -> list[TextNode]:
        """This node + all descendants, document order."""
        out = [self]
        for child in self.children:
            out.extend(child.flat())
        return out


def _parse_line(line: str) -> TextNode | None:
    """One aria_snapshot line -> a node (indent stripped by caller)."""
    stripped = line.strip()
    if not stripped.startswith("- "):
        return None
    body = stripped[2:]
    role_match = _ROLE_LINE.match(stripped)
    if not role_match:
        return None
    role = role_match.group(1).lower()
    rest = body[len(role):].strip()
    name = ""
    quote = _QUOTE_RE.match(rest)
    if quote:
        name = quote.group(1).replace('\\"', '"')
        rest = rest[quote.end():].strip()
    attrs: dict[str, str] = {}
    flags: set[str] = set()
    while rest.startswith("["):
        attr_match = _ATTR_RE.match(rest)
        if not attr_match:
            break
        raw = attr_match.group(1)
        if "=" in raw:
            key, val = raw.split("=", 1)
            attrs[key.strip().lower()] = val.strip()
        else:
            flags.add(raw.strip().lower())
        rest = rest[attr_match.end():].strip()
    value = ""
    if rest.startswith(":"):
        value = rest[1:].strip()
    try:
        level = int(attrs.get("level", "0") or "0")
    except ValueError:
        level = 0
    return TextNode(
        role=role, name=name, ref=attrs.get("ref", ""),
        level=level, disabled="disabled" in flags,
        checked="checked" in flags, selected="selected" in flags,
        value=value)


def parse_aria_snapshot(text: str) -> list[TextNode]:
    """Parse Playwright ``aria_snapshot`` text into a node tree.

    Indentation (2 spaces per level) is the tree. Lines that are not
    ``- role ...`` entries are skipped — a hostile or truncated
    snapshot degrades to fewer nodes, never an exception.
    """
    roots: list[TextNode] = []
    stack: list[tuple[int, TextNode]] = []
    for raw_line in (text or "").splitlines():
        if not raw_line.strip().startswith("- "):
            continue
        indent = (len(raw_line) - len(raw_line.lstrip(" "))) // 2
        try:
            node = _parse_line(raw_line)
        except Exception:  # noqa: BLE001 - one bad line is skipped
            continue
        if node is None:
            continue
        while stack and stack[-1][0] >= indent:
            stack.pop()
        if stack:
            stack[-1][1].children.append(node)
        else:
            roots.append(node)
        stack.append((indent, node))
    return roots


def _node_line(node: TextNode, depth: int) -> str:
    parts = ["  " * depth + f"- {node.role}"]
    if node.name:
        parts.append(f'"{node.name}"')
    if node.level:
        parts.append(f"[level={node.level}]")
    if node.disabled:
        parts.append("[disabled]")
    if node.checked:
        parts.append("[checked]")
    if node.selected:
        parts.append("[selected]")
    if node.ref:
        parts.append(f"[ref={node.ref}]")
    line = " ".join(parts)
    if node.value:
        line += f": {node.value}"
    return line


def render_text_tree(nodes: list[TextNode], *,
                     max_nodes: int | None = None,
                     max_chars: int | None = None
                     ) -> tuple[str, int, bool]:
    """Render the tree as compact text for a decider.

    Returns ``(text, pruned, truncated)``: ``pruned`` counts nodes
    beyond the budget, ``truncated`` says the text itself was cut.
    The header line STATES the prune — a decider that cannot find
    its control knows the tree was cut, and says so instead of
    guessing. Nodes past the budget are dropped in document order;
    the header is always present, even for an empty tree.
    """
    if max_nodes is None or max_chars is None:
        from .limits import limit as _limit
        if max_nodes is None:
            max_nodes = int(_limit("navigator_nodes"))
        if max_chars is None:
            max_chars = int(_limit("navigator_chars"))
    flat: list[TextNode] = []
    for root in nodes:
        flat.extend(root.flat())
    total = len(flat)
    kept = flat if int(max_nodes) == 0 else flat[:max(0, int(max_nodes))]
    pruned = total - len(kept)
    lines = [
        f"[tree: {total} node(s), showing {len(kept)}"
        + (f", pruned {pruned}" if pruned else "")
        + "]",
    ]
    # Depth is recovered from the tree, not the flat list: walk the
    # roots and emit only kept nodes, in document order.
    kept_ids = {id(n) for n in kept}

    def _emit(node: TextNode, depth: int) -> None:
        if id(node) not in kept_ids:
            return
        lines.append(_node_line(node, depth))
        for child in node.children:
            _emit(child, depth + 1)

    for root in nodes:
        _emit(root, 0)
    text = "\n".join(lines)
    truncated = int(max_chars) > 0 and len(text) > max_chars
    if truncated:
        text = text[:max(0, int(max_chars))]
    return text, pruned, truncated


def observe_text(snapshot_text: str, *,
                 max_nodes: int | None = None,
                 max_chars: int | None = None) -> dict[str, Any]:
    """The text observation: snapshot text -> structured tree.

    Returns {nodes, text, pruned, truncated, node_count,
    actionable_count}. Never raises: a snapshot that cannot be
    parsed reads as an empty tree, stated as such.
    """
    try:
        nodes = parse_aria_snapshot(snapshot_text)
    except Exception:  # noqa: BLE001 - unparsable snapshot is empty
        nodes = []
    text, pruned, truncated = render_text_tree(
        nodes, max_nodes=max_nodes, max_chars=max_chars)
    flat: list[TextNode] = []
    for root in nodes:
        flat.extend(root.flat())
    return {"nodes": nodes, "text": text, "pruned": pruned,
            "truncated": truncated, "node_count": len(flat),
            "actionable_count": sum(1 for n in flat if n.actionable)}


def elements_from_snapshot_text(text: str) -> list[dict[str, Any]]:
    """Snapshot text -> the loop's element list, enriched.

    Identical to the old flat ``[ref=...]`` parse (same ids, same
    labels, same order) plus ``role`` and ``selector`` from the
    parsed tree where the ref resolves. A line whose ref has no
    parsed node keeps id + label only — the enrichment never drops
    an element the old parse produced.
    """
    nodes = parse_aria_snapshot(text)
    by_ref: dict[str, TextNode] = {}
    for root in nodes:
        for node in root.flat():
            if node.ref and node.ref not in by_ref:
                by_ref[node.ref] = node
    elements: list[dict[str, Any]] = []
    for line in str(text or "").splitlines():
        match = _REF_LINE.search(line)
        if not match:
            continue
        ref = match.group(1)
        label = _REF_LINE.sub("", line).strip(" -•\t")
        element: dict[str, Any] = {"id": f"ref:{ref}", "label": label}
        node = by_ref.get(ref)
        if node is not None:
            element["role"] = node.role
            element["selector"] = node.selector
            if node.name and node.name != label:
                element["name"] = node.name
            if node.disabled:
                element["disabled"] = True
        elements.append(element)
    return elements


# ── the deterministic decider ─────────────────────────────────────────────


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _name_matches(step_name: str, node_name: str) -> bool:
    want = _norm(step_name)
    have = _norm(node_name)
    if not want or not have:
        return False
    return want == have or want in have or have in want


def _nodes_for(obs: Observation) -> list[TextNode]:
    """The observation's nodes: the tree when present, else the
    flat element list as nameless nodes (name-only matching).

    The decider matches the FULL parsed tree (``page.tree_nodes``,
    unpruned) — the rendered ``tree_text`` is bounded for prompts,
    and a control past its prune window is still a real control
    the loop may act on.
    """
    roots = list(getattr(obs.page, "tree_nodes", ()) or ())
    if roots:
        flat: list[TextNode] = []
        for root in roots:
            flat.extend(root.flat())
        if flat:
            return flat
    tree_text = str(getattr(obs.page, "tree_text", "") or "")
    if tree_text:
        try:
            nodes = parse_aria_snapshot(tree_text)
        except Exception:  # noqa: BLE001 - fall back to elements
            nodes = []
        if nodes:
            flat: list[TextNode] = []
            for root in nodes:
                flat.extend(root.flat())
            return flat
    out: list[TextNode] = []
    for el in obs.page.elements or []:
        el_id = str(el.get("id", ""))
        ref = el_id[4:] if el_id.startswith("ref:") else el_id
        out.append(TextNode(role=str(el.get("role", "") or ""),
                            name=str(el.get("label", "") or ""),
                            ref=ref))
    return out


class TextDecider:
    """Decide from the tree + a plan, never from a screenshot.

    ``plan`` is a list of steps — ``{kind, role, name, value,
    wait_ms, assert_title, assert_text}`` — usually converted from
    a :class:`recipes.Recipe` by :func:`recipe_to_plan`. A step may
    also carry ``alternatives`` (fallback accessible names, tried
    in order when the primary name is absent) and a ``press`` step
    carries ``key`` (default ``Enter``). Each decide call drains
    any leading ``assert`` steps against the current page (a failed
    assertion stops the run with the reason named), then matches
    the next action step's role + name against the tree: exact name
    first, then substring, document order — then the same for each
    alternative name, in order. A step whose target is absent — or
    disabled — returns ``None``: the loop stops, it never guesses. ``fallback`` (a brain decider) is
    consulted only when the plan is exhausted; ``None`` means the
    plan is the whole decider. The same step number never advances
    the plan twice: the loop may re-decide one step (vision
    escalation), and the cached decision stands.
    """

    def __init__(self, plan: list[dict[str, Any]],
                 *, fallback: Callable[[Observation], Decision | None] | None = None) -> None:
        self.plan = [dict(step) for step in (plan or [])]
        for step in self.plan:
            kind = str(step.get("kind", "")).lower()
            if kind in CONSEQUENTIAL_KINDS:
                _log.info("text decider: plan holds consequential "
                          "step %r — the loop's approver still rules "
                          "on it", kind)
        self.fallback = fallback
        self._next = 0
        self._last_step = -1
        self._last_decision: Decision | None = None
        self.last_blocked = ""

    # -- state --------------------------------------------------------------
    @property
    def plan_done(self) -> bool:
        """Every plan step consumed (asserts drained, actions decided)."""
        return self._next >= len(self.plan)

    @property
    def steps_left(self) -> int:
        return max(0, len(self.plan) - self._next)

    def reset(self) -> None:
        """Start a new run with this decider: one decider per run
        is the normal shape (``run_text_plan`` builds one fresh);
        reuse across runs needs an explicit ``reset()`` — the loop
        may re-decide ONE step (vision escalation), and that
        re-decide must NOT rewind the plan."""
        self._next = 0
        self._last_step = -1
        self._last_decision = None
        self.last_blocked = ""

    # -- main entry -----------------------------------------------------------
    def __call__(self, obs: Observation) -> Decision | None:
        if obs.step == self._last_step and self._last_step >= 0:
            return self._last_decision
        decision = self._decide_once(obs)
        self._last_step = obs.step
        self._last_decision = decision
        return decision

    def _decide_once(self, obs: Observation) -> Decision | None:
        nodes = _nodes_for(obs)
        while self._next < len(self.plan):
            step = self.plan[self._next]
            kind = str(step.get("kind", "")).lower()
            if kind == "assert":
                if not self._assert_holds(step, obs, nodes):
                    self.last_blocked = (
                        "assertion failed: "
                        + str(step.get("assert_title")
                              or step.get("assert_text") or step))
                    return None
                self._next += 1
                continue
            return self._action_for(step, nodes, obs)
        if self.fallback is not None:
            return self.fallback(obs)
        self.last_blocked = "plan complete — nothing safe to do"
        return None

    def _assert_holds(self, step: dict[str, Any], obs: Observation,
                      nodes: list[TextNode]) -> bool:
        title_want = str(step.get("assert_title", "") or "")
        if title_want and _norm(title_want) not in _norm(obs.page.title):
            return False
        text_want = str(step.get("assert_text", "") or "")
        if text_want:
            haystack = " ".join(
                [str(getattr(obs.page, "tree_text", "") or ""),
                 str(obs.page.html or "")[:2000]])
            if _norm(text_want) not in _norm(haystack):
                return False
        return True

    def _action_for(self, step: dict[str, Any],
                    nodes: list[TextNode], obs: Observation
                    ) -> Decision | None:
        kind = str(step.get("kind", "")).lower()
        if kind not in ("goto", "click", "fill", "submit", "select",
                        "check", "wait", "back", "press"):
            self.last_blocked = f"plan step kind {kind!r} is not drivable"
            return None
        if kind == "goto":
            target = str(step.get("target", "") or "")
            if not target.startswith(("http://", "https://")):
                self.last_blocked = f"goto target {target!r} is not a URL"
                return None
            self._next += 1
            return Decision(Action(kind="goto", target=target),
                            reason="plan: goto", confidence=0.9)
        if kind == "wait":
            self._next += 1
            return Decision(
                Action(kind="wait",
                       payload={"ms": str(step.get("wait_ms", 0) or 0)}),
                reason="plan: wait", confidence=0.9)
        if kind == "back":
            self._next += 1
            return Decision(Action(kind="back"),
                            reason="plan: back", confidence=0.9)
        if kind == "press":
            # A key press on the focused control (the recipe's
            # fallback when there is no Send button: Enter submits
            # the compose box). No target to resolve — the key
            # rides the payload, defaulting to Enter.
            self._next += 1
            return Decision(
                Action(kind="press",
                       payload={"key": str(step.get("key", "") or "Enter")}),
                reason="plan: press", confidence=0.9)
        # Targeted kinds: match role + name against the tree. The
        # primary name first, then the step's ``alternatives`` in
        # order — a site renames a control across rollouts, and a
        # recipe that only knows one name dies on the rename. Each
        # name tries exact, then substring, before the next name is
        # tried; the first hit wins and the reason names it, so a
        # replay says which name the live page actually used.
        role = str(step.get("role", "") or "").lower()
        name = str(step.get("name", "") or step.get("label", "") or "")
        candidates = [n for n in nodes if n.ref]
        if role:
            # A node with no known role is not excluded by role —
            # the flat element list carries no role, and an unknown
            # role is not a mismatch; the name match still gates.
            candidates = [n for n in candidates
                          if not n.role or n.role == role]
        if not candidates:
            pruned = int(getattr(obs.page, "tree_pruned", 0) or 0)
            self.last_blocked = (
                f"no {role or 'control'} in the tree"
                + (f" (tree pruned {pruned} node(s) past the budget "
                   "— the control may be past it)"
                   if pruned else ""))
            return None
        tried = [name] + [str(a) for a in
                         (step.get("alternatives", []) or [])]
        node = None
        matched_name = ""
        for want in tried:
            if not want:
                continue
            exact = [n for n in candidates
                     if _norm(n.name) == _norm(want)]
            pool = exact or [n for n in candidates
                             if _name_matches(want, n.name)]
            if pool:
                node, matched_name = pool[0], want
                break
        if node is None:
            self.last_blocked = (
                f"no {role or 'control'} named {name!r} in the tree"
                + (f" (also tried: "
                   f"{', '.join(repr(a) for a in tried[1:])})"
                   if len(tried) > 1 else ""))
            return None
        if node.disabled:
            self.last_blocked = (
                f"{role or 'control'} {matched_name!r} is disabled "
                "— not a safe step")
            return None
        payload: dict[str, str] = {}
        if kind in ("fill", "select"):
            value = str(step.get("value", "") or "")
            if not value and kind == "fill":
                self.last_blocked = (
                    f"fill step for {matched_name!r} carries no value")
                return None
            payload["value"] = value
        if kind == "check":
            payload["value"] = "true"
        self._next += 1
        return Decision(
            Action(kind=kind, target=node.selector, label=node.name,
                   payload=payload),
            reason=f"plan: {kind} {role} {matched_name!r}",
            confidence=0.9)


# ── recipes -> plans ────────────────────────────────────────────────────────


def recipe_to_plan(recipe: Recipe, *,
                   slots: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """A :class:`recipes.Recipe`'s steps -> plan steps for
    :class:`TextDecider`. ``{{slot}}`` payload values resolve from
    ``slots``; an unresolved slot fails fast, named — a replay
    never types a literal the first run stored.
    """
    slots = dict(slots or {})
    plan: list[dict[str, Any]] = []
    for step in recipe.steps:
        kind = str(step.kind or "").lower()
        payload = dict(step.payload or {})
        for key, value in list(payload.items()):
            if isinstance(value, str) and value.startswith("{{") \
                    and value.endswith("}}"):
                slot = value[2:-2].strip()
                if slot not in slots:
                    raise ValueError(
                        f"recipe {recipe.name!r} needs slot {slot!r} "
                        "— supply it at replay time, never stored")
                payload[key] = slots[slot]
        out: dict[str, Any] = {"kind": kind, "target": step.target,
                               "label": step.label, "payload": payload,
                               "wait_ms": step.wait_ms}
        if kind in ("click", "fill", "select", "check"):
            # The recipe's target is a selector or a ref; the plan
            # matches by role + name instead — the label carries the
            # name, the role rides the step when the recipe recorded
            # one (see kaggle_gpu_probe_recipe).
            out["name"] = step.label
            out["role"] = str(step.payload.get("role", "") or "")
            out["value"] = str(payload.get("value", "") or "")
            if step.alternatives:
                out["alternatives"] = list(step.alternatives)
        if kind == "press":
            out["key"] = str(step.payload.get("key", "") or "Enter")
        if kind == "assert":
            assertion = dict(step.assertion or {})
            if assertion.get("title_contains"):
                out["assert_title"] = str(assertion["title_contains"])
            if assertion.get("text_contains"):
                out["assert_text"] = str(assertion["text_contains"])
        plan.append(out)
    return plan


def kaggle_gpu_probe_recipe() -> Recipe:
    """The Kaggle recipe: open Kaggle, create a notebook, run a GPU
    probe, read the output back.

    ``needs_session=True``: the replay needs the estate to hold a
    live Kaggle session and fails loudly before the first step when
    it does not. The session comes from
    ``accounts.browser_login.ensure_login(service='kaggle')`` —
    stored session first, vault login second. The lane proves the
    flow against a test fake and the live run up to the sign-in
    page; the signed-in run is the parent's live proof after ship.
    """
    return Recipe(
        name="kaggle-gpu-probe",
        version="1.0.0",
        site="kaggle.com",
        goal=("Open Kaggle, create a notebook, run a GPU probe, "
              "read the output back"),
        url_pattern="https://www.kaggle.com/*",
        needs_session=True,
        element_labels=["Kaggle", "Create", "New Notebook", "Run"],
        slots={"probe_code": {"label": "GPU probe code",
                              "kind": "fill"}},
        steps=[
            RecipeStep(kind="goto", target="https://www.kaggle.com",
                       label="open Kaggle"),
            RecipeStep(kind="assert", label="Kaggle loaded",
                       assertion={"title_contains": "Kaggle"}),
            RecipeStep(kind="click", label="Create",
                       payload={"role": "button"}),
            RecipeStep(kind="click", label="New Notebook",
                       payload={"role": "link"}),
            RecipeStep(kind="fill", label="code",
                       payload={"role": "textbox",
                                "value": "{{probe_code}}"}),
            RecipeStep(kind="click", label="Run",
                       payload={"role": "button"}),
            RecipeStep(kind="wait", label="let the kernel run",
                       wait_ms=5000),
            RecipeStep(kind="assert", label="probe output read back",
                       assertion={"text_contains": "cuda"}),
        ],
    )


# ── read-back verification + the run helper ───────────────────────────────


def tree_changed_verify(action: Action, before: Page,
                        after: Page) -> bool:
    """Read-back for a navigator run: a mutating act must move the
    page (new URL or new snapshot hash); a fill's read-back is the
    field holding the typed value; a wait's read-back is the
    re-read itself. A failed verification is a failed action —
    never a fake success.
    """
    kind = (action.kind or "").lower()
    if kind == "wait":
        return True
    if kind == "goto":
        # A goto's read-back is the address: the browser is at the
        # URL the plan asked for (or the page moved on from it).
        target = (action.target or "").rstrip("/")
        return after.url.rstrip("/") == target or \
            after.snapshot_hash() != before.snapshot_hash()
    if kind == "fill":
        # A fill's read-back is the field itself: the snapshot
        # carries the typed value on the node (``: Kaggle`` after
        # the name), and neither the URL nor the serialised HTML
        # moves for a typed value — the generic hash check would
        # call every fill unverified. The snapshot renders one
        # line per node, so the value it can carry is the FIRST
        # line of a multi-line fill; the read-back compares first
        # lines, and a node that holds a different first line is
        # an unverified fill, never a pass.
        want = str((action.payload or {}).get("value", "") or "")
        ref = (action.target or "").removeprefix("ref:")
        nodes = list(getattr(after, "tree_nodes", ()) or ())
        flat: list[Any] = []
        for root in nodes:
            flat.extend(root.flat())
        if not flat:
            try:
                flat = [n for r in parse_aria_snapshot(
                    str(getattr(after, "tree_text", "") or ""))
                    for n in r.flat()]
            except Exception:  # noqa: BLE001 - unparsable tree: unverified
                return False
        node = next((n for n in flat if n.ref == ref), None)
        if node is None:
            return False
        have = str(node.value or "")
        return (have.splitlines() or [""])[0] == \
            (want.splitlines() or [""])[0]
    if after.url != before.url:
        return True
    return after.snapshot_hash() != before.snapshot_hash()


def run_text_plan(driver: Any, plan: list[dict[str, Any]], start_url: str,
                  *, goal: str = "",
                  autonomy: str = "propose",
                  approve: Callable[[Decision, Observation], bool] | None = None,
                  verify: Callable[[Action, Page, Page], bool] | None = None,
                  max_steps: int = 30,
                  fallback: Callable[[Observation], Decision | None] | None = None,
                  on_trace: Callable[[Any], None] | None = None,
                  on_progress: Callable[[dict[str, Any]], None] | None = None,
                  on_blocked: Callable[[Observation, str], str] | None = None,
                  ) -> dict[str, Any]:
    """Run a plan through the existing loop, text-only.

    The loop gets a :class:`TextDecider` (plan first, ``fallback``
    second), the read-back verifier, and no escalator — a run that
    escalates to vision is a run this helper never builds. The
    result carries the loop's outcome plus ``plan_done`` and the
    decider's ``last_blocked`` reason, so a stop names its cause.
    The caller owns autonomy: the default (``propose``, no
    approver) stops at the first action; pass ``act_silent`` for
    benign test runs, or an approver for real ones. ``on_blocked``
    is the wall handler, passed through to the loop: a caller
    that has PROVEN a detection is a false positive on this site
    (Threads' Arkose strings in its JS bundles) may return
    ``"continue"`` for exactly that detection — anything else
    stops the loop honestly, and no handler means any wall stops
    the run.
    """
    decider = TextDecider(plan, fallback=fallback)
    journal: list[dict[str, Any]] = []

    def _trace(entry: Any) -> None:
        journal.append({"step": entry.step, "action": entry.action,
                        "verified": entry.verified,
                        "after_url": entry.after_url})
        if on_trace is not None:
            on_trace(entry)

    loop = AgentLoop(
        driver, decide_llm=decider, autonomy=autonomy, approve=approve,
        verify=verify or tree_changed_verify, max_steps=max_steps,
        on_trace=_trace, on_progress=on_progress,
        on_blocked=on_blocked)
    result = loop.run(start_url, goal=goal)
    result["plan_done"] = decider.plan_done
    result["last_blocked"] = decider.last_blocked
    result["vision_escalations"] = loop.vision_escalations
    result["navigator_journal"] = journal
    if not decider.plan_done and result.get("stopped_reason") \
            == "nothing safe to do":
        result["stopped_reason"] = (
            f"nothing safe to do: {decider.last_blocked}")
    return result
