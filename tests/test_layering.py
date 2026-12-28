"""Architecture enforcement.

ARCHITECTURE.md §1 promises strict layering. A promise nobody checks is a
suggestion. This test parses the AST of every module in the package and fails if
any module imports from a *higher* layer than its own.

Run it after every change; it is what stops a 100k-line codebase from becoming a
cycle of mutual imports.
"""

from __future__ import annotations

import ast
import subprocess
import unittest
from pathlib import Path
from typing import NamedTuple

PACKAGE_ROOT = Path(__file__).resolve().parent.parent / "nomorals"

#: layer index by top-level subpackage. Lower may not import higher.
#: Extended 2026-10-01 to cover every top-level package: unmapped packages
#: used to fall through to SHARED_LAYER (0), which exempted 14 organs from
#: the architecture test entirely.
LAYERS: dict[str, int] = {
    "core": 1,
    "accounts": 2,
    "native": 2,
    "storage": 2,
    "memory": 3,
    "llm": 3,
    # i18n/ is the internationalization organ (Echelon Wave 7): TSV
    # message catalogs as data + locale/plural runtime. L3 beside
    # llm — its bridge touches llm.languages/translation_quality
    # (same layer) and family.locales (unmapped/shared); first
    # consumer is community (L4) rendering group messages.
    "i18n": 3,
    # training/ is the training organ (collect/curate/train/evaluate/
    # promote): the data engines stay L3; the run-composition modules
    # (brain_tools, run_plan) are pinned L5 (slice 113) — they drive
    # the L5 self-improvement pipeline by design, and the tools
    # surface over them (tools.trainruns) is pinned with them.
    "training": 3,
    "cognition": 3,
    # godtier/ is the scorecard studio (wave-2): AST census, imports
    # nothing from the project; L3 beside cognition, consumed by
    # tools (L4) and cmdline surface.
    "godtier": 3,
    # verification/ is the verification studio (wave-2): seeds from
    # docs/AST, ledger under NM_HOME; L3 beside cognition.
    "verification": 3,
    # learning/ is the free-learning organ (wave-3 mapping; shipped
    # unmapped, so test_no_unmapped_packages ran red and the upward
    # scan aborted on it): research composes search.spine (L5) and
    # tools.web (L4), learner composes cognition (L3), tick composes
    # scheduler (L4) — max_imported 5. Importers: agents.partner
    # runtime (L5), tools.autonomy (pinned L5), learn.chat (L4,
    # grandfathered below) and the L4 registry consumers
    # (browser/media/music learn modules) — the registry module
    # itself is pinned L2 in MODULE_PINS (core + storage.db only),
    # which is its true layer. Package L5.
    "learning": 5,
    # profiles/ is the switchable per-person profile organ (wave-3
    # mapping; shipped unmapped): service composes partner.chat_profile
    # (L5) + family (L2), store is a leaf — max_imported 5. Importers:
    # agents (L5), cmdline profile (L7), tools.profile_standalone
    # (pinned L5 below, the composition shape). Package L5.
    "profiles": 5,
    "ta": 3,
    # matching/ is the two-sided stable-matching engine (Gale-Shapley):
    # a leaf engine beside ta, importing only core, used by agents.
    "matching": 3,
    # planning/ is the plan engine: imports memory (L3), imported by the
    # scheduler (L4). Sits with the other L3 engines.
    "planning": 3,
    # security/ is the low-level leak-check organ (dnsleak/netleak):
    # imports only core, imported by tools (L4). L3 per the review brief.
    "security": 3,
    "tools": 4,
    "social": 4,
    "media": 4,
    "media_edit": 4,
    "voice": 4,
    "skills": 4,
    "scheduler": 4,
    "goals": 4,
    # documents/ is the universal document engine (Wave K): a service organ
    # at L4 beside tools — it parses with tools/browser's HTML parser and
    # core/pdf, and reaches only downward.
    "documents": 4,
    # craftlibs/ is the shared library home (lane 113): the ZIP package
    # codec, the two noise engines, the ai-core data model, the PDF
    # primitives and the i18n formatting rung. L4 beside media and
    # documents — it imports core (L1), i18n (L3) and documents.pdfcraft
    # (L4, same layer), and the media organs import it at the same layer.
    "craftlibs": 4,
    # browser/ is the Wave K browser service (sessions/tabs/downloads/
    # screenshots as artifacts): wraps tools/browser's BrowserSession, L4.
    "browser": 4,
    # webgames/ is the owner's browser-automation game driver (Lagos
    # Life wall play, his 2026-11-24 pushes): it drives Playwright
    # directly, the HTTP client and the proxy pool. An L4 service
    # organ beside browser/ — it imports core (L1) downward and
    # tools.proxy_rotate (L4, same layer); nothing in the repo
    # imports it. Unmapped it fell to SHARED_LAYER (0), which made
    # every one of its nomorals imports an upward violation and
    # failed the owner's 2026-11-25 /update at health:_layering
    # (9 pairs, none grandfathered). L4 is the lowest layer
    # satisfying the pin rule (max_imported 4 <= L).
    "webgames": 4,
    # computer/ is Devon's own desktop organ (persistent sessions, the
    # desktop bridge driver protocol, the perceive→act→verify loop): a
    # service organ at L4 beside browser/; it reaches only downward
    # (core) and the brain is injected by the layers above it.
    "computer": 4,
    # hardware/ is the physical-device organ (Azure Kinect sensor
    # bindings, lane 122): a service organ at L4 beside computer/;
    # it imports stdlib + itself only, and the brain/tools above
    # it reach it through probe/device, never the reverse.
    "hardware": 4,
    # maps/ is Devon Atlas (docs 19+21): pack manifests, receipts,
    # coordinate/GeoJSON schemas and the renderer boundary.  A service
    # organ at L4 beside documents/browser; it reaches only downward
    # (core) and sideways to location/ primitives (unmapped, layer 0);
    # agents/tools consume it from above.
    "maps": 4,
    # triggers/ is the event-condition-action automation organ (Wave L):
    # schedule/file/price/message/webhook sources, notify/message/
    # command/mission actions.  An L5 organ beside scheduler/missions —
    # it wraps the scheduler for time-based triggers and reaches only
    # downward/sideways.
    "triggers": 5,
    "agents": 5,
    # capability_ladder/ is the held-out capability proof organ beside
    # agents: imports only core (farm executor), consumed above.
    "capability_ladder": 5,
    "anticipation": 5,
    "tech_radar": 5,
    "polyglot": 5,
    # craft/ is the cooperative foundation (docs 22+23 Stage A): the
    # CraftGraph projection, the universal receipt schema and the
    # capability-level mapping.  An L5 organ beside agents — it
    # projects over agents' records (delegation, run tickets,
    # manifests) and the L4 services below it (skills, goals,
    # storage), and is consumed by the composition layer.
    "craft": 5,
    # codews/ is the Wave K code workspace object (repo/branch/worktree/
    # patch/test/build): an L5 organ beside agents/missions, reusing
    # core/diff and tools/git.
    "codews": 5,
    "context": 5,
    "partner": 5,
    "games": 5,
    "books": 5,
    # files/ is the file class organ (shelves, packs, museum/library
    # connection): an L5 organ beside books/agents. Its imports peak
    # at L5 (books.library, agents.apkforge.project) and its only
    # static importers sit at L5 (agents/partner/runtime) and L7
    # (cmdline) — the registry loads it by dotted name, not by
    # import — so 5 is the one layer that satisfies both directions.
    "files": 5,
    # wisdom/ is the WisdomKeeper esoteric-study organ (corpus/history/
    # practice): an L5 organ beside books/agents, wrapping books.Library
    # for ingest/search and documents/ for parsing. Reaches only downward.
    "wisdom": 5,
    # search/ is the Wave L1 universal federated search (one query across
    # memory/wisdom/books/docs/code/timeline): an L5 organ beside books and
    # wisdom. It reaches only downward — the timeline adapter takes an
    # injected os.Timeline (pinned L2, slice 114) rather than importing it.
    "search": 5,
    "integrations": 5,
    # connectors: service adapters (GitHub first; finance/cards/proxies/
    # commerce queued). Peers of integrations; own their auth + vault creds.
    "connectors": 5,
    # relay/ is the Discord↔GitHub ticket relay (ticket-relay port):
    # it files tickets as GitHub issues through connectors/github
    # (L5, same layer) and posts back through social/chat (L4).
    # L5, peer of agents/connectors.
    "relay": 5,
    # triage/ is the issue triage organ (autocraft port): it mirrors
    # tracked repos' GitHub issues through connectors/github (L5,
    # same layer), judges duplicates/classification through the
    # brain (L3, downward) and posts back through social/chat (L4).
    # L5, peer of relay/connectors.
    "triage": 5,
    # datasci/ is the data-science workspace (pandas datasets, queries,
    # plots as artifacts): a service organ at L4, reaching only downward.
    "datasci": 4,
    # sources/ is the external-software catalogue organ (52-websites
    # site #4, AlternativeTo): records + "alternative to" edges, live
    # fetch merging into a durable catalogue. A service organ at L4
    # beside media — it imports core only, and is consumed by the
    # agency sources registry (L5, pinned) + tools/software (L4) +
    # the partner runtime (L5). Reaches only downward.
    "sources": 4,
    # plugins/ is the plugin package model (manifests, registry, sandboxed
    # loading): a service organ at L4 beside skills, reaching only downward.
    "plugins": 4,
    # ── T1.5: the 18 previously unmapped packages. Each layer satisfies
    # max_imported <= L <= min_importer_layer for the package, verified
    # per-module; the five packages where no single layer satisfies it
    # (autonomy, characters, console, finance, research) get MODULE_PINS
    # below for the modules that break the package layer. ──
    # audio/ is the audio service organ (audiobooks, editing, DSP): imports
    # documents/media_edit/voice (L4), imported by media/voice (L4). L4.
    "audio": 4,
    # characters/ is the character service organ (casting, dialogue,
    # arcs): imported by tools/media (L4). Its match module imports games
    # (L5) and is pinned there; the rest is L4.
    "characters": 4,
    # commerce/ is the commerce service organ: imports social (L4),
    # imported by tools (L4). L4.
    "commerce": 4,
    # community/ is the community/groups service organ: imports tools
    # (L4), imported by agents (L5). L4, peer of social.
    "community": 4,
    # finance/ is the money service organ (budgets, ledger, trading desk):
    # its agent-facing modules (alerts, commands, digest, overview, tools)
    # import agents/connectors (L5) and are pinned there, plus
    # tools/finance pinned L5; the standalone surface composes the L5
    # finance modules (alerts/digest/commands) and the FX engine, so it
    # pins L5 too (slice 117); the ledger-facing remainder is L4,
    # imported by voice/media/tools (L4).
    "finance": 4,
    # learn/ is the learning service organ (courses, tutoring): imports
    # documents/voice (L4), imported by agents (L5). L4.
    "learn": 4,
    # careers/ is the career-pipeline organ (WS2 P4): the owner's job
    # pipeline (applications/stages/next actions) the careers goal
    # class measures. Imports core only; imported by goals providers
    # (L4, same layer) and agents (L5). L4, peer of finance/learn.
    "careers": 4,
    # recruitment/ is the recruiter's organ (B42): per-vacancy
    # independent jobs (own queue/scraper/stats/CV flow), tiering
    # rules, /status board. Imports core only; imported by tools
    # (L4, same layer) and agents (L5). L4, peer of careers.
    "recruitment": 4,
    # studio/ is the Studio extensions organ (craft-extensions
    # port, lane 80): the extension contract (manifest, theme
    # palette, plug-in panels, trust tiers) and the durable store
    # under <home>/studio/extensions/. Imports core only; imported
    # by tools (L4, same layer), api (L7) and agents (L5). L4,
    # peer of media/plugins.
    "studio": 4,
    # wiki/ is the wiki/knowledge organ (craft-wiki port, lane 94):
    # durable pages (slug + frontmatter + markdown body + revision
    # history), wikilinks/backlinks, token search, templates and
    # board export, under <home>/wiki/wiki.json. Imports core only
    # (memory recall and the board export are lazy, inside the
    # functions that need them); imported by tools (L4, same layer)
    # and agents (L5). L4, peer of studio/sources.
    "wiki": 4,
    # legal/ is the legal-aid service organ: imports documents (L4),
    # imported by agents (L5). L4.
    "legal": 4,
    # marketing/ is the marketing service organ (AEO, content, competitor):
    # imports social (L4), imported by agents (L5). L4.
    "marketing": 4,
    # property/ is the property service organ (rental passport, scam
    # checks): imports nothing above L0, imported by agents/triggers (L5).
    # L4, peer of the other service organs.
    "property": 4,
    # research/ is the research service organ (grounded pipeline): imports
    # documents/social (L4), imported by agents/social (L4/L5). Its costs
    # module is imported by llm (L3) and pinned there; the rest is L4.
    "research": 4,
    # vision/ is the vision service organ: imports browser (L4), imported
    # by tools (L4). L4.
    "vision": 4,
    "workspace": 5,
    # visuals/ is the scene-spec organ (Farza/Clicky visual surface,
    # owner link 2026-10-31): the structured scene spec the brain
    # composes + the renderer ladder (live HTML page, PNG snapshot,
    # terminal text). An L5 organ beside agents — it renders through
    # media (L4) and is consumed by the brain tool + the partner
    # runtime (L5). Reaches only downward.
    "visuals": 5,
    # mesh/: phone-to-cloud worker mesh (nodes/heartbeats/task dispatch).
    # L5 organ; wraps storage.queue, reaches only downward.
    "mesh": 5,
    # sync/: multi-device state replication (LWW). L5 organ; owns its store.
    "sync": 5,
    # power/: battery/thermal-aware scheduling. L5 organ; wraps os.resources
    # and storage.queue, reaches only downward.
    "power": 5,
    # stream/: SSE streaming API for dashboards. L5 organ; serves os.timeline
    # events over stdlib HTTP, reaches only downward.
    "stream": 5,
    # hub/: HTTP transport for mesh + sync (multi-device). L5 organ; serves
    # LocalTransport/LocalPeer over stdlib HTTP, reaches only downward.
    "hub": 5,
    # missions sits *with* agents, not above: the dependency is genuinely
    # bidirectional (the runner needs agents; Devon needs the runner), so a
    # strict hierarchy here was fiction.  Peers at the same layer may import
    # each other; the test still forbids either from reaching above L5.
    "missions": 5,
    # autonomy/ is the autonomy organ (presence, weakness, coordinator):
    # imports agents/wisdom (L5), imported by agents (L5) and
    # tools/autonomy — the latter pinned L5 with it. L5.
    "autonomy": 5,
    # health/ is the health organ: imports agents (L5), imported by
    # agents/games (L5). L5.
    "health": 5,
    # travel/ is the travel organ: imports connectors (L5), imported by
    # agents/connectors (L5). L5.
    "travel": 5,
    "tui": 6,
    # console/ is the terminal-UI surface (dashboard, godconsole,
    # commands) — but it sits at L5, not L6/L7: agents/context and
    # agents/partner/runtime (both L5) import console.debug / console,
    # so L6+ would create 2 new violations for a layer its own usage
    # does not support. It imports nothing upward. Its palette is a
    # leaf imported by social/chat (L4) and is pinned there; the rest
    # is L5.
    "console": 5,
    # os is the control plane (may import L1-L6; imported by L7 entry points
    # cli/api; LOWER layers must NEVER import os — integration is via
    # callbacks/events, never upward imports). Three os/ modules are
    # pinned below L6 in MODULE_PINS (slice 114) and the pins, not the
    # package layer, govern them: timeline (L2, a persistence store),
    # resources (L5, the sampler the power organ wraps) and its
    # failure ledger (L1); snapshots/update/launcher/verifiers are
    # pinned L5 as application services (see below).
    "os": 6,
    # system_profile/ is the live host-profile assembly (detected kind
    # from core.profile + GPU/AV + resource sampling + battery/thermal
    # + the new OS/CPU/boot/disk/network detectors). L6 beside os: it
    # composes os.resources (L6) and power (L5) and is consumed by the
    # L7 CLI and the L4 tool surface (the tool import is a
    # grandfathered upward pair — see KNOWN_VIOLATIONS).
    "system_profile": 6,
    "api": 7,
    # builders/ is a package (templates, run/serve/smoke, install, export):
    # the entry-point half (the ``__init__`` re-export surface,
    # ``deliver`` and the run/serve lifecycle) sits at L7 like the
    # other entry-point organs — but the library half is pinned below
    # in MODULE_PINS (slice 115: the entry-point-vs-library split):
    # the five primitives (export/install/run/smoke/style) are L1
    # core-only leaves and the template pipeline (scaffold/verify)
    # is L4, so the L4 tools surface and the L5 partner runtime can
    # import the pipeline directly instead of reaching the L7 package.
    "builders": 7,
    # Wave-5 department packages (single-file modules grown into
    # corporations; package layer = measured import level, entry
    # points ride __main__): builders_proxy imports core only,
    # exporter imports training (L3) -> both L4 tool surfaces;
    # archives L4 / execbox L4 / museum L5 / self_improvement L5
    # match their MODULE_PINS; compat is the L1 leaf; organs_bus
    # the L0 shared leaf imported by nomorals/__init__.
    "builders_proxy": 4,
    "exporter": 4,
    "archives": 4,
    "execbox": 4,
    "museum": 5,
    "self_improvement": 5,
    "compat": 1,
    "organs_bus": 0,
    # toolbirth/ is the tool-birth runtime (Wave 251 slice 1: need
    # ledger, spec gate, receipt chain; imports nothing from the
    # project yet). Later slices compose execbox/skills/verification
    # (L4) into births, so the package is L5 composition; importer
    # api (L7). High-radius layering entry: branch + reviewer + CI.
    "toolbirth": 5,
    # Wave-14: former flat modules grown into department packages;
    # measured layers match their MODULE_PINS (museum_failures
    # imports core only -> L1; tier0_rollback imports nothing and is
    # imported by nomorals/__init__ -> shared L0).
    "museum_failures": 1,
    "tier0_rollback": 0,
    # cmdline/ is the ``nm`` CLI implementation package (Wave H3 split of
    # cli.py): an entry point like cli itself, so L7 — it may import
    # anything, and nothing in the layer stack may import it.
    "cmdline": 7,
    # backup/ is backup orchestration (coordinator/ship/snapshot/verify/
    # protect/report): an L5 service organ beside agents — it imports
    # core (L1), storage (L2), memory (L3), scheduler (L4), and agents
    # (L5, same layer) only. The one builders (L7) import it had
    # (``_split_archive``) moved INTO backup/protect, with builders
    # re-exporting it. Importers: partner runtime (L5) + tests.
    "backup": 5,
    # ── CR-15 (2026-12-09): the 26 previously unmapped packages.
    # Unmapped packages used to fall to SHARED_LAYER (0), which exempted
    # them from the import-direction check entirely. Each layer below
    # satisfies max_imported <= L <= min_importer_layer for the package
    # (measured 2026-12-09 at HEAD e6a9545; see the per-package notes).
    # Data-only organs (library.json + a thin store) sit at L2, the
    # persistence layer; leaves imported by L3+ sit at their true level.
    # agency/ is the composition organ: its pinned modules (wiring,
    # sources_registry, __init__) are L5; the leaf modules it is
    # imported from below for (sourcehealth, adequacy) are pinned
    # below — see MODULE_PINS.
    "agency": 5,
    # anime/ renders anime surfaces through social/chat (L4). L4.
    "anime": 4,
    # assets/ is a data-only organ (library.json). L2.
    "assets": 2,
    # commitments/ is a data-only organ (library.json + ledger). L2.
    # Its service module composes the L3 planning engine (the ledger
    # is projected into the world graph) and is pinned there (slice
    # 111); the ledger stays L2.
    "commitments": 2,
    # decisions/ is a data-only organ (library.json + journal). L2.
    # Its service module runs what-if comparisons through the L3
    # planning engine and is pinned there (slice 111); the journal
    # and RFC store stay L2.
    "decisions": 2,
    # family/ is a data-only organ (library.json + registry). L2.
    "family": 2,
    # focus/ is a data-only organ (library.json + records). L2.
    "focus": 2,
    # household/ is a data-only organ (imports family, L2). L2.
    "household": 2,
    # identity/ is the identity organ: its chat module imports core
    # (L1) only; imported by the partner runtime (L5). L1.
    "identity": 1,
    # immune/ is the self-policing organ: imports nothing above L0,
    # imported by agents/tools (L5). L5.
    "immune": 5,
    # impossible/ is the impossible-goals organ: imports nothing above
    # L0, imported by agents/tools (L5). L5.
    "impossible": 5,
    # legacy/ is a data-only organ. L2.
    "legacy": 2,
    # life/ is a data-only organ. L2.
    "life": 2,
    # location/ is the location-primitive organ (imported by maps L4
    # and agents L5). L2.
    "location": 2,
    # meta/ is a data-only organ (dormant inventory). L2.
    "meta": 2,
    # music/ is the universal music system: imports media/media_edit/
    # social/audio/music_sources (all L4) and llm (L3); imported by
    # media/community/tools (L4) and agents (L5). Its search/download
    # modules reach up into connectors (L5) for Spotify/SoundCloud —
    # grandfathered below with a repair-by date. L4. (Mapped
    # 2026-12-12 stale-numbers audit: it shipped unmapped, so
    # test_no_unmapped_packages ran red and ARCHITECTURE's package
    # count was stale.)
    "music": 4,
    # music_sources/ is the music-source registry organ: imports media
    # (L4) and storage (L2); imported by tools (L4) and agents (L5). L4.
    "music_sources": 4,
    # offline/ is the offline-host organ, imported by agents (L5). L4.
    "offline": 4,
    # people/ is a data-only organ (library.json). L2.
    "people": 2,
    # preferences/ is a data-only organ (library.json). L2. Its
    # service module learns from the L3 cognition representation
    # ledger and is pinned there (slice 111); the store stays L2.
    "preferences": 2,
    # publicface/ is a data-only organ (imported by shows, L2). L2.
    "publicface": 2,
    # pulses/ is a data-only organ (imported by media L4). L2.
    "pulses": 2,
    # retrieval/ is the second retrieval stack (spine): cognition
    # adjacent, imports nothing above L0. L3.
    "retrieval": 3,
    # reviews/ is a data-only organ (imports commitments/decisions/
    # focus, all L2). L2.
    "reviews": 2,
    # scam/ is a data-only organ (imported by property L4). L2.
    "scam": 2,
    # shows/ is a data-only organ (imports publicface, L2). L2.
    "shows": 2,
    # web/ is the web surface organ, imported by agents (L5). L4.
    "web": 4,
    # Wave-25 chat-surface departments (stickers/themes/audiosticker/
    # birthdays/richmsg): each imports nothing from nomorals (relative
    # imports only, measured 2026-12-23) and nothing imports them yet
    # outside tests. L4 beside social/media/community — the chat
    # surface (social, L4) must be able to consume them same-layer;
    # at L5 every surface import would be upward. Birthdays is the
    # consent-first reminder/banner organ (scheduler-adjacent, L4
    # peer of community); the rest are media/chat-form departments.
    "stickers": 4,
    "themes": 4,
    "audiosticker": 4,
    "birthdays": 4,
    "richmsg": 4,
    "arena": 4,
    "platform_gaps": 4,
    "designux": 4,
    "device_takeover": 4,
    # Wave-56 browser fleet: stdlib-only standalone department,
    # imports nothing from nomorals; L4 beside device_takeover so
    # chat/browser surfaces can consume it same-layer.
    "browser_fleet": 4,
}

#: Modules that sit outside the layer stack and may be imported by anything.
SHARED = {"version", "compat"}
SHARED_LAYER = 0

#: Top-level entry points live at the highest layer.
#: Wave-5: former dev-tool entry modules are now department
#: packages at their measured layers (LAYERS/MODULE_PINS), with
#: __main__ entry points; nothing stays L7 by name alone.
TOP_LEVEL_LAYER = {
    "cli": 7,
    "__main__": 7,
}

#: Per-module layer pins.  The package is sometimes too coarse a unit: a few
#: modules are leaves or low-level adapters that happen to live inside a
#: higher-level package.  A pin declares the module's *true* layer; both the
#: module's own imports and other modules' imports of it are checked against
#: the pin.  Pins are checked by longest dotted-prefix match.
MODULE_PINS: dict[str, int] = {
    # Unmapped top-level modules (CR-15, 2026-12-10): single .py files
    # under nomorals/, not packages — they keep SHARED_LAYER in
    # module_layer, but layer_of_dotted needs a real layer for them
    # when another module imports them by dotted name. Measured:
    # organs imports nothing (importers L4+); museum imports L5
    # (agents.apkforge.museum) and is imported from L7 cmdline;
    # museum_failures imports core only; version imports nothing
    # (importers L4/L6); compat imports nothing; organs_bus imports
    # tier0_rollback only and is itself imported by nomorals/__init__
    # (layer 0), so both sit at SHARED_LAYER (0) — anything higher
    # would make __init__ -> organs_bus an upward import.
    "nomorals.organs": 1,            # leaf event bus (imports only the
    # L1 knob leaf, autonomy.knobs — slice 110: the "imports nothing"
    # fact was stale since the 2026-12-12 agents-cognition merge wired
    # configure_organ_bus to knob_str; the L1 layer itself stands)
    # Entry-point modules that are also libraries (TOP_LEVEL_LAYER
    # keeps them at 7 as entry points; the pin is the level importers
    # see, measured from what they actually import):
    # museum imports agents.apkforge.museum (L5); archives imports
    # tools.filesystem (L4) and is imported by L2 storage (grand-
    # fathered below, not re-layered); execbox imports tools.* (L4);
    # self_improvement imports missions (L5).
    "nomorals.museum": 5,            # entry point + library (imports L5)
    "nomorals.archives": 4,          # entry point + library (imports L4)
    "nomorals.execbox": 4,           # entry point + library (imports L4)
    "nomorals.self_improvement": 5,  # entry point + library (imports L5)
    # agency.failures imports core only, but lives in the L5 agency
    # package; its true layer is 1 (imported by the L3/L4 pins above).
    "nomorals.agency.failures": 1,
    # Slice 110: autonomy.knobs is a stdlib-only leaf (70 lines: os +
    # typing; knob/knob_int/knob_float/knob_str/settings_of) living in
    # the L5 autonomy package — the package layer is too coarse a unit
    # for it, the same shape as agents.kg / agency.failures /
    # scheduler.recurrence / research.costs. Its importers span L1
    # (organs) to L5, so L1 is the unique layer satisfying
    # max_imported (0) <= 1 <= min_importer (1, organs). Pinning it
    # here resolves the organs.py:133 and agency/sourcehealth.py:385
    # contradictions: both imports are genuine (configure_organ_bus
    # binds mode/path from settings; SourceHealth reads its three
    # threshold knobs, 0 = unlimited) and no lower-layer knob accessor
    # exists in core to re-point them to. The resolver was created
    # with the imports in the 2026-12-12 agents-cognition merge; the
    # organs and sourcehealth pins (2026-12-10) predate it.
    "nomorals.autonomy.knobs": 1,
    "nomorals.museum_failures": 1,   # leaf (core only)
    # Wave 63: bridge release-artifact provisioning — stdlib +
    # core (L1) at module level, but its build legs lazily compose
    # the L4 builders (social.chat whatsapp rebuild, computer
    # provision), and its importers are those same L4 organs plus
    # social pairing; max_imported 4 <= L <= min_importer 4, so L4
    # is its true layer.
    "nomorals.bridge_artifacts": 4,  # L4 composition (build legs)
    "nomorals.version": 1,           # leaf (imports nothing)
    "nomorals.compat": 1,            # leaf (imports nothing)
    "nomorals.organs_bus": 0,        # shared leaf (imported by __init__)
    "nomorals.tier0_rollback": 0,    # shared leaf (imports nothing)
    # Leaf stores/services: import core only, despite living in agents/.
    "nomorals.agents.kg": 1,            # knowledge-graph store (core/cookies writes to it)
    # L2 persistence-backed services: they persist via storage.kv (L2),
    # so L1 was a mis-pin — their true layer is L2 (imports: core L1 +
    # storage L2 only; all importers are L4+). Injecting a store into
    # their 5+ call sites would buy the same invariant at far higher
    # churn; the pin states the true dependency level.
    "nomorals.agents.power": 2,         # power-mode lookup (tools/sandbox_code reads it)
    "nomorals.agents.osint_graph": 2,   # identity graph (tools/decoder reads it)
    # Keyless OSINT fetch leaves: stdlib + core only, no account,
    # no session — the public t.me page rung and the wa.me /
    # fragment / t.me/s pivot organ.  tools/osint_people reads
    # them for its live phone pivots and agents/partner reads
    # them for /lookup, so their true layer is L2, not L5.
    "nomorals.agents.osint_tme": 2,     # public t.me page (tools/osint_people reads it)
    "nomorals.agents.osint_pivots": 2,  # wa.me/fragment/preview pivots (tools + agents read it)
    # Short-form publishers are connector subclasses/adapters (MetaPublisher
    # subclasses InstagramConnector, YouTubePublisher subclasses
    # YouTubeConnector) — genuinely L5 application services on connectors,
    # not L4 media helpers. The whole package is pinned so the intra-package
    # imports (incl. the lazy __getattr__ in __init__) stay same-layer.
    # Importers: cmdline shorts (L7) + partner runtime_media ledger (L5).
    "nomorals.media.contentops.publish": 5,
    "nomorals.media.contentops.publish.ledger": 5,
    "nomorals.media.contentops.publish.meta": 5,
    "nomorals.media.contentops.publish.youtube": 5,
    "nomorals.media.contentops.publish.tiktok": 5,
    "nomorals.media.contentops.publish.x": 5,
    # Agent-composed tool modules: they compose agents/games/connectors/
    # integrations (L5) into tool surfaces — they ARE the L5 composition
    # layer, not L4 foundation tools. The pins ARE the foundation-vs-
    # composition split, enforced by the test. Their imports are all
    # <= L5; the only static importer is cmdline trade (L7, downward).
    "nomorals.tools.museum": 5,
    "nomorals.finance.department": 5,
    "nomorals.finance.__main__": 5,  # wave-11 standalone entry composes department  # wave-11 corporation composes L5 finance modules
    "nomorals.tools.craft_department": 5,  # wave-11 surface -> craft (L5)
    "nomorals.tools.integrations_department": 5,  # wave-11 -> integrations (L5)
    "nomorals.tools.workspace_department": 5,  # wave-11 -> workspace (L5)      # wave-5 surface -> museum (L5)
    "nomorals.tools.self_improvement": 5,  # wave-5 surface -> self_improvement (L5)
    "nomorals.bench": 7,
    "nomorals.tools.bench": 7,       # wave-13 surface -> bench (L7)
    "nomorals.tools.tui": 6,         # wave-14 surface -> tui (L6)
    "nomorals.tools.books_department": 5,  # wave-13 surface -> books (L5)
    "nomorals.tools.hub_department": 5,    # wave-13 surface -> hub (L5)             # wave-13: surface QA corporation; department_speed_proofs drive core/tools/agents/media real paths
    "nomorals.tools.deals": 5,       # -> integrations.naija_deals
    "nomorals.tools.smarthome": 5,   # -> integrations.smarthome_integration
    "nomorals.tools.gameplayer": 5,  # -> games.player.session
    "nomorals.tools.games": 5,       # -> games.*
    "nomorals.tools.pulses": 5,      # wave-14M pin: -> agents.morning_pulse (owner-edit truth)
    "nomorals.tools.services": 5,    # -> connectors.registry
    "nomorals.tools.trading": 5,     # -> connectors.* + agents.financial_expert
    "nomorals.tools.braineval": 5,   # tool surface over agents.braineval (the eval-pack engine)
    # SongRecon lane: tools.songrecon is a tool surface over the L5
    # AudD connector (connectors.audd.open_audd) + the L4 recognition
    # pipeline (audio.songrecon) — agent-composed, same shape as
    # tools.services; the registry loads it dynamically by dotted
    # name, never by static import (its only static importers are
    # tests).
    "nomorals.tools.songrecon": 5,
    # MoneyPrinterTurbo lane: tools.shorts is a tool surface over the
    # L4 shorts factory (media.contentops.factory) + the L5 publisher
    # organ (agents.shorts_publisher.publish_video) — agent-composed,
    # same shape as tools.songrecon; the registry loads it dynamically
    # by dotted name, never by static import.
    "nomorals.tools.shorts": 5,
    # LiveKit Agents lane: tools.voice_live is a tool surface over the
    # L5 tool-loop organ (agents.partner.tool_loop) — agent mode runs
    # each live-call turn through the real ReAct loop, and face watch
    # composes the L4 facemesh rung. Same shape as tools.braineval;
    # the registry loads it dynamically by dotted name, never by
    # static import (its only static importers are tests).
    "nomorals.tools.voice_live": 5,
    # VoiceStudio lane: tools.voicestudio is a tool surface over the
    # L4 VoiceStudio client organ (voice.voicestudio) — the AGPL
    # backend is an external process, driven over its local HTTP API;
    # the registry loads it dynamically by dotted name, never by
    # static import (its only static importers are tests).
    "nomorals.tools.voicestudio": 5,
    # T1.6 (pass #96): the foundation-vs-composition split completed for
    # the remaining agent-composed tool modules. Each is a tool *surface*
    # over an L5 organ — it composes that organ the way tools.deals
    # composes integrations.naija_deals — and none has a static importer
    # below L5 (the registry loads tool modules by name at runtime).
    "nomorals.tools.agents": 5,        # agent-tool bridge -> agents.*
    "nomorals.tools.a2a_client": 5,    # A2A client -> agents.identities
    "nomorals.tools.fleet": 5,         # fleet tool surface -> agents.fleet
    "nomorals.tools.control": 5,       # tool surface over hub.control (the F3 control plane)
    "nomorals.tools.code_executor": 5, # plan executor -> agents.coding
    "nomorals.tools.edit_loop": 5,     # coding edit engine (agents.coding composes it)
    "nomorals.tools.decoder_agent": 5, # tool over agents.decoder/context
    "nomorals.tools.map": 5,         # tool surface over agents.map (Atlas)
    "nomorals.tools.weather": 5,       # tool surface over agents.weather
    "nomorals.tools.faith": 5,         # prayer/quran surface over agents.weather geocode
    "nomorals.tools.quran": 5,         # quran composition surface over tools.faith (wave-93 shape)
    "nomorals.tools.streaming": 5,     # streaming surface over TVMaze/Archive rungs
    "nomorals.tools.temp_comms": 5,    # tempmail/tempnumber surface over mail rungs + accounts.temp_sms
    "nomorals.tools.sports": 5,        # sports surface over ESPN/TheSportsDB rungs
    "nomorals.tools.plain_word": 5,  # plain-word intent compiler over registry/graph declarations
    "nomorals.tools.search_everything": 5,  # federated search Devon surface over search/retrieval organs
    "nomorals.tools.verification_fabric": 5,  # proof harness over registry tools; lazy registry/policy imports downward
    "nomorals.tools.team_os": 5,       # agent-society claims/roles/debate/merge-train over local store
    "nomorals.tools.scene_kernel": 5,  # world-rendering scene kernel, local deterministic simulation only
    "nomorals.tools.expansion_planner": 5,  # universal expansion planner, local planning receipts only
    "nomorals.tools.agent_society": 5,  # society receipts surface, pure stdlib, no static importers below L5
    "nomorals.tools.self_evolving_dev": 5,  # gap/experiment/proposal/evaluator organ, deterministic local
    "nomorals.tools.universal_devon": 5,  # Universal God Devon verification organ, local receipts only
    "nomorals.tools.space_observatory": 5,    # space surface over CelesTrak/LaunchLibrary/JPL/SWPC/ExoplanetArchive rungs
    "nomorals.tools.card_arena": 5,    # card-game surface over AniList catalog rung + local store
    "nomorals.tools.composition": 5,   # planner surface over graph declarations + live registry
    "nomorals.tools.planetary_observatory": 5,  # Earth-systems surface over USGS/Open-Meteo/GBIF rungs
    "nomorals.tools.living_economy": 5,  # Devon Living Economy surface over market rungs + local store
    "nomorals.tools.devon_canary": 5,  # judge-sabotage canary surface over local sealed-artifact store
    "nomorals.tools.devon_agent": 5,  # personal-agent surface over owner store + GitHub connector
    "nomorals.tools.route_place_chem": 5,    # routing/places/chemistry surface over OSM/OSRM/PubChem rungs + local tables
    "nomorals.tools.partial_parity": 5,  # surface/formats parity surface over public package rungs
    "nomorals.tools.living_world": 5,  # Wave-4 living-world surface over local persistent store
    "nomorals.tools.creativity_chain": 5,  # deterministic local invention/evolution/conversion organ
    "nomorals.tools.ocean_food": 5,    # ocean/tide/ephemeris/food surface over marine/NOAA/MealDB/OFF rungs
    "nomorals.tools.workspace": 5,     # tool surface over workspace/goals/projects
    # Slice 116: tools.stream is a tool surface over the L5 stream
    # organ — it IS the production caller for both stream clients
    # (its own docstring: "This tool is the production caller for
    # both clients"), orchestrating DashboardClient + the SSE phone
    # client + the _poll knobs across its four actions
    # (status/dashboard/events/watch). Same shape as tools.deals
    # above: a genuine L5 composition, not an L4 foundation tool.
    # max_imported 5 (stream._poll :106, dashboard_client :130/:185,
    # phone_client :69/:177; core L1 + os.timeline L2 otherwise);
    # its only static importer is cmdline.commands.stream (L7, :116
    # — the `nm stream` CLI; the tools registry loads it dynamically
    # by dotted name, never by static import), so 5 <= 5 <= 7
    # satisfies the pin rule. The full scan with this pin applied
    # removes exactly the 5 stream lines and adds zero new
    # violations (simulated before editing,
    # ~/workspace/cap-sweep-scratch/s116/simulate.py: 55 -> 50).
    # The stream organ itself stays L5: pinning its clients down
    # was considered and rejected (see git history)
    # — they are the organ's grant-enforcing clients, not leaves.
    "nomorals.tools.stream": 5,
    # Slice 118: tools/core_surfaces is the self-inspection surface
    # over the L5 context organ — its context_engine tool composes
    # ContextEngine/ContextBudget/BUDGET_PROFILES (budget/preview/
    # build/compact), Section + BuiltContext + WasteDetector (waste)
    # and Section + audit_prefix_stability (cache) across its
    # actions. Same shape as tools.stream above: a genuine L5
    # composition, not an L4 foundation tool. max_imported 5 (the
    # context organ :508/:538/:539/:551; core L1 + media.caps L4 +
    # meta L2 otherwise); its only static importers are
    # agents/partner/runtime_meta (L5 — it imports core_data,
    # context_data and organs_data for the partner runtime's meta
    # surface) and cmdline.commands.core_surfaces (L7, the `nm core`
    # / `nm context` CLI), so 5 <= 5 <= 5 satisfies the pin rule.
    # The full scan with this pin applied removes exactly the 4
    # core_surfaces lines and adds zero new violations (simulated
    # before editing, ~/workspace/cap-sweep-scratch/s118/simulate.py:
    # 45 -> 41). The context organ itself stays L5: pinning its
    # modules down was tested and rejected (see
    # git history) — the straight chain adds 2 new
    # violations (snapshots/waste -> engine), and the extended chain
    # (7 pins + the LAYERS entry) re-layers the whole organ across
    # L1/L4 for a 4-line fix, mis-stating what the organ is.
    "nomorals.tools.core_surfaces": 5,
    # Slice 119: tools/craft is the craft cooperative board tool over
    # the L5 craft organ — it IS the board surface (its own docstring:
    # "the craft cooperative board for Devon herself"): board/coverage
    # compose coverage_report + render_board/render_coverage from the
    # craft package, status composes capability_status +
    # render_capability_status, intake composes compose_for_goal from
    # craft.run + coverage_report from craft.coverage, and run composes
    # run_goal from craft.run. Same shape as tools.stream above: a
    # genuine L5 composition, not an L4 foundation tool.
    # max_imported 5 (craft.temporary :19, the craft package :33,
    # craft.run :41, craft.coverage :101; core.policy L1 +
    # skills.filebook L4 otherwise); it has NO production static
    # importer at all — the tools registry loads it dynamically by
    # dotted name (registry.py:3628 "craft"), and the `nm craft` CLI
    # (cmdline/commands/craft.py) imports the craft organ directly,
    # never the tool — so 5 <= 5 <= (no importer) satisfies the pin
    # rule. The full scan with this pin applied removes exactly the 4
    # craft lines and adds zero new violations (simulated before
    # editing, ~/workspace/cap-sweep-scratch/s119/simulate.py:
    # 41 -> 37). The craft organ itself stays L5: pinning it down was
    # tested and rejected (see git history) — the
    # straight chain (package + coverage/temporary/run -> L4) ADDS 15
    # new violations (craft/composer, coverage, graph, pilots, run and
    # temporary all import agents.delegation / agents.manifests /
    # agents.role_contracts / missions.mission at L5), because the
    # organ composes the L5 delegation/mission organs, not leaves.
    "nomorals.tools.craft": 5,
    # Slice 120: tools/sync is the brain's handle on multi-device
    # replication over the L5 sync organ (its own docstring: "the
    # brain's handle on multi-device replication") — status/keys/get/
    # put/delete/push/pull/both/preview/history/gc/digest/peer/ns
    # compose build_session + the surface ops from the sync package,
    # publish/apply compose publish_from_context/apply_to_context
    # from sync.producers, auto composes start/stop_autosync +
    # autosync_stats from sync.jobs, and the __sync_tick__ scheduler
    # tick registers under SYNC_TOOL from sync.jobs. Same shape as
    # tools.stream above: a genuine L5 composition, not an L4
    # foundation tool. max_imported 5 (the sync package :21/:22/:23,
    # sync.jobs :24; core.policy L1 otherwise); it has NO production
    # static importer at all — the tools registry loads it
    # dynamically by dotted name (registry.py:3610 "sync"), and the
    # `nm sync` CLI (cmdline/commands/sync.py) imports the sync organ
    # directly, never the tool — so 5 <= 5 <= (no importer) satisfies
    # the pin rule. The full scan with this pin applied removes
    # exactly the 4 sync lines and adds zero new violations
    # (simulated before editing,
    # ~/workspace/cap-sweep-scratch/s120/simulate.py: 37 -> 33). The
    # sync organ itself stays L5: pinning it down was simulated and
    # is mechanically clean (37 -> 33, 0 added — the organ imports
    # nothing above L4 once pinned, unlike craft's +15), but it is
    # rejected on role (see git history): sync is a
    # declared L5 organ (LAYERS: "multi-device state replication
    # (LWW). L5 organ; owns its store"), peer of stream/power/hub/
    # mesh at L5, consumed from L5 (the partner runtime imports
    # sync.jobs/surface) and L7 (the CLI) — re-layering all 12 of
    # its modules to L4 to fix 4 lines in one tool mis-states what
    # the organ is, for a fix the 1-pin composition statement
    # already makes.
    "nomorals.tools.sync": 5,
    # Slice 121: tools/federated_search is the brain's handle on
    # federated search + the retrieval spine over the L5 search /
    # books / wisdom organs (its own docstring: "Brain tools for
    # federated search + the retrieval spine") — federated_search
    # composes federated_search() from search.federated (one query
    # across all sources, fused), search_status composes
    # search_status() from search.status (honest backend report),
    # and retrieve composes Library from books.library + CanonCorpus
    # from wisdom.corpus through the L3 retrieval spine
    # (adapt_library / adapt_corpus). Same shape as tools.stream
    # above: a genuine L5 composition, not an L4 foundation tool —
    # all four legs are composition calls, not mechanical reaches:
    # each consumed name is defined only in its L5 organ
    # (federated_search in search/federated.py:308, search_status
    # in search/status.py:77, Library in books/library.py:777,
    # CanonCorpus in wisdom/corpus.py:298) and has no lower-layer
    # home. max_imported 5 (search.federated :44, search.status
    # :64, books.library :88, wisdom.corpus :94; core.policy L1 +
    # retrieval.spine L3 otherwise); it has NO production static
    # importer at all — the tools registry loads it dynamically by
    # dotted name (registry.py:3553 "federated_search"), and the
    # `nm search` CLI (cmdline/commands/search.py) imports the
    # search organ directly, never the tool — so 5 <= 5 <= (no
    # importer) satisfies the pin rule. The full scan with this pin
    # applied removes exactly the 4 federated_search lines and adds
    # zero new violations (simulated before editing,
    # ~/workspace/cap-sweep-scratch/s121/simulate_all.py,
    # scenario A: 33 -> 29). The four organs stay L5: pinning the
    # targets down was simulated per leg and as a group and fails
    # mechanically every time (see git history) —
    # the 4-module chain adds 18 (33 -> 47), the 3-organ chain
    # adds 9 (33 -> 38), and each single-leg pin adds 2-8 — every
    # target composes its own L5 organ, so pinning any of them
    # down strands its intra-organ imports.
    "nomorals.tools.federated_search": 5,
    # Slice 122: tools/power is the brain's handle on
    # battery/thermal-aware scheduling over the L5 power organ (its
    # own docstring: "Power: battery/thermal-aware scheduling, as a
    # brain tool" / "A thin surface over nomorals.power") — status
    # composes PowerMonitor from power.monitor + power_config() from
    # power.config, scheduler/enqueue/poll/complete/fail/deferred/
    # ledger compose shared_scheduler() + scheduler_kwargs() from
    # power.jobs/power.config, and tick composes
    # run_power_tick_once() from power.jobs. Same shape as
    # tools.stream above: a genuine L5 composition, not an L4
    # foundation tool — all three legs are composition calls, not
    # mechanical reaches: each consumed name is defined only in its
    # L5 power module (power_config/scheduler_kwargs in
    # power/config.py:78/:112, run_power_tick_once/shared_scheduler
    # in power/jobs.py:143/:94, PowerMonitor in
    # power/monitor.py:429) and has no lower-layer home.
    # max_imported 5 (power.config :33, power.jobs :34,
    # power.monitor :35; core.policy L1 otherwise). Unlike the
    # stream/sync/craft/federated_search pins it DOES have static
    # importers — but both sit at or above L5, so the pin rule
    # still holds exactly: agents/partner/runtime_hardware_mesh
    # (L5, :628, lazy power_sync import inside the /powerplan
    # handler) and cmdline/commands/power (L7, :79, lazy power_sync
    # import inside _power_scheduler), plus the tools registry
    # loads it dynamically by dotted name (registry.py:3549
    # "power") — so 5 <= 5 <= 5 satisfies the pin rule. The full
    # scan with this pin applied removes exactly the 3 power lines
    # and adds zero new violations (simulated before editing,
    # ~/workspace/cap-sweep-scratch/s122/simulate_all.py,
    # scenario A: 29 -> 26). The power organ itself stays L5:
    # pinning the targets down was simulated per leg and as a group
    # and fails mechanically in every variant that fixes more than
    # one leg (see git history) — the 3-module
    # chain adds 4 (29 -> 30), the organ chain adds 1 (29 -> 27),
    # jobs alone adds 5, monitor alone adds 1; only power.config
    # alone is mechanically clean (29 -> 28) and it fixes just one
    # leg, so it is rejected on role (an organ leaf stays with its
    # organ; the single composer pin already covers that line).
    "nomorals.tools.power": 5,
    # Slice 123: legal/tools is the brain tool over the L5 agents
    # notifier organ — its two scheduler tick tools exist only to
    # publish Notifier notes (portfolio obligations due, regulatory
    # changes), composing Notifier(context) with
    # run_portfolio_tick_once / run_regulatory_tick_once from
    # legal.jobs. Same shape as tools.stream above: a genuine L5
    # composition, not an L4 foundation tool — both legs are
    # composition calls, not mechanical reaches: Notifier is defined
    # only in agents/notifier.py:534 and has no lower-layer home.
    # max_imported 5 (agents.notifier :93/:115; core.policy L1 +
    # legal.jobs/legal.chat L4 otherwise); it has NO production
    # static importer at all — the tools registry loads it
    # dynamically by dotted name (registry.py:3835, import_module
    # "nomorals.legal.tools") — so 5 <= 5 <= (no importer)
    # satisfies the pin rule. The full scan with this pin applied
    # removes exactly the 2 legal lines and adds zero new
    # violations (simulated before editing,
    # ~/workspace/cap-sweep-scratch/s123/simulate_all.py,
    # scenario A1: 26 -> 24). The notifier organ itself stays L5:
    # pinning it down was simulated and fails mechanically (see
    # git history) — the single-module chain adds
    # 21 (26 -> 44), the organ chain adds 510 (26 -> 526).
    "nomorals.legal.tools": 5,
    # Slice 123: tools/identity_standalone is the brain front door
    # over the L1 identity organ plus the expiry-reminder tick whose
    # job is pinging the owner through the L5 agents notifier organ
    # (Notifier(context) with run_identity_expiry_tick_once from
    # identity.service). Same shape as legal/tools above: a genuine
    # L5 composition, not an L4 foundation tool — the leg is a
    # composition call, not a mechanical reach: Notifier is defined
    # only in agents/notifier.py:534 and has no lower-layer home.
    # max_imported 5 (agents.notifier :187; core.policy L1 +
    # identity.service L1 otherwise); its only static importer is
    # cmdline/commands/iddocs.py (L7, :41, the `nm iddocs` CLI,
    # which imports handle_iddocs), plus the tools registry loads
    # it dynamically by dotted name (registry.py:3658
    # "identity_standalone") — so 5 <= 5 <= 7 satisfies the pin
    # rule. The full scan with both slice-123 pins applied removes
    # exactly the 3 notifier lines and adds zero new violations
    # (simulated before editing,
    # ~/workspace/cap-sweep-scratch/s123/simulate_all.py,
    # scenario A: 26 -> 23).
    "nomorals.tools.identity_standalone": 5,
    # Wave-3: learning.registry is the learned-module registry store
    # (core.ids/logging + storage.db only — true layer L2) living in
    # the L5 learning package; its L4 consumers (browser.learn,
    # media.edit_engine.learn, music.learn) register modules into it
    # without reaching up into the L5 learner/research composition.
    "nomorals.learning.registry": 2,
    # Wave-3: tools.profile_standalone is the brain front door over
    # the L5 profiles organ (ProfileService) — the T1.6 composition
    # shape; the registry loads it dynamically by dotted name.
    "nomorals.tools.profile_standalone": 5,
    # Wave-3: learning.config is a stdlib-only leaf (unlimited-default
    # knobs) in the L5 learning package; the L2 registry reads it.
    "nomorals.learning.config": 1,
    # Wave-3 composition tool surfaces over L5 organs (T1.6 shape,
    # registry-loaded by dotted name, no static importer below L5):
    # deep_eval over agents.deep_eval (wave-2 studio), redteam over
    # agents.redteam, osint_people over agents.phone_osint,
    # provisioning_registry over books.literary_house.
    "nomorals.tools.deep_eval": 5,
    "nomorals.tools.redteam": 5,
    "nomorals.tools.osint_people": 5,
    "nomorals.tools.provisioning_registry": 5,
    # Slice 124: tools/ta is the TA brain tool surface over the L3 ta
    # organ (indicators/strategies/signals/risk/regime/pipeline/meta)
    # plus the L5 financial-expert organ and the L5 trading tool — it
    # IS Devon's direct front door to nomorals.ta (its own docstring:
    # "TA brain tools: Devon's direct front door to nomorals.ta").
    # Same shape as tools.stream above: a genuine L5 composition, not
    # an L4 foundation tool — both legs are composition calls, not
    # mechanical reaches. The :135 leg (ta_backtest) delegates the run
    # to FinancialExpert — "this tool adds the evidence write and the
    # decay-weighted history, nothing else" — and FinancialExpert is
    # defined only in agents/financial_expert.py:426, with no
    # lower-layer home. The :903 leg (ta_status) reads the live gates
    # through the trading tool's own private helpers
    # (_trading_settings/_valid_unlock/_daily_live_loss_pct/
    # _error_count, defined only in tools/trading.py:86/:155/:172/
    # :263) by explicit design — the module docstring: "Live trading
    # stays gated exactly where it was (tools/trading.py's gates...) —
    # these tools never bypass, weaken, or re-implement those gates"
    # — so the status can never drift from the gates that guard live
    # orders. max_imported 5 (agents.financial_expert :135,
    # tools.trading :903; core L1 + ta L3 + integrations/accounts L2
    # otherwise); it has NO production static importer at all — the
    # tools registry loads it dynamically by dotted name
    # (registry.py:3636 "ta") — so 5 <= 5 <= (no importer) satisfies
    # the pin rule. The full scan with this pin applied removes
    # exactly the 2 ta lines and adds zero new violations (simulated
    # before editing, ~/workspace/cap-sweep-scratch/s124/
    # simulate_all.py, scenario A: 23 -> 21). The two targets stay
    # L5: pinning them down was simulated and fails mechanically (see
    # git history) — financial_expert alone adds 4
    # (23 -> 26), trading alone adds 15 (23 -> 37), both together
    # add 18 (23 -> 39), and the full chain adds 512 (23 -> 527).
    "nomorals.tools.ta": 5,
    # Slice 125: tools/visuals_standalone is the brain tool surface
    # over the L5 visuals organ — the revived surfaces that had no
    # brain caller (codegraph.callgraph_scene, bridge start/stop/
    # status, profile.pick_target) plus measured status and a real
    # render probe, all dispatching through
    # nomorals.visuals.standalone.visuals_action (its own docstring:
    # "all dispatching through
    # :func:`nomorals.visuals.standalone.visuals_action`"). Same
    # shape as tools.visuals above: a genuine L5 composition, not
    # an L4 foundation tool — both legs are the module's whole job,
    # not mechanical reaches: the two tools exist only to surface
    # visuals_action / visuals_status, and both names are defined
    # only in visuals/standalone.py (:239 / :119), with no
    # lower-layer home. max_imported 5 (visuals.standalone :22/:23;
    # core.policy L1 otherwise); it has NO production static
    # importer at all — the tools registry loads it dynamically by
    # dotted name (registry.py:3452 import_module
    # f"{__package__}.{name}", with "visuals_standalone" in the
    # tool-name list at registry.py:3537) — so 5 <= 5 <= (no
    # importer) satisfies the pin rule. The full scan with this pin
    # applied removes exactly the 2 visuals_standalone lines and
    # adds zero new violations (simulated before editing,
    # ~/workspace/cap-sweep-scratch/s125/simulate_all.py, scenario
    # A: 21 -> 19). The target stays L5: pinning it down was
    # simulated and fails mechanically (see
    # git history) — the target alone adds 11
    # (21 -> 30), and the target plus its own L5 imports adds 9
    # (21 -> 28).
    "nomorals.tools.visuals_standalone": 5,
    # Slice 126: community/economy_jobs is the economy registrar +
    # tick over the L5 agents organs — "the registrar + tick, shaped
    # like the group-rhythm clock" (its own docstring). Same shape
    # as tools.ta above: a genuine L5 composition, not an L4
    # foundation module — both legs are the module's whole job, not
    # mechanical reaches. The :39 leg (ensure_economy_claim_jobs)
    # registers the durable tick through the routine-jobs organ's
    # registrar API (cadence_from_env / parse_cadence /
    # ensure_routine_job / remove_job_by_name, all defined only in
    # agents/routine_jobs.py:127/:156/:181/:200); the :123 leg
    # (run_economy_claim_tick_once) sends its nudge cards through
    # the group-rhythm tick's sender contract (_default_sender,
    # defined only in agents/group_rhythm.py:421) when no sender is
    # passed — the only production caller (tools/autonomy's
    # _economy_claim_tick_tool) calls without one, so the fallback
    # fires on the real path. max_imported 5 (routine_jobs :39,
    # group_rhythm :123; social.chat.* + community.group_economy L4
    # otherwise); its only static importers are L5
    # (agents/partner/runtime.py:5699, tools/autonomy.py:1155) — so
    # 5 <= 5 <= 5 satisfies the pin rule. The full scan with this
    # pin applied removes exactly the 2 economy_jobs lines and adds
    # zero new violations (simulated before editing,
    # ~/workspace/cap-sweep-scratch/s126/simulate_all.py, scenario
    # A: 19 -> 17). The targets stay L5: pinning them down was
    # simulated and fails mechanically or on role (see
    # git history) — routine_jobs alone removes 1
    # (19 -> 18) but is an agents registrar re-layered as
    # foundation, group_rhythm alone adds 2 (19 -> 20), the
    # group_rhythm chain adds 22 (19 -> 40), and both targets
    # together net zero (19 -> 19). Slice 109's unify-first
    # prescription for remove_job_by_name was tested and does not
    # hold: the two copies differ in error handling (scheduler.
    # ensure propagates a raising scheduler.remove; routine_jobs
    # suppresses it), so unifying changes behaviour for one side's
    # callers either way — and even unified, the :39 statement
    # still imports three other names defined only in routine_jobs,
    # so the line would remain (the scan attributes one violation
    # per import statement).
    "nomorals.community.economy_jobs": 5,
    # Wave 64: sparks_proof composes economy_jobs tick on fake legs
    # for owner live-proof prep — registrar-level composition, L5.
    "nomorals.community.sparks_proof": 5,
    # Slice 127: tools/devon_os is the brain tool surface over the
    # os control plane — "A thin surface over nomorals.os ... the
    # tool only routes arguments and shapes the reply" (its own
    # docstring). status/services/health/resources read the live
    # kernel through the L1 holder (slice 114 moved it to
    # core.live_kernel, so that leg is not upward); snapshots and
    # snapshot compose SnapshotManager from os.snapshots, the
    # organ's snapshot entry point (defined only in
    # os/snapshots.py:234 — no lower-layer home). Same shape as
    # tools/craftlauncher above: a genuine L5 composition, not an
    # L4 foundation tool. max_imported 5 (os.snapshots :52; core
    # L1 otherwise); its only static importer is
    # agents/partner/runtime_hardware_mesh.py:523 (L5, the /devonos
    # chat surface) — so 5 <= 5 <= 5 satisfies the pin rule; the
    # tools registry loads it dynamically by dotted name
    # (registry.py:3548 "devon_os"). The full scan with this pin
    # applied removes exactly the 1 devon_os line and adds zero
    # new violations (simulated before editing,
    # ~/workspace/cap-sweep-scratch/s127/simulate_all.py,
    # scenario A: 17 -> 16). The target stays L5: pinning
    # os.snapshots down was simulated and is mechanically clean
    # alone (17 -> 16, scenario B) but rejected on role (see
    # git history) — it is the Fix-17 application
    # service (transactional snapshot/restore over storage/backup,
    # docstore, parity and archives), used by the L5 partner
    # runtime + L7 CLI; pinning it to L2 strands its archives
    # legs (17 -> 18, scenario D).
    "nomorals.tools.devon_os": 5,
    # Slice 128: tools/mesh is the brain tool surface over the L5
    # mesh organ — "A thin surface over nomorals.mesh ... the tool
    # only routes arguments and shapes the reply" (its own
    # docstring). nodes/register/heartbeat compose NodeRegistry +
    # LocalTransport, dispatch/poll/complete/fail/pending compose
    # MeshTasks through the transport, prune composes NodeRegistry,
    # and stats composes the transport — the organ owns presence
    # (ready → suspect → gone), the leased task queue, retry
    # policies and capability routing. Same shape as tools.devon_os
    # above: a genuine L5 composition, not an L4 foundation tool.
    # max_imported 5 (the mesh package :27; core.policy L1 +
    # storage.db L2 otherwise); its only static importer is
    # agents/partner/runtime_hardware_mesh.py:183 (L5, the /mesh
    # chat surface — a lazy import inside _control_mesh) — so
    # 5 <= 5 <= 5 satisfies the pin rule; the tools registry loads
    # it dynamically by dotted name (registry.py:3544 "mesh"), and
    # the `nm mesh` CLI (cmdline/commands/mesh.py) imports the
    # mesh organ directly, never the tool. The full scan with this
    # pin applied removes exactly the 1 mesh line and adds zero new
    # violations (simulated before editing,
    # ~/workspace/cap-sweep-scratch/s128/simulate_all.py,
    # scenario A: 16 -> 15). The mesh organ itself stays L5:
    # pinning it down was simulated and is mechanically clean at
    # every layer (16 -> 15, 0 added, scenarios B/D) but rejected
    # on role (see git history) — it is a declared
    # L5 organ (LAYERS: "phone-to-cloud worker mesh ... L5 organ;
    # wraps storage.queue"), peer of stream/power/hub/sync, and
    # re-layering it as foundation would let any L4 module import
    # the leased task queue and presence table.
    "nomorals.tools.mesh": 5,
    # Slice 129: tools/hub_server is the brain tool surface over
    # the L5 hub organ — "A thin surface over nomorals.hub.server
    # ... the tool only routes arguments and shapes the reply" (its
    # own docstring). status/config/serve/stop compose HubServer +
    # hub_config + serve — the organ owns the HTTP listener, bearer
    # <redacted>, long-poll and the mesh/sync routes (hub/server.py:98/298/
    # 1087, defined nowhere else). Same shape as tools.mesh above:
    # a genuine L5 composition, not an L4 foundation tool.
    # max_imported 5 (hub.server :26; core.policy L1 + storage.db L2
    # otherwise); its static importers are
    # agents/partner/runtime_hardware_mesh.py:305 (L5, the /hubserver
    # chat surface — a lazy import inside _control_hubserver) and
    # cmdline/commands/hubserver.py:23 (L7, the `nm hubserver` CLI)
    # — so 5 <= 5 <= 5 satisfies the pin rule; the tools registry
    # loads it dynamically by dotted name (registry.py:3545
    # "hub_server"). The full scan with this pin applied removes
    # exactly the 1 hub_server line and adds zero new violations
    # (simulated before editing,
    # ~/workspace/cap-sweep-scratch/s129/simulate_all.py,
    # scenario A: 15 -> 14). The hub organ itself stays L5:
    # pinning it down was simulated and FAILS MECHANICALLY
    # (15 -> 24 at L4, +10, scenario B; 15 -> 30 at L2, +16,
    # scenario D — hub/server.py strands its mesh/sync legs and
    # hub/control.py strands its agents/tools legs; see
    # git history), not merely on role — this
    # slice's chain is bounded by mechanics, not role.
    "nomorals.tools.hub_server": 5,
    # Slice 130: games/tutorial_steps is the tutorial-chain data
    # leaf (the 7-step chain: order + steps + action map) split out
    # of games/onboarding.py — stdlib only (typing.Any), zero
    # nomorals imports, so max_imported 0; its importers are
    # social/chat/packs (L4, the getting-started pack's games
    # track) and games/onboarding itself (L5, re-export + the
    # engine helpers), so 0 <= 1 <= 4 satisfies the pin rule —
    # the same shape as autonomy.knobs (slice 110), a stdlib-only
    # leaf living in an L5 package. The split (not a pin of the
    # whole onboarding engine) is what fixes the line: pinning
    # packs L5 was simulated and FAILS (14 -> 14: the packs line
    # leaves but tgbot_buttons.py:1319, L4, arrives — and pinning
    # tgbot_buttons up too cascades to +26, 14 -> 39), and pinning
    # the whole onboarding engine L4 is mechanically clean
    # (14 -> 13, 0 added) but role-wrong — the 1,110-line boost /
    # ledger / anti-farming engine is games application logic,
    # not L4 foundation; only its tutorial data is a leaf. The
    # full scan with this pin + the re-point applied removes
    # exactly the 1 packs line and adds zero new violations
    # (simulated before editing, in a scratch worktree at base:
    # ~/workspace/cap-sweep-scratch/s130/sim-wt, 14 -> 13).
    "nomorals.games.tutorial_steps": 1,
    # Slice 131: tools/codews is the brain tool surface over the L5
    # codews organ — "the CodeWorkspace for Devon herself" (its own
    # docstring), mirroring `nm repo` verb for verb over the same
    # CodeWorkspace / patch / run the CLI drives: status/branches/
    # diff/log/commit compose CodeWorkspace (codews/workspace.py:46),
    # patch_review/patch_apply compose review_patch/apply_patch
    # (codews/patch.py:292/:506), test/build compose run_tests/
    # run_build (codews/run.py:326/:444) — all five names defined
    # only in the organ, with no lower-layer home. Same shape as
    # tools.mesh above: a genuine L5 composition, not an L4
    # foundation tool. max_imported 5 (the codews package :32,
    # core.policy L1 otherwise); it has NO production static
    # importer at all — the tools registry loads it dynamically by
    # dotted name (registry.py:3630 "codews"), and the `nm repo`
    # CLI imports the codews organ directly, never the tool — so
    # 5 <= 5 <= (no importer) satisfies the pin rule. The full
    # scan with this pin applied removes exactly the 1 codews line
    # and adds zero new violations (simulated before editing,
    # ~/workspace/cap-sweep-scratch/s131/simulate_all.py,
    # scenario A: 13 -> 12). The codews organ itself stays L5:
    # pinning it down was simulated and is mechanically clean at
    # every variant (13 -> 12, 0 added, scenarios B/C/D — the
    # package pin matches its submodules by longest prefix, so C
    # re-layers the whole organ too) but rejected on role (see
    # git history) — it is a declared L5 organ
    # (LAYERS: "an L5 organ beside agents/missions"), the
    # repo-mutation engine (patch apply, commit, test runs,
    # builds); re-layering it as L4 foundation would let any L4
    # module import it. The three sibling surfaces over the same
    # organ (tools/compute, tools/explain_command,
    # tools/datatools) are already pinned L5 above.
    "nomorals.tools.codews": 5,
    # Slice 132: tools/commitments_standalone is the commitments
    # brain tool — "the obligation layer for Devon herself" (its own
    # docstring) — over the L3 commitments service (status/list/add/
    # kept/broken/cancel/overdue/due/reliability/verify/household/
    # extract/audit), plus the remind action, whose arm leg composes
    # the L5 scheduling surface: it arms one-shot message jobs on
    # the canonical agent scheduler through the scheduling tool's
    # own resolver (_scheduler, tools/scheduling.py:24 — extras ->
    # facade -> registry cache -> construct). The reuse is by
    # explicit design ("Same resolution as the scheduling tool",
    # commitments_standalone.py:37) so arming behaves identically
    # to the scheduling tool itself. Same shape as tools/ta
    # (slice 124, a tool surface over an L3 organ plus L5 legs,
    # pinned L5) and tools/identity_standalone (slice 123, a
    # single L5 tick leg pins the surface): a genuine L5
    # composition, not an L4 foundation tool. max_imported 5
    # (tools.scheduling :46; commitments.service L3 +
    # commitments.ledger L2 + core.policy L1 otherwise); its only
    # static importer is cmdline/commands/commitments (L7, :52,
    # the `nm commitments` CLI, lazy inside _cmd_commitments) —
    # so 5 <= 5 <= 7 satisfies the pin rule — and the tools
    # registry loads it dynamically by dotted name
    # (registry.py:3592 "commitments_standalone"). The full scan
    # with this pin applied removes exactly the 1
    # commitments_standalone line and adds zero new violations
    # (simulated before editing,
    # ~/workspace/cap-sweep-scratch/s132/simulate_all.py,
    # scenario A: 12 -> 11). The scheduling tool itself stays L5:
    # pinning it down was simulated and FAILS MECHANICALLY
    # (12 -> 13 at L4, +2, scenario B — it strands its
    # agents.scheduler :36 and triggers.engine :347 legs; the
    # extended chain adds 18, 12 -> 29, scenario C — see
    # git history). The pin also repairs
    # tools/scheduling's own pin rule: its minimum static
    # importer was this module at L4, so 5 <= 5 <= 4 failed on
    # exactly the line this pin removes; once pinned, scheduling
    # has no static importer below L5.
    "nomorals.tools.commitments_standalone": 5,
    # Slice 133: tools/health_standalone is the health brain tool —
    # "Devon's health organ for the brain" (its own docstring) — over
    # the L5 health organ's service: every one of its 24 actions runs
    # the same health_action control chat (health/service.py:198)
    # over the owner-scoped timeline, and its description is built
    # from the service's ACTIONS (health/service.py:31). The service
    # names it as one of its three declared surfaces ("Surfaces
    # sharing this layer: ... brain:
    # nomorals.tools.health_standalone (the `health` tool)",
    # health/service.py:9-15) beside chat (/health) and the CLI
    # (nm health), which both import the service directly. Same
    # shape as tools/codews (slice 131) and
    # tools/commitments_standalone (slice 132): a genuine L5
    # composition, not an L4 foundation tool. max_imported 5
    # (health.service :22; core.policy L1 otherwise); it has NO
    # production static importer at all — the tools registry loads
    # it dynamically by dotted name (registry.py:3656
    # "health_standalone") — so 5 <= 5 <= (no importer) satisfies
    # the pin rule. The full scan with this pin applied removes
    # exactly the 1 health_standalone line and adds zero new
    # violations (simulated before editing,
    # ~/workspace/cap-sweep-scratch/s133/simulate_all.py,
    # scenario A: 11 -> 10). The health service itself stays L5:
    # pinning it down was simulated and FAILS MECHANICALLY
    # (11 -> 35 at L4, +25, scenario B — it strands its ten L5
    # health/* legs; the extended chain still adds 6, 11 -> 16,
    # scenario C — see git history). The pin also
    # repairs health/service's own pin rule: its minimum static
    # importer was this module at L4, so 5 <= 5 <= 4 failed on
    # exactly the line this pin removes; once pinned, the service
    # has no static importer below L5.
    "nomorals.tools.health_standalone": 5,
    # Slice 134: tools/integrations is the integrations brain tool —
    # "Devon's own handle on the integrations package" (its own
    # docstring) — over the L5 integrations organ: its two tools
    # (integration_list / integration_status) both run _sections(),
    # which delegates every section to integrations.expose (the one
    # canonical descriptor layer, tools/integrations.py:27) — the
    # email/calendar/smart-home descriptors over the organ's
    # backends, plus the honest static sections (twin/shopping/
    # routines/voice/market/payments). Same shape as
    # tools/health_standalone (slice 133) and tools/codews (slice
    # 131): a genuine L5 composition, not an L4 foundation tool.
    # max_imported 5 (the :27 expose leg; core.logging_setup L1
    # otherwise); it has NO production static importer at all —
    # the tools registry loads it dynamically by dotted name
    # (registry.py:3558 "integrations") — so 5 <= 5 <= (no
    # importer) satisfies the pin rule. The full scan with this
    # pin applied removes exactly the 1 integrations line and
    # adds zero new violations (simulated before editing,
    # ~/workspace/cap-sweep-scratch/s134/simulate_all.py,
    # scenario A: 10 -> 9). The expose submodule itself stays L5:
    # pinning it down was simulated and FAILS MECHANICALLY
    # (10 -> 20 at L4, +10, scenario B — it strands its ten L5
    # integrations/* legs; and it does not even remove the :27
    # line, which the scan attributes to the integrations
    # package, not to expose — see
    # git history). Re-layering the whole
    # integrations package at L4 also fails mechanically (10 ->
    # 14, +5, scenario C). The pin also repairs the integrations
    # package's own pin rule: its minimum static importer was
    # this module at L4, so 5 <= 5 <= 4 failed on exactly the
    # line this pin removes; once pinned, the package has no
    # static importer below L5.
    "nomorals.tools.integrations": 5,
    # Slice 135: tools/models_provision is the /models brain tool —
    # "the ONE command that covers all of Devon's models" (its own
    # docstring) — a genuine L5 composition surface: it orchestrates
    # provisioning across the organs (characters, DJ, voice, image,
    # security, accounts) and the literary house, which it reaches
    # through the L5 partner runtime's house provisioner
    # (DevonHouseProvisioner / _literary_house / _provision_house,
    # tools/models_provision.py:2080, inside _provision_house_entry).
    # Same shape as tools/health_standalone (slice 133) and
    # tools/integrations (slice 134): a genuine L5 composition, not
    # an L4 foundation tool. max_imported 5 (the :2080 runtime_meta
    # leg; everything else <= L4); its only production static
    # importers are agents/partner/runtime (L5, :4875) and
    # cmdline/commands/av (L7, :183) — so 5 <= 5 <= 5 satisfies the
    # pin rule. The slice-130 warning was checked first: there is
    # NO L4 static importer (audio/models.py:28 and
    # cmdline/commands/models.py:420 import `nomorals.tools`, the
    # package, not the module — imported_nomorals attributes
    # `from ...tools import models_provision` to the package — and
    # the tools registry loads the module dynamically by dotted
    # name, registry.py:3655 "models_provision"). The full scan with
    # this pin applied removes exactly the 1 models_provision line
    # and adds zero new violations (simulated before editing,
    # ~/workspace/cap-sweep-scratch/s135/simulate_all.py,
    # scenario A: 9 -> 8). The partner runtime itself stays L5:
    # pinning runtime_meta down was simulated and FAILS MECHANICALLY
    # (9 -> 50 at L4, +42, scenario B — it strands its 42 L5 legs;
    # the extended chain still adds 105, 9 -> 113, scenario E; and
    # re-layering the whole agents.partner package at L4 gives
    # 9 -> 682, +674, scenario C — see
    # git history). The pin also repairs
    # runtime_meta's own pin rule: its minimum static importer was
    # this module at L4, so 5 <= 5 <= 4 failed on exactly the line
    # this pin removes; once pinned, runtime_meta has no static
    # importer below L5.
    "nomorals.tools.models_provision": 5,
    # Slice 136: tools/offline is the offline-fallback brain tool —
    # "A thin surface over nomorals.offline and
    # nomorals.agents.offline_host" (its own docstring) — over the
    # L5 offline host: status/queue compose summarize_offline_state
    # from agents.offline_host (queue rows, the 5-minute sync job,
    # the BrainGate episodes, the matrix), matrix composes
    # matrix_table from the offline organ, and sync composes
    # OfflineHost.drain — the same drain the 5-minute tick runs.
    # Same shape as tools/health_standalone (slice 133) and
    # tools/models_provision (slice 135): a genuine L5 composition,
    # not an L4 foundation tool. max_imported 5 (the :24
    # offline_host leg; core.policy L1 + the offline organ L4
    # otherwise); its only production static importer is
    # agents/partner/runtime_hardware_mesh (L5, :436 — the /offline
    # chat surface, a lazy import inside _control_offline) — so
    # 5 <= 5 <= 5 satisfies the pin rule; the tools registry loads
    # it dynamically by dotted name (registry.py:3547 "offline"),
    # and the `nm offline` CLI (cmdline/commands/offline.py:96)
    # imports the host directly, never the tool. The slice-130
    # warning was checked first: there is NO L4 static importer.
    # The full scan with this pin applied removes exactly the 1
    # offline line and adds zero new violations (simulated before
    # editing, ~/workspace/cap-sweep-scratch/s136/simulate_all.py,
    # scenario A: 8 -> 7). The offline host itself stays L5:
    # pinning it down was simulated and is mechanically neutral at
    # best (8 -> 8, scenario B — it strands its :308
    # agents.email_triage leg; the extended chain adds 2, 8 -> 9,
    # scenario C; the pair is 8 -> 8, scenario D; the whole agents
    # package at L4 gives 8 -> 520, +515, scenario E — see
    # git history) and role-wrong (the 537-line
    # host wiring the gateway/notifier/email applier plus the
    # 5-minute tick registrar, living in agents/ by design). The
    # pin also repairs offline_host's own pin rule: its minimum
    # static importer was this module at L4, so 5 <= 5 <= 4 failed
    # on exactly the line this pin removes; once pinned, the host
    # has no static importer below L5.
    "nomorals.tools.offline": 5,
    # recurrence is a pure-math leaf (stdlib only, zero intra-project
    # imports) that lives in the L4 scheduler package. storage.queue
    # (L2) delegates its cron to it — the Wave-5 follow-up retired
    # queue's private engine so one cron engine serves every surface.
    # Pin rule: max_imported (0) <= 2 <= min importer (storage.queue,
    # L2); every other importer is L4+. Same shape as research.costs.
    "nomorals.scheduler.recurrence": 2,
    # ensure is the canonical registrar upsert leaf (stdlib +
    # recurrence only) in the L4 scheduler package; L2 storage and
    # L3 memory registrars import it so boot registration is one
    # seam at every layer. Pin rule: max_imported (2) <= 2 <= min
    # importer (storage, L2).
    "nomorals.scheduler.ensure": 2,
    # Low-level adapters inside higher-level packages.
    "nomorals.integrations.sentinel_bridge": 2,  # vendored-sentinel bridge
    "nomorals.integrations.market_data": 2,     # keyless market-data plumbing (imports only core)
    # Slice 112: the L3 -> L4 group. Three leaves that happen to live
    # in L4 packages, plus the provisioning primitive that depends on
    # two of them. Each pin states a verifiable fact about the
    # module's own imports (see git history); the
    # full scan with these pins applied removes exactly the 4
    # L3 -> L4 lines and adds zero new violations (simulated before
    # editing, ~/workspace/cap-sweep-scratch/s112/simulate.py).
    # commerce.logistics is a stdlib-only offline-tariff leaf
    # (Address / rate_quote / eta / tracking over an offline table —
    # planning numbers, never a live quote); its only static
    # importers are planning.service (L3) and commerce.commands
    # (L4), so L3 is the pin-rule layer (max_imported 0 <= 3 <=
    # min_importer 3). Resolves planning/service.py:242.
    "nomorals.commerce.logistics": 3,
    # browser.limits is a stdlib-only knob registry (os + typing) —
    # the same shape as autonomy.knobs (slice 110, L1). Its
    # importers are all L4 browser modules, so 1 <= 1 <= 4 holds.
    "nomorals.browser.limits": 1,
    # browser.failures is a failure ledger importing only core
    # (core.failure_store + core.limits) and the L1 limits leaf
    # above — the same shape as agency.failures (pinned L1). Its
    # own docstring states the design ("safe to import from any
    # browser layer — no organ is imported here"); the limits pin
    # above is what makes that true again (the docstring predates
    # the browser.limits import at failures.py:104). Importers all L4.
    "nomorals.browser.failures": 1,
    # browser.provision is the browser engine's self-provisioning
    # primitive (Playwright install, launch guard, supervised
    # launch worker — the yt-dlp pattern): it imports only core
    # (logging_setup, profiles) and the L1 failure ledger above,
    # and its lowest importers are the L3 security modules
    # (replay, session_forge) that use it as infrastructure, so L3
    # is the pin-rule layer (max_imported 1 <= 3 <= min_importer 3).
    # Resolves security/replay.py:191 and security/session_forge.py:129.
    "nomorals.browser.provision": 3,
    # Slice 110: voice_integration is NOT a low-level adapter — it is
    # the 728-line voice-message service composing the L4 STT/TTS
    # engines (Whisper CLI/API/Google STT; edge-tts/gtts/pyttsx3/
    # ElevenLabs TTS) plus Telegram voice send/receive and voice
    # commands. Its only intra-project imports are core (L1) and
    # voice.stt (L4), and its only static importers are voice/bridge
    # (L4) and integrations/__init__ (L5) — L4 is the unique layer
    # satisfying max_imported (4) <= L <= min_importer (4). The L1
    # pin (2026-12-08) predates the WhisperAPIBackend import
    # (2026-12-12, connectors-standalone merge); the import is
    # deliberate canonical-backend wiring with honest errors, so the
    # pin is the wrong side and is corrected here. The import stays.
    "nomorals.integrations.voice_integration": 4,
    # T1.6 re-pin 4 -> 5 (pass #96, flagged): the L4 pin never satisfied
    # the pin rule (max_imported <= L <= min_importer_layer) — the
    # engine's cross-site matcher composes integrations.naija_deals
    # (L5), so max_imported is 5, and every static importer is L5
    # (finance.alerts/overview, tools.deals, integrations.expose,
    # integrations/__init__). L5 is the unique layer that fits.
    "nomorals.integrations.naija_shopping": 5,   # price/deal engine composing naija_deals
    # AppBuilder is an application service, not an entry point: the
    # module imports core (L1) + storage (L2) only (the framework
    # imports inside it are template strings for generated apps), and
    # its importers are the partner runtime (L5), tools.build_app (L7)
    # and the builders package itself (L7). The rest of builders/
    # (run/serve/smoke lifecycle) stays L7. T1.6 re-pin (pass #96).
    "nomorals.builders.app_builder": 5,
    # Slice 115: the builders/ entry-point-vs-library split. The five
    # primitives are core-only leaves (see git history
    # for the full chain table, verified with the test's own scan):
    # export/install/run import core (L1) only; smoke imports core +
    # the run leaf above; style imports no nomorals module at all.
    # Each is pinned at its true dependency level (L1), the
    # autonomy.knobs / browser.failures shape. Their static importers
    # are the builders library itself and the L7 benchmark CLI, so
    # 1 <= 1 <= min_importer holds for every one (run's lowest
    # importer is smoke, L1 once pinned: 1 <= 1 <= 1).
    "nomorals.builders.export": 1,
    "nomorals.builders.install": 1,
    "nomorals.builders.run": 1,
    "nomorals.builders.smoke": 1,
    "nomorals.builders.style": 1,
    # Slice 115: the template pipeline half of the split. scaffold
    # imports core (L1) only and verify composes the five L1 leaves
    # above plus core (its max_imported is 4, via scaffold) — but
    # they are the library API the L4 tools surface and the L5
    # partner runtime consume, not kernel leaves: pinning them L1
    # would let any layer import the whole build lifecycle, so they
    # are pinned at the layer of their lowest importer (L4,
    # tools/builders), the browser.provision / os.resources shape
    # (slice 112/114). Pin rule: scaffold 1 <= 4 <= 4 (importers
    # verify L4, tools/builders L4, benchmark L7); verify 4 <= 4 <=
    # 4 (importers deliver L7, runtime_system L5, tools/builders
    # L4 — the re-points make tools/builders its lowest importer).
    # The full scan with these pins applied removes exactly the
    # tools/builders.py:41 and runtime_system.py:6369 lines and adds
    # zero new violations (simulated before editing,
    # ~/workspace/cap-sweep-scratch/s115/simulate.py: 57 -> 55).
    # deliver stays L7 (unpinned): it imports backup.protect (L5),
    # so it cannot pin below L5, and the package __init__ stays L7.
    "nomorals.builders.scaffold": 4,
    "nomorals.builders.verify": 4,
    # Thin tool-registry bridge for the builders organ: its only job is to
    # expose builders/app_builder's register() hook under the name the
    # tool registry's register_builtins() imports.  An entry-point-layer
    # (L7) adapter, like builders_proxy.
    "nomorals.tools.build_app": 7,
    # ── T1.5: per-module pins for the packages whose modules span layers.
    # Each pin is a module whose true layer differs from its package's.
    # characters.match imports games (L5); the rest of characters/ is L4.
    "nomorals.characters.match": 5,
    # console.palette is a color-constant leaf imported by social/chat
    # (L4); the rest of console/ is the L6 terminal-UI surface.
    "nomorals.console.palette": 4,
    # research.costs is imported by llm (L3); the rest of research/ is L4.
    "nomorals.research.costs": 3,
    # finance's agent-facing modules import agents/connectors (L5).
    "nomorals.finance.alerts": 5,
    "nomorals.finance.commands": 5,
    "nomorals.finance.digest": 5,
    "nomorals.finance.overview": 5,
    "nomorals.finance.tools": 5,
    # Slice 117: finance/standalone is the finance organ's composition
    # surface, not a ledger primitive — the status read composes the
    # stores, the tick handlers delegate to the L5 evaluation/digest
    # engines, the `nm ledger` CLI dispatches to the L5 chat-command
    # module, and the backends section probes the L5 FX engine
    # (integrations.naija_shopping) — so it pins at L5, the T1.6
    # agent-composition shape (tools/stream, slice 116). Pin rule:
    # max_imported 5 (alerts/digest/commands, integrations) <= 5 <=
    # min_importer 5 (finance.tools, cmdline.commands.finance_commerce
    # L7). The re-draw alternatives fail: the three targets cannot pin
    # down (max_imported 5 each, via agents.notifier / naija_shopping /
    # connectors.exness / agents.financial_expert / finance.overview),
    # and the one shared piece that could move down already did —
    # AlertStore (+ Alert, KIND_*) moved to finance/alert_store.py (L4)
    # in this slice, which removes the status-count line; the pin
    # removes the other four. Full-scan simulation before editing:
    # 49 -> 45, exactly the 4 lines removed, 0 added
    # (~/workspace/cap-sweep-scratch/s117/simulate.py).
    "nomorals.finance.standalone": 5,
    # tools/autonomy and tools/finance are agent-composed capabilities
    # (they orchestrate autonomy.* / finance.* at L5), not foundation
    # tools — pinned with the modules they compose. The rest of tools/
    # stays L4; the full foundation-vs-composition split is T1.6.
    "nomorals.tools.autonomy": 5,
    # tools/shows is the same shape: the ``shows`` brain tool is a
    # surface over the L2 shows organ (store + composer + scheduler)
    # AND, for its tick action only, over the L5 autonomy tool's
    # show readers (tools/shows.py:313 imports
    # _show_pulse_sections / _show_research_sections — the stored
    # morning-briefing sections and the fresh explore claims the
    # 15-minute tick composes into draft episodes, the same readers
    # the autonomy tool's own tick runs). Pin rule: max_imported 5
    # (the :313 leg; everything else is L1/L2) <= 5 <=
    # min_importer 7 (the ``nm shows`` CLI, cmdline/commands/shows
    # — its only static importer; the registry loads it dynamically
    # by dotted name). The pin also repairs tools/autonomy's own
    # pin rule: this module was its only static importer below L5.
    # The chain-down alternatives fail mechanically (slice 137):
    # tools/autonomy -> L4 gives 7 -> 104 (+98), the extended
    # chain with agents/morning_briefing -> L4 gives 7 -> 129
    # (+123), the pair gives 7 -> 104 (+98), and the whole tools
    # package -> L5 gives 7 -> 92 (+87) — see
    # git history. Moving the readers down is
    # mechanically impossible too: they read agents.morning_briefing
    # (L5) themselves, so a low leaf would strand the same leg.
    "nomorals.tools.shows": 5,
    # tools/travel is the same shape: the ``travel`` brain tool is a
    # surface over the L5 travel organ — the unified control
    # (travel/control.py: control_travel over watchers, trips, visa,
    # airports, white-label clients and group trips; tools/travel.py:52
    # imports it and dispatches every action through it). Pin rule:
    # max_imported 5 (the :52 leg; everything else is core.errors,
    # L1) <= 5 <= min_importer — it has NO production static importer
    # at all (the registry loads it dynamically by dotted name,
    # registry.py:3526 "travel"); the ``nm travel`` CLI reaches the
    # organ directly (cmdline/commands/travel.py:54 imports
    # travel.control, L7) and never imports the tool. The pin also
    # repairs travel.control's own pin rule: this module was its only
    # static importer below L5 (the others are agents/partner/
    # runtime_memory at L5 and the L7 CLI). The chain-down
    # alternatives fail mechanically (slice 138): travel.control ->
    # L4 gives 6 -> 18 (+13, the control strands its 13 L5 organ
    # legs), the extended chain with the travel package -> L4 gives
    # 6 -> 7 (+2, watchers strands connectors.registry and
    # agents.notifier), the pair gives 6 -> 18 (+13), and the whole
    # tools package -> L5 gives 6 -> 92 (+87) — see
    # git history. Moving control_travel down is
    # mechanically impossible too: it is the organ's front door, and
    # a low leaf would strand the same 13 legs. The sibling surface
    # tools/flight_track already pins L5 over the same organ.
    "nomorals.tools.travel": 5,
    # tools/scheduling is Devon's scheduling body-tool surface over
    # the L5 canonical agent scheduler (plus its tick tools) — same
    # shape as tools/autonomy; registry loads it dynamically.
    "nomorals.tools.scheduling": 5,
    "nomorals.tools.finance": 5,
    # tools/impossible is the same shape: a tool *surface* over the L5
    # impossible organ + agents.kg Library, not an L4 foundation tool.
    # The registry loads it dynamically by dotted name, never by static
    # import.
    "nomorals.tools.impossible": 5,
    # tools/visuals is the same shape: a tool *surface* over the L5
    # visuals organ (the scene spec + renderer ladder), not an L4
    # foundation tool. The registry loads it dynamically by dotted
    # name, never by static import.
    "nomorals.tools.visuals": 5,
    # tools/compute is the same shape: a tool *surface* over the L5
    # codews organ (the computational-answer ladder), not an L4
    # foundation tool. The registry loads it dynamically by dotted
    # name, never by static import.
    "nomorals.tools.compute": 5,
    # tools/explain_command is the same shape: a tool *surface* over
    # the L5 codews organ (the shell-command explainer), not an L4
    # foundation tool. The registry loads it dynamically by dotted
    # name, never by static import.
    "nomorals.tools.explain_command": 5,
    # tools/datatools is the same shape: a tool *surface* over the
    # L5 codews organ (the text-transformation core), not an L4
    # foundation tool. The registry loads it dynamically by dotted
    # name, never by static import.
    "nomorals.tools.datatools": 5,
    # tools/pagewise is the same shape: a tool *surface* over the
    # L4 documents organ (the page-surgery core), not an L4
    # foundation tool. The registry loads it dynamically by dotted
    # name, never by static import.
    "nomorals.tools.pagewise": 5,
    # tools/bgremove is the same shape: a tool *surface* over the
    # L4 media/imggen organ (the composed background-removal
    # ladder), not an L4 foundation tool. The registry loads it
    # dynamically by dotted name, never by static import.
    "nomorals.tools.bgremove": 5,
    # tools/optimize is the same shape: a tool *surface* over the
    # L4 media/imggen organ (the Squoosh codec ladder), not an L4
    # foundation tool. The registry loads it dynamically by dotted
    # name, never by static import.
    "nomorals.tools.optimize": 5,
    # tools/codecard is the same shape: a tool *surface* over the
    # L4 media/imggen organ (the Carbon code-card renderer),
    # not an L4 foundation tool. The registry loads it
    # dynamically by dotted name, never by static import.
    "nomorals.tools.codecard": 5,
    # tools/price_history is the same shape: a tool *surface* over
    # the L4 commerce organ (the retail price-history watches),
    # whose live fetcher is built on the L5 shopping engine — not
    # an L4 foundation tool. The registry loads it dynamically by
    # dotted name, never by static import.
    "nomorals.tools.price_history": 5,
    # tools/snapshot is the same shape: a tool *surface* over the
    # L4 browser organ (the page-snapshot receipts), not an L4
    # foundation tool. The registry loads it dynamically by dotted
    # name, never by static import.
    "nomorals.tools.snapshot": 5,
    # tools/radio is the same shape: a tool *surface* over the L0
    # music_sources organ (the live-radio station index), not an L4
    # foundation tool. The registry loads it dynamically by dotted
    # name, never by static import.
    "nomorals.tools.radio": 5,
    # tools/focus_mix is the same shape: a tool *surface* over the
    # L0 music_sources organ (the focus mixes) plus the L4 DJ engine
    # for sequencing — not an L4 foundation tool. The registry loads
    # it dynamically by dotted name, never by static import.
    "nomorals.tools.focus_mix": 5,
    # tools/flight_track is the same shape: a tool *surface* over the
    # L5 travel organ (the live flight-tracking organ), not an L4
    # foundation tool. The registry loads it dynamically by dotted
    # name, never by static import.
    "nomorals.tools.flight_track": 5,
    # tools/burn_note is the same shape: a tool *surface* over the
    # L3 memory organ (the burn-after-reading note store), not an
    # L4 foundation tool. The registry loads it dynamically by
    # dotted name, never by static import.
    "nomorals.tools.burn_note": 5,
    # tools/share is the same shape: a tool *surface* over the
    # L2 storage organ (the expiring file-share store), not an
    # L2 foundation tool. The registry loads it dynamically by
    # dotted name, never by static import.
    "nomorals.tools.share": 5,
    # tools/delete_guide is the same shape: a tool *surface* over the
    # L2 accounts organ (the deletion-runbook registry), not an
    # L2 foundation tool. The registry loads it dynamically by
    # dotted name, never by static import.
    "nomorals.tools.delete_guide": 5,
    # tools/union_catalog is the same shape: a tool *surface* over the
    # L5 books organ (the union catalogue over many libraries), not an
    # L4 foundation tool. The registry loads it dynamically by dotted
    # name, never by static import.
    "nomorals.tools.union_catalog": 5,
    # tools/backup is the same shape: it composes the L5 backup organ
    # (coordinator/report) + agents (L5, notifier) + connectors (L5,
    # GitHub) into the two scheduler-internal tick tools. Pinned L5
    # with the modules it composes; the registry loads it dynamically
    # by dotted name, never by static import.
    "nomorals.tools.backup": 5,
    # tools/ticket_relay is the same shape: a tool *surface* over
    # the L5 relay organ (the Discord↔GitHub ticket relay) and the
    # L5 GitHub connector it files issues through. The registry
    # loads it dynamically by dotted name, never by static import.
    "nomorals.tools.ticket_relay": 5,
    # tools/triage is the same shape: a tool *surface* over the L5
    # triage organ (the autocraft port) and the L5 GitHub connector
    # it mirrors issues through. The registry loads it dynamically
    # by dotted name, never by static import.
    "nomorals.tools.triage": 5,
    # tools/wiki is the same shape: a tool *surface* over the L4
    # wiki organ (the craft-wiki port) — the surface composes the
    # organ with the L3 memory recall and the L4 board export, so
    # it sits at L5 with the other composed tool surfaces. The
    # registry loads it dynamically by dotted name, never by static
    # import.
    "nomorals.tools.wiki": 5,
    # The wordcraft tool surface is the L5 composed tool over the L4
    # documents organ (nomorals/documents/word/), the same shape as
    # tools/pagewise.py over the pdfcraft organ — it owns no document
    # model of its own, only argument routing and reply shaping.
    "nomorals.tools.wordcraft": 5,
    # The vectorcraft tool surface is the L5 composed tool over the
    # L4 media organ (nomorals/media/vector/), the same shape as
    # tools/wordcraft.py over the word organ — it owns no document
    # model of its own, only argument routing and reply shaping.
    "nomorals.tools.vectorcraft": 5,
    # The gridcraft tool surface is the L5 composed tool over the L4
    # documents organ (nomorals/documents/sheets/), the same shape as
    # tools/wordcraft.py over the word organ — it owns no document
    # model of its own, only argument routing and reply shaping.
    "nomorals.tools.gridcraft": 5,
    # The deckcraft tool surface is the L5 composed tool over the L4
    # documents organ (nomorals/documents/decks/), the same shape as
    # tools/wordcraft.py over the word organ — it owns no document
    # model of its own, only argument routing and reply shaping.
    "nomorals.tools.deckcraft": 5,
    # The designcraft tool surface is the L5 composed tool over the
    # L4 media organ (nomorals/media/layout/), the same shape as
    # tools/wordcraft.py over the word organ — it owns no document
    # model of its own, only argument routing and reply shaping.
    "nomorals.tools.designcraft": 5,
    # The figcraft tool surface is the L5 composed tool over the L4
    # media organ (nomorals/media/design/), the same shape as
    # tools/vectorcraft.py over the vector organ — it owns no design
    # model of its own, only argument routing and reply shaping.
    "nomorals.tools.figcraft": 5,
    # The soundcraft tool surface is the L5 composed tool over the
    # L4 media organ (nomorals/media/sound/), the same shape as
    # tools/figcraft.py over the design organ — it owns no session
    # model of its own, only argument routing and reply shaping.
    "nomorals.tools.soundcraft": 5,
    # The cadcraft tool surface is the L5 composed tool over the
    # L4 media organ (nomorals/media/cad/), the same shape as
    # tools/designcraft.py over the layout organ — it owns no
    # document model of its own, only argument routing and reply
    # shaping.
    "nomorals.tools.cadcraft": 5,
    # The materialcraft tool surface is the L5 composed tool over
    # the L4 media organ (nomorals/media/material/), the same shape
    # as tools/cadcraft.py over the cad organ — it owns no document
    # model of its own, only argument routing and reply shaping.
    "nomorals.tools.materialcraft": 5,
    # The texturecraft tool surface is the L5 composed tool over the
    # L4 media organ (nomorals/media/textures/), the same shape as
    # tools/soundcraft.py over the sound organ — it owns no texture
    # model of its own, only argument routing and reply shaping.
    "nomorals.tools.texturecraft": 5,
    # The anicraft tool surface is the L5 composed tool over the
    # L4 media organ (nomorals/media/animation/), the same shape
    # as tools/materialcraft.py over the material organ — it owns no
    # document model of its own, only argument routing and reply
    # shaping.
    "nomorals.tools.anicraft": 5,
    # The craftanything tool surface is the L5 composed tool over the
    # L5 agents organ (nomorals/agents/craftanything/), the same shape
    # as tools/texturecraft.py over the textures organ — it owns no
    # registry of its own, only argument routing and reply shaping; the
    # engine binds the live builtin registry at call time.
    "nomorals.tools.craftanything": 5,
    # The prompt-compiler tool surface composes the L5 organs that own
    # the graded journals (games.npc_learn, characters.learn) into a
    # compile/status surface — it IS the L5 composition layer, not an
    # L4 foundation tool, the same shape as tools/games.py. The
    # registry loads it dynamically by dotted name, never by static
    # import, so no L4 module statically imports it.
    "nomorals.tools.prompt_compiler": 5,
    # agency's leaf modules are imported from below the composition
    # layer: sourcehealth is imported by llm/translate (L3) and
    # agents/news (L5); adequacy is imported by research/autonomy (L4).
    # Pinning them at their true (leaf) layers keeps the package layer
    # (L5) honest without inventing violations in their importers.
    "nomorals.agency.sourcehealth": 3,
    "nomorals.agency.adequacy": 4,
    # Slice 111: the service modules of the three L2 data-only organs
    # are services, not data — each composes an L3 engine by design,
    # so the package layer (L2) is too coarse a unit for them, the
    # same shape as finance's agent-facing modules pinned L5 above.
    # The ledgers/stores stay L2; only the service module is pinned.
    # commitments/service.py projects the ledger into the planning
    # world graph (sync_graph via planning.commitment_sync +
    # planning.graph) — max_imported 3; its static importers are
    # tools/commitments_standalone (L4), agents/partner/runtime_reach
    # (L5) and cmdline (L7), so 3 <= 3 <= 4 satisfies the pin rule.
    # No L2 module imports the service (reviews/focus/goals/planning
    # import the ledger, not the service), so nothing below L3 gains
    # a new violation from the pin.
    "nomorals.commitments.service": 3,
    # decisions/service.py runs the what-if comparison through
    # planning.counterfactual against the live WorldGraph — same
    # max_imported 3, same importer floor
    # (tools/decisions_standalone L4, runtime_reach L5, cmdline L7).
    # Its journal/RFC importers (focus, reviews) import the journal,
    # not the service.
    "nomorals.decisions.service": 3,
    # preferences/service.py learns from the cognition representation
    # ledger (learn() via cognition.representation._ledger_for) —
    # max_imported 3; static importers tools/preferences_standalone
    # (L4) and cmdline (L7), so 3 <= 3 <= 4. The other preferences
    # consumers (music, search, sync) import the reader/store, not
    # the service. learn() already takes entries as a parameter, but
    # the live-ledger default (entries=None) is documented behaviour
    # used by the CLI and the tool surface, so inverting it would be
    # a behaviour change, not a fix — the pin is the honest side.
    "nomorals.preferences.service": 3,
    # Slice 111: planning.counterfactual is a stdlib-only simulation
    # leaf (logging + dataclasses + typing; zero nomorals imports —
    # the graph it simulates is a duck-typed `graph: Any` argument,
    # never imported) living in the L3 planning package — the same
    # shape as scheduler.recurrence / autonomy.knobs (slice 110).
    # Its static importers are decisions.service (L2 at base, L3
    # once pinned above), planning.service (L3) and cmdline (L7), so
    # L2 satisfies max_imported (0) <= 2 <= min_importer (2 at base,
    # 3 with the service pin). Pinning it here resolves
    # decisions/service.py:217,232 on the target side; the WorldGraph
    # lines still need the service pin above.
    "nomorals.planning.counterfactual": 2,
    # Slice 113: the training-run composition chain. brain_tools and
    # run_plan are not data engines — each composes the L5
    # self-improvement pipeline by design (brain_tools' own docstring:
    # "composing the existing pieces — run_plan, TrainingRegistry and
    # SelfImprovementJob"), so the package layer (L3) is too coarse a
    # unit for them, the same shape as finance's agent-facing modules
    # pinned L5 above and the slice-111 service pins. The training
    # data engines (registry, dataset, backends, policy, collect,
    # preprocess, conditioning) stay L3; only the two composition
    # modules are pinned. tools.trainruns is the thin re-export of
    # brain_tools.register that the tools registry loads dynamically
    # by name (registry.py lists "trainruns" as a string; it has no
    # static importers) — a tool surface over the L5 composition, the
    # T1.6 shape (tools.deals etc.), pinned with what it composes.
    # brain_tools.py: max_imported 5 (self_improvement :126,
    # agents.cognition :152, run_plan :54 once pinned); its only
    # static importer is tools.trainruns (L4 at base, L5 once pinned),
    # so 5 <= 5 <= 5 satisfies the pin rule. run_plan.py: max_imported
    # 5 (self_improvement :235 — the no-dataset branch of plan_run
    # reads the retraining policy from SelfImprovementJob.status());
    # static importers brain_tools (L3 at base, L5 once pinned) and
    # cmdline.commands.train (L7), so 5 <= 5 <= 5. trainruns.py:
    # max_imported 5 (brain_tools :16 once pinned); no static
    # importers, so the rule holds trivially. The full scan with
    # these pins applied removes exactly the 3 training lines and
    # adds zero new violations (simulated before editing,
    # ~/workspace/cap-sweep-scratch/s113/simulate.py: 64 -> 61).
    "nomorals.training.brain_tools": 5,
    "nomorals.training.run_plan": 5,
    "nomorals.tools.trainruns": 5,
    # ── Fix-17: agency composition modules + os application services.
    # agency/ is otherwise L0 (SHARED) — the agency layer must not
    # import organs — but these three modules ARE the composition
    # layer: sources_registry composes the L3–L5 organs into one
    # registry, __init__ re-exports the composed surface, and wiring
    # boots the agency for the runtime. Pinning them at L5 (the
    # composition layer) is the honest assignment: the rest of
    # agency/ stays L0, and nothing below L5 imports these three
    # (importers: partner runtime L5, tools/autonomy L5, agency
    # internals). Pinning agents/partner/runtime to L6 instead was
    # rejected: agents/partner/__init__ (L5) imports .runtime.
    "nomorals.agency.sources_registry": 5,
    "nomorals.agency.__init__": 5,
    "nomorals.agency.wiring": 5,
    # os.snapshots / os.update are application services (snapshot +
    # transactional update managers), not control-plane primitives:
    # they import core (L1) + storage (L2) + tools (L4) only, and are
    # used by the partner runtime (L5) + cmdline (L7). L5.
    "nomorals.os.snapshots": 5,
    "nomorals.os.update": 5,
    # os.launcher is the same shape: an application service (verify-
    # then-install pipeline + catalog trust rules + journal) over the
    # update path, importing stdlib + its own submodules only, used by
    # tools/craftlauncher (L5) + cmdline (L7). L5.
    "nomorals.os.launcher": 5,
    # The craftlauncher tool surface is the L5 composed tool over the
    # L5 os.launcher organ, the same shape as tools/anicraft.py over
    # the animation organ — it owns no pipeline of its own, only
    # argument routing and reply shaping.
    "nomorals.tools.craftlauncher": 5,
    # The craftfonts tool surface is the L5 composed tool over the
    # L4 media/typography organ (its craftfonts module), the same
    # shape as tools/craftlauncher.py over os.launcher — it owns no
    # catalog of its own, only argument routing and reply shaping.
    "nomorals.tools.craftfonts": 5,
    # os.verifiers is a leaf verification library (lint / git-clean /
    # disk-space gates + the unittest/docs verifiers): it imports core
    # (L1) only, plus stdlib. The os/ package (L6) is too coarse a
    # unit for it — its only static importer is the L5 update service
    # (the pre-update gates, audit R2-38); the agent tool surface
    # reaches it dynamically (importlib, unscanned). L5.
    "nomorals.os.verifiers": 5,
    # Slice 114: three more os/ modules pinned below L6, each stating
    # a verifiable fact about its own imports (see
    # git history). The full scan with these pins
    # applied removes exactly the power/jobs.py:204 and
    # tools/stream.py:98 lines and adds zero new violations
    # (simulated before editing,
    # ~/workspace/cap-sweep-scratch/s114/simulate.py: 61 -> 59).
    # os.timeline is a persistence store (the SQLite event log over
    # the core EventBus, via the storage.sidecars seam) — its only
    # nomorals import is storage.sidecars (L2, lazy in
    # Timeline.__init__), so L2 is its true dependency level, the
    # scheduler.ensure shape (max_imported 2, pinned 2). Its static
    # importers are the stream tool (L5 since slice 116, pinned as
    # the L5 composition surface over the stream organ), the
    # timeline/stream/search/mission CLIs and the API server (all
    # L7), so 2 <= 2 <= 5 satisfies the pin rule. The search
    # timeline adapter keeps taking its Timeline injected; the pin
    # only states the store's level. Resolves tools/stream.py:98.
    "nomorals.os.timeline": 2,
    # os.resources_failures is a failure ledger importing only core
    # (core.failure_store + core.limits) — the same shape as
    # agency.failures / browser.failures (both pinned L1). Its only
    # static importer is os.resources below. (Its docstring's
    # "Stdlib only" claim was stale — it imports core — and is
    # corrected with this pin.)
    "nomorals.os.resources_failures": 1,
    "nomorals.os.learning": 1,  # wave-13: imports only core.department_learning
    # os.resources is the live resource sampler (CPU/mem/cgroup/
    # battery/thermal over stdlib + core.limits + the L1 failure
    # ledger above): after the failures pin its max_imported is 1,
    # and its lowest importer is the power organ (L5) that wraps it
    # as its sampler, so L5 is the pin-rule layer (max_imported 1
    # <= 5 <= min_importer 5, power.jobs) — the browser.provision
    # shape (slice 112): infrastructure pinned at the layer of its
    # lowest importer. The other importers are the power/trigger/
    # voice CLIs (L7). Resolves power/jobs.py:204.
    "nomorals.os.resources": 5,
}

#: Grandfathered upward imports.  Each entry is an (importer, target) dotted
#: pair that is a *known* layering violation with a scheduled repair.  The
#: test fails on any violation NOT on this list (the ratchet), and fails if a
#: listed pair no longer occurs (so the list shrinks as repairs land).
#: Common cause: several modules in tools/ are agent-*composed* capabilities
#: (they orchestrate agents) rather than foundation tools.  The package layer
#: unit is too coarse for them; the scheduled repair is splitting tools/ into
#: a foundation half (L4) and an agent-composition half (L5).
#: Added 2026-10-01 during the layering-map completion.
#: EMPTIED 2026-10-23 by T1.6 (pass #96) — all sixteen pairs repaired:
#: the composition tool modules are pinned at L5 above (the split,
#: enforced through MODULE_PINS); categorize/failure_fingerprint moved
#: down to core.errors (agents.failure re-exports them); proxylab and
#: vision were inverted onto composition-root factories
#: (set_scheduler_factory / set_room_resolver, wired in
#: agents.context.build_context); the registry's books probe was
#: aligned to the registry's own dynamic-loading contract (importlib
#: by dotted name, same try/except failure recording); runtime_media
#: now imports the builders.app_builder leaf (pinned at its true
#: layer); and the naija_shopping pin was corrected 4 -> 5 (it never
#: satisfied the pin rule). The empty set stays as the ratchet: any
#: future upward import fails this test.
#: RESTORED 2026-11-08: the T1.6 emptying did not hold.  Later waves
#: re-introduced upward imports — agency/, anime/, identity/ and
#: music_sources/ are unmapped top-level packages (SHARED_LAYER 0)
#: whose modules reach into the organs they compose, community/
#: group_gangs reaches into games' join codes, and os.update reaches
#: into os.verify_install — and the set was never re-grandfathered,
#: so this test ran red on them as standing noise while the
#: self-update health gate (nomorals/os/update.py), which runs this
#: same scan, compared against the empty set and could NEVER pass:
#: the 2026-11-08 EC2 /update of fd6c871 rolled back at
#: health:_layering on exactly these violations.  The owner's
#: standing ruling (2026-10-25) is to leave the grandfathered
#: violations in place, so the pairs are recorded here again —
#: 13 pairs, 15 violation lines at bf9afba.  THIS set is the one
#: source of truth: the test suite and the update health gate both
#: read it from here; the gate applies subset semantics over it
#: (found ⊆ baseline passes; anything beyond it fails, named).
KNOWN_VIOLATIONS: frozenset[tuple[str, str]] = frozenset({
    # wave-6 department tool surfaces: brain-tool wrappers (L4) bridge
    # up to their department corporations; lazy in-function import.
    ("nomorals.tools.api_department", "nomorals.api"),
    ("nomorals.tools.console_department", "nomorals.console"),
    ("nomorals.tools.relay_department", "nomorals.relay"),
    ("nomorals.tools.triage_department", "nomorals.triage"),
    # wave-7 department tool surfaces, same shape as wave-6.
    ("nomorals.tools.codews_department", "nomorals.codews"),
    ("nomorals.tools.learning_department", "nomorals.learning"),
    ("nomorals.tools.power_department", "nomorals.power"),
    # wave-8 department tool surfaces, same shape as wave-6/7.
    ("nomorals.tools.agency_department", "nomorals.agency"),
    ("nomorals.tools.autonomy_department", "nomorals.autonomy"),
    ("nomorals.tools.context_department", "nomorals.context"),
    ("nomorals.tools.impossible_department", "nomorals.impossible"),
    ("nomorals.tools.stream_department", "nomorals.stream"),
    # wave-9 department tool surfaces, same shape as wave-6/7/8.
    ("nomorals.tools.cmdline_department", "nomorals.cmdline"),
    ("nomorals.tools.health_department", "nomorals.health.department"),
    ("nomorals.tools.immune_department", "nomorals.immune.department"),
    ("nomorals.tools.mesh_department", "nomorals.mesh"),
    ("nomorals.tools.missions_department", "nomorals.missions.department"),
    ("nomorals.tools.partner_department", "nomorals.agents.partner.department"),
    ("nomorals.tools.travel_department", "nomorals.travel.department"),
    ("nomorals.tools.triggers_department", "nomorals.triggers.department"),
    # wave-10 department surfaces, same shape as wave-6/7/8/9.
    ("nomorals.builders.verify", "nomorals.builders.department"),
    ("nomorals.tools.partner_department", "nomorals.partner.department"),
    ("nomorals.tools.backup_department", "nomorals.backup.department"),
    ("nomorals.tools.builders_department", "nomorals.builders.department"),
    ("nomorals.tools.sync_department", "nomorals.sync.department"),
    ("nomorals.tools.system_profile_department", "nomorals.system_profile.department"),
    ("nomorals.community.group_gangs", "nomorals.games.join_codes"),
    ("nomorals.os.update", "nomorals.os.verify_install"),
    # The button surface renders rows for game outcomes: rematch
    # eligibility from games.fairness and the title a settle unlocked
    # from games.titles (View/Equip), and the combat-game set from
    # games.skills for the loss row (Browse skills / Shop gear).
    # The data has no lower home — all three are game-domain data —
    # and buttons_for_text is a pure text -> keyboard helper called
    # from the whole chat layer, so injecting the catalogs would
    # thread them through every caller.
    ("nomorals.social.chat.tgbot_buttons", "nomorals.games.fairness"),
    ("nomorals.social.chat.tgbot_buttons", "nomorals.games.skills"),
    ("nomorals.social.chat.tgbot_buttons", "nomorals.games.titles"),
    # Surfaced 2026-12-10 once the scan could run to completion (it
    # used to abort on the first unmapped package): L2/L4 importers
    # of L7 entry-point modules that are also libraries, and one L5
    # importer of the L7 CLI. The library-level pins above (archives
    # L4, museum L5) fix every importer except these four; these need
    # the import moved (or the callee moved down) in the importing
    # file — all four are outside this worker's exclusive list.
    ("nomorals.agents.benchmark", "nomorals.cli"),
    ("nomorals.media.trendclip.exhibitor", "nomorals.museum"),
    ("nomorals.storage.artifacts", "nomorals.archives"),
    ("nomorals.storage.backup", "nomorals.archives"),
    # music/ (L4, mapped 2026-12-12) search/download reach up into
    # connectors (L5) for the Spotify/SoundCloud adapters. The repair
    # is injecting those adapters (or moving them down); recorded
    # here, not blessed, with the same repair-by window.
    ("nomorals.music.search", "nomorals.connectors.spotify"),
    ("nomorals.music.search", "nomorals.connectors.wiring"),
    ("nomorals.music.search", "nomorals.connectors.soundcloud"),
    ("nomorals.music.download", "nomorals.connectors.spotify"),
    # Unmasked 2026-12-12 (stale-numbers audit): the scan used to
    # abort on unmapped music/, hiding these upward imports that
    # shipped since. Recorded with the same repair-by window, not
    # blessed — each repair moves the import (or the callee) down.
    ("nomorals.community.group_exchange", "nomorals.games.economy"),
    ("nomorals.memory.total_recall", "nomorals.partner.chat_profile"),
    ("nomorals.tools.economy", "nomorals.games.players"),
    ("nomorals.tools.economy", "nomorals.games.economy"),
    ("nomorals.tools.economy", "nomorals.tools.games"),
    ("nomorals.tools.economy", "nomorals.games.gear"),
    ("nomorals.tools.economy", "nomorals.games.achievements"),
    ("nomorals.tools.mcp_client", "nomorals.api.mcp_server"),
    # system-profile lane (2026-12-13): the L4 tool surface reaches up
    # into the L6 assembly organ (system_profile) and the L6 sampler
    # (os.resources, for the real power sampler — the sampler-less
    # fail-open monitor was the bug). Same pattern as the other tools
    # reaching up into their organs (tools/power, tools/mesh, ...);
    # the repair is the same as theirs (move the assembly down or
    # inject the sampler). Recorded, not blessed.
    ("nomorals.tools.system_profile", "nomorals.system_profile"),
    # (tools.power -> os.resources removed wave-3: os.resources is
    # pinned L5 and tools.power is pinned L5, so the pair is no
    # longer upward — the ratchet correctly demanded its removal.)
    # Wave-3 (learning/ mapped L5): learn.chat (L4) reaches up into
    # learning.surface, whose learner/tick composition is genuinely
    # L5 (research -> search.spine). Repair: move the chat control
    # surface down or inject it; recorded, not blessed.
    ("nomorals.learn.chat", "nomorals.learning.surface"),
    # Wave-3 unmasked: mapping learning/profiles let the upward scan
    # run to completion for the first time since those packages
    # shipped unmapped (the scan used to abort on profiles), exposing
    # these pre-existing upward imports. Recorded with repair-by
    # dates, not blessed — each repair moves the import (or callee)
    # down / injects the dependency: core backend adapters out of L1
    # (see test_core_has_no_intra_project_imports frozen set),
    # identity/social, media/computer -> visuals/os/system_profile,
    # commerce -> connectors, tools -> os/system_profile (pinning
    # those tools L6 would strand their L4/L5 importers), and
    # tgbot_buttons -> games.stats (same family as fairness/skills).
    ("nomorals.commerce.commands", "nomorals.connectors.registry"),
    ("nomorals.computer.screen_join", "nomorals.visuals.render"),
    ("nomorals.computer.screen_join", "nomorals.system_profile.apps"),
    ("nomorals.core.endpoint_backends", "nomorals.media_edit.generate"),
    ("nomorals.core.endpoint_backends", "nomorals.media_edit"),
    ("nomorals.core.endpoint_backends", "nomorals.media_edit.intent"),
    ("nomorals.core.endpoint_backends", "nomorals.media.videogen.pipeline"),
    ("nomorals.core.endpoint_backends", "nomorals.media_edit.segment"),
    ("nomorals.core.endpoint_backends", "nomorals.integrations.stt"),
    ("nomorals.core.endpoint_backends", "nomorals.browser.fallback"),
    ("nomorals.core.endpoint_backends", "nomorals.accounts.vault"),
    ("nomorals.core.endpoint_backends", "nomorals.storage.db"),
    ("nomorals.core.error_system", "nomorals.scheduler.ensure"),
    ("nomorals.identity.chat", "nomorals.social.chat.owner_system"),
    ("nomorals.media.edit_engine.render3d_software", "nomorals.visuals.raster3d"),
    ("nomorals.media.facemesh.capture", "nomorals.os.host_access"),
    ("nomorals.media.motion_studio.diagram3d", "nomorals.visuals.raster3d"),
    ("nomorals.media.motion_studio.diagram3d", "nomorals.visuals.spec"),
    ("nomorals.social.chat.tgbot_buttons", "nomorals.games.stats"),
    ("nomorals.tools.host_access", "nomorals.os"),
    ("nomorals.tools.installed_apps", "nomorals.system_profile.apps"),
    # Wave-14G: trading_journal (L4) records finance department
    # learning via finance.department (L5), fail-open lazy import.
    # Repair: inject the recorder or move it to core; recorded,
    # not blessed (pinning trading_journal L5 would strand its
    # L4 goals importers).
    ("nomorals.finance.trading_journal", "nomorals.finance.department"),
})

#: Repair-by date (ISO) + reason for every grandfathered pair (M-6).
#: A pair whose date has passed fails
#: :meth:`TestLayering.test_known_violations_have_expiry` — the
#: grandfathering is a scheduled repair, not a permanent exemption.
#: Dates were set 2026-12-09 (audit) with a six-month repair window.
KNOWN_VIOLATION_EXPIRY: dict[tuple[str, str], str] = {
    ("nomorals.community.group_gangs", "nomorals.games.join_codes"): "2027-06-30",
    ("nomorals.os.update", "nomorals.os.verify_install"): "2027-06-30",
    ("nomorals.social.chat.tgbot_buttons", "nomorals.games.fairness"): "2027-06-30",
    ("nomorals.social.chat.tgbot_buttons", "nomorals.games.skills"): "2027-06-30",
    ("nomorals.social.chat.tgbot_buttons", "nomorals.games.titles"): "2027-06-30",
    ("nomorals.agents.benchmark", "nomorals.cli"): "2027-06-30",
    ("nomorals.media.trendclip.exhibitor", "nomorals.museum"): "2027-06-30",
    ("nomorals.storage.artifacts", "nomorals.archives"): "2027-06-30",
    ("nomorals.storage.backup", "nomorals.archives"): "2027-06-30",
    ("nomorals.music.search", "nomorals.connectors.spotify"): "2027-06-30",
    ("nomorals.music.search", "nomorals.connectors.wiring"): "2027-06-30",
    ("nomorals.music.search", "nomorals.connectors.soundcloud"): "2027-06-30",
    ("nomorals.music.download", "nomorals.connectors.spotify"): "2027-06-30",
    ("nomorals.community.group_exchange", "nomorals.games.economy"): "2027-06-30",
    ("nomorals.memory.total_recall", "nomorals.partner.chat_profile"): "2027-06-30",
    ("nomorals.tools.economy", "nomorals.games.players"): "2027-06-30",
    ("nomorals.tools.economy", "nomorals.games.economy"): "2027-06-30",
    ("nomorals.tools.economy", "nomorals.tools.games"): "2027-06-30",
    ("nomorals.tools.economy", "nomorals.games.gear"): "2027-06-30",
    ("nomorals.tools.economy", "nomorals.games.achievements"): "2027-06-30",
    ("nomorals.tools.mcp_client", "nomorals.api.mcp_server"): "2027-06-30",
    ("nomorals.tools.system_profile", "nomorals.system_profile"): "2027-06-30",
    ("nomorals.learn.chat", "nomorals.learning.surface"): "2027-06-30",
    ("nomorals.commerce.commands", "nomorals.connectors.registry"): "2027-06-30",
    ("nomorals.computer.screen_join", "nomorals.visuals.render"): "2027-06-30",
    ("nomorals.computer.screen_join", "nomorals.system_profile.apps"): "2027-06-30",
    ("nomorals.core.endpoint_backends", "nomorals.media_edit.generate"): "2027-06-30",
    ("nomorals.core.endpoint_backends", "nomorals.media_edit"): "2027-06-30",
    ("nomorals.core.endpoint_backends", "nomorals.media_edit.intent"): "2027-06-30",
    ("nomorals.core.endpoint_backends", "nomorals.media.videogen.pipeline"): "2027-06-30",
    ("nomorals.core.endpoint_backends", "nomorals.media_edit.segment"): "2027-06-30",
    ("nomorals.core.endpoint_backends", "nomorals.integrations.stt"): "2027-06-30",
    ("nomorals.core.endpoint_backends", "nomorals.browser.fallback"): "2027-06-30",
    ("nomorals.core.endpoint_backends", "nomorals.accounts.vault"): "2027-06-30",
    ("nomorals.core.endpoint_backends", "nomorals.storage.db"): "2027-06-30",
    ("nomorals.core.error_system", "nomorals.scheduler.ensure"): "2027-06-30",
    ("nomorals.identity.chat", "nomorals.social.chat.owner_system"): "2027-06-30",
    ("nomorals.media.edit_engine.render3d_software", "nomorals.visuals.raster3d"): "2027-06-30",
    ("nomorals.media.facemesh.capture", "nomorals.os.host_access"): "2027-06-30",
    ("nomorals.media.motion_studio.diagram3d", "nomorals.visuals.raster3d"): "2027-06-30",
    ("nomorals.media.motion_studio.diagram3d", "nomorals.visuals.spec"): "2027-06-30",
    ("nomorals.social.chat.tgbot_buttons", "nomorals.games.stats"): "2027-06-30",
    ("nomorals.tools.host_access", "nomorals.os"): "2027-06-30",
    ("nomorals.tools.installed_apps", "nomorals.system_profile.apps"): "2027-06-30",
    ("nomorals.tools.api_department", "nomorals.api"): "2027-06-30",
    ("nomorals.tools.console_department", "nomorals.console"): "2027-06-30",
    ("nomorals.tools.relay_department", "nomorals.relay"): "2027-06-30",
    ("nomorals.tools.triage_department", "nomorals.triage"): "2027-06-30",
    ("nomorals.tools.codews_department", "nomorals.codews"): "2027-06-30",
    ("nomorals.tools.learning_department", "nomorals.learning"): "2027-06-30",
    ("nomorals.tools.power_department", "nomorals.power"): "2027-06-30",
    ("nomorals.tools.agency_department", "nomorals.agency"): "2027-06-30",
    ("nomorals.tools.autonomy_department", "nomorals.autonomy"): "2027-06-30",
    ("nomorals.tools.context_department", "nomorals.context"): "2027-06-30",
    ("nomorals.tools.impossible_department", "nomorals.impossible"): "2027-06-30",
    ("nomorals.tools.stream_department", "nomorals.stream"): "2027-06-30",
    ("nomorals.tools.cmdline_department", "nomorals.cmdline"): "2027-06-30",
    ("nomorals.tools.health_department", "nomorals.health.department"): "2027-06-30",
    ("nomorals.tools.immune_department", "nomorals.immune.department"): "2027-06-30",
    ("nomorals.tools.mesh_department", "nomorals.mesh"): "2027-06-30",
    ("nomorals.tools.missions_department", "nomorals.missions.department"): "2027-06-30",
    ("nomorals.tools.partner_department", "nomorals.agents.partner.department"): "2027-06-30",
    ("nomorals.tools.travel_department", "nomorals.travel.department"): "2027-06-30",
    ("nomorals.tools.triggers_department", "nomorals.triggers.department"): "2027-06-30",
    ("nomorals.builders.verify", "nomorals.builders.department"): "2027-06-30",
    ("nomorals.tools.partner_department", "nomorals.partner.department"): "2027-06-30",
    ("nomorals.tools.backup_department", "nomorals.backup.department"): "2027-06-30",
    ("nomorals.tools.builders_department", "nomorals.builders.department"): "2027-06-30",
    ("nomorals.tools.sync_department", "nomorals.sync.department"): "2027-06-30",
    ("nomorals.tools.system_profile_department", "nomorals.system_profile.department"): "2027-06-30",
    ("nomorals.finance.trading_journal", "nomorals.finance.department"): "2027-06-30",
}

#: Imports of modules that do not exist in the tree (CR-15 follow-up).
#: ``nomorals.agents.arena_researcher.survey`` imports
#: ``nomorals.top_level_layer`` — a module that was never created;
#: ``TOP_LEVEL_LAYER`` lives in this test file, not in ``nomorals/``.
#: The import is guarded by try/except in survey.py:244 (it falls back
#: to ``{}``), so it is silent at runtime, but it is still a broken
#: import: production code must not import a test-only constant. The
#: real fix (outside this file — ``nomorals/agents/**`` is another
#: worker's) is to move ``TOP_LEVEL_LAYER`` into ``nomorals/`` proper
#: (e.g. a new ``nomorals/core/layering.py``) or inline the mapping in
#: survey.py. Until then the pair is grandfathered here with a
#: repair-by date, exactly like :data:`KNOWN_VIOLATIONS` — it is
#: tracked debt, not a silent exemption. :func:`scan_missing_imports`
#: fails the test if a NEW missing import appears or this one stops
#: occurring.
# All three pre-existing broken imports were fixed in the 2026-12-09
# audit fix (survey.py inlines TOP_LEVEL_LAYER, workflow/script.py
# uses ..build_swarm, blender_live.py uses .directed.motion_score),
# so the frozen set is now empty — the test fails if a new broken
# import appears, and fails if a stale entry is left here.
KNOWN_MISSING_IMPORTS: frozenset[tuple[str, str]] = frozenset()

#: Repair-by date (ISO) for every pair in :data:`KNOWN_MISSING_IMPORTS`.
MISSING_IMPORT_EXPIRY: dict[tuple[str, str], str] = {}

#: Files that may dynamically import ``nomorals.*`` by dotted name — the
#: audited loaders. :func:`scan_dynamic_imports` exempts them; every
#: other dynamic import is frozen by :data:`KNOWN_DYNAMIC_IMPORTS`.
DYNAMIC_IMPORT_LOADERS: frozenset[str] = frozenset({
    "nomorals/tools/registry.py",
    "nomorals/llm/providers/registry.py",
    # CLI lazy boot (2026-12-22): dispatch._resolve and the
    # commands package __getattr__ import exactly one command
    # handler module on first use, validated against the static
    # _LAZY_HANDLERS/_LAZY tables in the same files (same L7
    # package, no upward leg) — importing all ~180 command modules
    # at boot made --help/settings-only commands pay full estate.
    "nomorals/cmdline/dispatch.py",
    "nomorals/cmdline/commands/__init__.py",
})

#: Known dynamic (``importlib.import_module`` / ``__import__``) imports
#: of ``nomorals.*`` outside the audited loaders, as (file, target)
#: pairs (M-6). The static scan cannot see these, so this ratchet is
#: the gate: a NEW pair fails the test (review it before adding), and
#: a listed pair that stops occurring must be removed here. Several
#: pairs below are upward imports in disguise (e.g. ``tools/wisdom``
#: L4 → ``wisdom`` L5, ``ta/feeds`` L3 → ``connectors`` L5,
#: ``missions/*`` → ``os`` L6) — they are recorded, not blessed; the
#: ratchet's job is to stop the set growing, and each repair removes
#: its pair. Measured 2026-12-09 at HEAD e6a9545.
KNOWN_DYNAMIC_IMPORTS: frozenset[tuple[str, str]] = frozenset({
    ("nomorals/sources/__init__.py", ".{...}"),  # wave-12 lazy PEP-562 corporation exports
    ("nomorals/device_takeover/__init__.py", ".{...}"),  # wave-44 lazy PEP-562 exports, same package
    ("nomorals/storage/department.py", "nomorals.storage.{...}"),
    ("nomorals/storage/vectors.py", "nomorals.native"),  # wave-71 sys.modules-honouring optional native load
    ("nomorals/skills/department.py", "nomorals.skills.{...}"),  # wave-10 specialist probe
    ("nomorals/builders/department.py", "nomorals.builders.{...}"),
    ("nomorals/ta/department.py", "nomorals.ta.{...}"),
    ("nomorals/commerce/department.py", "nomorals.commerce.{...}"),
    ("nomorals/travel/department.py", "nomorals.travel.{...}"),
    ("nomorals/computer/__init__.py", ".{...}"),
    # wave-8 department specialist lazy intra-package imports.
    ("nomorals/agency/department.py", "nomorals.agency.{...}"),
    ("nomorals/autonomy/department.py", "nomorals.autonomy.{...}"),
    ("nomorals/community/department.py", "nomorals.community.{...}"),
    ("nomorals/context/department.py", "nomorals.context.{...}"),
    ("nomorals/impossible/department.py", "nomorals.impossible.{...}"),
    ("nomorals/music_sources/department.py", "nomorals.music_sources.{...}"),
    ("nomorals/plugins/department.py", "nomorals.plugins.{...}"),
    ("nomorals/scheduler/department.py", "nomorals.scheduler.{...}"),
    ("nomorals/stream/department.py", "nomorals.stream.{...}"),
    ("nomorals/webgames/department.py", "nomorals.webgames.{...}"),
    ("nomorals/organs_bus/department.py", "nomorals.core.runtune"),
    ("nomorals/organs_bus/department.py", "nomorals.core.department_learning"),
    ("nomorals/triage/__init__.py", ".{...}"),
    ("nomorals/console/__init__.py", ".department"),
    ("nomorals/media/resolver.py", "nomorals.media.sources"),
    # media façade lazy sub-engine access (same-package only,
    # validated against SUBPACKAGES/_MEDIA_MODULES before import)
    ("nomorals/media/__init__.py", ".{...}"),
    ("nomorals/missions/runner.py", "nomorals.os.mission_state"),
    ("nomorals/missions/wiring.py", "nomorals.os.mission_state"),
    ("nomorals/os/launcher/pipeline.py", "nomorals.version"),
    ("nomorals/research/dev_answer.py", "nomorals.search.sources"),
    ("nomorals/research/dev_answer.py", "nomorals.search.federated"),
    ("nomorals/ta/feeds.py", "nomorals.connectors.registry"),
    ("nomorals/ta/feeds.py", "nomorals.integrations.market_data"),
    ("nomorals/tools/agents.py", "nomorals.agents.{...}"),
    ("nomorals/tools/agents.py", "nomorals.{...}"),
    ("nomorals/tools/finance.py", "nomorals.agents.financial_expert"),
    ("nomorals/tools/finance.py", "nomorals.integrations.market_data"),
    ("nomorals/tools/proxylab.py", "nomorals.agents.scheduler"),
    ("nomorals/tools/proxylab.py", "nomorals.connectors.registry"),
    ("nomorals/tools/proxylab.py", "nomorals.connectors.proxypool"),
    ("nomorals/tools/research.py", "nomorals.research.autonomy"),
    # Scheduler-internal tick tools lazy-load their run-once organs.
    ("nomorals/tools/scheduling.py", "nomorals.agents.email_triage"),
    ("nomorals/tools/scheduling.py", "nomorals.agents.redteam"),
    ("nomorals/tools/wisdom.py", "nomorals.wisdom.keeper"),
    ("nomorals/tools/wisdom.py", "nomorals.wisdom.autonomy"),
    ("nomorals/tools/wisdom.py", "nomorals.wisdom.ingestor"),
    ("nomorals/voice/vits/__init__.py", ".{...}"),
    # Recorded 2026-12-12 (stale-numbers audit): shipped since the
    # 2026-12-09 measurement, unrecorded until the scan ran again.
    ("nomorals/agents/partner/runtime_reach.py",
     "nomorals.connectors.registry"),
    # Slice 141: identity/service.py loads the unified scheduler by
    # dotted name because identity is L1 and scheduler is L4 — a
    # static import would invert the layers (the test's own
    # functions prove it: module_layer 1 < layer_of_dotted 4), and
    # there is no other route to the job: the scheduler offers no
    # job factory (no new_job/build_job/make_job/create_job), and
    # duck-typing the job is out because jobs persist through
    # dataclasses.asdict (UnifiedJob.to_dict) — only a real
    # UnifiedJob survives. The dynamic contract is the same one
    # the tool registry uses.
    ("nomorals/identity/service.py",
     "nomorals.scheduler.unified_scheduler"),
    # Slice 141: visuals/standalone.py probes each sibling module's
    # importability and reports per-module ok/error — the dynamic
    # import IS the probe; a static import would raise instead of
    # reporting a broken sibling. Same shape as the media/__init__
    # ".{...}" pair above.
    ("nomorals/visuals/standalone.py", ".{...}"),
    # Wave-7 department census probes (recorded wave-8): each
    # department organ import-probes its OWN package modules and
    # reports per-module ok/error; same shape as visuals above.
    ("nomorals/hardware/department.py", "nomorals.hardware.{...}"),
    ("nomorals/marketing/department.py", "nomorals.marketing.{...}"),
})


def _pin_for(dotted: str) -> int | None:
    """Longest-prefix MODULE_PINS match for a dotted path, else None."""
    parts = dotted.split(".")
    for i in range(len(parts), 0, -1):
        hit = MODULE_PINS.get(".".join(parts[:i]))
        if hit is not None:
            return hit
    return None


def module_layer(rel_path: Path) -> int:
    """Layer of a module, by its path under ``nomorals/``.

    CR-15: an unmapped PACKAGE fails loudly instead of defaulting to
    ``SHARED_LAYER`` (0), which used to exempt it from the check
    entirely. Top-level single modules (``__init__.py``, ``version.py``,
    ``compat.py`` and the other leaf/entry modules) keep
    ``SHARED_LAYER`` — they are leaves, not packages, and the fail
    rule applies to packages. A ``ValueError`` here names the package
    that needs a real layer entry in :data:`LAYERS` (or a
    :data:`MODULE_PINS` entry for the module).
    """
    parts = rel_path.with_suffix("").parts
    if len(parts) == 1:
        stem = parts[0]
        # A MODULE_PINS entry is the module's true layer and wins over
        # TOP_LEVEL_LAYER (e.g. museum.py is an L7 entry point by
        # TOP_LEVEL_LAYER but its library level is L5 — it imports
        # agents.apkforge.museum; without the pin its own layer would
        # be 7 while importers see 5, and a pin-1 import from it
        # would read as an upward import from layer 0).
        pin = _pin_for("nomorals." + stem)
        if pin is not None:
            return pin
        if stem in TOP_LEVEL_LAYER:
            return TOP_LEVEL_LAYER[stem]
        return SHARED_LAYER  # __init__.py, version.py, compat.py, leaves
    pin = _pin_for("nomorals." + ".".join(parts))
    if pin is not None:
        return pin
    head = parts[0]
    if head not in LAYERS:
        raise ValueError(
            f"unmapped package {head!r} in {rel_path}: give it a real "
            "layer in LAYERS (or a MODULE_PINS entry); unmapped packages "
            "no longer default to SHARED_LAYER (CR-15)")
    return LAYERS[head]


def _tracked_files() -> list[Path] | None:
    """Package files in the git index, or None when git cannot say.

    The architecture gate guards the TRACKED tree: an untracked stray
    file (a scratch module, a half-written experiment, a leftover from
    another tool) is not part of the codebase and must not fail — or
    even be parsed by — the gate.  The self-update health check relies
    on this: it walks the tree the pull installed, not whatever else
    happens to sit on the host's disk.  When git cannot answer (an
    exported tree, git missing), None tells the caller to fall back
    to the plain filesystem walk.
    """
    repo_root = PACKAGE_ROOT.parent
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo_root), "ls-files", "-z", "--full-name",
             "--", "nomorals"],
            capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    names = proc.stdout.decode("utf-8", "replace").split("\0")
    files = sorted(
        p for p in ((repo_root / name) for name in names
                    if name.endswith(".py"))
        if p.is_file())
    return files or None


def iter_modules(*, include_untracked: bool = False) -> list[Path]:
    """Package modules to scan.

    By default the git-tracked tree only (the self-update health gate
    relies on that: it walks the tree the pull installed). With
    ``include_untracked=True`` (the test below uses it — M-6: untracked
    files were never scanned, so a stray module could violate layering
    invisibly) untracked ``nomorals/**/*.py`` files are included too.
    Set ``NM_LAYERING_INCLUDE_UNTRACKED=0`` to force tracked-only.
    """
    import os as _os

    if _os.environ.get("NM_LAYERING_INCLUDE_UNTRACKED", "") == "0":
        include_untracked = False
    tracked = _tracked_files()
    if tracked is None:
        from nomorals.core.source_index import python_files

        return python_files(PACKAGE_ROOT)
    if not include_untracked:
        return tracked
    # String-set difference over a pruned walk (wave 68): the old
    # shape resolve()d every tracked and walked path (~8,000
    # realpath calls) on every scan.
    from nomorals.core.source_index import python_files

    repo_root = PACKAGE_ROOT.parent
    seen = {p.relative_to(repo_root).as_posix() for p in tracked}
    extra = [p for p in python_files(PACKAGE_ROOT)
             if p.relative_to(repo_root).as_posix() not in seen]
    return tracked + extra


def imported_nomorals(tree: ast.AST, module_parts: tuple[str, ...]) -> list[tuple[str, int]]:
    """Yield (imported dotted path, source line) for every nomorals import."""
    found: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("nomorals"):
                    found.append((alias.name, node.lineno))
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                # Relative import: resolve against the importing module's full
                # dotted path, *including* the top-level package.  A naive
                # resolution drops the 'nomorals' prefix for cross-package
                # relative imports (``from ..core import x`` in
                # ``nomorals/accounts/y.py`` means ``nomorals.core``), which
                # silently exempts the codebase's dominant import idiom from
                # every layer check.  That was a real blind spot: fixed
                # 2026-10-01 after a code audit showed most cross-package
                # imports use the double-dot style.
                full = ("nomorals",) + module_parts
                if module_parts[-1] == "__init__":
                    pkg = full
                else:
                    pkg = full[:-1]  # containing package of the module
                if node.level - 1 <= len(pkg):
                    base = pkg[: len(pkg) - (node.level - 1)]
                else:  # deeper than the tree: malformed; leave unresolved
                    base = ()
                target = ".".join([*base, node.module] if node.module else base)
                targets = [target]
                if not node.module:
                    # ``from . import sibling`` imports the sibling modules,
                    # not the package itself — attribute to each sibling.
                    targets = [".".join([*base, a.name.split(".")[0]])
                               for a in node.names if a.name != "*"]
            elif node.module and node.module.startswith("nomorals"):
                targets = [node.module]
            else:
                continue
            for target in targets:
                if target.startswith("nomorals"):
                    found.append((target, node.lineno))
    return found


def layer_of_dotted(dotted: str) -> int:
    pin = _pin_for(dotted)
    if pin is not None:
        return pin
    parts = dotted.split(".")
    if len(parts) < 2:
        return SHARED_LAYER
    head = parts[1]
    if head in SHARED:
        return SHARED_LAYER
    if head in TOP_LEVEL_LAYER:
        # A top-level module (``nomorals.cli``, ``nomorals.execbox``)
        # imported by dotted name: it is an entry point at its layer.
        return TOP_LEVEL_LAYER[head]
    if head.startswith("_"):
        # Dunder/private module paths (``nomorals.__init__.version``):
        # leaves, not packages.
        return SHARED_LAYER
    if head not in LAYERS:
        if not (PACKAGE_ROOT / head).exists() \
                and not (PACKAGE_ROOT / f"{head}.py").exists():
            # Not a package at all — the import target does not exist
            # in the tree (a broken import, not an unmapped layer).
            # Distinguished from the unmapped-package case so the
            # failure message names the real defect.
            raise ValueError(
                f"import of nonexistent module {dotted!r}: no "
                f"{head!r} package or module under nomorals/ — fix the "
                "import (or grandfather it in KNOWN_MISSING_IMPORTS "
                "with a repair-by date)")
        raise ValueError(
            f"unmapped package {head!r} in import {dotted!r}: give it a "
            "real layer in LAYERS (CR-15)")
    return LAYERS[head]


class _ModuleFacts(NamedTuple):
    """One file's layering facts, computed once per process.

    Slice 143: the layering file used to parse the same 3,280-file
    tree ~13 times per run — once in each of the three scan functions
    (``scan_layering`` / ``scan_missing_imports`` /
    ``scan_dynamic_imports``), once in ``test_every_module_parses``,
    once in ``test_public_api_is_declared``, once in
    ``test_core_has_no_intra_project_imports`` (core subset), and
    once inside each of eight pin tests' "who statically imports
    this module" loops — each full-tree pass ~20 s of parse plus
    ~10 s of walk, so the ~13 passes are nearly the whole file
    runtime (baselines: 413 s / 351 s). Every scan reads the same
    facts from the same files, so they are computed once here and shared.

    Only the *derived* facts are cached, never the ``ast`` trees:
    holding all 3,280 trees costs ~2.7 GB RSS (measured, slice 143
    profile) on a tree that is 73 MB of source; the derived facts
    (import targets, dynamic targets, ``__all__`` names) are a few
    tens of MB. The tree is parsed, mined, and dropped per file.
    """

    imports: tuple[tuple[str, int], ...]
    dynamic: frozenset[str]
    all_names: tuple[str, ...] | None


#: Per-file facts cache, keyed on (path, mtime_ns, size). Files do
#: not change mid-run; the key re-parses any file that does, so a
#: mid-run edit can never serve stale facts to a later scan.
_FACTS_CACHE: dict[tuple[str, int, int], _ModuleFacts] = {}


def _dynamic_import_targets(tree: ast.AST) -> frozenset[str]:
    """Dynamic ``importlib.import_module`` / ``__import__`` targets in
    one tree. The exact rule ``scan_dynamic_imports`` used before
    slice 143 (literal strings verbatim, f-strings with ``{...}`` for
    interpolated parts, only targets naming ``nomorals`` or starting
    with ``"."``), factored out so the scan and the cache agree."""
    found: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        is_import = False
        if isinstance(func, ast.Attribute) and func.attr == "import_module" or isinstance(func, ast.Name) and func.id in ("import_module", "__import__"):
            is_import = True
        if not is_import or not node.args:
            continue
        arg = node.args[0]
        target: str | None = None
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            target = arg.value
        elif isinstance(arg, ast.JoinedStr):
            parts = []
            for value in arg.values:
                if isinstance(value, ast.Constant):
                    parts.append(str(value.value))
                else:
                    parts.append("{...}")
            target = "".join(parts)
        if target and ("nomorals" in target or target.startswith(".")):
            found.add(target)
    return frozenset(found)


def _declared_all(tree: ast.AST) -> tuple[str, ...] | None:
    """Top-level ``__all__`` names declared in one tree, or None.

    The exact rule ``test_public_api_is_declared`` used before slice
    143: the last top-level ``__all__`` assignment whose value is a
    list/tuple of string constants wins; a non-list/tuple value
    leaves the previous declaration standing."""
    declared: list[str] | None = None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == "__all__":
                    if isinstance(node.value, (ast.List, ast.Tuple)):
                        declared = [
                            e.value
                            for e in node.value.elts
                            if isinstance(e, ast.Constant) and isinstance(e.value, str)
                        ]
    return tuple(declared) if declared is not None else None


def _module_facts(path: Path) -> _ModuleFacts:
    """Layering facts for one file, parsed once and shared.

    Raises exactly what a direct ``ast.parse`` of the file raises
    (``SyntaxError`` / ``UnicodeDecodeError`` / ``OSError``) — the
    callers that used to catch those around the parse catch them
    around this call instead, and the callers that used to let them
    propagate still do. A failed parse is never cached.
    """
    st = path.stat()
    key = (str(path), st.st_mtime_ns, st.st_size)
    error = _FACTS_ERRORS.get(key)
    if error is not None:
        _raise_facts_error(error)
    facts = _FACTS_CACHE.get(key)
    if facts is None:
        tree = ast.parse(path.read_text(encoding="utf-8"),
                         filename=str(path))
        module_parts = tuple(
            path.relative_to(PACKAGE_ROOT).with_suffix("").parts)
        facts = _ModuleFacts(
            imports=tuple(imported_nomorals(tree, module_parts)),
            dynamic=_dynamic_import_targets(tree),
            all_names=_declared_all(tree),
        )
        _FACTS_CACHE[key] = facts
    return facts


#: Parse failures from the bulk prefetch, keyed like _FACTS_CACHE.
#: _module_facts re-raises them with the original exception type,
#: so callers catching SyntaxError/UnicodeDecodeError around the
#: parse keep working whether facts came from disk or a parse.
_FACTS_ERRORS: dict[tuple[str, int, int], list] = {}


def _raise_facts_error(error: list) -> None:
    kind, message, filename, lineno, offset, text = error
    if kind == "SyntaxError":
        raise SyntaxError(message, (filename, lineno, offset, text))
    raise UnicodeDecodeError("utf-8", b"", 0, 1, message)


def _ensure_facts(paths: list[Path]) -> None:
    """Bulk-load layering facts for ``paths`` via core.source_index.

    Wave 68: the in-process cache (slice 143) still paid a full
    package parse in every process — every suite chunk and every
    self-update health gate.  Facts are small and JSON-able, so
    they now also live in the shared on-disk source index,
    revalidated per file by stat/content hash; this fills
    _FACTS_CACHE from there and _module_facts serves identity-
    stable records exactly as before.
    """
    missing: list[tuple[Path, tuple[str, int, int]]] = []
    for path in paths:
        st = path.stat()
        key = (str(path), st.st_mtime_ns, st.st_size)
        if key not in _FACTS_CACHE and key not in _FACTS_ERRORS:
            missing.append((path, key))
    if not missing:
        return
    from nomorals.core.source_index import cached_file_facts

    def extract(path: Path, raw: bytes):
        try:
            tree = ast.parse(raw.decode("utf-8"), filename=str(path))
        except SyntaxError as exc:
            return {"error": ["SyntaxError", exc.msg or str(exc),
                              exc.filename, exc.lineno, exc.offset,
                              exc.text]}
        except UnicodeDecodeError as exc:
            return {"error": ["UnicodeDecodeError", str(exc),
                              None, None, None, None]}
        module_parts = tuple(
            path.relative_to(PACKAGE_ROOT).with_suffix("").parts)
        return {
            "imports": [list(pair) for pair in
                        imported_nomorals(tree, module_parts)],
            "dynamic": sorted(_dynamic_import_targets(tree)),
            "all": (list(declared) if (declared := _declared_all(tree))
                    is not None else None),
        }

    repo_root = PACKAGE_ROOT.parent
    # NO prefilter: a syntax-error file with neither "import" nor
    # "__all__" (``def broken(:``) must still reach extract so its
    # parse error is recorded and re-raised — the old prefilter
    # cached it as an empty record and the update health gate
    # waved a tracked syntax error through as healthy (wave 70).
    # Namespace bumped: negative entries cached under the old
    # prefilter meaning must never serve again.
    facts = cached_file_facts(
        "layering-module-facts-v2", repo_root,
        [path for path, _key in missing],
        prefilter=None, extract=extract)
    for path, key in missing:
        rel = path.relative_to(repo_root).as_posix()
        found = facts.get(rel)
        if found is None:
            # No facts in this content — the empty record.
            _FACTS_CACHE[key] = _ModuleFacts((), frozenset(), None)
        elif "error" in found:
            _FACTS_ERRORS[key] = found["error"]
        else:
            _FACTS_CACHE[key] = _ModuleFacts(
                imports=tuple((target, lineno)
                              for target, lineno in found["imports"]),
                dynamic=frozenset(found["dynamic"]),
                all_names=(tuple(found["all"])
                           if found["all"] is not None else None),
            )


def _static_importers(dotted: str) -> list[str]:
    """Dotted names of modules that statically import ``dotted``.

    Slice 143: the eight pin tests that used to answer this with
    their own full-tree parse-and-walk loop (one ~26 s pass each)
    now read the shared per-file facts. Same walk
    (``iter_modules(include_untracked=True)``, same order, the
    module itself skipped), same answer.
    """
    found: list[str] = []
    paths = iter_modules(include_untracked=True)
    _ensure_facts(paths)
    for path in paths:
        rel = path.relative_to(PACKAGE_ROOT)
        module_parts = tuple(rel.with_suffix("").parts)
        odotted = "nomorals." + ".".join(module_parts)
        if odotted == dotted:
            continue
        targets = {t for t, _ in _module_facts(path).imports}
        if dotted in targets:
            found.append(odotted)
    return found


def scan_missing_imports() -> set[tuple[str, str]]:
    """All static imports of ``nomorals.*`` modules that do not exist
    in the tree, as (importer, target) pairs. ``layer_of_dotted``
    raises ``ValueError`` for them; this collects them so the test
    below can ratchet them (new ones fail, stale ones fail)."""
    found: set[tuple[str, str]] = set()
    paths = iter_modules(include_untracked=True)
    _ensure_facts(paths)
    for path in paths:
        rel = path.relative_to(PACKAGE_ROOT)
        module_parts = tuple(rel.with_suffix("").parts)
        importer = "nomorals." + ".".join(module_parts)
        try:
            imports = _module_facts(path).imports
        except (SyntaxError, UnicodeDecodeError, OSError):
            continue
        for target, _lineno in imports:
            try:
                layer_of_dotted(target)
            except ValueError as exc:
                if "nonexistent module" in str(exc):
                    found.add((importer, target))
    return found


def scan_dynamic_imports() -> set[tuple[str, str]]:
    """All dynamic ``importlib.import_module`` / ``__import__`` imports
    of ``nomorals.*`` outside the audited loaders, as (file, target)
    pairs. Literal string targets are recorded verbatim; f-string
    targets are recorded with ``{...}`` in place of the interpolated
    part. Relative imports (``".{...}"``) are recorded as written.
    The audited loaders (:data:`DYNAMIC_IMPORT_LOADERS`) are exempt —
    loading tool/provider modules by dotted name is their job.
    """
    found: set[tuple[str, str]] = set()
    paths = iter_modules()
    _ensure_facts(paths)
    for path in paths:
        rel = str(path.relative_to(PACKAGE_ROOT.parent))
        if rel in DYNAMIC_IMPORT_LOADERS:
            continue
        try:
            targets = _module_facts(path).dynamic
        except (SyntaxError, UnicodeDecodeError, OSError):
            continue
        for target in targets:
            found.add((rel, target))
    return found


def scan_layering(*, include_untracked: bool = True
                  ) -> tuple[list[str], list[str],
                             set[tuple[str, str]], set[str]]:
    """Scan the package once, classifying every upward import.

    Returns ``(new_lines, known_lines, seen_pairs, scanned)``:
    ``new_lines`` are the violation lines whose (importer, target)
    pair is NOT in KNOWN_VIOLATIONS; ``known_lines`` are the
    grandfathered ones; ``seen_pairs`` is every violating pair
    observed; ``scanned`` is the dotted name of every module the
    scan covered.  Shared by the test below and the self-update
    health gate (nomorals/os/update.py), which applies subset
    semantics over the same baseline: an update is healthy when
    ``new_lines`` is empty, however many grandfathered lines remain
    — or stop occurring. The suite scan includes untracked files
    (M-6: a stray module must not violate invisibly); the update
    health gate passes ``include_untracked=False`` — it walks the
    tree the pull installed, and an untracked stray (even a syntax
    error) must not roll back a healthy update (wave-30 queue).
    """
    new_lines: list[str] = []
    known_lines: list[str] = []
    seen_pairs: set[tuple[str, str]] = set()
    scanned: set[str] = set()
    paths = iter_modules(include_untracked=include_untracked)
    _ensure_facts(paths)
    for path in paths:
        rel = path.relative_to(PACKAGE_ROOT)
        own_layer = module_layer(rel)
        module_parts = tuple(rel.with_suffix("").parts)
        importer = "nomorals." + ".".join(module_parts)
        scanned.add(importer)
        for target, lineno in _module_facts(path).imports:
            try:
                target_layer = layer_of_dotted(target)
            except ValueError:
                # A broken import (target module does not exist) is
                # not a layer violation: it is tracked separately by
                # KNOWN_MISSING_IMPORTS / test_missing_imports_are_frozen.
                # Anything else (a real but unmapped package) re-raises.
                if (importer, target) in KNOWN_MISSING_IMPORTS:
                    continue
                raise
            if target_layer > own_layer:
                pair = (importer, target)
                seen_pairs.add(pair)
                line = (f"{rel}:{lineno} (L{own_layer}) imports "
                        f"{target} (L{target_layer})")
                if pair in KNOWN_VIOLATIONS:
                    known_lines.append(line)
                else:
                    new_lines.append(line)
    return new_lines, known_lines, seen_pairs, scanned


class TestLayering(unittest.TestCase):
    def test_every_module_parses(self) -> None:
        modules = iter_modules()
        _ensure_facts(modules)
        self.assertGreater(len(modules), 10, "package appears to be missing modules")
        for path in modules:
            with self.subTest(module=str(path.relative_to(PACKAGE_ROOT))):
                # Slice 143: _module_facts parses the file (raising
                # exactly as ast.parse would on a broken one) and
                # shares the result with the scans below — the parse
                # still happens in-process for every module, once.
                _module_facts(path)

    def test_scan_facts_are_shared_across_scans(self) -> None:
        """The full-tree scan is computed once per file, not once per scan (slice 143).

        ``_module_facts`` caches one file's layering facts (static
        imports, dynamic imports, ``__all__``) per process; every
        scan and every pin test's importer loop reads the same cached
        record. If a future refactor drops the sharing, this test
        fails instead of the file silently going back to ~400 s: the
        three scans run over the same cached record (identity, not
        just equality), and that record matches a fresh parse of the
        same file.
        """
        path = iter_modules()[0]
        first = _module_facts(path)
        scan_dynamic_imports()
        scan_missing_imports()
        scan_layering()
        self.assertIs(_module_facts(path), first)
        tree = ast.parse(path.read_text(encoding="utf-8"),
                         filename=str(path))
        parts = tuple(path.relative_to(PACKAGE_ROOT)
                      .with_suffix("").parts)
        self.assertEqual(first.imports,
                         tuple(imported_nomorals(tree, parts)))
        self.assertEqual(first.dynamic, _dynamic_import_targets(tree))
        self.assertEqual(first.all_names, _declared_all(tree))

    def test_no_upward_imports(self) -> None:
        violations, _known, seen_pairs, scanned = scan_layering()
        # Ratchet: every grandfathered pair whose importer module is
        # in the scanned tree must still occur.  If a repair lands,
        # its entry must be removed here — the failure tells you to.
        # (A pair whose importer is absent from the tree under scan —
        # this file copied over a minimal fixture tree — is out of
        # scope for that scan, not stale.)
        stale = {pair for pair in KNOWN_VIOLATIONS - seen_pairs
                 if pair[0] in scanned}
        self.assertEqual(
            stale, set(),
            "grandfathered violations that no longer occur — "
            "remove them from KNOWN_VIOLATIONS:\n  " + "\n  ".join(
                f"{a} -> {b}" for a, b in sorted(stale)),
        )
        self.assertEqual(violations, [], "layer violations:\n  " + "\n  ".join(violations))

    def test_builders_library_split(self) -> None:
        """The builders/ entry-point-vs-library split (slice 115).

        The library half is pinned below the L7 package so the L4
        tools surface and the L5 partner runtime import the pipeline
        directly: the five primitives are L1 core-only leaves and the
        template pipeline (scaffold/verify) is L4. The package itself
        stays L7 (its entry-point half: ``__init__`` re-export surface
        + ``deliver``). The two former package importers must reach
        the submodules, and the four names they need must be the same
        objects via either path (no behaviour change).
        """
        self.assertEqual(layer_of_dotted("nomorals.builders"), 7)
        self.assertEqual(layer_of_dotted("nomorals.builders.deliver"), 7)
        self.assertEqual(layer_of_dotted("nomorals.builders.app_builder"), 5)
        for dotted in ("nomorals.builders.export",
                       "nomorals.builders.install",
                       "nomorals.builders.run",
                       "nomorals.builders.smoke",
                       "nomorals.builders.style"):
            self.assertEqual(layer_of_dotted(dotted), 1, dotted)
        for dotted in ("nomorals.builders.scaffold",
                       "nomorals.builders.verify"):
            self.assertEqual(layer_of_dotted(dotted), 4, dotted)
        # The four names are the same objects via the package and via
        # the library submodules (the re-point changes the import path,
        # not the object). Use import_module, not `import ... as ...`:
        # the package re-exports `scaffold` the function, which
        # shadows the `scaffold` submodule attribute on the package.
        import importlib

        import nomorals.builders as pkg

        scaffold_mod = importlib.import_module("nomorals.builders.scaffold")
        verify_mod = importlib.import_module("nomorals.builders.verify")

        self.assertIs(pkg.KINDS, scaffold_mod.KINDS)
        self.assertIs(pkg.describe, scaffold_mod.describe)
        self.assertIs(pkg.scaffold, scaffold_mod.scaffold)
        self.assertIs(pkg.build_and_verify, verify_mod.build_and_verify)
        # Neither former package importer may import the bare package.
        for rel in ("tools/builders.py",
                    "agents/partner/runtime_system.py"):
            path = PACKAGE_ROOT / rel
            tree = ast.parse(path.read_text(encoding="utf-8"),
                             filename=str(path))
            parts = tuple(path.relative_to(PACKAGE_ROOT)
                          .with_suffix("").parts)
            targets = {t for t, _ in imported_nomorals(tree, parts)}
            self.assertNotIn("nomorals.builders", targets, rel)

    def test_tools_stream_composition_pin(self) -> None:
        """The stream tool is an L5 composition surface (slice 116).

        ``tools/stream.py`` is the production caller for both stream
        clients (its own docstring), orchestrating the L5 stream
        organ across its four actions — so it pins at L5, the T1.6
        agent-composition shape (tools.deals / tools.games /
        tools.services), and the stream organ itself stays L5. The
        pin removes exactly the 5 stream lines from the violation
        list (55 -> 50) and adds none. The composition still exists:
        the tool still imports the three stream submodules, and its
        status action still runs through the ``_poll`` leg.
        """
        self.assertEqual(layer_of_dotted("nomorals.tools.stream"), 5)
        for dotted in ("nomorals.stream",
                       "nomorals.stream._poll",
                       "nomorals.stream.dashboard_client",
                       "nomorals.stream.phone_client"):
            self.assertEqual(layer_of_dotted(dotted), 5, dotted)
        # The tool still composes the organ: it statically imports
        # all three stream submodules (the pin re-layers the
        # composer, it does not remove the composition).
        path = PACKAGE_ROOT / "tools/stream.py"
        tree = ast.parse(path.read_text(encoding="utf-8"),
                         filename=str(path))
        parts = tuple(path.relative_to(PACKAGE_ROOT)
                      .with_suffix("").parts)
        targets = {t for t, _ in imported_nomorals(tree, parts)}
        for dotted in ("nomorals.stream._poll",
                       "nomorals.stream.dashboard_client",
                       "nomorals.stream.phone_client"):
            self.assertIn(dotted, targets, dotted)
        # The _poll leg still runs: status with no server up answers
        # honestly and reports the knobs (max_drain_depth/page_limit
        # are called in the status branch — the values themselves are
        # the registered cap defaults, so assert the shape, not the
        # numbers).
        from nomorals.tools.stream import run_stream

        reply = run_stream(None, action="status")
        self.assertIn("down", reply)
        self.assertIn("page limit:", reply)
        self.assertIn("drain depth:", reply)
        # The only static importer is still the L7 CLI surface.
        cli_path = PACKAGE_ROOT / "cmdline/commands/stream.py"
        cli_tree = ast.parse(cli_path.read_text(encoding="utf-8"),
                             filename=str(cli_path))
        cli_parts = tuple(cli_path.relative_to(PACKAGE_ROOT)
                          .with_suffix("").parts)
        cli_targets = {t for t, _ in imported_nomorals(cli_tree,
                                                        cli_parts)}
        self.assertIn("nomorals.tools.stream", cli_targets)

    def test_finance_standalone_composition_pin(self) -> None:
        """The finance standalone surface is an L5 composition surface (slice 117).

        ``finance/standalone.py`` is the finance organ's composition
        surface: the status read composes the stores, the tick handlers
        delegate to the L5 alert-evaluation and digest engines, the
        ``nm ledger`` CLI dispatches to the L5 chat-command module, and
        the backends section probes the L5 FX engine — so it pins at L5,
        the T1.6 agent-composition shape (tools.stream, slice 116), and
        the finance organ itself stays split (package L4, agent-facing
        modules L5). The pin removes exactly the 4 remaining
        finance/standalone lines from the violation list (49 -> 45) and
        adds none; the fifth line went away by moving the shared piece
        down (AlertStore lives in finance/alert_store.py at L4, and the
        status count reaches it there). The composition still exists:
        standalone still imports alerts/digest/commands and the
        integrations package, and all four legs still run.
        """
        self.assertEqual(layer_of_dotted("nomorals.finance.standalone"), 5)
        for dotted in ("nomorals.finance.alerts",
                       "nomorals.finance.commands",
                       "nomorals.finance.digest",
                       "nomorals.finance.overview",
                       "nomorals.finance.tools"):
            self.assertEqual(layer_of_dotted(dotted), 5, dotted)
        self.assertEqual(layer_of_dotted("nomorals.finance.alert_store"), 4)
        self.assertEqual(layer_of_dotted("nomorals.finance"), 4)
        # The moved store is one object on both sides of the re-export,
        # and standalone reaches it at its L4 home, not via the L5 engine.
        from nomorals.finance import alert_store as store_mod
        from nomorals.finance import alerts as alerts_mod

        self.assertIs(alerts_mod.AlertStore, store_mod.AlertStore)
        self.assertIs(alerts_mod.Alert, store_mod.Alert)
        self.assertIs(alerts_mod.KIND_PRICE_ABOVE,
                      store_mod.KIND_PRICE_ABOVE)
        path = PACKAGE_ROOT / "finance/standalone.py"
        tree = ast.parse(path.read_text(encoding="utf-8"),
                         filename=str(path))
        parts = tuple(path.relative_to(PACKAGE_ROOT)
                      .with_suffix("").parts)
        targets = {t for t, _ in imported_nomorals(tree, parts)}
        for dotted in ("nomorals.finance.alerts",
                       "nomorals.finance.digest",
                       "nomorals.finance.commands",
                       "nomorals.integrations",
                       "nomorals.finance.alert_store"):
            self.assertIn(dotted, targets, dotted)
        # The AlertStore import itself comes from .alert_store: walk the
        # ImportFrom nodes (imported_nomorals only yields targets).
        alert_store_imports = [
            sorted(a.name for a in node.names)
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom)
            and node.module == "alert_store"]
        self.assertEqual(alert_store_imports, [["AlertStore"]])
        alerts_imports = [
            sorted(a.name for a in node.names)
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom)
            and node.module == "alerts"]
        self.assertNotIn(["AlertStore"], alerts_imports)
        # All four composed legs still run, offline on a tmp home.
        import tempfile
        from types import SimpleNamespace

        from nomorals.finance.alerts import AlertStore, add_alert
        from nomorals.finance.standalone import (
            finance_status,
            run_alert_tick,
            run_digest_tick,
            run_ledger_cli,
        )

        with tempfile.TemporaryDirectory() as tmp:
            settings = SimpleNamespace(home_path=tmp)
            # Backends leg (:261, FX engine probe) + counts leg (:174,
            # AlertStore at its L4 home) via the status read.
            status = finance_status(settings=settings)
            self.assertTrue(status["ok"])
            self.assertTrue(status["backends"]["fx"][
                "approximate_fallback_when_offline"])
            self.assertEqual(status["counts"]["alerts"], 0)
            # Alerts leg (:441): a seeded alert fires on injected prices.
            add_alert("price_above", "BTC", 100.0,
                      store=AlertStore(settings=settings))
            fired: list[str] = []
            result = run_alert_tick(
                settings=settings,
                notify=lambda title, body: fired.append(body),
                price_fn=lambda symbol, market: {
                    "price": 150.0, "change_pct_24h": 1.0},
                fx_fn=lambda base: None)
            self.assertEqual(result["fired"], 1)
            self.assertTrue(fired and "BTC" in fired[0])
            # Digest leg (:447): the weekly digest composes and reports.
            digest = run_digest_tick(SimpleNamespace(settings=settings))
            self.assertTrue(digest["ok"])
            self.assertIn("weekly money digest", digest["text"])
            # Commands leg (:486): the CLI dispatches to the chat module.
            code, out = run_ledger_cli(["bogus"], settings=settings)
            self.assertEqual(code, 2)
            self.assertIn("nm ledger", out)

    def test_tools_core_surfaces_composition_pin(self) -> None:
        """The core/context/meta surfaces tool is an L5 composition surface (slice 118).

        ``tools/core_surfaces.py`` is Devon's self-inspection surface:
        the ``context_engine`` tool composes the L5 context organ across
        its actions — budget profiles + ContextBudget/ContextEngine for
        budget/preview/build/compact, Section + BuiltContext +
        WasteDetector for waste, Section + audit_prefix_stability for
        cache — so it pins at L5, the T1.6 agent-composition shape
        (tools.stream, slice 116; finance/standalone, slice 117), and
        the context organ itself stays L5. The pin removes exactly the
        4 core_surfaces lines from the violation list (45 -> 41) and
        adds none. The composition still exists: the module still
        imports the context package + sections + engine, and all four
        context legs still run. The other two tools (core_config over
        core L1, organs over meta L2) are read-only inspection surfaces
        consumed by the same L5 partner runtime that imports this
        module, so pinning the file — not splitting it — is the honest
        side: the L5 runtime (agents/partner/runtime_meta) and the L7
        CLI are its only static importers, so 5 <= 5 <= 5 satisfies
        the pin rule.
        """
        self.assertEqual(layer_of_dotted("nomorals.tools.core_surfaces"), 5)
        self.assertEqual(layer_of_dotted("nomorals.tools"), 4)
        for dotted in ("nomorals.context",
                       "nomorals.context.sections",
                       "nomorals.context.engine"):
            self.assertEqual(layer_of_dotted(dotted), 5, dotted)
        # The module still composes the organ: it statically imports
        # the context package and both submodules (the pin re-layers
        # the composer, it does not remove the composition).
        path = PACKAGE_ROOT / "tools/core_surfaces.py"
        tree = ast.parse(path.read_text(encoding="utf-8"),
                         filename=str(path))
        parts = tuple(path.relative_to(PACKAGE_ROOT)
                      .with_suffix("").parts)
        targets = {t for t, _ in imported_nomorals(tree, parts)}
        for dotted in ("nomorals.context",
                       "nomorals.context.sections",
                       "nomorals.context.engine"):
            self.assertIn(dotted, targets, dotted)
        # All four context legs still run.
        from nomorals.tools.core_surfaces import context_data

        budget = context_data("budget")
        self.assertTrue(budget["ok"])
        self.assertAlmostEqual(sum(budget["allocations"].values()), 1.0,
                               places=3)
        preview = context_data("preview", "hello world " * 50, budget=200)
        self.assertTrue(preview["ok"], preview)
        self.assertIn("total_tokens", preview)
        waste = context_data("waste", "hello world " * 50)
        self.assertTrue(waste["ok"], waste)
        self.assertIn("reclaimable_tokens", waste)
        cache = context_data("cache", "hello world")
        self.assertTrue(cache["ok"], cache)
        self.assertIn("stable", cache)
        # The static importers are still the L5 partner runtime and
        # the L7 CLI surface (the registry loads the module
        # dynamically by dotted name, never by static import).
        for rel in ("agents/partner/runtime_meta.py",
                    "cmdline/commands/core_surfaces.py"):
            mod_path = PACKAGE_ROOT / rel
            mod_tree = ast.parse(mod_path.read_text(encoding="utf-8"),
                                 filename=str(mod_path))
            mod_parts = tuple(mod_path.relative_to(PACKAGE_ROOT)
                              .with_suffix("").parts)
            mod_targets = {t for t, _ in imported_nomorals(mod_tree,
                                                            mod_parts)}
            self.assertIn("nomorals.tools.core_surfaces", mod_targets, rel)

    def test_tools_craft_composition_pin(self) -> None:
        """The craft board tool is an L5 composition surface (slice 119).

        ``tools/craft.py`` is the craft cooperative board for Devon
        herself: board/coverage compose coverage_report +
        render_board/render_coverage from the craft package, status
        composes capability_status + render_capability_status, intake
        composes compose_for_goal from craft.run + coverage_report
        from craft.coverage, and run composes run_goal from craft.run
        — so it pins at L5, the T1.6 agent-composition shape
        (tools.stream, slice 116; tools/core_surfaces, slice 118),
        and the craft organ itself stays L5. The pin removes exactly
        the 4 craft lines from the violation list (41 -> 37) and adds
        none. The composition still exists: the module still imports
        the craft package + temporary + run + coverage, and all four
        read-only legs still run (the run leg is not exercised here —
        it creates a real mission and opens contracts). The tool has
        no production static importer at all — the registry loads it
        dynamically by dotted name and the `nm craft` CLI imports the
        craft organ directly — so 5 <= 5 <= (no importer) satisfies
        the pin rule.
        """
        self.assertEqual(layer_of_dotted("nomorals.tools.craft"), 5)
        self.assertEqual(layer_of_dotted("nomorals.tools"), 4)
        for dotted in ("nomorals.craft",
                       "nomorals.craft.coverage",
                       "nomorals.craft.temporary",
                       "nomorals.craft.run"):
            self.assertEqual(layer_of_dotted(dotted), 5, dotted)
        # The module still composes the organ: it statically imports
        # the craft package and the temporary/run/coverage submodules
        # (the pin re-layers the composer, it does not remove the
        # composition).
        path = PACKAGE_ROOT / "tools/craft.py"
        tree = ast.parse(path.read_text(encoding="utf-8"),
                         filename=str(path))
        parts = tuple(path.relative_to(PACKAGE_ROOT)
                      .with_suffix("").parts)
        targets = {t for t, _ in imported_nomorals(tree, parts)}
        for dotted in ("nomorals.craft",
                       "nomorals.craft.coverage",
                       "nomorals.craft.temporary",
                       "nomorals.craft.run"):
            self.assertIn(dotted, targets, dotted)
        # All four read-only legs still run. The craft tool function
        # is a closure inside register(registry), so drive it through
        # a minimal fake registry that captures the registered tool.
        from types import SimpleNamespace

        from nomorals.tools.craft import register

        class _FakeRegistry:
            def __init__(self) -> None:
                self.context = SimpleNamespace(db=None)
                self.tools: dict[str, object] = {}

            def register(self, name: str, description: str = "",
                         capability: object = None,
                         parameters: object = None) -> object:
                def deco(fn: object) -> object:
                    self.tools[name] = fn
                    return fn
                return deco

        fake = _FakeRegistry()
        register(fake)
        self.assertIn("craft", fake.tools)
        craft = fake.tools["craft"]
        board = craft(action="board")
        self.assertIn("board", board)
        self.assertIn("domains", board)
        coverage = craft(action="coverage")
        self.assertIn("coverage", coverage)
        status = craft(action="status", field="python")
        self.assertIn("status", status)
        intake = craft(action="intake", goal="ship the build pipeline")
        self.assertIn("intake", intake)
        self.assertIn("plan", intake)
        self.assertIn("domains", intake)
        # No production module statically imports the tool: the
        # registry loads it dynamically by dotted name, and the
        # `nm craft` CLI imports the craft organ directly.
        cli_path = PACKAGE_ROOT / "cmdline/commands/craft.py"
        cli_tree = ast.parse(cli_path.read_text(encoding="utf-8"),
                             filename=str(cli_path))
        cli_parts = tuple(cli_path.relative_to(PACKAGE_ROOT)
                          .with_suffix("").parts)
        cli_targets = {t for t, _ in imported_nomorals(cli_tree, cli_parts)}
        self.assertNotIn("nomorals.tools.craft", cli_targets)
        self.assertIn("nomorals.craft", cli_targets)

    def test_tools_sync_composition_pin(self) -> None:
        """The sync tool is an L5 composition surface (slice 120).

        ``tools/sync.py`` is the brain's handle on multi-device
        replication: status/keys/get/put/delete/push/pull/both/
        preview/history/gc/digest/peer/ns compose build_session +
        the surface ops from the sync package, publish/apply compose
        publish_from_context/apply_to_context from sync.producers,
        auto composes start/stop_autosync + autosync_stats from
        sync.jobs, and the __sync_tick__ scheduler tick registers
        under SYNC_TOOL from sync.jobs — so it pins at L5, the T1.6
        agent-composition shape (tools.stream, slice 116;
        tools/core_surfaces, slice 118; tools/craft, slice 119),
        and the sync organ itself stays L5. The pin removes exactly
        the 4 sync lines from the violation list (37 -> 33) and adds
        none. The composition still exists: the module still imports
        the sync package + sync.jobs, and every leg still runs (put/
        get/status/push/ns through the surface, publish through the
        producers, auto through the jobs, the tick through SYNC_TOOL).
        The tool has no production static importer at all — the
        registry loads it dynamically by dotted name and the `nm
        sync` CLI imports the sync organ directly — so
        5 <= 5 <= (no importer) satisfies the pin rule.
        """
        self.assertEqual(layer_of_dotted("nomorals.tools.sync"), 5)
        self.assertEqual(layer_of_dotted("nomorals.tools"), 4)
        for dotted in ("nomorals.sync",
                       "nomorals.sync.jobs",
                       "nomorals.sync.surface",
                       "nomorals.sync.producers"):
            self.assertEqual(layer_of_dotted(dotted), 5, dotted)
        # The module still composes the organ: it statically imports
        # the sync package and sync.jobs (the pin re-layers the
        # composer, it does not remove the composition).
        path = PACKAGE_ROOT / "tools/sync.py"
        tree = ast.parse(path.read_text(encoding="utf-8"),
                         filename=str(path))
        parts = tuple(path.relative_to(PACKAGE_ROOT)
                      .with_suffix("").parts)
        targets = {t for t, _ in imported_nomorals(tree, parts)}
        for dotted in ("nomorals.sync", "nomorals.sync.jobs"):
            self.assertIn(dotted, targets, dotted)
        # Every leg still runs, through the real ToolRegistry (the
        # same drive as tests/test_sync_standalone.py's
        # BrainToolTests). The context shape is that file's _ctx:
        # an in-memory db, an unconfigured hub, a peer store and a
        # preference store for the publish leg.
        from types import SimpleNamespace

        from nomorals.storage.db import Database
        from nomorals.sync import SyncStore
        from nomorals.tools import registry as tool_registry
        from nomorals.tools import sync as sync_tool

        class _FakePrefs:
            def __init__(self) -> None:
                self.weights = {("music", "genre", "afrobeats"): 0.8}

            def domains(self) -> list[str]:
                return ["music", "books"]

            def get_weights(self, domain: str) -> dict:
                out: dict = {}
                for (d, axis, value), w in self.weights.items():
                    if d == domain:
                        out.setdefault(axis, {})[value] = w
                return out

            def get_weight(self, domain: str, axis: str,
                           value: str) -> float:
                return self.weights.get((domain, axis, value), 0.0)

            def update_weight(self, domain: str, axis: str,
                              value: str, delta: float) -> float:
                if domain not in self.domains():
                    return 0.0
                key = (domain, axis, value)
                self.weights[key] = self.weights.get(key, 0.0) + delta
                return self.weights[key]

        peer = SyncStore(Database(":memory:"), device_id="peer")
        ctx = SimpleNamespace(
            db=Database(":memory:"),
            settings=SimpleNamespace(
                hub=SimpleNamespace(url="", token="",
                                    request_timeout=5.0),
                home_path=None),
            device_id="dev-a", extras={})
        ctx._sync_peer_store = peer
        ctx._preferences_store = _FakePrefs()
        reg = tool_registry.ToolRegistry(ctx)
        sync_tool.register(reg)
        self.assertIsNotNone(reg.get("sync"))
        self.assertIsNotNone(reg.get("__sync_tick__"))
        fn = reg._tools["sync"].fn
        # :23 surface leg — put/get round-trip, status, keys, push.
        self.assertTrue(fn(action="put", key="theme",
                           value={"mode": "dark"})["ok"])
        got = fn(action="get", key="theme")
        self.assertEqual(got["value"], {"mode": "dark"})
        self.assertTrue(fn(action="status")["ok"])
        self.assertIn("theme", fn(action="keys")["keys"])
        self.assertTrue(fn(action="push")["ok"])
        self.assertIsNotNone(peer.get("theme"))
        # :23 surface leg — namespaces.
        self.assertTrue(fn(action="ns", sub="create",
                           name="prefs")["ok"])
        self.assertTrue(fn(action="ns", sub="put", name="prefs",
                           key="lang", value="en")["ok"])
        self.assertEqual(fn(action="ns", sub="get",
                            name="prefs")["value"], {"lang": "en"})
        # :22 producers leg — publish preference weights.
        self.assertTrue(fn(action="publish")["ok"])
        # :21 jobs leg — auto status (no scheduler: honest stats).
        auto = fn(action="auto")
        self.assertTrue(auto["ok"])
        self.assertIs(auto["running"], False)
        self.assertEqual(auto["stats"]["runs"], 0)
        # :24 SYNC_TOOL leg — the scheduler tick.
        self.assertTrue(reg._tools["__sync_tick__"].fn()["ok"])
        self.assertFalse(fn(action="frobnicate")["ok"])
        # No production module statically imports the tool: the
        # registry loads it dynamically by dotted name, and the
        # `nm sync` CLI imports the sync organ directly.
        cli_path = PACKAGE_ROOT / "cmdline/commands/sync.py"
        cli_tree = ast.parse(cli_path.read_text(encoding="utf-8"),
                             filename=str(cli_path))
        cli_parts = tuple(cli_path.relative_to(PACKAGE_ROOT)
                          .with_suffix("").parts)
        cli_targets = {t for t, _ in imported_nomorals(cli_tree, cli_parts)}
        self.assertNotIn("nomorals.tools.sync", cli_targets)
        self.assertIn("nomorals.sync", cli_targets)

    def test_tools_federated_search_composition_pin(self) -> None:
        """The federated-search tool is an L5 composition surface (slice 121).

        ``tools/federated_search.py`` is the brain's handle on
        federated search + the retrieval spine: federated_search
        composes federated_search() from search.federated (one query
        across all sources, fused), search_status composes
        search_status() from search.status (honest backend report),
        and retrieve composes Library from books.library +
        CanonCorpus from wisdom.corpus through the L3 retrieval
        spine — so it pins at L5, the T1.6 agent-composition shape
        (tools.stream, slice 116; tools.sync, slice 120), and all
        four organs stay L5. The pin removes exactly the 4
        federated_search lines from the violation list (33 -> 29)
        and adds none. The composition still exists: the module
        still imports all four L5 targets plus the L3 spine, and
        every leg still runs (federated_search honestly skips the
        unconfigured web_tavily backend, search_status reports the
        backends, retrieve runs both corpora through the spine in
        keyword mode). The tool has no production static importer
        at all — the registry loads it dynamically by dotted name
        and the `nm search` CLI imports the search organ directly —
        so 5 <= 5 <= (no importer) satisfies the pin rule.
        """
        self.assertEqual(layer_of_dotted("nomorals.tools.federated_search"), 5)
        self.assertEqual(layer_of_dotted("nomorals.tools"), 4)
        for dotted in ("nomorals.search.federated",
                       "nomorals.search.status",
                       "nomorals.books.library",
                       "nomorals.wisdom.corpus"):
            self.assertEqual(layer_of_dotted(dotted), 5, dotted)
        self.assertEqual(layer_of_dotted("nomorals.retrieval.spine"), 3)
        # The module still composes the organs: it statically imports
        # all four L5 targets plus the L3 retrieval spine (the pin
        # re-layers the composer, it does not remove the composition).
        path = PACKAGE_ROOT / "tools/federated_search.py"
        tree = ast.parse(path.read_text(encoding="utf-8"),
                         filename=str(path))
        parts = tuple(path.relative_to(PACKAGE_ROOT)
                      .with_suffix("").parts)
        targets = {t for t, _ in imported_nomorals(tree, parts)}
        for dotted in ("nomorals.search.federated",
                       "nomorals.search.status",
                       "nomorals.books.library",
                       "nomorals.wisdom.corpus",
                       "nomorals.retrieval.spine"):
            self.assertIn(dotted, targets, dotted)
        # Every leg still runs, through the same FakeRegistry drive
        # as tests/test_retrieval_search_standalone.py's
        # test_brain_tools_register (context None: both corpora
        # construct, so the retrieve legs run against empty stores).
        from nomorals.tools.federated_search import register
        from nomorals.wisdom.errors import CorpusError

        tools: dict = {}

        class _FakeRegistry:
            context = None

            def register(self, name, description="",
                         capability=None):
                def deco(fn):
                    tools[name] = fn
                    return fn
                return deco

        register(_FakeRegistry())
        self.assertEqual(
            {"federated_search", "search_status", "retrieve"},
            set(tools))
        # :44 federated leg — unconfigured backend: honest skip.
        resp = tools["federated_search"]("cats",
                                         sources="web_tavily")
        self.assertIn("web_tavily", resp["sources_skipped"])
        # :64 status leg — honest backend report, no secret values.
        status = tools["search_status"]()
        self.assertIn("web_backends", status)
        tavily = next(r for r in status["web_backends"]
                      if r["name"] == "web_tavily")
        self.assertIs(tavily["configured"], False)
        # :88/:94 retrieve legs — both corpora through the spine in
        # keyword mode (empty stores: no hits, no notes — notes ==
        # [] proves both legs constructed and ran). The hybrid
        # default honestly raises on the wisdom corpus's empty
        # semantic index instead of answering silently.
        out = tools["retrieve"]("test query", mode="keyword")
        self.assertEqual(out["hits"], [])
        self.assertEqual(out["notes"], [])
        with self.assertRaises(CorpusError):
            tools["retrieve"]("test query")
        # No production module statically imports the tool: the
        # registry loads it dynamically by dotted name, and the
        # `nm search` CLI imports the search organ directly.
        cli_path = PACKAGE_ROOT / "cmdline/commands/search.py"
        cli_tree = ast.parse(cli_path.read_text(encoding="utf-8"),
                             filename=str(cli_path))
        cli_parts = tuple(cli_path.relative_to(PACKAGE_ROOT)
                          .with_suffix("").parts)
        cli_targets = {t for t, _ in imported_nomorals(cli_tree,
                                                        cli_parts)}
        self.assertNotIn("nomorals.tools.federated_search", cli_targets)
        self.assertIn("nomorals.search", cli_targets)

    def test_tools_power_composition_pin(self) -> None:
        """The power tool is an L5 composition surface (slice 122).

        ``tools/power.py`` is the brain's handle on
        battery/thermal-aware scheduling: status composes
        PowerMonitor from power.monitor + power_config() from
        power.config, scheduler/enqueue/poll/complete/fail/
        deferred/ledger compose shared_scheduler() +
        scheduler_kwargs() from power.jobs/power.config, and tick
        composes run_power_tick_once() from power.jobs — so it pins
        at L5, the T1.6 agent-composition shape (tools.stream,
        slice 116; tools.sync, slice 120; tools/federated_search,
        slice 121), and the power organ itself stays L5. The pin
        removes exactly the 3 power lines from the violation list
        (29 -> 26) and adds none. The composition still exists: the
        module still imports all three L5 targets, and every leg
        still runs (status over a stubbed full-power sampler seam
        so the pin never reads the live box, scheduler
        stats, an enqueue/poll/complete round-trip, deferred,
        ledger, the tick, the unknown-action error — the same drive
        as tests/test_hardware_mesh_standalone.py's
        test_power_tool_status_scheduler_enqueue_poll, against an
        isolated NM_HOME). Unlike the earlier composition pins this
        tool DOES have static importers — but both sit at or above
        L5 (the L5 partner runtime-hardware-mesh handler and the
        L7 `nm power` CLI, both lazy power_sync imports) — so
        5 <= 5 <= 5 satisfies the pin rule.
        """
        self.assertEqual(layer_of_dotted("nomorals.tools.power"), 5)
        self.assertEqual(layer_of_dotted("nomorals.tools"), 4)
        for dotted in ("nomorals.power.config",
                       "nomorals.power.jobs",
                       "nomorals.power.monitor"):
            self.assertEqual(layer_of_dotted(dotted), 5, dotted)
        self.assertEqual(layer_of_dotted("nomorals.power"), 5)
        # The module still composes the organ: it statically imports
        # all three L5 targets (the pin re-layers the composer, it
        # does not remove the composition).
        path = PACKAGE_ROOT / "tools/power.py"
        tree = ast.parse(path.read_text(encoding="utf-8"),
                         filename=str(path))
        parts = tuple(path.relative_to(PACKAGE_ROOT)
                      .with_suffix("").parts)
        targets = {t for t, _ in imported_nomorals(tree, parts)}
        for dotted in ("nomorals.power.config",
                       "nomorals.power.jobs",
                       "nomorals.power.monitor"):
            self.assertIn(dotted, targets, dotted)
        # Every leg still runs, through the same FakeRegistry drive
        # as tests/test_hardware_mesh_standalone.py's
        # test_power_tool_status_scheduler_enqueue_poll — against an
        # isolated NM_HOME so the shared scheduler DB is fresh.
        #
        # Deterministic on any machine: the status and tick legs
        # compose a live sampler (tools/power.py and
        # power/jobs.py:_live_monitor both do
        # ``from ..os.resources import ResourceManager`` at call
        # time and hand it to PowerMonitor), so on a hot / low-
        # battery box degradation_level was whatever the host
        # happened to be and this pin flaked. Stub that one seam
        # with a fixed full-power sampler (the composition still
        # runs end to end — monitor, config, scheduler, tick) and
        # clear NM_POWER_* env so config legs are exact too.
        import os
        import tempfile
        from types import SimpleNamespace

        import nomorals.os.resources as _resources
        from nomorals.tools.power import register

        class _StubResourceManager:
            """Fixed full-power sampler: 100%, nominal, level 0."""

            def sample(self):
                return SimpleNamespace(
                    battery_percent=100.0, thermal_state="nominal",
                    battery_status="Charging", environment={})

            def consult(self, mission=None):
                return {
                    "throttled": False, "ok": True, "reasons": [],
                    "degradation_level": 0,
                    "degradation": {
                        "level": 0, "name": "full",
                        "allowed_tiers": ["critical", "important",
                                          "background", "bulk"]},
                    "battery_forecast": {"charging": True},
                }

        home = tempfile.mkdtemp(prefix="layering-power-")
        old_home = os.environ.get("NM_HOME")
        os.environ["NM_HOME"] = str(home)
        old_power_env = {k: v for k, v in os.environ.items()
                         if k.startswith("NM_POWER_")}
        for key in old_power_env:
            del os.environ[key]
        old_resource_manager = _resources.ResourceManager
        _resources.ResourceManager = _StubResourceManager
        try:
            tools: dict = {}

            class _FakeRegistry:
                context = None

                def register(self, name, description="",
                             capability=None):
                    def deco(fn):
                        tools[name] = fn
                        return fn
                    return deco

            register(_FakeRegistry())
            self.assertEqual({"power"}, set(tools))
            fn = tools["power"]
            # :35 monitor leg + :33 config leg — status over the
            # stubbed sampler seam (deterministic full power).
            status = fn(action="status")
            self.assertTrue(status["ok"])
            self.assertEqual(status["degradation_level"], 0)
            self.assertEqual(status["battery_pct"], 100.0)
            self.assertEqual(status["thermal_state"], "nominal")
            self.assertFalse(status["should_defer_heavy"])
            self.assertFalse(status["should_defer_medium"])
            self.assertIn("config", status)
            # :33 config leg + :34 jobs leg — scheduler stats.
            sched = fn(action="scheduler")
            self.assertTrue(sched["ok"])
            self.assertEqual(sched["pending"],
                             {"light": 0, "medium": 0, "heavy": 0})
            self.assertIn("config", sched)
            # :34 jobs leg — enqueue / poll / complete round-trip.
            enq = fn(action="enqueue", params={
                "task_type": "test-work", "power_class": "light",
                "tier": "background"})
            self.assertTrue(enq["ok"])
            job_id = enq["job_id"]
            polled = fn(action="poll", params={"worker": "test"})
            self.assertTrue(polled["ok"])
            self.assertTrue(any(t["job_id"] == job_id
                                for t in polled["tasks"]))
            self.assertTrue(fn(action="complete",
                               params={"job_id": job_id})["ok"])
            after = fn(action="scheduler")
            self.assertEqual(after["pending"],
                             {"light": 0, "medium": 0, "heavy": 0})
            # :34 jobs leg — deferred + ledger + tick.
            self.assertTrue(fn(action="deferred")["ok"])
            ledger = fn(action="ledger")
            self.assertTrue(ledger["ok"])
            self.assertIn("energy", ledger)
            self.assertIn("budgets", ledger)
            tick = fn(action="tick")
            self.assertTrue(tick["ok"])
            self.assertEqual(tick["flowing_classes"],
                             ["light", "medium", "heavy"])
            self.assertEqual(
                tick["power"]["degradation_level"], 0)
            self.assertFalse(fn(action="frobnicate")["ok"])
        finally:
            _resources.ResourceManager = old_resource_manager
            for key in [k for k in os.environ
                        if k.startswith("NM_POWER_")]:
                del os.environ[key]
            os.environ.update(old_power_env)
            if old_home is None:
                del os.environ["NM_HOME"]
            else:
                os.environ["NM_HOME"] = old_home
        # The tool's static importers sit at or above L5: the L5
        # partner runtime-hardware-mesh handler imports power_sync
        # lazily, and the L7 `nm power` CLI imports power_sync
        # lazily too — and imports the organ directly as well.
        # (The registry also loads the tool dynamically by dotted
        # name, registry.py:3549 "power".)
        mesh_path = (PACKAGE_ROOT
                     / "agents/partner/runtime_hardware_mesh.py")
        mesh_tree = ast.parse(mesh_path.read_text(encoding="utf-8"),
                              filename=str(mesh_path))
        mesh_parts = tuple(mesh_path.relative_to(PACKAGE_ROOT)
                           .with_suffix("").parts)
        mesh_targets = {t for t, _ in imported_nomorals(mesh_tree,
                                                         mesh_parts)}
        self.assertIn("nomorals.tools.power", mesh_targets)
        cli_path = PACKAGE_ROOT / "cmdline/commands/power.py"
        cli_tree = ast.parse(cli_path.read_text(encoding="utf-8"),
                             filename=str(cli_path))
        cli_parts = tuple(cli_path.relative_to(PACKAGE_ROOT)
                          .with_suffix("").parts)
        cli_targets = {t for t, _ in imported_nomorals(cli_tree,
                                                        cli_parts)}
        self.assertIn("nomorals.tools.power", cli_targets)
        self.assertIn("nomorals.power", cli_targets)

    def test_legal_tools_composition_pin(self) -> None:
        """The legal tool is an L5 composition surface (slice 123).

        ``legal/tools.py`` is the brain's front door over the legal
        organ plus the two scheduler tick tools, and both ticks exist
        only to publish Notifier notes — the portfolio tick composes
        Notifier(context) with run_portfolio_tick_once, the
        regulatory tick composes Notifier(context) with
        run_regulatory_tick_once — so it pins at L5, the T1.6
        agent-composition shape (tools.power, slice 122), and the
        notifier organ itself stays L5. The pin removes exactly the
        2 legal lines from the violation list (26 -> 24 alone,
        26 -> 23 with the identity_standalone pin) and adds none.
        The composition still exists: the module still imports
        agents.notifier, and both tick legs still run against an
        isolated NM_HOME — slice 160 made the portfolio/regulatory
        default DBs honour NM_HOME through the home seam, so the
        drive needs no patch to stay off ~/.nomorals.
        """
        self.assertEqual(layer_of_dotted("nomorals.legal.tools"), 5)
        self.assertEqual(layer_of_dotted("nomorals.legal"), 4)
        self.assertEqual(layer_of_dotted("nomorals.agents.notifier"), 5)
        self.assertEqual(layer_of_dotted("nomorals.agents"), 5)
        # The module still composes the organ: it statically imports
        # agents.notifier (the pin re-layers the composer, it does
        # not remove the composition).
        path = PACKAGE_ROOT / "legal/tools.py"
        tree = ast.parse(path.read_text(encoding="utf-8"),
                         filename=str(path))
        parts = tuple(path.relative_to(PACKAGE_ROOT)
                      .with_suffix("").parts)
        targets = {t for t, _ in imported_nomorals(tree, parts)}
        self.assertIn("nomorals.agents.notifier", targets)
        # Both tick legs still run, through the same FakeRegistry
        # drive as tests/test_legal_standalone.py's
        # test_brain_tool_actions_and_tick_tools — against an
        # isolated NM_HOME. Slice 160 made the portfolio/regulatory
        # default DBs honour NM_HOME (lazy, via nm_path), so the
        # drive needs no _DEFAULT_DB patch to stay off the real
        # home — the fresh home's DBs are empty, and the tick
        # results prove the legs ran there. The alert count is
        # date-dependent (seeded sample obligations go due over
        # time), so assert the shape, not the number; ok True
        # proves the Notifier leg constructed and ran (a failed
        # import/construction returns ok False).
        import os
        import tempfile

        from nomorals.legal.tools import (
            PORTFOLIO_TICK_TOOL,
            REGWATCH_TICK_TOOL,
            register,
        )

        home = tempfile.mkdtemp(prefix="layering-legal-")
        old_home = os.environ.get("NM_HOME")
        os.environ["NM_HOME"] = str(home)
        try:
            tools: dict = {}

            class _FakeRegistry:
                context = None

                def register(self, name, description="",
                             capability=None, **kwargs):
                    def deco(fn):
                        tools[name] = fn
                        return fn
                    return deco

            register(_FakeRegistry())
            self.assertEqual(
                {"legal", PORTFOLIO_TICK_TOOL, REGWATCH_TICK_TOOL},
                set(tools))
            port = tools[PORTFOLIO_TICK_TOOL]()
            regw = tools[REGWATCH_TICK_TOOL]()
            self.assertTrue(port["ok"])
            self.assertIn("alerts", port)
            self.assertTrue(regw["ok"])
            self.assertEqual(regw["alerts"], 0)
            self.assertFalse(regw["fetcher_wired"])
            # The main action still runs (no Notifier leg there).
            self.assertTrue(tools["legal"]("caps")["ok"])
        finally:
            if old_home is None:
                del os.environ["NM_HOME"]
            else:
                os.environ["NM_HOME"] = old_home
        # No production static importer: the tools registry loads
        # the module dynamically by dotted name
        # (registry.py:3835 import_module "nomorals.legal.tools").
        registry_src = (PACKAGE_ROOT / "tools/registry.py").read_text(
            encoding="utf-8")
        self.assertIn('import_module("nomorals.legal.tools")',
                      registry_src)

    def test_tools_identity_standalone_composition_pin(self) -> None:
        """The iddocs tool is an L5 composition surface (slice 123).

        ``tools/identity_standalone.py`` is the brain front door over
        the L1 identity organ plus the expiry-reminder tick, and the
        tick exists only to ping the owner through the L5 agents
        notifier organ — it composes Notifier(context) with
        run_identity_expiry_tick_once — so it pins at L5, the T1.6
        agent-composition shape (legal/tools, this slice), and the
        notifier organ itself stays L5. The pin removes exactly the
        1 identity line from the violation list (26 -> 25 alone,
        26 -> 23 with the legal/tools pin) and adds none. The
        composition still exists: the module still imports
        agents.notifier, and the tick leg still runs (against an
        isolated NM_HOME, which the identity organ honours).
        """
        self.assertEqual(layer_of_dotted(
            "nomorals.tools.identity_standalone"), 5)
        self.assertEqual(layer_of_dotted("nomorals.tools"), 4)
        self.assertEqual(layer_of_dotted("nomorals.agents.notifier"), 5)
        self.assertEqual(layer_of_dotted("nomorals.identity"), 1)
        # The module still composes the organ: it statically imports
        # agents.notifier (the pin re-layers the composer, it does
        # not remove the composition).
        path = PACKAGE_ROOT / "tools/identity_standalone.py"
        tree = ast.parse(path.read_text(encoding="utf-8"),
                         filename=str(path))
        parts = tuple(path.relative_to(PACKAGE_ROOT)
                      .with_suffix("").parts)
        targets = {t for t, _ in imported_nomorals(tree, parts)}
        self.assertIn("nomorals.agents.notifier", targets)
        # The tick leg still runs, through the same FakeRegistry
        # drive as tests/test_identity_life_people_standalone.py's
        # tick tests — against an isolated NM_HOME (the identity
        # organ honours NM_HOME, so a fresh home has no documents
        # and nothing is due). ok True proves the Notifier leg
        # constructed and ran (a failed import/construction returns
        # ok False with an error).
        import os
        import tempfile

        from nomorals.tools.identity_standalone import register

        home = tempfile.mkdtemp(prefix="layering-identity-")
        old_home = os.environ.get("NM_HOME")
        os.environ["NM_HOME"] = str(home)
        try:
            tools: dict = {}

            class _FakeRegistry:
                context = None

                def register(self, name, description="",
                             capability=None, **kwargs):
                    def deco(fn):
                        tools[name] = fn
                        return fn
                    return deco

            register(_FakeRegistry())
            self.assertEqual({"iddocs", "__identity_expiry_tick__"},
                             set(tools))
            tick = tools["__identity_expiry_tick__"]()
            self.assertTrue(tick["ok"])
            self.assertEqual(tick["due_count"], 0)
            self.assertFalse(tick["notified"])
        finally:
            if old_home is None:
                del os.environ["NM_HOME"]
            else:
                os.environ["NM_HOME"] = old_home
        # The only static importer sits at L7: the `nm iddocs` CLI
        # imports handle_iddocs (iddocs.py:41) — and the tools
        # registry loads the module dynamically by dotted name
        # (registry.py:3658 "identity_standalone").
        cli_path = PACKAGE_ROOT / "cmdline/commands/iddocs.py"
        cli_tree = ast.parse(cli_path.read_text(encoding="utf-8"),
                             filename=str(cli_path))
        cli_parts = tuple(cli_path.relative_to(PACKAGE_ROOT)
                          .with_suffix("").parts)
        cli_targets = {t for t, _ in imported_nomorals(cli_tree,
                                                        cli_parts)}
        self.assertIn("nomorals.tools.identity_standalone", cli_targets)
        registry_src = (PACKAGE_ROOT / "tools/registry.py").read_text(
            encoding="utf-8")
        self.assertIn('"identity_standalone"', registry_src)

    def test_tools_ta_composition_pin(self) -> None:
        """The TA tool is an L5 composition surface (slice 124).

        ``tools/ta.py`` is Devon's direct front door to the L3 ta
        organ plus the L5 financial-expert organ and the L5 trading
        tool, so it pins at L5, the T1.6 agent-composition shape
        (tools.identity_standalone, slice 123), and both targets stay
        L5. The pin removes exactly the 2 ta lines from the violation
        list (23 -> 21 alone) and adds none. The composition still
        exists: the module still statically imports both targets, and
        both legs still run (against an isolated NM_HOME, through the
        same FakeRegistry drive as the probes): ta_status with
        probe=False reads the trading gates (no db in the context, so
        the honest SentinelError "no database in this context" with
        live inert — an import failure would surface as
        ModuleNotFoundError in the gates error instead), and
        ta_backtest reaches the FinancialExpert (the bar fetch is
        patched at the get_ohlcv network boundary to raise
        MarketDataError, so the drive is deterministic in a cell
        without exchange egress; the expert's own mapping turns it
        into SentinelError "market data unreachable" — the import,
        the construction and _load_bars all executed).
        """
        self.assertEqual(layer_of_dotted("nomorals.tools.ta"), 5)
        self.assertEqual(layer_of_dotted("nomorals.tools"), 4)
        self.assertEqual(layer_of_dotted(
            "nomorals.agents.financial_expert"), 5)
        self.assertEqual(layer_of_dotted("nomorals.tools.trading"), 5)
        self.assertEqual(layer_of_dotted("nomorals.agents"), 5)
        self.assertEqual(layer_of_dotted("nomorals.ta"), 3)
        # The module still composes both organs: it statically
        # imports agents.financial_expert and tools.trading (the pin
        # re-layers the composer, it does not remove the composition).
        path = PACKAGE_ROOT / "tools/ta.py"
        tree = ast.parse(path.read_text(encoding="utf-8"),
                         filename=str(path))
        parts = tuple(path.relative_to(PACKAGE_ROOT)
                      .with_suffix("").parts)
        targets = {t for t, _ in imported_nomorals(tree, parts)}
        self.assertIn("nomorals.agents.financial_expert", targets)
        self.assertIn("nomorals.tools.trading", targets)
        # Both legs still run, through the FakeRegistry drive —
        # against an isolated NM_HOME (the evidence store honours
        # NM_HOME, so a fresh home has no records).
        import os
        import tempfile
        from unittest import mock

        from nomorals.integrations import market_data
        from nomorals.tools.ta import register

        home = tempfile.mkdtemp(prefix="layering-ta-")
        old_home = os.environ.get("NM_HOME")
        os.environ["NM_HOME"] = str(home)
        try:
            tools: dict = {}

            class _FakeRegistry:
                context = None

                def register(self, name, description="",
                             capability=None, **kwargs):
                    def deco(fn):
                        tools[name] = fn
                        return fn
                    return deco

            register(_FakeRegistry())
            self.assertEqual(
                {"ta_backtest", "ta_indicators", "ta_risk",
                 "ta_lessons", "ta_meta", "ta_evidence", "ta_status"},
                set(tools))
            # The :903 leg: ta_status reads the live gates through
            # the trading module's own helpers. No db in the
            # context, so the gates report the honest SentinelError
            # and live stays inert.
            status = tools["ta_status"](probe=False)
            self.assertTrue(status["ok"])
            gates = status["live_gates"]
            self.assertTrue(gates["live_inert"])
            self.assertIn("no database in this context",
                          gates.get("error", ""))
            self.assertNotIn("ModuleNotFoundError",
                             gates.get("error", ""))
            self.assertNotIn("ImportError", gates.get("error", ""))
            self.assertEqual(status["evidence"]["records"], 0)
            # The :135 leg: ta_backtest delegates to
            # FinancialExpert. The bar fetch is patched at the
            # get_ohlcv network boundary (this cell has no exchange
            # egress), so the expert raises its own honest
            # SentinelError — proving the import, the construction
            # and _load_bars all executed.
            with (
                mock.patch.object(
                    market_data, "get_ohlcv",
                    side_effect=market_data.MarketDataError(
                        "no network in test")),
                self.assertRaises(Exception) as caught,
            ):
                tools["ta_backtest"](symbol="BTC/USDT",
                                     record_evidence=False)
            self.assertEqual(type(caught.exception).__name__,
                             "SentinelError")
            self.assertIn("market data unreachable",
                          str(caught.exception))
        finally:
            if old_home is None:
                del os.environ["NM_HOME"]
            else:
                os.environ["NM_HOME"] = old_home
        # No production static importer: the tools registry loads
        # the module dynamically by dotted name
        # (registry.py:3452 import_module f"{__package__}.{name}",
        # with "ta" in the tool-name list at registry.py:3636).
        registry_src = (PACKAGE_ROOT / "tools/registry.py").read_text(
            encoding="utf-8")
        self.assertIn('"ta",  # TA brain tools', registry_src)

    def test_tools_visuals_standalone_composition_pin(self) -> None:
        """The visuals-standalone tool is an L5 composition surface
        (slice 125).

        ``tools/visuals_standalone.py`` is the brain tool surface
        over the L5 visuals organ — the revived surfaces that had no
        brain caller (codegraph, bridge, profile) plus measured
        status and a real render probe — so it pins at L5, the T1.6
        agent-composition shape (tools.visuals, already pinned L5
        over the same organ), and the target stays L5. The pin
        removes exactly the 2 visuals_standalone lines from the
        violation list (21 -> 19 alone) and adds none. The
        composition still exists: the module still statically
        imports visuals.standalone, and both legs still run
        (against an isolated NM_HOME, through the same FakeRegistry
        drive as tests/test_visuals_standalone.py's
        test_brain_tools_register_and_round_trip): visuals_status
        returns the measured status (ok True, codegraph module
        present, bridge idle) and visuals_action with the profile
        verb picks the live renderer for a termux profile — an
        import failure would raise ModuleNotFoundError at register
        time instead.
        """
        self.assertEqual(layer_of_dotted(
            "nomorals.tools.visuals_standalone"), 5)
        self.assertEqual(layer_of_dotted("nomorals.tools"), 4)
        self.assertEqual(layer_of_dotted(
            "nomorals.visuals.standalone"), 5)
        self.assertEqual(layer_of_dotted("nomorals.visuals"), 5)
        # The module still composes the organ: it statically
        # imports visuals.standalone (the pin re-layers the
        # composer, it does not remove the composition).
        path = PACKAGE_ROOT / "tools/visuals_standalone.py"
        tree = ast.parse(path.read_text(encoding="utf-8"),
                         filename=str(path))
        parts = tuple(path.relative_to(PACKAGE_ROOT)
                      .with_suffix("").parts)
        targets = {t for t, _ in imported_nomorals(tree, parts)}
        self.assertIn("nomorals.visuals.standalone", targets)
        # Both legs still run, through the FakeRegistry drive —
        # against an isolated NM_HOME.
        import os
        import tempfile

        from nomorals.tools.visuals_standalone import register

        home = tempfile.mkdtemp(prefix="layering-visuals-")
        old_home = os.environ.get("NM_HOME")
        os.environ["NM_HOME"] = str(home)
        try:
            tools: dict = {}

            class _FakeRegistry:
                context = None

                def register(self, name, description="",
                             capability=None, **kwargs):
                    def deco(fn):
                        tools[name] = fn
                        return fn
                    return deco

            register(_FakeRegistry())
            self.assertEqual({"visuals_status", "visuals_action"},
                             set(tools))
            # The :23 leg: visuals_status dispatches to
            # visuals.standalone.visuals_status — measured, honest.
            status = tools["visuals_status"]()
            self.assertTrue(status["ok"], status.get("modules"))
            self.assertIn("codegraph", status["modules"])
            self.assertEqual(status["bridge"]["running_ports"], [])
            self.assertEqual(status["limits"]["capped"], [])
            # The :22 leg: visuals_action dispatches to
            # visuals.standalone.visuals_action — the profile verb
            # runs profile.pick_target.  Canonical semantics
            # (visuals/profile.py, pinned by
            # test_visuals_scene_organ): the surface chooses, the
            # profile kind never clamps a renderer away — a termux
            # profile with no explicit surface picks chat (PNG),
            # and an explicit live surface still picks live.
            picked = tools["visuals_action"](
                action="profile",
                spec={"kind": "scene", "objects": []},
                profile_kind="termux")
            self.assertTrue(picked["ok"], picked)
            self.assertEqual(picked["target"], "chat")
            live = tools["visuals_action"](
                action="profile",
                spec={"kind": "scene", "objects": []},
                surface="live", profile_kind="termux")
            self.assertTrue(live["ok"], live)
            self.assertEqual(live["target"], "live")
        finally:
            if old_home is None:
                del os.environ["NM_HOME"]
            else:
                os.environ["NM_HOME"] = old_home
        # No production static importer: the tools registry loads
        # the module dynamically by dotted name
        # (registry.py:3452 import_module f"{__package__}.{name}",
        # with "visuals_standalone" in the tool-name list at
        # registry.py:3537).
        registry_src = (PACKAGE_ROOT / "tools/registry.py").read_text(
            encoding="utf-8")
        self.assertIn('"visuals_standalone", "voice_standalone",',
                      registry_src)

    def test_community_economy_jobs_composition_pin(self) -> None:
        """The economy registrar + tick is an L5 composition surface
        (slice 126).

        ``community/economy_jobs.py`` is the registrar + tick over
        the L5 agents organs — "shaped like the group-rhythm
        clock" — so it pins at L5, the T1.6 agent-composition shape
        (tools.ta, tools.stream), and both targets stay L5. The pin
        removes exactly the 2 economy_jobs lines from the violation
        list (19 -> 17 alone) and adds none. The composition still
        exists: the module still statically imports both
        routine_jobs and group_rhythm, and both legs still run:
        ensure_economy_claim_jobs registers the durable tick
        through the routine-jobs registrar (and retires it honestly
        on spec "0" through remove_job_by_name), and
        run_economy_claim_tick_once with a context gateway and no
        send builds its sender through group_rhythm._default_sender
        and delivers the personal nudge card exactly once (wave63,
        no summary echo) — else send None, card undelivered.
        """
        self.assertEqual(layer_of_dotted(
            "nomorals.community.economy_jobs"), 5)
        self.assertEqual(layer_of_dotted("nomorals.community"), 4)
        self.assertEqual(layer_of_dotted(
            "nomorals.agents.routine_jobs"), 5)
        self.assertEqual(layer_of_dotted(
            "nomorals.agents.group_rhythm"), 5)
        # The pin rule's upper bound: both static importers are L5.
        self.assertEqual(layer_of_dotted(
            "nomorals.agents.partner.runtime"), 5)
        self.assertEqual(layer_of_dotted(
            "nomorals.tools.autonomy"), 5)
        # The module still composes both organs: it statically
        # imports routine_jobs and group_rhythm (the pin re-layers
        # the composer, it does not remove the composition).
        path = PACKAGE_ROOT / "community/economy_jobs.py"
        tree = ast.parse(path.read_text(encoding="utf-8"),
                         filename=str(path))
        parts = tuple(path.relative_to(PACKAGE_ROOT)
                      .with_suffix("").parts)
        targets = {t for t, _ in imported_nomorals(tree, parts)}
        self.assertIn("nomorals.agents.routine_jobs", targets)
        self.assertIn("nomorals.agents.group_rhythm", targets)
        # Both legs still run, against an isolated surface — the
        # same drive as tests/test_economy_claim_tick.py.
        import tempfile
        import time
        from pathlib import Path
        from types import SimpleNamespace

        from nomorals.community.economy_jobs import (
            ensure_economy_claim_jobs,
            run_economy_claim_tick_once,
        )
        from nomorals.social.chat.group_surface import GroupStore, GroupSurface

        class _FakeScheduler:
            def __init__(self):
                self.jobs = []
                self.added = 0

            def list_jobs(self):
                return [dict(j) for j in self.jobs]

            def add(self, name, spec, payload_kind, payload,
                    **kwargs):
                self.added += 1
                job = {"id": "j1", "name": name, "spec": spec,
                       "kind": "every", "enabled": True}
                self.jobs.append(job)
                return dict(job)

            def remove(self, job_id):
                self.jobs = [j for j in self.jobs
                             if j["id"] != job_id]
                return True

        # The :39 leg: register through the routine-jobs registrar
        # API, then retire honestly on spec "0".
        sched = _FakeScheduler()
        self.assertEqual(
            ensure_economy_claim_jobs(sched)["status"], "created")
        self.assertEqual(sched.added, 1)
        out = ensure_economy_claim_jobs(sched, spec="0")
        self.assertEqual(out["status"], "disabled")
        self.assertEqual(out["removed"], 1)
        self.assertEqual(sched.jobs, [])
        self.assertIsNone(ensure_economy_claim_jobs(None))
        # The :123 leg: tick with a context gateway and no send —
        # the sender must come from group_rhythm._default_sender.
        now = time.time() - (time.time() % 86400) + 12 * 3600
        group = "telegram-bot:-100111"
        home = tempfile.mkdtemp(prefix="layering-economy-")
        surface = GroupSurface(GroupStore(
            Path(home) / "g.json").load())
        surface.update_settings(group, economy_enabled=True)
        entry = surface.store.group(group)
        entry["members"]["7"] = {"user_id": "7", "name": "Ada",
                                 "username": "ada"}
        surface.store.save()
        self.assertTrue(surface.claim_state(group)["claimed"])
        econ = surface.economy
        econ.verify_member(group, "7")
        for _ in range(3):
            econ.record_activity(group, "7", "helpful_answer",
                                 now=now)

        class _Gateway:
            def __init__(self):
                self.sent = []

            def send(self, platform, chat, text, *,
                     buttons=None, parse_mode=""):
                self.sent.append({"platform": platform,
                                  "text": text,
                                  "buttons": buttons})
                return True

        gateway = _Gateway()
        ctx = SimpleNamespace(gateway=gateway)
        summary = run_economy_claim_tick_once(
            context=ctx, surface=surface, now=now)
        self.assertEqual(summary["auto_claimed"], 1)
        # Wave17 privacy + wave63 exactly-once: the personal claim
        # detail DM is the one visible notice; the group summary
        # is suppressed as an echo when every ready person was
        # reached personally (never a member list in group).
        self.assertEqual(len(gateway.sent), 1)
        joined = "\n".join(m["text"] for m in gateway.sent)
        self.assertIn("Helpful Hands", joined)
        self.assertIn("/daily", joined)

    def test_tools_devon_os_composition_pin(self) -> None:
        """The Devon-OS tool is an L5 composition surface
        (slice 127).

        ``tools/devon_os.py`` is the brain tool surface over the
        os control plane — "A thin surface over nomorals.os ...
        the tool only routes arguments and shapes the reply" — so
        it pins at L5, the T1.6 agent-composition shape
        (tools.craftlauncher over os.launcher, tools.stream), and
        the target stays L5. The pin removes exactly the 1
        devon_os line from the violation list (17 -> 16 alone)
        and adds none. The composition still exists: the module
        still statically imports os.snapshots, and the :52 leg
        still runs: with no live kernel, snapshots lists the
        on-disk state through SnapshotManager and snapshot
        creates one — an import failure would surface as
        ok False from devon_os_sync instead.
        """
        self.assertEqual(layer_of_dotted(
            "nomorals.tools.devon_os"), 5)
        self.assertEqual(layer_of_dotted("nomorals.tools"), 4)
        self.assertEqual(layer_of_dotted(
            "nomorals.os.snapshots"), 5)
        self.assertEqual(layer_of_dotted("nomorals.os"), 6)
        # The pin rule's upper bound: the only static importer
        # is L5 (agents/partner/runtime_hardware_mesh, :523).
        self.assertEqual(layer_of_dotted(
            "nomorals.agents.partner.runtime_hardware_mesh"), 5)
        # The module still composes the os organ: it statically
        # imports os.snapshots (the pin re-layers the composer,
        # it does not remove the composition).
        path = PACKAGE_ROOT / "tools/devon_os.py"
        tree = ast.parse(path.read_text(encoding="utf-8"),
                         filename=str(path))
        parts = tuple(path.relative_to(PACKAGE_ROOT)
                      .with_suffix("").parts)
        targets = {t for t, _ in imported_nomorals(tree, parts)}
        self.assertIn("nomorals.os.snapshots", targets)
        self.assertIn("nomorals.core.live_kernel", targets)
        # The :52 leg still runs, against an isolated HOME + NM_HOME
        # (slice 196: the leg follows NM_HOME through the home seam) —
        # the same drive as
        # tests/test_hardware_mesh_standalone.py's
        # test_devon_os_tool_no_live_kernel_is_honest.
        import os
        import tempfile

        from nomorals.os.kernel import live_kernel
        from nomorals.tools.devon_os import devon_os_sync

        self.assertIsNone(live_kernel())
        home = tempfile.mkdtemp(prefix="layering-devon-os-")
        old_home = os.environ.get("HOME")
        os.environ["HOME"] = home
        # Slice 196: the snapshots leg now resolves through the home
        # seam (nm_home), so it follows NM_HOME, not HOME — isolate
        # NM_HOME at the same fresh dir, or a shared NM_HOME from an
        # outer isolated run would leak snapshots into the count (0
        # -> 1) assertions below. Restored alongside HOME.
        old_nm_home = os.environ.get("NM_HOME")
        os.environ["NM_HOME"] = home
        try:
            result = devon_os_sync(action="status")
            self.assertFalse(result["ok"])
            self.assertIn("no live kernel", result["error"])
            self.assertIn("run_chat_bot", result["fix"])
            snaps = devon_os_sync(action="snapshots")
            self.assertTrue(snaps["ok"])
            self.assertFalse(snaps["live_kernel"])
            self.assertEqual(snaps["count"], 0)
            created = devon_os_sync(
                action="snapshot", params={"label": "probe"})
            self.assertTrue(created["ok"])
            snaps = devon_os_sync(action="snapshots")
            self.assertEqual(snaps["count"], 1)
        finally:
            if old_home is None:
                del os.environ["HOME"]
            else:
                os.environ["HOME"] = old_home
            if old_nm_home is None:
                del os.environ["NM_HOME"]
            else:
                os.environ["NM_HOME"] = old_nm_home
        # No production static importer below L5: the tools
        # registry loads the module dynamically by dotted name
        # (registry.py:3452 import_module f"{__package__}.{name}",
        # with "devon_os" in the tool-name list at
        # registry.py:3548).
        registry_src = (PACKAGE_ROOT / "tools/registry.py").read_text(
            encoding="utf-8")
        self.assertIn('"devon_os",  # L6 kernel, services, health, '
                      'snapshots (tool "devon_os")', registry_src)

    def test_tools_mesh_composition_pin(self) -> None:
        """The mesh tool is an L5 composition surface (slice 128).

        ``tools/mesh.py`` is the brain tool surface over the mesh
        organ — "A thin surface over nomorals.mesh ... the tool only
        routes arguments and shapes the reply" — so it pins at L5,
        the T1.6 agent-composition shape (tools.devon_os, slice
        127; tools.power, slice 122), and the mesh organ itself
        stays L5. The pin removes exactly the 1 mesh line from the
        violation list (16 -> 15) and adds none. The composition
        still exists: the module still statically imports the mesh
        package, and the :27 leg still runs: register/heartbeat/
        nodes/dispatch/poll/complete/pending/stats/prune all run
        through HttpTransport/LocalTransport/MeshTasks/NodeRegistry
        against an isolated NM_HOME.
        """
        self.assertEqual(layer_of_dotted("nomorals.tools.mesh"), 5)
        self.assertEqual(layer_of_dotted("nomorals.tools"), 4)
        self.assertEqual(layer_of_dotted("nomorals.mesh"), 5)
        # The pin rule's upper bound: the only static importer is L5
        # (agents/partner/runtime_hardware_mesh, :183).
        self.assertEqual(layer_of_dotted(
            "nomorals.agents.partner.runtime_hardware_mesh"), 5)
        # The module still composes the organ: it statically imports
        # the mesh package (the pin re-layers the composer, it does
        # not remove the composition).
        path = PACKAGE_ROOT / "tools/mesh.py"
        tree = ast.parse(path.read_text(encoding="utf-8"),
                         filename=str(path))
        parts = tuple(path.relative_to(PACKAGE_ROOT)
                      .with_suffix("").parts)
        targets = {t for t, _ in imported_nomorals(tree, parts)}
        self.assertIn("nomorals.mesh", targets)
        # The :27 leg still runs, against an isolated NM_HOME — the
        # same drive as tests/test_hardware_mesh_standalone.py's
        # test_mesh_round_trip_local.
        import os
        import tempfile

        from nomorals.tools.mesh import mesh_sync

        home = tempfile.mkdtemp(prefix="layering-mesh-")
        old_home = os.environ.get("NM_HOME")
        os.environ["NM_HOME"] = home
        try:
            reg = mesh_sync(action="register", node="phone",
                            params={"platform": "termux",
                                    "capabilities": ["camera"]})
            self.assertTrue(reg["ok"])
            node_id = reg["node"]["node_id"]
            self.assertTrue(mesh_sync(action="heartbeat",
                                      node=node_id)["ok"])
            nodes = mesh_sync(action="nodes")
            self.assertTrue(nodes["ok"])
            self.assertTrue(any(n["node_id"] == node_id
                                for n in nodes["nodes"]))
            disp = mesh_sync(action="dispatch", params={
                "task_type": "echo", "payload": {"msg": "hi"},
                "target_node": node_id})
            self.assertTrue(disp["ok"])
            job_id = disp["job_id"]
            polled = mesh_sync(action="poll", node=node_id)
            self.assertTrue(polled["ok"])
            self.assertTrue(any(t["job_id"] == job_id
                                for t in polled["tasks"]))
            self.assertTrue(mesh_sync(
                action="complete",
                params={"job_id": job_id, "result": "done"})["ok"])
            pending = mesh_sync(action="pending")
            self.assertTrue(pending["ok"])
            self.assertTrue(all(t["job_id"] != job_id
                                for t in pending["tasks"]))
            self.assertTrue(mesh_sync(action="stats")["ok"])
            self.assertTrue(mesh_sync(action="prune")["ok"])
            self.assertFalse(mesh_sync(action="frobnicate")["ok"])
        finally:
            if old_home is None:
                del os.environ["NM_HOME"]
            else:
                os.environ["NM_HOME"] = old_home
        # The tool's only static importer is the L5 partner
        # runtime-hardware-mesh handler (a lazy import inside
        # _control_mesh, the /mesh chat surface); the tools
        # registry loads the module dynamically by dotted name
        # (registry.py:3544 "mesh"), and the `nm mesh` CLI imports
        # the mesh organ directly, never the tool.
        mesh_path = (PACKAGE_ROOT
                     / "agents/partner/runtime_hardware_mesh.py")
        mesh_tree = ast.parse(mesh_path.read_text(encoding="utf-8"),
                              filename=str(mesh_path))
        mesh_parts = tuple(mesh_path.relative_to(PACKAGE_ROOT)
                           .with_suffix("").parts)
        mesh_targets = {t for t, _ in imported_nomorals(mesh_tree,
                                                         mesh_parts)}
        self.assertIn("nomorals.tools.mesh", mesh_targets)
        registry_src = (PACKAGE_ROOT / "tools/registry.py").read_text(
            encoding="utf-8")
        self.assertIn('"mesh",  # device mesh nodes + task queue',
                      registry_src)
        cli_path = PACKAGE_ROOT / "cmdline/commands/mesh.py"
        cli_tree = ast.parse(cli_path.read_text(encoding="utf-8"),
                             filename=str(cli_path))
        cli_parts = tuple(cli_path.relative_to(PACKAGE_ROOT)
                          .with_suffix("").parts)
        cli_targets = {t for t, _ in imported_nomorals(cli_tree,
                                                        cli_parts)}
        self.assertNotIn("nomorals.tools.mesh", cli_targets)
        self.assertIn("nomorals.mesh", cli_targets)

    def test_tools_hub_server_composition_pin(self) -> None:
        """The hub-server tool is an L5 composition surface (slice 129).

        ``tools/hub_server.py`` is the brain tool surface over the
        hub organ — "A thin surface over nomorals.hub.server ...
        the tool only routes arguments and shapes the reply" — so it
        pins at L5, the T1.6 agent-composition shape (tools.mesh,
        slice 128; tools.devon_os, slice 127), and the hub organ
        itself stays L5. The pin removes exactly the 1 hub_server
        line from the violation list (15 -> 14) and adds none. The
        composition still exists: the module still statically
        imports hub.server, and the :26 leg still runs: status /
        config / serve / stop all run through HubServer +
        hub_config + serve against an isolated NM_HOME.
        """
        self.assertEqual(layer_of_dotted("nomorals.tools.hub_server"),
                         5)
        self.assertEqual(layer_of_dotted("nomorals.tools"), 4)
        self.assertEqual(layer_of_dotted("nomorals.hub.server"), 5)
        self.assertEqual(layer_of_dotted("nomorals.hub"), 5)
        # The pin rule's upper bound: the static importers are L5
        # (agents/partner/runtime_hardware_mesh, :305) and L7
        # (cmdline/commands/hubserver, :23) — so min_importer is 5.
        self.assertEqual(layer_of_dotted(
            "nomorals.agents.partner.runtime_hardware_mesh"), 5)
        self.assertEqual(layer_of_dotted(
            "nomorals.cmdline.commands.hubserver"), 7)
        # The module still composes the organ: it statically imports
        # hub.server (the pin re-layers the composer, it does not
        # remove the composition).
        path = PACKAGE_ROOT / "tools/hub_server.py"
        tree = ast.parse(path.read_text(encoding="utf-8"),
                         filename=str(path))
        parts = tuple(path.relative_to(PACKAGE_ROOT)
                      .with_suffix("").parts)
        targets = {t for t, _ in imported_nomorals(tree, parts)}
        self.assertIn("nomorals.hub.server", targets)
        # The :26 leg still runs, against an isolated NM_HOME — the
        # same drive as tests/test_hardware_mesh_standalone.py's
        # test_hub_server_tool_status_and_config, plus a serve/stop
        # round-trip on a scratch port.
        import os
        import tempfile

        from nomorals.tools.hub_server import hub_server_sync

        home = tempfile.mkdtemp(prefix="layering-hubserver-")
        old_home = os.environ.get("NM_HOME")
        os.environ["NM_HOME"] = home
        try:
            status = hub_server_sync(action="status")
            self.assertTrue(status["ok"])
            self.assertFalse(status["running"])
            config = hub_server_sync(action="config")
            self.assertTrue(config["ok"])
            self.assertEqual(config["config"]["max_body_bytes"],
                             8 * 1024 * 1024)
            served = hub_server_sync(
                action="serve",
                params={"host": "127.0.0.1", "port": 18962,
                        "token": "probe-token"})
            self.assertTrue(served["ok"])
            self.assertTrue(served["started"])
            running = hub_server_sync(action="status")
            self.assertTrue(running["ok"])
            self.assertTrue(running["running"])
            stopped = hub_server_sync(action="stop")
            self.assertTrue(stopped["ok"])
            self.assertTrue(stopped["stopped"])
            self.assertFalse(hub_server_sync(
                action="frobnicate")["ok"])
        finally:
            if old_home is None:
                del os.environ["NM_HOME"]
            else:
                os.environ["NM_HOME"] = old_home
        # The tool's static importers are the L5 partner
        # runtime-hardware-mesh handler (a lazy import inside
        # _control_hubserver, the /hubserver chat surface) and the
        # L7 `nm hubserver` CLI (a lazy import inside
        # _cmd_hubserver); the tools registry loads the module
        # dynamically by dotted name (registry.py:3545 "hub_server"),
        # and the CLI imports the tool, never the hub organ directly.
        mesh_path = (PACKAGE_ROOT
                     / "agents/partner/runtime_hardware_mesh.py")
        mesh_tree = ast.parse(mesh_path.read_text(encoding="utf-8"),
                              filename=str(mesh_path))
        mesh_parts = tuple(mesh_path.relative_to(PACKAGE_ROOT)
                           .with_suffix("").parts)
        mesh_targets = {t for t, _ in imported_nomorals(mesh_tree,
                                                         mesh_parts)}
        self.assertIn("nomorals.tools.hub_server", mesh_targets)
        registry_src = (PACKAGE_ROOT / "tools/registry.py").read_text(
            encoding="utf-8")
        self.assertIn('"hub_server",  # device hub server '
                      '(not the MediaHub)', registry_src)
        cli_path = PACKAGE_ROOT / "cmdline/commands/hubserver.py"
        cli_tree = ast.parse(cli_path.read_text(encoding="utf-8"),
                             filename=str(cli_path))
        cli_parts = tuple(cli_path.relative_to(PACKAGE_ROOT)
                          .with_suffix("").parts)
        cli_targets = {t for t, _ in imported_nomorals(cli_tree,
                                                        cli_parts)}
        self.assertIn("nomorals.tools.hub_server", cli_targets)
        self.assertNotIn("nomorals.hub.server", cli_targets)

    def test_games_tutorial_steps_leaf_pin(self) -> None:
        """The tutorial-chain data is an L1 leaf (slice 130).

        ``games/tutorial_steps.py`` holds the 7-step chain
        (order + steps + action map) split out of
        ``games/onboarding.py`` — stdlib only, zero nomorals
        imports — so the L4 chat packs can render the
        getting-started pack's games track without importing
        the L5 boost/ledger engine. It pins at L1, the
        autonomy.knobs shape (slice 110): a stdlib-only leaf
        living in an L5 package. ``games/onboarding`` stays L5
        and re-exports the same objects, so ``games/__init__``
        and every existing ``onboarding.TUTORIAL_STEPS`` reader
        keep working unchanged. The pin + the re-point remove
        exactly the 1 packs line from the violation list
        (14 -> 13) and add none.
        """
        self.assertEqual(layer_of_dotted(
            "nomorals.games.tutorial_steps"), 1)
        self.assertEqual(layer_of_dotted(
            "nomorals.social.chat.packs"), 4)
        self.assertEqual(layer_of_dotted(
            "nomorals.games.onboarding"), 5)
        self.assertEqual(layer_of_dotted("nomorals.games"), 5)
        # The pin rule's upper bound: the only importers are L4
        # (social/chat/packs, the re-pointed leg) and L5
        # (games/onboarding itself, the re-export) — so
        # min_importer is 4. Both import the leaf, not the engine.
        ob_path = PACKAGE_ROOT / "games/onboarding.py"
        ob_tree = ast.parse(ob_path.read_text(encoding="utf-8"),
                            filename=str(ob_path))
        ob_parts = tuple(ob_path.relative_to(PACKAGE_ROOT)
                         .with_suffix("").parts)
        ob_targets = {t for t, _ in imported_nomorals(ob_tree,
                                                       ob_parts)}
        self.assertIn("nomorals.games.tutorial_steps", ob_targets)
        # The leaf imports no nomorals module at all.
        leaf_path = PACKAGE_ROOT / "games/tutorial_steps.py"
        leaf_tree = ast.parse(leaf_path.read_text(encoding="utf-8"),
                              filename=str(leaf_path))
        leaf_parts = tuple(leaf_path.relative_to(PACKAGE_ROOT)
                           .with_suffix("").parts)
        self.assertEqual(imported_nomorals(leaf_tree, leaf_parts),
                         [])
        # Packs no longer imports the onboarding engine: it
        # reads the chain from the leaf (the :1649 leg, re-pointed).
        packs_path = PACKAGE_ROOT / "social/chat/packs.py"
        packs_tree = ast.parse(packs_path.read_text(encoding="utf-8"),
                               filename=str(packs_path))
        packs_parts = tuple(packs_path.relative_to(PACKAGE_ROOT)
                            .with_suffix("").parts)
        packs_targets = {t for t, _ in imported_nomorals(packs_tree,
                                                          packs_parts)}
        self.assertIn("nomorals.games.tutorial_steps", packs_targets)
        self.assertNotIn("nomorals.games.onboarding", packs_targets)
        # The engine re-exports the same objects: one definition,
        # two readers, no duplication.
        from nomorals import games as _games
        from nomorals.games import onboarding as _onboarding
        from nomorals.games import tutorial_steps as _steps

        self.assertIs(_onboarding.TUTORIAL_STEPS,
                      _steps.TUTORIAL_STEPS)
        self.assertIs(_onboarding.TUTORIAL_STEPS_ORDER,
                      _steps.TUTORIAL_STEPS_ORDER)
        self.assertIs(_onboarding.ACTION_TO_STEP,
                      _steps.ACTION_TO_STEP)
        self.assertIs(_games.TUTORIAL_STEPS, _steps.TUTORIAL_STEPS)
        self.assertEqual(len(_steps.TUTORIAL_STEPS), 7)
        self.assertEqual(_onboarding.normalize_step_id("/math"),
                         "tutorial_math")
        self.assertEqual(len(_onboarding.tutorial_steps()), 7)
        # The :1649 leg still runs: the getting-started pack's
        # games verb renders the chain, in order, copyable per
        # step — the same drive as the slice-130 probe (no
        # earlier test drove this verb).
        from nomorals.social.chat import packs as _packs

        pack = _packs.pack_by_id("getting-started")
        outcome = _packs.apply_verb(pack, "games", "",
                                    session={}, facts={})
        self.assertIn("games track", outcome.reply)
        for step in _steps.TUTORIAL_STEPS:
            self.assertIn(step["title"], outcome.reply)
        self.assertIn("<code>/math</code>", outcome.reply)
        # The chain predates the catalog: its "quest" step is
        # today's /quests — never a dead command.
        self.assertIn("<code>/quests</code>", outcome.reply)
        self.assertNotIn("<code>/quest</code>", outcome.reply)

    def test_tools_codews_composition_pin(self) -> None:
        """The code-workspace tool is an L5 composition surface (slice 131).

        ``tools/codews.py`` is the brain tool surface over the L5
        codews organ — "the CodeWorkspace for Devon herself",
        mirroring ``nm repo`` verb for verb: status/branches/diff/
        log/commit compose CodeWorkspace, patch_review/patch_apply
        compose review_patch/apply_patch, test/build compose
        run_tests/run_build — so it pins at L5, the T1.6
        agent-composition shape (tools.mesh, slice 128;
        tools/hub_server, slice 129), and the codews organ itself
        stays L5. The pin removes exactly the 1 codews line from
        the violation list (13 -> 12) and adds none. The
        composition still exists: the module still statically
        imports the codews package, and the :32 leg still runs:
        status / branches / patch_review / patch_apply all run
        through the organ against a scratch git repo (the same
        drive as tests/test_craft_webgames_standalone.py's
        test_code_workspace_tool). The tool has no production
        static importer at all — the registry loads it dynamically
        by dotted name and the `nm repo` CLI imports the codews
        organ directly — so 5 <= 5 <= (no importer) satisfies the
        pin rule.
        """
        self.assertEqual(layer_of_dotted("nomorals.tools.codews"), 5)
        self.assertEqual(layer_of_dotted("nomorals.tools"), 4)
        self.assertEqual(layer_of_dotted("nomorals.codews"), 5)
        for dotted in ("nomorals.codews.workspace",
                       "nomorals.codews.patch",
                       "nomorals.codews.run"):
            self.assertEqual(layer_of_dotted(dotted), 5, dotted)
        # The module still composes the organ: it statically imports
        # the codews package (the pin re-layers the composer, it
        # does not remove the composition).
        path = PACKAGE_ROOT / "tools/codews.py"
        tree = ast.parse(path.read_text(encoding="utf-8"),
                         filename=str(path))
        parts = tuple(path.relative_to(PACKAGE_ROOT)
                      .with_suffix("").parts)
        targets = {t for t, _ in imported_nomorals(tree, parts)}
        self.assertIn("nomorals.codews", targets)
        # The :32 leg still runs, through the same FakeRegistry
        # drive as tests/test_craft_webgames_standalone.py's
        # test_code_workspace_tool, against a scratch git repo.
        import shutil
        import subprocess
        import tempfile

        from nomorals.tools.codews import register

        class _FakeRegistry:
            def __init__(self) -> None:
                from types import SimpleNamespace

                self.context = SimpleNamespace(
                    settings=SimpleNamespace(home=""), db=None)
                self.tools: dict = {}

            def register(self, name, **kwargs):
                def deco(fn):
                    self.tools[name] = fn
                    return fn
                return deco

        root = tempfile.mkdtemp(prefix="layering-codews-")
        try:
            subprocess.run(["git", "init", "-q", root], check=True)
            subprocess.run(["git", "-C", root, "config", "user.email",
                            "t@t.t"], check=True)
            subprocess.run(["git", "-C", root, "config", "user.name",
                            "t"], check=True)
            (Path(root) / "a.txt").write_text("hello\n",
                                              encoding="utf-8")
            subprocess.run(["git", "-C", root, "add", "."], check=True)
            subprocess.run(["git", "-C", root, "commit", "-qm",
                            "init"], check=True)
            fake = _FakeRegistry()
            register(fake)
            self.assertIn("code_workspace", fake.tools)
            fn = fake.tools["code_workspace"]
            status = fn(action="status", root=root)
            self.assertIn("branch", status)
            branches = fn(action="branches", root=root)
            self.assertTrue(branches["branches"])
            diff = ("--- a/a.txt\n+++ b/a.txt\n@@ -1 +1 @@\n"
                    "-hello\n+bye\n")
            review = fn(action="patch_review", root=root, diff=diff)
            self.assertEqual(review["totals"]["files"], 1)
            dry = fn(action="patch_apply", root=root, diff=diff)
            self.assertTrue(dry["dry_run"])
            self.assertFalse(dry["applied"])
            self.assertIn("error",
                          fn(action="frobnicate", root=root))
        finally:
            shutil.rmtree(root, ignore_errors=True)
        # No production module statically imports the tool at all:
        # the registry loads it dynamically by dotted name, and the
        # `nm repo` CLI imports the codews organ directly.
        importers = _static_importers("nomorals.tools.codews")
        self.assertEqual(importers, [])
        registry_src = (PACKAGE_ROOT / "tools/registry.py").read_text(
            encoding="utf-8")
        self.assertIn('"codews",  # the CodeWorkspace object: '
                      'status/branches/commit/patch/test/build',
                      registry_src)

    def test_tools_commitments_standalone_composition_pin(self) -> None:
        """The commitments tool is an L5 composition surface (slice 132).

        ``tools/commitments_standalone.py`` is the commitments brain
        tool over the L3 commitments service, plus the remind action,
        whose arm leg composes the L5 scheduling surface: it arms
        one-shot message jobs on the canonical agent scheduler
        through the scheduling tool's own resolver — so it pins at
        L5, the T1.6 agent-composition shape (tools/ta, slice 124;
        tools/identity_standalone, slice 123), and the scheduling
        tool itself stays L5. The pin removes exactly the 1
        commitments_standalone line from the violation list
        (12 -> 11) and adds none. The composition still exists:
        the module still statically imports tools.scheduling and
        the commitments service, and the :46 leg still runs: remind
        with arm arms through the registry-cache leg (the same
        drive as tests/test_games_slice5.py's
        test_tool_remind_lists_and_arms_with_dedupe, with the
        scheduler on the registry context instead of in params),
        and arming with no scheduler anywhere still fails
        honestly. The tool's only static importer is the L7
        `nm commitments` CLI — so 5 <= 5 <= 7 satisfies the pin
        rule — and the registry loads it dynamically by dotted
        name.
        """
        self.assertEqual(
            layer_of_dotted("nomorals.tools.commitments_standalone"), 5)
        self.assertEqual(layer_of_dotted("nomorals.tools"), 4)
        self.assertEqual(layer_of_dotted("nomorals.tools.scheduling"), 5)
        self.assertEqual(
            layer_of_dotted("nomorals.commitments.service"), 3)
        self.assertEqual(layer_of_dotted("nomorals.commitments"), 2)
        # The module still composes both sides: it statically imports
        # the scheduling tool and the commitments service (the pin
        # re-layers the composer, it does not remove the composition).
        path = PACKAGE_ROOT / "tools/commitments_standalone.py"
        tree = ast.parse(path.read_text(encoding="utf-8"),
                         filename=str(path))
        parts = tuple(path.relative_to(PACKAGE_ROOT)
                      .with_suffix("").parts)
        targets = {t for t, _ in imported_nomorals(tree, parts)}
        self.assertIn("nomorals.tools.scheduling", targets)
        self.assertIn("nomorals.commitments.service", targets)
        # The :46 leg still runs, through the same FakeScheduler
        # drive as tests/test_games_slice5.py's
        # test_tool_remind_lists_and_arms_with_dedupe — but with
        # the scheduler on the registry context (extras), so the
        # arm path resolves through the scheduling tool's
        # _scheduler import instead of params["scheduler"].
        import tempfile
        import time
        from types import SimpleNamespace

        from nomorals.commitments.service import CommitmentService
        from nomorals.core.policy import CapabilitySet
        from nomorals.tools import commitments_standalone
        from nomorals.tools.registry import ToolRegistry

        class _FakeScheduler:
            """Scheduler shape: add + list_page (dedupe by name)."""

            def __init__(self) -> None:
                self.jobs: list[dict] = []

            def add(self, name, spec, payload_kind, payload):
                job = {"id": f"job-{len(self.jobs) + 1}",
                       "name": name, "spec": spec,
                       "payload_kind": payload_kind,
                       "payload": payload}
                self.jobs.append(job)
                return job

            def list_page(self, page=1, per_page=0, state="all",
                          filter_text=""):
                return {"jobs": [j for j in self.jobs
                                 if filter_text in j.get("name", "")]}

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            svc = CommitmentService(home=home)
            now = time.time()
            overdue = svc.add(what="call mum back",
                              deadline=now - 3600, promisee="mum")
            future = svc.add(what="send the report",
                             deadline=now + 7200, promisee="boss")
            svc.add(what="learn the piano", deadline=None,
                    promisee=None)
            sched = _FakeScheduler()
            ctx = SimpleNamespace(
                settings=SimpleNamespace(home_path=home),
                extras={"scheduler": sched})
            reg = ToolRegistry(ctx)
            commitments_standalone.register(reg)
            self.assertIsNotNone(reg.get("commitments"))
            out = reg.call("commitments", actor="test",
                           capabilities=CapabilitySet.all(),
                           action="remind",
                           params={"hours": 0, "arm": True})
            self.assertTrue(out.ok, out)
            result = out.unwrap()
            self.assertEqual(result["count"], 3)
            self.assertEqual(len(result["armed"]), 2)
            armed_names = {a["job"] for a in result["armed"]}
            self.assertIn(f"reminder: commitment {overdue.id}",
                          armed_names)
            self.assertIn(f"reminder: commitment {future.id}",
                          armed_names)
            # Arming twice never double-nags (dedupe via list_page).
            out2 = reg.call("commitments", actor="test",
                            capabilities=CapabilitySet.all(),
                            action="remind",
                            params={"hours": 0, "arm": True})
            result2 = out2.unwrap()
            self.assertEqual(result2["armed"], [])
            self.assertEqual(len(result2["already_armed"]), 2)
            self.assertEqual(len(sched.jobs), 2)
            # No scheduler anywhere: arming fails honestly, not
            # silently — the direct-call drive of
            # test_tool_remind_arm_without_scheduler_fails_honestly.
            ctx2 = SimpleNamespace(
                settings=SimpleNamespace(home_path=home))
            out3 = commitments_standalone.commitments_tool(
                "remind", {"hours": 0, "arm": True}, ctx2)
            self.assertFalse(out3["ok"])
            self.assertIn("no scheduler", out3["error"])
        # The tool's only production static importer is the L7 CLI
        # (lazy inside _cmd_commitments); the registry loads it
        # dynamically by dotted name, never by static import.
        importers = _static_importers("nomorals.tools.commitments_standalone")
        self.assertEqual(importers,
                         ["nomorals.cmdline.commands.commitments"])
        registry_src = (PACKAGE_ROOT / "tools/registry.py").read_text(
            encoding="utf-8")
        self.assertIn('"commitments_standalone",  # obligation layer '
                      '— ledger + household composition (census #20)',
                      registry_src)

    def test_tools_health_standalone_composition_pin(self) -> None:
        """The health tool is an L5 composition surface (slice 133).

        ``tools/health_standalone.py`` is the health brain tool over
        the L5 health organ's service: every one of its 24 actions
        runs the same health_action control chat, and its description
        is built from the service's ACTIONS — so it pins at L5, the
        T1.6 agent-composition shape (tools/codews, slice 131;
        tools/commitments_standalone, slice 132), and the health
        service itself stays L5. The pin removes exactly the 1
        health_standalone line from the violation list (11 -> 10)
        and adds none. The composition still exists: the module
        still statically imports health.service, and the :22 leg
        still runs: the tool registers on a registry and answers
        caps/log through health_action (the same drive as
        tests/test_health_standalone.py's
        test_brain_tool_registers_and_runs), and an unknown action
        fails honestly with the full ACTIONS set. The tool has no
        production static importer at all — so 5 <= 5 <= (no
        importer) satisfies the pin rule — and the registry loads
        it dynamically by dotted name.
        """
        self.assertEqual(
            layer_of_dotted("nomorals.tools.health_standalone"), 5)
        self.assertEqual(layer_of_dotted("nomorals.tools"), 4)
        self.assertEqual(
            layer_of_dotted("nomorals.health.service"), 5)
        self.assertEqual(layer_of_dotted("nomorals.health"), 5)
        # The module still composes the organ: it statically imports
        # the health service (the pin re-layers the composer, it does
        # not remove the composition).
        path = PACKAGE_ROOT / "tools/health_standalone.py"
        tree = ast.parse(path.read_text(encoding="utf-8"),
                         filename=str(path))
        parts = tuple(path.relative_to(PACKAGE_ROOT)
                      .with_suffix("").parts)
        targets = {t for t, _ in imported_nomorals(tree, parts)}
        self.assertIn("nomorals.health.service", targets)
        # The :22 leg still runs, through the same drive as
        # tests/test_health_standalone.py's
        # test_brain_tool_registers_and_runs — with NM_HEALTH_DB
        # pointed at a scratch DB so the log leg never touches
        # the real ~/.nomorals/health/timeline.db.
        import tempfile
        from types import SimpleNamespace
        from unittest import mock

        from nomorals.health.service import ACTIONS
        from nomorals.tools import health_standalone
        from nomorals.tools.registry import ToolRegistry

        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(
                "os.environ",
                {"NM_HEALTH_DB": str(Path(tmp) / "health.db")}):
            reg = ToolRegistry(SimpleNamespace(),
                               default_grant_mode="all")
            health_standalone.register(reg)
            self.assertIsNotNone(reg.get("health"))
            out = reg.call("health", actor="test", action="caps")
            self.assertTrue(out.ok, out.error)
            self.assertEqual(out.value["action"], "caps")
            out = reg.call("health", actor="test", action="log",
                           text="slept badly")
            self.assertTrue(out.ok)
            self.assertTrue(out.value["ok"])
            # Unknown action fails honestly — the registry maps
            # the tool's ok=False dict to out.ok False, and the
            # ACTIONS leg of the :22 import surfaces directly
            # through health_action (the same drive as
            # tests/test_health_standalone.py's
            # test_service_unknown_action_honest).
            out = reg.call("health", actor="test",
                           action="diagnose-me")
            self.assertFalse(out.ok)
            from nomorals.health.service import health_action
            bad = health_action("diagnose-me")
            self.assertFalse(bad["ok"])
            self.assertEqual(set(bad["data"]["actions"]),
                             set(ACTIONS))
        # The tool has NO production static importer at all; the
        # registry loads it dynamically by dotted name, never by
        # static import.
        importers = _static_importers("nomorals.tools.health_standalone")
        self.assertEqual(importers, [])
        registry_src = (PACKAGE_ROOT / "tools/registry.py").read_text(
            encoding="utf-8")
        self.assertIn('"health_standalone",  # health organ brain '
                      'tool (census #15)', registry_src)

    def test_tools_integrations_composition_pin(self) -> None:
        """The integrations tool is an L5 composition surface (slice 134).

        ``tools/integrations.py`` is the integrations brain tool over
        the L5 integrations organ: its two tools
        (integration_list / integration_status) both run _sections(),
        which delegates every live section to integrations.expose
        (the one canonical descriptor layer) — so it pins at L5, the
        T1.6 agent-composition shape (tools/codews, slice 131;
        tools/health_standalone, slice 133), and the expose
        submodule itself stays L5. The pin removes exactly the 1
        integrations line from the violation list (10 -> 9) and
        adds none. The composition still exists: the module still
        statically imports nomorals.integrations, and the :27 leg
        still runs: the tool registers on a registry and answers
        the index plus the email section through expose (the same
        drive as tests/test_connectors_standalone.py's
        test_integration_list_and_status), and an unknown section
        fails honestly. The tool has no production static importer
        at all — so 5 <= 5 <= (no importer) satisfies the pin
        rule — and the registry loads it dynamically by dotted name.
        """
        self.assertEqual(
            layer_of_dotted("nomorals.tools.integrations"), 5)
        self.assertEqual(layer_of_dotted("nomorals.tools"), 4)
        self.assertEqual(
            layer_of_dotted("nomorals.integrations"), 5)
        self.assertEqual(
            layer_of_dotted("nomorals.integrations.expose"), 5)
        # The module still composes the organ: it statically imports
        # nomorals.integrations (the pin re-layers the composer, it
        # does not remove the composition). The scan attributes the
        # ``from ..integrations import expose`` leg to the package,
        # not to the submodule — which is why pinning expose down
        # (scenario B) does not even remove the line.
        path = PACKAGE_ROOT / "tools/integrations.py"
        tree = ast.parse(path.read_text(encoding="utf-8"),
                         filename=str(path))
        parts = tuple(path.relative_to(PACKAGE_ROOT)
                      .with_suffix("").parts)
        targets = {t for t, _ in imported_nomorals(tree, parts)}
        self.assertIn("nomorals.integrations", targets)
        # The :27 leg still runs, through the same drive as
        # tests/test_connectors_standalone.py's
        # test_integration_list_and_status.
        from types import SimpleNamespace

        from nomorals.core.policy import CapabilitySet
        from nomorals.tools import integrations
        from nomorals.tools.registry import ToolRegistry

        reg = ToolRegistry()
        integrations.register(reg)
        self.assertIsNotNone(reg.get("integration_list"))
        self.assertIsNotNone(reg.get("integration_status"))
        out = reg.call("integration_list",
                       context=SimpleNamespace(),
                       capabilities=CapabilitySet.all())
        self.assertTrue(out.ok, out.error)
        ids = {s["id"] for s in out.value["integrations"]}
        self.assertEqual(ids, {"email", "calendar", "smarthome",
                               "twin", "shopping", "routines", "voice",
                               "market", "payments"})
        out = reg.call("integration_status",
                       context=SimpleNamespace(), integration="email",
                       capabilities=CapabilitySet.all())
        self.assertTrue(out.ok, out.error)
        names = {b["name"] for b in
                 out.value["integration"]["backends"]}
        self.assertEqual(names, {"gmail_api", "imap"})
        # Unknown section fails honestly — the registry surfaces
        # the tool's {\"ok\": False} as a failed outcome naming
        # the section.
        out = reg.call("integration_status",
                       context=SimpleNamespace(), integration="nope",
                       capabilities=CapabilitySet.all())
        self.assertFalse(out.ok)
        self.assertIn("unknown integration", str(out.error))
        # The tool has NO production static importer at all; the
        # registry loads it dynamically by dotted name, never by
        # static import.
        importers = _static_importers("nomorals.tools.integrations")
        self.assertEqual(importers, [])
        registry_src = (PACKAGE_ROOT / "tools/registry.py").read_text(
            encoding="utf-8")
        self.assertIn('"integrations",  # integrations index + honest '
                      'backend state', registry_src)

    def test_tools_models_provision_composition_pin(self) -> None:
        """The /models tool is an L5 composition surface (slice 135).

        ``tools/models_provision.py`` is the /models brain tool over
        every model-provisioning organ — characters, DJ, voice,
        image, security, accounts — plus the literary house, which
        it reaches through the L5 partner runtime's house
        provisioner (DevonHouseProvisioner / _literary_house /
        _provision_house, :2080 inside _provision_house_entry) — so
        it pins at L5, the T1.6 agent-composition shape
        (tools/health_standalone, slice 133; tools/integrations,
        slice 134), and the partner runtime itself stays L5. The
        pin removes exactly the 1 models_provision line from the
        violation list (9 -> 8) and adds none. The composition
        still exists: the module still statically imports
        nomorals.agents.partner.runtime_meta, and the :2080 leg
        still runs: _provision_house_entry provisions a fake house
        through the runtime's provisioner seam (patchable in tests
        as runtime_meta._literary_house, per that module's own
        docstring), and a failing house fails honestly. The tool's
        only production static importers are the L5 partner
        runtime and the L7 av command — so 5 <= 5 <= 5 satisfies
        the pin rule — and the registry loads it dynamically by
        dotted name.
        """
        self.assertEqual(
            layer_of_dotted("nomorals.tools.models_provision"), 5)
        self.assertEqual(layer_of_dotted("nomorals.tools"), 4)
        self.assertEqual(
            layer_of_dotted("nomorals.agents.partner.runtime_meta"), 5)
        self.assertEqual(
            layer_of_dotted("nomorals.agents.partner"), 5)
        self.assertEqual(
            layer_of_dotted("nomorals.agents.partner.runtime"), 5)
        self.assertEqual(
            layer_of_dotted("nomorals.cmdline.commands.av"), 7)
        # The module still composes the organ: it statically imports
        # nomorals.agents.partner.runtime_meta (the pin re-layers
        # the composer, it does not remove the composition).
        path = PACKAGE_ROOT / "tools/models_provision.py"
        tree = ast.parse(path.read_text(encoding="utf-8"),
                         filename=str(path))
        parts = tuple(path.relative_to(PACKAGE_ROOT)
                      .with_suffix("").parts)
        targets = {t for t, _ in imported_nomorals(tree, parts)}
        self.assertIn("nomorals.agents.partner.runtime_meta", targets)
        # The :2080 leg still runs: _provision_house_entry provisions
        # through the runtime's house-provisioner seam. The import
        # is function-level, so patching the three names on the
        # runtime_meta module drives the real leg.
        from types import SimpleNamespace
        from unittest import mock

        import nomorals.agents.partner.runtime_meta as runtime_meta
        from nomorals.tools import models_provision as mp

        class _FakeAdapter:
            """DevonHouseProvisioner stand-in: notes only."""

            def __init__(self, context=None):
                self.notes = []

        def _fake_provision(house, adapter):
            return {"summary": {"ok": 2, "personas": 2}, "roles": []}

        with mock.patch.object(
                runtime_meta, "_literary_house",
                lambda context: SimpleNamespace()), mock.patch.object(
                runtime_meta, "DevonHouseProvisioner",
                _FakeAdapter), mock.patch.object(
                runtime_meta, "_provision_house", _fake_provision):
            result = mp._provision_house_entry()
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], "installed")
        self.assertIn("house provisioned: 2/2 roles verified",
                      result["detail"])
        # A failing house fails honestly, never with a fake roster.
        with mock.patch.object(
                runtime_meta, "_literary_house",
                side_effect=RuntimeError("no house here")):
            failed = mp._provision_house_entry()
        self.assertFalse(failed["ok"])
        self.assertEqual(failed["status"], "failed")
        self.assertIn("house provision failed: no house here",
                      failed["detail"])
        # The tool's only production static importers are the L5
        # partner runtime and the L7 av command — so 5 <= 5 <= 5
        # satisfies the pin rule. audio/models.py:28 and
        # cmdline/commands/models.py:420 import `nomorals.tools`,
        # the package, not this module.
        importers = _static_importers("nomorals.tools.models_provision")
        self.assertEqual(sorted(importers), [
            "nomorals.agents.partner.runtime",
            "nomorals.cmdline.commands.av"])
        registry_src = (PACKAGE_ROOT / "tools/registry.py").read_text(
            encoding="utf-8")
        self.assertIn('"models_provision",  # Devon provisions herself',
                      registry_src)

    def test_tools_offline_composition_pin(self) -> None:
        """The offline tool is an L5 composition surface (slice 136).

        ``tools/offline.py`` is the offline-fallback brain tool over
        the L5 offline host (agents/offline_host) — status/queue
        compose summarize_offline_state, matrix composes matrix_table
        from the offline organ, and sync composes OfflineHost.drain,
        the same drain the 5-minute tick runs — so it pins at L5,
        the T1.6 agent-composition shape (tools/health_standalone,
        slice 133; tools/models_provision, slice 135), and the
        offline host itself stays L5. The pin removes exactly the 1
        offline line from the violation list (8 -> 7) and adds none.
        The composition still exists: the module still statically
        imports nomorals.agents.offline_host, and the :24 leg still
        runs: on a tmp home the tool answers status (empty queue,
        live connectivity honestly unknown), matrix (rows with
        feature/level), queue (empty) and sync (an empty drain
        applies nothing and reports ok), and an unknown action fails
        honestly; the registry seam still attaches the tool. The
        tool's production static importers are the L5 partner
        runtime's hardware-mesh surface and the L7 Devon endpoints
        surface (the Wave-144 /v1/devon/offline leg) — so
        5 <= 5 <= 7 satisfies the pin rule — and the registry loads
        it dynamically by dotted name.
        """
        self.assertEqual(
            layer_of_dotted("nomorals.tools.offline"), 5)
        self.assertEqual(layer_of_dotted("nomorals.tools"), 4)
        self.assertEqual(
            layer_of_dotted("nomorals.agents.offline_host"), 5)
        self.assertEqual(layer_of_dotted("nomorals.agents"), 5)
        self.assertEqual(
            layer_of_dotted(
                "nomorals.agents.partner.runtime_hardware_mesh"), 5)
        # The module still composes the organ: it statically imports
        # nomorals.agents.offline_host (the pin re-layers the
        # composer, it does not remove the composition).
        path = PACKAGE_ROOT / "tools/offline.py"
        tree = ast.parse(path.read_text(encoding="utf-8"),
                         filename=str(path))
        parts = tuple(path.relative_to(PACKAGE_ROOT)
                      .with_suffix("").parts)
        targets = {t for t, _ in imported_nomorals(tree, parts)}
        self.assertIn("nomorals.agents.offline_host", targets)
        # The :24 leg still runs: drive every action on a tmp home
        # (Path.home patched so the default queue root lands there,
        # never the real ~/.devon/offline).
        import tempfile
        from pathlib import Path as _Path
        from unittest import mock

        from nomorals.tools import offline as offline_tool

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = _Path(tmp)
            with mock.patch.object(
                    _Path, "home",
                    classmethod(lambda cls: tmp_path)):
                status = offline_tool.offline_sync(action="status")
                self.assertTrue(status["ok"])
                self.assertEqual(status["queue"]["total"], 0)
                self.assertIn("live_connectivity", status)
                matrix = offline_tool.offline_sync(action="matrix")
                self.assertTrue(matrix["ok"])
                self.assertTrue(len(matrix["matrix"]) > 0)
                self.assertTrue(all(
                    "feature" in row and "level" in row
                    for row in matrix["matrix"]))
                queue = offline_tool.offline_sync(action="queue")
                self.assertTrue(queue["ok"])
                self.assertEqual(queue["total"], 0)
                drained = offline_tool.offline_sync(action="sync")
                self.assertTrue(drained["ok"])
                self.assertEqual(drained["applied"], [])
                # An unknown action fails honestly, never silently.
                bad = offline_tool.offline_sync(action="bogus")
                self.assertFalse(bad["ok"])
                self.assertIn("unknown offline action", bad["error"])
                # The registry seam still attaches the tool, and the
                # attached tool answers through it.
                class _FakeRegistry:
                    """Minimal register decorator, like the real one."""

                    def __init__(self) -> None:
                        self.tools: dict[str, object] = {}

                    def register(self, name, description="",
                                 **kwargs):
                        def deco(fn):
                            self.tools[name] = fn
                            return fn
                        return deco

                registry = _FakeRegistry()
                offline_tool.register(registry)
                self.assertIn("offline", registry.tools)
                via_registry = registry.tools["offline"](
                    action="matrix")
                self.assertTrue(via_registry["ok"])
        # The tool's production static importers are the L5 partner
        # runtime's hardware-mesh surface (/offline chat) and the
        # L7 Devon endpoints surface (Wave-144 /v1/devon/offline
        # leg, lazy import in devon_endpoints) — so 5 <= 5 <= 7
        # satisfies the pin rule, the shows/travel shape. The
        # `nm offline` CLI imports the host directly, never the tool.
        importers = _static_importers("nomorals.tools.offline")
        self.assertEqual(sorted(importers), [
            "nomorals.agents.partner.runtime_hardware_mesh",
            "nomorals.api.devon_endpoints"])
        self.assertEqual(
            layer_of_dotted("nomorals.api.devon_endpoints"), 7)
        registry_src = (PACKAGE_ROOT / "tools/registry.py").read_text(
            encoding="utf-8")
        self.assertIn('"offline",  # offline queue / sync / capability matrix',
                      registry_src)

    def test_tools_shows_composition_pin(self) -> None:
        """The shows tool is an L5 composition surface (slice 137).

        ``tools/shows.py`` is the shows brain tool over the L2 shows
        organ (store + composer + scheduler) and, for its tick action
        only, over the L5 autonomy tool's show readers — the :313 leg
        imports _show_pulse_sections / _show_research_sections, the
        stored morning-briefing sections and fresh explore claims the
        15-minute tick composes into draft episodes (the same readers
        the autonomy tool's own tick runs) — so it pins at L5, the
        T1.6 agent-composition shape (tools/autonomy, tools/offline,
        slice 136), and tools/autonomy itself stays L5. The pin
        removes exactly the 1 shows line from the violation list
        (7 -> 6) and adds none. The composition still exists: the
        module still statically imports nomorals.tools.autonomy, and
        the :313 leg still runs: on a tmp home the tool lists
        (empty), creates a show, shows it, composes an episode,
        checks a schedule, and ticks (no material yet — the readers
        return [] with no briefing stored — so the due show is
        skipped, never crashed), and an unknown action fails
        honestly; the registry seam still attaches the tool. The
        tool's production static importers are the L7 ``nm
        shows`` CLI and the L7 devon_endpoints shows leg — so
        5 <= 5 <= 7 satisfies the pin rule — and
        the registry loads it dynamically by dotted name.
        """
        self.assertEqual(layer_of_dotted("nomorals.tools.shows"), 5)
        self.assertEqual(layer_of_dotted("nomorals.tools"), 4)
        self.assertEqual(
            layer_of_dotted("nomorals.tools.autonomy"), 5)
        self.assertEqual(
            layer_of_dotted("nomorals.cmdline.commands.shows"), 7)
        # The module still composes the autonomy tool: it statically
        # imports nomorals.tools.autonomy (the pin re-layers the
        # composer, it does not remove the composition).
        path = PACKAGE_ROOT / "tools/shows.py"
        tree = ast.parse(path.read_text(encoding="utf-8"),
                         filename=str(path))
        parts = tuple(path.relative_to(PACKAGE_ROOT)
                      .with_suffix("").parts)
        targets = {t for t, _ in imported_nomorals(tree, parts)}
        self.assertIn("nomorals.tools.autonomy", targets)
        # The :313 leg still runs: drive the actions on a tmp home.
        import tempfile
        from pathlib import Path as _Path
        from types import SimpleNamespace

        from nomorals.tools import shows as shows_tool

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = _Path(tmp)
            context = SimpleNamespace(
                settings=SimpleNamespace(home_path=tmp_path))
            self.assertIn("no shows yet", shows_tool.run_shows(
                context, action="list"))
            created = shows_tool.run_shows(
                context, action="create", target="Morning Pulse",
                text="every 6h")
            self.assertIn("show created", created)
            show_id = shows_tool.show_store(context).list_shows()[0]["id"]
            shown = shows_tool.run_shows(
                context, action="show", target=show_id)
            self.assertIn("Morning Pulse", shown)
            episode = shows_tool.run_shows(
                context, action="episode", target=show_id,
                title="Ep 1", text="Hello world")
            self.assertIn("episode composed", episode)
            sched = shows_tool.run_shows(
                context, action="schedule", target="daily 06:00")
            self.assertIn("schedule understood", sched)
            # The tick drives the :313 leg: the autonomy readers run
            # (empty — no briefing stored, no explore claims) and the
            # due show is skipped for no material, never crashed.
            tick = shows_tool.run_shows(context, action="tick")
            self.assertIn(
                "show schedule tick: 1 show(s), 0 episode(s) composed.",
                tick)
            self.assertIn("skipped", tick)
            # The consumed readers themselves run and return [] here.
            from nomorals.tools.autonomy import (
                _show_pulse_sections,
                _show_research_sections,
            )

            self.assertEqual(_show_pulse_sections(context), [])
            self.assertEqual(_show_research_sections(context), [])
            # An unknown action fails honestly, never silently.
            bad = shows_tool.run_shows(context, action="bogus")
            self.assertIn("unknown shows action 'bogus'", bad)
            # The registry seam still attaches the tool, and the
            # attached tool answers through it.
            class _FakeRegistry:
                """Minimal register decorator, like the real one."""

                def __init__(self) -> None:
                    self.context = context
                    self.tools: dict[str, object] = {}

                def register(self, name, description="",
                             **kwargs):
                    def deco(fn):
                        self.tools[name] = fn
                        return fn
                    return deco

            registry = _FakeRegistry()
            shows_tool.register(registry)
            self.assertIn("shows", registry.tools)
            via_registry = registry.tools["shows"](action="list")
            self.assertIn("Morning Pulse", via_registry)
        # Production static importers: L7 ``nm shows`` CLI and
        # L7 devon_endpoints shows leg — 5 <= 5 <= 7 pin rule.
        importers = _static_importers("nomorals.tools.shows")
        self.assertEqual(importers, ["nomorals.api.devon_endpoints",
                                     "nomorals.cmdline.commands.shows"])
        registry_src = (PACKAGE_ROOT / "tools/registry.py").read_text(
            encoding="utf-8")
        self.assertIn(
            '"shows",  # podcast/radio shows — composer + store + '
            "scheduler (shows organ, not the media show)",
            registry_src)

    def test_tools_travel_composition_pin(self) -> None:
        """The travel tool is an L5 composition surface (slice 138).

        ``tools/travel.py`` is the travel brain tool over the L5
        travel organ — its :52 leg imports control_travel, the
        unified control over watchers, trips, visa, airports,
        white-label clients and group trips, and every action
        dispatches through it — so it pins at L5, the T1.6
        agent-composition shape (tools/autonomy, tools/shows slice
        137, tools/flight_track — the sibling surface over the same
        organ), and travel.control itself stays L5. The pin removes
        exactly the 1 travel line from the violation list (6 -> 5)
        and adds none. The composition still exists: the module
        still statically imports nomorals.travel.control, and the
        :52 leg still runs: on a tmp home the tool reports status,
        answers a visa query, lists trips (none yet), adds a watcher
        and lists it, reports the airport table, and an unknown
        action fails honestly with ToolError; the registry seam still
        attaches the tool. The tool's only production static
        importer is the L7 devon_endpoints travel leg — so
        5 <= 5 <= 7 satisfies the pin rule — and the
        registry loads it dynamically by dotted name.
        """
        self.assertEqual(layer_of_dotted("nomorals.tools.travel"), 5)
        self.assertEqual(layer_of_dotted("nomorals.tools"), 4)
        self.assertEqual(
            layer_of_dotted("nomorals.travel.control"), 5)
        self.assertEqual(layer_of_dotted("nomorals.travel"), 5)
        # The module still composes the travel organ: it statically
        # imports nomorals.travel.control (the pin re-layers the
        # composer, it does not remove the composition).
        path = PACKAGE_ROOT / "tools/travel.py"
        tree = ast.parse(path.read_text(encoding="utf-8"),
                         filename=str(path))
        parts = tuple(path.relative_to(PACKAGE_ROOT)
                      .with_suffix("").parts)
        targets = {t for t, _ in imported_nomorals(tree, parts)}
        self.assertIn("nomorals.travel.control", targets)
        # The :52 leg still runs: drive the actions on a tmp home.
        import tempfile
        from pathlib import Path as _Path

        from nomorals.core.errors import ToolError
        from nomorals.tools import travel as travel_tool

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = _Path(tmp)
            paths = {
                "watchers": str(tmp_path / "w.db"),
                "trips": str(tmp_path / "t.db"),
                "clients": str(tmp_path / "c.db"),
            }
            # The consumed control itself runs on the same home.
            from nomorals.travel.control import control_travel

            self.assertIn("price watchers",
                          control_travel("", paths=paths))
            # The registry seam still attaches the tool, and the
            # attached tool answers through it.
            class _FakeRegistry:
                """Minimal register decorator, like the real one."""

                def __init__(self) -> None:
                    self.tools: dict[str, object] = {}

                def register(self, name, description="",
                             **kwargs):
                    def deco(fn):
                        self.tools[name] = fn
                        return fn
                    return deco

            registry = _FakeRegistry()
            travel_tool.register(registry)
            self.assertIn("travel", registry.tools)
            travel_fn = registry.tools["travel"]
            status = travel_fn(action="status", **paths)
            self.assertIn("price watchers: 0 active of 0", status)
            self.assertIn("trips: 0", status)
            self.assertIn("white-label clients: 0", status)
            self.assertIn("9053 IATA codes", status)
            visa = travel_fn(action="visa", origin="NG",
                             destination="GH", passport="NG", **paths)
            self.assertIn("NG → GH", visa)
            self.assertIn("visa_free", visa)
            trip_list = travel_fn(action="trip", sub="list", **paths)
            self.assertIn("no trips yet", trip_list)
            added = travel_fn(action="watch", sub="add", origin="LOS",
                              destination="LHR", date="2027-01-15",
                              threshold_pct="5", **paths)
            self.assertIn("watching LOS→LHR 2027-01-15", added)
            watches = travel_fn(action="watch", sub="watches", **paths)
            self.assertIn("LOS→LHR 2027-01-15", watches)
            airports = travel_fn(action="airports", **paths)
            self.assertIn("airport table: 9053 IATA codes", airports)
            # An unknown action fails honestly, never silently.
            with self.assertRaises(ToolError) as caught:
                travel_fn(action="bogus", **paths)
            self.assertIn("unknown travel action 'bogus'",
                          str(caught.exception))
        # Only production static importer: L7 devon_endpoints
        # travel leg — 5 <= 5 <= 7 satisfies the pin rule.
        importers = _static_importers("nomorals.tools.travel")
        self.assertEqual(importers, ["nomorals.api.devon_endpoints"])
        registry_src = (PACKAGE_ROOT / "tools/registry.py").read_text(
            encoding="utf-8")
        self.assertIn(
            '"travel",  # price watchers, itineraries, visa, '
            "airports, clients",
            registry_src)

    def test_cognition_surface_ticks_registered_not_imported(self) -> None:
        """The cognition surface dispatches to its L5 organs through
        the tick registry, not imports (slice 139).

        ``cognition/surfaces.py`` (L3) used to import the four L5
        organs directly — ``agents.upgrade_queue``,
        ``autonomy.weakness``, ``missions.golden`` (twice) and
        ``agents.improvement`` — the last 5 upward-import
        violations (5 -> 0). The organs now push into the surface:
        boot registers them (scripts/run_chat_bot.py), the L5 chat
        runtime and the L7 CLI inject them per call, and the
        registry serves the two paths with no higher-layer caller
        (the brain-tool closure, the failure loop's autonomous
        handoff). The surface still dispatches the same five ticks
        — it statically imports none of the four organs — and the
        layering scan finds no violation from it: with this test
        the file takes ``test_no_upward_imports`` to green for the
        first time since slice 103 unmasked the debt (81 -> 0).
        """
        self.assertEqual(layer_of_dotted("nomorals.cognition.surfaces"),
                         3)
        path = PACKAGE_ROOT / "cognition/surfaces.py"
        tree = ast.parse(path.read_text(encoding="utf-8"),
                         filename=str(path))
        parts = tuple(path.relative_to(PACKAGE_ROOT)
                      .with_suffix("").parts)
        targets = {t for t, _ in imported_nomorals(tree, parts)}
        for organ in ("nomorals.agents.upgrade_queue",
                      "nomorals.autonomy.weakness",
                      "nomorals.missions.golden",
                      "nomorals.agents.improvement"):
            self.assertNotIn(organ, targets)
        # The registry is the seam: the five tick names exist, and
        # the L5 organs are wired in by the callers that own them.
        from nomorals.cognition.surfaces import (
            COGNITION_TICK_NAMES,
            registered_cognition_ticks,
        )

        self.assertEqual(COGNITION_TICK_NAMES, (
            "upgrade_queue", "weakness_approve", "golden_run",
            "mission_health", "braineval_feed"))
        self.assertEqual(registered_cognition_ticks(), {})
        # The boot script registers all five (fail-open per tick);
        # the runtime and the CLI inject them per call.
        boot = (PACKAGE_ROOT.parent / "scripts/run_chat_bot.py"
                ).read_text(encoding="utf-8")
        for name in COGNITION_TICK_NAMES:
            self.assertIn(f'"{name}"', boot)
        runtime = (PACKAGE_ROOT / "agents/partner/runtime_cognition.py"
                   ).read_text(encoding="utf-8")
        self.assertIn("_cognition_ticks_for(verb)", runtime)
        cli = (PACKAGE_ROOT / "cmdline/commands/cognition.py"
               ).read_text(encoding="utf-8")
        self.assertIn("_cognition_ticks_for(action)", cli)

    def test_known_violations_have_expiry(self) -> None:
        """Every grandfathered pair has a repair-by date (M-6)."""
        import datetime

        today = datetime.date.today().isoformat()
        missing = {pair for pair in KNOWN_VIOLATIONS
                   if pair not in KNOWN_VIOLATION_EXPIRY}
        self.assertEqual(missing, set(),
                         "KNOWN_VIOLATIONS pairs without an expiry date: "
                         + ", ".join(f"{a} -> {b}" for a, b in sorted(missing)))
        stale = {pair for pair in KNOWN_VIOLATION_EXPIRY
                 if pair not in KNOWN_VIOLATIONS}
        self.assertEqual(stale, set(),
                         "expiry entries for pairs no longer grandfathered: "
                         + ", ".join(f"{a} -> {b}" for a, b in sorted(stale)))
        overdue = {pair: KNOWN_VIOLATION_EXPIRY[pair]
                   for pair in KNOWN_VIOLATIONS
                   if KNOWN_VIOLATION_EXPIRY[pair] < today}
        self.assertEqual(overdue, {},
                         "grandfathered violations past their repair-by "
                         "date — repair them or re-date with a reason: "
                         + ", ".join(f"{a} -> {b} (due {d})"
                                     for (a, b), d in sorted(overdue.items())))

    def test_no_unmapped_packages(self) -> None:
        """Every top-level package has a real layer (CR-15)."""
        pkgs = sorted(
            p.name for p in PACKAGE_ROOT.iterdir()
            if p.is_dir() and not p.name.startswith("__"))
        unmapped = [name for name in pkgs if name not in LAYERS]
        self.assertEqual(unmapped, [],
                         "top-level packages without a layer in LAYERS: "
                         + ", ".join(unmapped))
        with self.assertRaises(ValueError):
            module_layer(Path("nope/mod.py"))

    def test_missing_imports_are_frozen(self) -> None:
        """Imports of nonexistent modules are ratcheted (CR-15)."""
        import datetime

        seen = scan_missing_imports()
        new = seen - KNOWN_MISSING_IMPORTS
        self.assertEqual(new, set(),
                         "new imports of nonexistent modules — fix the "
                         "import instead of grandfathering it:\n  "
                         + "\n  ".join(f"{a} -> {b}" for a, b in sorted(new)))
        stale = {pair for pair in KNOWN_MISSING_IMPORTS - seen
                 if (PACKAGE_ROOT.parent / pair[0].replace(
                     "nomorals.", "nomorals/").replace(".", "/")).with_suffix(".py").is_file()}
        self.assertEqual(stale, set(),
                         "grandfathered missing imports that no longer "
                         "occur — remove from KNOWN_MISSING_IMPORTS:\n  "
                         + "\n  ".join(f"{a} -> {b}" for a, b in sorted(stale)))
        missing = {pair for pair in KNOWN_MISSING_IMPORTS
                   if pair not in MISSING_IMPORT_EXPIRY}
        self.assertEqual(missing, set(),
                         "missing imports without a repair-by date: "
                         + ", ".join(f"{a} -> {b}" for a, b in sorted(missing)))
        today = datetime.date.today().isoformat()
        overdue = {pair: MISSING_IMPORT_EXPIRY[pair]
                   for pair in KNOWN_MISSING_IMPORTS
                   if MISSING_IMPORT_EXPIRY[pair] < today}
        self.assertEqual(overdue, {},
                         "missing imports past their repair-by date: "
                         + ", ".join(f"{a} -> {b} (due {d})"
                                     for (a, b), d in sorted(overdue.items())))

    def test_dynamic_imports_are_frozen(self) -> None:
        """Dynamic imports of nomorals.* are ratcheted (M-6)."""
        seen = scan_dynamic_imports()
        new = seen - KNOWN_DYNAMIC_IMPORTS
        self.assertEqual(new, set(),
                         "new dynamic imports of nomorals.* — review before "
                         "adding to KNOWN_DYNAMIC_IMPORTS:\n  " + "\n  ".join(
                             f"{f}: import_module({t!r})" for f, t in sorted(new)))
        stale = {pair for pair in KNOWN_DYNAMIC_IMPORTS - seen
                 if (PACKAGE_ROOT.parent / pair[0]).is_file()}
        self.assertEqual(stale, set(),
                         "dynamic imports that no longer occur — remove "
                         "from KNOWN_DYNAMIC_IMPORTS:\n  " + "\n  ".join(
                             f"{f}: import_module({t!r})" for f, t in sorted(stale)))

    def test_core_has_no_intra_project_imports(self) -> None:
        """L1 is the kernel: it may not depend on any other subpackage.

        Frozen ratchet (wave-3): 10 pre-existing lazy imports in two
        tracked core modules (endpoint_backends -> accounts/storage/
        media_edit/media/integrations/browser, error_system ->
        scheduler.ensure), all inside functions with fail-open
        guards, shipped before this gate could run green. They are
        recorded exactly — a NEW core import outside core fails, and
        a repaired one must be removed from the frozen set. Repair:
        move the backend adapters out of core (composition layer)
        or inject them; repair-by 2027-06-30, same window as
        KNOWN_VIOLATIONS. Not blessed: L1 purity is the contract.
        """
        frozen = {
            "endpoint_backends.py -> nomorals.accounts.vault",
            "endpoint_backends.py -> nomorals.storage.db",
            "endpoint_backends.py -> nomorals.media_edit.generate",
            "endpoint_backends.py -> nomorals.media_edit",
            "endpoint_backends.py -> nomorals.media_edit.intent",
            "endpoint_backends.py -> nomorals.media.videogen.pipeline",
            "endpoint_backends.py -> nomorals.media_edit.segment",
            "endpoint_backends.py -> nomorals.integrations.stt",
            "endpoint_backends.py -> nomorals.browser.fallback",
            "error_system.py -> nomorals.scheduler.ensure",
        }
        offenders: set[str] = set()
        core_root = PACKAGE_ROOT / "core"
        for path in iter_modules():
            if core_root not in path.parents:
                continue
            for target, _lineno in _module_facts(path).imports:
                if not target.startswith("nomorals.core") \
                        and target != "nomorals":
                    offenders.add(f"{path.name} -> {target}")
        self.assertEqual(
            offenders, frozen,
            "core imports outside core changed (new = violation; "
            "repaired = remove from frozen set):\n  new: "
            + ", ".join(sorted(offenders - frozen))
            + "\n  stale: " + ", ".join(sorted(frozen - offenders)))

    def test_public_api_is_declared(self) -> None:
        """Every module that defines __all__ must actually export those names."""
        paths = iter_modules()
        _ensure_facts(paths)
        for path in paths:
            # Slice 143: the __all__ declaration comes from the
            # shared per-file facts; wave 68 reads the source text
            # only for modules that declare one (the substring
            # check below), not for all ~4,000 files.
            declared = _module_facts(path).all_names
            if declared is None:
                continue
            source = path.read_text(encoding="utf-8")
            with self.subTest(module=path.name):
                for name in declared:
                    self.assertIn(
                        name,
                        source,
                        f"{path.name}: __all__ declares {name!r} which is not defined",
                    )


if __name__ == "__main__":
    unittest.main()
