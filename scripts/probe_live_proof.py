#!/usr/bin/env python3
"""Live-proof probe runner: dry-run by default, live only on --live.

Wave 20 campaign preparation.  ``nomorals/capability_ladder/live_proof.py``
validates probe *records* and caps capability claims; this script is the
other half -- the probes that produce those records -- built so that
preparing, reviewing, and testing it can never generate traffic:

* **Default is a dry-run plan.**  With no ``--live`` flag every
  subcommand prints exactly what it *would* check, where it runs, which
  environment variables it *would* read (names only -- values are not
  read, presence is not checked), and what claim tier a success would
  unlock.  It opens no socket and sends nothing.
* **``--live`` is the only gate to traffic.**  Credentials are read from
  the environment / deployment config only at that moment, used only in
  request headers, and never printed, logged, or stored.  Every string
  that reaches stdout/stderr passes through :func:`redact`.
* **Output is a secret-free probe record** built with
  ``make_probe_record``: evidence is SHA-256 hashed, never stored raw.
  A failed or partial check mints **no** record -- a probe that could
  not verify everything it claims says so and exits non-zero.
* **Counts, not people.**  The Telegram roster probe verifies bot-admin
  standing and MTProto ``channels.getParticipants`` *coverage count*
  only; member identities are counted and discarded, never printed or
  stored.

Probes: ``provider``, ``deployment``, ``surface`` (the three ladder
kinds), ``telegram-roster`` and ``whatsapp-selfchat`` (stronger surface
round-trips, recorded as ``surface`` records), ``sparks-exactly-once``,
``whatsapp-buttons`` and ``sparks-start-bot`` (wave-30: the sparks /
buttons live test Stephanie runs from her phone -- see
``git history``), and ``arena-living-day`` and ``whatsapp-poll-hd`` (wave-39: the
living-day claim exactly-once and the unverified-rows bridge
legs), ``arena-claim-payout`` and ``platform-implemented``
(wave-40: claim payout into the canonical economy exactly
once, and the Discord-bot/Telegram-payments rows promoted
partial -> implemented), ``arena-snapshot`` and
``platform-implemented-2`` (wave-41: world snapshot
persistence/replay/audit, and the next 19 Discord/Telegram
rows), and ``goldenswing-doctor`` (checklist
only -- GoldenSwing is a separate repo and its doctor runs on the RDP
next to MT5; this script refuses to fake it).

The sparks probes deliberately contain **no start-bot bypass**: a bot
cannot DM a member who never started it (Telegram rejects the send
server-side; see ``git history`` and the wave-30 doc). The
legitimate routes -- Start deep-link button, ephemeral in-group card,
write-access grants, owner bot-invite -- are what the probes verify.

See ``docs/LIVE_PROOF_CAMPAIGN.md`` for the ordered campaign: where each
step runs (Stephanie's phone, the Devon deployment, the RDP), the exact
command, expected output, claim tier unlocked, and failure remedy.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

# Allow `python scripts/probe_live_proof.py ...` from a bare checkout.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from nomorals.capability_ladder.live_proof import (  # noqa: E402
    FRESH_SECONDS,
    make_probe_record,
    validate_probe_record,
)

EXIT_OK = 0
EXIT_LIVE_FAILED = 2

# ---------------------------------------------------------------------------
# Redaction: nothing secret-shaped ever reaches output.
# ---------------------------------------------------------------------------

_SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_-]{8,}"),
    re.compile(r"ghp_[A-Za-z0-9]{10,}"),
    re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"AKIA[A-Z0-9]{16}"),
    re.compile(r"Bearer\s+[A-Za-z0-9._~+/-]{8,}=*"),
    re.compile(r"\b\d{6,}:[A-Za-z0-9_-]{30,}\b"),  # telegram bot token
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END "
               r"[A-Z ]*PRIVATE KEY-----", re.DOTALL),
)


def redact(text: Any, secret_values: Any = ()) -> str:
    """Scrub known secret values and secret-shaped patterns from text."""
    out = str(text)
    for value in secret_values or ():
        if value and len(str(value)) >= 4:
            out = out.replace(str(value), "<redacted>")
    for pattern in _SECRET_PATTERNS:
        out = pattern.sub("<redacted>", out)
    return out


class ProbeFailure(Exception):
    """A live check that did not verify.  Carries no secret material;
    messages are still passed through redact() before printing."""


# ---------------------------------------------------------------------------
# Probe catalogue: the plan is data, so dry-run, docs, and tests agree.
# ---------------------------------------------------------------------------

PROBES: dict[str, dict[str, Any]] = {
    "provider": {
        "kind": "provider",
        "where": "Devon deployment host (where the provider keys live) "
                 "-- not Stephanie's phone, not the RDP",
        "summary": "One minimal real model call to the configured "
                   "provider; verifies the provider answers this build's "
                   "credentials and model.",
        "steps": [
            "Read provider name/model/base-URL/key from env (live only).",
            "POST one tiny chat completion (max_tokens=1, content "
            "'ping') to {base_url}/chat/completions.",
            "Require HTTP 200 and a non-empty completion choice.",
            "Hash the response body as evidence; never print or store it.",
        ],
        "sends": "exactly one minimal completion request to the "
                 "configured provider endpoint",
        "env_required": ["LIVE_PROOF_PROVIDER_API_KEY"],
        "env_optional": ["LIVE_PROOF_PROVIDER_NAME (default: openai)",
                         "LIVE_PROOF_PROVIDER_MODEL (default: "
                         "OPENAI_MODEL or gpt-4o-mini)",
                         "LIVE_PROOF_PROVIDER_BASE_URL (default: "
                         "OPENAI_BASE_URL or https://api.openai.com/v1)"],
        "unlocks": "provider_verified (fresh 1h)",
        "remedy": "401/403: key wrong/expired in deployment env -- fix "
                  "there, never paste it into chat. 404: model/base-URL "
                  "mismatch. Timeout/5xx: provider-side; retry later, "
                  "do not widen the claim.",
    },
    "deployment": {
        "kind": "deployment",
        "where": "anywhere that can reach the deployment's version "
                 "endpoint; normally run on the deployment host itself",
        "summary": "GET the deployment's version/health endpoint and "
                   "require it to report the expected build version.",
        "steps": [
            "Read endpoint URL + environment label + expected version "
            "from env (live only).",
            "GET the version endpoint (bearer header only if configured).",
            "Require HTTP 200 and a JSON version/build/sha field; if an "
            "expected version is set it must match exactly.",
            "Hash the response body as evidence; never print or store it.",
        ],
        "sends": "one GET to the configured deployment version endpoint",
        "env_required": ["LIVE_PROOF_DEPLOYMENT_URL"],
        "env_optional": ["LIVE_PROOF_DEPLOYMENT_ENV (default: production)",
                         "LIVE_PROOF_EXPECTED_VERSION (exact match "
                         "required when set)",
                         "LIVE_PROOF_DEPLOYMENT_BEARER (only if the "
                         "endpoint needs auth)"],
        "unlocks": "with provider: deployment_verified (fresh 24h)",
        "remedy": "No version field: the endpoint is not a version "
                  "endpoint -- point at /version or add one; this probe "
                  "will not invent a version. Mismatch: deployment is "
                  "not running the expected build -- deploy, then re-run.",
    },
    "surface": {
        "kind": "surface",
        "where": "Devon deployment host (queries Devon's own "
                 "surface-status endpoint)",
        "summary": "Generic surface check: the deployment reports a named "
                   "surface (telegram/whatsapp/...) connected. Weaker "
                   "than the round-trip probes below; use those when "
                   "available.",
        "steps": [
            "Read surface name, account label, status URL from env "
            "(live only).",
            "GET the surface-status endpoint.",
            "Require HTTP 200 and JSON reporting that surface connected "
            "(connected/ok true).",
            "Hash the response body as evidence; never print or store it.",
        ],
        "sends": "one GET to the configured surface-status endpoint",
        "env_required": ["LIVE_PROOF_SURFACE_URL",
                         "LIVE_PROOF_SURFACE_NAME",
                         "LIVE_PROOF_SURFACE_ACCOUNT_LABEL"],
        "env_optional": ["LIVE_PROOF_SURFACE_BEARER (only if the "
                         "endpoint needs auth)"],
        "unlocks": "with provider+deployment: live_capability (fresh 6h)",
        "remedy": "connected=false: surface session is down in the "
                  "deployment -- re-authenticate that surface there. "
                  "Prefer telegram-roster / whatsapp-selfchat proof "
                  "over this status echo when you can get it.",
    },
    "telegram-roster": {
        "kind": "surface",
        "where": "Devon deployment host (bot token + MTProto session "
                 "live there); Stephanie only needs to know which "
                 "group is the test group",
        "summary": "Bot-admin standing + MTProto channels.getParticipants "
                   "coverage COUNT for one group. No member identities "
                   "are printed, stored, or returned -- count only.",
        "steps": [
            "Bot API getMe: confirm the bot token answers and note the "
            "bot's own id/username (public identity, not a secret).",
            "Bot API getChatMember(chat, bot_id): require status "
            "administrator or creator.",
            "Bot API getChatMemberCount(chat): the group's member total.",
            "MTProto channels.getParticipants (Telethon, deployment "
            "session): count participants page by page, discarding each "
            "identity immediately; coverage = counted / member total.",
            "Mint a surface record only if admin standing AND roster "
            "count both verified; partial proof mints nothing.",
        ],
        "sends": "three Bot API GETs + MTProto getParticipants pages for "
                 "the one configured group; sends no messages",
        "env_required": ["TELEGRAM_BOT_TOKEN",
                         "LIVE_PROOF_TELEGRAM_CHAT_ID",
                         "TELEGRAM_API_ID", "TELEGRAM_API_HASH",
                         "LIVE_PROOF_TELEGRAM_SESSION"],
        "env_optional": ["LIVE_PROOF_TELEGRAM_ACCOUNT_LABEL (default: "
                         "devon-public-bot)"],
        "unlocks": "surface proof for telegram (fresh 6h); with "
                   "provider+deployment: live_capability",
        "remedy": "Not admin: promote the bot in that group (Stephanie, "
                  "from her phone, one tap) or pick a group where Devon "
                  "already is admin. Telethon/session missing on the "
                  "deployment: install/configure there -- the probe "
                  "reports partial and mints no record rather than "
                  "claiming roster coverage it did not see. Coverage "
                  "<100% can be legitimate (hidden members); the count "
                  "is recorded as-is, never padded.",
    },
    "whatsapp-selfchat": {
        "kind": "surface",
        "where": "triggered from the Devon deployment; Stephanie watches "
                 "the round-trip land in WhatsApp self-chat on her phone",
        "summary": "/help round-trip in WhatsApp self-chat: Devon sends "
                   "/help to her own number and her reply must come back. "
                   "This is the exact surface that silently failed "
                   "before (wave 18), so it is proven by round-trip, "
                   "not by a status flag.",
        "steps": [
            "POST {command: '/help', target: 'self'} to the deployment's "
            "WhatsApp probe endpoint (bearer from env, live only).",
            "Deployment sends /help into self-chat via its WhatsApp "
            "route and waits for Devon's own /help reply.",
            "Require JSON ack: sent=true, replied=true, reply latency; "
            "reply body is hashed by the deployment, never returned raw.",
            "Stephanie corroborates on her phone: /help + reply visible "
            "in self-chat. Her observation is the human check; the "
            "record is minted from the deployment ack, not from a "
            "screenshot or attestation.",
        ],
        "sends": "one POST to the deployment probe endpoint, which sends "
                 "exactly one /help message into WhatsApp self-chat",
        "env_required": ["LIVE_PROOF_WHATSAPP_PROBE_URL"],
        "env_optional": ["LIVE_PROOF_WHATSAPP_BEARER (only if the "
                         "endpoint needs auth)",
                         "LIVE_PROOF_WHATSAPP_ACCOUNT_LABEL (default: "
                         "devon-whatsapp-self)"],
        "unlocks": "surface proof for whatsapp (fresh 6h); with "
                   "provider+deployment: live_capability",
        "remedy": "sent but no reply: the wave-18 failure class -- check "
                  "self-chat routing/parity dispatch in the deployment, "
                  "fix root cause, re-run. Endpoint 404: probe endpoint "
                  "not deployed yet -- that deployment work is the "
                  "remedy, not a manual workaround. Nothing arrives on "
                  "the phone: WhatsApp route/session down in deployment.",
    },
    "sparks-exactly-once": {
        "kind": "surface",
        "where": "triggered from the Devon deployment against ONE "
                 "designated test group; Stephanie watches that group "
                 "+ her DM on her phone",
        "summary": "Trigger the sparks probe for a probe event: the "
                   "deployment runs a first pass AND a fresh re-tick "
                   "leg over the test group plus its twin-surface "
                   "keys, counting the ephemeral leg too. The first "
                   "pass must send exactly one aggregate summary — or "
                   "zero when every ready member was reached "
                   "personally (wave-63 door semantics) — personal/"
                   "ephemeral cards at most once per person, zero "
                   "own-account bulk DM, no phone exposed, Start-bot "
                   "button present whenever cards queue pending; the "
                   "fresh re-tick must send nothing "
                   "(retick_new_sends=0 — the ledger evidence). "
                   "Re-POSTing the identical probe event is only an "
                   "endpoint cache replay and is labelled as such; "
                   "it proves nothing about the ledger. This is the "
                   "wave-29 live bug (same card x9 in a minute) "
                   "proven fixed by round-trip, not by a status flag.",
        "steps": [
            "POST {probe, probe_event_id} to the deployment sparks "
            "probe endpoint (bearer from env, live only). The "
            "deployment runs one economy/sparks pass for the test "
            "group under that probe event id and acks counts only.",
            "Require ack: triggered=true, aggregate_summaries=1 (or "
            "0 with every ready member reached personally), "
            "duplicates=0, own_account_bulk_dm=0, phone_exposed=false, "
            "ephemeral_cards_sent counted, retick_performed=true and "
            "retick_new_sends=0; if pending_queued>0 then "
            "start_bot_button=true.",
            "POST the identical probe_event_id again: this is an "
            "endpoint cache replay only, labelled "
            "evidence=endpoint_cache_replay_not_retick.",
            "Require ack: deduped=true, new_sends=0, and that "
            "evidence label. Any re-tick send, second summary, "
            "duplicate card, or bulk DM fails the probe and mints "
            "nothing.",
            "Stephanie corroborates on her phone: one summary in the "
            "group, at most one personal card, no raw phone anywhere.",
        ],
        "sends": "two POSTs to the deployment probe endpoint; the "
                 "first runs a sparks pass plus a fresh re-tick leg "
                 "over the test group and its twin keys (the re-tick "
                 "must send nothing), the second is a labelled "
                 "cache replay",
        "env_required": ["LIVE_PROOF_SPARKS_PROBE_URL"],
        "env_optional": ["LIVE_PROOF_SPARKS_BEARER (only if the "
                         "endpoint needs auth)",
                         "LIVE_PROOF_SPARKS_SURFACE (default: telegram)",
                         "LIVE_PROOF_SPARKS_ACCOUNT_LABEL (default: "
                         "devon-sparks-test)"],
        "unlocks": "surface proof for the sparks surface (fresh 6h); "
                   "the exactly-once sparks claim itself",
        "remedy": "Re-tick leg sent again: ledger not shared across "
                  "surfaces/processes -- check NM_NOTIFICATION_LEDGER_"
                  "PATH points every surface at one file (wave 29). "
                  "own_account_bulk_dm>0: allow_userbot_dm is on for "
                  "the test group or the fanout policy regressed. "
                  "phone_exposed=true: stop, redact path regressed -- "
                  "fix before any wider test. Endpoint 404: probe "
                  "endpoint not deployed yet; that deployment work is "
                  "the remedy, not a manual workaround.",
    },
    "whatsapp-buttons": {
        "kind": "surface",
        "where": "triggered from the Devon deployment; Stephanie taps "
                 "the button in WhatsApp (self-chat or the test "
                 "group) on her phone",
        "summary": "Send native WhatsApp interactive cards "
                   "(quick-reply AND list) to Stephanie and require "
                   "her tap on EACH kind to come back and dispatch "
                   "exactly once through the probe handler/registry "
                   "(dispatch_scope=probe_handler_registry; runtime "
                   "arena-menu dispatch is pre-empted by the probe "
                   "and is NOT proven by this). A "
                   "numbered-text fallback does NOT pass: it proves "
                   "the fallback, not buttons (wave-28 route cells "
                   "stay partial/unverified until this lands).",
        "steps": [
            "POST {probe, kinds:[quick_reply, list]} to the "
            "deployment buttons probe endpoint (bearer from env, "
            "live only). The deployment sends one bound interactive "
            "card (ix: token, member-scoped, single-use) and waits "
            "for the tap.",
            "Stephanie taps a button on EACH card on her phone.",
            "Require ack: sent=true, render='native' (route named: "
            "baileys / whatsmeow / cloud), tap_received=true, "
            "kinds_tapped covers both kinds, dispatched_once=true, "
            "duplicate_dispatches=0, runtime_dispatch_proven=false.",
            "A redelivered tap replaying as duplicate is fine and "
            "expected; a second dispatch is a failure.",
        ],
        "sends": "one POST to the deployment probe endpoint, which "
                 "sends one interactive card per kind to Stephanie",
        "env_required": ["LIVE_PROOF_BUTTONS_PROBE_URL"],
        "env_optional": ["LIVE_PROOF_BUTTONS_BEARER (only if the "
                         "endpoint needs auth)",
                         "LIVE_PROOF_BUTTONS_ACCOUNT_LABEL (default: "
                         "devon-whatsapp-buttons)"],
        "unlocks": "surface proof for whatsapp (fresh 6h); promotes "
                   "each tapped kind x route cell from partial/"
                   "unverified on evidence only (registry dispatch "
                   "scope, not runtime menu function)",
        "remedy": "render='numbered': the route degraded -- the ack "
                  "must name why (unacked-interactive learning, "
                  "bridge verb missing); fix that, do not claim "
                  "buttons. Card arrives as plain text / no tap "
                  "returns: bridge interactive verb or tap parsing "
                  "gap on that route. Tap dispatches twice: binding/"
                  "dedupe regression -- stop and fix before menus "
                  "rely on it. Endpoint 404: probe endpoint not "
                  "deployed yet.",
    },
    "sparks-start-bot": {
        "kind": "surface",
        "where": "Stephanie's phone (she taps the Start bot button / "
                 "deep link) + the Devon deployment (it acks what "
                 "the /start delivered)",
        "summary": "The honest start-bot route, proven end to end: a "
                   "queued sparks card delivers exactly once when "
                   "the member starts the bot via the deep link, and "
                   "a second /start delivers nothing new. There is "
                   "NO bypass probe: a bot cannot DM a member who "
                   "never started it -- Telegram rejects that send "
                   "server-side (403 'bot can't initiate conversation "
                   "with a user' / 400 chat not found), access hashes "
                   "from getParticipants are addressing proof, not "
                   "initiation permission, and this script will not "
                   "attempt an unsolicited DM to test circumvention. "
                   "Legitimate routes: Start deep-link button, "
                   "ephemeral in-group card (admin bot, Bot API "
                   "10.2+), write-access grants (attachment menu / "
                   "Web App), owner bot-invite (Bot API 10.5), or "
                   "the member claiming in-group.",
        "steps": [
            "Precondition: at least one personal sparks card is "
            "queued pending for Stephanie (sparks-exactly-once with "
            "pending_queued>0, or a real pass).",
            "POST {probe, phase:'await_start'} to the deployment "
            "probe endpoint; it waits for Stephanie's bot-DM /start "
            "(payload sparks / sparks_<token>) after she taps the "
            "Start bot button in the group.",
            "Require ack: start_received=true, deep_link_valid=true, "
            "pending_delivered>=1, menu_dispatched=true, "
            "bypass_attempted=false (a deployment claiming it DM'd "
            "a non-starter fails this probe loudly).",
            "POST {probe, phase:'await_start_again'}; Stephanie "
            "sends /start sparks once more.",
            "Require ack: pending_delivered=0 -- the queued card "
            "delivered exactly once, never twice.",
        ],
        "sends": "two POSTs to the deployment probe endpoint; the "
                 "only Telegram messages are Stephanie's own /start "
                 "and Devon's replies to her",
        "env_required": ["LIVE_PROOF_START_BOT_PROBE_URL"],
        "env_optional": ["LIVE_PROOF_START_BOT_BEARER (only if the "
                         "endpoint needs auth)",
                         "LIVE_PROOF_START_BOT_ACCOUNT_LABEL "
                         "(default: devon-public-bot)"],
        "unlocks": "surface proof for telegram (fresh 6h); the "
                   "pending-on-start delivery claim",
        "remedy": "pending_delivered=0 on first /start: identity "
                  "match failed (dm_id/token) or nothing was queued "
                  "-- queue a card first; an unlinked identity must "
                  "stay queued, never leak to a stranger. Delivered "
                  "twice: ledger claim-before-deliver regressed. "
                  "No Start button in group: public_bot_username / "
                  "NM_PUBLIC_BOT_USERNAME unset. Do NOT remedy any "
                  "of this by DM-ing non-starters from a userbot or "
                  "MTProto session -- that is the wave-29 bug, not "
                  "a route.",
    },
    "arena-living-day": {
        "kind": "surface",
        "where": "triggered from the Devon deployment against ONE "
                 "designated test group; Stephanie watches that "
                 "group on her phone (WhatsApp or Telegram)",
        "summary": "The wave-39 living day, proven in a real "
                   "group: /arena_today renders today's composed "
                   "packet, /arena_claim pays the capped reward "
                   "spec exactly once (second claim replays, "
                   "coins unchanged), /arena_journey and "
                   "/arena_poster answer. A packet that only "
                   "exists in unit tests is not a living world.",
        "steps": [
            "POST {probe, phase:'today'} to the deployment arena "
            "probe endpoint; it runs /arena_today in the test "
            "group and acks flags only (rendered, design_ok, "
            "claim_coins, fingerprint prefix).",
            "POST {probe, phase:'claim'} twice for Stephanie's "
            "member id: first ack claimed=true replayed=false, "
            "second claimed=true replayed=true with identical "
            "coins -- exactly-once across redelivery.",
            "POST {probe, phase:'journey_poster'}: journey "
            "all_legs_shortest=true, poster contrast_ok=true.",
            "Stephanie corroborates on her phone: today packet, "
            "one claim, journey and poster visible in the group; "
            "buttons or numbered fallback both acceptable here "
            "(buttons have their own probe).",
        ],
        "sends": "four POSTs to the deployment probe endpoint, "
                 "which sends the arena replies into the one "
                 "test group",
        "env_required": ["LIVE_PROOF_ARENA_PROBE_URL"],
        "env_optional": ["LIVE_PROOF_ARENA_BEARER (only if the "
                         "endpoint needs auth)",
                         "LIVE_PROOF_ARENA_SURFACE (default: "
                         "whatsapp)",
                         "LIVE_PROOF_ARENA_ACCOUNT_LABEL "
                         "(default: devon-arena-test)"],
        "unlocks": "surface proof for the arena surface (fresh "
                   "6h); the living-day + claim exactly-once "
                   "claim itself",
        "remedy": "Second claim paid again: claim ledger not "
                  "shared/persistent across surfaces -- check "
                  "the arena data_dir claim_ledger.json is one "
                  "file every surface reads. design_ok=false or "
                  "contrast_ok=false: the design department is "
                  "right and the packet is wrong -- fix the "
                  "packet, never waive the audit. No reply in "
                  "group: arena routing/parity dispatch gap on "
                  "that surface (wave-18 class). Endpoint 404: "
                  "probe endpoint not deployed yet.",
    },
    "whatsapp-poll-hd": {
        "kind": "surface",
        "where": "triggered from the Devon deployment; Stephanie "
                 "votes in the poll and views the media in "
                 "WhatsApp on her phone",
        "summary": "Wave-39 unverified rows on the real bridge: "
                   "a multi-select poll (exact selectable_count=2 "
                   "of 4) whose two-option vote tallies, an HD "
                   "photo whose recipient-side resolution is "
                   "reported back, and a sticker reaction whose "
                   "bridge shape is accepted or refused by name. "
                   "Each leg is acked separately; a leg the "
                   "bridge refuses stays partial and fails this "
                   "probe loudly instead of passing silently.",
        "steps": [
            "POST {probe, phase:'poll'}: deployment sends the "
            "4-option selectable_count=2 poll to the test chat; "
            "Stephanie selects two options.",
            "Require ack: poll_sent=true, "
            "selectable_count=2, vote_tallied=true, "
            "selected_count=2.",
            "POST {probe, phase:'hd'}: deployment sends one HD "
            "photo (quality=hd, original_quality flags on the "
            "bridge cmd); ack must report bridge_accepted=true "
            "and recipient_long_edge >= 2048, or the leg fails "
            "by name (re-encoded media is not HD).",
            "POST {probe, phase:'sticker_reaction'}: deployment "
            "reacts to the poll message with a sticker; ack "
            "shape_accepted=true, or shape_refused named -- a "
            "refusal keeps wa.sticker_reactions partial and "
            "fails this probe, it is never papered over.",
        ],
        "sends": "three POSTs to the deployment probe endpoint, "
                 "which sends one poll, one HD photo and one "
                 "sticker reaction into the test chat",
        "env_required": ["LIVE_PROOF_WA_POLL_HD_PROBE_URL"],
        "env_optional": ["LIVE_PROOF_WA_POLL_HD_BEARER (only if "
                         "the endpoint needs auth)",
                         "LIVE_PROOF_WA_POLL_HD_ACCOUNT_LABEL "
                         "(default: devon-whatsapp-poll-hd)"],
        "unlocks": "surface proof for whatsapp (fresh 6h); "
                   "evidence to promote wa.poll_multiselect / "
                   "wa.hd_media / wa.sticker_reactions legs that "
                   "actually passed",
        "remedy": "Poll arrives single-select: bridge dropped "
                  "selectable_count -- check the send_poll cmd "
                  "carries both selectable and selectable_count. "
                  "HD arrives downscaled: bridge re-encodes; "
                  "the honest label stays standard/document "
                  "until a bridge honours the flags. Sticker "
                  "reaction refused: shape_unverified did its "
                  "job -- probe the real bridge payload shape "
                  "and update the department, do not fake an "
                  "emoji reaction and call it a sticker.",
    },
    "arena-claim-payout": {
        "kind": "surface",
        "where": "triggered from the Devon deployment against ONE "
                 "designated test group; Stephanie watches that "
                 "group and her wallet balance on her phone",
        "summary": "Wave-40 claim payout binding: /arena_claim "
                   "pays the capped living-day coins into the "
                   "canonical GroupEconomy wallet exactly once "
                   "(balance delta == coins, payout_status=paid, "
                   "op arena:claim:<key>), and a redelivered "
                   "claim replays with balance delta 0. A spec "
                   "that never reaches the wallet, or reaches "
                   "it twice, fails by name.",
        "steps": [
            "POST {probe, phase:'balance_before'}: ack "
            "balance_before (integer) for Stephanie's member id.",
            "POST {probe, phase:'claim'}: ack claimed=true, "
            "payout_status='paid', coins, balance_after; require "
            "balance_after - balance_before == coins.",
            "POST {probe, phase:'claim'} again: ack "
            "replayed=true, payout_status='paid', balance_after "
            "unchanged -- exactly-once across redelivery and "
            "across the claim/economy ledger pair.",
            "Stephanie corroborates: one claim reply naming the "
            "paid balance, /arena_wallet agrees on her phone.",
        ],
        "sends": "three POSTs to the deployment probe endpoint, "
                 "which sends the claim replies into the one "
                 "test group",
        "env_required": ["LIVE_PROOF_ARENA_PROBE_URL"],
        "env_optional": ["LIVE_PROOF_ARENA_BEARER (only if the "
                         "endpoint needs auth)",
                         "LIVE_PROOF_ARENA_SURFACE (default: "
                         "whatsapp)",
                         "LIVE_PROOF_ARENA_ACCOUNT_LABEL "
                         "(default: devon-arena-test)"],
        "unlocks": "surface proof for the arena surface (fresh "
                   "6h); the claim-payout exactly-once claim",
        "remedy": "Balance delta 0 with payout_status=pending: "
                  "earn cap or unbound economy -- check group "
                  "earn limits and that claim_and_pay (not the "
                  "wave-39 spec-only claim) is wired. Delta "
                  "2x coins: op-id dedupe broken -- check "
                  "payout_op_id is arena:claim:<key> on both "
                  "attempts and one claim_ledger.json is shared. "
                  "Paid but wallet disagrees: two economies -- "
                  "the arena must pay its own GroupEconomy.",
    },
    "platform-implemented": {
        "kind": "surface",
        "where": "Devon deployment with the provisioned Discord "
                 "bot account in ONE designated test guild and "
                 "the Telegram bot in ONE test chat; Stephanie "
                 "watches both on her phone",
        "summary": "Wave-40 partial -> implemented rows, leg by "
                   "leg: Discord bot slash+component round-trip, "
                   "pin/webhook/automod/audit/role/event/forum "
                   "lifecycle acks, and Telegram Stars "
                   "subscription invoice + fiat provider-token "
                   "invoice with shipping handshake. Each leg "
                   "acks separately; a refused leg keeps its row "
                   "honest and fails this probe by name.",
        "steps": [
            "POST {probe, phase:'discord'}: deployment syncs "
            "one slash command, sends one component message, "
            "pins/unpins, creates+deletes a webhook and an "
            "automod rule, reads audit log, creates+deletes a "
            "role and a scheduled event, posts to a forum "
            "channel; ack flags per leg, all true required.",
            "POST {probe, phase:'telegram_payments'}: "
            "deployment sends one Stars subscription invoice "
            "(subscription_period=2592000) and one fiat "
            "invoice link; ack stars_invoice=true, "
            "fiat_link=true, shipping_answered=true.",
            "Stephanie corroborates: slash command answers in "
            "the guild, component tap returns, invoices render "
            "in the test chat (no payment required to prove "
            "the send legs; a paid leg is its own ack).",
        ],
        "sends": "two POSTs to the deployment probe endpoint, "
                 "which drives the Discord bot route and the "
                 "Telegram bot in the designated test spaces",
        "env_required": ["LIVE_PROOF_PLATFORM_PROBE_URL"],
        "env_optional": ["LIVE_PROOF_PLATFORM_BEARER (only if "
                         "the endpoint needs auth)",
                         "LIVE_PROOF_PLATFORM_ACCOUNT_LABEL "
                         "(default: devon-platform-test)"],
        "unlocks": "surface proof (fresh 6h); live evidence for "
                   "the 14 wave-40 implemented rows",
        "remedy": "Discord leg refused: bot account/permissions "
                  "in the test guild -- the row stays "
                  "code-complete, live-owed, never faked. "
                  "Stars invoice refused: monetization not "
                  "enabled for the bot. Fiat refused: provider "
                  "token/currency config. Shipping unanswered: "
                  "shipping_query not in allowed_updates.",
    },
    "arena-snapshot": {
        "kind": "surface",
        "where": "triggered from the Devon deployment against ONE "
                 "designated test group; Stephanie watches that "
                 "group on her phone",
        "summary": "Wave-41 world snapshot persistence: festival, "
                   "chronicle, living-day and poster packets are "
                   "recorded first-write-wins, replay with the "
                   "same hash after restart, and audit verifies "
                   "stored bodies against regeneration. Drift or "
                   "tamper must be named, never silently "
                   "overwritten -- a rewritten history fails.",
        "steps": [
            "POST {probe, phase:'snapshot'}: ack recorded/replayed "
            "status per kind (festival, chronicle, living_day, "
            "poster) plus a hash per kind; all four required.",
            "POST {probe, phase:'snapshot'} again (after a "
            "deployment restart if possible): ack replayed for "
            "every kind with hashes identical to phase one.",
            "POST {probe, phase:'audit'}: ack audit_ok=true, "
            "verified>=4, drifted=0, tampered=0.",
            "Stephanie corroborates: /arena_today, festival, "
            "chronicle and poster render in the test group and "
            "match what the snapshot recorded.",
        ],
        "sends": "three POSTs to the deployment probe endpoint, "
                 "which renders the four world packets into the "
                 "one test group",
        "env_required": ["LIVE_PROOF_ARENA_PROBE_URL"],
        "env_optional": ["LIVE_PROOF_ARENA_BEARER (only if the "
                         "endpoint needs auth)",
                         "LIVE_PROOF_ARENA_SURFACE (default: "
                         "whatsapp)",
                         "LIVE_PROOF_ARENA_ACCOUNT_LABEL "
                         "(default: devon-arena-test)"],
        "unlocks": "surface proof for the arena surface (fresh "
                   "6h); the world-snapshot persistence claim",
        "remedy": "Status unbound: arena data_dir not wired on "
                  "the deployment. Hash changed on replay: "
                  "generator drift or two snapshot files -- "
                  "original must stay history, drift named. "
                  "Audit tampered: stored body edited; restore "
                  "from backup, never reset history to pass.",
    },
    "platform-implemented-2": {
        "kind": "surface",
        "where": "Devon deployment with the provisioned Discord "
                 "bot account in ONE designated test guild and "
                 "the Telegram bot in ONE test chat; Stephanie "
                 "watches both on her phone",
        "summary": "Wave-41 partial -> implemented rows, leg by "
                   "leg: Discord emoji/sticker, onboarding/"
                   "welcome, discovery, boosts read, history/"
                   "search, markdown/spoiler/silent, forward, "
                   "presence, member welcome; Telegram checklist "
                   "(business), gifts, boosts read, business "
                   "connection, paid media, games, effects, "
                   "protected content, link preview, deep links. "
                   "Spend legs (gift, paid media) ack only with "
                   "owner approval on the deployment. Each leg "
                   "acks separately; a refused leg keeps its row "
                   "honest and fails this probe by name.",
        "steps": [
            "POST {probe, phase:'discord'}: deployment runs the "
            "nine Discord lifecycles in the test guild; ack "
            "flags per leg, all true required.",
            "POST {probe, phase:'telegram'}: deployment runs the "
            "ten Telegram lifecycles in the test chat (spend "
            "legs only if owner-approved there); ack flags per "
            "leg, all true required.",
            "Stephanie corroborates: sticker/silent/forward/"
            "welcome render in the guild; checklist/game/effect/"
            "protected/preview render in the test chat; deep "
            "link opens the bot with its payload.",
        ],
        "sends": "two POSTs to the deployment probe endpoint, "
                 "which drives the Discord bot route and the "
                 "Telegram bot in the designated test spaces",
        "env_required": ["LIVE_PROOF_PLATFORM_PROBE_URL"],
        "env_optional": ["LIVE_PROOF_PLATFORM_BEARER (only if "
                         "the endpoint needs auth)",
                         "LIVE_PROOF_PLATFORM_ACCOUNT_LABEL "
                         "(default: devon-platform-test)"],
        "unlocks": "surface proof (fresh 6h); live evidence for "
                   "the 19 wave-41 implemented rows",
        "remedy": "Discord leg refused: bot account/permissions "
                  "in the test guild -- the row stays "
                  "code-complete, live-owed, never faked. "
                  "Checklist refused: no connected business "
                  "account. Gift/paid-media refused: owner "
                  "approval or monetization not enabled -- "
                  "that refusal is the gate working, ack it "
                  "only when a real approved send lands.",
    },
    "arena-history": {
        "kind": "surface",
        "where": "triggered from the Devon deployment against ONE "
                 "designated test group; Stephanie watches that "
                 "group on her phone",
        "summary": "Wave-42 world history: chronicle page carries "
                   "the snapshot index with drift named inline; "
                   "export bundle re-verifies every record hash; "
                   "import into a scratch store replays identical "
                   "records and refuses tampered bundles by name.",
        "steps": [
            "POST {probe, phase:'history'}: ack total>=4, "
            "drift_count integer, history_rendered=true.",
            "POST {probe, phase:'bundle'}: ack bundle_records>=4, "
            "bundle_hash present, import_replayed==bundle_records "
            "on re-import, tamper_refused=true.",
            "Stephanie corroborates: chronicle in the test group "
            "shows the world-history page under the entries.",
        ],
        "sends": "two POSTs to the deployment probe endpoint, "
                 "which renders chronicle+history into the one "
                 "test group",
        "env_required": ["LIVE_PROOF_ARENA_PROBE_URL"],
        "env_optional": ["LIVE_PROOF_ARENA_BEARER (only if the "
                         "endpoint needs auth)",
                         "LIVE_PROOF_ARENA_SURFACE (default: "
                         "whatsapp)",
                         "LIVE_PROOF_ARENA_ACCOUNT_LABEL "
                         "(default: devon-arena-test)"],
        "unlocks": "surface proof for the arena surface (fresh "
                   "6h); the world-history/bundle claim",
        "remedy": "History empty: snapshots unbound on the "
                  "deployment (data_dir). Bundle hash mismatch: "
                  "export travelled corrupted -- re-export, never "
                  "hand-edit history to pass. Tamper not refused: "
                  "import leg broken, history is not portable "
                  "until it refuses.",
    },
    "platform-implemented-3": {
        "kind": "surface",
        "where": "Devon deployment with the provisioned Discord "
                 "bot account in ONE test guild, the Telegram bot "
                 "in ONE test chat, and WhatsApp bridges on ONE "
                 "test account; Stephanie watches on her phone",
        "summary": "Wave-42 partial -> implemented rows, leg by "
                   "leg: Discord super reactions, soundboard, "
                   "activities, stage/voice, avatar decorations "
                   "read, voice transcription; Telegram suggested "
                   "posts, premium gift, profile, login widget, "
                   "proxy links, translation; WhatsApp poll "
                   "multi-select, voice speed, HD media, sticker "
                   "reactions. Spend leg (premium gift) acks only "
                   "with owner approval. A refused leg keeps its "
                   "row honest and fails this probe by name.",
        "steps": [
            "POST {probe, phase:'discord'}: six Discord "
            "lifecycles in the test guild; ack flags per leg, "
            "all true required.",
            "POST {probe, phase:'telegram'}: six Telegram "
            "lifecycles in the test chat; ack flags per leg, "
            "all true required.",
            "POST {probe, phase:'whatsapp'}: four WhatsApp "
            "lifecycles on the test account; ack flags per leg, "
            "all true required.",
            "Stephanie corroborates renders on her phone in all "
            "three spaces.",
        ],
        "sends": "three POSTs to the deployment probe endpoint, "
                 "which drives the three routes in the designated "
                 "test spaces",
        "env_required": ["LIVE_PROOF_PLATFORM_PROBE_URL"],
        "env_optional": ["LIVE_PROOF_PLATFORM_BEARER (only if "
                         "the endpoint needs auth)",
                         "LIVE_PROOF_PLATFORM_ACCOUNT_LABEL "
                         "(default: devon-platform-test)"],
        "unlocks": "surface proof (fresh 6h); live evidence for "
                   "the 16 wave-42 implemented rows",
        "remedy": "A leg refused keeps its row code-complete, "
                  "live-owed, never faked. Premium gift refused: "
                  "owner approval/Stars -- ack only a real "
                  "approved send. WhatsApp leg refused: bridge "
                  "verb absent on that engine -- name the engine.",
    },
    "arena-almanac": {
        "kind": "surface",
        "where": "triggered from the Devon deployment against ONE "
                 "designated test group; Stephanie watches that "
                 "group on her phone",
        "summary": "Wave-43 world almanac: coverage/streaks/gaps "
                   "named over remembered days, search hits, "
                   "on-this-day anniversaries, snapshot diff "
                   "(identical pair empty, changed pair named).",
        "steps": [
            "POST {probe, phase:'almanac'}: ack recorded_days>=1, "
            "longest_streak integer, gap_count integer, "
            "almanac_rendered=true.",
            "POST {probe, phase:'query'}: ack search_hits>=1, "
            "anniversaries integer, diff_identical=true, "
            "diff_changed_fields>=1.",
            "Stephanie corroborates: arena_chronicle almanac in "
            "the test group shows coverage + streaks.",
        ],
        "sends": "two POSTs to the deployment probe endpoint, "
                 "which renders the almanac into the one test group",
        "env_required": ["LIVE_PROOF_ARENA_PROBE_URL"],
        "env_optional": ["LIVE_PROOF_ARENA_BEARER (only if the "
                         "endpoint needs auth)",
                         "LIVE_PROOF_ARENA_SURFACE (default: "
                         "whatsapp)",
                         "LIVE_PROOF_ARENA_ACCOUNT_LABEL "
                         "(default: devon-arena-test)"],
        "unlocks": "surface proof for the arena surface (fresh "
                   "6h); the world-almanac claim",
        "remedy": "No recorded days: snapshots unbound on the "
                  "deployment (data_dir). Search empty: history "
                  "present but query leg broken -- name it, never "
                  "seed fake history to pass. Diff wrong: packet "
                  "comparison leg broken.",
    },
    "platform-implemented-4": {
        "kind": "surface",
        "where": "Devon deployment with the Telegram bot in ONE "
                 "test chat and WhatsApp bridges + Cloud route on "
                 "ONE test account; Stephanie watches on her phone",
        "summary": "Wave-43 partial -> implemented rows, leg by "
                   "leg: WhatsApp list, buttons, quick replies, "
                   "away/greeting, cart/orders, flows, broadcast "
                   "fan-out, live location, group events, "
                   "block/report; Telegram collectible gifts, "
                   "view-once TTL, voice transcription, giveaways, "
                   "affiliate, AI editor. Spend leg (gift) acks "
                   "only with owner approval. A refused leg keeps "
                   "its row honest and fails this probe by name.",
        "steps": [
            "POST {probe, phase:'whatsapp'}: ten WhatsApp "
            "lifecycles on the test account; ack flags per leg, "
            "all true required.",
            "POST {probe, phase:'telegram'}: six Telegram "
            "lifecycles in the test chat; ack flags per leg, "
            "all true required.",
            "Stephanie corroborates renders on her phone in both "
            "spaces.",
        ],
        "sends": "two POSTs to the deployment probe endpoint, "
                 "which drives the two routes in the designated "
                 "test spaces",
        "env_required": ["LIVE_PROOF_PLATFORM_PROBE_URL"],
        "env_optional": ["LIVE_PROOF_PLATFORM_BEARER (only if "
                         "the endpoint needs auth)",
                         "LIVE_PROOF_PLATFORM_ACCOUNT_LABEL "
                         "(default: devon-platform-test)"],
        "unlocks": "surface proof (fresh 6h); live evidence for "
                   "the 16 wave-43 implemented rows",
        "remedy": "A leg refused keeps its row code-complete, "
                  "live-owed, never faked. Gift refused: owner "
                  "approval/Stars -- ack only a real approved "
                  "send. Flow refused: Cloud provisioning. "
                  "WhatsApp leg refused: bridge verb absent on "
                  "that engine -- name the engine.",
    },
    "goldenswing-doctor": {
        "kind": None,
        "where": "the RDP, inside the GoldenSwing repo next to MT5 -- "
                 "NOT this repo, NOT Stephanie's phone",
        "summary": "Checklist only. GoldenSwing is a separate repo "
                   "(Oluwacutyp/goldenswing); its doctor "
                   "(run_mt5.py --doctor) proves MT5 attach/chart "
                   "health there. This script will not run, emulate, or "
                   "record it -- a nomorals probe record for GoldenSwing "
                   "would be a false claim.",
        "steps": [
            "On the RDP, in the goldenswing checkout: pull main.",
            "Run: python run_mt5.py --doctor",
            "Expected: doctor verdict green (terminal reachable, "
            "attach-first connect, symbol resolves, chart/journal ok) "
            "-- exact lines per that repo's docs.",
            "Report the doctor verdict + commit SHA back; that is "
            "GoldenSwing's own proof, kept in its own repo/history.",
        ],
        "sends": "nothing, ever, from this script -- even with --live",
        "env_required": [],
        "env_optional": [],
        "unlocks": "no ladder tier (separate system); unlocks the "
                   "GoldenSwing live-MT5 gate in its own repo",
        "remedy": "Doctor red: fix in goldenswing (root cause, push "
                  "main), pull on RDP, re-run. MT5 wedged: restart "
                  "terminal on RDP, then doctor again.",
    },
}


def plan_text(name: str) -> str:
    """The dry-run plan: exactly what --live would do.  Reads no env."""
    probe = PROBES[name]
    lines = [
        f"DRY-RUN plan: {name} (nothing sent, no credentials read)",
        f"  where it runs : {probe['where']}",
        f"  what it proves: {probe['summary']}",
        "  steps --live would take:",
    ]
    lines += [f"    {i}. {step}" for i, step in enumerate(probe["steps"], 1)]
    lines.append(f"  traffic       : {probe['sends']}")
    required = ", ".join(probe["env_required"]) or "(none)"
    lines.append(f"  env required  : {required}  [names only; values "
                 "are read only under --live]")
    for optional in probe["env_optional"]:
        lines.append(f"  env optional  : {optional}")
    lines.append(f"  unlocks       : {probe['unlocks']}")
    lines.append(f"  if it fails   : {probe['remedy']}")
    if name == "goldenswing-doctor":
        lines.append("  note          : checklist only; --live is "
                     "refused for this probe by design.")
    else:
        lines.append(f"  to run live   : python scripts/"
                     f"probe_live_proof.py {name} --live "
                     "[--out records.json]")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Live transport (stdlib only).  Injectable for tests; the default is the
# only code path that can touch a network, and it is reached only under
# --live.
# ---------------------------------------------------------------------------

Transport = Callable[[str, str, Mapping[str, str], Optional[bytes]],
                     tuple[int, bytes]]


def _urllib_transport(method: str, url: str, headers: Mapping[str, str],
                      body: Optional[bytes]) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, method=method,
                                     headers=dict(headers))
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:  # status is data, not a crash
        return exc.code, exc.read()


def _require_env(env: Mapping[str, str], names: list[str]) -> dict[str, str]:
    missing = [n for n in names if not env.get(n)]
    if missing:
        raise ProbeFailure(
            "missing required env (names only): " + ", ".join(missing)
            + " -- set them in the deployment environment, never in chat")
    return {n: env[n] for n in names}


def _json_body(raw: bytes, what: str) -> dict[str, Any]:
    try:
        parsed = json.loads(raw.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError):
        raise ProbeFailure(f"{what}: response was not JSON")
    if not isinstance(parsed, dict):
        raise ProbeFailure(f"{what}: response JSON was not an object")
    return parsed


def _timed(transport: Transport, method: str, url: str,
           headers: Mapping[str, str],
           body: Optional[bytes]) -> tuple[int, bytes, float]:
    started = time.monotonic()
    status, raw = transport(method, url, headers, body)
    return status, raw, round((time.monotonic() - started) * 1000, 1)


# ---------------------------------------------------------------------------
# Live probes.  Each returns (record, verdict_line).  Each raises
# ProbeFailure -- minting nothing -- unless everything it claims verified.
# ---------------------------------------------------------------------------

def _live_provider(env: Mapping[str, str],
                   transport: Transport) -> tuple[dict, str]:
    _require_env(env, ["LIVE_PROOF_PROVIDER_API_KEY"])
    provider = env.get("LIVE_PROOF_PROVIDER_NAME") or "openai"
    model = (env.get("LIVE_PROOF_PROVIDER_MODEL")
             or env.get("OPENAI_MODEL") or "gpt-4o-mini")
    base = (env.get("LIVE_PROOF_PROVIDER_BASE_URL")
            or env.get("OPENAI_BASE_URL")
            or "https://api.openai.com/v1").rstrip("/")
    payload = json.dumps({
        "model": model, "max_tokens": 1,
        "messages": [{"role": "user", "content": "ping"}],
    }).encode()
    status, raw, latency = _timed(
        transport, "POST", f"{base}/chat/completions",
        {"Authorization": f"Bearer {env['LIVE_PROOF_PROVIDER_API_KEY']}",
         "Content-Type": "application/json"}, payload)
    if status != 200:
        raise ProbeFailure(f"provider answered HTTP {status} "
                           f"(body withheld); see remedy in plan")
    body = _json_body(raw, "provider")
    choices = body.get("choices") or []
    if not choices:
        raise ProbeFailure("provider HTTP 200 but no completion choice "
                           "-- not proof the model answered")
    record = make_probe_record("provider", evidence=raw,
                               latency_ms=latency,
                               provider=provider, model=model)
    return record, (f"provider {provider}/{model} answered in "
                    f"{latency}ms")


def _live_deployment(env: Mapping[str, str],
                     transport: Transport) -> tuple[dict, str]:
    _require_env(env, ["LIVE_PROOF_DEPLOYMENT_URL"])
    headers = {"Accept": "application/json"}
    if env.get("LIVE_PROOF_DEPLOYMENT_BEARER"):
        headers["Authorization"] = (
            f"Bearer {env['LIVE_PROOF_DEPLOYMENT_BEARER']}")
    status, raw, latency = _timed(
        transport, "GET", env["LIVE_PROOF_DEPLOYMENT_URL"], headers, None)
    if status != 200:
        raise ProbeFailure(f"deployment version endpoint answered "
                           f"HTTP {status} (body withheld)")
    body = _json_body(raw, "deployment")
    version = next((str(body[k]) for k in
                    ("version", "build", "sha", "commit") if body.get(k)),
                   None)
    if not version:
        raise ProbeFailure("deployment endpoint reported no "
                           "version/build/sha field -- refusing to "
                           "invent one")
    expected = env.get("LIVE_PROOF_EXPECTED_VERSION")
    if expected and version != expected:
        raise ProbeFailure(f"deployment runs version {version}, "
                           f"expected {expected} -- deploy first, "
                           "then re-run")
    environment = env.get("LIVE_PROOF_DEPLOYMENT_ENV") or "production"
    record = make_probe_record("deployment", evidence=raw,
                               latency_ms=latency,
                               environment=environment, version=version)
    return record, (f"deployment {environment} reports version "
                    f"{version} ({latency}ms)")


def _live_surface(env: Mapping[str, str],
                  transport: Transport) -> tuple[dict, str]:
    _require_env(env, ["LIVE_PROOF_SURFACE_URL", "LIVE_PROOF_SURFACE_NAME",
                       "LIVE_PROOF_SURFACE_ACCOUNT_LABEL"])
    headers = {"Accept": "application/json"}
    if env.get("LIVE_PROOF_SURFACE_BEARER"):
        headers["Authorization"] = f"Bearer {env['LIVE_PROOF_SURFACE_BEARER']}"
    status, raw, latency = _timed(
        transport, "GET", env["LIVE_PROOF_SURFACE_URL"], headers, None)
    if status != 200:
        raise ProbeFailure(f"surface-status endpoint answered "
                           f"HTTP {status} (body withheld)")
    body = _json_body(raw, "surface")
    surface = env["LIVE_PROOF_SURFACE_NAME"]
    reported = str(body.get("surface") or surface)
    connected = body.get("connected", body.get("ok"))
    if reported != surface or connected is not True:
        raise ProbeFailure(f"surface {surface} not reported connected "
                           f"(reported={reported}, connected={connected})")
    record = make_probe_record(
        "surface", evidence=raw, latency_ms=latency, surface=surface,
        account_label=env["LIVE_PROOF_SURFACE_ACCOUNT_LABEL"])
    return record, f"surface {surface} reported connected ({latency}ms)"


def _mtproto_roster_count(env: Mapping[str, str], chat_id: str) -> int:
    """Count channels.getParticipants via Telethon if the deployment has
    it.  Identities are counted and discarded.  Raises ProbeFailure --
    partial proof -- when the MTProto route is unavailable here."""
    try:
        from telethon.sync import TelegramClient  # type: ignore
    except ImportError:
        raise ProbeFailure(
            "MTProto route unavailable: telethon not installed in this "
            "environment -- roster coverage NOT verified, no record "
            "minted (bot-admin alone is not roster proof)")
    client = TelegramClient(env["LIVE_PROOF_TELEGRAM_SESSION"],
                            int(env["TELEGRAM_API_ID"]),
                            env["TELEGRAM_API_HASH"])
    count = 0
    with client:
        for _participant in client.iter_participants(int(chat_id)):
            count += 1  # identity deliberately discarded, count only
    return count


def _live_telegram_roster(
        env: Mapping[str, str], transport: Transport,
        roster_counter: Optional[Callable[[Mapping[str, str], str], int]]
        = None) -> tuple[dict, str]:
    _require_env(env, PROBES["telegram-roster"]["env_required"])
    token = env["TELEGRAM_BOT_TOKEN"]
    chat_id = env["LIVE_PROOF_TELEGRAM_CHAT_ID"]
    api = f"https://api.telegram.org/bot{token}"

    def bot_call(method: str, query: str = "") -> dict[str, Any]:
        status, raw, _ = _timed(transport, "GET",
                                f"{api}/{method}{query}", {}, None)
        body = _json_body(raw, f"telegram {method}")
        if status != 200 or body.get("ok") is not True:
            raise ProbeFailure(f"telegram {method} failed "
                               f"(HTTP {status}, body withheld)")
        return body["result"]

    me = bot_call("getMe")
    bot_id = me.get("id")
    member = bot_call("getChatMember",
                      f"?chat_id={chat_id}&user_id={bot_id}")
    standing = member.get("status")
    if standing not in ("administrator", "creator"):
        raise ProbeFailure(f"bot standing in group is {standing!r}, "
                           "not administrator/creator -- roster route "
                           "needs admin; promote the bot or choose "
                           "another group")
    total = bot_call("getChatMemberCount", f"?chat_id={chat_id}")
    if not isinstance(total, int) or total <= 0:
        raise ProbeFailure("getChatMemberCount returned no usable total")
    counter = roster_counter or _mtproto_roster_count
    counted = counter(env, chat_id)
    if counted <= 0:
        raise ProbeFailure("getParticipants counted 0 -- coverage not "
                           "verified, no record minted")
    coverage = round(counted / total, 4)
    # Evidence is the count summary, never member data.
    evidence = json.dumps(
        {"chat_member_total": total, "roster_counted": counted,
         "coverage": coverage, "bot_standing": standing},
        sort_keys=True)
    record = make_probe_record(
        "surface", evidence=evidence, surface="telegram",
        account_label=(env.get("LIVE_PROOF_TELEGRAM_ACCOUNT_LABEL")
                       or "devon-public-bot"),
        probe="telegram-roster",
        bot_standing=standing, roster_counted=counted,
        chat_member_total=total, roster_coverage=coverage)
    return record, (f"telegram bot is {standing}; getParticipants "
                    f"coverage {counted}/{total} ({coverage:.1%}), "
                    "count only, no member data stored")


def _live_whatsapp_selfchat(env: Mapping[str, str],
                            transport: Transport) -> tuple[dict, str]:
    _require_env(env, ["LIVE_PROOF_WHATSAPP_PROBE_URL"])
    headers = {"Content-Type": "application/json"}
    if env.get("LIVE_PROOF_WHATSAPP_BEARER"):
        headers["Authorization"] = (
            f"Bearer {env['LIVE_PROOF_WHATSAPP_BEARER']}")
    payload = json.dumps({"command": "/help", "target": "self"}).encode()
    status, raw, latency = _timed(
        transport, "POST", env["LIVE_PROOF_WHATSAPP_PROBE_URL"],
        headers, payload)
    if status != 200:
        raise ProbeFailure(f"whatsapp probe endpoint answered "
                           f"HTTP {status} (body withheld)")
    body = _json_body(raw, "whatsapp-selfchat")
    if body.get("sent") is not True:
        raise ProbeFailure("deployment did not confirm /help sent to "
                           "self-chat -- no round-trip, no record")
    if body.get("replied") is not True:
        raise ProbeFailure("/help sent but no reply came back -- the "
                           "wave-18 failure class; fix self-chat "
                           "routing root cause, then re-run")
    record = make_probe_record(
        "surface", evidence=raw, latency_ms=latency, surface="whatsapp",
        account_label=(env.get("LIVE_PROOF_WHATSAPP_ACCOUNT_LABEL")
                       or "devon-whatsapp-self"),
        probe="whatsapp-selfchat",
        round_trip_command="/help", round_trip_target="self-chat")
    return record, (f"whatsapp self-chat /help round-trip replied "
                    f"({latency}ms); corroborate in self-chat on the "
                    "phone")


def _probe_post(env: Mapping[str, str], url_env: str, bearer_env: str,
                payload: dict[str, Any], transport: Transport,
                what: str) -> tuple[dict[str, Any], bytes, float]:
    """One POST to a deployment probe endpoint; ack must be a JSON
    object.  Counts/flags only -- bodies are hashed as evidence by
    the caller, never printed."""
    _require_env(env, [url_env])
    headers = {"Content-Type": "application/json"}
    if env.get(bearer_env):
        headers["Authorization"] = f"Bearer {env[bearer_env]}"
    status, raw, latency = _timed(
        transport, "POST", env[url_env], headers,
        json.dumps(payload).encode())
    if status != 200:
        raise ProbeFailure(f"{what} probe endpoint answered "
                           f"HTTP {status} (body withheld)")
    return _json_body(raw, what), raw, latency


_ACK_SCHEMA = "nomorals.probe/v2"


def _require_verdict_ok(body: Mapping[str, Any], what: str) -> None:
    """Minting gate (claim 3): only verdict == "ok" under the
    current ack schema mints.  unresolved/inconclusive/failed,
    a missing verdict, or a schema mismatch mint nothing —
    unknown stays unknown at the evidence layer too."""
    if body.get("schema") != _ACK_SCHEMA:
        raise ProbeFailure(
            f"{what} ack schema {body.get('schema')!r} is not "
            f"{_ACK_SCHEMA} -- mixed deploy; partial proof mints "
            "nothing")
    if body.get("send_verdicts") != "structured-v1":
        raise ProbeFailure(
            f"{what} ack lacks send_verdicts=structured-v1 -- "
            "old gateway can false-mint already_delivered with "
            "a real message_id; partial proof mints nothing")
    verdict = body.get("verdict")
    if verdict != "ok" or body.get("ok") is not True:
        raise ProbeFailure(
            f"{what} ack verdict {verdict!r} is not ok -- "
            "unresolved/inconclusive evidence mints nothing; "
            "see remedy in plan")


def _ack_int(body: Mapping[str, Any], field: str, what: str) -> int:
    value = body.get(field)
    if not isinstance(value, int) or isinstance(value, bool):
        raise ProbeFailure(
            f"{what} ack missing integer {field} -- partial proof "
            "mints nothing")
    return value


def _live_sparks_exactly_once(env: Mapping[str, str],
                              transport: Transport
                              ) -> tuple[dict, str]:
    import uuid
    event_id = f"probe-{uuid.uuid4().hex}"
    payload = {"probe": "sparks-exactly-once",
               "probe_event_id": event_id}
    first, raw1, latency1 = _probe_post(
        env, "LIVE_PROOF_SPARKS_PROBE_URL", "LIVE_PROOF_SPARKS_BEARER",
        payload, transport, "sparks-exactly-once")
    _require_verdict_ok(first, "sparks-exactly-once")
    if _ack_int(first, "unresolved_sends",
                "sparks-exactly-once") != 0:
        raise ProbeFailure(
            "sparks pass left unresolved sends -- delivery "
            "unknown/queued is not exactly-once proof")
    if first.get("triggered") is not True:
        raise ProbeFailure("deployment did not confirm the sparks "
                           "pass triggered -- no proof, no record")
    summaries = _ack_int(first, "aggregate_summaries",
                         "sparks-exactly-once")
    personal = _ack_int(first, "personal_cards_sent",
                        "sparks-exactly-once")
    ephemeral = _ack_int(first, "ephemeral_cards_sent",
                         "sparks-exactly-once")
    ready = _ack_int(first, "ready_members", "sparks-exactly-once")
    twins = _ack_int(first, "twin_groups_ticked",
                     "sparks-exactly-once")
    if summaries > 1:
        raise ProbeFailure(
            f"first sparks pass sent {summaries} aggregate "
            "summaries, expected at most 1 -- the wave-29 duplicate "
            "class; fix root cause, then re-run")
    duplicates = _ack_int(first, "duplicates", "sparks-exactly-once")
    if duplicates != 0:
        raise ProbeFailure(
            f"first sparks pass reported {duplicates} duplicate "
            "deliveries -- exactly-once is not proven")
    bulk = _ack_int(first, "own_account_bulk_dm",
                    "sparks-exactly-once")
    if bulk != 0:
        raise ProbeFailure(
            f"own account bulk-DM'd {bulk} members -- the wave-29 "
            "userbot fanout bug; check allow_userbot_dm and the "
            "fanout policy before any wider test")
    if first.get("phone_exposed") is not False:
        raise ProbeFailure(
            "ack does not confirm phone_exposed=false -- stop; the "
            "redaction path must be proven before this test widens")
    pending = _ack_int(first, "pending_queued", "sparks-exactly-once")
    if summaries == 0 and not (
            ready > 0 and pending == 0
            and personal + ephemeral >= ready):
        raise ProbeFailure(
            "first sparks pass sent no aggregate summary and did "
            "not reach every ready member personally -- nothing "
            "was proven delivered; fix root cause, then re-run")
    if first.get("retick_performed") is not True:
        raise ProbeFailure(
            "ack does not confirm a fresh re-tick leg ran -- an "
            "endpoint cache replay is not ledger evidence; "
            "exactly-once is not proven")
    retick_sends = _ack_int(first, "retick_new_sends",
                            "sparks-exactly-once")
    if retick_sends != 0:
        raise ProbeFailure(
            f"fresh re-tick leg sent {retick_sends} new "
            "message(s) -- the ledger did not stand down; "
            "exactly-once is not proven")
    if pending > 0 and first.get("start_bot_button") is not True:
        raise ProbeFailure(
            f"{pending} card(s) queued pending but no Start-bot "
            "button on the summary -- queued members have no route "
            "to their card")
    second, raw2, latency2 = _probe_post(
        env, "LIVE_PROOF_SPARKS_PROBE_URL", "LIVE_PROOF_SPARKS_BEARER",
        payload, transport, "sparks-exactly-once")
    # Replay ack carries the same schema/verdict contract: a
    # mixed-deploy or non-ok replay mints nothing either.
    _require_verdict_ok(second, "sparks-exactly-once replay")
    if second.get("deduped") is not True:
        raise ProbeFailure(
            "re-triggering the same probe event was not deduped -- "
            "a retry/second surface would re-send; exactly-once is "
            "not proven")
    if second.get("evidence") != \
            "endpoint_cache_replay_not_retick":
        raise ProbeFailure(
            "identical-event replay was not labelled as an "
            "endpoint cache replay -- it must never be read as "
            "re-tick/ledger evidence")
    new_sends = _ack_int(second, "new_sends", "sparks-exactly-once")
    if new_sends != 0:
        raise ProbeFailure(
            f"deduped re-trigger still sent {new_sends} new "
            "message(s) -- exactly-once is not proven")
    record = make_probe_record(
        "surface", evidence=raw1 + raw2,
        latency_ms=round(latency1 + latency2, 1),
        surface=(env.get("LIVE_PROOF_SPARKS_SURFACE") or "telegram"),
        account_label=(env.get("LIVE_PROOF_SPARKS_ACCOUNT_LABEL")
                       or "devon-sparks-test"),
        probe="sparks-exactly-once",
        round_trip_command="sparks pass + fresh re-tick leg "
                           "(+ labelled cache replay)",
        round_trip_target="test group")
    return record, (f"sparks pass sent {summaries} aggregate "
                    f"summary(ies), {personal} personal + "
                    f"{ephemeral} ephemeral card(s) for {ready} "
                    f"ready member(s) across {twins} twin key(s) "
                    f"({pending} pending, 0 duplicates, 0 bulk DM), "
                    "the fresh re-tick leg sent nothing, and the "
                    "identical re-trigger was a labelled cache "
                    "replay; corroborate on the phone")


def _live_whatsapp_buttons(env: Mapping[str, str],
                           transport: Transport) -> tuple[dict, str]:
    body, raw, latency = _probe_post(
        env, "LIVE_PROOF_BUTTONS_PROBE_URL",
        "LIVE_PROOF_BUTTONS_BEARER",
        {"probe": "whatsapp-buttons",
         "kinds": ["quick_reply", "list"]},
        transport, "whatsapp-buttons")
    _require_verdict_ok(body, "whatsapp-buttons")
    if _ack_int(body, "unresolved_sends",
                "whatsapp-buttons") != 0:
        raise ProbeFailure(
            "button card send was unresolved/suppressed -- a "
            "deduped-ok card is not native-render proof")
    kind_blocks = body.get("kind_blocks")
    if not isinstance(kind_blocks, dict) or any(
            not isinstance(kind_blocks.get(kind), dict)
            or kind_blocks[kind].get("sent") is not True
            or kind_blocks[kind].get("classification")
            != "delivered"
            or kind_blocks[kind].get("tap_received") is not True
            or kind_blocks[kind].get("dispatched_once")
            is not True
            for kind in ("quick_reply", "list")):
        raise ProbeFailure(
            "ack per-kind blocks do not prove each kind sent "
            "(delivered, not suppressed), tapped and dispatched "
            "exactly once -- one kind covers only itself")
    if body.get("sent") is not True:
        raise ProbeFailure("deployment did not confirm the "
                           "interactive card sent -- no proof, "
                           "no record")
    render = str(body.get("render") or "")
    if render != "native":
        raise ProbeFailure(
            f"card rendered as {render or 'unknown'!r}, not native "
            "buttons -- the fallback working is not buttons "
            "working; route cells stay partial/unverified")
    route = str(body.get("route") or "")
    if route not in ("baileys", "whatsmeow", "cloud"):
        raise ProbeFailure(
            f"ack route {route or 'absent'!r} is not a named "
            "WhatsApp route (baileys/whatsmeow/cloud) -- an unnamed "
            "route promotes no cell")
    if body.get("tap_received") is not True:
        raise ProbeFailure(
            "no tap came back -- card may have rendered as text or "
            "tap parsing missed it on this route")
    if body.get("dispatched_once") is not True:
        raise ProbeFailure("tap did not dispatch exactly once")
    kinds_tapped = body.get("kinds_tapped")
    if not isinstance(kinds_tapped, list) or \
            set(kinds_tapped) < {"quick_reply", "list"}:
        raise ProbeFailure(
            "ack does not confirm a tap on EACH kind "
            f"(kinds_tapped={kinds_tapped!r}) -- one tap covers "
            "only its own kind")
    if body.get("runtime_dispatch_proven") is not False or \
            body.get("dispatch_scope") != "probe_handler_registry":
        raise ProbeFailure(
            "ack does not carry the narrowed dispatch scope "
            "(probe_handler_registry, runtime not proven) -- "
            "this probe pre-empts runtime menu dispatch")
    dup = _ack_int(body, "duplicate_dispatches", "whatsapp-buttons")
    if dup != 0:
        raise ProbeFailure(
            f"tap dispatched {dup} extra time(s) -- binding/dedupe "
            "regression; stop before menus rely on it")
    record = make_probe_record(
        "surface", evidence=raw, latency_ms=latency,
        surface="whatsapp",
        account_label=(env.get("LIVE_PROOF_BUTTONS_ACCOUNT_LABEL")
                       or "devon-whatsapp-buttons"),
        probe="whatsapp-buttons",
        round_trip_command="interactive card tap",
        round_trip_target=route)
    return record, (f"native WhatsApp buttons rendered via {route}, "
                    "each kind tapped and dispatched exactly once "
                    "through the probe registry (runtime menu "
                    f"dispatch not proven) ({latency}ms)")


def _live_sparks_start_bot(env: Mapping[str, str],
                           transport: Transport) -> tuple[dict, str]:
    first, raw1, latency1 = _probe_post(
        env, "LIVE_PROOF_START_BOT_PROBE_URL",
        "LIVE_PROOF_START_BOT_BEARER",
        {"probe": "sparks-start-bot", "phase": "await_start"},
        transport, "sparks-start-bot")
    _require_verdict_ok(first, "sparks-start-bot")
    if first.get("bypass_attempted_by_runner") is not False:
        raise ProbeFailure(
            "ack does not confirm "
            "bypass_attempted_by_runner=false -- this probe "
            "proves the legitimate Start route only; a "
            "deployment DM-ing non-starters is the wave-29 bug, "
            "not a route")
    if first.get("bypass_observed_deployment_wide") != "unknown":
        raise ProbeFailure(
            "ack does not scope bypass honestly "
            "(deployment-wide unknown) -- runner scope must "
            "never read as a deployment claim")
    if first.get("start_received") is not True:
        raise ProbeFailure(
            "no /start received -- tap the Start bot button in the "
            "group (deep link ?start=sparks), then re-run")
    if first.get("deep_link_valid") is not True:
        raise ProbeFailure(
            "deep link did not validate -- check "
            "public_bot_username / NM_PUBLIC_BOT_USERNAME")
    delivered = _ack_int(first, "pending_delivered",
                         "sparks-start-bot")
    if delivered < 1:
        raise ProbeFailure(
            "no queued card delivered on /start -- queue one first "
            "(sparks pass with pending_queued>0); an unlinked "
            "identity staying queued is correct, but it proves "
            "nothing here")
    if first.get("menu_dispatched") is not True:
        raise ProbeFailure(
            "queued card delivered but the menu turn did not "
            "dispatch after /start")
    second, raw2, latency2 = _probe_post(
        env, "LIVE_PROOF_START_BOT_PROBE_URL",
        "LIVE_PROOF_START_BOT_BEARER",
        {"probe": "sparks-start-bot", "phase": "await_start_again"},
        transport, "sparks-start-bot")
    # Second phase mints too: same gate as the first ack --
    # verdict ok under v2, zero unresolved, bypass scoped.
    _require_verdict_ok(second, "sparks-start-bot second phase")
    if _ack_int(second, "unresolved_sends",
                "sparks-start-bot") != 0:
        raise ProbeFailure(
            "second /start left unresolved sends -- delivery "
            "unknown/queued is not exactly-once proof")
    if second.get("bypass_attempted_by_runner") is not False:
        raise ProbeFailure(
            "second-phase ack does not confirm "
            "bypass_attempted_by_runner=false -- this probe "
            "proves the legitimate Start route only")
    if second.get("bypass_observed_deployment_wide") != "unknown":
        raise ProbeFailure(
            "second-phase ack does not scope bypass honestly "
            "(deployment-wide unknown) -- runner scope must "
            "never read as a deployment claim")
    again = _ack_int(second, "pending_delivered", "sparks-start-bot")
    if again != 0:
        raise ProbeFailure(
            f"second /start delivered {again} card(s) again -- "
            "pending delivery is not exactly-once")
    record = make_probe_record(
        "surface", evidence=raw1 + raw2,
        latency_ms=round(latency1 + latency2, 1),
        surface="telegram",
        account_label=(env.get("LIVE_PROOF_START_BOT_ACCOUNT_LABEL")
                       or "devon-public-bot"),
        probe="sparks-start-bot",
        round_trip_command="/start sparks x2",
        round_trip_target="bot DM")
    return record, (f"Start deep link delivered {delivered} queued "
                    "sparks card(s) exactly once; second /start "
                    "delivered 0; no bypass leg in runner "
                    "(deployment-wide bypass not observed)")



def _live_arena_living_day(env: Mapping[str, str],
                           transport: Transport
                           ) -> tuple[dict, str]:
    url, bearer = ("LIVE_PROOF_ARENA_PROBE_URL",
                   "LIVE_PROOF_ARENA_BEARER")
    today, raw1, lat1 = _probe_post(
        env, url, bearer,
        {"probe": "arena-living-day", "phase": "today"},
        transport, "arena-living-day")
    if today.get("rendered") is not True:
        raise ProbeFailure("arena today packet did not render "
                           "in the test group -- no proof, "
                           "no record")
    if today.get("design_ok") is not True:
        raise ProbeFailure("today packet failed its own design "
                           "audit live -- fix the packet, "
                           "never waive the audit")
    coins = _ack_int(today, "claim_coins", "arena-living-day")
    if not 0 < coins <= 250:
        raise ProbeFailure(f"claim_coins {coins} outside the "
                           "capped spec (1..250)")
    first, raw2, lat2 = _probe_post(
        env, url, bearer,
        {"probe": "arena-living-day", "phase": "claim"},
        transport, "arena-living-day")
    if first.get("claimed") is not True \
            or first.get("replayed") is not False:
        raise ProbeFailure("first claim was not a fresh claim "
                           "(claimed=true, replayed=false "
                           "required)")
    if _ack_int(first, "coins", "arena-living-day") != coins:
        raise ProbeFailure("claimed coins differ from today's "
                           "claim spec")
    second, raw3, lat3 = _probe_post(
        env, url, bearer,
        {"probe": "arena-living-day", "phase": "claim"},
        transport, "arena-living-day")
    if second.get("claimed") is not True \
            or second.get("replayed") is not True:
        raise ProbeFailure("second claim did not replay -- "
                           "exactly-once is not proven; check "
                           "the shared claim ledger")
    if _ack_int(second, "coins", "arena-living-day") != coins:
        raise ProbeFailure("replayed claim changed the coins "
                           "-- exactly-once is not proven")
    rest, raw4, lat4 = _probe_post(
        env, url, bearer,
        {"probe": "arena-living-day", "phase": "journey_poster"},
        transport, "arena-living-day")
    if rest.get("journey_shortest") is not True:
        raise ProbeFailure("journey legs not proven shortest "
                           "live")
    if rest.get("poster_contrast_ok") is not True:
        raise ProbeFailure("poster failed contrast live -- "
                           "unreadable beauty does not ship")
    record = make_probe_record(
        "surface", evidence=raw1 + raw2 + raw3 + raw4,
        latency_ms=round(lat1 + lat2 + lat3 + lat4, 1),
        surface=(env.get("LIVE_PROOF_ARENA_SURFACE")
                 or "whatsapp"),
        account_label=(env.get("LIVE_PROOF_ARENA_ACCOUNT_LABEL")
                       or "devon-arena-test"),
        probe="arena-living-day",
        round_trip_command="/arena_today + /arena_claim x2 + "
                           "/arena_journey + /arena_poster",
        round_trip_target="test group")
    return record, (f"living day rendered (design ok), claim "
                    f"paid {coins} coins exactly once across "
                    "redelivery, journey shortest, poster "
                    "contrast ok; corroborate in the group "
                    "on the phone")


def _live_whatsapp_poll_hd(env: Mapping[str, str],
                           transport: Transport
                           ) -> tuple[dict, str]:
    url, bearer = ("LIVE_PROOF_WA_POLL_HD_PROBE_URL",
                   "LIVE_PROOF_WA_POLL_HD_BEARER")
    poll, raw1, lat1 = _probe_post(
        env, url, bearer,
        {"probe": "whatsapp-poll-hd", "phase": "poll",
         "options": 4, "selectable_count": 2},
        transport, "whatsapp-poll-hd")
    if poll.get("poll_sent") is not True:
        raise ProbeFailure("multi-select poll did not send -- "
                           "no proof, no record")
    if _ack_int(poll, "selectable_count",
                "whatsapp-poll-hd") != 2:
        raise ProbeFailure("poll selectable_count was not 2 "
                           "on the bridge -- the exact-count "
                           "leg is not proven")
    if poll.get("vote_tallied") is not True \
            or _ack_int(poll, "selected_count",
                        "whatsapp-poll-hd") != 2:
        raise ProbeFailure("two-option vote did not tally -- "
                           "multi-select intake is not proven")
    hd, raw2, lat2 = _probe_post(
        env, url, bearer,
        {"probe": "whatsapp-poll-hd", "phase": "hd"},
        transport, "whatsapp-poll-hd")
    if hd.get("bridge_accepted") is not True:
        raise ProbeFailure("bridge refused the HD send by "
                           "name -- wa.hd_media stays partial")
    edge = _ack_int(hd, "recipient_long_edge",
                    "whatsapp-poll-hd")
    if edge < 2048:
        raise ProbeFailure(
            f"recipient long edge {edge}px: media was "
            "re-encoded/downscaled -- that is not HD and "
            "must not be labelled HD")
    reaction, raw3, lat3 = _probe_post(
        env, url, bearer,
        {"probe": "whatsapp-poll-hd",
         "phase": "sticker_reaction"},
        transport, "whatsapp-poll-hd")
    if reaction.get("shape_accepted") is not True:
        raise ProbeFailure(
            "bridge refused the sticker-reaction shape -- "
            "wa.sticker_reactions stays partial; probe the "
            "real payload shape, never fake an emoji")
    record = make_probe_record(
        "surface", evidence=raw1 + raw2 + raw3,
        latency_ms=round(lat1 + lat2 + lat3, 1),
        surface="whatsapp",
        account_label=(
            env.get("LIVE_PROOF_WA_POLL_HD_ACCOUNT_LABEL")
            or "devon-whatsapp-poll-hd"),
        probe="whatsapp-poll-hd",
        round_trip_command="poll selectable_count=2 + HD "
                           "photo + sticker reaction",
        round_trip_target="test chat")
    return record, (f"multi-select poll tallied a 2-option "
                    f"vote, HD photo arrived at {edge}px long "
                    "edge, sticker reaction shape accepted; "
                    "corroborate on the phone")


def _live_arena_claim_payout(env: Mapping[str, str],
                             transport: Transport
                             ) -> tuple[dict, str]:
    url, bearer = ("LIVE_PROOF_ARENA_PROBE_URL",
                   "LIVE_PROOF_ARENA_BEARER")
    before, raw1, lat1 = _probe_post(
        env, url, bearer,
        {"probe": "arena-claim-payout", "phase": "balance_before"},
        transport, "arena-claim-payout")
    balance_before = _ack_int(before, "balance_before",
                              "arena-claim-payout")
    first, raw2, lat2 = _probe_post(
        env, url, bearer,
        {"probe": "arena-claim-payout", "phase": "claim"},
        transport, "arena-claim-payout")
    if first.get("claimed") is not True \
            or first.get("payout_status") != "paid":
        raise ProbeFailure(
            "first claim did not pay (claimed=true, "
            "payout_status='paid' required) -- pending/unbound "
            "is not proof")
    coins = _ack_int(first, "coins", "arena-claim-payout")
    if not 0 < coins <= 250:
        raise ProbeFailure(f"coins {coins} outside the capped "
                           "spec (1..250)")
    balance_after = _ack_int(first, "balance_after",
                             "arena-claim-payout")
    if balance_after - balance_before != coins:
        raise ProbeFailure(
            f"balance delta {balance_after - balance_before} "
            f"!= coins {coins} -- payout binding is not "
            "exactly-once into the wallet")
    second, raw3, lat3 = _probe_post(
        env, url, bearer,
        {"probe": "arena-claim-payout", "phase": "claim"},
        transport, "arena-claim-payout")
    if second.get("replayed") is not True \
            or second.get("payout_status") != "paid":
        raise ProbeFailure("second claim did not replay as "
                           "paid -- exactly-once not proven")
    if _ack_int(second, "balance_after",
                "arena-claim-payout") != balance_after:
        raise ProbeFailure("replayed claim moved the balance "
                           "again -- double-pay across ledgers")
    record = make_probe_record(
        "surface", evidence=raw1 + raw2 + raw3,
        latency_ms=round(lat1 + lat2 + lat3, 1),
        surface=(env.get("LIVE_PROOF_ARENA_SURFACE")
                 or "whatsapp"),
        account_label=(env.get("LIVE_PROOF_ARENA_ACCOUNT_LABEL")
                       or "devon-arena-test"),
        probe="arena-claim-payout",
        round_trip_command="/arena_claim x2 + wallet balance",
        round_trip_target="test group")
    return record, (f"claim paid {coins} coins into the wallet "
                    f"exactly once (balance {balance_before} -> "
                    f"{balance_after}, replay delta 0); "
                    "corroborate in the group on the phone")


def _live_platform_implemented(env: Mapping[str, str],
                               transport: Transport
                               ) -> tuple[dict, str]:
    url, bearer = ("LIVE_PROOF_PLATFORM_PROBE_URL",
                   "LIVE_PROOF_PLATFORM_BEARER")
    discord, raw1, lat1 = _probe_post(
        env, url, bearer,
        {"probe": "platform-implemented", "phase": "discord"},
        transport, "platform-implemented")
    legs = ("slash_synced", "component_round_trip", "pin_unpin",
            "webhook_lifecycle", "automod_lifecycle",
            "audit_read", "role_lifecycle", "event_lifecycle",
            "forum_post")
    missing = [leg for leg in legs if discord.get(leg) is not True]
    if missing:
        raise ProbeFailure(
            f"discord legs not proven: {', '.join(missing)} -- "
            "those rows stay code-complete, live-owed")
    tg, raw2, lat2 = _probe_post(
        env, url, bearer,
        {"probe": "platform-implemented",
         "phase": "telegram_payments"},
        transport, "platform-implemented")
    for leg in ("stars_invoice", "fiat_link",
                "shipping_answered"):
        if tg.get(leg) is not True:
            raise ProbeFailure(
                f"telegram leg {leg} not proven -- row stays "
                "code-complete, live-owed")
    record = make_probe_record(
        "surface", evidence=raw1 + raw2,
        latency_ms=round(lat1 + lat2, 1),
        surface="discord",
        account_label=(
            env.get("LIVE_PROOF_PLATFORM_ACCOUNT_LABEL")
            or "devon-platform-test"),
        probe="platform-implemented",
        round_trip_command="discord bot lifecycle + tg invoices",
        round_trip_target="test guild + test chat")
    return record, ("discord bot lifecycle legs and telegram "
                    "Stars/fiat invoice legs acked; corroborate "
                    "in the guild and chat on the phone")



def _live_arena_snapshot(env: Mapping[str, str],
                         transport: Transport
                         ) -> tuple[dict, str]:
    url, bearer = ("LIVE_PROOF_ARENA_PROBE_URL",
                   "LIVE_PROOF_ARENA_BEARER")
    kinds = ("festival", "chronicle", "living_day", "poster")
    first, raw1, lat1 = _probe_post(
        env, url, bearer,
        {"probe": "arena-snapshot", "phase": "snapshot"},
        transport, "arena-snapshot")
    hashes = {}
    for kind in kinds:
        status = first.get(f"{kind}_status")
        digest = str(first.get(f"{kind}_hash") or "")
        if status not in ("recorded", "replayed") or not digest:
            raise ProbeFailure(
                f"snapshot leg {kind} not proven "
                f"(status={status!r}) -- unbound/refused is "
                "not persistence")
        hashes[kind] = digest
    second, raw2, lat2 = _probe_post(
        env, url, bearer,
        {"probe": "arena-snapshot", "phase": "snapshot"},
        transport, "arena-snapshot")
    for kind in kinds:
        if second.get(f"{kind}_status") != "replayed":
            raise ProbeFailure(
                f"snapshot leg {kind} did not replay -- "
                "first-write-wins history not proven")
        if str(second.get(f"{kind}_hash") or "") != hashes[kind]:
            raise ProbeFailure(
                f"snapshot leg {kind} hash changed on replay "
                "-- history was rewritten, not replayed")
    audit, raw3, lat3 = _probe_post(
        env, url, bearer,
        {"probe": "arena-snapshot", "phase": "audit"},
        transport, "arena-snapshot")
    if audit.get("audit_ok") is not True \
            or _ack_int(audit, "verified", "arena-snapshot") < 4 \
            or _ack_int(audit, "drifted", "arena-snapshot") != 0 \
            or _ack_int(audit, "tampered", "arena-snapshot") != 0:
        raise ProbeFailure(
            "snapshot audit not clean (audit_ok, verified>=4, "
            "drifted=0, tampered=0 required) -- drift/tamper "
            "must be named, never passed over")
    record = make_probe_record(
        "surface", evidence=raw1 + raw2 + raw3,
        latency_ms=round(lat1 + lat2 + lat3, 1),
        surface=(env.get("LIVE_PROOF_ARENA_SURFACE")
                 or "whatsapp"),
        account_label=(env.get("LIVE_PROOF_ARENA_ACCOUNT_LABEL")
                       or "devon-arena-test"),
        probe="arena-snapshot",
        round_trip_command="snapshot x2 + audit",
        round_trip_target="test group")
    return record, ("world snapshots recorded, replayed with "
                    "identical hashes, audit clean; corroborate "
                    "today/festival/chronicle/poster in the group")


def _live_platform_implemented_2(env: Mapping[str, str],
                                 transport: Transport
                                 ) -> tuple[dict, str]:
    url, bearer = ("LIVE_PROOF_PLATFORM_PROBE_URL",
                   "LIVE_PROOF_PLATFORM_BEARER")
    discord, raw1, lat1 = _probe_post(
        env, url, bearer,
        {"probe": "platform-implemented-2", "phase": "discord"},
        transport, "platform-implemented-2")
    legs = ("stickers_emoji", "onboarding_welcome", "discovery",
            "boosts_read", "history_search",
            "markdown_spoiler_silent", "forward", "presence",
            "member_welcome")
    missing = [leg for leg in legs if discord.get(leg) is not True]
    if missing:
        raise ProbeFailure(
            f"discord legs not proven: {', '.join(missing)} -- "
            "those rows stay code-complete, live-owed")
    tg, raw2, lat2 = _probe_post(
        env, url, bearer,
        {"probe": "platform-implemented-2", "phase": "telegram"},
        transport, "platform-implemented-2")
    tg_legs = ("checklist", "gift", "boosts_read",
               "business_connection", "paid_media", "game",
               "message_effect", "protected_content",
               "link_preview", "deep_link")
    missing = [leg for leg in tg_legs if tg.get(leg) is not True]
    if missing:
        raise ProbeFailure(
            f"telegram legs not proven: {', '.join(missing)} -- "
            "those rows stay code-complete, live-owed")
    record = make_probe_record(
        "surface", evidence=raw1 + raw2,
        latency_ms=round(lat1 + lat2, 1),
        surface="discord",
        account_label=(
            env.get("LIVE_PROOF_PLATFORM_ACCOUNT_LABEL")
            or "devon-platform-test"),
        probe="platform-implemented-2",
        round_trip_command="discord + telegram wave-41 lifecycles",
        round_trip_target="test guild + test chat")
    return record, ("discord and telegram wave-41 lifecycle "
                    "legs acked; corroborate in the guild and "
                    "chat on the phone")


def _live_arena_history(env: Mapping[str, str],
                        transport: Transport
                        ) -> tuple[dict, str]:
    hist, raw1, lat1 = _probe_post(
        env, "LIVE_PROOF_ARENA_PROBE_URL",
        "LIVE_PROOF_ARENA_BEARER",
        {"probe": "arena-history", "phase": "history"},
        transport, "arena-history")
    if _ack_int(hist, "total", "arena-history") < 4 \
            or hist.get("history_rendered") is not True:
        raise ProbeFailure(
            "arena history not proven (total>=4 and "
            "history_rendered required)")
    _ack_int(hist, "drift_count", "arena-history")
    bundle, raw2, lat2 = _probe_post(
        env, "LIVE_PROOF_ARENA_PROBE_URL",
        "LIVE_PROOF_ARENA_BEARER",
        {"probe": "arena-history", "phase": "bundle"},
        transport, "arena-history")
    records = _ack_int(bundle, "bundle_records", "arena-history")
    if records < 4 or not str(bundle.get("bundle_hash") or "") \
            or _ack_int(bundle, "import_replayed",
                        "arena-history") != records \
            or bundle.get("tamper_refused") is not True:
        raise ProbeFailure(
            "arena bundle not proven (records>=4, hash present, "
            "re-import replays all, tamper refused required)")
    record = make_probe_record(
        "surface", evidence=raw1 + raw2,
        latency_ms=round(lat1 + lat2, 1),
        surface=(env.get("LIVE_PROOF_ARENA_SURFACE")
                 or "whatsapp"),
        account_label=(env.get("LIVE_PROOF_ARENA_ACCOUNT_LABEL")
                       or "devon-arena-test"),
        probe="arena-history",
        round_trip_command="history + bundle round-trip",
        round_trip_target="test group")
    return record, ("world history rendered, bundle exported "
                    "and re-imported replay-clean, tamper "
                    "refused; corroborate chronicle history "
                    "page in the group")


def _live_platform_implemented_3(env: Mapping[str, str],
                                 transport: Transport
                                 ) -> tuple[dict, str]:
    phases = (
        ("discord", ("super_reactions", "soundboard",
                     "activities", "voice_stage",
                     "avatar_deco_read",
                     "voice_transcription")),
        ("telegram", ("suggested_posts", "premium_gift",
                      "profile", "login_widget", "proxy_link",
                      "translation")),
        ("whatsapp", ("poll_multiselect", "voice_speed",
                      "hd_media", "sticker_reactions")),
    )
    raws, latency = b"", 0.0
    for phase, legs in phases:
        ack, raw, lat = _probe_post(
            env, "LIVE_PROOF_PLATFORM_PROBE_URL",
            "LIVE_PROOF_PLATFORM_BEARER",
            {"probe": "platform-implemented-3", "phase": phase},
            transport, "platform-implemented-3")
        missing = [leg for leg in legs if ack.get(leg) is not True]
        if missing:
            raise ProbeFailure(
                f"{phase} legs not proven: "
                f"{', '.join(missing)} -- those rows stay "
                "code-complete, live-owed")
        raws += raw
        latency += lat
    record = make_probe_record(
        "surface", evidence=raws,
        latency_ms=round(latency, 1),
        surface="discord",
        account_label=(
            env.get("LIVE_PROOF_PLATFORM_ACCOUNT_LABEL")
            or "devon-platform-test"),
        probe="platform-implemented-3",
        round_trip_command="discord + telegram + whatsapp "
                           "wave-42 lifecycles",
        round_trip_target="test guild + test chat + test account")
    return record, ("discord, telegram and whatsapp wave-42 "
                    "lifecycle legs acked; corroborate in all "
                    "three spaces on the phone")


def _live_arena_almanac(env: Mapping[str, str],
                        transport: Transport
                        ) -> tuple[dict, str]:
    alm, raw1, lat1 = _probe_post(
        env, "LIVE_PROOF_ARENA_PROBE_URL",
        "LIVE_PROOF_ARENA_BEARER",
        {"probe": "arena-almanac", "phase": "almanac"},
        transport, "arena-almanac")
    if _ack_int(alm, "recorded_days", "arena-almanac") < 1 \
            or alm.get("almanac_rendered") is not True:
        raise ProbeFailure(
            "arena almanac not proven (recorded_days>=1 and "
            "almanac_rendered required)")
    _ack_int(alm, "longest_streak", "arena-almanac")
    _ack_int(alm, "gap_count", "arena-almanac")
    query, raw2, lat2 = _probe_post(
        env, "LIVE_PROOF_ARENA_PROBE_URL",
        "LIVE_PROOF_ARENA_BEARER",
        {"probe": "arena-almanac", "phase": "query"},
        transport, "arena-almanac")
    if _ack_int(query, "search_hits", "arena-almanac") < 1 \
            or query.get("diff_identical") is not True \
            or _ack_int(query, "diff_changed_fields",
                        "arena-almanac") < 1:
        raise ProbeFailure(
            "arena almanac query not proven (search_hits>=1, "
            "diff_identical, diff_changed_fields>=1 required)")
    _ack_int(query, "anniversaries", "arena-almanac")
    record = make_probe_record(
        "surface", evidence=raw1 + raw2,
        latency_ms=round(lat1 + lat2, 1),
        surface=(env.get("LIVE_PROOF_ARENA_SURFACE")
                 or "whatsapp"),
        account_label=(env.get("LIVE_PROOF_ARENA_ACCOUNT_LABEL")
                       or "devon-arena-test"),
        probe="arena-almanac",
        round_trip_command="almanac + search/diff/on-this-day",
        round_trip_target="test group")
    return record, ("world almanac rendered, search/diff/"
                    "anniversaries acked; corroborate chronicle "
                    "almanac in the group")


def _live_platform_implemented_4(env: Mapping[str, str],
                                 transport: Transport
                                 ) -> tuple[dict, str]:
    phases = (
        ("whatsapp", ("list_messages", "buttons",
                      "business_quick_replies",
                      "business_away_greeting",
                      "catalog_cart_orders", "flows",
                      "broadcast_lists", "live_location",
                      "group_events", "block_report")),
        ("telegram", ("collectible_gifts", "view_once_ttl",
                      "voice_transcription", "giveaways",
                      "affiliate", "ai_editor")),
    )
    raws, latency = b"", 0.0
    for phase, legs in phases:
        ack, raw, lat = _probe_post(
            env, "LIVE_PROOF_PLATFORM_PROBE_URL",
            "LIVE_PROOF_PLATFORM_BEARER",
            {"probe": "platform-implemented-4", "phase": phase},
            transport, "platform-implemented-4")
        missing = [leg for leg in legs if ack.get(leg) is not True]
        if missing:
            raise ProbeFailure(
                f"{phase} legs not proven: "
                f"{', '.join(missing)} -- those rows stay "
                "code-complete, live-owed")
        raws += raw
        latency += lat
    record = make_probe_record(
        "surface", evidence=raws,
        latency_ms=round(latency, 1),
        surface="whatsapp",
        account_label=(
            env.get("LIVE_PROOF_PLATFORM_ACCOUNT_LABEL")
            or "devon-platform-test"),
        probe="platform-implemented-4",
        round_trip_command="whatsapp + telegram wave-43 "
                           "lifecycles",
        round_trip_target="test account + test chat")
    return record, ("whatsapp and telegram wave-43 lifecycle "
                    "legs acked; corroborate in both spaces "
                    "on the phone")

_LIVE_RUNNERS: dict[str, Callable[..., tuple[dict, str]]] = {
    "provider": _live_provider,
    "deployment": _live_deployment,
    "surface": _live_surface,
    "telegram-roster": _live_telegram_roster,
    "whatsapp-selfchat": _live_whatsapp_selfchat,
    "sparks-exactly-once": _live_sparks_exactly_once,
    "whatsapp-buttons": _live_whatsapp_buttons,
    "sparks-start-bot": _live_sparks_start_bot,
    "arena-living-day": _live_arena_living_day,
    "whatsapp-poll-hd": _live_whatsapp_poll_hd,
    "arena-claim-payout": _live_arena_claim_payout,
    "platform-implemented": _live_platform_implemented,
    "arena-snapshot": _live_arena_snapshot,
    "platform-implemented-2": _live_platform_implemented_2,
    "arena-history": _live_arena_history,
    "platform-implemented-3": _live_platform_implemented_3,
    "arena-almanac": _live_arena_almanac,
    "platform-implemented-4": _live_platform_implemented_4,
}


def run_live(name: str, env: Mapping[str, str],
             transport: Optional[Transport] = None,
             roster_counter: Optional[Callable] = None
             ) -> tuple[dict, str]:
    """Run one probe live.  Callers must have passed the --live gate;
    this function itself is the traffic path."""
    if name == "goldenswing-doctor":
        raise ProbeFailure(
            "goldenswing-doctor is checklist-only here: run "
            "`python run_mt5.py --doctor` in the goldenswing repo on "
            "the RDP. This script mints no record for another system.")
    runner = _LIVE_RUNNERS[name]
    if name == "telegram-roster":
        return runner(env, transport or _urllib_transport,
                      roster_counter=roster_counter)
    return runner(env, transport or _urllib_transport)


def merge_record(path: Path, record: dict) -> None:
    """Merge a record into a records.json for the ladder CLI.  Surface
    records accumulate as a list (telegram + whatsapp both count)."""
    data: dict[str, Any] = {}
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
    kind = record["kind"]
    if kind == "surface":
        existing = data.get("surface")
        records = existing if isinstance(existing, list) else (
            [existing] if existing else [])
        # Key by (surface, probe): whatsapp-selfchat and
        # whatsapp-buttons are distinct proofs on one surface and
        # must not clobber each other (wave-30).
        records = [r for r in records
                   if (r.get("surface"), r.get("probe"))
                   != (record.get("surface"), record.get("probe"))]
        records.append(record)
        data["surface"] = records
    else:
        data[kind] = record
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def main(argv: Optional[list[str]] = None,
         env: Optional[Mapping[str, str]] = None,
         transport: Optional[Transport] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Live-proof probes. Dry-run plan by default; "
                    "--live is required for any network traffic.")
    parser.add_argument("probe", choices=sorted(PROBES))
    parser.add_argument("--live", action="store_true",
                        help="actually run the probe (reads credentials "
                             "from env, sends the traffic in the plan)")
    parser.add_argument("--out", type=Path, default=None,
                        help="merge the minted record into this "
                             "records.json (live success only)")
    args = parser.parse_args(argv)

    if not args.live:
        print(plan_text(args.probe))
        return EXIT_OK

    live_env = os.environ if env is None else env
    secret_values = [v for k, v in live_env.items()
                     if any(s in k for s in
                            ("KEY", "TOKEN", "SECRET", "HASH",
                             "BEARER", "PASSWORD"))]
    try:
        record, verdict = run_live(args.probe, live_env, transport)
    except ProbeFailure as exc:
        print(f"LIVE {args.probe}: NOT VERIFIED -- "
              f"{redact(exc, secret_values)}", file=sys.stderr)
        print("No record minted; claim ceiling unchanged.",
              file=sys.stderr)
        return EXIT_LIVE_FAILED
    except Exception as exc:  # transport errors etc.: name, don't leak
        print(f"LIVE {args.probe}: ERROR {type(exc).__name__}: "
              f"{redact(exc, secret_values)}", file=sys.stderr)
        print("No record minted; claim ceiling unchanged.",
              file=sys.stderr)
        return EXIT_LIVE_FAILED

    check = validate_probe_record(record["kind"], record)
    if not check["valid"]:  # should be impossible; refuse anyway
        print(f"LIVE {args.probe}: minted record failed validation "
              f"{check['reasons']} -- refusing to emit it",
              file=sys.stderr)
        return EXIT_LIVE_FAILED
    print(f"LIVE {args.probe}: VERIFIED -- {redact(verdict, secret_values)}")
    print(f"Fresh for {FRESH_SECONDS[record['kind']]}s; unlocks: "
          f"{PROBES[args.probe]['unlocks']}")
    print(json.dumps(record, indent=2, sort_keys=True))
    if args.out:
        merge_record(args.out, record)
        print(f"Merged into {args.out} -- feed it to: python -m "
              f"nomorals.capability_ladder live-proof --json-file "
              f"{args.out}")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
