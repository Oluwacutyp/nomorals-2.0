# Wave 25 — WhatsApp Shared Chat Themes

Builder E, amended by Builder G (sender-rights preflight, below).
Package `nomorals/themes/` + `tests/test_wave25_themes.py` (fake
transport only — no real traffic, no credentials).
Registry/census/command-surface wiring and the real route are the
integrator's, deliberately untouched here.

## What it is

WhatsApp *shared* chat themes: one `CHAT_THEME_SETTING` protocol
message changes the theme/wallpaper for everyone in the chat. This
integrates the third-party snippet Stephanie pasted **properly**: the
snippet's approach — patching `node_modules` on disk and restarting
the process to pick it up — is rejected. Instead: a pure-Python wire
codec here, and a vendored/pinned proto extension (or raw-wire relay)
in the bridge. No on-disk patching, no `process.exit` hack.

The client-only "for me" appearance setting is a different feature;
this department does not implement it and never silently substitutes
a group-wide change for it (or vice versa).

| Module | Responsibility |
|---|---|
| `models.py` | ARGB colours, light/dark pairs, preset catalog, `ThemeSetting`, chat/actor authority |
| `wire.py` | Hand-encoded protobuf codec + bridge payload spec, provenance-labelled field numbers |
| `media.py` | HKDF key derivation, custom-image descriptor, fake upload transport |
| `store.py` | Per-chat state + history (sqlite, multi-tenant) |
| `commands.py` | `.theme`/`.bubblecolor`/`.wallpaper`/`.themecheck` → declared intents + replies |
| `preflight.py` | Sender-rights permission checklist + exact remedies (Builder G) |
| `service.py` | `ThemeDepartment` facade: authorize → preflight → encode → send → record |
| `routes.py` | Route capability cells + Telegram parity mapping |

## Protocol and provenance (read before trusting bytes)

- `ProtocolMessage.Type.CHAT_THEME_SETTING = 34`,
  `ProtocolMessage.chatThemeSetting = 30` — from the task spec /
  pasted snippet; corroborated by public Baileys-fork READMEs
  (`type: 34`, `setChatTheme`/`setChatWallpaper`/`clearChatTheme`)
  and by the waproto Rust crate, whose generated `ProtocolMessage`
  carries `chat_theme_setting`.
- `ProtocolMessage.type = 2`, `Message.protocolMessage = 12` —
  long-stable WAProto layout, from memory.
- `ChatThemeSetting{settingTimestampMs i64, clearTheme bool,
  colorSchemeId string, wallpaper oneof}` with arms
  `defaultWallpaper{isDoodleEnabled}`,
  `solidColor{backgroundLightArgb u32, backgroundDarkArgb u32,
  isDoodleEnabled, doodleLightArgb, doodleDarkArgb, colorLight str,
  colorDark str}`, `stockImage{stockImageId, dimLevel f32}`,
  `customImage{directPath, mediaKey, fileEncSha256, fileSha256,
  dimLevel f32}`, `animatedWallpaper{animatedWallpaperId, dimLevel}`
  — names/types/order verified against waproto's generated structs.
  **Inner field numbers are assigned sequentially in that documented
  order and are UNVERIFIED against a captured payload.** Every number
  is a named constant in `wire.py` with a provenance note
  (`FIELD_PROVENANCE`); if a live capture disagrees, only constants
  change. Round-trip tests pin our codec contract, not WhatsApp's.
- Presence is explicit: `dimLevel=0.0` and `clearTheme=false` encode
  when set; `None` means absent. Unknown fields survive
  decode/re-encode, so relaying a newer client's setting doesn't
  mangle it. Solid colours also fill the legacy `colorLight`/
  `colorDark` hex strings for older clients.
- Stanza envelope: forks relay this as a media stanza —
  `mediatype="chat_theme"` in some, `type="media"` in others.
  `setting_to_spec()` names both; the bridge picks per its pinned
  fork. Unverified live.
- Wallpaper media: HKDF-SHA256 info `Chat Wallpaper` (task spec;
  constant `HKDF_INFO_CHAT_WALLPAPER`, with the fuller
  `WhatsApp Chat Wallpaper Keys` form kept as the named alternative),
  media type `chat-wallpaper-image`, upload class `mms/image`.
  Expansion layout iv16|cipher32|mac32|ref32. HKDF is stdlib
  (hmac/hashlib, RFC 5869 test vector in the suite). AES is not
  stdlib: real encryption belongs to the uploading bridge route;
  `prepare_custom_image(..., encrypt=...)` is the injection seam and
  the default is a clearly-labelled fake (keystream XOR + MAC tail,
  shape-compatible only — never send it to WhatsApp).

**Live acceptance is still owed.** Nothing here has been sent to
WhatsApp. First live proof: test group, bot as admin, preset →
solid+doodle → custom wallpaper → clear, checking rendering on a
second member's phone and capturing the real stanza/proto to verify
the inner field numbers and envelope attribute. The preflight
matrix also needs live cases: member sender in an admins-only
edit-info group (predicted discard — refuse, send nothing), member
sender with edit-info=all-members (applies), and a 1:1 chat
(applies regardless).

## Commands

```
.theme [list]                    preset catalog
.theme <preset>                  emerald, pink, royal blue, …
.theme <#light> [#dark] [doodle|no-doodle]
.theme clear | undo | check
.bubblecolor <preset|#hex>       colour scheme (bubble) colour
.wallpaper                       attach/quote an image
.wallpaper dim <0..1|NN%>        re-send current wallpaper, new dim
.wallpaper stock <id> [dim] · .wallpaper animated <id> [dim] · .wallpaper clear
.themecheck                      recorded theme + authority checklist +
                                 last attempt + route + field provenance
```

Declared intents only (`DECLARED_ACTIONS`); parsing never executes.
Dim is 0..1 (or `NN%`); a bare `30` is rejected rather than guessed
as 30% — some fork helpers take 0..100 opacity, and mixing scales is
how themes end up invisible. A raw-ARGB `.bubblecolor` has no
bubble-only wire field, so it applies as the solid background and
the reply says exactly that; presets are the true bubble colours.

Presets (wire `colorSchemeId`; ARGB pairs in the catalog are display
approximations only, never sent): `Default-Blue@Minimal`,
`Default-Blue@Tonal@Minimal`, `Emerald@Minimal`,
`Emerald@Tonal@Minimal`, `Pink@Minimal`, `Red@Minimal`,
`Royal-Blue@Minimal`, `Tyrian-Purple@Minimal`,
`WhatsApp-Green@Minimal`.

## Authority and state

Public-first multi-tenant: state/history keyed by `(tenant, chat)`
in `<NM_HOME>/themes/themes.db` (0600 — it holds custom-image
mediaKeys, needed for undo; keys never appear in replies/logs).
Authority is per chat, never owner-only:

- **Group**: any admin/owner/superadmin (WhatsApp's own rule; public
  groups are run by their admins, not Stephanie). Members denied.
- **Channel**: admin/owner only.
- **DM**: either party.
- **Unknown kind**: fails closed. System owner is an operator
  override, never a requirement.

Send-then-record: a failed transport leaves state and history
untouched. Undo re-sends the previous setting with a fresh timestamp
as a new history entry (history is never rewritten); undoing the
first change clears. `.themecheck` reports *recorded* state — there
is no WhatsApp query verb — plus the diagnostics below.

## Sender-rights preflight (Builder G amendment)

**Credit:** the permission rule in this section comes from the
third-party **'Silent Tech'** snippet logic Stephanie supplied
(source credit for the logic; the implementation here is ours, and
the snippet's patch-`node_modules`-and-restart delivery remains
rejected as above).

The rule: **WhatsApp silently discards a group theme unless the
sending account can edit the group's info** — the sender is a group
admin, **or** the group's edit-info setting allows all members.
In a 1:1 chat there is no such gate and themes work regardless.
Note the principal: this is the *sender's* right, not the command
actor's. A group admin asking Devon to set a theme does not help if
Devon's own account is a plain member of an admins-only edit-info
group — WhatsApp drops the protocol message with no error, and a
"done ✅" reply would be a phantom success.

`preflight.py` therefore runs a checklist **before** any send
(chat kind → sender admin? → group edit-info setting → route
capability), each item with status, provenance (where the value came
from), and the exact remedy for every missing/unknown right, e.g.
"Make the bot a group admin (Group info → Participants → Make group
admin), then retry" / "Or set Group settings → Edit group info →
All members, then retry". Verdicts and service behaviour:

| Verdict | Meaning | Service |
|---|---|---|
| `ok` | group sender can edit info, or DM | sends; state `sent-unverified` |
| `discard_predicted` | group + sender known non-admin + edit-info admins-only | **refuses pre-send** (`DiscardPredictedError`, remedy text); nothing sent, recorded theme untouched, wallpaper upload not spent |
| `unknown_risk` | some right unknown, none known-bad | sends with a warning naming each unknown right + remedy; state `sent-unverified/discarded-risk`, never claimed applied |
| `blocked` | unknown chat kind / unsupported route | refuses pre-send |

`allow_discard_risk=True` forces a diagnostic send past a predicted
discard; it is labelled `sent-unverified/discarded-risk` and is
**not** recorded as the current theme. Even `ok` is only
`sent-unverified`: WhatsApp gives no applied-confirmation and no
query verb, so no reply ever claims the theme is applied.

Sender rights arrive as a `SenderContext` (per call, or a department
default); `SenderContext.from_group_metadata()` builds one from
Baileys-shaped group metadata — `restrict` is the edit-info setting
(`true` = admins only), participant `admin` fields give the sender
role, and `announce` (who may send messages) is deliberately not
read as edit-info. Unknown stays unknown: missing rights are risk,
never a silent pass. Channel semantics are unverified: a known
channel-admin sender passes, anything else is `unknown_risk`, never
a predicted discard.

Every attempt — sent, refused (actor/route/discard-predicted), or
transport-failed — is recorded in a per-(tenant, chat) attempts
table with its outcome, verification state, route, actor/sender and
the full checklist. `.themecheck` (and structured `diagnostics()`)
reports: current *recorded* theme, the authority checklist with
remedies, the last attempt outcome, the route capability cell, and
the wire field provenance (`FIELD_PROVENANCE`, inner numbers still
UNVERIFIED).

## Route capabilities (honest cells)

| Route | Support | Evidence / plan |
|---|---|---|
| Baileys upstream | unsupported | Vendored WAProto lacks `chatThemeSetting`. Do not patch `node_modules`; pin a fork or relay `wire.py` bytes via a raw seam. |
| Baileys vendored fork | unverified | Public forks implement `setChatTheme`/`setChatThemeColor`/`setChatWallpaper`/`clearChatTheme` (type 34, `chat-wallpaper-image`; in groups the sender must be able to edit group info — admin or edit-info=all-members — or WhatsApp silently discards it, see preflight). Vendor the fork or its WAProto delta at a pinned commit, regenerate proto at build time, feed `setting_to_spec()`, prove live before claiming supported. |
| whatsmeow | unverified | Current WA proto (waproto) carries `ChatThemeSetting` + all arms; whether our pinned whatsmeow proto has caught up is unchecked. Check the pin; bump or relay raw bytes. |
| WhatsApp Cloud API | unsupported | No theme/wallpaper message type. Reply honestly; never fake success (the service refuses before sending). |
| Official client | supported (reference) | Behaviour reference for authority/rendering; not programmable. |

## Telegram parity

Same intents, platform-shaped mechanisms (TG cells from memory of
the Bot API/MTProto surface, unverified in this repo):

| Intent | WhatsApp | Telegram | TG support |
|---|---|---|---|
| Preset scheme | `colorSchemeId` | chat theme / accent colour | partial — richer themes, different semantics |
| Bubble colour | colour scheme | peer colour / theme bubble accent | partial |
| Solid + doodle | ARGB light/dark + `isDoodleEnabled` | wallpaper bg colours + pattern intensity | partial — pattern ≈ doodle, intensity ≈ dim |
| Custom image | `customImage` descriptor, `dimLevel` | `setChatWallpaper` (MTProto, from memory) | unverified — bot route + admin semantics need proof |
| Stock/animated | stock/animated id + dim | built-in/animated wallpaper catalogue | partial — catalogues don't correspond 1:1 |
| Clear/undo | `clearTheme`; undo = our history | remove wallpaper / restore previous | partial |
| Check | recorded state (no query verb) | recorded state | supported (department-local) |

## Integrator wiring (not done here)

Registry/census/command-surface registration; real transport for the
chosen route (vendored fork spec or raw wire); image attachment
plumbing into `.wallpaper`; group-admin/participant resolution from
live rosters into `Actor`/`ChatRef`, **and** sender-rights resolution
into `SenderContext` per send (group metadata `restrict` +
participant admin fields via `from_group_metadata()`, passed to
`handle_command(..., sender=...)` / the setters); live proof +
field-number verification per above.
