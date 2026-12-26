"""Arena menu pagination — every >10-action menu stays tappable.

Census residual R2 (PR #371) named the truncation honestly: the
bound interactive spec caps at ``WA_LIST_MAX`` = 10 actions, so
actions past 10 were not registered, could not ride bound
wire-id indirection, and were omitted by name from bound renders
with only the numbered fallback carrying them.  This module is
the follow-on that keeps them tappable instead: a wide menu is
planned into pages, and **each page is its own bound
registration** — page menus carry at most 10 actions (items plus
``‹ Back`` / ``Next ›`` navigation inside the same ceiling), so
every page binds, renders and dispatches through the existing
:mod:`.menus` / interactive paths unchanged, long ids ride
``ix:<token>:~<index>`` indirection per page, and no action is
ever past a spec cap.

Page composition reuses the WhatsApp planner
(:func:`nomorals.social.chat.button_pagination.plan_pages`,
list form, nav on): first/last pages hold nine items plus one
nav action, middle pages eight items between both nav actions.
A menu that fits on one page never grows nav actions and pages
to itself unchanged.  The same page shape serves Telegram
(inline keyboard, 47-byte signed budget) and WhatsApp (list
rows), so both surfaces walk identical pages.

Navigation actions are ordinary registered actions whose ids
are ``menuPage<n>`` (extended until collision-free against the
menu's own ids) and whose command intent is ``menu_page``; a
tap on one dispatches ``arena:menuPage<n>`` like any menu leaf.
The integrator intercepts that leaf — :meth:`PaginatedMenu.
nav_target` names the page it renders — and re-renders that
page of the same menu instead of routing to an arena leaf.
:class:`PaginatedMenuSession` is the session shape that wiring
stores (tenant/room/member, fixed expiry, current page): it
binds a fresh registration per page render, refuses nav past
expiry by name, and parses numbered replies against the
**global** numbers the page text prints (a digit outside the
current page's printed range is not a menu reply, never a jump
to another page's item).

Wiring: :meth:`Arena.open_menu` stores the current page in
the member's arena menu session at menu-send time and renders
page 1; :meth:`Arena.handle_menu_reply` intercepts the nav
leaf (``arena:menuPage<n>``) before leaf dispatch and
re-renders that page under the same fixed session expiry, so
a >10 menu paginates at the live chat door instead of keeping
PR #371's named-omission.  Menus of at most 10 actions keep
the legacy renders byte-for-byte.  Live proof is still owed:
a Telegram + WhatsApp walk of a >10 menu (Next/Back, tap a
past-10 action) — nothing here is live-proven until then.
This module renders and parses; it moves no money and sends
nothing.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from .menus import (Menu, MenuAction, WA_LIST_MAX, bind_menu,
                    parse_reply as _menu_parse_reply,
                    render_telegram, render_whatsapp)

__all__ = [
    "PAGE_MAX", "NAV_COMMAND", "MenuPage", "PaginatedMenu",
    "PaginatedMenuSession", "paginate_menu",
]

#: Actions per page ceiling: the bound-spec cap itself.  Nav
#: actions live inside it, never on top of it.
PAGE_MAX = WA_LIST_MAX

#: Command intent nav actions carry; the integrator intercepts
#: ``arena:<nav id>`` taps before leaf dispatch.
NAV_COMMAND = "menu_page"

_NAV_ID_BASE = "menuPage"


@dataclass(frozen=True)
class MenuPage:
    """One page of a paginated menu.

    ``index`` is 1-based, ``total`` the page count, ``menu``
    the page menu (items plus nav actions, <= PAGE_MAX
    actions), ``action_ids`` the item ids on this page in
    authored order, ``start`` the 0-based global offset of the
    first item (printed numbers are ``start + 1`` onwards),
    ``nav`` maps nav action id -> target page index.
    """

    index: int
    total: int
    menu: Menu
    action_ids: tuple[str, ...]
    start: int
    nav: dict[str, int] = field(default_factory=dict)

    @property
    def is_first(self) -> bool:
        return self.index <= 1

    @property
    def is_last(self) -> bool:
        return self.index >= self.total


@dataclass(frozen=True)
class PaginatedMenu:
    """A menu planned into tappable pages (see module doc)."""

    source: Menu
    pages: tuple[MenuPage, ...]
    nav_prefix: str = _NAV_ID_BASE

    @property
    def total(self) -> int:
        return len(self.pages)

    @property
    def paginated(self) -> bool:
        return self.total > 1

    def page(self, index: int) -> MenuPage:
        """Page ``index`` (1-based); out of range raises —
        a stale nav target must refuse, never clamp onto a
        page the member did not ask for."""
        if not 1 <= int(index) <= self.total:
            raise IndexError(
                f"page {index} outside 1..{self.total} "
                f"for menu {self.source.id!r}")
        return self.pages[int(index) - 1]

    def nav_target(self, action_id: Any) -> int | None:
        """Target page when ``action_id`` is a nav action of
        this menu, else None (an ordinary leaf)."""
        raw = str(action_id or "").strip()
        for page in self.pages:
            if raw in page.nav:
                return page.nav[raw]
        return None

    def is_nav(self, action_id: Any) -> bool:
        return self.nav_target(action_id) is not None

    def bind_page(self, index: int, *, tenant: str, room: str,
                  member: str, platform: str = "whatsapp",
                  registry=None, ttl_s: float = 1800.0,
                  now: float | None = None):
        """Register page ``index`` bound to tenant/room/member
        through the existing menu binding — same expiry,
        member scope and wire-id indirection as any menu."""
        return bind_menu(self.page(index).menu, tenant=tenant,
                         room=room, member=member,
                         platform=platform, registry=registry,
                         ttl_s=ttl_s, now=now)

    def render_text(self, index: int) -> str:
        """Numbered fallback for a page, global numbers: the
        digits printed are the digits
        :meth:`parse_reply` resolves on this page."""
        page = self.page(index)
        lines = [page.menu.title]
        if page.menu.body:
            lines.append(page.menu.body)
        by_id = {a.id: a for a in self.source.actions}
        for offset, action_id in enumerate(page.action_ids):
            action = by_id[action_id]
            gate = "" if action.phase in ("any", "24/7") \
                else f" ({action.phase})"
            lines.append(
                f"{page.start + offset + 1}. "
                f"{action.label}{gate}")
        for nav_id, target in page.nav.items():
            label = next(a.label for a in page.menu.actions
                         if a.id == nav_id)
            lines.append(f"{label} — page {target} of "
                         f"{page.total}")
        lines.append("Reply with a number, or tap a button.")
        return "\n".join(lines)

    def render_page(self, index: int, *,
                    platform: str = "telegram",
                    bound=None) -> dict[str, Any]:
        """Render one page for ``platform`` through the
        existing menu renders, with pagination meta attached
        and the global-numbered text as the fallback.  Pass
        the page's ``bound`` registration (see
        :meth:`bind_page`) for bound wire ids; unbound renders
        keep the legacy shapes."""
        page = self.page(index)
        if platform == "telegram":
            rendered = render_telegram(page.menu, bound=bound)
        elif platform == "whatsapp":
            rendered = render_whatsapp(page.menu, bound=bound)
        else:
            raise ValueError(
                f"platform {platform!r} has no menu render; "
                "use telegram|whatsapp")
        rendered = dict(rendered)
        rendered["text"] = self.render_text(index)
        rendered["pagination"] = {
            "menu_id": self.source.id,
            "page": page.index,
            "total": page.total,
            "action_ids": list(page.action_ids),
            "nav": dict(page.nav),
            "bound": bound is not None,
        }
        return rendered

    def parse_reply(self, text: Any,
                    current_page: int | None = None
                    ) -> str | None:
        """Resolve a reply to an action id (item or nav).

        Digits are the global numbers the page text prints:
        with ``current_page`` given, only digits printed on
        that page resolve — a digit from another page is not
        a menu reply, never a silent jump.  Nav ids/labels and
        item ids/labels resolve through the current page menu
        (or the source menu when no page is named)."""
        raw = str(text or "").strip().lstrip("/")
        if raw.isdigit():
            number = int(raw)
            if current_page is not None:
                page = self.page(current_page)
                first = page.start + 1
                last = page.start + len(page.action_ids)
                if not first <= number <= last:
                    return None
            if 1 <= number <= len(self.source.actions):
                return self.source.actions[number - 1].id
            return None
        menu = (self.page(current_page).menu
                if current_page is not None else self.source)
        resolved = _menu_parse_reply(raw, menu)
        if resolved is not None:
            return resolved
        if current_page is None:
            # Nav actions live on page menus, not the source.
            for page in self.pages:
                resolved = _menu_parse_reply(raw, page.menu)
                if resolved is not None and \
                        resolved in page.nav:
                    return resolved
        return None


def _nav_prefix(menu: Menu) -> str:
    """Nav id prefix that cannot collide with the menu's own
    action ids (a leaf named like a nav action would be
    intercepted as navigation — never let that happen)."""
    ids = set(menu.action_ids())
    prefix = _NAV_ID_BASE
    while any(action_id.startswith(prefix)
              and action_id[len(prefix):].isdigit()
              for action_id in ids):
        prefix += "x"
    return prefix


def paginate_menu(menu: Menu,
                  page_size: int = PAGE_MAX) -> PaginatedMenu:
    """Plan ``menu`` into tappable pages of at most
    ``page_size`` actions (clamped to the bound-spec cap).

    Menus that fit on one page page to themselves with no nav
    actions.  Wider menus reuse the WhatsApp list planner's
    nav composition (nine items + one nav on first/last
    pages, eight between both navs in the middle at size 10),
    so every item is registered — and therefore tappable with
    bound indirection — on exactly one page."""
    if not menu.actions:
        raise ValueError(
            f"menu {menu.id!r} has no actions to paginate")
    ids = menu.action_ids()
    if len(set(ids)) != len(ids):
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        raise ValueError(
            f"menu {menu.id!r} has duplicate action ids "
            f"{dupes}; a bound spec cannot register them")
    size = min(int(page_size), PAGE_MAX)
    if size < 3:
        raise ValueError(
            "page_size below 3 cannot hold a nav action "
            "beside an item")
    prefix = _nav_prefix(menu)
    if len(menu.actions) <= size:
        page_menu = Menu(id=menu.id, title=menu.title,
                         body=menu.body,
                         actions=list(menu.actions))
        return PaginatedMenu(
            source=menu, nav_prefix=prefix,
            pages=(MenuPage(index=1, total=1, menu=page_menu,
                            action_ids=tuple(ids), start=0),))
    from ..social.chat.button_pagination import (
        is_nav_data, parse_nav_data, plan_pages)
    planned = plan_pages(
        [(a.label, a.id) for a in menu.actions],
        form="list", page_size=size, nav=True, nav_key="menu")
    by_id = {a.id: a for a in menu.actions}
    pages: list[MenuPage] = []
    start = 0
    for plan in planned:
        actions: list[MenuAction] = []
        item_ids: list[str] = []
        nav: dict[str, int] = {}
        for label, data in plan.buttons:
            if is_nav_data(data):
                _key, target = parse_nav_data(data)
                nav_id = f"{prefix}{target}"
                nav[nav_id] = target
                actions.append(MenuAction(
                    id=nav_id, label=label,
                    command=NAV_COMMAND,
                    hint=f"Page {target} of {plan.total}"))
            else:
                item_ids.append(data)
                actions.append(by_id[data])
        page_menu = Menu(
            id=f"{menu.id}-page-{plan.index}",
            title=f"{menu.title} ({plan.index}/{plan.total})",
            body=menu.body, actions=actions)
        pages.append(MenuPage(
            index=plan.index, total=plan.total, menu=page_menu,
            action_ids=tuple(item_ids), start=start, nav=nav))
        start += len(item_ids)
    return PaginatedMenu(source=menu, pages=tuple(pages),
                         nav_prefix=prefix)


@dataclass
class PaginatedMenuSession:
    """The stored shape behind a live paginated menu.

    Fixed expiry from open (nav does not extend authority);
    each render binds a fresh page registration, so a tap on
    an older page message keeps its own member/expiry binding
    and exactly-once claim in dispatch.  The integrator stores
    one session per tenant/room/member menu and intercepts
    nav leaves into :meth:`handle_nav`."""

    paginated: PaginatedMenu
    tenant: str
    room: str
    member: str
    platform: str = "telegram"
    expires_at: float = 0.0
    current_page: int = 1

    @classmethod
    def open(cls, menu: Menu, *, tenant: str, room: str,
             member: str, platform: str = "telegram",
             ttl_s: float = 1800.0,
             now: float | None = None,
             page_size: int = PAGE_MAX
             ) -> "PaginatedMenuSession":
        moment = time.time() if now is None else now
        return cls(paginated=paginate_menu(menu, page_size),
                   tenant=tenant, room=room, member=member,
                   platform=platform,
                   expires_at=moment + ttl_s)

    def live(self, now: float | None = None) -> bool:
        moment = time.time() if now is None else now
        return moment < self.expires_at

    def render_current(self, *, registry=None,
                       now: float | None = None
                       ) -> dict[str, Any]:
        """Bind + render the current page.  Past expiry the
        refusal is named, never a stale page re-sent."""
        if not self.live(now):
            return {"ok": False, "status": "refused",
                    "reason": "menu expired; open it again",
                    "pagination": {
                        "menu_id": self.paginated.source.id,
                        "page": self.current_page,
                        "total": self.paginated.total}}
        moment = time.time() if now is None else now
        bound = self.paginated.bind_page(
            self.current_page, tenant=self.tenant,
            room=self.room, member=self.member,
            platform=self.platform, registry=registry,
            ttl_s=max(1.0, self.expires_at - moment),
            now=moment)
        rendered = self.paginated.render_page(
            self.current_page, platform=self.platform,
            bound=bound)
        rendered["ok"] = True
        rendered["bound_token"] = bound.token
        return rendered

    def handle_nav(self, action_id: Any, *, registry=None,
                   now: float | None = None) -> dict[str, Any]:
        """Walk to the page a nav tap names and render it.
        A non-nav id or an expired session refuses by name;
        the current page only moves on a live nav."""
        target = self.paginated.nav_target(action_id)
        if target is None:
            return {"ok": False, "status": "not_nav",
                    "reason": f"action {action_id!r} is not "
                              "menu navigation"}
        if not self.live(now):
            return {"ok": False, "status": "refused",
                    "reason": "menu expired; open it again"}
        self.current_page = target
        return self.render_current(registry=registry, now=now)

    def parse_reply(self, text: Any) -> str | None:
        """Numbered/label reply against the current page's
        printed global numbers (see
        :meth:`PaginatedMenu.parse_reply`)."""
        return self.paginated.parse_reply(
            text, current_page=self.current_page)
