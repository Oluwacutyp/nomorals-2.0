"""Literary-house provisioning wired into Devon's provision system.

Pins the /model house seam: the DevonHouseProvisioner adapter over
router chain + provider registry + Ollama, verify-before-persist
(a failed generation ping means not-ok AND nothing persisted, even
though LiteraryHouse.provision itself persists before knowing), the
groq/openrouter/venice provisioning-registry entries, zero-cost local
providers, and the book command's novel-* parser choices.

Everything external is faked — no network, no real provider calls.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from nomorals.agents.partner import runtime_meta
from nomorals.agents.partner.runtime_meta import (
    DevonHouseProvisioner,
    RuntimeMetaMixin,
    _provision_house,
)


# ── fakes ────────────────────────────────────────────────────────────

def _spec(provider_id, model, env_keys=(), local=False,
          capabilities=("chat", "complete")):
    return SimpleNamespace(
        id=provider_id, default_model=model, local=local,
        capabilities=frozenset(capabilities),
        auth=SimpleNamespace(env_keys=tuple(env_keys)))


class _FakeProvider:
    def __init__(self, name, model_id, zero_cost=False):
        self.name = name
        self.model_id = model_id
        self.capabilities = {"chat", "complete"}
        self.zero_cost = zero_cost


class _FakeRouter:
    def __init__(self, providers):
        self._providers = dict(providers)

    def providers(self):
        return list(self._providers)

    def get(self, name):
        return self._providers.get(name)


def _adapter(*, ping=None, environ=None, router=None, specs=None,
             ollama_models=None):
    return DevonHouseProvisioner(
        SimpleNamespace(router=router),
        router=router,
        environ={} if environ is None else environ,
        ping=ping or (lambda candidate: (True, "answered")),
        ollama_models=ollama_models if ollama_models is not None
        else (lambda: []),
        specs=specs if specs is not None else [],
    )


GROQ_SPEC = _spec("groq", "openai/gpt-oss-120b",
                  env_keys=("GROQ_API_KEY", "NM_GROQ_API_KEY"))
VENICE_SPEC = _spec("venice", "venice-uncensored-1-2",
                    env_keys=("VENICE_API_KEY", "NM_VENICE_API_KEY"))
MOCK_SPEC = _spec("mock", "mock-7b", local=True)


# ── adapter: available() ─────────────────────────────────────────────

def test_available_from_chain_registry_and_ollama():
    router = _FakeRouter({
        "mock": _FakeProvider("mock", "mock-7b", zero_cost=True),
        "groq": _FakeProvider("groq", "openai/gpt-oss-120b",
                              zero_cost=True),
    })
    adapter = _adapter(
        router=router,
        environ={"GROQ_API_KEY": "present"},
        specs=[GROQ_SPEC, VENICE_SPEC, MOCK_SPEC],
        ollama_models=lambda: [{"name": "llama3.1:8b"}, "qwen2.5:3b"],
    )
    available = {row["name"]: row for row in adapter.available()}
    # chain + ollama offered; mock excluded (scripted != house brain);
    # venice excluded with no key, and named as missing.
    assert "groq:openai/gpt-oss-120b" in available
    assert "ollama:llama3.1:8b" in available
    assert "ollama:qwen2.5:3b" in available
    assert not any(name.startswith("mock") for name in available)
    assert not any(name.startswith("venice") for name in available)
    assert adapter.missing_keys == ["venice"]
    groq = available["groq:openai/gpt-oss-120b"]
    assert groq["tier"] == "strong"
    assert {"fast", "free", "chain"} <= set(groq["tags"])
    small = available["ollama:qwen2.5:3b"]
    assert small["tier"] == "small"
    assert {"local", "free", "fast"} <= set(small["tags"])


def test_available_ollama_unreachable_is_a_note_not_a_crash():
    def _boom():
        raise ConnectionError("connection refused")

    adapter = _adapter(environ={"GROQ_API_KEY": "present"},
                       specs=[GROQ_SPEC], ollama_models=_boom)
    names = [row["name"] for row in adapter.available()]
    assert names == ["groq:openai/gpt-oss-120b"]
    assert any("ollama list_models unreachable" in note
               for note in adapter.notes)


# ── adapter: assign/verify ordering ──────────────────────────────────

def test_assign_strong_verifies_in_quality_order_and_skips_failures():
    pinged = []

    def ping(candidate):
        pinged.append(candidate.name)
        if candidate.provider == "anthropic":
            return False, "anthropic ping failed: 401"
        return True, "answered"

    adapter = _adapter(
        ping=ping,
        environ={"ANTHROPIC_API_KEY": "x", "GROQ_API_KEY": "x"},
        specs=[_spec("anthropic", "claude-sonnet-4-6",
                     env_keys=("ANTHROPIC_API_KEY",)), GROQ_SPEC],
    )
    # Highest quality first, but a failed ping is never assigned —
    # the next candidate is tried and only the verified one returned.
    assert adapter.assign("novelist", "strong") == \
        "groq:openai/gpt-oss-120b"
    assert pinged == ["anthropic:claude-sonnet-4-6",
                      "groq:openai/gpt-oss-120b"]
    # verify() is cached: the house asks once per persona.
    assert adapter.verify("groq:openai/gpt-oss-120b") is True
    assert adapter.verify("anthropic:claude-sonnet-4-6") is False
    assert len(pinged) == 2
    assert any("anthropic ping failed" in note for note in adapter.notes)


def test_assign_small_prefers_fast_free_local():
    adapter = _adapter(
        environ={"GROQ_API_KEY": "x"},
        specs=[GROQ_SPEC],
        ollama_models=lambda: ["llama3.1:70b", "qwen2.5:3b"],
    )
    assert adapter.assign("copy_editor", "small") == "ollama:qwen2.5:3b"
    assert adapter.assign("novelist", "strong") == \
        "groq:openai/gpt-oss-120b"


def test_assign_returns_empty_when_nothing_answers():
    adapter = _adapter(ping=lambda c: (False, f"{c.name} ping failed"),
                       environ={"GROQ_API_KEY": "x"}, specs=[GROQ_SPEC])
    assert adapter.assign("novelist", "strong") == ""
    assert adapter.verify("groq:openai/gpt-oss-120b") is False


# ── verify-before-persist through the house ──────────────────────────

class _FakePersona:
    def __init__(self, pid, role, name, tier):
        self.id = pid
        self.role = role
        self.name = name
        self.model = ""
        self.model_tier = ""
        self._tier = tier


class _FakeHouse:
    """Mirrors LiteraryHouse.provision's persistence shape: assign,
    available-pool fallback, verify, then persist model+tier and save
    REGARDLESS of ok — the behaviour _provision_house must undo for
    failed rows."""

    def __init__(self):
        self.personas = [
            _FakePersona("ada", "novelist", "Ada", "strong"),
            _FakePersona("bea", "copy_editor", "Bea", "small"),
        ]
        self.saves = 0

    def list_personas(self):
        return list(self.personas)

    def _save(self):
        self.saves += 1

    def provision(self, adapter):
        rows = []
        for persona in self.personas:
            tier = persona._tier
            model = adapter.assign(persona.role, tier)
            if not model and adapter.available():
                model = adapter.available()[0]["name"]
            ok = adapter.verify(model) if model else False
            if model:
                persona.model = model
            if not persona.model_tier:
                persona.model_tier = tier
            rows.append({"role": persona.role, "persona": persona.name,
                         "persona_id": persona.id, "tier": tier,
                         "model": model, "ok": ok,
                         "detail": "verified" if ok else "verify FAILED"})
        self._save()
        return {"roles": rows,
                "summary": {"personas": len(rows),
                            "ok": sum(1 for r in rows if r["ok"]),
                            "failed": sum(1 for r in rows if not r["ok"]),
                            "tiers": {"strong": 1, "small": 1},
                            "provisioner": True}}


def test_failed_ping_not_ok_and_nothing_persisted():
    house = _FakeHouse()
    adapter = _adapter(ping=lambda c: (False, f"{c.name} ping failed"),
                       environ={"GROQ_API_KEY": "x"}, specs=[GROQ_SPEC])
    report = _provision_house(house, adapter)
    assert [row["ok"] for row in report["roles"]] == [False, False]
    # The house persisted the resurrected candidate; the rollback
    # restored every persona and re-saved.
    assert [(p.model, p.model_tier) for p in house.personas] == \
        [("", ""), ("", "")]
    assert sorted(report["rolled_back"]) == ["ada", "bea"]
    assert house.saves == 2  # house save + rollback save


def test_verified_assignment_persists():
    house = _FakeHouse()
    adapter = _adapter(environ={"GROQ_API_KEY": "x"}, specs=[GROQ_SPEC],
                       ollama_models=lambda: ["qwen2.5:3b"])
    report = _provision_house(house, adapter)
    assert [row["ok"] for row in report["roles"]] == [True, True]
    assert house.personas[0].model == "groq:openai/gpt-oss-120b"
    assert house.personas[1].model == "ollama:qwen2.5:3b"
    assert report["rolled_back"] == []


def test_real_house_provision_and_rollback(tmp_path):
    """The actual LiteraryHouse seam, end to end, with fake pings."""
    import json

    from nomorals.books.literary_house import LiteraryHouse

    house = LiteraryHouse(root=tmp_path / "house")
    ok_adapter = _adapter(environ={"GROQ_API_KEY": "x"},
                          specs=[GROQ_SPEC])
    report = _provision_house(house, ok_adapter)
    assert report["summary"]["failed"] == 0
    assert report["summary"]["ok"] == report["summary"]["personas"] > 0
    saved = json.loads(house.personas_path.read_text())
    assert all(p["model"] == "groq:openai/gpt-oss-120b"
               for p in saved["personas"])

    dead_house = LiteraryHouse(root=tmp_path / "dead")
    dead_adapter = _adapter(
        ping=lambda c: (False, f"{c.name} ping failed: down"),
        environ={"GROQ_API_KEY": "x"}, specs=[GROQ_SPEC])
    report = _provision_house(dead_house, dead_adapter)
    assert report["summary"]["ok"] == 0
    saved = json.loads(dead_house.personas_path.read_text())
    assert all(p["model"] == "" for p in saved["personas"])


# ── /model surface ───────────────────────────────────────────────────

class _StubRuntime(RuntimeMetaMixin):
    def __init__(self):
        self.context = SimpleNamespace(router=None)
        self._model_status_line = lambda: "groq (chain: groq)"


def test_model_house_renders_roster(monkeypatch):
    house = _FakeHouse()
    adapter = _adapter(environ={"GROQ_API_KEY": "x"},
                       specs=[GROQ_SPEC, VENICE_SPEC],
                       ollama_models=lambda: ["qwen2.5:3b"])
    monkeypatch.setattr(runtime_meta, "_literary_house",
                        lambda context: house)
    monkeypatch.setattr(runtime_meta, "_house_provisioner",
                        lambda context: adapter)
    stub = _StubRuntime()
    out = stub._control_model("house")
    assert "2/2 personas verified" in out
    assert "novelist (Ada) · strong → groq:openai/gpt-oss-120b" in out
    assert "copy_editor (Bea) · small → ollama:qwen2.5:3b" in out
    assert "✅" in out
    # Each follow-up command individually copyable.
    assert "`/model house`" in out
    assert "`/keys set venice`" in out
    assert "`/provision venice`" in out
    # The alias provisions too (fresh house/adapter state is cached
    # on the adapter, so this is the same verified roster).
    out_alias = stub._control_model("provision-house")
    assert "personas verified" in out_alias


def test_model_house_status_does_not_ping(monkeypatch):
    pings = []
    house = _FakeHouse()
    house.personas[0].model = "groq:openai/gpt-oss-120b"
    house.personas[0].model_tier = "strong"
    monkeypatch.setattr(runtime_meta, "_literary_house",
                        lambda context: house)
    monkeypatch.setattr(
        runtime_meta, "_house_provisioner",
        lambda context: _adapter(
            ping=lambda c: pings.append(c.name) or (True, "ok")))
    out = _StubRuntime()._control_model("house status")
    assert "novelist (Ada) · strong → groq:openai/gpt-oss-120b" in out
    assert "`/model house`" in out
    assert pings == []


def test_plain_model_appends_house_line(monkeypatch):
    monkeypatch.setattr(runtime_meta, "_literary_house",
                        lambda context: _FakeHouse())
    out = _StubRuntime()._control_model("")
    assert out.startswith("model: groq (chain: groq)")
    assert "house: 0/2 personas provisioned" in out
    assert "`/model house`" in out


def test_legacy_model_provider_path_unchanged():
    out = _StubRuntime()._control_model("no-such-provider")
    assert "can't use 'no-such-provider'" in out


# ── provisioning registry: groq / openrouter / venice ────────────────

def test_llm_provision_services_registered():
    from nomorals.accounts.provisioning import (
        LOOKUP_KEY_SERVICE_IDS,
        _PAGE_FLOWS,
        get_provision_service,
    )

    expected = {
        "groq": ("GROQ_API_KEY", "groq_models"),
        "openrouter": ("OPENROUTER_API_KEY", "openrouter_key"),
        "venice": ("VENICE_API_KEY", "venice_models"),
    }
    for service_id, (env_key, validator) in expected.items():
        svc = get_provision_service(service_id)
        assert svc is not None, service_id
        assert svc.env_keys[0] == env_key
        assert f"NM_{env_key}" in svc.env_keys
        assert svc.validator == validator
        assert svc.flow in _PAGE_FLOWS
        assert svc.login_url.startswith("https://")
        assert svc.token_url.startswith("https://")
        assert svc.signup_url.startswith("https://")
        # /keys set <id> hand-over works for them too.
        assert service_id in LOOKUP_KEY_SERVICE_IDS
    assert get_provision_service("open-router").id == "openrouter"


@pytest.mark.parametrize("service_id,url", [
    ("groq", "https://api.groq.com/openai/v1/models"),
    ("openrouter", "https://openrouter.ai/api/v1/key"),
    ("venice", "https://api.venice.ai/api/v1/models"),
])
def test_llm_validators_are_honest(service_id, url):
    from nomorals.accounts.provisioning import (
        get_provision_service,
        validate_service_token,
    )

    svc = get_provision_service(service_id)
    seen = {}

    def http_get(got_url, headers):
        seen["url"] = got_url
        seen["auth"] = headers.get("Authorization")
        return seen.pop("status"), "{}"

    seen["status"] = 200
    result = validate_service_token(svc, "secret-key", http_get=http_get)
    assert result.status == "ok"
    assert seen == {"url": url, "auth": "Bearer secret-key"}
    assert "secret-key" not in result.detail

    seen["status"] = 401
    assert validate_service_token(
        svc, "secret-key", http_get=http_get).status == "rejected"
    seen["status"] = 503
    assert validate_service_token(
        svc, "secret-key", http_get=http_get).status == "inconclusive"

    def boom(_url, _headers):
        raise ConnectionError("down")

    assert validate_service_token(
        svc, "secret-key", http_get=boom).status == "inconclusive"


# ── zero-cost local providers ────────────────────────────────────────

def test_local_providers_are_zero_cost():
    from nomorals.llm.providers.llama_cpp import LlamaCppProvider
    from nomorals.llm.providers.ollama import OllamaProvider

    assert OllamaProvider().zero_cost is True
    assert LlamaCppProvider().zero_cost is True


# ── parser: novel-* book actions ─────────────────────────────────────

NOVEL_ACTIONS = [
    "novel-status", "novel-search", "novel-directions", "novel-arc",
    "novel-outline", "novel-complete", "novel-reconcile",
    "novel-universe", "novel-analyze", "novel-original", "novel-mode",
    "novel-style", "novel-feedback",
]


def test_parser_accepts_novel_actions():
    from nomorals.cmdline.parser import _parser

    parser = _parser()
    for action in NOVEL_ACTIONS:
        args = parser.parse_args(["book", action])
        assert args.command == "book"
        assert args.action == action
