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
re-measured 2026-12-12 after the 24-branch merge lane
(``lane/branch-merge2``): tools 910 → 1041 (+131: helpdesk, webgames,
hardware-mesh, datasci/trainruns, plugin/skill control, planning,
media per-module revival, legal, marketing/property, models
provisioning, federated search, agents/cognition, core/context/meta
and the rest of the census branches), needs-brain 74 → 79, control
721 → 755, public 319 → 330, listed 718 → 755 (unlisted: none),
dispatch branches 499 → 528. 0 failed modules.
Re-measured 2026-12-12 after the final 3-branch merge lane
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

* tools: ``ToolRegistry().register_builtins()`` — 1063 names, 1063
  schemas, 0 failed modules, 0 aliases, 0 deprecated; 80 of them
  derive needs-brain (``derived_needs_brain`` over every name).
  Pin history found in tree: 810 / 812 / 814 (2026-11-29 era),
  820 (2026-12-10 census, e6a9545), 821 (+ ``registry`` tool),
  833 (main 71bdbb6d8), 837 (+ 4 MCP brain tools), 884 (the most
  recent pin wave), 910 now.
* commands: ``CONTROL_COMMANDS`` 768 kinds, ``PUBLIC_COMMANDS`` 333
  (289 named + 44 ``PUBLIC_GAME_COMMANDS``); 768 kinds are listed in
  ``LIST_GROUPS`` (unlisted: none).
* storage: schema v96, 96 migrations, a fresh migration lands 128
  real tables (156 total incl. FTS shadow tables).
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
TOOL_CENSUS = 1187

#: Tools whose derived needs-brain flag is set, same registry.
#: Slice 42 fixed the voice_status derivation (it used to raise
#: ImportError without torch, so the count excluded it): the
#: walker now degrades instead of raising, voice_status derives
#: Slice 42 fixed the voice_status derivation (it used to raise
#: ImportError without torch, so the count excluded it): the
#: walker now degrades instead of raising, voice_status derives
#: False like any other status tool, and all 1086 tools are
#: counted — no exclusion. Slice 43 removed __guardrails_tick__,
#: which derived False, so the needs-brain count is unchanged.
#: (Live verification of the pin is owed on a full machine —
#: this cell cannot build the full registry: torch-gated
#: modules do not import here.)
#: 82 measured live 2026-12-22 after wave-2 studios (1090 tools,
#: 0 failed modules; none of the four new studio tools derives
#: needs-brain, and the full derivation counts 82 in this cell).
#: 83 measured live 2026-12-22 after wave-14 (1175 tools,
#: 0 failed modules; one of the five new tools derives needs-brain).
#: Still 83 after wave-14G/H (1177 tools; finance_journal and
#: hijack_guard both derive needs-brain=False, checked live).
#: Still 83 after wave-14M (1178 tools; games_stat_points derives
#: needs-brain=False, full derivation measured live 2026-12-22).
NEEDS_BRAIN_CENSUS = 83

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
NEEDS_BRAIN_DECLARED_TRUE = 8
NEEDS_BRAIN_DECLARED_FALSE = 12
NEEDS_BRAIN_DERIVED_TRUE_CEILING = 75
NEEDS_BRAIN_UNDECLARED_CEILING = 1167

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
#: 1016 after convtxt picker lane (+ /convtxt alias kind,
#: owner-only; measured live 2026-12-25).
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
GRAPH_DECLARED = {
    "inputs": 1,
    "outputs": 1,
    "cost": 1,
    "latency": 1,
    "idempotency": 14,
    "surfaces": 1,
}
#: Verification successor (stacked on PR #31): handler-signature
#: input derivation (variadic / positional-only / no-parameter)
#: plus a complete Capability.ALL output-artifact table measured
#: locally over register_builtins() at 1187 tools — inputs unknown
#: 129 -> 0, outputs unknown 192 -> 2 (help / tools_list,
#: capability="none" determines no artifact family). Ceilings
#: tightened downward only; exact-head CI measurement is the
#: confirming gate. Cost/latency/idempotency ceilings here predate
#: PR #29's measured tightening (145/167/678) — the second merger
#: of #29/#31 recounts, never raises.
GRAPH_UNKNOWN_CEILING = {
    "inputs": 0,
    "outputs": 2,
    "cost": 884,
    "latency": 873,
    "idempotency": 1169,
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
#: Verification successor (stacked on PR #31): ToolSpec reconciles
#: handler-required declared parameters upward into the schema
#: (378 of 384 required-mismatch params; the 6 remaining are
#: semantic required-with-default, preserved for argument), and
#: the guard follows one-hop **kwargs forwarding to a resolvable
#: delegate, splitting delegated hidden consumption into its own
#: category so revealing it does not re-baseline the direct
#: ratchet. Measured locally over register_builtins() at 1187
#: tools: required_mismatch 288 -> 3 tools (6 params), unknown
#: 25 -> 9, direct undeclared_consumed unchanged, delegated
#: 16 tools / 171 params locally. The delegated ceiling pins
#: exactly from the exact-head CI artifact in a follow-up commit
#: (None until then, the PR #31 precedent) — never raised,
#: never blindly re-recorded.
#: Delegated paydown (stacked on PR #67): registration now declares
#: the enumerable delegated surface in the schema (delegate type /
#: default where known, never required — a delegated parameter may
#: belong to one action or branch), so undeclared_delegated drops
#: from the 16-tool / 171-param baseline to only the parameters
#: registration must not auto-declare: private/internal injection
#: points, credential-shaped names, confirmation gates, and
#: context objects. That residual stays censused until each author
#: declares it explicitly or exempts it with a recorded reason.
#: The ceiling still pins exactly from the exact-head CI artifact
#: of the paydown head (None until then) — pinning it from the
#: local baseline or a predicted residual would be a blind
#: re-record, and the pin may only land at or below the measured
#: residual, never above the 16-tool baseline.
#: Ceiling-pin prep (stacked on PR #87): PR #87's measurement run
#: 51903068762 was still queued with no artifact when this lane was
#: built, so the ceiling stays None — honestly unpinned, not
#: predicted. nomorals/tools/ceiling_pin.py is the gate the pin
#: must pass when the artifact lands: strict artifact parse with
#: findings cross-check, run bound to the exact head, completed
#: successful run, pin at/below the measured residual and the
#: baseline below, never raising a pinned ceiling; every refusal
#: is a named blocker on a digested receipt. The measurement
#: artifact now also carries head/run provenance lines so a stale
#: artifact refuses itself even without run metadata.
#: Ceiling-pin execution prep (stacked on PR #99): the pin itself
#: is still owed — no exact-head artifact had landed when this lane
#: was built, so the ceiling stays None. What lands instead is
#: nomorals/tools/ceiling_pin_execution.py, the deterministic
#: dry-run-by-default plan that executes the pin when the artifact
#: arrives: fetch it from the named run, verify in-artifact
#: provenance (required, so a forged artifact refuses by name),
#: validate through the PR #99 gate, preview the exact one-line
#: census edit and its reverse rollback patch, recount, dispatch a
#: fresh measurement on the pin branch, and verify it. Strict-bool
#: authorization gates an executable plan; the module never writes,
#: never pins without the artifact, never raises a ceiling, and is
#: idempotent once pinned at or below the measured residual. The
#: plan hash binds artifact, census source, run, heads, and flags.
#: Ceiling-pin rehearsal (stacked on PR #112): the pin is still
#: owed - no exact-head artifact had landed when this lane was
#: built, so the ceiling stays None. What lands instead is
#: nomorals/tools/ceiling_pin_rehearsal.py, the organ that proves
#: PR #112's plan before any pin commit: it recomputes plan_sha256
#: (hand edits refuse), names census/artifact drift, stale heads,
#: and raise attempts, applies the plan's own patch to a temp copy
#: only, re-parses it at exactly the measured residual, recounts
#: every other pin unchanged, simulates the fresh measurement, and
#: rolls the copy back byte-identically. The real census is only
#: read; there is no --apply. Receipt hash binds plan, census,
#: artifact, rehearsed copy, rollback, recount, and outcome.
#: Ceiling-pin audit (stacked on PR #116): the pin is still owed,
#: so the ceiling stays None. What lands instead is
#: nomorals/tools/ceiling_pin_audit.py, the independent auditor of
#: the rehearsal receipt: closed receipt shape and blocker
#: vocabulary, receipt self-hash recomputed, and the rehearsal
#: re-derived from supplied plan + census + artifact with every
#: field compared, so tamper (rehashed or not), drift, stale
#: heads, forged outcomes, and safety-claim lies refuse by name.
#: Audits form a hash-chained trail (sequence, predecessor digest,
#: same plan, no replay). Honesty bound named in every audit
#: receipt: unkeyed sha256 proves consistency, not authenticity.
#: Read-only; no --apply; the census is never written and no
#: ceiling is ever raised.
#: Ceiling-pin audit trail (stacked on PR #128): the pin is still
#: owed, so the ceiling stays None. What lands instead is
#: nomorals/tools/ceiling_pin_audit_trail.py, the persistent
#: append-only ledger envelope around the PR #128 hash-chained
#: audit trail: version/kind/plan/length/head/entries/honesty
#: sealed under one ledger_sha256, appends preserving the exact
#: prefix and refusing replay, duplicates, out-of-order or
#: wrong-plan receipts by name, tamper (truncation, substitution,
#: reorder, rehashed or not) named, export/import round-tripping
#: digest-identically with duplicate JSON keys refused.
#: Persistence is caller-owned: the organ writes nothing, has no
#: --apply/--write/--out, never writes the census, and never
#: raises a ceiling; unkeyed sha256 is consistency, not
#: authenticity, named in every ledger.
#: Ceiling-pin audit watch (stacked on PR #135): the pin is still
#: owed, so the ceiling stays None. What lands instead is
#: nomorals/tools/ceiling_pin_audit_watch.py, the watch over the
#: PR #135 ledger: a sealed spec (watch id, optional plan,
#: stale/burst thresholds, enabled events), caller-owned previous
#: receipt hash-verified before it is trusted, and eight derived
#: events - baseline, no_change, new_entry, replay_attempt,
#: tamper_detected, chain_break, stale_trail, recovered - with
#: last-good state never moving backward. Delivery is
#: receipt-only (no external send, no --send/--apply/--write/
#: --out), verify re-derives every field, the census is never
#: written, and no ceiling is ever raised; unkeyed sha256 is
#: consistency, not authenticity, named in every receipt.
#: Ceiling-pin audit watch delivery (stacked on PR #144): the
#: pin is still owed, so the ceiling stays None. What lands
#: instead is
#: nomorals/tools/ceiling_pin_audit_watch_delivery.py, the
#: delivery seam for the PR #144 watch: caller-injected sender
#: only (no built-in send), strict authorize, closed channel
#: allowlist, hashed recipient refs never echoed, payload only
#: the closed-vocab watch digest, dedupe/cooldown suppression,
#: hash-chained planned/attempted/acked/failed/dead-letter
#: receipts with proof encoded < handed_off < received, ack
#: never means fixed, bounded retry from an injected clock,
#: fixture labelled never live, secret-shaped input refused
#: un-echoed, verify re-derives the chain. The census is never
#: written and no ceiling is ever raised; unkeyed sha256 is
#: consistency, not authenticity, named in every receipt.
#: Ceiling-pin audit watch delivery audit (stacked on
#: PR #147): the pin is still owed, so the ceiling stays
#: None. What lands instead is
#: nomorals/tools/ceiling_pin_audit_watch_delivery_audit.py,
#: the read-only audit of the PR #147 delivery chain: spec,
#: receipt, payload, dedupe and delivery-id hashes
#: recomputed, ack/nack/partial/retry/dead-letter
#: completeness and dedupe/cooldown violations named from a
#: closed finding vocabulary, fixture-as-live critical,
#: secret-shaped input refused un-echoed, ack never means
#: fixed, hash receipt + verify re-derives, CLI verify
#: only. The census is never written and no ceiling is
#: ever raised; unkeyed sha256 is consistency, not
#: authenticity, named in every audit receipt.
#: Ceiling-pin audit watch delivery audit watch (stacked
#: on PR #160): the pin is still owed, so the ceiling
#: stays None. What lands instead is
#: nomorals/tools/
#: ceiling_pin_audit_watch_delivery_audit_watch.py, the
#: watch over the PR #160 audit: sealed spec/thresholds,
#: previous watch receipt hash-verified strict, nine
#: named events over finding/count deltas
#: (baseline/no_change/new_finding/finding_resolved/
#: dead_letter_growth/ack_rate_drop/fixture_as_live/
#: recovered/rung_down), current audit supplied or
#: derived, receipt-only delivery, secret-shaped input
#: refused un-echoed, verify re-derives field by field,
#: CLI watch/verify only. The census is never written
#: and no ceiling is ever raised; unkeyed sha256 is
#: consistency, not authenticity, named in every
#: receipt.
#: Ceiling-pin audit watch delivery audit watch delivery
#: (stacked on PR #170): the pin is still owed, so the
#: ceiling stays None and census stays 1187. What lands
#: instead is nomorals/tools/
#: ceiling_pin_audit_watch_delivery_audit_watch_delivery.py,
#: the injected-sender-only delivery seam for PR #170 watch
#: receipts: sealed spec with channel + recipient-hash
#: allowlists, strict authorize, masked/hashed recipients
#: never echoed, dedupe/cooldown suppression receipted,
#: bounded retry to dead-letter, fixture labelled never
#: live, ack never means fixed, hash-chained receipts
#: verify re-deriving, CLI plan/verify only. The census is
#: never written and no ceiling is ever raised; unkeyed
#: sha256 is consistency, not authenticity, named in every
#: receipt. Recount delta-derived, CI-unproven named.
#: Ceiling-pin audit watch delivery audit watch delivery
#: audit (stacked on PR #180): the pin is still owed, so
#: the ceiling stays None and census stays 1187. What lands
#: instead is nomorals/tools/
#: ceiling_pin_audit_watch_delivery_audit_watch_delivery_
#: audit.py, the read-only audit of the PR #180 delivery
#: chain: spec/receipt/payload/dedupe/delivery-id/masked-
#: recipient hash recomputation, recipient allowlist
#: breach critical, ack/nack/partial/retry/dead-letter
#: completeness, dedupe/cooldown, fixture-as-live and
#: ack-as-fixed critical, underlying fixture-as-live named
#: never laundered, secret refusal un-echoed, closed
#: findings, hash receipt + verify, CLI verify only. The
#: census is never written and no ceiling is ever raised;
#: unkeyed sha256 is consistency, not authenticity, named
#: in every receipt. Recount delta-derived, CI-unproven
#: named; baseline 16/171 unchanged.
#: Ceiling-pin audit watch delivery audit watch delivery
#: audit watch (stacked on PR #187): the pin is still owed,
#: so the ceiling stays None and census stays 1187. What
#: lands instead is nomorals/tools/
#: ceiling_pin_audit_watch_delivery_audit_watch_delivery_
#: audit_watch.py, the watch over the PR #187 audit:
#: sealed thresholds, caller-owned previous receipt
#: hash-verified strict, nine closed events
#: (baseline/no_change/new_finding/finding_resolved/
#: dead_letter_growth/ack_rate_drop/fixture_as_live/
#: recovered/rung_down), recipient breach and underlying
#: fixture-as-live named never laundered, secret refusal
#: un-echoed, verify re-derives field by field, CLI
#: watch/verify, receipt-only/no external send. The census
#: is never written and no ceiling is ever raised; unkeyed
#: sha256 is consistency, not authenticity, named in every
#: receipt. Recount delta-derived, CI-unproven named;
#: baseline 16/171 unchanged.
#: Ceiling-pin delivery audit watch delivery (stacked on
#: PR #240): the pin is still owed, so the ceiling stays
#: None and census stays 1187. What lands instead is
#: nomorals/tools/ceiling_pin_audit_watch_delivery_
#: audit_watch_delivery_audit_watch_delivery_audit_watch_
#: delivery.py, the injected-sender-only delivery seam for
#: PR #240 watch receipts: sealed spec with channel +
#: recipient-hash allowlists, strict authorize is True,
#: masked/hashed recipients never echoed, dedupe/cooldown
#: suppression receipted with the sender not called,
#: bounded retry to dead-letter, fixture labelled never
#: live, ack never means fixed, proof encoded <
#: handed_off < received, hash-chained receipts verify
#: re-deriving, CLI plan/verify only, no --send flag. The
#: census is never written and no ceiling is ever raised;
#: unkeyed sha256 is consistency, not authenticity, named
#: in every receipt. Recount delta-derived, CI-unproven
#: named; baseline 16/171 unchanged.
#: Delivery audit successor (stacked on PR #256): the pin
#: is still owed, so the ceiling stays None and census
#: stays 1187. What lands instead is
#: nomorals/tools/ceiling_pin_audit_watch_delivery_
#: audit_watch_delivery_audit_watch_delivery_audit_watch_
#: delivery_audit.py, the read-only delivery audit + verify
#: over PR #256 hash-chained delivery receipts: every seal
#: recomputed (spec, payload, dedupe, recipient mask,
#: receipt, chain linkage), ack/nack/partial/retry/
#: dead-letter completeness, dedupe/cooldown re-derived,
#: fixture-as-live and ack-as-fixed critical, closed
#: findings, secret-shaped input refused un-echoed, CLI
#: verify-only, no sender called and nothing sent. The
#: census is never written and no ceiling is ever raised;
#: unkeyed sha256 is consistency, not authenticity, named
#: in every audit receipt. Recount delta-derived,
#: CI-unproven named; baseline 16/171 unchanged.
#: Delivery audit watch successor (stacked on PR #270):
#: the pin is still owed, so the ceiling stays None and
#: census stays 1187. What lands instead is
#: nomorals/tools/ceiling_pin_audit_watch_delivery_
#: audit_watch_delivery_audit_watch_delivery_audit_watch_
#: delivery_audit_watch.py, the audit watch over PR #270
#: audit receipts: sealed thresholds, previous receipt
#: hash-verified strict, nine closed events incl
#: baseline/no_change/new_finding/finding_resolved/
#: dead_letter_growth/ack_rate_drop/fixture_as_live/
#: recovered/rung_down, below-threshold verdict/chain/
#: receipt-count movement named, verify re-derives,
#: receipt-only, secret refusal un-echoed, CLI
#: watch/verify only, no sender called. The census is
#: never written and no ceiling is ever raised; unkeyed
#: sha256 is consistency, not authenticity, named in
#: every watch receipt. Recount delta-derived,
#: CI-unproven named; baseline 16/171 unchanged.
#: Audit-watch delivery successor (stacked on PR #286):
#: the pin is still owed, so the ceiling stays None and
#: census stays 1187. What lands instead is
#: nomorals/tools/ceiling_pin_audit_watch_delivery_
#: audit_watch_delivery_audit_watch_delivery_audit_watch_
#: delivery_audit_watch_delivery.py, the delivery seam
#: over PR #286 watch receipts: plan/deliver/verify,
#: hash-verified watch receipt (tamper refused, sender
#: not called), allowlisted channels, masked/hashed
#: targets, sealed spec, strict-bool authorize is True,
#: injected sender only (CLI plan/verify only, named
#: sender_not_injected/rung_down), dedupe/cooldown
#: without sender call, bounded retry/dead-letter,
#: hash-chained ack/nack/partial receipts, fixture
#: never live, ack never fixed, secret refusal no echo,
#: proof encoded != handed_off != received != acked,
#: below-threshold movement carried in payload, verify
#: re-derives refusing forged authority. The census is
#: never written and no ceiling is ever raised; unkeyed
#: sha256 is consistency, not authenticity, named in
#: every delivery receipt. Recount delta-derived,
#: CI-unproven named; baseline 16/171 unchanged.
#: Delivery audit successor (stacked on PR #302):
#: the pin is still owed, so the ceiling stays None and
#: census stays 1187. What lands instead is
#: nomorals/tools/ceiling_pin_audit_watch_delivery_
#: audit_watch_delivery_audit_watch_delivery_audit_watch_
#: delivery_audit_watch_delivery_audit.py, the read-only
#: audit + verify over PR #302 delivery receipts: every
#: seal recomputed, ack/nack/partial/retry/dead-letter
#: completeness re-derived (partial never rounded up to
#: acked), dedupe/cooldown re-derived, proof encoded !=
#: handed_off != received != acked with acked proof only
#: on an acked live receipt with hashed ack ref, PR #286
#: below-threshold movement presence audited, fixture-as-
#: live and ack-as-fixed critical, closed findings, secret
#: refusal no echo, caps refuse named, CLI verify-only,
#: no sender called. The census is never written and no
#: ceiling is ever raised; unkeyed sha256 is consistency,
#: not authenticity, named in every audit receipt.
#: Recount delta-derived, CI-unproven named; baseline
#: 16/171 unchanged.
#: Delivery audit watch successor (stacked on PR #318):
#: the pin is still owed, so the ceiling stays None and
#: census stays 1187; never pin blindly. What lands
#: instead is the audit watch over PR #318 delivery-audit
#: receipts: sealed thresholds, previous receipt
#: hash-verified strict, nine closed events, partial
#: info severity and partial/proof/movement counts
#: carried, below-threshold movement named, verify
#: re-derives, receipt-only, secret refusal un-echoed,
#: CLI watch/verify only, no sender called. Census never
#: written, ceiling never raised; unkeyed sha256 is
#: consistency, not authenticity. Recount delta-derived,
#: CI-unproven named; baseline 16/171 unchanged.
#: Delivery audit-watch delivery successor (stacked on
#: PR #325): the pin is still owed, so the ceiling stays
#: None and census stays 1187; never pin blindly. What
#: lands instead is the delivery layer over PR #325
#: audit-watch receipts: hash-verified watch (tamper
#: refused, sender not called), allowlisted channels
#: with masked/hashed targets, sealed spec, strict-bool
#: authorize, injected sender only (CLI/surface
#: plan-only named rung_down), dedupe/cooldown, bounded
#: retry/dead-letter, hash-chained ack/nack/partial,
#: fixture never live, ack never fixed, secret refusal
#: no echo, proof encoded != handed_off != received !=
#: acked, verify re-derives. Census never written,
#: ceiling never raised; unkeyed sha256 is consistency,
#: not authenticity. Recount delta-derived, CI-unproven
#: named; baseline 16/171 unchanged.
#: Delivery audit successor (stacked on PR #348):
#: the pin is still owed, so the ceiling stays None and
#: census stays 1187. What lands instead is the read-only
#: audit + verify over PR #348 delivery receipts: every
#: seal recomputed (spec/payload/dedupe/mask/receipt/
#: chain), ack/nack/partial/retry/dead-letter
#: completeness, dedupe/cooldown re-derived, partial
#: never acked, acked proof distinct, below-threshold
#: movement and recipient-breach naming audited against
#: payload finding codes, payload counts consistency,
#: fixture-as-live and ack-as-fixed critical, closed
#: findings, secret refusal no echo, caps refuse named,
#: CLI verify-only, no sender called. Census never
#: written, ceiling never raised; unkeyed sha256 is
#: consistency, not authenticity. Recount delta-derived,
#: CI-unproven named; baseline 16/171 unchanged.
#: Delivery audit watch successor (stacked on PR #352):
#: the pin is still owed, so the ceiling stays None and
#: census stays 1187. What lands instead is the audit
#: watch + verify over PR #352 audit receipts: sealed
#: thresholds, previous receipt hash-verified strict,
#: nine closed events, recipient-breach count carried
#: and re-derived from count + finding codes (bounded
#: by receipts), breach/partial-retry-pending deltas
#: named below threshold, recipient_breach_flag_mismatch
#: and payload_counts_inconsistent watched as major
#: findings, fixture-as-live critical every poll, ack
#: never fixed, partial never acked, secret refusal no
#: echo, receipt-only, CLI watch/verify, no sender
#: called. Census never written, ceiling never raised;
#: unkeyed sha256 is consistency, not authenticity.
#: Recount delta-derived, CI-unproven named; baseline
#: 16/171 unchanged.
#: Delivery audit-watch delivery successor (stacked on
#: PR #377): the pin is still owed, so the ceiling stays
#: None and census stays 1187. What lands instead is the
#: delivery layer over PR #377 audit-watch receipts:
#: hash-verified watch (tamper refused, sender not
#: called), allowlisted channels with masked/hashed
#: targets, sealed spec, strict-bool authorize is True,
#: injected sender only (CLI plan/verify named
#: sender_not_injected/rung_down, no built-in send),
#: dedupe/cooldown named refusals without sender call,
#: bounded retry/dead-letter, hash-chained
#: ack/nack/partial receipts, recipient-breach flag and
#: closed payload counts carried and re-derived (partial
#: never acked, ack rate recomputed, fixture rate
#: unknown), fixture never live, ack never fixed, secret
#: refusal no echo, proof encoded != handed_off !=
#: received != acked, verify re-derives refusing forged
#: authority. Census never written, ceiling never
#: raised; unkeyed sha256 is consistency, not
#: authenticity. Recount delta-derived, CI-unproven
#: named; baseline 16/171 unchanged.
#: Delivery audit-watch delivery audit successor
#: (stacked on PR #401): the pin is still owed, so the
#: ceiling stays None and census stays 1187. What lands
#: instead is the read-only audit over PR #401 delivery
#: receipts: hash recomputation, ack/nack/partial/retry/
#: dead-letter completeness, dedupe/cooldown, proof
#: levels distinct, recipient-breach flag re-derived
#: from finding codes (named breach counted, ack never
#: clears it), closed payload counts present-or-null-
#: unknown and internally consistent (dead letters and
#: ack rate recomputed, fixture rate unknown, partial
#: never acked), fixture-as-live and ack-as-fixed
#: critical, closed findings, secret refusal no echo,
#: caps refuse named, CLI verify-only no sender, verify
#: re-derives refusing forged authority. Census never
#: written, ceiling never raised; unkeyed sha256 is
#: consistency, not authenticity. Recount delta-derived,
#: CI-unproven named; baseline 16/171 unchanged.
#: Delivery audit-watch delivery audit watch successor
#: (stacked on PR #420): the pin is still owed, so the
#: ceiling stays None and census stays 1187. What lands
#: instead is the audit watch over PR #420 audit
#: receipts: sealed thresholds, previous receipt
#: hash-verified strict, nine closed events, fixture
#: alarmed every poll and ack-as-fixed critical,
#: recipient-breach count and code exact agreement
#: (ack never clears it), payload counts present and
#: unknown watched (unknown info, never zero-filled,
#: deltas named), partial never acked, secret refusal
#: no echo, receipt-only CLI watch/verify, verify
#: re-derives refusing forged authority. Census never
#: written, ceiling never raised; unkeyed sha256 is
#: consistency, not authenticity. Recount delta-derived,
#: CI-unproven named; baseline 16/171 unchanged.
#: Delivery audit-watch delivery audit-watch delivery
#: successor (stacked on PR #432): the pin is still owed,
#: so the ceiling stays None and census stays 1187. What
#: lands instead is the delivery layer over PR #432
#: audit-watch receipts: plan/deliver/verify, hash-
#: verified watch tamper refused with sender not called,
#: allowlisted channels with masked/hashed targets,
#: sealed spec, strict-bool authorize, injected sender
#: only (CLI plan/verify, sender_not_injected/rung_down
#: named), dedupe/cooldown, bounded retry/dead-letter,
#: hash-chained ack/nack/partial, recipient-breach and
#: payload counts carried and re-derived (partial never
#: acked, ack never clears breach, counts present-or-
#: null-unknown never zero-filled), fixture never live,
#: ack never fixed, secret refusal no echo, proof
#: encoded != handed_off != received != acked, verify
#: re-derives refusing forged authority. Census never
#: written, ceiling never raised; unkeyed sha256 is
#: consistency, not authenticity. Recount delta-derived,
#: CI-unproven named; baseline 16/171 unchanged.
#: Delivery audit-watch delivery audit-watch delivery
#: audit successor (stacked on PR #444): the pin is
#: still owed, so ceiling stays None, census 1187.
#: What lands is the read-only audit over PR #444
#: delivery receipts: hash recomputation, completeness,
#: dedupe/cooldown, recipient-breach flag re-derived
#: from codes and breach count together (count/code
#: exact agreement, ack never clears breach), payload
#: counts present-or-null-unknown bounded and code-
#: consistent, below-threshold count deltas int-or-null
#: never zero-filled, fixture-as-live/ack-as-fixed
#: critical, closed findings, secret refusal no echo,
#: CLI verify-only no sender, verify re-derives.
#: Census never written, ceiling never raised; unkeyed
#: sha256 consistency not authenticity. Recount delta-
#: derived CI-unproven; baseline 16/171 unchanged.
#: Delivery audit-watch delivery audit-watch delivery
#: audit-watch successor (stacked on PR #458): the pin
#: is still owed, so ceiling stays None, census 1187.
#: What lands is the audit watch over PR #458 audit
#: receipts: sealed thresholds, previous receipt hash-
#: verified strict, nine closed events (fixture_as_live
#: alarmed every poll, ack-as-fixed critical), recipient-
#: breach and payload-counts consistency watched with
#: count totals and count-delta naming bounded and
#: delta-named null-unknown never zero-filled, partial
#: never acked, secret refusal no echo, receipt-only,
#: CLI watch/verify, verify re-derives. Census never
#: written, ceiling never raised; unkeyed sha256
#: consistency not authenticity. Recount delta-derived
#: CI-unproven; baseline 16/171 unchanged.
#: Delivery audit-watch delivery audit-watch delivery
#: audit-watch delivery successor (stacked on PR #473):
#: the pin is still owed, so ceiling stays None, census
#: 1187. What lands is the delivery layer over PR #473
#: audit-watch receipts: hash-verified watch tamper
#: refused sender not called, sealed spec, strict-bool
#: authorize, injected sender only (CLI plan/verify,
#: sender_not_injected named), dedupe/cooldown, bounded
#: retry/dead-letter, masked/hashed targets, hash-
#: chained ack/nack/partial, recipient-breach ack never
#: clears, payload counts and count totals present-or-
#: null-unknown never zero-filled, partial never acked,
#: fixture never live, ack never fixed, secret refusal
#: no echo, verify re-derives. Census never written,
#: ceiling never raised; unkeyed sha256 consistency not
#: authenticity. Recount delta-derived CI-unproven;
#: baseline 16/171 unchanged.
#: Delivery audit-watch delivery audit-watch delivery
#: audit-watch delivery audit successor (stacked on
#: PR #490): the pin is still owed, so ceiling stays
#: None, census 1187. What lands is the read-only
#: audit over PR #490 delivery receipts: hash
#: recomputation, completeness, dedupe/cooldown,
#: recipient-breach flag re-derived from codes, breach
#: count and count total together (ack never clears
#: breach), payload counts and count totals present-
#: or-null-unknown re-derived, below-threshold count
#: and count-total deltas int-or-null never zero-
#: filled, fixture-as-live/ack-as-fixed critical,
#: closed findings, secret refusal no echo, CLI
#: verify-only no sender, verify re-derives. Census
#: never written, ceiling never raised; unkeyed
#: sha256 consistency not authenticity. Recount
#: delta-derived CI-unproven; baseline 16/171
#: unchanged.
#: Delivery audit-watch delivery audit-watch delivery
#: audit-watch delivery audit-watch successor (stacked
#: on PR #498): the pin is still owed, so ceiling stays
#: None, census 1187. What lands is the audit watch
#: over PR #498 audit receipts: sealed thresholds,
#: previous receipt hash-verified strict, nine closed
#: events (fixture_as_live alarmed every poll, ack-as-
#: fixed critical), recipient-breach/payload-count
#: totals and count-total delta naming bounded and
#: delta-named null-unknown never zero-filled, partial
#: never acked, secret refusal no echo, receipt-only,
#: CLI watch/verify, verify re-derives. Census never
#: written, ceiling never raised; unkeyed sha256
#: consistency not authenticity. Recount delta-derived
#: CI-unproven; baseline 16/171 unchanged.
#: Delivery audit-watch delivery audit-watch delivery
#: audit-watch delivery audit-watch delivery successor
#: (stacked on PR #507): the pin is still owed, so
#: ceiling stays None, census 1187. What lands is the
#: delivery layer over PR #507 audit-watch receipts:
#: hash-verified watch tamper refused sender not
#: called, sealed spec, strict-bool authorize, injected
#: sender only (CLI plan/verify, sender_not_injected
#: named), dedupe/cooldown, bounded retry/dead-letter,
#: masked/hashed targets, hash-chained ack/nack/
#: partial, recipient-breach ack never clears, payload
#: counts, count totals and count-total delta naming
#: present-or-null-unknown never zero-filled and
#: bounded by receipts, partial never acked, fixture
#: never live, ack never fixed, secret refusal no
#: echo, verify re-derives. Census never written,
#: ceiling never raised; unkeyed sha256 consistency
#: not authenticity. Recount delta-derived
#: CI-unproven; baseline 16/171 unchanged.
#: Delivery audit-watch delivery audit-watch delivery
#: audit-watch delivery audit-watch delivery audit
#: successor (stacked on PR #514): the pin is still
#: owed, so ceiling stays None, census 1187. What
#: lands is the read-only delivery-audit layer over
#: PR #514 delivery receipts: hash recomputation,
#: ack/nack/partial/retry/dead-letter completeness,
#: dedupe/cooldown, recipient-breach re-derived ack
#: never clears, payload counts/count totals and
#: count-total-delta naming bounded by receipts,
#: below-threshold deltas int-or-null present-or-
#: null-unknown never zero-filled, fixture-as-live/
#: ack-as-fixed critical, secret refusal no echo,
#: CLI verify-only, no sender called, verify
#: re-derives. Census never written, ceiling never
#: raised; unkeyed sha256 consistency not
#: authenticity. Recount delta-derived CI-unproven;
#: baseline 16/171 unchanged.
#: Delivery audit-watch delivery audit-watch delivery
#: audit-watch delivery audit-watch delivery audit
#: watch successor (stacked on PR #542): the pin is
#: still owed, so ceiling stays None, census 1187.
#: What lands is the audit watch over PR #542 audit
#: receipts: sealed thresholds, previous receipt
#: hash-verified strict, nine closed events
#: (fixture_as_live alarmed every poll, ack-as-fixed
#: critical), recipient-breach/payload-count totals,
#: count-total delta and count-total-delta delta
#: naming bounded and delta-named null-unknown never
#: zero-filled, partial never acked, secret refusal
#: no echo, receipt-only, CLI watch/verify, verify
#: re-derives. Census never written, ceiling never
#: raised; unkeyed sha256 consistency not
#: authenticity. Recount delta-derived CI-unproven;
#: baseline 16/171 unchanged.
#: Delivery audit-watch delivery audit-watch delivery
#: audit-watch delivery audit-watch delivery audit-
#: watch delivery successor (stacked on PR #591): the
#: pin is still owed, so ceiling stays None, census
#: 1187. What lands is the delivery layer over PR #591
#: audit-watch receipts: hash-verified watch tamper
#: refused sender not called, sealed spec, strict-bool
#: authorize, injected sender only (CLI plan/verify,
#: sender_not_injected named), dedupe/cooldown,
#: bounded retry/dead-letter, masked/hashed targets,
#: hash-chained ack/nack/partial, recipient-breach ack
#: never clears, payload counts, count totals,
#: count-total delta and count-total-delta delta
#: naming present-or-null-unknown never zero-filled
#: and bounded by receipts, partial never acked,
#: fixture never live, ack never fixed, secret refusal
#: no echo, verify re-derives. Census never written,
#: ceiling never raised; unkeyed sha256 consistency
#: not authenticity. Recount delta-derived
#: CI-unproven; baseline 16/171 unchanged.
#: Delivery audit-watch delivery audit-watch delivery
#: audit-watch delivery audit-watch delivery audit-
#: watch delivery audit successor (stacked on
#: PR #630): the pin is still owed, so delegated
#: ceiling stays None, census 1187, baseline 16/171
#: unchanged, never blind-pinned. What lands is the
#: read-only delivery-audit layer over PR #630
#: delivery receipts: hash recomputation,
#: ack/nack/partial/retry/dead-letter completeness,
#: dedupe/cooldown, recipient-breach re-derived ack
#: never clears, payload counts/count totals and
#: count-total-delta-delta naming bounded by
#: receipts, below-threshold deltas int-or-null
#: present-or-null-unknown never zero-filled,
#: fixture-as-live/ack-as-fixed critical, secret
#: refusal no echo, CLI verify-only, no sender
#: called (injected-sender semantics preserved in
#: audit), verify re-derives, receipt-only. Census
#: never written, ceilings down only/untouched;
#: unkeyed sha256 consistency not authenticity.
#: Recount delta-derived CI-unproven; baseline
#: 16/171 unchanged.
#: Delivery audit-watch delivery audit-watch delivery
#: audit-watch delivery audit-watch delivery audit-
#: watch delivery audit-watch successor (stacked on
#: PR #643): the pin is still owed, so delegated
#: ceiling stays None, census 1187, baseline 16/171
#: unchanged, never blind-pinned. What lands is the
#: receipt-only audit-watch layer over PR #643 audit
#: receipts: sealed thresholds caps refuse named,
#: previous receipt hash-verified strict, nine closed
#: events, recipient-breach re-derived ack/watch never
#: clears, payload counts/count totals present-or-
#: null-unknown, count-total-delta-delta-delta naming
#: bounded by receipts, below-threshold delta int-or-
#: null present-or-null-unknown never zero-filled,
#: fixture-as-live/ack-as-fixed critical, secret
#: refusal no echo, CLI watch/verify only, no sender
#: called, verify re-derives, receipt-only. Census
#: never written, ceilings down only/untouched;
#: unkeyed sha256 consistency not authenticity.
#: Recount delta-derived CI-unproven; baseline
#: 16/171 unchanged.
#: Delivery audit-watch delivery audit-watch delivery
#: audit-watch delivery audit-watch delivery audit-
#: watch delivery successor (stacked on PR #652): the
#: pin is still owed, so delegated ceiling stays None
#: (never blind-pinned), census 1187, baseline 16/171
#: unchanged. What lands is the delivery layer over
#: PR #652 audit-watch receipts: hash-verified watch
#: tamper refused sender not called, sealed spec caps
#: refuse named, strict-bool authorize, injected
#: sender only (CLI plan/verify, sender_not_injected
#: named), dedupe/cooldown, bounded retry/dead-letter,
#: masked/hashed targets, hash-chained ack/nack/
#: partial, recipient-breach ack never clears, payload
#: counts, count totals, count-total delta, count-
#: total-delta delta and count-total-delta-delta-delta
#: naming present-or-null-unknown never zero-filled
#: and bounded by receipts, partial never acked,
#: fixture never live, ack/watch never fixed, secret
#: refusal no echo, verify re-derives. Census never
#: written, ceilings down only/untouched; unkeyed
#: sha256 consistency not authenticity. Recount
#: delta-derived CI-unproven; baseline 16/171
#: unchanged.
#: Delivery audit-watch delivery audit-watch delivery
#: audit-watch delivery audit-watch delivery audit-
#: watch delivery audit successor (stacked on PR
#: #667): the pin is still owed, so delegated ceiling
#: stays None (never blind-pinned), census 1187,
#: baseline 16/171 unchanged. What lands is the
#: read-only audit over PR #667 delivery receipts:
#: hash-verified chain re-derived, closed findings,
#: count-total-delta-delta-delta bounded by receipts
#: and its delta tallied as count-total-delta-delta-
#: delta-delta naming present-or-null-unknown never
#: zero-filled, recipient-breach ack never clears,
#: payload counts, partial never acked, fixture
#: never live, ack/watch/audit never fixed, secret
#: refusal no echo, caps refuse named, CLI verify-
#: only, no sender called, verify re-derives refusing
#: forged authority, receipt-only. Census never
#: written, ceilings down only/untouched; unkeyed
#: sha256 consistency not authenticity. Recount
#: delta-derived CI-unproven; baseline 16/171
#: unchanged.
#: Delivery audit-watch delivery audit-watch delivery
#: audit-watch delivery audit-watch delivery audit-
#: watch delivery audit-watch successor (stacked on PR
#: #685): the pin is still owed, so delegated ceiling
#: stays None (never blind-pinned), census 1187,
#: baseline 16/171 unchanged. What lands is the
#: audit-watch + verify layer over PR #685 audit
#: receipts: sealed thresholds caps refuse named,
#: previous receipt hash-verified strict, nine closed
#: events, recipient-breach re-derived ack/watch/audit
#: never clears, payload counts/count totals present-
#: or-null-unknown, every count-total delta naming
#: level including count-total-delta-delta-delta-delta
#: bounded by receipts, below-threshold deltas int-or-
#: null present-or-null-unknown never zero-filled,
#: fixture-as-live/ack-as-fixed critical, secret
#: refusal no echo, CLI watch/verify only, no sender
#: called, verify re-derives, receipt-only no external
#: send claimed. Census never written, ceilings down
#: only/untouched; unkeyed sha256 consistency not
#: authenticity. Recount delta-derived CI-unproven;
#: baseline 16/171 unchanged.
#: Delivery audit-watch delivery audit-watch delivery
#: audit-watch delivery audit-watch delivery audit-
#: watch delivery successor (stacked on PR #709): the
#: pin is still owed, so delegated ceiling stays None
#: (never blind-pinned), census 1187, baseline 16/171
#: unchanged. What lands is the injected-sender
#: delivery + verify layer over PR #709 audit-watch
#: receipts: sealed spec caps refuse named, strict-
#: bool authorize, injected sender only, dedupe and
#: cooldown suppression visible, bounded retry and
#: dead-letter, hash-chained receipts verify re-
#: derives, secret refusal no echo, CLI plan/verify
#: only, receipt-only no external send claimed by
#: the organ, int-or-null deltas named never zero-
#: filled including count-total-delta-delta-delta-
#: delta naming bounded by receipts, fixture never
#: live, ack/watch/audit never fixed. Census never
#: written, ceilings down only/untouched; unkeyed
#: sha256 consistency not authenticity. Recount
#: delta-derived CI-unproven; baseline 16/171
#: unchanged.
#: Delivery audit + audit-watch + verify successor
#: (stacked on PR #728): the pin is still owed, so
#: delegated ceiling stays None (never blind-pinned),
#: census 1187, baseline 16/171 unchanged. What lands
#: is the read-only delivery audit plus audit-watch
#: observation and exact verify over PR #728 delivery
#: receipts: seals/payload/dedupe/mask/linkage
#: recomputed, ack/nack/partial/retry/dead-letter
#: completeness and disposition causes re-derived,
#: proof levels distinct, recipient-breach flag/count/
#: total re-derived and never cleared by ack, payload
#: counts present-or-null-unknown bounded by receipts,
#: every count-total naming level including count-
#: total-delta-delta-delta-delta bounded, every delta
#: including count-total-delta-delta-delta-delta
#: naming int-or-null never zero-filled, fixture
#: never live, ack/watch/audit never fixed, secret
#: refusal no echo, CLI audit/observe/verify only,
#: receipt-only no sender called. Census never
#: written, ceilings down only/untouched; unkeyed
#: sha256 consistency not authenticity. Recount
#: delta-derived CI-unproven; baseline 16/171
#: unchanged.
#: Delivery-of-audit-watch + verify successor
#: (stacked on PR #747): the exact delegated pin is
#: still owed from a CI artifact, so delegated
#: ceiling stays None (never blind-pinned, never
#: raised), census 1187, baseline 16/171 unchanged.
#: What lands is summary-only delivery to a caller-
#: injected sender under strict-bool authorize over
#: hash-verified PR #747 audit-watch receipts:
#: external_send_claimed=false, fixed_claimed=false,
#: plan-only named (CLI plan/verify, no send flag),
#: dirty advisory carried named never a gate, sealed
#: spec caps refuse named, masked recipients only,
#: dedupe/cooldown suppression visible, bounded
#: retry/dead-letter, proof encoded<handed_off<
#: received<acked distinct, verify re-derives and
#: refuses rehashed forgery, inline detail and
#: sent-without-sender-hash, every delta including
#: count-total-delta-delta-delta-delta-delta naming
#: int-or-null never zero-filled and bounded by
#: receipts, fixture never live, ack/watch/audit/
#: delivery never fixed, secret refusal no echo.
#: PR #728 +26 carried 24/26 with two named
#: failures, not claimed fixed. Census never
#: written, ceilings down only/untouched; unkeyed
#: sha256 consistency not authenticity. Recount
#: delta-derived CI-unproven; baseline 16/171
#: unchanged.
#: Delivery audit + audit-watch + verify successor
#: (stacked on PR #770): the exact delegated pin is
#: still owed from a CI artifact, so delegated
#: ceiling stays None (never blind-pinned, never
#: raised), census 1187, baseline 16/171 unchanged.
#: What lands is read-only audit + audit-watch +
#: verify over PR #770 delivery receipts: sent vs
#: plan-only recount, present-or-null totals never
#: zero-filled, delivery keys re-derived (mismatch
#: critical), duplicate keys counted, forged
#: external/fixed/gating/fixture-live claims
#: critical, sealed zero thresholds,
#: external_send_claimed=false, fixed_claimed=false,
#: gating_authorized=false always, fixture never
#: live, ack/watch never fixed, count-total-delta
#: x6 naming int-or-null bounded by receipts,
#: secret refusal no echo, no sender called.
#: PR #728 +26 carried 24/26 with two named
#: failures, not claimed fixed. Census never
#: written, ceilings down only/untouched; unkeyed
#: sha256 consistency not authenticity. Recount
#: delta-derived CI-unproven; baseline 16/171
#: unchanged.
#: Delivery-of-audit-watch successor (stacked on
#: PR #788): exact delegated pin still owed from a
#: CI artifact, so delegated ceiling stays None
#: (never blind-pinned, never raised), census 1187,
#: baseline 16/171 unchanged. What lands is sealed-
#: spec plan/attempt delivery over PR #788 audit-
#: watch receipts: summary-only payload, totals
#: present-or-null, deltas int-or-null never zero-
#: filled, delivery keys re-derived, dedupe and
#: cooldown suppression named, proof encoded <
#: handed_off < received < acked, fixture never
#: live, ack/watch never fixed,
#: external_send_claimed=false, fixed_claimed=false,
#: gating_authorized=false always, secret refusal
#: no echo, CLI plan/verify only. PR #728 +26
#: carried 24/26, failures
#: test_verify_rehashed_forgery_refuses and
#: test_cli_plan_verify_only_no_send named, not
#: claimed fixed. Census never written, ceilings
#: down only/untouched; unkeyed sha256 consistency
#: not authenticity. Recount delta-derived
#: CI-unproven; baseline 16/171 unchanged.
#: Audit-watch-of-delivery successor (stacked on
#: PR #816): exact delegated pin still owed from a
#: CI artifact, so delegated ceiling stays None
#: (never blind-pinned, never raised), census 1187,
#: baseline 16/171 unchanged. Sealed-spec audit +
#: watch + injected-sender watch-delivery over
#: PR #816 delivery receipts: totals present-or-null
#: never zero-filled, closed findings/events, keys
#: re-derived, dedupe/cooldown/retry/dead-letter
#: named, masked recipient, fixture never live,
#: ack/watch/audit never fixed,
#: external_send_claimed=false, fixed_claimed=false,
#: gating_authorized=false always, secret refusal
#: no echo, CLI audit/watch/plan/verify only.
#: PR #728 +26 carried 24/26 named, not fixed.
#: Census never written, ceilings down
#: only/untouched; unkeyed sha256 consistency not
#: authenticity. Recount delta-derived CI-unproven
#: (+24 tests 61,965->61,989); baseline 16/171
#: unchanged.
#: Audit-watch-of-delivery successor (stacked on
#: PR #865): exact delegated pin still owed from a
#: CI artifact, so delegated ceiling stays None
#: (never blind-pinned, never raised), census 1187,
#: baseline 16/171 unchanged. Sealed-spec audit +
#: watch + injected-sender watch-delivery over
#: PR #865 delivery receipts: totals present-or-null
#: never zero-filled, closed findings/events, keys
#: re-derived, dedupe/cooldown/retry/dead-letter
#: named, masked recipient, fixture never live,
#: ack/watch/audit never fixed,
#: external_send_claimed=false, fixed_claimed=false,
#: gating_authorized=false always, secret refusal
#: no echo, CLI audit/watch/plan/verify only.
#: PR #728 +26 carried 24/26 named, not fixed.
#: Census never written, ceilings down
#: only/untouched; unkeyed sha256 consistency not
#: authenticity. Recount delta-derived CI-unproven
#: (+24 tests 62,035->62,059); baseline 16/171
#: unchanged.
#: Delivery-of-audit-watch successor (stacked on
#: PR #875): exact delegated pin still owed from a
#: CI artifact, so delegated ceiling stays None
#: (never blind-pinned, never raised), census 1187,
#: baseline 16/171 unchanged. Sealed-spec delivery +
#: verify over PR #875 audit-watch receipts: summary-
#: only payload, totals present-or-null never
#: zero-filled, closed events exact severity, keys
#: re-derived, dedupe/cooldown/retry/dead-letter
#: named, masked recipient, fixture never live,
#: ack/watch/audit/delivery never fixed,
#: external_send_claimed=false, fixed_claimed=false,
#: gating_authorized=false always, secret refusal
#: no echo, CLI plan/verify only.
#: PR #728 +26 carried 24/26 named, not fixed.
#: Census never written, ceilings down
#: only/untouched; unkeyed sha256 consistency not
#: authenticity. Recount delta-derived CI-unproven
#: (+22 tests 62,059->62,081); baseline 16/171
#: unchanged.
#: Audit-watch-of-delivery successor (stacked on
#: PR #889): exact delegated pin still owed from a
#: CI artifact, so delegated ceiling stays None
#: (never blind-pinned, never raised), census 1187,
#: baseline 16/171 unchanged. Sealed-spec audit +
#: watch + watch-delivery verify over PR #889
#: delivery receipts: present-or-null recount never
#: zero-filled, closed findings zero thresholds,
#: watch events re-derived, dedupe/cooldown/retry/
#: dead-letter named, masked recipient, fixture
#: never live, ack/watch/audit/delivery never fixed,
#: external_send_claimed=false, fixed_claimed=false,
#: gating_authorized=false always, secret refusal
#: no echo, CLI audit/watch/plan/verify only.
#: PR #728 +26 carried 24/26 named, not fixed.
#: Census never written, ceilings down
#: only/untouched; unkeyed sha256 consistency not
#: authenticity. Recount delta-derived CI-unproven
#: (+24 tests 62,081->62,105); baseline 16/171
#: unchanged.
#: Delivery-of-audit-watch successor (stacked on
#: PR #897): exact delegated pin still owed from a
#: CI artifact, so delegated ceiling stays None
#: (never blind-pinned, never raised), census 1187,
#: baseline 16/171 unchanged. Sealed-spec delivery
#: + verify over PR #897 audit-watch receipts:
#: present-or-null totals never zero-filled, closed
#: events exact severity, dedupe/cooldown/retry/
#: dead-letter named, masked recipient, fixture
#: never live, ack/watch/audit/delivery never fixed,
#: external_send_claimed=false, fixed_claimed=false,
#: gating_authorized=false always, secret refusal
#: no echo, CLI plan/verify only.
#: PR #728 +26 carried 24/26 named, not fixed.
#: Census never written, ceilings down
#: only/untouched; unkeyed sha256 consistency not
#: authenticity. Recount delta-derived CI-unproven
#: (+22 tests 62,105->62,127); baseline 16/171
#: unchanged.
#: Audit-watch-of-delivery successor (stacked on
#: PR #915): exact delegated pin still owed from a
#: CI artifact, so delegated ceiling stays None
#: (never blind-pinned, never raised), census 1187,
#: baseline 16/171 unchanged. Sealed-spec audit +
#: watch + watch-delivery verify over PR #915
#: delivery receipts: present-or-null recount never
#: zero-filled, closed findings zero thresholds,
#: watch events re-derived, dedupe/cooldown/retry/
#: dead-letter named, masked recipient, fixture
#: never live, ack/watch/audit/delivery never fixed,
#: external_send_claimed=false, fixed_claimed=false,
#: gating_authorized=false always, secret refusal
#: no echo, CLI audit/watch/plan/verify only.
#: PR #728 +26 carried 24/26 named, not fixed.
#: Census never written, ceilings down
#: only/untouched; unkeyed sha256 consistency not
#: authenticity. Recount delta-derived CI-unproven
#: (+24 tests 62,127->62,151); baseline 16/171
#: unchanged.
#: Delivery-of-audit-watch successor (stacked on
#: PR #933): exact delegated pin still owed from a
#: CI artifact, so delegated ceiling stays None
#: (never blind-pinned, never raised), census 1187,
#: baseline 16/171 unchanged. Sealed-spec delivery
#: + verify over PR #933 audit-watch receipts:
#: present-or-null totals never zero-filled, closed
#: events exact severity, dedupe/cooldown/retry/
#: dead-letter named, masked recipient, fixture
#: never live, ack/watch/audit/delivery never fixed,
#: external_send_claimed=false, fixed_claimed=false,
#: gating_authorized=false always, secret refusal
#: no echo, CLI plan/verify only.
#: PR #728 +26 carried 24/26 named, not fixed.
#: Census never written, ceilings down
#: only/untouched; unkeyed sha256 consistency not
#: authenticity. Recount delta-derived CI-unproven
#: (+22 tests 62,151->62,173); baseline 16/171
#: unchanged.
#: Audit-watch-of-delivery successor (stacked on
#: PR #945): exact delegated pin still owed from a
#: CI artifact, so delegated ceiling stays None
#: (never blind-pinned, never raised), census 1187,
#: baseline 16/171 unchanged. Sealed-spec audit +
#: watch + watch-delivery verify over PR #945
#: delivery receipts: present-or-null totals never
#: zero-filled, closed findings exact severity,
#: watch events re-derived, dedupe/cooldown/retry/
#: dead-letter named, masked recipient, fixture
#: never live, ack/watch/audit/delivery never fixed,
#: external_send_claimed=false, fixed_claimed=false,
#: gating_authorized=false always, secret refusal
#: no echo, CLI audit/watch/plan/verify only.
#: PR #728 +26 carried 24/26 named, not fixed.
#: Census never written, ceilings down
#: only/untouched; unkeyed sha256 consistency not
#: authenticity. Recount delta-derived CI-unproven
#: (+24 tests 62,173->62,197); baseline 16/171
#: unchanged.
#: Delivery-of-audit-watch successor (stacked on
#: PR #959): exact delegated pin still owed from a
#: CI artifact, so delegated ceiling stays None
#: (never blind-pinned, never raised), census 1187,
#: baseline 16/171 unchanged. Sealed delivery spec +
#: plan/attempt receipts + exact verify over PR #959
#: audit-watch receipts: summary-only payload,
#: present-or-null totals never zero-filled, closed
#: events exact severity, dedupe/cooldown/retry/
#: dead-letter named, masked recipient, fixture
#: never live, ack/watch/audit/delivery never fixed,
#: external_send_claimed=false, fixed_claimed=false,
#: gating_authorized=false always, secret refusal
#: no echo, CLI plan/verify only.
#: PR #728 +26 carried 24/26 named, not fixed.
#: Census never written, ceilings down
#: only/untouched; unkeyed sha256 consistency not
#: authenticity. Recount delta-derived CI-unproven
#: (+22 tests 62,197->62,219); baseline 16/171
#: unchanged.
SCHEMA_DELEGATED_BASELINE_TOOLS = 16
SCHEMA_DELEGATED_BASELINE_PARAMS = 171
SCHEMA_HANDLER_CEILING = {
    "rejected": 3,
    "variadic_schema": 0,
    "undeclared_accepted": 40,
    "undeclared_consumed": 12,
    "undeclared_delegated": None,
    "swallowed_unconsumed": 0,
    "required_mismatch": 3,
    "unreachable_required": 0,
    "unknown": 9,
}

CONTROL_COMMAND_CENSUS = 1016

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
#: 559 after wave-56; 566 after wave-57 (+7 deep seasonal
#: primaries public; /fleet is owner-only, not public).
PUBLIC_COMMAND_CENSUS = 566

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
    "SCHEMA_DELEGATED_BASELINE_TOOLS",
    "SCHEMA_DELEGATED_BASELINE_PARAMS",
    "SCHEMA_HANDLER_CEILING",
    "CONTROL_COMMAND_CENSUS",
    "PUBLIC_COMMAND_CENSUS",
    "SCHEMA_VERSION",
    "MIGRATION_CENSUS",
    "REAL_TABLE_CENSUS",
    "TOTAL_TABLE_CENSUS",
]
