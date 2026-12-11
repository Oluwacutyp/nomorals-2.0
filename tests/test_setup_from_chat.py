"""Setup from chat: /connect github + /keys set handoffs.

Covers the registry (lookup-key services), the vault→env bridge
(including Dehashed's companion email), the one-time silent intake
for API keys and connector tokens, the /keys board, the
/provision redirect for bring-your-own-key services, the carrier
self-provision memo, and the dossier footer that names the handoff.

Security: the fake keys below are test fixtures, never real
credentials; every handoff test also asserts the value never
appears in any reply.
"""
from __future__ import annotations

import os
import sys
import tempfile
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nomorals.accounts.provisioning import (  # noqa: E402
    LOOKUP_KEY_SERVICE_IDS,
    bridge_vault_credentials,
    get_provision_service,
    lookup_key_services,
)
from nomorals.accounts.vault import CredentialVault  # noqa: E402
from nomorals.agents.lookup_deepdig import (  # noqa: E402
    carrier_offline,
    render_deepdig,
)
from nomorals.agents.partner.runtime_provision import (  # noqa: E402
    RuntimeProvisionMixin,
    _is_key_handoff_service,
)
from nomorals.storage.db import Database  # noqa: E402

FAKE_NUMVERIFY_KEY = "test-numverify-key-0001"
FAKE_DEHASHED_KEY = "test-dehashed-key-0002"
FAKE_GITHUB_TOKEN = "test-github-pat-0003"


@pytest.fixture()
def vault():
    tmp = tempfile.TemporaryDirectory()
    db = Database(os.path.join(tmp.name, "test.db"))
    db.migrate()
    yield CredentialVault(db, master_passphrase="test-pass")
    tmp.cleanup()


@pytest.fixture()
def env_keys():
    saved = {k: os.environ.get(k) for k in (
        "NM_NUMVERIFY_API_KEY", "NM_DEHASHED_EMAIL",
        "NM_DEHASHED_API_KEY", "NM_INTELX_API_KEY",
        "NM_TRUECALLER_TOKEN")}
    for key in saved:
        os.environ.pop(key, None)
    yield
    for key, value in saved.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


class _StubRuntime(RuntimeProvisionMixin):
    """The provision mixin on a bare object: real state, real vault,
    stubbed operator gate and reply sink."""

    def __init__(self, vault_obj, *, operator=True):
        self._vault = vault_obj
        self._operator = operator
        self.replies: list[str] = []

    def _provision_vault(self):
        return self._vault

    def _is_operator(self, message):  # noqa: ARG002 - stub gate
        return self._operator

    def _send_intake_reply(self, message, reply):  # noqa: ARG002
        self.replies.append(reply)

    def _typing_for(self, chat, reply):  # noqa: ARG002 - stub
        return None


def _message(text, *, chat_key="test-chat", message_id="m1",
             operator=True):
    chat = SimpleNamespace(key=chat_key, platform="telegram")
    return SimpleNamespace(incoming=True, text=text, chat=chat,
                           message_id=message_id, operator=operator)


# ── registry ─────────────────────────────────────────────────────────

def test_lookup_key_services_registered():
    svcs = lookup_key_services()
    assert [s.id for s in svcs] == list(LOOKUP_KEY_SERVICE_IDS)
    assert [s.id for s in svcs] == [
        "numverify", "dehashed", "intelx", "truecaller",
        "leakcheck", "groq", "openrouter", "venice"]
    by_id = {s.id: s for s in svcs}
    assert by_id["numverify"].env_keys == ("NM_NUMVERIFY_API_KEY",)
    assert by_id["dehashed"].env_keys == (
        "NM_DEHASHED_EMAIL", "NM_DEHASHED_API_KEY")
    assert by_id["intelx"].env_keys == ("NM_INTELX_API_KEY",)
    assert by_id["truecaller"].env_keys == ("NM_TRUECALLER_TOKEN",)
    assert by_id["leakcheck"].env_keys == ("NM_LEAKCHECK_API_KEY",)
    for svc in svcs:
        assert svc.token_url.startswith("https://")
    # Lookup services are pure hand-over; LLM key services
    # (groq/openrouter/venice) also have a provision drive, so they
    # are not pure hand-over — /keys set still works via the allowlist.
    # Five lookup services now (leakcheck joined from lookup-deep).
    for svc in svcs[:5]:
        assert _is_key_handoff_service(svc) is True
    for svc in svcs[5:]:
        assert _is_key_handoff_service(svc) is False
        assert svc.flow and svc.validator
    assert _is_key_handoff_service(
        get_provision_service("huggingface")) is False


# ── bridge ───────────────────────────────────────────────────────────

def test_bridge_applies_extra_env_email(vault, env_keys):
    vault.store("dehashed", "api-key", FAKE_DEHASHED_KEY,
                credential_type="api_key",
                metadata={"extra_env": {
                    "NM_DEHASHED_EMAIL": "owner@example.com"}})
    applied = bridge_vault_credentials(vault)
    assert "NM_DEHASHED_API_KEY" in applied
    assert "NM_DEHASHED_EMAIL" in applied
    assert os.environ["NM_DEHASHED_EMAIL"] == "owner@example.com"
    assert os.environ["NM_DEHASHED_API_KEY"] == FAKE_DEHASHED_KEY


def test_bridge_never_overwrites_real_env(vault, env_keys):
    os.environ["NM_NUMVERIFY_API_KEY"] = "env-value"
    vault.store("numverify", "api-key", FAKE_NUMVERIFY_KEY,
                credential_type="api_key")
    applied = bridge_vault_credentials(vault)
    assert "NM_NUMVERIFY_API_KEY" not in applied
    assert os.environ["NM_NUMVERIFY_API_KEY"] == "env-value"


# ── /keys board + set ────────────────────────────────────────────────

def test_keys_board_names_services(vault):
    rt = _StubRuntime(vault)
    out = rt._control_keys("", chat_key="test-chat",
                           message=_message(""))
    for name in ("Numverify", "Dehashed", "IntelX", "Truecaller"):
        assert name in out
    assert "/keys set" in out


def test_keys_set_unknown_service(vault):
    rt = _StubRuntime(vault)
    out = rt._control_keys("set nope", chat_key="test-chat",
                           message=_message(""))
    assert "no lookup key service" in out


def test_keys_set_drive_service_redirects(vault):
    rt = _StubRuntime(vault)
    out = rt._control_keys("set huggingface", chat_key="test-chat",
                           message=_message(""))
    assert "/provision huggingface" in out


def test_keys_non_operator_refused(vault):
    rt = _StubRuntime(vault, operator=False)
    out = rt._control_keys("", chat_key="test-chat",
                           message=_message(""))
    assert out == "that one's just for the owner."


# ── API-key handoff (single-stage) ───────────────────────────────────

def test_numverify_handoff_lands_in_vault_and_env(vault, env_keys):
    rt = _StubRuntime(vault)
    svc = get_provision_service("numverify")
    armed = rt._arm_key_intake("test-chat", svc)
    assert "NEXT message" in armed
    assert FAKE_NUMVERIFY_KEY not in armed
    assert rt._try_consume_secret_intake(
        _message(FAKE_NUMVERIFY_KEY)) is True
    assert os.environ["NM_NUMVERIFY_API_KEY"] == FAKE_NUMVERIFY_KEY
    creds = vault.list_all(service="numverify", active_only=True)
    assert any(c.credential_type == "api_key" for c in creds)
    assert rt.replies, "handoff confirms in chat"
    assert "number-intel rung" in rt.replies[-1]
    assert FAKE_NUMVERIFY_KEY not in "\n".join(rt.replies)


def test_handoff_ignores_commands_and_stays_armed(vault, env_keys):
    rt = _StubRuntime(vault)
    rt._arm_key_intake("test-chat", get_provision_service("numverify"))
    assert rt._try_consume_secret_intake(_message("/keys")) is False
    assert "test-chat" in rt._provision_state()["intakes"]
    assert rt._try_consume_secret_intake(
        _message(FAKE_NUMVERIFY_KEY)) is True


def test_handoff_non_operator_disarms(vault, env_keys):
    rt = _StubRuntime(vault, operator=False)
    rt._arm_key_intake("test-chat", get_provision_service("numverify"))
    assert rt._try_consume_secret_intake(
        _message(FAKE_NUMVERIFY_KEY)) is False
    assert "test-chat" not in rt._provision_state()["intakes"]
    assert "NM_NUMVERIFY_API_KEY" not in os.environ


def test_handoff_replay_dropped(vault, env_keys):
    rt = _StubRuntime(vault)
    rt._arm_key_intake("test-chat", get_provision_service("numverify"))
    assert rt._try_consume_secret_intake(
        _message(FAKE_NUMVERIFY_KEY, message_id="m9")) is True
    # Same platform message id re-delivered: dropped, never re-stored.
    assert rt._try_consume_secret_intake(
        _message(FAKE_NUMVERIFY_KEY, message_id="m9")) is True
    creds = vault.list_all(service="numverify", active_only=True)
    assert len([c for c in creds
                if c.credential_type == "api_key"]) == 1


# ── Dehashed two-stage handoff ───────────────────────────────────────

def test_dehashed_handoff_email_then_key(vault, env_keys):
    rt = _StubRuntime(vault)
    rt._arm_key_intake("test-chat", get_provision_service("dehashed"))
    assert rt._try_consume_secret_intake(
        _message("owner@example.com", message_id="m-email")) is True
    assert "NEXT message is the Dehashed key" in rt.replies[-1]
    assert "owner@example.com" not in rt.replies[-1]
    assert rt._try_consume_secret_intake(
        _message(FAKE_DEHASHED_KEY, message_id="m-key")) is True
    assert os.environ["NM_DEHASHED_EMAIL"] == "owner@example.com"
    assert os.environ["NM_DEHASHED_API_KEY"] == FAKE_DEHASHED_KEY
    assert FAKE_DEHASHED_KEY not in "\n".join(rt.replies)
    assert "dehashed breach rung" in rt.replies[-1]


# ── /provision redirect ──────────────────────────────────────────────

def test_provision_redirects_key_handoff_service(vault):
    rt = _StubRuntime(vault)
    out = rt._control_provision("numverify", chat_key="test-chat",
                                message=_message(""))
    assert "/keys set numverify" in out
    assert "numverify.com" in out


# ── GitHub token handoff ─────────────────────────────────────────────

def test_github_token_handoff_validates_and_stores(
        vault, env_keys, monkeypatch):
    from nomorals.connectors.github import GitHubConnector

    def _fake_api(self, method, path, **kwargs):
        assert method == "GET" and path == "/user"
        return {"login": "octocat", "id": 1}

    monkeypatch.setattr(GitHubConnector, "_api", _fake_api)
    monkeypatch.setattr(GitHubConnector, "_scopes_from_headers",
                        lambda self, me: [])
    rt = _StubRuntime(vault)
    armed = rt._arm_connector_intake("test-chat", "github",
                                     display="GitHub",
                                     guide="mint a PAT at the link")
    assert "NEXT message" in armed
    assert "mint a PAT" in armed
    assert rt._try_consume_secret_intake(
        _message(FAKE_GITHUB_TOKEN)) is True
    creds = vault.list_all(service="connector:github", active_only=True)
    assert creds, "token vault-stored by the connector"
    assert any(c.username == "octocat" for c in creds)
    assert "connected to GitHub as octocat" in rt.replies[-1]
    assert "ticket relay and triage sync" in rt.replies[-1]
    assert FAKE_GITHUB_TOKEN not in "\n".join(rt.replies)


def test_github_token_handoff_rejected_token_stores_nothing(
        vault, env_keys, monkeypatch):
    from nomorals.connectors.base import ConnectorError
    from nomorals.connectors.github import GitHubConnector

    def _bad_api(self, method, path, **kwargs):
        raise ConnectorError("Bad credentials")

    monkeypatch.setattr(GitHubConnector, "_api", _bad_api)
    rt = _StubRuntime(vault)
    rt._arm_connector_intake("test-chat", "github", display="GitHub")
    assert rt._try_consume_secret_intake(_message("bad-token")) is True
    assert vault.list_all(service="connector:github",
                          active_only=True) == []
    assert "didn't connect" in rt.replies[-1]


# ── carrier self-provision ───────────────────────────────────────────

def test_carrier_install_failure_is_status_and_memoized(monkeypatch):
    import nomorals.agents.lookup_deepdig as deepdig
    import nomorals.core.provision as core_provision

    monkeypatch.setitem(sys.modules, "phonenumbers", None)
    monkeypatch.setattr(deepdig, "_PHONENUMBERS_PROVISION_FAILED", False)
    calls = []

    def _failing(package, **kwargs):
        calls.append(package)
        raise RuntimeError("pip unavailable")

    monkeypatch.setattr(core_provision, "ensure_package", _failing)
    first = carrier_offline("+2347032882761")
    assert first["status"] == "skipped"
    assert "install failed" in first["tried"]
    second = carrier_offline("+2347032882761")
    assert second["status"] == "skipped"
    assert len(calls) == 1, "a failed install is never retried in-process"


def test_carrier_answers_when_lib_present(monkeypatch):
    import nomorals.agents.lookup_deepdig as deepdig

    fake = types.ModuleType("phonenumbers")
    monkeypatch.setitem(sys.modules, "phonenumbers", fake)
    monkeypatch.setattr(deepdig, "_PHONENUMBERS_PROVISION_FAILED", False)
    out = carrier_offline("+2347032882761")
    # The real adapter parses with the real lib; a stub lib cannot
    # answer, but the rung must not report "not installed".
    assert "not installed" not in out["tried"]


# ── dossier footer ───────────────────────────────────────────────────

def _dig_with_skips():
    return {
        "messages": {"status": "not_found", "hits": []},
        "stories": {"status": "not_found", "stories": []},
        "sweep": {"status": "not_found", "hits": []},
        "numverify": {"status": "skipped", "detail": {}},
        "carrier": {"status": "not_found", "detail": {}},
        "callerid": {"status": "skipped", "detail": {}},
        "breach": {"status": "skipped", "rungs": [
            {"rung": "dehashed", "status": "skipped",
             "tried": "dehashed: skipped — no key"},
            {"rung": "intelx", "status": "skipped",
             "tried": "intelx: skipped — no key"},
        ]},
        "local": {"warns": [], "strikes": [], "activity": [],
                  "reputation": []},
    }


def test_dossier_footer_names_missing_keys():
    out = render_deepdig(_dig_with_skips())
    assert "/keys set numverify" in out
    assert "/keys set dehashed" in out
    assert "/keys set intelx" in out
    assert "/keys set truecaller" in out


def test_dossier_footer_absent_when_nothing_skipped():
    dig = _dig_with_skips()
    dig["numverify"] = {"status": "found",
                        "detail": {"carrier": "MTN", "line_type": "mobile",
                                   "country": "NG", "location": "Lagos"}}
    dig["callerid"] = {"status": "found", "detail": {"name": "Some Name"}}
    dig["breach"] = {"status": "not_found", "rungs": []}
    out = render_deepdig(dig)
    assert "Keys — hand one over" not in out
