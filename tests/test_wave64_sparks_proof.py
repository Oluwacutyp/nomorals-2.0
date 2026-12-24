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
    render_sparks_proof, run_sparks_live_proof)
from nomorals.social.chat.notification_ledger import (
    NotificationLedger)

NOW = 1766577600.0  # fixed noon-UTC-ish anchor; module normalizes


def test_proof_passes_exact_live_conditions():
    result = run_sparks_live_proof(now=NOW)
    assert result["ok"], result["checks"]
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
    assert "ONE CLEAN MESSAGE PER PERSON — PASS" in text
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
    assert "ONE CLEAN MESSAGE PER PERSON" in out
    assert "live proof still owed" in out
    assert "usage: /doctor" in _RT()._control_doctor("bogus")


def test_cli_doctor_sparks_flag():
    from nomorals.cmdline.parser import _parser

    args = _parser().parse_args(["doctor", "--sparks", "--json"])
    assert args.sparks is True and args.json is True
