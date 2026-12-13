"""Provisioning root-ground round: registry, verbs, keys/model, CLI."""
from __future__ import annotations

import inspect
import os
from pathlib import Path

import pytest


@pytest.fixture()
def nm_home(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    return tmp_path


def test_registry_covers_required_ids():
    from nomorals.tools.models_provision import ALL_IDS
    required = {
        "xtts", "piper", "trellis", "unirig", "ace-step", "learners",
        "brain-codebeast-3.8b", "brain-qwen3.5-4b", "brain-phi-4-mini",
        "brain-qwen3-vl-4b", "llama-server", "ollama", "ollama-model",
        "house", "embeddings-fastembed", "embeddings-qwen3", "ffmpeg", "tesseract",
        "espeak-ng", "demucs", "rembg", "soundfont", "facemesh",
        "lipsync", "kaggle", "fonts", "tts-omnivoice", "tts-qwen3",
        "tts-cosyvoice", "tts-fish-s1-mini", "tts-fish-s2-pro",
    }
    assert required <= set(ALL_IDS)
    assert len(ALL_IDS) == len(set(ALL_IDS)) >= 64


def test_unknown_names_never_filtered(nm_home):
    from nomorals.tools.models_provision import plan_models, provision_models
    plan = plan_models(["ffmpeg", "nope-xyz"])
    assert plan["ok"] is False and plan["unknown"] == ["nope-xyz"]
    result = provision_models(["ffmpeg", "nope-xyz"])
    assert result["ok"] is False and "unknown" in result["verdict"]


def test_plan_cumulative_disk(nm_home, monkeypatch):
    from nomorals.tools import models_provision as mp
    plan = mp.plan_models(["brain-qwen3.5-4b", "brain-phi-4-mini"],
                          box={"total_ram_gb": 64, "free_disk_gb": 0.05,
                               "profile": "pc"})
    assert plan["ok"] is False
    assert all(r["action"] == "unavailable" for r in plan["rows"])


def test_run_signature_has_real_cwd():
    from nomorals.tools.models_provision import _run
    params = inspect.signature(_run).parameters
    assert "cwd" in params
    assert not any(p.kind is inspect.Parameter.VAR_KEYWORD
                   for p in params.values())


def test_lock_refuses_concurrent(nm_home):
    from nomorals.tools.models_provision import _ProvisionLock, provision_models
    with _ProvisionLock():
        result = provision_models(["ffmpeg"])
    assert result["ok"] is False and "lock" in result["verdict"]


def test_purge_bytes_under_nm_home(nm_home):
    from nomorals.tools.models_provision import purge_models
    target = nm_home / "models" / "piper-voices"
    target.mkdir(parents=True)
    (target / "voice.onnx").write_bytes(b"x" * 100)
    result = purge_models(["piper"])
    assert not target.exists() or not list(target.rglob("voice.onnx"))
    assert result["backends"]["piper"]["status"] in ("purged", "absent")


def test_piper_detector_weights_aware(nm_home, monkeypatch):
    from nomorals.tools import models_provision as mp
    mp._DETECT_CACHE.clear()
    monkeypatch.setattr(mp, "_module_present", lambda name: True)
    assert mp._detect_piper() is False
    d = nm_home / "models" / "piper-voices"
    d.mkdir(parents=True)
    (d / "en_US-lessac-medium.onnx").write_bytes(b"x" * 2_000_000)
    mp._DETECT_CACHE.clear()
    assert mp._detect_piper() is True


def test_setup_parser_and_flags():
    from nomorals.cmdline.parser import _parser
    args = _parser().parse_args(
        ["models", "setup", "some/model", "--gguf-file", "m.gguf"])
    assert args.model_action == "setup"
    assert args.gguf_file == "m.gguf"
    args = _parser().parse_args(["models", "plan", "--names", "ffmpeg"])
    assert args.model_action == "plan"


def test_voice_piper_kwarg():
    src = Path("nomorals/cmdline/commands/voice.py").read_text()
    assert "dest_dir=" in src and "fetch_piper_voice(" in src


def test_lifecycle_download_list_shape(nm_home, monkeypatch):
    from nomorals.llm import lifecycle as lc
    from nomorals.llm.download import DownloadResult
    life = lc.ModelLifecycle(models_dir=nm_home / "models")
    life.add("org/m1", model_id="m1")
    gguf = nm_home / "models" / "m.gguf"
    gguf.parent.mkdir(parents=True, exist_ok=True)
    gguf.write_bytes(b"GGUF" + b"x" * 100)
    fake = [DownloadResult(path=str(gguf), size=gguf.stat().st_size,
                           sha256="", verified=True)]
    monkeypatch.setattr(
        "nomorals.llm.download.HuggingFaceDownloader.download_repo",
        lambda self, *a, **k: fake)
    out = life.download("m1")
    assert out is not None


def test_checksum_mismatch_is_failure(nm_home, monkeypatch):
    from nomorals.llm.download import DownloadError, HuggingFaceDownloader
    dl = HuggingFaceDownloader(cache_dir=str(nm_home))
    target = nm_home / "f.bin"
    target.write_bytes(b"bad")
    with pytest.raises(Exception):
        dl.download_file("org/x", "f.bin", expected_sha256="0" * 64,
                         destination=str(target), use_hub=False)


def test_key_services_and_validators():
    from nomorals.accounts.provisioning import (
        LOOKUP_KEY_SERVICE_IDS, get_provision_service, validate_service_token)
    for sid in ("anthropic", "deepseek", "gemini", "openai",
                "hf_serverless", "groq", "venice"):
        assert sid in LOOKUP_KEY_SERVICE_IDS
        assert get_provision_service(sid) is not None
    for sid in ("ollama", "llama_cpp"):
        assert get_provision_service(sid) is not None
    svc = get_provision_service("anthropic")
    ok = validate_service_token(svc, "k", http_get=lambda u, h: (200, "{}"))
    bad = validate_service_token(svc, "k", http_get=lambda u, h: (401, ""))
    assert ok.status == "ok" and bad.status == "rejected"


def test_config_providers_and_provisioning(nm_home, monkeypatch):
    monkeypatch.setenv("NM_LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("NM_ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("NM_PROVISION_PROFILE_GATE", "force")
    from nomorals.core.config import load_settings
    settings = load_settings()
    assert settings.llm.provider == "anthropic"
    assert settings.llm.anthropic_api_key == "test-key"
    assert settings.provisioning.profile_gate == "force"


def test_house_pull_path_mocked(nm_home, monkeypatch):
    """Mocked: nothing answering -> Ollama pull attempted -> retry assigns."""
    from nomorals.tools import models_provision as mp
    import nomorals.agents.partner.runtime_meta as rm
    state = {"pulled": False}
    monkeypatch.setattr(rm, "_literary_house", lambda context=None: object())
    class FakeAdapter:
        notes = []
        def __init__(self, context=None):
            pass
    monkeypatch.setattr(rm, "DevonHouseProvisioner", FakeAdapter)
    monkeypatch.setattr(rm, "_provision_house", lambda house, adapter: {
        "summary": {"ok": 18 if state["pulled"] else 0, "personas": 18}})
    def fake_install(entry, run=None, pip_install=None, repair=False):
        if entry.id == "ollama-model":
            state["pulled"] = True
            return {"ok": True, "status": "installed", "detail": "pulled (mocked)"}
        return {"ok": True, "status": "installed", "detail": "mocked"}
    monkeypatch.setattr(mp, "_install_entry", fake_install)
    result = mp._provision_house_entry(context=None)
    assert state["pulled"] and result["ok"] is True


def test_brain_tools_register():
    from nomorals.tools.models_provision import register
    names = []

    class FakeRegistry:
        def register(self, name, **kw):
            names.append(name)
            return lambda fn: fn
    register(FakeRegistry())
    for n in ("provisioning_status", "provisioning_plan",
              "provisioning_install", "provisioning_verify",
              "provisioning_key_health", "__provisioning_tick__"):
        assert n in names


def test_scheduler_job_declares_routine(nm_home):
    from nomorals.tools.models_provision import ensure_provisioning_job
    added = []

    class FakeScheduler:
        def list_jobs(self):
            return []
        def add(self, name, spec, kind, payload, **kw):
            added.append((name, spec, kind, payload, kw))
            return {"id": "j1"}
    out = ensure_provisioning_job(FakeScheduler())
    assert out[0]["scheduled"] is True
    assert added[0][4].get("routine") is True
    assert added[0][3]["tool"] == "__provisioning_tick__"


def test_installer_writes_nm_home():
    ps1 = Path("scripts/install_devon_windows.ps1").read_text()
    assert "Join-Path $NmHome '.env'" in ps1
    assert "models.yaml" not in ps1
    assert "piper-voices" in ps1


def test_ensure_resource_resume_and_corrupt(nm_home):
    """Real probe: local file artifact via file://, corrupt repair."""
    import hashlib
    from nomorals.core.provision import ResourceSpec, ensure_resource
    src = nm_home / "src.bin"
    data = b"hello-provisioning" * 100
    src.write_bytes(data)
    dest = nm_home / "out" / "a.bin"
    sha = hashlib.sha256(data).hexdigest()
    spec = ResourceSpec(name="probe", urls=(src.as_uri(),), dest=dest,
                        expected_bytes=len(data), sha256=sha)
    out = ensure_resource(spec)
    assert Path(out["path"]).read_bytes() == data
    # corrupt the artifact: re-ensure detects + repairs it
    dest.write_bytes(b"corrupt")
    out2 = ensure_resource(spec)
    assert Path(out2["path"]).read_bytes() == data
