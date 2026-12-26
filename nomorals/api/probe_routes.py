"""Deployment probe endpoints: sparks / buttons / start-bot / media.

Wave 31.  Wave 30 shipped the live-proof probes
(``scripts/probe_live_proof.py`` + ``git history``)
and named the debt plainly: the deployment-side endpoints those
probes call did not exist, so ``--live`` failed truthfully with
404.  This module is that deployment side, code-side only —
registering it proves nothing live.  The claim ceiling stays
wherever the ladder's fresh probe records put it; these endpoints
never mint, imply, or widen a live claim, and an endpoint that
acks without the real pass / card / ``/start`` wait behind it
would be a false claim, so unwired runners answer 503 and say so.

Contract (exactly what ``probe_live_proof.py`` expects; acks are
counts/flags only — never member identities, never card bodies,
never phone numbers, whatever the runner returns):

* ``POST /probe/sparks`` — body
  ``{"probe": "sparks-exactly-once", "probe_event_id": "..."}``.
  First call runs the sparks passes via the injected runner
  (first pass + fresh re-tick leg over the test group and its
  twin-surface keys, ephemeral leg counted) and acks
  ``triggered, aggregate_summaries, duplicates,
  own_account_bulk_dm, phone_exposed, pending_queued,
  start_bot_button, personal_cards_sent, ephemeral_cards_sent,
  ready_members, twin_groups_ticked, retick_performed,
  retick_new_sends, claim_scope``.  Aggregate expectation is
  coverage-aware: 1 when someone is uncovered, 0 when every
  ready member was reached personally.  The identical
  ``probe_event_id`` again is an in-process cache replay,
  labelled ``evidence=endpoint_cache_replay_not_retick`` —
  it is NOT ledger evidence; the re-tick leg is.
* ``POST /probe/buttons`` — body
  ``{"probe": "whatsapp-buttons", "kinds": ["quick_reply",
  "list"]}``.  Acks ``sent, render, route, tap_received,
  dispatched_once, duplicate_dispatches`` (plus optional
  ``kind_tapped``).  A numbered-text fallback acks honestly with
  ``ok=false`` — the fallback working is not buttons working.
* ``POST /probe/start-bot`` — body ``{"probe":
  "sparks-start-bot", "phase": "await_start"}`` then
  ``"await_start_again"``.  Acks ``bypass_attempted,
  start_received, deep_link_valid, pending_delivered,
  menu_dispatched``.  There is no bypass leg: a runner reporting
  ``bypass_attempted=true`` fails the probe loudly and aborts the
  cycle.  Phases are a state machine — ``await_start_again``
  without a successful ``await_start`` in this process is 409,
  and a second phase that never saw a ``/start`` is non-200, so
  ``pending_delivered=0`` alone can never mint the proof.
* ``POST /probe/media`` — body ``{"probe": "media-legs"}``
  (optional ``idempotency_key``).  Runs the generation /
  download / TTS / STT legs via the injected runner
  (:mod:`nomorals.api.media_probe`) and acks per-leg
  ``verdict`` (ok/failed/unknown), measured ``bytes`` and
  ``sha256``.  Overall ``ok`` requires every leg ok with
  measured bytes + hash; any unknown leg acks
  ``verdict=inconclusive, ok=false`` — an unwired backend
  can never ride a green media claim.

Auth: never public.  The owner bearer works, and each probe also
accepts a dedicated bearer from deployment env — the same env
names the probe script reads (``LIVE_PROOF_SPARKS_BEARER``,
``LIVE_PROOF_BUTTONS_BEARER``, ``LIVE_PROOF_START_BOT_BEARER``,
``LIVE_PROOF_MEDIA_BEARER``) —
installed at registration as a scoped principal
(``probe-sparks`` / ``probe-buttons`` / ``probe-start-bot`` /
``probe-media``)
holding only the capabilities that probe needs.  A probe bearer
opens only its own endpoint (handler checks the principal name,
not just the capability), so the script never needs the owner
token.  The bounded tokenless-local principal holds neither the
capabilities nor a probe name and is refused.  Bearer values are
never stored in records, acks, or wiring state — only whether
each env name was configured.

Exactly-once: sparks dedupes on ``probe_event_id`` (bounded
cache, 1h TTL; the notification ledger below the runner is the
durable exactly-once, this cache is the replay guard).  Buttons
dedupes on a caller-supplied ``idempotency_key`` when present;
without one each POST is a deliberate new card.  Start-bot
dedupes by cycle: a completed ``await_start_again`` replays its
ack instead of waiting for (and possibly re-delivering on)
another ``/start``.  One in-flight run per probe — a concurrent
call is 409, never queued or raced.  A minimum interval between
executed sparks/buttons runs (default 5s,
``NM_PROBE_MIN_INTERVAL_S``, 0 disables) keeps a retry loop from
spamming the group / Stephanie; deduped replays bypass it, so
the contract's immediate identical re-trigger is never throttled.
Start-bot has no interval: its state machine plus the human tap
is the guard, and the second phase must follow the first at once.

Honest failures: not-executed outcomes are non-200 with a
secret-free shape — 400 invalid request (wrong probe name,
unknown fields, bad kinds/phase/event id: this surface can never
become a general send-anything endpoint), 403 wrong principal,
409 in flight / phase out of order / second start not observed,
429 minimum interval, 503 runner not wired.  A runner exception
or a malformed/incoherent runner ack is 502 with the exception
*type* / offending *field name* only and no counts invented —
delivery is unknown, and a same-key retry replays that verdict
instead of resending.  An executed probe whose outcome failed
(duplicates > 0, numbered render, nothing delivered) is 200 with
``ok=false`` and a named ``error_code``; the campaign script
checks every field itself and mints nothing on any of these.

Runner seams (fake transports in tests, real runtime in the
deployment; resolved per request so async adapter pairing can
attach after the API starts): explicit kwargs to
:func:`register_probe_routes`, else ``sparks_probe`` /
``buttons_probe`` / ``start_bot_probe`` / ``media_probe`` (or the
``deployment_*_probe`` spellings) on the context or its
``partner_runtime`` / ``runtime``.  Runner contracts::

    sparks_runner(probe_event_id, timeout_s) -> mapping | object
        triggered, aggregate_summaries, duplicates,
        own_account_bulk_dm, phone_exposed, pending_queued,
        start_bot_button, personal_cards_sent,
        ephemeral_cards_sent, ready_members, twin_groups_ticked,
        retick_performed, retick_new_sends, unresolved_sends,
        stand_down_already_delivered
    buttons_runner(kinds: tuple[str, ...], timeout_s)
        sent, render, route, tap_received, dispatched_once,
        duplicate_dispatches, kinds_tapped (every requested kind
        tapped for ok), kind_blocks, unresolved_sends,
        dispatch_scope=probe_handler_registry,
        runtime_dispatch_proven=false [, kind_tapped]
    start_bot_runner(phase, timeout_s)
        bypass_attempted_by_runner,
        bypass_observed_deployment_wide="unknown",
        start_received, deep_link_valid, pending_delivered,
        menu_dispatched, unresolved_sends
    media_runner(timeout_s)
        legs: {generation|download|tts|stt:
               {verdict: ok|failed|unknown, bytes, sha256
                [, error_code]}}

Counts must be real ints (bools/floats/strings are malformed,
never coerced into a claim) and flags real bools; extra runner
fields are dropped, so identities or card text a runner returns
cannot ride the ack out.  ``timeout_s`` defaults to 25 (under
the probe script's 30s transport timeout; a tap that takes
longer fails honestly and the probe is re-run), max 120.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import threading
import time
from collections.abc import Callable, Mapping
from typing import Any

from ..core.policy import Capability

__all__ = [
    "PROBE_SPECS",
    "ProbeState",
    "register_probe_routes",
]

# v2 (claim 3, the one coordinated A+B ack bump): every ack
# carries a verdict enum (ok/failed/unresolved/inconclusive),
# sparks acks carry unresolved/stand-down counts, buttons acks
# carry per-kind blocks, start-bot bypass is scoped
# (by_runner + deployment-wide unknown).  Old-shape runner
# results are malformed, never ok.
SCHEMA = "nomorals.probe/v2"
#: D9 additive marker: this deployment's send path carries
#: structured SendVerdict; minting requires it (fail-closed
#: mixed deploy).  Additive in v2 — counts unchanged.
SEND_VERDICTS = "structured-v1"

_TOKEN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_EVENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$")
_RENDER_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")

_DEFAULT_TIMEOUT_S = 25.0
_MAX_TIMEOUT_S = 120.0
_DEDUPE_TTL_S = 3600.0
_DEDUPE_MAX = 128
_RECORDS_MAX = 64

_BUTTON_KINDS = ("quick_reply", "list")
_BUTTON_ROUTES = ("baileys", "whatsmeow", "cloud")
_START_PHASES = ("await_start", "await_start_again")

#: Per-probe wiring: path, campaign probe name, bearer env (the
#: same names scripts/probe_live_proof.py reads), scoped principal
#: name, capabilities that principal holds, runner attribute names
#: looked up on the context (in order).
PROBE_SPECS: dict[str, dict[str, Any]] = {
    "sparks": {
        "path": "/probe/sparks",
        "probe": "sparks-exactly-once",
        "bearer_env": "LIVE_PROOF_SPARKS_BEARER",
        "principal": "probe-sparks",
        "capabilities": (Capability.SOCIAL_POST, Capability.SOCIAL_DM),
        "runner_attrs": ("sparks_probe", "deployment_sparks_probe",
                         "probe_sparks"),
    },
    "buttons": {
        "path": "/probe/buttons",
        "probe": "whatsapp-buttons",
        "bearer_env": "LIVE_PROOF_BUTTONS_BEARER",
        "principal": "probe-buttons",
        "capabilities": (Capability.SOCIAL_DM,),
        "runner_attrs": ("buttons_probe", "deployment_buttons_probe",
                         "whatsapp_buttons_probe", "probe_buttons"),
    },
    "start-bot": {
        "path": "/probe/start-bot",
        "probe": "sparks-start-bot",
        "bearer_env": "LIVE_PROOF_START_BOT_BEARER",
        "principal": "probe-start-bot",
        "capabilities": (Capability.SOCIAL_DM,),
        "runner_attrs": ("start_bot_probe",
                         "deployment_start_bot_probe",
                         "sparks_start_bot_probe", "probe_start_bot"),
    },
    "media": {
        "path": "/probe/media",
        "probe": "media-legs",
        "bearer_env": "LIVE_PROOF_MEDIA_BEARER",
        "principal": "probe-media",
        "capabilities": (Capability.MEDIA, Capability.NET_DOWNLOAD),
        "runner_attrs": ("media_probe", "deployment_media_probe",
                         "probe_media"),
    },
}


def _min_interval_s(env: Mapping[str, str]) -> float:
    try:
        return max(0.0, float(
            env.get("NM_PROBE_MIN_INTERVAL_S", "5") or 0))
    except (TypeError, ValueError):
        return 5.0


class _Malformed(Exception):
    """Runner ack missing/invalid field; carries the field name only."""

    def __init__(self, field: str) -> None:
        super().__init__(field)
        self.field = field


class ProbeState:
    """Exactly-once + secret-free record state for the probes.

    Holds only counts, flags, timestamps, named error codes and
    dedupe-key hashes — never a card body, identity, phone, or
    bearer value.  One in-flight run per probe; completed dedupe
    keys replay their cached verdict inside the TTL.
    """

    def __init__(self, *, clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._wall = wall
        self.lock = threading.Lock()
        self._in_flight: set[str] = set()
        self._last_run: dict[tuple[str, str], float] = {}
        self._completed: dict[tuple[str, str],
                              tuple[float, int, dict[str, Any]]] = {}
        self.records: list[dict[str, Any]] = []
        # Start-bot cycle: "" -> "awaiting_again" -> "complete".
        self.start_stage = ""
        self.start_first_ack: dict[str, Any] | None = None
        self.start_second_ack: dict[str, Any] | None = None
        self.start_updated_at = 0.0

    # -- generic claim/finish -------------------------------------

    def _cached(self, probe: str, key: str,
                ) -> tuple[int, dict[str, Any]] | None:
        if not key:
            return None
        entry = self._completed.get((probe, key))
        if entry is None:
            return None
        finished_at, status, ack = entry
        if self._clock() - finished_at <= _DEDUPE_TTL_S:
            return status, dict(ack)
        del self._completed[(probe, key)]
        return None

    def claim(self, probe: str, dedupe_key: str, interval_key: str,
              min_interval_s: float,
              ) -> tuple[str, Any]:
        """Claim the run slot for ``probe``.

        Returns ``("run", None)``, ``("deduped", (status, ack))``,
        ``("in_flight", None)`` or ``("too_soon", retry_after_s)``.
        Dedupe is checked first: a replay sends nothing, so the
        minimum-interval guard must never throttle it.
        """
        now = self._clock()
        with self.lock:
            cached = self._cached(probe, dedupe_key)
            if cached is not None:
                return "deduped", cached
            if probe in self._in_flight:
                return "in_flight", None
            last = self._last_run.get((probe, interval_key))
            if (min_interval_s > 0 and last is not None
                    and now - last < min_interval_s):
                return "too_soon", round(
                    min_interval_s - (now - last), 3)
            self._in_flight.add(probe)
            return "run", None

    def finish(self, probe: str, dedupe_key: str, interval_key: str,
               status: int, ack: Mapping[str, Any], *,
               executed: bool, cache: bool = True) -> None:
        now = self._clock()
        with self.lock:
            self._in_flight.discard(probe)
            if executed:
                self._last_run[(probe, interval_key)] = now
                self._record(probe, dedupe_key, status, ack)
            if dedupe_key and cache:
                self._completed[(probe, dedupe_key)] = (
                    now, status, dict(ack))
                while len(self._completed) > _DEDUPE_MAX:
                    oldest = min(self._completed,
                                 key=lambda k: self._completed[k][0])
                    del self._completed[oldest]

    def abandon(self, probe: str) -> None:
        """Release the slot without recording (a BaseException out
        of the runner must never wedge the endpoint)."""
        with self.lock:
            self._in_flight.discard(probe)

    def in_flight(self, probe: str) -> bool:
        with self.lock:
            return probe in self._in_flight

    def _record(self, probe: str, dedupe_key: str, status: int,
                ack: Mapping[str, Any]) -> None:
        # Whitelist: counts/flags/named codes only, whatever the
        # ack carried.  The dedupe key is caller-chosen; store its
        # hash so records stay free of anything embedded in it.
        record: dict[str, Any] = {
            "probe": PROBE_SPECS[probe]["probe"],
            "checked_at": self._wall(),
            "status": status,
            "ok": ack.get("ok") is True,
            "error_code": str(ack.get("error_code") or ""),
            "dedupe_key_sha256": (
                hashlib.sha256(dedupe_key.encode()).hexdigest()
                if dedupe_key else ""),
        }
        for field in ("aggregate_summaries", "duplicates",
                      "own_account_bulk_dm", "pending_queued",
                      "personal_cards_sent", "ephemeral_cards_sent",
                      "ready_members", "twin_groups_ticked",
                      "retick_new_sends", "duplicate_dispatches",
                      "pending_delivered", "new_sends"):
            value = ack.get(field)
            if isinstance(value, int) and not isinstance(value, bool):
                record[field] = value
        for field in ("render", "route"):
            value = str(ack.get(field) or "")
            if _RENDER_RE.match(value):
                record[field] = value
        self.records.append(record)
        del self.records[:-_RECORDS_MAX]


# ── runner-result normalisation (counts only, no laundering) ─────

def _field(result: Any, name: str, default: Any = None) -> Any:
    if isinstance(result, Mapping):
        return result.get(name, default)
    return getattr(result, name, default)


def _req_bool(result: Any, name: str) -> bool:
    value = _field(result, name)
    if not isinstance(value, bool):
        raise _Malformed(name)
    return value


def _req_int(result: Any, name: str) -> int:
    value = _field(result, name)
    if not isinstance(value, int) or isinstance(value, bool) \
            or value < 0:
        raise _Malformed(name)
    return value


def _opt_int(result: Any, name: str) -> int | None:
    value = _field(result, name)
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) \
            or value < 0:
        raise _Malformed(name)
    return value


def _sparks_ack(result: Any, latency_ms: float) -> dict[str, Any]:
    triggered = _req_bool(result, "triggered")
    summaries = _req_int(result, "aggregate_summaries")
    duplicates = _req_int(result, "duplicates")
    bulk = _req_int(result, "own_account_bulk_dm")
    phone_exposed = _req_bool(result, "phone_exposed")
    pending = _req_int(result, "pending_queued")
    start_button = _req_bool(result, "start_bot_button")
    # Wave-86 breaker F1/F2: these legs are REQUIRED evidence,
    # not optional decoration.  A runner that cannot count the
    # ephemeral leg, tick twin keys, or perform a fresh re-tick
    # cannot mint an exactly-once ack from this endpoint.
    personal = _req_int(result, "personal_cards_sent")
    ephemeral = _req_int(result, "ephemeral_cards_sent")
    ready = _req_int(result, "ready_members")
    twins = _req_int(result, "twin_groups_ticked")
    retick = _req_bool(result, "retick_performed")
    retick_sends = _req_int(result, "retick_new_sends")
    # Claim 3: classification counts are required evidence.  A
    # runner that cannot classify suppression before ok cannot
    # mint an exactly-once ack from this endpoint.
    unresolved = _req_int(result, "unresolved_sends")
    stand_down = _req_int(result, "stand_down_already_delivered")
    if not triggered and (summaries or duplicates or bulk or pending
                          or personal or ephemeral or retick_sends):
        # Sends reported for a pass that never triggered are
        # incoherent; no reading of this ack is safe to relay.
        raise _Malformed("triggered")
    if ready and personal + ephemeral > ready:
        # More personal cards than ready members is a duplicate
        # fan-out the duplicates count failed to name.
        raise _Malformed("personal_cards_sent")
    # Coverage-aware aggregate (wave-63 semantics): the aggregate
    # is a door for uncovered members.  Exactly one is right
    # when someone is uncovered; zero is right when everyone
    # ready was reached personally and nothing queued.  Zero
    # with nobody reached proves nothing and fails.
    covered_all = bool(ready and pending == 0
                       and personal + ephemeral >= ready)
    aggregate_ok = summaries == 1 or (summaries == 0 and covered_all)
    delivered_any = bool(summaries or personal or ephemeral)
    ok = (triggered and aggregate_ok and duplicates == 0
          and bulk == 0 and not phone_exposed
          and retick and retick_sends == 0
          and unresolved == 0 and delivered_any
          and (pending == 0 or start_button))
    # Verdict enum: unresolved beats failed (the message may
    # have landed; exactly-once is unproven either way);
    # stand-down with nothing delivered by this probe is
    # inconclusive, never ok.
    verdict = ("ok" if ok else
               "unresolved" if unresolved else
               "inconclusive" if stand_down and not delivered_any
               else "failed")
    ack: dict[str, Any] = {
        "ok": ok,
        "verdict": verdict,
        "probe": "sparks-exactly-once",
        "schema": SCHEMA,
        "send_verdicts": SEND_VERDICTS,
        "triggered": triggered,
        "aggregate_summaries": summaries,
        "duplicates": duplicates,
        "own_account_bulk_dm": bulk,
        "phone_exposed": phone_exposed,
        "pending_queued": pending,
        "start_bot_button": start_button,
        "personal_cards_sent": personal,
        "ephemeral_cards_sent": ephemeral,
        "ready_members": ready,
        "twin_groups_ticked": twins,
        "retick_performed": retick,
        "retick_new_sends": retick_sends,
        "unresolved_sends": unresolved,
        "stand_down_already_delivered": stand_down,
        # Legs actually exercised, built here from counts —
        # never runner free text.  twin=0 narrows the claim in
        # the ack itself instead of silently implying it.
        "claim_scope": (
            "fresh_retick+ephemeral_counted"
            + ("+twin_keys" if twins else ";no_twin_key_found")),
        "deduped": False,
        "latency_ms": round(latency_ms, 1),
    }
    if not ok:
        ack["error_code"] = (
            "delivery_unresolved" if unresolved else
            "already_delivered_before_probe"
            if verdict == "inconclusive" else
            "phone_exposed" if phone_exposed else
            "own_account_bulk_dm" if bulk else
            "duplicates" if duplicates else
            "not_triggered" if not triggered else
            "retick_not_performed" if not retick else
            "retick_sent_again" if retick_sends else
            "aggregate_summaries_not_one" if not aggregate_ok else
            "start_bot_button_missing" if pending and not start_button
            else "not_triggered")
    return ack


def _buttons_ack(result: Any, kinds: tuple[str, ...],
                 latency_ms: float) -> dict[str, Any]:
    sent = _req_bool(result, "sent")
    render = _field(result, "render")
    if not isinstance(render, str) or not _RENDER_RE.match(render):
        raise _Malformed("render")
    route = _field(result, "route")
    if route is None:
        route = ""
    if not isinstance(route, str):
        raise _Malformed("route")
    tap = _req_bool(result, "tap_received")
    dispatched = _req_bool(result, "dispatched_once")
    dup = _req_int(result, "duplicate_dispatches")
    kind_tapped = _field(result, "kind_tapped")
    if kind_tapped is not None and kind_tapped not in _BUTTON_KINDS:
        raise _Malformed("kind_tapped")
    kinds_tapped = _field(result, "kinds_tapped")
    if kinds_tapped is None:
        kinds_tapped = [kind_tapped] if kind_tapped else []
    if (not isinstance(kinds_tapped, (list, tuple))
            or any(k not in _BUTTON_KINDS for k in kinds_tapped)
            or len(set(kinds_tapped)) != len(kinds_tapped)):
        raise _Malformed("kinds_tapped")
    kinds_tapped = list(kinds_tapped)
    # The probe pre-empts runtime dispatch by design; the ack
    # must carry that narrowing, fixed here, not runner text.
    dispatch_scope = _field(result, "dispatch_scope")
    if dispatch_scope is None:
        dispatch_scope = "probe_handler_registry"
    if dispatch_scope != "probe_handler_registry":
        raise _Malformed("dispatch_scope")
    runtime_proven = _field(result, "runtime_dispatch_proven")
    if runtime_proven is None:
        runtime_proven = False
    if runtime_proven is not False:
        # This endpoint can never ack runtime-menu dispatch:
        # the observer claims the tap before the runtime hook.
        raise _Malformed("runtime_dispatch_proven")
    # tap with top-level sent=false is coherent per-kind: one
    # kind delivered+tapped, its sibling suppressed (claim 3).
    # kind_blocks below carries the per-kind truth.
    if dispatched and not tap:
        raise _Malformed("dispatched_once")
    if kind_tapped is not None and not tap:
        raise _Malformed("kind_tapped")
    unresolved = _req_int(result, "unresolved_sends")
    kind_blocks_raw = _field(result, "kind_blocks")
    if not isinstance(kind_blocks_raw, Mapping):
        raise _Malformed("kind_blocks")
    kind_blocks: dict[str, Any] = {}
    for kind_name, block in kind_blocks_raw.items():
        if kind_name not in _BUTTON_KINDS \
                or not isinstance(block, Mapping):
            raise _Malformed("kind_blocks")
        classification = block.get("classification")
        if not isinstance(classification, str) \
                or not re.match(
                    r"^(delivered|failed|delivery_unknown|queued"
                    r"|suppressed:[a-z][a-z0-9_]{0,63})$",
                    classification):
            raise _Malformed("kind_blocks.classification")
        block_render = block.get("render")
        if block_render is None:
            block_render = ""
        # Empty render is the suppressed/never-sent shape; any
        # non-empty render must be a named form, never free
        # text a hostile runner can launder into the ack.
        if not isinstance(block_render, str) or (
                block_render
                and not _RENDER_RE.match(block_render)):
            raise _Malformed("kind_blocks.render")
        kind_blocks[kind_name] = {
            "sent": _req_bool(block, "sent"),
            "classification": classification,
            "render": block_render,
            "tap_received": _req_bool(block, "tap_received"),
            "dispatched_once": _req_bool(
                block, "dispatched_once"),
        }
        # A suppressed/unresolved card can never read sent.
        if classification != "delivered" \
                and kind_blocks[kind_name]["sent"]:
            raise _Malformed("kind_blocks.sent")
    if set(kind_blocks) != set(kinds):
        raise _Malformed("kind_blocks")
    # Unresolved count is derived evidence, not runner say-so:
    # it must equal the blocks classified unresolved
    # (delivery_unknown/queued, or suppressed for any reason
    # other than already_delivered stand-down).
    derived_unresolved = sum(
        1 for b in kind_blocks.values()
        if b["classification"] in ("delivery_unknown", "queued")
        or (b["classification"].startswith("suppressed:")
            and b["classification"]
            != "suppressed:already_delivered"))
    if unresolved != derived_unresolved:
        raise _Malformed("unresolved_sends")
    if tap and not any(b["sent"] for b in kind_blocks.values()):
        raise _Malformed("tap_received")
    route_known = route in _BUTTON_ROUTES
    # One tap covers only its own kind: every requested kind
    # must have been tapped for an ok ack.
    all_kinds_tapped = set(kinds_tapped) >= set(kinds)
    ok = (sent and render == "native" and route_known and tap
          and dispatched and dup == 0 and all_kinds_tapped
          and unresolved == 0
          and all(b["sent"] and b["tap_received"]
                  and b["dispatched_once"]
                  for b in kind_blocks.values()))
    # Stand-down alignment with sparks: already_delivered
    # with nothing delivered by this probe is inconclusive,
    # never ok and never a plain failure.
    stand_down = any(
        b["classification"] == "suppressed:already_delivered"
        for b in kind_blocks.values())
    delivered_any = any(b["sent"] for b in kind_blocks.values())
    verdict = ("ok" if ok else
               "unresolved" if unresolved else
               "inconclusive" if stand_down and not delivered_any
               else "failed")
    ack: dict[str, Any] = {
        "ok": ok,
        "verdict": verdict,
        "probe": "whatsapp-buttons",
        "schema": SCHEMA,
        "send_verdicts": SEND_VERDICTS,
        "sent": sent,
        "render": render,
        # An unnamed/unknown route promotes no cell; relay only a
        # route the contract recognises.
        "route": route if route_known else "",
        "kinds_requested": list(kinds),
        "tap_received": tap,
        "dispatched_once": dispatched,
        "duplicate_dispatches": dup,
        "kinds_tapped": kinds_tapped,
        "kind_blocks": kind_blocks,
        "unresolved_sends": unresolved,
        "dispatch_scope": dispatch_scope,
        "runtime_dispatch_proven": False,
        "deduped": False,
        "latency_ms": round(latency_ms, 1),
    }
    if kind_tapped is not None:
        ack["kind_tapped"] = kind_tapped
    if not ok:
        ack["error_code"] = (
            "delivery_unresolved" if unresolved else
            "already_delivered_before_probe"
            if verdict == "inconclusive" else
            "not_sent" if not sent else
            "render_not_native" if render != "native" else
            "route_unknown" if not route_known else
            "tap_not_received" if not tap else
            "kinds_not_all_tapped" if not all_kinds_tapped else
            "duplicate_dispatches" if dup else
            "not_dispatched_once")
    return ack


def _start_bot_ack(result: Any, phase: str,
                   latency_ms: float) -> dict[str, Any]:
    bypass = _req_bool(result, "bypass_attempted_by_runner")
    bypass_wide = _field(result,
                         "bypass_observed_deployment_wide")
    if bypass_wide != "unknown":
        # No trustworthy deployment-wide observation seam exists
        # yet; claiming observed/false would launder runner
        # scope into a deployment claim.
        raise _Malformed("bypass_observed_deployment_wide")
    unresolved = _req_int(result, "unresolved_sends")
    start_received = _req_bool(result, "start_received")
    deep_link_valid = _req_bool(result, "deep_link_valid")
    delivered = _req_int(result, "pending_delivered")
    menu = _req_bool(result, "menu_dispatched")
    if delivered and not start_received:
        raise _Malformed("pending_delivered")
    if menu and not start_received:
        raise _Malformed("menu_dispatched")
    if phase == "await_start":
        ok = (not bypass and start_received and deep_link_valid
              and delivered >= 1 and menu and unresolved == 0)
    else:
        ok = (not bypass and start_received and deep_link_valid
              and delivered == 0 and menu and unresolved == 0)
    verdict = ("ok" if ok else
               "unresolved" if unresolved else "failed")
    ack: dict[str, Any] = {
        "ok": ok,
        "verdict": verdict,
        "probe": "sparks-start-bot",
        "schema": SCHEMA,
        "send_verdicts": SEND_VERDICTS,
        "phase": phase,
        "bypass_attempted_by_runner": bypass,
        "bypass_observed_deployment_wide": bypass_wide,
        "unresolved_sends": unresolved,
        "start_received": start_received,
        "deep_link_valid": deep_link_valid,
        "pending_delivered": delivered,
        "menu_dispatched": menu,
        "deduped": False,
        "latency_ms": round(latency_ms, 1),
    }
    if not ok:
        ack["error_code"] = (
            "bypass_attempted" if bypass else
            "delivery_unresolved" if unresolved else
            "start_not_received" if not start_received else
            "deep_link_invalid" if not deep_link_valid else
            "pending_not_delivered"
            if phase == "await_start" and delivered < 1 else
            "pending_redelivered" if delivered else
            "menu_not_dispatched")
    return ack


_MEDIA_LEGS = ("generation", "download", "tts", "stt")
_MEDIA_VERDICTS = ("ok", "failed", "unknown")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_ERROR_CODE_RE = re.compile(r"^[a-z][a-z0-9_:]{0,63}$")


def _media_ack(result: Any, latency_ms: float) -> dict[str, Any]:
    """Strict media ack: exactly the four legs, each verdict
    ok/failed/unknown with measured bytes + sha256.  An ok leg
    without measured bytes and a real hash is malformed, never
    laundered; any unknown leg makes the whole probe
    inconclusive (ok=false), so an unwired generation /
    download / TTS / STT backend can never mint green."""
    legs_raw = _field(result, "legs")
    if not isinstance(legs_raw, Mapping) \
            or set(legs_raw) != set(_MEDIA_LEGS):
        raise _Malformed("legs")
    legs: dict[str, Any] = {}
    for name in _MEDIA_LEGS:
        raw = legs_raw[name]
        verdict = _field(raw, "verdict")
        if verdict not in _MEDIA_VERDICTS:
            raise _Malformed(f"legs.{name}.verdict")
        byte_count = _req_int(raw, "bytes")
        digest = _field(raw, "sha256")
        if not isinstance(digest, str) \
                or (digest and not _SHA256_RE.match(digest)):
            raise _Malformed(f"legs.{name}.sha256")
        if verdict == "ok" and (byte_count < 1 or not digest):
            raise _Malformed(f"legs.{name}.bytes")
        leg: dict[str, Any] = {"verdict": verdict,
                               "bytes": byte_count,
                               "sha256": digest}
        error_code = _field(raw, "error_code")
        if error_code:
            if not isinstance(error_code, str) \
                    or not _ERROR_CODE_RE.match(error_code):
                raise _Malformed(f"legs.{name}.error_code")
            leg["error_code"] = error_code
        legs[name] = leg
    verdicts = [legs[name]["verdict"] for name in _MEDIA_LEGS]
    ok = all(v == "ok" for v in verdicts)
    verdict = ("ok" if ok else
               "inconclusive" if "unknown" in verdicts else "failed")
    ack: dict[str, Any] = {
        "ok": ok,
        "verdict": verdict,
        "probe": "media-legs",
        "schema": SCHEMA,
        "legs": legs,
        "deduped": False,
        "latency_ms": round(latency_ms, 1),
    }
    if not ok:
        first_bad = next(name for name in _MEDIA_LEGS
                         if legs[name]["verdict"] != "ok")
        ack["error_code"] = (
            f"media_leg_{legs[first_bad]['verdict']}:{first_bad}")
    return ack


def _failure_ack(probe: str, error_code: str,
                 detail: str) -> dict[str, Any]:
    return {"ok": False, "verdict": "failed",
            "probe": PROBE_SPECS[probe]["probe"],
            "schema": SCHEMA, "send_verdicts": SEND_VERDICTS,
            "error_code": error_code,
            "error": detail, "deduped": False}


# ── auth: dedicated bearer env -> scoped principal ───────────────

def _install_bearer_principals(
        server: Any, env: Mapping[str, str]) -> dict[str, bool]:
    """Install each configured probe bearer as a scoped principal.

    Returns ``{probe: bearer_env_configured}`` (booleans only; the
    values never leave this function).  A bearer equal to the
    owner token needs no principal — it already resolves to the
    owner.  The same value configured for several probes merges
    into one principal whose name lists every probe it opens, so
    reuse is explicit in the name, never a silent widening.  A
    value colliding with an unrelated operator principal is left
    alone: that principal keeps its identity and the handler's
    name check refuses it, rather than this module hijacking or
    renaming an operator credential.
    """
    from ..core.policy import CapabilitySet
    from .server import Principal

    configured: dict[str, bool] = {}
    for probe, spec in PROBE_SPECS.items():
        token = str(env.get(spec["bearer_env"], "") or "").strip()
        configured[probe] = bool(token)
        if not token:
            continue
        owner_token = str(getattr(server, "token", "") or "")
        if owner_token and hmac.compare_digest(token, owner_token):
            continue
        principals = getattr(server, "principals", None)
        if not isinstance(principals, dict):
            continue
        existing = principals.get(token)
        grant = CapabilitySet.of(*spec["capabilities"])
        if existing is None:
            principals[token] = Principal(
                name=spec["principal"], grant=grant)
        elif all(part.startswith("probe-")
                 for part in existing.name.split("+")):
            names = existing.name.split("+")
            if spec["principal"] not in names:
                existing.name = "+".join(
                    sorted([*names, spec["principal"]]))
            existing.grant = existing.grant.union(grant)
    return configured


def _runner_from_context(context: Any,
                         attrs: tuple[str, ...],
                         ) -> Callable[..., Any] | None:
    for holder in (context, getattr(context, "partner_runtime", None),
                   getattr(context, "runtime", None)):
        if holder is None:
            continue
        for attr in attrs:
            runner = getattr(holder, attr, None)
            if callable(runner):
                return runner
    return None


# ── route registration ───────────────────────────────────────────

def register_probe_routes(
        server: Any, context: Any, *,
        sparks_runner: Callable[..., Any] | None = None,
        buttons_runner: Callable[..., Any] | None = None,
        start_bot_runner: Callable[..., Any] | None = None,
        media_runner: Callable[..., Any] | None = None,
        env: Mapping[str, str] | None = None,
        state: ProbeState | None = None) -> Any:
    """Register ``POST /probe/sparks|buttons|start-bot|media``.

    Authenticated by the server's normal bearer resolution (never
    ``public=True``) plus the dedicated per-probe bearer envs and
    capability checks described in the module docstring.  Stashes
    the probe state on ``server.probe_state`` and secret-free
    wiring booleans on ``server.probe_wiring``.
    """
    from .server import _require_capability

    environ = os.environ if env is None else env
    # Idempotent: APIServer auto-registers on boot; a later explicit
    # registration (tests/deployment) updates runners/state in place
    # instead of colliding with the duplicate-route guard.
    if getattr(server, "_probe_registered", False):
        if state is not None:
            server.probe_state = state
        explicit = server._probe_explicit
        for key, runner in (("sparks", sparks_runner),
                            ("buttons", buttons_runner),
                            ("start-bot", start_bot_runner),
                            ("media", media_runner)):
            if runner is not None:
                explicit[key] = runner
        server._probe_env = environ
        configured = _install_bearer_principals(server, environ)
        for probe, spec in PROBE_SPECS.items():
            server.probe_wiring[probe]["bearer_env_configured"] = \
                configured[probe]
            server.probe_wiring[probe][
                "runner_wired_at_registration"] = \
                explicit[probe] is not None
        return server.probe_state
    probe_state = state if state is not None else ProbeState()
    server.probe_state = probe_state
    bearer_configured = _install_bearer_principals(server, environ)
    explicit = {"sparks": sparks_runner, "buttons": buttons_runner,
                "start-bot": start_bot_runner, "media": media_runner}
    server._probe_explicit = explicit
    server._probe_registered = True
    server._probe_env = environ

    def _runner(probe: str) -> Callable[..., Any] | None:
        # Resolved per request: the runtime may attach its runner
        # after the API server starts (adapter pairing is async).
        if explicit[probe] is not None:
            return explicit[probe]
        return _runner_from_context(
            context, PROBE_SPECS[probe]["runner_attrs"])

    server.probe_wiring = {
        probe: {
            "path": spec["path"],
            "bearer_env": spec["bearer_env"],
            "bearer_env_configured": bearer_configured[probe],
            "runner_wired_at_registration": _runner(probe) is not None,
        }
        for probe, spec in PROBE_SPECS.items()
    }

    def _authorize(probe: str) -> tuple[int, dict[str, Any]] | None:
        """Capability + principal-name gate; None means proceed.

        Capability first (403 via CapabilityDenied), then the name
        check: only the owner or this probe's dedicated bearer
        principal may trigger it — a general social.dm principal
        or another probe's bearer may not.
        """
        spec = PROBE_SPECS[probe]
        principal = server._current_principal()  # noqa: SLF001
        for capability in spec["capabilities"]:
            _require_capability(principal, capability)
        names = str(getattr(principal, "name", "") or "").split("+")
        if "owner" not in names and spec["principal"] not in names:
            return 403, _failure_ack(
                probe, "probe_principal_required",
                "this probe accepts only the owner bearer or its "
                f"dedicated {spec['bearer_env']} bearer; "
                "nothing was sent")
        return None

    def _parse(probe: str, body: Any, allowed: set[str],
               ) -> tuple[dict[str, Any] | None,
                          tuple[int, dict[str, Any]] | None,
                          float]:
        """Validate the envelope: object, exact probe name, no
        unknown fields, bounded timeout.  Returns
        ``(data, error_response, timeout_s)``."""
        data = body if isinstance(body, dict) else {}
        if not isinstance(body, dict) or \
                data.get("probe") != PROBE_SPECS[probe]["probe"]:
            return None, (400, _failure_ack(
                probe, "invalid_probe_request",
                "body must be an object with probe="
                f"{PROBE_SPECS[probe]['probe']!r}; nothing was sent")), 0.0
        unknown = sorted(str(k)[:64] for k in set(data) - allowed)
        if unknown:
            return None, (400, _failure_ack(
                probe, "invalid_probe_request",
                "unknown field(s) "
                + ", ".join(unknown[:8])
                + "; this endpoint runs exactly one named probe "
                  "and nothing else; nothing was sent")), 0.0
        raw_timeout = data.get("timeout_s", _DEFAULT_TIMEOUT_S)
        if isinstance(raw_timeout, bool) or \
                not isinstance(raw_timeout, (int, float)):
            return None, (400, _failure_ack(
                probe, "invalid_probe_request",
                "timeout_s must be a number; nothing was sent")), 0.0
        timeout_s = min(max(float(raw_timeout), 1.0), _MAX_TIMEOUT_S)
        return data, None, timeout_s

    def _claim_or_reply(probe: str, dedupe_key: str,
                        interval_key: str,
                        ) -> tuple[str, Any]:
        """claim() plus the standard 409/429 replies.  Deduped is
        returned to the caller: its replay shape is per-probe."""
        verdict, extra = server.probe_state.claim(
            probe, dedupe_key, interval_key, _min_interval_s(server._probe_env))
        if verdict == "in_flight":
            return verdict, (409, _failure_ack(
                probe, "probe_in_flight",
                "this probe is already running; retry after it "
                "completes (a dedupe key replays its verdict "
                "instead of resending)"))
        if verdict == "too_soon":
            ack = _failure_ack(
                probe, "probe_too_soon",
                "minimum interval between probe runs has not "
                "elapsed; nothing was sent")
            ack["retry_after_s"] = extra
            return verdict, (429, ack)
        return verdict, extra

    def _execute(probe: str, dedupe_key: str, interval_key: str,
                 runner: Callable[..., Any], args: tuple[Any, ...],
                 build_ack: Callable[[Any, float], dict[str, Any]],
                 *, cache: bool = True,
                 ) -> tuple[int, dict[str, Any]]:
        """Run the runner and normalise; the slot is already claimed.

        Runner exception / malformed ack -> 502, no counts
        invented, delivery unknown.  The verdict is cached under
        the dedupe key (when ``cache``) so a retry replays it
        instead of resending into the unknown.
        """
        started = time.monotonic()
        try:
            result = runner(*args)
        except Exception as exc:  # noqa: BLE001 - type only, no leak
            ack = _failure_ack(
                probe, "runner_error",
                f"probe runner raised {type(exc).__name__}; "
                "delivery unknown, no counts claimed")
            ack["delivery_unknown"] = True
            ack["latency_ms"] = round(
                (time.monotonic() - started) * 1000, 1)
            server.probe_state.finish(probe, dedupe_key, interval_key,
                               502, ack, executed=True, cache=cache)
            return 502, ack
        except BaseException:
            server.probe_state.abandon(probe)
            raise
        try:
            ack = build_ack(
                result, (time.monotonic() - started) * 1000)
        except _Malformed as exc:
            ack = _failure_ack(
                probe, "malformed_runner_ack",
                f"probe runner ack field {exc.field!r} is missing, "
                "mistyped, or incoherent; delivery unknown, no "
                "counts claimed")
            ack["delivery_unknown"] = True
            ack["latency_ms"] = round(
                (time.monotonic() - started) * 1000, 1)
            server.probe_state.finish(probe, dedupe_key, interval_key,
                               502, ack, executed=True, cache=cache)
            return 502, ack
        server.probe_state.finish(probe, dedupe_key, interval_key,
                           200, ack, executed=True, cache=cache)
        return 200, ack

    def _unwired(probe: str) -> tuple[int, dict[str, Any]]:
        return 503, _failure_ack(
            probe, "runner_not_wired",
            "no runner for this probe is wired in this deployment "
            "yet; nothing was sent and no round-trip is claimed")

    @server.route(
        "POST", "/probe/sparks",
        description="Sparks exactly-once deployment probe "
                    "(owner or LIVE_PROOF_SPARKS_BEARER): runs one "
                    "sparks pass for the probe event via the "
                    "injected runner and acks counts only; the "
                    "identical probe_event_id dedupes with "
                    "new_sends=0. 503 when no runner is wired.")
    def probe_sparks(body: dict[str, Any],
                     query: dict[str, str]) -> Any:
        denied = _authorize("sparks")
        if denied is not None:
            return denied
        data, error, timeout_s = _parse(
            "sparks", body, {"probe", "probe_event_id", "timeout_s"})
        if error is not None:
            return error
        event_id = data.get("probe_event_id")
        if not isinstance(event_id, str) \
                or not _EVENT_RE.match(event_id):
            return 400, _failure_ack(
                "sparks", "invalid_probe_request",
                "probe_event_id must be a short token; "
                "nothing was sent")
        runner = _runner("sparks")
        if runner is None:
            return _unwired("sparks")
        verdict, extra = _claim_or_reply("sparks", event_id, "run")
        if verdict == "deduped":
            status, cached = extra
            if status != 200:
                replay = dict(cached)
                replay["deduped"] = True
                return status, replay
            # The contract's second ack: this call triggered no
            # pass and sent nothing, by construction.  Labelled
            # for what it is — an in-process cache replay, NOT a
            # re-tick and NOT ledger evidence (breaker F1).  The
            # ledger stand-down evidence is the fresh re-tick leg
            # inside the first ack (retick_new_sends).
            replay = {
                "ok": cached.get("ok") is True,
                "verdict": cached.get("verdict", "failed"),
                "probe": "sparks-exactly-once",
                "schema": SCHEMA,
        "send_verdicts": SEND_VERDICTS,
                "triggered": False,
                "deduped": True,
                "new_sends": 0,
                "evidence": "endpoint_cache_replay_not_retick",
                "retick_new_sends": cached.get("retick_new_sends"),
                "claim_scope": cached.get("claim_scope", ""),
                "first_ok": cached.get("ok") is True,
            }
            if cached.get("error_code"):
                replay["error_code"] = cached["error_code"]
            return 200, replay
        if verdict != "run":
            return extra
        return _execute(
            "sparks", event_id, "run", runner,
            (event_id, timeout_s), _sparks_ack)

    @server.route(
        "POST", "/probe/buttons",
        description="WhatsApp native-buttons deployment probe "
                    "(owner or LIVE_PROOF_BUTTONS_BEARER): sends "
                    "one bound interactive card via the injected "
                    "runner, waits for the tap, acks render/route/"
                    "dispatch counts only; a numbered fallback "
                    "acks ok=false. 503 when no runner is wired.")
    def probe_buttons(body: dict[str, Any],
                      query: dict[str, str]) -> Any:
        denied = _authorize("buttons")
        if denied is not None:
            return denied
        data, error, timeout_s = _parse(
            "buttons", body,
            {"probe", "kinds", "timeout_s", "idempotency_key"})
        if error is not None:
            return error
        kinds = data.get("kinds")
        if not isinstance(kinds, list) or not kinds \
                or len(set(kinds)) != len(kinds) \
                or any(kind not in _BUTTON_KINDS for kind in kinds):
            return 400, _failure_ack(
                "buttons", "invalid_probe_request",
                "kinds must be a non-empty list drawn from "
                "['quick_reply', 'list'] without repeats; "
                "nothing was sent")
        key = data.get("idempotency_key", "")
        if not isinstance(key, str) or (key and not _TOKEN_RE.match(key)):
            return 400, _failure_ack(
                "buttons", "invalid_probe_request",
                "idempotency_key must be a short token; "
                "nothing was sent")
        runner = _runner("buttons")
        if runner is None:
            return _unwired("buttons")
        verdict, extra = _claim_or_reply("buttons", key, "run")
        if verdict == "deduped":
            status, cached = extra
            replay = dict(cached)
            replay["deduped"] = True
            return status, replay
        if verdict != "run":
            return extra
        kinds_tuple = tuple(kinds)
        return _execute(
            "buttons", key, "run", runner, (kinds_tuple, timeout_s),
            lambda result, latency: _buttons_ack(
                result, kinds_tuple, latency))

    @server.route(
        "POST", "/probe/start-bot",
        description="Start-bot pending-delivery deployment probe "
                    "(owner or LIVE_PROOF_START_BOT_BEARER): "
                    "phase await_start then await_start_again via "
                    "the injected runner, counts only, "
                    "bypass_attempted_by_runner must be false; "
                    "phases are "
                    "state-machined and a completed second phase "
                    "replays instead of re-delivering. 503 when "
                    "no runner is wired.")
    def probe_start_bot(body: dict[str, Any],
                        query: dict[str, str]) -> Any:
        denied = _authorize("start-bot")
        if denied is not None:
            return denied
        data, error, timeout_s = _parse(
            "start-bot", body, {"probe", "phase", "timeout_s"})
        if error is not None:
            return error
        phase = data.get("phase")
        if phase not in _START_PHASES:
            return 400, _failure_ack(
                "start-bot", "invalid_probe_request",
                "phase must be 'await_start' or "
                "'await_start_again'; nothing was sent")
        runner = _runner("start-bot")
        if runner is None:
            return _unwired("start-bot")

        # Phase gate + slot claim, atomically: the state machine
        # is the exactly-once here, so no dedupe/interval keys.
        now = server.probe_state._clock()  # noqa: SLF001 - same module
        with server.probe_state.lock:
            stage = server.probe_state.start_stage
            fresh = now - server.probe_state.start_updated_at <= _DEDUPE_TTL_S
            if phase == "await_start_again" and stage == "complete" \
                    and fresh and server.probe_state.start_second_ack:
                replay = dict(server.probe_state.start_second_ack)
                replay["deduped"] = True
                return 200, replay
            if phase == "await_start" and stage == "awaiting_again" \
                    and fresh:
                return 409, _failure_ack(
                    "start-bot", "phase_out_of_order",
                    "await_start already completed in this cycle; "
                    "the next phase is await_start_again; "
                    "nothing was sent")
            if phase == "await_start_again" and (
                    stage != "awaiting_again" or not fresh):
                return 409, _failure_ack(
                    "start-bot", "phase_out_of_order",
                    "await_start_again requires a successful "
                    "await_start in this process first; a lone "
                    "pending_delivered=0 proves nothing; "
                    "nothing was sent")
            if "start-bot" in server.probe_state._in_flight:  # noqa: SLF001
                return 409, _failure_ack(
                    "start-bot", "probe_in_flight",
                    "this probe is already running; retry after "
                    "it completes")
            server.probe_state._in_flight.add("start-bot")  # noqa: SLF001
            if phase == "await_start":
                # A new cycle supersedes any completed/expired one.
                server.probe_state.start_stage = ""
                server.probe_state.start_first_ack = None
                server.probe_state.start_second_ack = None

        status, ack = _execute(
            "start-bot", "", phase, runner, (phase, timeout_s),
            lambda result, latency: _start_bot_ack(
                result, phase, latency),
            cache=False)

        with server.probe_state.lock:
            server.probe_state.start_updated_at = server.probe_state._clock()  # noqa: SLF001
            if status != 200:
                # Runner error / malformed: cycle position is
                # unchanged, so the same phase may be retried.
                return status, ack
            if ack.get("bypass_attempted_by_runner") is True:
                # Stop condition: abort the cycle outright.
                server.probe_state.start_stage = ""
                server.probe_state.start_first_ack = None
                server.probe_state.start_second_ack = None
                if phase == "await_start_again":
                    # Non-200: the script checks only
                    # pending_delivered on phase two, and a bypass
                    # must never ride that into a minted record.
                    return 409, ack
                return status, ack
            if phase == "await_start":
                if ack.get("ok") is True:
                    server.probe_state.start_stage = "awaiting_again"
                    server.probe_state.start_first_ack = dict(ack)
                else:
                    server.probe_state.start_stage = ""
                return status, ack
            # await_start_again: only an observed second /start
            # (received, deep link valid, menu dispatched) can
            # complete the cycle.  Anything less is non-200 and
            # retryable — pending_delivered=0 without a /start
            # would mint a proof of nothing.
            observed = (ack.get("start_received") is True
                        and ack.get("deep_link_valid") is True
                        and ack.get("menu_dispatched") is True)
            if not observed:
                return 409, ack
            server.probe_state.start_stage = "complete"
            server.probe_state.start_second_ack = dict(ack)
            return status, ack

    @server.route(
        "POST", "/probe/media",
        description="Media legs deployment probe (owner or "
                    "LIVE_PROOF_MEDIA_BEARER): runs generation / "
                    "download / TTS / STT via the injected runner "
                    "and acks per-leg verdict + measured bytes + "
                    "sha256; any unknown leg is inconclusive, "
                    "never ok. 503 when no runner is wired.")
    def probe_media(body: dict[str, Any],
                    query: dict[str, str]) -> Any:
        denied = _authorize("media")
        if denied is not None:
            return denied
        data, error, timeout_s = _parse(
            "media", body,
            {"probe", "timeout_s", "idempotency_key"})
        if error is not None:
            return error
        key = data.get("idempotency_key", "")
        if not isinstance(key, str) or (key and not _TOKEN_RE.match(key)):
            return 400, _failure_ack(
                "media", "invalid_probe_request",
                "idempotency_key must be a short token; "
                "nothing was sent")
        runner = _runner("media")
        if runner is None:
            return _unwired("media")
        verdict, extra = _claim_or_reply("media", key, "run")
        if verdict == "deduped":
            status, cached = extra
            replay = dict(cached)
            replay["deduped"] = True
            return status, replay
        if verdict != "run":
            return extra
        return _execute(
            "media", key, "run", runner, (timeout_s,), _media_ack)

    return server
