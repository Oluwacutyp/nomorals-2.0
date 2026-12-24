"""Wave-51 suite queue-12 pins: the laws behind the root fixes.

- run_command bridge: the owner context grant runs it through the
  registry gate; a bare (capability-less) context is deny-closed.
- intent_command_kind derives live: "build" has a slash twin now.
- Lookup dossier names are decorative-script styled; NFKC folds
  them back to the plain name the content pin asserts.
- Trial failure fixture namespace: NM_HOME must not collide with
  a test's own tmp_path / "home" (clear_failures materialises it).
"""
from __future__ import annotations

import unicodedata
from types import SimpleNamespace


def _bridge(capabilities=None):
    import nomorals.tools.control as control
    from nomorals.tools.registry import ToolRegistry

    calls = []

    class FakeRuntime:
        def handle_control(self, text, chat_key, message=None):
            calls.append(text)
            return "pong"

    ctx = SimpleNamespace(
        extras={"partner_runtime": FakeRuntime()},
        loop_ctx={"chat_key": "telegram:123",
                  "chat_kind": "ChatKind.DM", "platform": "telegram",
                  "sender_id": "999", "message_id": "m1"})
    if capabilities is not None:
        ctx.capabilities = capabilities
    reg = ToolRegistry(context=ctx)
    control.register(reg)
    return reg, calls


def test_run_command_owner_grant_runs_bare_context_denied():
    from nomorals.core.policy import CapabilitySet

    reg, calls = _bridge(CapabilitySet.all())
    out = reg.call("run_command", actor="owner", command="/ping")
    assert calls == ["/ping"]
    assert "pong" in str(out)

    reg2, calls2 = _bridge()  # no capabilities: deny-closed (CR-7)
    out2 = reg2.call("run_command", actor="owner", command="/ping")
    assert calls2 == []
    assert "agent.spawn" in str(out2)


def test_build_intent_has_live_slash_twin():
    from nomorals.agents.coremind import Intent
    from nomorals.agents.partner.brain_dispatch import (
        dispatch_kind_handlers,
        intent_command_kind,
    )

    assert "build" in dispatch_kind_handlers()
    assert intent_command_kind(Intent("build", 0.8)) == "build"
    assert intent_command_kind(Intent("chat", 1.0)) is None


def test_decorative_name_nfkc_folds_to_plain():
    from nomorals.social.chat.design import name as design_name

    styled = design_name("Seen User")
    assert unicodedata.normalize("NFKC", styled) == "Seen User"


def test_trial_fixture_namespace_is_separate(tmp_path, monkeypatch):
    # The shape the trial fixture now uses: materialising NM_HOME
    # (what clear_failures does) leaves tmp_path / "home" free for
    # the test's own vault home mkdir.
    nm_home = tmp_path / "nm-home"
    monkeypatch.setenv("NM_HOME", str(nm_home))
    from nomorals.agents.trial import failures as trial

    trial.clear_failures()
    home = tmp_path / "home"
    home.mkdir(parents=True)  # must not raise FileExistsError
    assert home.is_dir()
    trial.clear_failures()
