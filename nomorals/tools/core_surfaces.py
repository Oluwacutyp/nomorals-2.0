"""Core / context / meta surfaces — Devon inspects her own foundations.

Three read-only brain tools, each with chat + CLI twins rendering the
same dicts:

- ``core_config`` — config truth: what is in effect and *why*
  (provenance per key: default / profile / toml / .env / env /
  override / stored:kv), env classification, validation. Chat twin
  ``/core``, CLI twin ``nm core``. Capability ``sys.config``.
- ``context_engine`` — the token-budgeted context assembly layer:
  budget profiles, preview/build over supplied sections, waste and
  cache-stability analysis, history compaction. Chat twin
  ``/context``, CLI twin ``nm context``. Capability ``db.read``
  (structural inspection; content is supplied by the caller).
- ``organs`` — meta self-description: the dormant-organ catalogue
  with honest wired/dormant/partial status, find, verify. Chat twin
  ``/organs``, CLI twin ``nm organs``. Capability ``db.read``.

- ``core_config`` action ``caps`` — the honest caps-status view
  (hard-cap sweep): every registered ``NM_<AREA>_*`` cap knob, its
  live value, its default, and whether it is currently unlimited.
  Chat twin ``/core caps``, CLI twin ``nm core caps``. The registry
  lives in :mod:`nomorals.core.limits` and is populated by
  ``register_cap`` calls at each converted cap's definition site;
  this module imports the owner modules (best-effort, failures
  reported) so the view is complete without depending on what else
  the process happened to import.

Nothing here writes, executes, or mints tokens. Secrets are masked in
every rendering (provenance values are masked at record time).
"""

from __future__ import annotations

from typing import Any

from ..core.limits import cap_value, is_unlimited, register_cap

#: How many caps the ``/core caps`` text view shows (default 40).
#: ``0`` = show all. The data dict always carries every cap and
#: ``nm core caps --json`` prints all of them; this knob only bounds
#: the chat/CLI text rendering, so a long registry never silently
#: truncates — the remainder line names the count and the escape
#: hatch. Registered here (slice 19) so the view is honest about
#: its own limit.
register_cap("NM_CORE_CAPS_SHOW", 40, area="core",
             what="caps shown in the /core caps text view (0 = all)")


# ── data builders (shared by chat / CLI / brain) ─────────────────────

#: Modules that own converted caps. ``core_data(action="caps")``
#: imports each (best-effort) so the registry in
#: :mod:`nomorals.core.limits` is populated before reporting; a
#: module that fails to import is listed under ``unavailable``
#: instead of silently dropping its caps. Extend this list whenever
#: a new module's caps are converted — the slice-6 guard test fails
#: if a ``register_cap`` call site lives in a module missing here.
CAP_OWNER_MODULES: tuple[str, ...] = (
    "nomorals.agents.limits",
    "nomorals.media_edit.limits",
    "nomorals.tools.core_surfaces",
    "nomorals.core.limits",
    "nomorals.media.caps",
    "nomorals.studio.limits",
    "nomorals.studio.manifest",
    "nomorals.studio.palette",
    "nomorals.studio.paths",
    "nomorals.studio.ids",
    "nomorals.studio.panel",
    "nomorals.studio.store",
    "nomorals.sync.config",
    "nomorals.hub.server",
    "nomorals.craftlibs.limits",
    "nomorals.documents.limits",
    "nomorals.games.limits",
    "nomorals.books.limits",
    "nomorals.browser.limits",
    "nomorals.commerce.limits",
    "nomorals.connectors.limits",
    "nomorals.finance.limits",
    "nomorals.health.limits",
    "nomorals.legal.limits",
    "nomorals.maps.limits",
    "nomorals.marketing.limits",
    "nomorals.triggers.config",
    "nomorals.security.limits",
    "nomorals.audio.caps",
    "nomorals.visuals.limits",
    "nomorals.tools.archive",
    "nomorals.context.caps",
    "nomorals.voice.standalone",
    "nomorals.retrieval.caps",
    "nomorals.agents.arena.caps",
    "nomorals.memory.caps",
    "nomorals.property.limits",
    "nomorals.search.caps",
    "nomorals.skills.caps",
    "nomorals.storage.caps",
    "nomorals.llm.caps",
    "nomorals.power.config",
    "nomorals.training.caps",
    "nomorals.agents.alert_policy",
    "nomorals.agents.alert_templates",
    "nomorals.agents.job_reports",
    "nomorals.agents.morning_briefing",
    "nomorals.agents.cognition",
    "nomorals.agents.coding",
    "nomorals.agents.delegation_manager",
    "nomorals.agents.runtime",
    "nomorals.agents.partner.tool_loop",
    "nomorals.agents.lookup_deepdig",
    "nomorals.agents.research_lexicon",
    "nomorals.agents.teachings",
    "nomorals.agents.topic_engine",
    "nomorals.agents.outcome_steward",
    "nomorals.agents.news",
    "nomorals.agents.opportunity_hunt",
    "nomorals.social.chat.chatops",
    "nomorals.social.chat.group_boards",
    "nomorals.social.chat.group_health",
    "nomorals.social.chat.group_p5",
    "nomorals.social.chat.whatsapp_digest",
    "nomorals.social.cross_relay",
    "nomorals.social.mass_actions",
    "nomorals.tools.deliver_report",
    "nomorals.tools.network",
    "nomorals.agents.apkforge.dissect",
    "nomorals.agents.arena_researcher.store",
    "nomorals.agents.partner.button_picks",
    "nomorals.agents.partner.command_claims",
    "nomorals.agents.partner.owner_replies",
    "nomorals.agents.partner.reply_claims",
    "nomorals.agents.partner.runtime_env",
    "nomorals.agents.partner.runtime_expression",
    "nomorals.agents.partner.runtime_fonts",
    "nomorals.agents.partner.runtime_makers",
    "nomorals.agents.pumpdesk.board",
    "nomorals.agents.reverse.android_graph",
    "nomorals.agents.reverse.evidence",
    "nomorals.agents.reverse.firmware",
    "nomorals.agents.skill_distillation",
    "nomorals.agents.skill_evolution",
    "nomorals.agents.skill_proving",
    "nomorals.agents.watcher",
    "nomorals.agents.watchers",
    "nomorals.research.dev_answer",
    "nomorals.research.extraction",
    "nomorals.research.paper_graph",
    "nomorals.media.explore.feed",
    "nomorals.media.lyrics",
    "nomorals.media.music_card",
    "nomorals.media.play_album",
    "nomorals.scam.signals",
    "nomorals.os.resources",
    # Slice 25: social (21 modules) + tools (10 modules).
    "nomorals.social.adapters.bluesky",
    "nomorals.social.adapters.mastodon",
    "nomorals.social.chat.baileys_guard",
    "nomorals.social.chat.brandmark",
    "nomorals.social.chat.button_pagination",
    "nomorals.social.chat.channeltexts",
    "nomorals.social.chat.content_buttons",
    "nomorals.social.chat.control",
    "nomorals.social.chat.creation",
    "nomorals.social.chat.expression",
    "nomorals.social.chat.group_backup",
    "nomorals.social.chat.group_roster_diff",
    "nomorals.social.chat.group_scamlink",
    "nomorals.social.chat.group_surface",
    "nomorals.social.chat.living_cards",
    "nomorals.social.chat.mock_screens.authoring",
    "nomorals.social.chat.mock_screens.demo_data",
    "nomorals.social.chat.progress",
    "nomorals.social.chat.sticker_packs",
    "nomorals.social.chat.telegram",
    "nomorals.social.chat.webshot",
    "nomorals.social.chat.whatsapp",
    "nomorals.tools.a2a_client",
    "nomorals.tools.context_pack",
    "nomorals.tools.database",
    "nomorals.tools.git",
    "nomorals.tools.import_graph",
    "nomorals.tools.landability",
    "nomorals.tools.repo_index",
    "nomorals.tools.sandbox_code",
    "nomorals.tools.secret_scan",
    "nomorals.tools.trading",
    "nomorals.tools.trace_view",
    # Slice 26: maps (6) + community (4) + core (6) + media (12)
    # + music (2) + shows (1) + games (6) + memory (3) + llm (3).
    "nomorals.finance.feed_validation",
    "nomorals.maps.coords",
    "nomorals.maps.gazetteer",
    "nomorals.maps.geojson",
    "nomorals.maps.overlays",
    "nomorals.maps.render",
    "nomorals.maps.routing",
    "nomorals.community.digest",
    "nomorals.community.group_real_estate",
    "nomorals.community.growth",
    "nomorals.community.parties",
    "nomorals.core.decoder",
    # Wave 74: core.intake (wave 62) registers its 2 owner-override
    # caps at import but was never listed here, so caps_data()
    # counted them only when some earlier import had pulled intake
    # in — 1028 isolated, 1030 in a chunk that touched it first.
    # Listing the owner makes the registry import-order independent.
    "nomorals.core.intake",
    "nomorals.core.failure_registry",
    "nomorals.core.process_isolation",
    "nomorals.core.http",
    "nomorals.core.inference_jobs",
    "nomorals.core.self_heal",
    "nomorals.media.contentops.beats",
    "nomorals.media.contentops.publish.x",
    "nomorals.media.directed.render_critique",
    "nomorals.media.dj_engine",
    "nomorals.media.download_failures",
    "nomorals.media.download_service",
    "nomorals.media.effects.composition",
    "nomorals.media.film_sources",
    "nomorals.media.g2p_learned.model",
    "nomorals.media.photo_editor.descriptor",
    "nomorals.media.source_registry",
    "nomorals.media.typography.preview",
    "nomorals.music.ambiguous",
    "nomorals.music.radio",
    "nomorals.shows.scheduling",
    "nomorals.games.analysis",
    "nomorals.games.mastery",
    "nomorals.games.matchmaking",
    "nomorals.games.relay",
    "nomorals.games.film",
    "nomorals.games.replay",
    "nomorals.memory.ephemeral_notes",
    "nomorals.memory.manager",
    "nomorals.memory.proactive",
    "nomorals.llm.prompt_compiler",
    "nomorals.llm.specialists",
    "nomorals.llm.guardrails",
    # Slice 27: tools (7) + social (1) + agents (32).
    "nomorals.tools.browser",
    "nomorals.tools.captcha",
    "nomorals.tools.code_graph",
    "nomorals.tools.web",
    "nomorals.tools.mcp_client",
    "nomorals.tools.vision",
    "nomorals.tools.speedtest",
    "nomorals.social.personal",
    "nomorals.agents.apkforge.bisect",
    "nomorals.agents.autonomy",
    "nomorals.agents.benchmark",
    "nomorals.agents.bisect",
    "nomorals.agents.build_swarm",
    "nomorals.agents.coremind",
    "nomorals.agents.craftanything.agent",
    "nomorals.agents.db_agent",
    "nomorals.agents.devon",
    "nomorals.agents.execution",
    "nomorals.agents.judgment",
    "nomorals.agents.monitor",
    "nomorals.agents.morning_pulse",
    "nomorals.agents.notifier",
    "nomorals.agents.orchestration.tools",
    "nomorals.agents.osint_graph",
    "nomorals.agents.partner.chat_links",
    "nomorals.agents.partner.runtime_reach",
    "nomorals.agents.plan.render",
    "nomorals.agents.plan.survey",
    "nomorals.agents.plan_mode",
    "nomorals.agents.pumpdesk.dossier",
    "nomorals.agents.reasoning",
    "nomorals.agents.repo_map",
    "nomorals.agents.research_loop",
    "nomorals.agents.reverse.dynamic",
    "nomorals.agents.reverse.frida_driver",
    "nomorals.agents.reverse.missions",
    "nomorals.agents.reverse.traffic",
    "nomorals.agents.reverse.verify",
    "nomorals.agents.roles",
    "nomorals.agents.roles.__init__",
    "nomorals.agents.subagents",
    "nomorals.agents.swarm_board",
    # Slice 28: agents (4) + arena (1) + games (2) + media (2) +
    # characters (1) + tools (4) + social (9) = 23 modules.
    "nomorals.agents.checkpoints",
    "nomorals.agents.osint_telegramdb",
    "nomorals.agents.reverse.engine",
    "nomorals.agents.arena_researcher.rank",
    "nomorals.agents.pumpdesk.firehose",
    "nomorals.games.games.case_bank.constants",
    "nomorals.games.laser.constants",
    "nomorals.media.picklist",
    "nomorals.tools.media_pipeline",
    "nomorals.characters.learn",
    "nomorals.tools.filesystem",
    "nomorals.tools.giftcard",
    "nomorals.tools.music",
    "nomorals.tools.voice_live",
    "nomorals.social.chat.live_edit",
    "nomorals.social.chat.media_convert",
    "nomorals.social.chat.progress_throttle",
    "nomorals.social.chat.web",
    "nomorals.social.chat.webnav",
    "nomorals.social.chat.whatsapp_communities",
    "nomorals.social.engagement",
    "nomorals.social.metrics",
    "nomorals.social.wa_provisioner",
    # Slice 29: media (4) + codews (4) + arena researcher loop (1).
    "nomorals.media.videogen.codegen",
    "nomorals.media.studio_color",
    "nomorals.media.typography.service",
    "nomorals.media.videogen.narration",
    "nomorals.codews.compute",
    "nomorals.codews.explain",
    "nomorals.codews.man_corpus",
    "nomorals.codews.run",
    "nomorals.agents.arena_researcher.loop",
    # Slice 30: storage (6) + immune (4) + api (1) + llm (1) +
    # workspace (3).
    "nomorals.storage.artifacts",
    "nomorals.storage.kv",
    "nomorals.storage.parity",
    "nomorals.storage.router_telemetry",
    "nomorals.storage.share",
    "nomorals.storage.db",
    "nomorals.immune.chat",
    "nomorals.immune.feeds",
    "nomorals.immune.police",
    "nomorals.immune.wiring",
    "nomorals.api.server",
    "nomorals.llm.adjudicate",
    "nomorals.workspace.rooms",
    "nomorals.workspace.vcpu",
    "nomorals.workspace.workspace",
    # Slice 31: anime (2) + archives (1) + hub (1, already listed
    # above) + partner (2) + stream (1) + vision (1) + characters
    # (1, already listed) + memory (3) + missions (1) + museum (1)
    # + wiki (1) + goals (1) + cognition (1) + computer (1) +
    # execbox (1) + tui (1).
    "nomorals.anime.registered_sources",
    "nomorals.anime.service",
    "nomorals.archives",
    "nomorals.archives.safety",
    "nomorals.partner.chat_profile",
    "nomorals.partner.chat_targets",
    "nomorals.stream._poll",
    "nomorals.vision.seer",
    "nomorals.memory.extract",
    "nomorals.memory.persona",
    "nomorals.memory.tiers",
    "nomorals.missions.progress",
    "nomorals.museum",
    "nomorals.museum.core",
    "nomorals.wiki.store",
    "nomorals.goals.surface",
    "nomorals.cognition.trajectories",
    "nomorals.computer.sessions",
    "nomorals.execbox",
    "nomorals.tui.model",
    "nomorals.goals.providers",
    "nomorals.cognition.calibration_loop",
    "nomorals.missions.render_driver",
    # Slice 32: accounts (1) + agents/trial (1) +
    # music_sources (1) + native (1) + research (1) + scheduler (1) +
    # triage (1) + training (1) + wisdom (1) + cmdline (2) + console
    # (1) + travel (1) + relay (1) + voice (1) + sync (1) +
    # impossible (1) + learn (2). (arena_researcher.loop and
    # media/caps.py were already listed; the T5 spec lives in
    # media/caps.py because flux.py needs PyTorch and must not be a
    # caps owner.)
    "nomorals.accounts.temp_mail",
    "nomorals.agents.trial.flow",
    "nomorals.music_sources.radio",
    "nomorals.native.biometric",
    "nomorals.research.pipeline",
    "nomorals.scheduler.unified_scheduler",
    "nomorals.triage.similarity",
    "nomorals.training.backends.unsloth",
    "nomorals.wisdom.practice",
    "nomorals.cmdline.commands.env",
    "nomorals.cmdline.commands.analytics",
    "nomorals.console.termux",
    "nomorals.travel.tracking",
    "nomorals.relay.content",
    "nomorals.voice.model_bundle",
    "nomorals.sync.http_peer",
    "nomorals.impossible.library",
    "nomorals.learn.flashcards",
    "nomorals.learn.genetics",
    # Slice 33: tools (1) + mesh (1) + workspace (2) + music (1) +
    # plugins (2) + ta (2) + travel (1) + webgames (1) + relay (3) +
    # preferences (3) + games (2) + accounts (1) + characters (2) +
    # commitments (1) + decisions (1) + focus (1) + planning (4) +
    # people (2) + identity (1) + life (1) + family (2) +
    # household (2) = 37 keys. (social/chat/webnav,
    # agents/cognition and community/parties were already listed;
    # the 2 scheduler knobs were already registered in
    # agents/limits, so agents/scheduler registers nothing here.)
    "nomorals.tools.registry",
    "nomorals.mesh.tasks",
    "nomorals.workspace.inbox",
    "nomorals.music.lyric_video.common",
    "nomorals.plugins.registry",
    "nomorals.ta.caps",
    "nomorals.travel.refresh",
    "nomorals.webgames.runner",
    "nomorals.relay.config",
    "nomorals.preferences.caps",
    "nomorals.games.onboarding",
    "nomorals.tools.accounts",
    "nomorals.characters.character",
    "nomorals.commitments.service",
    "nomorals.decisions.service",
    "nomorals.focus.service",
    "nomorals.people.service",
    "nomorals.identity.service",
    "nomorals.life.service",
    "nomorals.cmdline.commands.family",
    "nomorals.household.service",
    "nomorals.planning.caps",
    # Slice 89: the 5 register_cap call sites the slice-19 guard
    # caught hiding from the caps view — chat-jobs (slice 36, only
    # visible before via transitive import), clicker caps (games
    # slice 39), math/film league caps (games slice 40), UNO +
    # bounty caps (slice 47). Their 7 caps were invisible to
    # `nm core caps` until listed here: registry 1001 -> 1008.
    # Rebase: + nomorals.agents.phone_osint — main's phone-osint
    # merge (7b6a339) registers NM_AGENTS_PHONE_PRESENCE_LIMIT
    # (default 0, area agents) but never listed the module, so the
    # cap was hidden from caps_data() and the slice-19 guard failed
    # on main itself; the guard catches it on the rebased tree the
    # same way. Registry 1014 -> 1015, unlimited 264 -> 265.
    "nomorals.agents.partner.chat_jobs",
    "nomorals.games.games.arcade",
    "nomorals.games.games.cards",
    "nomorals.games.leagues",
    "nomorals.games.tournaments_seasons",
    "nomorals.agents.phone_osint",
)


def caps_data() -> dict[str, Any]:
    """Populate the cap registry and report every registered cap.

    Imports :data:`CAP_OWNER_MODULES` so caps show up even when the
    calling process never imported the owner; import failures are
    reported, not hidden. Also folds in the media write-cap report
    (:func:`nomorals.media.caps.cap_status`), which predates the
    registry and keeps its own keys.
    """
    import importlib

    from ..core.limits import caps_status

    unavailable: list[str] = []
    for mod in CAP_OWNER_MODULES:
        try:
            importlib.import_module(mod)
        except Exception as exc:  # noqa: BLE001 - report, don't fail
            unavailable.append(f"{mod}: {exc}")
    status = caps_status()
    try:
        from ..media.caps import cap_status as _media_cap_status

        media = _media_cap_status()
    except Exception as exc:  # noqa: BLE001 - report, don't fail
        media = {}
        unavailable.append(f"nomorals.media.caps.cap_status: {exc}")
    return {"ok": not unavailable, "action": "caps", **status,
            "media_write_caps": media, "unavailable": unavailable,
            "commands": ["/core caps", "nm core caps",
                         "core_config action=caps"]}


def core_data(action: str = "truth", key: str = "", *,
              settings: Any = None) -> dict[str, Any]:
    from ..core.config import (
        config_env_status,
        config_truth,
        explain_config,
        get_settings,
        validate_settings,
    )

    root = settings or get_settings()
    action = (action or "truth").strip().lower()
    if action in ("truth", "status", "dashboard"):
        truth = config_truth(root)
        return {"ok": True, "action": "truth", **truth,
                "commands": ["/core", "/core explain llm.provider",
                             "/core env", "/core audit", "/core caps",
                             "nm core truth"]}
    if action == "caps":
        return caps_data()
    if action == "explain":
        if not key:
            return {"ok": False,
                    "error": "usage: explain <dotted.key> e.g. llm.provider",
                    "commands": ["/core explain llm.provider"]}
        return {"ok": True, "action": "explain",
                **explain_config(root, key),
                "commands": ["/core", f"/core explain {key}", "nm core truth"]}
    if action == "env":
        status = config_env_status()
        return {"ok": True, "action": "env",
                "set_mapped": status["set_mapped"],
                "set_direct": status["set_direct"],
                "set_empty": status.get("set_empty", []),
                "ignored": status["ignored"],
                "commands": ["/core env", "/env status", "nm env status"]}
    if action in ("audit", "validate"):
        problems = validate_settings(root)
        status = config_env_status()
        return {"ok": not problems and not status["ignored"],
                "action": "audit", "problems": problems,
                "ignored_env_keys": status["ignored"],
                "empty_env_keys": status.get("set_empty", []),
                "non_default_keys": config_truth(root)["count"],
                "commands": ["/core audit", "/doctor", "nm core audit"]}
    return {"ok": False, "error": f"unknown action {action!r} "
            "(truth|explain|env|audit|caps)",
            "commands": ["/core", "/core explain llm.provider",
                         "/core caps"]}


def context_data(action: str = "budget", text: str = "", *,
                 budget: int = 0, ordering: str = "priority") -> dict[str, Any]:
    from ..context import (
        BUDGET_PROFILES,
        ContextBudget,
        ContextEngine,
        WasteDetector,
        audit_prefix_stability,
    )

    action = (action or "budget").strip().lower()
    if action in ("budget", "profiles", "status"):
        return {"ok": True, "action": "budget",
                "profiles": {name: dict(alloc)
                             for name, alloc in BUDGET_PROFILES.items()},
                "default_total": ContextBudget().total,
                "allocations": dict(ContextBudget().allocations),
                "commands": ["/context", "/context preview",
                             "nm context budget"]}
    if action in ("preview", "build"):
        engine = ContextEngine(
            budget=ContextBudget(total=budget) if budget > 0 else None,
            ordering=ordering if ordering in ("priority", "cache", "rot")
            else "priority")
        built = engine.build(
            system="You are Devon.",
            history=[{"role": "user", "content": text}] if text else [])
        return {"ok": True, "action": action,
                "total_tokens": built.total_tokens,
                "budget": built.budget_total,
                "over_budget": built.over_budget,
                "dropped": list(built.dropped),
                "truncated": list(built.truncated),
                "sections": [s.name for s in built.sections],
                "commands": ["/context preview", "/context waste",
                             "nm context preview"]}
    if action == "waste":
        from ..context.engine import BuiltContext
        from ..context.sections import Section
        section = Section(name="input", content=text or "")
        built = BuiltContext(text=text or "", sections=[section],
                             total_tokens=section.tokens)
        report = WasteDetector().analyze(built)
        return {"ok": True, "action": "waste",
                "total_tokens": built.total_tokens,
                "reclaimable_tokens": report.total_reclaimable,
                "findings": [f"{f.kind}: {f.detail}"
                             for f in report.findings],
                "commands": ["/context waste", "nm context waste"]}
    if action == "cache":
        from ..context.sections import Section
        warnings = audit_prefix_stability(
            [Section(name="system", content=text or "")])
        return {"ok": True, "action": "cache",
                "stable": not warnings,
                "warnings": [str(w) for w in warnings],
                "commands": ["/context cache", "nm context cache"]}
    if action == "compact":
        engine = ContextEngine()
        history = [{"role": "user", "content": line}
                   for line in (text or "").splitlines() if line.strip()]
        compacted = engine.compact_history(history)
        return {"ok": True, "action": "compact",
                "entries_before": len(history),
                "entries_after": len(compacted),
                "commands": ["/context compact", "nm context compact"]}
    return {"ok": False, "error": f"unknown action {action!r} "
            "(budget|preview|build|waste|cache|compact)",
            "commands": ["/context", "nm context budget"]}


def organs_data(action: str = "list", keyword: str = "") -> dict[str, Any]:
    """``/organs`` chat + brain surface, delegating to the meta
    parity query (wave 267); legacy list/find/verify shapes kept.
    Owner-only surface, so the local owner scope applies."""
    from ..meta.query import meta_query

    if not isinstance(action, str) or not isinstance(keyword, str):
        return {"ok": False,
                "error": "action and keyword must be strings",
                "commands": ["/organs", "nm organs list"]}
    action = (action or "list").strip().lower()
    scope = {"tenant_id": "local", "owner_id": "owner",
             "limit": 1000}
    if action in ("list", "status", "dashboard"):
        if keyword:
            out = meta_query("find", keyword=keyword, **scope)
        else:
            out = meta_query("entries", **scope)
        if not out.get("ok"):
            return {"ok": False, "error": out.get("error", "failed"),
                    "commands": ["/organs", "nm organs list"]}
        shown = out["items"] if keyword else [
            e for e in out["items"] if e["status"] != "wired"]
        return {"ok": True, "action": "list",
                "counts": out["counts"], "total": out["total"]
                if not keyword else sum(out["counts"].values()),
                "entries": [{"name": e["name"],
                             "module": e["module"],
                             "status": e["status"],
                             "what": e["what"],
                             "evidence": e["evidence"]}
                            for e in shown],
                "commands": ["/organs", "/organs find context",
                             "/organs verify", "nm organs list"]}
    if action == "find":
        if not keyword:
            return {"ok": False, "error": "usage: find <keyword>",
                    "commands": ["/organs find context"]}
        out = meta_query("find", keyword=keyword, **scope)
        if not out.get("ok"):
            return {"ok": False, "error": out.get("error", "failed"),
                    "commands": ["/organs find context"]}
        return {"ok": True, "action": "find",
                "entries": [{"name": e["name"],
                             "module": e["module"],
                             "status": e["status"],
                             "what": e["what"],
                             "invoke": e["invoke"],
                             "evidence": e["evidence"]}
                            for e in out["items"]],
                "commands": ["/organs", f"/organs find {keyword}",
                             f"nm organs find {keyword}"]}
    if action == "verify":
        out = meta_query("verify", **scope)
        if not out.get("ok"):
            return {"ok": False, "action": "verify",
                    "error": out.get("error", "failed"),
                    "commands": ["/organs verify", "nm organs list"]}
        return {"ok": out["verify_ok"], "action": "verify",
                "verified": out["verified"],
                "problems": out["items"],
                "skipped": [f"{row['name']}: {row['reason']}"
                            for row in out["items"]],
                "commands": ["/organs verify", "nm organs list"]}
    return {"ok": False, "error": "unknown action "
            "(list|find|verify)",
            "commands": ["/organs", "nm organs list"]}

# ── rendering ─────────────────────────────────────────────────────────

def format_core_reply(data: dict[str, Any], *, title: str = "core") -> str:
    lines = [f"╭─ 🧬 {title} ─────────────────────────"]
    if not data.get("ok", True) and data.get("action") not in ("audit",):
        lines.append(f"│ ✗ {data.get('error', 'unknown error')}")
    elif data.get("action") == "truth":
        lines.append(f"│ profile: {data.get('profile')} · "
                     f"home: {data.get('home')}")
        lines.append(f"│ config file: {data.get('config_file') or '(none)'}")
        lines.append(f"│ non-default keys: {data.get('count', 0)}")
        for dotted, info in list((data.get("keys") or {}).items())[:25]:
            lines.append(f"│  {dotted} = {info['value']!r} "
                         f"← {info['source']}")
        if data.get("count", 0) > 25:
            lines.append(f"│  … +{data['count'] - 25} more "
                         "(nm core truth for all)")
    elif data.get("action") == "explain":
        lines.append(f"│ {data.get('key')} = {data.get('value')!r}")
        lines.append(f"│ in effect from: {data.get('source')}")
        for shadow in data.get("shadowed") or []:
            lines.append(f"│  shadowed: {shadow['value']!r} "
                         f"← {shadow['source']}")
    elif data.get("action") == "env":
        lines.append(f"│ mapped set: {len(data.get('set_mapped', []))} · "
                     f"direct set: {len(data.get('set_direct', []))} · "
                     f"empty (not set): {len(data.get('set_empty', []))} · "
                     f"ignored: {len(data.get('ignored', []))}")
        for key in data.get("ignored", [])[:15]:
            lines.append(f"│  ⚠ ignored: {key}")
        for key in data.get("set_empty", [])[:15]:
            lines.append(f"│  ○ empty: {key}")
    elif data.get("action") == "audit":
        problems = data.get("problems") or []
        lines.append(f"│ {'✅ clean' if data.get('ok') else '⛔ problems'} · "
                     f"non-default keys: {data.get('non_default_keys', 0)}")
        for problem in problems:
            lines.append(f"│  ✗ {problem}")
        for key in data.get("ignored_env_keys", [])[:15]:
            lines.append(f"│  ⚠ ignored env: {key}")
        if "unclassified" in data:
            lines.append(f"│ commands: cli {data.get('cli_count')} · "
                         f"chat {data.get('chat_count')} · "
                         f"overlap {data.get('overlap_count')} · "
                         f"unclassified {len(data['unclassified'])}")
            for name in data["unclassified"][:15]:
                lines.append(f"│  ⚠ unclassified: /{name}")
    elif data.get("action") == "caps":
        lines.append(f"│ caps: {data.get('count', 0)} · "
                     f"unlimited: {data.get('unlimited_count', 0)} · "
                     f"protective: {data.get('protective_count', 0)}")
        entries = data.get("caps") or []
        show = cap_value("NM_CORE_CAPS_SHOW", 40)
        shown = entries if is_unlimited(show) else entries[:int(show)]
        for cap in shown:
            state = ("∞ unlimited" if cap.get("unlimited")
                     else f"= {cap.get('current')}")
            prot = " 🛡" if cap.get("protective") else ""
            lines.append(f"│  {cap.get('env_key')} {state}"
                         f" (default {cap.get('default')}){prot}")
            lines.append(f"│      ↳ {cap.get('what')}")
        if len(entries) > len(shown):
            lines.append(f"│  … +{len(entries) - len(shown)} more "
                         "(nm core caps --json for all, or "
                         "NM_CORE_CAPS_SHOW=0 to show all in text)")
        for key in data.get("unavailable", [])[:10]:
            lines.append(f"│  ⚠ unavailable: {key}")
    else:
        for key, value in data.items():
            if key in ("ok", "commands", "action"):
                continue
            lines.append(f"│ {key}: {str(value)[:160]}")
    lines.append("├─ copyable commands ─────────────")
    for command in data.get("commands") or ["/core"]:
        lines.append(f"│ `{command}`")
    lines.append("╰─────────────────────────────────")
    return "\n".join(lines)


def format_context_reply(data: dict[str, Any], *,
                         title: str = "context") -> str:
    lines = [f"╭─ 🪟 {title} ─────────────────────────"]
    if not data.get("ok", True):
        lines.append(f"│ ✗ {data.get('error', 'unknown error')}")
    elif data.get("action") == "budget":
        lines.append(f"│ default budget: {data.get('default_total')} tokens")
        for name, alloc in (data.get("profiles") or {}).items():
            lines.append(f"│  {name}: " + ", ".join(
                f"{k} {v:.0%}" for k, v in alloc.items()))
        alloc = data.get("allocations") or {}
        lines.append("│ allocations: " + ", ".join(
            f"{k} {v:.0%}" for k, v in alloc.items()))
    else:
        for key, value in data.items():
            if key in ("ok", "commands", "action"):
                continue
            lines.append(f"│ {key}: {str(value)[:200]}")
    lines.append("├─ copyable commands ─────────────")
    for command in data.get("commands") or ["/context"]:
        lines.append(f"│ `{command}`")
    lines.append("╰─────────────────────────────────")
    return "\n".join(lines)


def format_organs_reply(data: dict[str, Any], *,
                        title: str = "organs") -> str:
    lines = [f"╭─ 🫀 {title} ─────────────────────────"]
    if not data.get("ok", True) and data.get("action") != "verify":
        lines.append(f"│ ✗ {data.get('error', 'unknown error')}")
    elif data.get("action") == "verify":
        lines.append(f"│ {'✅' if data.get('ok') else '⛔'} "
                     f"{data.get('verified', 0)} verified · "
                     f"{len(data.get('skipped') or [])} skipped")
        for item in (data.get("skipped") or [])[:10]:
            lines.append(f"│  ✗ {item}")
    else:
        counts = data.get("counts") or {}
        if counts:
            lines.append("│ " + " · ".join(
                f"{k}: {v}" for k, v in sorted(counts.items()))
                + f" · total {data.get('total', 0)}")
        for entry in (data.get("entries") or [])[:20]:
            lines.append(f"│  [{entry['status']}] {entry['name']} "
                         f"({entry['module']})")
            if entry.get("evidence"):
                lines.append(f"│      ↳ {entry['evidence']}")
    lines.append("├─ copyable commands ─────────────")
    for command in data.get("commands") or ["/organs"]:
        lines.append(f"│ `{command}`")
    lines.append("╰─────────────────────────────────")
    return "\n".join(lines)


# ── brain tools ───────────────────────────────────────────────────────

def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "core_config",
        description=(
            "Config truth for your own foundations: what configuration "
            "is in effect and why (provenance per key — default, "
            "profile, toml, .env, env, override, stored kv). Actions: "
            "truth (non-default keys), explain <dotted.key>, env "
            "(mapped/direct/empty/ignored env keys), audit, caps "
            "(every registered NM_<AREA>_* cap knob with its live "
            "value, default, and whether it is unlimited). Read-only; "
            "secrets masked."),
        capability=Capability.SYS_CONFIG,
        parameters={
            "action": "str (optional) — truth|explain|env|audit|caps",
            "key": "str (optional) — dotted config key for explain, "
                   "e.g. llm.provider",
        },
        kind="query", confirm=False, needs_brain=False,
        result_protocol="dict_ok",
        examples=["core_config action=truth",
                  "core_config action=explain key=llm.provider",
                  "core_config action=caps"],
    )
    def _core_config(action: str = "truth", key: str = "") -> dict[str, Any]:
        settings = getattr(getattr(registry, "context", None),
                           "settings", None)
        data = core_data(action, key, settings=settings)
        return {**data, "text": format_core_reply(data)}

    @registry.register(
        "context_engine",
        description=(
            "Token-budgeted context assembly inspection: budget "
            "profiles/allocations, preview/build over supplied text, "
            "waste analysis, cache-prefix stability audit, history "
            "compaction. Read-only over caller-supplied text."),
        capability=Capability.DB_READ,
        parameters={
            "action": "str (optional) — budget|preview|build|waste|cache|compact",
            "text": "str (optional) — text/history to analyse",
            "budget": "int (optional) — token budget, 0 = default profile",
            "ordering": "str (optional) — priority|cache|rot",
        },
        kind="query", confirm=False, needs_brain=False,
        result_protocol="dict_ok",
        examples=["context_engine action=budget",
                  "context_engine action=waste text=<prompt>"],
    )
    def _context_engine(action: str = "budget", text: str = "",
                        budget: int = 0,
                        ordering: str = "priority") -> dict[str, Any]:
        data = context_data(action, text, budget=int(budget or 0),
                            ordering=ordering)
        return {**data, "text": format_context_reply(data)}

    @registry.register(
        "organs",
        description=(
            "Meta self-description: the organ catalogue with honest "
            "wired/dormant/partial status and evidence entry points. "
            "Actions: list (non-wired first), find <keyword>, verify "
            "(files+symbols exist). Read-only."),
        capability=Capability.DB_READ,
        parameters={
            "action": "str (optional) — list|find|verify",
            "keyword": "str (optional) — search term for find",
        },
        kind="query", confirm=False, needs_brain=False,
        result_protocol="dict_ok",
        examples=["organs action=list", "organs action=find keyword=context"],
    )
    def _organs(action: str = "list", keyword: str = "") -> dict[str, Any]:
        data = organs_data(action, keyword)
        return {**data, "text": format_organs_reply(data)}
