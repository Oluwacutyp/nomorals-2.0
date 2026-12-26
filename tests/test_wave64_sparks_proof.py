"""Wave 64 sparks live-proof prep.

Owner-runnable self-check (``/doctor sparks`` chat parity +
``nm doctor --sparks`` host) replaying the exact 2026-12-24
live conditions on fake legs: group triple (17 ready, bot
ephemeral + userbot same room + replay), DM double, pending
aggregate door, WhatsApp own-account leg.  One-clean-message
verdict + sanitized delivery-identity ledger inspection, no
live traffic, live proof never claimed.
"""
from __future__ import annotations

import re

from nomorals.community.sparks_proof import (
    live_ledger_verdict,
    render_sparks_proof,
    run_sparks_live_proof,
    sparks_exit_code,
)
from nomorals.social.chat.notification_ledger import NotificationLedger

NOW = 1766577600.0  # fixed noon-UTC-ish anchor; module normalizes


def test_simulation_passes_replayed_conditions():
    result = run_sparks_live_proof(now=NOW)
    assert result["sim_ok"], result["checks"]
    assert "ok" not in result  # schema 2: no live-reading alias
    assert result["schema"] == 2
    assert result["live_proof"] == "owed"
    assert result["live_ledger_verdict"] == "not_attached"
    assert sparks_exit_code(result) == 3
    names = [c["name"] for c in result["checks"]]
    assert names == ["dm-double", "group-triple-17",
                     "distinct-event", "pending-aggregate",
                     "whatsapp-parity", "ledger-identities"]
    assert all(c["ok"] for c in result["checks"])
    assert result["live_traffic"] is False
    assert result["live_proof_owed"] is True
    sim = result["simulated_ledger"]
    assert sim["duplicates"] == 0
    assert sim["delivered"] > 0
    assert sim["pending"] == 4  # 2 TG pending + 2 WA pending
    assert sim["surfaces"]["telegram-bot-ephemeral"] > 0


def test_render_is_one_screenshot_and_honest():
    result = run_sparks_live_proof(
        now=NOW, live_ledger=NotificationLedger(None))
    text = render_sparks_proof(result)
    # Missing table = UNKNOWN (could not look), never clean.
    assert result["live_ledger_verdict"] == "unknown"
    assert "SIMULATION PASS · LIVE-LEDGER UNKNOWN · " \
        "LIVE-PROOF OWED" in text
    assert "SIMULATION PASS" in text
    assert "no live traffic" in text
    assert "live proof still owed" in text
    assert len(text.splitlines()) <= 20
    # No phone-shaped run, no claim token, no raw HTML in the
    # screenshot card itself.
    assert not any(
        sum(ch.isdigit() for ch in m.group(0)) >= 8
        for m in re.finditer(r"\+?\d[\d\s\-.()]{6,}\d", text))
    assert "<b>" not in text and "claim_token" not in text


def test_inspect_recent_sanitized_and_read_only():
    ledger = NotificationLedger(None)
    # Missing table: unavailable, and inspection creates nothing.
    view = ledger.inspect_recent(now=NOW)
    assert view["available"] is False and view["rows"] == []
    tables = {r[0] for r in ledger._conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    assert "notification_ledger" not in tables

    claim = ledger.claim(
        person="economy:telegram:-100111:abc",
        event_key="id:economy:telegram:-100111:nudge:daily:x",
        notification_class="sparks", surface="telegram-bot",
        chat_key="2348000000001", now=NOW)
    assert claim.claimed
    ledger.mark_delivered(claim, surface="telegram-bot-ephemeral",
                          now=NOW)
    # Same identity again: suppressed, still one row.
    again = ledger.claim(
        person="economy:telegram:-100111:abc",
        event_key="id:economy:telegram:-100111:nudge:daily:x",
        notification_class="sparks", surface="telegram", now=NOW)
    assert not again.claimed
    view = ledger.inspect_recent(now=NOW + 60)
    assert view["available"] is True
    assert view["counts"] == {"delivered": 1}
    assert view["duplicate_identities"] == 0
    (row,) = view["rows"]
    assert row["surface"] == "telegram-bot-ephemeral"
    assert len(row["identity"]) == 10
    blob = repr(view)
    assert claim.token not in blob
    assert "2348000000001" not in blob
    assert "abc" not in row["event"]


def test_doctor_sparks_command_parity():
    """Chat: /doctor sparks parses (owner gate is the existing
    /doctor grant) and the mixin renders the verdict; bare
    /doctor usage errors name the section."""
    from nomorals.agents.partner.runtime_meta import RuntimeMetaMixin
    from nomorals.social.chat.control import parse_control

    cmd = parse_control("/doctor sparks")
    assert cmd is not None and cmd.kind == "doctor"
    assert cmd.tail == "sparks"

    class _RT(RuntimeMetaMixin):
        pass

    out = _RT()._control_doctor("sparks")
    assert "SIMULATION PASS · LIVE-LEDGER NOT-ATTACHED · " \
        "LIVE-PROOF OWED" in out
    assert "live proof still owed" in out
    assert "usage: /doctor" in _RT()._control_doctor("bogus")


def test_cli_doctor_sparks_flag():
    from nomorals.cmdline.parser import _parser

    args = _parser().parse_args(["doctor", "--sparks", "--json"])
    assert args.sparks is True and args.json is True
    args = _parser().parse_args(
        ["doctor", "--sparks", "--sim-only"])
    assert args.sim_only is True


def _result(live, sim_ok=True, sim_only=False):
    return {"sim_ok": sim_ok, "live_ledger": live,
            "sim_only": sim_only,
            "live_ledger_verdict": live_ledger_verdict(
                live, sim_only=sim_only)}


def test_exit_matrix_and_unknown_vs_empty():
    clean = {"available": True, "rows": [], "counts": {},
             "pending": 0, "duplicate_identities": 0, "stuck": []}
    assert _result(clean)["live_ledger_verdict"] == "clean"
    assert sparks_exit_code(_result(clean)) == 0
    assert sparks_exit_code(_result(clean, sim_ok=False)) == 1
    stuck = {**clean, "counts": {"delivery_unknown_escalated": 1},
             "stuck": [{"identity": "abc", "state":
                        "delivery_unknown_escalated",
                        "age_s": 3600, "reason": "ack lost",
                        "escalated": True}]}
    assert sparks_exit_code(_result(stuck)) == 2
    assert sparks_exit_code(_result(None)) == 3
    assert sparks_exit_code(_result(
        {"available": False, "missing_table": True})) == 3
    assert sparks_exit_code(_result(
        {"available": False, "error": "boom"})) == 3
    # Missing fields (partial update) degrade to UNKNOWN.
    assert live_ledger_verdict({"available": True}) == "unknown"
    # Explicit --sim-only scopes exit to simulation, labelled.
    assert sparks_exit_code(_result(None, sim_only=True)) == 0
    text = render_sparks_proof({**_result(None, sim_only=True),
                                "checks": [],
                                "simulated_ledger": {}})
    assert "LIVE-LEDGER NOT-CHECKED (--sim-only)" in text


def test_stuck_surfacing_headline_and_render():
    live = {"available": True, "rows": [],
            "counts": {"delivery_unknown_escalated": 1},
            "pending": 0, "duplicate_identities": 0,
            "stuck": [{"identity": "0123456789",
                       "state": "delivery_unknown_escalated",
                       "age_s": 11520, "reason": "ack lost",
                       "escalated": True}]}
    text = render_sparks_proof({**_result(live), "checks": [],
                                "simulated_ledger": {}})
    assert "LIVE-LEDGER ANOMALIES (1 stuck, 1 escalated)" in text
    assert "⚠ stuck 0123456789 delivery_unknown_escalated" in text
    assert "age=3h12m" in text and "reason=ack lost" in text


def test_inspect_recent_stuck_read_only():
    ledger = NotificationLedger(None)
    claim = ledger.claim(
        person="economy:telegram:-100111:abc",
        event_key="id:economy:telegram:-100111:nudge:daily:y",
        notification_class="sparks", surface="telegram-bot",
        chat_key="2348000000001", now=NOW)
    ledger.mark_delivery_unknown(
        claim, error="ack lost 2348000000001", now=NOW)
    view = ledger.inspect_recent(now=NOW + 3600)
    assert view["available"] is True
    (stuck,) = view["stuck"]
    assert stuck["state"] == "delivery_unknown"
    assert stuck["age_s"] == 3600
    assert "2348000000001" not in repr(view)
    assert claim.token not in repr(view)


def test_stuck_headline_totals_from_counts_past_five():
    # Detail list capped at 5; headline must count all rows
    # from state counts, escalated included.
    detail = [{"identity": f"{i:010d}",
               "state": "delivery_unknown_escalated",
               "age_s": 3600, "reason": "ack lost",
               "escalated": True} for i in range(5)]
    live = {"available": True, "rows": [],
            "counts": {"delivery_unknown": 4, "queued": 2,
                       "delivery_unknown_escalated": 3,
                       "queued_escalated": 1, "delivered": 9},
            "pending": 0, "duplicate_identities": 0,
            "stuck": detail}
    text = render_sparks_proof({**_result(live), "checks": [],
                                "simulated_ledger": {}})
    assert "LIVE-LEDGER ANOMALIES (10 stuck, 4 escalated)" in text
    assert text.count("⚠ stuck") == 5  # detail stays capped


def test_clean_asterisk_footnote_scope():
    clean = {"available": True,
             "rows": [{"identity": "0123456789",
                       "state": "delivered",
                       "surface": "telegram-bot",
                       "event": "sparks:daily", "attempts": 1}],
             "counts": {"delivered": 1},
             "pending": 0, "duplicate_identities": 0,
             "stuck": []}
    text = render_sparks_proof({**_result(clean), "checks": [],
                                "simulated_ledger": {}})
    assert "LIVE-LEDGER CLEAN*" in text
    assert "* CLEAN is ledger-clean only" in text
    assert "live proof still owed" in text
