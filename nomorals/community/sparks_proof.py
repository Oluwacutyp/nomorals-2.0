"""Sparks live-proof prep (wave 64): owner-runnable self-check.

Wave 63 root-fixed, code-side, the live sparks triple/double
Stephanie screenshotted 2026-12-24:

1. group: ephemeral only-visible card with raw HTML + bot
   aggregate (17 members) + userbot duplicate aggregate/actions,
   same minute;
2. DM: detailed "mining ready" card + circular aggregate
   ("1 member — details in your DMs") in the same DM, claim
   buttons dead there.

Live proof is still owed — this module never claims otherwise.
What it does is make the next live tick verifiable in ONE
screenshot: it replays the exact live conditions on fake legs
(isolated temp group store + temp notification ledger, recording
transports, NO live traffic, no real group/member touched) and
reports a one-clean-message verdict per scenario, plus a
sanitized delivery-identity ledger inspection (simulated, and
the real ledger read-only when the caller hands one in).

Surfaces: ``/doctor sparks`` in chat (owner-only, same dispatch
on Telegram/WhatsApp/every control surface) and
``nm doctor --sparks`` on the host/RDP; ``python -m
nomorals.community.sparks_proof`` is the no-``nm`` fallback.
All three run this same function — parity by construction.
"""
from __future__ import annotations

import re
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

__all__ = ["run_sparks_live_proof", "render_sparks_proof",
           "live_ledger_verdict", "sparks_exit_code", "main"]

_BOT_GROUP = "telegram-bot:-100111"
_USERBOT_GROUP = "telegram:-100111"
_BOT_DM = "telegram-bot:111"
_WA_GROUP = "whatsapp:120363000000000000@g.us"
_WA_DM = "whatsapp:2348000000000@s.whatsapp.net"
_PHONE_RUN = re.compile(r"\+?\d[\d\s\-.()]{6,}\d")


def _member(name: str, now: float) -> dict[str, Any]:
    return {"name": name, "username": name.lower(),
            "message_count": 5, "last_seen": now - 3600,
            "joined_ts": now - 86400, "left_ts": None}


def _surface(root: Path, keys_members: dict[str, dict]) -> Any:
    from ..social.chat.group_surface import GroupStore, GroupSurface

    surface = GroupSurface(GroupStore(root / "g.json").load())
    for key, members in keys_members.items():
        surface.update_settings(key, economy_enabled=True)
        claim = dict(surface.store.settings(key)["system_claim"])
        claim["designated"] = True
        surface.update_settings(key, system_claim=claim)
        surface.store.group(key)["members"] = members
    surface.store.save()
    return surface


class _FakeSend:
    """Recording transport: the ONLY send leg. Nothing leaves."""

    def __init__(self, dm_error: str = ""):
        self.sent: list[dict[str, Any]] = []
        self.dm_error = dm_error

    def __call__(self, platform, chat, text, *, buttons=None,
                 parse_mode="", **_kw):
        kind = getattr(chat, "kind", "")
        kind = str(getattr(kind, "value", kind))
        self.sent.append({
            "platform": platform, "kind": kind,
            "chat": getattr(chat, "chat_id", chat), "text": text,
            "buttons": buttons, "parse_mode": parse_mode})
        if self.dm_error and kind == "dm":
            return SimpleNamespace(ok=False, error=self.dm_error)
        return True

    @property
    def group(self) -> list[dict[str, Any]]:
        return [s for s in self.sent if s["kind"] == "group"]

    @property
    def dms(self) -> list[dict[str, Any]]:
        return [s for s in self.sent if s["kind"] == "dm"]


class _FakeEphemeral:
    def __init__(self):
        self.sent: list[dict[str, Any]] = []

    def send_ephemeral(self, chat, user_id, text, *,
                       parse_mode="", buttons=None):
        self.sent.append({
            "chat": getattr(chat, "chat_id", chat),
            "user": str(user_id), "text": text,
            "parse_mode": parse_mode, "buttons": buttons})
        return {"ok": True}


def _actions(buttons: Any) -> list[str]:
    return [str(b[1]) for row in (buttons or []) for b in row
            if isinstance(b, (list, tuple)) and len(b) >= 2]


def _clean_card(card: dict[str, Any], group_key: str) -> bool:
    """One clean actionable card: authored HTML is parsed (or
    absent), claim buttons carry the group scope token, no
    circular aggregate copy, no phone-shaped run."""
    from ..social.chat.notification_ledger import group_scope_token

    text = str(card.get("text") or "")
    if "<" in text and card.get("parse_mode") != "HTML":
        return False
    if "details in your DMs" in text:
        return False
    if any(sum(ch.isdigit() for ch in m.group(0)) >= 8
           for m in _PHONE_RUN.finditer(text)):
        return False
    token = group_scope_token(group_key)
    return any(a.endswith(token) for a in _actions(
        card.get("buttons")))


_STUCK_STATES = ("delivery_unknown", "queued",
                 "delivery_unknown_escalated", "queued_escalated")


def live_ledger_verdict(live: Any, *, sim_only: bool = False) -> str:
    """Three-plane LIVE-LEDGER verdict; unknown stays unknown.

    ``clean`` only when attached, readable, fields present, and
    no stuck/escalated/identity-collision rows. Missing table or
    read error is ``unknown`` (could not look), an empty readable
    ledger is ``clean`` with 0 rows named in render, no ledger
    handed in is ``not_attached``, ``--sim-only`` is
    ``not_checked``. Never derived from send ok/suppression."""
    if sim_only:
        return "not_checked"
    if live is None:
        return "not_attached"
    if not isinstance(live, dict) or live.get("error") \
            or not live.get("available") \
            or "counts" not in live or "rows" not in live \
            or "stuck" not in live:
        return "unknown"
    counts = live.get("counts") or {}
    if live.get("stuck") or int(
            live.get("duplicate_identities") or 0) > 0 or any(
            int(counts.get(s) or 0) > 0 for s in _STUCK_STATES):
        return "anomalies"
    return "clean"


def sparks_exit_code(result: dict[str, Any]) -> int:
    """Exit contract: 0 sim pass+ledger clean (or explicit
    --sim-only), 1 sim fail, 2 anomalies, 3 unknown/not-attached.
    Tool failure is 4, raised by callers wrapping the run."""
    if not result.get("sim_ok"):
        return 1
    verdict = result.get("live_ledger_verdict") or live_ledger_verdict(
        result.get("live_ledger"),
        sim_only=bool(result.get("sim_only")))
    return {"clean": 0, "not_checked": 0, "anomalies": 2}.get(
        verdict, 3)


def _age(seconds: Any) -> str:
    s = max(0, int(float(seconds or 0)))
    if s < 3600:
        return f"{s // 60}m"
    if s < 86400:
        return f"{s // 3600}h{(s % 3600) // 60:02d}m"
    return f"{s // 86400}d{(s % 86400) // 3600}h"


def run_sparks_live_proof(
        *, now: float | None = None,
        live_ledger: Any = None,
        sim_only: bool = False) -> dict[str, Any]:
    """Replay the live triple/double on fake legs; verdict dict.

    ``live_ledger`` (optional) is inspected READ-ONLY and shown
    alongside — it is never claimed through, sent through, or
    counted in the simulated verdict."""
    from ..social.chat.notification_ledger import NotificationLedger
    from .economy_jobs import run_economy_claim_tick_once

    moment = float(now if now is not None else time.time())
    # Noon UTC of the given day: the wave-63 conditions, clear of
    # silent-hours edges on any profile.
    moment = moment - (moment % 86400) + 12 * 3600
    checks: list[dict[str, Any]] = []
    ledgers: list[Any] = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": bool(ok),
                       "detail": detail})

    with tempfile.TemporaryDirectory(
            prefix="sparks-proof-") as tmp:
        root = Path(tmp)

        # ── 1. DM double: DM-shaped tenant + real group ──────
        d1 = root / "dm"
        d1.mkdir()
        surface = _surface(d1, {
            _BOT_GROUP: {"111": _member("Ada", moment)},
            _BOT_DM: {"111": _member("Ada", moment)}})
        ledger = NotificationLedger(str(d1 / "l.db"))
        ledgers.append(ledger)
        send = _FakeSend()
        summary = run_economy_claim_tick_once(
            surface=surface, now=moment, send=send,
            notification_ledger=ledger)
        ok = (summary["dm_skipped"] == 1 and len(send.sent) == 1
              and len(send.dms) == 1 and not send.group
              and _clean_card(send.dms[0], _BOT_GROUP))
        check("dm-double", ok,
              f"1 DM card, 0 aggregate, dm_skipped="
              f"{summary['dm_skipped']} (was: card+aggregate "
              "in the DM)")

        # ── 2. Group triple: 17 ready, bot ephemeral + userbot
        #    same room same minute + replay ──────────────────
        d2 = root / "triple"
        d2.mkdir()
        members = {str(1000 + i): _member(f"M{i}", moment)
                   for i in range(17)}
        surface = _surface(d2, {
            _BOT_GROUP: dict(members),
            _USERBOT_GROUP: dict(members)})
        ledger = NotificationLedger(str(d2 / "l.db"))
        ledgers.append(ledger)
        ephemeral = _FakeEphemeral()
        send = _FakeSend()
        first = run_economy_claim_tick_once(
            surface=surface, now=moment, send=send,
            notification_ledger=ledger,
            adapters=[("telegram-bot", ephemeral)],
            only_groups=[_BOT_GROUP])
        second = run_economy_claim_tick_once(
            surface=surface, now=moment + 30, send=send,
            notification_ledger=ledger,
            only_groups=[_USERBOT_GROUP])
        replay = run_economy_claim_tick_once(
            surface=surface, now=moment + 60, send=send,
            notification_ledger=ledger,
            adapters=[("telegram-bot", ephemeral)],
            only_groups=[_BOT_GROUP])
        per_person: dict[str, int] = {}
        for card in ephemeral.sent:
            per_person[card["user"]] = (
                per_person.get(card["user"], 0) + 1)
        ok = (first["dm_ephemeral"] == 17
              and len(ephemeral.sent) == 17
              and len(per_person) == 17
              and set(per_person.values()) == {1}
              and not send.sent
              and second["dm_pending"] == 0
              and all(_clean_card(c, _BOT_GROUP)
                      for c in ephemeral.sent))
        check("group-triple-17", ok,
              "17 people × 1 ephemeral (HTML parsed, scoped "
              "buttons), 0 bot aggregate, 0 userbot copy, "
              "replay +0 (was: ephemeral raw HTML + 2 aggregates)")
        # Distinct event is not over-suppressed: next day pays
        # a fresh daily/mining notice, still no aggregate.
        third = run_economy_claim_tick_once(
            surface=surface, now=moment + 86400, send=send,
            notification_ledger=ledger,
            adapters=[("telegram-bot", ephemeral)],
            only_groups=[_BOT_GROUP])
        check("distinct-event", bool(
            third["dm_ephemeral"] == 17
            and len(ephemeral.sent) == 34 and not send.group),
            "next-day event delivers again (34 total), "
            "still 0 aggregate")

        # ── 3. Pending aggregate door: never-started members ─
        d3 = root / "pending"
        d3.mkdir()
        pair = {"111": _member("Ada", moment),
                "222": _member("Bola", moment)}
        surface = _surface(d3, {_BOT_GROUP: dict(pair),
                                _USERBOT_GROUP: dict(pair)})
        ledger = NotificationLedger(str(d3 / "l.db"))
        ledgers.append(ledger)
        send = _FakeSend(
            dm_error="Forbidden: bot can't initiate "
                     "conversation with a user")
        run_economy_claim_tick_once(
            surface=surface, now=moment, send=send,
            notification_ledger=ledger, only_groups=[_BOT_GROUP])
        run_economy_claim_tick_once(
            surface=surface, now=moment + 30, send=send,
            notification_ledger=ledger,
            only_groups=[_USERBOT_GROUP])
        userbot_dms = [d for d in send.dms
                       if d["platform"] == "telegram"]
        ok = (len(send.group) == 1 and not userbot_dms
              and "details in your DMs"
              not in send.group[0]["text"]
              and ledger.pending_count(now=moment) == 2)
        check("pending-aggregate", ok,
              "unstarted members: exactly 1 group aggregate "
              "between bot+userbot, 0 userbot DMs, 2 cards "
              "queued pending")

        # ── 4. WhatsApp parity: own-account leg + DM tenant ──
        d4 = root / "wa"
        d4.mkdir()
        wa_members = {
            "2348000000001@s.whatsapp.net": _member("Ada", moment),
            "2348000000002@s.whatsapp.net": _member("Bola", moment)}
        surface = _surface(d4, {_WA_GROUP: dict(wa_members),
                                _WA_DM: dict(wa_members)})
        ledger = NotificationLedger(str(d4 / "l.db"))
        ledgers.append(ledger)
        send = _FakeSend()
        wa = run_economy_claim_tick_once(
            surface=surface, now=moment, send=send,
            notification_ledger=ledger)
        run_economy_claim_tick_once(
            surface=surface, now=moment + 30, send=send,
            notification_ledger=ledger, only_groups=[_WA_GROUP])
        ok = (wa["dm_skipped"] == 1 and len(send.group) == 1
              and not send.dms
              and ledger.pending_count(now=moment) == 2
              and not any(
                  sum(ch.isdigit() for ch in m.group(0)) >= 8
                  for m in _PHONE_RUN.finditer(
                      send.group[0]["text"])))
        check("whatsapp-parity", ok,
              "WA group: 1 aggregate, 0 bulk DMs from the "
              "own account, DM tenant skipped, replay +0")

        # ── Delivery-identity ledger inspection (simulated) ──
        sim = {"delivered": 0, "identities": 0, "duplicates": 0,
               "pending": 0, "surfaces": {}}
        for led in ledgers:
            view = led.inspect_recent(limit=500, now=moment + 90000)
            sim["delivered"] += int(
                view["counts"].get("delivered", 0))
            sim["identities"] += len(view["rows"])
            sim["duplicates"] += int(view["duplicate_identities"])
            sim["pending"] += int(view["pending"])
            for row in view["rows"]:
                if row["state"] == "delivered":
                    key = row["surface"] or "?"
                    sim["surfaces"][key] = (
                        sim["surfaces"].get(key, 0) + 1)
        check("ledger-identities", bool(
            sim["duplicates"] == 0 and sim["delivered"] > 0),
            f"{sim['delivered']} delivered identities, "
            f"{sim['duplicates']} identity collisions "
            "(PK-guarded, not send duplicates), "
            f"{sim['pending']} pending")

    live = None
    if live_ledger is not None and not sim_only:
        try:
            live = live_ledger.inspect_recent(limit=5)
        except Exception as exc:  # noqa: BLE001 - report, not crash
            live = {"available": False, "rows": [], "counts": {},
                    "pending": 0, "duplicate_identities": 0,
                    "stuck": [],
                    "error": f"{type(exc).__name__}: {exc}"[:160]}
    sim_ok = all(c["ok"] for c in checks)
    return {
        # Schema 2: no top-level "ok" (it read as live success);
        # sim_ok is simulation only, live planes named apart.
        "schema": 2,
        "sim_ok": sim_ok,
        "live_ledger_verdict": live_ledger_verdict(
            live, sim_only=sim_only),
        "live_proof": "owed",
        "sim_only": bool(sim_only),
        "checks": checks,
        "simulated_ledger": sim,
        "live_ledger": live,
        "live_traffic": False,
        "live_proof_owed": True,
    }


def render_sparks_proof(result: dict[str, Any]) -> str:
    """One-screenshot three-plane verdict (every surface)."""
    sim = "PASS" if result.get("sim_ok") else "FAIL"
    live = result.get("live_ledger")
    verdict = result.get("live_ledger_verdict") or live_ledger_verdict(
        live, sim_only=bool(result.get("sim_only")))
    label = {"clean": "CLEAN*", "anomalies": "ANOMALIES",
             "unknown": "UNKNOWN", "not_attached": "NOT-ATTACHED",
             "not_checked": "NOT-CHECKED (--sim-only)"}[verdict]
    stuck = (live or {}).get("stuck") or []
    if verdict == "anomalies":
        # Headline totals derive from full state counts; the
        # stuck detail list is capped at 5 rows (inspect_recent
        # LIMIT 5), so len(stuck) would undercount past 5.
        counts = (live or {}).get("counts") or {}
        if counts:
            total_stuck = sum(
                int(counts.get(s) or 0) for s in _STUCK_STATES)
            esc = sum(int(counts.get(s) or 0) for s in (
                "delivery_unknown_escalated",
                "queued_escalated"))
        else:
            total_stuck = len(stuck)
            esc = sum(1 for r in stuck if r.get("escalated"))
        if total_stuck:
            label += f" ({total_stuck} stuck" + (
                f", {esc} escalated)" if esc else ")")
    lines = [
        "✨ sparks live-proof prep — fake legs, no live traffic",
        f"SIMULATION {sim} · LIVE-LEDGER {label} · "
        "LIVE-PROOF OWED",
    ]
    for c in result.get("checks") or []:
        lines.append(f"{'✓' if c['ok'] else '✗'} {c['name']}: "
                     f"{c['detail']}")
    sim_led = result.get("simulated_ledger") or {}
    surfaces = ", ".join(
        f"{k}×{v}" for k, v in sorted(
            (sim_led.get("surfaces") or {}).items()))
    lines.append(f"ledger (sim): {surfaces or 'none'}")
    if verdict == "not_checked":
        lines.append("ledger (live): NOT-CHECKED (--sim-only) — "
                     "simulation verdict only")
    elif live is None:
        lines.append("ledger (live): NOT-ATTACHED here — "
                     "run /doctor sparks in chat or "
                     "nm doctor --sparks on the host")
    elif verdict == "unknown":
        cause = live.get("error") or (
            "ledger table missing" if live.get("missing_table")
            else "ledger fields missing/unreadable")
        lines.append(f"ledger (live): UNKNOWN — could not look "
                     f"({cause}); not clean")
    else:
        counts = live.get("counts") or {}
        total = sum(int(v or 0) for v in counts.values())
        counts_s = ", ".join(
            f"{k}={v}" for k, v in sorted(counts.items()))
        lines.append(
            f"ledger (live, read-only): "
            f"{counts_s or 'CLEAN* (0 rows — nothing to inspect)'}"
            f" · rows={total} · pending={live.get('pending', 0)} · "
            f"identity_collisions="
            f"{live.get('duplicate_identities', 0)} "
            "(PK-guarded; not a send-duplicate count)")
        for row in stuck[:5]:
            lines.append(
                f"  ⚠ stuck {row['identity']} {row['state']} "
                f"age={_age(row.get('age_s'))} "
                f"reason={row.get('reason') or '(none recorded)'}")
        for row in (live.get("rows") or [])[:5]:
            lines.append(
                f"  {row['identity']} {row['state']} "
                f"via {row['surface'] or '?'} · {row['event']}"
                + (f" · attempts={row['attempts']}"
                   if int(row.get("attempts") or 0) > 1 else ""))
    if verdict == "clean":
        lines.append(
            "* CLEAN is ledger-clean only — live proof "
            "still owed below.")
    lines.append(
        "live proof still owed: next real tick should show "
        "exactly 1 ephemeral/DM card per person, 0 aggregate "
        "echo, 0 userbot copy — screenshot that + this card.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    import json

    args = list(argv or [])
    try:
        result = run_sparks_live_proof(
            sim_only="--sim-only" in args)
    except Exception as exc:  # noqa: BLE001 - exit 4, no traceback UX
        print("SIMULATION UNKNOWN · LIVE-LEDGER UNKNOWN · "
              f"LIVE-PROOF OWED — tool failed: "
              f"{type(exc).__name__}: {exc}"[:200])
        return 4
    if "--json" in args:
        print(json.dumps(result, indent=2, default=str))
    else:
        print(render_sparks_proof(result))
    return sparks_exit_code(result)


if __name__ == "__main__":
    raise SystemExit(main(__import__("sys").argv[1:]))
