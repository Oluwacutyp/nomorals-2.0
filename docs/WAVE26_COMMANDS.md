# Wave 26 — wave-25 departments on the real command surface

The five wave-25 departments (stickers, themes, audiosticker,
birthdays, richmsg) shipped declared-intent parsers and service
facades, but no chat command could reach them. Wave 26 wires them
into the command registry (`nomorals/social/chat/control.py`) and
adds the dispatch layer (`nomorals/social/chat/wave26_commands.py`).

## Commands (19 kinds, all public scope)

| Kind | Department | Shape |
|---|---|---|
| `/setsticker` `/salvarfig` | stickers | `[name] [#tag …] [pack:<pack>]`, quote a sticker |
| `/liststickers` `/listarfig` | stickers | `[pack:<pack>\|query]` |
| `/delsticker` | stickers | `<id\|name>` — saver or group admin |
| `/stickreact` | stickers | `[count] [pack:<pack>\|name]`, quote target |
| `/reactmsg` | stickers | `[count] <emoji…>`, quote target |
| `/theme` | themes | `[list\|<preset>\|<#hex> [#hex] [doodle]\|clear\|undo\|check]` |
| `/bubblecolor` | themes | `<preset\|#RRGGBB>` |
| `/wallpaper` | themes | attach/quote image, or `dim\|stock\|animated\|clear` |
| `/themecheck` | themes | recorded theme + authority + route truth |
| `/audiosticker` `/saudio` | audiosticker | `[cancel\|status\|pack "Name" "Author"]`, then photo → audio, or caption a video |
| `/birthday` `/bday` | birthdays | `add\|show\|opt-in\|opt-out\|wish\|forget …` (`me` = sender) |
| `/birthdays` `/bdays` | birthdays | `[upcoming [days]\|today\|banner]` |
| `/richmsg` | richmsg | `[catalog\|buttons\|poll\|location\|template\|card] …` |
| `/card` | richmsg | `<amount> <currency> [note…]` — labelled creative card, preview only |

Every kind is registered in `CONTROL_COMMANDS` (arity),
`PUBLIC_COMMANDS` (scope), `COMMAND_DETAILS` (help page),
`LIST_GROUPS` + `LIST_ONELINERS` (catalog/menu), so `/help <kind>`,
`/list`, the public menu and `parse_control` all know them.
`tests/test_wave26_commands.py` pins registry ↔ dispatch together.

## Authority: public-first, department gates in the room

All 19 kinds are **public** scope — a stranger, a group member, a
group admin and the owner reach the same surface; nothing here is
owner-only. Authority is enforced where it belongs, inside each
department, and refusals are spoken in the room, never silent:

- **Themes**: group/channel admins set the shared theme (any admin,
  not just the creator); either DM party in a DM; a plain member
  gets the named refusal. Sent themes report `sent-unverified`
  (WhatsApp never confirms application) — never a fake "applied".
- **Stickers**: any member saves/lists/reacts in the group's shared
  collection (the sender's own in a DM); delete is saver-or-admin.
- **Birthdays**: consent-first per tenant. Self-add opts in;
  adding someone else stays *pending/invisible* until they opt in.
  Consent changes and erasure belong to the person (or a group
  admin). Group listings only show people who granted `--groups`.
- **Audiosticker / richmsg**: per-tenant pack identity, templates
  and ledger; `/card` is always labelled
  `CREATIVE / NOT A REAL PAYMENT REQUEST`, preview only.

Tenancy derives from the room: a group/channel is its own tenant, a
DM belongs to the sender's workspace. Nothing leaks across tenants.

## Dispatch seam

```python
from nomorals.social.chat.wave26_commands import (
    WAVE26_KINDS, CommandContext, handle_wave26_command)

result = handle_wave26_command(kind, tail, ctx)   # None = not ours
result.reply     # always non-empty for a wave-26 kind
result.pending   # PendingInput to arm, or None
result.actions   # declared tappable next steps
result.data      # structured result (specs, receipts, intents)
```

`CommandContext` is built by the dispatcher from the inbound
message (platform, chat id/kind, sender, owner/admin flags, quoted
key/media, attachment kind/ref, member ids). Only declared actions
execute (`DECLARED_ACTIONS`, mirroring each department's own set);
unknown verbs return usage + declared actions; handler failures
return a named `⛔` reply. Missing pieces a next message can supply
come back as `PendingInput` (and `parse_control`'s arity gate arms
the same seam for `/delsticker`, `/bubblecolor`, `/reactmsg`).

### Transport: fake by default, honest in the reply

`Wave26Services` lazily builds the five department services over
`NM_HOME` with **fake transports**: sticker reactions, theme sends,
audio stickers and rich messages are recorded in memory; nothing
touches a network. Any reply that would imply a real send carries
the fake-transport note. The integrator goes live by injecting real
route transports into the same container (`Wave26Services(...,
live=True)` with department services built on real transports) —
the command layer does not change.

## Remaining hook (runtime builder)

One branch in `PartnerRuntime._handle_control_inner`
(`nomorals/agents/partner/runtime.py`, outside this builder's
ownership), before the plugin/unknown fallback:

```python
if kind in {"setsticker", "salvarfig", "liststickers", "listarfig",
            "delsticker", "stickreact", "reactmsg", "theme",
            "bubblecolor", "wallpaper", "themecheck",
            "audiosticker", "saudio", "birthday", "bday",
            "birthdays", "bdays", "richmsg", "card"}:
    from ...social.chat.wave26_commands import (
        CommandContext, handle_wave26_command)
    ctx = CommandContext(...)  # from message: chat/sender/admin/
                               # quoted key+media/attachment/members
    result = handle_wave26_command(kind, command.tail, ctx)
    # arm result.pending in the PendingInputStore keyed by
    # (chat_key, sender_id); render result.actions as buttons
    return result.reply
```

Until that branch lands, the kinds parse, appear in help/menus and
pass the public grant, but dispatch falls through to
`unknown command /<kind>` — the registry-coverage test will flag
exactly that, by design. Census/README counts (+19 control, +19
public) are the integrator's to update.
