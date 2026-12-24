"""DOM + accessibility-tree perception. No vision required.

The fleet sees a page the way assistive technology does: a tree of nodes
with roles, accessible names, and states, merged with DOM facts (href,
input type, form membership). That is enough to find and operate real
controls — buttons, links, textboxes, checkboxes, comboboxes — without a
screenshot or a vision model. Vision stays an optional fallback seam
(:class:`VisionFallback`) for canvas-only surfaces, never a dependency.

Two input legs, one model:
* ``perceive_html`` — parse served/rendered HTML (stdlib parser);
* ``perceive_ax_tree`` — consume a CDP/Playwright accessibility snapshot
  (nested dicts with role/name/children), merging DOM hints when present.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

INTERACTIVE_ROLES = frozenset({
    "button", "link", "textbox", "searchbox", "checkbox", "radio",
    "combobox", "listbox", "option", "menuitem", "tab", "switch",
    "slider", "spinbutton",
})

_IMPLICIT_ROLE = {
    "a": "link", "button": "button", "select": "combobox",
    "textarea": "textbox", "nav": "navigation", "main": "main",
    "header": "banner", "footer": "contentinfo", "form": "form",
    "h1": "heading", "h2": "heading", "h3": "heading", "h4": "heading",
    "h5": "heading", "h6": "heading", "ul": "list", "ol": "list",
    "li": "listitem", "table": "table", "img": "img",
}
_INPUT_ROLE = {
    "text": "textbox", "email": "textbox", "password": "textbox",
    "search": "searchbox", "tel": "textbox", "url": "textbox",
    "number": "spinbutton", "checkbox": "checkbox", "radio": "radio",
    "submit": "button", "button": "button", "range": "slider",
    "hidden": "none",
}
_VOID = {"input", "img", "br", "hr", "meta", "link", "source"}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


@dataclass
class Node:
    role: str
    name: str = ""
    value: str = ""
    states: dict = field(default_factory=dict)   # checked/disabled/expanded…
    attrs: dict = field(default_factory=dict)    # href, type, id, name attr…
    text: str = ""
    children: list = field(default_factory=list)
    ref: int = -1                                 # stable within a snapshot

    @property
    def interactive(self) -> bool:
        return self.role in INTERACTIVE_ROLES and not self.states.get("disabled")

    def describe(self) -> str:
        bits = [self.role]
        if self.name:
            bits.append(repr(self.name))
        for key in ("checked", "disabled", "expanded", "selected", "required"):
            if self.states.get(key):
                bits.append(key)
        return " ".join(bits)


@dataclass
class PageSnapshot:
    url: str
    title: str
    root: Node
    source: str = "dom"          # "dom" | "ax" | "dom+ax"
    _flat: list = field(default_factory=list, repr=False)

    def __post_init__(self):
        self._flat = []
        stack = [self.root]
        while stack:
            node = stack.pop(0)
            node.ref = len(self._flat)
            self._flat.append(node)
            stack[0:0] = node.children

    def nodes(self) -> list:
        return list(self._flat)

    def interactive(self) -> list:
        return [n for n in self._flat if n.interactive]

    def find(self, *, role: str | None = None, name: str | None = None,
             text: str | None = None) -> list:
        """Role+accessible-name first (the robust leg), text as fallback."""
        out = []
        for node in self._flat:
            if role and node.role != role:
                continue
            if name is not None and _norm(node.name) != _norm(name):
                continue
            if text is not None and _norm(text) not in _norm(node.text or node.name):
                continue
            out.append(node)
        return out

    def find_one(self, **kw) -> Node | None:
        hits = self.find(**kw)
        return hits[0] if hits else None

    def visible_text(self) -> str:
        parts = [n.text for n in self._flat if n.text.strip()]
        return re.sub(r"\s+", " ", " ".join(parts)).strip()

    def contains_text(self, needle: str) -> bool:
        return _norm(needle) in _norm(self.visible_text()) or \
            _norm(needle) in _norm(self.title)

    def outline(self, max_nodes: int = 120) -> str:
        """Compact text outline a planner/LLM can reason over cheaply."""
        lines = [f"URL: {self.url}", f"Title: {self.title}"]
        for node in self._flat[:max_nodes]:
            if node.role in ("generic", "none") and not node.name:
                continue
            lines.append(f"[{node.ref}] {node.describe()}")
        return "\n".join(lines)


class _DomParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node(role="document")
        self.stack = [self.root]
        self.title = ""
        self._in_title = False
        self._labels: dict = {}       # for-id -> label text (filled post-hoc)
        self._label_stack: list = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self._in_title = True
        if tag == "label":
            self._label_stack.append((a.get("for"), []))
        role = a.get("role") or _IMPLICIT_ROLE.get(tag, "generic")
        if tag == "input":
            role = a.get("role") or _INPUT_ROLE.get(a.get("type", "text"), "textbox")
        if tag == "a" and not a.get("href"):
            role = a.get("role") or "generic"
        states = {}
        if "disabled" in a:
            states["disabled"] = True
        if "checked" in a:
            states["checked"] = True
        if "required" in a:
            states["required"] = True
        if a.get("aria-expanded") is not None:
            states["expanded"] = a["aria-expanded"] == "true"
        if a.get("aria-checked") is not None:
            states["checked"] = a["aria-checked"] == "true"
        if a.get("aria-selected") is not None:
            states["selected"] = a["aria-selected"] == "true"
        node = Node(
            role=role,
            name=a.get("aria-label") or a.get("alt") or a.get("placeholder") or "",
            value=a.get("value", "") if tag != "input" or a.get("type") != "password" else "",
            states=states,
            attrs={k: v for k, v in a.items()
                   if k in ("href", "type", "id", "name", "for", "data-nav",
                            "formaction", "action", "method")},
        )
        self.stack[-1].children.append(node)
        if tag not in _VOID:
            self.stack.append(node)

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag == "label" and self._label_stack:
            for_id, parts = self._label_stack.pop()
            if for_id:
                self._labels[for_id] = " ".join(parts).strip()
        if len(self.stack) > 1:
            self.stack.pop()

    def handle_data(self, data):
        text = data.strip()
        if not text:
            return
        if self._in_title:
            self.title += text
            return
        node = self.stack[-1]
        node.text = (node.text + " " + text).strip()
        if self._label_stack:
            self._label_stack[-1][1].append(text)


def _finalise_names(node: Node, labels: dict) -> None:
    """Accessible-name resolution order: aria-label > label element >
    own text (for controls) > placeholder (already seeded)."""
    if not node.name and node.attrs.get("id") in labels:
        node.name = labels[node.attrs["id"]]
    if not node.name and node.role in INTERACTIVE_ROLES | {"heading", "option"}:
        node.name = node.text
    if node.role == "textbox" and node.attrs.get("type") == "password":
        node.states["password"] = True
    for child in node.children:
        _finalise_names(child, labels)


def perceive_html(html: str, url: str = "") -> PageSnapshot:
    parser = _DomParser()
    parser.feed(html or "")
    _finalise_names(parser.root, parser._labels)
    return PageSnapshot(url=url, title=parser.title.strip(),
                        root=parser.root, source="dom")


def perceive_ax_tree(ax: dict, url: str = "", title: str = "") -> PageSnapshot:
    """Consume a Playwright/CDP accessibility snapshot dict."""
    def build(raw: dict) -> Node:
        states = {}
        for key in ("checked", "disabled", "expanded", "selected", "required",
                    "pressed", "focused"):
            if raw.get(key):
                states[key] = True
        node = Node(role=raw.get("role", "generic"), name=raw.get("name", ""),
                    value=str(raw.get("value", "") or ""), states=states,
                    text=raw.get("name", "") if raw.get("role") == "text" else "")
        node.children = [build(c) for c in raw.get("children", []) or []]
        return node
    return PageSnapshot(url=url, title=title, root=build(ax or {}), source="ax")


class VisionFallback:
    """Optional seam for canvas-only surfaces. The fleet never requires
    it; when no provider is wired, asking raises a labelled error instead
    of silently pretending to see."""

    def __init__(self, provider=None):
        self.provider = provider

    @property
    def available(self) -> bool:
        return self.provider is not None

    def describe(self, screenshot_bytes: bytes) -> str:
        if self.provider is None:
            raise RuntimeError(
                "vision_fallback_unavailable: no vision provider wired; "
                "DOM/accessibility perception remains the primary leg")
        return self.provider(screenshot_bytes)
