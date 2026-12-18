#!/usr/bin/env python3
"""Long-running chat bot entrypoint.

Wires the partner runtime to whichever chat adapters are enabled in settings
and blocks forever. The intended shape on a small always-on host (Serv00,
a cheap VPS) is:

    NM_LLM_PROVIDER=hf_serverless          # brain = HF Inference API, no local model
    NM_HF_MODEL=<your HF repo>             # e.g. <user>/codebeast-3.8b
    # Optional brain fallbacks (auto-used when HF errors or credits run out):
    # NM_LLM_FALLBACK_CHAIN=groq,openrouter
    # NM_GROQ_API_KEY=...  NM_GROQ_MODEL=openai/gpt-oss-120b
    # NM_OPENROUTER_API_KEY=...  NM_OPENROUTER_MODEL=qwen/qwen3-8b:free
    HF_TOKEN=...                           # huggingface.co/settings/tokens
    NM_PARTNER_PLATFORMS=telegram-bot   # or: telegram,telegram-bot for +userbot
    NM_CHAT_TELEGRAM_BOT_ENABLED=true
    NM_CHAT_TELEGRAM_BOT_TOKEN=...         # from @BotFather
    NM_CHAT_TELEGRAM_BOT_CHATS=...         # owner chat id(s)

    # Optional userbot (your personal account via Telethon — needs
    # `pip install telethon` and a one-time interactive login):
    # NM_CHAT_TELEGRAM_ENABLED=true
    # NM_CHAT_TELEGRAM_API_ID=...          # from my.telegram.org
    # NM_CHAT_TELEGRAM_API_HASH=...
    # NM_CHAT_TELEGRAM_SESSION=~/.devon-telegram.session

    # Optional WhatsApp (your own account via the Node bridge — needs
    # `cd bridge && npm install` and a one-time QR scan):
    # NM_CHAT_WHATSAPP_ENABLED=true        # also add whatsapp to NM_PARTNER_PLATFORMS
    # and start the bridge: bash scripts/serv00/start_whatsapp.sh

The Telegram *bot* adapter long-polls ``getUpdates`` — no webhook, no inbound
ports, no public IP needed — so it works behind any NAT/shared host.

Configuration is 100% environment variables; never put tokens in this file.
See ``docs/SERV00_DEPLOY.md`` for the full Serv00 walkthrough.
"""

from __future__ import annotations

import collections
import logging
import os
import signal
import sys
import threading
import time


def _ensure_ssl_cert_file() -> None:
    """Point every HTTPS client in this process at certifi's CA bundle.

    Runs at import time, before any provider / adapter module is imported,
    so libraries that resolve their CA store from the environment
    (httpx, requests, urllib's default context) all see the same bundle.
    An explicitly set SSL_CERT_FILE is never overridden. When certifi is
    unavailable, nothing is changed and clients fall back to the platform
    store. Verification is never disabled here.
    """
    if os.environ.get("SSL_CERT_FILE"):
        return
    try:
        import certifi
    except ImportError:
        return
    try:
        cafile = certifi.where()
    except Exception:  # noqa: BLE001 - broken certifi: leave env alone
        return
    if cafile and os.path.isfile(cafile):
        os.environ["SSL_CERT_FILE"] = cafile


_ensure_ssl_cert_file()

# Make the repo importable without pip install: repo root is the parent of
# this script's directory (scripts/run_chat_bot.py -> <repo>/).
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class _MessageHistory:
    """Ring buffer of inbound timestamps for the dashboard sparkline.

    Thread-safe. Buckets into per-minute counts for the last 30 minutes.
    """

    def __init__(self, minutes: int = 30) -> None:
        self.minutes = minutes
        self._lock = threading.Lock()
        self._stamps: collections.deque[float] = collections.deque(maxlen=4096)

    def record(self) -> None:
        with self._lock:
            self._stamps.append(time.time())

    def per_minute(self) -> list[int]:
        now = time.time()
        buckets = [0] * self.minutes
        with self._lock:
            stamps = list(self._stamps)
        for ts in stamps:
            age_min = int((now - ts) // 60)
            if 0 <= age_min < self.minutes:
                buckets[self.minutes - 1 - age_min] += 1
        return buckets


def _build_snapshot_provider(runtime, context, boot_mono, history: _MessageHistory):
    """Assemble the live-status snapshot for the console dashboard."""
    from nomorals.console.failures import record_failure

    def _snapshot():
        snap: dict = {}
        snap["uptime_s"] = time.monotonic() - boot_mono
        # ── adapters ──
        adapters: dict = {}
        try:
            status = runtime.gateway.status()
            for name, info in status.items():
                if name.startswith("_"):
                    continue
                adapters[name] = {
                    "running": bool(info.get("running_in_session", True)),
                    "received": info.get("received", "—"),
                    "sent": info.get("sent", "—"),
                }
        except Exception:  # noqa: BLE001 - dashboard is best-effort
            pass
        snap["adapters"] = adapters
        # ── traffic ──
        try:
            with runtime._stats_lock:
                snap["traffic"] = dict(runtime.stats)
        except Exception:  # noqa: BLE001
            snap["traffic"] = getattr(runtime, "stats", {})
        # ── scheduler ──
        try:
            sched = getattr(runtime, "_scheduler", None)
            jobs = []
            running = False
            if sched is not None:
                running = bool(sched.running())
                for job in sched.list_jobs():
                    jobs.append(
                        {
                            "name": job.get("name") or job.get("id"),
                            "spec": job.get("spec") or job.get("schedule") or "",
                            "enabled": job.get("enabled", True),
                            "next_run": job.get("next_run"),
                        }
                    )
            snap["scheduler"] = {"running": running, "jobs": jobs}
        except Exception:  # noqa: BLE001
            snap["scheduler"] = {}
        # ── games ──
        try:
            row = context.db.query_one("SELECT COUNT(*) AS n FROM game_players")
            players = (row or {}).get("n", "—")
        except Exception:  # noqa: BLE001
            players = "—"
        snap["games"] = {"players": players}
        # ── activity sparkline ──
        try:
            snap["history"] = history.per_minute()
        except Exception as exc:  # noqa: BLE001
            record_failure("run_chat_bot.snapshot_history", exc)
            snap["history"] = []
        # ── brain (LLM router health) ──
        try:
            router = getattr(getattr(runtime, "_brain", None), "router", None) or getattr(
                runtime, "_router", None
            )
            if router is not None and hasattr(router, "stats_snapshot"):
                snap["llm"] = router.stats_snapshot()
            else:
                snap["llm"] = {}
        except Exception:  # noqa: BLE001
            snap["llm"] = {}
        # ── theme ──
        snap["theme"] = os.environ.get("NM_CONSOLE_THEME", "ocean")
        # ── extras ──
        extras: dict = {}
        try:
            extras["autonomy"] = "on" if getattr(runtime, "_autonomy", None) else "off"
        except Exception:  # noqa: BLE001
            pass
        try:
            extras["arena"] = "on" if getattr(runtime, "_arena", None) else "off"
        except Exception:  # noqa: BLE001
            pass
        snap["extras"] = extras
        return snap

    return _snapshot


def _print_banner(started, *, color=True):
    from nomorals.console.banner import render_banner
    from nomorals.console.themes import get_theme

    try:
        version = ""
        try:
            from nomorals import __version__  # type: ignore

            version = str(__version__)
        except Exception:  # noqa: BLE001 - version is cosmetic
            pass
        print(render_banner([str(s) for s in started], version=version, theme=get_theme(), color=color), flush=True)
    except Exception:  # noqa: BLE001 - banner must never break boot
        print("  DEVON · chat gateway live", flush=True)


def _install_console_mirror(runtime, history: _MessageHistory) -> None:
    """Rich inbound message cards on the local terminal + activity history.

    When a ``dashboard --watch`` session is active, messages are queued
    into the watch feed instead of printing — printing would flash over
    the live dashboard. Best-effort: any failure disables the mirror.
    """
    try:
        from nomorals.console.palette import supports_color
        from nomorals.console.widgets import (
            MessageEvent,
            WatchHub,
            format_message_card,
        )

        gateway = getattr(runtime, "gateway", None)
        if gateway is None:
            return
        color_ok = supports_color()

        def _event_from(message: object) -> MessageEvent:
            chat = getattr(message, "chat", None)
            return MessageEvent(
                platform=str(getattr(chat, "platform", "?") or "?"),
                sender=str(getattr(message, "sender", "?") or "?"),
                text=str(getattr(message, "text", "") or "")[:400],
                chat_title=str(getattr(chat, "title", "") or ""),
                timestamp=float(getattr(message, "ts", 0) or 0) or 0.0,
                incoming=bool(getattr(message, "incoming", True)),
            )

        def _mirror(message: object) -> None:
            history.record()
            try:
                event = _event_from(message)
            except Exception:  # noqa: BLE001 - mirror is cosmetic
                return
            # Watch mode owns the screen: queue, don't print.
            if WatchHub.is_active():
                WatchHub.feed().push(event)
                return
            if not color_ok:
                return
            try:
                card = format_message_card(
                    platform=event.platform,
                    sender=event.sender,
                    text=event.text,
                    chat_title=event.chat_title,
                    timestamp=event.timestamp or None,
                    incoming=event.incoming,
                    color=True,
                )
                print(f"\n{card}", flush=True)
            except Exception:  # noqa: BLE001 - mirror is cosmetic
                pass

        gateway.console_mirror = _mirror
    except Exception:  # noqa: BLE001 - mirror is optional
        pass


#: Main-thread shutdown wait cadence. ``threading.Event.wait()`` with NO
#: timeout blocks in ``WaitForSingleObject`` on Windows and the CPython
#: SIGINT handler never gets to run — Ctrl+C is deferred forever and the
#: bot can only be killed from a second window. Waking every 0.5s lets
#: the main thread run bytecode, process pending signals, and exit
#: promptly. (``time.sleep()`` is interruptible on Windows; an
#: indefinite ``Event.wait()`` is not.)
_SHUTDOWN_POLL_S = 0.5


def _install_signal_handlers(stop: threading.Event, log: logging.Logger) -> None:
    """Install SIGINT/SIGTERM (+SIGBREAK on Windows) shutdown handlers.

    Handlers do exactly one thing — set ``stop``. All real work (gateway
    stop, adapter close, context teardown) happens on the main thread
    in :func:`main`, never inside a signal handler. Installed BEFORE
    the runtime starts so Ctrl+C works from the first second.

    Safe to call from any thread: ``signal.signal`` raises ValueError
    off the main thread, which is swallowed (the bot then still stops
    via the wait loop + a second-window kill, same as before).
    """
    def _on_signal(signum: int, _frame: object) -> None:
        log.info("shutdown signal received (signal %s)", signum)
        stop.set()

    for _name in ("SIGTERM", "SIGINT", "SIGBREAK"):
        _sig = getattr(signal, _name, None)
        if _sig is None:
            continue  # SIGBREAK is Windows-only; SIGTERM missing on some platforms
        try:
            signal.signal(_sig, _on_signal)
        except (ValueError, OSError, RuntimeError) as exc:
            log.debug("shutdown handler for %s not installed: %s", _name, exc)


def _scheduler_health(sched: object) -> tuple[bool, str]:
    """Real scheduler probe (gap R1-14): the loop thread must be alive
    AND the tick clock fresh — a live thread that stopped ticking is
    dead. Same shape as the /health readiness probes: a tuple the
    monitor normalizes, never a raise."""
    running = getattr(sched, "running", None)
    if callable(running) and not running():
        return False, "scheduler thread is not running"
    last = getattr(sched, "_last_tick_at", None)
    if last is None:
        return True, "scheduler started, no tick yet"
    tick_s = float(getattr(sched, "tick_seconds", 20.0) or 20.0)
    age = time.time() - float(last)
    if age > 3.0 * tick_s:
        return False, f"scheduler tick is {age:.0f}s stale"
    return True, "scheduler ticking"


def _adapter_health(adapter: object) -> tuple[bool, str]:
    """Adapter liveness probe for the OSKernel (hang-fix 2026-12-13).

    Uses the adapter's own :meth:`liveness` (thread alive + fresh
    activity where the adapter has a signal) instead of the bare
    ``health()["running"]`` thread-alive flag — a wedged thread is
    alive, and the old probe called it healthy forever. Falls back
    to thread-alive when the adapter predates ``liveness()``.
    """
    liveness = getattr(adapter, "liveness", None)
    if callable(liveness):
        return liveness()
    health = getattr(adapter, "health", None)
    if callable(health):
        try:
            running = bool(health().get("running"))
        except Exception:  # noqa: BLE001 - a failed probe is a failed check
            return False, "health() probe failed"
        return running, "adapter running" if running else "adapter thread is not running"
    return True, "adapter has no health signal"


def _db_health(db: object) -> tuple[bool, str]:
    """The exact /ready probe: the database answers SELECT 1."""
    try:
        db.query("SELECT 1")  # type: ignore[attr-defined]
    except Exception as exc:  # noqa: BLE001 — a failed probe is a failed check
        return False, f"database unreachable: {exc}"
    return True, "database answers"


def _attach_os_kernel(runtime: object, context: object,
                      started: list, log: logging.Logger) -> object | None:
    """Construct the ONE OSKernel for this process and adopt the live
    services (gap R1-14, reversed: restore + wire, never delete).

    The kernel supervises — it never owns boot: the scheduler, the
    gateway adapters, the router and the database are adopted as the
    live instances they already are (``ServiceRegistry.adopt``), so
    the registry can never build a second copy of any of them. The
    unadopted built-in descriptors (browser/model/bridge/queue/
    browser_service) are unregistered, so a lookup raises instead of
    building a surprise service. Signals stay with this script's own
    handlers (``stop.set()``); the kernel is stopped from the finally
    block in ``main()`` and never arms signals itself.

    Returns the kernel, or None when the attach fails — logged loudly,
    and the bot still runs, unsupervised (the missing ``"kernel"``
    section in the beacon shows it).
    """
    from nomorals.os.kernel import OSKernel, register_live_kernel

    try:
        kernel = OSKernel()
        register_live_kernel(kernel)
        runtime._kernel = kernel  # noqa: SLF001 — beacon reads it duck-typed
        scheduler = getattr(runtime, "_scheduler", None)
        if scheduler is not None:
            kernel.services.adopt(
                "scheduler", scheduler, description="live job scheduler",
                health_check=lambda: _scheduler_health(scheduler),
                on_start=lambda s: s.start(), on_stop=lambda s: s.stop(),
                health_role="liveness", tags=("core",))
        gateway = getattr(runtime, "gateway", None)
        if gateway is not None:
            adapters = getattr(gateway, "adapters", {}) or {}
            for name in started:
                adapter = adapters.get(name)
                if adapter is None:
                    continue

                def _adapter_start(a: object, _name: str = name,
                                   _gw: object = gateway) -> None:
                    if a.health().get("running"):  # type: ignore[attr-defined]
                        return
                    result = _gw.start_one(_name, runtime.on_message)  # type: ignore[attr-defined]
                    if not result.get("ok"):
                        raise RuntimeError(
                            f"adapter {_name} restart refused: "
                            f"{result.get('error')}")

                def _adapter_stop(a: object, _name: str = name,
                                  _gw: object = gateway) -> None:
                    _gw.stop_one(_name)  # type: ignore[attr-defined]

                kernel.services.adopt(
                    f"adapter:{name}", adapter,
                    description=f"live {name} adapter",
                    health_check=(lambda a=adapter: _adapter_health(a)),
                    on_start=_adapter_start, on_stop=_adapter_stop,
                    health_role="liveness", tags=("adapter",))
        router = getattr(context, "router", None)
        if router is not None:
            kernel.services.adopt(
                "router", router, description="live LLM router",
                health_check=lambda: (
                    bool(router.providers()), "providers available"
                    if router.providers() else "no providers"),
                restartable=False, health_role="readiness")
        db = getattr(context, "db", None)
        if db is not None:
            kernel.services.adopt(
                "database", db, description="live database",
                health_check=lambda: _db_health(db),
                restartable=False, health_role="readiness")
        for name in ("browser", "model", "bridge", "queue",
                     "browser_service"):
            kernel.services.unregister(name)
        kernel.start()
        kernel.supervise(heartbeat=runtime._tick_beacon)  # noqa: SLF001
        log.info("os kernel up: supervising %s",
                 ", ".join(kernel.services.started_services()) or "none")
        return kernel
    except Exception as exc:  # noqa: BLE001 — supervision must never break boot
        from nomorals.console.failures import record_failure

        record_failure("run_chat_bot.os_kernel_attach", exc)
        log.error("os kernel attach failed (bot runs unsupervised): %s", exc)
        return None


def _wait_for_shutdown(stop: threading.Event) -> None:
    """Block until ``stop`` is set, waking every :data:`_SHUTDOWN_POLL_S`.

    The short timeout is the Ctrl+C fix on Windows (see
    :data:`_SHUTDOWN_POLL_S`): an indefinite ``stop.wait()`` never
    returns to the interpreter, so a pending SIGINT handler never runs.
    """
    while not stop.is_set():
        stop.wait(timeout=_SHUTDOWN_POLL_S)


def _telegram_bot_start_message(started: list, gateway: object | None) -> str | None:
    """Warning when the telegram-bot adapter did not start.

    Reports the ACTUAL preflight failure reason (e.g. SSL certificate
    error), not a generic "set the token" — the token may already be set
    and the owner would otherwise chase a token that's already there.
    Returns None when telegram-bot started fine (no warning needed).
    """
    if "telegram-bot" in [str(s).lower() for s in started]:
        return None
    errors = getattr(gateway, "preflight_errors", None) or {}
    reason = errors.get("telegram-bot", "")
    if reason:
        return f"telegram-bot adapter did NOT start: {reason}"
    return (
        "telegram-bot adapter did NOT start — set "
        "NM_CHAT_TELEGRAM_BOT_ENABLED=true and "
        "NM_CHAT_TELEGRAM_BOT_TOKEN before launching"
    )


def _start_needs_brain_warmup(context: object, log: logging.Logger) -> None:
    """Best-effort background needs-brain cache warm-up (daemon thread).

    Cold boots no longer pay the full needs-brain derivation walk
    before ready (see docs/BOOT_HANG_DIAGNOSIS.md): registration
    applies the disk cache only and uncovered flags derive lazily on
    first brain use. This thread derives the rest after boot and saves
    the disk cache, so the NEXT boot finds the flags cached. It never
    raises and never blocks the bot. Env ``NM_NEEDS_BRAIN_WARMUP=off``
    disables it.
    """
    if os.environ.get("NM_NEEDS_BRAIN_WARMUP", "").strip().lower() in {
            "off", "0", "disabled", "no"}:
        return
    tools = getattr(context, "tools", None)
    warm = getattr(tools, "warm_needs_brain_cache", None)
    if not callable(warm):
        return

    def _run() -> None:
        try:
            warm()
        except Exception:  # noqa: BLE001 - warm-up is best-effort
            log.debug("needs-brain warm-up failed", exc_info=True)

    threading.Thread(target=_run, name="needs-brain-warmup",
                     daemon=True).start()


def main() -> int:
    from nomorals.agents.context import build_context
    from nomorals.agents.partner_runtime import PartnerRuntime
    from nomorals.core.config import load_settings
    from nomorals.core.logging_setup import setup_logging
    from nomorals.console.failures import record_failure

    # Colored, compact logs — no black backgrounds, no red text.
    setup_logging(level=os.environ.get("NM_LOG_LEVEL", "INFO"), color=True)
    log = logging.getLogger("run_chat_bot")

    from nomorals.agents.startup_progress import (
        StartupProgress, verify_stores)

    progress = StartupProgress()
    progress.start()
    progress.stage("starting")
    settings = None
    try:
        settings = load_settings()
        # Cache it process-wide: get_settings() otherwise reloads (and
        # re-warns) on first use — the learning/broker builders call it
        # during build_context.
        from nomorals.core.config import set_settings

        set_settings(settings)
        # Log settings from config (level/file/rotation/json/redact)
        # actually take effect — previously only NM_LOG_LEVEL was read
        # and no file handler was ever installed on this boot path.
        setup_logging(
            level=settings.log.level, color=True, force=True,
            file=settings.log_path if settings.log.file else None,
            max_bytes=settings.log.max_bytes,
            backup_count=settings.log.backup_count,
            as_json=settings.log.json,
            redact_secrets=settings.log.redact)
        progress.stage("config loaded")
        # Ping FIRST — the owner DM hears "starting" before the heavy
        # context build, never after minutes of silence.
        progress.ping(settings, "Devon is starting… (config loaded)")
        boot_mono = time.monotonic()

        stop = threading.Event()

        # Handlers BEFORE the runtime starts, so Ctrl+C / Ctrl+Break work
        # from the first second — and the wait loop below wakes every
        # _SHUTDOWN_POLL_S so the main thread actually processes them
        # (an indefinite Event.wait() swallows Ctrl+C on Windows).
        _install_signal_handlers(stop, log)

        with build_context(settings) as context:
            # One OS Session per chat, across every platform (session_bridge):
            # the gateway attaches message.meta["os_session_id"] on inbound so
            # memory, persona, and missions key off the session, not the platform.
            from nomorals.os.session_bridge import SessionBridge

            bridge = SessionBridge(db=context.db)
            # CLI verb names (L7) injected into the L5 runtime so
            # /core audit can classify CLI vs chat commands without
            # the runtime importing cmdline (slice 114). Best-effort:
            # an unwired runtime reports the audit gap honestly.
            cli_commands = None
            try:
                from nomorals.cmdline.dispatch import _COMMANDS

                cli_commands = set(_COMMANDS)
            except Exception:  # noqa: BLE001 - unwired audit is honest
                log.debug("CLI command inventory unavailable for "
                          "/core audit", exc_info=True)
            # Cognition L5 ticks (slice 139): the L3 cognition
            # surface dispatches to these organs through its tick
            # registry — the organs push in here at boot instead of
            # the surface importing them. Best-effort per tick, so
            # one failed import unwires only that tick (the engine
            # reports an unwired tick honestly) and never breaks the
            # boot. This wires the paths with no higher-layer caller
            # to inject from: the brain-tool ``cognition`` closure
            # and the failure loop's autonomous handoff (the chat
            # and CLI paths inject per call instead).
            import importlib

            from nomorals.cognition.surfaces import register_cognition_tick
            for _tick_name, _tick_module, _tick_attr in (
                    ("upgrade_queue", "nomorals.agents.upgrade_queue",
                     "UpgradeQueue"),
                    ("weakness_approve", "nomorals.autonomy.weakness",
                     "weakness_approve"),
                    ("golden_run", "nomorals.missions.golden",
                     "run_golden_suite"),
                    ("mission_health", "nomorals.missions.golden",
                     "mission_health_tick"),
                    ("braineval_feed", "nomorals.agents.improvement",
                     "braineval_feed_tick")):
                try:
                    _tick_module_obj = importlib.import_module(
                        _tick_module)
                    register_cognition_tick(
                        _tick_name, getattr(_tick_module_obj, _tick_attr))
                except Exception:  # noqa: BLE001 - unwired tick is honest
                    log.debug("cognition tick %s unavailable at boot",
                              _tick_name, exc_info=True)
            runtime = PartnerRuntime(context, session_bridge=bridge,
                                     cli_commands=cli_commands)
            started = runtime.start()
            progress.stage("adapters up")
            # OS control plane (gap R1-14): one kernel adopts the live
            # services and supervises them. Best-effort at boot — a
            # failed attach is logged loudly and the bot runs
            # unsupervised; it never breaks the boot.
            kernel = _attach_os_kernel(runtime, context, started, log)
            # Stores verified BEFORE ready: a store that cannot even
            # be read is a boot failure, reported honestly (DM +
            # console) instead of surfacing as weird behaviour later.
            _problems = verify_stores(context)
            if _problems:
                raise RuntimeError("stores failed verification: "
                                   + "; ".join(_problems))
            progress.stage("stores verified")
            _print_banner(started)
            log.info("adapters started: %s", started)
            msg = _telegram_bot_start_message(started, getattr(runtime, "gateway", None))
            if msg:
                log.warning("%s", msg)
            # Console-only commands (dashboard, status, jobs, …) for the local
            # terminal adapter. Anything else flows to the brain untouched.
            # Also: rich inbound mirror + activity history for the dashboard.
            history = _MessageHistory()
            _install_console_mirror(runtime, history)
            try:
                # Imported here (not at top of main): console commands are
                # optional — if the console package ever fails to import
                # (e.g. a Unix-only dep on Windows), the bot must still run.
                from nomorals.console import ConsoleCommands

                snapshot = _build_snapshot_provider(runtime, context, boot_mono, history)
                # The GodConsole routes typed commands through TUIFacade
                # (audit R3-64): known nm commands run the cmdline
                # dispatch, console natives keep the console handler.
                # Cmdline is optional here too -- if it ever fails to
                # import, the console stays console-only. The table is
                # the full typed-name set: registry keys + every alias
                # value (an alias typed in the console must route to
                # cmdline, not fall through to the brain).
                cmdline_dispatch = None
                cmdline_commands = None
                try:
                    from nomorals.cmdline.dispatch import (
                        _COMMANDS,
                        run_command_string,
                    )
                    from nomorals.cmdline.parser import CLI_ALIASES

                    cmdline_dispatch = run_command_string
                    cmdline_commands = sorted(
                        set(_COMMANDS)
                        | {a for vs in CLI_ALIASES.values() for a in vs}
                    )
                except Exception:  # noqa: BLE001 - cmdline wiring is optional
                    log.debug("cmdline dispatch unavailable for console",
                              exc_info=True)
                commands = ConsoleCommands(
                    snapshot,
                    cmdline_dispatch=cmdline_dispatch,
                    cmdline_commands=cmdline_commands,
                )
                local = None
                try:
                    local = runtime.gateway.adapters.get("local")
                except Exception as exc:  # noqa: BLE001 - gateway internals are best-effort
                    record_failure("run_chat_bot.local_adapter", exc)
                    local = None
                if local is not None:
                    local.command_hook = commands.handle
            except Exception:  # noqa: BLE001 - console commands are optional
                log.debug("console commands unavailable", exc_info=True)
            progress.stage("ready")
            # Needs-brain flags: warm the disk cache in the background
            # now that Devon is up (cold boots no longer pay the full
            # derivation walk before ready — see
            # docs/BOOT_HANG_DIAGNOSIS.md).
            _start_needs_brain_warmup(context, log)
            # Ready ping — the owner hears the boot finished, not just
            # that it started. Best-effort: a failed ping never blocks.
            progress.ping(settings, "Devon is ready.")
            progress.stop()
            try:
                _wait_for_shutdown(stop)
            finally:
                # Kernel first: ordered teardown of the supervised
                # services (reverse order), then the runtime's own
                # stop (idempotent no-ops for what the kernel already
                # stopped) and the final beacon.
                try:
                    if kernel is not None:
                        kernel.stop()
                        from nomorals.os.kernel import register_live_kernel

                        register_live_kernel(None)
                except Exception as exc:  # noqa: BLE001 - best-effort shutdown
                    record_failure("run_chat_bot.shutdown_kernel", exc)
                try:
                    runtime.stop()
                except Exception as exc:  # noqa: BLE001 - best-effort shutdown
                    record_failure("run_chat_bot.shutdown_stop", exc)
    except Exception as exc:  # noqa: BLE001 - honest failure, then raise
        progress.fail(settings, exc)
        raise
    print("Devon stopped.", flush=True)
    log.info("Devon stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
