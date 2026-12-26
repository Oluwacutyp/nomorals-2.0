"""Menu pagination: >10-action menus stay tappable per page.

Follow-on to census residual R2 (PR #371 named the >10
truncation; this keeps those actions tappable).  Each page is
its own bound registration of at most WA_LIST_MAX actions —
items plus Back/Next nav inside the same ceiling — so every
action is registered exactly once, long ids ride bound
indirection per page, and both Telegram (47-byte signed
budget) and WhatsApp (10-row list) walk identical pages.
Live send/dispatch wiring is the integrator claim that
follows; nothing here is live-proven.
"""
from __future__ import annotations

import unittest

SIGNED_CALLBACK_LIMIT = 47


def _menu(ids, title="Seasonal"):
    from nomorals.arena.menus import Menu, MenuAction

    return Menu(
        id="seasonal-menu", title=title, body="Pick one",
        actions=[MenuAction(id=i, label=f"Go {n}",
                            command="arena_home")
                 for n, i in enumerate(ids)])


LONG_IDS = [f"seasonal_join_observance_{n:02d}_long"
            for n in range(25)]


class PlanTests(unittest.TestCase):
    def test_wide_menu_pages_inside_cap_every_item_once(self):
        from nomorals.arena.menu_pagination import (
            PAGE_MAX, paginate_menu)

        paged = paginate_menu(_menu(LONG_IDS))
        self.assertTrue(paged.paginated)
        self.assertEqual(paged.total, 3)
        # Planner nav composition at size 10: 9 + 8 + 8 items,
        # nav inside the ceiling on every page.
        self.assertEqual(
            [len(p.action_ids) for p in paged.pages], [9, 8, 8])
        for page in paged.pages:
            self.assertLessEqual(len(page.menu.actions), PAGE_MAX)
        seen = [i for p in paged.pages for i in p.action_ids]
        self.assertEqual(seen, LONG_IDS)

    def test_nav_targets_walk_both_ways(self):
        from nomorals.arena.menu_pagination import paginate_menu

        paged = paginate_menu(_menu(LONG_IDS))
        self.assertEqual(
            [sorted(p.nav.values()) for p in paged.pages],
            [[2], [1, 3], [2]])
        for page in paged.pages:
            for nav_id, target in page.nav.items():
                self.assertEqual(paged.nav_target(nav_id), target)
                self.assertTrue(paged.is_nav(nav_id))
        self.assertIsNone(paged.nav_target(LONG_IDS[0]))

    def test_fitting_menu_pages_to_itself_no_nav(self):
        from nomorals.arena.menu_pagination import paginate_menu

        ids = LONG_IDS[:10]
        paged = paginate_menu(_menu(ids))
        self.assertFalse(paged.paginated)
        self.assertEqual(paged.total, 1)
        self.assertEqual(paged.pages[0].action_ids, tuple(ids))
        self.assertEqual(paged.pages[0].nav, {})

    def test_eleven_actions_two_pages(self):
        from nomorals.arena.menu_pagination import paginate_menu

        paged = paginate_menu(_menu(LONG_IDS[:11]))
        self.assertEqual(paged.total, 2)
        self.assertEqual(
            [len(p.action_ids) for p in paged.pages], [9, 2])

    def test_nav_prefix_never_collides_with_leaf(self):
        from nomorals.arena.menu_pagination import paginate_menu

        ids = ["menuPage2"] + LONG_IDS[:11]
        paged = paginate_menu(_menu(ids))
        self.assertIsNone(paged.nav_target("menuPage2"))
        self.assertNotEqual(paged.nav_prefix, "menuPage")

    def test_duplicate_and_empty_menus_refused_named(self):
        from nomorals.arena.menu_pagination import paginate_menu

        with self.assertRaises(ValueError):
            paginate_menu(_menu(["a", "a"]))
        with self.assertRaises(ValueError):
            paginate_menu(_menu([]))

    def test_page_out_of_range_raises_not_clamps(self):
        from nomorals.arena.menu_pagination import paginate_menu

        paged = paginate_menu(_menu(LONG_IDS))
        with self.assertRaises(IndexError):
            paged.page(4)


class BoundRenderTests(unittest.TestCase):
    def _bound_pages(self, platform):
        from nomorals.arena.menu_pagination import paginate_menu
        from nomorals.social.chat.interactive import (
            InteractiveRegistry)

        paged = paginate_menu(_menu(LONG_IDS))
        registry = InteractiveRegistry()
        bounds = [paged.bind_page(
            p.index, tenant="t", room="r", member="m",
            platform=platform, registry=registry, now=1000.0)
            for p in paged.pages]
        return paged, bounds

    def test_every_action_registered_exactly_once(self):
        paged, bounds = self._bound_pages("telegram")
        registered = []
        for bound in bounds:
            actions = bound.spec.all_actions()
            self.assertLessEqual(len(actions), 10)
            registered += [a.id for a in actions
                           if not paged.is_nav(a.id)]
        self.assertEqual(registered, LONG_IDS)

    def test_telegram_every_page_whole_keyboard_in_budget(self):
        paged, bounds = self._bound_pages("telegram")
        tappable = 0
        for page, bound in zip(paged.pages, bounds):
            rendered = paged.render_page(
                page.index, platform="telegram", bound=bound)
            self.assertEqual(rendered.get("omitted", []), [])
            buttons = [b for row in rendered["keyboard"]
                       for b in row]
            self.assertEqual(len(buttons),
                             len(page.menu.actions))
            for button in buttons:
                self.assertLessEqual(
                    len(button["callback_data"].encode()),
                    SIGNED_CALLBACK_LIMIT, button)
            tappable += len(page.action_ids)
            self.assertEqual(
                rendered["pagination"]["page"], page.index)
        self.assertEqual(tappable, len(LONG_IDS))

    def test_whatsapp_every_page_rows_inside_list_cap(self):
        paged, bounds = self._bound_pages("whatsapp")
        for page, bound in zip(paged.pages, bounds):
            rendered = paged.render_page(
                page.index, platform="whatsapp", bound=bound)
            self.assertEqual(rendered.get("omitted", []), [])
            self.assertLessEqual(len(rendered["rows"]), 10)
            self.assertEqual(len(rendered["rows"]),
                             len(page.menu.actions))


class ReplyAndSessionTests(unittest.TestCase):
    def test_global_numbers_resolve_only_on_printed_page(self):
        from nomorals.arena.menu_pagination import paginate_menu

        paged = paginate_menu(_menu(LONG_IDS))
        # Page 2 prints global 10..17.
        text = paged.render_text(2)
        self.assertIn("10. Go 9", text)
        self.assertIn("17. Go 16", text)
        self.assertEqual(paged.parse_reply("11", 2), LONG_IDS[10])
        # A digit printed on another page is not a reply here.
        self.assertIsNone(paged.parse_reply("1", 2))
        self.assertIsNone(paged.parse_reply("25", 2))
        self.assertEqual(paged.parse_reply("25", 3), LONG_IDS[24])

    def test_session_walks_nav_and_refuses_expired(self):
        from nomorals.arena.menu_pagination import (
            PaginatedMenuSession)
        from nomorals.social.chat.interactive import (
            InteractiveRegistry)

        registry = InteractiveRegistry()
        session = PaginatedMenuSession.open(
            _menu(LONG_IDS), tenant="t", room="r", member="m",
            platform="telegram", ttl_s=60.0, now=1000.0)
        first = session.render_current(registry=registry,
                                       now=1000.0)
        self.assertTrue(first["ok"])
        self.assertEqual(first["pagination"]["page"], 1)
        nav_id = next(iter(
            session.paginated.pages[0].nav))
        second = session.handle_nav(nav_id, registry=registry,
                                    now=1010.0)
        self.assertTrue(second["ok"])
        self.assertEqual(second["pagination"]["page"], 2)
        self.assertEqual(session.current_page, 2)
        self.assertEqual(session.parse_reply("11"), LONG_IDS[10])
        # Non-nav id refuses without moving the page.
        refused = session.handle_nav(LONG_IDS[0],
                                     registry=registry,
                                     now=1010.0)
        self.assertFalse(refused["ok"])
        self.assertEqual(session.current_page, 2)
        # Past fixed expiry: named refusal, no stale page.
        expired = session.handle_nav(nav_id, registry=registry,
                                     now=2000.0)
        self.assertFalse(expired["ok"])
        self.assertIn("expired", expired["reason"])


if __name__ == "__main__":
    unittest.main()
