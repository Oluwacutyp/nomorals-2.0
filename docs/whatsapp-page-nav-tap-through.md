# WhatsApp page navigation — tap-through checklist

Next/back pagination for crowded WhatsApp menus
(`feat/wa-pagination`, 2026-12-13; wave 81 list default). A menu
with >3 buttons goes out as a list: 4–10 buttons in ONE whole
ListMessage, wider menus as ONE list page — page 1, nine item
rows plus **Next ›** — and the rest waits in a page session.
Tapping **Next ›** / **‹ Back** re-renders that page of the SAME
screen (off the bridge reader thread); item taps still run the
item. Nothing on a paged menu needs a typed id any more.

This checklist is the phone proof the automated tests cannot give:
rendering logic is proven by `tests/test_social_whatsapp_page_nav.py`
(17 tests) and `tests/test_social_whatsapp_pagination.py` (17 tests);
what follows is what a human taps through on their own phone.

## Setup

- Branch `feat/wa-pagination` merged and running on your box; the
  WhatsApp bridge connected (Go engine default).
- Navigation is on by default, list form by default. To compare:
  `NM_WA_BUTTON_NAV=off` restores send-every-page-at-once
  (list form); `NM_WA_BUTTON_NAV_FORM=native` pages three-button
  native pages instead of ten-row lists.

## 1. `/game shop` — the coin shop (20 items)

1. Send `/game shop`.
2. Confirm: ONE message arrives (not a flood), titled with the shop
   and your balance, carrying nine **Buy …** rows and **Next ›** (tap the list button to open it).
3. Tap **Next ›**. Confirm: a new message arrives, same shop, title
   plus `continued 2/…`, carrying **‹ Back**, the next **Buy …**
   rows, **Next ›**.
4. Tap **‹ Back**. Confirm: page 1 arrives again with the full shop
   body and the first nine **Buy …** rows.
5. Tap **Next ›** repeatedly to the last page. Confirm: the last
   message carries **‹ Back** and the remaining **Buy …** rows —
   and NO **Next ›**.
6. On any page, tap a **Buy …** button. Confirm: the item buys (or
   the "not enough coins" answer arrives) — the button opens the
   item it labels, not another item.

## 2. `/gshop` — the group shop (44 buttons: shelf + premium + arsenal)

1. Send `/gshop` in a group where the conflict layer runs.
2. Confirm: ONE message, page 1 with nine **Buy …** rows + **Next ›**.
3. Page to an item marked `*not yet*` (unaffordable) and tap its
   **Buy …** button. Confirm: the "not enough sparks" answer
   arrives with **Mine** / **Work** buttons — every shelf item has
   a button now, affordable or not.
4. Tap **‹ Back** from page 2. Confirm: page 1, same shop, same
   balance line.

## 3. `/game list` — the game catalogue (45 games)

1. Send `/game list`.
2. Confirm: ONE message, nine game rows + **Next ›** (not 45
   buttons, not a flood of list messages).
3. Page forward twice, then back once. Confirm: each page shows a
   different slice of games, and Back returns to the slice you
   came from.
4. Tap a game button on page 3. Confirm: that game starts.

## 4. `/property` — districts and tiers

1. Send `/property`.
2. Confirm: every district shows a **Buy …** button for EVERY tier
   (room → tower), not just the cheapest affordable one.
3. Tap a **Buy …** button for a tier you cannot afford. Confirm:
   the shortfall answer arrives with **Mine** / **Work** buttons.

## 5. A 4–5 button card (draft review / poll)

1. Open any 5-action draft review card (or a 5-option poll).
2. Confirm: ONE list message with every action as a row (no
   **Next ›** needed); no action is reachable only by typing.

## 6. Navigation safety

1. After paging a menu, send an unrelated command (e.g. `/game
   balance`). Confirm: it answers normally — the nav tap did not
   leak into the next reply's buttons.
2. Page a menu, restart Devon, tap **Next ›** on the last page
   message. Confirm: the next page still renders (sessions are
   durable across restarts; a session older than 24h answers as
   an unknown command instead of rendering a stale page).

## If something is wrong

- A menu arrives as a flood of messages: navigation is off —
  check `NM_WA_BUTTON_NAV` is not `off` in the environment.
- **Next ›** answers "unknown command": the session expired or
  the store was lost — re-send the menu command to open a fresh
  session.
- A button opens the wrong item: note the exact button label, the
  page number, and the item it opened — that is a planner bug,
  not a phone quirk; the journal
  (`whatsapp_buttons_journal.jsonl`, `requested_nav: true`)
  names the session that served it.
