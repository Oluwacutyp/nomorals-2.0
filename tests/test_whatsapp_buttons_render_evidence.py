"""WhatsApp native-buttons render evidence (2026-12-10).

The bridge's "buttons_form: interactive" means WhatsApp accepted
the send — NOT that the client rendered buttons. Before this fix
the adapter journaled "interactive" forever while the owner saw
bare text, because the evidence / probe / fallback loop only ever
fired on a send error or a "text" reply, which a silently
unrendered interactive message never produces. These tests pin
the fix:

* consecutive interactive sends with no tap coming back flip the
  account to the list form at BUTTONS_UNVERIFIED_THRESHOLD, and
  the next send carries buttons_style "list";
* a tap resets the count and proves the form (a tap is recognised
  by the callback data it carries);
* a bridge that replies ok with NO buttons_form at all is
  journaled as "unknown form", never silently ignored;
* the /pair buttons probe verdict says UNVERIFIED when no tap
  arrives — never "the bridge reports interactive".
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from nomorals.social.chat import failures
from nomorals.social.chat.base import ChatKind, ChatRef, SendResult
from nomorals.social.chat.whatsapp import (
    BUTTONS_UNVERIFIED_THRESHOLD,
    WhatsAppAdapter,
)


def _wa_chat() -> ChatRef:
    return ChatRef(platform="whatsapp",
                   chat_id="234801@s.whatsapp.net", kind=ChatKind.DM)


def _wa_adapter(tmp: str, responder) -> tuple[WhatsAppAdapter, list]:
    """A connected adapter whose bridge is a recorder."""
    adapter = WhatsAppAdapter(outbox_dir=str(Path(tmp) / "outbox"))
    adapter.connected.set()
    calls: list = []

    def fake_send_cmd(cmd, timeout=25.0):
        calls.append(dict(cmd))
        return responder(cmd)

    adapter._send_cmd = fake_send_cmd  # type: ignore[method-assign]
    return adapter, calls


def _probe_buttons() -> list:
    return [[("✅ Probe 1", "pair buttons tap quick 1"),
             ("✅ Probe 2", "pair buttons tap quick 2"),
             ("✅ Probe 3", "pair buttons tap quick 3")]]


def _journal_rows(adapter: WhatsAppAdapter) -> list[dict[str, Any]]:
    path = adapter._buttons_journal_path()
    if not Path(path).exists():
        return []
    return [json.loads(line)
            for line in Path(path).read_text(
                encoding="utf-8").splitlines() if line.strip()]


class RenderEvidenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        failures.clear_failures()

    def tearDown(self) -> None:
        self._tmp.cleanup()
        failures.clear_failures()

    def test_interactive_without_taps_flips_to_list(self) -> None:
        """Would have FAILED before the fix: three 'interactive'
        reports with no tap left the preference at quick forever;
        now the third flips it and the next send rides list."""
        def responder(cmd):
            return {"ok": True, "message_id": "M1",
                    "buttons_form": "interactive"}

        adapter, calls = _wa_adapter(self._tmp.name, responder)
        for _ in range(BUTTONS_UNVERIFIED_THRESHOLD):
            result = adapter.send(_wa_chat(), "probe",
                                  buttons=_probe_buttons())
            assert result.ok, result
        assert adapter._buttons_form_pref == "list", \
            adapter.buttons_form_state()
        assert adapter.buttons_form_state()["preference"] == "list"
        # The flip is ledgered, and the next send carries the
        # list style on the wire.
        assert any(
            getattr(f, "site", "") ==
            "whatsapp.WhatsAppAdapter.send.buttons.unverified"
            for f in failures.recent_failures(5000)), \
            [getattr(f, "site", "") for f in failures.recent_failures(5000)]
        result = adapter.send(_wa_chat(), "probe again",
                              buttons=_probe_buttons())
        assert result.ok, result
        assert calls[-1].get("buttons_style") == "list", calls[-1]
        # The flipped form is visible in the journal, not just
        # on the wire: the last row asked for the list form.
        rows = _journal_rows(adapter)
        assert rows and rows[-1]["requested_form"] == "list", rows
        assert rows[-1]["form"] == "interactive", rows

    def test_tap_resets_the_count_and_proves_the_form(self) -> None:
        """Two unacked interactive sends, then a tap on one of
        the sent buttons: the count resets and the form is
        proven — two more interactive sends do NOT flip."""
        def responder(cmd):
            return {"ok": True, "message_id": "M1",
                    "buttons_form": "interactive"}

        adapter, _calls = _wa_adapter(self._tmp.name, responder)
        for _ in range(2):
            assert adapter.send(_wa_chat(), "probe",
                                buttons=_probe_buttons()).ok
        assert adapter._buttons_unacked_interactive == 2
        # The tap re-enters as the command the button carried.
        inbound = SimpleNamespace(
            chat=SimpleNamespace(chat_id="234801@s.whatsapp.net"),
            text="/pair buttons tap quick 1")
        adapter._track_inbound(inbound)
        assert adapter._buttons_unacked_interactive == 0
        assert adapter.buttons_form_state()["proven"] is True
        for _ in range(2):
            assert adapter.send(_wa_chat(), "probe",
                                buttons=_probe_buttons()).ok
        assert adapter._buttons_form_pref == "", \
            adapter.buttons_form_state()
        assert adapter._buttons_unacked_interactive == 2

    def test_stale_bridge_with_no_buttons_form_is_unknown(self) -> None:
        """Would have FAILED before the fix: _note_buttons_form('')
        did nothing, so a stale pre-buttons binary left no trace.
        Now the send is journaled as unknown form."""
        def responder(cmd):
            return {"ok": True, "message_id": "M1"}

        adapter, _calls = _wa_adapter(self._tmp.name, responder)
        assert adapter.send(_wa_chat(), "probe",
                            buttons=_probe_buttons()).ok
        rows = _journal_rows(adapter)
        assert rows and rows[-1]["form"] == "unknown", rows
        assert adapter.buttons_form_state()["last_form"] == "unknown"
        assert any(
            getattr(f, "site", "") ==
            "whatsapp.WhatsAppAdapter.send.buttons.unknown_form"
            for f in failures.recent_failures(5000)), \
            [getattr(f, "site", "") for f in failures.recent_failures(5000)]

    def test_text_reply_still_flips_immediately(self) -> None:
        """The old evidence path is untouched: one 'text' report
        flips to list without waiting for the threshold."""
        def responder(cmd):
            return {"ok": True, "message_id": "M1",
                    "buttons_form": "text"}

        adapter, calls = _wa_adapter(self._tmp.name, responder)
        assert adapter.send(_wa_chat(), "probe",
                            buttons=_probe_buttons()).ok
        assert adapter._buttons_form_pref == "list"
        assert adapter.send(_wa_chat(), "probe again",
                            buttons=_probe_buttons()).ok
        assert calls[-1].get("buttons_style") == "list", calls[-1]

    def test_three_button_probe_keeps_native_by_default(self) -> None:
        """The proto shape is unchanged: a 3-button keyboard with
        no evidence against it still goes out native — no
        buttons_style on the wire, form interactive."""
        def responder(cmd):
            return {"ok": True, "message_id": "M1",
                    "buttons_form": "interactive"}

        adapter, calls = _wa_adapter(self._tmp.name, responder)
        assert adapter.send(_wa_chat(), "probe",
                            buttons=_probe_buttons()).ok
        assert "buttons_style" not in calls[-1], calls[-1]
        assert adapter._buttons_form_pref == ""


# ── the /pair buttons probe verdict ─────────────────────────────


class _ProbeAdapter:
    """The completion suite's probe rig, extended with the
    adapter's real evidence state (proven / unacked / threshold)
    and a tap recorder."""

    def __init__(self):
        self.user_jid = "234801@s.whatsapp.net"
        self._pref = ""
        self._last = ""
        self.sends: list = []
        self.taps: list = []

    def buttons_form_state(self):
        return {"preference": self._pref or "quick",
                "last_form": self._last,
                "proven": bool(self.taps),
                "unacked_interactive": 0,
                "unverified_threshold": BUTTONS_UNVERIFIED_THRESHOLD}

    def set_buttons_form_preference(self, style):
        self._pref = "list" if style == "list" else ""
        return self._pref or "quick"

    def note_button_tap(self, form: str = "") -> None:
        self.taps.append(str(form or ""))

    def send(self, chat, text, *, buttons=None, **kw):
        self.sends.append((chat, text, buttons))
        self._last = "list" if self._pref == "list" \
            else "interactive"
        return SendResult(ok=True, platform="whatsapp",
                          message_id="P1")


def _pair_rig(tmp_path):
    from nomorals.agents.partner.runtime_provision import RuntimeProvisionMixin
    from nomorals.social.pairing import AccountRecord, PairingRegistry
    from nomorals.social.personal import PersonalSurfaces, PersonalVault

    registry = PairingRegistry(tmp_path / "paired.json")
    registry.upsert(AccountRecord(
        id="whatsapp:2348012345678", platform="whatsapp",
        identity="2348012345678", status="linked", created_at=1.0))
    personal = PersonalSurfaces(
        registry, PersonalVault(tmp_path / "personal"))
    adapter = _ProbeAdapter()
    rt = object.__new__(RuntimeProvisionMixin)
    rt._pair_supervisor = SimpleNamespace(registry=registry)
    rt._pair_personal_svc = {"registry": registry,
                             "personal": personal}
    rt.context = SimpleNamespace(
        settings=SimpleNamespace(workspace_dir=str(tmp_path)))
    rt.gateway = SimpleNamespace(adapters={"whatsapp": adapter})
    return rt, personal, adapter


class ProbeVerdictTests(unittest.TestCase):
    def test_probe_without_tap_says_unverified(self) -> None:
        """Would have FAILED before the fix: the verdict read
        'probe sent — the bridge reports form: interactive',
        presenting acceptance as proof. Now it says UNVERIFIED."""
        with tempfile.TemporaryDirectory() as tmp:
            rt, _personal, adapter = _pair_rig(Path(tmp))
            out = rt._pair_buttons([])
            assert "UNVERIFIED" in out, out
            assert "not proven to render" in out, out
            assert "probe sent — the bridge reports" not in out, out
            assert "only proof" in out, out

    def test_probe_tap_branch_hands_the_tap_to_the_adapter(self) -> None:
        """The probe's tap branch is the certain tap hook: the
        adapter must hear about it so its evidence loop resets."""
        with tempfile.TemporaryDirectory() as tmp:
            rt, _personal, adapter = _pair_rig(Path(tmp))
            out = rt._pair_buttons(["tap", "quick", "2"])
            assert "loop closed" in out, out
            assert adapter.taps == ["quick"], adapter.taps

    def test_probe_status_reports_the_evidence_count(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rt, _personal, _adapter = _pair_rig(Path(tmp))
            out = rt._pair_buttons(["status"])
            assert "proven by a tap" in out, out
            assert "unacknowledged interactive sends" in out, out


if __name__ == "__main__":
    unittest.main()
