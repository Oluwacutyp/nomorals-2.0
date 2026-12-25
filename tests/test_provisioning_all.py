"""Provisioning-all round: registry coverage, opt-in, house roles,
vision fix, repair force-reinstall, config validator, chat depth."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

NEW_IDS = {
    "brain-qwen3-0.6b", "brain-qwen4-35b-a3b", "brain-codebeast-7b-vl",
    "brain-qwen2.5-vl-7b", "video-ltx-distilled", "video-stableanimator",
    "img-flux2-dev", "img-flux1-kontext-dev", "img-qwen-image-2512",
    "img-qwen-image-edit", "img-z-image-turbo", "img-flux1-schnell",
    "img-sdxl-base", "img-instruct-pix2pix", "embeddings-minilm",
    "embeddings-bge-m3", "tts-orpheus-snac", "stt-vosk-model",
    "stt-openai-whisper", "rvc-hubert", "rvc-miku", "vits-tinybert",
    "train-base-qwen2.5-7b-abliterated", "sam-weights",
    "realesrgan-weights",
}
CATALOG_IDS = {
    "catalog-dolphin-2.9.1-llama-3-8b",
    "catalog-dolphin-2.9.1-llama-3-8b-gguf",
    "catalog-dolphin-2.9.2-qwen2-72b",
    "catalog-dolphin-2.9.3-qwen2.5-1.5b",
    "catalog-dolphin-2.9.4-llama3.1-8b",
    "catalog-dolphin-2.9.4-phi-4",
    "catalog-hermes-3-llama-3.1-8b",
    "catalog-llama-3-8b-gguf",
    "catalog-llava-1.5-7b-hf",
    "catalog-mistral-7b-instruct-v0.3",
    "catalog-mistral-nemo-12b-gguf",
    "catalog-phi-3.5-mini-gguf",
    "catalog-phi-3.5-mini-instruct",
    "catalog-qwen2-vl-7b-instruct",
    "catalog-qwen2.5-7b-gguf",
    "catalog-qwen2.5-7b-instruct",
    "catalog-qwen2.5-coder-7b-instruct",
}


def test_registry_count_and_new_entries():
    from nomorals.tools.models_provision import ALL_IDS, BACKENDS
    from nomorals.tools.provisioning_registry import EXTRA_ENTRIES
    assert len(ALL_IDS) == 111
    # 23 legacy BACKENDS + 88 EXTRA_ENTRIES, disjoint: rembg lives
    # only in BACKENDS (its duplicate EXTRA entry was removed, which
    # moved EXTRA 89 -> 88 while ALL_IDS stayed 111 unique).
    assert len(BACKENDS) == 23
    assert len(EXTRA_ENTRIES) == 88
    assert not ({e.id for e in EXTRA_ENTRIES} & set(BACKENDS))
    assert ALL_IDS.count("rembg") == 1
    assert len(ALL_IDS) == len(BACKENDS) + len(EXTRA_ENTRIES)
    assert len(set(ALL_IDS)) == len(ALL_IDS)
    assert set(ALL_IDS) >= NEW_IDS
    assert set(ALL_IDS) >= CATALOG_IDS
    # llm MODEL_CATALOG fully covered: 17 catalog-* + 2 embeddings.
    from nomorals.llm.registry import MODEL_CATALOG
    assert len(MODEL_CATALOG) == 19
    assert len(CATALOG_IDS) == 17
    # Every non-embedding catalog repo is a catalog-* entry's source.
    from nomorals.tools.provisioning_registry import EXTRA_ENTRIES
    catalog_repos = {e.hf_repo for e in EXTRA_ENTRIES
                     if e.id.startswith("catalog-")}
    for entry in MODEL_CATALOG:
        if entry.kind != "embedding":
            assert entry.repo_id in catalog_repos, entry.repo_id
    for entry in MODEL_CATALOG:
        if entry.kind == "embedding":
            assert entry.repo_id in {
                e.hf_repo for e in EXTRA_ENTRIES
                if e.id in ("embeddings-minilm", "embeddings-bge-m3")}


def test_registry_corrections():
    from nomorals.tools.provisioning_registry import EXTRA_ENTRIES
    by_id = {e.id: e for e in EXTRA_ENTRIES}
    wan = by_id["video-wan"]
    assert wan.hf_repo == "Wan-AI/Wan2.2-TI2V-5B-Diffusers"
    assert wan.size_mb == 34200
    orpheus = by_id["tts-orpheus"]
    # Delegate entry: the repo rides in `source`, not `hf_repo`.
    assert orpheus.source == "hf:canopylabs/orpheus-tts-0.1-finetune-prod"
    assert orpheus.size_mb == 15100
    # Avatar shares the lipsync delegate's bytes: no double-count.
    assert by_id["avatar"].size_mb == 0
    # LTX base is diffusers layout only, distilled is the backend default.
    assert by_id["video-ltx"].size_mb == 19000
    assert by_id["video-ltx-distilled"].size_mb == 37500


def test_opt_in_skipped_by_install_all_and_plan(tmp_path, monkeypatch):
    from nomorals.tools import models_provision as mp
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    wanted, unknown = mp.resolve_names(None)
    assert not unknown
    assert "brain-qwen4-35b-a3b" not in wanted
    assert "brain-qwen3-0.6b" in wanted  # regular: house small tier
    plan = mp.plan_models(None)
    optin_rows = [r for r in plan["rows"] if r.get("action") == "opt-in"]
    assert any(r["id"] == "brain-qwen4-35b-a3b" for r in optin_rows)
    assert "brain-qwen4-35b-a3b" not in [r["id"] for r in plan["rows"]
                                         if r.get("action") != "opt-in"]
    # Explicit name still resolves and installs.
    wanted2, _ = mp.resolve_names(["brain-qwen4-35b-a3b"])
    assert wanted2 == ["brain-qwen4-35b-a3b"]


def test_opt_in_set_contents():
    from nomorals.tools.models_provision import OPT_IN_IDS
    assert len(OPT_IN_IDS) == 28
    assert "brain-qwen4-35b-a3b" in OPT_IN_IDS
    assert "brain-qwen3-0.6b" not in OPT_IN_IDS
    assert CATALOG_IDS <= OPT_IN_IDS


def test_role_models_mapping():
    from nomorals.books.literary_house import LiteraryHouse, ROLE_ORDER
    assert set(LiteraryHouse.ROLE_MODELS) == set(ROLE_ORDER)
    small = {"copy_editor", "beta_reader", "archivist", "librarian"}
    standard = {"short_story_writer", "playwright", "screenwriter",
                "essayist", "biographer", "line_editor", "publisher",
                "agent", "storyteller"}
    strong = {"novelist", "poet", "developmental_editor", "critic",
              "translator"}
    assert len(small | standard | strong) == 18
    for role in small:
        assert LiteraryHouse.ROLE_MODELS[role] == "brain-qwen3-0.6b"
    for role in standard:
        assert LiteraryHouse.ROLE_MODELS[role] == "brain-qwen3.5-4b"
    for role in strong:
        # Broker/provider default; Qwen4 is the documented opt-in
        # alternative via NM_LITERARY_MODEL_<ROLE>.
        assert LiteraryHouse.ROLE_MODELS[role] == ""


def test_resolve_model_fills_role_model(tmp_path):
    from nomorals.books.literary_house import LiteraryHouse
    house = LiteraryHouse(root=tmp_path / "house")
    for persona in house.list_personas():
        route = house.resolve_model(persona)
        if persona.role in ("copy_editor", "beta_reader", "archivist",
                            "librarian"):
            assert route["model"] == "brain-qwen3-0.6b"
            assert route["source"] == "role_model"


def test_house_detector_reads_real_state(tmp_path, monkeypatch):
    from nomorals.books import literary_house as lh
    monkeypatch.setenv("NM_WORKSPACE_DIR", str(tmp_path))
    ok, detail = lh.house_status()
    assert ok is False and "no house personas" in detail
    root = tmp_path / "books" / "literary_house"
    root.mkdir(parents=True)
    personas = [{"role": r, "model": "brain-qwen3.5-4b", "name": r}
                for r in lh.ROLE_ORDER]
    (root / "personas.json").write_text(
        json.dumps({"personas": personas}), encoding="utf-8")
    ok, detail = lh.house_status()
    assert ok is True and "all 18 roles" in detail
    personas[0]["model"] = ""
    (root / "personas.json").write_text(
        json.dumps({"personas": personas}), encoding="utf-8")
    ok, detail = lh.house_status()
    assert ok is False and "without a model" in detail


def test_house_provision_never_persists_unverified(tmp_path):
    from nomorals.books.literary_house import LiteraryHouse
    house = LiteraryHouse(root=tmp_path / "house")
    before = {p.id: p.model for p in house.list_personas()}

    class BadProvisioner:
        def assign(self, role, tier):
            return "brain-qwen3.5-4b"

        def verify(self, model):
            return False  # nothing answers

    result = house.provision(BadProvisioner())
    assert result["summary"]["failed"] == 18
    after = {p.id: p.model for p in house.list_personas()}
    assert after == before  # no unverified assignment persisted
    # And a rejected candidate is never resurrected from the pool.
    for row in result["roles"]:
        assert row["model"] in ("", "brain-qwen3.5-4b")
        assert row["ok"] is False


def test_vision_lifecycle_methods_exist_and_fail_honestly(tmp_path, monkeypatch):
    from nomorals.llm.lifecycle import LifecycleError, get_lifecycle
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    lc = get_lifecycle()
    assert lc is get_lifecycle()
    assert hasattr(lc, "ensure_vision_model")
    assert hasattr(lc, "describe_image_local")
    assert hasattr(lc, "release_vision_model")
    # No weights on disk in the isolated home: honest False, no raise.
    assert lc.ensure_vision_model() is False
    with pytest.raises(LifecycleError):
        lc.describe_image_local(b"\x89PNG", "what is this?")
    lc.release_vision_model()  # never raises


def test_vision_complete_image_posts_image_url(monkeypatch):
    import nomorals.llm.local_server as ls

    seen: dict = {}

    class FakeResp:
        ok = True
        status = 200
        text = '{"choices": [{"message": {"content": "a red bicycle"}}]}'

    class FakeClient:
        def __init__(self, **kw):
            pass

        def post_json(self, url, payload, **kw):
            seen["url"] = url
            seen["payload"] = payload
            return FakeResp()

    monkeypatch.setattr(ls, "HttpClient", FakeClient)
    mgr = ls.GGUFServerManager(host="127.0.0.1", port=18082)
    assert mgr.complete_image(b"\x89PNG", "what is this?") == "a red bicycle"
    content = seen["payload"]["messages"][0]["content"]
    assert content[0]["type"] == "image_url"
    assert content[0]["image_url"]["url"].startswith("data:image/png;base64,")
    assert content[1] == {"type": "text", "text": "what is this?"}


def test_repair_bypasses_already_installed_skip(tmp_path, monkeypatch):
    from nomorals.tools import models_provision as mp
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    calls: list[str] = []

    def fake_install(name, box, **kw):
        calls.append(name)
        return {"ok": True, "status": "installed", "detail": "fake"}

    monkeypatch.setattr(mp, "_install_any", fake_install)
    # Detector says installed (plan action "skip") — fake the plan so
    # the test does not depend on what this box has on disk.
    monkeypatch.setattr(mp, "_invalidate_detect_cache", lambda name: None)
    monkeypatch.setattr(mp, "plan_models", lambda names, **kw: {
        "ok": True, "unknown": [],
        "rows": [{"id": "embeddings-minilm", "action": "skip",
                  "reason": "installed", "size_mb": 100}],
        "box": {}, "verdict": "COMPLETE"})
    result = mp.provision_models(["embeddings-minilm"])
    assert result["backends"]["embeddings-minilm"]["status"] in (
        "already-installed", "installed")
    assert calls == []  # plain provision skips
    result = mp.provision_models(["embeddings-minilm"], repair=True)
    assert calls == ["embeddings-minilm"]  # repair force-reinstalls
    assert result["backends"]["embeddings-minilm"]["status"] == "installed"


def test_character_pip_force_reinstall(monkeypatch):
    import nomorals.characters.provision as cp
    argv: list[list[str]] = []
    monkeypatch.setattr(cp, "_run",
                        lambda a, **kw: argv.append(list(a)) or _FakeProc())
    steps: list[str] = []
    ok, _ = cp._pip(["somepkg"], "label", steps, force=True)
    assert ok is True
    assert "--force-reinstall" in argv[0]
    ok, _ = cp._pip(["somepkg"], "label", steps)
    assert "--force-reinstall" not in argv[1]


class _FakeProc:
    returncode = 0
    stdout = ""
    stderr = ""


def test_config_validator_allows_concurrency_zero():
    from nomorals.core.config import Settings, _validate
    s = Settings()
    s.provisioning.concurrency = 0  # 0 = unlimited, docs promise it
    _validate(s)
    s.provisioning.concurrency = -1
    with pytest.raises(Exception):
        _validate(s)


def test_chat_verify_depth_reaches_verify(monkeypatch):
    import nomorals.audio.models as am
    import nomorals.tools.models_provision as mp
    seen: dict = {}

    def fake_verify(names=None, depth=None, **kw):
        seen["names"] = names
        seen["depth"] = depth
        return {"backends": {}, "verdict": "COMPLETE"}

    monkeypatch.setattr(mp, "verify_models", fake_verify)
    am.control_models("verify --depth full embeddings-minilm")
    assert seen["depth"] == "full"
    assert seen["names"] == ["embeddings-minilm"]
    am.control_models("verify embeddings-minilm")
    assert seen["depth"] is None


def test_voice_fetch_orpheus_repo_and_patterns():
    from nomorals.voice.fetch import MODEL_REGISTRY
    reg = MODEL_REGISTRY["orpheus"]
    assert reg["hf_repo"] == "canopylabs/orpheus-tts-0.1-finetune-prod"
    assert "*.safetensors" in reg["allow_patterns"]


def test_qwen4_doc_exists_and_states_unknowns():
    doc = Path(__file__).resolve().parents[1] / "docs" / "QWEN4_HARDWARE_FIT.md"
    text = doc.read_text(encoding="utf-8")
    assert len(text) > 2000
    for needle in ("32.9 GB", "113 GB", "1M", "no GPU",
                   "unknown", "Kaggle", "$0.06"):
        assert needle in text
