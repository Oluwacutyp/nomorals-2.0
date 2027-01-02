"""The one pinned census — every registry count, in exactly one place.

Owner ruling (2026-12-12): "A system with stale numbers which are all
results of your laziness and stale approaches even if is just text is
not something to be trusted." Before this module, the tool census was
hardcoded in 67 test pins at five different values (810 / 812 / 814 /
837 / 884) while the live registry held 910 tools, the public-command
census was pinned at 303 / 306 / 319 while the catalog held 319, and
README / ARCHITECTURE / docs quoted a 2026-12-10 census (820 tools,
72 needs-brain, schema v91) as if it were current. Every pin now
imports its number from here, so a census move is a one-file edit plus
the doc lines ``tests/test_stale_numbers.py`` derives and checks.

These constants are a RATCHET, not a derivation: the live counts are
measured from the code (``ToolRegistry().register_builtins()``, the
control catalog, a fresh migration) and pinned here deliberately.
When a lane moves a count, it updates the constant, the accounting
line below, and the doc lines the stale-numbers test names — never
lowers a pin to match a bare environment (the tool census needs the
optional deps numpy/Pillow; without them modules fail to import and
the count reads low, which is an environment limit, not a census).

Measured 2026-12-12 at HEAD ``95452d6`` (stale-numbers audit);
re-measured 2026-12-12 after the 569-branch merge lane
(``lane/branch-merge2``): tools 910 → 1041 (+131: helpdesk, webgames,
hardware-mesh, datasci/trainruns, plugin/skill control, planning,
media per-module revival, legal, marketing/property, models
provisioning, federated search, agents/cognition, core/context/meta
and the rest of the census branches), needs-brain 74 → 79, control
721 → 755, public 319 → 330, listed 718 → 755 (unlisted: none),
dispatch branches 499 → 528. 0 failed modules.
Re-measured 2026-12-12 after the final 569-branch merge lane
(``lane/branch-merge3``: feat/i18n-travel, feat/anime-stream,
feat/legacy-hygiene): tools 1041 → 1055 (+14: i18n/location/travel
6, legacy/learn/impossible + ticks 5, anime/stream 3),
needs-brain 79 → 79, control 755 → 760, public 330, listed 760
(unlisted: none), dispatch branches 528 → 533.
Living-learning lane 2026-12-12: tools 1055 → 1057 (+ living_learning, __living_learning__), needs-brain 79.
General-agent lane 2026-12-12: tools 1057 → 1058 (+ general_agent, model-backed), needs-brain 79 → 80, control 760 → 761 (+ /general), dispatch branches 533 → 534.
Currency-conversion lane 2026-12-12: tools 1058 → 1059 (+ currency_convert), control 761 → 762 (+ /fx), public 330 → 331, dispatch branches 534 → 535.
Image-edit lane 2026-12-12: tools 1059 (unchanged — media_edit already covers meme via explicit ops), control 762 → 763 (+ /imgedit), public 331 → 332, dispatch branches 535 → 536.
OCR + QR lane 2026-12-12: tools 1059 (unchanged — vision_read_text covers OCR, vision_analyze covers QR read; no new brain tool), control 763 → 764 (+ /ocr; /qr already existed), public 332 → 333, dispatch branches 536 (unchanged — /ocr joins the existing makers set literal).
System-profile access lane (slice C) 2026-12-13: tools 1059 → 1064 (+ host_access, run_code — the latter revived by registering execbox; the pin was already 3 behind the live 1062 on main, unaccounted by earlier lanes), control 767 → 768 (+ /host), public 333 (unchanged — /host is owner-only), dispatch branches 539 → 540 (+ /host kind branch).
Browser-nav surfaces lane (slice C) 2026-12-14: tools 1071 → 1072 (+ webnav, the DomDriver brain tool), control 774 → 775 (+ /webnav, owner-only), public 335 (unchanged), dispatch branches 546 → 547 (+ /webnav kind branch). Provisioning: + playwright-chromium (ALL_IDS 110 → 111, EXTRA_ENTRIES 88 → 89, default working set 82 → 83).
Federation-ban slice 3 (``feat/games-classes-improve-slice3``): tools 1059 → 1061 (+ ``fedban``; the second +1 absorbs a stale pin — the base pin was already one behind live: base ``bf09edd`` held 765 control commands live, ``/bingo`` unlisted, against a 764 pin, and the tool pin shows the same one-stale drift), control 764 → 766 (+ ``/fedauto``), public 333 → 335, listed 764 → 765 (unlisted: ``/bingo``), dispatch branches 536 → 537 (+ ``nm fed``).
Devon-can-invoke slice 5 (``feat/games-classes-improve-slice5``): tools 1061 → 1063 (+ ``hardware``, + ``accounts``), needs-brain 80 (unchanged — neither new tool makes a model call or invokes a needs-brain tool), control 766 → 768 (+ ``/hardware``, + ``/account``), public 335 (unchanged — both owner-only), listed 765 → 767 (unlisted: ``/bingo``), dispatch branches 537 → 539 (+ the two handler branches).
Documents slice 12 (``feat/games-classes-improve-slice12``): tools 1063 → 1067. The +3 before this slice is pre-existing drift slices 6–11 never re-pinned (baseline ``b670042`` already holds 1066 live — name-diff vs slice 5: ``failure_status`` (slice 7, error-system unification), ``motion_studio`` + ``highlight_reel`` (slice 11)); this slice adds +1 (``documents`` — universal document engine: read/convert/summarize/compare/citations/contract/versions). Needs-brain 80 (unchanged — the new tool makes no model call; measured live with the pre-existing ``voice_status`` derivation error excluded — see the slice-12 report). Control 768 (unchanged — ``nm doc`` gains versions/citations/contract verbs inside the existing doc handler, no new dispatch branch).
Agents/books slice 17 (``feat/games-classes-improve-slice17``): tools 1067 → 1070 (+ ``agent_roster``, ``novel_rewrite_proof``, ``novel_universe_graph``). The kind census gains one row (433) and one S->N miss (``game/pledges`` — the mayoral-pledges game verb, whose handler chain the walker derives NEEDS-BRAIN; pinned as a known miss per the file's S->N convention, not re-adjudicated). Needs-brain 80 → 81 (+ ``novel_rewrite_proof`` — the rewrite proof invokes a model-backed organ; ``agent_roster`` and ``novel_universe_graph`` derive False). Measured with the pre-existing ``voice_status`` derivation error excluded (torch/TorchMoji missing on the measuring machine; the exclusion is now explicit in ``test_registry_counts_hold``). Re-pinned by slice 18 (``feat/games-classes-improve-slice18``), which found the braindispatch gate red on the slice-17 head and moved the ratchet instead of leaving it red. Slice 42 (feat/games-classes-improve-slice42) fixed the derivation itself — the walker degrades instead of raising — so the exclusion is gone and all tools are counted.
Federation-ban global command (``feat/fedban-global``): tools 1086 (unchanged — the ``fedban`` brain tool gains preview/scope actions, no new tool), control 779 → 780 (+ ``/fedban``), public 337 (unchanged — owner/group-owner only), listed 779 → 780 (unlisted: ``/bingo``), dispatch branches 550 → 551 (+ ``/fedban`` kind branch), ``nm fedban`` console command added (not a dispatch branch — it is a cmdline command, not a chat kind).
Universal-learning lane 2026-12-15: tools 1071 → 1074 (+ __learn_tick__, studio_apply_effect, studio_edit_template; music added variant/source/lyric rows, no new brain tool), packages 108 → 109 (+ nomorals/learning/), test functions 52,386 → 52,435 (+72: 22 substrate + 27 video + 23 music), test files 2,524 → 2,527.

* tools: ``ToolRegistry().register_builtins()`` — TOOL_CENSUS
  names/schemas, 0 failed modules, 0 duplicate registrations,
  NEEDS_BRAIN_CENSUS of them needs-brain (declared + derived split
  pinned below). Historical pin values live in the accounting
  lines above and beside each constant; this summary quotes no
  number of its own, so it cannot go stale.
* commands: CONTROL_COMMAND_CENSUS kinds, PUBLIC_COMMAND_CENSUS
  public; listed/unlisted accounting rides the constants below.
* storage: SCHEMA_VERSION / MIGRATION_CENSUS, a fresh migration
  lands REAL_TABLE_CENSUS real tables (TOTAL_TABLE_CENSUS total
  incl. FTS shadow tables).
"""

from __future__ import annotations

#: Live tool census: len(ToolRegistry().register_builtins()._tools).
#: 1066 at six-branch merge 2026-12-13, recomputed.
#: 1087 after feat/phone-osint added phone_lookup (2026-12-16).
#: 1086 after slice 43 removed the orphan __guardrails_tick__
#: (scheduling.py copy of the marketing guardrails tick — no
#: job ever fired it; the job fires __marketing_guardrails_tick__
#: from marketing/tools.py). The removed tick derived False, so
#: the needs-brain count is unchanged.
#: 1090 after wave-2 studios added godtier_scorecard,
#: failure_digest, verification_matrix, deep_eval (2026-12-22,
#: measured live: 1090 tools, 0 failed modules).
#: 1091 after wave-4 department_learning tool (2026-12-22).
#: 1110 after wave-5 department surfaces (execbox, compat,
#: builders_proxy, exporter, archives, museum, organs_bus,
#: self_improvement, bench; measured live 2026-12-22: 1110 tools,
#: 0 failed modules).
#: 1118 after wave-7 department surfaces (codews, preferences,
#: learning, power, anime, craftlibs, marketing, hardware;
#: measured live 2026-12-22: 1118 tools, 0 failed modules).
#: 1128 after wave-8 department surfaces (music_sources, impossible,
#: plugins, stream, webgames, context, community, autonomy,
#: scheduler, agency; measured live 2026-12-22: 1128 tools,
#: 0 failed modules).
#: 1143 after wave-9 department surfaces (partner, missions, training,
#: learn, research, storage, commerce, travel, immune, health, triggers,
#: mesh+shard, cmdline, profile_runtime; measured live 2026-12-22:
#: 1143 tools, 0 failed modules).
#: 1150 after wave-10 department surfaces (sync, backup,
#: system_profile, skills, ta, builders, partner_core; measured
#: live 2026-12-22: 1150 tools, 0 failed modules).
#: 1159 after wave-11 department surfaces (finance, music, audio,
#: media_edit, craft, cognition, integrations, workspace, browser;
#: measured live 2026-12-22: 1159 tools, 0 failed modules).
#: 1170 after wave-13 department surfaces (books, assets, meta, hub;
#: measured live 2026-12-22: 1170 tools, 0 failed modules).
#: 1175 after wave-14 (tier0_rollback_department,
#: museum_failures_department, tui_department, builders_proxy_traffic,
#: exporter_corpus; measured live 2026-12-22: 1175 tools,
#: 0 failed modules; C dept tools.py surfaces already rode existing
#: wrappers and were not double-registered).
#: 1177 after wave-14G/H (finance_journal journal-integrity verbs,
#: hijack_guard owner-sovereignty tool; measured live 2026-12-22:
#: 1177 tools, 0 failed modules; neither derives needs-brain).
#: 1178 after wave-14M final reconciler (games_stat_points owner
#: stat-point backfill/ledger tool; measured live 2026-12-22:
#: 1178 tools, 0 failed modules, derives needs-brain=False;
#: finance feed verbs rode existing finance_trade/trading tools).
#: 1180 after wave-28 (__arena_tick__ living-world heartbeat +
#: __home_tick__ HomeHub heartbeat; measured live 2026-12-23
#: integrator: 1180 tools, 0 failed modules).
#: 1182 after Wave-1 faith parity (prayer_times + quran tools,
#: neither derives needs-brain — both declared False).
#: 1183 after Wave-1 media/streaming parity (+ streaming tool,
#: declared needs_brain=False).
#: 1186 after Wave-1 temp-comms + sports parity (+ tempmail,
#: tempnumber, sports tools, all declared needs_brain=False).
#: 1187 after Wave-1 shoob parity (+ card_arena tool, declared
#: needs_brain=False, graph dimensions author-declared).
#: 1188 after federated search surface (+ search_everything tool,
#: declared needs_brain=False, graph author-declared).
#: 1189 after 6b places wiring (+ places brain tool over the
#: OSM federation composition, declared needs_brain=False,
#: graph dimensions author-declared; PR #424 drain rebase).
#: 1190 after Septorch game (+ septorch tool, declared
#: needs_brain=False, graph author-declared; direct-main batch).
#: 1191 after Verification fabric (+ verify_fabric tool, declared
#: needs_brain=False, graph author-declared; drain rebase
#: onto main c117bb64 tools 1190).
#: 1195 after devon_canary (+ devon_canary tool, declared
#: needs_brain=False, graph author-declared; direct-main batch).
#: 1196 after planetary observatory (+ planetary_observatory,
#: declared needs_brain=False; PR55 drain union).
#: 1198 after Wave-1 partial parity rebase onto main a5062276
#: (+ surface_utilities + format_studio, declared needs_brain=False,
#: graph author-declared; needs-brain 84 unchanged).
#: 1203 after drain batch4 union (PR20/42/43/44/45/59 exact heads:
#: + living_world, creativity_chain, commerce_builder,
#: anticipatory_presence, ocean_food; all declared needs_brain=False,
#: graph author-declared; needs-brain 84 unchanged; measured live
#: register_builtins 1203, 0 failed modules).
#: 1204 after devon_agent (Devon herself personal agent,
#: declared needs_brain=False, graph author-declared; direct-main).
#: 1207 after land-branches direct batch 422/407/503/509/504
#: (+ personal_calendar, personal_health, personal_finance,
#: all declared needs_brain=False; places already registered).
#: 1208 after composition graft 2026-12-27 (anu/composition-goal
#: 9da92abc): + composition tool, declared needs_brain=False,
#: graph dimensions author-declared.
#: 1209 after scene-kernel graft 2026-12-27
#: (anu/scene-kernel-audit-watch-delivery e058bc00):
#: + scene_kernel tool, declared needs_brain=False,
#: graph dimensions author-declared.
#: 1210 after expansion planner graft 2026-12-27
#: (anu/expansion-audit-escalation c436cb97):
#: + expansion_planner tool, declared needs_brain=False,
#: graph dimensions author-declared.
#: 1221 after hot_patch (Devon hot-patch support
#: AI, declared needs_brain=False, graph author-declared;
#: direct-main).
#: 1222 after merge_gate (536/545/558 wiring door,
#: declared needs_brain=False, graph author-declared;
#: direct-main, measured exact tree eb7ba593 + slice).
TOOL_CENSUS = 1223  # settings/rename: septorch->living_economy, count unchanged

#: Tools whose derived needs-brain flag is set, same registry.
#: Slice 42 fixed the voice_status derivation (it used to raise
#: ImportError without torch, so the count excluded it): the
#: walker now degrades instead of raising, voice_status derives
#: False like any other status tool, and every tool is counted —
#: no exclusion. Slice 43 removed __guardrails_tick__, which
#: derived False, so the needs-brain count is unchanged.
#: 82 measured live 2026-12-22 after wave-2 studios (1090 tools,
#: 0 failed modules; none of the four new studio tools derives
#: needs-brain, and the full derivation counts 82 in this cell).
#: 83 measured live 2026-12-22 after wave-14 (1175 tools,
#: 0 failed modules; one of the five new tools derives needs-brain).
#: Still 83 after wave-14G/H (1177 tools; finance_journal and
#: hijack_guard both derive needs-brain=False, checked live).
#: Still 83 after wave-14M; 84 measured live in PR55 drain run
#: (1196 tools, derived-True 76 -> general_agent declared True).
NEEDS_BRAIN_CENSUS = 84

#: Braindispatch ratchet split (2026-12-25, measured on 8ae333f):
#: of the 83 needs-brain tools, ZERO were author-declared True and
#: all 83 were walker-derived; 5 tools declared False (core_config,
#: context_engine, organs, help, tools_list) and 1175 of 1180 were
#: undeclared. Derivation also overwrote spec.needs_brain, so the
#: split was unmeasurable after first read — registry provenance
#: tracking fixed that. Ratchet rules: declared-True grows only by
#: authors stating needs_brain=True at registration (first tranche:
#: the 8 vision tools, every one a direct router.describe_image
#: consult); derived-True and undeclared are CEILINGS that only
#: shrink; the 83 total never rises on derivation alone — a new
#: needs-brain tool must arrive declared, moving declared-True and
#: the census in the same reviewed change.
#: Rebased onto 590a399 (census 1182): prayer_times + quran both
#: declare needs_brain=False, so declared-False 5 -> 7 and the
#: undeclared ceiling is unchanged (1182 - 8 - 7 = 1167).
#: Streaming parity: +1 declared-False (7 -> 8), undeclared
#: ceiling unchanged (1183 - 8 - 8 = 1167).
#: Temp-comms + sports parity: +3 declared-False (8 -> 11),
#: undeclared ceiling unchanged (1186 - 8 - 11 = 1167).
#: Card-arena parity: +1 declared-False (11 -> 12), undeclared
#: ceiling unchanged (1187 - 8 - 12 = 1167).
#: Search-everything: +1 declared-False (12 -> 13), undeclared
#: ceiling unchanged (1188 - 8 - 13 = 1167).
#: Places parity: +1 declared-False (13 -> 14), undeclared
#: ceiling unchanged (1189 - 8 - 14 = 1167).
#: Braindispatch tranches 2+3 landed 2026-12-27 (anu branch
#: a8fb33cd grafted onto current main): 9 books + 4 evolution +
#: 4 media_director derived-True tools now declare
#: needs_brain=True. Declared-True 9 -> 26, derived-True ceiling
#: 75 -> 58 (84 - 26), undeclared ceiling 1167 -> 1149
#: (1207 - 26 - 32); needs-brain census total still 84.
NEEDS_BRAIN_DECLARED_TRUE = 26
#: Verification fabric: +1 declared-False (15 -> 16), undeclared
#: ceiling unchanged (1191 - 8 - 16 = 1167).
#: Planetary + general_agent declared-True: declared-False 20 -> 21,
#: undeclared 1166 under ceiling 1167 (1196 - 9 - 21 = 1166).
#: Wave-1 partial parity: +2 declared-False (21 -> 23),
#: undeclared 1166 under ceiling 1167.
#: Drain batch4 union: +5 declared-False (23 -> 28),
#: undeclared 1166 under ceiling 1167 (1203 - 9 - 28 = 1166).
#: Composition: +1 declared-False (32 -> 33), undeclared
#: ceiling unchanged (1208 - 26 - 33 = 1149).
#: Scene kernel: +1 declared-False (33 -> 34), undeclared
#: ceiling unchanged (1209 - 26 - 34 = 1149).
#: Expansion planner: +1 declared-False (34 -> 35), undeclared
#: ceiling unchanged (1210 - 26 - 35 = 1149).
#: Agent-society + self-evolving-dev: +2 declared-False
#: (35 -> 37 at 1212 tools, measured exact tree 53297c51).
#: Duplicate/hash fix 2026-12-27: the nine tools added since
#: (code_review, hot_patch, memory_supersession, parity_missing,
#: parity_probes, plain_word_census, space_observatory,
#: universal_devon, world_render) all declare needs_brain=False,
#: so declared-False 37 -> 46 at 1221 tools (measured exact tree
#: 4cfb25b9, 0 failed) and the undeclared ceiling tightens
#: 1151 -> 1149 (1221 - 26 - 46). Pin was 44, stale.
#: Merge-gate wiring: +1 declared-False (46 -> 47 at 1222
#: tools), undeclared ceiling unchanged (1222 - 26 - 47).
#: Office door: +1 declared-False (47 -> 48 at 1223 tools),
#: undeclared ceiling unchanged (1223 - 26 - 48).
NEEDS_BRAIN_DECLARED_FALSE = 48
NEEDS_BRAIN_DERIVED_TRUE_CEILING = 58
NEEDS_BRAIN_UNDECLARED_CEILING = 1149

#: Chat command catalog: len(CONTROL_COMMANDS).
#: 770 recomputed at six-branch merge 2026-12-13.
#: 781 after feat/phone-osint added /phone (2026-12-16).
#: 786 after slices 36-39 added /jobs (slice 36) and
#: uno/clicker/guesssong/namethetune (slice 39), re-derived live.
#: 848 after wave-28 (+43 living-world arena primaries,
#: arena_home..arena_config; measured live 2026-12-23).
#: 925 after waves 30/33 (department + Lagos Life + design).
#: 935 after wave-37 (+10 arena fun/deeper primaries,
#: arena_fun..arena_fonts; measured live 2026-12-23).
#: 939 after wave-38 (+4 arena festival primaries);
#: 943 after wave-39 (+4 arena living-day primaries).
#: 1007 after waves 40-56 (arena departments/saga/seasonal);
#: 1015 after wave-57 (+ /fleet owner-only, +7 deep seasonal
#: primaries arena_seasonal_{arc,combo,personal,economy,
#: countdown,chain,traditions}; measured live 2026-12-24).
#: 1016 after convtxt; 1305 after Septorch floor (+289
#: arena_floor primaries, listed; measured live PR55 drain).
#: Graph declarations ratchet (2026-12-25): per dimension
#: (inputs/outputs/cost/latency/idempotency/surfaces), how many of
#: the TOOL_CENSUS tools author-DECLARED the dimension
#: (metadata["graph"] or an explicit ToolSpec field), how many a
#: labelled derivation rule read off the spec, and how many are
#: UNKNOWN. Declared counts are exact pins; unknown counts are
#: CEILINGS that only shrink — a new tool arriving unknown on a
#: dimension fails the measurement gate until its author declares
#: the dimension or a derivation rule is argued in. Derived is the
#: remainder (TOOL_CENSUS - declared - unknown) and is reported in
#: the measurement artifact with its rule histogram. Measured
#: 2026-12-25, run 51803315166 on bf0760a (pre-walk census, so the
#: cost/latency model rule keys on the 8 DECLARED needs-brain tools
#: only, 1182 tools): inputs 0/1053/129, outputs 0/990/192, cost
#: 0/298/884, latency 0/309/873, idempotency 9/4/1169 (kind is
#: degenerate "io" for nearly every tool, so idempotency is the
#: widest honest gap), surfaces 0/1182/0 (1101 brain + 81 internal
#: ticks). Rebased onto 1183 tools (streaming, PR #13): streaming
#: derives inputs/outputs/cost/latency/surfaces and declares
#: idempotent (read-only discovery), so declared idempotency
#: 9 -> 10, every unknown ceiling unchanged, surfaces derived
#: 1183 (1102 brain + 81 internal). Temp-comms + sports parity
#: (1186 tools): tempmail/tempnumber/sports each derive
#: inputs/outputs/cost/latency/surfaces (parameters schema +
#: net.out) and declare idempotency (tempmail False — create/
#: delete mutate; tempnumber/sports True — read-only), so
#: declared idempotency 10 -> 13, every unknown ceiling
#: unchanged, surfaces derived 1186 (1105 brain + 81 internal).
#: Card-arena parity (1187 tools): card_arena is the first tool
#: to author-declare every graph dimension via
#: metadata["graph"] (register() gained the metadata
#: passthrough that makes declaration reachable), so each
#: declared count +1 (idempotency 13 -> 14) and every unknown
#: ceiling unchanged; surfaces declared 1 + derived 1186
#: (1105 brain + 81 internal).
#: Search-everything (1188 tools): author-declares every graph
#: dimension, each declared count +1 (idempotency 14 -> 15),
#: unknown ceilings unchanged.
#: Places parity (1189 tools): places author-declares every
#: graph dimension via metadata["graph"] (read-only search,
#: idempotent), so each declared count +1 (idempotency
#: 15 -> 16) and every unknown ceiling unchanged; surfaces
#: declared 3 + derived 1186 (1105 brain + 81 internal).
#: Verification fabric (1191 tools): author-declares every graph
#: dimension, each declared count +1 (idempotency 17 -> 18),
#: unknown ceilings unchanged.
#: Planetary observatory (1196 tools): author-declares every graph
#: dimension, each declared count +1 (idempotency 22 -> 23),
#: unknown ceilings unchanged.
#: Drain batch4 union: 5 more author-declared tools, each declared
#: count +5 (idempotency 25 -> 30), unknown ceilings unchanged.
#: Land-branches batch: personal_calendar/personal_health/
#: personal_finance author-declare outputs/cost/latency +
#: idempotency annotation (+3 each); inputs/surfaces derive.
#: Composition (1208 tools): author-declares every graph
#: dimension, each declared count +1 (idempotency 34 -> 35),
#: unknown ceilings unchanged.
#: Scene/expansion/agent-society grafts (1209 -> 1211 tools):
#: each author-declares every graph dimension, declared
#: 22/25/25/25/38/22 at agent-society; unknown ceilings
#: unchanged. The pins below then went stale: board-decision
#: graft (+ self_evolving_dev) and the nine author-declaring
#: tools since (code_review, hot_patch, memory_supersession,
#: parity_missing, parity_probes, plain_word_census,
#: space_observatory, universal_devon, world_render) each
#: declare every dimension, so declared +10 per dimension.
#: Graph-pins fix 2026-12-27, measured exact tree main
#: c3deb4b6 (1221 tools, 0 failed, duplicates []): declared
#: inputs 32 / outputs 35 / cost 35 / latency 35 /
#: idempotency 48 / surfaces 32 (derived 1189/994/1042/
#: 1020/496/1189); unknown measured 0/192/144/166/677/0,
#: so unknown ceilings tightened to measured (inputs
#: 129 -> 0, cost 884 -> 144, latency 873 -> 166,
#: idempotency 1169 -> 677; outputs 192 and surfaces 0
#: unchanged) — downward only, no ceiling raised. The
#: unknown drop is derivation rules (capability-local/read/
#: send, parameters-schema, registry-membership) covering
#: tools the 1182-tool ceilings left unknown.
#: Merge-gate wiring: merge_gate declares every dimension,
#: so declared +1 per dimension at 1222 tools; unknown
#: ceilings unchanged (declared tool adds no unknown).
#: Office door: office declares every dimension, declared
#: +1 per dimension at 1223 tools; unknown ceilings unchanged.
GRAPH_DECLARED = {
    "inputs": 34,
    "outputs": 37,
    "cost": 37,
    "latency": 37,
    "idempotency": 50,
    "surfaces": 34,
}
GRAPH_UNKNOWN_CEILING = {
    "inputs": 0,
    "outputs": 192,
    "cost": 144,
    "latency": 166,
    "idempotency": 677,
    "surfaces": 0,
}

#: Schema-vs-handler guard ratchet (2026-12-25): per finding category,
#: how many TOOLS carry the defect (schema parameter the handler
#: rejects, variadic name advertised, handler parameter/consumption
#: the schema hides, swallowed schema parameter, required mismatch,
#: unreachable required) plus how many tools are UNKNOWN (opaque
#: **kwargs forwarding / unreadable signature). Ceilings only shrink:
#: a new tool arriving with a schema its handler rejects fails the
#: measurement gate until the schema or handler is fixed, or an
#: exemption with a recorded reason is declared in
#: metadata["schema_handler"]. Measured by
#: nomorals/tools/schema_handler_guard.py in the measurement gate;
#: findings ride the registry-measurement.txt artifact. Pinned
#: exactly from head f22c8a4, runs 51862709524 + 51862711898,
#: artifacts 17889742943 + 17888914887 (identical census,
#: tools 1187, status clean 829 / flagged 333 / unknown 25,
#: category params rejected 6, undeclared_accepted 45,
#: undeclared_consumed 98, required_mismatch 384, rest 0).
#: Ceilings are per-category TOOL counts; only shrink from here.
SCHEMA_HANDLER_CEILING = {
    "rejected": 3,
    "variadic_schema": 0,
    "undeclared_accepted": 40,
    "undeclared_consumed": 12,
    "swallowed_unconsumed": 0,
    "required_mismatch": 3,  # measured 2026-12-27 main dfb86475, 1221 tools (was 288)
    "unreachable_required": 0,
    "unknown": 25,
}

#: Wave55 empire mirrors +6 (arena_empire_hub/mercenary/vest/mine/
#: index + canary door accounting measured 2026-12-27 exact tree
#: c4b61c8e: 1330 commands, 880 public). Schema-handler drift fix
#: same lane: universal_devon question declared + receipt passed,
#: agency/workspace explicit params — accepted 41->40, unknown
#: 27->25, ceilings unchanged (never raised).
#: Skilldoctor stack: +7 owner-only /skilldoctor /intake
#: /xread /vidprompt /promptgallery /calldesk /fakecall
#: (1336 -> 1343, public 879 unchanged; measured recarry).
CONTROL_COMMAND_CENSUS = 1369  # +1 orisha public department; +7 peaceport doors (nativeform/webview/btnicon/bizpills/adminbadge/statusreactpost/voalbum, owner-only); pin was stale by 1 at 1359 (measured 1360 pre-lane)

#: Public (non-owner-only) commands: len(PUBLIC_COMMANDS).
#: 340 after slices 36-39 (337 after phone-osint).
#: 338 after wave-14 scope audit (flyer/fedauto were labelled
#: owner-only yet sat in the public grant; personal scope now,
#: measured live 2026-12-22 wave-14M: 786 control, 338 public,
#: all 786 listed, none unlisted).
#: 401 after wave-28 (the 43 arena primaries are public,
#: multi-tenant; measured live 2026-12-23).
#: 478 after waves 30/33; 488 after wave-37 (fun/deeper
#: primaries are public, multi-tenant); 492 after wave-38;
#: 496 after wave-39; 495 after wave-48 (bare /arena is
#: verb-scoped personal, living verbs public via scope).
#: 559 after wave-56; 566 after wave-57; 855 after Septorch
#: floor (+289 public arena_floor primaries, measured live).
#: 857 after Septorch wave10 slots (+2 public arena_floor);
#: 863 after Septorch wave11 embassy (+4 public arena_floor).
#: 863 after Septorch wave12 elections (+4 public arena_floor:
#: pres/referendum/impeach/debate).
PUBLIC_COMMAND_CENSUS = 884  # measured; pin was stale by 1 at 882 (peaceport doors are owner-only, public unchanged by them)

#: ``nm`` CLI census: len(command_index()) top-level commands and
#: total aliases in CLI_ALIASES (nomorals/cmdline/parser.py), measured
#: 2026-12-27 exact tree 68f51274. Pinned here so the SUITE_RUNTIME
#: claim "258 commands / 131 aliases — pinned" is true; the stale
#: gate derives both from the parser AST.
CLI_COMMAND_CENSUS = 258
CLI_ALIAS_CENSUS = 131

#: Storage schema: max migration version / len(MIGRATIONS).
SCHEMA_VERSION = 97
MIGRATION_CENSUS = 97

#: Fresh-migration table counts (real = excl. FTS shadow tables,
#: sqlite_sequence and schema_migrations*).
REAL_TABLE_CENSUS = 128
TOTAL_TABLE_CENSUS = 156

__all__ = [
    "TOOL_CENSUS",
    "NEEDS_BRAIN_CENSUS",
    "NEEDS_BRAIN_DECLARED_TRUE",
    "NEEDS_BRAIN_DECLARED_FALSE",
    "NEEDS_BRAIN_DERIVED_TRUE_CEILING",
    "NEEDS_BRAIN_UNDECLARED_CEILING",
    "GRAPH_DECLARED",
    "GRAPH_UNKNOWN_CEILING",
    "SCHEMA_HANDLER_CEILING",
    "CONTROL_COMMAND_CENSUS",
    "PUBLIC_COMMAND_CENSUS",
    "CLI_COMMAND_CENSUS",
    "CLI_ALIAS_CENSUS",
    "SCHEMA_VERSION",
    "MIGRATION_CENSUS",
    "REAL_TABLE_CENSUS",
    "TOTAL_TABLE_CENSUS",
]
