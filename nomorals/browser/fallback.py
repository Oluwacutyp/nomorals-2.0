"""Browser fallback rung for capabilities with no API route.

Where :mod:`nomorals.core.endpoint_backends` decides, this module acts:
for ``threads_dm``, ``jiji_publish``, ``konga_publish`` and the generic
``web_action`` it drives the site's own web UI with the non-visual
:class:`nomorals.browser.dom_driver.DomDriver` (accessibility tree,
refs — never screenshots or a visual model).

Design rules, all inherited from the census
(``browser-nav-census/census-social-fallback.md`` §6/§8):

* **Router decides, driver acts.** Callers go through
  :func:`nomorals.core.endpoint_backends.call` (or the helpers here,
  which do); this module never re-implements routing or receipts.
* **One circuit breaker per site** (``core/retry.py`` ``BreakerRegistry``)
  so a flapping login wall or Cloudflare challenge trips the breaker
  instead of hammering the site.
* **A browser failure is a structured failure, never a pretend
  success.** Recipes raise :class:`BrowserUnavailable` (wrapping the
  driver's coded error); callers turn that into the failed
  ``PostResult`` / ``draft_ready`` result with an error code.
* **Login is the owner's, never Devon's.** A browser run needs a
  logged-in session (Playwright ``storage_state`` at
  ``$NM_HOME/browser-fallback/<site>-session.json``); without one the
  recipe fails honestly with ``login_wall`` and the caller falls back
  to the human checkpoint. This module never fills a login form and
  never asks for credentials.
* **No invented selectors.** Recipes find controls by role + accessible
  name (the live public surface, mapped in
  ``docs/BROWSER_FALLBACK_RECIPES.md``). A control that is not found
  is an honest failure naming what was looked for — never a guess.
  Steps that only exist behind a login are marked DOCUMENTED-ONLY in
  that doc: mapped from the public surface, not proven live here.

Env knobs (all optional; defaults are the safe ones):

* ``NM_BROWSER_<SITE>_MANUAL_ONLY=1`` (``jiji`` / ``konga``) or
  ``NM_BROWSER_PUBLISH_MANUAL_ONLY=1`` — skip the browser attempt and
  go straight to the owner-publish checkpoint. Default: browser
  attempt first, checkpoint only if it fails.
* ``NM_BROWSER_<SITE>_STATE`` — path to the site's Playwright
  ``storage_state`` JSON (the logged-in session). Default:
  ``$NM_HOME/browser-fallback/<site>-session.json``.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..core.endpoint_backends import BrowserUnavailable
from ..core.logging_setup import get_logger
from ..core.retry import BreakerRegistry, CircuitOpen
from .dom_driver import DomDriver, DomDriverError

_log = get_logger(__name__)

__all__ = [
    "BROWSER_DM_CAPABILITIES",
    "BROWSER_POST_CAPABILITIES",
    "browser_dm_capability",
    "browser_post_capability",
    "browser_site",
    "get_breaker",
    "breaker_snapshot",
    "manual_only",
    "storage_state_path",
    "browser_session_ready",
    "make_dom_driver",
    "run_browser_capability",
    "threads_dm_via_browser",
    "publish_listing_via_browser",
    "threads_dm_read",
    "threads_dm_send",
    "jiji_publish_listing",
    "konga_publish_listing",
    "web_action_run",
]

# ---------------------------------------------------------------------------
# Capability -> site
# ---------------------------------------------------------------------------

#: Browser-rung capability -> short site key (the breaker name, the
#: session file, the ``NM_BROWSER_<SITE>_*`` env prefix).
CAPABILITY_SITES: dict[str, str] = {
    "threads_dm": "threads",
    "jiji_publish": "jiji",
    "konga_publish": "konga",
    "web_action": "web",
}

#: Site key -> the site's home origin (used in messages and receipts).
SITE_ORIGINS: dict[str, str] = {
    "threads": "threads.com",
    "jiji": "jiji.ng",
    "konga": "konga.com",
    "web": "web",
}

#: Platform name -> browser DM capability, for the drafts fallback
#: (:func:`nomorals.social.drafts._execute_dm_reply`): when an adapter
#: returns the base-class "DMs not supported" refusal, the DM draft
#: retries once through this capability instead of failing outright.
BROWSER_DM_CAPABILITIES: dict[str, str] = {
    "threads": "threads_dm",
}

#: Platform name -> browser *post* capability, for
#: :meth:`nomorals.social.manager.SocialManager._publish_one`. Empty in
#: this slice: no browser post rung is wired (Instagram text-only /
#: local-file posting is a later slice), so a failed API post is never
#: retried through a browser here — the hook exists and is consulted,
#: and today it always answers "no rung".
BROWSER_POST_CAPABILITIES: dict[str, str] = {}


def browser_site(capability: str) -> str:
    """Short site key for a browser-rung capability (``""`` when none)."""
    return CAPABILITY_SITES.get((capability or "").strip(), "")


def browser_dm_capability(platform: str) -> str:
    """Browser DM capability for a platform name (``""`` when none)."""
    return BROWSER_DM_CAPABILITIES.get((platform or "").strip().lower(), "")


def browser_post_capability(platform: str) -> str:
    """Browser post capability for a platform name (``""`` when none)."""
    return BROWSER_POST_CAPABILITIES.get((platform or "").strip().lower(), "")


# ---------------------------------------------------------------------------
# Circuit breakers — one per site
# ---------------------------------------------------------------------------

#: Three consecutive site failures open the breaker for five minutes;
#: the next call then probes half-open. A flapping login wall or
#: Cloudflare challenge trips the breaker instead of hammering the site.
_BREAKERS = BreakerRegistry(failure_threshold=3, reset_timeout=300.0)


def get_breaker(site: str):  # -> CircuitBreaker
    """The shared breaker for one site (``browser:<site>``)."""
    return _BREAKERS.get(f"browser:{(site or '').strip() or 'web'}")


def breaker_snapshot() -> dict[str, Any]:
    """All browser breakers, for status output."""
    return _BREAKERS.snapshot()


# ---------------------------------------------------------------------------
# Config — manual-only mode, session path, driver construction
# ---------------------------------------------------------------------------

def _env_flag(*names: str) -> bool:
    for name in names:
        if (os.environ.get(name) or "").strip().lower() in ("1", "true", "yes", "on"):
            return True
    return False


def manual_only(site: str, explicit: bool | None = None) -> bool:
    """True when publishes for ``site`` must stay owner-manual.

    ``explicit`` (a call-site argument) wins; otherwise the env knobs
    ``NM_BROWSER_<SITE>_MANUAL_ONLY`` / ``NM_BROWSER_PUBLISH_MANUAL_ONLY``.
    Default False: the browser attempt runs first and the owner
    checkpoint is the fallback when it fails.
    """
    if explicit is not None:
        return bool(explicit)
    key = (site or "").strip().upper()
    return _env_flag(f"NM_BROWSER_{key}_MANUAL_ONLY", "NM_BROWSER_PUBLISH_MANUAL_ONLY")


def storage_state_path(site: str, explicit: str | os.PathLike[str] | None = None) -> Path:
    """Where the site's logged-in session lives (Playwright storage_state).

    ``explicit`` wins, then ``NM_BROWSER_<SITE>_STATE``, then
    ``$NM_HOME/browser-fallback/<site>-session.json``. This is the
    fallback's own file — the driver persists refreshed sessions back
    here on close.
    """
    if explicit is not None:
        return Path(explicit).expanduser()
    env = (os.environ.get(f"NM_BROWSER_{(site or '').strip().upper()}_STATE") or "").strip()
    if env:
        return Path(env).expanduser()
    from ..core.paths import nm_path

    return nm_path("browser-fallback", f"{(site or 'web').strip()}-session.json")


#: BrowserService session name per site — the rendered-tab storage the
#: owner's login already persists in (Jiji/Konga login checkpoints
#: sign in there; see ``connectors/jiji.py`` ``login``). The fallback
#: seeds its own state file from these; it never writes back to the
#: service's copy.
SERVICE_SESSIONS: dict[str, str] = {
    "jiji": "jiji",
    "konga": "konga",
    "threads": "threads",
}


def _service_state_path(site: str) -> Path:
    """The BrowserService rendered state for ``site``'s session, if any."""
    try:
        from .daemon import default_data_dir

        root = default_data_dir()
    except Exception:  # noqa: BLE001 - the default is the fallback
        root = Path.home() / ".nomorals" / "browser-service"
    session = SERVICE_SESSIONS.get((site or "").strip(), (site or "").strip())
    return Path(root) / "cookies" / session / "playwright-storage.json"


def browser_session_ready(site: str, *, driver: Any = None,
                          driver_factory: Any = None) -> bool:
    """True when a browser attempt for ``site`` has a session to work with.

    A caller-supplied driver or driver factory vouches for its own
    driver; otherwise the fallback state file or the BrowserService
    rendered state must exist. Without a session the attempt would fail
    at the login wall anyway — and launching a Chromium just to prove
    that is wasteful (and, in a test run, wrong). Callers use this as
    the gate: no session → skip the browser attempt and keep the owner
    checkpoint.
    """
    if driver is not None or driver_factory is not None:
        return True
    if storage_state_path(site).is_file():
        return True
    return _service_state_path(site).is_file()


def make_dom_driver(
    site: str,
    *,
    storage_state: str | os.PathLike[str] | None = None,
    proxy: dict[str, Any] | None = None,
    ignore_https_errors: bool = False,
    ca_bundle: str | os.PathLike[str] | None = None,
) -> DomDriver:
    """A fresh :class:`DomDriver` for ``site`` (a launch the caller owns).

    Starts from the site's stored session when the state file exists
    (the owner's login, performed once on their box — never here);
    without a state file the driver starts logged-out and the recipes
    fail honestly at the login wall. Direct internet by default (the
    user's box); ``proxy`` / ``ignore_https_errors`` / ``ca_bundle``
    are the sandbox/MITM escape hatches, not product defaults.
    """
    state_path = storage_state_path(site, storage_state)
    if not state_path.is_file():
        # Seed from the BrowserService rendered state (the owner's
        # login via the connectors' login checkpoints) — copied, never
        # moved: the service keeps owning its copy.
        service_state = _service_state_path(site)
        if service_state.is_file():
            try:
                import shutil

                state_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(service_state, state_path)
                _log.info(
                    "browser fallback: seeded %s session from the browser service state",
                    site)
            except Exception:  # noqa: BLE001 - seeding is best-effort
                _log.debug("browser fallback: could not seed %s session", site,
                           exc_info=True)
    return DomDriver(
        launch=True,
        session_name=f"browser-{site}",
        storage_state_path=state_path,
        proxy=proxy,
        ignore_https_errors=ignore_https_errors,
        ca_bundle=ca_bundle,
    )


# ---------------------------------------------------------------------------
# Recipes — driver in, plain data out; raise on failure, never fake
# ---------------------------------------------------------------------------

def _login_wall(site: str, detail: str = "") -> BrowserUnavailable:
    origin = SITE_ORIGINS.get(site, site)
    return BrowserUnavailable(
        f"browser/{origin} needs a logged-in session — the page is a login wall"
        + (f" ({detail})" if detail else "")
        + "; sign in once on the owner's box (the session persists in the "
        "browser-fallback storage state) or use the owner-publish checkpoint"
    )


def _require_logged_in(driver: Any, site: str) -> None:
    """Raise the login-wall error when the driver landed on a sign-in page.

    Only the login wall counts: the driver's ``challenge_wall`` flag is
    a heuristic and fires on threads.com's plain login page (Arkose
    strings in its JS bundles), so it is deliberately NOT treated as a
    block here — the login form itself is what matters.
    """
    url = str(getattr(driver, "url", "") or "")
    if "/login" in url or "signin" in url or "sign-in" in url:
        raise _login_wall(site, f"landed on {url}")
    try:
        wall = (driver.observe() or {}).get("wall", "")
    except Exception:  # noqa: BLE001 - a failed observe is not a login wall
        wall = ""
    if wall == "login_wall":
        raise _login_wall(site, f"login wall at {url}")


def _find_or_raise(driver: Any, role: str, name: str, *, what: str) -> dict[str, Any]:
    found = driver.find(role=role, name=name)
    if not found:
        raise BrowserUnavailable(
            f"browser could not find {what} "
            f"(role={role!r} name~{name!r}) on {getattr(driver, 'url', '')} — "
            "the site's layout may have changed; see docs/BROWSER_FALLBACK_RECIPES.md"
        )
    return found


def _textbox_by_names(driver: Any, names: list[str], *, what: str) -> dict[str, Any]:
    """First matching textbox by accessible-name candidates, in order."""
    for name in names:
        found = driver.find(role="textbox", name=name)
        if found:
            return found
    raise BrowserUnavailable(
        f"browser could not find the {what} field "
        f"(tried textbox names: {', '.join(names)}) on {getattr(driver, 'url', '')} — "
        "the site's layout may have changed; see docs/BROWSER_FALLBACK_RECIPES.md"
    )


# --- Threads DMs -----------------------------------------------------------

THREADS_HOME = "https://www.threads.com/"
THREADS_INBOX = "https://www.threads.com/inbox"
THREADS_LOGIN = "https://www.threads.com/login"

#: Conversation links on the inbox page carry the conversation id as
#: the last path segment of an ``/inbox/<id>`` URL (DOCUMENTED-ONLY:
#: the pattern is inferred from the proven ``/inbox`` URL + the
#: ``?next=.../inbox/`` login redirect, not from a logged-in page).
_INBOX_LINK_RE = re.compile(r"/inbox/([^/?#]+)/?$")


def _threads_conversations(driver: Any) -> list[dict[str, str]]:
    """Conversations listed on the inbox page: [{id, name, url}]."""
    links = (driver.extract("links") or {}).get("items", []) or []
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for link in links:
        if not isinstance(link, dict):
            continue
        url = str(link.get("url") or "")
        match = _INBOX_LINK_RE.search(url)
        if not match:
            continue
        conv_id = match.group(1)
        if conv_id in seen:
            continue
        seen.add(conv_id)
        out.append({
            "id": conv_id,
            "name": str(link.get("text") or "").strip(),
            "url": url,
        })
    return out


def threads_dm_read(driver: Any, account: Any) -> list[dict[str, Any]]:
    """Latest DM text per conversation, in the engagement item shape.

    One item per conversation (``item_id`` is ``<conv_id>:<text-hash>``
    so a new message in the same conversation surfaces as a new item
    for the poll's dedup). Per-message splitting is DOCUMENTED-ONLY:
    without a logged-in inbox to map, the recipe reports the
    conversation's text as one item rather than inventing message
    boundaries. Raises :class:`BrowserUnavailable` on a login wall or
    when the inbox list cannot be read.
    """
    driver.goto(THREADS_INBOX)
    _require_logged_in(driver, "threads")
    limit = 10
    try:
        limit = max(1, int((getattr(account, "limits", None) or {}).get("dm_conversations", 10) or 10))
    except (TypeError, ValueError):
        limit = 10
    conversations = _threads_conversations(driver)
    items: list[dict[str, Any]] = []
    for conv in conversations[:limit]:
        try:
            driver.goto(conv["url"])
        except DomDriverError as exc:
            raise BrowserUnavailable(
                f"browser/threads.com could not open conversation {conv['id']}: {exc}"
            ) from exc
        _require_logged_in(driver, "threads")
        text = ((driver.extract("text") or {}).get("text") or "").strip()
        if not text:
            continue
        digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]
        items.append({
            "item_id": f"{conv['id']}:{digest}",
            "author": conv["name"],
            "text": text[:2000],
            "kind": "dm",
            "created_at": 0,
            "dm_conversation_id": conv["id"],
        })
    return items


def threads_dm_send(driver: Any, account: Any, conversation_id: str, text: str) -> dict[str, Any]:
    """Send one DM into a Threads conversation. Returns the send receipt.

    Steps (DOCUMENTED-ONLY past the login wall — see
    ``docs/BROWSER_FALLBACK_RECIPES.md``): open the inbox, open the
    conversation (by its ``/inbox/<id>`` link, else direct navigation
    to ``/inbox/<id>``), fill the message box, send with the Send
    button (Enter as fallback), and verify the sent text appears.
    """
    conversation_id = (conversation_id or "").strip()
    text = (text or "").strip()
    if not conversation_id:
        raise BrowserUnavailable("browser/threads.com DM send needs a conversation id")
    if not text:
        raise BrowserUnavailable("browser/threads.com DM send needs message text")
    driver.goto(THREADS_INBOX)
    _require_logged_in(driver, "threads")
    opened = False
    for conv in _threads_conversations(driver):
        if conv["id"] == conversation_id:
            driver.goto(conv["url"])
            opened = True
            break
    if not opened:
        # DOCUMENTED-ONLY: the direct /inbox/<id> pattern is inferred,
        # not proven — the list lookup above is the proven-first path.
        driver.goto(f"{THREADS_INBOX}/{conversation_id}")
    _require_logged_in(driver, "threads")
    box = _textbox_by_names(
        driver, ["Message", "Message...", "Type a message", "Send a message"],
        what="message")
    filled = driver.fill(f"ref:{box['ref']}", text)
    if not filled.get("ok"):
        raise BrowserUnavailable(
            f"browser/threads.com could not fill the message box: {filled}")
    sent = driver.find(role="button", name="Send")
    if sent is not None:
        driver.click(f"ref:{sent['ref']}")
    else:
        driver.press("Enter", f"ref:{box['ref']}")
    after = ((driver.extract("text") or {}).get("text") or "")
    verified = text[:120] in after
    return {
        "ok": True,
        "conversation_id": conversation_id,
        "url": str(getattr(driver, "url", "") or ""),
        "verified": verified,
        "path": "browser",
        "provider": "browser/threads.com",
    }


# --- Jiji / Konga publish ---------------------------------------------------

JIJI_HOME = "https://jiji.ng/"
KONGA_HOME = "https://www.konga.com/"


def _fill_pack_fields(driver: Any, pack: dict[str, Any], *, site: str) -> dict[str, Any]:
    """Title / price / description from a listing pack, by field name.

    Returns ``{title_set, price_set, description_set, category_set}``.
    Price is filled as the major-unit number (``12345.00`` from
    ``price_minor``) — the pack's ``price_text`` carries the currency
    prefix the form does not want.
    """
    origin = SITE_ORIGINS.get(site, site)
    title = str(pack.get("title") or "").strip()
    description = str(pack.get("description") or "").strip()
    price_minor = int(pack.get("price_minor") or 0)
    price_value = f"{price_minor / 100:.2f}" if price_minor else ""
    category = str(pack.get("category") or "").strip()
    done: dict[str, Any] = {
        "title_set": False, "price_set": False,
        "description_set": False, "category_set": False,
    }
    if title:
        field = _textbox_by_names(
            driver, ["Title", "Ad title", "Product title", "Name"], what="title")
        driver.fill(f"ref:{field['ref']}", title)
        done["title_set"] = True
    if price_value:
        field = _textbox_by_names(
            driver, ["Price", "Amount"], what="price")
        driver.fill(f"ref:{field['ref']}", price_value)
        done["price_set"] = True
    if description:
        field = _textbox_by_names(
            driver, ["Description", "Product description", "Details"],
            what="description")
        driver.fill(f"ref:{field['ref']}", description)
        done["description_set"] = True
    if category:
        # Category is a picker on both sites (combobox / stepped list),
        # not a free textbox — best-effort, and reported as such.
        picked = driver.find(role="combobox", name="Category")
        if picked is not None:
            try:
                driver.select(f"ref:{picked['ref']}", category)
                done["category_set"] = True
            except (DomDriverError, BrowserUnavailable):
                done["category_set"] = False
        else:
            typed = driver.find(role="textbox", name="Category")
            if typed is not None:
                try:
                    driver.fill(f"ref:{typed['ref']}", category)
                    done["category_set"] = True
                except (DomDriverError, BrowserUnavailable):
                    done["category_set"] = False
    if not (done["title_set"] and done["description_set"]):
        raise BrowserUnavailable(
            f"browser/{origin} could not fill the ad form from the pack "
            f"(title={done['title_set']} description={done['description_set']})")
    return done


def _open_entry(driver: Any, *, site: str, entry_names: list[str], what: str) -> None:
    """Click the site's publish entry control by role + name.

    The entry point is found on the homepage (link first, then
    button) — no entry URL is hardcoded, because none is proven live
    for the publish flow. Raises when the control is not found.
    """
    for role in ("link", "button"):
        for name in entry_names:
            found = driver.find(role=role, name=name)
            if found is not None:
                driver.click(f"ref:{found['ref']}")
                return
    raise BrowserUnavailable(
        f"browser/{SITE_ORIGINS.get(site, site)} could not find the {what} "
        f"entry (tried {', '.join(entry_names)}) on {getattr(driver, 'url', '')} — "
        "the site's layout may have changed; see docs/BROWSER_FALLBACK_RECIPES.md"
    )


def _submit_and_read_url(driver: Any, *, site: str, submit_names: list[str]) -> str:
    """Submit the form and return the live URL the site lands on."""
    origin = SITE_ORIGINS.get(site, site)
    before = str(getattr(driver, "url", "") or "")
    submitted = False
    for name in submit_names:
        button = driver.find(role="button", name=name)
        if button is not None:
            driver.click(f"ref:{button['ref']}")
            submitted = True
            break
    if not submitted:
        driver.submit(settle=True)
    url = str(getattr(driver, "url", "") or "")
    if not url or url == before or "/login" in url or "signin" in url:
        raise BrowserUnavailable(
            f"browser/{origin} publish submit did not land on a live listing "
            f"(still at {url or before!r}) — the form may have failed "
            "validation, or the session expired")
    return url


def jiji_publish_listing(driver: Any, pack: dict[str, Any]) -> dict[str, Any]:
    """Publish a Jiji ad from a listing pack. Returns the live ad receipt.

    Steps: homepage → 'Post ad' → fill title/price/description/
    category from the pack → submit → read back the live ad URL.
    The pack carries no photos, so none are uploaded (recorded as
    ``photos_attached: 0`` — the owner adds photos on the site). The
    form steps past the login wall are DOCUMENTED-ONLY (see
    ``docs/BROWSER_FALLBACK_RECIPES.md``); the homepage entry and the
    login wall itself are proven live.
    """
    driver.goto(JIJI_HOME)
    _require_logged_in(driver, "jiji")
    _open_entry(driver, site="jiji", entry_names=["Post ad", "Sell"], what="post-ad")
    _require_logged_in(driver, "jiji")
    fields = _fill_pack_fields(driver, pack, site="jiji")
    url = _submit_and_read_url(driver, site="jiji", submit_names=["Publish", "Post ad", "Submit"])
    return {
        "ok": True,
        "marketplace": "jiji",
        "url": url,
        "photos_attached": 0,
        "photos_note": "listing packs carry no photos — add them on jiji.ng",
        "path": "browser",
        "provider": "browser/jiji.ng",
        **fields,
    }


def konga_publish_listing(driver: Any, pack: dict[str, Any]) -> dict[str, Any]:
    """Publish a Konga product from a listing pack. Returns the live receipt.

    Steps: homepage → seller-centre entry → create product → fill
    title/price/description/category from the pack → submit → read
    back the live product URL. Same photo note as Jiji. The seller
    centre steps are DOCUMENTED-ONLY (see
    ``docs/BROWSER_FALLBACK_RECIPES.md``).
    """
    driver.goto(KONGA_HOME)
    _require_logged_in(driver, "konga")
    _open_entry(
        driver, site="konga",
        entry_names=["Sell on Konga", "Seller Centre", "Seller Center", "Become a seller"],
        what="seller-centre")
    _require_logged_in(driver, "konga")
    fields = _fill_pack_fields(driver, pack, site="konga")
    url = _submit_and_read_url(
        driver, site="konga", submit_names=["Publish", "Create product", "Submit", "Save"])
    return {
        "ok": True,
        "marketplace": "konga",
        "url": url,
        "photos_attached": 0,
        "photos_note": "listing packs carry no photos — add them in the seller centre",
        "path": "browser",
        "provider": "browser/konga.com",
        **fields,
    }


# --- Generic one-off browser task ------------------------------------------

#: Driver actions ``web_action`` accepts (the ``dom_driver_sync`` set,
#: minus the session actions — a one-off task owns its driver).
WEB_ACTIONS = frozenset({
    "observe", "goto", "click", "fill", "select", "check", "uncheck",
    "submit", "press", "hover", "scroll", "wait_for", "evaluate",
    "back", "forward", "reload", "box", "extract", "find",
})


def web_action_run(driver: Any, action: str, *args: Any, **kwargs: Any) -> dict[str, Any]:
    """One driver action, for one-off browser tasks (``web_action``).

    ``action`` is a driver verb; ``args``/``kwargs`` are that verb's
    arguments (``url`` for ``goto``/``observe``, ``target``/``value``
    for ``fill``/``select``, ``kind`` for ``extract``, ...). Returns
    the driver's own result dict. Unknown actions raise honestly.
    """
    verb = (action or "").strip().lower()
    if verb not in WEB_ACTIONS:
        raise BrowserUnavailable(
            f"web_action: unknown driver action {action!r} "
            f"(want one of {sorted(WEB_ACTIONS)})")
    url = str(kwargs.get("url") or (args[0] if args else "") or "")
    if verb in {"goto", "observe"} and url:
        driver.goto(url)
    if verb == "observe":
        observed = driver.observe(scroll_reveal=bool(kwargs.get("scroll_reveal", False)))
        return {"ok": True, **observed,
                "nodes": [n.to_dict() for n in (observed.get("nodes") or [])]}
    if verb == "goto":
        return {"ok": True, "url": driver.url, "title": driver.title}
    target = str(kwargs.get("target") or (args[0] if args else "") or "")
    value = str(kwargs.get("value") or (args[1] if len(args) > 1 else "") or "")
    if verb == "click":
        return driver.click(target)
    if verb == "fill":
        return driver.fill(target, value)
    if verb == "select":
        return driver.select(target, value, by=str(kwargs.get("by", "auto")))
    if verb == "check":
        return driver.check(target, bool(kwargs.get("checked", True)))
    if verb == "uncheck":
        return driver.uncheck(target)
    if verb == "submit":
        return driver.submit(target, settle=bool(kwargs.get("settle", False)))
    if verb == "press":
        return driver.press(str(kwargs.get("key", "") or value), target)
    if verb == "hover":
        return driver.hover(target)
    if verb == "scroll":
        return driver.scroll(
            str(kwargs.get("direction", "down")), int(kwargs.get("pixels", 600) or 600))
    if verb == "wait_for":
        return driver.wait_for(
            target, text=str(kwargs.get("text", "")),
            state=str(kwargs.get("state", "visible")),
            timeout_ms=int(kwargs.get("timeout_ms", 10000) or 10000),
            url_pattern=str(kwargs.get("url_pattern", "")))
    if verb == "evaluate":
        return {"ok": True, "value": driver.evaluate(str(kwargs.get("js", "") or target))}
    if verb == "back":
        return driver.back()
    if verb == "forward":
        return driver.forward()
    if verb == "reload":
        return driver.reload()
    if verb == "box":
        out = driver.box_for_ref(target)
        return {"ok": True, **out}
    if verb == "extract":
        return driver.extract(str(kwargs.get("kind", "tables")), target=target)
    if verb == "find":
        found = driver.find(
            str(kwargs.get("role", "")), str(kwargs.get("name", "")),
            scroll_reveal=bool(kwargs.get("scroll_reveal", True)))
        return {"ok": True, "found": found}
    raise BrowserUnavailable(f"web_action: unhandled driver action {verb!r}")  # pragma: no cover


# ---------------------------------------------------------------------------
# Dispatcher — the router's browser rung
# ---------------------------------------------------------------------------

#: (capability, action) -> recipe. ``web_action`` dispatches on the
#: driver verb itself, so it is handled separately in
#: :func:`run_browser_capability`.
_RECIPES: dict[tuple[str, str], Callable[..., Any]] = {
    ("threads_dm", "read"): threads_dm_read,
    ("threads_dm", "send"): threads_dm_send,
    ("jiji_publish", "publish"): jiji_publish_listing,
    ("konga_publish", "publish"): konga_publish_listing,
}


def run_browser_capability(
    capability: str,
    action: str,
    *args: Any,
    driver: Any = None,
    driver_factory: Callable[[str], Any] | None = None,
    **kwargs: Any,
) -> Any:
    """Run one browser-rung call: breaker check, driver, recipe, receipt.

    ``driver`` (an already-built driver — the test seam; the caller
    keeps owning it) or ``driver_factory`` (``factory(site) -> driver``,
    closed afterwards; defaults to :func:`make_dom_driver`). Raises
    :class:`BrowserUnavailable` on any failure — breaker open, no
    Playwright, login wall, a control the recipe could not find — with
    the driver's error code in the message. A success records the
    breaker success; a failure records it too, so three consecutive
    site failures open the breaker.
    """
    capability = (capability or "").strip()
    site = browser_site(capability)
    if not site:
        raise BrowserUnavailable(
            f"no browser rung is wired for capability {capability!r}")
    breaker = get_breaker(site)
    try:
        breaker.before_call()
    except CircuitOpen as exc:
        raise BrowserUnavailable(
            f"browser/{SITE_ORIGINS.get(site, site)} circuit open: {exc} — "
            "the site failed repeatedly; wait for the breaker to reset") from exc
    owned = False
    if driver is None:
        factory = driver_factory or make_dom_driver
        try:
            driver = factory(site)
        except DomDriverError as exc:
            breaker.record_failure(exc)
            raise BrowserUnavailable(
                f"browser/{SITE_ORIGINS.get(site, site)} driver could not start "
                f"[{exc.code}]: {exc.message}") from exc
        except Exception as exc:  # noqa: BLE001 - factory errors are data
            breaker.record_failure(exc)
            raise BrowserUnavailable(
                f"browser/{SITE_ORIGINS.get(site, site)} driver could not start: {exc}"
            ) from exc
        owned = True
    try:
        verb = (action or "").strip()
        if capability == "web_action":
            result = web_action_run(driver, verb, *args, **kwargs)
        else:
            recipe = _RECIPES.get((capability, verb))
            if recipe is None:
                raise BrowserUnavailable(
                    f"browser/{SITE_ORIGINS.get(site, site)} has no recipe for "
                    f"action {verb!r} (capability {capability!r})")
            result = recipe(driver, *args, **kwargs)
    except BrowserUnavailable as exc:
        breaker.record_failure(exc)
        raise
    except DomDriverError as exc:
        breaker.record_failure(exc)
        raise BrowserUnavailable(
            f"browser/{SITE_ORIGINS.get(site, site)} {verb} failed "
            f"[{exc.code}]: {exc.message}") from exc
    except Exception as exc:  # noqa: BLE001 - recipe errors are data
        breaker.record_failure(exc)
        raise BrowserUnavailable(
            f"browser/{SITE_ORIGINS.get(site, site)} {verb} failed: {exc}") from exc
    finally:
        if owned:
            with contextlib.suppress(Exception):
                driver.close()
    breaker.record_success()
    return result


# ---------------------------------------------------------------------------
# Router-level helpers — the shapes the social / commerce callers use
# ---------------------------------------------------------------------------

def threads_dm_via_browser(
    action: str,
    *args: Any,
    driver: Any = None,
    driver_factory: Callable[[str], Any] | None = None,
    mode: str | None = None,
    **kwargs: Any,
) -> tuple[Any, dict[str, Any]]:
    """Threads DM through the endpoint router: ``(result, receipt_dict)``.

    ``action`` is ``"read"`` (``args: account``) or ``"send"`` (``args:
    account, conversation_id, text``). Raises the router's errors
    (``BackendUnavailable`` / ``BackendCallError`` / ``BrowserUnavailable``)
    with the receipt attached — the adapter converts those into its own
    failed ``PostResult`` / raised ``SocialError``.
    """
    from ..core import endpoint_backends as eb

    def _browser_fn(*call_args: Any, **call_kwargs: Any) -> Any:
        return run_browser_capability(
            "threads_dm", *call_args,
            driver=driver, driver_factory=driver_factory, **call_kwargs)

    result, receipt = eb.call(
        "threads_dm", action, *args, mode=mode,
        browser_fn=_browser_fn, **kwargs)
    return result, receipt.to_dict()


def publish_listing_via_browser(
    marketplace: str,
    pack: dict[str, Any],
    *,
    driver: Any = None,
    driver_factory: Callable[[str], Any] | None = None,
    mode: str | None = None,
    **kwargs: Any,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """A Jiji/Konga listing publish through the endpoint router.

    Returns ``(result_dict, receipt_dict)``; ``result_dict`` carries
    the live URL on success. Raises the router's errors with the
    receipt attached — the caller falls back to the owner checkpoint.
    """
    from ..core import endpoint_backends as eb

    marketplace = (marketplace or "").strip().lower()
    capability = {"jiji": "jiji_publish", "konga": "konga_publish"}.get(marketplace)
    if capability is None:
        raise ValueError(
            f"publish_listing_via_browser: {marketplace!r} has no browser publish "
            "rung (want 'jiji' or 'konga')")

    def _browser_fn(*call_args: Any, **call_kwargs: Any) -> Any:
        return run_browser_capability(
            capability, *call_args,
            driver=driver, driver_factory=driver_factory, **call_kwargs)

    result, receipt = eb.call(
        capability, "publish", pack, mode=mode,
        browser_fn=_browser_fn, **kwargs)
    return result, receipt.to_dict()
