"""Webnav plug-in for the universal learner (slice D).

One registration call + one verify function — the pattern from
:mod:`nomorals.music.learn` (slice C), with the browser organ's own
skill kind: a technique becomes a **browser recipe** (a
:class:`nomorals.browser.recipes.Recipe` — goto/click/fill/submit/
wait/assert steps over role + accessible name, never a CSS
selector), and :func:`verify_webnav_skill` actually RUNS it:
through :func:`nomorals.browser.navigator.run_text_plan` against
either a live :class:`nomorals.browser.agent.CdpDriver` or a
:class:`ScriptedDriver` replaying the page surfaces the recipe
was recorded from. A technique with no passing verification is
NOT learned — the learner records it ``rejected``.

Two verification modes, and the evidence always names which one:

* ``live`` — the real site, in a real Chromium, through the same
  decider + read-back verifier (``tree_changed_verify``) the
  production drive uses. A recipe that completes its plan with
  every step verified is learned.
* ``scripted`` — the recorded page surfaces (accessibility trees
  the browser-nav round observed live, in
  ``docs/BROWSER_FALLBACK_RECIPES.md``) replayed by
  :class:`ScriptedDriver` through the same decider + loop +
  verifier. The recipe machinery is proven end to end; only the
  live-site leg is still owed. A scripted pass is a real run, not
  a doc claim — but the record says ``scripted`` so nobody
  mistakes it for a live proof.

Login-gated recipes (Threads DMs, Jiji/Konga publishing) are
scripted by necessity: there is no signed-in session in this
cell, and the learner never holds credentials. A recipe with
``needs_session=True`` refuses — in either mode — until a session
marker exists (the same gate as
``docs/BROWSER_FALLBACK_RECIPES.md`` §0: ``$NM_HOME/
browser-fallback/<site>-session.json`` or
``NM_BROWSER_<SITE>_STATE``). On the owner's box, where the
session exists, the same skill re-verifies live with no code
change — the Audius pattern from slice C.

Selector resilience (researched 2026-12-15, Playwright docs):
role + accessible name first, label/placeholder/text next, test
ids after that, CSS/XPath last — and a recipe step carries
``alternatives`` (fallback names, tried in order) because a site
renames its compose box across rollouts. Session reuse
(researched the same day, Playwright storage-state docs): sign
in once, save the storage state, every later context starts
already signed in — the state file is sensitive and never
committed.

The research behind the techniques in this slice is named in
``examples/learned-webnav/`` (sources + proof report); the
mapping from an extracted technique to a concrete recipe is
:func:`implement_webnav_technique` (keyword rules over the
technique's own words — the extractor is mechanical, so the hook
only ever maps what the sources actually said).

Sandbox note (this cell, 2026-12-15): the spine's keyless web
backends are unavailable here and the sandbox DNS resolves every
external host to CGNAT, which the HTTP client's SSRF guard
refuses — so the proof runs used live ``browser.search``
discovery (real article headings/steps, URLs named per
technique) and everything downstream ran through the real
learner pipeline. Live Chromium works in this cell only through
a local relay that adds proxy auth preemptively (the egress
proxy closes Chromium's unauthenticated CONNECT without a 407);
the relay lives in ``/tmp`` for the proof runs, not in the repo.
Two more cell limits, recorded honestly: the egress proxy
returns 403 for CONNECT to ``konga.com`` / ``shq.konga.com`` /
``jiji.ng`` (allowlist), so the Konga/Jiji live legs are
rejected-in-this-cell and flip to learned on the user's box;
and Playwright's managed Chromium download is blocked here, so
the live driver runs the cached ``chromium-1255`` build via
``CdpDriver(executable_path=...)``.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any

from ..learning.registry import register_module
from .agent import Action, CdpDriver, Page
from .navigator import (
    TextNode,
    recipe_to_plan,
    render_text_tree,
    run_text_plan,
)
from .recipes import DurableRecipeStore, Recipe, RecipeStep

__all__ = [
    "WEBNAV_INTERESTS",
    "ScriptedDriver",
    "corpus_recipe",
    "corpus_recipe_names",
    "fresh_days",
    "implement_webnav_technique",
    "publish_recipe",
    "register_webnav",
    "stale_by_age",
    "verify_webnav_skill",
]

#: Capability areas the webnav module wants to keep learning. The
#: hourly tick picks from these, open-ended — no fixed topic list.
WEBNAV_INTERESTS = [
    "Threads web DM recipes",
    "Jiji publish recipes",
    "Konga Seller HQ recipes",
    "browser recipe selector resilience",
    "browser session reuse",
    "web navigation gate detection",
]

#: Login-gated recipes refuse without a session marker; the marker
#: is the same file the fallback gate reads (see the module
#: docstring). The content is never read — existence is the gate.
_SESSION_ENV = "NM_BROWSER_{site}_STATE"
_SESSION_FILE = "browser-fallback/{site}-session.json"

#: Error markers that mean "this cell cannot reach the site",
#: never "the recipe is wrong". A live run that dies on one of
#: these is rejected as cell-blocked, and flips to learned on a
#: box that can reach the site — no code change.
_CELL_BLOCKED_MARKERS = (
    "ERR_TUNNEL_CONNECTION_FAILED",
    "ERR_NAME_NOT_RESOLVED",
    "ERR_CONNECTION_REFUSED",
    "ERR_EMPTY_RESPONSE",
    "403",
    "Forbidden",
    "SSRF",
    "CGNAT",
    "198.18.",
    "proxy",
    "Proxy",
)


# ── freshness ────────────────────────────────────────────────────────

def fresh_days() -> int:
    """How many days a learned recipe stays fresh without a
    re-verification (``NM_LEARN_WEBNAV_FRESH_DAYS``; 0 = unlimited,
    never stale by age — the no-caps rule: a limit must be
    user-configurable with unlimited as the default)."""
    try:
        return max(0, int(os.environ.get(
            "NM_LEARN_WEBNAV_FRESH_DAYS", "0") or 0))
    except ValueError:
        return 0


def stale_by_age(skill: dict[str, Any], *,
                 fresh: int | None = None) -> bool:
    """True when a learned skill's verification is older than the
    freshness window. ``fresh`` 0 (the default) never goes stale
    by age; a skill with no verification timestamp is not judged
    stale here — it was never verified, which is a different
    refusal."""
    days = fresh if fresh is not None else fresh_days()
    if not days:
        return False
    verified_at = float(
        (skill.get("verification") or {}).get("verified_at") or 0)
    if not verified_at:
        return False
    return (time.time() - verified_at) > days * 86400.0


# ── the session gate ─────────────────────────────────────────────────

def _home_dir() -> Path:
    return Path(os.environ.get("NM_HOME") or
                (Path.home() / ".nomorals"))


def session_file_for(site: str, *,
                     override: str | None = None) -> str | None:
    """The session marker for ``site`` (a path), or None when no
    session exists. Order: explicit override, the per-site env
    var, then the fallback state file. The file's content is
    never read — existence is the gate, and a recipe never embeds
    session material."""
    site = re.sub(r"[^a-z0-9]+", "_", str(site or "").lower()).strip("_")
    if not site:
        return None
    if override:
        return override if Path(override).is_file() else None
    env_path = os.environ.get(_SESSION_ENV.format(site=site.upper()))
    if env_path and Path(env_path).is_file():
        return env_path
    state = _home_dir() / _SESSION_FILE.format(site=site)
    if state.is_file():
        return str(state)
    return None


def _cell_blocked_reason(text: str) -> str:
    """The cell-blocked marker in ``text`` (\"\" when none): the
    run died on the cell's network, not on the recipe."""
    low = str(text or "")
    for marker in _CELL_BLOCKED_MARKERS:
        if marker in low:
            return marker
    return ""


# ── the scripted driver ──────────────────────────────────────────────

#: A recorded page: the surface a recipe was observed against.
#: ``nodes`` are ``{role, name, ref}`` dicts, plus optional
#: ``link`` (a click navigates there), ``value`` (an initial field
#: value), ``on_click`` / ``on_press_enter`` transitions
#: (``{title, add_nodes, text}`` — ``{{last_fill}}`` in an added
#: node resolves to the last filled value, so a sent message
#: really appears on the page afterwards). ``text`` is page copy
#: the assert steps can match on.
ScriptedPageSpec = dict[str, Any]


def _nodes_from_specs(specs: list[dict[str, Any]], *,
                      values: dict[str, str]) -> list[TextNode]:
    out: list[TextNode] = []
    for spec in specs or []:
        out.append(TextNode(
            role=str(spec.get("role", "") or ""),
            name=str(spec.get("name", "") or ""),
            ref=str(spec.get("ref", "") or ""),
            disabled=bool(spec.get("disabled", False)),
            value=str(values.get(str(spec.get("ref", "") or ""),
                                 spec.get("value", "") or ""))))
    return out


class ScriptedDriver:
    """A driver over recorded pages — the same two-method seam
    (:meth:`fetch` / :meth:`act`) the live driver implements, so a
    recipe replays through the identical decider, loop, and
    read-back verifier. State is per-run and mutable (filled
    values, transitions, back-stack); nothing here touches the
    network, and nothing here is a claim about the live site —
    the record says ``scripted`` for exactly that reason.
    """

    def __init__(self, pages: list[ScriptedPageSpec]) -> None:
        self._pages: dict[str, ScriptedPageSpec] = {}
        for spec in pages or []:
            url = str(spec.get("url", "") or "").rstrip("/")
            if url:
                self._pages[url] = dict(spec)
        self._values: dict[str, str] = {}
        self._last_fill: str = ""
        self._history: list[str] = []
        self._current: ScriptedPageSpec | None = None
        self._overrides: dict[str, ScriptedPageSpec] = {}

    # -- page state -----------------------------------------------------

    def current_page(self) -> Page | None:
        """The page the driver is on now (None before any fetch)."""
        return self._build(self._current) if self._current else None

    def _spec_for(self, url: str) -> ScriptedPageSpec:
        key = str(url or "").rstrip("/")
        if key in self._overrides:
            return self._overrides[key]
        return self._pages.get(key) or {
            "url": url, "title": "Page Not Found", "nodes": [],
            "text": "", "status": 404}

    def _build(self, spec: ScriptedPageSpec) -> Page:
        nodes = _nodes_from_specs(spec.get("nodes", []),
                                  values=self._values)
        text, _pruned, _trunc = render_text_tree(nodes)
        names = " ".join(n.name for n in nodes)
        values = " ".join(n.value for n in nodes if n.value)
        html = ("<html><head><title>" + str(spec.get("title", "")) +
                "</title></head><body>" + names + " " + values + " " +
                str(spec.get("text", "") or "") + "</body></html>")
        return Page(url=str(spec.get("url", "") or ""),
                    status=int(spec.get("status", 200) or 200),
                    html=html, title=str(spec.get("title", "") or ""),
                    tree_text=text, tree_nodes=tuple(nodes))

    def _apply_transition(self, spec: ScriptedPageSpec,
                          transition: dict[str, Any]) -> Page:
        """A click/press that changes the page: a fresh spec copy
        with the transition applied, so the snapshot hash moves
        and the read-back verifier can see the change."""
        new = dict(spec)
        if transition.get("title"):
            new["title"] = str(transition["title"])
        if transition.get("text") is not None:
            new["text"] = str(transition["text"])
        added = list(transition.get("add_nodes", []) or [])
        if added:
            nodes = [dict(n) for n in spec.get("nodes", [])]
            for node in added:
                node = dict(node)
                node["name"] = str(node.get("name", "")).replace(
                    "{{last_fill}}", self._last_fill)
                nodes.append(node)
            new["nodes"] = nodes
        key = str(spec.get("url", "") or "").rstrip("/")
        self._overrides[key] = new
        self._current = new
        return self._build(new)

    def _node(self, ref: str) -> dict[str, Any] | None:
        if self._current is None:
            return None
        for spec in self._current.get("nodes", []) or []:
            if str(spec.get("ref", "") or "") == ref:
                return spec
        return None

    # -- the driver seam -------------------------------------------------

    def fetch(self, url: str) -> Page:
        spec = self._spec_for(url)
        if self._current is not None:
            self._history.append(
                str(self._current.get("url", "") or ""))
        self._current = spec
        return self._build(spec)

    def act(self, action: Action, page: Page) -> Page:
        kind = (action.kind or "").lower()
        if kind == "goto":
            return self.fetch(action.target
                              or action.payload.get("url", ""))
        if kind == "wait":
            return self._build(self._current) if self._current else page
        if kind == "back":
            if self._history:
                self._current = self._spec_for(self._history.pop())
                return self._build(self._current)
            return page
        if kind == "press":
            if self._current is None:
                return page
            key = str(action.payload.get("key", "") or "Enter")
            transition = (self._current.get("on_press_enter", {})
                          if key == "Enter" else {})
            if transition:
                return self._apply_transition(self._current,
                                              dict(transition))
            return page
        if kind not in ("click", "fill", "submit", "select", "check"):
            return page
        if self._current is None:
            return page
        ref = str(action.target or "").removeprefix("ref:")
        node = self._node(ref)
        if node is None:
            return page
        if kind == "fill":
            value = str(action.payload.get("value", "") or "")
            self._values[ref] = value
            self._last_fill = value
            return self._build(self._current)
        if kind in ("click", "submit"):
            link = str(node.get("link", "") or "")
            if link:
                return self.fetch(link)
            transition = dict(node.get(
                "on_click" if kind == "click" else "on_submit",
                {}) or {})
            if transition:
                return self._apply_transition(self._current,
                                              transition)
            return page
        # select / check: the control's state moves, so the page
        # re-renders with the value set.
        self._values[ref] = str(action.payload.get("value", "true"))
        return self._build(self._current)


# ── the corpus ───────────────────────────────────────────────────────

def _step(kind: str, label: str = "", *, role: str = "",
          value: str = "", alternatives: list[str] | None = None,
          assertion: dict[str, Any] | None = None,
          wait_ms: int = 0, key: str = "") -> RecipeStep:
    payload: dict[str, str] = {}
    if role:
        payload["role"] = role
    if value:
        payload["value"] = value
    if key:
        payload["key"] = key
    return RecipeStep(kind=kind, target="", label=label,
                      payload=payload, wait_ms=wait_ms,
                      assertion=dict(assertion or {}),
                      alternatives=list(alternatives or []))


def _impl(recipe: Recipe, *, mode: str,
          site: str = "", slots: dict[str, str] | None = None,
          needs_session: bool = False,
          pages: list[ScriptedPageSpec] | None = None,
          expect_stop: dict[str, str] | None = None,
          tolerate_walls: list[str] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "kind": "webnav_recipe",
        "recipe": recipe.to_dict(),
        "mode": mode,
        "site": site,
        "slots": dict(slots or {}),
        "needs_session": bool(needs_session),
    }
    if pages is not None:
        out["pages"] = pages
    if expect_stop is not None:
        out["expect_stop"] = dict(expect_stop)
    if tolerate_walls is not None:
        out["tolerate_walls"] = list(tolerate_walls)
    return out


def _threads_inbox_pages() -> list[ScriptedPageSpec]:
    """The inbox surfaces from the fallback doc (§1.1–1.2, §1.5–1.6):
    home nav (button ``Messages``), the inbox list (one
    conversation), and one conversation with a compose box whose
    live name is ``Type a message`` — the primary ``Message``
    still matches it by substring, exactly as on the live page."""
    return [
        {"url": "https://www.threads.com/inbox", "title": "Threads",
         "text": "Messages",
         "nodes": [
             {"role": "link", "name": "Home", "ref": "e1",
              "link": "https://www.threads.com/"},
             {"role": "link", "name": "Test conversation", "ref": "e2",
              "link": "https://www.threads.com/inbox/conv-1"},
             {"role": "link", "name": "Requests", "ref": "e3",
              "link": "https://www.threads.com/inbox/requests"},
             {"role": "button", "name": "Compose", "ref": "e4"},
         ]},
        {"url": "https://www.threads.com/inbox/conv-1",
         "title": "Threads", "text": "Hello from the test",
         "nodes": [
             {"role": "paragraph", "name": "Hello from the test",
              "ref": "e10"},
             {"role": "textbox", "name": "Type a message", "ref": "e11"},
             {"role": "button", "name": "Send", "ref": "e12",
              "on_click": {"add_nodes": [
                  {"role": "paragraph", "name": "Message sent",
                   "ref": "e20"},
                  {"role": "paragraph", "name": "{{last_fill}}",
                   "ref": "e21"},
              ]}},
         ]},
    ]


def _threads_dm_send_impl() -> dict[str, Any]:
    """Threads DM send (doc §1.6), login-gated. The compose box
    is found by accessible name in the doc's order — ``Message``,
    ``Message...``, ``Type a message``, ``Send a message`` — and
    the send is verified by the sent text appearing on the page
    afterwards, exactly as the doc's step 6 requires. The assert
    names the proof message: a replay with a different message
    needs its assert updated (slots do not flow into
    assertions)."""
    recipe = Recipe(
        name="threads_dm_send", site="threads.com",
        goal=("Send a Threads direct message from the web inbox"),
        url_pattern="https://www.threads.com/inbox*",
        needs_session=True,
        element_labels=["Messages", "Test conversation",
                        "Type a message", "Send"],
        slots={"message": {"label": "Message text", "kind": "fill"}},
        steps=[
            _step("goto", "open inbox"),
            _step("assert", "inbox loaded",
                  assertion={"title_contains": "Threads"}),
            _step("click", "Test conversation", role="link"),
            _step("fill", "Message", role="textbox",
                  value="{{message}}",
                  alternatives=["Message...", "Type a message",
                                "Send a message"]),
            _step("click", "Send", role="button"),
            _step("assert", "send confirmed",
                  assertion={"text_contains": "Message sent"}),
            _step("assert", "sent text visible",
                  assertion={"text_contains":
                             "hello from the learn proof"}),
        ])
    recipe.steps[0].target = "https://www.threads.com/inbox"
    return _impl(recipe, mode="scripted",
                 site="threads",
                 slots={"message": "hello from the learn proof"},
                 needs_session=True,
                 pages=_threads_inbox_pages())


def _threads_dm_read_impl() -> dict[str, Any]:
    """Threads DM read (doc §1.5), login-gated: straight to
    ``/inbox`` (never the Messages nav while logged out — the
    login dialog intercepts the click, doc §1.4 trap 1), then the
    conversation list, then one conversation's messages."""
    recipe = Recipe(
        name="threads_dm_read", site="threads.com",
        goal="Read Threads direct messages from the web inbox",
        url_pattern="https://www.threads.com/inbox*",
        needs_session=True,
        element_labels=["Messages", "Test conversation", "Requests"],
        steps=[
            _step("goto", "open inbox"),
            _step("assert", "inbox loaded",
                  assertion={"title_contains": "Threads"}),
            _step("click", "Test conversation", role="link"),
            _step("assert", "conversation read",
                  assertion={"text_contains": "Hello from the test"}),
        ])
    recipe.steps[0].target = "https://www.threads.com/inbox"
    return _impl(recipe, mode="scripted",
                 site="threads", needs_session=True,
                 pages=_threads_inbox_pages())


def _threads_home_impl() -> dict[str, Any]:
    """Threads home, logged-out (doc §1.1, re-proven live
    2026-12-15: title ``Threads``, button ``Messages`` in the
    tree). No session needed — the public feed is visible. The
    ``arkose`` detection on this page is the doc's proven false
    positive (§1.4 trap 2: Arkose strings live in the page's JS
    bundles), so the recipe tolerates exactly that wall and no
    other."""
    recipe = Recipe(
        name="threads_home", site="threads.com",
        goal="Open Threads home and confirm the nav is readable",
        url_pattern="https://www.threads.com/*",
        element_labels=["Home", "Messages", "Search", "Create"],
        steps=[
            _step("goto", "open Threads home"),
            _step("assert", "home loaded",
                  assertion={"title_contains": "Threads"}),
            _step("assert", "nav readable",
                  assertion={"text_contains": "Messages"}),
        ])
    recipe.steps[0].target = "https://www.threads.com/"
    return _impl(recipe, mode="live", site="threads",
                 tolerate_walls=["arkose"])


def _threads_inbox_redirect_impl() -> dict[str, Any]:
    """The inbox redirect (doc §1.2, re-proven live 2026-12-15):
    ``/inbox`` logged-out lands on ``/login?next=...inbox``.
    A probe, not a flow: the expected stop IS the verification —
    the loop halts on the login wall (Arkose is a false positive
    on this page, doc §1.4 trap 2) or the plan completes after
    the redirect; either way the final URL must hold ``/login``."""
    recipe = Recipe(
        name="threads_inbox_redirect", site="threads.com",
        goal="Confirm the logged-out inbox redirects to login",
        url_pattern="https://www.threads.com/inbox*",
        element_labels=["Username, phone or email", "Log in"],
        steps=[_step("goto", "open inbox")])
    recipe.steps[0].target = "https://www.threads.com/inbox"
    return _impl(recipe, mode="live",
                 site="threads",
                 expect_stop={"url_contains": "/login",
                              "wall": "arkose"})


def _jiji_pages() -> list[ScriptedPageSpec]:
    """The Jiji post-ad surfaces (doc §2.2): the ``Sell`` entry,
    then the post-ad form — Title / Price / Description, Publish
    (``Post ad`` / ``Submit`` as fallbacks)."""
    return [
        {"url": "https://jiji.ng/", "title": "Jiji - Buy & Sell",
         "nodes": [
             {"role": "link", "name": "Sell", "ref": "e1",
              "link": "https://jiji.ng/post-ad"},
             {"role": "link", "name": "Post ad", "ref": "e2",
              "link": "https://jiji.ng/post-ad"},
             {"role": "searchbox", "name": "Search", "ref": "e3"},
         ]},
        {"url": "https://jiji.ng/post-ad", "title": "Post Free Ad",
         "nodes": [
             {"role": "textbox", "name": "Title", "ref": "e10"},
             {"role": "textbox", "name": "Price", "ref": "e11"},
             {"role": "textbox", "name": "Description", "ref": "e12"},
             {"role": "combobox", "name": "Category", "ref": "e13"},
             {"role": "button", "name": "Publish", "ref": "e14",
              "on_click": {"title": "Your ad is live",
                           "add_nodes": [
                               {"role": "paragraph",
                                "name": "Your ad is live", "ref": "e20"},
                           ]}},
         ]},
    ]


def _jiji_publish_impl() -> dict[str, Any]:
    """Jiji publish a listing (doc §2.2), login-gated. Entry by
    name (``Sell``, else ``Post ad``) — no hardcoded entry URL,
    exactly as the doc requires — then the pack fields, then
    Publish. Photos are honestly out of scope (the driver has no
    upload verb; the doc says so too)."""
    recipe = Recipe(
        name="jiji_publish_listing", site="jiji.ng",
        goal="Publish a Jiji listing from a listing pack",
        url_pattern="https://jiji.ng/*",
        needs_session=True,
        element_labels=["Sell", "Title", "Price", "Description",
                        "Publish"],
        slots={"title": {"label": "Ad title", "kind": "fill"},
               "price": {"label": "Price", "kind": "fill"},
               "description": {"label": "Description", "kind": "fill"}},
        steps=[
            _step("goto", "open Jiji"),
            _step("click", "Sell", role="link",
                  alternatives=["Post ad"]),
            _step("fill", "Title", role="textbox",
                  value="{{title}}"),
            _step("fill", "Price", role="textbox",
                  value="{{price}}"),
            _step("fill", "Description", role="textbox",
                  value="{{description}}"),
            _step("click", "Publish", role="button",
                  alternatives=["Post ad", "Submit"]),
            _step("assert", "ad live",
                  assertion={"text_contains": "Your ad is live"}),
        ])
    recipe.steps[0].target = "https://jiji.ng/"
    return _impl(recipe, mode="scripted",
                 site="jiji",
                 slots={"title": "Test headphones",
                        "price": "12345.00",
                        "description": "Test listing from the learn proof"},
                 needs_session=True, pages=_jiji_pages())


def _jiji_challenge_impl() -> dict[str, Any]:
    """The Jiji Cloudflare wall (doc §2.1, PROVEN): a fresh driver
    meets ``Just a moment...`` and the challenge does not clear
    in 60 s. A gate-detection probe: the expected stop is the
    loop halting on ``cloudflare-challenge`` — that IS the skill
    (knowing the wall is there before launching a publish)."""
    recipe = Recipe(
        name="jiji_home_challenge", site="jiji.ng",
        goal="Detect the Jiji Cloudflare challenge on a fresh driver",
        url_pattern="https://jiji.ng/*",
        element_labels=["Just a moment"],
        steps=[_step("goto", "open Jiji")])
    recipe.steps[0].target = "https://jiji.ng/"
    return _impl(recipe, mode="live",
                 site="jiji",
                 expect_stop={"wall": "cloudflare-challenge"})


def _konga_pages() -> list[ScriptedPageSpec]:
    """The Konga publish surfaces (doc §3.1, §3.3, §3.5 + fresh
    research 2026-12-15): homepage ``Sell on Konga`` → Seller HQ
    → ``Products`` → ``Add Product`` → the product form, saved
    for review."""
    return [
        {"url": "https://www.konga.com/",
         "title": ("Konga Nigeria | Online Shopping for Genuine "
                   "Electronics, Phones, Fashion & More"),
         "nodes": [
             {"role": "link", "name": "Sell on Konga", "ref": "e1",
              "link": "https://shq.konga.com/"},
             {"role": "searchbox",
              "name": ("Search for products, brands and "
                       "categories..."), "ref": "e2"},
         ]},
        {"url": "https://shq.konga.com/", "title": "Seller HQ",
         "text": "START SELLING ON KONGA",
         "nodes": [
             {"role": "link", "name": "Products", "ref": "e10",
              "link": "https://shq.konga.com/products"},
             {"role": "link", "name": "Login", "ref": "e11",
              "link": "https://shq.konga.com/account/login"},
             {"role": "link", "name": "SIGN UP", "ref": "e12",
              "link": "https://shq.konga.com/register"},
         ]},
        {"url": "https://shq.konga.com/products",
         "title": "Seller HQ - Products",
         "nodes": [
             {"role": "link", "name": "Add Product", "ref": "e20",
              "link": "https://shq.konga.com/products/new"},
         ]},
        {"url": "https://shq.konga.com/products/new",
         "title": "Seller HQ - Add Product",
         "nodes": [
             {"role": "textbox", "name": "Title", "ref": "e30"},
             {"role": "textbox", "name": "Price", "ref": "e31"},
             {"role": "textbox", "name": "Description", "ref": "e32"},
             {"role": "button", "name": "Save", "ref": "e33",
              "on_click": {"title": "Seller HQ - Products",
                           "add_nodes": [
                               {"role": "paragraph",
                                "name": "Product submitted for review",
                                "ref": "e40"},
                           ]}},
         ]},
    ]


def _konga_publish_impl() -> dict[str, Any]:
    """Konga publish a product (doc §3.5), login-gated. The entry
    is the PROVEN homepage link ``Sell on Konga`` (doc §3.1);
    the form is Products > Add Product (fresh research); submit
    is Save (Publish / Create product / Submit as fallbacks)."""
    recipe = Recipe(
        name="konga_publish_listing", site="konga.com",
        goal="Publish a Konga product from a listing pack",
        url_pattern="https://*.konga.com/*",
        needs_session=True,
        element_labels=["Sell on Konga", "Products", "Add Product",
                        "Title", "Price", "Description", "Save"],
        slots={"title": {"label": "Product title", "kind": "fill"},
               "price": {"label": "Price", "kind": "fill"},
               "description": {"label": "Description", "kind": "fill"}},
        steps=[
            _step("goto", "open Konga"),
            _step("click", "Sell on Konga", role="link"),
            _step("click", "Products", role="link"),
            _step("click", "Add Product", role="link"),
            _step("fill", "Title", role="textbox",
                  value="{{title}}"),
            _step("fill", "Price", role="textbox",
                  value="{{price}}"),
            _step("fill", "Description", role="textbox",
                  value="{{description}}"),
            _step("click", "Save", role="button",
                  alternatives=["Publish", "Create product",
                                "Submit"]),
            _step("assert", "submitted",
                  assertion={"text_contains":
                             "submitted for review"}),
        ])
    recipe.steps[0].target = "https://www.konga.com/"
    return _impl(recipe, mode="scripted",
                 site="konga",
                 slots={"title": "Test headphones",
                        "price": "12345.00",
                        "description": "Test listing from the learn proof"},
                 needs_session=True, pages=_konga_pages())


def _konga_home_impl() -> dict[str, Any]:
    """Konga home → Seller HQ (doc §3.1, PROVEN): the banner link
    ``Sell on Konga`` lands on Seller HQ. No session needed for
    the entry — the login wall comes later, at the form."""
    recipe = Recipe(
        name="konga_home_sell_entry", site="konga.com",
        goal="Open Konga home and follow Sell on Konga to Seller HQ",
        url_pattern="https://www.konga.com/*",
        element_labels=["Sell on Konga"],
        steps=[
            _step("goto", "open Konga"),
            _step("assert", "home loaded",
                  assertion={"title_contains": "Konga"}),
            _step("click", "Sell on Konga", role="link"),
            _step("assert", "seller HQ reached",
                  assertion={"title_contains": "Seller HQ"}),
        ])
    recipe.steps[0].target = "https://www.konga.com/"
    return _impl(recipe, mode="live",
                 site="konga")


def _konga_hq_impl() -> dict[str, Any]:
    """Seller HQ root (doc §3.3, PROVEN): title ``Seller HQ``,
    the ``START SELLING ON KONGA`` call to action, Login / SIGN
    UP links."""
    recipe = Recipe(
        name="konga_seller_hq", site="konga.com",
        goal="Open Seller HQ and confirm the seller entry points",
        url_pattern="https://shq.konga.com/*",
        element_labels=["Login", "SIGN UP", "START SELLING ON KONGA"],
        steps=[
            _step("goto", "open Seller HQ"),
            _step("assert", "hq loaded",
                  assertion={"title_contains": "Seller HQ"}),
            _step("assert", "cta present",
                  assertion={"text_contains":
                             "START SELLING ON KONGA"}),
        ])
    recipe.steps[0].target = "https://shq.konga.com/"
    return _impl(recipe, mode="live", site="konga")


def _konga_404_impl() -> dict[str, Any]:
    """The seller-centre 404 (doc §3.2, PROVEN): the seller
    centre is NOT ``konga.com/seller-center`` — that path 404s,
    and the real centre is the ``shq.konga.com`` subdomain. A
    negative recipe: knowing the wrong path is a skill too."""
    recipe = Recipe(
        name="konga_seller_center_404", site="konga.com",
        goal="Confirm konga.com/seller-center is a dead path",
        url_pattern="https://www.konga.com/seller-center",
        element_labels=["Page Not Found"],
        steps=[
            _step("goto", "open seller-center path"),
            _step("assert", "404 confirmed",
                  assertion={"title_contains": "Page Not Found"}),
        ])
    recipe.steps[0].target = "https://www.konga.com/seller-center"
    return _impl(recipe, mode="live",
                 site="konga")


def _selector_fallbacks_impl() -> dict[str, Any]:
    """Selector resilience (researched 2026-12-15, Playwright
    locator docs): role + accessible name first, CSS/XPath last
    — and a step's fallback names are tried in order. The proof
    page names its compose box ``Write something``: the primary
    ``Message`` and the doc's other compose names all miss, so
    the run passes ONLY because the alternatives are tried. The
    same recipe with the alternatives stripped is the control —
    it must fail (see the tests)."""
    recipe = Recipe(
        name="selector_fallbacks", site="example.test",
        goal=("Prove a recipe step falls back through alternative "
              "accessible names when the primary name is absent"),
        url_pattern="https://example.test/compose",
        element_labels=["Write something", "Send"],
        slots={"message": {"label": "Message text", "kind": "fill"}},
        steps=[
            _step("goto", "open compose page"),
            _step("fill", "Message", role="textbox",
                  value="{{message}}",
                  alternatives=["Message...", "Type a message",
                                "Write something"]),
            _step("click", "Send", role="button"),
            _step("assert", "send confirmed",
                  assertion={"text_contains": "Message sent"}),
        ])
    recipe.steps[0].target = "https://example.test/compose"
    pages = [
        {"url": "https://example.test/compose", "title": "Compose",
         "nodes": [
             {"role": "textbox", "name": "Write something",
              "ref": "e1"},
             {"role": "button", "name": "Send", "ref": "e2",
              "on_click": {"add_nodes": [
                  {"role": "paragraph", "name": "Message sent",
                   "ref": "e10"},
              ]}},
         ]},
    ]
    return _impl(recipe, mode="scripted",
                 site="example.test",
                 slots={"message": "fallback proof"},
                 pages=pages)


def _session_reuse_impl() -> dict[str, Any]:
    """Session reuse (researched 2026-12-15, Playwright
    storage-state docs): sign in once, save the storage state,
    every later context starts already signed in. The skill is
    the gate itself — the recipe refuses without a session
    marker and proceeds with one — proven here over the Threads
    inbox read, so the gate and the replay are exercised
    together."""
    impl = _threads_dm_read_impl()
    impl["recipe"]["name"] = "session_reuse"
    impl["recipe"]["goal"] = (
        "Prove a login-gated recipe reuses a saved session "
        "instead of signing in again")
    return impl


_CORPUS_BUILDERS: dict[str, Any] = {
    "threads_dm_send": _threads_dm_send_impl,
    "threads_dm_read": _threads_dm_read_impl,
    "threads_home": _threads_home_impl,
    "threads_inbox_redirect": _threads_inbox_redirect_impl,
    "jiji_publish_listing": _jiji_publish_impl,
    "jiji_home_challenge": _jiji_challenge_impl,
    "konga_publish_listing": _konga_publish_impl,
    "konga_home_sell_entry": _konga_home_impl,
    "konga_seller_hq": _konga_hq_impl,
    "konga_seller_center_404": _konga_404_impl,
    "selector_fallbacks": _selector_fallbacks_impl,
    "session_reuse": _session_reuse_impl,
}


def corpus_recipe_names() -> list[str]:
    """The first corpus: every recipe in this slice, by name."""
    return sorted(_CORPUS_BUILDERS)


def corpus_recipe(name: str) -> dict[str, Any] | None:
    """The skill implementation for one corpus recipe (None when
    the name is not in the corpus). The returned dict is what the
    learner records as the skill's implementation — a Recipe, a
    mode, slots, the session gate, and (scripted) the recorded
    pages."""
    builder = _CORPUS_BUILDERS.get(str(name or ""))
    return builder() if builder is not None else None


# ── verify ───────────────────────────────────────────────────────────

def _live_driver(impl: dict[str, Any]) -> CdpDriver:
    """The live driver for a run. Proxy / Chromium path / TLS
    behaviour come from the skill first, then the environment
    (``NM_WEBNAV_PROXY`` as JSON, ``NM_WEBNAV_CHROMIUM_PATH``,
    ``NM_WEBNAV_IGNORE_HTTPS_ERRORS=1``) — nothing cell-specific
    is baked in; a box with a normal egress passes nothing and
    gets the managed build with validation on."""
    proxy = impl.get("proxy")
    if proxy is None:
        raw = os.environ.get("NM_WEBNAV_PROXY", "")
        proxy = json.loads(raw) if raw.strip() else None
    chromium_path = (impl.get("chromium_path")
                     or os.environ.get("NM_WEBNAV_CHROMIUM_PATH")
                     or None)
    ignore_tls = bool(impl.get("ignore_https_errors",
                               os.environ.get(
                                   "NM_WEBNAV_IGNORE_HTTPS_ERRORS",
                                   "") == "1"))
    return CdpDriver(headless=True, proxy=proxy,
                     ignore_https_errors=ignore_tls,
                     executable_path=chromium_path)


def _run_recipe(recipe: Recipe, *, driver: Any,
                slots: dict[str, str],
                tolerate_walls: list[str] | None = None) -> dict[str, Any]:
    """One recipe through the real loop. Returns the
    ``run_text_plan`` result, with the plan's own assert steps as
    the post-conditions. ``tolerate_walls`` names detections the
    recipe has PROVEN are false positives on this site (Threads'
    Arkose strings in its JS bundles — doc §1.4 trap 2); only
    those continue past the wall, everything else stops the run
    honestly."""
    plan = recipe_to_plan(recipe, slots=slots)
    start = str(recipe.steps[0].target or "") if recipe.steps else ""
    tolerated = {str(w or "").lower() for w in (tolerate_walls or [])}

    def _on_blocked(_obs: Any, detection: str) -> str:
        return ("continue"
                if str(detection or "").lower() in tolerated
                else "stop")

    return run_text_plan(driver, plan, start, goal=recipe.goal,
                         autonomy="act_silent",
                         max_steps=len(plan) + 5,
                         on_blocked=_on_blocked if tolerated else None)


def _judge(recipe: Recipe, result: dict[str, Any], *,
           expect_stop: dict[str, str] | None) -> tuple[bool, str]:
    """Did the run prove the recipe? The normal bar: the plan
    completed and every executed step verified. A probe recipe
    (``expect_stop``) passes on its expected stop instead — the
    loop halting on the named wall, or the plan completing after
    the redirect the probe exists to confirm."""
    stopped = str(result.get("stopped_reason", "") or "")
    final_url = str(result.get("final_url", "") or "")
    journal = result.get("navigator_journal", []) or []
    unverified = [entry for entry in journal
                  if not entry.get("verified")]
    if expect_stop:
        wall = str(expect_stop.get("wall", "") or "")
        url_want = str(expect_stop.get("url_contains", "") or "")
        wall_hit = bool(wall) and wall in stopped
        url_hit = bool(url_want) and url_want in final_url
        plan_ok = bool(result.get("plan_done"))
        if url_want and not url_hit:
            return False, (
                f"probe {recipe.name!r}: expected the run to land "
                f"on a URL containing {url_want!r}, ended on "
                f"{final_url!r} ({stopped or 'no stop reason'})")
        if wall and not wall_hit and not plan_ok:
            return False, (
                f"probe {recipe.name!r}: expected the loop to halt "
                f"on wall {wall!r}, stopped with "
                f"{stopped or 'no stop reason'}")
        if not wall and not url_want:
            return False, (
                f"probe {recipe.name!r} declares no expected stop")
        return True, (
            f"probe stop as expected: {stopped or 'plan completed'}; "
            f"final_url={final_url}")
    if not result.get("plan_done"):
        return False, (
            f"plan incomplete for {recipe.name!r}: "
            f"{result.get('last_blocked') or stopped or 'no reason'}; "
            f"final_url={final_url}")
    if unverified:
        first = unverified[0]
        return False, (
            f"step {first.get('step')} of {recipe.name!r} ran "
            "unverified — a failed verification is a failed action, "
            "never a pass")
    return True, (
        f"plan complete, {len(journal)} step(s) all verified; "
        f"final_url={final_url}")


def verify_webnav_skill(skill: dict[str, Any]) -> dict[str, Any]:
    """Run a webnav skill's recipe; return ``{"ok", "evidence"}``.

    Only ``webnav_recipe`` runs. The session gate fires first
    for ``needs_session`` recipes (no marker → an honest
    login-gated refusal, never a fake login); then the recipe
    replays live or scripted through the real decider + loop +
    read-back verifier. A live run that dies on the cell's
    network is rejected as cell-blocked, not as a bad recipe.
    The evidence always names the mode, the steps, and the final
    URL, so a later reader can tell a live proof from a scripted
    one at a glance. Never raises.
    """
    skill = skill or {}
    impl = skill.get("implementation") or {}
    name = str(skill.get("name") or impl.get("technique") or "?")
    if str(impl.get("kind") or "") != "webnav_recipe":
        return {"ok": False,
                "evidence": f"no runnable webnav recipe for {name!r} "
                            f"(kind {impl.get('kind')!r}) — refusing "
                            "to claim it"}
    t0 = time.monotonic()
    try:
        recipe = Recipe.from_dict(dict(impl.get("recipe") or {}))
    except Exception as exc:  # noqa: BLE001 - a bad record refuses
        return {"ok": False,
                "evidence": f"recipe for {name!r} does not parse: "
                            f"{exc} — refusing"}
    if not recipe.name or not recipe.steps:
        return {"ok": False,
                "evidence": f"recipe for {name!r} is empty — refusing"}
    mode = str(impl.get("mode") or "scripted").lower()
    if mode not in ("live", "scripted"):
        return {"ok": False,
                "evidence": f"unknown verify mode {mode!r} for "
                            f"{name!r} — refusing"}
    site = str(impl.get("site") or recipe.site or "")
    # The session gate: a login-gated recipe never runs without
    # the marker, in either mode — the marker stands in for the
    # owner's sign-in, and the live leg still needs the real one.
    if impl.get("needs_session"):
        marker = session_file_for(
            site, override=str(impl.get("session_file") or "") or None)
        if marker is None:
            return {"ok": False,
                    "evidence": (
                        f"login-gated: no signed-in session for "
                        f"{site or recipe.site or '?'} — sign in "
                        "once on the owner's box and save the "
                        "storage state "
                        "($NM_HOME/browser-fallback/<site>-session.json "
                        "or NM_BROWSER_<SITE>_STATE); see "
                        "docs/BROWSER_FALLBACK_RECIPES.md §0 — "
                        "refusing to claim a proof that needs a "
                        "session nobody holds")}
    slots = {str(k): str(v) for k, v in
             (impl.get("slots") or {}).items()}
    expect_stop = dict(impl.get("expect_stop") or {})
    driver: Any = None
    live = False
    try:
        if mode == "live":
            try:
                driver = _live_driver(impl)
            except Exception as exc:  # noqa: BLE001 - launch is data
                blocked = _cell_blocked_reason(str(exc))
                if blocked:
                    return {"ok": False,
                            "evidence": (
                                f"live driver would not start here "
                                f"({blocked}) — unreachable from "
                                "this cell; re-run on the user's box")}
                return {"ok": False,
                        "evidence": f"live driver failed to start: "
                                    f"{exc}"}
            live = True
        else:
            pages = impl.get("pages")
            if not isinstance(pages, list) or not pages:
                return {"ok": False,
                        "evidence": f"scripted recipe {name!r} "
                                    "carries no recorded pages — "
                                    "refusing"}
            driver = ScriptedDriver(pages)
        try:
            result = _run_recipe(recipe, driver=driver, slots=slots,
                                 tolerate_walls=list(
                                     impl.get("tolerate_walls") or []))
        except ValueError as exc:
            # recipe_to_plan failing fast (unresolved slot, bad
            # target) is a refusal that names the cause.
            return {"ok": False,
                    "evidence": f"recipe {recipe.name!r} will not "
                                f"run: {exc}"}
        except Exception as exc:  # noqa: BLE001 - a failed run refuses
            blocked = _cell_blocked_reason(str(exc))
            if blocked and live:
                return {"ok": False,
                        "evidence": (
                            f"live run of {recipe.name!r} died on "
                            f"the cell's network ({blocked}) — "
                            "unreachable from this cell; re-run on "
                            "the user's box")}
            return {"ok": False,
                    "evidence": f"run of {recipe.name!r} raised: "
                                f"{type(exc).__name__}: {exc}"}
        ok, detail = _judge(recipe, result,
                            expect_stop=expect_stop or None)
        secs = time.monotonic() - t0
        if mode == "live":
            evidence = (
                f"LIVE replay of {recipe.name!r} in {secs:.1f}s: "
                f"{detail}")
        else:
            evidence = (
                f"SCRIPTED replay of {recipe.name!r} in {secs:.1f}s "
                f"against recorded pages "
                f"({len(impl.get('pages') or [])} page(s)): {detail}")
        if not ok:
            evidence += " — REJECTED"
            blocked = _cell_blocked_reason(
                str(result.get("stopped_reason", "") or ""))
            if blocked and live:
                evidence += (f" (cell network: {blocked} — "
                             "unreachable from this cell; re-run on "
                             "the user's box)")
        return {"ok": ok, "evidence": evidence}
    finally:
        close = getattr(driver, "close", None)
        if callable(close):
            # Teardown is best effort; a close failure must not
            # mask the verification result.
            with contextlib.suppress(Exception):
                close()


# ── implement (extracted technique → concrete recipe) ───────────────

#: Keyword rules mapping an extracted technique's own words to a
#: corpus recipe. Ordered: the mechanism skills first (their
#: names are distinctive), then the site recipes (DM before home,
#: publish before home — a technique that names a flow must map
#: to the flow, not the landing page). A technique that matches
#: nothing gets the generic recipe — and the verifier refuses
#: it, so the registry never claims an unmapped technique.
def implement_webnav_technique(technique: dict[str, Any]
                               ) -> dict[str, Any]:
    technique = technique or {}
    # Wave 28: source titles are context too — a step extracted from
    # "Threads DM send" belongs to that flow even when the step text
    # alone never names the site.
    _src_titles = " ".join(
        str(s.get("title") or "") for s in
        (technique.get("sources") or []) if isinstance(s, dict))
    text = " ".join([
        str(technique.get("name") or ""),
        str(technique.get("description") or ""),
        _src_titles,
    ]).lower()
    # Word matching for the short disambiguators: substring
    # matching lies here ("threads" contains "read").
    words = set(re.findall(r"[a-z0-9]+", text))
    sources = technique.get("sources") or []

    def _recipe(impl: dict[str, Any]) -> dict[str, Any]:
        out = dict(impl)
        out["technique"] = str(technique.get("name") or "")
        out["sources"] = sources
        return out

    if (any(w.startswith("selector") for w in words)
            or any(w.startswith("locator") for w in words)
            or "aria" in words or "getbyrole" in words
            or "resilien" in text
            or "alternative name" in text or "fallback name" in text
            or "role + name" in text or "role and name" in text):
        return _recipe(corpus_recipe("selector_fallbacks") or {})
    if ("storage state" in text or "storage" in words
            or "storagestate" in words
            or "session reuse" in text
            or "sign in once" in text or "signed-in state" in text
            or "reusing login" in text
            or "authenticated state" in text
            or "state file" in text
            or "reuse existing authentication" in text):
        return _recipe(corpus_recipe("session_reuse") or {})
    if "threads" in words:
        flow = ("dm" in words or "send" in words
                or "message" in words or "inbox" in words
                or "direct message" in text)
        if flow:
            if ("redirect" in text or "login" in words
                    or "log in" in text):
                return _recipe(corpus_recipe("threads_inbox_redirect")
                               or {})
            if "read" in words or "conversation" in words:
                return _recipe(corpus_recipe("threads_dm_read") or {})
            return _recipe(corpus_recipe("threads_dm_send") or {})
        if "home" in words:
            return _recipe(corpus_recipe("threads_home") or {})
        if "login" in words or "log in" in text:
            # The login page itself: the redirect's target, not
            # the home page.
            return _recipe(corpus_recipe("threads_inbox_redirect")
                           or {})
        return _recipe(corpus_recipe("threads_home") or {})
    if "jiji" in words and ("challenge" in text
                           or "cloudflare" in text
                           or "just a moment" in text):
        # The wall first: a challenge text also says "publish",
        # and the wall — not the form — is the skill there.
        return _recipe(corpus_recipe("jiji_home_challenge") or {})
    if "jiji" in words and ("publish" in text or "post ad" in text
                           or "sell" in words or "listing" in text):
        return _recipe(corpus_recipe("jiji_publish_listing") or {})
    if "jiji" in words:
        return _recipe(corpus_recipe("jiji_publish_listing") or {})
    if "konga" in text and ("publish" in text or "add product" in text
                            or "list product" in text
                            or "listing" in text):
        return _recipe(corpus_recipe("konga_publish_listing") or {})
    if "konga" in text and ("seller hq" in text or "shq" in text):
        return _recipe(corpus_recipe("konga_seller_hq") or {})
    if "konga" in text and ("seller-center" in text
                            or "404" in text or "dead path" in text):
        return _recipe(corpus_recipe("konga_seller_center_404")
                       or {})
    if "konga" in text:
        return _recipe(corpus_recipe("konga_home_sell_entry") or {})
    # No mapping — the generic recipe, which verify refuses.
    return {
        "kind": "recipe",
        "technique": str(technique.get("name") or ""),
        "description": str(technique.get("description") or ""),
        "sources": sources,
    }


# ── publish (a learned recipe joins the browser path) ───────────────

def publish_recipe(db: Any, impl: dict[str, Any]) -> str:
    """Save a learned webnav recipe into the durable recipe store
    (``browser_recipes``), so ``/browser recipe list|replay``
    and the next drive can use it — the learned skill becomes a
    replayable recipe, not just a registry row. Returns the
    recipe name. Raises ValueError when the implementation holds
    no recipe."""
    recipe_dict = dict((impl or {}).get("recipe") or {})
    if not recipe_dict:
        raise ValueError("no recipe to publish")
    recipe = Recipe.from_dict(recipe_dict)
    store = DurableRecipeStore(db)
    store.save(recipe)
    return recipe.name


# ── registration ────────────────────────────────────────────────────

def register_webnav(db: Any = None):
    """Register the webnav module (also runs at import, in memory)."""
    return register_module(
        "webnav",
        interests=list(WEBNAV_INTERESTS),
        verify=verify_webnav_skill,
        implement=implement_webnav_technique,
        db=db,
    )


# The one registration call — runs at import, in memory only
# (the tick persists it when it has a DB).
register_webnav()
