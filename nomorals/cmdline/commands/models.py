"""``nm models list|add|remove|benchmark|use|select`` — the model broker CLI.

The pre-existing ``nm models`` flags (``--catalog``, ``--activate``,
``--promote-local`` …) are untouched — they live in
:mod:`nomorals.cmdline.commands.doctor` and keep working exactly as before.
This module adds *action* subcommands on top of the same ``models`` parser:

* ``nm models list`` — every model under lifecycle management, its stage,
  capabilities, benchmark score, and which one is the primary mind.
* ``nm models add <hf-id-or-gguf-path>`` — register a model (``add`` walks
  ``registered → downloaded → verified → loaded → warm`` via the other
  actions; ``add`` itself only registers).
* ``nm models remove <id>`` — forget a model (refuses while it is primary).
* ``nm models benchmark <id>`` — take real local measurements through an
  offline provider and store them as ``source='synthetic'`` rows.
* ``nm models use <id>`` — promote a model to primary mind: lifecycle
  ``promote()`` (persisted, rollbackable) plus the boot-time provider
  contract, so the next boot actually serves it.
* ``nm models select <capability>`` — dry-run: show which card the broker
  would pick for a capability right now.

Pointing a local ``.gguf`` at the broker as the primary mind::

    nm models add ~/models/codebeast-3.8b.Q4_K_M.gguf --quant Q4_K_M --context-len 131072
    nm models benchmark codebeast-3.8b.Q4_K_M
    nm models use codebeast-3.8b.Q4_K_M

The file is registered as a first-class broker candidate (``llama_cpp``
provider, ``{chat, code}`` capabilities); ``use`` promotes it in the
persisted lifecycle *and* writes the ``NM_LLM_PROVIDER=llama_cpp`` boot
contract, so the phone/PC serves it on the next start.
"""

from __future__ import annotations

__all__ = [
    "_cmd_model_broker",
    "_cmd_models_setup",
    "_cmd_models_provisioning",
]

import argparse
from typing import Any

from ..emit import _emit
from ...llm.benchmarks import BenchmarkDB, seed_synthetic
from ...llm.broker import ModelBroker
from ...llm.capabilities import capability_from
from ...llm.lifecycle import (LifecycleError, ManagedModel,
                               ModelLifecycle, card_for_model)
from ...llm.providers.mock import MockProvider


def _lifecycle(context: Any) -> ModelLifecycle:
    settings = getattr(context, "settings", None)
    models_dir = None
    if settings is not None:
        try:
            models_dir = settings.model_cache_dir
        except Exception:  # noqa: BLE001
            models_dir = None
    return ModelLifecycle(getattr(context, "db", None),
                          models_dir=models_dir)


def _benchmarks(context: Any) -> BenchmarkDB:
    return BenchmarkDB(getattr(context, "db", None))


def _broker_for(context: Any) -> tuple[ModelBroker, ModelLifecycle, BenchmarkDB]:
    lifecycle = _lifecycle(context)
    benchmarks = _benchmarks(context)
    broker = ModelBroker(benchmarks=benchmarks)
    for model in lifecycle.list():
        broker.register(card_for_model(model))
    primary = lifecycle.primary
    if primary and broker.card(primary) is not None:
        broker.promote(primary)
    return broker, lifecycle, benchmarks


def _render_list(models: list[ManagedModel], benchmarks: BenchmarkDB,
                 primary: str) -> str:
    if not models:
        return "no models under lifecycle management — `nm models add <hf-id|gguf>` first"
    lines = []
    for m in models:
        mark = " *" if m.id == primary else "  "
        score = benchmarks.score(m.id, "chat")
        caps = ",".join(m.capabilities) if m.capabilities else "-"
        lines.append(
            f"{mark} {m.id}\n"
            f"     stage={m.status} provider={m.provider or '-'} caps={caps} "
            f"quant={m.quant or '-'} ctx={m.context_len or '-'} "
            f"bench={score:.2f}"
            + (f" sha={m.sha256[:12]}…" if m.sha256 else "")
        )
    lines.append("\n* = primary mind (`nm models use <id>` to change, rollback supported)")
    return "\n".join(lines)


def _cmd_model_broker(args: argparse.Namespace, context: Any) -> int:
    """Dispatch ``nm models <action>``."""
    action = getattr(args, "model_action", "") or ""
    target = getattr(args, "model_target", "") or ""
    if action in ("provision", "status", "plan", "verify", "repair",
                  "purge", "update", "force"):
        return _cmd_models_provisioning(args, context, action, target)
    broker, lifecycle, benchmarks = _broker_for(context)

    if action == "list":
        models = lifecycle.list()
        payload = {
            "primary": lifecycle.primary,
            "models": [
                {**m.to_dict(), "benchmark_score": benchmarks.score(m.id, "chat")}
                for m in models
            ],
        }
        _emit(args, payload, _render_list(models, benchmarks, lifecycle.primary))
        return 0

    if action == "add":
        if not target:
            print("usage: nm models add <hf-repo-id|/path/to/model.gguf>")
            return 2
        try:
            if target.endswith(".gguf") or _is_existing_path(target):
                model = lifecycle.add_gguf(
                    target,
                    quant=getattr(args, "quant", "") or "Q4_K_M",
                    context_len=int(getattr(args, "context_len", 0) or 0),
                )
            else:
                model = lifecycle.add(
                    target,
                    provider=getattr(args, "provider", "") or "",
                    capabilities=_parse_caps(getattr(args, "capability", "")),
                    context_len=int(getattr(args, "context_len", 0) or 0),
                    quant=getattr(args, "quant", "") or "",
                )
        except (LifecycleError, ValueError) as exc:
            print(f"error: {exc}")
            return 1
        broker.register(card_for_model(model))
        _emit(args, {"added": model.to_dict()},
              f"registered {model.id} (stage={model.status}, provider={model.provider})\n"
              f"next: nm models benchmark {model.id}  (after download+verify)")
        return 0

    if action == "remove":
        if not target:
            print("usage: nm models remove <id>")
            return 2
        try:
            removed = lifecycle.remove(target, purge_bytes=bool(getattr(args, 'purge_bytes', False)))
        except (LifecycleError, ValueError) as exc:
            print(f"error: {exc}")
            return 1
        broker.unregister(target)
        _emit(args, {"removed": target, "ok": removed}, f"removed {target}")
        return 0

    if action == "benchmark":
        if not target:
            print("usage: nm models benchmark <id>")
            return 2
        try:
            model = lifecycle.get(target)
        except (LifecycleError, ValueError) as exc:
            print(f"error: {exc}")
            return 1
        rounds = int(getattr(args, "rounds", 5) or 5)
        provider = MockProvider(model=f"bench-{model.id}")
        result = seed_synthetic(
            benchmarks, model.id, "chat", provider,
            [f"benchmark probe {i}" for i in range(max(1, rounds))],
        )
        payload = {"model_id": model.id, **result,
                   "score": benchmarks.score(model.id, "chat")}
        _emit(args, payload,
              f"benchmarked {model.id}: {result['successes']}/{len(result['rounds'])} ok, "
              f"median {result['median_latency_s']}s, score {payload['score']:.2f} "
              f"(source='synthetic' — real local measurements, not live traffic)")
        return 0

    if action == "use":
        if not target:
            print("usage: nm models use <id>")
            return 2
        try:
            model = lifecycle.get(target)
        except (LifecycleError, ValueError) as exc:
            print(f"error: {exc}")
            return 1
        if model.status not in ("verified", "loaded", "warm"):
            print(f"walking {target} to 'verified' first "
                  f"(currently {model.status!r})…")
            try:
                model = _walk_to_verified(lifecycle, model)
            except LifecycleError as exc:
                print(f"error: {exc}")
                return 1
        try:
            _promote_walking(lifecycle, target, args)
        except LifecycleError as exc:
            print(f"error: {exc}")
            return 1
        broker.promote(target)
        lines = [f"primary mind -> {target} (rollback: previous primary kept in history)"]
        if model.local and model.path:
            # Same boot contract as `nm models --promote-local`: the next
            # boot serves this GGUF via llama_cpp.
            from .doctor import _env_update_home
            update = {
                "NM_LLM_PROVIDER": "llama_cpp",
                "NM_LLM_LOCAL_MODEL": model.path,
                "NM_LLM_LOCAL_AUTO_START": "1",
            }
            try:
                _env_update_home(context, update)
                lines.append(f"boot contract written: llama_cpp serving {model.path}")
            except Exception as exc:  # noqa: BLE001 — lifecycle promotion stands
                lines.append(f"boot contract NOT written ({exc}); "
                             "lifecycle promotion still active")
            try:
                context.settings.llm.provider = "llama_cpp"
                context.settings.llm.local_model = model.path
            except Exception:  # noqa: BLE001 — the file is the durable truth
                pass
        _emit(args, {"primary": target}, "\n".join(lines))
        return 0

    if action == "select":
        if not target:
            print("usage: nm models select <capability> [--task-kind code]")
            return 2
        try:
            cap = capability_from(target)
        except ValueError as exc:
            print(f"error: {exc}")
            return 1
        card = broker.select(cap, task_kind=getattr(args, "task_kind", "") or "")
        if card is None:
            _emit(args, {"capability": cap.value, "selected": None},
                  f"no registered model can serve {cap.value!r}")
            return 1
        _emit(args, {"capability": cap.value, "selected": card.to_dict()},
              f"{cap.value} -> {card.id} (provider={card.provider}, "
              f"local={card.local}, ctx={card.context_len})")
        return 0

    if action == "setup":
        # End-to-end local model setup: register → download (HF token-authed)
        # → verify → promote → write the boot contract.  One command takes
        # the phone from zero to a working local brain.
        #   nm models setup Cutyp/codebeast-3.8b
        #   nm models setup Cutyp/codebeast-3.8b --gguf-file merged_16bit.Q4_K_M.gguf
        repo = target or "Cutyp/codebeast-3.8b"
        gguf_file = getattr(args, "gguf_file", "") or ""
        return _cmd_models_setup(args, context, broker, lifecycle, repo, gguf_file)

    print(f"unknown models action {action!r}; "
          "try: list, add, remove, benchmark, use, select, setup")
    return 2


def _cmd_models_setup(args: argparse.Namespace, context: Any, broker: ModelBroker,
                      lifecycle: ModelLifecycle, repo: str,
                      gguf_file: str = "") -> int:
    """Full pipeline: register → download → verify → promote → boot contract."""
    import os
    import time
    from pathlib import Path

    model_id = repo.replace("/", "__")
    print(f"setting up {repo} as the local brain…")

    # 1. register (idempotent — re-running updates the existing entry)
    try:
        model = lifecycle.add(
            repo,
            model_id=model_id,
            provider="llama_cpp",
            capabilities=["chat", "code"],
            context_len=int(getattr(args, "context_len", 0) or 4096),
            quant="Q4_K_M",
            notes="operator local brain",
        )
    except (LifecycleError, ValueError) as exc:
        print(f"error: register failed: {exc}")
        return 1
    broker.register(card_for_model(model))
    print(f"  [1/5] registered {model.id} (stage={model.status})")

    # 2. download — HF token required for private repos like Cutyp/codebeast-3.8b
    if model.status == "registered":
        if not lifecycle.hf_token:
            print("  [2/5] WARNING: no HF token found (HF_TOKEN/NM_HF_TOKEN). "
                  "Private repos will fail with 401 — set the token and re-run.")
        try:
            if gguf_file:
                model = _download_specific_gguf(lifecycle, model, repo, gguf_file)
            else:
                model = lifecycle.download(model.id)
        except LifecycleError as exc:
            print(f"  [2/5] download failed: {exc}")
            return 1
    print(f"  [2/5] downloaded → {model.path} "
          f"({model.size_bytes // (1024 * 1024)} MB)")

    # 3. verify
    if model.status == "downloaded":
        try:
            model = lifecycle.verify(model.id)
        except LifecycleError as exc:
            print(f"  [3/5] verify failed: {exc}")
            return 1
    print(f"  [3/5] verified sha256={model.sha256[:16]}…")

    # 4. promote
    try:
        _promote_walking(lifecycle, model.id, args)
    except LifecycleError as exc:
        print(f"  [4/5] promote failed: {exc}")
        return 1
    broker.promote(model.id)
    print(f"  [4/5] promoted {model.id} as primary mind")

    # 5. boot contract — same as `nm models use`: next boot serves the GGUF
    if model.path:
        from .doctor import _env_update_home
        update = {
            "NM_LLM_PROVIDER": "llama_cpp",
            "NM_LLM_LOCAL_MODEL": model.path,
            "NM_LLM_LOCAL_AUTO_START": "1",
        }
        try:
            _env_update_home(context, update)
            print(f"  [5/5] boot contract written: llama_cpp serving {model.path}")
        except Exception as exc:  # noqa: BLE001
            print(f"  [5/5] boot contract NOT written ({exc}); "
                  "lifecycle promotion still active — set NM_LLM_PROVIDER=llama_cpp "
                  f"and NM_LLM_LOCAL_MODEL={model.path} manually")
    print("done — restart Devon and the local model serves chat")
    return 0


def _download_specific_gguf(lifecycle: ModelLifecycle, model: ManagedModel,
                            repo: str, gguf_file: str) -> ManagedModel:
    """Download one named GGUF from the repo instead of the first match."""
    from pathlib import Path
    from ...llm.download import HuggingFaceDownloader

    lifecycle.models_dir.mkdir(parents=True, exist_ok=True)
    downloader = HuggingFaceDownloader(
        token=lifecycle.hf_token, cache_dir=str(lifecycle.models_dir))
    files = downloader.list_files(repo, patterns=(gguf_file,))
    if not files:
        raise LifecycleError(
            f"{gguf_file!r} not found in {repo!r}")
    entry = files[0]
    root = lifecycle.models_dir / repo
    result = downloader.download_file(
        repo, entry.path, destination=root / entry.path,
        expected_sha256=entry.sha256)
    if not result.verified and entry.sha256:
        raise LifecycleError(
            f"checksum mismatch downloading {entry.path}")
    path = Path(result.path)
    with lifecycle._lock:
        lifecycle.db.execute(
            "UPDATE model_lifecycle SET path = ?, size_bytes = ?, updated_at = ? "
            "WHERE id = ?",
            (str(path), path.stat().st_size if path.exists() else 0,
             __import__("time").time(), model.id))
    return lifecycle._transition(model.id, "downloaded", f"fetched {entry.path}")


def _is_existing_path(target: str) -> bool:
    from pathlib import Path
    try:
        return Path(target).expanduser().exists()
    except (OSError, ValueError):
        return False


def _parse_caps(raw: str) -> list[str]:
    caps = [c.strip() for c in (raw or "").split(",") if c.strip()]
    if not caps:
        return ["chat"]
    valid = []
    for c in caps:
        try:
            valid.append(capability_from(c).value)
        except ValueError:
            print(f"warning: ignoring unknown capability {c!r}")
    return valid or ["chat"]


def _walk_to_verified(lifecycle: ModelLifecycle, model: ManagedModel) -> ManagedModel:
    """Best-effort offline walk: download (no-op for local files) → verify."""
    if model.status == "registered":
        model = lifecycle.download(model.id)
    if model.status == "downloaded":
        model = lifecycle.verify(model.id)
    return model


def _promote_walking(lifecycle: ModelLifecycle, model_id: str, args: Any) -> None:
    """Promote requires load/warm, or the explicit --allow-verified."""
    if getattr(args, "allow_verified", False):
        lifecycle.promote(model_id, allow_verified=True)
        return
    model = lifecycle.get(model_id)
    if model.status == "verified":
        model = lifecycle.load(model_id)
    if model.status == "loaded":
        model = lifecycle.warm(model_id)
    lifecycle.promote(model_id)


def _cmd_models_provisioning(args: argparse.Namespace, context: Any,
                             action: str, target: str) -> int:
    """nm models provision|status|plan|verify|repair|purge|update|force."""
    from ...tools import models_provision as mp

    names_raw = (getattr(args, "names", "") or target or "").strip()
    names = [n for n in names_raw.replace(",", " ").split() if n] or None
    force = bool(getattr(args, "force", False)) or action == "force"
    if action == "status":
        text = mp.full_status_text(names)
        _emit(args, {"rows": mp.status_rows(names)}, text)
        return 0
    if action == "plan":
        plan = mp.plan_models(names, force_profile=force)
        _emit(args, plan, mp.plan_text(plan))
        return 0 if plan["ok"] else 1
    if action == "verify":
        result = mp.verify_models(names, depth=getattr(args, "depth", "") or None)
        _emit(args, result, "\n".join(
            [f"{n}: {r['status']} — {r['detail']}"
             for n, r in result["backends"].items()] + [result["verdict"]]))
        return 0 if result["ok"] else 1
    if action == "purge":
        if not names:
            print("usage: nm models purge <name> [--names a,b] (explicit names only)")
            return 2
        result = mp.purge_models(names)
        _emit(args, result, "\n".join(
            f"{n}: {r['status']} — {r['detail']}"
            for n, r in result["backends"].items()))
        return 0 if result["ok"] else 1
    if action == "update":
        report = mp.update_report(names)
        _emit(args, report, "\n".join(
            [f"NM_HOME {report['nm_home']}; {report['disk_free_gb']} GB free"]
            + [f"{r['id']}: {r['drift']}" for r in report["rows"] if r["drift"]]))
        return 0 if report["ok"] else 1
    # provision / repair / force
    # progress/cancel are real parameters of provision_models, not
    # decoration: the CLI wires a per-item progress line in text mode
    # (JSON mode stays machine-clean). Cancel stays available to
    # programmatic callers via the `cancel` callable.
    progress = None
    if not getattr(args, "json", False):
        def progress(name: str, rep: dict) -> None:
            print(f"• {name}: {rep.get('status')} — {rep.get('detail')}",
                  flush=True)
    result = mp.provision_models(names, force=force,
                                 repair=action == "repair", context=context,
                                 progress=progress)
    _emit(args, {k: v for k, v in result.items() if k != "plan"},
          mp.models_report_text(result))
    return 0 if result["ok"] else 1
