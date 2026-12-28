"""``nm doctor`` / ``models`` / ``setup`` — environment and model health."""

from __future__ import annotations

__all__ = [
    "_cmd_doctor",
    "_cmd_models",
    "_cmd_models_doctor",
    "_cmd_setup",
    "_cmd_setup_interactive",
]

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from ...compat import feature_report, native_section, report_as_text
from ...llm.brain import brain_for
from ...version import __version__
from ..emit import _emit


def _model_provider_rows(settings: Any) -> list[dict[str, Any]]:
    """Keyed-provider catalog rows for doctor (offline, no key values).

    State is the unified inclusion vocabulary: ``value`` =
    explicitly chained, ``default`` = auto-included by a resolved
    key, ``off`` = key present but the mode excludes it,
    ``unavailable`` = no key (reason names the env vars).  The same
    rows back the settings/registry surfacing — one catalog, every
    surface (``llm/provider_keys.py``).
    """
    from ...llm.provider_keys import (
        provider_catalog_rows,
        settings_keys_from_llm,
    )

    llm = getattr(settings, "llm", None)
    explicit = [getattr(llm, "provider", ""),
                *(getattr(llm, "fallback_chain", None) or [])]
    return provider_catalog_rows(
        explicit=explicit,
        mode=getattr(llm, "auto_include_keyed", "default"),
        settings_keys=settings_keys_from_llm(llm),
    )


def _sparks_live_ledger(settings: Any) -> Any:
    """The real delivery-identity ledger, opened READ-ONLY.

    Resolution mirrors economy_jobs: ``NM_NOTIFICATION_LEDGER_PATH``
    first, else the main database.  A missing file/table is
    ``None``/unavailable — inspection never creates or migrates
    anything on the host."""
    import sqlite3

    from ...social.chat.notification_ledger import NotificationLedger

    candidates = []
    env_path = os.environ.get(
        "NM_NOTIFICATION_LEDGER_PATH", "").strip()
    if env_path:
        candidates.append(env_path)
    if getattr(settings, "db_path", None):
        candidates.append(str(settings.db_path))
    for path in candidates:
        if path and os.path.isfile(path):
            conn = sqlite3.connect(
                f"file:{path}?mode=ro", uri=True, timeout=10.0)
            conn.row_factory = sqlite3.Row
            return NotificationLedger(conn)
    return None


def _cmd_doctor(args: argparse.Namespace, settings: Any) -> int:
    if getattr(args, "sparks", False):
        # Wave 64 live-proof prep: fake legs only, isolated temp
        # store/ledger, real ledger inspected read-only.  Runs
        # alone so the verdict is one screenshot on the RDP and
        # the exit code is the verdict.
        from ...community.sparks_proof import (
            render_sparks_proof,
            run_sparks_live_proof,
            sparks_exit_code,
        )

        sim_only = bool(getattr(args, "sim_only", False))
        try:
            result = run_sparks_live_proof(
                live_ledger=(None if sim_only
                             else _sparks_live_ledger(settings)),
                sim_only=sim_only)
        except Exception as exc:  # noqa: BLE001 - exit 4 contract
            print("SIMULATION UNKNOWN · LIVE-LEDGER UNKNOWN · "
                  "LIVE-PROOF OWED — tool failed: "
                  f"{type(exc).__name__}: {exc}"[:200])
            return 4
        if getattr(args, "json", False):
            print(json.dumps({"sparks_proof": result},
                             indent=2, default=str))
        else:
            print(render_sparks_proof(result))
        # Exit 0-3 contract (sparks_exit_code): sim PASS above
        # anomalies/unknown/not-attached never exits 0; explicit
        # --sim-only scopes the contract to SIMULATION.
        return sparks_exit_code(result)
    if getattr(args, "build_native", False):
        from ... import native as _native
        ok, msg = _native.build()
        print(f"native build: {'OK' if ok else 'FAILED'} — {msg}")
        print()
    # Wave 249: the environment report composes through the compat
    # parity query (same composition as CLI/brain/endpoint); the
    # legacy feature_report shape is preserved, and doctor always
    # reports — any query failure falls back to the organ directly.
    from ...compat.query import compat_query

    _home = getattr(settings, "home_path", None) or getattr(
        settings, "home", None)
    _out = compat_query(
        "report",
        root=str(_home) if isinstance(_home, (str, Path))
        and str(_home).strip() else None)
    report = _out["report"] if _out.get("ok") else feature_report()
    # Native accelerator status: built/missing/stale-arch per kernel.  The
    # import lives here (cli may import L2 native) rather than in compat
    # (L0) — see test_layering.  Never let a broken native package break
    # doctor: fall back to an honest "unknown".
    try:
        from ... import native as _native
        report["native"] = native_section(_native.info())
    except Exception:  # noqa: BLE001 - doctor must always report
        report["native"] = {"overall": "unknown", "kernels": {},
                            "compiler": None, "fallback": "pure-python"}
    # Executor worker count, surfaced so a "why is this slow?" question has
    # a measured answer. Pure helper: no pool is constructed. Effective is
    # 0 when pools are off (termux profile) regardless of the formula.
    from ...agents.runtime import default_process_workers
    from ...storage.db import Database

    db = Database(settings.db_path)
    # Doctor is READ-ONLY by default: it reports migration status and
    # never silently migrates (a diagnostic that mutates the thing it
    # diagnoses hid pending migrations and could break a boot).
    # --migrate opts in explicitly and is labelled in the report.
    _migrated: list = []
    if getattr(args, "migrate", False):
        _summary = db.migrate()
        _migrated = list(getattr(_summary, "applied", []) or [])
    from ...storage.health import _migration_status

    _mig = _migration_status(db)
    # The profile doctor reports is the DETECTED environment kind
    # (core.profile — the single source of truth), not the config
    # pin: on a small cloud box detection says "vps" while the
    # config default says "workstation", and the config value was
    # what doctor used to print. The pin is kept alongside as
    # profile_configured so the two can never be confused again.
    try:
        from ...core.profile import detect_profile

        _detected_kind = detect_profile().kind
    except Exception:  # noqa: BLE001 - doctor must always report
        _detected_kind = settings.profile
    health = {
        "version": __version__,
        "profile": _detected_kind,
        "profile_configured": settings.profile,
        "database": {
            "path": str(settings.db_path),
            "schema_version": _mig["current_version"],
            "latest_schema_version": _mig["latest_version"],
            "pending_migrations": _mig["pending_count"],
            "migration_problems": _mig["problems"],
            "migrated_by_doctor": _migrated,
            "tables": len(db.tables()),
            "integrity": db.integrity_check(),
        },
        "cpu_count": __import__("os").cpu_count(),
        "executor": {
            "effective_processes": (
                default_process_workers(settings.concurrency.processes or None)
                if settings.concurrency.use_processes
                else 0
            ),
            "use_processes": settings.concurrency.use_processes,
            "env_override": os.environ.get("NM_PROCESS_WORKERS") or None,
        },
    }
    db.close()
    # Tool modules that failed to register + config-key status are
    # computed BEFORE the report branches: JSON consumers need them too,
    # and the exit code is a contract — the EC2 deploy script treats a
    # nonzero `nm doctor` as VERIFY FAILED. Hard failures: a database
    # that fails its integrity check, tool modules that did not
    # register, set-but-ignored config keys (§8.1: ignored must be
    # zero — a set-but-ignored NM_* key is a bug), and a config-key
    # check that itself failed (AA-69: an unrun check is not a pass —
    # it must surface as a failure, never vanish from the report).
    _failed: list = []
    try:
        from ...tools.registry import ToolRegistry
        _probe = ToolRegistry().register_builtins()
        _failed = _probe.failed_modules()
    except Exception as exc:  # noqa: BLE001 — doctor must always report
        _failed = [{"module": "tool registry probe",
                    "error": f"{type(exc).__name__}: {exc}"}]
    _status = None
    _status_error = ""
    try:
        from ...core.config import config_env_status
        _status = config_env_status()
    except Exception as exc:  # noqa: BLE001 — doctor must always report
        _status_error = f"{type(exc).__name__}: {exc}"
    _hard_fail = (
        health["database"]["integrity"] != "ok"
        or bool(_failed)
        or bool(_status and _status["ignored"])
        or bool(_status_error)
    )
    # Live verification (AA-03): the LiveVerifier's checks (HF token,
    # yt-dlp/ffmpeg, provider keys, Telegram/WhatsApp bridges, network)
    # are environment observations, so they run ONLY under --live —
    # the default doctor path (and its exit-code contract with the
    # deploy script) must not start failing because a machine is
    # offline. Under --live the operator asked for the live truth, so
    # live failures join the exit code.
    _live = None
    _live_error = ""
    if getattr(args, "live", False):
        try:
            import asyncio

            from ...core.verify import LiveVerifier

            _live = asyncio.run(LiveVerifier(settings).verify_all())
        except Exception as exc:  # noqa: BLE001 — doctor must always report
            _live_error = f"{type(exc).__name__}: {exc}"
    if _live is not None and not _live.all_passed:
        _hard_fail = True
    if _live_error:
        _hard_fail = True
    # Pairing surface rungs (§15 + the polyglot order): which
    # pairing surfaces this device carries — the PHP web rung is
    # probed (a PHP runtime resolves + the page file is present),
    # never assumed.  Guarded like the native section above:
    # doctor must always report.
    try:
        from ...social.pairing_web import pairing_surface_rungs
        _pairing_rungs: Any = pairing_surface_rungs(
            workspace=settings.workspace_dir)
    except Exception:  # noqa: BLE001 - doctor must always report
        _pairing_rungs = []
    # Disk state (2026-11-08 disk discipline): free space on the
    # install volume vs. what one update needs, plus the snapshot
    # store's footprint. Observational only — a low disk prints a
    # warning here but is NEVER part of the exit-code contract
    # above (the deploy script treats nonzero as VERIFY FAILED;
    # disk pressure is the operator's cue, not a code defect).
    _disk = None
    _disk_error = ""
    try:
        from ...core import disk_resilience as _resilience
        from ...core import diskspace as _diskspace
        _disk = _diskspace.disk_report(
            settings.home_path, settings.db_path,
            getattr(settings, "blob_dir", None))
        # Wave 62: the whole-update need (snapshot + incoming pack
        # + checkout churn + headroom), the quota profile, and any
        # partial-pull damage — the RDP tmp_pack failure class,
        # visible in doctor before it bites.
        _repo = _resilience.resolve_repo_dir()
        _est = _resilience.update_need_estimate(
            snapshot_bytes=int(_disk["snapshot_bytes"]),
            repo_dir=_repo)
        _disk["update_need"] = _est
        _disk["quota"] = _resilience.quota_for(
            str(getattr(settings, "profile", "") or ""),
            total_bytes=_resilience._volume_total(
                settings.home_path)).to_dict()
        _disk["shortfall_bytes"] = max(
            0, int(_est["need_bytes"]) - int(_disk["free_bytes"]))
        if _repo is not None:
            _diag = _resilience.diagnose_partial_update(_repo)
            _disk["tree_damage"] = _diag["damage"]
            _disk["tmp_pack_leftovers"] = len(_diag["tmp_pack"])
    except Exception as exc:  # noqa: BLE001 - doctor must always report
        _disk_error = f"{type(exc).__name__}: {exc}"
    payload = {**health, **report,
               "pairing_rungs": _pairing_rungs,
               "tool_modules": {"failed": _failed},
               "config_keys": _status if _status is not None
               else {"error": _status_error}}
    payload["disk"] = _disk if _disk is not None else {"error": _disk_error}
    # Keyed model providers: which auto-join the live chain, which
    # are explicitly chained, which have no key (and which env var
    # would fix it).  Observational — a missing optional key is
    # never a doctor failure.
    try:
        _model_rows = _model_provider_rows(settings)
    except Exception as exc:  # noqa: BLE001 - doctor must always report
        _model_rows = [{"error": f"{type(exc).__name__}: {exc}"}]
    payload["model_providers"] = _model_rows
    # RE organ engine availability: the capability matrix is
    # probe-executed for the built-in inspectors — a parser that
    # cannot parse its own probe reports unavailable, never assumed.
    # Observational only, never part of the exit code: Pass-2 rungs
    # not yet built are roadmap, not defects.
    _re_section = None
    _re_error = ""
    try:
        from ...agents.reverse import capability_matrix
        _re_section = capability_matrix()
    except Exception as exc:  # noqa: BLE001 — doctor must always report
        _re_error = f"{type(exc).__name__}: {exc}"
    payload["re_engines"] = (_re_section if _re_section is not None
                             else {"error": _re_error})
    if getattr(args, "live", False):
        payload["live"] = (_live.to_dict() if _live is not None
                           else {"error": _live_error})
    if args.json:
        print(json.dumps(payload, indent=2, default=str))
        return 1 if _hard_fail else 0
    print(f"NoMorals Core {__version__}  profile={health['profile']}"
          + (f" (config pinned: {health['profile_configured']})"
             if health["profile_configured"] != health["profile"] else ""))
    print(f"database: {health['database']['path']}")
    print(f"  schema v{health['database']['schema_version']} "
          f"(latest v{health['database']['latest_schema_version']}, "
          f"{health['database']['pending_migrations']} pending"
          + (f", migrated by doctor: {_migrated}" if _migrated else
             ", read-only — nm doctor --migrate applies")
          + f"), {health['database']['tables']} tables, "
          f"integrity {health['database']['integrity']}")
    print(f"executor: {health['executor']['effective_processes']} process workers, "
          f"pools {'on' if health['executor']['use_processes'] else 'off'}"
          + (f" (NM_PROCESS_WORKERS={health['executor']['env_override']})"
             if health['executor']['env_override'] else ""))
    if _disk is not None:
        from ...core.diskspace import human_bytes as _hb
        _disk_state = ("LOW — free space before updating"
                       if _disk["low"] else "ok")
        _area = _diskspace.largest_area_note(_disk)
        print(f"disk: {_hb(_disk['free_bytes'])} free · an update needs "
              f"~{_hb(_disk['need_bytes'])} · snapshots "
              f"{_disk['store_count']} using "
              f"{_hb(_disk['store_bytes'])}"
              f"{f' · {_area}' if _area else ''} · {_disk_state}")
        _est = _disk.get("update_need") or {}
        if _est:
            print(f"  whole-update need ~{_hb(int(_est['need_bytes']))} "
                  f"(snapshot {_hb(int(_est['snapshot_bytes']))} + pack "
                  f"{_hb(int(_est['pack_bytes']))} + checkout "
                  f"{_hb(int(_est['checkout_bytes']))} + headroom "
                  f"{_hb(int(_est['headroom_bytes']))}) · quota "
                  f"{(_disk.get('quota') or {}).get('profile', '?')}"
                  + (f" · SHORT by {_hb(int(_disk['shortfall_bytes']))} "
                     "— /storage disk cleanup, or the sparse route "
                     "(/storage disk sparse)"
                     if _disk.get("shortfall_bytes") else "")
                  + (f" · tree damage: {_disk['tree_damage']} "
                     f"({_disk.get('tmp_pack_leftovers', 0)} tmp_pack "
                     "leftover(s)) — /storage disk recover"
                     if _disk.get("tree_damage") not in (None, "none")
                     else ""))
    else:
        print(f"disk: check failed — {_disk_error}")
    print()
    print(report_as_text(report))
    # Surface tool modules that failed to register — a broken tool must
    # never vanish invisibly.
    if _failed:
        print(f"\n{len(_failed)} tool module(s) failed to register:")
        for entry in _failed:
            print(f"  ✗ {entry['module']}: {entry['error']}")
    # Config-key status (infra spec §8.1): set / unset / direct / ignored.
    if _status is not None:
        _ignored = _status["ignored"]
        print("\nconfig keys:")
        print(f"  set (via Settings): {len(_status['set_mapped'])}   "
              f"set (direct-read): {len(_status['set_direct'])}   "
              f"unset (defaults): {len(_status['unset_mapped'])}")
        if _ignored:
            print(f"  ✗ IGNORED (set but mapping to nothing — bug): "
                  f"{', '.join(_ignored)}")
        else:
            print("  ✓ ignored: 0 — every set NM_* key maps to real behavior")
    if _status is None:
        print("\nconfig keys:")
        print(f"  ✗ check failed — {_status_error} "
              "(counted as a hard failure: an unrun check is not a pass)")
    print("\nmodel providers (keyed):")
    for _row in _model_rows:
        if "error" in _row:
            print(f"  ✗ catalog failed — {_row['error']}")
            continue
        _mark = "✓" if _row["available"] else "✗"
        _classes = ",".join(_row["classes"]) or "-"
        print(f"  {_mark} {_row['provider']}: {_row['state']}"
              f" · {_row['default_model'] or '-'} · {_classes}"
              + (f" · key via {_row['source']}" if _row["source"]
                 else f" · {_row['unavailable_reason']}"))
    print("\npairing page rungs:")
    if _pairing_rungs:
        for _rung in _pairing_rungs:
            _mark = "✓" if _rung.get("available") else "✗"
            print(f"  {_mark} {_rung.get('name')} "
                  f"({_rung.get('language')}): {_rung.get('detail')}")
    else:
        print("  ✗ rung probe failed — no rung state to report")
    print("\nreverse engineering engines:")
    if _re_section is not None:
        for row in _re_section:
            mark = "✓" if row["available"] else "✗"
            print(f"  {mark} {row['engine']}: {row['note']}")
    else:
        print(f"  ✗ capability matrix failed — {_re_error}")
    if getattr(args, "live", False):
        print("\nlive verification:")
        if _live is not None:
            for check in _live.checks:
                mark = "✓" if check.passed else "✗"
                print(f"  {mark} {check.name}: {check.message}")
            print(f"  {_live.passed_count}/{len(_live.checks)} passed")
        else:
            print(f"  ✗ verifier failed to run — {_live_error} "
                  "(counted as a hard failure under --live)")
    return 1 if _hard_fail else 0


def _env_update_home(context: Any, pairs: dict[str, str]) -> "Path":
    """Set KEY=VALUE lines in the ``.env`` the next boot actually reads
    (replace-or-append, one line per key; every other line — comments,
    commented-out keys, unrelated settings — is preserved).

    Boot reads the FIRST existing candidate from
    ``core.config._env_file_candidates`` (home ``.env`` first; the
    cwd ``.env`` only under the NM_LOAD_CWD_ENV opt-in), so the
    write must land in that same file or it is silently shadowed
    while the caller reports success. Falls back to the home
    ``.env`` when no candidate exists yet. The context's own
    ``settings.home`` is the home truth here (wave 16): an ambient
    ``NM_HOME`` naming a different instance must not steal this
    context's boot contract. The durable contract the next process
    reads on boot."""
    import os
    from pathlib import Path

    from ...core.config import _env_file_candidates

    home = Path(os.path.expanduser(
        getattr(getattr(context, "settings", None), "home", None)
        or os.environ.get("NM_HOME") or "~/.nomorals"))
    environ = dict(os.environ)
    environ["NM_HOME"] = str(home)
    env_path = None
    for candidate in _env_file_candidates(environ, str(home)):
        if candidate.is_file():
            env_path = candidate
            break
    if env_path is None:
        env_path = home / ".env"
    env_path.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    if env_path.is_file():
        lines = env_path.read_text(encoding="utf-8").splitlines()
    remaining = dict(pairs)
    for i, line in enumerate(lines):
        key = line.split("=", 1)[0].strip()
        if key in remaining:
            lines[i] = f"{key}={remaining.pop(key)}"
    for key, value in remaining.items():
        lines.append(f"{key}={value}")
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return env_path


def _cmd_models(args: argparse.Namespace, context: Any) -> int:
    from ...llm.registry import ModelRegistry, search_catalog

    registry = ModelRegistry(context.db)
    if getattr(args, "promote_local", ""):
        path = str(args.promote_local).strip()
        lora = str(getattr(args, "lora", "") or "").strip()
        draft = str(getattr(args, "draft", "") or "").strip()
        # A draft that does not exist writes a boot contract the next boot
        # cannot serve — refuse it the way the base file is refused.
        if draft:
            from ...llm.local_server import gguf_check

            draft_path = Path(draft).expanduser()
            if not draft_path.is_file():
                _emit(args, {"ok": False, "local_model": path,
                             "error": "no such draft GGUF file"},
                      f"cannot promote {path} with draft {draft}: no GGUF file "
                      "there — download or copy the draft model first, then "
                      "re-run. Nothing was written.")
                return 1
            magic_ok, magic_detail = gguf_check(draft_path)
            if not magic_ok:
                _emit(args, {"ok": False, "local_model": path,
                             "error": f"draft is not a valid GGUF: {magic_detail}"},
                      f"cannot promote {path} with draft {draft}: {magic_detail} "
                      "— pick a valid draft GGUF. Nothing was written.")
                return 1
        # Promoting a path that does not exist writes a boot contract
        # the next boot cannot serve (llama_cpp primary, no server,
        # model-less chats) while reporting success — refuse it the
        # way the setup wizard's GGUF branch refuses a missing file.
        if not Path(path).expanduser().is_file():
            _emit(args, {"ok": False, "local_model": path,
                         "error": "no such GGUF file"},
                  f"cannot promote {path}: no GGUF file there — "
                  "download or copy the model first, then re-run. "
                  "Nothing was written.")
            return 1
        update = {
            "NM_LLM_PROVIDER": "llama_cpp",
            "NM_LLM_LOCAL_MODEL": path,
            "NM_LLM_LOCAL_AUTO_START": "1",
        }
        if lora:
            update["NM_LLM_LOCAL_LORA"] = lora
        if draft:
            update["NM_LLM_LOCAL_DRAFT_MODEL"] = draft
        written = _env_update_home(context, update)
        try:
            context.settings.llm.provider = "llama_cpp"
            context.settings.llm.local_model = path
            if lora:
                context.settings.llm.local_lora = lora
            if draft:
                context.settings.llm.local_draft_model = draft
        except Exception:  # noqa: BLE001 — the file is the durable truth
            pass
        payload = {"ok": True, "local_model": path, "lora": lora,
                   "draft": draft, "provider": "llama_cpp"}
        lora_line = f"  lora on top: {lora}\n" if lora else ""
        draft_line = f"  draft model: {draft}\n" if draft else ""
        _emit(args, payload,
              f"local model promoted: {path}\n" + lora_line + draft_line +
              f"  provider -> llama_cpp, auto-start on — written to "
              f"{written}; the next boot runs entirely on it")
        return 0
    if args.activate:
        record = registry.activate(args.activate)
        _emit(args, {"activated": record.name}, f"activated {record.name}")
        return 0
    if args.catalog or args.search or args.kind:
        entries = search_catalog(
            args.search,
            kind=args.kind,
            max_params=args.max_params or None,
        )
        payload = [
            {
                "repo_id": e.repo_id, "family": e.family, "kind": e.kind,
                "params": e.params, "context": e.context_length,
                "size_gb": e.size_hint_gb, "license": e.license, "notes": e.notes,
            }
            for e in entries
        ]
        if args.json:
            print(json.dumps(payload, indent=2))
            return 0
        for entry in entries:
            print(f"{entry.repo_id}")
            print(f"    {entry.kind:<9} {entry.params/1e9:>5.1f}B  ctx {entry.context_length:>6}  "
                  f"~{entry.size_hint_gb}GB  {entry.license}")
            print(f"    {entry.notes}")
        return 0
    stats = registry.stats()
    rows = registry.list(limit=50)
    if args.json:
        print(json.dumps({"stats": stats, "models": [r.__dict__ for r in rows]}, indent=2, default=str))
        return 0
    print(f"active: {stats['active'] or '(none)'}   registered: {stats['total']}   "
          f"finetunes: {stats['finetunes']}")
    for record in rows:
        mark = "*" if record.active else " "
        print(f" {mark} {record.name:<52} {record.kind:<10} {record.source}")
    return 0


def _cmd_models_doctor(args: argparse.Namespace, context: Any) -> int:
    """Ping every provider on the router with a real round-trip.

    'Configured' is not 'working': each chat-capable provider gets a tiny
    live chat, vision floors get their health check. rc 0 only when a real
    model answers — a chain of dead providers or a misconfigured provider
    name exits 1 with the actionable line.
    """
    from ...llm.base import Message, SamplingParams

    router = getattr(context, "router", None)
    if router is None:
        print("doctor: no model router — the context did not build", file=sys.stderr)
        return 1
    names = list(router.providers())
    rows: list[dict[str, Any]] = []
    chat_ok = False
    for name in names:
        provider = router.get(name)
        if provider is None:
            continue
        entry: dict[str, Any] = {"provider": name, "health": False,
                                 "chat": None, "error": ""}
        try:
            entry["health"] = bool(provider.health())
        except Exception as exc:  # noqa: BLE001 — a failing check is the answer
            entry["error"] = f"health: {type(exc).__name__}: {exc}"[:160]
        if "chat" in provider.capabilities:
            try:
                resp = provider.chat([Message.user("ping")],
                                     SamplingParams(max_tokens=8))
                entry["chat"] = bool(resp.ok)
                if not resp.ok:
                    entry["error"] = (resp.error or "chat failed")[:160]
            except Exception as exc:  # noqa: BLE001
                entry["chat"] = False
                entry["error"] = f"{type(exc).__name__}: {exc}"[:160]
            chat_ok = chat_ok or bool(entry["chat"])
        rows.append(entry)

    lines = ["models doctor:"]
    for e in rows:
        if e["chat"]:
            state = "chat ok"
        elif e["chat"] is None:
            state = "ready (no chat: capability-only)" if e["health"] \
                else f"unavailable — {e['error'] or 'health check failed'}"
        else:
            state = f"FAIL — {e['error'] or 'chat failed'}"
        lines.append(f"  {e['provider']}: {state}")

    llm_cfg = getattr(getattr(context, "settings", None), "llm", None)
    wanted = str(getattr(llm_cfg, "provider", "") or "")
    configured_ok = wanted in names
    if wanted and not configured_ok:
        lines.append(f"  configured provider {wanted!r} did not register — "
                     "check NM_LLM_PROVIDER (or run nm setup)")
    if not chat_ok:
        lines.append("  no provider answered a chat: NM_LLM_ALLOW_MOCK_FALLBACK=1 "
                     "boots a scripted mock for offline demos")
    rc = 0 if (chat_ok and configured_ok) else 1
    _emit(args, {"providers": rows, "ok": rc == 0,
                 "configured": wanted}, "\n".join(lines))
    return rc


class _SetupAborted(Exception):
    """The wizard's stdin closed (EOF / Ctrl-C) before a choice was made."""


def _cmd_setup(args: argparse.Namespace, context: Any) -> int:
    """Guided model setup wizard."""
    try:
        return _cmd_setup_interactive(args, context)
    except _SetupAborted:
        # Aborts can only arise before the write step (the test prompt
        # handles its own EOF), so nothing has been written yet.
        print("\nSetup aborted — no configuration was written.")
        return 1


def _cmd_setup_interactive(args: argparse.Namespace, context: Any) -> int:
    from pathlib import Path

    def _ask(prompt: str = "") -> str:
        """input() that turns EOF / Ctrl-C into a clean abort.

        A wizard whose stdin closes mid-flow (piped input, Ctrl-D)
        must stop with a sentence, not an EOFError traceback — and
        must never fall through to writing a configuration the user
        did not finish choosing.
        """
        try:
            return input(prompt)
        except (EOFError, KeyboardInterrupt):
            raise _SetupAborted from None

    print("🧙 NoMorals AI - Guided Model Setup\n")
    print("This wizard will help you configure an LLM provider.\n")
    
    # Show current status
    active = context.router.active_model
    if active and active != "mock":
        print(f"Current active model: {active}")
        choice = _ask("Reconfigure? [y/N] ").strip().lower()
        if choice != "y":
            print("Keeping current configuration.")
            return 0
    else:
        print("No model configured (using mock provider).\n")
    
    # Provider selection
    print("Choose a provider:")
    print("  1. OpenRouter (free tier available, many models)")
    print("  2. Hugging Face (requires token, serverless inference)")
    print("  3. Local GGUF model (offline, requires download)")
    print("  4. OpenAI (requires paid API key)")
    print("  5. Groq (fast, free tier)")
    print("  6. Venice (private inference)")
    print("  7. Anthropic / DeepSeek / Gemini (API key)")
    print("  8. Skip (keep mock provider)\n")

    def _ask_secret(prompt: str) -> str:
        """Masked key input on a real terminal; plain read when piped
        (tests/automation feed stdin)."""
        import sys as _sys
        if _sys.stdin.isatty():
            import getpass
            try:
                return getpass.getpass(prompt).strip()
            except (EOFError, KeyboardInterrupt):
                raise _SetupAborted from None
        return _ask(prompt).strip()

    choice = _ask("Select [1-8]: ").strip()

    if choice == "8" or not choice:
        print("Skipping setup. You can run `nm setup` again later.")
        return 0
    if choice not in ("1", "2", "3", "4", "5", "6", "7"):
        # Falling through with an empty env_vars used to print
        # "✅ Configuration written" over a write of nothing.
        print(f"❌ Unknown selection {choice!r} — enter 1-8. "
              "Nothing was written.")
        return 1

    # Pairs are written via _env_update_home at the end: the file the
    # next boot actually reads (cwd .env wins over the home .env), with
    # every unrelated line of the operator's file preserved.
    env_vars: dict[str, str] = {}

    if choice == "1":
        # OpenRouter setup
        print("\n📡 OpenRouter Setup")
        print("Get your API key at: https://openrouter.ai/keys\n")
        api_key = _ask_secret("Enter your OpenRouter API key: ")

        if not api_key:
            print("❌ No API key entered — nothing was written. "
                  "Re-run `nm setup` when you have the key.")
            return 1
        if not api_key.startswith("sk-or-"):
            print("⚠️  Warning: OpenRouter keys should start with 'sk-or-'")
        
        env_vars["NM_LLM_PROVIDER"] = "openrouter"
        # build_router's openrouter branch reads the openrouter_*
        # settings and SKIPS the provider entirely when the key is
        # empty — writing NM_OPENAI_API_KEY here (the old behavior)
        # left the install on the mock while reporting success.
        env_vars["NM_OPENROUTER_API_KEY"] = api_key
        
        # Model selection
        print("\nRecommended free models:")
        print("  1. nvidia/nemotron-3-ultra-550b-a55b:free (1M context)")
        print("  2. openai/gpt-oss-120b:free (general + tool use)")
        print("  3. google/gemma-4-31b-it:free (vision)")
        print("  4. Enter custom model ID\n")
        
        model_choice = _ask("Select [1-4]: ").strip()
        model_map = {
            "1": "nvidia/nemotron-3-ultra-550b-a55b:free",
            "2": "openai/gpt-oss-120b:free",
            "3": "google/gemma-4-31b-it:free",
        }

        if model_choice in model_map:
            model_id = model_map[model_choice]
        else:
            model_id = _ask("Enter model ID: ").strip()

        env_vars["NM_OPENROUTER_MODEL"] = model_id

    elif choice == "2":
        # Hugging Face setup
        print("\n🤗 Hugging Face Setup")
        print("Get your token at: https://huggingface.co/settings/tokens\n")
        token = _ask("Enter your HF token: ").strip()

        if not token:
            print("❌ No token entered — nothing was written. "
                  "Re-run `nm setup` when you have the token.")
            return 1

        env_vars["HF_TOKEN"] = token
        env_vars["NM_LLM_PROVIDER"] = "hf_serverless"
        
        print("\nRecommended models:")
        print("  1. Sao10K/L3-8B-Stheno-v3.2")
        print("  2. Qwen/Qwen3-8B")
        print("  3. Enter custom model ID\n")
        
        model_choice = _ask("Select [1-3]: ").strip()
        model_map = {
            "1": "Sao10K/L3-8B-Stheno-v3.2",
            "2": "Qwen/Qwen3-8B",
        }

        if model_choice in model_map:
            model_id = model_map[model_choice]
        else:
            model_id = _ask("Enter model ID: ").strip()
        
        env_vars["NM_HF_MODEL"] = model_id
        
    elif choice == "3":
        # Local GGUF setup
        print("\n💻 Local GGUF Model Setup")
        print("You'll need to download a GGUF model file.\n")
        print("Recommended models:")
        print("  1. Phi-3.5-mini-instruct (3.8B, ~2.3GB Q4_K_M)")
        print("  2. Llama-3.2-3B-Instruct (3B, ~2GB Q4_K_M)")
        print("  3. Enter path to existing GGUF file\n")
        
        model_choice = _ask("Select [1-3]: ").strip()

        if model_choice == "3":
            model_path = _ask("Enter path to GGUF file: ").strip()
        else:
            print("\nTo download a model:")
            print("  1. Go to https://huggingface.co/models?search=gguf")
            print("  2. Download a Q4_K_M quantized model")
            print("  3. Place it in ~/.nomorals/models/")
            model_path = _ask("\nEnter path to downloaded GGUF file: ").strip()
        
        if not Path(model_path).exists():
            print(f"⚠️  File not found: {model_path}")
            return 1
        
        env_vars["NM_LLM_PROVIDER"] = "llama_cpp"
        # The router promotes a local model from llm.local_model
        # (NM_LLM_LOCAL_MODEL) and auto-starts the server when
        # NM_LLM_LOCAL_AUTO_START=1 — the same keys `nm models
        # --promote-local` writes. NM_LLAMA_CPP_MODEL is read nowhere.
        env_vars["NM_LLM_LOCAL_MODEL"] = model_path
        env_vars["NM_LLM_LOCAL_AUTO_START"] = "1"
        
    elif choice == "4":
        # OpenAI setup
        print("\n🤖 OpenAI Setup")
        print("Get your API key at: https://platform.openai.com/api-keys\n")
        api_key = _ask_secret("Enter your OpenAI API key: ")

        if not api_key:
            print("❌ No API key entered — nothing was written. "
                  "Re-run `nm setup` when you have the key.")
            return 1
        if not api_key.startswith("sk-"):
            print("⚠️  Warning: OpenAI keys should start with 'sk-'")

        env_vars["NM_LLM_PROVIDER"] = "openai"
        # The router passes llm.openai_api_key (NM_OPENAI_API_KEY) to
        # the provider; a bare OPENAI_API_KEY is never read, so the old
        # write left the provider keyless.
        env_vars["NM_OPENAI_API_KEY"] = api_key
        env_vars["NM_OPENAI_MODEL"] = "gpt-4o-mini"
        # llm.openai_base_url DEFAULTS to the local Ollama shim
        # (http://localhost:11434/v1) — without this line the booted
        # "openai" provider sends the owner's OpenAI key to localhost
        # with an OpenAI model name, and every chat fails there.
        env_vars["NM_OPENAI_BASE_URL"] = "https://api.openai.com/v1"

    elif choice in ("5", "6", "7"):
        if choice == "5":
            name, env_key, url = "groq", "NM_GROQ_API_KEY", "https://console.groq.com/keys"
        elif choice == "6":
            name, env_key, url = "venice", "NM_VENICE_API_KEY", "https://venice.ai/settings/api"
        else:
            sub = _ask("Provider [anthropic/deepseek/gemini]: ").strip().lower()
            table = {
                "anthropic": ("NM_ANTHROPIC_API_KEY",
                              "https://console.anthropic.com/settings/keys"),
                "deepseek": ("NM_DEEPSEEK_API_KEY",
                             "https://platform.deepseek.com/api_keys"),
                "gemini": ("NM_GEMINI_API_KEY",
                           "https://aistudio.google.com/apikey"),
            }
            if sub not in table:
                print(f"❌ Unknown provider {sub!r} — nothing was written.")
                return 1
            name = sub
            env_key, url = table[sub]
        print(f"\n📡 {name} Setup\nGet your API key at: {url}\n")
        api_key = _ask_secret(f"Enter your {name} API key: ")
        if not api_key:
            print("❌ No API key entered — nothing was written.")
            return 1
        env_vars["NM_LLM_PROVIDER"] = name
        env_vars[env_key] = api_key

    # Write to the .env the next boot reads, preserving the rest of
    # the operator's file (comments, commented-out keys, other settings).
    written = _env_update_home(context, env_vars)

    print(f"\n✅ Configuration written to {written}")
    print("\nTo activate, restart NoMorals AI — the bot reads its .env "
          "only at startup, so the change applies on the next launch.")
    
    # Offer to test
    print("\nTest the configuration now? [Y/n]")
    try:
        test_choice = input().strip().lower()
    except (EOFError, KeyboardInterrupt):
        # The configuration IS written at this point; a closed stdin
        # just means "don't test", never an abort and never a crash.
        test_choice = "n"
        print("(no input available — skipping the test)")
    
    if test_choice != "n":
        print("\n🧪 Testing configuration...")
        try:
            # Reload settings
            from ...core.config import load_settings
            context.settings = load_settings()

            # Reinitialize the router the same way the boot path does —
            # LLMRouter() takes keyword-only tuning args, not settings; the
            # provider chain is assembled by build_router().
            from ...agents.context import build_router
            context.router = build_router(
                context.settings, context.bus, db=getattr(context, "db", None)
            )
            
            # Test with a simple prompt
            from ...llm.base import Message, SamplingParams
            response = brain_for(context).chat(
                [Message.user("Say 'Hello, I'm working!' in one sentence.")],
                SamplingParams(max_tokens=50),
            task_kind="chat")
            
            active = str(getattr(context.router, "active_model", "")
                         or "")
            if response.ok and response.text and active \
                    and active != "mock":
                print(f"\n✅ Model responded: {response.text}")
                print(f"Active model: {active}")
            elif response.ok and response.text:
                # A mock fallback answers happily — reporting that as
                # success would bless a configuration that never
                # registered the chosen provider.
                print("\n❌ The configured provider did not come up — "
                      "the router fell back to the scripted mock, so "
                      "this response is not from your provider.")
                print("Check the API key and model ID you just entered.")
            else:
                print(f"\n❌ Model failed: {response.error}")
                print("Check your API key and model configuration.")
        except Exception as e:
            print(f"\n❌ Test failed: {e}")
            print("Check your configuration and try again.")
    
    return 0
