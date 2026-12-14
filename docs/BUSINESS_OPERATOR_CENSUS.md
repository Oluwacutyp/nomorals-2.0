# Business-Operator Devon — Census (read-only)

- **Base:** `origin/main` @ `84baa50` (merge of `feat/error-system`; newer than `e39a7b9`)
- **Date:** 2026-12-13. **Method:** read code + tests, traced wiring to entry points.
  Doc claims were NOT trusted; every verdict below rests on a traced call path or a
  read of the implementation. Statuses: **WORKS** / **PARTIAL** / **DEAD-STUB** / **MISSING**.
- **Scope note:** the example business is a small clothes seller. "Devon herself"
  means the agent acting through `nomorals/tools/*` capabilities / the chat gateway,
  not the owner typing commands in chat. The Muse-side Hatch CLIs
  (`/opt/hatch/connectors/*`, `/opt/hatch/bin/*`) are a *separate* surface: they work
  for the Muse agent in this environment, but nothing in the repo wires them into
  Devon's own runtime — Devon cannot call them unless the build adds that bridge.

---

## 1. Social connectors & posting

### 1a. In-repo publishing spine — WORKS (narrow platform set)

- `nomorals/social/manager.py` — `SocialManager.publish()` (L205), `schedule()` (L487),
  `register_builtins()` (L121). Parallel fan-out, per-platform failure isolation,
  local rate-limit enforcement, `social_posts`/`social_accounts` rows via
  `nomorals/storage/repository.py`. Policy gate in `_check_capability()` (L754):
  single-platform → `Capability.SOCIAL_POST`, multi-platform → `Capability.SOCIAL_BULK`
  (single-use operator token).
- `nomorals/social/base.py` — `PlatformAdapter` ABC (L201): `post()` abstract;
  `metrics()` / `read_engagement()` default to `{}` / `[]` (honest "not supported");
  `supports_reply` / `supports_media` / `supports_thread` flags are structural.
- Built-in adapters actually registered (`register_builtins`):
  | Adapter | File | Post | Media | Thread/reply | Engagement read |
  |---|---|---|---|---|---|
  | X | `nomorals/social/adapters/x.py` | WORKS | no (`supports_media=False`; media lives in video publisher) | `supports_reply=True` | WORKS (`read_engagement` L134, `metrics` L211) |
  | Mastodon | `nomorals/social/adapters/mastodon.py` | WORKS | yes | `supports_reply=True` | WORKS (`read_engagement` L154, `metrics` L202) |
  | Bluesky | `nomorals/social/adapters/bluesky.py` | WORKS (threading, image blobs) | yes | thread yes, `supports_reply` not set (=False) | MISSING (no override) |
  | LinkedIn | `nomorals/social/adapters/linkedin.py` | PARTIAL — text-only (`supports_media=False`), delegates to native connector builder wired by composition root | no | no | MISSING |
  | WhatsApp Status | `nomorals/social/adapters/personal.py` L197 | WORKS via paired personal surface, gated | yes | no | MISSING |
  | Telegram channel | `nomorals/social/adapters/personal.py` L241 | WORKS via paired personal surface, gated | yes | no | MISSING |
  | Postiz (30+ networks) | `nomorals/social/adapters/postiz.py` | WORKS **only if `POSTIZ_URL` env is set** (`manager.py` L138 `register_postiz`); otherwise silently absent | yes | no | MISSING (no `read_engagement`/`metrics` override) |
- **No in-repo adapter at all for Facebook, Instagram, or Threads** — the three
  platforms a clothes shop most needs. `rg` finds no `facebook.py`/`threads.py`
  adapter under `nomorals/social/adapters/` and no Facebook/Instagram/Threads
  registration in `register_builtins`. The only route to them today is Postiz
  (if the operator self-hosts/configures it) or the Muse-side CLIs (see 1c).

### 1b. Draft → approve → schedule → auto-post loop — WORKS (owner-gated)

- `nomorals/social/drafts.py` — `DraftQueue`: `approve()` L323, `schedule()` L349,
  `discard()`, `update_content()`; `post_scheduled_draft()` L1074 (idempotent:
  POSTED = no-op; wrong state named, never forced); `schedule_post()` L1175 arms a
  one-shot scheduler job firing `DRAFT_POST_TOOL = "__draft_post__"`;
  `wire_draft_poster()` / `make_draft_post_fn()` build the real poster lazily.
- Wiring verified: `nomorals/agents/context.py:604` calls `wire_draft_poster` at
  composition-root boot; `nomorals/tools/autonomy.py:1181` registers
  `__draft_post__` with `Capability.SOCIAL_POST` and calls `fire_draft_post`.
  So a scheduled draft *can* fire unattended — but only a draft the owner already
  approved/scheduled. There is no path for Devon to publish a fresh post with no
  owner approval (see §7).
- `nomorals/social/content_pipeline.py` — `PipelineDraft`/`PipelineResult`,
  `optimal_windows()` L173 (best windows from own engagement metrics) and
  `nomorals/social/metrics.py` (horizon-aware; docstring warns about stale/empty data).
- `nomorals/social/tone.py` — `PlatformProfile`, `adapt_tone()`, `Publisher.publish_adapted()`
  (L269–298): one draft → per-platform adapted text → Postiz. Pure adaptation, no network.
- `nomorals/social/jobs.py` — `ensure_social_metrics_jobs` /
  `ensure_social_engagement_jobs` (L88/L101) arm recurring `social_metrics_refresh`
  and `social_engagement_poll` tools; tools live in `nomorals/tools/social.py`
  (L1176, L1218) and read via the gateway adapters.
- `nomorals/tools/social.py` — brain tools `social_send` (SOCIAL_POST),
  `social_history`/`social_chats` (SOCIAL_READ), `social_send_file`, plus a large
  SOCIAL_BULK group/mass-action family (L346+). Gateway must be bound or tools raise
  honest `"social not connected"` (`_require_gateway`, L67).
- `nomorals/agents/shorts_publisher.py` — short-form video publishing agent; and
  `nomorals/social/series.py`, `nomorals/social/presence_watch.py`
  (`supports()`/`unsupported_reason()` — honest per-platform capability matrix),
  `nomorals/social/status_radar.py` (WhatsApp-status journal analytics: best posters,
  quiet stats, patterns — status-only, not shop analytics).

### 1c. Hatch connector CLIs (Muse-side, NOT wired into Devon) — PARTIAL (external)

These exist in `/opt/hatch/connectors/` and work for the Muse agent, but no repo code
calls them; Devon has no bridge to them:

- `facebook_cli` — read profiles/timelines/posts/comments/reactions/feeds/stories/groups/
  events/saved; **post and comment as the user**; group moderation (approve/decline
  pending posts, membership, spam); Page actions; Marketplace buy/sell.
  (`/opt/hatch/bin/facebook-cli`, JSON out.)
- `instagram` — read profiles/posts/comments/likers/stories/feeds/saved/insights;
  **publish or schedule stories and feed media; reply to comments; follow/unfollow;
  edit captions**. DMs are the separate `instagram_messages` connector.
  (`/opt/hatch/bin/instagram-cli`, `--account-id` required.)
- `threads` — read profiles/posts/replies/feeds/activity/insights/trends/search;
  **publish posts; hide replies; approve/ignore queued replies**. DMs are separate
  (`threads_messages`: inbox/thread read + send, accept/hide/delete requests).
- `messenger_read` — read/send via `/opt/hatch/bin/hatch_messenger_cli`; doc forbids
  targeting Muse itself and forbids using it for Muse reminders/monitoring; an
  automatic reply rule is the only unattended send allowed.
- `instagram_messages` — separate connection from the Instagram feed connector.

### 1d. In-repo native connectors (Devon-side, not social adapters) — PARTIAL

- `nomorals/connectors/instagram.py` — **WORKS as a connector**: `InstagramConnector`
  (Graph API v18): `connect()` verifies business/creator account linked to a FB Page
  and refuses personal accounts; `publish_image()` (two-step container + publish)
  behind `confirm_or_checkpoint`; `list_media`, `container_status`. But it is **not
  registered as a `PlatformAdapter`** — `SocialManager` cannot post through it.
- `nomorals/connectors/x.py` — `XConnector`: `post_tweet()`, `get_timeline`,
  `search_recent`, token health. Used by the X adapter path.
- No `nomorals/connectors/facebook.py`, `threads.py`, or `messenger.py` exist.
  Facebook/Threads appear in the repo only as strings (competitor intel, OSINT
  username checks in `nomorals/tools/osint_people.py`, mock screens).
- `nomorals/connectors/registry.py` + `wiring.py` — connector registry; social
  wiring also referenced from `nomorals/agency/wiring.py`, `nomorals/agency/adapters.py`.

**§1 verdict: PARTIAL.** The draft/approve/schedule spine, X/Mastodon/Bluesky/LinkedIn/
Postiz publishing, and the engagement poll are real. Facebook, Instagram, and
Threads — the shop's core surfaces — have **no in-repo adapter**; Instagram exists
only as an unwired connector, and the Hatch CLIs that cover all three are not
reachable by Devon.

---

## 2. Customer replies / attending to people

- **Engagement inbox — WORKS (X + Mastodon only).**
  `nomorals/social/engagement.py` — `EngagementStore` (L165), poll ingests
  `read_engagement()` results; `draft_reply()` (L573) drafts ONE reply through the
  queue at `pending_review` — never sends directly; LLM ("brain") rung with
  deterministic template fallback; `reply_to` threading set ONLY when the adapter
  declares `supports_reply`, otherwise the draft is honestly labelled a standalone
  post. Escalation states exist (`STATE_NEEDS_OWNER`, L709–772: "escalated — Devon
  cannot route these", oldest-first ordering). Only X and Mastodon override
  `read_engagement`, so only those two platforms ever produce engagement items;
  every other platform is named unavailable, not treated as zero.
- **Triage/escalation — WORKS.** `nomorals/social/triage.py` — `TriageScore`,
  `TriageLog.escalate()` (L211, L360): unanswered important messages escalate after
  a recency cutoff (default 6h); already-escalated entries are not re-returned.
  `nomorals/social/chat/group_surface.py` — `EscalationConfig` /
  `ESCALATION_DEFAULTS` (group escalation spine).
- **Comment → DM → lead loop — WORKS (plumbing) / PARTIAL (no DM send wired).**
  `nomorals/social/leads.py` — `CommentTrigger`, `Lead`, `LeadStore`:
  `add_trigger`/`match_triggers`/`log_comment`/`commenters`/`already_dmed`/
  `mark_dmed`/`capture_lead`/`list_leads`/`set_lead_status`. Keyword triggers on a
  post's comments can capture a lead and record "already DM'd" — but there is no
  call path found that actually *sends* the DM (no DM-sender wired to the trigger
  match; `mark_dmed` is a bookkeeping write). The loop is trigger + ledger, not
  trigger → message.
- **Support tickets + reply templates — WORKS (generic, 5 templates).**
  `nomorals/commerce/support.py` — `SupportInbox` (`open`/`assign`/`reply_draft`/
  `close`, SLA deadline + `sla_breached()`); `_REPLY_TEMPLATES` (L43): `greeting`,
  `order_status`, `refund`, `delivery`, `closing` — all generic, none
  shop/price/size/stock-specific, no FAQ knowledge base behind them.
  Chat entry: `/store … ticket …` in `nomorals/commerce/commands.py` (`_ticket` L801).
- **Helpdesk/FAQ — WORKS for Devon's own commands, MISSING for the shop.**
  `nomorals/social/chat/helpdesk.py` — `answer_how()`, `search_commands()`,
  `suggest_unknown()`, `HelpLedger` + `render_gaps()`: a searchable help system
  **about Devon's commands**, not a business FAQ. No product FAQ, no
  price/size/delivery/policy answer store, no intent → FAQ matcher for customers.
- **Tone/boundary handling — PARTIAL.** `nomorals/social/tone.py` adapts tone per
  platform; `engagement.draft_reply` prompt instructs "direct, no hype, no promises
  about things that have not happened". No per-business tone profile, no banned-claims
  list, no refund/discount authority limits for replies (see §7).
- **Moderation — WORKS (groups).** `nomorals/social/chat/group_*` (defense, scamlink,
  reputation, cleanup), `nomorals/tools/social.py` mass/bulk tools, federation-ban
  behaviour per memory. This is group moderation, not shop-comment moderation
  (no hide/delete-spam-comment flow for shop posts except via Hatch facebook-cli,
  unwired).

**§2 verdict: PARTIAL.** Inbox → draft → owner-review → escalate works on X/Mastodon;
  support tickets + 5 generic templates exist. Missing: comment/DM handling on
  Facebook/Instagram/Threads/WhatsApp Business, a shop FAQ, DM auto-send on lead
  triggers, and any reply policy beyond tone prompts.

---

## 3. Product images

- **`/imgedit` in-chat editing — WORKS.** `nomorals/media_edit/chat.py` —
  `parse_imgedit_tail()` (L127), `run_imgedit()` (L301); registered in
  `nomorals/social/chat/control.py` (L654, L3419–3421): reply to a photo or photo
  caption; `filter | crop | resize | rotate | flip | text | watermark | meme |
  <free text>` via the intent parser (`nomorals/media_edit/intent.py`,
  `parse_instruction()` L476, `CorrectionStore` learns corrections).
  `nomorals/media_edit/images.py` — full op library: `op_resize/crop/rotate/flip/
  blur/border/enhance/thumbnail/annotate_text/annotate_shape/stack/grid/meme/
  invert/watermark/duotone/round_corners/gradient_overlay`, `apply_chain()`,
  `edit_image()`, `batch_edit()` (L981 — batch product-photo runs exist).
- **Background removal — WORKS (needs rembg).** `nomorals/media_edit/segment.py` —
  `remove_background()` / `op_bg_remove_v2()` via rembg (`_require_rembg`, L68);
  `nomorals/tools/bgremove.py` exposes it as a brain tool. No product-photo
  preset (no "white background + square + shadow" one-shot).
- **Colour/lighting/cleanup — WORKS.** `nomorals/media_edit/studio.py` —
  `op_grade()` (lift/temp/tint), `op_filter()` presets, `op_letterbox`,
  `op_smart_crop()` (thirds + face-aware), `render_text_layer()`, vignette/grain.
  `nomorals/media_edit/cv_ops.py` — large CV op set (docstring: "never a stub").
- **Virtual try-on / clothes change — PARTIAL (external service).**
  `nomorals/media_edit/clothes.py` — `clothes_change()` (L464): signed-request
  upload → remote task → poll → download. Real code, but depends on an external
  try-on service; no in-repo fallback.
- **Avatars/video — DEAD-STUB (honest).** `nomorals/media_edit/avatar.py` L42–45,
  L1180–1184: avatar backends are declared "honest stub — not implemented, no
  install path wired yet" (EchoMimicV2, PrunaAI P-Video). Not product-image
  relevant except as a decoy to ignore.
- **Image generation for covers — PARTIAL.** `nomorals/media/imggen/` + Studio;
  `nomorals/commerce/storefront.py:generate_cover()` honestly returns brief-only
  (`generated=False`) when no `imggen` is supplied.
- **Tests:** `tests/test_media_edit.py`, `test_media_edit_sweep.py`,
  `test_media_edit_pass25.py`, `test_media_edit_standalone.py`,
  `test_media_edit_generate_failures.py`, `test_media_edit_studio_failures.py`.

**§3 verdict: WORKS for editing/cleanup/background-removal; PARTIAL for
  product-photo workflow** — no product-shot preset/pipeline (bg-remove → clean
  background → resize per platform → watermark/price overlay in one command), no
  photo library/DAM linking photos to catalog SKUs.

---

## 4. Flyers / design / promo graphics

- **Poster pipeline — WORKS (needs image generator).**
  `nomorals/media/poster.py` — `make_poster()` (L88): art prompt → `Studio.generate`
  → `composite_text()` exact typography overlay (`nomorals/media/upgrade/typography.py`),
  9:16 default, sidecar `.txt` records prompt + layers. Callers:
  `nomorals/agents/partner/runtime_media.py`, `nomorals/tools/media_gen.py`.
  Tests: `tests/test_poster_pipeline.py`.
- **Design engine (Figma-like) — WORKS (library, no shop templates).**
  `nomorals/media/design/` — `model.py` (`DesignDocument`), `layout.py`
  (flex/hug layout, text measure), `render.py` (gradient/mask/star renderer,
  `render_frame()`), `components.py` (variants/instances), `edit.py`
  (`DesignEditor`), `session.py` (collab sessions), `collab.py` (CRDT-ish),
  `proto.py`. Plus `nomorals/media/layout/`, `nomorals/media/typography/`
  (catalogue, fontlib, fontpack, shaping, preview). This is a real vector design
  system — but there is **no flyer/promo template library, no shop-brand kit, no
  "new arrival / sale / price-drop" generator** on top of it. A promo must be
  built node-by-node or via the poster prompt path.
- **Lyric-video / motion — WORKS (adjacent).** `nomorals/media/motion_studio/`,
  `nomorals/media/trendclip/`, `nomorals/media/trendops/`, `nomorals/media/contentops/`,
  `nomorals/media/director/` — production-team video pipeline (lyrics/timing/
  lighting/typography/rendering/QA). Built for music video, not product promos;
  no product-clip preset.
- **Builders — PARTIAL (adjacent).** `nomorals/builders/` (+ `templates/`) builds
  apps/dashboards/APIs; no flyer builder.

**§4 verdict: PARTIAL.** Strong primitives (poster + design engine + typography)
  exist and work, but there is no promo/flyer product: no templates, no brand kit,
  no price/stock-aware promo generation, no scheduled promo calendar.

---

## 5. Shop / commerce

- **Own store (Medusa/WooCommerce) — WORKS (chat-driven).**
  `nomorals/commerce/commands.py` — `handle_store_commerce()` (L139): `/store`
  provision/list/catalog/products/page/pay/invoice/subscribe/ship/reconcile/ticket/
  report/tax + natural-language `<id> <instruction>` (registered in
  `nomorals/social/chat/control.py` L805, L3925–3927). `nomorals/commerce/medusa.py`
  — `StoreManager.provision_store()`, product/variant/stock via Medusa API,
  conversational stock commands ("mark the suya out of stock" → `manage_inventory`,
  quantity 0/100, L827–920 — note: binary in/out, not counted quantities).
  `nomorals/commerce/store.py` — `CommerceStore` (JSON store: catalog, gateway,
  dunning, inbox, shipments). `nomorals/commerce/storefront.py` — `Product`
  (L37, `in_stock`), `cover_brief`/`cover_prompt`/`generate_cover`,
  `product_page_data()`.
- **Catalog — WORKS (in-memory + sync).** `nomorals/commerce/catalog.py` —
  `Catalog.upsert/remove/get/list/feed_export/sync/apply_diff`. No photos linked
  to products, no variants/size/colour model beyond Medusa's, no barcode/SKU
  discipline.
- **Payments — WORKS (multi-provider, gated).** `nomorals/commerce/payments.py` —
  `PaymentGateway.charge/refund`, providers Paystack/Flutterwave/Monnify/M-Pesa/
  Stripe (fee tables). `nomorals/connectors/stripe.py` — full `StripeConnector`
  (customers, payment intents/links, invoices, products/prices, refunds, payouts,
  transfers; money moves behind `_gate_money` + `confirm_or_checkpoint`).
  `nomorals/connectors/paystack.py` — `PaystackConnector` (initialize/verify
  transactions, customers, charge authorisation; checkpoint-gated).
  `nomorals/integrations/payment_integration.py`,
  `nomorals/integrations/shopping_integration.py` — integration layer.
  **No Shopify connector in the repo** (`nomorals/connectors/` has no `shopify.py`;
  Shopify exists only as the Muse-side `/opt/hatch/connectors/shopify/` CLI doc,
  unwired). No UCP/Shop-Pay/Walmart code in-repo (those are Muse-side connectors).
- **Marketplaces (Nigeria-relevant) — PARTIAL.**
  `nomorals/connectors/jumia.py` — `JumiaConnector`: `list_shops`, `list_orders`,
  `list_products`, `create_package`, `create_consignment_order`,
  `list_consignment_stock` (seller-API shaped, real methods).
  `nomorals/connectors/jiji.py` — `JijiConnector`: `search_listings`,
  `list_categories` (HTML-scrape based; read/search, no sell/post-listing method
  found). `nomorals/connectors/konga.py` — `KongaConnector`: `search_products`,
  `list_categories` (read-only). No listing/publishing flow for any of them.
- **Orders/shipping/tax — WORKS.** `nomorals/commerce/logistics.py` (carriers,
  `rate_quote`, `eta`, `tracking`, address validation); `commands.py` `_ship`
  (L618), `_pay` (L350), `_invoice` (L501), `_subscribe` (L547);
  `nomorals/commerce/tax.py` (jurisdictions, Nigeria VAT);
  `nomorals/commerce/reconciliation.py` (ledger, `Reconciler`, balanced totals);
  `nomorals/commerce/dunning.py` (failed-payment retries, scheduler job);
  `nomorals/commerce/cart_recovery.py` — `CartRecovery` with stepped WhatsApp
  templates + caps (see §6).
- **What-sold analytics — PARTIAL.** `nomorals/commerce/analytics.py` —
  `period_summary`, `revenue_by_day`, `revenue_by_channel`, `monthly_client_report`
  (Naira-formatted, ledger-based). Revenue-only: **no bestseller ranking, no
  per-product sell-through, no stock-turnover, no "what sells" report**.
  `nomorals/commerce/price_history.py` — price watches/alerts (buyer-side price
  tracking, not seller pricing).
- **Storefront web surface — PARTIAL.** `nomorals/commerce/storefront.py`
  (page data + cover briefs); `nomorals/publicface/` (`publish.py`, `serve.py`) —
  public pages. No checkout web UI in-repo found; checkout is chat-driven.
- **Tools:** `nomorals/tools/commerce.py` — `register()` exposes commerce actions
  (network + `SYS_CONFIG` capabilities); `nomorals/commerce/standalone.py` —
  status CLI + `run_tool_action`.
- **Tests:** `tests/test_commerce_sweep.py` (25), `test_commerce_pass16.py`,
  `test_commerce_cart_recovery_failures.py`, `test_commerce_medusa_failures.py`,
  `test_commerce_standalone.py`, `test_six_commerce.py`, `test_parity17_commerce.py`,
  `test_gapfix_commerce.py`.

**§5 verdict: PARTIAL.** The own-store spine (Medusa/Woo, catalog, Paystack/Stripe
  payments, shipping, tax, reconciliation) is real and chat-operable. Missing:
  Shopify/UCP/Walmart integration, marketplace *selling*, product photos/variants,
  counted stock levels, and any what-sold/bestseller analytics.

---

## 6. Business operations (analytics, repeat customers, order/inquiry flow)

- **Best time to post — PARTIAL (two halves, neither complete).**
  Own-account: `nomorals/social/content_pipeline.py:optimal_windows()` from own
  metrics — real, but only X/Mastodon produce metrics (see §1), so for a shop's
  Instagram/Facebook it has no data. Competitor: `nomorals/marketing/competitor.py`
  `best_times()` (L322) from public post timestamps — but the module's own docstring
  says the default scrape seam is "honestly empty" and it never logs in; without an
  injected `scrape_fn` it analyses nothing. **Decoy flag:** `competitor.py` reads
  like a working intel tool; out of the box it returns "no public posts found".
- **What sells — MISSING** (see §5 analytics: revenue-by-day/channel only).
- **Repeat-customer care — MISSING.** No loyalty, repeat-buyer, VIP, or
  returning-customer concept anywhere (`rg` for repeat/loyal/returning-customer
  across `nomorals/commerce/` + `nomorals/social/` returns only unrelated hits:
  dunning retry schedules, cart-recovery template repeats, no-repeat emoji rules).
  Closest pieces: `nomorals/commerce/cart_recovery.py` (abandoned-cart WhatsApp
  nudges, capped steps) and `nomorals/commerce/dunning.py` (subscription retries)
  — both retention-adjacent, neither customer care.
- **Order/inquiry handling end-to-end — PARTIAL.** Inquiries: WhatsApp/Telegram
  chat → triage/escalation (§2) → support ticket (§2) → reply draft. Orders:
  `/store` pay/invoice/ship/reconcile (§5). **The two halves are not connected:**
  no inquiry → order link, no "customer asked about X, here is the order" thread,
  no order-status lookup from a chat message (order status exists only as a ticket
  template + `/store report`), no delivery-notification send on shipment.
- **Marketing engine — WORKS (email/SMS, ads guardrails, briefs).**
  `nomorals/marketing/send.py` — `SendEngine` (SMTP/SES/Twilio SMS, templates,
  spam score, warmup plan, deliverability check) — email/SMS marketing, **not**
  social DM marketing. `nomorals/marketing/guardrails.py` — ad-spend rules,
  streaks, audit log, `execute_override`, scheduler job (`jobs.py`). `nomorals/marketing/briefs.py` — `BriefStore`: content briefs, draft scoring, platform variants,
  `schedule_draft`, `record_outcome`, `predict_performance`, calendar. `nomorals/marketing/competitor.py` — public-only intel (see decoy note above).
  `nomorals/marketing/tools.py` — `marketing_action()` brain-tool entry with
  `_send_gate()`.
- **Proactive/agency layer — PARTIAL.** `nomorals/agency/` (`proactive.py`,
  `supervision.py`, `deliberation.py`, `initiatives.py`, `followthrough.py`) is a
  general proactive-agent framework, not business-operating routines; no
  "morning business digest", no "post today's new arrival", no restock nudge job
  found. `nomorals/social/chat/whatsapp_digest.py` is a chat digest, not a business one.

**§6 verdict: PARTIAL.** Email/SMS marketing, briefs, and ad guardrails are real;
  best-time is half-built on both sides; what-sold, repeat-customer care, and a
  joined-up inquiry→order flow are MISSING.

---

## 7. Owner controls / approval gates

This is the strongest area. The gates are layered and real:

- **Connector confirmation gate — WORKS.** `nomorals/connectors/_confirm.py` —
  `confirm_or_checkpoint()`: consequential actions need `confirmed=True` (owner
  approved the exact payload) or open a `HumanCheckpointPending` checkpoint;
  no silent success, no implied consent. Used by Instagram `publish_image`,
  Stripe money moves, Paystack charges.
- **Capability policy — WORKS.** `nomorals/core/policy.py` (`Capability`,
  `CapabilitySet`); `nomorals/tools/registry.py` — destructive capabilities
  (`social.dm`, `social.bulk`, `fs.delete`, `exec.*`, …) are singled out
  (L3156, L3457) and require tokens/approval. `SocialManager._check_capability`
  (L754): multi-platform publish needs a single-use operator token — explicitly
  so a prompt-injected agent cannot blast every account.
- **Draft approval — WORKS.** Every outward social step goes through
  `DraftQueue` pending-review → owner approve → post/schedule (§1b). Engagement
  replies likewise land at `pending_review` (`engagement.draft_reply`).
- **Owner vs stranger gating — WORKS.** `nomorals/partner/gating.py` —
  `classify_chat()`, `gate_decision()`, `gate_block()`, `effective_is_owner()`,
  `is_gated_surface()`; `nomorals/tools/whatsapp.py` header: SOCIAL_BULK is
  owner-only. `nomorals/social/chat/owner_system.py` — owner system surface.
- **Per-account rules — PARTIAL.** `Account` (`social/base.py` L127) carries
  `limits` (posts/day via `posts_per_day()`, max_chars from adapter) and
  `metadata`; `SocialManager.posts_today()` enforces daily counts. No
  per-account tone, no per-account approval mode (e.g. "Instagram auto-posts,
  Facebook needs approval"), no per-account posting calendar.
- **Tone config — PARTIAL.** `nomorals/social/tone.py` `PlatformProfile`s are
  per-*platform*, not per-business/per-account; no owner-editable brand-voice
  file for the shop (name, voice, prices, policies, banned claims).
- **What Devon may never do — PARTIAL (implicit, not a list).** The gates above
  forbid *unapproved* outward action, but there is no single "never-do" policy
  for a business operator: no rule against discounting, refunding, promising
  delivery dates, quoting prices, or DM-ing strangers — those are governed only
  by the generic confirmation gate when money moves, and by draft review when
  posting. `nomorals/commerce/limits.py` holds numeric caps (cart messages,
  dunning retries, etc.) — operational caps, not authority limits.
- **Audit — WORKS.** Publish outcomes carry `identity_id`/`identity_label`
  (task-scoped identity, audit R3-46); guardrail audit log; checkpoint ledger
  (`nomorals/connectors/checkpoints.py`).

**§7 verdict: WORKS as a generic safety spine; PARTIAL as business-operator
  controls.** Approval-before-posting and money gates are solid. Missing: a
  business authority policy (what Devon may decide alone vs must ask), per-account
  autonomy modes, and an owner-editable shop profile (voice/prices/policies).

---

## Cross-cutting: decoys & honest stubs found

- `nomorals/marketing/competitor.py` — full intel API, but default scrape is
  honestly empty; "best time" returns nothing without an injected scraper.
- `nomorals/media_edit/avatar.py` — avatar backends are labelled honest stubs,
  not implemented.
- `nomorals/commerce/storefront.py:generate_cover()` — brief-only without an
  image generator; honest, but a caller assuming an image gets `None`.
- `nomorals/social/base.py` `metrics()`/`read_engagement()` defaults — return
  `{}`/`[]`; a platform that never overrides them silently yields "no data",
  though the engagement poll does name the platform unavailable.
- `nomorals/connectors/instagram.py` — real connector, but looks like Instagram
  support for Devon; it is **not** wired to `SocialManager`, so Devon cannot
  post to Instagram through the social spine today.
- `nomorals/commerce/medusa.py` stock commands — binary in/out of stock only
  (quantity forced to 100/0); counted stock is not modelled.

## Key entry points (for the build)

- Chat commands: `nomorals/social/chat/control.py` (command table L261+, `/store`
  L805, `/imgedit` L654, `/leads`, `/competitor`, `/guardrails`, `/send`).
- Brain tools: `nomorals/tools/social.py`, `nomorals/tools/commerce.py`,
  `nomorals/tools/autonomy.py` (`__draft_post__`), `nomorals/tools/bgremove.py`,
  `nomorals/marketing/tools.py`, `nomorals/tools/media_gen.py`.
- Composition root: `nomorals/agents/context.py:604` (`wire_draft_poster`).
- Scheduler: `nomorals/scheduler/` + `nomorals/social/jobs.py` +
  `nomorals/marketing/jobs.py` + `nomorals/commerce/dunning.py:ensure_dunning_job`.
- Tests to extend: `tests/test_social.py` (46), `tests/test_social_drafts_failures.py`,
  `tests/test_commerce_sweep.py` (25), `tests/test_marketing_sweep.py` (60),
  `tests/test_media_edit*.py`, `tests/test_poster_pipeline.py`.
