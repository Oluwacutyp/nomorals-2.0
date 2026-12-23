# Wave 22 — parity/live-endpoint hardening (builder D)

Base main `d3138726`. Hunted the class, not the examples: every
adapter surface inside the matrix, no silent no-reply, tenant
isolation at dispatch and at the API/hub edge, exactly-once
fanout under ambiguity, live-edit fallback per route. No real
traffic, credentials, or network; synthetic handlers/routes and
isolated env only. Nothing here is live proof — per-surface live
probes remain owed (below).

Code: `nomorals/social/chat/parity.py`, `route_router.py`,
`live_edit.py`, `notification_ledger.py`, `nomorals/api/server.py`,
`nomorals/hub/server.py`.
Tests: `tests/test_wave22_parity.py` (50 tests) + pinned-count
updates in wave-18/19/20 parity tests.

## 1. Matrix: SMS + webhook were outside the gate

`SMSAdapter` and `WebhookAdapter` existed with no parity surface
and no route row — every command typed by text or POSTed as JSON
sat outside the release gate. Both are now surfaces, with honest
shapes, and `sms-twilio` / `webhook-http` route rows (SMS
`available=False` until owner opt-in + Twilio number; DM-only,
billed per segment):

- SMS verdicts come from the adapter's own `SMS_COMMANDS`
  restricted set (imported, never copied): allowed kinds `works`,
  catalog kinds `degraded` (160-char segments), everything else
  `platform-limited` with the needs-the-app remedy. The
  dispatcher enforces the same set — a blocked kind answers in
  words and does not run, so matrix and dispatch agree.
- Webhook is mixed-audience (sender identity rides in the
  payload behind a shared secret): personal replies are
  private-lane shape, never owner-trusted from the payload.

Matrix now: **786 commands × 13 surfaces = 10218 cells:
works 5144, degraded 3409, platform-limited 1665, missing 0**;
`parity_gate()` passes. Gap groups: private_lane_pointer 2951,
platform_redirect 885, status_redirect 780+3, numbered_picks 276,
name_the_group 94, spoken_summary_plus_card 78,
lossless_chunking 7. Verdicts were not reclassified to shrink
degraded counts; degraded stays degraded until live probes land.

## 2. Silent-no-reply holes closed

- **Stale delivered counter masked silence.** `_dispatch_unparsed`
  judged side delivery against 0, so a cumulative counter from an
  earlier message made every later unknown-slash / handler
  exception "answered" with an empty reply. All dispatch paths
  now snapshot the counter before dispatch and require a delta.
  (Media/ack probes remain per-dispatch level attestations.)
- **Chunking dropped content.** `chunk_reply` collapsed blank
  lines (a 3000-newline body became one `(1/1) ` part) and
  inserted newlines inside hard-split lines. It now packs whole
  lines with newlines kept; concatenating stripped parts returns
  the original exactly, and the marker budget widens so no part
  exceeds the cap at any part count.
- **Live-edit empty final** edited/sent nothing; it now lands an
  honest "no reply text was produced" line.

## 3. Tenant isolation / grant bypasses closed

- **Group-name substring retargeting.** Name-the-group matching
  was substring + list order: "crew" inside "crewmember" matched
  the Crew group, mangled the command, and dispatched into that
  tenant; "Alpha" beat "Alpha Crew". Matching is now whole-phrase
  (word boundaries), longest needle first, and the cleaned body
  is dispatched consistently on both paths. A group verb in a DM
  that parses as a usage error no longer runs the handler against
  the DM tenant to fetch a usage reply — it prompts for the group
  first.
- **Free-text group completion** ran for a revoked owner/admin
  naming an arbitrary tenant; the grant is re-checked at
  completion, like the candidate-list path already did.
- **Numbered picks were a grant bypass.** Declared actions were
  armed for anyone and completion never re-checked: a stranger's
  `1` executed a personal command. Cards now only offer actions
  the caller may run, and completion re-checks the picked
  command's grant.
- **Voice personal replies carded to the host chat.** The voice
  personal cell classified as spoken-summary-plus-card, sending
  the full personal text to the host chat — which may be a group
  room. It is a private-lane shape: private delivery + spoken
  pointer, or (no private sender) spoken pointer with the full
  text retained for the caller to route private. `DispatchContext`
  gained `chat_kind` for host-shape decisions.
- **API principals had no tenant scope.** `Principal.tenant_id`
  (constructor tuple `(name, grant, tenant_id)` supported): a
  tenant-scoped principal — a group admin in their own right,
  public multi-tenant — addressing another tenant via
  `tenant_id`/`tenant`/`group_key`/`group_id` in body or query
  is refused 403 before any handler runs; `_require_tenant` is
  the handler-level verb. Reserved principal names (`owner`,
  `local`), empty tokens, and owner-token duplicates are refused
  at construction (an extra principal named "owner" previously
  inherited the owner rate-limit exemption). Bearer scheme is
  case-insensitive. Route re-registration that would replace a
  handler or flip it public now fails loudly instead of silently
  downgrading auth.
- **Hub loopback spoof + exempt-payload leak.** `_is_loopback`
  accepted `127.evil.example` (prefix check), allowing a
  tokenless hub on a public name; it now parses the address.
  Auth-exempt `/`, `/health`, `/ready` answer minimally to
  unauthenticated callers when a token is configured (no version,
  node ids, peers, counts) — full payloads need auth, matching
  the API's static `/live` law. Bearer scheme case-insensitive
  here too.

## 4. Exactly-once under ambiguity

- **Router reconcile could re-arm duplicates.** `reconcile(...,
  delivered=False)` released even a DONE key (next send
  duplicated), and `delivered=True` fabricated deliveries for
  unknown keys. Only `uncertain`/`in_flight` keys reconcile now;
  both ledgers gained a `state()` verb. A done key with an
  unreadable stored result parks uncertain instead of sending
  fresh. In-memory ledger gained the SQLite ledger's lease
  (crashed sender parks uncertain, never wedges in-flight) and
  `ttl_s <= 0` means done keys never expire on both ledgers
  (instant expiry silently disabled dedupe).
- **Router sender seam vs parity no-id path.** `RouteRouter.sender`
  raised on the empty dedupe key parity passes when the inbound
  message has no id; upstream misread that as delivery-unknown
  and parked a send that never ran. Empty key now mints a unique
  fresh key per call.
- **Notification fanout failed over on ambiguity.**
  `deliver_once` treated `delivery_unknown` as a real failure,
  marked failed, and the failover surface sent the second copy.
  Unknown now withholds failover and leaves the claim in flight
  for reconciliation. `mark_delivered` after `mark_failed` is
  refused (state-guarded), so a stale claimant cannot flip a
  failed claim while its failover is sending.
- **Definitive refusals degraded route health globally.** One
  tenant's gone chat marked the route degraded for every tenant;
  only retryable/unknown failures affect route health now.

## 5. Live-edit fallback per route

- **Router route ids resolved to no-edit.** `capability_for(
  "tg-bot-api-public")` / `("wa-whatsmeow")` / every router id
  fell through to the unknown-route NEW_MESSAGE contract — routes
  that can edit silently buffered. Router ids and parity surface
  ids now alias to their capability rows; `wa-cloud` got its own
  honest row (Cloud API has no edit verb).
- **Card edit-gone left the card silently stale.**
  `RouteRouter.update_card` returned a definitive edit refusal
  (message deleted, window expired) as the send verdict. It now
  falls back to one fresh card on the same route; delivery-unknown
  edits still never stack a fresh card. The previous edit-capable
  route is preferred for card continuity when healthy.
- **Adapter transport TypeError retry could duplicate.**
  `adapter_transport` probed kwargs by catching `TypeError` — an
  adapter raising TypeError internally after delivering was
  retried into a duplicate. Kwargs are decided from the signature.
  A delivered-but-id-less send result is `True`, not a refusal
  inviting a fallback duplicate; sessions handle it without
  editing a bogus id.
- **Terminal race.** Concurrent `finish`/`cancel` could both run
  the terminal path; terminals are lock-guarded exactly-once.

## Remaining / integrator seams

1. Live proof still owed with Stephanie: per-surface probes into
   `build_matrix(probes=…)`, WhatsApp self-chat `/help`, SMS and
   webhook round-trips on configured adapters, private-lane
   delivery in a public group. Degraded cells stay degraded.
2. Runtime wiring: pass `chat_kind` in `DispatchContext`, tenant
   principals for group admins at the API edge, and the durable
   dedupe ledger path (wave-19 seam, unchanged).
3. `docs/SURFACE_PARITY.md` counts (786×11) predate the SMS/
   webhook surfaces; integrator to refresh to 786×13 numbers
   above (outside this builder's doc scope).
4. Observed unrelated failure while testing: 
   `tests/test_hub.py::AdapterNavTests::
   test_edit_failure_falls_back_to_new_message` fails in the
   shared tree (telegram adapter nav edit; no file in this
   builder's scope touches it) — integrator to check against
   other builders' in-flight changes.

## Gates

```bash
env -i HOME=~/workspace/nomorals-sandbox/home \
  NM_HOME=~/workspace/nomorals-sandbox/nm-home-test \
  PYTHONDONTWRITEBYTECODE=1 \
  ~/workspace/nomorals-sandbox/venv/bin/python -m pytest \
  tests/test_wave22_parity.py \
  tests/test_wave18_surface_parity.py \
  tests/test_wave18_live_edit.py \
  tests/test_wave19_parity_dispatch.py \
  tests/test_wave20_parity_remedies.py \
  tests/test_wave21_deployment.py -q -p no:cacheprovider
# 198 passed
```

Also green: `test_api_principals_h3.py`,
`test_gapfix_notif_dedupe.py`, `test_live_edit_queue.py`
(54 passed). Isolated env, no network, no real traffic.
