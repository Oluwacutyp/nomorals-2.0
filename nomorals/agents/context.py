"""The dependency container.

No global singletons. Everything an agent can touch — database, event bus,
executor, policy, model router, memory, tools — is handed to it through one
explicit object. That is what makes the whole system testable in parallel: two
tests can build two independent contexts and they cannot interfere.
"""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from ..core.config import Settings, get_settings
from ..core.events import EventBus
from ..core.logging_setup import get_logger
from ..core.observability import Metrics, Tracer
from ..core.policy import CapabilitySet, Policy
from ..core.ratelimit import SemaphorePool
from ..storage.db import Database, open_database
from ..storage.docstore import attach_document_store, set_ambient_document_store
from ..storage.kv import KVStore

__all__ = ["AgentContext", "build_context", "build_router",
           "persist_provider_override", "read_provider_override",
           "clear_provider_override", "provider_route_for_profile",
           "ensure_local_gguf"]

_log = get_logger(__name__)

#: Keyed cloud kinds build_router skips quietly when no key resolves
#: (a provider that can only 401 at call time adds noise, not value).
#: Resolution itself is the single point in ``llm/provider_keys.py``
#: — settings value, then the registry spec's env names (bare vendor
#: name, ``NM_`` twin, aliases) — so a bare ``GROQ_API_KEY`` and a
#: settings-held Gemini key both count, everywhere.
_KEY_GATED_KINDS = frozenset(
    {"anthropic", "gemini", "deepseek", "groq", "openrouter", "venice"})
#: Back-compat alias (older imports/tests name the env-only set).
_ENV_KEYED_KINDS = frozenset({"anthropic", "gemini", "deepseek"})


@dataclass
class AgentContext:
    """Everything an agent is allowed to reach, in one object.

    Constructed once per process by :func:`build_context` and then threaded
    through the orchestrator into every agent and sub-agent.
    """

    settings: Settings
    db: Database
    bus: EventBus
    metrics: Metrics = field(default_factory=Metrics)
    tracer: Tracer = field(default_factory=Tracer)
    policy: Policy | None = None
    permits: SemaphorePool | None = None
    executor: Any = None
    router: Any = None
    memory: Any = None
    tools: Any = None
    blackboard: Any = None
    error_system: Any = None  # ErrorSystem bundle (journal/budgets/ladders)
    db_agent: Any = None  # DbAgent: owns all DB writes (supervises the write agents)
    # Signed identities + peer reputation (AgentStamp): the store the
    # A2A tools read for signing Devon's card and recording peer
    # observations. Published here so the tools never construct their
    # own store against the live path in tests.
    agent_identity_store: Any = None
    # Resident plugin host (plugins/bridge.py): enabled plugins live
    # in this process — tools registered, commands dispatchable, hooks
    # attached. Also published as extras["plugin_bridge"] for surfaces
    # that only see extras. None when NM_PLUGINS_LIVE=off or boot of
    # the bridge failed (recorded in extras, never sinks boot).
    plugins_bridge: Any = None
    # True only when this context OPENED its database. A context handed a
    # database (explicit `db=` in build_context, or a child sharing its
    # parent's) must never close it: closing a shared handle kills the
    # live database for every other holder while the process runs on
    # (2026-12-04: `core.trust` hammering a closed database every
    # second — "database is closed" — because something closed the
    # shared handle mid-process). `close()` honors this flag.
    owns_db: bool = True

    started_at: float = field(default_factory=time.time)
    actor: str = "system"
    #: The active per-person profile this context speaks as
    #: (profile-runtime Track B). Process-global contexts carry
    #: the owner default; a turn resolves its chat's active
    #: profile per turn (LoopContext.profile) and threads it
    #: through the call — the shared context itself is never
    #: mutated mid-turn for a chat's profile.
    profile_id: str = "owner"
    capabilities: CapabilitySet = field(default_factory=CapabilitySet.all)
    extras: dict[str, Any] = field(default_factory=dict)
    #: Per-call turn context (platform, chat_key, sender_id, ...).
    #: NEVER set on the shared context — the tool loop sets it on a
    #: per-call shallow copy (profile-runtime Track B, item 9).
    #: Empty on the shared context; tools read it with getattr.
    loop_ctx: dict[str, Any] = field(default_factory=dict)

    _lock: threading.RLock = field(default_factory=threading.RLock, repr=False)

    # ── policy ───────────────────────────────────────────────────────────────
    def ensure_policy(self) -> Policy:
        if self.policy is None:
            with self._lock:
                if self.policy is None:
                    self.policy = Policy(
                        default_grant=self.capabilities,
                        progression=self._progression_grants,
                    )
        return self.policy

    def _progression_grants(self) -> set[str]:
        """Extra capabilities from game-achievement progression unlocks.

        Additive only: unlocks grant capabilities to player actors, never
        subtract from anyone. The owner's grant comes from role config, so
        the owner is unaffected by this system. Never raises.
        """
        try:
            from ..games.achievements import progression_capabilities

            db = getattr(self, "db", None)
            actor = (getattr(self, "actor", "") or "").strip()
            if db is None or not actor:
                return set()
            return progression_capabilities(db, actor)
        except Exception:  # noqa: BLE001
            return set()

    def check(self, capability: str, *, actor: str = "", confirmation: str | None = None) -> Any:
        """Ask the policy whether ``capability`` may be exercised."""
        return self.ensure_policy().check(
            capability, actor=actor or self.actor, grant=self.capabilities, confirmation=confirmation
        )

    def require(self, capability: str, *, actor: str = "", confirmation: str | None = None) -> None:
        self.ensure_policy().require(
            capability, actor=actor or self.actor, grant=self.capabilities, confirmation=confirmation
        )

    # ── concurrency ──────────────────────────────────────────────────────────
    def ensure_permits(self) -> SemaphorePool:
        if self.permits is None:
            with self._lock:
                if self.permits is None:
                    self.permits = SemaphorePool(
                        {
                            "network": self.settings.concurrency.network_permits,
                            "disk": self.settings.concurrency.disk_permits,
                            "gpu": self.settings.concurrency.gpu_permits,
                        }
                    )
        return self.permits

    def permit(self, resource: str, timeout: float | None = None):
        """``with ctx.permit('network'): ...``"""
        return self.ensure_permits().slot(resource, timeout)

    # ── child contexts ───────────────────────────────────────────────────────
    def child(
        self,
        *,
        actor: str = "",
        capabilities: CapabilitySet | None = None,
        profile_id: str | None = None,
        **extras: Any,
    ) -> AgentContext:
        """Derive a scoped context for a sub-agent.

        Capabilities can only narrow: the child receives the intersection of what
        it asked for and what this context holds.
        """
        grant = self.capabilities if capabilities is None else capabilities.intersect(self.capabilities)
        return AgentContext(
            settings=self.settings,
            db=self.db,
            bus=self.bus,
            metrics=self.metrics,
            tracer=self.tracer,
            policy=self.policy,
            permits=self.permits,
            executor=self.executor,
            router=self.router,
            memory=self.memory,
            tools=self.tools,
            plugins_bridge=self.plugins_bridge,
            blackboard=self.blackboard,
            started_at=time.time(),
            actor=actor or f"{self.actor}.child",
            profile_id=profile_id or self.profile_id,
            capabilities=grant,
            # A child shares the parent's database — it must never close
            # it (see `owns_db`).
            owns_db=False,
            extras={**self.extras, **extras},
        )

    # ── lifecycle ────────────────────────────────────────────────────────────
    def emit(self, topic: str, **data: Any) -> None:
        self.bus.emit(topic, actor=self.actor, **data)

    def close(self) -> None:
        """Release resources this context owns. Idempotent."""
        # Stop the DB agent's supervisor FIRST: it watches the database
        # and must not outlive it (a supervision pass against a closed
        # database would record a spurious failure). Unpublish it too:
        # a stopped agent pointing at a closed database must never be
        # handed out by get_db_agent() afterwards.
        db_agent, self.db_agent = self.db_agent, None
        if db_agent is not None:
            try:
                from .db_agent import stop_db_agent

                stop_db_agent(db_agent)
            except Exception as exc:  # noqa: BLE001
                _log.debug("db agent stop: %s", exc)
        executor, self.executor = self.executor, None
        if executor is not None:
            try:
                # Graceful, bounded shutdown: cancel pending futures and
                # reap process-pool children. The old wait=False orphaned
                # forked workers whenever a command exited with pool work
                # still queued (battery/CPU drain on the phone). wait=True
                # matches HybridExecutor.__exit__; running thread tasks are
                # waited the same way interpreter exit would wait for them.
                shutdown = getattr(executor, "shutdown", None)
                if shutdown is not None:
                    try:
                        shutdown(wait=True, timeout=10.0)
                    except TypeError:
                        shutdown()  # exotic executor without kwargs
            except Exception as exc:  # noqa: BLE001
                _log.debug("executor shutdown: %s", exc)
        if self.owns_db:
            try:
                self.db.close()
            except Exception as exc:  # noqa: BLE001
                _log.debug("db close: %s", exc)
            # The LinkedIn builder installed by build_context closes
            # over this db — now closed, it could only raise "database
            # is closed" (slice 215). Clear it when it is this
            # context's own, so the adapter refuses as unwired again.
            try:
                from ..connectors.wiring import clear_linkedin_social_adapter as _clear_li
                _clear_li(self)
            except Exception as exc:  # noqa: BLE001
                _log.debug("linkedin builder clear: %s", exc)
        self.bus.stop()

    def __enter__(self) -> AgentContext:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ── reporting ────────────────────────────────────────────────────────────
    def stats(self) -> dict[str, Any]:
        return {
            "actor": self.actor,
            "uptime": round(time.time() - self.started_at, 2),
            "capabilities": self.capabilities.as_list(),
            "db": self.db.stats_snapshot(),
            "bus": self.bus.stats(),
            "metrics": self.metrics.snapshot(),
            "permits": self.permits.snapshot() if self.permits else {},
            "policy": self.policy.stats() if self.policy else {},
        }


def build_context(
    settings: Settings | None = None,
    *,
    db: Database | None = None,
    bus: EventBus | None = None,
    with_executor: bool = True,
    with_router: bool = True,
    with_memory: bool = True,
    with_tools: bool = True,
    with_db_agent: bool = True,
    capabilities: CapabilitySet | None = None,
    actor: str = "system",
    profile_id: str = "owner",
) -> AgentContext:
    """Assemble a fully wired context.

    Sub-systems are optional so a test can build a context with a database and
    nothing else. Imports are deferred: constructing a context must not pull in
    torch or yt-dlp.
    """
    settings = settings or get_settings()
    # Ensure data directories exist before the database tries to open.
    # (Fresh installs and new profiles won't have them yet.)
    settings.ensure_dirs()
    # open_database quarantines a corrupt file (moved aside, never deleted)
    # instead of bricking the boot — a killed-mid-checkpoint phone DB must
    # not require the owner to SSH in and hand-delete it.
    db_recovered = False
    db_backup_path: str | None = None
    if db is None:
        database, db_recovered, db_backup_path = open_database(
            settings.db_path,
            wal=settings.storage.wal,
            busy_timeout_ms=settings.storage.busy_timeout_ms,
            synchronous=settings.storage.synchronous,
        )
    else:
        database = db
        database.migrate()
    # Document-store seam (Mongo program P0/P1): resolve the configured
    # storage backend once at boot and attach it to the Database. KVStore
    # picks an attached Mongo store up from there, so its consumers route
    # backends with no call-site changes; on the SQLite default (or a
    # degraded Mongo config) nothing is attached and the native kv_store
    # path serves exactly as before. Resolution never raises.
    attach_document_store(database, settings)
    # Sidecar federation (Mongo program P5): this composition root owns
    # the process, so it — and only it — publishes the attached store
    # as the ambient one for bare-path organs (challenge memory, the
    # draft queue) to pick up. attach itself never publishes: a
    # library-style attach must not leak a process-wide store.
    set_ambient_document_store(database.document_store)
    # DB agent (the dedicated agent that owns all database writes): start
    # it on the main database and publish it process-wide, so every other
    # agent and worker writes through it. The supervisor thread polls the
    # write agents about once a second and restarts them explicitly — loudly
    # — when they die. The 5-minute WatchLoop stays as a second, slower
    # supervisor; double-heal is a no-op (restart_write_agents() returns
    # False when the agents are alive). A test can pass with_db_agent=False.
    db_agent = None
    if with_db_agent and isinstance(database, Database):
        from .db_agent import start_db_agent

        db_agent = start_db_agent(database=database)
    # NOTE: a non-Database handle (a test stub with only migrate()) gets
    # no agent — there are no write agents to supervise, and the agent's
    # contract (lock_state / restart_write_agents / _write_agents) is
    # Database's. build_context must still boot on such a handle.
    event_bus = bus or EventBus().start()

    context = AgentContext(
        settings=settings,
        db=database,
        bus=event_bus,
        db_agent=db_agent,
        # Owns the database only when it opened it: a context handed a
        # database must never close it out from under its owner.
        owns_db=(db is None),
        policy=Policy(default_grant=capabilities or CapabilitySet.all()),
        capabilities=capabilities or CapabilitySet.all(),
        actor=actor,
        profile_id=(profile_id or "owner").strip() or "owner",
    )
    context.ensure_permits()

    # Durable policy-audit sink (H-20): audit_mode='db' with no sink
    # attached warns once per Policy instance and keeps audit records
    # in-memory only — and no production caller ever attached one, so
    # every boot warned and nothing was durable. Attach the context's
    # own database here; a non-Database handle simply gets no sink.
    try:
        if isinstance(database, Database):
            context.policy.set_audit_db(database)
    except Exception:  # noqa: BLE001 — audit must never break boot
        _log.debug("policy audit sink attach failed", exc_info=True)

    if with_executor:
        from .runtime import HybridExecutor, max_subagents_live

        context.executor = HybridExecutor(
            threads=settings.concurrency.threads,
            processes=settings.concurrency.processes,
            use_processes=settings.concurrency.use_processes,
            # Slice 35: the live resolver lets NM_MAX_SUBAGENTS take
            # effect at construction time when the env knob is set
            # (0 = unlimited); otherwise the settings value applies.
            max_in_flight=max_subagents_live(settings.concurrency.max_subagents),
        )

    if with_router:
        context.router = build_router(settings, event_bus, db=context.db)
        # Startup provider verification: probe each provider with a cheap
        # call to catch config errors (bad model names, bad keys) at boot
        # instead of at chat time. Best-effort — never breaks startup.
        if getattr(settings.llm, "verify_at_startup", True):
            try:
                report = context.router.verify()
                if not report.get("ok"):
                    _log.error(
                        "startup: no working LLM providers! "
                        "Devon will use fallbacks until a provider is fixed."
                    )
            except Exception as exc:  # noqa: BLE001 - verification is advisory
                _log.warning("startup provider verification failed: %s", exc)
        # Local GGUF auto-start: if the operator has a local model configured
        # (NM_LLM_LOCAL_MODEL set, or NM_LLM_PROVIDER=llama_cpp), make sure
        # llama-server is actually running before any chat traffic hits it.
        # Without this the router points at a dead localhost:8080.
        # If the owner already started llama-server manually, ensure_local_gguf
        # detects it ("already serving") and does nothing — no duplicate server.
        _has_local_model = bool(str(getattr(settings.llm, "local_model", "") or "").strip())
        if settings.llm.provider.lower() in {"llama_cpp", "llamacpp", "gguf"} or _has_local_model:
            try:
                ensure_local_gguf(settings)
            except Exception as exc:  # noqa: BLE001 — cloud fallbacks still work
                _log.warning("local GGUF auto-start failed: %s", exc)

    if with_memory:
        from ..memory.manager import MemoryManager

        context.memory = MemoryManager(context)

    if with_tools:
        from ..tools.registry import ToolRegistry

        context.tools = ToolRegistry(context)
        # Register eagerly. Without this, only the CLI ever populated the
        # registry and every agent ran with zero tools — the research step
        # failed with "unknown tool 'web_search'; available: []" while the CLI
        # looked perfectly healthy. register_builtins() is idempotent.
        context.tools.register_builtins()

        # Department-learning bridge (wave 4): forward per-department
        # outcomes into living-learning trajectories. Best-effort.
        try:
            from ..cognition.department_learning_bridge import install as _dl_install

            _dl_install(context)
        except Exception:  # noqa: BLE001 — learning never sinks boot
            _log.debug("department learning bridge install failed", exc_info=True)

        # Resident plugin host: enabled installed plugins go live —
        # contributed tools register into context.tools, commands
        # become dispatchable, hooks attach. NM_PLUGINS_LIVE=off
        # disables; default on. Best-effort: a broken plugin (or a
        # broken bridge) is recorded, never sinks boot.
        if str(os.environ.get("NM_PLUGINS_LIVE", "on") or "on").strip().lower() \
                not in ("off", "0", "false", "no"):
            try:
                from ..plugins.bridge import PluginBridge

                _bridge = PluginBridge(context)
                _sync = _bridge.sync()
                context.plugins_bridge = _bridge
                context.extras["plugin_bridge"] = _bridge
                if _sync.get("activated"):
                    _log.info("plugins live: %s",
                              ", ".join(_sync["activated"]))
                if _sync.get("failed"):
                    _log.warning("plugins failed to go live: %s",
                                 _sync["failed"])
            except Exception as exc:  # noqa: BLE001 — plugins never sink boot
                context.plugins_bridge = None
                context.extras["plugin_bridge_error"] = \
                    f"{type(exc).__name__}: {exc}"
                _log.warning("plugin bridge failed to start: %s", exc)

        # Signed identity + peer reputation (AgentStamp): publish the
        # store on the context so the A2A tools read it instead of
        # constructing their own. Never raises (IdentityStore
        # swallows its own construction errors); without it the
        # tools report "no identity store configured".
        try:
            from .identities import IdentityStore

            context.agent_identity_store = IdentityStore()
        except Exception:
            context.agent_identity_store = None

        # Wire up the SideChatManager for the side_chat tool. Without this,
        # the tool is registered but raises "SideChatManager not initialized"
        # on every call.
        try:
            from ..social.chat.side_chats import SideChatManager
            from ..tools.side_chats import init_side_chats

            if getattr(context, "db", None) is not None:
                init_side_chats(SideChatManager(context.db))
        except Exception:  # noqa: BLE001 — side chats are optional
            pass

    from .blackboard import Blackboard

    context.blackboard = Blackboard()

    # Error system: persistent incident journal + budgets + ladders +
    # self-healing, wired once per process. Subsystems (LLM router,
    # telegram, voice, scheduler) record heartbeats through the
    # module-level accessor — no-op until this runs.
    try:
        from ..core.error_system import build_error_system, set_error_system
        from ..llm.base import Message
        from ..storage.kv import KVStore
        # The kernel may not import storage / llm / voice: the
        # composition root injects the context itself (the ladder
        # handlers resolve router / gateway / db from it lazily — the
        # gateway only exists once the partner runtime starts) plus the
        # factories the degradation ladders need.
        #
        # Voice factories are best-effort: a voice stack that fails to
        # import leaves the voice ladder's rung 0 honestly un-wired
        # (factory None → the rung fails fast, the ladder degrades to
        # its silent rung) instead of breaking boot.
        tts_factory = None
        tts_probe = None
        try:
            from ..tools.audio import detect_tts_engines
            from ..voice.pingpong import synthesize_voice_reply

            def _tts_factory(ctx: Any, text: str) -> Any:
                return synthesize_voice_reply(ctx, text)

            def _tts_probe() -> bool:
                # Healthy = a local engine exists, or a remote TTS
                # provider is configured (the API engine the EC2 uses —
                # undetectable by binary scan). A wrong True only costs
                # one retried synthesis per probe interval; a wrong
                # False would pin voice replies to text.
                if detect_tts_engines():
                    return True
                engine = str(getattr(settings.audio, "tts_engine", "")
                             or "").lower()
                return engine in {"api", "openai_compat", "openai"}

            tts_factory = _tts_factory
            tts_probe = _tts_probe
        except Exception as exc:  # noqa: BLE001 — voice is optional at boot
            _log.debug("voice ladder factories unavailable: %s", exc)
        context.error_system = build_error_system(
            settings,
            context=context,
            kv_factory=lambda db: KVStore(db),
            message_factory=lambda prompt: [Message.user(prompt)],
            tts_factory=tts_factory,
            tts_probe=tts_probe,
        )
        set_error_system(context.error_system)
        # Boot report: the EI system now runs at boot — what it knew
        # (top failures, open groups, blown budgets) is logged before
        # the bot starts serving, so a restart into the same fire is
        # visible instead of silent. Never breaks boot.
        try:
            _log.info("\n%s", context.error_system.format_boot_report())
        except Exception:  # noqa: BLE001 - report never breaks boot
            pass
    except Exception as exc:  # noqa: BLE001 — error telemetry is optional
        _log.warning("error system failed to initialize: %s", exc)
        context.error_system = None

    # Media connector factories: the media layers (L4) may not import
    # connectors (L5), so the composition root injects the factories they
    # need. Best-effort — an unwired factory means the media path that
    # needs it fails honestly instead of importing upward.
    try:
        from ..connectors.googleflow import GoogleFlowConnector
        from ..connectors.registry import create_connector
        from ..media.downloader import set_connector_factory as _set_dl_factory
        from ..media_edit.generate import set_connector_factory as _set_gen_factory
        from ..media_edit.video_models import set_connector_factory as _set_vm_factory
        _set_dl_factory(create_connector)
        _set_gen_factory(create_connector)
        _set_vm_factory(GoogleFlowConnector)
    except Exception as exc:  # noqa: BLE001 — media factories are optional
        _log.debug("media connector factories not wired: %s", exc)

    # Tool service factories (T1.6): L4 tool modules may not import the
    # L5 services they drive — proxylab schedules through
    # agents.scheduler, vision resolves room: references through
    # workspace.rooms — so the composition root injects them here, same
    # pattern as the media factories above. Best-effort: an unwired
    # factory makes that surface fail honestly by name.
    try:
        from ..tools.proxylab import set_scheduler_factory as _set_sched_factory
        from ..tools.vision import set_room_resolver as _set_room_resolver
        from ..workspace.rooms import resolve_room_ref as _resolve_room_ref
        from .scheduler import Scheduler as _Scheduler

        _set_sched_factory(_Scheduler)
        _set_room_resolver(_resolve_room_ref)
        # SchedulerFacade: the single access point over the canonical
        # agent engine, exposed for tools/CLI.  Lazy agent instance:
        # constructing Scheduler has DB side effects, so build it on
        # first use through a tiny proxy-free factory attribute.
        from ..scheduler.facade import SchedulerFacade as _Facade
        from .scheduler import parse_schedule_spec as _parse_spec

        class _LazyAgentScheduler:
            def __init__(self, ctx: Any) -> None:
                self._ctx = ctx
                self._real: Any = None

            def _build(self) -> Any:
                if self._real is None:
                    self._real = _Scheduler(self._ctx)
                return self._real

            def __getattr__(self, name: str) -> Any:
                return getattr(self._build(), name)

        context.scheduler_facade = _Facade(
            agent_scheduler=_LazyAgentScheduler(context),
            spec_parser=_parse_spec, backend="agent")
    except Exception as exc:  # noqa: BLE001 — tool factories are optional
        _log.debug("tool service factories not wired: %s", exc)

    # Studio publisher factory: the Animato studio (L4) may not import
    # the YouTube publisher (L5) — the composition root installs the
    # publisher class here, so the tool surface and the auto-post
    # mission's bare StudioRunner() publish through the injected
    # factory. Best-effort: unwired, publishing fails closed naming
    # the missing wire (the CLI and chat surfaces pass the factory
    # explicitly and never consult this slot).
    try:
        from ..media.contentops.publish.youtube import YouTubePublisher as _YouTubePublisher
        from ..media.contentops.studio import set_publisher_factory as _set_pub_factory

        _set_pub_factory(_YouTubePublisher)
    except Exception as exc:  # noqa: BLE001 — studio wiring is optional
        _log.debug("studio publisher factory not wired: %s", exc)

    # Social platform factories (WS3 P3): the LinkedIn SocialManager
    # adapter (L4) may not import the L5 connector it posts through —
    # the composition root installs its connector builder here, same
    # inversion pattern as the factories above. Best-effort: unwired,
    # the adapter refuses in words naming the missing wire.
    try:
        from ..connectors.wiring import wire_linkedin_social_adapter

        wire_linkedin_social_adapter(context)
    except Exception as exc:  # noqa: BLE001 — social wiring is optional
        _log.debug("linkedin social adapter not wired: %s", exc)

    # Content cell wires (WS3 P6): the weekly pipeline (L4) runs its
    # drafting through the delivery cell (agents/content_cell.py,
    # L5) — the composition root installs the cell factory here, the
    # same inversion as the factories above — and the scheduled-
    # draft poster finally gets its real wire (social/drafts.py's
    # fire path resolved a hook nothing set for its whole life).
    # Best-effort: unwired, the pipeline runs exactly as before and
    # a scheduled fire fails loudly naming this wire.
    try:
        from ..social.content_pipeline import set_cell_factory as _set_cell_factory
        from ..social.drafts import wire_draft_poster as _wire_poster
        from .content_cell import make_weekly_cell as _make_weekly_cell

        _set_cell_factory(_make_weekly_cell)
        _wire_poster(context)
    except Exception as exc:  # noqa: BLE001 — cell wiring is optional
        _log.debug("content cell not wired: %s", exc)

    # Exploration findings feed (WS4 P5, contract 1): the weekly
    # pipeline (L4) drafts from exploration's current trend claims
    # through the same inversion — the composition root builds the
    # feed over the context's explore store (media/explore/feed.py,
    # L4) with the WS1 artifact store beside it so claim citations
    # are verified against the real store, and installs it into
    # the pipeline. Best-effort: unwired, weekly runs research and
    # draft exactly as before.
    try:
        from ..media.explore.engine import explore_for_context as _explore_for_context
        from ..media.explore.feed import make_claims_feed as _make_claims_feed
        from ..social.content_pipeline import set_findings_feed as _set_findings_feed
        from ..storage.artifacts import ArtifactStore as _ArtifactStore
        from ..storage.blob import BlobStore as _BlobStore

        _explore_store, _engine, _beats = _explore_for_context(context)
        _db_path = getattr(context.db, "path", None)
        _blob_dir = (os.path.join(os.path.dirname(_db_path), "blobs")
                     if _db_path else "data/blobs")
        _artifact_store = _ArtifactStore(
            context.db, _BlobStore(context.db, _blob_dir))
        _set_findings_feed(_make_claims_feed(
            _explore_store, artifacts=_artifact_store))
    except Exception as exc:  # noqa: BLE001 — feed wiring is optional
        _log.debug("exploration findings feed not wired: %s", exc)

    if db_recovered:
        # Surfaced in status/diagnostics: the owner should know their data
        # was quarantined, and where the old file went.
        context.extras["db_recovered_from_corrupt"] = True
        context.extras["db_corrupt_backup"] = db_backup_path
        _log.warning(
            "database was corrupt at boot; quarantined to %s and started "
            "fresh — old data is preserved in the quarantine file",
            db_backup_path,
        )
    return context


PROVIDER_OVERRIDE_KEY = "llm.provider_override"
FALLBACK_CHAIN_KEY = "llm.fallback_chain"


def _scoped_key(base: str, profile_id: str | None) -> str:
    """Per-profile override key; unscoped (global) when no profile."""
    pid = (profile_id or "").strip()
    return f"{base}:{pid}" if pid else base


def persist_provider_override(db: Any, provider: str,
                              chain: list[str] | None = None,
                              profile_id: str | None = None) -> None:
    """Durably store the live provider switch (the /model control command).

    Lives in kv_store, not the .env file: the .env is the user's hand —
    rewriting it from chat would surprise them. The store is applied again
    at every boot (:func:`_apply_provider_override`), so a switch made mid-
    conversation survives a restart.

    ``profile_id`` scopes the switch to one profile: a ``/model``
    switch in a chat changes the model for that chat's active
    profile only. Unscoped (``None``) keeps the old global switch —
    the fallback when a profile names no override of its own.
    """

    provider = (provider or "").strip().lower()
    if not provider:
        raise ValueError("provider name required")

    kv = KVStore(db)
    for key, payload in (
        (_scoped_key(PROVIDER_OVERRIDE_KEY, profile_id),
         {"provider": provider}),
        (_scoped_key(FALLBACK_CHAIN_KEY, profile_id),
         {"chain": [c.strip().lower() for c in (chain or []) if c.strip()]}),
    ):
        kv.set(key, payload)


def read_provider_override(db: Any,
                           profile_id: str | None = None) -> dict[str, Any]:
    """The provider override in effect: the profile's own switch when
    it names one, else the global switch ("" provider = .env rules)."""
    try:
        kv = KVStore(db)
        pid = (profile_id or "").strip()
        if pid:
            data = kv.get(_scoped_key(PROVIDER_OVERRIDE_KEY, pid)) or {}
            cdata = kv.get(_scoped_key(FALLBACK_CHAIN_KEY, pid)) or {}
            provider = str(data.get("provider") or "")
            if provider:
                return {"provider": provider,
                        "chain": [str(c) for c in (cdata.get("chain") or [])]}
        data = kv.get(PROVIDER_OVERRIDE_KEY) or {}
        cdata = kv.get(FALLBACK_CHAIN_KEY) or {}
        return {"provider": str(data.get("provider") or ""),
                "chain": [str(c) for c in (cdata.get("chain") or [])]}
    except Exception:  # noqa: BLE001
        return {"provider": "", "chain": []}


def provider_route_for_profile(db: Any,
                               profile_id: str | None = None
                               ) -> dict[str, Any] | None:
    """Per-call router route for a profile's override (None = global).

    The router's ``prefer`` knob orders the chain for one call, so a
    profile's model choice applies per turn without mutating the
    process-global chain — a switch in one chat never leaks into
    another chat's turns.
    """
    ov = read_provider_override(db, profile_id)
    provider = (ov.get("provider") or "").strip()
    if not provider:
        return None
    prefer = [provider]
    for fallback in ov.get("chain") or []:
        if fallback and fallback not in prefer:
            prefer.append(fallback)
    return {"prefer": prefer}


def clear_provider_override(db: Any,
                            profile_id: str | None = None) -> bool:
    """Remove the persisted provider switch (``nm models --clear-provider``).

    Scoped: clears only the named profile's switch (``None`` clears
    the global one). Returns True when an override was actually present.
    After clearing, ``_apply_provider_override`` is a no-op and .env
    defaults rule again.
    """
    kv = KVStore(db)
    key = _scoped_key(PROVIDER_OVERRIDE_KEY, profile_id)
    chain_key = _scoped_key(FALLBACK_CHAIN_KEY, profile_id)
    had = kv.get(key) is not None
    kv.delete(key)
    kv.delete(chain_key)
    return had


def _apply_provider_override(db: Any, settings: Settings) -> None:
    """kv_store wins over the .env defaults for provider + fallback chain.

    Recorded in Settings.provenance as ``stored:kv`` so /core explain
    tells the truth about why this provider is in effect. An explicitly
    stored empty chain means "cleared" and is applied as empty — it
    must not resurrect the env fallback chain.
    """
    from ..core.config import record_provenance

    try:
        kv = KVStore(db)
        data = kv.get(PROVIDER_OVERRIDE_KEY)
        if data:
            provider = str(data.get("provider") or "").strip().lower()
            if provider:
                settings.llm.provider = provider
                record_provenance(settings, "llm.provider",
                                  "stored:kv llm.provider_override", provider)
        cdata = kv.get(FALLBACK_CHAIN_KEY)
        if cdata is not None and "chain" in cdata:
            chain = [str(c).strip().lower() for c in
                     (cdata.get("chain") or []) if str(c).strip()]
            settings.llm.fallback_chain = chain
            record_provenance(settings, "llm.fallback_chain",
                              "stored:kv llm.fallback_chain", chain)
    except Exception as exc:  # noqa: BLE001 — a broken override must not stop the boot
        _log.warning("provider override lookup failed; using .env defaults: %s", exc)


def _split_models(raw: Any) -> list[str]:
    """Parse a comma-separated model list setting (NM_*_MODELS)."""
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        return [str(m).strip() for m in raw if str(m).strip()]
    return [m.strip() for m in str(raw).split(",") if m.strip()]


def build_router(settings: Settings, bus: EventBus, *, db: Any | None = None,
                 context: Any | None = None) -> Any:
    """Build the provider chain, wiring each backend's own credentials.

    Each provider kind needs different arguments; passing one flat kwargs dict
    would either drop the HF token or send an api_key to a provider that does not
    use one.

    Public entry point for the same builder ``build_context`` uses: the CLI
    setup wizard (``nm setup``) rebuilds the router after writing new
    credentials, and partner-runtime hot-swaps use it for live model changes.
    """
    from ..llm.provider_keys import (
        auto_include_kinds,
        resolve_provider_key,
        settings_keys_from_llm,
    )
    from ..llm.providers import build_provider, canonical_kind
    from ..llm.router import LLMRouter, daily_budget_from_env

    if db is not None:
        # a live /model switch (or `nm models --set-provider`) beats .env
        _apply_provider_override(db, settings)
    llm = settings.llm
    _held_keys = settings_keys_from_llm(llm)

    def resolved_key(kind: str) -> str:
        """The one resolution point: settings, then env names."""
        return resolve_provider_key(
            kind, settings_key=_held_keys.get(kind, "")).value

    def kwargs_for(kind: str) -> dict[str, Any]:
        # Kinds canonicalize through the provider registry (Wave 4):
        # alias sets live in the registry's ProviderSpec entries, not in
        # this chain.  Unknown kinds keep the legacy default branch.
        kind = canonical_kind(kind) or kind.lower()
        common = {"timeout": llm.timeout}
        if kind == "hf_serverless":
            return {
                **common,
                "token": llm.hf_token,
                "model": llm.hf_model,
                "base_url": llm.hf_base_url,
                "endpoint_url": llm.hf_endpoint_url,
            }
        if kind == "llama_cpp":
            # Prefer the local GGUF's filename as the model label when the
            # owner configured NM_LLM_LOCAL_MODEL — clearer in logs than "local".
            _lm = str(getattr(llm, "local_model", "") or "").strip()
            _model_label = "local"
            if _lm:
                from pathlib import Path as _Path
                _model_label = _Path(_lm).stem or "local"
            return {**common, "base_url": llm.llama_cpp_url,
                    "model": llm.openai_model or _model_label}
        if kind == "groq":
            kwargs: dict[str, Any] = {
                **common,
                "base_url": llm.groq_base_url,
                "api_key": resolved_key("groq"),
                "model": llm.groq_model,
            }
            # NM_GROQ_MODELS: the operator's ordered in-provider fallback
            # list. Only passed when set — unset keeps the provider's
            # built-in known-good roster.
            groq_fallbacks = _split_models(llm.groq_models)
            if groq_fallbacks:
                kwargs["fallback_models"] = groq_fallbacks
            return kwargs
        if kind == "openrouter":
            kwargs = {
                **common,
                "base_url": llm.openrouter_base_url,
                "api_key": resolved_key("openrouter"),
                "model": llm.openrouter_model,
                # OpenRouter asks apps to identify themselves; harmless, helps
                # with their abuse handling and analytics.
                "extra_headers": {
                    "HTTP-Referer": "https://github.com/Oluwacutyp/nomorals-2.0",
                    "X-Title": "Devon",
                },
            }
            openrouter_fallbacks = _split_models(llm.openrouter_models)
            if openrouter_fallbacks:
                kwargs["fallback_models"] = openrouter_fallbacks
            return kwargs
        if kind == "venice":
            kwargs = {
                **common,
                "base_url": llm.venice_base_url,
                "api_key": resolved_key("venice"),
                "model": llm.venice_model,
            }
            venice_fallbacks = _split_models(llm.venice_models)
            if venice_fallbacks:
                kwargs["fallback_models"] = venice_fallbacks
            return kwargs
        if kind == "mock":
            # The mock's registry spec requires an explicit opt-in
            # (allow_mock=True / NM_ALLOW_MOCK_PROVIDER=1). The settings
            # flags allow_mock_fallback (explicit opt-in, incl. an explicit
            # provider=mock) and mock_fallback_active (load_settings fell
            # back to the mock for an empty provider, with a loud warning)
            # ARE that opt-in. Without forwarding it here, build_provider
            # raises, add() swallows it, and the chain boots model-less
            # even though the mock was opted into.
            kwargs: dict[str, Any] = {
                **common, "model": llm.openai_model or "mock-7b"}
            if llm.allow_mock_fallback or getattr(
                    llm, "mock_fallback_active", False):
                kwargs["allow_mock"] = True
            return kwargs
        if kind in {"anthropic", "gemini", "deepseek"}:
            # Settings fields first (live /keys set syncs them), env
            # fallback inside each provider when unset.
            _key = resolved_key(kind)
            _model = getattr(llm, f"{kind}_model", "")
            _kw = {**common}
            if _key:
                _kw["api_key"] = _key
            if _model:
                _kw["model"] = _model
            return _kw
        if False:  # legacy comment anchor
            # These providers own their endpoint, default model and env
            # key fallback (ANTHROPIC_API_KEY / GEMINI_API_KEY /
            # DEEPSEEK_API_KEY, NM_-prefixed twins included).  Feeding
            # them the OpenAI base_url/key/model — the default branch
            # below — registers a "gemini" that actually talks to the
            # local Ollama shim, and kills Anthropic outright (its
            # constructor takes no base_url, so registration raised and
            # the chain booted model-less).  Pass only the shared
            # timeout; each provider's own defaults apply.
            return {**common}
        return {
            **common,
            "base_url": llm.openai_base_url,
            "api_key": llm.openai_api_key,
            "model": llm.openai_model,
        }

    # Dead-things revival: the NM_ADAPTIVE_BUDGET_* knobs were read
    # by AdaptiveBudgetConfig.from_settings but no production caller
    # ever wired them into the router, so they changed nothing.
    # Attach the adaptive budget only when a budget is actually
    # configured — with no budget set the router behaves exactly
    # as before.
    _adaptive_config = None
    try:
        from ..llm.adaptive_budget import AdaptiveBudgetConfig
        _cfg = AdaptiveBudgetConfig.from_settings(settings)
        if _cfg.has_budget:
            _adaptive_config = _cfg
    except Exception:  # noqa: BLE001 - budget never breaks boot
        _adaptive_config = None
    _budget = daily_budget_from_env()
    if _budget is None and getattr(llm, "daily_budget_usd", 0):
        _budget = float(llm.daily_budget_usd)
    _budget_mode = (getattr(llm, "budget_mode", "") or "required").strip().lower()
    if _budget_mode not in ("required", "unlimited"):
        _budget_mode = "required"
    router = LLMRouter(bus=bus, daily_budget_usd=_budget,
                       budget_mode=_budget_mode,
                       adaptive_config=_adaptive_config)
    registered: set[str] = set()

    def add(kind: str, *, primary: bool = False) -> None:
        if kind in registered:
            return
        # Keyed cloud providers with no resolved key are skipped
        # quietly — a provider that can only 401 at call time adds
        # noise to the failover chain, not value.  One resolution
        # point (llm/provider_keys.py): settings value, then the
        # registry env names.  Set the key and it registers on next
        # boot — and, by default, auto-joins the chain below even
        # when the operator never named it in the fallback chain.
        canonical = canonical_kind(kind) or str(kind).strip().lower()
        if canonical in _KEY_GATED_KINDS:
            resolved = resolve_provider_key(
                canonical, settings_key=_held_keys.get(canonical, ""))
            if not resolved.present:
                _log.info("skipping %s fallback: %s",
                          canonical, resolved.unavailable_reason())
                return
        try:
            router.add(build_provider(kind, **kwargs_for(kind)), primary=primary, name=kind)
            registered.add(kind)
        except Exception as exc:  # noqa: BLE001 - one bad backend must not block startup
            _log.warning("could not register provider %s: %s", kind, exc)

    # Local GGUF: when the owner has downloaded their own model
    # (NM_LLM_LOCAL_MODEL set), llama_cpp becomes the primary provider.
    # The LlamaCppProvider health-checks /health on llama_cpp_url — if the
    # owner already has llama-server running (e.g. started manually), it
    # connects to it directly. If not reachable, the router's verify step
    # skips it and falls through to the next provider in the chain.
    # This is the "drives the power-mode router cascade" behavior the
    # LLMSettings.local_model docstring promises.
    local_model = str(getattr(llm, "local_model", "") or "").strip()
    if local_model:
        _log.info("local model configured (%s): llama_cpp is primary", local_model)
        add("llama_cpp", primary=True)

    add(llm.provider, primary=not local_model)
    for fallback in llm.fallback_chain:
        add(fallback)
    # Live-wire: keyed providers with a resolved key auto-join after
    # the explicit chain (llm.auto_include_keyed: default | off |
    # comma list).  Setting GROQ_API_KEY / GEMINI_API_KEY /
    # GOOGLE_API_KEY is enough — no chain edit, no restart-time
    # surprise beyond the next boot.  Explicit choices always win:
    # auto-inclusion only appends fallbacks in ladder order.
    _explicit = [llm.provider, *(llm.fallback_chain or [])]
    if local_model:
        _explicit.append("llama_cpp")
    for kind in auto_include_kinds(
            explicit=_explicit,
            mode=getattr(llm, "auto_include_keyed", "default"),
            settings_keys=_held_keys):
        _log.info("auto-including keyed provider %s "
                  "(key resolved; llm.auto_include_keyed)", kind)
        add(kind)
    if not router.providers():
        # The mock fallback (load_settings fell back for an empty
        # provider, or the operator set provider=mock explicitly) is
        # the last resort, not just allow_mock_fallback: a stored
        # provider override can replace the mock provider with a
        # keyless cloud provider that add() then skips, leaving the
        # chain empty — the 2026-12-10 "Devon has no brain" boot, where
        # the router held only ocr. Without this check the mock was
        # opted into but never registered.
        if llm.allow_mock_fallback or getattr(
                llm, "mock_fallback_active", False):
            add("mock", primary=True)
        else:
            # No silent fake: a misconfigured chain boots model-less, and the
            # error surfaces where it belongs (loudly, at call time) instead
            # of a scripted mock answering "how are you?" with fake warmth.
            _log.warning(
                "no usable model provider configured — running model-less. "
                "Fix NM_LLM_PROVIDER/NM_LLM_FALLBACK_CHAIN, or opt into the "
                "scripted test mock with NM_LLM_ALLOW_MOCK_FALLBACK=1.")
    # The OCR floor is always in the chain: free, offline, and the only
    # "vision" that works without a VLM. It is a fallback, never primary —
    # real models describe first, tesseract reads the pixels when they can't.
    if "ocr" not in registered:
        try:
            router.add(
                build_provider(
                    "ocr",
                    binary=settings.vision.ocr_binary,
                    language=settings.vision.ocr_language,
                ),
                name="ocr",
            )
            registered.add("ocr")
        except Exception as exc:  # noqa: BLE001 — the floor itself may be absent
            _log.warning("could not register ocr fallback: %s", exc)
    # Capability-based routing: attach a ModelBroker so the router can select
    # the best provider per operation (not just failover order).
    # Best-effort — broker must never break boot or routing.
    #
    # The broker is built FIRST so attach_learning() below finds it on
    # router.broker and injects the trajectory store into it. The reverse
    # order used to build a second, store-less broker here that silently
    # replaced the learning-attached one — live serving outcomes never
    # reached the broker's ranking evidence.
    try:
        from ..llm.broker import ModelBroker
        broker = ModelBroker()
        broker.build_from_router(router)
        # Owner-model preference: the operator's own backends are marked so
        # the broker prefers them whenever they can serve — the same hints
        # the env-based chain applies via llm.defaults.sync_broker_cards.
        # (ModelCard.from_provider already derives owner from the model id;
        # this covers provider-name hints like the local llama.cpp server.)
        try:
            from ..llm.defaults import CARD_HINTS
            for _card in broker.cards():
                if (CARD_HINTS.get(_card.provider) or {}).get("owner"):
                    _card.owner = True
        except Exception:  # noqa: BLE001 — best-effort, never breaks boot
            pass
        # Also register lifecycle-managed models (local GGUFs etc.)
        try:
            from ..llm.lifecycle import ModelLifecycle, card_for_model
            lc = ModelLifecycle(db)
            primary_id = lc.primary
            for model in lc.list():
                try:
                    broker.register(card_for_model(model))
                    # Only load the local model if it's the primary — otherwise skip
                    # to avoid hanging boot on OOM-prone GGUF loads.
                    # Also skip if it's already failed this boot (don't retry loop).
                    if (model.provider == "llama_cpp" and model.id == primary_id
                            and "llama_cpp" not in router.providers()
                            and model.status != "failed"):
                        try:
                            # Ensure the model is loaded (server running)
                            # Note: if status is failed, we skip entirely — don't retry
                            # OOM-killed models, let the operator manually retry.
                            lc.load(model.id)
                            from ..llm.providers.llama_cpp import LlamaCppProvider
                            # Get the server URL from the provisioner
                            provisioner = lc.provisioner
                            if hasattr(provisioner, '_managers') and model.id in provisioner._managers:
                                manager = provisioner._managers[model.id]
                                base_url = f"http://{manager.host}:{manager.port}"
                            else:
                                base_url = "http://127.0.0.1:8080"
                            provider = LlamaCppProvider(base_url=base_url, model=model.id)
                            router.add(provider)
                            _log.info("registered llama_cpp provider for %s at %s", model.id, base_url)
                        except Exception as e:
                            _log.warning("failed to register llama_cpp provider: %s", e)
                except Exception:  # noqa: BLE001
                    _log.warning(
                        "lifecycle model %s skipped during broker "
                        "registration", getattr(model, "id", "?"),
                        exc_info=True)
            primary = lc.primary
            # Only promote if the provider actually loaded (not just card registered)
            # For llama_cpp, check the provider is on the router
            if primary and broker.card(primary) is not None:
                card = broker.card(primary)
                if card.provider == "llama_cpp" and "llama_cpp" not in router.providers():
                    _log.warning("not promoting %s: llama_cpp provider failed to load", primary)
                else:
                    broker.promote(primary)
        except Exception:
            _log.warning("lifecycle model registration failed", exc_info=True)
        router.set_broker(broker)
    except Exception:  # noqa: BLE001
        _log.warning("broker attach failed; continuing without it", exc_info=True)
    # Wave J: feed live serving outcomes into the trajectory store and
    # benchmark DB so the broker ranks on evidence instead of priors.
    # Best-effort — learning must never break boot or routing.
    try:
        from ..llm.learning import attach_learning
        attach_learning(router, db=db)
    except Exception:  # noqa: BLE001
        _log.warning("learning attach failed; continuing without it", exc_info=True)
    # Provider-consent guard (AA-34): attach the file-backed consent
    # ledger so the router consent-checks every provider attempt
    # (hosted providers need a recorded grant per data kind; local
    # providers always pass). The ledger file's EXISTENCE is the
    # arming switch: no file means the owner has recorded no grants
    # yet, and attaching an empty ledger would deny every hosted
    # provider and brick the configured chain — so enforcement arms
    # with the first grant, recorded via `nm consent grant` (which
    # creates the file). Best-effort — a broken ledger file never
    # breaks boot; the router's own check also fails closed per
    # provider if the ledger raises at call time.
    try:
        from pathlib import Path as _Path

        _consent_path = _Path(settings.home).expanduser() / "consent.json"
        if _consent_path.is_file():
            from ..core.consent import ConsentLedger

            router.set_consent_ledger(ConsentLedger(_consent_path))
            _log.info("consent ledger attached from %s", _consent_path)
    except Exception:  # noqa: BLE001
        _log.warning("consent ledger attach failed; continuing without it",
                     exc_info=True)
    # Console debug view (key d): record LLM call traces. Chain-safe —
    # the learning hook above keeps working; this only adds telemetry.
    # Best-effort — must never break boot or routing.
    try:
        from ..console.debug import DebugHub
        DebugHub.install_llm_hook(router)
    except Exception:  # noqa: BLE001
        pass
    return router


# Compatibility alias: partner runtime and older call sites import the
# private name.  Both names refer to the same builder.
_build_router = build_router


def ensure_local_gguf(model_path_or_settings, **kwargs):
    """Ensure a local GGUF model is running and return the server manager.

    Args:
        model_path_or_settings: Path to the GGUF model file or Settings object
        **kwargs: Additional parameters (ignored)

    Returns:
        GGUFServerManager if auto-start is enabled and server is running/healed,
        None otherwise, or the model path string if it's just a path
    """
    import os

    # Handle Settings object
    model_path = model_path_or_settings
    if hasattr(model_path_or_settings, 'llm'):
        model_path = getattr(model_path_or_settings.llm, 'local_model', '')
        if not model_path:
            return None

        # Check if auto-start is enabled
        auto_start = getattr(model_path_or_settings.llm, 'local_auto_start', False)
        if auto_start:
            # Try to start or heal the server
            try:
                from nomorals.llm import local_server as ls
                port = getattr(model_path_or_settings.llm, 'local_port', 8080)
                host = getattr(model_path_or_settings.llm, 'local_host', '127.0.0.1')

                # Check if port is in use
                if ls.port_in_use(host, port):
                    # Port is in use, check if healthy
                    mgr = ls.GGUFServerManager(
                        port=port,
                        host=host,
                        draft_model=getattr(
                            model_path_or_settings.llm, "local_draft_model", ""
                        ) or "",
                        draft_max=getattr(
                            model_path_or_settings.llm, "local_draft_max", 4
                        ) or 4,
                        draft_min=getattr(
                            model_path_or_settings.llm, "local_draft_min", 1
                        ) or 1,
                        draft_p_min=getattr(
                            model_path_or_settings.llm, "local_draft_p_min", 0.9
                        ) or 0.9,
                    )
                    # The manager never takes model_path in its constructor
                    # (that kwarg raised TypeError on every auto-start
                    # attempt); the model rides on the manager so heal()
                    # can start it.
                    mgr.model_path = model_path
                    if mgr._healthy():
                        # Already healthy, don't interfere
                        return None
                    # Not healthy, try to heal
                    diagnosis = mgr.heal()
                    if diagnosis and hasattr(diagnosis, 'model_path'):
                        mgr.model_path = diagnosis.model_path
                    return mgr
                else:
                    # Port is free, start a new server
                    mgr = ls.GGUFServerManager(
                        port=port,
                        host=host,
                        draft_model=getattr(
                            model_path_or_settings.llm, "local_draft_model", ""
                        ) or "",
                        draft_max=getattr(
                            model_path_or_settings.llm, "local_draft_max", 4
                        ) or 4,
                        draft_min=getattr(
                            model_path_or_settings.llm, "local_draft_min", 1
                        ) or 1,
                        draft_p_min=getattr(
                            model_path_or_settings.llm, "local_draft_p_min", 0.9
                        ) or 0.9,
                    )
                    # The manager never takes model_path in its constructor
                    # (that kwarg raised TypeError on every auto-start
                    # attempt); the model rides on the manager so heal()
                    # can start it.
                    mgr.model_path = model_path
                    diagnosis = mgr.heal()
                    if diagnosis and diagnosis.ok:
                        if hasattr(diagnosis, 'model_path'):
                            mgr.model_path = diagnosis.model_path
                        return mgr
            except Exception as e:
                _log.warning("GGUF server heal/start failed for %s: %s",
                             model_path, e)

        return model_path if os.path.exists(model_path) else None

    # Just a path string
    if not model_path:
        return None

    if os.path.exists(model_path):
        return model_path
    return None
