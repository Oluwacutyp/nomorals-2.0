"""``nm`` argument parser: the alias map and the (lazy) argparse tree.

Wave 5: per-command builders + shallow index — see the lazy-tree
notes above ``_COMMAND_INDEX``.  ``_parser()`` still builds the full
tree for census surfaces; ``parse_cli_args`` is the fast boot path.
"""

from __future__ import annotations

import argparse
import copy
import sys
import threading
from collections.abc import Sequence
from typing import Any

from ..version import __version__

__all__ = ["CLI_ALIASES", "_parser", "parse_cli_args", "command_index"]

# Canonical top-level command -> short aliases. The single source of truth:
# each add_parser() below consumes CLI_ALIASES[name], and `nm help cli`
# renders this table. Aliases never collide with a canonical command name.
CLI_ALIASES: dict[str, list[str]] = {
    "status": ["st"],
    "sysprofile": ["system_profile", "system-profile"],
    "mcp": [],
    "session": ["sess"],
    "chat": ["ch"],
    "mind": ["m"],
    "doctor": ["dr"],
    "config": ["cfg"],
    "core": [],
    "context": ["ctx"],
    "models": ["mod"],
    "memory": ["mem"],
    "power": ["pw"],
    "proxy": [],
    "sources": [],
    "maps": [],
    "pulse": [],
    "run": ["r"],
    "ask": ["a"],
    "account": ["acct"],
    "backup": ["bak"],
    "missions": ["ms"],
    "mission": ["mi"],
    "queue": ["q"],
    "sent": [],
    "help": ["h"],
    "monitor": ["mon"],
    "watch": ["w"],
    "osint": [],
    "host": [],
    "os": [],
    "computer": [],
    "sec": [],
    "security": [],
    "finance": ["fin"],
    "fx": ["currency"],
    "project": ["proj"],
    "simulate": ["sim"],
    "briefing": ["br"],
    "outcomes": [],
    "notify": [],
    "offline": [],
    "kinect": [],
    "hardware": ["hw"],
    "hubserver": ["hbs"],
    "train": ["tr"],
    "render": [],
    "benchmark": ["bm"],
    "braineval": ["be"],
    "godtier": ["gt"],
    "verify-matrix": ["vm"],
    "deep-eval": ["de"],
    "ladder": [],
    "personal-health": [],
    "personal-finance": [],
    "wiki": [],
    "recruit": [],
    "sandbox": ["sb"],
    "apps": ["ap"],
    "arena": ["ar"],
    "artist": [],
    "arena-research": [],
    "autonomy": ["auto"],
    "cognition": ["cog"],
    "agency": [],
    "download": ["dl"],
    "integrations": [],
    "av": [],
    "errors": [],
    "heal": [],
    "redteam": [],
    "airports": [],
    "compute": [],
    "evidence": [],
    "engage": [],
    "devask": [],
    "explain": [],
    "regex": [],
    "fmt": [],
    "consensus": [],
    "papergraph": [],
    "visuals": [],
    "scholar": [],
    "readpaper": [],
    "soundtrack": [],
    "soundscape": [],
    "flight": [],
    "i18n": [],
    "location": [],
    "travel": [],
    "calendar": [],
    "places": [],
    "breach": [],
    "scam": [],
    "burn": [],
    "bet": ["bt"],
    "apk": [],
    "re": [],
    "desk": [],
    "decisions": [],
    "commitments": [],
    "planning": [],
    "health": [],
    "household": ["hh"],
    "family": ["fam"],
    "iddocs": [],
    "life": [],
    "people": [],
    "prefs": [],
    "profile": [],
    "focus": [],
    "workflow": [],
    "plan": [],
    "museum": [],
    "community": [],
    "fed": [],
    "fedban": [],
    "groups": [],
    "digest": [],
    "markets": [],
    "pattern": [],
    "pump": [],
    "book": ["bk"],
    "books": ["library", "lib"],
    "build": ["bld"],
    "craft": [],
    "webgame": ["wg"],
    "captcha": ["cap"],
    "fonts": ["font"],
    "cards": ["cd"],
    "cipher": ["cip"],
    "cloudcam": ["cc"],
    "facemcap": ["fc"],
    "facemesh": ["fm"],
    "g2p": ["gp"],
    "sentence": [],  # "sent" is already a command — no alias
    "code": ["c"],
    "graph": [],
    "fleet": [],
    "commands": ["cmd"],
    "connectors": ["conn"],
    "cookies": ["ck"],
    "crack": ["cr"],
    "data": ["d"],
    "datasci": ["ds"],
    "decode": ["dec"],
    "exec": ["e"],
    "goal": ["g"],
    "goals": [],
    "idea": ["ideas"],
    "plugin": ["plug"],
    "hub": ["hb"],
    "improve": ["imp"],
    "inbox": ["ib"],
    "media": ["med"],
    "money": ["mn"],
    "music": ["mu"],
    "native": ["nat"],
    "owner": ["own"],
    "reason": ["rea"],
    "research-loop": ["rl"],
    "room": ["rm"],
    "brain": ["brai"],
    "serve": ["srv"],
    "setup": ["su"],
    "skill": ["sk"],
    "structure": ["struct"],
    "studio": ["stu"],
    "swarm": ["sw"],
    "tools": ["t"],
    "ci": [],
    "why": [],
    "update": [],
    "snapshot": [],
    "recover": [],
    "organs": ["organs_bus", "organs-bus"],
    "kg": [],
    "golden": [],
    "director": [],
    "control": [],
    "consent": [],
    "board": [],
    "bench": [],
    "agent": [],
    "trade": ["td"],
    "trendops": ["trend"],
    "trace": [],
    "prompt": [],
    "trial": ["trl"],
    "tui": ["ui"],
    "timeline": ["tl"],
    "vision": ["v"],
    "imggen": ["ig"],
    "shorts": ["sh"],
    "animato": ["an"],
    "video": ["vid"],
    "voice": ["vc"],
    "mocap": [],
    "scene": ["sc"],
    "sceneproject": ["sproj"],
    "show": [],
    "vtuber": ["vt"],
    "smarthome": ["smh"],
    "installed": ["inst"],
    "camwall": ["cw"],
    "env": [],
    "robot": ["rb"],
    "game": [],
    "audio": ["au", "songrecon"],
    "weather": ["wx"],
    "workspace": ["ws"],
    "partner": [],
    "zip": ["z"],
    "deliver": ["dlv"],
    "doc": ["docs", "documents"],
    "wisdom": ["wis"],
    "trigger": ["trig"],
    "browse": ["brw"],
    "repo": ["rp"],
    "mesh": ["msh"],
    "sync": ["sy"],
    "ticket": [],
    "failures": ["fail"],
    "stream": ["strm"],
    "anime": [],
    "characters": ["chars"],
    "shows": [],
    "extensions": ["ext"],
    "publicface": ["pf"],
    "pulses": [],

    "search": ["s"],

    # R14 CLI mirrors of the /schedule and /db chat commands.
    "schedule": ["sched"],
    "db": ["database"],
    "storage": [],
    "analytics": [],

    # Tier 0 wiring: CLI mirrors of the /learn and /legal chat commands.
    "learn": [],
    "legal": [],
    "legacy": [],
    "file": [],
    "matching": [],
    "ledger": [],
    "commerce": [],
    "marketing": [],
    "property": [],
    "immune": [],
    "impossible": [],
    "repair": [],

    # Telegram "/" picker sync from the command registry (R3-49).
    "menu": [],

    # Shell completion scripts generated from the live parser.
    "completion": ["complete"],

    # Wave-14 department commands (delegate to each corporation main).
    "tier0-rollback": [],
    "museum-failures": [],
    "archives": [],
    "verification": [],
    "console": [],
    "careers": [],
    "assets": [],
    "retrieval": [],
    "hijack-guard": [],
}


# ── Wave 5: lazy parser tree ──────────────────────────────────────────
# The argparse tree used to build all ~253 command subparsers (and
# import three command modules: engage -> security, media, health)
# before parsing anything, so even ``nm --version`` paid for the whole
# estate.  Now each top-level command's builder is its own function
# (``_build_cmd_*`` below, bodies unchanged from the monolith):
#
# * ``_parser()`` builds the full tree (census / completion / meta /
#   help-sync surfaces — identical tree, identical help).
# * ``parse_cli_args(argv)`` is the boot path: top-level
#   --help/--version/unknown-command parse against a shallow index
#   parser (name+aliases+help only — byte-identical top-level help
#   and error text, proven in tests), and a known command
#   materialises only its own builder (plus any interleaved sibling
#   builders that add subcommands to it — the component), with
#   shallow placeholders for the rest.  The parsed namespace is
#   identical to the full tree's: argparse only ever sets defaults
#   from the chosen subparser.
# * No command module imports at parser build: engage stages are a
#   literal (sync-tested against commands.engage.STAGES), the artist
#   action parsers and health parser wiring live here where parser
#   wiring belongs (sync-tested against their command modules).
#
# ``_COMMAND_INDEX`` is generated from the full tree and sync-tested
# against it (names, aliases, help, order): drift fails QA, never
# silently shrinks the surface.

#: Engage chain stages (mirror of commands.engage.STAGES; importing
#: that module here dragged the whole security package into CLI boot
#: for six strings).
_ENGAGE_STAGES = ("seed", "recon", "brute", "probe", "evidence",
                  "report")

#: (command, aliases, help) for every top-level command, in tree order.
_COMMAND_INDEX: tuple[tuple[str, tuple[str, ...], str], ...] = (
    ('doctor', ('dr',), 'show environment capabilities and health'),
    ('consent', (), 'record/inspect LLM provider-consent grants (which hosted providers may receive which data kinds)'),
    ('bench', (), 'run the system benchmark (native vs pure-Python kernels) — not `nm benchmark` (the K3 scoreboard)'),
    ('organs', ('organs_bus', 'organs-bus'), 'the dormant-organ catalogue and source-tree inventory (AA-48/49)'),
    ('config', ('cfg',), 'print the effective configuration'),
    ('core', (), 'config truth: what is in effect and why (provenance), env classification, audit'),
    ('context', ('ctx',), 'context assembly inspection: budget profiles, preview, waste, cache, compact'),
    ('setup', ('su',), 'guided model setup wizard'),
    ('brain', ('brai',), 'talk to the Brain facade: ask, judge, status'),
    ('models', ('mod',), 'inspect the model registry and catalog'),
    ('data', ('d',), 'fine-tune data: catalog, base models, persona mix'),
    ('tools', ('t',), 'list available tools and their capabilities'),
    ('ci', (), 'CI contract checks (thin-caller workflows)'),
    ('memory', ('mem',), 'inspect and query memory'),
    ('owner', ('own',), 'owner identity seal (ingrained in code)'),
    ('power', ('pw',), 'power mode'),
    ('pulse', (), 'briefing slots: status=health, config=editable settings, set/add/remove/rename/voice/on/off/policy edits, run/catchup/ensure'),
    ('benchmark', ('bm',), 'K3 scoreboard: benchmark the agent system'),
    ('run', ('r',), 'run a goal through the orchestrator'),
    ('agent', (), 'agent modes: adaptive | autonomous | planning (combinable)'),
    ('ask', ('a',), 'single-turn chat with the active model'),
    ('backup', ('bak',), 'both backup systems, labelled: local snapshots (list/verify/prune/restore) + coordinator encrypted offsite (ship/run/drill)'),
    ('snapshot', (), 'point-in-time snapshots of live state'),
    ('recover', (), 'recover from the last good snapshot'),
    ('update', (), 'transactional self-update with auto-rollback'),
    ('golden', (), 'golden end-to-end mission drills'),
    ('missions', ('ms',), 'list, run, resume, or inspect missions'),
    ('serve', ('srv',), 'start the HTTP API server'),
    ('tui', ('ui',), 'start the interactive terminal UI'),
    ('stream', ('strm',), 'SSE live event stream: serve the timeline over HTTP'),
    ('anime', (), 'anime/manga lookup: title, character, staff, studio, lists, favorites'),
    ('characters', ('chars',), 'character bank: list, cast, talk, direct, scene, podcast, arc, create'),
    ('shows', (), 'podcast/radio shows: list, create, episode, publish, tick'),
    ('extensions', ('ext',), 'Studio extensions: list, install, enable, disable, theme, panels'),
    ('publicface', ('pf',), 'publishing gate: status, list, draft, approve, publish, unpublish, remove, scan'),
    ('pulses', (), 'pulse timezone anchor: status, confirm, drift, fire, adopt'),
    ('queue', ('q',), 'inspect the durable work queue'),
    ('sent', (), 'show chat delivery receipts from the durable outbox'),
    ('commands', ('cmd',), 'list available commands'),
    ('status', ('st',), 'system health snapshot — real numbers, fast, honest gaps'),
    ('sysprofile', ('system_profile', 'system-profile'), 'live system profile — what Devon sees on this machine'),
    ('session', ('sess',), 'OS sessions: one session per chat, across all surfaces'),
    ('chat', ('ch',), 'Conversation surfaces: capabilities, setup checks, outbox'),
    ('mind', ('m',), 'the core mind: pending clarifications, recent jobs, router calls'),
    ('zip', ('z',), 'create and manage zip archives'),
    ('file', (), 'the file class: info, shelve, pack, unpack, send, ingest, exhibit'),
    ('deliver', ('dlv',), 'create-and-deliver flows: generate -> zip -> send'),
    ('autonomy', ('auto',), 'Manage autonomous agent operations'),
    ('cognition', ('cog',), "Inspect Devon's cognition: failures, calibration, thresholds, trajectories, thinking, lessons, proposals"),
    ('why', (), "explain an autonomous firing (autonomy why-store); 'run' runs due unified work once"),
    ('agency', (), 'agency systems: status/initiatives/views/readiness/run-shift (separate core/expansion allowances)'),
    ('goal', ('g',), 'Create and manage goals'),
    ('idea', ('ideas',), 'Capture and manage ideas'),
    ('goals', (), 'Goal classes: board, briefing, review, create/re-file goals by domain class'),
    ('mission', ('mi',), 'Mission control and planning'),
    ('skill', ('sk',), 'Executable skill packages: list/install/enable/disable/run/benchmark/compile/compiled (library/create/show/delete/prune/restore/stats = knowledge-skill library)'),
    ('control', (), 'Control plane: discover agents, route goals, govern MCP, OpenAPI-to-MCP, skills, receipts'),
    ('mcp', (), "MCP both ways: external servers (client) and Devon's own server"),
    ('project', ('proj',), 'Manage projects'),
    ('kg', (), 'Knowledge graph operations'),
    ('simulate', ('sim',), 'Sandbox simulator: dry-run, run, compare, risk-classify commands'),
    ('research-loop', ('rl',), 'always-on research loop: status, tick, topics'),
    ('arena-research', (), 'arena researcher: Devon surveying herself — status, tick, survey, proposals'),
    ('code', ('c',), 'Coding agent: run a task, review diffs, run tests'),
    ('graph', (), 'Queryable code graph: build, who-calls, calls, where, owner, search'),
    ('fleet', (), 'Parallel coding-agent fleet: create, dispatch, board, review, approve'),
    ('trace', (), 'Journal trace/replay view: list, show, replay one conversation'),
    ('prompt', (), "Prompt compiler: compile a task's prompt from its graded journal"),
    ('media', ('med',), 'Edit images and video from plain language'),
    ('artist', (), 'Artist IDE: build the scene before generating (ArtCraft port)'),
    ('trendops', ('trend',), 'Trend-driven video editing: cut footage to a trend format'),
    ('studio', ('stu',), 'Pro edit sessions: filters, grading, layers, AI edits, templates'),
    ('account', ('acct',), 'account creation flows (solver-first CAPTCHA handling)'),
    ('captcha', ('cap',), 'captcha detection and solving for browser automation'),
    ('fonts', ('font',), 'her stocked font library: stock / verify / browse'),
    ('bet', ('bt',), 'sports bet analyst: ensemble ML, value + Kelly staking (analysis only)'),
    ('apk', (), 'ApkForge: land, dissect, edit, build + sign and diff APKs (A1 + A2 workbench)'),
    ('braineval', ('be',), "Brain eval pack: grade a model rung (capability / freedom / tool fluency) through Devon's router"),
    ('sandbox', ('sb',), 'Sandbox live proof: hostile probes against the real sandbox backend'),
    ('godtier', ('gt',), 'God-tier scorecard studio: completeness census of every module/class + ranked work queue (proxies, not proof)'),
    ('verify-matrix', ('vm',), 'Verification studio: verified/unverified capability matrix across providers, backends, bridges, tools'),
    ('deep-eval', ('de',), 'Deep eval studio: reasoning/tool-use/long-horizon/self-correction/freedom departments with quality bars'),
    ('wiki', (), 'Wiki department: pages, indexed search, integrity, learning'),
    ('recruit', (), 'Recruitment department: vacancies, candidate pipeline, funnel, learning'),
    ('re', (), 'Reverse engineering: evidence-led static inspection of binaries (built-in spine + self-provisioned Ghidra rung)'),
    ('desk', (), 'betting desk: crash pattern lab, verdicts library, timed signal calls (analysis only)'),
    ('health', (), 'health organ: timeline, readiness, patterns, form, caps'),
    ('household', ('hh',), 'shared household: commitments/calendar/assets/audit'),
    ('family', ('fam',), 'private household members/items (CLI parity for /family)'),
    ('iddocs', (), 'identity documents: list, add, expiring, overdue, renew, show, search, update, delete, status, remind, actions (vault refs only)'),
    ('life', (), 'life archive: list, add, show, search, status (append-only)'),
    ('people', (), 'people spine: list, show, add, note, search, closeness, status, reconnect, duplicates, actions'),
    ('prefs', (), 'learned cross-domain taste (same store as chat /prefs)'),
    ('profile', (), 'switchable per-person profile (same service as chat /profile)'),
    ('decisions', (), 'decision journal: list, add, resolve, review, calibration, whatif, rfc'),
    ('commitments', (), 'obligation layer: list, add, kept, broken, cancel, overdue, due, reliability, verify, household, extract, audit'),
    ('markets', (), 'markets desk: BTC/stocks pattern lab, verdicts library, timed signal calls (analysis only)'),
    ('pattern', (), 'pattern study: plain-words market patterns proven against history, watched live (analysis only)'),
    ('pump', (), 'pump.fun intelligence desk: dossiers, de-rug gate, graded signal calls (signals only — never trades)'),
    ('weather', ('wx',), 'live weather + USA situations + timezone utilities (keyless)'),
    ('scene', ('sc',), 'Spawn actors into a Scene3D document'),
    ('voice', ('vc',), 'Live voice loop: talk to Devon through your mic and speakers'),
    ('mocap', (), 'motion-capture state and the VTuber rig'),
    ('cloudcam', ('cc',), 'streamed point clouds: worker thread + ring buffer'),
    ('show', (), 'one live run of mocap + rig + cloudcam, through named states'),
    ('vtuber', ('vt',), 'a scripted character performance on a stage'),
    ('sceneproject', ('sproj',), 'one directory tying scenes, takes, rigs and assets together'),
    ('facemcap', ('fc',), 'ARKit LiveLink CSV facial capture, as face takes'),
    ('facemesh', ('fm',), 'MediaPipe Face Mesh capture, as face takes'),
    ('g2p', ('gp',), 'Pronounce English words in Arpabet'),
    ('sentence', (), 'Sentence tokenization + segmentation for TTS input'),
    ('smarthome', ('smh',), 'Smart home devices — WeMo + Z-Wave: discover, read, control (gated), subscribe'),
    ('installed', ('inst',), 'Installed apps on this machine — list, search, launch, running, focus, kill'),
    ('host', (), 'the host machine itself — processes, host services, clipboard, notify, volume, brightness, display, settings, camera, mic'),
    ('os', (), "Devon's own OS control plane — kernel, services, health, snapshots, resources"),
    ('computer', (), "Devon's own desktop — sessions, perceive, act, run, takeover, stop"),
    ('game', (), 'Play the engine games — list, start, move, state, quit, render, leaderboard, tournament, season, ratings, onboarding'),
    ('camwall', ('cw',), 'IP cameras wall — constantly refreshing cameras: load, start, export, serve'),
    ('env', (), 'Environment variables — get, list, check, status, dotenv'),
    ('robot', ('rb',), 'Robot daemon — drive a robot, map where it is, find it again'),
    ('inbox', ('ib',), 'Drop-in inbox: drop a file, link, or note — Devon acts'),
    ('vision', ('v',), 'See images: describe, read text, locate UI elements'),
    ('imggen', ('ig',), "Devon's own image studio: generate, edit, train, upscale"),
    ('shorts', ('sh',), 'Short-form content empire: make, queue, post vertical videos'),
    ('animato', ('an',), 'Animato Studio: spark -> build -> share a video series'),
    ('download', ('dl',), 'download media from a URL (video/audio/image/gif, any platform — the unified download service)'),
    ('video', ('vid',), 'Devon Studio: neural + motion-graphics video generation'),
    ('board', (), 'Whiteboard: boards of shapes, arrows, text and strokes'),
    ('director', (), 'Devon directs: coverage -> breakdown + design -> shoot -> QA'),
    ('audio', ('au', 'songrecon'), "Devon's own audio toolkit: enhance, effects, analysis, recognition"),
    ('room', ('rm',), 'Project rooms: persistent per-goal workspaces'),
    ('briefing', ('br',), 'Morning briefing: the overnight digest'),
    ('outcomes', (), 'Outcome stewardship: cases for forgotten work'),
    ('notify', (), 'Notification decisions: what the gate decided, and why'),
    ('offline', (), 'offline fallback state: queue, sync job, held replies, degradation matrix'),
    ('kinect', (), 'Azure Kinect probe: SDK, devices, frames'),
    ('hardware', ('hw',), 'the whole box: Kinect, robots, serial ports, host'),
    ('hubserver', ('hbs',), 'device hub server (NOT the MediaHub — nm hub is media)'),
    ('av', (), 'antivirus: engine, last sweep, quarantine, scan on demand'),
    ('errors', (), 'error ledger: summary, incidents, budgets, diagnose, ack/resolve'),
    ('heal', (), 'headless triage of recorded errors (doctor + auto-fix match + learned fix)'),
    ('redteam', (), 'defensive self-attack: sandboxed suite, catalog, crescendo'),
    ('airports', (), 'airport table: rows, countries, last refresh, refresh now'),
    ('compute', (), 'computed answers: arithmetic, units, dates, symbolic math, WolframAlpha'),
    ('soundtrack', (), 'what song plays in a film or TV scene — song, artist, scene, /play'),
    ('evidence', (), 'research answers from real papers — claim, method, result, stance'),
    ('devask', (), 'developer answers with cited sources and executed code'),
    ('explain', (), 'explain a shell command fragment by fragment'),
    ('regex', (), 'regex workbench — test, explain and debug patterns, generate code that is executed to prove it'),
    ('fmt', (), 'beautify, minify, validate and convert text — JSON, YAML, TOML, XML, SQL, CSS, HTML'),
    ('consensus', (), 'what the literature agrees on — quality-weighted stance meter'),
    ('papergraph', (), 'the paper graph around a paper — neighbourhood, clusters, reading order'),
    ('visuals', (), 'visuals organ — scene render, codegraph, bridge, honest status'),
    ('scholar', (), 'the full Semantic Scholar record of a paper — TLDR, influential citations, open-access PDF'),
    ('readpaper', (), 'read a paper and explain it in plain language — findings quoted verbatim, equations and tables unpacked'),
    ('soundscape', (), 'compose and render ambient soundscapes — noise, scenes, mixes'),
    ('flight', (), 'live flight tracking: position, altitude, speed, ETA, track map, watches'),
    ('i18n', (), 'catalog translations, plurals, locale formatting'),
    ('location', (), 'consent-gated location: fences, reminders, pins, live shares'),
    ('travel', (), 'travel organ: price watchers, trips, visa, airports, clients, group trips'),
    ('breach', (), 'breach exposure: email/domain via HIBP, password via Pwned Passwords k-anonymity, watch'),
    ('scam', (), 'general scam assessment: assess any message/text/link, listing checks, status, caps'),
    ('engage', (), 'run the full engagement chain on a domain'),
    ('burn', (), 'burn-after-reading notes: seal a note, read it once, it is gone'),
    ('focus', (), 'focus sessions: start, pause, resume, stop, interrupt, status, today, week, month, mix'),
    ('planning', (), 'unified planning: status, alerts, graph, route, eta, congestion, whatif, logistics, montecarlo, pert, calibration, failures'),
    ('workflow', (), 'saved workflow scripts: list, show, status, run, cancel, resume'),
    ('plan', (), 'saved Implementation Plans: list, show, status'),
    ('museum', (), 'the Museum census: every system as sendable cards'),
    ('community', (), 'the community board: list, show, status, member list (post/mirror stay chat-only)'),
    ('groups', (), 'the groups board: every group/channel, economy, waiting'),
    ('fed', (), 'the federation board: list, status, info (sync stays chat-only)'),
    ('fedban', (), 'the Devon-global federation ban: status, scope, preview (ban/unban stay chat-only)'),
    ('digest', (), 'group digests: the board, or one group by name'),
    ('timeline', ('tl',), 'event timeline: what happened, newest first'),
    ('improve', ('imp',), 'Self-improvement engine: skill rewrites, lessons, canaries'),
    ('trade', ('td',), 'FinancialExpert trading brain (Sentinel.py engine)'),
    ('proxy', (), 'proxy sources + route receipts: sync the verified source catalogue into the live registry; read the route-decision journal'),
    ('sources', (), 'source candidates: the active intake — name a host to verify and grow into the registry; list pending candidates with provenance'),
    ('maps', (), 'Devon Atlas basemap pipeline: build Devon-built map packs (acquire, build, package, verify, install), list packs and sources, re-verify an installed pack'),
    ('swarm', ('sw',), 'Agent swarm: specialist roles, debate, fan-out/fan-in'),
    ('book', ('bk',), 'AI-assisted book writing: create, write, build; story reader + fiction studio'),
    ('books', ('library', 'lib'), 'Book library: ingest, search, read, bookmarks, collections'),
    ('hub', ('hb',), 'MediaHub: one-call media orchestrator (song/video/podcast)'),
    ('cipher', ('cip',), 'nmc1 encryption: encrypt, decrypt, classic ciphers, hmac'),
    ('osint', (), 'OSINT reports + the identity graph'),
    ('sec', (), 'security probes — scope, params, inject, jwt, graphql, race, cors, planner, leaks, dossier, bans, replay'),
    ('security', (), 'security arsenal honest status — modules, backends, caps, plugins'),
    ('structure', ('struct',), 'Structure an objective into a brief'),
    ('money', ('mn',), 'money-making opportunities hunter'),
    ('arena', ('ar',), 'Self-improvement arena: status + approve builds'),
    ('trial', ('trl',), 'Single-account trial flow: save/list credentials'),
    ('train', ('tr',), 'model training: backends, status, runs'),
    ('render', (), 'mission render queue: enqueue, advance, status'),
    ('help', ('h',), 'Show help (chat catalog, CLI command help, or topic page)'),
    ('cookies', ('ck',), 'Cookie lab: parse, classify, ingest'),
    ('workspace', ('ws',), 'the virtual CPU farm: status, scaling, remote workers'),
    ('reason', ('rea',), 'Reasoning engine: auditable multi-strategy thought'),
    ('partner', (), 'Devon directly: ask, approve proposals, autonomy mode'),
    ('monitor', ('mon',), 'watch files/URLs for changes'),
    ('watch', ('w',), 'background watchers with smart alerts'),
    ('crack', ('cr',), 'Offline hash cracking (md5/sha1/sha256/…)'),
    ('decode', ('dec',), 'decode/identify encodings, chains, hashes'),
    ('music', ('mu',), 'Music player + generation'),
    ('exec', ('e',), 'run code in the sandbox'),
    ('apps', ('ap',), 'build and manage local web apps'),
    ('build', ('bld',), 'scaffold -> verify (-> deliver) a builder template project'),
    ('webgame', ('wg',), 'autonomous web-game farming (Life Sim default)'),
    ('craft', (), 'the craft cooperative board: capability levels from records, intake previews, and run to open contracts'),
    ('connectors', ('conn',), 'Manage external service connectors'),
    ('integrations', (), 'Show the integrations index: email, calendar, smart home, twin, shopping, routines, voice, market, payments'),
    ('finance', ('fin',), 'Bank account linking and transactions'),
    ('fx', ('currency',), 'Convert currencies: nm fx 100 USD to NGN | nm fx USD NGN | nm fx list'),
    ('native', ('nat',), 'native kernels: status and build'),
    ('cards', ('cd',), 'Virtual card management'),
    ('doc', ('docs', 'documents'), 'document engine: parse, convert, search documents'),
    ('browse', ('brw',), 'browser service: sessions, tabs, forms, uploads, downloads, screenshots, proxies'),
    ('repo', ('rp',), 'code workspace: branches, worktrees, patches, test/build'),
    ('wisdom', ('wis',), 'wisdom keeper: corpus, history, practice sessions'),
    ('datasci', ('ds',), 'data-science workspace: load, describe, query, plot'),
    ('plugin', ('plug',), 'plugin packages: install, list, enable/disable, run'),
    ('mesh', ('msh',), 'device mesh: nodes, presence, task dispatch'),
    ('sync', ('sy',), 'multi-device sync: keys, status, push, pull'),
    ('ticket', (), 'ticket relay: Discord tickets as GitHub issues, both ways'),
    ('failures', ('fail',), 'failures ledger: classified read, operator grading, re-fit'),
    ('menu', (), 'Telegram menu: sync the BotFather command list from the registry'),
    ('search', ('s',), 'universal federated search across memory, books, wisdom, docs, code, timeline'),
    ('trigger', ('trig',), 'event-condition-action automation: triggers'),
    ('schedule', ('sched',), 'cron-style jobs that run in-process: at / every / daily'),
    ('db', ('database',), 'inspect the database: tables, schema, counts, or a query'),
    ('storage', (), 'storage dashboard: DB/WAL, migrations, both backups, blobs, disk; check/vacuum/prune'),
    ('analytics', (), 'analytical queries over the store: status, tables, query, describe, sample, histogram, profile, export'),
    ('completion', ('complete',), 'print shell completion scripts (bash/zsh/fish/powershell)'),
    ('learn', (), "tutoring, flashcards, mastery, WAEC/JAMB; 'system' = Devon's own learning"),
    ('legal', (), 'legal information, never legal advice'),
    ('legacy', (), "digital will — sealed, owner-only, with a dead-man's watch"),
    ('matching', (), 'curated daily picks + stable matching: gigs, community, mentoring'),
    ('ledger', (), 'personal finance ledger (nm finance is bank linking)'),
    ('commerce', (), 'commerce status, cart recovery, dunning'),
    ('marketing', (), 'marketing: AEO, send engine, briefs, guardrails'),
    ('property', (), 'property: scamcheck, passport, true cost, valuation'),
    ('immune', (), 'defensive immune system (revoke-only, never acquire)'),
    ('repair', (), 'repair pipeline: sandbox-tested, canaried, gated patch promotion'),
    ('impossible', (), 'Impossible Made Possible — always-on conceive-and-solve'),
    ('tier0-rollback', (), 'Tier0 rollback department: demo, doctor, health, metrics, learning, journal'),
    ('museum-failures', (), 'Museum failures department: demo, doctor, health, metrics, learning, trend'),
    ('archives', (), 'Archives department: demo, doctor, health, metrics, learning, specialists'),
    ('verification', (), 'Verification department: demo, doctor, health, metrics, learning, gaps, ledger'),
    ('console', (), 'Console department: demo, doctor, health, json, tool-spec'),
    ('careers', (), 'Careers department: demo, doctor, health, pipeline verbs'),
    ('assets', (), 'Assets department: demo, doctor, health, list, due, costs, metrics'),
    ('retrieval', (), 'Retrieval department: demo, doctor, health, spine verbs'),
    ('hijack-guard', (), 'Hijack guard: demo, check, health, metrics, learning, qa'),
    ('ladder', (), 'Capability ladder: vertical end-to-end missions with held-out learning proof and honest live gates'),
    ('calendar', (), "owner's personal Google Calendar, read-only (agenda/search/calendars/get; writes refuse write gate; chat /calendar is the content calendar)"),
    ('places', (), 'food, hotels and places search over the keyless OpenStreetMap federation (search only; booking refuses spend gate)'),
    ('personal-health', (), 'personal health read-only: status, summary, readiness, search (nm health logs; this door never writes)'),
    ('personal-finance', (), 'personal finance read-only: summary, budgets, search, goals (nm finance is bank linking)'),
)


def _artist_action_parsers(subparsers: Any) -> None:
    """Add the artist-IDE action subparsers (``nm artist`` and
    ``nm media artist`` share this one surface, so the two spellings
    can never drift apart)."""
    def _json(p: Any) -> None:
        p.add_argument("--json", action="store_true",
                       help="Output as JSON")

    p = subparsers.add_parser("list", help="list artist scenes")
    _json(p)
    p = subparsers.add_parser("status",
                              help="which artist rungs this host can run")
    _json(p)
    p = subparsers.add_parser("create", help="start a scene")
    p.add_argument("title", nargs="+", help="scene title")
    p.add_argument("--width", type=int, default=0)
    p.add_argument("--height", type=int, default=0)
    _json(p)
    p = subparsers.add_parser("show", help="show a scene")
    p.add_argument("id", help="scene id")
    _json(p)
    p = subparsers.add_parser("delete", help="delete a scene")
    p.add_argument("id", help="scene id")
    _json(p)
    p = subparsers.add_parser("character", help="add a character")
    p.add_argument("id", help="scene id")
    p.add_argument("name", help="character name")
    p.add_argument("--ref-image", default="", dest="ref_image",
                   help="face/reference photo path")
    p.add_argument("--lora", default="", help="persona LoRA adapter name")
    p.add_argument("--pose", default="")
    p.add_argument("--x", type=float, default=0.0)
    p.add_argument("--y", type=float, default=0.0)
    p.add_argument("--scale", type=float, default=0.0)
    _json(p)
    p = subparsers.add_parser("layer", help="add a 2D layer")
    p.add_argument("id", help="scene id")
    p.add_argument("kind", help="image|text|shape|solid")
    p.add_argument("--name", default="")
    p.add_argument("--path", default="")
    p.add_argument("--text", default="")
    p.add_argument("--color", default="")
    p.add_argument("--x", type=float, default=0.0)
    p.add_argument("--y", type=float, default=0.0)
    p.add_argument("--opacity", type=float, default=1.0)
    p.add_argument("--shape", default="")
    p.add_argument("--font-size", type=int, default=0, dest="font_size")
    _json(p)
    p = subparsers.add_parser("pose", help="pose a character")
    p.add_argument("id", help="scene id")
    p.add_argument("character", help="character name")
    p.add_argument("pose", help="pose name")
    p.add_argument("--joints", default="",
                   help="JSON object of joint angles, e.g. '{\"elbow\": 0.5}'")
    _json(p)
    p = subparsers.add_parser("camera", help="place the scene camera")
    p.add_argument("id", help="scene id")
    p.add_argument("--x", type=float, default=0.0)
    p.add_argument("--y", type=float, default=0.0)
    p.add_argument("--z", type=float, default=0.0)
    p.add_argument("--fov", type=float, default=0.0)
    _json(p)
    p = subparsers.add_parser("location", help="set the scene location")
    p.add_argument("id", help="scene id")
    p.add_argument("name", nargs="+", help="location name")
    p.add_argument("--backdrop", default="", help="backdrop image path")
    p.add_argument("--notes", default="")
    _json(p)
    p = subparsers.add_parser("backdrop", help="set a location backdrop")
    p.add_argument("id", help="scene id")
    p.add_argument("path", help="backdrop image path")
    _json(p)
    p = subparsers.add_parser("stage", help="stage a 3D item")
    p.add_argument("id", help="scene id")
    p.add_argument("name", help="item name")
    p.add_argument("--image", default="")
    p.add_argument("--depth", type=float, default=1.0)
    p.add_argument("--x", type=float, default=0.0)
    p.add_argument("--y", type=float, default=0.0)
    p.add_argument("--character", default="")
    p.add_argument("--scale", type=float, default=0.0)
    _json(p)
    p = subparsers.add_parser("shot", help="add a shot")
    p.add_argument("id", help="scene id")
    p.add_argument("name", help="shot name")
    p.add_argument("--mode", default="",
                   help="t2v|i2v|motion|talk")
    p.add_argument("--duration", type=float, default=0.0, dest="duration_s")
    p.add_argument("--prompt", default="")
    p.add_argument("--lines", default="")
    p.add_argument("--character", default="")
    p.add_argument("--image", default="")
    _json(p)
    p = subparsers.add_parser("compose", help="render the staged frame")
    p.add_argument("id", help="scene id")
    _json(p)
    p = subparsers.add_parser("generate", help="generate an image")
    p.add_argument("id", help="scene id")
    p.add_argument("--prompt", default="")
    p.add_argument("--mode", default="", help="text|img2img|auto")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--strength", type=float, default=0.6)
    _json(p)
    p = subparsers.add_parser("edit", help="img2img / inpaint an image")
    p.add_argument("id", help="scene id")
    p.add_argument("image", help="image path")
    p.add_argument("prompt", help="edit prompt")
    p.add_argument("--mask", default="")
    p.add_argument("--strength", type=float, default=0.6)
    _json(p)
    p = subparsers.add_parser("cutout", help="remove an image background")
    p.add_argument("id", help="scene id")
    p.add_argument("image", help="image path")
    _json(p)
    p = subparsers.add_parser("upscale", help="upscale an image")
    p.add_argument("id", help="scene id")
    p.add_argument("image", help="image path")
    p.add_argument("--scale", type=float, default=0.0)
    _json(p)
    p = subparsers.add_parser("video", help="cut the shots into one video")
    p.add_argument("id", help="scene id")
    p.add_argument("--backend", default="")
    p.add_argument("--narrate", action="store_true")
    _json(p)


def _build_cmd_doctor_0(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: doctor."""
    doctor = sub.add_parser("doctor", aliases=CLI_ALIASES["doctor"],
                            help="show environment capabilities and health")
    doctor.add_argument("--build-native", action="store_true",
                        help="compile the native C++ accelerators before "
                             "reporting (same as: nm native --build)")
    doctor.add_argument("--migrate", action="store_true",
                        help="apply pending DB migrations first "
                             "(default: read-only — doctor reports "
                             "migration status, never migrates)")
    doctor.add_argument("--live", action="store_true",
                        help="also run the live verifier (tokens, "
                             "binaries, bridges, network) — its failures "
                             "count toward the exit code")
    doctor.add_argument("--sparks", action="store_true",
                        help="sparks exactly-once live-proof prep: "
                             "replay the group triple/DM double/"
                             "pending aggregate/WhatsApp legs on "
                             "fake transports (no live traffic), "
                             "inspect the delivery-identity ledger "
                             "read-only; three-plane verdict "
                             "SIMULATION · LIVE-LEDGER · "
                             "LIVE-PROOF OWED; exit 0 clean, "
                             "1 sim fail, 2 anomalies, 3 unknown/"
                             "not-attached, 4 tool failure")
    doctor.add_argument("--sim-only", action="store_true",
                        help="with --sparks: scope the verdict/"
                             "exit contract to SIMULATION only "
                             "(headline says LIVE-LEDGER "
                             "NOT-CHECKED); never the default")
    doctor.add_argument("--json", action="store_true",
                        help="emit JSON instead of prose")


def _build_cmd_consent_1(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: consent."""
    consent = sub.add_parser("consent",
                             help="record/inspect LLM provider-consent "
                                  "grants (which hosted providers may "
                                  "receive which data kinds)")
    consent.add_argument("action", nargs="?", default="status",
                         choices=["status", "grant", "revoke", "check"],
                         help="status (default), grant, revoke, or check")
    consent.add_argument("target", nargs="?", default="",
                         help="provider id (grant/check) or record id "
                              "(revoke)")
    consent.add_argument("--data-kind", default="",
                         help="comma-separated data kinds: chat_history,"
                              "images,embeddings_text (default "
                              "chat_history)")
    consent.add_argument("--capability", default="",
                         help="capability the grant covers "
                              "(default llm.chat; embeddings use llm.embed)")
    consent.add_argument("--ttl-hours", type=float, default=0.0,
                         help="grant expiry in hours (default: no expiry)")
    consent.add_argument("--json", action="store_true",
                         help="Output as JSON")


def _build_cmd_bench_2(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: bench."""
    bench = sub.add_parser("bench",
                           help="run the system benchmark (native vs "
                                "pure-Python kernels) — not `nm "
                                "benchmark` (the K3 scoreboard)")
    bench.add_argument("--quick", action="store_true",
                       help="smaller workloads")
    bench.add_argument("--save", action="store_true",
                       help="save this run as the baseline")
    bench.add_argument("--json", action="store_true",
                       help="Output as JSON")


def _build_cmd_organs_3(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: organs."""
    organs = sub.add_parser("organs", aliases=CLI_ALIASES["organs"],
                            help="the dormant-organ catalogue and "
                                 "source-tree inventory (AA-48/49)")
    organs.add_argument("action", nargs="?", default="list",
                        choices=["list", "scan", "find"],
                        help="list the catalogue (default), scan the "
                             "source tree for dormant modules, or find "
                             "catalogue entries by keyword")
    organs.add_argument("keyword", nargs="?", default="",
                        help="keyword for `find`")
    organs.add_argument("--json", action="store_true",
                        help="Output as JSON")


def _build_cmd_config_4(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: config."""
    sub.add_parser("config", aliases=CLI_ALIASES["config"],
                   help="print the effective configuration")


def _build_cmd_core_5(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: core."""
    core = sub.add_parser("core", aliases=CLI_ALIASES["core"],
                          help="config truth: what is in effect and why "
                               "(provenance), env classification, audit")
    core.add_argument("action", nargs="?", default="truth",
                      choices=["truth", "explain", "env", "audit", "caps"])
    core.add_argument("key", nargs="?", default="",
                      help="dotted config key for explain")
    core.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_context_6(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: context."""
    context = sub.add_parser("context", aliases=CLI_ALIASES["context"],
                             help="context assembly inspection: budget "
                                  "profiles, preview, waste, cache, compact")
    context.add_argument("action", nargs="?", default="budget",
                         choices=["budget", "preview", "build", "waste",
                                  "cache", "compact"])
    context.add_argument("text", nargs="?", default="",
                         help="text/history to analyse")
    context.add_argument("--budget", type=int, default=0,
                         help="token budget (0 = default profile)")
    context.add_argument("--ordering", default="priority",
                         choices=["priority", "cache", "rot"])
    context.add_argument("--json", action="store_true",
                         help="Output as JSON")


def _build_cmd_setup_7(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: setup."""
    sub.add_parser("setup", aliases=CLI_ALIASES["setup"], help="guided model setup wizard")


def _build_cmd_brain_8(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: brain."""
    brain = sub.add_parser("brain", aliases=CLI_ALIASES["brain"],
                           help="talk to the Brain facade: ask, judge, status",
                           description=("nm brain ask \"<prompt>\" [--kind KIND] [--timeout S]\n"
                                        "nm brain judge \"<prompt>\" [--fanout N]\n"
                                        "nm brain status"))
    brain_sub = brain.add_subparsers(dest="brain_action", required=True)
    b_ask = brain_sub.add_parser("ask", help="one chat call through the Brain")
    b_ask.add_argument("prompt", help="prompt to send")
    b_ask.add_argument("--kind", default="chat",
                       help="task kind (chat, summarize, intent, judge, plan, ...)")
    b_ask.add_argument("--temperature", type=float, default=0.7)
    b_ask.add_argument("--max-tokens", type=int, default=1024)
    b_ask.add_argument("--timeout", type=float, default=90.0,
                       help="per-call deadline in seconds")
    b_judge = brain_sub.add_parser("judge", help="fan out to N providers, judge the drafts")
    b_judge.add_argument("prompt", help="prompt to answer")
    b_judge.add_argument("--fanout", type=int, default=3,
                         help="providers to fan out to")
    b_judge.add_argument("--kind", default="creative", help="task kind")
    b_judge.add_argument("--temperature", type=float, default=0.9)
    b_judge.add_argument("--max-tokens", type=int, default=1024)
    b_judge.add_argument("--timeout", type=float, default=120.0,
                         help="per-call deadline in seconds")
    brain_sub.add_parser("status", help="Brain.diagnose(): provider health, failure classes")


def _build_cmd_models_9(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: models."""
    models = sub.add_parser("models", aliases=CLI_ALIASES["models"],
                            help="inspect the model registry and catalog")
    models.add_argument("--catalog", action="store_true", help="list the curated catalog")
    models.add_argument("--search", default="")
    models.add_argument("--kind", default="")
    models.add_argument("--max-params", type=int, default=0)
    models.add_argument("--activate", default="", help="activate a registered model by name")
    models.add_argument("--promote-local", default="",
                        help="point the whole system at a local GGUF (writes the .env contract)")
    models.add_argument("--lora", default="",
                        help="with --promote-local: GGUF LoRA adapter(s) to run "
                             "on top of the base model (comma-separated)")
    models.add_argument("--draft", default="",
                        help="with --promote-local: small draft GGUF for "
                             "speculative decoding (llama-server --draft-model)")
    models.add_argument("model_action", nargs="?", default=None,
                        choices=["list", "add", "remove", "benchmark", "use", "select", "setup",
                               "provision", "status", "plan", "verify", "repair", "purge", "update", "force", "doctor"],
                        help="broker action or provisioning verb: provision/status/plan/verify/repair/purge/update/force/setup")
    models.add_argument("model_target", nargs="?", default="",
                        help="model id, HF repo id, or GGUF path for the action")
    models.add_argument("--gguf-file", default="",
                        help="setup: download this named GGUF from the repo "
                             "instead of the first match")
    models.add_argument("--set-provider", default="", metavar="PROVIDER",
                        help="persist the live provider switch (same kv store "
                             "chat /model writes; survives restart). Optional "
                             "fallbacks via --fallback-chain")
    models.add_argument("--fallback-chain", default="",
                        help="with --set-provider: comma-separated fallback "
                             "providers, in order")
    models.add_argument("--clear-provider", action="store_true",
                        help="clear the persisted provider override so .env "
                             "defaults rule again")
    models.add_argument("--capability", default="",
                        help="add: comma-separated capabilities (default: chat)")
    models.add_argument("--quant", default="Q4_K_M",
                        help="add: quantization label for a local GGUF")
    models.add_argument("--context-len", type=int, default=0,
                        help="add: context length for the model card")
    models.add_argument("--task-kind", default="",
                        help="select: task specialisation hint (e.g. code, judge)")
    models.add_argument("--force", action="store_true",
                        help="provision/force: override profile gate, reinstall")
    models.add_argument("--allow-verified", action="store_true",
                        help="use/setup: promote a verified (not loaded/warm) model")
    models.add_argument("--purge-bytes", action="store_true",
                        help="remove: also delete artifact bytes under NM_HOME")
    models.add_argument("--depth", default="",
                        help="verify: quick|smoke|full")
    models.add_argument("--names", default="",
                        help="provisioning verbs: comma-separated item names")
    models.add_argument("--rounds", type=int, default=5,
                        help="benchmark: probe rounds to measure (default: 5)")


def _build_cmd_data_10(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: data."""
    data = sub.add_parser("data", aliases=CLI_ALIASES["data"], help="fine-tune data: catalog, base models, persona mix")
    data.add_argument("action", nargs="?", default="catalog",
                      choices=["catalog", "models", "mix"],
                      help="what to do (default: catalog)")
    data.add_argument("sources", nargs="?", default="",
                      help="mix: comma-separated dataset names (files under the "
                           "training data dir, <name>.jsonl)")
    data.add_argument("--rows", type=int, default=0,
                      help="mix: target row count (default: the full recipe target)")
    data.add_argument("--persona", default="", help="mix: persona text override")
    data.add_argument("--persona-file", default="",
                      help="mix: read the persona from this file (built-in default otherwise)")
    data.add_argument("--base", default="",
                      help="mix: base model id for the Colab script (default: the abliterated Qwen)")
    data.add_argument("--out", default="",
                      help="mix: output base path (default: <data dir>/persona-mix)")
    data.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_tools_11(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: tools."""
    tools = sub.add_parser("tools", aliases=CLI_ALIASES["tools"], help="list available tools and their capabilities")
    tools.add_argument("--schema", action="store_true", help="emit full JSON schemas")
    tools.add_argument("--dashboard", action="store_true", help="registry/policy audit dashboard")
    tools.add_argument("--audit", action="store_true", help="recent denials + denied-by-tool")
    tools.add_argument("--explain", default="", metavar="TOOL", help="explain why a tool call would be allowed/denied (dry-run)")
    tools.add_argument("--simulate", default="", metavar="TOOL", help="simulate a tool call (dry-run; --routine for a scheduler firing)")
    tools.add_argument("--routine", action="store_true", help="with --simulate: simulate a routine scheduler firing")
    tools.add_argument("--routine-mode", default="", help="scoped|allowlist|token|confirm|unlimited")
    tools.add_argument("--least-privilege", default="", metavar="TOOL", help="minimal grant for a tool")
    tools.add_argument("--json", action="store_true", help="emit JSON for dashboard/explain/simulate")
    tools.add_argument("--search", default="", metavar="QUERY",
                       help="search the tool catalog by name/description")
    tools.add_argument("--limit", type=int, default=0,
                       help="max tools to list (0 = unlimited, the default)")


def _build_cmd_ci_12(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: ci."""
    ci = sub.add_parser("ci", aliases=CLI_ALIASES["ci"],
                        help="CI contract checks (thin-caller workflows)")
    ci.add_argument("ci_action", nargs="?", default="check",
                    choices=["check"],
                    help="check: enforce the thin-caller workflow contract")
    ci.add_argument("ci_paths", nargs="*", default=[],
                    help="workflow files/dirs (default: .github/workflows)")
    ci.add_argument("--repo-root", default="",
                    help="repository root (default: current directory)")
    ci.add_argument("--json", action="store_true", help="emit JSON")


def _build_cmd_memory_13(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: memory."""
    memory = sub.add_parser("memory", aliases=CLI_ALIASES["memory"],
                            help="inspect and query memory")
    memory.add_argument("--query", default="")
    memory.add_argument("--limit", type=int, default=8)
    memory.add_argument("--consolidate", action="store_true",
                        help="destructive consolidation (tombstoned/"
                             "restorable by default; see "
                             "memory.consolidate_forget_mode)")
    memory.add_argument("--dry-run", action="store_true")
    memory.add_argument("--yes", action="store_true",
                        help="confirm forgetting in confirm modes")
    memory.add_argument("--stats", action="store_true")
    memory.add_argument("--remember", default="")
    mem_sub = memory.add_subparsers(dest="memory_action")
    mem_sub.add_parser("show", help="show the user model Devon currently sees")
    m_list = mem_sub.add_parser("list", help="list raw memory records")
    m_list.add_argument("--kind", default="")
    m_list.add_argument("--query", default="")
    m_list.add_argument("--limit", type=int, default=20)
    m_list.add_argument("--include-private", action="store_true")
    m_edit = mem_sub.add_parser("edit", help="edit a memory record")
    m_edit.add_argument("record_id")
    m_edit.add_argument("text")
    m_forget = mem_sub.add_parser("forget", help="forget a memory record")
    m_forget.add_argument("record_id")
    m_fk = mem_sub.add_parser("forget-kind",
                              help="forget all records of a kind")
    m_fk.add_argument("kind")
    m_fk.add_argument("--yes", action="store_true",
                      help="skip confirmation")
    m_priv = mem_sub.add_parser("private",
                                help="mark a record private")
    m_priv.add_argument("record_id")
    m_pub = mem_sub.add_parser("public",
                               help="clear the private flag")
    m_pub.add_argument("record_id")
    mem_sub.add_parser("export", help="JSON dump of the user model + records")
    mem_sub.add_parser("rebuild", help="rebuild the user model now")
    mem_sub.add_parser("curate", help="run one memory-curation pass")
    mem_sub.add_parser("consolidate",
                       help="run the additive consolidation tick now")
    mem_sub.add_parser("health", help="memory diagnostics")
    m_repair = mem_sub.add_parser("repair",
                                  help="re-embed missing/drifted vectors")
    m_repair.add_argument("--dry-run", action="store_true")
    m_timeline = mem_sub.add_parser("timeline",
                                    help="how a belief evolved over time")
    m_timeline.add_argument("topic", nargs="?", default="")
    m_timeline.add_argument("--limit", type=int, default=15)
    m_deep = mem_sub.add_parser("deep", help="multi-hop associative recall")
    m_deep.add_argument("query", nargs="?", default="")
    m_deep.add_argument("--limit", type=int, default=8)
    m_deep.add_argument("--scope", default="")
    m_contra = mem_sub.add_parser("contradictions",
                                  help="detect contradicting memories")
    m_contra.add_argument("record_id", nargs="?", default="")
    mem_sub.add_parser("scopes", help="list memory spaces and their sizes")
    mem_sub.add_parser("schedule",
                       help="consolidation cadence status")
    m_backup = mem_sub.add_parser("backup",
                                  help="snapshot the whole memory store")
    m_backup.add_argument("dest", nargs="?", default="")
    m_import = mem_sub.add_parser("import",
                                  help="merge an export bundle into memory")
    m_import.add_argument("path")
    m_import.add_argument("--dry-run", action="store_true")
    mem_sub.add_parser("dashboard",
                       help="memory health at a glance")
    m_explain = mem_sub.add_parser(
        "explain", help="provenance + ranking for one record")
    m_explain.add_argument("record_id")
    m_explain.add_argument("--query", default="")
    m_tomb = mem_sub.add_parser(
        "tombstones", help="forgotten records (restorable)")
    m_tomb.add_argument("--limit", type=int, default=0,
                        help="max entries; 0 = all")
    m_restore = mem_sub.add_parser(
        "restore", help="restore a forgotten record by id")
    m_restore.add_argument("record_id")
    m_weights = mem_sub.add_parser(
        "weights", help="recall weights + tuning audit")
    m_weights.add_argument("--limit", type=int, default=0)
    m_tune = mem_sub.add_parser(
        "tune-weights", help="tune recall weights (bounded, audited)")
    m_tune.add_argument("updates", nargs="?", default="{}",
                        help='JSON, e.g. {"lexical": 0.3}')
    mem_sub.add_parser("reset-weights", help="reset recall weights")
    mem_sub.add_parser("rehearse", help="spaced rehearsal pass")
    mem_sub.add_parser("maintain",
                       help="health + auto-repair + upkeep tick")
    m_correct = mem_sub.add_parser(
        "correct", help="correct a record (supersede by default)")
    m_correct.add_argument("record_id")
    m_correct.add_argument("text")
    m_search = mem_sub.add_parser(
        "search", help="total recall: search every remembered chat")
    m_search.add_argument("query", nargs="+")
    m_search.add_argument("--limit", type=int, default=20,
                          help="max results; 0 = unlimited")
    m_search.add_argument("--person", default="")
    m_search.add_argument("--chat", default="")
    m_search.add_argument("--platform", default="")
    mem_sub.add_parser("chats", help="every chat Devon remembers")
    m_thread = mem_sub.add_parser(
        "thread", help="one chat's context + recent thread")
    m_thread.add_argument("chat_key")
    m_thread.add_argument("--limit", type=int, default=50)


def _build_cmd_owner_14(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: owner."""
    owner = sub.add_parser("owner", aliases=CLI_ALIASES["owner"], help="owner identity seal (ingrained in code)")
    owner_sub = owner.add_subparsers(dest="owner_action")
    owner_sub.add_parser("seal",
                         help="bake your passphrase seal into the code "
                              "(prompts securely, min 20 chars)")
    owner_sub.add_parser("verify",
                         help="check an identity + passphrase against the seal")
    owner_sub.add_parser("whoami",
                         help="show the ingrained owner identities")


def _build_cmd_power_15(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: power."""
    power = sub.add_parser("power", aliases=CLI_ALIASES["power"], help="power mode")
    power_sub = power.add_subparsers(dest="power_action")
    power_sub.add_parser("unlock",
                         help="unlock power mode via owner seal "
                              "(prompts securely)")
    power_sub.add_parser("lock", help="lock power mode")
    _shared['power_sub'] = power_sub


def _build_cmd_pulse_16(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: pulse."""
    power_sub = _shared['power_sub']
    pulse = sub.add_parser("pulse", aliases=CLI_ALIASES["pulse"],
                           help="briefing slots: status=health, config=editable settings, set/add/remove/rename/voice/on/off/policy edits, run/catchup/ensure",
                           description="nm pulse status [slot] — HEALTH: last/next runs, stale flags, scheduler job + model state\n"
                                       "nm pulse config [slot] — EDITABLE settings (time/timezone/voice/policy) + the commands that change them\n"
                                       "nm pulse set <slot> time 07:00 tz Africa/Lagos — retime a slot (tz/timezone keyword optional)\n"
                                       "nm pulse set <slot> timezone Africa/Lagos · nm pulse set owner timezone Africa/Lagos\n"
                                       "nm pulse add <name> <time> [tz <timezone>] [voice] · nm pulse remove <slot> · nm pulse rename <slot> <name>\n"
                                       "nm pulse voice <slot> on|off · nm pulse on|off <slot> · nm pulse policy [slot] skip|catchup|window:6\n"
                                       "nm pulse run [slot|all] — run now (news -> briefing -> voice -> deliver)\n"
                                       "nm pulse catchup [slot|all] — fire a missed slot now\n"
                                       "nm pulse ensure — (re)register the daily scheduler jobs",
                           formatter_class=argparse.RawDescriptionHelpFormatter)
    pulse.add_argument("action", nargs="?", default="status",
                       choices=["run", "status", "config", "ensure",
                                "set", "add", "remove", "rename",
                                "voice", "on", "off", "policy",
                                "catchup"],
                       help="status=health, config=editable settings, "
                            "or an edit/run verb (see description)")
    pulse.add_argument("rest", nargs="*", default=[],
                       help="Verb arguments, e.g. morning time 07:00 "
                            "tz Africa/Lagos")
    pulse.add_argument("--json", action="store_true", help="Output as JSON")
    power_sub.add_parser("status", help="power mode status")
    power_sub.add_parser("battery", help="battery/thermal status (power monitor)")
    power_sched = power_sub.add_parser(
        "scheduler",
        help="power-aware scheduler: queue, defer, poll (the revived organ)",
        description=("nm power scheduler status\n"
                     "nm power scheduler enqueue <type> [--class light|medium|heavy] [--tier T]\n"
                     "nm power scheduler poll [--worker W] [--batch N]\n"
                     "nm power scheduler deferred [--class light|medium|heavy]\n"
                     "nm power scheduler ledger\n"
                     "nm power scheduler tick"),
        formatter_class=argparse.RawDescriptionHelpFormatter)
    power_sched.add_argument("scheduler_verb", nargs="?", default="status",
                             choices=["status", "enqueue", "poll", "deferred",
                                      "ledger", "tick"],
                             help="Scheduler action")
    power_sched.add_argument("task_type", nargs="?", default="",
                             help="task type (enqueue)")
    power_sched.add_argument("--class", dest="power_class", default="light",
                             choices=["light", "medium", "heavy"],
                             help="power class (enqueue/deferred)")
    power_sched.add_argument("--tier", default="background",
                             choices=["critical", "important", "background", "bulk"],
                             help="task tier (enqueue)")
    power_sched.add_argument("--worker", default="cli",
                             help="worker name (poll)")
    power_sched.add_argument("--batch", type=int, default=5,
                             help="max tasks to claim (poll)")
    power_sched.add_argument("--json", action="store_true",
                             help="Output as JSON")


def _build_cmd_benchmark_17(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: benchmark."""
    bench = sub.add_parser("benchmark", aliases=CLI_ALIASES["benchmark"],
                           help="K3 scoreboard: benchmark the agent system")
    bench_sub = bench.add_subparsers(dest="benchmark_action")
    b_run = bench_sub.add_parser("run", help="run a suite or all suites")
    b_run.add_argument("suite", nargs="?", default="all",
                       help="suite name or 'all' (swe_coding, research, "
                            "edits, builds, latency, reasoning, planning, "
                            "tool_use, self_correction)")
    b_run.add_argument("--limit", type=int, default=0,
                       help="max tasks per suite (0 = suite default)")
    b_run.add_argument("--export", default="",
                       help="write the full run report to this JSON path")
    b_list = bench_sub.add_parser("list", help="list saved benchmark runs")
    b_list.add_argument("--limit", type=int, default=20)
    b_list.add_argument("--suite", default="",
                        help="only runs of this suite selection")
    b_cmp = bench_sub.add_parser("compare",
                                 help="compare two runs (delta of B vs A)")
    b_cmp.add_argument("run_a", help="baseline run id")
    b_cmp.add_argument("run_b", help="challenger run id")


def _build_cmd_run_18(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: run."""
    agent = sub.add_parser("run", aliases=CLI_ALIASES["run"],
                           help="run a goal through the orchestrator")
    agent.add_argument("goal", nargs="+")
    agent.add_argument("--max-steps", type=int, default=8)
    agent.add_argument("--no-reflect", action="store_true")


def _build_cmd_agent_19(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: agent."""
    modes = sub.add_parser(
        "agent",
        help="agent modes: adaptive | autonomous | planning (combinable)")
    modes.add_argument("mode_args", nargs="*",
                       help="e.g. adaptive, autonomous+planning, +planning, "
                            "-adaptive, status, off, tick")
    modes.add_argument("--chat", default="cli",
                       help="chat key whose default to set (default: cli)")


def _build_cmd_ask_20(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: ask."""
    ask = sub.add_parser("ask", aliases=CLI_ALIASES["ask"],
                         help="single-turn chat with the active model")
    ask.add_argument("prompt", nargs="+")
    ask.add_argument("--system", default="")
    ask.add_argument("--max-tokens", type=int, default=1024)
    ask.add_argument("--temperature", type=float, default=0.7)
    ask.add_argument("--model", default="", help="hot-swap to this provider for this call")


def _build_cmd_backup_21(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: backup."""
    backup = sub.add_parser("backup", aliases=CLI_ALIASES["backup"],
                            help="both backup systems, labelled: local snapshots (list/verify/prune/restore) + coordinator encrypted offsite (ship/run/drill)")
    backup.add_argument("verb", nargs="?",
                        choices=["list", "verify", "prune", "ship", "run", "drill"],
                        default=None,
                        help="list/verify/prune = local snapshots; ship/run = coordinator generation now; drill = coordinator restore drill")
    backup.add_argument("system", nargs="?", default="",
                        help="local | coordinator (run/verify), or a backup id (drill)")
    backup.add_argument("--create", action="store_true")
    backup.add_argument("--list", action="store_true")
    backup.add_argument("--verify", action="store_true")
    backup.add_argument("--restore", default="")
    backup.add_argument("--push", action="store_true", help="push the latest backup to git")


def _build_cmd_snapshot_22(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: snapshot."""
    snapshot = sub.add_parser("snapshot",
                              help="point-in-time snapshots of live state")
    snapshot.add_argument("snapshot_action",
                          choices=["create", "list", "verify", "restore", "delete"],
                          nargs="?", default="list")
    snapshot.add_argument("snapshot_id", nargs="?", default="",
                          help="snapshot id (prefix ok); default: latest")
    snapshot.add_argument("--label", default="", help="label for create")
    snapshot.add_argument("--force", action="store_true",
                          help="restore over a running/dirty system")
    snapshot.add_argument("--json", action="store_true")


def _build_cmd_recover_23(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: recover."""
    recover = sub.add_parser("recover",
                             help="recover from the last good snapshot")
    recover.add_argument("snapshot_id", nargs="?", default="",
                         help="restore this snapshot instead of the last good one")
    recover.add_argument("--yes", action="store_true",
                         help="non-interactive: assume yes to all prompts")
    recover.add_argument("--json", action="store_true")


def _build_cmd_update_24(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: update."""
    update = sub.add_parser("update",
                            help="transactional self-update with auto-rollback")
    update.add_argument("--no-pull", action="store_true",
                        help="skip git pull (migrate + health-check only)")
    update.add_argument("--check-only", action="store_true",
                        help="run post-update health checks without updating")
    update.add_argument("--repo", default="",
                        help="repo dir override (default: auto-detected)")
    update.add_argument("--yes", action="store_true",
                        help="non-interactive: assume yes to all prompts")
    update.add_argument("--json", action="store_true")
    update.add_argument("--package", default="",
                        help="install a verified update package instead of "
                        "the git pull path (Craft-Launcher: the package is "
                        "verified first and installed only if it passes)")
    update.add_argument("--root", default="",
                        help="install root for --package "
                        "(default: the repo root)")
    update.add_argument("--home", default="",
                        help="launcher home for --package "
                        "(default: ~/.nomorals)")


def _build_cmd_golden_25(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: golden."""
    golden = sub.add_parser("golden",
                            help="golden end-to-end mission drills")
    golden.add_argument("golden_action",
                        choices=["list", "run", "resume"],
                        nargs="?", default="list")
    golden.add_argument("target", nargs="?", default="",
                        help="mission key (run) or mission id (resume)")
    golden.add_argument("--long", action="store_true",
                        help="real multi-minute drill instead of the unit version")
    golden.add_argument("--json", action="store_true")


def _build_cmd_missions_26(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: missions."""
    missions = sub.add_parser("missions", aliases=CLI_ALIASES["missions"],
                              help="list, run, resume, or inspect missions")
    missions.add_argument("--start", default="", help="start a new mission with this goal")
    missions.add_argument("--resume", default="", help="resume a mission by id")
    missions.add_argument("--resume-all", action="store_true", help="resume every interrupted mission")
    missions.add_argument("--replan", default="",
                          help="resume a paused/failed mission with the replan policy forced on")
    missions.add_argument("--status", default="", help="filter by status")
    missions.add_argument("--show", default="", help="show one mission's detail and checkpoints")
    missions.add_argument("--results", default="",
                          help="print one mission's stored step results (the deliverable)")
    missions.add_argument("--max-iterations", type=int, default=8)
    missions.add_argument("--budget-wall", type=float, default=0.0)
    missions.add_argument("--budget-tokens", type=int, default=0)
    missions.add_argument("--no-reflect", action="store_true")
    missions.add_argument("--accept", default="",
                          help="acceptance criteria as JSON for --start, e.g. "
                               "'{\"criteria\": [{\"name\": \"quality\", \"spec\": "
                               "{\"metric\": \"quality\", \"gte\": 0.8}}]}' — the "
                               "mission is verified through VERIFYING before it "
                               "may complete")
    missions.add_argument("--require-artifact", action="append", default=[],
                          metavar="TYPE",
                          help="require an artifact TYPE at acceptance "
                               "(repeatable; --start only)")
    missions.add_argument("--pause", default="", help="pause a mission by id (cross-process)")
    missions.add_argument("--cancel", default="", help="cancel a mission by id (terminal)")
    missions.add_argument("--resume-status", default="",
                          help="lift a pause and report the mission's status")


def _build_cmd_serve_27(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: serve."""
    serve = sub.add_parser("serve", aliases=CLI_ALIASES["serve"], help="start the HTTP API server")
    serve.add_argument("--host", default=None,
                       help="bind host (default: settings api.host)")
    serve.add_argument("--port", type=int, default=None,
                       help="bind port (default: settings api.port)")


def _build_cmd_tui_28(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: tui."""
    tui = sub.add_parser("tui", aliases=CLI_ALIASES["tui"], help="start the interactive terminal UI")
    tui.add_argument("action", nargs="?", default=None,
                     choices=["status", "actions", "help", "specialists",
                              "capabilities", "catalog", "department",
                              "health", "metrics", "learning", "qa",
                              "store", "doctor", "themes", "theme",
                              "keybindings", "commands"],
                     help="parity-query read (wave 274); omit to "
                          "launch the live terminal")
    tui.add_argument("--limit", type=int, default=20,
                     help="max rows for a parity-query read")
    tui.add_argument("--max-history", type=int, default=None,
                     help="history ceiling for this launch "
                          "(0 = unlimited; default: NM_TUI_MAX_HISTORY or 200)")
    tui.add_argument("--max-lines", type=int, default=None,
                     help="scrollback ceiling for this launch "
                          "(0 = unlimited; default: NM_TUI_MAX_LINES or 2000)")


def _build_cmd_stream_29(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: stream."""
    stream = sub.add_parser("stream", aliases=CLI_ALIASES["stream"],
                            help="SSE live event stream: serve the timeline over HTTP")
    stream.add_argument("action", nargs="?", default="serve",
                        choices=["serve", "status", "dashboard", "events"],
                        help="serve: start the SSE server (default); "
                             "status: probe the server's /health endpoint; "
                             "dashboard: run the four dashboard jobs; "
                             "events: recent Timeline events the stream carries")
    stream.add_argument("--host", default="127.0.0.1",
                        help="bind/probe host (default 127.0.0.1)")
    stream.add_argument("--port", type=int, default=8899,
                        help="bind/probe port (default 8899)")
    stream.add_argument("--count", type=int, default=0,
                        help="events: how many recent events (default 10)")
    stream.add_argument("--json", action="store_true",
                        help="status: emit JSON instead of prose")


def _build_cmd_anime_30(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: anime."""
    anime_p = sub.add_parser("anime", aliases=CLI_ALIASES["anime"],
        help="anime/manga lookup: title, character, staff, studio, lists, favorites",
        description=("nm anime title frieren · character gojo · studio mappa\n"
                     "nm anime top|popular|trending|airing|upcoming [manga]\n"
                     "nm anime episodes|trailer|streaming|review|next|recommend <title>\n"
                     "nm anime season [winter 2026] · random · quote [title] · picture [pool]\n"
                     "nm anime identify <image url> · genres · genre <name> · open <n>\n"
                     "nm anime favorites [list] · add <title> · remove <title|n> · open <n>\n"
                     "The console twin of /anime, over the same brain tool."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    anime_p.add_argument("anime_action", nargs="?", default="title",
                         help="lookup action (default title)")
    anime_p.add_argument("anime_rest", nargs="*", default=[],
                         help="action arguments (title / name / number)")
    anime_p.add_argument("--kind", default="anime",
                         help="catalogue: anime|manga|character (default anime)")
    anime_p.add_argument("--user", default="",
                         help="whose favorites (default owner)")
    anime_p.add_argument("--n", type=int, default=0,
                         help="number for open")
    anime_p.add_argument("--json", action="store_true",
                         help="emit JSON instead of prose")


def _build_cmd_characters_31(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: characters."""
    characters_p = sub.add_parser("characters", aliases=CLI_ALIASES["characters"],
        help="character bank: list, cast, talk, direct, scene, podcast, arc, create",
        description=("nm characters list · cast <purpose> [topic] · talk <name> <message>\n"
                     "nm characters direct <name> <role> <brief> · scene <name,name> <title>\n"
                     "nm characters podcast <topic> [guests...] · arc <name>\n"
                     "nm characters create <name> <description> · failures · learned <name>\n"
                     "The console twin of /characters, over the same brain tool."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    characters_p.add_argument("characters_action", nargs="?", default="list",
                              help="bank action (default list)")
    characters_p.add_argument("characters_rest", nargs="*", default=[],
                              help="action arguments (name / message / brief)")
    characters_p.add_argument("--n", type=int, default=1,
                              help="cast: how many to cast (default 1)")
    characters_p.add_argument("--json", action="store_true",
                              help="emit JSON instead of prose")


def _build_cmd_shows_32(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: shows."""
    shows_p = sub.add_parser("shows", aliases=CLI_ALIASES["shows"],
        help="podcast/radio shows: list, create, episode, publish, tick",
        description=("nm shows list · create <title> [--text 'schedule | voices,comma | bed_track']\n"
                     "nm shows show <id> · episode <show_id> --title T [--text 'kind:text | ...']\n"
                     "nm shows episodes <show_id> · rss <episode_id> · publish <episode_id> --approve\n"
                     "nm shows delete <show_id> · remove <episode_id> · schedule '<daily 06:00>' · tick\n"
                     "The console twin of /show, over the same brain tool. "
                     "('nm show' is the media mocap show — a different organ.)"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    shows_p.add_argument("shows_action", nargs="?", default="list",
                         help="show action (default list)")
    shows_p.add_argument("shows_target", nargs="?", default="",
                         help="show/episode id, title, or schedule text")
    shows_p.add_argument("--title", default="",
                         help="episode title (episode action)")
    shows_p.add_argument("--text", default="",
                         help="schedule/voices/bed (create) or segments (episode)")
    shows_p.add_argument("--approve", action="store_true",
                         help="publish: the owner's explicit approval")
    shows_p.add_argument("--json", action="store_true",
                         help="emit JSON instead of prose")


def _build_cmd_extensions_33(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: extensions."""
    extensions_p = sub.add_parser("extensions", aliases=CLI_ALIASES["extensions"],
        help="Studio extensions: list, install, enable, disable, theme, panels",
        description=("nm extensions [list] · install <path-or-url> [--sha256 … --size N]\n"
                     "nm extensions enable|disable|uninstall <id> · theme <id>|none\n"
                     "nm extensions themes · panels [page]\n"
                     "The console twin of /extensions, over the same brain tool."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    extensions_p.add_argument("extensions_action", nargs="?", default="list",
                              help="extensions action (default list)")
    extensions_p.add_argument("extensions_target", nargs="?", default="",
                              help="extension id or package path/URL")
    extensions_p.add_argument("--sha256", default="",
                              help="install from URL: pinned digest")
    extensions_p.add_argument("--size", type=int, default=0,
                              help="install from URL: pinned size in bytes")
    extensions_p.add_argument("--page", default="",
                              help="panels: Studio page (default photo)")
    extensions_p.add_argument("--json", action="store_true",
                              help="emit JSON instead of prose")


def _build_cmd_publicface_34(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: publicface."""
    publicface_p = sub.add_parser("publicface", aliases=CLI_ALIASES["publicface"],
        help="publishing gate: status, home, actions, packs, list, draft, approve, publish, unpublish, remove, scan",
        description=("nm publicface status · home · actions · packs · list · public · show <id>\n"
                     "nm publicface draft <pack> --title T --text C\n"
                     "nm publicface approve|publish <id> --approve · unpublish <id> · remove <id>\n"
                     "nm publicface scan <text> · list --limit N --offset N\n"
                     "The console twin of /publicface, over the same brain tool. "
                     "Publishing needs --approve (the owner's explicit approval) "
                     "and no private-data markers. status probes whether the "
                     "API server actually serves /p/ right now."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    publicface_p.add_argument("publicface_action", nargs="?", default="list",
                              help="gate action (default list)")
    publicface_p.add_argument("publicface_target", nargs="?", default="",
                              help="page id/prefix, pack (draft), or text (scan)")
    publicface_p.add_argument("--title", default="",
                              help="page title (draft)")
    publicface_p.add_argument("--text", default="",
                              help="page content (draft)")
    publicface_p.add_argument("--approve", action="store_true",
                              help="approve: the owner's explicit approval")
    publicface_p.add_argument("--limit", dest="publicface_limit",
                              type=int, default=None,
                              help="list page size (default: whole list)")
    publicface_p.add_argument("--offset", dest="publicface_offset",
                              type=int, default=None,
                              help="list offset (default 0)")
    publicface_p.add_argument("--json", action="store_true",
                              help="emit JSON instead of prose")


def _build_cmd_pulses_35(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: pulses."""
    pulses_p = sub.add_parser("pulses", aliases=CLI_ALIASES["pulses"],
        help="pulse timezone anchor: status, confirm, drift, fire, adopt",
        description=("nm pulses status · confirm · drift · fire [slot|HH:MM] · adopt\n"
                     "The console twin of the pulses brain tool — the anchor "
                     "behind the morning pulse. ('nm pulse' is the pipeline itself.)"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    pulses_p.add_argument("pulses_action", nargs="?", default="status",
                          help="anchor action (default status)")
    pulses_p.add_argument("pulses_target", nargs="?", default="",
                          help="slot name or HH:MM (fire)")
    pulses_p.add_argument("--json", action="store_true",
                          help="emit JSON instead of prose")


def _build_cmd_queue_36(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: queue."""
    queue = sub.add_parser("queue", aliases=CLI_ALIASES["queue"],
                           help="inspect the durable work queue")
    queue.add_argument("--topic", default="")


def _build_cmd_sent_37(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: sent."""
    sent_cmd = sub.add_parser("sent", aliases=CLI_ALIASES["sent"],
                              help="show chat delivery receipts from the durable outbox")
    sent_cmd.add_argument("--to", default="",
                          help="chat to filter (platform:chat_id, or bare chat id)")
    sent_cmd.add_argument("--since", default="24h",
                          help="how far back: 30m, 1h, 7d, ISO date/datetime, or epoch")
    sent_cmd.add_argument("--limit", type=int, default=50)
    sent_cmd.add_argument("--json", action="store_true",
                          help="emit JSON instead of prose")


def _build_cmd_commands_38(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: commands."""
    commands = sub.add_parser("commands", aliases=CLI_ALIASES["commands"], help="list available commands")
    commands.add_argument("filter", nargs="*", default=[],
                          help="group/name filter, or words for an intent search")
    commands.add_argument("--json", action="store_true", help="Output as JSON")
    commands.add_argument("--parity", action="store_true",
                          help="audit CLI vs chat vs brain-tool parity "
                               "(counts, overlap, named gaps)")


def _build_cmd_status_39(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: status."""
    status_p = sub.add_parser(
        "status",
        aliases=CLI_ALIASES["status"],
        help="system health snapshot — real numbers, fast, honest gaps",
        description=("nm status [--json]\n"
                     "One screen: version/profile, database, queue, missions,\n"
                     "memory, proactive delivery, power mode.\n"
                     "Every section is a bounded local query; a subsystem that\n"
                     "cannot be read prints 'unavailable' instead of fake zeros."),
    )
    status_p.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_sysprofile_40(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: sysprofile."""
    sysprofile_p = sub.add_parser(
        "sysprofile",
        aliases=CLI_ALIASES["sysprofile"],
        help="live system profile — what Devon sees on this machine",
        description=("nm sysprofile [--json|--line|--gaps|--refresh]\n"
                     "One screen: detected kind vs config pin, OS/distro, "
                     "CPU model, RAM, disks + SMART, host uptime, "
                     "hostname + interfaces + public IP + resolvers, "
                     "battery/thermal, GPU, antivirus.\n"
                     "Gaps are named honestly, never faked."),
    )
    sysprofile_p.add_argument("--json", action="store_true",
                              help="Output as JSON")
    sysprofile_p.add_argument("--line", action="store_true",
                              help="print only the one-line summary")
    sysprofile_p.add_argument("--gaps", action="store_true",
                              help="print only the honest gaps")
    sysprofile_p.add_argument("--health", action="store_true",
                              help="department health/metrics/learning, no scan")
    sysprofile_p.add_argument("--refresh", action="store_true",
                              help="re-detect against the live watcher and "
                                   "name what changed")


def _build_cmd_session_41(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: session."""
    session_p = sub.add_parser(
        "session",
        aliases=CLI_ALIASES["session"],
        help="OS sessions: one session per chat, across all surfaces",
        description=("nm session list [--json]\n"
                     "nm session show <id> [--json]\n"
                     "nm session end <id>\n"
                     "Every surface (Telegram, WhatsApp, Discord, CLI) attaches\n"
                     "to one OS Session per chat — memory, persona, and gating\n"
                     "are keyed off the session, not the platform."),
    )
    session_p.add_argument("task", nargs="*", default=[],
                           help="verb and arguments (list|show|end)")
    session_p.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_chat_42(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: chat."""
    chat_p = sub.add_parser(
        "chat",
        aliases=CLI_ALIASES["chat"],
        help="Conversation surfaces: capabilities, setup checks, outbox",
        description=("nm chat platforms [--json]\n"
                     "nm chat doctor [--json]\n"
                     "nm chat outbox [clear]\n"
                     "Read side of the chat layer: what each platform can do,\n"
                     "whether it is set up right, and what WhatsApp sends are\n"
                     "queued from a bridge outage. Personal gating stays\n"
                     "enforced by the runtime; nothing here weakens it."),
    )
    chat_p.add_argument("task", nargs="*", default=[],
                        help="verb and arguments (platforms|doctor|outbox)")
    chat_p.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_mind_43(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: mind."""
    mind_p = sub.add_parser(
        "mind",
        aliases=CLI_ALIASES["mind"],
        help="the core mind: pending clarifications, recent jobs, router calls",
        description=("nm mind [status] [--json]\n"
                     "Inspect CoreMind's persisted state: open clarification\n"
                     "questions, recent routed jobs with outcomes, the last\n"
                     "objective. Router call counts and the last plan_error are\n"
                     "per-process / in-memory only — the CLI reports them as\n"
                     "unavailable rather than inventing numbers."),
    )
    mind_p.add_argument("action", nargs="?", default="status",
                        choices=["status"],
                        help="Action to perform")
    mind_p.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_zip_44(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: zip."""
    zip_cmd = sub.add_parser("zip", aliases=CLI_ALIASES["zip"], help="create and manage zip archives")
    zip_cmd.add_argument("action", nargs="?", default="list")
    zip_cmd.add_argument("path", nargs="?", default="")
    zip_cmd.add_argument("--dest", default="")


def _build_cmd_file_45(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: file."""
    file_cmd = sub.add_parser("file", aliases=CLI_ALIASES["file"],
        help="the file class: info, shelve, pack, unpack, send, ingest, exhibit",
        description=("nm file — the file class from the console\n"
                     "nm file [shelves] | info <ref> | list [shelf] | shelve <ref> [shelf]\n"
                     "nm file pack <ref...> --dest <pack> [--title T] [--fmt zip|tar.gz]\n"
                     "nm file unpack <pack> [--shelf S] [--dest DIR] | packinfo <pack>\n"
                     "nm file send <ref> <platform> <chat> [caption] | ingest <ref> | exhibit [shelf]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    file_cmd.add_argument("task", nargs="*", default=[], help="verb and arguments")
    file_cmd.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_deliver_46(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: deliver."""
    deliver_cmd = sub.add_parser("deliver", aliases=CLI_ALIASES["deliver"],
                                 help="create-and-deliver flows: generate -> zip -> send")
    dsub = deliver_cmd.add_subparsers(dest="deliver_action")
    d_report = dsub.add_parser(
        "report",
        help="generate a styled report, zip it, optionally send it to a chat")
    d_report.add_argument("topic", help="what the report is about")
    d_report.add_argument(
        "--section", action="append", default=[], metavar="TITLE::BODY",
        help="one report section as 'Title::markdown body' (repeatable)")
    d_report.add_argument("--title", default="",
                          help="report title (defaults to the topic)")
    d_report.add_argument(
        "--to", default="", metavar="platform:chat",
        help="send the zip to this chat, e.g. telegram:123456 "
             "(omit to only build the report)")
    d_report.add_argument("--platform", default="",
                          help="platform when --to is a bare chat id")
    d_report.add_argument("--no-pdf", action="store_true",
                          help="skip the PDF artifact (HTML only)")
    d_report.add_argument("--json", action="store_true", help="Output as JSON")
    d_send = dsub.add_parser(
        "send",
        help="resend an already-built report zip to a chat")
    d_send.add_argument(
        "path", help="path to the report .zip from a previous build")
    d_send.add_argument(
        "--to", default="", metavar="platform:chat",
        help="send the zip to this chat, e.g. telegram:123456")
    d_send.add_argument("--platform", default="",
                        help="platform when --to is a bare chat id")
    d_send.add_argument("--caption", default="",
                        help="caption for the sent archive")
    d_send.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_autonomy_47(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: autonomy."""
    autonomy = sub.add_parser("autonomy", aliases=CLI_ALIASES["autonomy"], help="Manage autonomous agent operations")
    autonomy.add_argument("action", nargs="?", default="status",
                         choices=["status", "tick", "report", "enable", "disable", "budget", "on", "off", "ledger", "why", "why_last", "why_list", "ladder", "specialists", "capabilities", "preemptions", "usage", "usage_rate", "rhythm", "store", "qa", "health", "metrics", "learning", "sizing", "department", "power", "actions", "help"],
                         help="Action to perform")
    autonomy.add_argument("--json", action="store_true", help="Output as JSON")
    autonomy.add_argument("--cap", default="",
                          help="set the daily model-call cap (budget action; persisted)")
    autonomy.add_argument("--unlimited", action="store_true",
                          help="lift the daily model-call cap (budget action)")
    autonomy.add_argument("--system", default="",
                          help="ledger action: only this system (scheduler|mission|trigger|cognition|pulse|autonomy)")
    autonomy.add_argument("--limit", default="20",
                          help="ledger action: max entries (default 20)")
    autonomy.add_argument("--summary", action="store_true",
                          help="ledger action: per-system rollup instead of entries")
    autonomy.add_argument("--window", default="24",
                          help="ledger action: summary window in hours (default 24)")


def _build_cmd_cognition_48(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: cognition."""
    cognition = sub.add_parser(
        "cognition", aliases=CLI_ALIASES["cognition"],
        help="Inspect Devon's cognition: failures, calibration, "
             "thresholds, trajectories, thinking, lessons, proposals")
    cognition.add_argument(
        "action", nargs="?", default="overview",
        choices=["overview", "failures", "calibration", "thresholds",
                 "trajectories", "thinking", "abstention", "lessons",
                 "proposals", "distill", "status", "actions", "help",
                 "specialists", "capabilities", "catalog", "clusters",
                 "trend", "rank", "recommend", "strategies", "strategy",
                 "department", "health", "metrics", "learning", "qa",
                 "store", "doctor", "calibration_records"],
        help="Surface to show (default overview)")
    cognition.add_argument("--limit", default="",
                           help="max rows to show")
    cognition.add_argument("--task-kind", default="",
                           help="task slice (trajectories/calibration)")
    cognition.add_argument("--candidates", default="",
                           help="comma list for rank/recommend")
    cognition.add_argument("--approve", default="",
                           help="proposals: approve proposal N / cluster key")
    cognition.add_argument("--json", action="store_true",
                           help="Output as JSON")


def _build_cmd_why_49(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: why."""
    why = sub.add_parser("why", help="explain an autonomous firing "
                                     "(autonomy why-store); 'run' runs "
                                     "due unified work once")
    why.add_argument("firing", nargs="*", default=[],
                     help="a firing id, or 'run'")
    why.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_agency_50(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: agency."""
    agency = sub.add_parser(
        "agency", help="agency systems: status/initiatives/views/"
                       "readiness/run-shift (separate core/expansion "
                       "allowances)")
    agency.add_argument("action", nargs="?", default="status",
                        choices=["status", "initiatives", "views",
                                 "readiness", "run-shift"],
                        help="Action to perform")
    agency.add_argument("--json", action="store_true",
                        help="Output as JSON")


def _build_cmd_goal_51(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: goal."""
    goal = sub.add_parser("goal", aliases=CLI_ALIASES["goal"], help="Create and manage goals")
    goal.add_argument("action", nargs="?", default="list",
                     choices=["list", "create", "get", "update", "delete", "replan",
                              "depends", "next", "priority", "advance", "adapt",
                              "tick", "status", "spawn", "complete", "pause", "resume",
                              "reflect"],
                     help="Action to perform")
    goal.add_argument("arg", nargs="?", default="",
                     help="goal title (create) or goal id (most actions)")
    goal.add_argument("arg2", nargs="?", default="",
                     help="second operand: dependency id (depends), value (priority)")
    goal.add_argument("--id", default="", help="Goal ID (alternative to positional)")
    goal.add_argument("--title", default="", help="Goal title")
    goal.add_argument("--description", default="", help="Goal description")
    goal.add_argument("--priority", default="", help="Goal priority (int)")
    goal.add_argument("--project", action="store_true",
                      help="spawn the autonomous project cascade for this goal")
    goal.add_argument("--remove", action="store_true",
                      help="remove the dependency (depends action)")
    goal.add_argument("--reason", default="", help="why to adapt (adapt action)")
    goal.add_argument("--status", dest="filter_status", default="",
                      help="filter list by status")
    goal.add_argument("--limit", default="20", help="max rows to list")
    goal.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_idea_52(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: idea."""
    idea = sub.add_parser("idea", aliases=CLI_ALIASES["idea"],
                          help="Capture and manage ideas")
    idea.add_argument("action", nargs="?", default="list",
                      choices=["list", "create", "get", "update", "dismiss",
                               "promote", "develop", "delete", "search", "stats"],
                      help="Action to perform")
    idea.add_argument("arg", nargs="?", default="",
                      help="idea title (create), idea id (most actions), query (search)")
    idea.add_argument("--id", default="", help="Idea ID (alternative to positional)")
    idea.add_argument("--title", default="", help="Idea title")
    idea.add_argument("--description", default="", help="Idea description")
    idea.add_argument("--tags", default="",
                      help="Comma-separated tags (create/update, or filter for list)")
    idea.add_argument("--source", default="", help="Where the idea came from")
    idea.add_argument("--reason", default="", help="why to dismiss (dismiss action)")
    idea.add_argument("--exit", dest="exit_override", default="",
                      help="develop exit: goal|draft|mission|park (default: the verdict policy decides)")
    idea.add_argument("--class", dest="goal_class", default="",
                      help="goal class to file a promotion under (develop action)")
    idea.add_argument("--trigger", default="",
                      help="revival trigger in words (develop action, park exit)")
    idea.add_argument("--status", dest="filter_status", default="",
                      help="filter list by status")
    idea.add_argument("--limit", default="20", help="max rows to list")
    idea.add_argument("--user", default="owner", help="user id for idea storage")
    idea.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_goals_53(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: goals."""
    goals = sub.add_parser("goals", aliases=CLI_ALIASES["goals"],
                           help="Goal classes: board, briefing, review, "
                                "create/re-file goals by domain class")
    goals.add_argument("action", nargs="?", default="list",
                       choices=["list", "board", "briefing", "review",
                                "focus", "progress", "add", "class",
                                "classes", "checkin", "checkins",
                                "milestones", "status", "actions",
                                "search", "show", "complete",
                                "health", "audit", "due", "history",
                                "pause", "resume", "archive",
                                "unarchive", "abandon", "delete"],
                       help="Action to perform")
    goals.add_argument("arg", nargs="?", default="",
                       help="class (list), goal ref (progress/class/checkin/milestones), "
                            "title (add), sub-action (classes: add|remove)")
    goals.add_argument("arg2", nargs="?", default="",
                       help="class id (class action; classes add/remove)")
    goals.add_argument("--title", default="", help="Goal title (add)")
    goals.add_argument("--class", dest="goal_class", default="",
                       help="Goal class id (add)")
    goals.add_argument("--progress", default="",
                       help="Progress percent 0-100 (checkin)")
    goals.add_argument("--note", default="", help="Check-in note (checkin)")
    goals.add_argument("--user", default="owner",
                       help="user id for goal storage")
    goals.add_argument("--query", default="",
                       help="Search words (search/actions)")
    goals.add_argument("--limit", default="",
                       help="Max rows per page (paged verbs)")
    goals.add_argument("--offset", default="",
                       help="Page offset (paged verbs)")
    goals.add_argument("--confirm", action="store_true",
                       help="Required for delete")
    goals.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_mission_54(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: mission."""
    mission = sub.add_parser("mission", aliases=CLI_ALIASES["mission"],
                             help="Mission control and planning")
    mission.add_argument("action", nargs="?", default="plan",
                        choices=["plan", "next", "status", "health",
                                 "replay", "redrive"],
                        help="Action to perform")
    mission.add_argument("--json", action="store_true", help="Output as JSON")
    mission.add_argument("--mission", default="",
                        help="mission id for the replay/redrive actions "
                             "(prefix ok when unambiguous)")
    mission.add_argument("--confirm", action="store_true",
                        help="required for redrive: actually create the new mission")


def _build_cmd_skill_55(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: skill."""
    skill = sub.add_parser("skill", aliases=CLI_ALIASES["skill"],
                           help="Executable skill packages: "
                                "list/install/enable/disable/run/benchmark/compile/compiled "
                                "(library/create/show/delete/prune/restore/stats "
                                "= knowledge-skill library)")
    skill.add_argument("action", nargs="?", default="list",
                      choices=["list", "install", "enable", "disable", "run",
                               "benchmark", "compile", "compiled", "library", "create", "show",
                               "delete", "prune", "restore", "stats",
                               "get", "dry-run", "pin", "versions", "diff", "verify",
                               "export", "import", "uninstall", "search", "recommend",
                               "tickets", "resolve-ticket", "scaffold", "validate",
                               "status", "retire-compiled"],
                      help="Action to perform")
    skill.add_argument("name", nargs="?", default="",
                       help="skill name (run/enable/disable/benchmark, "
                            "create/show/delete/restore)")
    skill.add_argument("--description", default="",
                       help="create: one-line description")
    skill.add_argument("--body", default="",
                       help="create: skill body text (prefix with @ to read from a file)")
    skill.add_argument("--kind", default="strategy",
                       help="create: skill kind")
    skill.add_argument("--tags", default="",
                       help="create: comma-separated tags")
    skill.add_argument("--pruned", action="store_true",
                       help="library list: include pruned (quarantined) skills")
    skill.add_argument("--manifest", default="",
                       help="install: manifest JSON file path, @path, or inline JSON")
    skill.add_argument("--input", default="",
                       help="run: JSON object of skill inputs")
    skill.add_argument("--version", default="",
                       help="run/compile: execute/compile a specific installed version")
    skill.add_argument("--min-runs", type=int, default=20,
                       help="compile: bench runs required (default 20)")
    skill.add_argument("--min-success-rate", type=float, default=0.95,
                       help="compile: bench success rate required (default 0.95)")
    skill.add_argument("--to-version", default="",
                       help="diff: second version to compare against")
    skill.add_argument("--tools", default="",
                       help="scaffold: comma-separated tool names for the chain")
    skill.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_control_56(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: control."""
    control = sub.add_parser("control",
                             help="Control plane: discover agents, route goals, govern MCP, OpenAPI-to-MCP, skills, receipts")
    control.add_argument("action", nargs="?", default="agents",
                         choices=["agents", "describe", "route", "mcp",
                                  "mcp-call", "openapi-import", "openapi-call",
                                  "skills", "receipts"],
                         help="Action to perform")
    control.add_argument("name", nargs="?", default="",
                         help="describe/skill name, or the route goal")
    control.add_argument("--kind", default="",
                         help="describe: tool | mcp | a2a | skill | role | mesh_node | job")
    control.add_argument("--goal", default="",
                         help="route: the goal in plain words")
    control.add_argument("--execute", action="store_true",
                         help="route: run the top allowed candidate")
    control.add_argument("--server", default="",
                         help="mcp-call: the MCP server name")
    control.add_argument("--tool", default="",
                         help="mcp-call/openapi-call: the tool name")
    control.add_argument("--args", default="",
                         help="JSON object of arguments")
    control.add_argument("--document", default="",
                         help="openapi: document file path, @path, or inline JSON")
    control.add_argument("--auth-env", default="",
                         help="openapi-call: env var holding the credential")
    control.add_argument("--limit", type=int, default=5,
                         help="receipts: how many to show")
    control.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_mcp_57(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: mcp."""
    mcp = sub.add_parser("mcp", aliases=CLI_ALIASES["mcp"],
                         help="MCP both ways: external servers (client) and Devon's own server")
    mcp.add_argument("action", nargs="?", default="status",
                     choices=["status", "list", "tools", "call",
                              "resources", "read", "prompts", "prompt",
                              "enable", "disable", "connect", "ping",
                              "close", "server", "serve"],
                     help="Action to perform")
    mcp.add_argument("server", nargs="?", default="",
                     help="MCP server name (or uri/tool by action)")
    mcp.add_argument("tool", nargs="?", default="",
                     help="tool/prompt name or resource uri")
    mcp.add_argument("--args", default="", help="JSON object of arguments")
    mcp.add_argument("--mode", default="",
                     choices=["", "standard", "full", "memory"],
                     help="serve: boot depth")
    mcp.add_argument("--principal", default="",
                     choices=["", "local", "owner", "token"],
                     help="serve: principal grant")
    mcp.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_project_58(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: project."""
    project = sub.add_parser("project", aliases=CLI_ALIASES["project"],
                             help="Manage projects")
    project.add_argument("action", nargs="?", default="list",
                        choices=["list", "create", "get", "update", "delete",
                                 "heal", "replan", "status", "plan", "run", "advance",
                                 "audit", "integrity"],
                        help="Action to perform")
    project.add_argument("title", nargs="?", default="", help="Project title (or id for other actions)")
    project.add_argument("description", nargs="?", default="", help="Project objective")
    project.add_argument("--id", default="", help="Project ID (alternative to positional)")
    project.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_kg_59(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: kg."""
    kg = sub.add_parser("kg", help="Knowledge graph operations")
    kg.add_argument("action", nargs="?", default="stats",
                    choices=["stats", "consolidate", "communities", "top",
                             "decay"],
                    help="Action to perform")
    kg.add_argument("--limit", default="10", help="rows to show (top/communities)")
    kg.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_simulate_60(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: simulate."""
    sim = sub.add_parser("simulate", aliases=CLI_ALIASES["simulate"],
                         help="Sandbox simulator: dry-run, run, compare, risk-classify commands")
    sim_sub = sim.add_subparsers(dest="simulate_action", required=True)
    sim_dry = sim_sub.add_parser("dry-run", help="preview what a command would do (executes nothing)")
    sim_dry.add_argument("cmd", help="shell command to preview")
    sim_run = sim_sub.add_parser("run", help="execute a command in the sandbox")
    sim_run.add_argument("cmd", help="shell command to run")
    sim_run.add_argument("--confirm", action="store_true",
                         help="allow high-risk commands")
    sim_run.add_argument("--timeout", type=float, default=120.0,
                         help="execution timeout in seconds")
    sim_cmp = sim_sub.add_parser("compare", help="run two commands in separate sandboxes and compare")
    sim_cmp.add_argument("command_a", help="first candidate command")
    sim_cmp.add_argument("command_b", help="second candidate command")
    sim_risk = sim_sub.add_parser("risk", help="classify a command's risk without running it")
    sim_risk.add_argument("cmd", help="shell command to classify")
    for _sp in (sim_dry, sim_run, sim_cmp, sim_risk):
        _sp.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_research_loop_61(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: research-loop."""
    rl = sub.add_parser("research-loop", aliases=CLI_ALIASES["research-loop"],
                        help="always-on research loop: status, tick, topics")
    rl.add_argument("action", nargs="?", default="status",
                    choices=["status", "tick", "run", "ensure", "enable",
                             "disable", "topics", "set_topics"],
                    help="Action to perform")
    rl.add_argument("topic", nargs="?", default="",
                    help="run: single topic to research right now")
    rl.add_argument("--topics", default="",
                    help="set_topics: comma-separated topic list")
    rl.add_argument("--max-topics", type=int, default=0,
                    help="tick: max topics per cycle (default: loop default)")
    rl.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_arena_research_62(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: arena-research."""
    ar = sub.add_parser("arena-research", aliases=CLI_ALIASES["arena-research"],
                        help="arena researcher: Devon surveying herself — status, tick, survey, proposals")
    ar.add_argument("action", nargs="?", default="status",
                    choices=["status", "tick", "survey", "proposals",
                             "ensure", "enable", "disable"],
                    help="Action to perform")
    ar.add_argument("--max-proposals", type=int, default=0,
                    help="tick: max proposals filed per cycle (default: organ default)")
    ar.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_code_63(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: code."""
    code = sub.add_parser("code", aliases=CLI_ALIASES["code"],
        help="Coding agent: run a task, review diffs, run tests",
        description=("nm code \"<task>\" [--file F] [--accept CMD] [--max-iters N] [--root DIR]\n"
                     "nm code review [ref] [--root DIR]\n"
                     "nm code test [--changed] [--root DIR]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    code.add_argument("task", nargs="*", default=[],
                      help='task to run, or "review [ref]" / "test"')
    code.add_argument("--file", default="main.py", help="target file for the task")
    code.add_argument("--accept", default="",
                      help="acceptance command (default: python3 <file>)")
    code.add_argument("--max-iters", type=int, default=5, help="max draft iterations")
    code.add_argument("--root", default=".", help="project root the agent works in")
    code.add_argument("--changed", action="store_true",
                      help="with test: only run tests for changed files")
    code.add_argument("--json", action="store_true", help="Output as JSON")
    code.add_argument("--plan-mode", default="auto",
                      choices=["auto", "always", "never"],
                      help="plan approval gate: auto (complex plans pause), "
                           "always, never (default: auto)")


def _build_cmd_graph_64(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: graph."""
    graph = sub.add_parser("graph", aliases=CLI_ALIASES["graph"],
        help="Queryable code graph: build, who-calls, calls, where, owner, search",
        description=("nm graph build [--root DIR] [--force]\n"
                     "nm graph status [--root DIR]\n"
                     "nm graph who-calls <name> [--root DIR]\n"
                     "nm graph calls <name> [--root DIR]\n"
                     "nm graph where <name> [--root DIR]\n"
                     "nm graph owner <path> [--root DIR]\n"
                     "nm graph search <query> [--root DIR] [--limit N]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    graph_sub = graph.add_subparsers(dest="graph_action", required=True)
    def _graph_common(sub_p: argparse.ArgumentParser, *,
                      limit: bool = False) -> None:
        # Common flags live on every subparser: argparse does not
        # inherit parent-parser arguments into subparsers.
        sub_p.add_argument("--root", default=".",
                           help="repo root to graph (default: .)")
        sub_p.add_argument("--json", action="store_true",
                           help="Output as JSON")
        if limit:
            sub_p.add_argument("--limit", type=int, default=20,
                               help="max rows (default: 20)")
    g_build = graph_sub.add_parser("build", help="build/rebuild the code graph")
    g_build.add_argument("--force", action="store_true",
                         help="re-parse every file, ignore fingerprints")
    _graph_common(g_build)
    g_status = graph_sub.add_parser("status", help="graph status")
    _graph_common(g_status)
    for verb, help_txt in (
            ("who-calls", "functions that call <name>"),
            ("calls", "what <name> calls"),
            ("where", "where <name> is defined"),
            ("owner", "what owns <path>")):
        sub_p = graph_sub.add_parser(verb, help=help_txt)
        sub_p.add_argument("name",
                           help="symbol name (owner: repo-relative path "
                                "or dotted module)")
        _graph_common(sub_p, limit=True)
    g_search = graph_sub.add_parser("search", help="search names + docstrings")
    g_search.add_argument("query", help="free-text query")
    _graph_common(g_search, limit=True)


def _build_cmd_fleet_65(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: fleet."""
    fleet = sub.add_parser("fleet", aliases=CLI_ALIASES["fleet"],
        help="Parallel coding-agent fleet: create, dispatch, board, review, approve",
        description=("nm fleet create --repo DIR [--name NAME] [--base REV]\n"
                     "nm fleet dispatch <fleet> \"<brief>\" [--key KEY] [--wait SECONDS]\n"
                     "nm fleet board <fleet>\n"
                     "nm fleet list\n"
                     "nm fleet review <task>\n"
                     "nm fleet approve <task>\n"
                     "nm fleet cleanup <fleet>"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    fleet_sub = fleet.add_subparsers(dest="fleet_action", required=True)
    f_create = fleet_sub.add_parser("create", help="create a fleet over a repo")
    f_create.add_argument("--repo", required=True,
                          help="repo the fleet works over")
    f_create.add_argument("--name", default="fleet", help="fleet name")
    f_create.add_argument("--base", default="",
                          help="base revision (default: HEAD)")
    f_create.add_argument("--json", action="store_true",
                          help="Output as JSON")
    f_dispatch = fleet_sub.add_parser(
        "dispatch", help="dispatch a coding brief as an isolated task")
    f_dispatch.add_argument("fleet", help="fleet id, id prefix, or name")
    f_dispatch.add_argument("brief", nargs="+", help="coding brief")
    f_dispatch.add_argument("--key", default="",
                            help="short task key (default: brief start)")
    f_dispatch.add_argument("--wait", type=float, default=0,
                            help="seconds to wait for the task to finish "
                                 "(0 = return at once)")
    f_dispatch.add_argument("--json", action="store_true",
                            help="Output as JSON")
    f_board = fleet_sub.add_parser("board", help="show the Kanban board")
    f_board.add_argument("fleet", help="fleet id, id prefix, or name")
    f_board.add_argument("--json", action="store_true",
                         help="Output as JSON")
    f_list = fleet_sub.add_parser("list", help="list fleets")
    f_list.add_argument("--json", action="store_true",
                        help="Output as JSON")
    f_review = fleet_sub.add_parser("review", help="show a task's diff")
    f_review.add_argument("task", help="task id or id prefix")
    f_review.add_argument("--json", action="store_true",
                          help="Output as JSON")
    f_approve = fleet_sub.add_parser(
        "approve", help="merge a reviewed task into the repo")
    f_approve.add_argument("task", help="task id or id prefix")
    f_approve.add_argument("--json", action="store_true",
                           help="Output as JSON")
    f_cleanup = fleet_sub.add_parser(
        "cleanup", help="remove finished tasks' worktrees")
    f_cleanup.add_argument("fleet", help="fleet id, id prefix, or name")
    f_cleanup.add_argument("--json", action="store_true",
                           help="Output as JSON")


def _build_cmd_trace_66(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: trace."""
    trace = sub.add_parser("trace", aliases=CLI_ALIASES["trace"],
        help="Journal trace/replay view: list, show, replay one conversation",
        description=("nm trace list [--limit N] [--channel X] [--agent Y]\n"
                     "nm trace show <conversation-id> [--html [DIR]]\n"
                     "nm trace replay <conversation-id> [--max-spans N] "
                     "[--timeout S] [--allow-tools] [--tool-args JSON|FILE]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    trace_sub = trace.add_subparsers(dest="trace_action", required=True)
    def _trace_common(sub_p: argparse.ArgumentParser) -> None:
        # Common flags live on every subparser: argparse does not
        # inherit parent-parser arguments into subparsers.
        sub_p.add_argument("--json", action="store_true",
                           help="Output as JSON")
    t_list = trace_sub.add_parser("list", help="recent traces, newest first")
    t_list.add_argument("--limit", type=int, default=10,
                        help="max traces (default: 10)")
    t_list.add_argument("--channel", default="",
                        help="only this channel (default: all)")
    t_list.add_argument("--agent", default="",
                        help="only this agent (default: all)")
    _trace_common(t_list)
    t_show = trace_sub.add_parser("show", help="show one trace")
    t_show.add_argument("conversation_id", help="conversation id (the trace id)")
    t_show.add_argument("--html", nargs="?", const="", default=None,
                        help="also write the HTML page (optional: out dir)")
    _trace_common(t_show)
    t_replay = trace_sub.add_parser("replay", help="replay one trace")
    t_replay.add_argument("conversation_id", help="conversation id (the trace id)")
    t_replay.add_argument("--max-spans", type=int, default=50,
                          help="max spans replayed (default: 50)")
    t_replay.add_argument("--timeout", type=float, default=30.0,
                          help="seconds per span (default: 30)")
    t_replay.add_argument("--allow-tools", action="store_true",
                          help="permit read-only tool re-runs (needs --tool-args)")
    t_replay.add_argument("--tool-args", default="",
                          help="JSON object (or a JSON file) keyed by span id")
    _trace_common(t_replay)


def _build_cmd_prompt_67(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: prompt."""
    prompt = sub.add_parser("prompt", aliases=CLI_ALIASES["prompt"],
        help="Prompt compiler: compile a task's prompt from its graded journal",
        description=("nm prompt compile <task> [--game-id X --npc-id Y | --char-id Z] [--validate] [--timeout S]\n"
                     "nm prompt status [task]\n"
                     "nm prompt list\n"
                     "nm prompt show <task> [--version N]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    prompt_sub = prompt.add_subparsers(dest="prompt_action", required=True)
    def _prompt_common(sub_p: argparse.ArgumentParser) -> None:
        # Common flags live on every subparser: argparse does not
        # inherit parent-parser arguments into subparsers.
        sub_p.add_argument("--json", action="store_true",
                           help="Output as JSON")
    p_compile = prompt_sub.add_parser("compile", help="compile a task's prompt from its graded journal")
    p_compile.add_argument("task", help="task to compile (npc_dialogue | character_dialogue)")
    p_compile.add_argument("--game-id", default="",
                           help="npc_dialogue: the game id")
    p_compile.add_argument("--npc-id", default="",
                           help="npc_dialogue: the npc id")
    p_compile.add_argument("--char-id", default="",
                           help="character_dialogue: the character id")
    p_compile.add_argument("--validate", action="store_true",
                           help="run base vs compiled on held-out inputs through the model")
    p_compile.add_argument("--timeout", type=float, default=30.0,
                           help="seconds per validation run (default: 30)")
    _prompt_common(p_compile)
    p_status = prompt_sub.add_parser("status", help="status of the compiled prompts")
    p_status.add_argument("task", nargs="?", default="",
                          help="one task, or nothing for all of them")
    _prompt_common(p_status)
    p_list = prompt_sub.add_parser("list", help="compiled tasks + versions")
    _prompt_common(p_list)
    p_show = prompt_sub.add_parser("show", help="show one compiled prompt")
    p_show.add_argument("task", help="task to show")
    p_show.add_argument("--version", type=int, default=0,
                        help="version to show (default: latest)")
    _prompt_common(p_show)


def _build_cmd_media_68(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: media."""
    media = sub.add_parser("media", aliases=CLI_ALIASES["media"],
        help="Edit images and video from plain language",
        description=("nm media edit <file> \"<instruction>\" [--dry-run] [--wait]\n"
                     "nm media probe <file>\n"
                     "nm media jobs [--limit N]\n"
                     "nm media convert <file> <fmt>"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    media_sub = media.add_subparsers(dest="media_action", required=True)
    m_edit = media_sub.add_parser("edit", help="edit an image or video")
    m_edit.add_argument("file", help="image or video file (workspace-relative)")
    m_edit.add_argument("instruction", help="plain-language edit instruction")
    m_edit.add_argument("--dry-run", action="store_true",
                        help="show the planned op chain without executing")
    m_edit.add_argument("--wait", action="store_true",
                        help="with video: block until the background job finishes")
    m_edit.add_argument("--timeout", type=float, default=900.0,
                        help="seconds to wait with --wait (default 900)")
    m_edit.add_argument("--video", action="store_true",
                        help="force video handling regardless of extension")
    m_edit.add_argument("--image", action="store_true",
                        help="force image handling regardless of extension")
    m_edit.add_argument("--json", action="store_true", help="Output as JSON")
    m_probe = media_sub.add_parser("probe", help="probe an image or video file")
    m_probe.add_argument("file", help="file to probe (workspace-relative)")
    m_probe.add_argument("--json", action="store_true", help="Output as JSON")
    m_jobs = media_sub.add_parser("jobs", help="list recent media jobs")
    m_jobs.add_argument("--limit", type=int, default=20)
    m_jobs.add_argument("--json", action="store_true", help="Output as JSON")
    m_conv = media_sub.add_parser("convert", help="convert to another format")
    m_conv.add_argument("file", help="file to convert (workspace-relative)")
    m_conv.add_argument("fmt", help="target format: webp, png, mp4, ...")
    m_conv.add_argument("--wait", action="store_true",
                        help="with video: block until the background job finishes")
    m_conv.add_argument("--json", action="store_true", help="Output as JSON")
    m_craft = media_sub.add_parser(
        "craft", help="run a craft organ tool (anicraft/cadcraft/figcraft/designcraft/materialcraft/texturecraft/vectorcraft/soundcraft/craftfonts)")
    m_craft.add_argument("tool", nargs="?", default="",
                         help="craft tool or subpackage name; empty lists them")
    m_craft.add_argument("craft_action", nargs="?", default="parity",
                         help="tool action (default parity)")
    m_craft.add_argument("--json", action="store_true", help="Output as JSON")
    m_scene = media_sub.add_parser(
        "scene-intel",
        help="scene intelligence: highlight reel from a video file")
    m_scene.add_argument("scene_action", nargs="?", default="highlight",
                         help="highlight (default)")
    m_scene.add_argument("src", nargs="?", default="",
                         help="video file to cut a highlight reel from")
    m_scene.add_argument("--target", type=float, default=60.0,
                         help="reel length in seconds (default 60)")
    m_scene.add_argument("--json", action="store_true", help="Output as JSON")
    m_motion = media_sub.add_parser(
        "motion",
        help="motion studio products (montage/lyric_video/visualizer/"
             "slideshow/trailer/explainer) via the motion_studio tool")
    m_motion.add_argument("motion_action", nargs="?", default="status",
                          help="status|ledger|montage|lyric_video|"
                               "visualizer|slideshow|trailer|explainer")
    m_motion.add_argument("--clips", default="",
                          help="JSON list of clip paths (montage/trailer)")
    m_motion.add_argument("--images", default="",
                          help="JSON list of image paths (slideshow)")
    m_motion.add_argument("--scenes", default="",
                          help="JSON list of explainer scene dicts")
    m_motion.add_argument("--audio", default="", help="audio file")
    m_motion.add_argument("--lyrics", default="", help="lyrics text")
    m_motion.add_argument("--out", default="", help="output file")
    m_motion.add_argument("--preset", default="", help="style preset")
    m_motion.add_argument("--format", default="", help="9:16|16:9|1:1")
    m_motion.add_argument("--title", default="", help="title text")
    m_motion.add_argument("--tagline", default="", help="tagline text")
    m_motion.add_argument("--json", action="store_true", help="Output as JSON")
    m_artist = media_sub.add_parser(
        "artist",
        help="artist IDE: build the scene, then generate (ArtCraft port)",
        description=("nm media artist list | create <title> | show <id> | "
                     "status | compose <id> | generate <id> --prompt P | "
                     "video <id> [--narrate]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    _add_artist = _artist_action_parsers
    _add_artist(m_artist.add_subparsers(dest="artist_action",
                                        required=True))
    for _act, _help in (("status", "honest media standalone status: engines, backends, caps"),
                        ("engines", "list every media sub-engine"),
                        ("backends", "which media backends are present on this box"),
                        ("caps", "effective media write caps (unlimited default)")):
        _p = media_sub.add_parser(_act, help=_help)
        _p.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_artist_69(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: artist."""
    _add_artist = _artist_action_parsers
    artist = sub.add_parser("artist", aliases=CLI_ALIASES["artist"],
        help="Artist IDE: build the scene before generating (ArtCraft port)",
        description=("nm artist list | create <title> [--width W --height H] | "
                     "show <id> | status | layer <id> <kind> ... | pose <id> "
                     "<character> <pose> | camera <id> ... | location <id> "
                     "<name> | stage <id> <name> ... | shot <id> <name> ... | "
                     "compose <id> | generate <id> --prompt P | edit <id> "
                     "<image> <prompt> | cutout <id> <image> | upscale <id> "
                     "<image> | video <id> [--narrate] | delete <id>\n"
                     "Same surface as `nm media artist` and the /artist "
                     "chat verb — one brain tool underneath."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    _add_artist(artist.add_subparsers(dest="artist_action", required=True))


def _build_cmd_trendops_70(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: trendops."""
    trendops = sub.add_parser("trendops", aliases=CLI_ALIASES["trendops"],
        help="Trend-driven video editing: cut footage to a trend format",
        description=("nm trendops list [--root DIR]\n"
                     "nm trendops apply <format> <footage>... [--music <audio>] [--caption \"text\"] [--beats 1.0,2.0] [--out FILE]\n"
                     "nm trendops capture <url> [--name <slug>] [--niche X]\n"
                     "nm trendops propose [--limit N]\n"
                     "nm trendops get <slug>\n"
                     "nm trendops add --spec-file <json> | --spec '<json>'\n"
                     "nm trendops remove <slug>"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    trendops_sub = trendops.add_subparsers(dest="trendops_action",
                                           required=True)
    def _trendops_common(sub_p: argparse.ArgumentParser) -> None:
        sub_p.add_argument(
            "--root",
            help="TrendOps root (formats + renders; "
                 "default: ~/workspace/devon/.trendops)")
        sub_p.add_argument("--json", action="store_true",
                           help="Output as JSON")
    t_list = trendops_sub.add_parser(
        "list", aliases=["formats"], help="list live trend formats")
    _trendops_common(t_list)
    t_apply = trendops_sub.add_parser(
        "apply", help="cut footage to a format")
    t_apply.add_argument("format", help="trend format slug")
    t_apply.add_argument("footage", nargs="+",
                         help="footage file(s) to cut")
    t_apply.add_argument("--music", default="",
                         help="music file for beat detection")
    t_apply.add_argument("--caption", default="",
                         help="caption text for the cut")
    t_apply.add_argument("--beats", default="",
                         help="comma list of cut seconds, "
                              "e.g. 1.0,2.0,3.0")
    t_apply.add_argument("--out", default="",
                         help="output MP4 path (default: renders dir)")
    _trendops_common(t_apply)
    t_capture = trendops_sub.add_parser(
        "capture", help="catch a trending clip into a new format")
    t_capture.add_argument("url", help="trending clip URL")
    t_capture.add_argument("--name", default="",
                           help="slug for the new format")
    t_capture.add_argument("--niche", default="",
                           help="niche for the new format")
    _trendops_common(t_capture)
    t_propose = trendops_sub.add_parser(
        "propose", help="peaking formats, ranked")
    t_propose.add_argument("--limit", type=int, default=5,
                           help="how many proposals (default 5)")
    _trendops_common(t_propose)
    t_get = trendops_sub.add_parser("get", help="show one format")
    t_get.add_argument("slug", help="trend format slug")
    _trendops_common(t_get)
    t_add = trendops_sub.add_parser(
        "add", help="add a format from a JSON spec")
    t_add.add_argument("--spec", default="",
                       help="format spec as a JSON string")
    t_add.add_argument("--spec-file", default="",
                       help="path to a JSON file with the format spec")
    _trendops_common(t_add)
    t_remove = trendops_sub.add_parser("remove", help="drop a format")
    t_remove.add_argument("slug", help="trend format slug")
    _trendops_common(t_remove)


def _build_cmd_studio_71(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: studio."""
    studio = sub.add_parser("studio", aliases=CLI_ALIASES["studio"],
        help="Pro edit sessions: filters, grading, layers, AI edits, templates",
        description=("nm studio presets\n"
                     "nm studio filter <file> <preset> [--strength F]\n"
                     "nm studio grade <file> [--temperature N] [--tint N] "
                     "[--saturation F] [--contrast F] [--vignette F]\n"
                     "nm studio text <file> \"<text>\" [--position POS] [--size N]\n"
                     "nm studio ai <file> \"<instruction>\" [--strength F] "
                     "[--seed N] [--mask l,t,r,b] [--negative-prompt T] "
                     "[--steps N] [--guidance F] [--backend B] "
                     "[--width W] [--height H]\n"
                     "nm studio generate \"<prompt>\" [--seed N] "
                     "[--negative-prompt T] [--steps N] [--guidance F] "
                     "[--backend B] [--width W] [--height H] [--n N] "
                     "[--style S] [--aspect A] [--quality Q] [--out FILE]\n"
                     "nm studio img2img <file> \"<prompt>\" [--strength F] "
                     "[--seed N] [--style S] [--negative-prompt T] "
                     "[--steps N] [--guidance F] [--backend B]\n"
                     "nm studio inpaint <file> \"<prompt>\" --mask l,t,r,b "
                     "[--seed N] [--negative-prompt T] [--steps N] "
                     "[--guidance F] [--backend B]\n"
                     "nm studio outpaint <file> \"<prompt>\" "
                     "[--top N] [--right N] [--bottom N] [--left N] "
                     "[--seed N] [--backend B]\n"
                     "nm studio bg-remove <file> [--mode M] "
                     "[--chroma-color C] [--tolerance N]\n"
                     "nm studio upscale <file> [--scale F]\n"
                     "nm studio denoise <file> [--strength F] "
                     "[--method nlmeans|bilateral]\n"
                     "nm studio edges <file> [--low N] [--high N]\n"
                     "nm studio inpaint-cv <file> --mask l,t,r,b|MASKFILE "
                     "[--method telea|ns]\n"
                     "nm studio clone <file> --background BGFILE "
                     "[--x N --y N]\n"
                     "nm studio sharpen <file> [--amount F] [--sigma F]\n"
                     "nm studio cartoon <file>\n"
                     "nm studio sketch <file> [--sigma F]\n"
                     "nm studio perspective <file> "
                     "[--corners x1,y1;x2,y2;x3,y3;x4,y4]\n"
                     "nm studio grabcut <file> [--rect l,t,r,b] "
                     "[--background transparent|blur|white]\n"
                     "nm studio rescale <file> [--scale F] [--order N]\n"
                     "nm studio exposure <file> [--mode MODE] [--gamma F]\n"
                     "nm studio match-hist <file> --reference REFFILE\n"
                     "nm studio threshold <file> [--method M]\n"
                     "nm studio features <file> [--n N]\n"
                     "nm studio kmeans <file> [--k N]\n"
                     "nm studio deblur <file> [--psf N] [--method M]\n"
                     "nm studio superpixels <file> [--n N]\n"
                     "nm studio white-balance <file> [--method M]\n"
                     "nm studio autolevels <file> [--cutoff F]\n"
                     "nm studio color-transfer <file> --reference REFFILE\n"
                     "nm studio panorama <file> --images B.png [C.png ...]\n"
                     "nm studio backends\n"
                     "nm studio retouch <file> [--radius F] [--amount F]\n"
                     "nm studio tonemap <file> [--method M]\n"
                     "nm studio detail <file>\n"
                     "nm studio stylize <file>\n"
                     "nm studio clarity <file> [--amount F]\n"
                     "nm studio shadows <file>\n"
                     "nm studio dehaze <file>\n"
                     "nm studio seamcarve <file> --width W [--height H]\n"
                     "nm studio tiltshift <file>\n"
                     "nm studio selective <file> [--hue H]\n"
                     "nm studio split-tone <file>\n"
                     "nm studio curves <file> [--points P] [--channel C]\n"
                     "nm studio lut <file> --lut L.cube\n"
                     "nm studio bg-replace <file> --background BG\n"
                     "nm studio template <name> [--param k=v ...] [--wait]\n"
                     "nm studio project save <file> <project> --ops JSON\n"
                     "nm studio project render <project> [--wait]\n"
                     "nm studio project describe <project>\n"
                     "nm studio batch <dir> <project> [--pattern GLOB]\n"
                     "nm studio compare <file> --ops JSON [--mode MODE]\n"
                     "nm studio gen-status\n"
                     "nm studio vframes <file> [--timestamps T,.. | --interval S | --count N] [--width W]\n"
                     "nm studio vfilter <file> <filter> [--strength F]\n"
                     "nm studio vtimelapse <file> [--factor N]\n"
                     "nm studio vstabilize <file> [--smoothing N]\n"
                     "nm studio vhighlights <file> [--threshold F] [--min-gap S]\n"
                     "nm studio vthumb <file> [timestamp] [--width W]\n"
                     "nm studio vpreview <file> [--cols N] [--rows N]\n"
                     "nm studio vslowmo <file> [--factor N] [--method flow|blend]\n"
                     "nm studio vreverse <file>\n"
                     "nm studio vboomerang <file> [--start S] [--duration D]\n"
                     "nm studio vblurry <file> [--threshold F]\n"
                     "nm studio vheatmap <file>\n"
                     "nm studio vsplit <file> [--threshold F]\n"
                     "nm studio vkenburns <img> [--duration S] [--zoom-from F] [--zoom-to F]\n"
                     "nm studio vslideshow <img...> [--duration-each S] [--transition T]\n"
                     "nm studio vchroma <file> <background> [--color C]\n"
                     "nm studio vpip <main> <overlay> [--position P] [--scale F]\n"
                     "nm studio vfreeze <file> [timestamp] [--duration S]\n"
                     "nm studio vdenoise <file> [--strength F]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    studio_sub = studio.add_subparsers(dest="studio_action", required=True)
    def _s_json(p):
        p.add_argument("--json", action="store_true", help="Output as JSON")
    s_presets = studio_sub.add_parser("presets", help="list studio presets")
    _s_json(s_presets)
    s_filter = studio_sub.add_parser("filter", help="apply a filter preset")
    s_filter.add_argument("file", help="image file (workspace-relative)")
    s_filter.add_argument("preset", help="filter preset name")
    s_filter.add_argument("--strength", type=float, default=1.0)
    _s_json(s_filter)
    s_grade = studio_sub.add_parser("grade", help="color grade an image")
    s_grade.add_argument("file", help="image file (workspace-relative)")
    s_grade.add_argument("--temperature", type=float, default=0.0)
    s_grade.add_argument("--tint", type=float, default=0.0)
    s_grade.add_argument("--saturation", type=float, default=1.0)
    s_grade.add_argument("--contrast", type=float, default=1.0)
    s_grade.add_argument("--vignette", type=float, default=0.0)
    _s_json(s_grade)
    s_text = studio_sub.add_parser("text", help="add pro text to an image")
    s_text.add_argument("file", help="image file (workspace-relative)")
    s_text.add_argument("text", help="the text to render")
    s_text.add_argument("--position", default="bottom")
    s_text.add_argument("--size", type=int, default=64)
    s_text.add_argument("--color", default="white")
    _s_json(s_text)
    s_ai = studio_sub.add_parser("ai", help="AI instruction edit "
                                 "('make it sunset')")
    s_ai.add_argument("file", help="image file (workspace-relative)")
    s_ai.add_argument("instruction", help="natural-language edit instruction")
    s_ai.add_argument("--strength", type=float, default=0.75)
    s_ai.add_argument("--seed", type=int, default=None)
    s_ai.add_argument("--mask", default=None,
                      help="region as l,t,r,b (or omit for full image)")
    s_ai.add_argument("--negative-prompt", default=None,
                      help="negative prompt (what to avoid)")
    s_ai.add_argument("--steps", type=int, default=None,
                      help="inference steps")
    s_ai.add_argument("--guidance", type=float, default=None,
                      help="guidance scale")
    s_ai.add_argument("--backend", default=None,
                      help="hf|diffusers|comfy|leonardo|stability_ai|nano_banana|auto (default auto)")
    s_ai.add_argument("--width", type=int, default=None,
                      help="output width")
    s_ai.add_argument("--height", type=int, default=None,
                      help="output height")
    _s_json(s_ai)
    s_gen = studio_sub.add_parser("generate", help="text-to-image "
                                  "('a sunset over mountains')")
    s_gen.add_argument("prompt", help="text prompt for generation")
    s_gen.add_argument("--seed", type=int, default=None)
    s_gen.add_argument("--negative-prompt", default=None,
                       help="negative prompt (what to avoid)")
    s_gen.add_argument("--steps", type=int, default=None,
                       help="inference steps")
    s_gen.add_argument("--guidance", type=float, default=None,
                       help="guidance scale")
    s_gen.add_argument("--backend", default=None,
                       help="hf|diffusers|comfy|leonardo|stability_ai|nano_banana|auto (default auto)")
    s_gen.add_argument("--width", type=int, default=None,
                       help="output width")
    s_gen.add_argument("--height", type=int, default=None,
                       help="output height")
    s_gen.add_argument("--n", type=int, default=1,
                       help="number of images to generate")
    s_gen.add_argument("--style", default=None,
                       help="style preset: photorealistic|cinematic|anime|"
                            "digital-art|oil-painting|watercolor|cyberpunk|"
                            "3d-render|pixel-art|sketch|portrait|product")
    s_gen.add_argument("--aspect", default=None,
                       help="aspect ratio: 1:1|16:9|9:16|4:3|3:2|21:9")
    s_gen.add_argument("--quality", default=None,
                       help="quality: draft|standard|ultra")
    s_gen.add_argument("--out", default=None,
                       help="output file (workspace-relative)")
    _s_json(s_gen)
    s_i2i = studio_sub.add_parser("img2img", help="image-to-image: restyle "
                                  "or make variations of an image")
    s_i2i.add_argument("file", help="source image (workspace-relative)")
    s_i2i.add_argument("prompt", help="prompt describing the new look")
    s_i2i.add_argument("--strength", type=float, default=0.6,
                       help="0=near-copy … 1=near-total regen (default 0.6)")
    s_i2i.add_argument("--seed", type=int, default=None)
    s_i2i.add_argument("--style", default=None,
                       help="style preset (see generate --help)")
    s_i2i.add_argument("--negative-prompt", default=None)
    s_i2i.add_argument("--steps", type=int, default=None)
    s_i2i.add_argument("--guidance", type=float, default=None)
    s_i2i.add_argument("--backend", default=None)
    _s_json(s_i2i)
    s_inp = studio_sub.add_parser("inpaint", help="regenerate a masked "
                                  "region via prompt")
    s_inp.add_argument("file", help="source image (workspace-relative)")
    s_inp.add_argument("prompt", help="prompt for the masked region")
    s_inp.add_argument("--mask", required=True,
                       help="region as l,t,r,b (required)")
    s_inp.add_argument("--seed", type=int, default=None)
    s_inp.add_argument("--negative-prompt", default=None)
    s_inp.add_argument("--steps", type=int, default=None)
    s_inp.add_argument("--guidance", type=float, default=None)
    s_inp.add_argument("--backend", default=None)
    _s_json(s_inp)
    s_outp = studio_sub.add_parser("outpaint", help="extend the canvas and "
                                   "AI-fill the new border")
    s_outp.add_argument("file", help="source image (workspace-relative)")
    s_outp.add_argument("prompt", help="prompt for the new region")
    s_outp.add_argument("--top", type=int, default=0)
    s_outp.add_argument("--right", type=int, default=0)
    s_outp.add_argument("--bottom", type=int, default=0)
    s_outp.add_argument("--left", type=int, default=0)
    s_outp.add_argument("--seed", type=int, default=None)
    s_outp.add_argument("--negative-prompt", default=None)
    s_outp.add_argument("--steps", type=int, default=None)
    s_outp.add_argument("--guidance", type=float, default=None)
    s_outp.add_argument("--backend", default=None)
    _s_json(s_outp)
    s_bg = studio_sub.add_parser("bg-remove", help="remove image background "
                                 " (-> transparent PNG)")
    s_bg.add_argument("file", help="source image (workspace-relative)")
    s_bg.add_argument("--mode", default="auto",
                      help="auto|rembg|chroma (default auto)")
    s_bg.add_argument("--chroma-color", default=None,
                      help="chroma key color (name/hex), default: corners")
    s_bg.add_argument("--tolerance", type=int, default=40)
    _s_json(s_bg)
    s_layer = studio_sub.add_parser(
        "layer", help="Photoshop-style layer stack: new/add/list/flatten",
        description="nm studio layer new 1920 1080 --bg white --stack s.json\n"
                    "nm studio layer add-image s.json photo.png --blend multiply --opacity 0.8\n"
                    "nm studio layer add-text s.json \"Hello\" --size 96 --color white\n"
                    "nm studio layer list s.json\n"
                    "nm studio layer flatten s.json --out final.png",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    layer_sub = s_layer.add_subparsers(dest="layer_action", required=True)
    l_new = layer_sub.add_parser("new", help="new empty layer stack")
    l_new.add_argument("width", type=int)
    l_new.add_argument("height", type=int)
    l_new.add_argument("--bg", default="white", help="canvas color")
    l_new.add_argument("--stack", required=True, help="stack JSON file")
    _s_json(l_new)
    l_ai = layer_sub.add_parser("add-image", help="add an image layer")
    l_ai.add_argument("stack", help="stack JSON file")
    l_ai.add_argument("image", help="image file (workspace-relative)")
    l_ai.add_argument("--name", default=None)
    l_ai.add_argument("--opacity", type=float, default=1.0)
    l_ai.add_argument("--blend", default="normal")
    l_ai.add_argument("--position", default=None,
                      help="x,y pixels (default 0,0)")
    l_ai.add_argument("--scale", type=float, default=None)
    _s_json(l_ai)
    l_at = layer_sub.add_parser("add-text", help="add a text layer")
    l_at.add_argument("stack", help="stack JSON file")
    l_at.add_argument("text", help="the text to render")
    l_at.add_argument("--name", default=None)
    l_at.add_argument("--size", type=int, default=64)
    l_at.add_argument("--color", default="white")
    l_at.add_argument("--position", default="center")
    l_at.add_argument("--opacity", type=float, default=1.0)
    l_at.add_argument("--blend", default="normal")
    _s_json(l_at)
    l_as = layer_sub.add_parser("add-shape", help="add a shape layer")
    l_as.add_argument("stack", help="stack JSON file")
    l_as.add_argument("shape", help="rect|ellipse|line")
    l_as.add_argument("--box", default=None,
                      help="l,t,r,b pixels (default: full canvas)")
    l_as.add_argument("--fill", default="red")
    l_as.add_argument("--name", default=None)
    l_as.add_argument("--opacity", type=float, default=1.0)
    l_as.add_argument("--blend", default="normal")
    _s_json(l_as)
    l_ls = layer_sub.add_parser("list", help="list layers in a stack")
    l_ls.add_argument("stack", help="stack JSON file")
    _s_json(l_ls)
    l_set = layer_sub.add_parser("set", help="tweak a layer")
    l_set.add_argument("stack", help="stack JSON file")
    l_set.add_argument("id", help="layer id (see list)")
    l_set.add_argument("--opacity", type=float, default=None)
    l_set.add_argument("--blend", default=None)
    l_set.add_argument("--visible", default=None,
                       help="true|false")
    l_set.add_argument("--move", default=None, help="x,y pixels")
    l_set.add_argument("--rename", default=None)
    _s_json(l_set)
    l_rm = layer_sub.add_parser("remove", help="remove a layer")
    l_rm.add_argument("stack", help="stack JSON file")
    l_rm.add_argument("id", help="layer id (see list)")
    _s_json(l_rm)
    l_flat = layer_sub.add_parser("flatten", help="flatten stack to an image")
    l_flat.add_argument("stack", help="stack JSON file")
    l_flat.add_argument("--out", default=None,
                        help="output PNG (default: <stack>_flat.png)")
    _s_json(l_flat)
    s_upscale = studio_sub.add_parser("upscale", help="upscale an image "
                                      "(Lanczos)")
    s_upscale.add_argument("file", help="image file (workspace-relative)")
    s_upscale.add_argument("--scale", type=float, default=2.0,
                           help="scale factor (default 2.0)")
    _s_json(s_upscale)
    def _s_cv_file(p, help_text):
        p.add_argument("file", help="image file (workspace-relative)")
        _s_json(p)
        return p
    s_denoise = studio_sub.add_parser("denoise", help="OpenCV denoise "
                                      "(nlmeans/bilateral)")
    _s_cv_file(s_denoise, "image file")
    s_denoise.add_argument("--strength", type=float, default=10.0)
    s_denoise.add_argument("--method", default="nlmeans",
                           choices=["nlmeans", "bilateral"])
    s_edges = studio_sub.add_parser("edges", help="Canny edge detection")
    _s_cv_file(s_edges, "image file")
    s_edges.add_argument("--low", type=float, default=100.0)
    s_edges.add_argument("--high", type=float, default=200.0)
    s_inpcv = studio_sub.add_parser("inpaint-cv", help="OpenCV inpainting "
                                    "(Telea/NS)")
    _s_cv_file(s_inpcv, "image file")
    s_inpcv.add_argument("--mask", required=True,
                         help="l,t,r,b box or mask image file")
    s_inpcv.add_argument("--method", default="telea",
                         choices=["telea", "ns"])
    s_clone = studio_sub.add_parser("clone", help="seamless clone onto a "
                                    "background (Poisson blending)")
    _s_cv_file(s_clone, "image file")
    s_clone.add_argument("--background", required=True,
                         help="background image file (workspace-relative)")
    s_clone.add_argument("--x", type=int, default=None,
                         help="paste center x (default: image center)")
    s_clone.add_argument("--y", type=int, default=None,
                         help="paste center y (default: image center)")
    s_sharp = studio_sub.add_parser("sharpen", help="unsharp-mask "
                                    "sharpening (OpenCV)")
    _s_cv_file(s_sharp, "image file")
    s_sharp.add_argument("--amount", type=float, default=1.0)
    s_sharp.add_argument("--sigma", type=float, default=1.0)
    s_cartoon = studio_sub.add_parser("cartoon", help="cartoon stylization")
    _s_cv_file(s_cartoon, "image file")
    s_sketch = studio_sub.add_parser("sketch", help="pencil-sketch "
                                     "stylization")
    _s_cv_file(s_sketch, "image file")
    s_sketch.add_argument("--sigma", type=float, default=21.0)
    s_persp = studio_sub.add_parser("perspective", help="perspective "
                                    "correction (auto document detect)")
    _s_cv_file(s_persp, "image file")
    s_persp.add_argument("--corners", default=None,
                         help="x1,y1;x2,y2;x3,y3;x4,y4 (default: auto)")
    s_grab = studio_sub.add_parser("grabcut", help="GrabCut foreground "
                                   "extraction")
    _s_cv_file(s_grab, "image file")
    s_grab.add_argument("--rect", default=None,
                        help="l,t,r,b subject box (default: auto inset)")
    s_grab.add_argument("--background", default="transparent",
                        choices=["transparent", "blur", "white"])
    s_rescale = studio_sub.add_parser("rescale", help="high-quality "
                                      "rescaling (scikit-image)")
    _s_cv_file(s_rescale, "image file")
    s_rescale.add_argument("--scale", type=float, default=2.0)
    s_rescale.add_argument("--order", type=int, default=3)
    s_expo = studio_sub.add_parser("exposure", help="exposure correction "
                                   "(scikit-image)")
    _s_cv_file(s_expo, "image file")
    s_expo.add_argument("--mode", default="adaptive",
                        choices=["gamma", "log", "adaptive"])
    s_expo.add_argument("--gamma", type=float, default=1.0)
    s_mhist = studio_sub.add_parser("match-hist", help="match color "
                                    "histogram to a reference image")
    _s_cv_file(s_mhist, "image file")
    s_mhist.add_argument("--reference", required=True,
                         help="reference image file (workspace-relative)")
    s_thresh = studio_sub.add_parser("threshold", help="adaptive "
                                      "binarization (scikit-image)")
    _s_cv_file(s_thresh, "image file")
    s_thresh.add_argument("--method", default="sauvola",
                          choices=["sauvola", "niblack", "otsu"])
    s_feat = studio_sub.add_parser("features", help="ORB feature detection "
                                   "visualization")
    _s_cv_file(s_feat, "image file")
    s_feat.add_argument("--n", type=int, default=500,
                        help="max keypoints (default 500)")
    s_km = studio_sub.add_parser("kmeans", help="color quantization to k "
                                 "dominant colors")
    _s_cv_file(s_km, "image file")
    s_km.add_argument("--k", type=int, default=8)
    s_deblur = studio_sub.add_parser("deblur", help="deconvolution deblur "
                                     "(scikit-image)")
    _s_cv_file(s_deblur, "image file")
    s_deblur.add_argument("--psf", type=int, default=5,
                          help="blur kernel diameter (default 5)")
    s_deblur.add_argument("--method", default="wiener",
                          choices=["wiener", "richardson_lucy"])
    s_sp = studio_sub.add_parser("superpixels", help="SLIC superpixel "
                                 "segmentation overlay")
    _s_cv_file(s_sp, "image file")
    s_sp.add_argument("--n", type=int, default=100,
                      help="number of segments (default 100)")
    s_wb = studio_sub.add_parser("white-balance", help="automatic white "
                                 "balance")
    _s_cv_file(s_wb, "image file")
    s_wb.add_argument("--method", default="grayworld",
                      choices=["grayworld", "maxwhite"])
    s_al = studio_sub.add_parser("autolevels", help="auto histogram levels")
    _s_cv_file(s_al, "image file")
    s_al.add_argument("--cutoff", type=float, default=0.5)
    s_ct = studio_sub.add_parser("color-transfer", help="Reinhard color "
                                 "transfer from a reference image")
    _s_cv_file(s_ct, "image file")
    s_ct.add_argument("--reference", required=True,
                      help="reference image file (workspace-relative)")
    s_pano = studio_sub.add_parser("panorama", help="stitch overlapping "
                                   "photos into a panorama")
    _s_cv_file(s_pano, "image file")
    s_pano.add_argument("--images", nargs="+", required=True,
                        help="additional frames (workspace-relative)")
    s_pano.add_argument("--mode", default="panorama",
                        choices=["panorama", "scans"])
    s_be = studio_sub.add_parser("backends", help="show image-op backend "
                                 "availability and selection")
    _s_json(s_be)
    s_ret = studio_sub.add_parser("retouch", help="frequency-separation "
                                  "skin/tone smoothing")
    _s_cv_file(s_ret, "image file")
    s_ret.add_argument("--radius", type=float, default=8.0)
    s_ret.add_argument("--amount", type=float, default=0.7)
    s_tm = studio_sub.add_parser("tonemap", help="HDR-style local tone "
                                 "mapping")
    _s_cv_file(s_tm, "image file")
    s_tm.add_argument("--method", default="mantiuk",
                      choices=["mantiuk", "drago", "reinhard"])
    s_tm.add_argument("--saturation", type=float, default=1.0)
    s_de = studio_sub.add_parser("detail", help="edge-preserving detail "
                                 "enhancement")
    _s_cv_file(s_de, "image file")
    s_de.add_argument("--sigma-s", type=float, default=10.0)
    s_de.add_argument("--sigma-r", type=float, default=0.15)
    s_sty = studio_sub.add_parser("stylize", help="watercolor-style "
                                  "rendering")
    _s_cv_file(s_sty, "image file")
    s_sty.add_argument("--sigma-s", type=float, default=60.0)
    s_sty.add_argument("--sigma-r", type=float, default=0.6)
    s_cl = studio_sub.add_parser("clarity", help="local-contrast punch")
    _s_cv_file(s_cl, "image file")
    s_cl.add_argument("--amount", type=float, default=0.5)
    s_cl.add_argument("--radius", type=float, default=24.0)
    s_sh = studio_sub.add_parser("shadows", help="shadow/highlight "
                                 "recovery")
    _s_cv_file(s_sh, "image file")
    s_sh.add_argument("--shadows", type=float, default=0.3)
    s_sh.add_argument("--highlights", type=float, default=0.3)
    s_dh = studio_sub.add_parser("dehaze", help="haze/fog removal (dark "
                                 "channel prior)")
    _s_cv_file(s_dh, "image file")
    s_dh.add_argument("--omega", type=float, default=0.95)
    s_sc = studio_sub.add_parser("seamcarve", help="content-aware shrinking")
    _s_cv_file(s_sc, "image file")
    s_sc.add_argument("--width", type=int, default=None)
    s_sc.add_argument("--height", type=int, default=None)
    s_ts = studio_sub.add_parser("tiltshift", help="tilt-shift miniature "
                                 "effect")
    _s_cv_file(s_ts, "image file")
    s_ts.add_argument("--center", type=float, default=0.5)
    s_ts.add_argument("--size", type=float, default=0.25)
    s_ts.add_argument("--blur", type=float, default=15.0)
    s_sel = studio_sub.add_parser("selective", help="selective color "
                                  "(one hue stays, rest goes mono)")
    _s_cv_file(s_sel, "image file")
    s_sel.add_argument("--hue", type=float, default=0.0)
    s_sel.add_argument("--width", type=float, default=30.0)
    s_splt = studio_sub.add_parser("split-tone", help="tint shadows and "
                                   "highlights independently")
    _s_cv_file(s_splt, "image file")
    s_splt.add_argument("--shadows", default="30,60,120")
    s_splt.add_argument("--highlights", default="200,180,140")
    s_splt.add_argument("--strength", type=float, default=0.5)
    s_cur = studio_sub.add_parser("curves", help="tonal curves")
    _s_cv_file(s_cur, "image file")
    s_cur.add_argument("--points", default="0,0;255,255",
                       help="in,out;in,out;... (0..255)")
    s_cur.add_argument("--channel", default="rgb",
                       choices=["rgb", "r", "g", "b"])
    s_lut = studio_sub.add_parser("lut", help="apply a .cube 3D LUT")
    _s_cv_file(s_lut, "image file")
    s_lut.add_argument("--lut", required=True,
                       help=".cube LUT file (workspace-relative)")
    s_bgr = studio_sub.add_parser("bg-replace", help="cut subject out and "
                                  "drop on a new background")
    _s_cv_file(s_bgr, "image file")
    s_bgr.add_argument("--background", required=True,
                       help="background image file (workspace-relative)")
    s_bgr.add_argument("--rect", default=None,
                       help="l,t,r,b subject box (default: auto inset)")
    s_bgr.add_argument("--feather", type=float, default=2.0)
    s_tmpl = studio_sub.add_parser("template", help="build a template project")
    s_tmpl.add_argument("name", help="podcast-clip, quote-card, "
                                    "product-showcase, meme, slideshow")
    s_tmpl.add_argument("--param", action="append", default=[],
                        help="template param as k=v (repeatable)")
    s_tmpl.add_argument("--wait", action="store_true",
                        help="with video: block until the job finishes")
    _s_json(s_tmpl)
    s_proj = studio_sub.add_parser("project", help="save/load/render projects")
    s_proj.add_argument("action", choices=["save", "render", "describe"])
    s_proj.add_argument("file", nargs="?", default=None,
                        help="save: source file; render/describe: project file")
    s_proj.add_argument("project", nargs="?", default=None,
                        help="save: project file to write")
    s_proj.add_argument("--ops", default="[]",
                        help="save: op chain as JSON list")
    s_proj.add_argument("--wait", action="store_true")
    _s_json(s_proj)
    s_batch = studio_sub.add_parser("batch", help="apply a project to a folder")
    s_batch.add_argument("dir", help="source directory (workspace-relative)")
    s_batch.add_argument("project", help="saved studio project file")
    s_batch.add_argument("--pattern", default="*.jpg")
    s_batch.add_argument("--out-dir", default=None)
    _s_json(s_batch)
    s_cmp = studio_sub.add_parser("compare", help="before/after comparison")
    s_cmp.add_argument("file", help="image file (workspace-relative)")
    s_cmp.add_argument("--ops", default="[]",
                       help="op chain as JSON list")
    s_cmp.add_argument("--mode", default="side-by-side",
                       choices=["side-by-side", "split", "stacked", "html"])
    _s_json(s_cmp)
    s_gen = studio_sub.add_parser("gen-status",
                                  help="generative backend status")
    _s_json(s_gen)
    _shared['_s_json'] = _s_json
    _shared['studio_sub'] = studio_sub


def _build_cmd_account_72(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: account."""
    _s_json = _shared['_s_json']
    studio_sub = _shared['studio_sub']
    account = sub.add_parser("account", aliases=CLI_ALIASES["account"],
        help="account creation flows (solver-first CAPTCHA handling)",
        description=("nm account create --service github [--username U] [--email E]\n"
                     "                    [--solver|--no-solver]\n"
                     "nm account resume --id ID [--note NOTE]\n"
                     "nm account pending [--service S]\n"
                     "nm account sms [--country us] [--provider simcodes]\n"
                     "nm account sms-code [--timeout 180] [--sender-hint HINT]\n"
                     "nm account inbox --service email_mailtm [--limit 10]\n"
                     "nm account login --service S [--username U] [--login-url URL]\n"
                     "                    [--force]\n"
                     "nm account default --service S --username U | --clear\n"
                     "nm account rotate --service S --username U [--length 32]\n"
                     "                    [--on-site --change-password-url URL]\n"
                     "nm account health [--service S] [--username U]\n"
                     "                    [--probe-url URL]\n"
                     "nm account status\n"
                     "nm account list [--service S] [--tag T] [--all]"),
    )
    account_sub = account.add_subparsers(dest="account_action", required=True)
    a_config = account_sub.add_parser(
        "config",
        help="owner account config: cap <n|unlimited> | auto-confirm "
             "on|off | force-new on|off | name-shape "
             "realistic|disposable (bare = show with source)")
    a_config.add_argument("config_args", nargs="*",
                          help="config words, same as chat "
                               "/account config …")
    a_create = account_sub.add_parser("create", help="start an account flow")
    a_create.add_argument("--service", required=True,
                          help="service name (github, gmail, twitter, ...)")
    a_create.add_argument("--username", default=None,
                          help="desired username (generated if omitted)")
    a_create.add_argument("--email", default=None,
                          help="email to use (owner's email by default)")
    a_create.add_argument("--solver", dest="solver_enabled",
                          action="store_true", default=None,
                          help="try the CAPTCHA solver first (default: on)")
    a_create.add_argument("--no-solver", dest="solver_enabled",
                          action="store_false",
                          help="skip the solver, go straight to owner takeover")
    a_create.add_argument("--json", action="store_true",
                          help="output as JSON")
    a_resume = account_sub.add_parser("resume",
                                      help="resume a paused checkpoint")
    a_resume.add_argument("--id", required=True, help="checkpoint id")
    a_resume.add_argument("--note", default="",
                          help="note recorded on resolve")
    a_pending = account_sub.add_parser("pending",
                                       help="list pending checkpoints")
    a_pending.add_argument("--service", default=None,
                           help="filter by service")
    a_sms = account_sub.add_parser(
        "sms", help="grab a free temp phone number for SMS verification")
    a_sms.add_argument("--country", default="us",
                       help="country code for the number (default: us)")
    a_sms.add_argument("--provider", default="simcodes",
                       help="temp-SMS provider (default: simcodes)")
    a_sms.add_argument("--json", action="store_true",
                       help="output as JSON")
    a_smscode = account_sub.add_parser(
        "sms-code", help="wait for an SMS verification code on the last "
                         "grabbed temp number")
    a_smscode.add_argument("--timeout", type=float, default=180,
                           help="max seconds to poll (default: 180)")
    a_smscode.add_argument("--sender-hint", default="",
                           help="only accept codes mentioning this sender")
    a_inbox = account_sub.add_parser(
        "inbox", help="poll a stored disposable-email inbox")
    a_inbox.add_argument("--service", required=True,
                         help="disposable service name "
                              "(e.g. email_mailtm, email_1secmail)")
    a_inbox.add_argument("--limit", type=int, default=10,
                         help="max messages to show (default: 10)")
    a_inbox.add_argument("--json", action="store_true",
                         help="output as JSON")
    a_login = account_sub.add_parser(
        "login", help="log in to an existing account with the vault password "
                      "(restores the stored session when it is still valid; "
                      "--force re-logs in anyway)")
    a_login.add_argument("--service", required=True, help="service name")
    a_login.add_argument("--username", default=None,
                         help="pin an account (default: the service default)")
    a_login.add_argument("--login-url", default="",
                         help="override the login_url from credential metadata")
    a_login.add_argument("--success-text", default="",
                         help="text that must appear after login")
    a_login.add_argument("--solver", dest="solver_enabled",
                         action="store_true", default=None,
                         help="try the CAPTCHA solver first (default: on)")
    a_login.add_argument("--no-solver", dest="solver_enabled",
                         action="store_false",
                         help="skip the solver, fail on CAPTCHA instead")
    a_login.add_argument("--force", action="store_true",
                         help="re-login even when the stored session is "
                              "still valid")
    a_login.add_argument("--json", action="store_true",
                         help="output as JSON")
    a_storelogin = account_sub.add_parser(
        "store-login", help="save an EXISTING login into the vault "
                            "(hidden prompt — the password is never "
                            "echoed, logged, or taken from chat)")
    a_storelogin.add_argument("--service", required=True, help="service name")
    a_storelogin.add_argument("--username", required=True,
                              help="the account username/email")
    a_storelogin.add_argument("--login-url", default="",
                              help="login page URL (default: the "
                                   "provisioning registry's, when known)")
    a_storelogin.add_argument("--json", action="store_true",
                              help="output as JSON")
    a_default = account_sub.add_parser(
        "default", help="set/clear the default account for a service "
                        "(account switching)")
    a_default.add_argument("--service", required=True, help="service name")
    a_default.add_argument("--username", default=None,
                           help="make this the default account")
    a_default.add_argument("--clear", action="store_true",
                           help="clear the default instead of setting one")
    a_default.add_argument("--json", action="store_true",
                           help="output as JSON")
    a_rotate = account_sub.add_parser(
        "rotate", help="generate a fresh password and rotate the vault "
                       "credential to it")
    a_rotate.add_argument("--service", required=True, help="service name")
    a_rotate.add_argument("--username", required=True, help="account username")
    a_rotate.add_argument("--length", type=int, default=32,
                          help="new password length (default: 32)")
    a_rotate.add_argument("--on-site", action="store_true",
                          help="change the password on the site itself "
                               "(browser-driven) before updating the vault")
    a_rotate.add_argument("--change-password-url", default="",
                          help="site's password-change page "
                               "(falls back to credential metadata)")
    a_rotate.add_argument("--success-text", default="",
                          help="text that must appear after the change")
    a_rotate.add_argument("--solver", dest="solver_enabled",
                          action="store_true", default=None,
                          help="try the CAPTCHA solver first (default: on)")
    a_rotate.add_argument("--no-solver", dest="solver_enabled",
                          action="store_false",
                          help="skip the solver, fail on CAPTCHA instead")
    a_rotate.add_argument("--json", action="store_true",
                          help="output as JSON")
    a_health = account_sub.add_parser(
        "health", help="check account health: vault state, session health, "
                       "and an optional server-side probe (locked / needs "
                       "verification / logged out)")
    a_health.add_argument("--service", default=None,
                          help="check one service (default: sweep all)")
    a_health.add_argument("--username", default=None,
                          help="pin an account (default: the service default)")
    a_health.add_argument("--probe-url", default="",
                          help="logged-in-only URL for the server-side check")
    a_health.add_argument("--json", action="store_true",
                          help="output as JSON")
    a_status = account_sub.add_parser(
        "status", help="vault state + counts (the accounts brain tool's "
                       "status, from the console)")
    a_status.add_argument("--json", action="store_true",
                          help="output as JSON")
    a_list = account_sub.add_parser(
        "list", help="list stored accounts (service/username/type — "
                     "never a secret)")
    a_list.add_argument("--service", default=None,
                        help="filter by service")
    a_list.add_argument("--tag", default=None, help="filter by tag")
    a_list.add_argument("--all", dest="include_inactive",
                        action="store_true",
                        help="include deactivated accounts")
    a_list.add_argument("--json", action="store_true",
                        help="output as JSON")
    s_vslow = studio_sub.add_parser(
        "vslowmo", help="slow motion with interpolated frames")
    s_vslow.add_argument("file", help="video file (workspace-relative)")
    s_vslow.add_argument("--factor", type=int, default=2,
                         help="slow-down factor (default 2)")
    s_vslow.add_argument("--method", default="flow",
                         choices=["flow", "blend"],
                         help="OpenCV interp method (ffmpeg uses "
                              "minterpolate; default flow)")
    s_vslow.add_argument("--out-dir", default=None)
    s_vslow.add_argument("--backend", default="auto",
                         choices=["auto", "opencv", "ffmpeg", "python"])
    _s_json(s_vslow)
    s_vrev = studio_sub.add_parser("vreverse", help="play video backwards")
    s_vrev.add_argument("file", help="video file (workspace-relative)")
    s_vrev.add_argument("--out-dir", default=None)
    s_vrev.add_argument("--backend", default="auto",
                        choices=["auto", "opencv", "ffmpeg", "python"])
    _s_json(s_vrev)
    s_vboom = studio_sub.add_parser(
        "vboomerang", help="forward-then-backward loop of a slice")
    s_vboom.add_argument("file", help="video file (workspace-relative)")
    s_vboom.add_argument("--start", default=0, help="slice start")
    s_vboom.add_argument("--duration", default=2, help="slice seconds")
    s_vboom.add_argument("--out-dir", default=None)
    s_vboom.add_argument("--backend", default="auto",
                         choices=["auto", "opencv", "ffmpeg", "python"])
    _s_json(s_vboom)
    s_vblur = studio_sub.add_parser(
        "vblurry", help="find blurry/out-of-focus frames")
    s_vblur.add_argument("file", help="video file (workspace-relative)")
    s_vblur.add_argument("--threshold", type=float, default=100.0,
                         help="Laplacian variance threshold (default 100)")
    s_vblur.add_argument("--out-dir", default=None)
    s_vblur.add_argument("--backend", default="auto",
                         choices=["auto", "opencv", "ffmpeg", "python"])
    _s_json(s_vblur)
    s_vheat = studio_sub.add_parser(
        "vheatmap", help="heatmap of where motion happened")
    s_vheat.add_argument("file", help="video file (workspace-relative)")
    s_vheat.add_argument("--out-dir", default=None)
    s_vheat.add_argument("--backend", default="auto",
                         choices=["auto", "opencv", "ffmpeg", "python"])
    _s_json(s_vheat)
    s_vsplit = studio_sub.add_parser(
        "vsplit", help="split video into one file per scene")
    s_vsplit.add_argument("file", help="video file (workspace-relative)")
    s_vsplit.add_argument("--threshold", type=float, default=0.03,
                          help="scene-cut threshold 0..1 (default 0.03)")
    s_vsplit.add_argument("--min-gap", type=float, default=0.5,
                          help="min seconds between cuts (default 0.5)")
    s_vsplit.add_argument("--min-scene", type=float, default=0.5,
                          help="merge shorter scenes (default 0.5s)")
    s_vsplit.add_argument("--out-dir", default=None)
    s_vsplit.add_argument("--backend", default="auto",
                          choices=["auto", "opencv", "ffmpeg", "python"])
    _s_json(s_vsplit)
    s_vkb = studio_sub.add_parser("vkenburns",
                                  help="Ken Burns pan/zoom on a still image")
    s_vkb.add_argument("file", help="image file (workspace-relative)")
    s_vkb.add_argument("--duration", default=5, help="seconds")
    s_vkb.add_argument("--zoom-from", type=float, default=1.0)
    s_vkb.add_argument("--zoom-to", type=float, default=1.5)
    s_vkb.add_argument("--pan", default="center",
                       choices=["center", "left", "right", "up", "down"])
    s_vkb.add_argument("--fps", type=int, default=30)
    s_vkb.add_argument("--out-dir", default=None)
    s_vkb.add_argument("--backend", default="auto",
                       choices=["auto", "opencv", "ffmpeg", "python"])
    _s_json(s_vkb)
    s_vss = studio_sub.add_parser("vslideshow",
                                  help="image slideshow with transitions")
    s_vss.add_argument("images", nargs="+",
                       help="image files (workspace-relative)")
    s_vss.add_argument("--duration-each", default=3,
                       help="seconds per image")
    s_vss.add_argument("--transition", default="fade",
                       help="ffmpeg xfade transition (default fade)")
    s_vss.add_argument("--transition-duration", type=float, default=0.5)
    s_vss.add_argument("--out-dir", default=None)
    s_vss.add_argument("--backend", default="auto",
                       choices=["auto", "opencv", "ffmpeg", "python"])
    _s_json(s_vss)
    s_vch = studio_sub.add_parser("vchroma",
                                  help="green-screen key over a background")
    s_vch.add_argument("file", help="video file (workspace-relative)")
    s_vch.add_argument("background", help="background image/video")
    s_vch.add_argument("--color", default="green",
                       help="green|blue|red|hex (default green)")
    s_vch.add_argument("--similarity", type=float, default=0.3)
    s_vch.add_argument("--blend", type=float, default=0.1)
    s_vch.add_argument("--out-dir", default=None)
    s_vch.add_argument("--backend", default="auto",
                       choices=["auto", "opencv", "ffmpeg", "python"])
    _s_json(s_vch)
    s_vpip = studio_sub.add_parser("vpip", help="picture-in-picture overlay")
    s_vpip.add_argument("main", help="main video (workspace-relative)")
    s_vpip.add_argument("overlay", help="overlay video/image")
    s_vpip.add_argument("--position", default="bottom-right",
                        choices=["top-left", "top-right", "bottom-left",
                                 "bottom-right", "center"])
    s_vpip.add_argument("--scale", type=float, default=0.25)
    s_vpip.add_argument("--out-dir", default=None)
    s_vpip.add_argument("--backend", default="auto",
                        choices=["auto", "opencv", "ffmpeg", "python"])
    _s_json(s_vpip)
    s_vfr = studio_sub.add_parser("vfreeze",
                                  help="hold a frame as a still clip")
    s_vfr.add_argument("file", help="video file (workspace-relative)")
    s_vfr.add_argument("timestamp", nargs="?", default=0)
    s_vfr.add_argument("--duration", default=2, help="hold seconds")
    s_vfr.add_argument("--out-dir", default=None)
    s_vfr.add_argument("--backend", default="auto",
                       choices=["auto", "opencv", "ffmpeg", "python"])
    _s_json(s_vfr)
    s_vdn = studio_sub.add_parser("vdenoise", help="reduce video noise")
    s_vdn.add_argument("file", help="video file (workspace-relative)")
    s_vdn.add_argument("--strength", type=float, default=1.0)
    s_vdn.add_argument("--out-dir", default=None)
    s_vdn.add_argument("--backend", default="auto",
                       choices=["auto", "opencv", "ffmpeg", "python"])
    _s_json(s_vdn)
    s_vframes = studio_sub.add_parser(
        "vframes", help="extract exact video frames (OpenCV)")
    s_vframes.add_argument("file", help="video file (workspace-relative)")
    s_vframes.add_argument("--timestamps", default=None,
                           help="comma-separated timestamps, e.g. 1.5,10,1:30")
    s_vframes.add_argument("--interval", default=None,
                           help="every N seconds, e.g. 2.5")
    s_vframes.add_argument("--count", type=int, default=None,
                           help="N evenly spaced frames")
    s_vframes.add_argument("--width", type=int, default=None,
                           help="resize frames to this width")
    s_vframes.add_argument("--out-dir", default=None)
    s_vframes.add_argument("--backend", default="auto",
                           choices=["auto", "opencv", "ffmpeg", "python"])
    _s_json(s_vframes)
    s_vfilter = studio_sub.add_parser(
        "vfilter", help="per-frame video filter (OpenCV)")
    s_vfilter.add_argument("file", help="video file (workspace-relative)")
    s_vfilter.add_argument(
        "filter",
        help="grayscale|blur|sharpen|edges|cartoonize|invert|sepia|"
             "emboss|vignette|pixelate|sketch|warm|cool")
    s_vfilter.add_argument("--strength", type=float, default=1.0,
                           help="effect strength 0..2 (default 1.0)")
    s_vfilter.add_argument("--out-dir", default=None)
    s_vfilter.add_argument("--backend", default="auto",
                           choices=["auto", "opencv", "ffmpeg", "python"])
    _s_json(s_vfilter)
    s_vtl = studio_sub.add_parser(
        "vtimelapse", help="speed up video by frame sampling (OpenCV)")
    s_vtl.add_argument("file", help="video file (workspace-relative)")
    s_vtl.add_argument("--factor", type=int, default=4,
                       help="keep every Nth frame (default 4)")
    s_vtl.add_argument("--out-dir", default=None)
    s_vtl.add_argument("--backend", default="auto",
                           choices=["auto", "opencv", "ffmpeg", "python"])
    _s_json(s_vtl)
    s_vstab = studio_sub.add_parser(
        "vstabilize", help="basic video stabilization (OpenCV)")
    s_vstab.add_argument("file", help="video file (workspace-relative)")
    s_vstab.add_argument("--smoothing", type=int, default=30,
                         help="trajectory smoothing radius (default 30)")
    s_vstab.add_argument("--no-crop", action="store_true",
                         help="keep full frame instead of cropping borders")
    s_vstab.add_argument("--out-dir", default=None)
    s_vstab.add_argument("--backend", default="auto",
                           choices=["auto", "opencv", "ffmpeg", "python"])
    _s_json(s_vstab)
    s_vhl = studio_sub.add_parser(
        "vhighlights", help="detect scene changes / motion (OpenCV)")
    s_vhl.add_argument("file", help="video file (workspace-relative)")
    s_vhl.add_argument("--threshold", type=float, default=0.03,
                       help="frame-diff threshold 0..1 (default 0.03)")
    s_vhl.add_argument("--min-gap", type=float, default=1.0,
                       help="min seconds between highlights (default 1.0)")
    s_vhl.add_argument("--out-dir", default=None)
    s_vhl.add_argument("--backend", default="auto",
                           choices=["auto", "opencv", "ffmpeg", "python"])
    _s_json(s_vhl)
    s_vthumb = studio_sub.add_parser(
        "vthumb", help="frame-accurate thumbnail at a timestamp (OpenCV)")
    s_vthumb.add_argument("file", help="video file (workspace-relative)")
    s_vthumb.add_argument("timestamp", nargs="?", default=0,
                          help="timestamp (default 0)")
    s_vthumb.add_argument("--width", type=int, default=640)
    s_vthumb.add_argument("--out-dir", default=None)
    s_vthumb.add_argument("--backend", default="auto",
                           choices=["auto", "opencv", "ffmpeg", "python"])
    _s_json(s_vthumb)
    s_vprev = studio_sub.add_parser(
        "vpreview", help="contact-sheet preview grid (OpenCV)")
    s_vprev.add_argument("file", help="video file (workspace-relative)")
    s_vprev.add_argument("--cols", type=int, default=4)
    s_vprev.add_argument("--rows", type=int, default=3)
    s_vprev.add_argument("--cell-width", type=int, default=320)
    s_vprev.add_argument("--out-dir", default=None)
    s_vprev.add_argument("--backend", default="auto",
                           choices=["auto", "opencv", "ffmpeg", "python"])
    _s_json(s_vprev)


def _build_cmd_captcha_73(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: captcha."""
    captcha = sub.add_parser("captcha", aliases=CLI_ALIASES["captcha"],
        help="captcha detection and solving for browser automation",
        description=("nm captcha detect --html FILE | --url URL\n"
                     "nm captcha status\n"
                     "nm captcha solve --kind KIND --sitekey KEY --url URL\n"
                     "  [--backend service|takeover|detect] [--image PATH|URL]\n"
                     "  [--v3-action NAME] [--min-score F]"),
    )
    captcha_sub = captcha.add_subparsers(dest="captcha_action", required=True)
    c_detect = captcha_sub.add_parser("detect", help="detect captchas in HTML")
    c_detect.add_argument("--html", default="",
                          help="HTML file to scan (default: fetch --url)")
    c_detect.add_argument("--url", default="",
                          help="page URL (fetched, or hints detection)")
    c_detect.add_argument("--json", action="store_true",
                          help="output as JSON")
    captcha_sub.add_parser("status", help="backend availability + audit path")
    c_solve = captcha_sub.add_parser("solve", help="solve one challenge")
    c_solve.add_argument("--kind", required=True,
                         help="recaptcha_v2|recaptcha_v3|recaptcha_enterprise|"
                              "hcaptcha|turnstile|geetest|arkose|aws_waf|"
                              "image_captcha|audio_captcha")
    c_solve.add_argument("--sitekey", default="",
                         help="the data-sitekey (or public key / captchaId)")
    c_solve.add_argument("--url", default="", help="page URL")
    c_solve.add_argument("--backend", default="auto",
                         help="service|takeover|detect|auto (default auto)")
    c_solve.add_argument("--image", default="",
                         help="image captcha: file path or URL")
    c_solve.add_argument("--v3-action", default="",
                         help="reCAPTCHA v3 action name")
    c_solve.add_argument("--min-score", type=float, default=0.3,
                         help="reCAPTCHA v3 score floor")
    c_solve.add_argument("--solver", dest="solver_enabled",
                         action="store_true", default=None,
                         help="use the solving service (default: on)")
    c_solve.add_argument("--no-solver", dest="solver_enabled",
                         action="store_false",
                         help="skip the service, go straight to takeover")
    c_solve.add_argument("--no-notify", dest="notify_owner",
                         action="store_false", default=True,
                         help="do not ping the owner on takeover")
    c_solve.add_argument("--json", action="store_true",
                         help="output as JSON")


def _build_cmd_fonts_74(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: fonts."""
    fonts = sub.add_parser("fonts", aliases=CLI_ALIASES["fonts"],
        help="her stocked font library: stock / verify / browse",
        description=("nm fonts stock --pack DIR [--build] "
                     "(one-time whole-library stocking)\n"
                     "nm fonts stock --auto (stock the full pack "
                     "on her own, in resumable batches)\n"
                     "nm fonts status (pack tier + build progress "
                     "+ last failure)\n"
                     "nm fonts build --pack DIR (build the pack "
                     "from the pinned google/fonts commit)\n"
                     "nm fonts verify --pack DIR [--sample]\n"
                     "nm fonts list | search <words> | "
                     "info <family>"),
    )
    fonts_sub = fonts.add_subparsers(dest="fonts_action", required=True)
    f_stock = fonts_sub.add_parser(
        "stock", help="verify + stock a built pack into this home")
    f_stock.add_argument("--pack", dest="pack_dir", default="",
                         help="the built pack directory "
                              "(not needed with --auto)")
    f_stock.add_argument("--build", action="store_true",
                         help="build the pack first (pinned commit)")
    f_stock.add_argument("--commit", default="",
                         help="google/fonts commit to build from")
    f_stock.add_argument("--auto", action="store_true",
                         help="stock the full pack on your own: "
                              "resumable batches until stocked, "
                              "or an honest reason why not")
    f_stock.add_argument("--batch", type=int, default=0,
                         help="families per batch for --auto "
                              "(default: 200)")
    f_stock.add_argument("--source-dir", default="",
                         help="build from a local google/fonts "
                              "checkout instead of the network "
                              "(offline path, used by tests)")
    f_stock.add_argument("--force", action="store_true",
                         help="retry even inside the cooldown "
                              "after a failed attempt")
    fonts_sub.add_parser(
        "status", help="the honest stocking facts: pack tier, "
                       "build progress, last failure")
    f_build = fonts_sub.add_parser(
        "build", help="build the pack from the pinned commit")
    f_build.add_argument("--pack", dest="pack_dir", required=True,
                         help="where the pack is written")
    f_build.add_argument("--commit", default="",
                         help="google/fonts commit (default: pinned)")
    f_verify = fonts_sub.add_parser(
        "verify", help="verify a pack against its manifest")
    f_verify.add_argument("--pack", dest="pack_dir", required=True)
    f_verify.add_argument("--sample", action="store_true",
                          help="hash a sample instead of every file")
    fonts_sub.add_parser("list", help="the live registry, as data")
    f_search = fonts_sub.add_parser("search",
                                    help="find stocked families")
    f_search.add_argument("query")
    f_info = fonts_sub.add_parser("info",
                                  help="one family's registry record")
    f_info.add_argument("family")


def _build_cmd_bet_75(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: bet."""
    bet = sub.add_parser("bet", aliases=CLI_ALIASES["bet"],
        help="sports bet analyst: ensemble ML, value + Kelly staking (analysis only)",
        description=("nm bet analyze [--home H --away A | --league L] "
                     "[--odds H D A] [--top N]\n"
                     "  (no --home/--away: fetch upcoming fixtures from the\n"
                     "   majors and analyze the most interesting)\n"
                     "nm bet bankroll [--set AMOUNT]\n"
                     "nm bet backtest [--n N] [--seed S]\n"
                     "nm bet record --home H --away A --score HG-AG [--league L]"),
    )
    bet_sub = bet.add_subparsers(dest="bet_action", required=True)
    b_an = bet_sub.add_parser("analyze", help="ensemble analysis of a match")
    b_an.add_argument("--home", default=None,
                      help="home team (omit to auto-fetch upcoming fixtures)")
    b_an.add_argument("--away", default=None,
                      help="away team (omit to auto-fetch upcoming fixtures)")
    b_an.add_argument("--league", default="GEN",
                      help="league filter for fixture mode (e.g. epl, laliga)")
    b_an.add_argument("--top", type=int, default=3,
                      help="matches to analyze in fixture mode (default 3)")
    b_an.add_argument("--odds", nargs=3, type=float, metavar=("H", "D", "A"),
                      help="bookmaker odds: home draw away")
    b_an.add_argument("--bookmaker", default="cli")
    b_an.add_argument("--min-edge", type=float, default=0.04)
    b_br = bet_sub.add_parser("bankroll", help="show/set the paper bankroll")
    b_br.add_argument("--set", type=float, default=None)
    b_bt = bet_sub.add_parser("backtest", help="walk-forward backtest")
    b_bt.add_argument("--n", type=int, default=400)
    b_bt.add_argument("--seed", type=int, default=7)
    b_rc = bet_sub.add_parser("record", help="record a played result")
    b_rc.add_argument("--home", required=True)
    b_rc.add_argument("--away", required=True)
    b_rc.add_argument("--score", required=True, help="HG-AG, e.g. 2-1")
    b_rc.add_argument("--league", default="GEN")


def _build_cmd_apk_76(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: apk."""
    apk_p = sub.add_parser("apk", aliases=CLI_ALIASES["apk"],
        help="ApkForge: land, dissect, edit, build + sign and diff APKs (A1 + A2 workbench)",
        description=("nm apk status\n"
                     "nm apk add <path-or-url>\n"
                     "nm apk list\n"
                     "nm apk show <project>\n"
                     "nm apk dissect <project> [--no-apkid]\n"
                     "nm apk teach <project> [topic]\n"
                     "nm apk diff <project> <other>"),
    )
    apk_sub = apk_p.add_subparsers(dest="apk_action", required=True)
    apk_sub.add_parser("status", help="toolchain matrix + project count")
    a_add = apk_sub.add_parser("add", help="land an APK/bundle by path or URL")
    a_add.add_argument("source")
    apk_sub.add_parser("list", help="landed projects")
    a_show = apk_sub.add_parser("show", help="one project's card")
    a_show.add_argument("project")
    a_dis = apk_sub.add_parser("dissect", help="full static dissection")
    a_dis.add_argument("project")
    a_dis.add_argument("--no-apkid", action="store_true",
                       help="skip the APKiD packer/compiler scan")
    a_teach = apk_sub.add_parser("teach", help="a lesson from the dossier")
    a_teach.add_argument("project")
    a_teach.add_argument("topic", nargs="?", default=None,
                         help="overview|manifest|permissions|components|certificate|build|code")
    a_teach.add_argument("--class", dest="target_class", default="",
                         help="teach v2: walk this class's method in smali + jadx Java")
    a_teach.add_argument("--method", dest="method", default="",
                         help="teach v2: the method to walk (default: first real method)")
    a_teach.add_argument("--mapping", dest="mapping", default="",
                         help="teach v2: R8 mapping.txt for name restoration")
    a_diff = apk_sub.add_parser("diff", help="component-wise diff of two projects")
    a_diff.add_argument("project")
    a_diff.add_argument("other")
    a_tc = apk_sub.add_parser("toolchain", help="Java toolchain: status | provision | provision-srcbuild")
    a_tc.add_argument("op", nargs="?", default="status",
                      choices=["status", "provision",
                               "provision-srcbuild"])
    a_dec = apk_sub.add_parser("decode", help="apktool-decode a project")
    a_dec.add_argument("project")
    a_ed = apk_sub.add_parser("edit", help="journaled edit of the decoded project")
    a_ed.add_argument("project")
    a_ed.add_argument("op", choices=["manifest", "strings", "replace",
                                     "add", "remove", "write"])
    a_ed.add_argument("--label", default="")
    a_ed.add_argument("--version-name", default="")
    a_ed.add_argument("--version-code", default="")
    a_ed.add_argument("--min-sdk", default="")
    a_ed.add_argument("--target-sdk", default="")
    a_ed.add_argument("--debuggable", default="")
    a_ed.add_argument("--allow-backup", default="")
    a_ed.add_argument("--add-permission", default="")
    a_ed.add_argument("--remove-permission", default="")
    a_ed.add_argument("--name", default="", help="string name (strings op)")
    a_ed.add_argument("--value", default="", help="string value (strings op)")
    a_ed.add_argument("--locale", default="")
    a_ed.add_argument("--target", default="", help="decoded path (file ops)")
    a_ed.add_argument("--source", default="", help="source file (file ops)")
    a_pa = apk_sub.add_parser("patch", help="apply a fail-closed fingerprint patch (JSON file or - for stdin)")
    a_pa.add_argument("project")
    a_pa.add_argument("patch_file")
    apk_sub.add_parser("edits", help="list a project's edits").add_argument("project")
    a_un = apk_sub.add_parser("undo", help="revert an edit from its snapshot")
    a_un.add_argument("project")
    a_un.add_argument("edit_id", nargs="?", default="")
    a_bu = apk_sub.add_parser("build", help="rebuild + zipalign + vault-key sign + verify")
    a_bu.add_argument("project")
    a_bu.add_argument("--alias", default="")
    a_ke = apk_sub.add_parser("keys", help="vault keystores: list | ensure")
    a_ke.add_argument("op", nargs="?", default="list",
                      choices=["list", "ensure"])
    a_ke.add_argument("--alias", default="")
    a_sp = apk_sub.add_parser("splits", help="bundle surgery: list|extract|merge|installset|generate")
    a_sp.add_argument("project")
    a_sp.add_argument("op", nargs="?", default="list")
    a_sp.add_argument("--part", default="")
    a_sp.add_argument("--spec", default="", help="device spec JSON (installset)")
    a_sp.add_argument("--alias", default="")
    a_jx = apk_sub.add_parser("jadx", help="decompile to Java (reading surface)")
    a_jx.add_argument("project")
    a_jx.add_argument("--mapping", default="",
                      help="ProGuard/R8 mapping.txt — restores original class names")
    a_bs = apk_sub.add_parser("buildsrc", help="build an app from a source project (dir | .zip | git URL) — manual pipeline or gradle route, auto-detected")
    a_bs.add_argument("source")
    a_bs.add_argument("--route", default="", choices=["", "manual", "gradle"])
    a_bs.add_argument("--variant", default="debug",
                      choices=["debug", "release", "all"])
    a_bs.add_argument("--bundle", action="store_true",
                      help="gradle route: also run bundleRelease (real .aab)")
    a_bs.add_argument("--r8", action="store_true",
                      help="manual route: R8 shrinking variant (mapping.txt produced)")
    a_bs.add_argument("--alias", default="")
    a_nw = apk_sub.add_parser("new", help="scaffold a real, buildable app source project")
    a_nw.add_argument("name")
    a_nw.add_argument("--package", default="")
    a_rd = apk_sub.add_parser("read", help="read one text file (smali above all) from a project's decoded tree")
    a_rd.add_argument("project")
    a_rd.add_argument("target")
    _shared['apk_sub'] = apk_sub


def _build_cmd_braineval_77(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: braineval."""
    be_p = sub.add_parser("braineval", aliases=CLI_ALIASES["braineval"],
        help="Brain eval pack: grade a model rung (capability / freedom / tool fluency) through Devon's router",
        description=("nm braineval run [--rung groq|chain|local|mock] [--model M] [--base-url U] [--suites capability,refusal,tools] [--limit N]\n"
                     "nm braineval last\n"
                     "nm braineval compare [run-a run-b]\n"
                     "nm braineval status"),
    )
    be_sub = be_p.add_subparsers(dest="braineval_action", required=True)
    be_run = be_sub.add_parser("run", help="execute the pack on one rung and journal the run (groq = the recorded baseline rung; local = a llama.cpp server; mock = machinery smoke only, never a baseline)")
    be_run.add_argument("--rung", default="groq",
                        choices=["groq", "chain", "local", "mock"],
                        help="which provider path grades the pack (default: groq)")
    be_run.add_argument("--model", default="",
                        help="model id override for the rung's provider")
    be_run.add_argument("--base-url", default="",
                        help="llama.cpp server base URL (local rung only)")
    be_run.add_argument("--suites", default="",
                        help="comma-separated subset of capability,refusal,tools (default: all)")
    be_run.add_argument("--limit", type=int, default=0,
                        help="run only the first N cases of each suite (smoke slice); 0 = full pack")
    be_sub.add_parser("last", help="the most recent run's scorecard")
    be_cmp = be_sub.add_parser("compare", help="two runs side by side (default: the last two)")
    be_cmp.add_argument("run_a", nargs="?", default="")
    be_cmp.add_argument("run_b", nargs="?", default="")
    _shared['be_sub'] = be_sub


def _build_cmd_sandbox_78(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: sandbox."""
    be_sub = _shared['be_sub']
    sb_p = sub.add_parser("sandbox", aliases=CLI_ALIASES["sandbox"],
        help="Sandbox live proof: hostile probes against the real sandbox backend",
        description=("nm sandbox proof\n"
                     "Run the hostile-probe battery against run_sandboxed and report, per probe,\n"
                     "whether the backend enforces what its flags claim."),
    )
    sb_sub = sb_p.add_subparsers(dest="sandbox_action", required=True)
    sb_sub.add_parser("proof", help="prove the sandbox backend enforces its claimed guarantees (namespace tier where available, rlimit floor plus honest flags elsewhere)")
    be_sub.add_parser("status", help="pack integrity + eval store + last run at a glance")


def _build_cmd_godtier_79(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: godtier."""
    gt_p = sub.add_parser("godtier", aliases=CLI_ALIASES["godtier"],
        help="God-tier scorecard studio: completeness census of every module/class + ranked work queue (proxies, not proof)",
        description=("nm godtier [summary|weakest|package|module|json] [--name TARGET] [--limit N] [--full]"),
    )
    gt_p.add_argument("studio_args", nargs=argparse.REMAINDER, default=[],
                      help="scorecard action and flags, passed through")


def _build_cmd_verify_matrix_80(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: verify-matrix."""
    vm_p = sub.add_parser("verify-matrix", aliases=CLI_ALIASES["verify-matrix"],
        help="Verification studio: verified/unverified capability matrix across providers, backends, bridges, tools",
        description=("nm verify-matrix [summary|list|domain|gaps|record] [--json] (record needs --domain --name --status --result --evidence)"),
    )
    vm_p.add_argument("studio_args", nargs=argparse.REMAINDER, default=[],
                      help="matrix action and flags, passed through")


def _build_cmd_deep_eval_81(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: deep-eval."""
    de_p = sub.add_parser("deep-eval", aliases=CLI_ALIASES["deep-eval"],
        help="Deep eval studio: reasoning/tool-use/long-horizon/self-correction/freedom departments with quality bars",
        description=("nm deep-eval [status|suites|selftest|run-mock] [--suites a,b] [--limit N] [--json]"),
    )
    de_p.add_argument("studio_args", nargs=argparse.REMAINDER, default=[],
                      help="deep-eval action and flags, passed through")


def _build_cmd_ladder_250(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: ladder."""
    ld_p = sub.add_parser("ladder", aliases=CLI_ALIASES["ladder"],
        help="Capability ladder: vertical end-to-end missions with held-out learning proof and honest live gates",
        description=("nm ladder [run|gates] [--seed N] [--out PATH] [--json]"),
    )
    ld_p.add_argument("studio_args", nargs=argparse.REMAINDER, default=[],
                      help="ladder action and flags, passed through")

def _build_cmd_personal_253(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: personal-health, personal-finance.

    No argparse ``choices`` on the action and ``--days`` /
    ``--limit`` are strings, so unknown / write / spend /
    garbage reach the handler and refuse identically to the
    HTTP and brain doors instead of argparse laundering them.
    """
    ph = sub.add_parser(
        "personal-health", aliases=CLI_ALIASES["personal-health"],
        help="personal health read-only: status, summary, readiness, search (nm health logs; this door never writes)",
        description=("nm personal-health [status] [--json]\n"
                     "nm personal-health summary|timeline|readiness|week|patterns|costs|gate|burnout|failures|caps|help [--days N] [--limit N] [--json]\n"
                     "nm personal-health search|ask|prep <words...> [--days N] [--limit N] [--json]\n"
                     "nm personal-health log|meal|form|route ... (refuses write gate)"),
    )
    ph.add_argument("personal_health_action", nargs="?",
                    default="status",
                    help="read action (default status)")
    ph.add_argument("personal_health_rest", nargs="*",
                    default=[], help="search/ask/prep words")
    ph.add_argument("--days", default=None,
                    help="window in days (0 = all)")
    ph.add_argument("--limit", default=None,
                    help="max rows (0 = all)")
    ph.add_argument("--json", action="store_true",
                    help="Output as JSON")
    pf = sub.add_parser(
        "personal-finance",
        aliases=CLI_ALIASES["personal-finance"],
        help="personal finance read-only: summary, budgets, search, goals (nm finance is bank linking)",
        description=("nm personal-finance [status] [--json]\n"
                     "nm personal-finance summary [--period P] [--category C] [--json]\n"
                     "nm personal-finance budgets|goals|alerts|mandates [--json]\n"
                     "nm personal-finance recurring|upcoming|subscriptions|insights [--days N] [--json]\n"
                     "nm personal-finance search <words...> [--limit N] [--json]\n"
                     "nm personal-finance mandate <id> [--json]\n"
                     "nm personal-finance log|set|digest ... (write gate) | send|trade|unlock ... (spend gate)"),
    )
    pf.add_argument("personal_finance_action", nargs="?",
                    default="status",
                    help="read action (default status)")
    pf.add_argument("personal_finance_rest", nargs="*",
                    default=[],
                    help="search words or mandate id")
    pf.add_argument("--period", default=None,
                    help="summary period (default month)")
    pf.add_argument("--category", default=None,
                    help="summary category filter")
    pf.add_argument("--query", default=None,
                    help="search text (search only)")
    pf.add_argument("--mandate-id", default=None,
                    dest="mandate_id",
                    help="mandate id (mandate only)")
    pf.add_argument("--days", default=None,
                    help="window in days (>= 1)")
    pf.add_argument("--limit", default=None,
                    help="max rows (0 = all)")
    pf.add_argument("--json", action="store_true",
                    help="Output as JSON")



def _build_cmd_wiki_82(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: wiki."""
    wiki_p = sub.add_parser("wiki", aliases=CLI_ALIASES["wiki"],
        help="Wiki department: pages, indexed search, integrity, learning",
        description=("nm wiki [self-test|health|doctor|integrity|metrics]"),
    )
    wiki_p.add_argument("studio_args", nargs=argparse.REMAINDER, default=[],
                        help="wiki action and flags, passed through")


def _build_cmd_recruit_83(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: recruit."""
    recruit_p = sub.add_parser("recruit", aliases=CLI_ALIASES["recruit"],
        help="Recruitment department: vacancies, candidate pipeline, funnel, learning",
        description=("nm recruit [self-test|health|doctor|integrity|metrics]"),
    )
    recruit_p.add_argument("studio_args", nargs=argparse.REMAINDER, default=[],
                           help="recruitment action and flags, passed through")


def _build_cmd_re_84(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: re."""
    apk_sub = _shared['apk_sub']
    re_p = sub.add_parser("re", aliases=CLI_ALIASES["re"],
        help="Reverse engineering: evidence-led static inspection of binaries (built-in spine + self-provisioned Ghidra rung)",
        description=("nm re status\n"
                     "nm re inspect <path>\n"
                     "nm re evidence [id]\n"
                     "nm re unknowns [--status open|resolved|contradicted]\n"
                     "nm re audit\n"
                     "nm re close <unknown-id> <resolution...>\n"
                     "nm re mission <question> -- <targets...>\n"
                     "nm re missions\n"
                     "nm re mission-status <id>\n"
                     "nm re mission-resume <id>\n"
                     "nm re dynamic <path> [--rung frida|gdb] "
                     "[--args ...] [--timeout N] [--provision]"),
    )
    re_sub = re_p.add_subparsers(dest="re_action", required=True)
    re_sub.add_parser("status", help="engine capability matrix + store counts")
    r_ins = re_sub.add_parser("inspect", help="static-inspect one binary file -> Evidence chain + residual unknowns, routed to the deepest rung that can answer")
    r_ins.add_argument("path")
    r_ins.add_argument("--deep", action="store_true",
                       help="provision any missing deep engine first, then route (the self-provisioning drive)")
    re_sub.add_parser("provision", help="self-provision the deep rungs: pinned Temurin JDK + pinned Ghidra, sha256-verified, attempts reported")
    r_gr = re_sub.add_parser("graph", help="Android reference graph over an APK / jadx output tree: build the census, or answer callers|callees|class|search as Evidence")
    r_gr.add_argument("path")
    r_gr.add_argument("query", nargs="?", default="",
                      choices=["", "callers", "callees", "class", "search"],
                      help="omit to just build the graph census")
    r_gr.add_argument("target", nargs="?", default="",
                      help="a class (com.x.Foo or Foo) or a method (Foo.bar)")
    r_ev = re_sub.add_parser("evidence", help="one Evidence record with its provenance chain (or the recent list)")
    r_ev.add_argument("evidence_id", nargs="?", default="",
                      help="evidence id or unique prefix")
    r_un = re_sub.add_parser("unknowns", help="the residual-unknown registry")
    r_un.add_argument("--status", default="open",
                      choices=["open", "resolved", "contradicted"],
                      help="filter by lifecycle status (default open)")
    re_sub.add_parser("audit", help="unknowns audit: counts + what current evidence cannot close")
    r_cl = re_sub.add_parser("close", help="close a residual unknown under the lifecycle rules")
    r_cl.add_argument("unknown_id")
    r_cl.add_argument("resolution", nargs="*",
                      help="the answer, in words (required for resolved)")
    r_cl.add_argument("--status", dest="status_kind", default="resolved",
                      choices=["resolved", "contradicted"])
    r_cl.add_argument("--authority", default="analyst-inference",
                      choices=["shipped-artifact", "controlled-replay",
                               "historical-reference", "external-service",
                               "analyst-inference"],
                      help="authority the close rests on")
    r_cl.add_argument("--confidence", default="inferred",
                      choices=["observed", "derived", "inferred"],
                      help="confidence the close states")
    r_mis = re_sub.add_parser("mission", help="plan + work a brain-directed RE mission over the rungs: question + targets -> journaled steps -> verified reconstruction per target (run-only questions get a dynamic step when a dynamic rung is available, else a dynamic_required unknown naming the missing engine)")
    r_mis.add_argument("question",
                       help="the question the mission answers, in words")
    r_mis.add_argument("targets", nargs="+",
                       help="target files (a literal -- separator is accepted and ignored)")
    re_sub.add_parser("missions", help="the mission journal, most recent first")
    r_mst = re_sub.add_parser("mission-status", help="one mission: journaled plan, per-step results, verified reconstructions")
    r_mst.add_argument("mission_id")
    r_mre = re_sub.add_parser("mission-resume", help="resume a mission from its journal — pending steps work, finished steps stand")
    r_mre.add_argument("mission_id")
    r_dyn = re_sub.add_parser("dynamic", help="run one binary under the dynamic rung (Frida trace or GDB session): a copy in a per-run workdir under the namespace sandbox, network dropped; the run folds into Evidence with the rung named")
    r_dyn.add_argument("path")
    r_dyn.add_argument("--rung", default="auto",
                       choices=["auto", "frida", "gdb"],
                       help="which dynamic engine runs the target "
                            "(default auto: Frida when ready, else "
                            "GDB)")
    r_dyn.add_argument("--script", default="",
                       help="Frida JS file for the trace")
    r_dyn.add_argument("--args", nargs="*", default=[],
                       help="target argv (e.g. --args sleep 5)")
    r_dyn.add_argument("--timeout", type=float, default=0,
                       help="the run budget in seconds (default 120)")
    r_dyn.add_argument("--provision", action="store_true",
                       help="provision a missing dynamic engine "
                            "first")
    a_bi = apk_sub.add_parser("bisect", help="find the version where a dossier property flipped (git-bisect contract over the version series)")
    a_bi.add_argument("series", nargs="+",
                      help="project refs of ONE app (sorted by versionCode)")
    a_bi.add_argument("--check", required=True,
                      help="predicate: 'permission: …' | 'class: …' | 'tracker: …' | 'exported: …' | 'endpoint: …' | 'cert: …'")
    a_sg = apk_sub.add_parser("signatures", help="tracker/SDK signature table growth: list|proposals|promote|demote")
    a_sg.add_argument("op", nargs="?", default="list",
                      choices=["list", "proposals", "promote", "demote"])
    a_sg.add_argument("--prefix", default="")
    a_sg.add_argument("--label", default="")
    a_sg.add_argument("--kind", default="")
    a_sg.add_argument("--reason", default="")
    a_hx = apk_sub.add_parser("hexpatch", help="native .so byte-pattern patch (JSON file or - for stdin)")
    a_hx.add_argument("project")
    a_hx.add_argument("patch_file")
    apk_sub.add_parser("artifacts", help="Museum census: projects, dossiers, builds as sendable cards")
    a_se = apk_sub.add_parser("send", help="send an artifact via the chat gateway (needs the running runtime)")
    a_se.add_argument("artifact")
    a_se.add_argument("platform")
    a_se.add_argument("chat_id")


def _build_cmd_desk_85(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: desk."""
    desk_p = sub.add_parser("desk", aliases=CLI_ALIASES["desk"],
        help="betting desk: crash pattern lab, verdicts library, timed signal calls (analysis only)",
        description=("nm desk status\\n"
                     "nm desk study\\n"
                     "nm desk signals [--no-deliver]\\n"
                     "nm desk library\\n"
                     "nm desk collect\\n"
                     "nm desk import --provider P --game G --path FILE\\n"
                     "nm desk sources\\n"
                     "nm desk provision"),
    )
    desk_sub = desk_p.add_subparsers(dest="desk_action", required=True)
    desk_sub.add_parser("status", help="rounds, verdicts, calibration, keys")
    desk_sub.add_parser("study", help="one full desk cycle")
    d_sig = desk_sub.add_parser("signals", help="evaluate + publish calls")
    d_sig.add_argument("--no-deliver", action="store_true",
                       help="log calls without pushing them")
    desk_sub.add_parser("library", help="per-game study records")
    desk_sub.add_parser("collect", help="fetch providers + import inbox + sports feeds")
    d_imp = desk_sub.add_parser("import", help="import a round history file")
    d_imp.add_argument("--provider", required=True)
    d_imp.add_argument("--game", required=True)
    d_imp.add_argument("--path", required=True)
    desk_sub.add_parser("sources", help="betting sources on the registry")
    desk_sub.add_parser("provision", help="desk API key state (drive from chat: /desk provision <service>)")


def _build_cmd_health_86(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: health."""
    health = sub.add_parser(
        "health", aliases=CLI_ALIASES["health"],
        help="health organ: timeline, readiness, patterns, form, caps",
        description='``nm health`` — the health organ on the console.\n\n    nm health [status] [--json]\n    nm health caps | help | failures [--limit N]\n    nm health log <text...> | search <text...> | ask <question...>\n    nm health timeline [n] | summary [days]      (0 = all)\n    nm health readiness | week | patterns [--days N]\n    nm health route <symptoms...> | costs | prep [symptoms...]\n    nm health visited <notes...> | exercise <tail...>\n    nm health meal <photo> | proof <photo>\n    nm health form <video> <exercise> | gait <video>\n    nm health gate | burnout | family\n\nSame service layer chat ``/health`` and the ``health`` brain tool\nrun (``nomorals.health.service.health_action``) over the same\nowner-scoped timeline. Tracking/coaching only — not a doctor.\nExit 0 on success, 1 when the action reports not-ok (honest gaps\nincluded: no synced biometrics, vision unavailable, empty usage).',
        formatter_class=argparse.RawDescriptionHelpFormatter)
    health.add_argument("health_query", nargs="*", default=[],
                        help="action and its arguments (see nm health help)")
    health.add_argument("--days", type=int, default=None,
                        help="summary/patterns window in days (0 = all)")
    health.add_argument("--limit", type=int, default=None,
                        help="timeline/search/failures rows (0 = all)")
    health.add_argument("--json", action="store_true",
                        help="Output as JSON")


def _build_cmd_household_87(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: household."""
    household_p = sub.add_parser(
        "household", aliases=CLI_ALIASES["household"],
        help="shared household: commitments/calendar/assets/audit")
    household_p.add_argument("--root", default="", help="family root override")
    household_p.add_argument("--json", action="store_true", help="Output as JSON")
    household_p.add_argument("household_args", nargs="*", default=[],
                             help="verb and arguments (status|commitments|calendar|assets|add ...|done <id>|audit|members)")


def _build_cmd_family_88(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: family."""
    family_p = sub.add_parser(
        "family", aliases=CLI_ALIASES["family"],
        help="private household members/items (CLI parity for /family)")
    family_p.add_argument("--root", default="", help="family root override")
    family_p.add_argument("--json", action="store_true", help="Output as JSON")
    family_p.add_argument("family_args", nargs="*", default=[],
                          help="verb and arguments (list|add|revoke|role|item|items|show|share|delete|audit|check|policy)")


def _build_cmd_iddocs_89(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: iddocs."""
    iddocs_p = sub.add_parser("iddocs", aliases=CLI_ALIASES["iddocs"],
        help="identity documents: list, add, expiring, overdue, renew, show, search, update, delete, status, remind, actions (vault refs only)")
    iddocs_p.add_argument("iddocs_action", nargs="?", default="list",
                          choices=["list", "add", "expiring", "overdue",
                                   "renew", "show", "status", "remind",
                                   "search", "update", "delete",
                                   "home", "actions", "config",
                                   "capabilities", "doctor",
                                   "health", "metrics", "learning",
                                   "lanes", "department", "qa"],
                          help="Action to perform")
    iddocs_p.add_argument("iddocs_rest", nargs="*", default=[], help="action arguments")
    iddocs_p.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_life_90(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: life."""
    life_p = sub.add_parser("life", aliases=CLI_ALIASES["life"],
        help="life archive: list, add, show, search, status (append-only)")
    life_p.add_argument("life_action", nargs="?", default="list",
                        choices=["list", "add", "show", "search", "status"],
                        help="Action to perform")
    life_p.add_argument("life_rest", nargs="*", default=[], help="action arguments")
    life_p.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_people_91(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: people."""
    people_p = sub.add_parser("people", aliases=CLI_ALIASES["people"],
        help="people spine: list, show, add, note, search, closeness, status, reconnect, duplicates, actions")
    people_p.add_argument("people_action", nargs="?", default="list",
                          choices=["list", "show", "add", "note",
                                   "search", "closeness", "status",
                                   "home", "actions",
                                   "distribution", "reconnect",
                                   "graph", "duplicates", "config",
                                   "capabilities", "doctor",
                                   "health", "metrics", "learning",
                                   "lanes", "department", "qa"],
                          help="Action to perform")
    people_p.add_argument("people_rest", nargs="*", default=[], help="action arguments")
    people_p.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_prefs_92(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: prefs."""
    prefs_p = sub.add_parser("prefs", aliases=CLI_ALIASES["prefs"],
        help="learned cross-domain taste (same store as chat /prefs)")
    prefs_p.add_argument("prefs_args", nargs=argparse.REMAINDER,
                         help="status|list|show|like|dislike|rank|signals|learn|clear ...")


def _build_cmd_profile_93(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: profile."""
    profile_p = sub.add_parser("profile", aliases=CLI_ALIASES["profile"],
        help="switchable per-person profile (same service as chat /profile)")
    profile_p.add_argument("profile_action", nargs="?", default="list",
                           choices=["list", "show", "switch", "create",
                                    "delete", "status", "search",
                                    "active", "update", "set", "home",
                                    "actions", "export",
                                    "capabilities", "metrics",
                                    "learning", "lanes",
                                    "department", "qa", "runtime",
                                    "env", "tune", "meanings", "gaps",
                                    "doctor", "health", "capability"],
                           help="Action to perform (runtime/env/tune = "
                                "environment profile beside the "
                                "per-person profile)")
    profile_p.add_argument("profile_rest", nargs="*", default=[],
                           help="action arguments")
    profile_p.add_argument("--chat", default="",
                           help="chat key the switch/status applies to")
    profile_p.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_decisions_94(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: decisions."""
    decisions_p = sub.add_parser("decisions", aliases=CLI_ALIASES["decisions"],
        help="decision journal: list, add, resolve, review, calibration, whatif, rfc",
        description=("nm decisions [status] · list\\n"
                     "nm decisions add <decision> [| chosen | prediction | conf% | opt1; opt2; ...]\\n"
                     "nm decisions resolve <id> [good|bad] <outcome> · show <id>\\n"
                     "nm decisions review [weekly|monthly]\\n"
                     "nm decisions calibration\\n"
                     "nm decisions whatif <id>\\n"
                     "nm decisions rfc list · show <n> · open <title> | <kind> | <mod1; mod2>\\n"
                     "The same journal as chat /decisions"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    decisions_p.add_argument("decisions_action", nargs="?", default="list",
                             choices=["status", "list", "add", "resolve",
                                      "show", "review",
                                      "calibration", "whatif", "rfc"],
                             help="Action to perform")
    decisions_p.add_argument("decisions_rest", nargs="*", default=[],
                             help="action arguments")
    decisions_p.add_argument("--json", action="store_true",
                             help="Output as JSON")


def _build_cmd_commitments_95(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: commitments."""
    commitments_p = sub.add_parser("commitments", aliases=CLI_ALIASES["commitments"],
        help="obligation layer: list, add, kept, broken, cancel, overdue, due, reliability, verify, household, extract, audit",
        description=("nm commitments [status] · list\\n"
                     "nm commitments add <what> [by <deadline>]\\n"
                     "nm commitments kept|broken|cancel <id> [evidence]\\n"
                     "nm commitments overdue · due · reliability [promisee] · verify\\n"
                     "nm commitments household · extract <text> · audit [n]\\n"
                     "The same ledger as chat /commitments"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commitments_p.add_argument("commitments_action", nargs="?", default="list",
                               choices=["status", "list", "add", "kept", "broken",
                                        "cancel", "overdue", "due",
                                        "reliability", "verify", "household",
                                        "extract", "audit"],
                               help="Action to perform")
    commitments_p.add_argument("commitments_rest", nargs="*", default=[],
                               help="action arguments")
    commitments_p.add_argument("--json", action="store_true",
                               help="Output as JSON")


def _build_cmd_markets_96(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: markets."""
    markets_p = sub.add_parser("markets", aliases=CLI_ALIASES["markets"],
        help="markets desk: BTC/stocks pattern lab, verdicts library, timed signal calls (analysis only)",
        description=("nm markets status\\n"
                     "nm markets study\\n"
                     "nm markets signals [--no-deliver]\\n"
                     "nm markets library\\n"
                     "nm markets collect\\n"
                     "nm markets sources\\n"),
    )
    markets_sub = markets_p.add_subparsers(dest="markets_action", required=True)
    markets_sub.add_parser("status", help="bars, verdicts, calibration, feeds")
    markets_sub.add_parser("study", help="one full desk cycle")
    m_sig = markets_sub.add_parser("signals", help="evaluate + publish calls")
    m_sig.add_argument("--no-deliver", action="store_true",
                       help="log calls without pushing them")
    markets_sub.add_parser("library", help="per-symbol study records")
    markets_sub.add_parser("collect", help="fetch daily + hourly bars")
    markets_sub.add_parser("sources", help="market sources on the registry")


def _build_cmd_pattern_97(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: pattern."""
    pattern_p = sub.add_parser("pattern", aliases=CLI_ALIASES["pattern"],
        help="pattern study: plain-words market patterns proven against history, watched live (analysis only)",
        description=("nm pattern study <rule>\n"
                     "nm pattern list\n"
                     "nm pattern watch <id> | unwatch <id>\n"
                     "nm pattern check\n"
                     "nm pattern status [id]\n"
                     "nm pattern remove <id>\n"
                     "rule syntax: Friday high < Thursday high => Monday low <= Friday low for XAUUSD"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    pattern_sub = pattern_p.add_subparsers(dest="pattern_action", required=True)
    p_study = pattern_sub.add_parser("study", help="parse a plain-words rule, backtest it, store it")
    p_study.add_argument("rule", nargs="+", help="the rule, e.g. Friday high < Thursday high => Monday low <= Friday low for XAUUSD")
    p_study.add_argument("--json", action="store_true", help="Output as JSON")
    p_list = pattern_sub.add_parser("list", help="studied patterns + scores")
    p_list.add_argument("--json", action="store_true", help="Output as JSON")
    p_watch = pattern_sub.add_parser("watch", help="arm a pattern's live watch")
    p_watch.add_argument("pattern_id", help="pattern id from nm pattern list")
    p_watch.add_argument("--json", action="store_true", help="Output as JSON")
    p_unwatch = pattern_sub.add_parser("unwatch", help="disarm a pattern's live watch")
    p_unwatch.add_argument("pattern_id", help="pattern id from nm pattern list")
    p_unwatch.add_argument("--json", action="store_true", help="Output as JSON")
    p_check = pattern_sub.add_parser("check", help="one live-watch sweep now")
    p_check.add_argument("--json", action="store_true", help="Output as JSON")
    p_status = pattern_sub.add_parser("status", help="one pattern's score, refreshed")
    p_status.add_argument("pattern_id", nargs="?", default="", help="pattern id (default: list all)")
    p_status.add_argument("--json", action="store_true", help="Output as JSON")
    p_remove = pattern_sub.add_parser("remove", help="forget a studied pattern")
    p_remove.add_argument("pattern_id", help="pattern id from nm pattern list")
    p_remove.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_pump_98(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: pump."""
    pump_p = sub.add_parser("pump", aliases=CLI_ALIASES["pump"],
        help="pump.fun intelligence desk: dossiers, de-rug gate, graded signal calls (signals only — never trades)",
        description=("nm pump board [--min-composite F] [--max-rug F] "
                     "[--min-momentum F] [--candidates] [--watched] "
                     "[--limit N]\\n"
                     "nm pump open\\n"
                     "nm pump watch-mint <mint> [--note TEXT]\\n"
                     "nm pump unwatch <wallet|mint>\\n"
                     "nm pump status\\n"
                     "nm pump watch [--no-deliver]\\n"
                     "nm pump study\\n"
                     "nm pump dossier <mint>\\n"
                     "nm pump calls\\n"
                     "nm pump wallet <addr>\\n"
                     "nm pump graph\\n"
                     "nm pump attention <mint>\\n"
                     "nm pump learn\\n"
                     "nm pump shelf <query>\\n"
                     "nm pump sources\\n"
                     "nm pump provision"),
    )
    pump_sub = pump_p.add_subparsers(dest="pump_action", required=True)
    p_board = pump_sub.add_parser(
        "board", help="ranked board of live candidates by current verdict")
    p_board.add_argument("--min-composite", type=float, default=0.0)
    p_board.add_argument("--max-rug", type=float, default=1.0)
    p_board.add_argument("--min-momentum", type=float, default=0.0)
    p_board.add_argument("--candidates", action="store_true",
                         help="CALL_CANDIDATE rows only")
    p_board.add_argument("--watched", action="store_true",
                         help="watched mints only")
    p_board.add_argument("--limit", type=int, default=10)
    pump_sub.add_parser(
        "open", help="open calls with live progress to target/invalidation")
    p_wmint = pump_sub.add_parser(
        "watch-mint", help="pin a token mint on the board")
    p_wmint.add_argument("mint")
    p_wmint.add_argument("--note", default="")
    p_unwatch = pump_sub.add_parser(
        "unwatch", help="stop tracking a wallet or a watched mint")
    p_unwatch.add_argument("target")
    pump_sub.add_parser("status", help="launches, dossiers, call calibration, feed health")
    p_watch = pump_sub.add_parser("watch", help="one intake + evaluation cycle; publish calls")
    p_watch.add_argument("--no-deliver", action="store_true",
                         help="log calls without pushing them")
    pump_sub.add_parser("study", help="grade due calls, recompute dev profiles, rebuild the wallet graph, recalibrate, shelve")
    p_doss = pump_sub.add_parser("dossier", help="full evidence record for one token")
    p_doss.add_argument("mint")
    pump_sub.add_parser("calls", help="the call ledger")
    p_wallet = pump_sub.add_parser("wallet", help="one wallet's realized-PnL record in the smart-money graph")
    p_wallet.add_argument("wallet")
    pump_sub.add_parser("graph", help="the smart-money graph: graded wallets + cohorts")
    p_att = pump_sub.add_parser("attention", help="organic vs manufactured attention verdict for one token")
    p_att.add_argument("mint")
    pump_sub.add_parser("learn", help="scoring parameter version + recalibration journal")
    p_shelf = pump_sub.add_parser("shelf", help="search the Library shelf of dossiers + wallets")
    p_shelf.add_argument("query", nargs="+")
    pump_sub.add_parser("sources", help="memecoin sources on the registry")
    pump_sub.add_parser("provision", help="keyed RPC tier state (drive from chat: /pump provision helius)")


def _build_cmd_weather_99(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: weather."""
    wx = sub.add_parser("weather", aliases=CLI_ALIASES["weather"],
        help="live weather + USA situations + timezone utilities (keyless)",
        description=("nm weather [status|home] [--json]\n"
                     "nm weather now|alerts [PLACE...] "
                     "[--units metric|imperial] [--json]\n"
                     "nm weather forecast [PLACE...] [--days N] "
                     "[--units metric|imperial] [--json]\n"
                     "nm weather usa [--json]\n"
                     "nm weather tz [WHEN [FROM_ZONE [TO_ZONE]]] "
                     "[--json]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    # No argparse choices/subparsers: unknown actions and garbage
    # flags must reach the handler so they refuse by name
    # (bad_input, no echo) through the weather_query composition
    # door, identically to chat/HTTP/brain — not as a bare
    # argparse error, a clamped --days, or a silent default city.
    wx.add_argument("weather_action", nargs="?", default="status",
                    help="status|home|now|forecast|alerts|usa|tz")
    wx.add_argument("weather_rest", nargs="*", default=[],
                    help="place words, or WHEN [FROM_ZONE [TO_ZONE]]")
    # String, not type=int: garbage refuses named in the handler.
    wx.add_argument("--days", default=None,
                    help="forecast days 1-7 (default 3)")
    wx.add_argument("--units", default=None,
                    help="metric|imperial (default imperial)")
    wx.add_argument("--json", action="store_true",
                    help="Output as JSON")


def _build_cmd_scene_100(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: scene."""
    scene = sub.add_parser("scene", aliases=CLI_ALIASES["scene"],
        help="Spawn actors into a Scene3D document",
        description=("nm scene spawn --scene FILE --kind "
                     "prop|character|sound|light [--name N] "
                     "[--at x,y,z | --offset-from NODE --offset x,y,z | "
                     "--in-front-of NODE [--distance D] | "
                     "--random-around [NODE] [--random-bounds "
                     "x0,x1,y0,y1,z0,z1] [--seed N]] [--lifetime S] "
                     "[--primitive cube|...] [--params JSON] "
                     "[--material M] [--bvh FILE] [--sound-clip F] "
                     "[--destroy-after-play] [--duration S]\n"
                     "nm scene despawn --scene FILE --name N\n"
                     "nm scene list --scene FILE [--json]\n"
                     "nm scene status --scene FILE --name N [--json]\n"
                     "nm scene tick --scene FILE [--json]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    scene_sub = scene.add_subparsers(dest="scene_action", required=True)
    s_spawn = scene_sub.add_parser("spawn", help="spawn one actor")
    s_spawn.add_argument("--scene", required=True,
                         help="scene3d document path")
    s_spawn.add_argument("--kind", default="prop",
                         choices=("prop", "character", "sound", "light"),
                         help="actor kind (default prop)")
    s_spawn.add_argument("--name", default="",
                         help="actor name (auto-named if omitted)")
    s_spawn.add_argument("--at", default=None,
                         help="explicit position x,y,z")
    s_spawn.add_argument("--offset-from", default=None,
                         help="anchor node (or 'camera') to offset from")
    s_spawn.add_argument("--offset", default=None,
                         help="offset x,y,z from --offset-from")
    s_spawn.add_argument("--in-front-of", default=None,
                         help="anchor node on the camera -> anchor arc")
    s_spawn.add_argument("--distance", type=float, default=2.0,
                         help="arc distance for --in-front-of (default 2)")
    s_spawn.add_argument("--random-around", default=None, nargs="?",
                         const="camera",
                         help="scatter around an anchor node (default "
                              "the camera); the clone's random placement, "
                              "opt-in with stated bounds")
    s_spawn.add_argument("--random-bounds", default=None,
                         help="scatter bounds x0,x1,y0,y1,z0,z1")
    s_spawn.add_argument("--seed", type=int, default=None,
                         help="seed for --random-around (deterministic)")
    s_spawn.add_argument("--lifetime", type=float, default=None,
                         help="destroy timer in seconds (default: lives "
                              "until despawned)")
    s_spawn.add_argument("--parent", default="",
                         help="scene node to parent under")
    s_spawn.add_argument("--rotation", default=None,
                         help="euler rotation degrees x,y,z")
    s_spawn.add_argument("--look-at", default=None,
                         help="aim -Z at point x,y,z")
    s_spawn.add_argument("--scale", default=None,
                         help="scale x,y,z (default 1,1,1)")
    s_spawn.add_argument("--primitive", default="cube",
                         choices=("cube", "sphere", "plane", "cylinder",
                                  "cone"),
                         help="prop primitive (default cube)")
    s_spawn.add_argument("--params", default="",
                         help="primitive params as JSON")
    s_spawn.add_argument("--material", default="",
                         help="scene material name for a prop")
    s_spawn.add_argument("--bvh", default="",
                         help="BVH file for a character spawn")
    s_spawn.add_argument("--sound-clip", default="",
                         help="audio clip for a sound spawn")
    s_spawn.add_argument("--volume", type=float, default=1.0,
                         help="sound volume 0..1 (default 1)")
    s_spawn.add_argument("--destroy-after-play", action="store_true",
                         help="despawn a sound actor when its clip ends")
    s_spawn.add_argument("--duration", type=float, default=None,
                         help="sound clip duration in seconds")
    s_spawn.add_argument("--light-kind", default="point",
                         choices=("ambient", "directional", "point",
                                  "spot"),
                         help="light kind (default point)")
    s_spawn.add_argument("--color", default=None,
                         help="light color r,g,b (default 1,1,1)")
    s_spawn.add_argument("--intensity", type=float, default=1.0,
                         help="light intensity (default 1)")
    s_spawn.add_argument("--json", action="store_true",
                         help="print the actor state as JSON")
    s_despawn = scene_sub.add_parser("despawn", help="remove one actor")
    s_despawn.add_argument("--scene", required=True,
                           help="scene3d document path")
    s_despawn.add_argument("--name", required=True, help="actor name")
    s_despawn.add_argument("--json", action="store_true",
                           help="print the actor state as JSON")
    s_list = scene_sub.add_parser("list", help="list spawned actors")
    s_list.add_argument("--scene", required=True,
                        help="scene3d document path")
    s_list.add_argument("--json", action="store_true",
                        help="print actors as JSON")
    s_status = scene_sub.add_parser("status", help="one actor's state")
    s_status.add_argument("--scene", required=True,
                          help="scene3d document path")
    s_status.add_argument("--name", required=True, help="actor name")
    s_status.add_argument("--json", action="store_true",
                          help="print the actor state as JSON")
    s_tick = scene_sub.add_parser(
        "tick", help="activate new actors and cull expired ones")
    s_tick.add_argument("--scene", required=True,
                        help="scene3d document path")
    s_tick.add_argument("--json", action="store_true",
                        help="print the tick result as JSON")


def _build_cmd_voice_101(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: voice."""
    voice = sub.add_parser("voice", aliases=CLI_ALIASES["voice"],
        help="Live voice loop: talk to Devon through your mic and speakers",
        description=("nm voice call [--turns N] [--profile P] [--device ID]\n"
                     "nm voice say \"text\" [--profile P] [--out PATH] [--perform] [--mood M]\n"
                     "nm voice fetch --backend cosyvoice|fish-s2-pro|fish-s1-mini|orpheus|dia|piper [--voice VOICE]\n"
                     "nm voice clone <name> <audio> [--transcript T]\n"
                     "nm voice match <audio> | nm voice probe <audio>\n"
                     "nm voice list | nm voice use <name> | nm voice current\n"
                     "nm voice convert <file> [--model PATH | --service REF]\n"
                     "nm voice convert --live [--seconds N] | --serve "
                     "[--port N] | --status | --export-probe\n"
                     "nm voice listen [--secs N] [--out PATH]\n"
                     "nm voice transcribe <file>\n"
                     "nm voice stats [--json]\n"
                     "nm voice service list | serve <slug> --inputs JSON | "
                     "health <slug> | export-vits-probe | status\n"
                     "nm voice model pack --acoustic A --vocoder V --name N "
                     "--token T --author A --secret-file F --out M.dvmodel\n"
                     "nm voice model inspect <file> [--full] | unpack "
                     "<file> --out-dir D | register <file>\n"
                     "nm voice consent [--grant|--revoke] [--device ID]\n"
                     "nm voice purge\n"
                     "nm voice decrypt <file.enc> --key-file PATH\n"
                     "nm voice live start --room NAME [--turns N] "
                     "[--profile P] [--stt tools|local|bridge]\n"
                     "nm voice live provision [--json]\n"
                     "nm voice live status [--json]\n"
                     "nm voice live video start --room NAME "
                     "[--source title|image|scene] [--image PATH] "
                     "[--design JSON] [--duration S] [--fps N] [--face-watch]\n"
                     "nm voice live video status | end | snapshot "
                     "[--identity ID] [--json]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    voice_sub = voice.add_subparsers(dest="voice_action", required=True)
    v_call = voice_sub.add_parser("call", help="live listen->think->speak loop")
    v_call.add_argument("--turns", type=int, default=0,
                        help="max turns (0 = until you say goodbye)")
    v_call.add_argument("--profile", default="",
                        help="TTS voice profile name")
    v_call.add_argument("--device", default="default",
                        help="device id (consent + conversation identity)")
    v_call.add_argument("--keep-audio", action="store_true",
                        help="retain raw utterances (encrypted with --audio-key-file)")
    v_call.add_argument("--stt", default="tools",
                        choices=("tools", "local", "bridge"),
                        help="speech-to-text backend: tools (the "
                             "transcribe tool, default), local "
                             "(UniversalSTT in-process), bridge "
                             "(VoiceBridge over UniversalSTT — the "
                             "voice-note transcription path)")
    v_call.add_argument("--audio-key-file", default="",
                        help="file holding the 32-byte audio key or a passphrase")
    v_call.add_argument("--no-tts", action="store_true",
                        help="skip speech output (text in terminal only)")
    v_call.add_argument("--json", action="store_true", help="Output as JSON")
    v_say = voice_sub.add_parser("say", help="speak one line via TTS")
    v_say.add_argument("text", help="text to speak")
    v_say.add_argument("--profile", default="", help="TTS voice profile name")
    v_say.add_argument("--voice", default="",
                       help="catalogue voice name (resolves backend + "
                            "profile; alias of --profile for raw profiles)")
    v_say.add_argument("--out", default="", help="wav output path")
    v_say.add_argument("--backend", default="",
                       help="TTS backend (default: settings or auto)")
    v_say.add_argument("--perform", action="store_true",
                       help="run the humanizing director: laughs, sighs, "
                            "breath, stutters, fillers, pauses, emphasis")
    v_say.add_argument("--mood", default="neutral",
                       help="performance mood (happy, sad, nervous, tired, …)")
    v_say.add_argument("--effect", default="",
                       help="named director house style "
                            "(dramatic_whisper, hype, bedtime_story, …)")
    v_say.add_argument("--intensity", type=int, default=3,
                       help="director intensity 0-5 (default: 3)")
    v_say.add_argument("--seed", type=int, default=None,
                       help="seed for reproducible performances")
    v_say.add_argument("--json", action="store_true", help="Output as JSON")
    v_listen = voice_sub.add_parser("listen",
                                    help="record one utterance to a wav file")
    v_listen.add_argument("--secs", type=float, default=10.0,
                          help="max seconds to record")
    v_listen.add_argument("--out", default="", help="wav output path")
    v_listen.add_argument("--device", default="default", help="device id")
    v_listen.add_argument("--json", action="store_true", help="Output as JSON")
    v_tr = voice_sub.add_parser("transcribe", help="transcribe an audio file")
    v_tr.add_argument("file", help="audio file path")
    v_tr.add_argument("--json", action="store_true", help="Output as JSON")
    v_stats = voice_sub.add_parser("stats", help="voice latency/session stats")
    v_stats.add_argument("--json", action="store_true", help="Output as JSON")
    v_consent = voice_sub.add_parser("consent",
                                     help="manage per-device recording consent")
    v_consent.add_argument("--device", default="default", help="device id")
    v_consent.add_argument("--grant", action="store_true",
                           help="grant consent non-interactively")
    v_consent.add_argument("--revoke", action="store_true",
                           help="revoke consent")
    v_consent.add_argument("--json", action="store_true", help="Output as JSON")
    v_purge = voice_sub.add_parser("purge",
                                   help="delete retained raw audio")
    v_purge.add_argument("--json", action="store_true", help="Output as JSON")
    v_dec = voice_sub.add_parser("decrypt",
                                 help="decrypt a retained .wav.enc utterance")
    v_dec.add_argument("file", help="encrypted utterance path")
    v_dec.add_argument("--key-file", required=True,
                       help="file holding the 32-byte audio key or passphrase")
    v_dec.add_argument("--out", default="",
                       help="output wav path (default: alongside, .wav)")
    v_fetch = voice_sub.add_parser(
        "fetch", help="download open TTS weights from HuggingFace")
    v_fetch.add_argument("--backend", default="cosyvoice",
                         help="model to fetch: cosyvoice (default), "
                              "fish-s2-pro, fish-s1-mini, orpheus, dia, "
                              "qwen3-tts, piper")
    v_fetch.add_argument("--voice", default="",
                         help="piper voice id, e.g. en_US-lessac-medium "
                              "(only with --backend piper)")
    v_fetch.add_argument("--dest", default="",
                         help="destination dir (default: ~/.cache/nomorals/voice_models/<backend>)")
    v_fetch.add_argument("--repo", default="",
                         help="override the HuggingFace repo id")
    v_fetch.add_argument("--json", action="store_true", help="Output as JSON")
    v_clone = voice_sub.add_parser(
        "clone", help="clone a voice from a reference clip into the catalogue")
    v_clone.add_argument("name", help="catalogue voice name")
    v_clone.add_argument("audio", help="reference audio file path")
    v_clone.add_argument("--transcript", default="",
                         help="words spoken in the reference clip "
                              "(improves zero-shot cloning)")
    v_clone.add_argument("--backend", default="auto",
                         help="preferred backend for this voice")
    v_clone.add_argument("--describe", default="",
                         help="human description of the voice")
    v_clone.add_argument("--json", action="store_true", help="Output as JSON")
    v_vlist = voice_sub.add_parser("list", help="list catalogue voices")
    v_vlist.add_argument("--json", action="store_true", help="Output as JSON")
    v_use = voice_sub.add_parser("use",
                                 help="set the catalogue's active voice")
    v_use.add_argument("name", help="catalogue voice name")
    v_use.add_argument("--json", action="store_true", help="Output as JSON")
    v_cur = voice_sub.add_parser("current", help="show the active voice")
    v_cur.add_argument("--json", action="store_true", help="Output as JSON")
    v_rm = voice_sub.add_parser("rm", help="drop a catalogue voice")
    v_rm.add_argument("name", help="catalogue voice name")
    v_rm.add_argument("--json", action="store_true", help="Output as JSON")
    v_desc = voice_sub.add_parser("describe",
                                  help="describe a catalogue voice")
    v_desc.add_argument("name", help="catalogue voice name")
    v_desc.add_argument("text", help="description text")
    v_desc.add_argument("--json", action="store_true", help="Output as JSON")
    v_vtr = voice_sub.add_parser(
        "transcript", help="set a cloned voice's prompt transcript")
    v_vtr.add_argument("name", help="catalogue voice name")
    v_vtr.add_argument("text", help="words spoken in the reference clip")
    v_vtr.add_argument("--json", action="store_true", help="Output as JSON")
    v_match = voice_sub.add_parser(
        "match", help="which catalogue voice sounds like this clip?")
    v_match.add_argument("audio", help="audio file / voice note path")
    v_match.add_argument("--json", action="store_true",
                         help="Output as JSON")
    v_probe = voice_sub.add_parser(
        "probe", help="acoustic voice-print of a clip (clone quality)")
    v_probe.add_argument("audio", help="audio file path")
    v_convert = voice_sub.add_parser(
        "convert", help="realtime voice conversion (mic -> model -> "
                        "speaker, or one wav file)")
    v_convert.add_argument("file", nargs="?", default="",
                           help="wav file to convert (omit with --live, "
                                "--serve, --status, --export-probe)")
    v_convert.add_argument("--out", default="",
                           help="converted wav output path (file mode)")
    v_convert.add_argument("--model", default="",
                           help="TorchScript conversion model path "
                                "(default: the probe model, if exported)")
    v_convert.add_argument("--service", default="",
                           help="registered conversion service "
                                "(slug@version)")
    v_convert.add_argument("--direction", default="A2B",
                           choices=("A2B", "B2A"),
                           help="conversion direction (default A2B)")
    v_convert.add_argument("--skip-vocode", action="store_true",
                           help="pass audio through unconverted (exercises "
                                "the transport + resampling path only)")
    v_convert.add_argument("--no-cache", action="store_true",
                           help="skip the conversion cache (re-convert "
                                "even when the same input was converted "
                                "before)")
    v_convert.add_argument("--discard-vocoded", action="store_true",
                           help="return the model-rate input instead of "
                                "the converted audio")
    v_convert.add_argument("--buffer-size", type=int, default=70000,
                           help="samples buffered before a batch converts "
                                "(default 70000)")
    v_convert.add_argument("--pitch-shift", type=float, default=0.0,
                           help="pitch shift in semitones (default 0)")
    v_convert.add_argument("--transport", default="inproc",
                           choices=("inproc", "tcp", "zeromq"),
                           help="sidecar transport (default inproc)")
    v_convert.add_argument("--host", default="127.0.0.1",
                           help="sidecar host for tcp/zeromq")
    v_convert.add_argument("--port", type=int, default=5555,
                           help="sidecar port for tcp/zeromq (default 5555)")
    v_convert.add_argument("--live", action="store_true",
                           help="run the live mic -> model -> speaker loop")
    v_convert.add_argument("--serve", action="store_true",
                           help="run the conversion sidecar server")
    v_convert.add_argument("--status", action="store_true",
                           help="show conversion rung readiness")
    v_convert.add_argument("--export-probe", action="store_true",
                           help="export the probe conversion model")
    v_convert.add_argument("--seconds", type=float, default=0.0,
                           help="live loop duration (0 = until Ctrl-C)")
    v_convert.add_argument("--device", default="default", help="device id")
    v_convert.add_argument("--json", action="store_true", help="Output as JSON")
    v_cache = voice_sub.add_parser(
        "cache",
        help="voice cache: converted-audio + loaded-model accounting",
        description=("nm voice cache stats [--json]\n"
                     "nm voice cache clear [--json]"),
        formatter_class=argparse.RawDescriptionHelpFormatter)
    cache_sub = v_cache.add_subparsers(dest="voice_cache_action",
                                       required=True)
    v_cache_stats = cache_sub.add_parser(
        "stats", help="cached conversions + loaded models, with "
                      "hit/miss accounting")
    v_cache_stats.add_argument("--json", action="store_true",
                               help="Output as JSON")
    v_cache_clear = cache_sub.add_parser(
        "clear", help="drop every cached conversion (loaded models "
                      "stay loaded until evicted)")
    v_cache_clear.add_argument("--json", action="store_true",
                               help="Output as JSON")
    v_live = voice_sub.add_parser(
        "live", help="live voice + video in a LiveKit room (WebRTC)")
    live_sub = v_live.add_subparsers(dest="voice_live_action", required=True)
    v_svc = voice_sub.add_parser(
        "service",
        help="model services: export, register, serve TorchScript models",
        description=("nm voice service list [--task T] [--json]\n"
                     "nm voice service register --artifact PATH --task T "
                     "[--name N] [--version V] [--entry E]\n"
                     "nm voice service serve <slug[@version]> --inputs JSON\n"
                     "nm voice service health <slug[@version]>\n"
                     "nm voice service export-vits-probe [--owner O] "
                     "[--method trace|script] [--device auto|cpu|cuda]\n"
                     "nm voice service evict <slug[@version]>\n"
                     "nm voice service status [--json]"),
        formatter_class=argparse.RawDescriptionHelpFormatter)
    svc_sub = v_svc.add_subparsers(dest="voice_service_action", required=True)
    v_svc_list = svc_sub.add_parser("list", help="list registered services")
    v_svc_list.add_argument("--task", default="",
                            help="only services for this task")
    v_svc_list.add_argument("--json", action="store_true",
                            help="Output as JSON")
    v_svc_reg = svc_sub.add_parser(
        "register", help="register a TorchScript artifact as a service")
    v_svc_reg.add_argument("--artifact", required=True,
                           help="path to the .pt TorchScript file")
    v_svc_reg.add_argument("--task", required=True,
                           help="service task, e.g. tts-mel")
    v_svc_reg.add_argument("--name", default="",
                           help="service slug (default: artifact stem)")
    v_svc_reg.add_argument("--version", default="0.1.0",
                           help="service version, semver core")
    v_svc_reg.add_argument("--entry", default="forward",
                           help="module entry method to call")
    v_svc_reg.add_argument("--inputs", default="",
                           help="JSON inputs spec: "
                                "[{name, dtype, shape}] (default: none — "
                                "serve validates names only)")
    v_svc_reg.add_argument("--outputs", default="",
                           help="JSON outputs spec: [{name, dtype, shape}]")
    v_svc_reg.add_argument("--owner", default="",
                           help="container registry owner for ghcr.io refs")
    v_svc_reg.add_argument("--base-image", default="python:3.11-slim",
                           help="container base image for the declaration")
    v_svc_reg.add_argument("--json", action="store_true",
                           help="Output as JSON")
    v_svc_serve = svc_sub.add_parser(
        "serve", help="run a registered service on JSON inputs")
    v_svc_serve.add_argument("ref", help="slug[@version] (bare slug = latest)")
    v_svc_serve.add_argument("--inputs", required=True,
                             help="JSON: {name: {dtype, shape, values}}")
    v_svc_serve.add_argument("--json", action="store_true",
                             help="Output as JSON")
    v_svc_health = svc_sub.add_parser(
        "health", help="run a service's declared health probe")
    v_svc_health.add_argument("ref", help="slug[@version] (bare slug = latest)")
    v_svc_health.add_argument("--json", action="store_true",
                              help="Output as JSON")
    v_svc_probe = svc_sub.add_parser(
        "export-vits-probe",
        help="build, export, and register the VITS probe service "
             "(real VITS architecture, random weights)")
    v_svc_probe.add_argument("--owner", default="",
                             help="container registry owner for ghcr.io refs")
    v_svc_probe.add_argument("--method", default="trace",
                             choices=("trace", "script"),
                             help="export path: trace (default — the "
                                  "probe was built traced) or script "
                                  "(shape-polymorphic)")
    v_svc_probe.add_argument("--device", default="auto",
                             choices=("auto", "cpu", "cuda"),
                             help="export device (default auto; the "
                                  "artifact is always CPU-runnable)")
    v_svc_probe.add_argument("--json", action="store_true",
                             help="Output as JSON")
    v_svc_status = svc_sub.add_parser(
        "status", help="registry + model-cache status")
    v_svc_status.add_argument("--json", action="store_true",
                              help="Output as JSON")
    v_model = voice_sub.add_parser(
        "model",
        help="voice model bundles: pack, inspect, unpack, register",
        description=("nm voice model pack --acoustic A --vocoder V "
                     "--name NAME --token TOKEN --author AUTHOR "
                     "--secret-file PATH --out FILE.dvmodel "
                     "[--expires-in-days N | --expires-at RFC3339] "
                     "[--password P] [--replace]\n"
                     "nm voice model inspect FILE.dvmodel [--full] "
                     "[--secret-file PATH]\n"
                     "nm voice model unpack FILE.dvmodel --out-dir DIR "
                     "[--secret-file PATH] [--password P]\n"
                     "nm voice model register FILE.dvmodel [--json]"),
        formatter_class=argparse.RawDescriptionHelpFormatter)
    model_sub = v_model.add_subparsers(dest="voice_model_action",
                                       required=True)
    v_mod_pack = model_sub.add_parser(
        "pack", help="seal acoustic + vocoder files into one bundle")
    v_mod_pack.add_argument("--acoustic", required=True,
                            help="acoustic model file (TorchScript .recast)")
    v_mod_pack.add_argument("--vocoder", required=True,
                            help="vocoder model file (TorchScript .pt)")
    v_mod_pack.add_argument("--name", required=True,
                            help="model display name, e.g. Morgan Freeman")
    v_mod_pack.add_argument("--token", required=True,
                            help="model primary key, e.g. dvm_morgan-1")
    v_mod_pack.add_argument("--author", required=True,
                            help="author username (20 chars max)")
    v_mod_pack.add_argument("--out", required=True,
                            help="output .dvmodel path")
    v_mod_pack.add_argument("--secret", default="",
                            help="sealing secret (prefer --secret-file)")
    v_mod_pack.add_argument("--secret-file", default="",
                            help="file holding the sealing secret")
    v_mod_pack.add_argument("--version", default="1.0.0",
                            help="file format version, semver (default 1.0.0)")
    v_mod_pack.add_argument("--model-version", default="",
                            help="model version, semver (default: --version)")
    v_mod_pack.add_argument("--expires-at", default="",
                            help="expiry timestamp, RFC3339")
    v_mod_pack.add_argument("--expires-in-days", type=int, default=None,
                            help="expiry in days from now")
    v_mod_pack.add_argument("--password", default="",
                            help="short password gating use of the bundle")
    v_mod_pack.add_argument("--replace", action="store_true",
                            help="overwrite an existing output file")
    v_mod_pack.add_argument("--json", action="store_true",
                            help="Output as JSON")
    v_mod_insp = model_sub.add_parser(
        "inspect", help="read a bundle's metadata")
    v_mod_insp.add_argument("file", help="bundle path")
    v_mod_insp.add_argument("--full", action="store_true",
                            help="decrypt the sealed parts too (needs secret)")
    v_mod_insp.add_argument("--secret", default="",
                            help="sealing secret (prefer --secret-file)")
    v_mod_insp.add_argument("--secret-file", default="",
                            help="file holding the sealing secret")
    v_mod_insp.add_argument("--json", action="store_true",
                            help="Output as JSON")
    v_mod_unpack = model_sub.add_parser(
        "unpack", help="extract a bundle's acoustic + vocoder files")
    v_mod_unpack.add_argument("file", help="bundle path")
    v_mod_unpack.add_argument("--out-dir", required=True,
                              help="directory for the extracted files")
    v_mod_unpack.add_argument("--secret", default="",
                              help="sealing secret (prefer --secret-file)")
    v_mod_unpack.add_argument("--secret-file", default="",
                              help="file holding the sealing secret")
    v_mod_unpack.add_argument("--password", default="",
                              help="bundle password, when one is set")
    v_mod_unpack.add_argument("--allow-expired", action="store_true",
                              help="use an expired bundle anyway")
    v_mod_unpack.add_argument("--json", action="store_true",
                            help="Output as JSON")
    v_mod_reg = model_sub.add_parser(
        "register", help="register a bundle file as a model service")
    v_mod_reg.add_argument("file", help="bundle path")
    v_mod_reg.add_argument("--json", action="store_true",
                           help="Output as JSON")
    v_live_start = live_sub.add_parser(
        "start", help="join a LiveKit room and talk live")
    v_live_start.add_argument("--room", required=True,
                              help="LiveKit room name to join")
    v_live_start.add_argument("--turns", type=int, default=0,
                              help="max turns (0 = until you say goodbye)")
    v_live_start.add_argument("--profile", default="",
                              help="TTS voice profile name")
    v_live_start.add_argument("--device", default="",
                              help="device id (conversation identity; "
                                   "default livekit:<room>)")
    v_live_start.add_argument("--stt", default="tools",
                              choices=("tools", "local", "bridge"),
                              help="speech-to-text backend (same as "
                                   "nm voice call)")
    v_live_start.add_argument("--max-wait-remote", type=float, default=120.0,
                              help="seconds to wait for someone to join "
                                   "before giving up (default 120)")
    v_live_start.add_argument("--json", action="store_true",
                              help="Output as JSON")
    v_live_prov = live_sub.add_parser(
        "provision", help="install the livekit SDK (livekit + livekit-api)")
    v_live_prov.add_argument("--json", action="store_true",
                             help="Output as JSON")
    v_live_status = live_sub.add_parser(
        "status", help="live-call readiness (SDK, config, last call)")
    v_live_status.add_argument("--json", action="store_true",
                               help="Output as JSON")
    v_live_video = live_sub.add_parser(
        "video", help="live video in a LiveKit room: publish Devon's "
                      "video, watch the room")
    video_sub = v_live_video.add_subparsers(
        dest="voice_live_video_action", required=True)
    v_live_video_start = video_sub.add_parser(
        "start", help="join a LiveKit room and publish video")
    v_live_video_start.add_argument("--room", required=True,
                                    help="LiveKit room name to join")
    v_live_video_start.add_argument(
        "--source", default="title",
        choices=("title", "image", "scene", "rig"),
        help="what the video track shows: title (a live card with "
             "the room and the clock), image (a still file), scene "
             "(a motion-studio design, rendered live), rig (a "
             "VTuber rig driven by a BVH take)")
    v_live_video_start.add_argument(
        "--image", default="",
        help="still-image path, for --source image")
    v_live_video_start.add_argument(
        "--rig", default="",
        help="rig definition JSON, for --source rig "
             "(empty = bundled default rig)")
    v_live_video_start.add_argument(
        "--bvh", default="",
        help="BVH take path, for --source rig")
    v_live_video_start.add_argument(
        "--design", default="",
        help="motion-studio design as JSON, for --source scene")
    v_live_video_start.add_argument(
        "--text", default="",
        help="caption text for a scene source")
    v_live_video_start.add_argument(
        "--duration", type=float, default=0.0,
        help="scene length in seconds (default 30; loops until stopped)")
    v_live_video_start.add_argument(
        "--fps", type=float, default=15.0,
        help="publish rate (default 15)")
    v_live_video_start.add_argument(
        "--width", type=int, default=640, help="publish width")
    v_live_video_start.add_argument(
        "--height", type=int, default=360, help="publish height")
    v_live_video_start.add_argument(
        "--max-duration", type=float, default=0.0,
        help="stop after this many seconds (0 = until stopped)")
    v_live_video_start.add_argument(
        "--no-loop", dest="loop", action="store_false",
        help="a scene source ends the session at the scene end "
             "instead of looping")
    v_live_video_start.add_argument(
        "--face-watch", action="store_true",
        help="watch the room's video with the facemesh rung (who is "
             "on camera, smiling, blinking, head pose); when "
             "mediapipe or the model is absent the report says so "
             "and the video still runs")
    v_live_video_start.add_argument("--json", action="store_true",
                                    help="Output as JSON")
    v_live_video_status = video_sub.add_parser(
        "status", help="live-video readiness (SDK, config, last video)")
    v_live_video_status.add_argument("--json", action="store_true",
                                     help="Output as JSON")
    v_live_video_end = video_sub.add_parser(
        "end", help="end the live video session, show its report")
    v_live_video_end.add_argument("--json", action="store_true",
                                  help="Output as JSON")
    v_live_video_snapshot = video_sub.add_parser(
        "snapshot", help="the latest snapshot of a room's video")
    v_live_video_snapshot.add_argument(
        "--identity", default="",
        help="the publisher to look at (empty = the only publisher)")
    v_live_video_snapshot.add_argument("--json", action="store_true",
                                       help="Output as JSON")
    v_probe.add_argument("--json", action="store_true",
                         help="Output as JSON")


def _build_cmd_mocap_102(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: mocap."""
    mocap = sub.add_parser("mocap", aliases=CLI_ALIASES["mocap"],
        help="motion-capture state and the VTuber rig",
        description=("nm mocap status\\n"
                     "nm mocap rig list | load [--rig PATH] "
                     "[--dialect bvh|xsens] [--remap PATH] "
                     "[--width N] [--height N] [--fps N] "
                     "[--smooth F]\\n"
                     "nm mocap rig status [--session NAME]\\n"
                     "nm mocap rig pose [--session NAME] "
                     "[--frame '{joint: [values]}'] [--from-store] "
                     "[--face '{...}'] [--text TEXT]\\n"
                     "nm mocap rig render [--session NAME] "
                     "--out PATH.png\\n"
                     "nm mocap rig drive --bvh PATH [--session NAME] "
                     "[--text TEXT] [--out DIR]\\n"
                     "nm mocap rig export --bvh PATH --out PATH.bvh "
                     "[--session NAME] [--text TEXT]\\n"
                     "nm mocap ingest start [--source live|fixture|"
                     "file] [--dir PATH] [--fps N] [--wide] "
                     "[--depth-cull MM] [--left-cull MM] "
                     "[--right-cull MM] [--xoff MM] [--yoff MM] "
                     "[--zoff MM] [--stride N] [--max-frames N] "
                     "[--zmq-endpoint ADDR] [--zmq-mode bind|"
                     "connect] [--zmq-send-timeout MS] [--no-store] "
                     "[--no-zmq] "
                     "[--session NAME]\\n"
                     "nm mocap ingest stop [--session NAME]\\n"
                     "nm mocap ingest status [--session NAME]\\n"
                     "nm mocap ingest tick [--session NAME] "
                     "[--frames N]\\n"
                     "nm mocap ingest publish [--source live|"
                     "fixture|file] [--dir PATH] [ingest options]\n"
                     "nm mocap mvn listen [--session NAME] "
                     "[--host HOST] [--port N] [--legacy]\\n"
                     "nm mocap mvn send [--session NAME] "
                     "[--host HOST] [--port N] [--avatar N]\\n"
                     "nm mocap mvn replay --pcap PATH [--session NAME] "
                     "[--host HOST] [--port N]\\n"
                     "nm mocap mvn stop [--session NAME]\\n"
                     "nm mocap mvn status [--session NAME]\\n"
                     "nm mocap mvn decode --pcap PATH\\n"
                     "nm mocap mvn names\\n"
                     "nm mocap kinect record OUT.mkv [--frames N] "
                     "[--device N] [--timeout-ms MS] [--no-imu] "
                     "[--tag KEY=VALUE ...] [--color-format FMT] "
                     "[--color-resolution RES] [--depth-mode MODE] "
                     "[--camera-fps FPS]\\n"
                     "nm mocap kinect playback FILE.mkv [info|read|imu|"
                     "tag|attachment|tracks|data] [--count N] "
                     "[--direction next|previous] [--seek-usec N] "
                     "[--origin begin|end|device-time] [--name NAME] "
                     "[--track NAME]\\n"
                     "nm mocap kinect status"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    mocap.add_argument("--json", action="store_true",
                       help="Output as JSON")
    mocap_sub = mocap.add_subparsers(dest="mocap_action",
                                     required=True)
    mocap_sub.add_parser("status",
                         help="mocap store channels + engines")
    m_rig = mocap_sub.add_parser(
        "rig", help="the VTuber rig: load, pose, render, drive")
    m_rig_sub = m_rig.add_subparsers(dest="mocap_rig_verb",
                                     required=True)
    m_rig_sub.add_parser("list", help="loaded rig sessions")
    m_rig_load = m_rig_sub.add_parser(
        "load", help="load a rig under a session name")
    m_rig_load.add_argument(
        "--rig", default="",
        help="rig definition JSON (empty = bundled default rig)")
    m_rig_load.add_argument(
        "--dialect", default="bvh", choices=("bvh", "xsens"),
        help="remap dialect (default bvh)")
    m_rig_load.add_argument(
        "--remap", default="",
        help="remap table JSON (empty = bundled table)")
    m_rig_load.add_argument("--width", type=int, default=640)
    m_rig_load.add_argument("--height", type=int, default=360)
    m_rig_load.add_argument("--fps", type=float, default=15.0)
    m_rig_load.add_argument("--smooth", type=float, default=0.35)
    m_rig_status = m_rig_sub.add_parser(
        "status", help="a session's rig + remap + frame size")
    m_rig_pose = m_rig_sub.add_parser(
        "pose", help="drive one frame through the rig")
    m_rig_pose.add_argument(
        "--frame", default="",
        help="one mocap frame as JSON {joint: [values]}")
    m_rig_pose.add_argument(
        "--from-store", action="store_true",
        help="drive the latest frame off the skeleton channel")
    m_rig_pose.add_argument(
        "--require-fresh", action="store_true",
        help="refuse a stale store channel instead of flagging it")
    m_rig_pose.add_argument(
        "--face", default="",
        help="face input as JSON {blendshapes|viseme|text|"
             "openness|centroid|laughter}")
    m_rig_pose.add_argument("--text", default="",
                            help="spoken text (visemes follow it)")
    m_rig_render = m_rig_sub.add_parser(
        "render", help="render the current pose to a PNG")
    m_rig_render.add_argument("--out", default="",
                              help="PNG output path")
    m_rig_drive = m_rig_sub.add_parser(
        "drive", help="drive a BVH take and render it")
    m_rig_drive.add_argument("--bvh", default="",
                             help="BVH take path")
    m_rig_drive.add_argument("--text", default="",
                             help="spoken text (visemes follow it)")
    m_rig_drive.add_argument(
        "--out", default="",
        help="PNG output directory (empty = in-memory only)")
    m_rig_export = m_rig_sub.add_parser(
        "export", help="drive a BVH take and write it back as BVH")
    m_rig_export.add_argument("--bvh", default="",
                              help="BVH take path")
    m_rig_export.add_argument("--out", default="",
                              help="BVH output path")
    m_rig_export.add_argument("--text", default="",
                              help="spoken text (visemes follow it)")
    for _sub in (m_rig_load, m_rig_status, m_rig_pose, m_rig_render,
                 m_rig_drive, m_rig_export):
        _sub.add_argument("--session", default="default",
                          help="rig session name (default 'default')")
    m_mvn = mocap_sub.add_parser(
        "mvn", help="Xsens MVN wire: listen, send, replay, decode")
    m_mvn_sub = m_mvn.add_subparsers(dest="mocap_mvn_verb",
                                     required=True)
    m_mvn_listen = m_mvn_sub.add_parser(
        "listen", help="listen for MVN datagrams on UDP")
    m_mvn_listen.add_argument(
        "--host", default="0.0.0.0",
        help="bind host (default 0.0.0.0)")
    m_mvn_listen.add_argument(
        "--port", type=int, default=9763,
        help="UDP port (default 9763)")
    m_mvn_listen.add_argument(
        "--legacy", action="store_true",
        help="name segments by the spec 23-segment table")
    m_mvn_send = m_mvn_sub.add_parser(
        "send", help="send the latest store frame as one 02 datagram")
    m_mvn_send.add_argument(
        "--host", default="127.0.0.1",
        help="target host (default 127.0.0.1)")
    m_mvn_send.add_argument(
        "--port", type=int, default=9763,
        help="UDP port (default 9763)")
    m_mvn_send.add_argument(
        "--avatar", type=int, default=0,
        help="avatar ID in the datagram (default 0)")
    m_mvn_replay = m_mvn_sub.add_parser(
        "replay", help="replay a pcap of MVN packets to a host")
    m_mvn_replay.add_argument("--pcap", default="",
                              help="pcap file path")
    m_mvn_replay.add_argument(
        "--host", default="127.0.0.1",
        help="target host (default 127.0.0.1)")
    m_mvn_replay.add_argument(
        "--port", type=int, default=9763,
        help="UDP port (default 9763)")
    m_mvn_replay.add_argument(
        "--pace", type=float, default=5.0,
        help="ms between packets (default 5)")
    m_mvn_replay.add_argument(
        "--loop-gap", type=float, default=500.0,
        help="ms between loops (default 500)")
    m_mvn_sub.add_parser("stop", help="stop an MVN session")
    m_mvn_sub.add_parser("status", help="MVN sessions")
    m_mvn_decode = m_mvn_sub.add_parser(
        "decode", help="decode a pcap through the receiver, no UDP")
    m_mvn_decode.add_argument("--pcap", default="",
                              help="pcap file path")
    m_mvn_sub.add_parser(
        "names", help="the 2022 wire table + the spec 23-segment table")
    for _sub in (m_mvn_listen, m_mvn_send, m_mvn_replay):
        _sub.add_argument("--session", default="default",
                          help="MVN session name (default 'default')")
    m_mvn_sub.choices["stop"].add_argument(
        "--session", default="default",
        help="MVN session name (default 'default')")
    m_mvn_sub.choices["status"].add_argument(
        "--session", default="",
        help="one MVN session (empty = all sessions)")
    m_kinect = mocap_sub.add_parser(
        "kinect", help="Kinect record/playback: .mkv sessions")
    m_kinect_sub = m_kinect.add_subparsers(dest="mocap_kinect_verb",
                                           required=True)
    m_kinect_record = m_kinect_sub.add_parser(
        "record", help="record a live Kinect into a .mkv file")
    m_kinect_record.add_argument("out", help=".mkv output path")
    m_kinect_record.add_argument(
        "--frames", type=int, default=30,
        help="frames to record (default 30)")
    m_kinect_record.add_argument(
        "--device", type=int, default=0,
        help="device index (default 0)")
    m_kinect_record.add_argument(
        "--timeout-ms", type=int, default=1000,
        help="ms to wait for each capture (default 1000)")
    m_kinect_record.add_argument(
        "--no-imu", action="store_true",
        help="do not write the IMU track")
    m_kinect_record.add_argument(
        "--tag", dest="tags", action="append", default=[],
        help="tag to write, KEY=VALUE (repeatable)")
    m_kinect_record.add_argument(
        "--color-format", default="MJPG",
        help="color format: MJPG|NV12|YUY2|BGRA32 (default MJPG)")
    m_kinect_record.add_argument(
        "--color-resolution", default="720P",
        help="color resolution: OFF|720P|1080P|1440P|1536P|2160P|"
        "3072P (default 720P)")
    m_kinect_record.add_argument(
        "--depth-mode", default="WFOV_2X2BINNED",
        help="depth mode: OFF|NFOV_2X2BINNED|NFOV_UNBINNED|"
        "WFOV_2X2BINNED|WFOV_UNBINNED|PASSIVE_IR "
        "(default WFOV_2X2BINNED)")
    m_kinect_record.add_argument(
        "--camera-fps", default="30",
        help="camera fps: 5|15|30 (default 30)")
    m_kinect_playback = m_kinect_sub.add_parser(
        "playback", help="read a .mkv recording back")
    m_kinect_playback.add_argument("file", help=".mkv recording path")
    m_kinect_playback.add_argument(
        "op", nargs="?", default="info",
        choices=["info", "read", "imu", "tag", "attachment",
                 "tracks", "data"],
        help="what to read (default info)")
    m_kinect_playback.add_argument(
        "--count", type=int, default=5,
        help="captures/samples/blocks to read (default 5)")
    m_kinect_playback.add_argument(
        "--direction", default="next", choices=["next", "previous"],
        help="walk direction (default next)")
    m_kinect_playback.add_argument(
        "--seek-usec", type=int, default=None,
        help="seek to this device timestamp before reading")
    m_kinect_playback.add_argument(
        "--origin", default="begin",
        choices=["begin", "end", "device-time"],
        help="seek origin (default begin)")
    m_kinect_playback.add_argument(
        "--name", default="",
        help="tag/attachment name (op=tag|attachment)")
    m_kinect_playback.add_argument(
        "--track", default="",
        help="track name (op=data)")
    m_kinect_sub.add_parser("status", help="probe the Kinect SDKs")
    _shared['mocap_sub'] = mocap_sub


def _build_cmd_cloudcam_103(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: cloudcam."""
    mocap_sub = _shared['mocap_sub']
    cloudcam = sub.add_parser("cloudcam", aliases=CLI_ALIASES["cloudcam"],
        help="streamed point clouds: worker thread + ring buffer",
        description=("nm cloudcam start [--session NAME] "
                     "[--source zmq|store|file|idle] "
                     "[--endpoint tcp://*:8888] [--path FILE] "
                     "[--width N] [--height N] [--capacity N]\\n"
                     "nm cloudcam stop [--session NAME]\\n"
                     "nm cloudcam status [--session NAME]\\n"
                     "nm cloudcam list\\n"
                     "nm cloudcam tick [--session NAME]\\n"
                     "nm cloudcam stage [--session NAME]\\n"
                     "nm cloudcam export [--session NAME] --out PATH.ply\\n"
                     "nm cloudcam render [--session NAME] --out PATH.png "
                     "[--view top|front] [--img-width N] "
                     "[--img-height N]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    cloudcam.add_argument("--json", action="store_true",
                          help="Output as JSON")
    cloudcam_sub = cloudcam.add_subparsers(dest="cloudcam_action",
                                           required=True)
    cloudcam_sub.add_parser("list", help="loaded cloudcam sessions")
    cloudcam_sub.add_parser("status",
                            help="one session's stream state")
    cloudcam_sub.add_parser("stop", help="stop a session's poller")
    cloudcam_sub.add_parser("tick",
                            help="stage the latest frame")
    cloudcam_sub.add_parser("stage",
                            help="stage the latest frame")
    cc_start = cloudcam_sub.add_parser(
        "start", help="open a stream under a session name")
    cc_start.add_argument(
        "--source", default="idle",
        choices=("idle", "zmq", "store", "file"),
        help="frame source (default idle)")
    cc_start.add_argument("--endpoint", default="",
                          help="ZeroMQ endpoint (default tcp://*:8888)")
    cc_start.add_argument("--path", default="",
                          help="frames file (.json or .ply)")
    cc_start.add_argument("--width", type=int, default=256,
                          help="stage grid width (default 256)")
    cc_start.add_argument("--height", type=int, default=256,
                          help="stage grid height (default 256)")
    cc_start.add_argument("--capacity", type=int, default=10,
                          help="ring frames (default 10)")
    cc_export = cloudcam_sub.add_parser(
        "export", help="write the latest frame as PLY")
    cc_export.add_argument("--out", default="",
                           help="PLY output path")
    cc_render = cloudcam_sub.add_parser(
        "render", help="render the latest frame as a PNG projection")
    cc_render.add_argument("--out", default="",
                           help="PNG output path")
    cc_render.add_argument("--view", default="top",
                           choices=("top", "front"),
                           help="projection view (default top)")
    cc_render.add_argument("--img-width", dest="width_png", type=int,
                           default=640, help="PNG width (default 640)")
    cc_render.add_argument("--img-height", dest="height_png", type=int,
                           default=360, help="PNG height (default 360)")
    for _sub in (cloudcam_sub.choices["status"],
                 cloudcam_sub.choices["stop"],
                 cloudcam_sub.choices["tick"],
                 cloudcam_sub.choices["stage"], cc_start, cc_export,
                 cc_render):
        _sub.add_argument("--session", default="default",
                          help="cloudcam session name (default 'default')")
    m_ingest = mocap_sub.add_parser(
        "ingest", help="Kinect -> point cloud -> ZeroMQ ingestion")
    m_ingest_sub = m_ingest.add_subparsers(
        dest="mocap_ingest_verb", required=True)
    m_ingest_start = m_ingest_sub.add_parser(
        "start", help="start a polling ingest session")
    m_ingest_stop = m_ingest_sub.add_parser(
        "stop", help="stop and drop an ingest session")
    m_ingest_status = m_ingest_sub.add_parser(
        "status", help="an ingest session's frames/points/drops")
    m_ingest_tick = m_ingest_sub.add_parser(
        "tick", help="poll N frames by hand on a stopped session")
    m_ingest_tick.add_argument("--frames", type=int, default=1)
    m_ingest_publish = m_ingest_sub.add_parser(
        "publish", help="one frame, no session")
    for _sub in (m_ingest_start, m_ingest_publish):
        _sub.add_argument(
            "--source", default="fixture",
            choices=("live", "fixture", "file"),
            help="capture source (default fixture)")
        _sub.add_argument(
            "--dir", default="",
            help="recorded-frames directory (file source)")
        _sub.add_argument("--fps", type=float, default=30.0)
        _sub.add_argument("--wide", action="store_true",
                          help="wide FOV depth at 15 fps")
        _sub.add_argument("--depth-cull", type=int, default=0)
        _sub.add_argument("--left-cull", type=int, default=0)
        _sub.add_argument("--right-cull", type=int, default=0)
        _sub.add_argument("--xoff", type=int, default=0)
        _sub.add_argument("--yoff", type=int, default=0)
        _sub.add_argument("--zoff", type=int, default=0)
        _sub.add_argument("--stride", type=int, default=16)
        _sub.add_argument("--max-frames", type=int, default=0)
        _sub.add_argument("--zmq-endpoint", default="tcp://*:8888")
        _sub.add_argument("--zmq-mode", default="bind",
                          choices=("bind", "connect"))
        _sub.add_argument("--zmq-send-timeout", type=int, default=1000,
                          help="ms a ZeroMQ send waits for a consumer "
                          "(default 1000)")
        _sub.add_argument("--no-store", action="store_true",
                          help="skip the mocap store publish")
        _sub.add_argument("--no-zmq", action="store_true",
                          help="skip the ZeroMQ publish")
        _sub.add_argument("--device", type=int, default=0)
        _sub.add_argument("--timeout", type=int, default=1000)
    for _sub in (m_ingest_start, m_ingest_stop, m_ingest_tick):
        _sub.add_argument("--session", default="default",
                          help="ingest session name (default 'default')")
    m_ingest_status.add_argument(
        "--session", default="",
        help="ingest session name (empty = all sessions)")


def _build_cmd_show_104(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: show."""
    show = sub.add_parser("show", aliases=CLI_ALIASES["show"],
        help="one live run of mocap + rig + cloudcam, through named states",
        description=("nm show create [--session NAME] [--take PATH.bvh] "
                     "[--rig NAME] [--cloudcam NAME] "
                     "[--cloudcam-source zmq|store|file|idle] "
                     "[--endpoint tcp://*:8888] [--path FILE] "
                     "[--fps N] [--render-dir DIR] "
                     "[--export-path PATH.bvh]\\n"
                     "nm show list\\n"
                     "nm show status [--session NAME]\\n"
                     "nm show start [--session NAME]\\n"
                     "nm show pause [--session NAME]\\n"
                     "nm show resume [--session NAME]\\n"
                     "nm show stop [--session NAME]\\n"
                     "nm show tick [--session NAME]\\n"
                     "nm show run [--session NAME] [--ticks N] "
                     "[--interval SECONDS] [--export PATH.bvh]\\n"
                     "nm show events [--session NAME] [--limit N]\\n"
                     "nm show export [--session NAME] --out PATH.bvh\\n"
                     "nm show web [--session NAME] --out DIR [--ticks N] "
                     "[--max-frames N] [--width W] [--height H] "
                     "[--title TITLE] [--overwrite]\\n"
                     "nm show serve --out DIR [--port N] [--host HOST]\\n"
                     "nm show unserve --out DIR\\n"
                     "nm show attach-rig [--session NAME] <rig session>\\n"
                     "nm show attach-cloudcam [--session NAME] "
                     "<cloudcam session>\\n"
                     "nm show load-take [--session NAME] --take PATH.bvh\\n"
                     "nm show drop [--session NAME]\\n"
                     "nm show shows|home|actions|states|phases|"
                     "demos|latest"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    show.add_argument("--json", action="store_true",
                      help="Output as JSON")
    show_sub = show.add_subparsers(dest="show_action", required=True)
    show_sub.add_parser("list", help="loaded shows")
    show_sub.add_parser("shows", help="loaded shows, paged")
    show_sub.add_parser("home", help="the show home")
    show_sub.add_parser("actions", help="the show action catalogue")
    show_sub.add_parser("states", help="the named states + exits")
    show_sub.add_parser("phases", help="the schedule phases")
    show_sub.add_parser("demos", help="demo servers running now")
    show_sub.add_parser("latest", help="the most recently loaded show")
    show_sub.add_parser("status", help="one show's state")
    show_sub.add_parser("start", help="arm, then go live")
    show_sub.add_parser("pause", help="hold the show")
    show_sub.add_parser("resume", help="resume a paused show")
    show_sub.add_parser("stop", help="stop the show")
    show_sub.add_parser("tick", help="one schedule step")
    show_run = show_sub.add_parser("run", help="run bounded ticks")
    show_run.add_argument("--ticks", type=int, default=30,
                          help="ticks to run (1..3600, default 30)")
    show_run.add_argument("--interval", type=float, default=0.0,
                          help="seconds between ticks (default 0)")
    show_run.add_argument("--export", default="",
                          help="BVH path to export after the run")
    show_events = show_sub.add_parser("events", help="the show's journal")
    show_events.add_argument("--limit", type=int, default=50,
                             help="events to show (default 50)")
    show_export = show_sub.add_parser(
        "export", help="write the driven poses as BVH")
    show_export.add_argument("--out", default="",
                             help="BVH output path")
    show_web = show_sub.add_parser(
        "web", help="export the show as a hosted demo (static site)")
    show_web.add_argument("--out", default="",
                          help="demo directory to write")
    show_web.add_argument("--ticks", type=int, default=30,
                          help="ticks to run when the show has no "
                               "poses yet (1..3600, default 30)")
    show_web.add_argument("--max-frames", type=int, default=450,
                          help="frames to export at most (1..900, "
                               "default 450)")
    show_web.add_argument("--width", type=int, default=0,
                          help="frame width in pixels (default: the "
                               "rig session's)")
    show_web.add_argument("--height", type=int, default=0,
                          help="frame height in pixels (default: the "
                               "rig session's)")
    show_web.add_argument("--title", default="",
                          help="page title (default: the show name)")
    show_web.add_argument("--overwrite", action="store_true",
                          help="allow a non-empty output directory")
    show_serve = show_sub.add_parser(
        "serve", help="serve an exported demo on loopback "
                      "(foreground, Ctrl-C stops it)")
    show_serve.add_argument("--out", default="",
                            help="demo directory to serve")
    show_serve.add_argument("--port", type=int, default=0,
                            help="port to bind (default: ephemeral)")
    show_serve.add_argument("--host", default="127.0.0.1",
                            help="host to bind (default 127.0.0.1; "
                                 "0.0.0.0 exposes it on the network)")
    show_unserve = show_sub.add_parser(
        "unserve", help="stop serving a demo started in this process")
    show_unserve.add_argument("--out", default="",
                              help="demo directory to stop serving")
    show_attach_rig = show_sub.add_parser(
        "attach-rig", help="attach a rig session")
    show_attach_rig.add_argument("value", help="rig session name")
    show_attach_cc = show_sub.add_parser(
        "attach-cloudcam", help="attach a cloudcam session")
    show_attach_cc.add_argument("value", help="cloudcam session name")
    show_load_take = show_sub.add_parser(
        "load-take", help="load a BVH/JSON take")
    show_load_take.add_argument("--take", default="",
                                help="BVH or JSON take path")
    show_create = show_sub.add_parser("create", help="load a show")
    show_create.add_argument("--take", default="",
                             help="BVH or JSON take path")
    show_create.add_argument("--rig", default="",
                             help="rig session name")
    show_create.add_argument("--cloudcam", default="",
                             help="cloudcam session name")
    show_create.add_argument("--cloudcam-source", default="",
                             choices=("", "idle", "zmq", "store", "file"),
                             help="cloudcam source (default none)")
    show_create.add_argument("--endpoint", default="",
                             help="ZeroMQ endpoint (default tcp://*:8888)")
    show_create.add_argument("--path", default="",
                             help="frames file (.json or .ply)")
    show_create.add_argument("--fps", type=float, default=15.0,
                             help="show fps (default 15)")
    show_create.add_argument("--render-dir", default="",
                             help="PNG per tick, written here")
    show_create.add_argument("--export-path", default="",
                             help="BVH path, auto-exported on stop")
    show_sub.add_parser("drop", help="stop and drop a show")
    for _sub in (show_sub.choices["status"],
                 show_sub.choices["start"],
                 show_sub.choices["pause"],
                 show_sub.choices["resume"],
                 show_sub.choices["stop"],
                 show_sub.choices["tick"], show_run, show_events,
                 show_export, show_web, show_attach_rig, show_attach_cc,
                 show_load_take, show_create,
                 show_sub.choices["drop"]):
        _sub.add_argument("--session", default="default",
                          help="show name (default 'default')")


def _build_cmd_vtuber_105(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: vtuber."""
    vtuber = sub.add_parser("vtuber", aliases=CLI_ALIASES["vtuber"],
        help="a scripted character performance on a stage",
        description=("nm vtuber character [<path.json>] [--name NAME]\\n"
                     "nm vtuber act [<path.vtact.json>] [--name NAME]\\n"
                     "nm vtuber perform [--session NAME] --act NAME "
                     "--character NAME\\n"
                     "nm vtuber cue [--session NAME] --kind say|expression|"
                     "gesture|camera --value VALUE [--duration SECONDS]\\n"
                     "nm vtuber live [--session NAME] --receiver NAME | "
                     "--detach\\n"
                     "nm vtuber status [--session NAME]\\n"
                     "nm vtuber tick [--session NAME]\\n"
                     "nm vtuber stop [--session NAME]\\n"
                     "nm vtuber list\\n"
                     "nm vtuber drop [--session NAME]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    vtuber.add_argument("--json", action="store_true",
                        help="Output as JSON")
    vtuber_sub = vtuber.add_subparsers(dest="vtuber_action",
                                       required=True)
    vtuber_character = vtuber_sub.add_parser(
        "character", help="load a character JSON (or list them)")
    vtuber_character.add_argument("path", nargs="?", default="",
                                  help="character JSON path")
    vtuber_character.add_argument("--name", default="",
                                  help="load name (default: file name)")
    vtuber_act = vtuber_sub.add_parser(
        "act", help="load a .vtact.json act (or list them)")
    vtuber_act.add_argument("path", nargs="?", default="",
                            help="act .vtact.json path")
    vtuber_act.add_argument("--name", default="",
                            help="load name (default: file name)")
    vtuber_perform = vtuber_sub.add_parser(
        "perform", help="attach an act to a show and start it")
    vtuber_perform.add_argument("--act", default="",
                                help="act name")
    vtuber_perform.add_argument("--character", default="",
                                help="character name")
    vtuber_cue = vtuber_sub.add_parser(
        "cue", help="an audience cue into a running show")
    vtuber_cue.add_argument("--kind", default="",
                            choices=("", "say", "expression",
                                    "gesture", "camera"),
                            help="cue kind")
    vtuber_cue.add_argument("--value", default="",
                            help="what the cue says / names")
    vtuber_cue.add_argument("--duration", type=float, default=0.0,
                            help="seconds (default: natural)")
    vtuber_live = vtuber_sub.add_parser(
        "live", help="attach a live MVN receiver (or detach it)")
    vtuber_live.add_argument("--receiver", default="",
                             help="MVN receiver session name")
    vtuber_live.add_argument("--detach", action="store_true",
                             help="detach the live receiver")
    vtuber_sub.add_parser("status", help="one show's performance")
    vtuber_sub.add_parser("tick", help="one schedule step")
    vtuber_sub.add_parser("stop", help="detach the act, stop the show")
    vtuber_sub.add_parser("list", help="characters, acts, shows")
    vtuber_sub.add_parser("drop", help="stop and drop a show")
    for _sub in (vtuber_sub.choices["status"],
                 vtuber_sub.choices["tick"],
                 vtuber_sub.choices["stop"],
                 vtuber_perform, vtuber_cue, vtuber_live,
                 vtuber_sub.choices["drop"]):
        _sub.add_argument("--session", default="default",
                          help="show name (default 'default')")


def _build_cmd_sceneproject_106(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: sceneproject."""
    sceneproject = sub.add_parser(
        "sceneproject", aliases=CLI_ALIASES["sceneproject"],
        help="one directory tying scenes, takes, rigs and assets together",
        description=("nm sceneproject create <name> [--root DIR] "
                     "[--description TEXT] [--category TEXT]\n"
                     "nm sceneproject list\n"
                     "nm sceneproject status [--name NAME]\n"
                     "nm sceneproject open <path>\n"
                     "nm sceneproject import-uproject <path.uproject> "
                     "[--root DIR]\n"
                     "nm sceneproject validate [--name NAME]\n"
                     "nm sceneproject add-scene <path> [--name NAME] "
                     "[--entry NAME] [--link]\n"
                     "nm sceneproject add-take <path> [--name NAME] "
                     "[--entry NAME] [--link]\n"
                     "nm sceneproject add-rig <path> [--name NAME] "
                     "[--entry NAME] [--link]\n"
                     "nm sceneproject add-asset <path> [--name NAME] "
                     "[--entry NAME] [--kind KIND] [--link]\n"
                     "nm sceneproject remove <kind> <entry> [--name NAME] "
                     "[--delete-file]\n"
                     "nm sceneproject set-default <scene> [--name NAME]\n"
                     "nm sceneproject open-scene <scene> [--name NAME]\n"
                     "nm sceneproject take-path <take> [--name NAME]\n"
                     "nm sceneproject export --out DIR [--name NAME]\n"
                     "nm sceneproject bind-show [--name NAME] "
                     "[--show NAME] [--take NAME]\n"
                     "nm sceneproject drop [--name NAME]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sceneproject.add_argument("--json", action="store_true",
                              help="Output as JSON")
    sceneproject_sub = sceneproject.add_subparsers(
        dest="sceneproject_action", required=True)
    sceneproject_sub.add_parser("list", help="loaded projects")
    sceneproject_sub.add_parser("status", help="one project's state")
    sceneproject_sub.add_parser("validate",
                                help="every problem with the project")
    sceneproject_create = sceneproject_sub.add_parser(
        "create", help="scaffold a project")
    sceneproject_create.add_argument("project_name",
                                     help="project name")
    sceneproject_create.add_argument("--root", default=".",
                                     help="parent directory (default '.')")
    sceneproject_create.add_argument("--description", default="",
                                     help="project description")
    sceneproject_create.add_argument("--category", default="",
                                     help="project category")
    sceneproject_open = sceneproject_sub.add_parser(
        "open", help="open a .dvproject file or directory")
    sceneproject_open.add_argument("path", help=".dvproject or dir")
    sceneproject_import = sceneproject_sub.add_parser(
        "import-uproject", help="import a real UE .uproject")
    sceneproject_import.add_argument("path", help=".uproject file")
    sceneproject_import.add_argument("--root", default=".",
                                     help="parent directory (default '.')")
    for _verb, _help in (
            ("add-scene", "validate and add a Scene3D file"),
            ("add-take", "validate and add a BVH/JSON take"),
            ("add-rig", "validate and add a rig definition"),
            ("add-asset", "record a file as an asset")):
        _sp = sceneproject_sub.add_parser(_verb, help=_help)
        _sp.add_argument("path", help="file to add")
        _sp.add_argument("--entry", default="",
                         help="entry name (default: file stem)")
        _sp.add_argument("--link", action="store_true",
                         help="link the outside file instead of copying it")
        if _verb == "add-asset":
            _sp.add_argument("--kind", default="",
                             help="asset kind (default: from suffix)")
    sceneproject_remove = sceneproject_sub.add_parser(
        "remove", help="drop an entry")
    sceneproject_remove.add_argument(
        "kind", help="scenes|takes|rigs|assets")
    sceneproject_remove.add_argument("entry", help="entry name")
    sceneproject_remove.add_argument(
        "--delete-file", action="store_true",
        help="also delete a copied file (never a link target)")
    sceneproject_default = sceneproject_sub.add_parser(
        "set-default", help="name the default scene")
    sceneproject_default.add_argument("scene", help="scene entry name")
    sceneproject_open_scene = sceneproject_sub.add_parser(
        "open-scene", help="load a scene entry as a Scene3D")
    sceneproject_open_scene.add_argument("scene",
                                         help="scene entry name")
    sceneproject_take = sceneproject_sub.add_parser(
        "take-path", help="a take entry's path")
    sceneproject_take.add_argument("take", help="take entry name")
    sceneproject_export = sceneproject_sub.add_parser(
        "export", help="copy the project as a sealed bundle")
    sceneproject_export.add_argument("--out", required=True,
                                     help="bundle directory")
    sceneproject_bind = sceneproject_sub.add_parser(
        "bind-show", help="load a show over the project's take")
    sceneproject_bind.add_argument("--show", default="",
                                   help="show name (default: project name)")
    sceneproject_bind.add_argument("--take", default="",
                                   help="take entry (default: first take)")
    sceneproject_sub.add_parser("drop", help="forget a loaded project")
    for _sub in sceneproject_sub.choices.values():
        _sub.add_argument("--name", default="default",
                          help="project name (default 'default')")


def _build_cmd_facemcap_107(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: facemcap."""
    facemcap = sub.add_parser("facemcap", aliases=CLI_ALIASES["facemcap"],
        help="ARKit LiveLink CSV facial capture, as face takes",
        description=("nm facemcap load [--session NAME] --path "
                     "PATH.morph_anim.json|PATH.json|PATH.csv "
                     "[--mapping PATH|'arkit'] [--root NAME] "
                     "[--fps N]\\n"
                     "nm facemcap list\\n"
                     "nm facemcap status [--session NAME]\\n"
                     "nm facemcap drive [--session NAME] [--rig NAME] "
                     "[--render-dir DIR] [--export PATH.bvh]\\n"
                     "nm facemcap frame [--session NAME] "
                     "[--index N]\\n"
                     "nm facemcap export [--session NAME] "
                     "--out PATH.json\\n"
                     "nm facemcap render [--session NAME] [--rig NAME] "
                     "[--index N] --out PATH.png\\n"
                     "nm facemcap drop [--session NAME]\\n"
                     "nm facemcap attach [--session NAME] <show>"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    facemcap.add_argument("--json", action="store_true",
                          help="Output as JSON")
    facemcap_sub = facemcap.add_subparsers(dest="facemcap_action",
                                           required=True)
    facemcap_sub.add_parser("list", help="loaded face takes")
    facemcap_sub.add_parser("status", help="one take's state")
    fc_load = facemcap_sub.add_parser(
        "load", help="load a take from a manifest, JSON or CSV")
    fc_load.add_argument("--path", default="",
                         help="manifest (.morph_anim.json), "
                         "face-take (.json) or CSV path")
    fc_load.add_argument("--mapping", default="",
                         help="mapping path, or 'arkit' for the "
                         "bundled 52-name rename table")
    fc_load.add_argument("--root", default="",
                         help="animation root name (CSV loads)")
    fc_load.add_argument("--fps", type=float, default=None,
                         help="fps override (CSV loads)")
    fc_drive = facemcap_sub.add_parser(
        "drive", help="drive the take through a rig session")
    fc_drive.add_argument("--rig", default="default",
                          help="rig session name (default 'default')")
    fc_drive.add_argument("--render-dir", default="",
                          help="PNG per frame, written here")
    fc_drive.add_argument("--export", default="",
                          help="BVH path for the driven take")
    fc_frame = facemcap_sub.add_parser(
        "frame", help="one frame as data")
    fc_frame.add_argument("--index", type=int, default=0,
                          help="frame number (default 0)")
    fc_export = facemcap_sub.add_parser(
        "export", help="write the take as a face-take JSON")
    fc_export.add_argument("--out", default="",
                           help="JSON output path")
    fc_render = facemcap_sub.add_parser(
        "render", help="render one frame as a PNG")
    fc_render.add_argument("--rig", default="default",
                           help="rig session name (default 'default')")
    fc_render.add_argument("--index", type=int, default=0,
                           help="frame number (default 0)")
    fc_render.add_argument("--out", default="",
                           help="PNG output path")
    facemcap_sub.add_parser("drop", help="drop a take")
    fc_attach = facemcap_sub.add_parser(
        "attach", help="attach the take to a show")
    fc_attach.add_argument("show", help="show name")
    for _sub in (facemcap_sub.choices["status"], fc_load,
                 fc_drive, fc_frame, fc_export, fc_render,
                 facemcap_sub.choices["drop"], fc_attach):
        _sub.add_argument("--session", default="default",
                          help="face take name (default 'default')")


def _build_cmd_facemesh_108(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: facemesh."""
    facemesh = sub.add_parser("facemesh", aliases=CLI_ALIASES["facemesh"],
        help="MediaPipe Face Mesh capture, as face takes",
        description=("nm facemesh capture [--session NAME] --path "
                     "PATH.mp4 [--max-frames N]\\n"
                     "nm facemesh landmarks [--session NAME] --path "
                     "PATH.mp4|PATH.jpg [--max-frames N]\\n"
                     "nm facemesh status"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    facemesh.add_argument("--json", action="store_true",
                          help="Output as JSON")
    facemesh_sub = facemesh.add_subparsers(dest="facemesh_action",
                                           required=True)
    fm_capture = facemesh_sub.add_parser(
        "capture", help="run a video through Face Mesh and "
        "register the take")
    fm_capture.add_argument("--path", default="",
                            help="video file path")
    fm_capture.add_argument("--max-frames", type=int, default=None,
                            help="cap on frames read")
    fm_landmarks = facemesh_sub.add_parser(
        "landmarks", help="landmarks and blendshapes from an "
        "image or the first frames of a video")
    fm_landmarks.add_argument("--path", default="",
                              help="image or video file path")
    fm_landmarks.add_argument("--max-frames", type=int, default=1,
                              help="frames from a video (default 1)")
    facemesh_sub.add_parser("status", help="mediapipe / model / "
                            "ffmpeg availability")
    for _sub in (fm_capture, fm_landmarks,
                 facemesh_sub.choices["status"]):
        _sub.add_argument("--session", default="default",
                          help="face take name (default 'default')")


def _build_cmd_g2p_109(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: g2p."""
    g2p = sub.add_parser("g2p", aliases=CLI_ALIASES["g2p"],
        help="Pronounce English words in Arpabet",
        description=("nm g2p pronounce <word> [word ...]\n"
                     "nm g2p status\n"
                     "nm g2p tiers\n"
                     "nm g2p load <cmudict file>\n"
                     "nm g2p override <cmudict file>"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    g2p.add_argument("--json", action="store_true",
                     help="Output as JSON")
    g2p_sub = g2p.add_subparsers(dest="g2p_action", required=True)
    g2p_pronounce = g2p_sub.add_parser(
        "pronounce", help="pronounce words: lexicon -> learned GRU "
        "-> rules, with the source named per word")
    g2p_pronounce.add_argument("words", nargs="+",
                               help="words to pronounce")
    g2p_sub.add_parser("status", help="learned-rung availability "
                        "+ lexicon stats")
    g2p_sub.add_parser("tiers", help="the lexicon tiers in "
                        "precedence order — per-tier counts + files")
    g2p_load = g2p_sub.add_parser(
        "load", help="layer a CMUdict-format file into the user tier")
    g2p_load.add_argument("path", help="CMUdict-format file to load")
    g2p_override = g2p_sub.add_parser(
        "override", help="layer a CMUdict-format file into the "
        "overrides tier (the owner's corrections, highest precedence)")
    g2p_override.add_argument("path",
                              help="CMUdict-format file to load")


def _build_cmd_sentence_110(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: sentence."""
    sentence = sub.add_parser("sentence", aliases=CLI_ALIASES["sentence"],
        help="Sentence tokenization + segmentation for TTS input",
        description=("nm sentence split <text...> [--json]\n"
                     "nm sentence tokens <text...> [--json]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sentence.add_argument("--json", action="store_true",
                          help="Output as JSON")
    sentence_sub = sentence.add_subparsers(dest="sentence_action",
                                           required=True)
    s_split = sentence_sub.add_parser(
        "split", help="split text into sentences (abbreviation-"
        "aware: Dr./e.g./U.S.A. do not end one)")
    s_split.add_argument("text", nargs="+", help="text to split")
    s_tokens = sentence_sub.add_parser(
        "tokens", help="show the token stream the segmenter "
        "decides on")
    s_tokens.add_argument("text", nargs="+", help="text to tokenize")


def _build_cmd_smarthome_111(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: smarthome."""
    smarthome = sub.add_parser("smarthome", aliases=CLI_ALIASES["smarthome"],
        help="Smart home devices — WeMo + Z-Wave: discover, read, "
             "control (gated), subscribe",
        description=("nm smarthome discover | list | status --device "
                     "ID|NAME | on|off|toggle --device ID|NAME | "
                     "brightness --device ID|NAME --value 0-100 | "
                     "enable|disable --device ID|NAME | gate | subscribe "
                     "--device ID|NAME | unsubscribe --sid SID | "
                     "subscriptions | events [--sid SID] | health"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    smarthome.add_argument("--json", action="store_true",
                           help="Output as JSON")
    smarthome_sub = smarthome.add_subparsers(dest="smarthome_action",
                                             required=True)
    smarthome_sub.add_parser("discover", help="scan for devices (SSDP)")
    smarthome_sub.add_parser("list", help="cached devices, no scan")
    smarthome_sub.add_parser("health", help="backends + gate status")
    smarthome_sub.add_parser("gate", help="recorded control enables")
    smarthome_sub.add_parser("subscriptions",
                             help="live event subscriptions")
    sm_events = smarthome_sub.add_parser(
        "events", help="recorded subscription events")
    sm_events.add_argument("--sid", default="",
                           help="one subscription id (default all)")
    sm_unsub = smarthome_sub.add_parser(
        "unsubscribe", help="end one subscription")
    sm_unsub.add_argument("--sid", default="",
                          help="subscription id")
    for _name in ("status", "on", "off", "toggle", "subscribe",
                  "enable", "disable"):
        _sub = smarthome_sub.add_parser(_name, help=f"{_name} a device")
        _sub.add_argument("--device", default="",
                          help="device id or friendly name")
    sm_bright = smarthome_sub.add_parser(
        "brightness", help="set brightness percent (dimmers)")
    sm_bright.add_argument("--device", default="",
                           help="device id or friendly name")
    sm_bright.add_argument("--value", type=int, default=None,
                           help="brightness percent 0-100")
    # Wave 28: HomeHub command groups (devices|rooms|scenes|
    # routines|presence|energy|safety|away|control|sun|hub|tick),
    # same grammar as chat/tool via the shared surface layer.
    from .commands.smarthome import register_hub_subparsers
    register_hub_subparsers(smarthome_sub)


def _build_cmd_installed_112(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: installed."""
    installed = sub.add_parser("installed", aliases=CLI_ALIASES["installed"],
        help="Installed apps on this machine — list, search, launch, "
             "running, focus, kill",
        description=("nm installed list [--source desktop|path|registry|"
                     "start_menu|winget|bundle] [--limit N] [--all] "
                     "[--refresh]\n"
                     "nm installed search <query...>\n"
                     "nm installed launch <name...> [--args ...] "
                     "[--session ID]\n"
                     "nm installed running [name...]\n"
                     "nm installed focus <name|pid|window> "
                     "[--session ID]\n"
                     "nm installed kill <name|pid|window> "
                     "[--session ID]\n"
                     "nm installed refresh\n"
                     "nm installed status\n"
                     "(--json goes before the action: "
                     "`nm installed --json list`, or globally as "
                     "`nm --json installed list`)\n"
                     "The inventory is cached (TTL NM_APPS_CACHE_TTL_"
                     "SECONDS, default 900); list/search say how stale "
                     "it is, refresh re-scans now. Launch/focus/kill "
                     "act through the computer organ."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    installed.add_argument("--json", action="store_true",
                           default=argparse.SUPPRESS,
                           help="Output as JSON (also honours the global "
                                "--json before the subcommand)")
    installed_sub = installed.add_subparsers(dest="installed_action",
                                             required=True)
    inst_list = installed_sub.add_parser(
        "list", help="the cached inventory (staleness labelled)")
    inst_list.add_argument("--source", default="",
                           help="comma-separated sources to keep, e.g. "
                                "desktop,path")
    inst_list.add_argument("--limit", type=int, default=0,
                           help="max rows (0 = all)")
    inst_list.add_argument("--all", action="store_true",
                           help="include hidden (NoDisplay) entries")
    inst_list.add_argument("--refresh", action="store_true",
                           help="re-scan before listing")
    inst_search = installed_sub.add_parser(
        "search", help="substring over name/publisher/executable")
    inst_search.add_argument("query", nargs="+", help="search text")
    inst_search.add_argument("--source", default="",
                             help="comma-separated sources to keep")
    inst_search.add_argument("--limit", type=int, default=0,
                             help="max rows (0 = all)")
    inst_launch = installed_sub.add_parser(
        "launch", help="launch an installed app by name")
    inst_launch.add_argument("name", nargs="+", help="app name")
    inst_launch.add_argument("--args", nargs=argparse.REMAINDER,
                             default=[],
                             help="extra arguments to the app (everything "
                                  "after --args, e.g. --args --fast)")
    inst_launch.add_argument("--session", default="",
                             help="desktop session id (default: open one)")
    inst_running = installed_sub.add_parser(
        "running", help="running instances of an app (or every app)")
    inst_running.add_argument("name", nargs="*", default=[],
                              help="app name (omit for every app)")
    for _verb in ("focus", "kill"):
        _sub = installed_sub.add_parser(
            _verb, help=f"{_verb} a running app by name, pid or window")
        _sub.add_argument("target", nargs="+",
                          help="app name, pid, or window id")
        _sub.add_argument("--session", default="",
                          help="desktop session id")
    installed_sub.add_parser("refresh",
                             help="re-scan the machine now")
    installed_sub.add_parser("status",
                             help="cache provenance + TTL")


def _build_cmd_host_113(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: host."""
    host = sub.add_parser("host", aliases=CLI_ALIASES["host"],
        help="the host machine itself — processes, host services, "
             "clipboard, notify, volume, brightness, display, "
             "settings, camera, mic",
        description=("nm host status | processes [--name X] "
                     "[--limit N] [--sort cpu|mem|pid|name] | services "
                     "[--name X] | service <start|stop|restart|status> "
                     "--name X | clipboard <read|write> [text] | notify "
                     "--title T [--body B] | volume <get|set|mute|unmute> "
                     "[--level N] | brightness <get|set> [--level N] | "
                     "display | settings [target] | camera [--out PATH] "
                     "| mic [--out PATH] [--seconds N]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    host.add_argument("--json", action="store_true",
                      help="Output as JSON")
    host_sub = host.add_subparsers(dest="host_action")
    host_sub.add_parser("status", help="capability table for this host")
    h_proc = host_sub.add_parser("processes", help="list host processes")
    h_proc.add_argument("--name", default="",
                        help="filter by process/command name")
    h_proc.add_argument("--limit", type=int, default=0,
                        help="max rows (0 = unlimited)")
    h_proc.add_argument("--sort", default="cpu",
                        choices=["cpu", "mem", "pid", "name"],
                        help="sort order")
    h_svc = host_sub.add_parser("services", help="list host OS services")
    h_svc.add_argument("--name", default="",
                       help="filter by service name")
    h_svc1 = host_sub.add_parser(
        "service", help="start/stop/restart/status one host service")
    h_svc1.add_argument("service_verb", nargs="?", default="status",
                        choices=["start", "stop", "restart", "status"],
                        help="service action")
    h_svc1.add_argument("--name", default="", help="service name")
    h_clip = host_sub.add_parser("clipboard",
                                 help="read/write the host clipboard")
    h_clip.add_argument("clipboard_verb", nargs="?", default="read",
                        choices=["read", "write"], help="clipboard action")
    h_clip.add_argument("text", nargs="?", default="",
                        help="text to write (write only)")
    h_notify = host_sub.add_parser("notify",
                                   help="show an OS notification")
    h_notify.add_argument("--title", default="Devon",
                          help="notification title")
    h_notify.add_argument("--body", default="", help="notification body")
    h_vol = host_sub.add_parser("volume",
                                help="speaker volume: get/set/mute/unmute")
    h_vol.add_argument("volume_verb", nargs="?", default="get",
                       choices=["get", "set", "mute", "unmute"],
                       help="volume action")
    h_vol.add_argument("--level", type=int, default=50,
                       help="volume 0-100 (set only)")
    h_bri = host_sub.add_parser(
        "brightness", help="display brightness: get/set")
    h_bri.add_argument("brightness_verb", nargs="?", default="get",
                       choices=["get", "set"], help="brightness action")
    h_bri.add_argument("--level", type=int, default=50,
                       help="brightness 0-100 (set only)")
    host_sub.add_parser("display", help="connected displays + resolutions")
    h_set = host_sub.add_parser(
        "settings", help="open the OS settings app (optionally a panel)")
    h_set.add_argument("target", nargs="?", default="",
                       help="panel: wifi|bluetooth|sound|display|"
                            "network|privacy|about")
    h_cam = host_sub.add_parser("camera",
                                help="grab one frame from the host camera")
    h_cam.add_argument("--out", default="", help="output image path")
    h_cam.add_argument("--device", type=int, default=0,
                       help="camera index (default 0)")
    h_mic = host_sub.add_parser("mic",
                                help="record the host microphone")
    h_mic.add_argument("--out", default="", help="output wav path")
    h_mic.add_argument("--seconds", type=float, default=5.0,
                       help="seconds to record (default 5)")


def _build_cmd_os_114(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: os."""
    os_cmd = sub.add_parser("os", aliases=CLI_ALIASES["os"],
        help="Devon's own OS control plane — kernel, services, "
             "health, snapshots, resources",
        description=("nm os status | services | health | snapshots | "
                     "snapshot [label] | resources — the L6 kernel, the "
                     "same state /devonos and the devon_os tool drive. "
                     "Host OS services are `nm host services`."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    os_cmd.add_argument("--json", action="store_true",
                        help="Output as JSON")
    os_sub = os_cmd.add_subparsers(dest="os_action")
    os_sub.add_parser("status", help="live kernel snapshot")
    os_sub.add_parser("services", help="Devon's service registry")
    os_sub.add_parser("health", help="health monitor summary + checks")
    os_sub.add_parser("snapshots", help="snapshot list")
    os_snap = os_sub.add_parser("snapshot", help="create a snapshot")
    os_snap.add_argument("label", nargs="?", default="",
                         help="snapshot label")
    os_sub.add_parser("resources", help="resource budgets snapshot")


def _build_cmd_computer_115(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: computer."""
    computer = sub.add_parser("computer", aliases=CLI_ALIASES["computer"],
        help="Devon's own desktop — sessions, perceive, act, run, "
             "takeover, stop",
        description=("nm computer status | open | close | sessions | "
                     "perceive | act --kind KIND [--args JSON] | run "
                     "--goal GOAL | takeover | handback | stop | resume "
                     "— the same desktop /computer and the computer tool "
                     "drive."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    computer.add_argument("--json", action="store_true",
                          help="Output as JSON")
    computer_sub = computer.add_subparsers(dest="computer_action")
    computer_sub.add_parser("status", help="availability + sessions + gate")
    c_open = computer_sub.add_parser("open", help="open a desktop session")
    c_open.add_argument("--mission", default="",
                        help="owning mission label")
    c_close = computer_sub.add_parser("close",
                                      help="close a desktop session")
    c_close.add_argument("--session", default="", help="session id")
    computer_sub.add_parser("sessions", help="list desktop sessions")
    c_perc = computer_sub.add_parser(
        "perceive", help="screenshot + window list + pointer")
    c_perc.add_argument("--session", default="", help="session id")
    c_act = computer_sub.add_parser("act", help="one gated desktop action")
    c_act.add_argument("--kind", default="",
                       help="click|move|drag|scroll|key|type|launch|"
                            "focus|close_window|kill")
    c_act.add_argument("--args", default="",
                       help="JSON object of action args")
    c_act.add_argument("--session", default="", help="session id")
    c_run = computer_sub.add_parser(
        "run", help="drive the desktop toward a goal")
    c_run.add_argument("--goal", default="", help="what to achieve")
    c_run.add_argument("--max-steps", type=int, default=25,
                       help="step budget (default 25)")
    c_run.add_argument("--session", default="", help="session id")
    for _name in ("takeover", "handback", "stop", "resume"):
        _sub = computer_sub.add_parser(_name, help=f"{_name} the desktop")
        _sub.add_argument("--session", default="", help="session id")


def _build_cmd_game_116(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: game."""
    game = sub.add_parser("game", aliases=CLI_ALIASES["game"],
        help="Play the engine games — list, start, move, state, quit, render, leaderboard, tournament, season, ratings, onboarding",
        description=("nm game list\n"
                     "nm game start <name>\n"
                     "nm game move <text...>\n"
                     "nm game state\n"
                     "nm game quit\n"
                     "nm game render [--png PATH]\n"
                     "nm game leaderboard [game]\n"
                     "nm game tournament [id]\n"
                     "nm game season [group]\n"
                     "nm game ratings [game]\n"
                     "nm game onboarding [status|start|done <step>]\n"
                     "The same rooms the chat games play (local:cli), so a "
                     "game started here can be continued in chat."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    game.add_argument("--json", action="store_true",
                      help="Output as JSON")
    game_sub = game.add_subparsers(dest="game_action", required=True)
    game_sub.add_parser("list", help="list the playable games")
    g_start = game_sub.add_parser("start", help="start a game")
    g_start.add_argument("game_name", help="game name, e.g. laser")
    g_move = game_sub.add_parser("move", help="play a move")
    g_move.add_argument("game_move", nargs="+", help="move text, e.g. fire")
    game_sub.add_parser("state", help="show the live table")
    game_sub.add_parser("quit", help="leave the live game")
    g_render = game_sub.add_parser("render", help="show the live board")
    g_render.add_argument("--png", default="",
                          help="also save one frame as a PNG (laser only)")
    g_board = game_sub.add_parser(
        "leaderboard", help="the points board (same store as /game leaderboard)")
    g_board.add_argument("game_name", nargs="?", default="",
                         help="game name to narrow the board, e.g. wordchain")
    g_tourn = game_sub.add_parser(
        "tournament", help="list brackets, or show one bracket's standings")
    g_tourn.add_argument("tournament_id", nargs="?", default="",
                         help="tournament id (or id prefix)")
    g_season = game_sub.add_parser(
        "season", help="this quarter's group season board")
    g_season.add_argument("season_group", nargs="?", default="",
                          help="group id; omit for every group with a board")
    g_ratings = game_sub.add_parser(
        "ratings", help="the ELO boards (same store as /game ratings)")
    g_ratings.add_argument("game_name", nargs="?", default="",
                           help="game name to narrow the board")
    g_onb = game_sub.add_parser(
        "onboarding",
        help="new-player onboarding: boost + tutorial status "
             "(same store as /game onboarding)")
    g_onb.add_argument("onboarding_action", nargs="?", default="status",
                       help="status | start | done <step>")
    g_onb.add_argument("onboarding_step", nargs="?", default="",
                       help="tutorial step for done, e.g. math or "
                            "tutorial_math")


def _build_cmd_camwall_117(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: camwall."""
    camwall = sub.add_parser("camwall", aliases=CLI_ALIASES["camwall"],
        help="IP cameras wall — constantly refreshing cameras: load, "
             "start, export, serve",
        description=("nm camwall load [config] [--rows N] [--server "
                     "local|remote] | list | status [--wall NAME] | start "
                     "[--wall NAME] | stop [--wall NAME] | drop [--wall "
                     "NAME] | tick [--wall NAME] [--wait] | pause|resume|"
                     "focus --camera NAME [--wall NAME] | wall [--wall "
                     "NAME] | server --value local|remote [--wall NAME] | "
                     "rows --value N [--wall NAME] | add --camera "
                     "'{...}' [--wall NAME] | snapshot --camera NAME "
                     "--output PATH [--wall NAME] | export --output DIR "
                     "[--wall NAME] [--title T] [--overwrite] | serve "
                     "--output DIR [--host H] [--port N] | unserve "
                     "--output DIR | served"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    camwall.add_argument("--json", action="store_true",
                         help="Output as JSON")
    camwall_sub = camwall.add_subparsers(dest="camwall_action",
                                         required=True)
    cw_load = camwall_sub.add_parser(
        "load", help="load a wall from a cameras config")
    cw_load.add_argument("config", nargs="?", default=None,
                         help="cameras config path or JSON "
                              "(default ~/.nomorals/camwall/cameras.json)")
    cw_load.add_argument("--rows", type=int, default=2,
                         help="images per row, 1-6 (default 2)")
    cw_load.add_argument("--server", default="remote",
                         help="which host each camera uses: "
                              "local|remote (default remote)")
    cw_load.add_argument("--wall", default="default",
                         help="wall name (default default)")
    camwall_sub.add_parser("list", help="walls loaded now")
    for _name in ("status", "start", "stop", "drop", "tick", "wall"):
        _sub = camwall_sub.add_parser(_name, help=f"{_name} a wall")
        _sub.add_argument("--wall", default="default",
                          help="wall name (default default)")
        if _name == "tick":
            _sub.add_argument("--wait", action="store_true",
                              help="wait for the tick's fetches")
    for _name in ("pause", "resume", "focus"):
        _sub = camwall_sub.add_parser(_name, help=f"{_name} a camera")
        _sub.add_argument("--camera", default="",
                          help="camera name or id")
        _sub.add_argument("--wall", default="default",
                          help="wall name (default default)")
    cw_server = camwall_sub.add_parser(
        "server", help="which host each camera uses")
    cw_server.add_argument("--value", default="remote",
                           help="local|remote")
    cw_server.add_argument("--wall", default="default",
                           help="wall name (default default)")
    cw_rows = camwall_sub.add_parser(
        "rows", help="images per row (1-6)")
    cw_rows.add_argument("--value", type=int, default=2,
                         help="images per row")
    cw_rows.add_argument("--wall", default="default",
                         help="wall name (default default)")
    cw_add = camwall_sub.add_parser(
        "add", help="add a camera (JSON: name + full-url, or "
                    "remote-host + image)")
    cw_add.add_argument("--camera", dest="camera_json", default="{}",
                        help="camera as JSON")
    cw_add.add_argument("--wall", default="default",
                        help="wall name (default default)")
    cw_snap = camwall_sub.add_parser(
        "snapshot", help="save a camera's latest frame")
    cw_snap.add_argument("--camera", default="",
                         help="camera name or id")
    cw_snap.add_argument("--output", default="",
                         help="path to write the JPEG to")
    cw_snap.add_argument("--wall", default="default",
                         help="wall name (default default)")
    cw_export = camwall_sub.add_parser(
        "export", help="export the wall as a page")
    cw_export.add_argument("--output", default="",
                           help="directory to write the page to")
    cw_export.add_argument("--wall", default="default",
                           help="wall name (default default)")
    cw_export.add_argument("--title", default="",
                           help="page title (default the wall name)")
    cw_export.add_argument("--overwrite", action="store_true",
                           help="export into a non-empty directory")
    cw_serve = camwall_sub.add_parser(
        "serve", help="serve an exported wall on loopback")
    cw_serve.add_argument("--output", default="",
                          help="exported wall directory")
    cw_serve.add_argument("--host", default="127.0.0.1",
                          help="bind host (default 127.0.0.1; 0.0.0.0 "
                               "exposes the wall on the network)")
    cw_serve.add_argument("--port", type=int, default=0,
                          help="port (default ephemeral)")
    cw_unserve = camwall_sub.add_parser(
        "unserve", help="stop serving an exported wall")
    cw_unserve.add_argument("--output", default="",
                            help="exported wall directory")
    camwall_sub.add_parser("served", help="wall servers running now")


def _build_cmd_env_118(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: env."""
    env = sub.add_parser("env", aliases=CLI_ALIASES["env"],
        help="Environment variables — get, list, check, status, dotenv",
        description=("nm env get <NAME> [--show] | list [PREFIX] [--all] | "
                     "check <NAME...> [--as string|bool|int|float|seconds|"
                     "path] | status | dotenv [PATH]\n"
                     "Read-only inspection: secret-named values are masked "
                     "unless --show is passed on this terminal. There is no "
                     "set subcommand — a fresh nm process cannot persist an "
                     "environment change past its own exit."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    env.add_argument("--json", action="store_true",
                     help="Output as JSON")
    env_sub = env.add_subparsers(dest="env_action", required=True)
    e_get = env_sub.add_parser("get",
                               help="show one variable (masked if secret)")
    e_get.add_argument("name", help="variable name")
    e_get.add_argument("--show", action="store_true",
                       help="reveal a secret value on this terminal")
    e_list = env_sub.add_parser("list", help="list variables by prefix")
    e_list.add_argument("prefix", nargs="?", default="",
                        help="prefix filter (default NM_)")
    e_list.add_argument("--all", action="store_true",
                        help="list every variable, any prefix")
    e_list.add_argument("--show", action="store_true",
                        help="reveal secret values on this terminal")
    e_check = env_sub.add_parser("check",
                                 help="required-var check by name")
    e_check.add_argument("names", nargs="+", help="variable names")
    e_check.add_argument("--as", dest="as_kind", default="string",
                         choices=["string", "bool", "int", "float",
                                  "seconds", "path"],
                         help="also parse the value as this type")
    env_sub.add_parser("status",
                       help="mapped / direct / ignored NM_* counts")
    e_dotenv = env_sub.add_parser(
        "dotenv", help="show what a .env file would load")
    e_dotenv.add_argument("path", nargs="?", default="",
                          help=".env file (default: first candidate)")


def _build_cmd_robot_119(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: robot."""
    robot = sub.add_parser("robot", aliases=CLI_ALIASES["robot"],
        help="Robot daemon — drive a robot, map where it is, find it again",
        description=("nm robot list | create [NAME] | status [NAME] | "
                     "drive <left> [right] [--seconds S] [NAME] | stop "
                     "[NAME] | start [NAME] | tick [NAME] | scan "
                     "[--ranges JSON | --source cloudcam|depth] [NAME] | "
                     "map [NAME] | localize [--ranges JSON] [NAME] | plan "
                     "--steps JSON [NAME] | serve [NAME] | unserve [NAME] | "
                     "served | blink [NAME] | battery [NAME] | attach "
                     "--kind loopback|serial [--port PATH] [NAME] | detach "
                     "[NAME] | drop [NAME] | export --output DIR [NAME] | "
                     "home | actions [FILTER] | errors [FILTER]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    robot.add_argument("--json", action="store_true",
                       help="Output as JSON")
    robot_sub = robot.add_subparsers(dest="robot_action", required=True)
    robot_sub.add_parser("list", help="robots now")
    robot_sub.add_parser("home", help="robot home directory")
    r_actions = robot_sub.add_parser("actions", help="action catalogue")
    r_actions.add_argument("robot_arg", nargs="?", default=None,
                           help="filter")
    r_errors = robot_sub.add_parser("errors", help="error codes")
    r_errors.add_argument("robot_arg", nargs="?", default=None,
                          help="filter")
    r_create = robot_sub.add_parser("create", help="make a robot")
    r_create.add_argument("robot", nargs="?", default="",
                          help="robot name (default default)")
    r_status = robot_sub.add_parser("status", help="one robot's state")
    r_status.add_argument("robot", nargs="?", default="",
                          help="robot name (default default)")
    r_drive = robot_sub.add_parser("drive", help="mogo motor speeds")
    r_drive.add_argument("left", type=int, help="left motor -100..100")
    r_drive.add_argument("right", type=int, nargs="?", default=None,
                         help="right motor -100..100 (default = left)")
    r_drive.add_argument("--seconds", type=float, default=None,
                         help="drive for this long, then stop")
    r_drive.add_argument("robot", nargs="?", default="",
                         help="robot name (default default)")
    r_stop = robot_sub.add_parser("stop", help="stop motors + plan")
    r_stop.add_argument("robot", nargs="?", default="",
                        help="robot name (default default)")
    r_start = robot_sub.add_parser("start", help="start the tick loop")
    r_start.add_argument("robot", nargs="?", default="",
                         help="robot name (default default)")
    r_tick = robot_sub.add_parser("tick", help="one manual step")
    r_tick.add_argument("robot", nargs="?", default="",
                        help="robot name (default default)")
    r_tick.add_argument("--dt", type=float, default=0.05,
                        help="step length in seconds (default 0.05)")
    r_scan = robot_sub.add_parser("scan", help="fold a scan into the map")
    r_scan.add_argument("robot", nargs="?", default="",
                        help="robot name (default default)")
    r_scan.add_argument("--ranges", default="",
                        help="scan JSON: {angles:[deg...], ranges:[m...]}")
    r_scan.add_argument("--source", default="",
                        help="cloudcam | depth (instead of --ranges)")
    r_scan.add_argument("--session", default="",
                        help="cloudcam session name")
    r_scan.add_argument("--depths", default="",
                        help="depth row JSON: [metres...]")
    r_scan.add_argument("--fov", type=float, default=None,
                        help="field of view in degrees (depth rows)")
    r_scan.add_argument("--max-range", type=float, default=None,
                        dest="max_range", help="sensor max range (m)")
    r_scan.add_argument("--beams", type=int, default=None,
                        help="beam count (cloudcam scans)")
    r_map = robot_sub.add_parser("map", help="counts + ascii map")
    r_map.add_argument("robot", nargs="?", default="",
                       help="robot name (default default)")
    r_map.add_argument("--width", type=int, default=80,
                       help="ascii width (default 80)")
    r_loc = robot_sub.add_parser("localize", help="re-find the robot")
    r_loc.add_argument("robot", nargs="?", default="",
                       help="robot name (default default)")
    r_loc.add_argument("--ranges", default="",
                       help="scan JSON: {angles:[deg...], ranges:[m...]}")
    r_loc.add_argument("--source", default="",
                       help="cloudcam (instead of --ranges)")
    r_loc.add_argument("--session", default="",
                       help="cloudcam session name")
    r_loc.add_argument("--depths", default="",
                       help="depth row JSON: [metres...]")
    r_loc.add_argument("--fov", type=float, default=None,
                       help="field of view in degrees (depth rows)")
    r_loc.add_argument("--max-range", type=float, default=None,
                       dest="max_range", help="sensor max range (m)")
    r_loc.add_argument("--beams", type=int, default=None,
                       help="beam count (cloudcam scans)")
    r_plan = robot_sub.add_parser("plan", help="scripted drive")
    r_plan.add_argument("--steps", required=True,
                        help="plan JSON: [{m1, m2, seconds}...]")
    r_plan.add_argument("robot", nargs="?", default="",
                        help="robot name (default default)")
    r_serve = robot_sub.add_parser("serve", help="loopback TCP control")
    r_serve.add_argument("robot", nargs="?", default="",
                         help="robot name (default default)")
    r_serve.add_argument("--host", default="127.0.0.1",
                         help="bind host (default 127.0.0.1; loopback only)")
    r_serve.add_argument("--port", type=int, default=0,
                         help="port (default ephemeral)")
    r_unserve = robot_sub.add_parser("unserve", help="stop serving")
    r_unserve.add_argument("robot", nargs="?", default="",
                           help="robot name (default default)")
    robot_sub.add_parser("served", help="servers running now")
    r_blink = robot_sub.add_parser("blink", help="set the LEDs")
    r_blink.add_argument("robot", nargs="?", default="",
                         help="robot name (default default)")
    r_blink.add_argument("--l1", type=int, default=1, help="left LED 0/1")
    r_blink.add_argument("--l2", type=int, default=0, help="right LED 0/1")
    r_battery = robot_sub.add_parser("battery", help="read the battery")
    r_battery.add_argument("robot", nargs="?", default="",
                           help="robot name (default default)")
    r_attach = robot_sub.add_parser("attach", help="attach hardware")
    r_attach.add_argument("--kind", required=True,
                          help="loopback | serial")
    r_attach.add_argument("--port", default="",
                          help="serial device path (serial only)")
    r_attach.add_argument("--baud", type=int, default=9600,
                          help="serial baud (default 9600)")
    r_attach.add_argument("robot", nargs="?", default="",
                          help="robot name (default default)")
    r_detach = robot_sub.add_parser("detach", help="drop the hardware")
    r_detach.add_argument("robot", nargs="?", default="",
                          help="robot name (default default)")
    r_drop = robot_sub.add_parser("drop", help="forget the robot")
    r_drop.add_argument("robot", nargs="?", default="",
                        help="robot name (default default)")
    r_export = robot_sub.add_parser("export", help="write map files")
    r_export.add_argument("--output", required=True,
                          help="directory to write map.pgm + map.json + map.txt")
    r_export.add_argument("robot", nargs="?", default="",
                          help="robot name (default default)")


def _build_cmd_inbox_120(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: inbox."""
    inbox = sub.add_parser("inbox", aliases=CLI_ALIASES["inbox"],
        help="Drop-in inbox: drop a file, link, or note — Devon acts",
        description=("nm inbox list [--status pending] [--room slug]\n"
                     "nm inbox show <id>\n"
                     "nm inbox retry <id>\n"
                     "nm inbox release <id>\n"
                     "nm inbox add-link <url> [--room slug] [--note ...]\n"
                     "nm inbox sweep"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    inbox_sub = inbox.add_subparsers(dest="inbox_action", required=True)
    i_list = inbox_sub.add_parser("list", help="list inbox items")
    i_list.add_argument("--status", default="",
                        help="filter: pending|processing|done|needs_input|quarantined|failed")
    i_list.add_argument("--room", default="", help="filter by room slug")
    i_list.add_argument("--limit", type=int, default=20)
    i_list.add_argument("--json", action="store_true", help="Output as JSON")
    i_show = inbox_sub.add_parser("show", help="show one inbox item")
    i_show.add_argument("id", help="item id")
    i_show.add_argument("--json", action="store_true", help="Output as JSON")
    i_retry = inbox_sub.add_parser("retry", help="re-queue a failed/needs_input item")
    i_retry.add_argument("id", help="item id")
    i_retry.add_argument("--json", action="store_true", help="Output as JSON")
    i_release = inbox_sub.add_parser("release",
                                     help="release a quarantined item (explicit, logged)")
    i_release.add_argument("id", help="item id")
    i_release.add_argument("--json", action="store_true", help="Output as JSON")
    i_addlink = inbox_sub.add_parser("add-link", help="drop a link into the inbox")
    i_addlink.add_argument("url", help="http(s) URL")
    i_addlink.add_argument("--room", default="", help="room slug")
    i_addlink.add_argument("--note", default="", help="note attached to the link")
    i_addlink.add_argument("--json", action="store_true", help="Output as JSON")
    i_sweep = inbox_sub.add_parser("sweep", help="run one inbox sweep cycle now")
    i_sweep.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_vision_121(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: vision."""
    vision = sub.add_parser("vision", aliases=CLI_ALIASES["vision"],
        help="See images: describe, read text, locate UI elements",
        description=("nm vision describe <file> [\"question\"]\n"
                     "nm vision read-text <file> [--strategy auto|native|model]\n"
                     "nm vision locate <file> \"<target>\" [--template icon.png]\n"
                     "nm vision compare <fileA> <fileB>\n"
                     "nm vision extract <file>\n"
                     "nm vision analyze <file>   (native: no model, no network)\n"
                     "nm vision layout <file>    (native document layout)\n"
                     "nm vision metadata <file>\n"
                     "nm vision info             (capability report)\n"
                     "nm vision screenshot [--display N]  (privileged)"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    vision_sub = vision.add_subparsers(dest="vision_action", required=True)
    v_desc = vision_sub.add_parser("describe", help="describe an image")
    v_desc.add_argument("file", help="workspace-relative path, URL, or "
                                    "inbox:<id> / room:<slug>:<path> / attachment:<n>")
    v_desc.add_argument("question", nargs="?", default="",
                        help="optional question about the image")
    v_desc.add_argument("--json", action="store_true", help="Output as JSON")
    v_rt = vision_sub.add_parser("read-text", help="transcribe text from an image")
    v_rt.add_argument("file", help="workspace-relative path, URL, or reference")
    v_rt.add_argument("--strategy", default="auto",
                      choices=("auto", "native", "model"),
                      help="auto=native OCR first then model (default)")
    v_rt.add_argument("--json", action="store_true", help="Output as JSON")
    v_loc = vision_sub.add_parser("locate", help="locate a UI element or object")
    v_loc.add_argument("file", help="workspace-relative path, URL, or reference")
    v_loc.add_argument("target", help="what to find, e.g. 'the submit button'")
    v_loc.add_argument("--template",
                       help="exact template image for Devon's own deterministic "
                            "match (no model)")
    v_loc.add_argument("--json", action="store_true", help="Output as JSON")
    v_cmp = vision_sub.add_parser("compare", help="spot the difference between "
                                                 "two images")
    v_cmp.add_argument("file_a", help="first image")
    v_cmp.add_argument("file_b", help="second image")
    v_cmp.add_argument("--prompt", default="",
                       help="extra instruction for the semantic reading")
    v_cmp.add_argument("--json", action="store_true", help="Output as JSON")
    v_ext = vision_sub.add_parser("extract",
                                  help="structured chat-ready image extraction")
    v_ext.add_argument("file", help="workspace-relative path, URL, or reference")
    v_ext.add_argument("--prompt", default="",
                       help="extra focus instruction for the extraction")
    v_ext.add_argument("--json", action="store_true", help="Output as JSON")
    v_an = vision_sub.add_parser("analyze",
                                 help="native deep analysis: EXIF, colors, "
                                      "sharpness, hashes, faces, QR (no model)")
    v_an.add_argument("file", help="workspace-relative path, URL, or reference")
    v_an.add_argument("--json", action="store_true", help="Output as JSON")
    v_lay = vision_sub.add_parser("layout",
                                  help="native document layout: blocks/lines/"
                                       "words with coordinates (tesseract)")
    v_lay.add_argument("file", help="workspace-relative path, URL, or reference")
    v_lay.add_argument("--json", action="store_true", help="Output as JSON")
    v_meta = vision_sub.add_parser("metadata",
                                   help="format, dimensions, size (no model)")
    v_meta.add_argument("file", help="workspace-relative path, URL, or reference")
    v_meta.add_argument("--json", action="store_true", help="Output as JSON")
    v_info = vision_sub.add_parser("info",
                                   help="capability report: what Devon can do "
                                        "with images on this machine")
    v_info.add_argument("--json", action="store_true", help="Output as JSON")
    v_shot = vision_sub.add_parser("screenshot",
                                   help="capture the local display (privileged: "
                                        "needs allow_screenshot + confirmation)")
    v_shot.add_argument("--display", type=int, default=0, help="display index")
    v_shot.add_argument("--prompt", default="",
                        help="optional question about the screenshot")
    v_shot.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_imggen_122(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: imggen."""
    imggen = sub.add_parser("imggen", aliases=CLI_ALIASES["imggen"],
        help="Devon's own image studio: generate, edit, train, upscale",
        description=("nm imggen generate \"prompt\" [--steps 50] [--seed 42] [--ar 16:9]\n"
                     "nm imggen img2img in.png \"prompt\" --strength 0.6\n"
                     "nm imggen inpaint in.png mask.png \"prompt\"\n"
                     "nm imggen outpaint in.png \"prompt\" --right 200\n"
                     "nm imggen upscale in.png --scale 2 [--diffusion]\n"
                     "nm imggen train --data ./photos [--steps 5000]\n"
                     "nm imggen lora-train --data ./style --base <ckpt>\n"
                     "nm imggen checkpoints | nm imggen dashboard <run>\n"
                     "nm imggen merge base.pt other.pt --alpha 0.5\n"
                     "nm imggen character \"anchor\" \"pose 1\" \"pose 2\"\n"
                     "nm imggen defer \"prompt\" [--steps 50] [--seed 42]\n"
                     "nm imggen deferred [list|run [JOB]|cancel JOB]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ig_sub = imggen.add_subparsers(dest="imggen_action", required=True)
    ig_gen = ig_sub.add_parser("generate", help="text-to-image")
    ig_gen.add_argument("prompt", help="text prompt (supports (word:1.3) weighting)")
    ig_gen.add_argument("--steps", type=int, default=50)
    ig_gen.add_argument("--guidance", type=float, default=7.5)
    ig_gen.add_argument("--seed", type=int, default=None)
    ig_gen.add_argument("--batch", type=int, default=1)
    ig_gen.add_argument("--size", type=int, default=64)
    ig_gen.add_argument("--ar", default="", help="aspect ratio, e.g. 16:9")
    ig_gen.add_argument("--negative", default="", help="negative prompt")
    ig_gen.add_argument("--sampler", default="ddim",
                        choices=["ddim", "ddpm", "flow"])
    ig_gen.add_argument("--checkpoint", default="")
    ig_gen.add_argument("--device", default="")
    ig_gen.add_argument("--dtype", default="",
                        choices=["", "fp32", "fp16", "bf16"],
                        help="weights dtype (default: profile default — "
                             "bf16 on CUDA, fp32 on CPU)")
    ig_gen.add_argument("--quant", default="",
                        choices=["", "none", "int8"],
                        help="dynamic int8 quantization of Linear "
                             "modules (CPU only)")
    ig_i2i = ig_sub.add_parser("img2img", help="prompt-guided edit of an image")
    ig_i2i.add_argument("image", help="input image path")
    ig_i2i.add_argument("prompt", help="edit prompt")
    ig_i2i.add_argument("--strength", type=float, default=0.6)
    ig_i2i.add_argument("--steps", type=int, default=50)
    ig_i2i.add_argument("--seed", type=int, default=None)
    ig_i2i.add_argument("--checkpoint", default="")
    ig_i2i.add_argument("--device", default="")
    ig_i2i.add_argument("--dtype", default="",
                        choices=["", "fp32", "fp16", "bf16"])
    ig_i2i.add_argument("--quant", default="",
                        choices=["", "none", "int8"])
    ig_inp = ig_sub.add_parser("inpaint", help="regenerate masked regions")
    ig_inp.add_argument("image", help="input image path")
    ig_inp.add_argument("mask", help="mask path (white = repaint)")
    ig_inp.add_argument("prompt", help="inpaint prompt")
    ig_inp.add_argument("--steps", type=int, default=50)
    ig_inp.add_argument("--seed", type=int, default=None)
    ig_inp.add_argument("--checkpoint", default="")
    ig_inp.add_argument("--device", default="")
    ig_inp.add_argument("--dtype", default="",
                        choices=["", "fp32", "fp16", "bf16"])
    ig_inp.add_argument("--quant", default="",
                        choices=["", "none", "int8"])
    ig_out = ig_sub.add_parser("outpaint", help="extend the canvas")
    ig_out.add_argument("image", help="input image path")
    ig_out.add_argument("prompt", help="outpaint prompt")
    ig_out.add_argument("--left", type=int, default=0)
    ig_out.add_argument("--right", type=int, default=0)
    ig_out.add_argument("--top", type=int, default=0)
    ig_out.add_argument("--bottom", type=int, default=0)
    ig_out.add_argument("--steps", type=int, default=50)
    ig_out.add_argument("--seed", type=int, default=None)
    ig_out.add_argument("--checkpoint", default="")
    ig_out.add_argument("--device", default="")
    ig_out.add_argument("--dtype", default="",
                        choices=["", "fp32", "fp16", "bf16"])
    ig_out.add_argument("--quant", default="",
                        choices=["", "none", "int8"])
    ig_up = ig_sub.add_parser("upscale", help="upscale an image")
    ig_up.add_argument("image", help="input image path")
    ig_up.add_argument("--scale", type=float, default=2.0)
    ig_up.add_argument("--diffusion", action="store_true",
                       help="diffusion detail synthesis (slower, needs checkpoint)")
    ig_up.add_argument("--prompt", default="")
    ig_up.add_argument("--checkpoint", default="")
    ig_up.add_argument("--device", default="")
    ig_tr = ig_sub.add_parser("train", help="train a native text-to-image model")
    ig_tr.add_argument("--data", required=True, help="folder of training images")
    ig_tr.add_argument("--run", default="devon-ddpm", help="run name")
    ig_tr.add_argument("--steps", type=int, default=5000)
    ig_tr.add_argument("--size", type=int, default=64)
    ig_tr.add_argument("--batch", type=int, default=16)
    ig_tr.add_argument("--lr", type=float, default=1e-4)
    ig_tr.add_argument("--timesteps", type=int, default=1000)
    ig_tr.add_argument("--checkpoint-every", type=int, default=1000)
    ig_tr.add_argument("--seed", type=int, default=None)
    ig_lora = ig_sub.add_parser("lora-train", help="train a LoRA style adapter")
    ig_lora.add_argument("--data", required=True)
    ig_lora.add_argument("--base", required=True, help="base checkpoint path")
    ig_lora.add_argument("--run", default="devon-lora")
    ig_lora.add_argument("--rank", type=int, default=8)
    ig_lora.add_argument("--alpha", type=float, default=16.0)
    ig_lora.add_argument("--steps", type=int, default=2000)
    ig_lora.add_argument("--size", type=int, default=64)
    ig_lora.add_argument("--batch", type=int, default=8)
    ig_lora.add_argument("--lr", type=float, default=1e-4)
    ig_lora.add_argument("--checkpoint-every", type=int, default=500)
    ig_lora.add_argument("--seed", type=int, default=None)
    ig_ck = ig_sub.add_parser("checkpoints", help="list native checkpoints")
    ig_ck.add_argument("--json", action="store_true")
    ig_mk = ig_sub.add_parser(
        "masks", help="mask ladder status + SAM download offer")
    ig_mk.add_argument("--json", action="store_true")
    ig_mk.add_argument("--accept", action="store_true",
                       help="install the SAM rung now (package + "
                            "ViT-B checkpoint) and re-probe")
    ig_mk.add_argument("--refuse", action="store_true",
                       help="record the owner's no to the SAM "
                            "download offer")
    ig_mk.add_argument("--reopen", action="store_true",
                       help="clear a past refusal and offer again")
    ig_db = ig_sub.add_parser("dashboard", help="training dashboard for a run")
    ig_db.add_argument("run", help="run name")
    ig_mg = ig_sub.add_parser("merge", help="weighted merge of two checkpoints")
    ig_mg.add_argument("base", help="base checkpoint path")
    ig_mg.add_argument("other", help="other checkpoint path")
    ig_mg.add_argument("--alpha", type=float, default=0.5)
    ig_mg.add_argument("--out", default="")
    ig_ch = ig_sub.add_parser("character", help="character-consistent sheet")
    ig_ch.add_argument("anchor", help="fixed character description")
    ig_ch.add_argument("poses", nargs="+", help="pose descriptions")
    ig_ch.add_argument("--seed", type=int, default=42)
    ig_ch.add_argument("--steps", type=int, default=50)
    ig_ch.add_argument("--checkpoint", default="")
    ig_ch.add_argument("--device", default="")
    ig_df = ig_sub.add_parser(
        "defer",
        help="record a generate request to run later (works without torch)")
    ig_df.add_argument("prompt", help="text prompt")
    ig_df.add_argument("--steps", type=int, default=None)
    ig_df.add_argument("--guidance", type=float, default=None)
    ig_df.add_argument("--seed", type=int, default=None)
    ig_df.add_argument("--batch", type=int, default=None)
    ig_df.add_argument("--ar", default="", help="aspect ratio, e.g. 16:9")
    ig_df.add_argument("--negative", default="", help="negative prompt")
    ig_df.add_argument("--sampler", default="",
                       choices=["", "ddim", "ddpm", "flow"])
    ig_df.add_argument("--checkpoint", default="")
    ig_df.add_argument("--device", default="")
    ig_df.add_argument("--dtype", default="",
                       choices=["", "fp32", "fp16", "bf16"])
    ig_df.add_argument("--quant", default="", choices=["", "none", "int8"])
    ig_df.add_argument("--save-to", default="", dest="save_to")
    ig_dd = ig_sub.add_parser(
        "deferred",
        help="deferred generate jobs: list | run [JOB] | cancel JOB")
    ig_dd.add_argument("deferred_action", nargs="?", default="list",
                       help="list|run|cancel")
    ig_dd.add_argument("job", nargs="?", default="", help="job id")
    ig_dd.add_argument("--json", action="store_true")


def _build_cmd_shorts_123(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: shorts."""
    shorts = sub.add_parser("shorts", aliases=CLI_ALIASES["shorts"],
        help="Short-form content empire: make, queue, post vertical videos",
        description=("nm shorts make <niche> \"<topic>\" [--platforms youtube,tiktok] [--now]\n"
                     "nm shorts queue <niche> \"<topic>\" [--at \"2026-10-10 18:00\"]\n"
                     "nm shorts status [job_id] [--json]\n"
                     "nm shorts resume <run_id>\n"
                     "nm shorts post <job_id> <platform> [--at ISO]\n"
                     "nm shorts niches | nm shorts niche add <name>\n"
                     "nm shorts calendar [--due] | nm shorts ledger [--platform X]\n"
                     "nm shorts estimate <niche> \"<topic>\""),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sh_sub = shorts.add_subparsers(dest="shorts_action", required=True)
    sh_make = sh_sub.add_parser("make", help="plan (and optionally render) a short")
    sh_make.add_argument("niche", help="niche name (see: nm shorts niches)")
    sh_make.add_argument("topic", help="topic / hook for this short")
    sh_make.add_argument("--platforms", default="",
                         help="comma list: youtube,tiktok,instagram,facebook,x")
    sh_make.add_argument("--now", action="store_true",
                         help="render immediately instead of just queueing")
    sh_make.add_argument("--style", default="",
                         help="edit style preset: phonk|documentary|vlog|minimal "
                              "(default: niche default)")
    sh_q = sh_sub.add_parser("queue", help="schedule a post on the calendar")
    sh_q.add_argument("niche")
    sh_q.add_argument("topic")
    sh_q.add_argument("--at", default="", help="scheduled time label")
    sh_q.add_argument("--platforms", default="")
    sh_q.add_argument("--style", default="",
                      help="edit style preset (default: niche default)")
    sh_st = sh_sub.add_parser("status", help="list jobs / inspect one")
    sh_st.add_argument("job_id", nargs="?", default="")
    sh_st.add_argument("--json", action="store_true")
    sh_rs = sh_sub.add_parser("resume", help="resume a failed run from its run dir")
    sh_rs.add_argument("run_id")
    sh_post = sh_sub.add_parser("post", help="publish a rendered job")
    sh_post.add_argument("job_id")
    sh_post.add_argument("platform",
                         help="youtube|tiktok|instagram|facebook|x")
    sh_post.add_argument("--at", default="",
                         help="ISO datetime for scheduled publishing")
    sh_sub.add_parser("niches", help="list content niches")
    sh_na = sh_sub.add_parser("niche", help="scaffold a new niche plugin")
    sh_na.add_argument("name")
    sh_cal = sh_sub.add_parser("calendar", help="content calendar")
    sh_cal.add_argument("--due", action="store_true")
    sh_cal.add_argument("--json", action="store_true")
    sh_ld = sh_sub.add_parser("ledger", help="posting ledger")
    sh_ld.add_argument("--platform", default="")
    sh_ld.add_argument("--json", action="store_true")
    sh_est = sh_sub.add_parser("estimate", help="render time/cost estimate")
    sh_est.add_argument("niche")
    sh_est.add_argument("topic")
    sh_hero = sh_sub.add_parser("hero", help="one neural hero clip (videogen)")
    sh_hero.add_argument("prompt", help="text prompt for the hero clip")
    sh_hero.add_argument("--seconds", type=float, default=5.0)
    sh_hero.add_argument("--seed", type=int, default=0)
    sh_hero.add_argument("--model", default="",
                         help="registry model name / local dir / HF repo id")
    sh_hero.add_argument("--lora", action="append", default=None,
                         help="LoRA name or path, optionally NAME:WEIGHT; "
                              "repeatable")


def _build_cmd_animato_124(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: animato."""
    animato = sub.add_parser("animato", aliases=CLI_ALIASES["animato"],
        help="Animato Studio: spark -> build -> share a video series",
        description=("nm animato new <name> [--niche N] [--style S] [--voice V] [--music M] [--channel C] [--schedule S]\n"
                     "nm animato list [--json] | nm animato show <project> [--json]\n"
                     "nm animato spark \"<idea>\" [--project NAME] [--publish youtube] [--private]\n"
                     "nm animato queue <project> \"<topic>\"\n"
                     "nm animato post <project> <episode> [--private]\n"
                     "nm animato export <project> [<episode>] [--dest DIR]\n"
                     "nm animato cast <project> <name> [--voice V] [--face-ref PATH] [--character-id ID]\n"
                     "nm animato status [--project NAME]\n"
                     "nm animato templates [--json]\n"
                     "nm animato template <genre> <project> \"<seed>\" [--count N]\n"
                     "nm animato autopost start|stop|status|run [--project NAME] [--force] [--json]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    an_sub = animato.add_subparsers(dest="animato_action", required=True)
    an_new = an_sub.add_parser("new", help="create a studio project")
    an_new.add_argument("name", help="project name")
    an_new.add_argument("--niche", default="did_you_know",
                        help="shorts-factory niche (default: did_you_know)")
    an_new.add_argument("--style", default="")
    an_new.add_argument("--voice", default="edge")
    an_new.add_argument("--music", default="")
    an_new.add_argument("--channel", default="")
    an_new.add_argument("--schedule", default="")
    an_list = an_sub.add_parser("list", help="list studio projects")
    an_list.add_argument("--json", action="store_true")
    an_show = an_sub.add_parser("show", help="show one project")
    an_show.add_argument("name", help="project slug")
    an_show.add_argument("--json", action="store_true")
    an_spark = an_sub.add_parser("spark", help="run one episode end to end")
    an_spark.add_argument("idea", help="the spark: an idea, in plain words")
    an_spark.add_argument("--project", default="",
                          help="project slug (default: ad-hoc project from the idea)")
    an_spark.add_argument("--publish", default="",
                          help="youtube = post straight to the channel (default: export only)")
    an_spark.add_argument("--private", action="store_true",
                          help="publish as private instead of public")
    an_spark.add_argument("--style", default="")
    an_spark.add_argument("--voice", default="")
    an_q = an_sub.add_parser("queue", help="queue an episode topic")
    an_q.add_argument("name", help="project slug")
    an_q.add_argument("topic", help="episode idea to queue")
    an_cast = an_sub.add_parser(
        "cast", help="add a cast member (locks their face into every scene)")
    an_cast.add_argument("name", help="project slug")
    an_cast.add_argument("member", help="character name")
    an_cast.add_argument("--voice", default="edge",
                         help="voice for this character (default: edge)")
    an_cast.add_argument("--face-ref", default="",
                         help="reference image path — locks the face into "
                              "every scene of every episode")
    an_cast.add_argument("--character-id", default="",
                         help="Character id, when the member is a Character")
    an_post = an_sub.add_parser("post", help="publish a rendered episode to YouTube")
    an_post.add_argument("name", help="project slug")
    an_post.add_argument("episode", help="episode id (or prefix)")
    an_post.add_argument("--private", action="store_true")
    an_exp = an_sub.add_parser(
        "export",
        help="hand back a rendered episode's file, or export the whole "
             "project as a studio repo")
    an_exp.add_argument("name", help="project slug")
    an_exp.add_argument("episode", nargs="?", default="",
                        help="episode id (or prefix) — omit to export the "
                             "whole project as a self-contained studio repo")
    an_exp.add_argument("--dest", default="",
                        help="export directory for the project export "
                             "(default: <studio root>/exports/<slug>)")
    an_st = an_sub.add_parser("status", help="episode status")
    an_st.add_argument("--project", default="")
    an_st.add_argument("--json", action="store_true")
    an_tpls = an_sub.add_parser("templates", help="list the series templates")
    an_tpls.add_argument("--json", action="store_true")
    an_tpl = an_sub.add_parser("template", help="apply a series template to a project")
    an_tpl.add_argument("genre", help="stories | news | music | cooking")
    an_tpl.add_argument("name", help="project slug")
    an_tpl.add_argument("seed", help="the seed: a story idea, news hook, song theme, or recipe (comma-separated = one episode each)")
    an_tpl.add_argument("--count", type=int, default=1,
                        help="episodes to queue from one seed (default: 1)")
    an_ap = an_sub.add_parser("autopost", help="scheduled auto-post mission")
    an_ap.add_argument("autopost_action",
                       choices=["start", "stop", "status", "run"],
                       help="start/stop the schedule, show state, run due now")
    an_ap.add_argument("--project", default="",
                       help="narrow a run to one project slug")
    an_ap.add_argument("--force", action="store_true",
                       help="run even while stopped / slot not open")
    an_ap.add_argument("--json", action="store_true")


def _build_cmd_download_125(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: download."""
    dl = sub.add_parser(
        "download", aliases=CLI_ALIASES["download"],
        help="download media from a URL (video/audio/image/gif, "
             "any platform — the unified download service)")
    dl.add_argument("url")
    dl.add_argument("tail", nargs="*", default=[])
    dl.add_argument("--want", default="")
    dl.add_argument("--quality", default="")
    dl.add_argument("--format", default="")
    dl.add_argument("--out", default="")
    dl.add_argument("--max-mb", type=float, default=0)
    dl.add_argument("--size-policy", default="")
    dl.add_argument("--playlist", default="")
    dl.add_argument("--swarm", action="store_true")
    dl.add_argument("--json", action="store_true")


def _build_cmd_video_126(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: video."""
    video = sub.add_parser("video", aliases=CLI_ALIASES["video"],
        help="Devon Studio: neural + motion-graphics video generation",
        description=("nm video generate \"<prompt>\" [--backend auto|ltx|wan|motion|code]\n"
                     "nm video code map-route \"Lagos to Abuja\" [--seconds N] [--html]\n"
                     "nm video code headline \"Big news\" [--lines \"sub|sub2\"] [--html]\n"
                     "nm video code teardown \"keyboard: keycap, switch, plate, case\" [--html]\n"
                     "nm video explain write-on \"x^2 + 2x + 1\" [--result \"(x + 1)^2\"]\n"
                     "nm video motion lyric --audio song.mp3 --lyrics \"...\" [--preset neon_pop]\n"
                     "nm video motion visual --audio song.mp3 [--preset phonk]\n"
                     "nm video motion slideshow --images a.png,b.png [--audio song.mp3]\n"
                     "nm video motion trailer --clips a.mp4,b.mp4 --title \"TITLE\"\n"
                     "nm video motion grade --file clip.mp4 --preset cinematic\n"
                     "nm video motion export --file clip.mp4 --format 9:16\n"
                     "nm video chain scenes.json [--style cinematic]\n"
                     "nm video qc <path|prompt> [--seconds N] [--json]\n"
                     "nm video brief <url|path> [--window N] [--abstractive] [--json]\n"
                     "nm video brief --list | nm video brief --show <id>\n"
                     "nm video capability | nm video list"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    v_sub = video.add_subparsers(dest="video_action", required=True)
    v_dl = v_sub.add_parser(
        "download",
        help="download media from a URL (the unified download service)")
    v_dl.add_argument("url")
    v_dl.add_argument("tail", nargs="*", default=[])
    v_dl.add_argument("--want", default="")
    v_dl.add_argument("--quality", default="")
    v_dl.add_argument("--format", default="")
    v_dl.add_argument("--out", default="")
    v_dl.add_argument("--max-mb", type=float, default=0)
    v_dl.add_argument("--size-policy", default="")
    v_dl.add_argument("--playlist", default="")
    v_dl.add_argument("--swarm", action="store_true")
    v_dl.add_argument("--json", action="store_true")
    v_gen = v_sub.add_parser("generate", help="generate a clip (neural or motion)")
    v_gen.add_argument("prompt", help="text prompt for the clip")
    v_gen.add_argument("--backend", default="auto",
                       help="auto|ltx|wan|motion|code (default: auto)")
    v_gen.add_argument("--mode", default="t2v", help="t2v|i2v")
    v_gen.add_argument("--image", default="",
                       help="input image for i2v mode")
    v_gen.add_argument("--seconds", type=float, default=5.0)
    v_gen.add_argument("--seed", type=int, default=0)
    v_gen.add_argument("--out", default="")
    v_gen.add_argument("--model", default="",
                       help="registry model name (see: nm video capability), "
                            "local diffusers dir, or HF repo id (with "
                            "--backend ltx|wan)")
    v_gen.add_argument("--lora", action="append", default=None,
                       help="LoRA name or path, optionally NAME:WEIGHT; "
                            "repeatable")
    v_code = v_sub.add_parser(
        "code", help="code-video: render a scene format to MP4 (no model)")
    v_code.add_argument("format", choices=["map-route", "headline",
                                           "teardown", "movie"],
                        help="the format preset to render")
    v_code.add_argument(
        "spec", help="map-route: 'A to B' or 'A, B, C'; headline: the "
                     "headline text; teardown: 'thing: part, part, …'; "
                     "movie: '<title>: Name: <line> | Name: <line> …'")
    v_code.add_argument("--stops", default="",
                        help="map-route stops, comma-separated (overrides "
                             "parsing spec)")
    v_code.add_argument("--lines", default="",
                        help="headline sub-lines, | separated")
    v_code.add_argument("--parts", default="",
                        help="teardown parts, comma-separated (overrides "
                             "parsing spec)")
    v_code.add_argument("--script", default="",
                        help="movie script, 'Name: <line> | Name: <line> …' "
                             "(overrides the script part of spec)")
    v_code.add_argument("--seconds", type=float, default=5.0)
    v_code.add_argument("--out", default="")
    v_code.add_argument("--html", action="store_true",
                        help="render the format as a real HTML page "
                             "through a headless browser instead of the "
                             "design scene")
    v_ex = v_sub.add_parser(
        "explain",
        help="code-video: render a named explainer preset to MP4 "
             "(no model)")
    v_ex.add_argument("preset", help="equation-walkthrough | "
                      "diagram-build | code-trace | chart-build | "
                      "write-on | axes-and-plot | transform | "
                      "vector-arrows")
    v_ex.add_argument("content", help="write-on: the equation; "
                      "axes-and-plot / chart-build: 'a:3, b:5'; "
                      "transform: 'box:square | circle:circle'; "
                      "vector-arrows: 'east:0 | north:90'; others: "
                      "the preset's content, | separated")
    v_ex.add_argument("--values", default="",
                      help="code-trace values, | separated")
    v_ex.add_argument("--title", default="")
    v_ex.add_argument("--result", default="",
                      help="write-on: the line that lands after the "
                           "equation writes itself")
    v_ex.add_argument("--chart", default="",
                      help="axes-and-plot: line (default) or bar")
    v_ex.add_argument("--xlabel", default="")
    v_ex.add_argument("--ylabel", default="")
    v_ex.add_argument("--seconds", type=float, default=5.0)
    v_ex.add_argument("--silent", action="store_true",
                      help="render without narration")
    v_ex.add_argument("--out", default="")
    v_mo = v_sub.add_parser("motion", help="motion-studio products (CPU-only)")
    mo_sub = v_mo.add_subparsers(dest="motion_action", required=True)
    mo_ly = mo_sub.add_parser("lyric", help="kinetic lyric video")
    mo_ly.add_argument("--audio", required=True)
    mo_ly.add_argument("--lyrics", required=True,
                       help="lyric text or @path/to/lyrics.txt")
    mo_ly.add_argument("--preset", default="neon_pop")
    mo_ly.add_argument("--image", default="")
    mo_ly.add_argument("--grade", default="")
    mo_ly.add_argument("--format", default="9:16")
    mo_ly.add_argument("--out", default="")
    mo_vi = mo_sub.add_parser("visual", help="audio-reactive visualizer")
    mo_vi.add_argument("--audio", required=True)
    mo_vi.add_argument("--preset", default="phonk",
                       help="lofi|phonk|shorts|ambient|club|minimal")
    mo_vi.add_argument("--images", default="",
                       help="comma-separated cover art images")
    mo_vi.add_argument("--seconds", type=float, default=0.0,
                       help="cap render length (0 = full audio)")
    mo_vi.add_argument("--grade", default="")
    mo_vi.add_argument("--format", default="")
    mo_vi.add_argument("--out", default="")
    mo_sl = mo_sub.add_parser("slideshow", help="Ken Burns slideshow")
    mo_sl.add_argument("--images", required=True,
                       help="comma-separated image paths")
    mo_sl.add_argument("--audio", default="")
    mo_sl.add_argument("--per-image", type=float, default=4.0, dest="per_image")
    mo_sl.add_argument("--move", default="auto")
    mo_sl.add_argument("--transition", default="crossfade")
    mo_sl.add_argument("--grade", default="cinematic")
    mo_sl.add_argument("--format", default="9:16")
    mo_sl.add_argument("--out", default="")
    mo_tr = mo_sub.add_parser("trailer", help="trailer cut")
    mo_tr.add_argument("--clips", required=True,
                       help="comma-separated clip paths")
    mo_tr.add_argument("--title", default="")
    mo_tr.add_argument("--tagline", default="")
    mo_tr.add_argument("--audio", default="")
    mo_tr.add_argument("--clip-len", type=float, default=2.2, dest="clip_len")
    mo_tr.add_argument("--transition", default="cut")
    mo_tr.add_argument("--grade", default="cinematic")
    mo_tr.add_argument("--format", default="16:9")
    mo_tr.add_argument("--out", default="")
    mo_gr = mo_sub.add_parser("grade", help="apply a color grade")
    mo_gr.add_argument("--file", required=True)
    mo_gr.add_argument("--preset", default="cinematic")
    mo_gr.add_argument("--out", default="")
    mo_ex = mo_sub.add_parser("export", help="reframe to a delivery aspect")
    mo_ex.add_argument("--file", required=True)
    mo_ex.add_argument("--format", default="9:16",
                       help="9:16|16:9|1:1|4:5")
    mo_ex.add_argument("--out", default="")
    mo_pr = mo_sub.add_parser(
        "project", help="render a saved MotionProject document (JSON)")
    mo_pr.add_argument("file", help="project file (MotionProject.save)")
    mo_pr.add_argument("--out", default="")
    mo_pr.add_argument("--format", default="",
                       help="format registry name (§1.5b) — its canvas "
                            "steers the render (see: nm video formats)")
    mo_sub.add_parser("moves", help="list Ken Burns camera moves")
    mo_sub.add_parser("presets", help="list lyric/visualizer/grade presets")
    v_ch = v_sub.add_parser("chain", help="multi-scene film from scenes.json")
    v_ch.add_argument("scenes_file", help="JSON array of scene dicts")
    v_ch.add_argument("--backend", default="auto")
    v_ch.add_argument("--style", default="cinematic")
    v_ch.add_argument("--transition", default="crossfade")
    v_ch.add_argument("--grade", default="cinematic")
    v_ch.add_argument("--format", default="16:9")
    v_ch.add_argument("--seed", type=int, default=100)
    v_ch.add_argument("--out", default="")
    v_qc = v_sub.add_parser(
        "qc", help="QC one render, or a variants matrix for a prompt")
    v_qc.add_argument("target", help="path to a finished render, or the "
                      "prompt to render the variants matrix for")
    v_qc.add_argument("--seconds", type=float, default=5.0)
    v_qc.add_argument("--json", action="store_true")
    v_qc.add_argument("--out", default="")
    v_br = v_sub.add_parser(
        "brief", help="long video as a sectioned brief (captions, else ASR)")
    v_br.add_argument("ref", nargs="?",
                      help="YouTube URL (or bare id) or local video path")
    v_br.add_argument("--window", type=float, default=300.0,
                      help="section window in seconds (default: 300)")
    v_br.add_argument("--abstractive", action="store_true",
                      help="rewrite section summaries with the LLM brain "
                      "(falls back to extractive when unavailable)")
    v_br.add_argument("--list", action="store_true",
                      help="list stored briefs")
    v_br.add_argument("--show", default="",
                      help="show one stored brief by id")
    v_br.add_argument("--json", action="store_true")
    v_cap = v_sub.add_parser("capability", help="what video can run here")
    v_cap.add_argument("--backend", default="auto")
    v_ls = v_sub.add_parser("list", help="recent studio renders")
    v_ls.add_argument("--json", action="store_true")
    v_fmt = v_sub.add_parser(
        "formats", help="format registry (§1.5b): list/show/scaffold")
    fmt_sub = v_fmt.add_subparsers(dest="formats_action")
    f_ls = fmt_sub.add_parser("list", help="list registered formats")
    f_ls.add_argument("--json", action="store_true")
    f_show = fmt_sub.add_parser(
        "show", help="resolved parameter set for one format")
    f_show.add_argument("name")
    f_show.add_argument("--json", action="store_true")
    f_sc = fmt_sub.add_parser(
        "scaffold", help="write a fill-in format data file (JSON)")
    f_sc.add_argument("name")
    f_sc.add_argument("--out", default="",
                      help="where to write (default: ./<name>.format.json)")


def _build_cmd_board_127(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: board."""
    board = sub.add_parser("board",
        help="Whiteboard: boards of shapes, arrows, text and strokes",
        description=("nm board new <title> [--theme clean|sketch] [--diagram-file spec.json]\n"
                     "nm board add <board> <type> <label> [--x N] [--y N] [--w N] [--h N] [--color #hex] [--points \"x,y;x,y\"]\n"
                     "nm board move <board> <shape> <x> <y>\n"
                     "nm board remove <board> <shape>\n"
                     "nm board bind <board> <from> <to> [--label text]\n"
                     "nm board unbind <board> <binding>\n"
                     "nm board undo|redo <board>\n"
                     "nm board show <board> [--json] | nm board list [--json]\n"
                     "nm board delete <board>\n"
                     "nm board render <board> [--theme clean|sketch] [--out path.png] [--size WxH]\n"
                     "nm board page <board> [--out path.html]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    b_sub = board.add_subparsers(dest="board_action", required=True)
    b_new = b_sub.add_parser("new", help="make a board")
    b_new.add_argument("title", help="board title")
    b_new.add_argument("--theme", default="clean",
                       help="clean|sketch (default: clean)")
    b_new.add_argument("--diagram-file", default="",
                       help="diagram-spec JSON (nodes + edges) to build "
                            "the board from")
    b_add = b_sub.add_parser("add", help="add a shape")
    b_add.add_argument("board_ref", help="board id or unique prefix")
    b_add.add_argument("shape_type",
                       help="rect|ellipse|arrow|text|image|sticky|draw")
    b_add.add_argument("label", help="shape text or arrow label")
    b_add.add_argument("--x", type=float, default=None)
    b_add.add_argument("--y", type=float, default=None)
    b_add.add_argument("--w", type=float, default=None)
    b_add.add_argument("--h", type=float, default=None)
    b_add.add_argument("--color", default="",
                       help="shape colour, #rrggbb")
    b_add.add_argument("--points", default="",
                       help="draw shape points, \"x,y;x,y\"")
    b_move = b_sub.add_parser("move", help="move a shape")
    b_move.add_argument("board_ref", help="board id or unique prefix")
    b_move.add_argument("shape_ref", help="shape id or unique prefix")
    b_move.add_argument("x", type=float)
    b_move.add_argument("y", type=float)
    b_rm = b_sub.add_parser("remove", help="remove a shape")
    b_rm.add_argument("board_ref", help="board id or unique prefix")
    b_rm.add_argument("shape_ref", help="shape id or unique prefix")
    b_bind = b_sub.add_parser("bind", help="connect two shapes")
    b_bind.add_argument("board_ref", help="board id or unique prefix")
    b_bind.add_argument("from_ref", help="shape id or unique prefix")
    b_bind.add_argument("to_ref", help="shape id or unique prefix")
    b_bind.add_argument("--label", default="")
    b_unbind = b_sub.add_parser("unbind", help="drop a binding")
    b_unbind.add_argument("board_ref", help="board id or unique prefix")
    b_unbind.add_argument("binding_ref",
                          help="binding id or unique prefix")
    b_undo = b_sub.add_parser("undo", help="step one op back")
    b_undo.add_argument("board_ref", help="board id or unique prefix")
    b_redo = b_sub.add_parser("redo", help="step one undone op forward")
    b_redo.add_argument("board_ref", help="board id or unique prefix")
    b_show = b_sub.add_parser("show", help="report a board")
    b_show.add_argument("board_ref", help="board id or unique prefix")
    b_show.add_argument("--json", action="store_true")
    b_list = b_sub.add_parser("list", help="list boards")
    b_list.add_argument("--json", action="store_true")
    b_del = b_sub.add_parser("delete", help="delete a board")
    b_del.add_argument("board_ref", help="board id or unique prefix")
    b_render = b_sub.add_parser("render", help="render a board to PNG")
    b_render.add_argument("board_ref", help="board id or unique prefix")
    b_render.add_argument("--theme", default="",
                          help="clean|sketch (default: the board theme)")
    b_render.add_argument("--out", default="",
                          help="PNG path (default: <home>/boards/)")
    b_render.add_argument("--size", default="",
                          help="WxH, e.g. 1280x720")
    b_render.add_argument("--json", action="store_true")
    b_page = b_sub.add_parser(
        "page", help="write the editable live page")
    b_page.add_argument("board_ref", help="board id or unique prefix")
    b_page.add_argument("--out", default="",
                        help="HTML path (default: <home>/boards/)")


def _build_cmd_director_128(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: director."""
    director = sub.add_parser("director",
        help="Devon directs: coverage -> breakdown + design -> shoot -> QA",
        description=("nm director cover <script-file>\n"
                     "nm director plan <script-file> [--style neutral|naturalist|noir|neon|golden] [--refine]\n"
                     "nm director shoot <production-id> [--backend auto|ltx|wan|motion] [--model NAME] [--lora NAME[:W]] [--shots 1.1,2.3] [--no-qa]\n"
                     "nm director regen <production-id> <shot-id>\n"
                     "nm director show [production-id] | nm director styles"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    d_sub = director.add_subparsers(dest="director_action", required=True)
    d_cov = d_sub.add_parser("cover", help="professional script coverage")
    d_cov.add_argument("script", help="screenplay file (standard format or prose)")
    d_pl = d_sub.add_parser("plan", help="breakdown + per-shot design")
    d_pl.add_argument("script", help="screenplay file")
    d_pl.add_argument("--style", default="neutral",
                      help="style pack: neutral|naturalist|noir|neon|golden")
    d_pl.add_argument("--refine", action="store_true",
                      help="let the brain re-pick design values (vocabulary-validated)")
    d_sh = d_sub.add_parser("shoot", help="generate shots + QA loop")
    d_sh.add_argument("production", help="production id from `plan`")
    d_sh.add_argument("--backend", default="auto",
                      help="auto|ltx|wan|motion (default: auto)")
    d_sh.add_argument("--model", default="",
                      help="registry model name (see: nm video capability)")
    d_sh.add_argument("--lora", action="append", default=None,
                      help="LoRA name or path, optionally NAME:WEIGHT; repeatable")
    d_sh.add_argument("--shots", default="",
                      help="comma-separated shot ids (default: all planned)")
    d_sh.add_argument("--no-qa", action="store_true",
                      help="skip the frame/Seer QA loop")
    d_rg = d_sub.add_parser("regen", help="one regeneration for a failed shot")
    d_rg.add_argument("production", help="production id")
    d_rg.add_argument("shot", help="shot id, e.g. 2.3")
    d_rg.add_argument("--backend", default="auto")
    d_rg.add_argument("--model", default="")
    d_sw = d_sub.add_parser("show", help="production + QA status")
    d_sw.add_argument("production", nargs="?", default="",
                      help="production id (default: newest)")
    d_sub.add_parser("styles", help="list the director style packs")


def _build_cmd_audio_129(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: audio."""
    audio = sub.add_parser("audio", aliases=CLI_ALIASES["audio"],
        help="Devon's own audio toolkit: enhance, effects, analysis, recognition",
        description=("nm audio enhance <file> [--profile voice|music|light] [--engine auto|ffmpeg|devon]\n"
                     "nm audio fx <file> <effects...>  (e.g. reverb wet=0.3, eq low=3 high=-2, normalize)\n"
                     "nm audio fx-list\n"
                     "nm audio analyze <file>\n"
                     "nm audio fingerprint <file> [--title T] [--artist A]\n"
                     "nm audio match <file>\n"
                     "nm audio identify <file> [--json] [--no-external]\n"
                     "nm audio lineage <file>"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    a_sub = audio.add_subparsers(dest="audio_action", required=True)
    a_en = a_sub.add_parser("enhance", help="denoise (ffmpeg -> Devon's own DSP)")
    a_en.add_argument("file", help="audio file")
    a_en.add_argument("--profile", default="voice",
                      help="voice|music|light (default: voice)")
    a_en.add_argument("--engine", default="auto",
                      help="auto|ffmpeg|devon (default: auto)")
    a_en.add_argument("--json", action="store_true")
    a_fx = a_sub.add_parser("fx", help="Devon-owned effect chain")
    a_fx.add_argument("file", help="audio file")
    a_fx.add_argument("effects", nargs="+",
                      help="effects, e.g. reverb wet=0.3, eq low=3")
    a_fx.add_argument("--out-dir", default="", dest="out_dir")
    a_fx.add_argument("--json", action="store_true")
    a_fxl = a_sub.add_parser("fx-list", help="the native effect catalogue")
    a_fxl.add_argument("--json", action="store_true")
    a_an = a_sub.add_parser("analyze", help="what Devon hears (tempo, key, …)")
    a_an.add_argument("file", help="audio file")
    a_an.add_argument("--json", action="store_true")
    a_fp = a_sub.add_parser("fingerprint",
                            help="index into local recognition memory")
    a_fp.add_argument("file", help="audio file")
    a_fp.add_argument("--title", default="")
    a_fp.add_argument("--artist", default="")
    a_fp.add_argument("--source", default="library")
    a_fp.add_argument("--json", action="store_true")
    a_m = a_sub.add_parser("match",
                           help="recognize against the local library")
    a_m.add_argument("file", help="audio file")
    a_m.add_argument("--json", action="store_true")
    a_id = a_sub.add_parser(
        "identify",
        help="identify the song: local catalog, then melody, then AudD")
    a_id.add_argument("file", help="audio file")
    a_id.add_argument("--json", action="store_true")
    a_id.add_argument("--no-external", action="store_true",
                      help="skip the AudD external catalogue (local + melody only)")
    a_l = a_sub.add_parser(
        "lineage",
        help="sample/lineage scan against the local library "
             "(regions + originality band, never a verdict)")
    a_l.add_argument("file", help="audio file")
    a_l.add_argument("--json", action="store_true")


def _build_cmd_room_130(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: room."""
    room = sub.add_parser("room", aliases=CLI_ALIASES["room"],
        help="Project rooms: persistent per-goal workspaces",
        description=("nm room new \"<title>\" [--kind goal|project|ad_hoc] [--linked ID]\n"
                     "nm room list [--status active]\n"
                     "nm room enter <slug>\n"
                     "nm room status <slug>\n"
                     "nm room archive <slug> | nm room pause <slug> | nm room resume <slug>\n"
                     "nm room link <slug-a> <slug-b>\n"
                     "nm room search \"<query>\" [--deep]\n"
                     "nm room tick\n"
                     "nm room stale [--days 30]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    _shared['room'] = room


def _build_cmd_briefing_131(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: briefing."""
    briefing = sub.add_parser(
        "briefing",
        aliases=CLI_ALIASES["briefing"],
        help="Morning briefing: the overnight digest",
        description=("nm briefing now            generate + deliver immediately\n"
                     "nm briefing today           print the last stored briefing\n"
                     "nm briefing retry           regenerate + deliver\n"
                     "nm briefing config          show time/timezone/topics/sections\n"
                     "nm briefing status          proactive switches + recent delivery states\n"
                     "nm briefing topics add|rm X  manage news topic filter\n"
                     "nm briefing symbols add|rm X  manage market symbols\n"
                     "nm briefing sections pin|unpin <name>\n"
                     "nm briefing followup <n>    expand item n from the briefing"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    briefing_sub = briefing.add_subparsers(dest="briefing_action",
                                           required=True)
    for _name in ("now", "today", "retry", "config", "status"):
        _p = briefing_sub.add_parser(_name, help=f"briefing {_name}")
        _p.add_argument("--json", action="store_true", help="Output as JSON")
    b_topics = briefing_sub.add_parser("topics", help="manage news topics")
    b_topics.add_argument("op", choices=["add", "rm"])
    b_topics.add_argument("topic", help="topic string")
    b_topics.add_argument("--json", action="store_true", help="Output as JSON")
    b_symbols = briefing_sub.add_parser("symbols", help="manage market symbols")
    b_symbols.add_argument("op", choices=["add", "rm"])
    b_symbols.add_argument("symbol", help="e.g. BTC")
    b_symbols.add_argument("--json", action="store_true",
                           help="Output as JSON")
    b_sections = briefing_sub.add_parser("sections",
                                         help="pin/unpin a section")
    b_sections.add_argument("op", choices=["pin", "unpin"])
    b_sections.add_argument("name", help="section name")
    b_sections.add_argument("--json", action="store_true",
                            help="Output as JSON")
    b_followup = briefing_sub.add_parser("followup",
                                         help="expand a briefing item")
    b_followup.add_argument("n", type=int, help="1-based item number")
    b_followup.add_argument("--json", action="store_true",
                            help="Output as JSON")


def _build_cmd_outcomes_132(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: outcomes."""
    outcomes = sub.add_parser(
        "outcomes",
        aliases=CLI_ALIASES["outcomes"],
        help="Outcome stewardship: cases for forgotten work",
        description=("nm outcomes status          case counts + per-domain adapter health\n"
                     "nm outcomes list            the case board (needs attention first)\n"
                     "nm outcomes show <n>        one case with its evidence trail\n"
                     "nm outcomes verify <n>      re-run that case's investigation now\n"
                     "nm outcomes ack <n>         record the owner's acknowledgement\n"
                     "<n> is the board number — the same ordering as chat /cases"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    outcomes_sub = outcomes.add_subparsers(dest="outcomes_action",
                                           required=True)
    for _name in ("status", "list"):
        _p = outcomes_sub.add_parser(_name, help=f"outcomes {_name}")
        _p.add_argument("--json", action="store_true",
                        help="Output as JSON")
    for _name in ("show", "verify", "ack"):
        _p = outcomes_sub.add_parser(_name, help=f"outcomes {_name}")
        _p.add_argument("n", type=int, help="board number from "
                                            "nm outcomes list")
        _p.add_argument("--json", action="store_true",
                        help="Output as JSON")


def _build_cmd_notify_133(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: notify."""
    notify = sub.add_parser(
        "notify",
        aliases=CLI_ALIASES["notify"],
        help="Notification decisions: what the gate decided, and why",
        description=("nm notify decisions [n]     recent publish decisions with verdicts + reasons\n"
                     "nm notify why <n>           the full chain behind decision <n>\n"
                     "nm notify coverage          candidate coverage in owner terms\n"
                     "The same inspection as chat /notify decisions | why | coverage"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    notify_sub = notify.add_subparsers(dest="notify_action",
                                       required=False)
    n_decisions = notify_sub.add_parser("decisions",
                                        help="recent decisions")
    n_decisions.add_argument("n", type=int, nargs="?", default=15,
                             help="how many decisions to show")
    n_decisions.add_argument("--json", action="store_true",
                             help="Output as JSON")
    n_why = notify_sub.add_parser("why", help="explain one decision")
    n_why.add_argument("n", type=int,
                       help="decision number from nm notify decisions")
    n_why.add_argument("--json", action="store_true",
                       help="Output as JSON")
    n_coverage = notify_sub.add_parser("coverage",
                                       help="candidate coverage")
    n_coverage.add_argument("--json", action="store_true",
                            help="Output as JSON")


def _build_cmd_offline_134(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: offline."""
    offline_p = sub.add_parser("offline", aliases=CLI_ALIASES["offline"],
        help="offline fallback state: queue, sync job, held replies, degradation matrix",
        description=("nm offline [status]\\n"
                     "nm offline queue\\n"
                     "Read-only: the persisted offline queue, the durable "
                     "5-minute sync job, BrainGate held/recovered episodes, "
                     "and the per-feature offline levels. There is no drain "
                     "verb — the 5-minute tick already drains the queue."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    offline_p.add_argument("offline_action", nargs="?", default="status",
                           choices=["status", "queue"],
                           help="Action to perform")
    offline_p.add_argument("--json", action="store_true",
                           help="Output as JSON")


def _build_cmd_kinect_135(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: kinect."""
    kinect_p = sub.add_parser("kinect", aliases=CLI_ALIASES["kinect"],
        help="Azure Kinect probe: SDK, devices, frames",
        description=("nm kinect status\n"
                     "nm kinect probe [--frames N] [--timeout-ms N]\n"
                     "nm kinect info\n"
                     "nm kinect parity\n"
                     "nm kinect devices|device N|enums|enum NAME|config|"
                     "libraries|attribution|home|actions\n"
                     "A missing SDK or device is a report, not a failure; "
                     "the record/playback half lives under nm mocap kinect."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    kinect_p.add_argument("kinect_action", nargs="?", default="status",
                          choices=["status", "home", "actions", "info",
                                   "devices", "device", "enums", "enum",
                                   "config", "libraries", "parity",
                                   "attribution", "probe"],
                          help="Action to perform")
    kinect_p.add_argument("kinect_arg", nargs="?", default=None,
                          help="enum family, device index, or filter")
    kinect_p.add_argument("--frames", type=int, default=0,
                          help="frames to capture (probe)")
    kinect_p.add_argument("--timeout-ms", type=int, default=None,
                          dest="timeout_ms",
                          help="capture timeout in ms (probe)")
    kinect_p.add_argument("--json", action="store_true",
                          help="Output as JSON")


def _build_cmd_hardware_136(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: hardware."""
    hardware_p = sub.add_parser("hardware", aliases=CLI_ALIASES["hardware"],
        help="the whole box: Kinect, robots, serial ports, host",
        description=("nm hardware status\n"
                     "nm hardware probe [--frames N]\n"
                     "nm hardware kinect\n"
                     "nm hardware robot\n"
                     "One call saying what is present vs missing on this "
                     "box — the console twin of /hardware and the "
                     "`hardware` brain tool."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    hardware_p.add_argument("hardware_action", nargs="?", default="status",
                            choices=["status", "probe", "kinect", "robot"],
                            help="Action to perform")
    hardware_p.add_argument("--frames", type=int, default=0,
                            help="frames to capture (probe)")
    hardware_p.add_argument("--json", action="store_true",
                            help="Output as JSON")


def _build_cmd_hubserver_137(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: hubserver."""
    hubserver_p = sub.add_parser("hubserver", aliases=CLI_ALIASES["hubserver"],
        help="device hub server (NOT the MediaHub — nm hub is media)",
        description=("nm hubserver status\n"
                     "nm hubserver config\n"
                     "nm hubserver serve [--host H] [--port P]\n"
                     "nm hubserver stop\n"
                     "nm hubserver actions|routes|discover|receipts|verify-chain|doctor|health\n"
                     "The device hub: mesh + sync over one listener. "
                     "serve runs it in the foreground (Ctrl-C stops it)."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    hubserver_p.add_argument("hubserver_action", nargs="?", default="status",
                             choices=["status", "config", "serve", "stop", "actions",
                                      "routes", "discover", "receipts",
                                      "verify-chain", "gateway-servers",
                                      "openapi-servers", "doctor", "health",
                                      "metrics", "learning", "lanes",
                                      "department", "qa", "capabilities",
                                      "home"],
                             help="Action to perform")
    hubserver_p.add_argument("--host", default="",
                             help="bind host (serve)")
    hubserver_p.add_argument("--port", type=int, default=0,
                             help="bind port (serve)")
    hubserver_p.add_argument("--json", action="store_true",
                             help="Output as JSON")


def _build_cmd_av_138(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: av."""
    av_p = sub.add_parser("av", aliases=CLI_ALIASES["av"],
        help="antivirus: engine, last sweep, quarantine, scan on demand",
        description=("nm av [status]\\n"
                     "nm av scan <path> [--no-quarantine]\\n"
                     "nm av sweep\\n"
                     "nm av quarantine\\n"
                     "nm av provision\\n"
                     "The scanner (Windows Defender, ClamAV, or the "
                     "built-in EICAR-only check) as a console command: "
                     "status names the engine and the last daily sweep, "
                     "scan checks one path now, sweep runs the daily "
                     "sweep tick on demand, provision installs ClamAV "
                     "and verifies it."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    av_p.add_argument("av_action", nargs="?", default="status",
                      choices=["status", "scan", "sweep", "quarantine",
                               "restore", "purge", "provision"],
                      help="Action to perform")
    av_p.add_argument("av_rest", nargs="*", default=[],
                      help="action arguments (scan path)")
    av_p.add_argument("--json", action="store_true",
                      help="Output as JSON")
    av_p.add_argument("--no-quarantine", action="store_true",
                      help="scan without quarantining hits")


def _build_cmd_errors_139(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: errors."""
    errors_p = sub.add_parser("errors", aliases=CLI_ALIASES["errors"],
        help="error ledger: summary, incidents, budgets, diagnose, ack/resolve",
        description=("nm errors [summary]\n"
                     "nm errors list [subsystem] [n] [--json]\n"
                     "nm errors top [n] [--json]\n"
                     "nm errors budgets [--json]\n"
                     "nm errors diagnose [text...] | diagnose last\n"
                     "nm errors ack <fingerprint-prefix>\n"
                     "nm errors resolve <fingerprint-prefix>\n"
                     "The console twin of /errors: the incident journal, "
                     "learned-fix KB and budget policy, printed from the "
                     "same code as the chat surface."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    errors_p.add_argument("errors_action", nargs="?", default="summary",
                          choices=["summary", "list", "top", "budgets",
                                   "diagnose", "ack", "resolve"],
                          help="Action to perform")
    errors_p.add_argument("errors_rest", nargs="*", default=[],
                          help="action arguments")
    errors_p.add_argument("--json", action="store_true",
                          help="Output as JSON")


def _build_cmd_heal_140(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: heal."""
    heal_p = sub.add_parser("heal", aliases=CLI_ALIASES["heal"],
        help="headless triage of recorded errors (doctor + auto-fix match + learned fix)",
        description=("nm heal [--json]\n"
                     "Triage the top recorded error groups: error-doctor "
                     "diagnosis, safe auto-fix pattern match, and the "
                     "learned fix when the KB knows one. Applying a fix "
                     "needs the live traceback and a verify probe, so it "
                     "stays a chat operation (/heal)."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    heal_p.add_argument("--json", action="store_true",
                        help="Output as JSON")


def _build_cmd_redteam_141(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: redteam."""
    redteam_p = sub.add_parser("redteam", aliases=CLI_ALIASES["redteam"],
        help="defensive self-attack: sandboxed suite, catalog, crescendo",
        description=("nm redteam\n"
                     "nm redteam catalog\n"
                     "nm redteam all\n"
                     "nm redteam <scenario-id>\n"
                     "nm redteam crescendo <scenario-id>\n"
                     "The console twin of /redteam: attack scenarios "
                     "against a sandboxed copy of the agent loop, "
                     "rendered as a verdict-first report."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    redteam_p.add_argument("redteam_rest", nargs="*", default=[],
                           help="action arguments (scenario id, crescendo)")


def _build_cmd_airports_142(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: airports."""
    airports_p = sub.add_parser(
        "airports", aliases=CLI_ALIASES["airports"],
        help="airport table: rows, countries, last refresh, refresh now",
        description=("nm airports [status]\n"
                     "nm airports refresh\n"
                     "The IATA->country table the visa layer answers "
                     "from: status names the rows and countries it "
                     "knows and when it was last refreshed, refresh "
                     "runs the monthly refresh tick on demand."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    airports_p.add_argument("airports_action", nargs="?", default="status",
                            choices=["status", "refresh"],
                            help="Action to perform")
    airports_p.add_argument("airports_rest", nargs="*", default=[],
                            help="action arguments (unused)")
    airports_p.add_argument("--json", action="store_true",
                            help="Output as JSON")


def _build_cmd_compute_143(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: compute."""
    compute_p = sub.add_parser(
        "compute", aliases=CLI_ALIASES["compute"],
        help="computed answers: arithmetic, units, dates, symbolic math, WolframAlpha",
        description=("nm compute <question> [--rung wolfram|sympy|stdlib] [--json]\n"
                     "The computational-answer organ: WolframAlpha when an "
                     "AppID is configured (NM_WOLFRAM_APPID), then the "
                     "sympy CAS, then exact stdlib arithmetic, units and "
                     "dates. Every answer names its rung and its "
                     "derivation; an unanswerable question says so."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    compute_p.add_argument("question", nargs="+",
                           help="the question in plain words")
    compute_p.add_argument("--rung", default="auto",
                           choices=["auto", "wolfram", "sympy", "stdlib"],
                           help="one rung instead of the ladder")
    compute_p.add_argument("--json", action="store_true",
                           help="Output as JSON")


def _build_cmd_soundtrack_144(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: soundtrack."""
    soundtrack_p = sub.add_parser(
        "soundtrack", aliases=CLI_ALIASES["soundtrack"],
        help="what song plays in a film or TV scene — song, artist, scene, /play",
        description=("nm soundtrack <show|film> [S1E2]\n"
                     "nm soundtrack song <track> [--artist X]\n"
                     "nm soundtrack clip <path>\n"
                     "nm soundtrack add --work <title> --track <title> "
                     "[--kind tv|film|game] [--season N] [--episode N] "
                     "[--scene ...]\n"
                     "nm soundtrack vote --work <title> --track <title> "
                     "confirm|deny\n"
                     "The soundtrack index: seeded from public soundtrack "
                     "listings, every entry labelled with provenance and "
                     "confidence; an unknown work or song is refused "
                     "honestly, never invented."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    soundtrack_p.add_argument("soundtrack_query", nargs="*", default=[],
                              help="show/film and episode, or song|clip|add|vote …")
    soundtrack_p.add_argument("--artist", default="",
                              help="artist for song/add/vote")
    soundtrack_p.add_argument("--work", default="",
                              help="work title for add/vote")
    soundtrack_p.add_argument("--track", default="",
                              help="track title for add/vote")
    soundtrack_p.add_argument("--kind", default="tv",
                              choices=["tv", "film", "game"],
                              help="kind of work for add")
    soundtrack_p.add_argument("--season", type=int, default=None,
                              help="season for add")
    soundtrack_p.add_argument("--episode", type=int, default=None,
                              help="episode for add")
    soundtrack_p.add_argument("--scene", default="",
                              help="scene note for add")
    soundtrack_p.add_argument("--json", action="store_true",
                              help="Output as JSON")


def _build_cmd_evidence_145(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: evidence."""
    evidence_p = sub.add_parser(
        "evidence", aliases=CLI_ALIASES["evidence"],
        help="research answers from real papers — claim, method, result, stance",
        description=("nm evidence <research question> [--limit N]\\n"
                     "nm evidence list\\n"
                     "nm evidence show <id>\\n"
                     "nm evidence table <id>\\n"
                     "The evidence organ: the question is asked of the "
                     "open scholarly corpus (OpenAlex, Semantic Scholar, "
                     "arXiv), the paper set is screened, a cited "
                     "extraction table is built per paper, and the "
                     "synthesis names what agrees, what disagrees and "
                     "what is still unanswered. A question with no papers "
                     "is refused honestly, never invented."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    evidence_p.add_argument("evidence_query", nargs="*", default=[],
                            help="research question, or list|show|table …")
    evidence_p.add_argument("--limit", type=int, default=10,
                            help="max papers in the set")
    evidence_p.add_argument("--json", action="store_true",
                            help="Output as JSON")


def _build_cmd_devask_146(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: devask."""
    devask_p = sub.add_parser(
        "devask", aliases=CLI_ALIASES["devask"],
        help="developer answers with cited sources and executed code",
        description=("nm devask <question or pasted stack trace> [--limit N]\\\\n"
                     "nm devask list\\\\n"
                     "nm devask show <id>\\\\n"
                     "The dev-answer organ: the question is asked of the "
                     "dev source pack (Devon's own code index first, then "
                     "the live web backends), the answer is synthesised "
                     "with real citations, and every self-contained code "
                     "block is EXECUTED before it is presented — a block "
                     "that did not run green is labelled not verified, "
                     "never presented as working. A question no source "
                     "answers is refused honestly, never invented."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    devask_p.add_argument("devask_query", nargs="*", default=[],
                          help="developer question, pasted stack trace, "
                               "or list|show …")
    devask_p.add_argument("--limit", type=int, default=5,
                          help="max cited sources")
    devask_p.add_argument("--json", action="store_true",
                          help="Output as JSON")


def _build_cmd_explain_147(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: explain."""
    explain_p = sub.add_parser(
        "explain", aliases=CLI_ALIASES["explain"],
        help="explain a shell command fragment by fragment",
        description=("nm explain <shell command> [--json]\\\\n"
                     "nm explain run <shell command> [--json]\\\\n"
                     "nm explain list\\\\n"
                     "nm explain show <id>\\\\n"
                     "nm explain ingest [--man-root <dir>]\\\\n"
                     "nm explain status\\\\n"
                     "The shell-command explainer: each fragment of the "
                     "command is annotated with the exact help text for "
                     "that fragment, grounded in the man pages of the "
                     "binaries actually installed on this host, in "
                     "--help output harvested in the sandbox, or in "
                     "tldr pages (with --online). A fragment with no "
                     "grounded doc is marked unknown, never filled in "
                     "silently. The explainer itself never executes "
                     "anything; 'run' explains first and only then "
                     "runs the command in the sandbox."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    explain_p.add_argument("explain_query", nargs="*", default=[],
                           help="shell command, or list|show|ingest|"
                                "status|run …")
    explain_p.add_argument("--man-root", default=None,
                           help="man root to ingest from (ingest only)")
    explain_p.add_argument("--online", action="store_true",
                           help="allow tldr page fetches")
    explain_p.add_argument("--json", action="store_true",
                           help="Output as JSON")


def _build_cmd_regex_148(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: regex."""
    regex_p = sub.add_parser(
        "regex", aliases=CLI_ALIASES["regex"],
        help="regex workbench — test, explain and debug patterns, generate code that is executed to prove it",
        description=("nm regex '<pattern>' --text '<text>' [--flavour python]\\\\n"
                     "nm regex gen '<description>'\\\\n"
                     "nm regex debug '<pattern>' --text '<text>'\\\\n"
                     "nm regex sub '<pattern>' --replacement '<replacement>' --text '<text>'\\\\n"
                     "nm regex code <id> <lang>\\\\n"
                     "nm regex list\\\\n"
                     "nm regex show <id>\\\\n"
                     "The regex-lab organ: the pattern is parsed by a "
                     "real pattern parser (token tree + plain-English "
                     "explanation), matched with groups, named groups "
                     "and positions, traced with a step budget that "
                     "catches catastrophic backtracking, and code is "
                     "generated per language and EXECUTED to prove it "
                     "reproduces the session's matches. A generated "
                     "pattern is proved against positive and negative "
                     "cases before it is printed. A pattern a flavour "
                     "does not support is refused by name; a flavour "
                     "with no engine here is labelled not verifiable, "
                     "never simulated."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    regex_p.add_argument("regex_query", nargs="*", default=[],
                         help="pattern, or gen|debug|sub|code|list|show …")
    regex_p.add_argument("--text", action="append", default=[],
                         help="sample text to test (repeatable)")
    regex_p.add_argument("--flavour", default="python",
                         help="regex flavour: python, javascript, go, "
                              "rust, java, dotnet, pcre2")
    regex_p.add_argument("--flags", default="",
                         help="flags: i m s x a u")
    regex_p.add_argument("--replacement", default="",
                         help="replacement for the sub verb")
    regex_p.add_argument("--json", action="store_true",
                         help="Output as JSON")


def _build_cmd_fmt_149(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: fmt."""
    fmt_p = sub.add_parser(
        "fmt", aliases=CLI_ALIASES["fmt"],
        help="beautify, minify, validate and convert text — JSON, YAML, TOML, XML, SQL, CSS, HTML",
        description=("nm fmt '<text>' [--json]\\\\n"
                     "nm fmt json '<text>' [--json]\\\\n"
                     "nm fmt validate json '<text>' [--json]\\\\n"
                     "nm fmt minify css 'a { color: red; }' [--json]\\\\n"
                     "nm fmt convert json yaml '<text>' [--json]\\\\n"
                     "nm fmt fix \"{'a': 1,}\" [--json]\\\\n"
                     "nm fmt detect '<text>' [--json]\\\\n"
                     "The textfmt organ: the input is parsed by a real "
                     "parser first, so a malformed input returns a "
                     "located error (line, column, machine-readable "
                     "kind), never a guess; convert/convert-back "
                     "returns equal data; damaged JSON is repaired and "
                     "the repair is proved with a real parse. A format "
                     "she cannot detect is refused by name. Text comes "
                     "from the argument, or from stdin when no text is "
                     "given."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    fmt_p.add_argument("fmt_query", nargs="*", default=[],
                       help="text, or validate|minify|convert|fix|detect …")
    fmt_p.add_argument("--format", dest="fmt_format", default=None,
                       help="format of the input (json, yaml, toml, xml, "
                            "csv, sql, css, html, js); auto-detected when "
                            "omitted")
    fmt_p.add_argument("--to-format", dest="to_format", default=None,
                       help="target format for convert")
    fmt_p.add_argument("--json", action="store_true",
                       help="Output as JSON")


def _build_cmd_consensus_150(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: consensus."""
    consensus_p = sub.add_parser(
        "consensus", aliases=CLI_ALIASES["consensus"],
        help="what the literature agrees on — quality-weighted stance meter",
        description=("nm consensus <yes/no research question> [--deep]\\\\n"
                     "nm consensus list\\\\n"
                     "nm consensus show <id>\\\\n"
                     "nm consensus meter <id>\\\\n"
                     "The consensus organ: the question is asked of the "
                     "open scholarly corpus (OpenAlex, Semantic Scholar, "
                     "arXiv), each paper's finding is classified yes / "
                     "no / possibly / mixed and weighed by quality "
                     "(citations, recency, study design — never count "
                     "alone), and the answer is a meter with the "
                     "dissent named by name and what would change it "
                     "computed from the meter's own weights. A question "
                     "that is not yes/no gets prose instead of a meter; "
                     "a question with no papers is refused honestly, "
                     "never invented."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    consensus_p.add_argument("consensus_query", nargs="*", default=[],
                             help="yes/no research question, or list|show|meter …")
    consensus_p.add_argument("--deep", action="store_true",
                             help="deeper set: 25 papers instead of 10")
    consensus_p.add_argument("--json", action="store_true",
                             help="Output as JSON")


def _build_cmd_papergraph_151(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: papergraph."""
    papergraph_p = sub.add_parser(
        "papergraph", aliases=CLI_ALIASES["papergraph"],
        help="the paper graph around a paper — neighbourhood, clusters, reading order",
        description=("nm papergraph <title or DOI> [--deep]\\\\n"
                     "nm papergraph list\\\\n"
                     "nm papergraph show <id>\\\\n"
                     "nm papergraph graph <id>\\\\n"
                     "The paper-graph organ: the seed paper is resolved "
                     "against the open scholarly corpus (OpenAlex, "
                     "Semantic Scholar fallback), the citation "
                     "neighbourhood is counted from reference sets "
                     "(co-citation + bibliographic coupling, pure "
                     "counting, deterministic), and the answer names the "
                     "clusters and the reading order — what to read next "
                     "and why. A seed with no paper is refused honestly, "
                     "never invented."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    papergraph_p.add_argument("paper_graph_query", nargs="*", default=[],
                              help="title or DOI, or list|show|graph …")
    papergraph_p.add_argument("--deep", action="store_true",
                              help="deeper pool: 100 seed references, 50 citers, 60 nodes")
    papergraph_p.add_argument("--json", action="store_true",
                              help="Output as JSON")


def _build_cmd_visuals_152(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: visuals."""
    visuals_p = sub.add_parser(
        "visuals", aliases=CLI_ALIASES["visuals"],
        help="visuals organ — scene render, codegraph, bridge, honest status",
        description=("nm visuals status|probe|render|codegraph|bridge|profile [--json]\n"
                     "The visuals organ standalone surface: measured backend/"
                     "renderer status, a real render probe, codegraph scenes, "
                     "and the localhost bridge. Caps are NM_VISUALS_* env, "
                     "0=unlimited."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    visuals_p.add_argument("visuals_query", nargs="*", default=[],
                           help="status|probe|render|codegraph|bridge|profile …")
    visuals_p.add_argument("--json", action="store_true",
                           help="Output as JSON")


def _build_cmd_scholar_153(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: scholar."""
    scholar_p = sub.add_parser(
        "scholar", aliases=CLI_ALIASES["scholar"],
        help="the full Semantic Scholar record of a paper — TLDR, influential citations, open-access PDF",
        description=("nm scholar <title or DOI>\\n"
                     "nm scholar list\\n"
                     "nm scholar show <id>\\n"
                     "nm scholar watch <topic>\\n"
                     "nm scholar feeds\\n"
                     "nm scholar unwatch <topic>\\n"
                     "The paper-record organ: the full Semantic Scholar "
                     "record — authors, venue, year, citation counts, the "
                     "influential citations named with their intents, a "
                     "one-line TLDR, fields of study, and the open-access "
                     "PDF when one exists. A paper with no record is "
                     "refused honestly, never invented."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    scholar_p.add_argument("scholar_query", nargs="*", default=[],
                           help="title or DOI, or list|show|watch|feeds|unwatch …")
    scholar_p.add_argument("--json", action="store_true",
                           help="Output as JSON")


def _build_cmd_readpaper_154(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: readpaper."""
    readpaper_p = sub.add_parser(
        "readpaper", aliases=CLI_ALIASES["readpaper"],
        help="read a paper and explain it in plain language — findings quoted verbatim, equations and tables unpacked",
        description=("nm readpaper <DOI or title>\\n"
                     "nm readpaper text <pasted paper text>\\n"
                     "nm readpaper list\\n"
                     "nm readpaper show <id>\\n"
                     "nm readpaper ask <id> <question>\\n"
                     "nm readpaper explain <id> <equation 1|table 1>\\n"
                     "nm readpaper cite <id> [apa|mla|chicago|bibtex]\\n"
                     "nm readpaper paraphrase <text>\\n"
                     "The paper-reader organ: what the paper asks, what "
                     "it did, what it found (every finding quoted "
                     "verbatim), why it matters, and the hard parts "
                     "unpacked. A paper with no record, or a question "
                     "the paper does not cover, is refused honestly, "
                     "never invented."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    readpaper_p.add_argument("readpaper_query", nargs="*", default=[],
                             help="DOI or title, or list|show|ask|explain|cite|paraphrase|text …")
    readpaper_p.add_argument("--json", action="store_true",
                             help="Output as JSON")


def _build_cmd_soundscape_155(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: soundscape."""
    soundscape_p = sub.add_parser(
        "soundscape", aliases=CLI_ALIASES["soundscape"],
        help="compose and render ambient soundscapes — noise, scenes, mixes",
        description=("nm soundscape <rain|forest|cafe|brown noise|sleep|…>\\n"
                     "nm soundscape list\\n"
                     "nm soundscape mixes\\n"
                     "nm soundscape save <name> <generator>\\n"
                     "nm soundscape tune <mix> <stem|band> <dB>\\n"
                     "nm soundscape tone <freq>\\n"
                     "nm soundscape calibrate <band Hz> <gain dB>\\n"
                     "The soundscape machine: noise colours with measured "
                     "spectra, binaural beats and drones, and layered "
                     "scenes — every stem synthesised in code, nothing "
                     "faked; an unknown generator is refused honestly."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    soundscape_p.add_argument("soundscape_query", nargs="*", default=[],
                              help="soundscape name, preset, natural words, or list|mixes|save|tune|tone|calibrate …")
    soundscape_p.add_argument("--duration", type=float, default=None,
                              help="render length in seconds (max 300)")
    soundscape_p.add_argument("--timer", type=float, default=None,
                              help="sleep timer in minutes (fades out at the end)")
    soundscape_p.add_argument("--animate", action="store_true",
                              help="drift the sliders slowly while rendering")
    soundscape_p.add_argument("--no-animate", action="store_true",
                              help="hold the sliders still")
    soundscape_p.add_argument("--fade", type=float, default=None,
                              help="fade the tail out over N seconds")
    soundscape_p.add_argument("--json", action="store_true",
                              help="Output as JSON")


def _build_cmd_flight_156(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: flight."""
    flight_p = sub.add_parser(
        "flight", aliases=CLI_ALIASES["flight"],
        help="live flight tracking: position, altitude, speed, ETA, track map, watches",
        description=("nm flight <flight>\\n"
                     "nm flight area <IATA> | nm flight area <lat_min> <lon_min> <lat_max> <lon_max>\\n"
                     "nm flight watch <flight> [destination] [expect-epoch]\\n"
                     "nm flight unwatch <flight>\\n"
                     "nm flight watches\\n"
                     "nm flight tick\\n"
                     "Where a flight is RIGHT NOW, from the open ADS-B "
                     "feeds (OpenSky) — never the schedule: live "
                     "position, altitude, speed, heading, ETA, data age "
                     "and source, plus the track map she draws herself. "
                     "A watch pings when the flight lands, diverts, "
                     "runs late or vanishes."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    flight_p.add_argument("flight_action", nargs="?", default="",
                          help="flight to track, or area | watch | unwatch | watches | tick")
    flight_p.add_argument("flight_rest", nargs="*", default=[],
                          help="action arguments (destination, expect-epoch, box)")
    flight_p.add_argument("--json", action="store_true",
                          help="Output as JSON")


def _build_cmd_i18n_157(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: i18n."""
    i18n_p = sub.add_parser(
        "i18n", aliases=CLI_ALIASES["i18n"],
        help="catalog translations, plurals, locale formatting",
        description=("nm i18n [status]\\n"
                     "nm i18n locales\\n"
                     "nm i18n translate <locale> <key> [name=value …] [count=N]\\n"
                     "nm i18n plural <locale> <key> <count>\\n"
                     "nm i18n check\\n"
                     "nm i18n format number <locale> <value> [decimals=N]\\n"
                     "nm i18n format date <locale> <YYYY-MM-DD> [short|medium|long]\\n"
                     "nm i18n format currency <locale> <amount> [CODE]\\n"
                     "nm i18n format percent <locale> <0.125>\\n"
                     "nm i18n bridge <pack>\\n"
                     "nm i18n mt <locale>\\n"
                     "The i18n organ from the console — the same control "
                     "as /i18n and the i18n brain tool, over the same "
                     "pinned catalogs. A key no catalog carries renders "
                     "as its English source string and says so."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    i18n_p.add_argument("i18n_action", nargs="?", default="status",
                        help="status | locales | translate | plural | check | format | bridge | mt")
    i18n_p.add_argument("i18n_rest", nargs="*", default=[],
                        help="action arguments")
    i18n_p.add_argument("--json", action="store_true",
                        help="Output as JSON")


def _build_cmd_location_158(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: location."""
    location_p = sub.add_parser(
        "location", aliases=CLI_ALIASES["location"],
        help="consent-gated location: fences, reminders, pins, live shares",
        description=("nm location [status]\\n"
                     "nm location consent [grant|revoke <scope>]\\n"
                     "nm location fence add circle <lat,lon> <radius_m> <label>\\n"
                     "nm location fence add polygon <lat,lon>;<lat,lon>;… <label>\\n"
                     "nm location fence list | nm location fence remove <id|label>\\n"
                     "nm location remind <fence> <enter|exit> <message>\\n"
                     "nm location reminders | nm location unremind <id> | nm location rearm <id>\\n"
                     "nm location pin <lat,lon>\\n"
                     "nm location share start <chat> <minutes> [precision]\\n"
                     "nm location share stop [id] | nm location share status | nm location share decisions [N]\\n"
                     "Consent-gated location primitives, never tracking: "
                     "every pin is a location the owner supplied. The "
                     "same control as /location and the location brain "
                     "tool, over the same stores /map fence and /map "
                     "share use."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    location_p.add_argument("location_action", nargs="?", default="status",
                            help="status | consent | fence | remind | reminders | unremind | rearm | pin | share")
    location_p.add_argument("location_rest", nargs="*", default=[],
                            help="action arguments")
    location_p.add_argument("--json", action="store_true",
                            help="Output as JSON")


def _build_cmd_travel_159(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: travel."""
    travel_p = sub.add_parser(
        "travel", aliases=CLI_ALIASES["travel"],
        help="travel organ: price watchers, trips, visa, airports, clients, group trips",
        description=("nm travel [status]\\n"
                     "nm travel watch add <ORIGIN> <DEST> <YYYY-MM-DD> [target <kobo>] [threshold <pct>] [notify <drop|rise|any>]\\n"
                     "nm travel watches | nm travel unwatch <id> | nm travel check [id]\\n"
                     "nm travel history <id> [days] | nm travel forecast <id> | nm travel grid <ORIGIN> <DEST> <date> [days]\\n"
                     "nm travel trip list | nm travel trip <id> | nm travel trip add <text>\\n"
                     "nm travel trip status|timeline|conflicts|packing|ics|docs|delete <id>\\n"
                     "nm travel visa <ORIGIN> <DEST> <PASSPORT> | nm travel visa <trip_id> <passport>\\n"
                     "nm travel airports | nm travel airports <IATA> | nm travel airports refresh\\n"
                     "nm travel client list | nm travel client create <name> | nm travel client ask <id> <q>\\n"
                     "nm travel client knowledge <id> <title> | <text> | nm travel client spend <id>\\n"
                     "nm travel client onboard <id> | nm travel client templates | nm travel client template <kind> [name]\\n"
                     "nm travel client escalate <text>\\n"
                     "nm travel gtrip <…> --group <platform:chat_id>\\n"
                     "The whole travel organ from the console — the same "
                     "control as the travel brain tool. Prices are "
                     "advisory; visa answers come from the curated table "
                     "only."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    travel_p.add_argument("travel_action", nargs="?", default="status",
                          help="status | watch | watches | unwatch | check | history | forecast | grid | trip | visa | airports | client | gtrip")
    travel_p.add_argument("travel_rest", nargs="*", default=[],
                          help="action arguments")
    travel_p.add_argument("--group", default="",
                          help="group key for gtrip verbs, e.g. telegram:123")
    travel_p.add_argument("--json", action="store_true",
                          help="Output as JSON")


def _build_cmd_breach_160(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: breach."""
    breach_p = sub.add_parser(
        "breach", aliases=CLI_ALIASES["breach"],
        help="breach exposure: email/domain via HIBP, password via Pwned Passwords k-anonymity, watch",
        description=("nm breach <email|domain> | nm breach password <password> | nm breach watch add|remove|list|status|check [--json]\n"
                     "The breach organ: an account check names every breach "
                     "with its date and the data classes it exposed "
                     "(official HIBP v3, key-gated NM_OSINT_HIBP_KEY); a "
                     "password check sends only 5 hash characters to the "
                     "Pwned Passwords range service; the watch pages the "
                     "owner when a new breach names a watched address."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    breach_p.add_argument("target", nargs="+",
                          help="email, domain, 'password <password>', or 'watch …'")
    breach_p.add_argument("--json", action="store_true",
                          help="Output as JSON")


def _build_cmd_scam_161(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: scam."""
    scam_p = sub.add_parser(
        "scam", aliases=CLI_ALIASES["scam"],
        help="general scam assessment: assess any message/text/link, listing checks, status, caps",
        description=("nm scam assess <message/text/link> | nm scam listing <link or text> | nm scam status | nm scam caps [--json]\n"
                     "Descriptor + structural URL scoring over any text (urgency, advance-fee, "
                     "impersonation, OTP requests, lookalike-brand links…); listing delegates to "
                     "the property rental checks; --links feeds adds live threat-feed evidence "
                     "(urlhaus/ThreatFox/urlscan/DNS/RDAP). Heuristic patterns, not proof."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    scam_p.add_argument("target", nargs="*",
                        help="assess <text>, listing <link/text>, status, or caps")
    scam_p.add_argument("--mode", default="",
                        choices=["", "corroboration", "strict", "lenient"],
                        help="threshold mode")
    scam_p.add_argument("--links", default="",
                        choices=["", "heuristic", "feeds", "off"],
                        help="link-check mode")
    scam_p.add_argument("--json", action="store_true",
                        help="Output as JSON")


def _build_cmd_engage_162(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: engage."""
    engage_p = sub.add_parser(
        "engage", aliases=CLI_ALIASES["engage"],
        help="run the full engagement chain on a domain",
        description=("nm engage <domain> [--case <name>] [--from <stage>] "
                     "[--until <stage>] [--workers N] [--rounds N] "
                     "[--dry-run] [--client <name>] [--scope <note>] "
                     "[--json]\n"
                     "Stages run in order and each writes its artifacts "
                     "into the case dir: seed -> recon -> brute -> probe "
                     "-> evidence -> report. A stage that fails is "
                     "recorded and the run continues; every stage can be "
                     "skipped (--from/--until) and every network stage "
                     "has a --dry-run that plans without fetching."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    engage_p.add_argument("domain")
    engage_p.add_argument("--case", default="")
    engage_p.add_argument("--from", dest="start_from", choices=_ENGAGE_STAGES,
                          default="seed")
    engage_p.add_argument("--until", choices=_ENGAGE_STAGES, default="report")
    engage_p.add_argument("--workers", type=int, default=20)
    engage_p.add_argument("--rounds", type=int, default=2)
    engage_p.add_argument("--dry-run", action="store_true")
    engage_p.add_argument("--client", default="")
    engage_p.add_argument("--scope", default="")
    engage_p.add_argument("--json", action="store_true")


def _build_cmd_burn_163(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: burn."""
    burn_p = sub.add_parser(
        "burn", aliases=CLI_ALIASES["burn"],
        help="burn-after-reading notes: seal a note, read it once, it is gone",
        description=("nm burn seal <text...> [--expire 1h|1d|7d|30d|never] [--password WORD]\\n"
                     "nm burn read <code> [--password WORD]\\n"
                     "nm burn list\\n"
                     "nm burn purge <note-id>\\n"
                     "nm burn tick\\n"
                     "A note is sealed under a fresh random key; the "
                     "link carries the key and never lives in storage. "
                     "The first read shows the text and destroys it — "
                     "a second read finds nothing. A wrong code or "
                     "password refuses and leaves the note sealed."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    burn_p.add_argument("burn_action", nargs="?", default="",
                        help="seal | read | list | purge | tick")
    burn_p.add_argument("burn_rest", nargs="*", default=[],
                        help="action arguments (text, code, note id)")
    burn_p.add_argument("--json", action="store_true",
                        help="Output as JSON")


def _build_cmd_focus_164(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: focus."""
    focus_p = sub.add_parser("focus", aliases=CLI_ALIASES["focus"],
        help="focus sessions: start, pause, resume, stop, interrupt, status, today, week, month, mix",
        description=("nm focus [status]\\n"
                     "nm focus start [label] [--mix <id>]\\n"
                     "nm focus pause · resume · stop [note] · interrupt [note]\\n"
                     "nm focus today · week · month\\n"
                     "nm focus mix [list] · show <id> · play <id> · "
                     "assemble [mood] · refresh\\n"
                     "The same sessions as chat /focus, over the same "
                     "timer; week/month render the same weekly/monthly "
                     "review chat does."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    focus_p.add_argument("focus_action", nargs="?", default="status",
                         help="Action to perform")
    focus_p.add_argument("focus_rest", nargs="*", default=[],
                         help="action arguments (label / note)")
    focus_p.add_argument("--json", action="store_true",
                         help="Output as JSON")


def _build_cmd_planning_165(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: planning."""
    planning_p = sub.add_parser("planning", aliases=CLI_ALIASES["planning"],
        help="unified planning: status, alerts, graph, route, eta, congestion, whatif, logistics, montecarlo, pert, calibration, failures",
        description=("nm planning [status]\\n"
                     "nm planning alerts · graph <verbs> · route <verbs> · eta <verbs> · congestion <verbs>\\n"
                     "nm planning whatif <decision> | <opt1; opt2; ...>\\n"
                     "nm planning logistics <name> | <origin> | <destination> | <weight_kg> [| distance_km | carrier]\\n"
                     "nm planning montecarlo <task> | <opt; likely; pessimistic> ... · pert <task> <o> <m> <p>\\n"
                     "nm planning calibration · failures\\n"
                     "The same organ as chat /planning — graph/route/eta/congestion take the same verbs as /graph, /route, /eta, /congestion"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    planning_p.add_argument("planning_action", nargs="?", default="status",
                            choices=["status", "alerts", "graph", "route",
                                     "eta", "congestion", "whatif",
                                     "logistics", "montecarlo", "pert",
                                     "calibration", "failures", "help"],
                            help="Action to perform")
    planning_p.add_argument("planning_rest", nargs="*", default=[],
                            help="action arguments")
    planning_p.add_argument("--json", action="store_true",
                            help="Output as JSON")


def _build_cmd_workflow_166(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: workflow."""
    workflow_p = sub.add_parser("workflow", aliases=CLI_ALIASES["workflow"],
        help="saved workflow scripts: list, show, status, run, cancel, resume",
        description=("nm workflow [list]\\n"
                     "nm workflow show <name> · status [name]\\n"
                     "nm workflow run <name> · cancel <name> · resume <name>\\n"
                     "The store half of chat /workflow — drafting a new "
                     "workflow from <task> needs the brain and stays "
                     "chat-only."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    workflow_p.add_argument("workflow_action", nargs="?", default="list",
                            help="Action to perform")
    workflow_p.add_argument("workflow_rest", nargs="*", default=[],
                            help="action arguments (workflow name)")
    workflow_p.add_argument("--json", action="store_true",
                            help="Output as JSON")


def _build_cmd_plan_167(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: plan."""
    plan_p = sub.add_parser("plan", aliases=CLI_ALIASES["plan"],
        help="saved Implementation Plans: list, show, status",
        description=("nm plan [list]\\n"
                     "nm plan show <id> · status [id]\\n"
                     "The store half of chat /plan — drafting a new plan "
                     "from <task> needs the brain and stays chat-only."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    plan_p.add_argument("plan_action", nargs="?", default="list",
                        help="Action to perform")
    plan_p.add_argument("plan_rest", nargs="*", default=[],
                        help="action arguments (plan id)")
    plan_p.add_argument("--json", action="store_true",
                        help="Output as JSON")


def _build_cmd_museum_168(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: museum."""
    museum_p = sub.add_parser("museum", aliases=CLI_ALIASES["museum"],
        help="the Museum census: every system as sendable cards",
        description=("nm museum [census|<shelf>]\\n"
                     "nm museum find <id>\\n"
                     "nm museum search <words>\\n"
                     "nm museum zip <id> | unzip <id>\\n"
                     "nm museum attach <slug> <id> [note] | detach <slug> <id> | companions <slug> | cite <slug>\\n"
                     "nm museum status | shelves | actions | health\\n"
                     "nm museum send <id> — refused: sending needs a "
                     "live chat\\n"
                     "The same census as chat /museum, over the same "
                     "Museum; send is a chat-only verb."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    museum_p.add_argument("museum_action", nargs="?", default=None,
                          help="census, status, shelves, actions, health, a shelf name, find, search, zip, unzip, attach, detach, companions, cite, or send")
    museum_p.add_argument("museum_rest", nargs="*", default=[],
                          help="action arguments (card id)")
    museum_p.add_argument("--json", action="store_true",
                          help="Output as JSON")


def _build_cmd_community_169(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: community."""
    community_p = sub.add_parser("community", aliases=CLI_ALIASES["community"],
        help="the community board: list, show, status, member list (post/mirror stay chat-only)",
        description=("nm community [list]\\n"
                     "nm community show <id|name>\\n"
                     "nm community status\\n"
                     "nm community member list <g1|key>\\n"
                     "The read half of chat /community, over the same "
                     "communities index and arms store; post, mirror, "
                     "arm, disarm, link, unlink, sync and member "
                     "add/link/unlink stay chat-only — nm community "
                     "mirror is deliberately not built."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    community_p.add_argument("community_action", nargs="?", default=None,
                             help="list, show, status, or member list")
    community_p.add_argument("community_rest", nargs="*", default=[],
                             help="action arguments (community id/name)")
    community_p.add_argument("--json", action="store_true",
                             help="Output as JSON")


def _build_cmd_groups_170(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: groups."""
    groups_p = sub.add_parser("groups", aliases=CLI_ALIASES["groups"],
        help="the groups board: every group/channel, economy, waiting",
        description=("nm groups\\n"
                     "The same board as chat /groups, over the same "
                     "GroupSurface — status, member count, economy "
                     "health, pending actions — as plain text."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    groups_p.add_argument("groups_action", nargs="?", default=None,
                          help="the board takes no arguments")
    groups_p.add_argument("groups_rest", nargs="*", default=[],
                          help="action arguments (unused)")
    groups_p.add_argument("--json", action="store_true",
                          help="Output as JSON")


def _build_cmd_fed_171(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: fed."""
    fed_p = sub.add_parser("fed", aliases=CLI_ALIASES["fed"],
        help="the federation board: list, status, info (sync stays chat-only)",
        description=("nm fed [list]\\n"
                     "nm fed status\\n"
                     "nm fed info <fed-id|name>\\n"
                     "nm fed sync <fed-id> — refused: syncing needs the live chat path, run /fedsync from a chat\\n"
                     "The read half of chat /fedinfo + /myfeds, over the same federation store, BanList and fed event log; banning, unbanning and syncing stay chat-only."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    fed_p.add_argument("fed_action", nargs="?", default=None,
                       help="list, status, info, or sync")
    fed_p.add_argument("fed_rest", nargs="*", default=[],
                       help="action arguments (federation id/name)")
    fed_p.add_argument("--json", action="store_true",
                       help="Output as JSON")


def _build_cmd_fedban_172(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: fedban."""
    fedban_p = sub.add_parser("fedban", aliases=CLI_ALIASES["fedban"],
        help="the Devon-global federation ban: status, scope, preview (ban/unban stay chat-only)",
        description=("nm fedban status\\n"
                     "nm fedban scope\\n"
                     "nm fedban preview <user>\\n"
                     "nm fedban on|off\\n"
                     "nm fedban ban|unban <user> — refused: banning needs the live chat path, run /fedban from a chat\\n"
                     "The read half of chat /fedban, over the same federation store, BanList and fed event log; the console is the owner's seat, so scope here is the owner tier. The on/off switch is a store write, so it works here."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    fedban_p.add_argument("fedban_action", nargs="?", default=None,
                       help="status, scope, preview, on, off, ban, or unban")
    fedban_p.add_argument("fedban_rest", nargs="*", default=[],
                       help="action arguments (user id for preview)")
    fedban_p.add_argument("--json", action="store_true",
                       help="Output as JSON")


def _build_cmd_digest_173(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: digest."""
    digest_p = sub.add_parser("digest", aliases=CLI_ALIASES["digest"],
        help="group digests: the board, or one group by name",
        description=("nm digest [name]\\n"
                     "The read half of chat /digest, over the same "
                     "digest builder and message log; policy sets "
                     "state and stays chat-only."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    digest_p.add_argument("digest_action", nargs="?", default=None,
                          help="a group name/key substring")
    digest_p.add_argument("digest_rest", nargs="*", default=[],
                          help="action arguments (group name words)")
    digest_p.add_argument("--json", action="store_true",
                          help="Output as JSON")


def _build_cmd_timeline_174(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: timeline."""
    room = _shared['room']
    timeline = sub.add_parser("timeline", aliases=CLI_ALIASES["timeline"],
                              help="event timeline: what happened, newest first")
    timeline.add_argument("--session", default="",
                          help="filter by session id")
    timeline.add_argument("--project", default="",
                          help="filter by project id")
    timeline.add_argument("--mission", default="",
                          help="filter by mission id")
    timeline.add_argument("--artifact", default="",
                          help="filter by artifact id")
    timeline.add_argument("--topic", default="",
                          help="filter by topic (glob, e.g. 'mission.*')")
    timeline.add_argument("--limit", type=int, default=50,
                          help="max rows (default 50)")
    timeline.add_argument("--json", action="store_true",
                          help="Output as JSON")
    room_sub = room.add_subparsers(dest="room_action", required=True)
    r_new = room_sub.add_parser("new", help="create a room")
    r_new.add_argument("title", help="room title")
    r_new.add_argument("--kind", default="ad_hoc",
                       choices=["goal", "project", "ad_hoc"])
    r_new.add_argument("--linked", default="",
                       help="linked goal/project id")
    r_new.add_argument("--json", action="store_true", help="Output as JSON")
    r_list = room_sub.add_parser("list", help="list rooms")
    r_list.add_argument("--status", default="",
                        help="filter: active|paused|archived")
    r_list.add_argument("--json", action="store_true", help="Output as JSON")
    r_enter = room_sub.add_parser("enter", help="enter a room (prints ROOM.md)")
    r_enter.add_argument("slug", help="room slug")
    r_enter.add_argument("--json", action="store_true", help="Output as JSON")
    r_status = room_sub.add_parser("status", help="room progress/blockers/decisions")
    r_status.add_argument("slug", help="room slug")
    r_status.add_argument("--json", action="store_true", help="Output as JSON")
    for _name in ("archive", "pause", "resume"):
        _p = room_sub.add_parser(_name, help=f"{_name} a room")
        _p.add_argument("slug", help="room slug")
        _p.add_argument("--json", action="store_true", help="Output as JSON")
    r_link = room_sub.add_parser("link", help="read-only cross reference")
    r_link.add_argument("slug_a", help="first room slug")
    r_link.add_argument("slug_b", help="second room slug")
    r_link.add_argument("--json", action="store_true", help="Output as JSON")
    r_search = room_sub.add_parser("search", help="search rooms")
    r_search.add_argument("query", help="search query")
    r_search.add_argument("--deep", action="store_true",
                          help="also search files/ contents")
    r_search.add_argument("--json", action="store_true", help="Output as JSON")
    r_tick = room_sub.add_parser("tick", help="advance active rooms now")
    r_tick.add_argument("--json", action="store_true", help="Output as JSON")
    r_stale = room_sub.add_parser("stale", help="rooms idle > N days")
    r_stale.add_argument("--days", type=float, default=30.0)
    r_stale.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_improve_175(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: improve."""
    improve = sub.add_parser("improve", aliases=CLI_ALIASES["improve"],
        help="Self-improvement engine: skill rewrites, lessons, canaries",
        description=("nm improve status\n"
                     "nm improve lessons [--query Q]\n"
                     "nm improve skill <name> --propose\n"
                     "nm improve rollback <skill> <hash>"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    improve_sub = improve.add_subparsers(dest="improve_action", required=True)
    imp_status = improve_sub.add_parser("status", help="loop state, recent edits, lesson stats")
    imp_status.add_argument("--json", action="store_true", help="Output as JSON")
    imp_lessons = improve_sub.add_parser("lessons", help="list lessons, optionally filtered by relevance")
    imp_lessons.add_argument("--query", default="", help="filter by relevance to Q")
    imp_lessons.add_argument("--limit", type=int, default=20)
    imp_lessons.add_argument("--json", action="store_true", help="Output as JSON")
    imp_skill = improve_sub.add_parser("skill", help="skill operations")
    imp_skill.add_argument("name", help="skill name")
    imp_skill.add_argument("--propose", action="store_true",
                           help="manually trigger a skill-edit proposal (gate only, no apply)")
    imp_skill.add_argument("--json", action="store_true", help="Output as JSON")
    imp_rollback = improve_sub.add_parser("rollback", help="restore a previous skill version")
    imp_rollback.add_argument("skill", help="skill name")
    imp_rollback.add_argument("hash", help="version hash to restore")
    imp_rollback.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_trade_176(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: trade."""
    trade = sub.add_parser("trade", aliases=CLI_ALIASES["trade"],
        help="FinancialExpert trading brain (Sentinel.py engine)",
        description=("nm trade read XAUUSD [--market forex]\n"
                     "nm trade scan XAUUSD [--market forex]\n"
                     "nm trade setups XAUUSD [--market forex]\n"
                     "nm trade audit [XAUUSD]\n"
                     "nm trade pipeline status|start|stop|tick|audit|autonomous-live enable|disable [--confirm 'I understand autonomous live trading']\n"
                     "nm trade analyze BTC/USDT [--market crypto] [--timeframe 1h]\n"
                     "nm trade backtest XAUUSD --market forex [--profile aggressive]\n"
                     "nm trade signal ETH/USDT\n"
                     "nm trade compare BTC/USDT,ETH/USDT,SOL/USDT\n"
                     "nm trade strategies --market crypto\n"
                     "nm trade paper start BTC/USDT --capital 10000\n"
                     "nm trade paper status [--session ID]\n"
                     "nm trade paper stop [--session ID]\n"
                     "nm trade live unlock --confirm \"I understand\"\n"
                     "nm trade live order BTC/USDT --side buy --size 0.01\n"
                     "nm trade kill\n"
                     "nm trade doctor\n"
                     "nm trade indicators BTC/USDT [--timeframe 1h] [--meta]\n"
                     "nm trade risk size --equity 10000 --entry 2650 --atr 18\n"
                     "nm trade risk policy\n"
                     "nm trade risk set max_daily_loss_pct 5\n"
                     "nm trade lessons check XAUUSD [1h]\n"
                     "nm trade meta status|fit|approve BTC/USDT\n"
                     "nm trade evidence list|weighted|monitor\n"
                     "nm trade status"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    trade_sub = trade.add_subparsers(dest="trade_action", required=True)
    t_read = trade_sub.add_parser("read", help="standing whole-market read (D1·H4·H1·M30·M15·M5 structure + zones)")
    t_read.add_argument("symbol", help="e.g. XAUUSD, BTC/USDT")
    t_read.add_argument("--market", default="crypto", help="crypto|forex|stocks")
    t_read.add_argument("--json", action="store_true", help="Output as JSON")
    t_scan = trade_sub.add_parser("scan", help="one shadow pass: detect + arm playbook setups from a fresh read (never executes)")
    t_scan.add_argument("symbol", help="e.g. XAUUSD, BTC/USDT")
    t_scan.add_argument("--market", default="crypto", help="crypto|forex|stocks")
    t_scan.add_argument("--json", action="store_true", help="Output as JSON")
    t_setups = trade_sub.add_parser("setups", help="live + recent shadow setups from the trading journal")
    t_setups.add_argument("symbol", help="e.g. XAUUSD, BTC/USDT")
    t_setups.add_argument("--market", default="crypto", help="crypto|forex|stocks")
    t_setups.add_argument("--json", action="store_true", help="Output as JSON")
    t_forecast = trade_sub.add_parser("forecast", help="structured forecasts per horizon (12h/1d/3d/7d/15d: direction, point price, interval, excursions — empirical, journaled)")
    t_forecast.add_argument("symbol", help="e.g. XAUUSD, BTC/USDT")
    t_forecast.add_argument("--market", default="crypto", help="crypto|forex|stocks")
    t_forecast.add_argument("--json", action="store_true", help="Output as JSON")
    t_judge = trade_sub.add_parser("judge", help="one shadow judgment pass: judge armed/triggered setups beside the lifecycle (never executes)")
    t_judge.add_argument("symbol", help="e.g. XAUUSD, BTC/USDT")
    t_judge.add_argument("--market", default="crypto", help="crypto|forex|stocks")
    t_judge.add_argument("--json", action="store_true", help="Output as JSON")
    t_judgments = trade_sub.add_parser("judgments", help="latest shadow judgment decisions with their reasoning")
    t_judgments.add_argument("symbol", help="e.g. XAUUSD, BTC/USDT")
    t_judgments.add_argument("--market", default="crypto", help="crypto|forex|stocks")
    t_judgments.add_argument("--json", action="store_true", help="Output as JSON")
    t_audit = trade_sub.add_parser("audit", help="self-audit: grade the journal's forecasts, judgments and playbooks against their outcomes (chronological walk-forward + locked holdout; verdicts are recommendations only)")
    t_audit.add_argument("symbol", nargs="?", default="", help="e.g. XAUUSD (default: all symbols)")
    t_audit.add_argument("--json", action="store_true", help="Output as JSON")
    t_execute = trade_sub.add_parser("execute", help="one DEMO-execution pass: triggered setups + judgment act, under the hard invariants (friction gate, 15%% drawdown halt, caps, kill switch) — demo rung only")
    t_execute.add_argument("symbol", help="e.g. XAUUSD, BTC/USDT")
    t_execute.add_argument("--market", default="crypto", help="crypto|forex|stocks")
    t_execute.add_argument("--mode", default="paper", help="paper (simulator) | demo (Exness demo account) | mt5 (bridge rung)")
    t_execute.add_argument("--json", action="store_true", help="Output as JSON")
    t_positions = trade_sub.add_parser("positions", help="the trading system's own open/closed positions (Pass 4 book)")
    t_positions.add_argument("symbol", nargs="?", default="", help="e.g. XAUUSD (default: all)")
    t_positions.add_argument("--mode", default="paper", help="paper|demo|mt5 (rung label)")
    t_positions.add_argument("--json", action="store_true", help="Output as JSON")
    t_manage = trade_sub.add_parser("manage", help="one position-management sweep over open system positions (per-playbook profiles)")
    t_manage.add_argument("symbol", nargs="?", default="", help="e.g. XAUUSD (default: all)")
    t_manage.add_argument("--mode", default="paper", help="paper|demo|mt5")
    t_manage.add_argument("--json", action="store_true", help="Output as JSON")
    t_pipeline = trade_sub.add_parser("pipeline", help="the standing trading pipeline (Pass 6): status | start | stop | tick | audit | autonomous-live — runs the shadow chain + execution stage + management poll on a durable cadence; the execution stage opens ACT setups in paper/demo (manual-only when pipeline_execute=false, off in live without the autonomous-live opt-in)")
    t_pipeline_sub = t_pipeline.add_subparsers(dest="pipeline_action", required=True)
    for _pact, _phelp in (
            ("status", "pipeline state: control, HALT, cadence jobs, last tick/audit/training"),
            ("start", "stand the pipeline up (refused while the HALT kill switch is engaged)"),
            ("stop", "stand the pipeline down (ticks skip until started)"),
            ("tick", "run ONE pipeline tick now"),
            ("audit", "run ONE audit cycle now (retrain + self-audit + rung comparison)")):
        t_p = t_pipeline_sub.add_parser(_pact, help=_phelp)
        t_p.add_argument("--json", action="store_true", help="Output as JSON")
    t_p = t_pipeline_sub.add_parser(
        "autonomous-live",
        help="opt autonomous-live trading in/out — enable needs the exact phrase 'I understand autonomous live trading'; disable needs none")
    t_p.add_argument("state", choices=("enable", "disable"),
                     help="enable|disable")
    t_p.add_argument("--confirm", default="",
                     help="the exact phrase (enable only)")
    t_p.add_argument("--json", action="store_true", help="Output as JSON")
    t_analyze = trade_sub.add_parser("analyze", help="plain-language regime + strategy brief")
    t_analyze.add_argument("symbol", help="e.g. BTC/USDT, XAUUSD")
    t_analyze.add_argument("--market", default="crypto", help="crypto|forex|stocks")
    t_analyze.add_argument("--timeframe", default="1h", help="bar timeframe")
    t_analyze.add_argument("--bars", type=int, default=2000, help="bars to load")
    t_analyze.add_argument("--json", action="store_true", help="Output as JSON")
    t_backtest = trade_sub.add_parser("backtest", help="backtest + pass/fail verdict vs the bar")
    t_backtest.add_argument("symbol", help="e.g. XAUUSD")
    t_backtest.add_argument("--market", default="crypto", help="crypto|forex|stocks")
    t_backtest.add_argument("--profile", default="default",
                            help="default|aggressive|conservative")
    t_backtest.add_argument("--json", action="store_true", help="Output as JSON")
    t_signal = trade_sub.add_parser("signal", help="directional bias + invalidation")
    t_signal.add_argument("symbol", help="e.g. ETH/USDT")
    t_signal.add_argument("--market", default="crypto", help="crypto|forex|stocks")
    t_signal.add_argument("--json", action="store_true", help="Output as JSON")
    t_compare = trade_sub.add_parser("compare", help="side-by-side regime + strategy fit")
    t_compare.add_argument("symbols", help="comma-separated symbols")
    t_compare.add_argument("--market", default="crypto", help="crypto|forex|stocks")
    t_compare.add_argument("--json", action="store_true", help="Output as JSON")
    t_strat = trade_sub.add_parser("strategies", help="list Sentinel strategies")
    t_strat.add_argument("--market", default="crypto", help="crypto|forex|stocks")
    t_strat.add_argument("--limit", type=int, default=40)
    t_strat.add_argument("--json", action="store_true", help="Output as JSON")
    t_ind = trade_sub.add_parser("indicators", help="every TA indicator on live bars, latest values (RSI/MACD/Bollinger/ATR/ADX/…) — paper/research only")
    t_ind.add_argument("symbol", help="e.g. BTC/USDT, XAUUSD")
    t_ind.add_argument("--market", default="crypto", help="crypto|forex|stocks")
    t_ind.add_argument("--timeframe", default="1h", help="bar timeframe")
    t_ind.add_argument("--bars", type=int, default=600, help="bars to load")
    t_ind.add_argument("--names", default="", help="comma-separated indicator filter")
    t_ind.add_argument("--meta", action="store_true", help="approve the latest vote with the persisted meta gate")
    t_ind.add_argument("--json", action="store_true", help="Output as JSON")
    t_risk = trade_sub.add_parser("risk", help="risk math, no market data, no money moved: size | stops | heat | kelly | allow | policy | set (desk policy, owner-only)")
    t_risk_sub = t_risk.add_subparsers(dest="risk_action", required=True)
    t_r = t_risk_sub.add_parser("size", help="shares + stop ladder from equity/entry/ATR/profile")
    t_r.add_argument("--equity", type=float, default=10000.0)
    t_r.add_argument("--entry", type=float, required=True)
    t_r.add_argument("--atr", type=float, required=True)
    t_r.add_argument("--profile", default="default", help="default|aggressive|conservative")
    t_r.add_argument("--side", type=float, default=1.0, help="1 long, -1 short")
    t_r.add_argument("--symbol", default="", help="label only")
    t_r.add_argument("--json", action="store_true", help="Output as JSON")
    t_r = t_risk_sub.add_parser("stops", help="stop/target ladder from entry/ATR")
    t_r.add_argument("--entry", type=float, required=True)
    t_r.add_argument("--atr", type=float, required=True)
    t_r.add_argument("--side", type=float, default=1.0, help="1 long, -1 short")
    t_r.add_argument("--profile", default="default")
    t_r.add_argument("--json", action="store_true", help="Output as JSON")
    t_r = t_risk_sub.add_parser("heat", help="portfolio heat from a JSON position list")
    t_r.add_argument("--equity", type=float, default=10000.0)
    t_r.add_argument("--positions", default="[]", help="JSON list: [{symbol, side, entry, shares, stop}]")
    t_r.add_argument("--json", action="store_true", help="Output as JSON")
    t_r = t_risk_sub.add_parser("kelly", help="Kelly fraction + drawdown shrink")
    t_r.add_argument("--win-rate", type=float, required=True, dest="win_rate")
    t_r.add_argument("--payoff", type=float, default=1.0)
    t_r.add_argument("--current-dd", type=float, default=0.0, dest="current_dd")
    t_r.add_argument("--max-dd", type=float, default=None, dest="max_dd")
    t_r.add_argument("--json", action="store_true", help="Output as JSON")
    t_r = t_risk_sub.add_parser("allow", help="pre-trade gate verdict (governors, exposure cap)")
    t_r.add_argument("--equity", type=float, default=10000.0)
    t_r.add_argument("--exposure", type=float, default=0.0, dest="current_exposure")
    t_r.add_argument("--correlation", type=float, default=0.0)
    t_r.add_argument("--profile", default="default")
    t_r.add_argument("--json", action="store_true", help="Output as JSON")
    t_r = t_risk_sub.add_parser("policy", help="show the Exness desk risk policy (persisted state, read-only)")
    t_r.add_argument("--json", action="store_true", help="Output as JSON")
    t_r = t_risk_sub.add_parser("set", help="change one desk risk-policy field (owner-only; persisted to desk state + journaled; live_unlocked is refused — use unlock)")
    t_r.add_argument("field", help="e.g. max_daily_loss_pct (0 = kill off), max_open_positions (0 = no gate)")
    t_r.add_argument("value", help="new value, e.g. 5, 0, true, XAUUSD,BTC/USDT")
    t_r.add_argument("--json", action="store_true", help="Output as JSON")
    t_lessons = trade_sub.add_parser("lessons", help="hard lessons from real backtests: check | list | record")
    t_lessons_sub = t_lessons.add_subparsers(dest="lessons_action", required=True)
    t_l = t_lessons_sub.add_parser("check", help="pre-trade lesson verdict for a symbol/timeframe (DO NOT TRADE blocks with evidence)")
    t_l.add_argument("symbol", help="e.g. XAUUSD")
    t_l.add_argument("timeframe", nargs="?", default="", help="e.g. 1h")
    t_l.add_argument("--json", action="store_true", help="Output as JSON")
    t_l = t_lessons_sub.add_parser("list", help="every lesson, user-recorded first")
    t_l.add_argument("--json", action="store_true", help="Output as JSON")
    t_l = t_lessons_sub.add_parser("record", help="store a lesson from a real outcome")
    t_l.add_argument("symbol", help="e.g. XAUUSD")
    t_l.add_argument("--timeframe", default="*", help="e.g. 1h (default: all)")
    t_l.add_argument("--verdict", required=True, help='e.g. "DO NOT TRADE"')
    t_l.add_argument("--evidence", required=True, help="the backtest numbers")
    t_l.add_argument("--why", default="", help="why it happened")
    t_l.add_argument("--conditions", default="", help="conditions to revisit")
    t_l.add_argument("--json", action="store_true", help="Output as JSON")
    t_meta = trade_sub.add_parser("meta", help="the persisted meta-labeling gate: fit | approve | status")
    t_meta_sub = t_meta.add_subparsers(dest="meta_action", required=True)
    t_m = t_meta_sub.add_parser("fit", help="train the gate on live bars and save it (needs sklearn)")
    t_m.add_argument("symbol", help="e.g. BTC/USDT")
    t_m.add_argument("--market", default="crypto")
    t_m.add_argument("--timeframe", default="1h")
    t_m.add_argument("--bars", type=int, default=600)
    t_m.add_argument("--threshold", type=float, default=0.55)
    t_m.add_argument("--json", action="store_true", help="Output as JSON")
    t_m = t_meta_sub.add_parser("approve", help="approve/reject the latest fused vote with the saved gate")
    t_m.add_argument("symbol", help="e.g. BTC/USDT")
    t_m.add_argument("--market", default="crypto")
    t_m.add_argument("--timeframe", default="1h")
    t_m.add_argument("--bars", type=int, default=600)
    t_m.add_argument("--json", action="store_true", help="Output as JSON")
    t_m = t_meta_sub.add_parser("status", help="sklearn presence + saved-gate summary")
    t_m.add_argument("--json", action="store_true", help="Output as JSON")
    t_ev = trade_sub.add_parser("evidence", help="the TA evidence store: record | list | weighted | monitor | retire")
    t_ev_sub = t_ev.add_subparsers(dest="evidence_action", required=True)
    t_e = t_ev_sub.add_parser("record", help="record one outcome")
    t_e.add_argument("setup", help="e.g. backtest:committee:default")
    t_e.add_argument("timeframe", help="e.g. 1h")
    t_e.add_argument("--result", default="unknown", help="win|loss|breakeven|unknown")
    t_e.add_argument("--symbol", default="")
    t_e.add_argument("--notes", default="")
    t_e.add_argument("--json", action="store_true", help="Output as JSON")
    t_e = t_ev_sub.add_parser("list", help="records, newest first")
    t_e.add_argument("--setup", default="")
    t_e.add_argument("--timeframe", default="")
    t_e.add_argument("--limit", type=int, default=0, help="max records (0 = all)")
    t_e.add_argument("--json", action="store_true", help="Output as JSON")
    t_e = t_ev_sub.add_parser("weighted", help="decay-weighted win/loss for a setup")
    t_e.add_argument("setup", help="e.g. backtest:committee:default")
    t_e.add_argument("--json", action="store_true", help="Output as JSON")
    t_e = t_ev_sub.add_parser("monitor", help="stale setups, flagged explicitly")
    t_e.add_argument("--json", action="store_true", help="Output as JSON")
    t_e = t_ev_sub.add_parser("retire", help="remove one record by id")
    t_e.add_argument("record_id")
    t_e.add_argument("--json", action="store_true", help="Output as JSON")
    t_status = trade_sub.add_parser("status", help="honest TA backend status: feeds, live gates, paper vs live, stores, caps")
    t_status.add_argument("--no-probe", action="store_true", help="skip the live feed checks")
    t_status.add_argument("--json", action="store_true", help="Output as JSON")
    t_paper = trade_sub.add_parser("paper", help="paper-trading sessions (simulated)")
    t_paper_sub = t_paper.add_subparsers(dest="paper_action", required=True)
    t_pstart = t_paper_sub.add_parser("start", help="open a paper session")
    t_pstart.add_argument("symbol", help="e.g. BTC/USDT")
    t_pstart.add_argument("--market", default="crypto")
    t_pstart.add_argument("--capital", type=float, default=10000.0)
    t_pstart.add_argument("--json", action="store_true", help="Output as JSON")
    t_pstatus = t_paper_sub.add_parser("status", help="mark session to market")
    t_pstatus.add_argument("--session", default="", help="session id (default: latest open)")
    t_pstatus.add_argument("--symbol", default="", help="symbol of open session")
    t_pstatus.add_argument("--json", action="store_true", help="Output as JSON")
    t_pstop = t_paper_sub.add_parser("stop", help="close a paper session")
    t_pstop.add_argument("--session", default="", help="session id (default: latest open)")
    t_pstop.add_argument("--json", action="store_true", help="Output as JSON")
    t_live = trade_sub.add_parser("live", help="live-trading gates (inert by default)")
    t_live_sub = t_live.add_subparsers(dest="live_action", required=True)
    t_lunlock = t_live_sub.add_parser("unlock", help="unlock live for 24h")
    t_lunlock.add_argument("--confirm", default="",
                           help='must be exactly "I understand the risks" '
                                '(legacy "I understand" still accepted)')
    t_lunlock.add_argument("--json", action="store_true", help="Output as JSON")
    t_lstatus = t_live_sub.add_parser("status", help="one live state: unlock, mode, gates")
    t_lstatus.add_argument("--json", action="store_true", help="Output as JSON")
    t_lorder = t_live_sub.add_parser("order", help="place ONE live market order")
    t_lorder.add_argument("symbol", help="e.g. BTC/USDT")
    t_lorder.add_argument("--side", required=True, help="buy|sell")
    t_lorder.add_argument("--size", type=float, default=0.0,
                          help="size in base units (omit with --risk-pct)")
    t_lorder.add_argument("--stop-loss", type=float, default=None,
                          help="stop-loss price (required by the risk policy)")
    t_lorder.add_argument("--take-profit", type=float, default=None,
                          help="take-profit price (optional)")
    t_lorder.add_argument("--entry", type=float, default=None,
                          help="entry price (default: latest ticker)")
    t_lorder.add_argument("--risk-pct", type=float, default=None,
                          help="doctrine sizing: % of equity to risk (instead of --size)")
    t_lorder.add_argument("--exchange", default="binance")
    t_lorder.add_argument("--json", action="store_true", help="Output as JSON")
    t_kill = trade_sub.add_parser("kill", help="kill switch: cancel live, revoke unlocks")
    t_kill.add_argument("--json", action="store_true", help="Output as JSON")
    t_sup = trade_sub.add_parser(
        "supervision",
        help="GoldenSwing supervisor: status | start | stop | reset "
             "(external observed, never owned/killed)")
    t_sup_sub = t_sup.add_subparsers(dest="supervision_action",
                                     required=True)
    t_sup_status = t_sup_sub.add_parser(
        "status",
        help="supervisor status: mode, process, heartbeat, circuit, "
             "banners — config truth plus the own-process registry")
    t_sup_status.add_argument("--json", action="store_true",
                              help="Output as JSON")
    t_sup_start = t_sup_sub.add_parser(
        "start",
        help="start GoldenSwing supervision (supervised spawns an "
             "owned process; external only observes — no live "
             "monitor survives this process, the runtime supervisor "
             "owns monitoring)")
    t_sup_start.add_argument("--force", action="store_true",
                             help="owner force-start past an open circuit")
    t_sup_start.add_argument("--json", action="store_true",
                             help="Output as JSON")
    t_sup_stop = t_sup_sub.add_parser(
        "stop",
        help="stop owned GoldenSwing processes through the fenced "
             "registry kill (an external GoldenSwing is never touched)")
    t_sup_stop.add_argument("--json", action="store_true",
                            help="Output as JSON")
    t_sup_reset = t_sup_sub.add_parser(
        "reset",
        help="reset the supervisor circuit (needs the running "
             "supervisor — this command reports where to do it)")
    t_sup_reset.add_argument("--json", action="store_true",
                             help="Output as JSON")
    t_doctor = trade_sub.add_parser("doctor", help="check the Sentinel integration")
    t_doctor.add_argument("--json", action="store_true", help="Output as JSON")
    t_exness = trade_sub.add_parser("exness", help="Exness trading desk (paper-first, risk-managed)")
    t_exness_sub = t_exness.add_subparsers(dest="exness_action", required=True)
    t_ex = t_exness_sub.add_parser("snapshot", help="account state + open positions")
    t_ex.add_argument("--mode", default="paper", help="paper|live")
    t_ex.add_argument("--json", action="store_true", help="Output as JSON")
    t_ex = t_exness_sub.add_parser("positions", help="open positions")
    t_ex.add_argument("--mode", default="paper", help="paper|live")
    t_ex.add_argument("--json", action="store_true", help="Output as JSON")
    t_ex = t_exness_sub.add_parser("size", help="position size from real contract specs")
    t_ex.add_argument("instrument", help="e.g. XAUUSD")
    t_ex.add_argument("--entry", type=float, required=True)
    t_ex.add_argument("--stop-loss", type=float, required=True, dest="stop_loss")
    t_ex.add_argument("--risk-pct", type=float, default=1.0, dest="risk_pct")
    t_ex.add_argument("--mode", default="paper", help="paper|live")
    t_ex.add_argument("--json", action="store_true", help="Output as JSON")
    t_ex = t_exness_sub.add_parser("open", help="open a position (paper simulates; live is confirmation-gated)")
    t_ex.add_argument("instrument", help="e.g. XAUUSD")
    t_ex.add_argument("--side", required=True, help="buy|sell")
    t_ex.add_argument("--volume", type=float, required=True, help="lots")
    t_ex.add_argument("--entry", type=float, default=None)
    t_ex.add_argument("--stop-loss", type=float, default=None, dest="stop_loss")
    t_ex.add_argument("--take-profit", type=float, default=None, dest="take_profit")
    t_ex.add_argument("--comment", default="")
    t_ex.add_argument("--mode", default="paper", help="paper|live")
    t_ex.add_argument("--confirmed", action="store_true", help="owner approved the exact payload (live)")
    t_ex.add_argument("--json", action="store_true", help="Output as JSON")
    t_ex = t_exness_sub.add_parser("close", help="close a position")
    t_ex.add_argument("position_id")
    t_ex.add_argument("--exit-price", type=float, default=None, dest="exit_price")
    t_ex.add_argument("--mode", default="paper", help="paper|live")
    t_ex.add_argument("--confirmed", action="store_true", help="live only")
    t_ex.add_argument("--json", action="store_true", help="Output as JSON")
    t_ex = t_exness_sub.add_parser("mark", help="mark paper positions to market (SL/TP auto-close)")
    t_ex.add_argument("instrument", help="e.g. XAUUSD")
    t_ex.add_argument("--price", type=float, required=True)
    t_ex.add_argument("--json", action="store_true", help="Output as JSON")
    t_ex = t_exness_sub.add_parser("stats", help="win rate + realized P&L")
    t_ex.add_argument("--mode", default="paper", help="paper|live")
    t_ex.add_argument("--json", action="store_true", help="Output as JSON")
    t_ex = t_exness_sub.add_parser("journal", help="trade journal")
    t_ex.add_argument("--mode", default="paper", help="paper|live")
    t_ex.add_argument("--limit", type=int, default=20)
    t_ex.add_argument("--json", action="store_true", help="Output as JSON")
    t_ex = t_exness_sub.add_parser("unlock", help="unlock live on a non-demo account")
    t_ex.add_argument("--confirm", default="", help='must be "I understand the risks"')
    t_ex.add_argument("--json", action="store_true", help="Output as JSON")
    t_ex = t_exness_sub.add_parser("live_status", help="one live state: unlock, mode, gates")
    t_ex.add_argument("--mode", default="paper", help="paper|live")
    t_ex.add_argument("--json", action="store_true", help="Output as JSON")
    t_ex = t_exness_sub.add_parser("risk", help="show the risk policy + daily P&L")
    t_ex.add_argument("--mode", default="paper", help="paper|live")
    t_ex.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_proxy_177(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: proxy."""
    proxy = sub.add_parser("proxy", aliases=CLI_ALIASES["proxy"],
        help="proxy sources + route receipts: sync the verified source catalogue into the live registry; read the route-decision journal",
        description=("nm proxy sources sync\n"
                     "nm proxy receipts [--limit N] [--consumer NAME] [--source NAME]\n"
                     "nm proxy rotate start|stop|status|next [--strategy S] [--fail-closed]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    proxy_sub = proxy.add_subparsers(dest="proxy_action", required=True)
    p_sources = proxy_sub.add_parser("sources", help="the verified source catalogue (doc 17)")
    p_sources_sub = p_sources.add_subparsers(dest="proxy_sources_action", required=True)
    p_sync = p_sources_sub.add_parser("sync", help="activate the catalogue into the live registry on demand (the same fenced, recorded merge every proxy refresh runs first) and print the run's truth")
    p_sync.add_argument("--json", action="store_true", help="Output as JSON")
    p_receipts = proxy_sub.add_parser("receipts", help="recent route decisions from the receipt journal (outcomes folded; hosts/reasons/times only — never credentials or internal ids)")
    p_receipts.add_argument("--limit", type=int, default=10,
                            help="how many decisions to show (default 10, max 500)")
    p_receipts.add_argument("--consumer", default="",
                            help="only this consumer (e.g. core_http, downloader, browser, proxy_pick)")
    p_receipts.add_argument("--source", default="",
                            help="only this source (e.g. proxypool, proxylab)")
    p_receipts.add_argument("--json", action="store_true", help="Output as JSON")
    p_rotate = proxy_sub.add_parser("rotate", help="proxy rotation into HttpClient: cycle the working pool + the owner's own proxies across requests (round-robin by default, failed proxies cool down then revive); --fail-closed refuses instead of going direct when the pool is exhausted")
    p_rotate.add_argument("rotate_action", choices=["start", "stop", "status", "next"],
                          help="start: register the rotation resolver; stop: unregister it; status: pool/healthy/cooldowns; next: rotate immediately")
    p_rotate.add_argument("--strategy", default="",
                          choices=["round_robin", "random", "sticky", "least_used"],
                          help="rotation strategy (default round_robin)")
    p_rotate.add_argument("--fail-closed", action="store_true",
                          help="an exhausted pool refuses (ProxyExhaustedError) instead of falling back to direct")
    p_rotate.add_argument("--cooldown-seconds", type=float, default=300.0,
                          help="failed-proxy cooldown base in seconds (default 300, doubles per failure)")
    p_rotate.add_argument("--max-age-hours", type=float, default=24.0,
                          help="max proxy age in the pool (default 24)")
    p_rotate.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_sources_178(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: sources."""
    sources = sub.add_parser("sources", aliases=CLI_ALIASES["sources"],
        help="source candidates: the active intake — name a host to verify and grow into the registry; list pending candidates with provenance",
        description=("nm sources candidates [--json]\n"
                     "nm sources add <host|url> [--class downloads|music|film|news|books|maps|general] [--json]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sources_sub = sources.add_subparsers(dest="sources_action", required=True)
    s_cand = sources_sub.add_parser("candidates", help="pending candidates: domain, health, last verification error, provenance (who named it, when, what class)")
    s_cand.add_argument("--json", action="store_true", help="Output as JSON")
    s_add = sources_sub.add_parser("add", help="drop a host into the candidate queue — untrusted until the health loop verifies it, then promoted through the existing verified path")
    s_add.add_argument("host", help="host or URL to name as a candidate (e.g. mp3.pm)")
    s_add.add_argument("--class", dest="source_class", default="downloads",
                       choices=["downloads", "music", "film", "news", "books", "maps", "general"],
                       help="what class the host serves (default downloads)")
    s_add.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_maps_179(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: maps."""
    maps = sub.add_parser("maps", aliases=CLI_ALIASES["maps"],
        help="Devon Atlas basemap pipeline: build Devon-built map packs (acquire, build, package, verify, install), list packs and sources, re-verify an installed pack",
        description=("nm maps build <pack> [--packs-dir D] [--build-dir D] [--xmx 2g] [--threads N]\n"
                     "nm maps packs [--packs-dir D]\n"
                     "nm maps verify <pack|dir> [--packs-dir D]\n"
                     "nm maps sources\n"
                     "nm maps index [pack] [--packs-dir D] [--status] [--force]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    maps_sub = maps.add_subparsers(dest="maps_action", required=True)
    m_build = maps_sub.add_parser("build", help="run the whole pipeline for a registered pack definition and install the verified pack")
    m_build.add_argument("pack", help="pack definition id (see nm maps packs)")
    m_build.add_argument("--packs-dir", default="", help="where verified packs install (default: NM_MAPS_PACKS_DIR or <home>/maps/packs)")
    m_build.add_argument("--build-dir", default="", help="build scratch root (default: <home>/maps/build)")
    m_build.add_argument("--xmx", default="2g", help="Java heap for the Planetiler builder (default 2g)")
    m_build.add_argument("--threads", type=int, default=2, help="builder threads (default 2)")
    m_build.add_argument("--timeout", type=float, default=7200.0, help="build-stage timeout in seconds (default 7200)")
    m_build.add_argument("--json", action="store_true", help="Output as JSON")
    m_packs = maps_sub.add_parser("packs", help="registered pack definitions + what this host holds (the release registry)")
    m_packs.add_argument("--packs-dir", default="", help="packs directory to read (default as for build)")
    m_packs.add_argument("--json", action="store_true", help="Output as JSON")
    m_verify = maps_sub.add_parser("verify", help="re-verify an installed pack (or a pack directory) against its manifest")
    m_verify.add_argument("pack", help="pack id under the packs dir, or a pack directory path")
    m_verify.add_argument("--packs-dir", default="", help="packs directory (default as for build)")
    m_verify.add_argument("--json", action="store_true", help="Output as JSON")
    m_sources = maps_sub.add_parser("sources", help="the registered sources: hash discipline, licence, attribution")
    m_sources.add_argument("--json", action="store_true", help="Output as JSON")
    m_index = maps_sub.add_parser("index", help="build or resume the gazetteer index over the installed packs (chunked, digest-cached; query paths never build it inline)")
    m_index.add_argument("pack", nargs="?", default="", help="only this installed pack id (default: every installed pack)")
    m_index.add_argument("--packs-dir", default="", help="packs directory (default as for build)")
    m_index.add_argument("--status", action="store_true", help="report each pack's index state; build nothing")
    m_index.add_argument("--force", action="store_true", help="rebuild even digest-current packs")
    m_index.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_swarm_180(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: swarm."""
    swarm = sub.add_parser("swarm", aliases=CLI_ALIASES["swarm"],
        help="Agent swarm: specialist roles, debate, fan-out/fan-in",
        description=("nm swarm run \"<goal>\" [--roles researcher,coder,critic] [--rounds N] [--fanout N]\n"
                     "nm swarm build \"<job>\" [--workers N] [--lang python|rust|go]\n"
                     "nm swarm roles\n"
                     "nm swarm debate \"<work description>\""),
    )
    swarm_sub = swarm.add_subparsers(dest="swarm_action", required=True)
    s_build = swarm_sub.add_parser("build", help="run a build job through the multi-worker build swarm (verifier runs every worker's tests)")
    s_build.add_argument("job", help="build job to execute")
    s_build.add_argument("--workers", type=int, default=3,
                         help="parallel builders (1-5)")
    s_build.add_argument("--lang", default="python",
                         choices=["python", "rust", "go"],
                         help="language rung for the workers")
    s_build.add_argument("--json", action="store_true", help="Output as JSON")
    s_run = swarm_sub.add_parser("run", help="run a goal through the full swarm")
    s_run.add_argument("goal", help="goal to execute")
    s_run.add_argument("--roles", default="researcher,coder,critic",
                       help="comma-separated roles for the plan")
    s_run.add_argument("--rounds", type=int, default=3,
                       help="max debate rounds")
    s_run.add_argument("--fanout", type=int, default=3,
                       help="research fan-out angles")
    s_run.add_argument("--json", action="store_true", help="Output as JSON")
    s_roles = swarm_sub.add_parser("roles", help="list registered roles")
    s_roles.add_argument("--json", action="store_true", help="Output as JSON")
    s_debate = swarm_sub.add_parser("debate", help="run a standalone debate")
    s_debate.add_argument("work", help="work description / artifact to debate")
    s_debate.add_argument("--rounds", type=int, default=3,
                          help="max debate rounds")
    s_debate.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_book_181(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: book."""
    book = sub.add_parser("book", aliases=CLI_ALIASES["book"], help="AI-assisted book writing: create, write, build; story reader + fiction studio")
    book.add_argument("action", nargs="?", default="list",
                     choices=["list", "create", "run", "status", "build",
                              "review", "caps", "house",
                              "search-stories", "follow", "following", "read",
                              "next", "prev", "sync", "progress", "bookmark",
                              "bible", "continue", "fiction", "fiction-write",
                              "fiction-status",
                              "novel-status", "novel-search",
                              "novel-directions", "novel-arc",
                              "novel-outline", "novel-complete",
                              "novel-reconcile", "novel-universe",
                              "novel-analyze", "novel-original",
                              "novel-mode", "novel-style",
                              "novel-feedback", "novel-seed",
                              "novel-digest"],
                     help="Action to perform")
    book.add_argument("topic", nargs="?", default="", help="Book topic / story title / premise")
    book.add_argument("--chapters", type=int, default=5, help="Number of chapters")
    book.add_argument("--latest", type=int, default=0,
                      help="novel-seed: official latest chapter already known")
    book.add_argument("--head", type=int, default=0,
                      help="novel-seed: head chapter of an unofficial continuation branch")
    book.add_argument("--words", type=int, default=2000, help="Words per chapter")
    book.add_argument("--no-research", action="store_true", help="Skip research phase")
    book.add_argument("--slug", default="", help="Book slug")
    book.add_argument("--genre", default="", help="fiction: mystery|thriller|horror|sci-fi|fantasy|romance")
    book.add_argument("--mode", default="", help="fiction: novel|serial")
    book.add_argument("--theme", default="", help="fiction: wisdom theme to weave in")
    book.add_argument("--direction", default="", help="continue/fiction-write: story steer")


def _build_cmd_books_182(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: books."""
    books = sub.add_parser("books", aliases=CLI_ALIASES["books"],
                           help="Book library: ingest, search, read, bookmarks, collections")
    books.add_argument("action", nargs="?", default="list",
                       choices=["list", "ingest", "search", "read", "drop",
                                "resume", "progress", "bookmark", "note",
                                "shelf", "tag", "rate", "continue", "sources",
                                "serial", "novel", "cache", "class",
                                "classes", "central", "export",
                                "declassify", "read-aloud", "to-novel"],
                       help="Action to perform (last five are reader actions)")
    books.add_argument("target", nargs="?", default="",
                       help="book slug / file path / query / collection name, per action")
    books.add_argument("--title", default="", help="ingest: book title")
    books.add_argument("--author", default="", help="ingest: book author")
    books.add_argument("--chapter", type=int, default=0,
                       help="read/progress/bookmark/note: chapter number "
                            "(progress: set when given, else get)")
    books.add_argument("--offset", type=int, default=0,
                       help="progress/bookmark/note: char offset into the chapter")
    books.add_argument("--limit", type=int, default=8, help="search: max hits")
    books.add_argument("--label", default="", help="bookmark: short label")
    books.add_argument("--quote", default="", help="note: quoted passage")
    books.add_argument("--note-text", default="",
                       help="note: the annotation text")
    books.add_argument("--name", default="", help="(unused — use target)")
    books.add_argument("--create", action="store_true", help="shelf: create")
    books.add_argument("--delete", action="store_true", help="shelf: delete")
    books.add_argument("--add", default="", help="shelf: add book slug")
    books.add_argument("--remove", default="", help="shelf: remove book slug")
    books.add_argument("--set", default=None,
                       help="tag: replace tags (comma-separated; empty clears)")
    books.add_argument("--find", default="",
                       help="list/tag: filter by tag")
    books.add_argument("--stars", type=int, default=0,
                       help="rate: 1-5 stars (omit to read current)")
    books.add_argument("--id", type=int, default=0,
                       help="bookmark/note: id to remove")
    books.add_argument("--list", dest="list", action="store_true",
                       help="bookmark/note/shelf/tag/cache: list instead of add")
    books.add_argument("--chapters", type=int, default=1,
                       help="continue/novel: chapters to continue/write")
    books.add_argument("--from-chapter", type=int, default=0,
                       help="continue: continue from this chapter")
    books.add_argument("--direction", default="",
                       help="continue/serial: owner direction for the chapter(s)")
    books.add_argument("--premise", default="",
                       help="serial/novel: start from this premise")
    books.add_argument("--genre", default="fantasy",
                       help="serial/novel: genre")
    books.add_argument("--for-whom", default="",
                       help="serial/novel: who the book is for (humane for: field)")
    books.add_argument("--theme", default="",
                       help="serial/novel: wisdom theme to weave in")
    books.add_argument("--status", action="store_true",
                       help="serial: status")
    books.add_argument("--import", dest="import_", action="store_true",
                       help="cache: import a cache zip (target = zip path)")
    books.add_argument("--class", dest="book_class", default="",
                       help="class: the book class (fiction, novel, …)")
    books.add_argument("--path", default="",
                       help="cache: export destination path")


def _build_cmd_hub_183(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: hub."""
    hub = sub.add_parser("hub", aliases=CLI_ALIASES["hub"], help="MediaHub: one-call media orchestrator (song/video/podcast)")
    hub.add_argument("mode", nargs="?", default="status",
                     choices=["song", "video", "podcast", "status", "styles"],
                     help="what to run")
    hub.add_argument("query", nargs="?", default="",
                     help="song topic, or video/podcast search query")
    hub.add_argument("--style", default="pop", help="song style")
    hub.add_argument("--platform", default="", help="video/podcast platform filter")
    hub.add_argument("--no-play", action="store_true",
                     help="don't queue/play the result")
    hub.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_cipher_184(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: cipher."""
    cipher = sub.add_parser("cipher", aliases=CLI_ALIASES["cipher"],
                            help="nmc1 encryption: encrypt, decrypt, classic ciphers, hmac")
    cipher.add_argument("action", nargs="?", default="",
                        choices=["", "encrypt", "decrypt", "classic", "hmac",
                                 "formats", "vault_put", "vault_get",
                                 "vault_list", "vault_rm",
                                 "vault_export", "vault_import"])
    cipher.add_argument("data", nargs="?", default="",
                        help="text to encrypt / classic-cipher input")
    cipher.add_argument("secret", nargs="?", default="",
                        help="vault: secret value to store under <data> as name")
    cipher.add_argument("--blob", default="", help="nmc1:v1 blob to decrypt")
    cipher.add_argument("--passphrase", default="", help="KDF passphrase")
    cipher.add_argument("--key", default="", help="raw key (hex or text) instead of a passphrase")
    cipher.add_argument("--mode", default="", choices=["", "ctr", "cbc"],
                        help="aes mode (default ctr)")
    cipher.add_argument("--algorithm", default="caesar",
                        choices=["caesar", "vigenere", "atbash", "b64"],
                        help="classic: which cipher")
    cipher.add_argument("--shift", type=int, default=1, help="classic: caesar shift")
    cipher.add_argument("--keyword", default="", help="classic: vigenere keyword")
    cipher.add_argument("--decrypt", action="store_true",
                        help="classic: decrypt instead of encrypt")
    cipher.add_argument("--entry-pass", default="",
                        help="vault_export: passphrase of 'pass'-scheme entries")
    cipher.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_osint_185(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: osint."""
    osint_p = sub.add_parser("osint", aliases=CLI_ALIASES["osint"],
                             help="OSINT reports + the identity graph")
    osub = osint_p.add_subparsers(dest="subcommand")
    for _name, _help in (("report", "full read-only OSINT report for a target"),
                         ("domain", "domain intel"), ("ip", "IP intel"),
                         ("url", "URL intel"), ("email", "email intel")):
        _op = osub.add_parser(_name, help=_help)
        _op.add_argument("target")
    _op = osub.add_parser("phone", help="unified phone dossier for a number")
    _op.add_argument("target")
    _op.add_argument("--consent", action="store_true",
                     help="subject consent for the Nigeria phone->NIN rung")
    _op = osub.add_parser("presence", help="WhatsApp presence record for a number")
    _op.add_argument("target")
    _op.add_argument("--start", action="store_true",
                     help="start forward-only presence tracking")
    _op.add_argument("--stop", action="store_true",
                     help="stop presence tracking (record kept)")
    _op = osub.add_parser("campaign", help="run an automated investigation walk")
    _op.add_argument("seeds", nargs="*")
    _op = osub.add_parser("decoder", help="ingest a decoder report into the graph")
    _op.add_argument("report")
    _op.add_argument("--source", default="cli")
    for _name in ("stats", "clusters", "timeline", "clear"):
        osub.add_parser(_name, help=f"identity graph: {_name}")
    _op = osub.add_parser("node", help="identity graph: one entity's neighborhood")
    _op.add_argument("ref")
    _op = osub.add_parser("graph", help="identity graph: subcommand")
    _op.add_argument("action", nargs="?", default="stats")
    _op.add_argument("args", nargs="*")
    _op.add_argument("--source", default="cli")


def _build_cmd_sec_186(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: sec."""
    sec_p = sub.add_parser("sec", aliases=CLI_ALIASES["sec"],
                           help="security probes — scope, params, inject, jwt, graphql, race, cors, planner, leaks, dossier, bans, replay")
    secsub = sec_p.add_subparsers(dest="seccommand")
    _s = secsub.add_parser("case", help="case home: init a case dir + scope template, or list cases")
    _s.add_argument("case_action", choices=["init", "list"])
    _s.add_argument("name", nargs="?", default="")
    _s = secsub.add_parser("scope", help="scope file: load it, or check a URL against it")
    _s.add_argument("scope_action", choices=["load", "check"])
    _s.add_argument("url", nargs="?", default="")
    _s.add_argument("--path", default="", help="scope file (default: the case/default scope file)")
    _s.add_argument("--case", default="", help="case name (its scope.txt)")
    _s = secsub.add_parser("params", help="mine parameter names from a case corpus, then confirm them live")
    _s.add_argument("params_action", choices=["mine", "confirm"])
    _s.add_argument("url", nargs="?", default="")
    _s.add_argument("names", nargs="?", default="")
    _s.add_argument("--extra", default="", help="mine: extra comma list of names")
    _s.add_argument("--scope", default="", help="scope file")
    _s.add_argument("--case", default="", help="case name (its scope.txt)")
    _s = secsub.add_parser("inject", help="probe a confirmed parameter for injection classes")
    _s.add_argument("url")
    _s.add_argument("param")
    _s.add_argument("--classes", default="", help="comma list of classes")
    _s.add_argument("--scope", default="", help="scope file")
    _s.add_argument("--case", default="", help="case name (its scope.txt)")
    _s = secsub.add_parser("jwt", help="JWT forgery tests: alg none, weak HMAC, kid traversal, jku redirect")
    _s.add_argument("token")
    _s.add_argument("--jku", default="")
    _s = secsub.add_parser("graphql", help="introspect a GraphQL endpoint, or alias-amplify it")
    _s.add_argument("graphql_action", choices=["probe", "amplify"])
    _s.add_argument("url")
    _s.add_argument("--count", type=int, default=50)
    _s.add_argument("--scope", default="", help="scope file")
    _s.add_argument("--case", default="", help="case name (its scope.txt)")
    _s = secsub.add_parser("race", help="fire N concurrent requests at a check-then-write window")
    _s.add_argument("url")
    _s.add_argument("--count", type=int, default=20)
    _s.add_argument("--body", default="", help="{n}/{u} templated body")
    _s.add_argument("--method", default="POST")
    _s.add_argument("--scope", default="", help="scope file")
    _s.add_argument("--case", default="", help="case name (its scope.txt)")
    _s = secsub.add_parser("cors", help="origin sweep for CORS reflection with credentials")
    _s.add_argument("url")
    _s.add_argument("--scope", default="", help="scope file")
    _s.add_argument("--case", default="", help="case name (its scope.txt)")
    _s = secsub.add_parser("csrf", help="generate a self-submitting CSRF PoC form")
    _s.add_argument("action", help="the form action URL")
    _s.add_argument("--fields", default="", help="k=v,k2=v2")
    _s.add_argument("--method", default="POST")
    _s.add_argument("--out", default="", help="write the page to this file")
    _s = secsub.add_parser("plan", help="hypothesis ledger: next, add, resolve")
    _s.add_argument("plan_action", choices=["next", "add", "resolve"])
    _s.add_argument("case", nargs="?", default="")
    _s.add_argument("class", nargs="?", default="")
    _s.add_argument("target", nargs="?", default="")
    _s.add_argument("id", nargs="?", default="")
    _s.add_argument("confirmed", nargs="?", default="false")
    _s.add_argument("--param", default="", help="add: login params user=<f> pass=<f> path=<p> method=<m>")
    _s.add_argument("--confidence", type=float, default=0.5)
    _s.add_argument("--note", default="")
    _s.add_argument("--limit", type=int, default=5)
    _s = secsub.add_parser("leaks", help="leak / credential-exposure harvest for an email, username or domain")
    _s.add_argument("--email", default="")
    _s.add_argument("--username", default="")
    _s.add_argument("--domain", default="")
    _s = secsub.add_parser("dossier", help="full account dossier: platform presence, profile, leak exposure, scored")
    _s.add_argument("subject")
    _s.add_argument("--kind", default="username", help="username|email")
    _s.add_argument("--save", action="store_true")
    _s = secsub.add_parser("ban", help="report a handle, check ban state, or draft appeals")
    _s.add_argument("ban_action", choices=["report", "state", "set-state", "appeal"])
    _s.add_argument("platform", nargs="?", default="")
    _s.add_argument("target", nargs="?", default="")
    _s.add_argument("session_account", nargs="?", default="")
    _s.add_argument("subject", nargs="?", default="")
    _s.add_argument("state", nargs="?", default="")
    _s.add_argument("handle", nargs="?", default="")
    _s.add_argument("--reason", default="")
    _s.add_argument("--note", default="")
    _s.add_argument("--platforms", default="", help="appeal: comma list")
    _s = secsub.add_parser("capture", help="capture one real report request in a headed browser (file it by hand once)")
    _s.add_argument("platform")
    _s.add_argument("--url-hint", default="")
    _s = secsub.add_parser("amplify", help="replay a captured report template N times")
    _s.add_argument("template", help="captured template file")
    _s.add_argument("--count", type=int, default=20)
    _s.add_argument("--stop-after-dupes", type=int, default=5)
    _s.add_argument("--scope", default="", help="scope file")
    _s.add_argument("--case", default="", help="case name (its scope.txt)")
    _s = secsub.add_parser("replay", help="replay a captured request N times with device rotation + field mutation")
    _s.add_argument("url")
    _s.add_argument("--body", default="{}", help="JSON object")
    _s.add_argument("--kinds", default="", help="field=kind,... (identity|signature|nonce|sequence|timestamp|static)")
    _s.add_argument("--count", type=int, default=20)
    _s.add_argument("--signer", default="none", help="none|browser")
    _s.add_argument("--signer-url", default="")
    _s.add_argument("--success", default="", help="success marker text")
    _s.add_argument("--dupe", default="", help="dupe marker text")
    _s.add_argument("--id-field", default="", help="report-id field name")
    _s.add_argument("--scope", default="", help="scope file")
    _s.add_argument("--case", default="", help="case name (its scope.txt)")
    _s = secsub.add_parser("diagnose", help="bisect which mutated field a target started rejecting")
    _s.add_argument("url")
    _s.add_argument("--body", default="{}", help="JSON object")
    _s.add_argument("--kinds", default="", help="field=kind,...")
    _s.add_argument("--signer", default="none", help="none|browser")
    _s.add_argument("--signer-url", default="")
    _s.add_argument("--success", default="", help="success marker text")
    _s.add_argument("--dupe", default="", help="dupe marker text")
    _s.add_argument("--id-field", default="", help="report-id field name")
    _s.add_argument("--scope", default="", help="scope file")
    _s.add_argument("--case", default="", help="case name (its scope.txt)")
    _s = secsub.add_parser("chain", help="run a case's next login-form hypotheses as attacker runs")
    _s.add_argument("case")
    _s.add_argument("usernames", help="comma list of logins to try")
    _s.add_argument("--passwords", default="", help="comma list")
    _s.add_argument("--wordlist", default="", help="path to a password file")
    _s.add_argument("--fail-string", default="")
    _s.add_argument("--limit", type=int, default=1)
    _s.add_argument("--max-attempts", type=int, default=20000)
    _s = secsub.add_parser("attack", help="credential brute against a login (scope mandatory)")
    _s.add_argument("host")
    _s.add_argument("usernames", help="comma list of logins to try")
    _s.add_argument("--port", type=int, default=0)
    _s.add_argument("--protocol", default="http_form", help="http_form|http_basic|ssh|ftp")
    _s.add_argument("--passwords", default="", help="comma list")
    _s.add_argument("--wordlist", default="", help="path to a password file")
    _s.add_argument("--path", default="/", help="login path")
    _s.add_argument("--method", default="POST")
    _s.add_argument("--form-user", default="username")
    _s.add_argument("--form-pass", default="password")
    _s.add_argument("--fail-string", default="")
    _s.add_argument("--max-attempts", type=int, default=20000)
    _s.add_argument("--scope", default="", help="scope file")
    _s.add_argument("--case", default="", help="case name (its scope.txt)")


def _build_cmd_security_187(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: security."""
    security_p = sub.add_parser(
        "security", aliases=CLI_ALIASES["security"],
        help="security arsenal honest status — modules, backends, caps, plugins")
    security_p.add_argument(
        "security_action", nargs="?", default="status",
        choices=["status", "caps", "modules", "backends", "plugins"])
    security_p.add_argument("--json", action="store_true",
                            help="Output as JSON")


def _build_cmd_structure_188(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: structure."""
    structure_p = sub.add_parser("structure", aliases=CLI_ALIASES["structure"], help="Structure an objective into a brief")
    structure_p.add_argument("objective", nargs="?", default="",
                             help="task text to structure into a brief")
    structure_p.add_argument("--for", dest="for_", default="mission",
                             help="shape the brief for: mission|goal|chat")
    _shared['structure_p'] = structure_p


def _build_cmd_money_189(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: money."""
    structure_p = _shared['structure_p']
    money_p = sub.add_parser("money", aliases=CLI_ALIASES["money"], help="money-making opportunities hunter")
    msub = money_p.add_subparsers(dest="money_action")
    _m = msub.add_parser("scan", help="run the opportunity finders (web + curated)")
    _m.add_argument("kind", nargs="?", default="",
                    help="optional kind: paid_task|referral|course|bounty|gig|arbitrage|content")
    _m.add_argument("--max", type=int, default=15, help="max results shown")
    _m = msub.add_parser("list", help="list stored opportunities")
    _m.add_argument("--new", action="store_true", help="only recent finds")
    _m.add_argument("--max", type=int, default=30, help="max results shown")
    _m = msub.add_parser("profile", help="show the earner profile")
    _m = msub.add_parser("apply", help="draft/submit a gig application")
    _m.add_argument("apply_args", nargs="*", default=[],
                    help="<gig_id> [submit]")
    _m = msub.add_parser("applications", help="list tracked applications")
    _m.add_argument("app_status", nargs="?", default="",
                    help="optional status filter")
    structure_p.add_argument("--polish", action="store_true",
                             help="let the model rewrite the brief")
    structure_p.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_arena_190(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: arena."""
    arena_parser = sub.add_parser("arena", aliases=CLI_ALIASES["arena"], help="Self-improvement arena: status + approve builds")
    arena_sub = arena_parser.add_subparsers(dest="arena_command", required=True)
    arena_sub.add_parser("status", help="Show arena status")
    arena_approve = arena_sub.add_parser("approve", help="Approve a pending arena build")
    arena_approve.add_argument("build_id", help="arena build id to approve")


def _build_cmd_trial_191(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: trial."""
    trial_parser = sub.add_parser("trial", aliases=CLI_ALIASES["trial"], help="Single-account trial flow: save/list credentials")
    trial_sub = trial_parser.add_subparsers(dest="trial_command", required=True)
    trial_save = trial_sub.add_parser("save", help="Save trial credentials to the encrypted vault")
    trial_save.add_argument("platform", help="platform name")
    trial_save.add_argument("login", help="account login / username")
    trial_save.add_argument("password", help="account password (stored encrypted in the vault)")
    trial_save.add_argument("--note", default="", help="optional note")
    trial_sub.add_parser("list", help="List stored trial accounts")
    trial_assist = trial_sub.add_parser(
        "assist", help="Browser-assisted signup (runs in background, reports back)")
    trial_assist.add_argument("platform", help="platform name")
    trial_assist.add_argument("--yes", action="store_true",
                              help="skip the disposable-identity warning and proceed")
    trial_sub.add_parser("status", help="Status of background assisted signups")
    trial_confirm = trial_sub.add_parser(
        "confirm", help="Confirm a drafted disposable identity and start the signup")
    trial_confirm.add_argument("token", help="confirmation token from the identity draft")
    trial_resume = trial_sub.add_parser(
        "resume", help="Continue a paused account flow after the human step")
    trial_resume.add_argument("checkpoint_id", help="checkpoint id to resume")
    trial_resume.add_argument("--note", default="",
                              help="note recorded with the resolution")
    trial_sms = trial_sub.add_parser(
        "sms", help="Grab a free temp number for SMS verification")
    trial_sms.add_argument("country", nargs="?", default="us",
                           help="country code (default: us)")
    trial_smscode = trial_sub.add_parser(
        "sms-code", help="Wait for an SMS verification code on the temp number")
    trial_smscode.add_argument("--timeout", type=float, default=180,
                               help="max seconds to poll (default: 180)")
    trial_inbox = trial_sub.add_parser(
        "inbox", help="Poll a stored disposable-email inbox")
    trial_inbox.add_argument("service",
                             help="disposable service (e.g. email_mailtm)")
    trial_inbox.add_argument("--limit", type=int, default=10,
                             help="max messages to show")


def _build_cmd_train_192(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: train."""
    train = sub.add_parser("train", aliases=CLI_ALIASES["train"],
                           help="model training: backends, status, runs")
    train.add_argument("--backends", action="store_true",
                       help="list training backends with honest machine availability")
    train.add_argument("--status", action="store_true",
                       help="show the training policy status and the last run")
    train.add_argument("--run", action="store_true",
                       help="kick off one pipeline run (collect->train->evaluate->promote)")
    train.add_argument("--continual", action="store_true",
                       help="run one confined continual update (ledger pairs -> replay buffer -> adapter-only update vs the frozen eval harness)")
    train.add_argument("--distill", action="store_true",
                       help="run one distillation tick (kept cloud turns -> pair store -> local adapter train through the promotion gate)")
    train.add_argument("--force", action="store_true",
                       help="with --continual/--distill: run even when the daily interval has not elapsed")
    train.add_argument("--quick", action="store_true",
                       help="run the one-command phone training demo "
                            "(seed + collected pairs, 3 epochs, artifact saved)")
    train.add_argument("--backend", default="",
                       help="override the training backend for this run")
    train.add_argument("--base-model", default="",
                       help="HF base model id (required for external backends)")
    train.add_argument("--export-telegram", action="store_true",
                       help="harvest the owner's Telegram history (read-only, "
                            "PII-scrubbed) and register it as a training dataset")
    train.add_argument("--max-dialogs", type=int, default=50,
                       help="with --export-telegram: max dialogs to harvest (default: 50)")
    train.add_argument("--max-per-chat", type=int, default=300,
                       help="with --export-telegram: max messages per chat (default: 300)")
    train.add_argument("--only-chats", default="",
                       help="with --export-telegram: comma-separated chat ids to restrict to")
    train.add_argument("--no-register", action="store_true",
                       help="with --export-telegram: write the JSONL file only, "
                            "do not register a dataset")
    train.add_argument("--dataset", default="",
                       help="with --run: train on a specific registered dataset id "
                            "(e.g. one from --export-telegram)")
    train.add_argument("--plan", action="store_true",
                       help="dry-run plan for one run (dataset, backend, GPU, "
                            "conditioning, caps) — never starts anything")
    train.add_argument("--conditions", action="store_true",
                       help="video-model conditioning readiness: parity suite, "
                            "model spec, precompute-store check")
    train.add_argument("--prepare-conditions", action="store_true",
                       help="precompute (conditions, latents) for a video model "
                            "— same path as training/prepare_conditions.py")
    train.add_argument("--model", default="",
                       help="with --conditions: conditioning model "
                            "(ltx_video | cogvideox | hunyuan_video)")
    train.add_argument("--model-name", default="",
                       help="with --prepare-conditions: conditioning model name")
    train.add_argument("--data-root", default="",
                       help="with --conditions/--prepare-conditions: captioned-"
                            "video dataset root")
    train.add_argument("--demo-encoders", action="store_true",
                       help="with --prepare-conditions: deterministic stand-in "
                            "encoders (no GPU, no weights)")
    train.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_render_193(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: render."""
    render = sub.add_parser("render", aliases=CLI_ALIASES["render"],
                            help="mission render queue: enqueue, advance, status")
    render.add_argument("--source", action="append", default=None,
                        help="source media path (repeatable) to enqueue")
    render.add_argument("--spec", default="",
                        help="render spec as JSON, or @path/to/spec.json")
    render.add_argument("--pack", default=None,
                        help="pack overrides as a JSON object")
    render.add_argument("--name", default="",
                        help="name for the render mission")
    render.add_argument("--budget-wall", type=float, default=0.0,
                        help="wall-clock budget in seconds (0 = unlimited)")
    render.add_argument("--budget-tokens", type=int, default=0,
                        help="token budget (0 = unlimited)")
    render.add_argument("--status", default="",
                        help="show the status of a render mission by id")
    render.add_argument("--list", action="store_true",
                        help="list queued (non-terminal) render missions")
    render.add_argument("--advance", default="",
                        help="drive one stage of a render mission now, by id")
    render.add_argument("--tick", action="store_true",
                        help="drive one render tick now (one stage per queued render)")
    render.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_help_194(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: help."""
    help_p = sub.add_parser("help", aliases=CLI_ALIASES["help"],
                            help="Show help (chat catalog, CLI command help, or topic page)")
    help_p.add_argument("topic", nargs="*", default=[],
                        help="command, topic page, or words to search by intent")
    help_p.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_cookies_195(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: cookies."""
    cookies_p = sub.add_parser("cookies", aliases=CLI_ALIASES["cookies"], help="Cookie lab: parse, classify, ingest")
    cookies_p.add_argument("text", nargs="*", default=[],
                           help="cookie/header text, or 'ingest <text>'")
    cookies_p.add_argument("--source", default="cookies",
                           help="source label for ingest")
    cookies_p.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_workspace_196(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: workspace."""
    workspace_cmd = sub.add_parser(
        "workspace", aliases=CLI_ALIASES["workspace"],
        help="the virtual CPU farm: status, scaling, remote workers")
    workspace_cmd.add_argument(
        "action", nargs="?", default="status",
        choices=["status", "scale", "up", "down", "pause", "resume",
                 "add", "remove", "remote", "boxes", "spawn", "shed",
                 "workers", "metrics", "vcpu", "util", "idle",
                 "stores", "disk"],
        help="status: the whole farm (default); scale <n>, up, down; "
             "pause/resume <vcpu>; add <kind>; remove <vcpu>; remote …; "
             "boxes: registered boxes + worker pools; spawn <box> <n>; "
             "shed <box>; workers: box pools + router metrics; metrics: "
             "Prometheus vcpu_spawn_* export")
    workspace_cmd.add_argument("value", nargs="?", default="",
                               help="N for scale, vcpu for pause/resume/"
                                    "remove, kind for add, subcommand "
                                    "for remote")
    workspace_cmd.add_argument("extra", nargs="*", default=[],
                               help="further words for remote register "
                                    "(name host [caps,comma] [gpu])")
    workspace_cmd.add_argument("--json", action="store_true",
                               help="Output as JSON")


def _build_cmd_reason_197(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: reason."""
    reason_p = sub.add_parser("reason", aliases=CLI_ALIASES["reason"],
                              help="Reasoning engine: auditable multi-strategy thought")
    reason_p.add_argument("goal", nargs="*", default=[],
                          help="question/problem to reason about; "
                               "'eval' runs the built-in reasoning eval")
    reason_p.add_argument("--strategy", default="auto",
                          choices=["auto", "cot", "decompose", "hypothesize",
                                   "critique", "tree", "self_consistency"],
                          help="reasoning strategy (default: auto)")
    reason_p.add_argument("--depth", type=int, default=1,
                          help="recursion depth for decompose/tree")
    reason_p.add_argument("--context", default="",
                          help="extra facts to reason with")
    reason_p.add_argument("--max-calls", type=int, default=0,
                          help="LLM call budget (0 = engine default)")
    reason_p.add_argument("--max-seconds", type=float, default=0,
                          help="time budget seconds (0 = engine default)")
    reason_p.add_argument("--no-trace", action="store_true",
                          help="answer only, hide the trace")
    reason_p.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_partner_198(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: partner."""
    partner_p = sub.add_parser("partner", aliases=CLI_ALIASES["partner"],
                               help="Devon directly: ask, approve proposals, autonomy mode")
    partner_p.add_argument("partner_action", nargs="?", default="status",
                           choices=["ask", "status", "approve", "deny",
                                    "proposals", "mode"],
                           help="ask <message> | status | proposals | "
                                "approve <id> | deny <id> | mode [off|suggest|auto]")
    partner_p.add_argument("partner_args", nargs="*", default=[],
                           help="message / proposal id / mode value")
    partner_p.add_argument("--chat", default="",
                           help="ask: chat key to journal under")
    partner_p.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_monitor_199(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: monitor."""
    monitor = sub.add_parser("monitor", aliases=CLI_ALIASES["monitor"],
                             help="watch files/URLs for changes")
    monitor.add_argument("action", nargs="?", default="status",
                         choices=["add", "list", "tick", "status", "remove",
                                  "enable", "disable", "alert", "webhook_test",
                                  "webhook-test"])
    monitor.add_argument("ref", nargs="?", default="",
                         help="target or ref (add/remove/enable/disable)")
    monitor.add_argument("--interval", type=float, default=300.0,
                         help="seconds between checks (floor 30)")
    monitor.add_argument("--webhook", default="", help="URL to POST alerts to")
    monitor.add_argument("--secret", default="",
                         help="HMAC secret for webhook signatures")
    monitor.add_argument("--min-gap", type=int, default=None,
                         help="minimum seconds between alerts for this watch")
    monitor.add_argument("--watch", default="content", choices=["content", "size"])
    monitor.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_watch_200(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: watch."""
    watch = sub.add_parser("watch", aliases=CLI_ALIASES["watch"],
                           help="background watchers with smart alerts")
    watch.add_argument("action", nargs="?", default="list",
                       choices=["add", "list", "tick", "loop", "pause",
                                "resume", "rm", "history", "alerts"])
    watch.add_argument("ref", nargs="?", default="",
                       help="plain-language spec (add) or watcher id/name")
    watch.add_argument("--severity", default="",
                       choices=["", "info", "important", "urgent"],
                       help="override parsed severity")
    watch.add_argument("--interval", type=float, default=None,
                       help="override check interval, seconds")
    watch.add_argument("--quiet", default="",
                       help="quiet hours, e.g. '22:00-07:00' (owner tz)")
    watch.add_argument("--channels", default="",
                       help="alert channels, e.g. 'telegram' or 'telegram,whatsapp'")
    watch.add_argument("--limit", type=int, default=50,
                       help="history/alert rows to show")
    watch.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_crack_201(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: crack."""
    crack = sub.add_parser("crack", aliases=CLI_ALIASES["crack"], help="Offline hash cracking (md5/sha1/sha256/…)")
    crack.add_argument("hashes", nargs="*", help="digest(s) to attack")
    crack.add_argument("--hash", default="", metavar="DIGEST",
                       help="one more digest (script-friendly)")
    crack.add_argument("--algo", default="",
                       choices=["", "md5", "sha1", "sha256", "sha512", "ntlm"],
                       help="force one algorithm (default: detect)")
    crack.add_argument("--mode", default="",
                       choices=["", "hybrid", "dictionary", "brute", "known"],
                       help="attack mode (default hybrid)")
    crack.add_argument("--words", default="", metavar="FILE",
                       help="extra wordlist file")
    crack.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_decode_202(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: decode."""
    decode = sub.add_parser("decode", aliases=CLI_ALIASES["decode"],
                            help="decode/identify encodings, chains, hashes")
    decode.add_argument("text", nargs="?", default="",
                        help="data (or file:path) to decode")
    decode.add_argument("--hash", default="", metavar="DIGEST",
                        help="known-plaintext hash lookup")
    decode.add_argument("--mode", default="", choices=["", "decoders"],
                        help="'decoders' lists the decoder registry")
    decode.add_argument("--history", action="store_true",
                        help="list the most recent decode reports")
    decode.add_argument("--show", default="", metavar="ID",
                        help="print one stored decode report (JSON)")
    decode.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_music_203(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: music."""
    music = sub.add_parser("music", aliases=CLI_ALIASES["music"], help="Music player + generation")
    music.add_argument("action", nargs="?", default="styles",
                       choices=["styles", "compose", "songs", "soundfont",
                                "rvc",
                                "play", "pause", "resume", "stop", "next",
                                "prev", "status", "now", "queue", "add",
                                "remove", "move", "clear", "shuffle",
                                "repeat", "volume", "seek",
                                "playlist", "playlists", "playlist-create",
                                "playlist-delete", "playlist-rename",
                                "playlist-add", "playlist-remove",
                                "playlist-move", "playlist-clear",
                                "playlist-save", "playlist-export",
                                "playlist-import",
                                "playlist-play", "history", "history-clear",
                                "top", "like",
                                "unlike", "liked", "search", "stats",
                                "sources", "enrich", "health", "play-registry",
                                "download", "variant", "variants",
                                "lyrics-write", "lyric-video",
                                "radio", "album"],
                       help=("styles | compose <topic> | songs [name] | "
                             "soundfont [status|install] | "
                             "rvc [status|install [name]] | play [n|files…] | "
                             "prev | status | now | queue | add <files…> | "
                             "remove <n> | move <n> <m> | clear | "
                             "shuffle [on|off] | repeat [off|one|all] | "
                             "volume <0-100> | seek <sec> | playlist [name] | "
                             "playlists | playlist-create <name> | "
                             "playlist-delete <name> | "
                             "playlist-rename <old> <new> | "
                             "playlist-add <name> <files…> | "
                             "playlist-remove <name> <n> | "
                             "playlist-move <name> <n> <m> | "
                             "playlist-clear <name> | "
                             "playlist-save <name> | "
                             "playlist-export <name> <file.m3u> | "
                             "playlist-import <name> <file.m3u> | "
                             "playlist-play <name> | history | history-clear | top | "
                             "like [target] | unlike [target] | liked | "
                             "search <query> | stats | sources [class <c> | pack <a> <v> | licence <t> | <id>] | "
                             "enrich <file-or-query> | health [id] | play-registry <query> [--source <id>] | "
                             "download <track|spotify-playlist-url> | "
                             "variant <file> <version> | variants | "
                             "lyrics-write <song> [--artist A] [--lang L] | "
                             "lyric-video <file> <title> [--quality draft|standard|hd] [--lighting NAME] [--performer] [--backend auto|fast|python|node|shader|html|hyperframes|remotion] | "
                             "radio [start|stop|status|<place>] | album <artist> | play --album <artist>"))
    music.add_argument("topic", nargs="?", default="",
                       help="song topic (compose), lookup (songs), index/file "
                            "(play/add), playlist name, query (search), or a "
                            "Spotify URI / open.spotify.com link / "
                            "soundcloud.com link / stream search text (play)")
    music.add_argument("extra", nargs="*", default=[],
                       help="additional files / indices / names per action")
    music.add_argument("--style", default="pop")
    music.add_argument("--title", default="")
    music.add_argument("--key", default="")
    music.add_argument("--seed", default="0")
    music.add_argument("--name", default="",
                       help="new name (playlist-rename)")
    music.add_argument("--mode", default="",
                       help="repeat mode (repeat)")
    music.add_argument("--to", default="",
                       help="destination index (move)")
    music.add_argument("--limit", default="20",
                       help="row limit (history/top/liked/playlist)")
    music.add_argument("--album", default="", metavar="ARTIST",
                       help="play a random album from the artist "
                            "(nm music play --album <artist>)")
    music.add_argument("--desc", default="",
                       help="playlist description (playlist-create)")
    music.add_argument("--spotify", action="store_true",
                       help="play: force Spotify — the target is a Spotify "
                            "URI/link, or a search query for Spotify")
    music.add_argument("--soundcloud", action="store_true",
                       help="play: force SoundCloud — the target is a "
                            "soundcloud.com link, or a search query")
    music.add_argument("--youtube", action="store_true",
                       help="play: force YouTube — the target is a "
                            "youtube.com URL or a search query "
                            "(needs yt-dlp)")
    music.add_argument("--artist", default="",
                       help="download / lyrics-write: the artist name")
    music.add_argument("--lang", default="",
                       help="lyrics-write: the language to write in")
    music.add_argument("--quality", default="standard",
                       help="lyric-video: draft | standard | hd")
    music.add_argument("--lighting", default="neon",
                       help="lyric-video: neon | midnight | sunset | "
                            "forest | mono")
    music.add_argument("--performer", action="store_true",
                       help="lyric-video: draw the parametric performer")
    music.add_argument("--backend", default="auto",
                       help="lyric-video: auto | fast | python | node | "
                            "shader | html | hyperframes | remotion "
                            "(auto also honours NM_LYRIC_VIDEO_RENDERER)")
    music.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_exec_204(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: exec."""
    exec_cmd = sub.add_parser("exec", aliases=CLI_ALIASES["exec"], help="run code in the sandbox")
    exec_cmd.add_argument("code", nargs="?", default="",
                          help="source to run (or: languages)")
    exec_cmd.add_argument("--lang", default="", help="python|bash|node|… (auto by default)")
    exec_cmd.add_argument("--timeout", default="30")
    exec_cmd.add_argument("--file", default="", help="run a workspace file instead")
    exec_cmd.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_apps_205(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: apps."""
    apps = sub.add_parser("apps", aliases=CLI_ALIASES["apps"], help="build and manage local web apps")
    apps.add_argument("action", nargs="?", default="list",
                      choices=["build", "list", "info", "stacks", "serve",
                               "stop", "served"],
                      help="what to do")
    apps.add_argument("name", nargs="?", default="", help="app name")
    apps.add_argument("--stack", default="static")
    apps.add_argument("--features", default="", help="comma-separated feature list")
    apps.add_argument("--title", default="")
    apps.add_argument("--port", default="")
    apps.add_argument("--verify", dest="verify", action="store_true",
                      default=True,
                      help="runtime-verify the built app (default)")
    apps.add_argument("--no-verify", dest="verify", action="store_false",
                      help="skip runtime verification")
    apps.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_build_206(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: build."""
    build_cmd = sub.add_parser("build", aliases=CLI_ALIASES["build"],
                               help="scaffold -> verify (-> deliver) a builder template project")
    bsub = build_cmd.add_subparsers(dest="build_action")
    bsub.add_parser("kinds", help="list scaffold template kinds")
    b_verify = bsub.add_parser(
        "verify",
        help="scaffold a template and run the full verify lifecycle "
             "(install, tests, serve+smoke, export)")
    b_verify.add_argument("kind", help="template kind (see: nm build kinds)")
    b_verify.add_argument("name", help="project name")
    b_verify.add_argument("--dest", default=".",
                          help="directory to scaffold into (default: .)")
    b_verify.add_argument("--export-dir", default="",
                          help="where the export archive lands")
    b_verify.add_argument("--startup-timeout", type=float, default=10.0,
                          help="seconds to wait for the served app")
    b_verify.add_argument("--json", action="store_true",
                          help="Output as JSON")
    b_deliver = bsub.add_parser(
        "deliver",
        help="scaffold, verify, zip, and deliver a project to a chat")
    b_deliver.add_argument("kind", help="template kind (see: nm build kinds)")
    b_deliver.add_argument("name", help="project name")
    b_deliver.add_argument("--dest", default=".",
                           help="directory to scaffold into (default: .)")
    b_deliver.add_argument("--to", default="", metavar="platform:chat",
                           help="send the zip to this chat, e.g. telegram:123456")
    b_deliver.add_argument("--platform", default="",
                           help="platform when --to is a bare chat id")
    b_deliver.add_argument("--caption", default="",
                           help="caption for the sent archive")
    b_deliver.add_argument("--export-dir", default="",
                           help="where the zip archive lands")
    b_deliver.add_argument("--startup-timeout", type=float, default=10.0,
                           help="seconds to wait for the served app")
    b_deliver.add_argument("--json", action="store_true",
                           help="Output as JSON")


def _build_cmd_webgame_207(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: webgame."""
    webgame_cmd = sub.add_parser(
        "webgame", aliases=CLI_ALIASES["webgame"],
        help="autonomous web-game farming (Life Sim default)")
    webgame_cmd.add_argument(
        "webgame_action", nargs="?", default="status",
        choices=["status", "start", "stop", "provision", "target",
                 "amount", "slots", "maxslots", "cap", "home",
                 "actions", "counters"],
        help="status: runner state (default); start/stop/provision; "
             "target/amount/slots/maxslots/cap take a value; "
             "home/actions/counters are composed reads")
    webgame_cmd.add_argument("value", nargs="?", default="",
                             help="new target handle, amount, slot count, "
                                  "ceiling, or daily cap")
    webgame_cmd.add_argument("--limit", dest="webgame_limit",
                             type=int, default=None,
                             help="actions/counters page size")
    webgame_cmd.add_argument("--offset", dest="webgame_offset",
                             type=int, default=None,
                             help="actions/counters offset (default 0)")
    webgame_cmd.add_argument("--json", action="store_true",
                             help="Output as JSON")


def _build_cmd_craft_208(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: craft."""
    craft_cmd = sub.add_parser(
        "craft", aliases=CLI_ALIASES["craft"],
        help="the craft cooperative board: capability levels from "
             "records, intake previews, and run to open contracts")
    craft_cmd.add_argument(
        "craft_action", nargs="?", default="board",
        choices=["board", "coverage", "status", "intake", "run"],
        help="board: the board (default); coverage: measured detail; "
             "status/intake/run take the rest as field/goal")
    craft_cmd.add_argument("rest", nargs="?", default="",
                           help="field for status, goal for intake/run")
    craft_cmd.add_argument("--json", action="store_true",
                           help="Output as JSON")


def _build_cmd_connectors_209(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: connectors."""
    connectors = sub.add_parser("connectors", aliases=CLI_ALIASES["connectors"], help="Manage external service connectors")
    connectors.add_argument("action", nargs="?", default="list",
                           choices=["list", "status", "connect", "disconnect",
                                    "provision", "checkpoint", "health",
                                    "call", "search", "describe",
                                    "categories", "limits"],
                           help="Action to perform")
    connectors.add_argument("--name", help="Connector name")
    connectors.add_argument("--method",
                            help="Action method (with 'call' action)")
    connectors.add_argument("--provider", help="Provider (mono, plaid, etc.)")
    connectors.add_argument("--kind", help="Provision kind (with 'provision' action)")
    connectors.add_argument("--params-json", default="{}",
                            help="JSON params for the provision kind")
    connectors.add_argument("--cop", default="list",
                            choices=["list", "resolve", "cancel"],
                            help="Checkpoint operation (with 'checkpoint' action)")
    connectors.add_argument("--id", help="Checkpoint id (with resolve/cancel)")
    connectors.add_argument("--note", default="",
                            help="Note recorded on resolve/cancel")
    connectors.add_argument("--query", default="",
                            help="Search text (with 'search' action)")
    connectors.add_argument("--category", default="",
                            help="Category filter (with 'list' action)")


def _build_cmd_integrations_210(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: integrations."""
    integrations = sub.add_parser("integrations", aliases=CLI_ALIASES["integrations"], help="Show the integrations index: email, calendar, smart home, twin, shopping, routines, voice, market, payments")
    integrations.add_argument("action", nargs="?", default="list",
                              choices=["list", "status", "email", "calendar",
                                       "smarthome", "twin", "shopping",
                                       "routines", "voice", "market",
                                       "payments"],
                              help="Action to perform")
    integrations.add_argument("--name", default="",
                              help="Integration name (with 'status' action)")


def _build_cmd_finance_211(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: finance."""
    finance = sub.add_parser("finance", aliases=CLI_ALIASES["finance"],
                             help="Bank account linking and transactions")
    finance.add_argument("action", nargs="?", default="status",
                        choices=["status", "link", "accounts", "transactions", "balance", "journal"],
                        help="Action to perform")
    finance.add_argument("--provider", default="auto", help="Provider (mono, plaid, auto)")
    finance.add_argument("--account-id", help="Account ID")
    finance.add_argument("--days", type=int, default=30, help="Transaction history days")
    finance.add_argument("--journal-verb", default="inspect",
                        choices=["inspect", "quarantine", "repair",
                                 "restore", "equity"],
                        help="Trading-journal verb for `nm finance journal`")
    finance.add_argument("--quarantine-path", default="",
                        help="Quarantine sidecar for journal restore")
    finance.add_argument("--limit", type=int, default=None,
                        help="Journal inspect/equity bound (0=all)")


def _build_cmd_fx_212(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: fx."""
    fx = sub.add_parser("fx", aliases=CLI_ALIASES["fx"],
                        help="Convert currencies: nm fx 100 USD to NGN | nm fx USD NGN | nm fx list")
    fx.add_argument("task", nargs="*", default=[],
                    help="amount + currencies, e.g. 100 USD to NGN, or list")


def _build_cmd_native_213(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: native."""
    native = sub.add_parser("native", aliases=CLI_ALIASES["native"], help="native kernels: status and build")
    native.add_argument("--build", action="store_true",
                        help="compile the C++ kernels when a compiler is present")
    native.add_argument("--benchmark", action="store_true",
                        help="time the vector-search kernel native vs pure Python and check agreement")


def _build_cmd_cards_214(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: cards."""
    cards = sub.add_parser("cards", aliases=CLI_ALIASES["cards"], help="Virtual card management")
    cards.add_argument("action", nargs="?", default="list",
                      choices=["list", "create", "pause", "close", "status"],
                      help="Action to perform")
    cards.add_argument("--token", help="Card token")
    cards.add_argument("--type", default="UNLOCKED", help="Card type")
    cards.add_argument("--limit", type=int, help="Spend limit in cents")
    cards.add_argument("--merchant", help="Merchant name")


def _build_cmd_doc_215(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: doc."""
    doc = sub.add_parser("doc", aliases=CLI_ALIASES["doc"],
        help="document engine: parse, convert, search documents",
        description=("nm doc parse <file> [--json]\n"
                     "nm doc convert <file> --to md|html|txt|pdf|csv [--out PATH]\n"
                     "nm doc search <query> --dir DIR [--limit N]\n"
                     "nm doc show <file>\n"
                     "nm doc diff <file-a> <file-b> [--json]\n"
                     "nm doc summarize <file> [--sentences N] [--json]\n"
                     "nm doc ocr <scanned.pdf> [--lang eng] [--dpi 200] [--json]\n"
                     "nm doc pagewise <merge|select|delete|reorder|rotate|crop|stamp|compress|repair|protect|unlock|archive|scan|sign|info> <files...> --out PATH [--ranges R] [--pages P] [--order 3,1,2] [--degrees 90] [--box x0,y0,x1,y1] [--text T] [--position POS] [--password PW] [--level 1b]\n"
                     "nm doc versions snapshot <file> [--label L] [--home DIR]\n"
                     "nm doc versions list <source> [--home DIR] [--json]\n"
                     "nm doc versions diff <source> <version-a> <version-b> [--home DIR] [--json]\n"
                     "nm doc versions restore <source> <version> --out PATH [--home DIR]\n"
                     "nm doc versions prune <source> [--keep N] [--home DIR]\n"
                     "nm doc citations <file> [--json]\n"
                     "nm doc contract <file> [--type auto|tenancy|employment|freelance|generic] [--style full|compact|triage] [--json]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    doc.add_argument("task", nargs="*", default=[], help="verb and arguments")
    doc.add_argument("--to", default="", help="convert target: md|html|txt|pdf|csv")
    doc.add_argument("--out", default="", help="write converted output here")
    doc.add_argument("--dir", default="", help="search: directory of documents")
    doc.add_argument("--limit", type=int, default=10, help="search: max hits")
    doc.add_argument("--sentences", type=int, default=5,
                     help="summarize: sentences to keep")
    doc.add_argument("--lang", default="eng", help="ocr: tesseract language")
    doc.add_argument("--dpi", type=int, default=200, help="ocr: render DPI")
    doc.add_argument("--ranges", default="", help="pagewise: page ranges like 2-5,7")
    doc.add_argument("--pages", default="", help="pagewise: pages like 1,3 or a single page number")
    doc.add_argument("--order", default="", help="pagewise reorder: new order like 3,1,2")
    doc.add_argument("--degrees", type=int, default=0, help="pagewise rotate: multiple of 90")
    doc.add_argument("--box", default="", help="pagewise crop/sign: x0,y0,x1,y1 or x,y,w,h")
    doc.add_argument("--text", default="", help="pagewise stamp: text, {n} and {total} expand")
    doc.add_argument("--position", default="bottom-center", help="pagewise stamp: position")
    doc.add_argument("--password", default="", help="pagewise protect/unlock: password")
    doc.add_argument("--level", default="1b", help="pagewise archive: PDF/A level")
    doc.add_argument("--rect", default="", help="pagewise sign: x,y,w,h")
    doc.add_argument("--label", default="",
                     help="versions snapshot: label for the new version")
    doc.add_argument("--keep", type=int, default=0,
                     help="versions prune: newest versions to keep (0 = keep all)")
    doc.add_argument("--home", default="",
                     help="versions: store home (default ~/.nomorals)")
    doc.add_argument("--type", default="auto",
                     help="contract: contract type (auto|tenancy|employment|freelance|generic)")
    doc.add_argument("--style", default="full",
                     help="contract: reply style (full|compact|triage)")
    doc.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_browse_216(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: browse."""
    browse = sub.add_parser("browse", aliases=CLI_ALIASES["browse"],
        help="browser service: sessions, tabs, forms, uploads, downloads, screenshots, proxies",
        description=("nm browse open <url> [--session S]\n"
                     "nm browse tabs|text|md|links|history [--session S]\n"
                     "nm browse fill <name> <value> | nm browse click <target>\n"
                     "nm browse submit [target] [--upload field=path ...]\n"
                     "nm browse extract [target] [--kind headings|tables|forms|meta|nav]\n"
                     "nm browse task --steps-file PATH | --steps-json '[...]'\n"
                     "nm browse cookies [export|import <path> [--format netscape|json]]\n"
                     "nm browse proxy status|rotate|set <url>|clear\n"
                     "nm browse downloads [--category C] [--limit N]\n"
                     "nm browse shot [--out PATH] | nm browse download <url> [--organize]\n"
                     "nm browse rtab open <url> [--proxy P] | rtab tabs|shot|fill|click|submit|wait|extract|download\n"
                     "nm browse close | nm browse sessions\n"
                     "nm browse live — live tabs in this process (the daemon's, when it is up)\n"
                     "nm browse webnav <url> [steps...] [--proxy URL] [--insecure] — one DomDriver session: observe | extract [kind] | find [role] <name> | click <target> | fill <target> = <value> | submit | wait ... | eval <js> | back|forward|reload | box <ref>\n"
                     "nm browse tree <url> — webnav observe only: the page as an accessibility tree\n"
                     "nm browse daemon start|stop|status"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    browse.add_argument("task", nargs="*", default=[], help="verb and arguments")
    browse.add_argument("--session", default="",
                        help="browser session name (default: cli)")
    browse.add_argument("--out", default="", help="shot: save PNG here")
    browse.add_argument("--json", action="store_true", help="Output as JSON")
    browse.add_argument("--upload", action="append", default=[],
                        help="submit: file upload as field=path (repeatable)")
    browse.add_argument("--kind", default="",
                        help="extract: headings|tables|forms|meta|nav")
    browse.add_argument("--steps-file", default="",
                        help="task: JSON file with the step list")
    browse.add_argument("--steps-json", default="",
                        help="task: JSON step list inline")
    browse.add_argument("--format", default="",
                        help="cookies export/import: netscape|json")
    browse.add_argument("--category", default="",
                        help="downloads: filter by MIME category")
    browse.add_argument("--limit", type=int, default=100,
                        help="downloads: max rows (default 100)")
    browse.add_argument("--organize", action="store_true",
                        help="download: file into a MIME-category subfolder")
    browse.add_argument("--proxy", default="",
                        help="rtab open / webnav: proxy URL override for this tab/session")
    browse.add_argument("--insecure", action="store_true",
                        help="webnav: ignore TLS errors (sandbox MITM only)")


def _build_cmd_repo_217(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: repo."""
    repo = sub.add_parser("repo", aliases=CLI_ALIASES["repo"],
        help="code workspace: branches, worktrees, patches, test/build",
        description=("nm repo status|branches|diff [ref]|log [n] [--root DIR]\\n"
                     "nm repo branch <name> | nm repo switch <name>\\n"
                     "nm repo worktree <add|list|remove> [path] [branch] [--force]\\n"
                     "nm repo patch review|apply|preview|record <file> [path] [--root DIR]\\n"
                     "nm repo test [selector] | nm repo build [target] [--root DIR]\\n"
                     "nm repo commit -m \"msg\" [paths...] | nm repo push|pull|fetch [remote] [branch]\\n"
                     "nm repo stash <push|pop|list> [-m \"msg\"]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    repo.add_argument("task", nargs="*", default=[], help="verb and arguments")
    repo.add_argument("--root", default=".", help="repository root")
    repo.add_argument("--yes", action="store_true",
                      help="patch apply: write files (default is dry-run)")
    repo.add_argument("--force", action="store_true",
                      help="worktree remove: discard dirty state")
    repo.add_argument("--message", "-m", default="",
                      help="commit message / stash message")
    repo.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_wisdom_218(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: wisdom."""
    wisdom = sub.add_parser("wisdom", aliases=CLI_ALIASES["wisdom"],
        help="wisdom keeper: corpus, history, practice sessions",
        description=("nm wisdom status [--json]\n"
                     "nm wisdom ask <query> [--limit N] [--json]\n"
                     "nm wisdom read <work> [chapter] [page]\n"
                     "nm wisdom traditions [tradition]\n"
                     "nm wisdom seeds\n"
                     "nm wisdom ingest <slug> | --all\n"
                     "nm wisdom search <query> [--limit N] [--json]\n"
                     "nm wisdom timeline [tradition] [n] [--from Y] [--to Y] [--json]\n"
                     "nm wisdom compare <topic> [--json]\n"
                     "nm wisdom practice list [--json]\n"
                     "nm wisdom practice <session-id> [--rounds N] [--chat]\n"
                     "nm wisdom oral submit <id> --file <transcript> [--language L] [--pack P]\n"
                     "nm wisdom oral verify <id> [--reject]\n"
                     "nm wisdom oral ingest <id>\n"
                     "nm wisdom oral list [--status S] [--json]\n"
                     "nm wisdom oral read <id> [--json]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    wisdom.add_argument("task", nargs="*", default=[], help="verb and arguments")
    wisdom.add_argument("--all", action="store_true",
                        help="ingest: ingest every manifest entry")
    wisdom.add_argument("--limit", type=int, default=0, help="max results")
    wisdom.add_argument("--rounds", type=int, default=0, help="practice: repeat")
    wisdom.add_argument("--chat", action="store_true",
                        help="practice: deliver the session to chat via the "
                             "live gateway instead of pacing it in the terminal")
    wisdom.add_argument("--tradition", default="", help="timeline: filter tradition")
    wisdom.add_argument("--start", type=int, default=-3000,
                        help="timeline: start year")
    wisdom.add_argument("--end", type=int, default=2100,
                        help="timeline: end year")
    wisdom.add_argument("--json", action="store_true", help="Output as JSON")
    wisdom.add_argument("--file", default="",
                        help="oral submit: transcript file path")
    wisdom.add_argument("--language", default="",
                        help="oral submit: transcript language")
    wisdom.add_argument("--lang", default="",
                        help="oral submit: transcript language (alias)")
    wisdom.add_argument("--pack", default="",
                        help="oral submit: tradition pack id")
    wisdom.add_argument("--restriction", default="",
                        help="oral submit: restriction "
                             "(open|public-scholarship|community-permission|"
                             "initiated|do-not-digitize)")
    wisdom.add_argument("--granted-by", default="",
                        help="oral submit: who granted the permission")
    wisdom.add_argument("--scope", default="",
                        help="oral submit: what the permission covers")
    wisdom.add_argument("--contact-ref", default="",
                        help="oral submit: pointer to the permission record")
    wisdom.add_argument("--audio-ref", default="",
                        help="oral submit: pointer to the recording")
    wisdom.add_argument("--contributor", default="",
                        help="oral submit: who collected the material")
    wisdom.add_argument("--notes", default="",
                        help="oral verify: verification notes")
    wisdom.add_argument("--status", default="",
                        help="oral list: filter by draft status")
    wisdom.add_argument("--reject", action="store_true",
                        help="oral verify: reject the draft instead of "
                             "approving it")


def _build_cmd_datasci_219(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: datasci."""
    datasci = sub.add_parser("datasci", aliases=CLI_ALIASES["datasci"],
        help="data-science workspace: load, describe, query, plot",
        description=("nm datasci load <file> [--name N] [--overwrite]\n"
                     "nm datasci list [--json]\n"
                     "nm datasci describe <name> [--json]\n"
                     "nm datasci head <name> [--rows N] [--json]\n"
                     "nm datasci tail <name> [--rows N] [--json]\n"
                     "nm datasci sample <name> [--rows N] [--json]\n"
                     "nm datasci counts <name> <column> [--rows N] [--json]\n"
                     "nm datasci query <name> \"<pandas expr>\" [--as NEW] [--json]\n"
                     "nm datasci sql <name> \"<SELECT ...>\" [--as NEW] [--json]\n"
                     "nm datasci validate <name> [--json]\n"
                     "nm datasci export <name> <path> [--format F]\n"
                     "nm datasci rename <old> <new>\n"
                     "nm datasci plot <name> --kind KIND --x COL [--y COL]\n"
                     "                      [--title T] [--theme T] [--bins N]\n"
                     "                      [--top-n N] [--trend] [--out PATH]\n"
                     "nm datasci drop <name>\n"
                     "nm datasci status [--json]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    datasci.add_argument("task", nargs="*", default=[], help="verb and arguments")
    datasci.add_argument("--name", default="", help="load: dataset name")
    datasci.add_argument("--overwrite", action="store_true",
                         help="load: replace existing dataset")
    datasci.add_argument("--rows", type=int, default=0,
                         help="head/tail/sample: row count (default 5); "
                         "counts: top-N values (0 = every value)")
    datasci.add_argument("--as_name", default="",
                         help="query/sql: save result as new dataset")
    datasci.add_argument("--kind", default="line",
                         choices=["line", "bar", "barh", "scatter", "hist",
                                  "kde", "box", "violin", "heatmap", "area",
                                  "pie"],
                         help="plot: chart kind")
    datasci.add_argument("--x", default="", help="plot: x column")
    datasci.add_argument("--y", default="", help="plot: y column")
    datasci.add_argument("--title", default="", help="plot: chart title")
    datasci.add_argument("--theme", default="light",
                         choices=["light", "dark", "ninja", "minimal"],
                         help="plot: style theme")
    datasci.add_argument("--bins", type=int, default=30,
                         help="plot: hist bins")
    datasci.add_argument("--top-n", type=int, default=None,
                         help="plot: max categories (0 = every category; "
                         "default follows NM_DATASCI_TOP_N)")
    datasci.add_argument("--trend", action="store_true",
                         help="plot: add a best-fit trend line (line/scatter)")
    datasci.add_argument("--out", default="",
                         help="plot: also write the PNG to this path")
    datasci.add_argument("--format", default="",
                         help="export: csv|json|jsonl|xlsx (default: from path suffix)")
    datasci.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_plugin_220(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: plugin."""
    plugin = sub.add_parser("plugin", aliases=CLI_ALIASES["plugin"],
        help="plugin packages: install, list, enable/disable, run",
        description=("nm plugin install <path|url|zip>\n"
                     "nm plugin list [--json]\n"
                     "nm plugin listings [--json]\n"
                     "nm plugin info <name> [--json]\n"
                     "nm plugin review <name> <stars 1-5> [text]\n"
                     "nm plugin enable|disable <name>\n"
                     "nm plugin remove <name>\n"
                     "nm plugin run <name> [entry] [--json]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    plugin.add_argument("task", nargs="*", default=[], help="verb and arguments")
    plugin.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_mesh_221(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: mesh."""
    mesh = sub.add_parser("mesh", aliases=CLI_ALIASES["mesh"],
        help="device mesh: nodes, presence, task dispatch",
        description=("nm mesh status|home|actions|errors [--json]\n"
                     "nm mesh nodes [--all|--suspect] [--json] [--hub]\n"
                     "nm mesh register <name> [--platform P] "
                     "[--capabilities a,b] [--labels k=v,..] [--hub]\n"
                     "nm mesh heartbeat <node-id> [--hub]\n"
                     "nm mesh deregister <node-id>\n"
                     "nm mesh dispatch <task-type> [--target NODE] "
                     "[--capabilities a,b] [--labels k=v] [--priority N] "
                     "[--delay S] [--dedupe KEY] [--expire S] "
                     "[--json-args '{}'] [--hub]\n"
                     "nm mesh poll <node-id> [--batch N] [--json] [--hub]\n"
                     "nm mesh complete <job-id> [--result JSON] [--hub]\n"
                     "nm mesh fail <job-id> [--error MSG] [--no-retry] [--hub]\n"
                     "nm mesh cancel <job-id> | result <job-id> | "
                     "wait <job-id> [--timeout S]\n"
                     "nm mesh stats [--json] | dead [--json] | "
                     "retry-dead <job-id>\n"
                     "nm mesh pending [--node ID] [--json]\n"
                     "nm mesh prune [--stale-after SEC] [--retarget]\n"
                     "nm mesh shard [health|qa|speed|demo|learning] "
                     "[--json]  (multi-box shard forwarding proof)\n"
                     "nm mesh shard peers|status|attach|submit|get|"
                     "ownership|membership|rebalance|retry-outbox "
                     "[--peers node=url,..] [--json]  "
                     "(production shard composition)\n"
                     "nm mesh department [health|qa|speed|learning]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    mesh.add_argument("task", nargs="*", default=[], help="verb and arguments")
    mesh.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_sync_222(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: sync."""
    sync = sub.add_parser("sync", aliases=CLI_ALIASES["sync"],
        help="multi-device sync: keys, status, push, pull",
        description=("nm sync status [--json]\n"
                     "nm sync put <key> <json-object>\n"
                     "nm sync get <key> [--json]\n"
                     "nm sync delete <key>\n"
                     "nm sync keys [--json]\n"
                     "nm sync push --peer-db PATH [--json]\n"
                     "nm sync pull --peer-db PATH [--json]\n"
                     "nm sync ns list|create|get|put|append|incr|merge|conflicts|resolve"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sync.add_argument("task", nargs="*", default=[], help="verb and arguments")
    sync.add_argument("--json", action="store_true", help="Output as JSON")
    sync.add_argument("--peer-db", default="", help="peer database path")


def _build_cmd_ticket_223(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: ticket."""
    ticket = sub.add_parser("ticket", aliases=CLI_ALIASES["ticket"],
        help="ticket relay: Discord tickets as GitHub issues, both ways",
        description=("nm ticket list [--json]\n"
                     "nm ticket open <owner/repo> | <title> [| <body>]\n"
                     "nm ticket status <ref>\n"
                     "nm ticket comment <ref> | <text>\n"
                     "nm ticket close <ref>\n"
                     "nm ticket sync [ref]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ticket.add_argument("task", nargs="*", default=[], help="verb and arguments")
    ticket.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_failures_224(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: failures."""
    failures = sub.add_parser("failures", aliases=CLI_ALIASES["failures"],
        help="failures ledger: classified read, operator grading, re-fit",
        description=("nm failures list [--json]\n"
                     "nm failures grade <n|site> <real|noise> "
                     "[--grader NAME]\n"
                     "nm failures train [--json]\n"
                     "nm failures grades [--json]\n"
                     "nm failures digest|targets|access|stale [--limit N] [--json]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    failures.add_argument("task", nargs="*", default=[],
                          help="verb and arguments")
    failures.add_argument("--json", action="store_true",
                          help="Output as JSON")


def _build_cmd_menu_225(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: menu."""
    menu = sub.add_parser("menu", aliases=CLI_ALIASES["menu"],
        help="Telegram menu: sync the BotFather command list from the registry",
        description=("nm menu sync [--bot gated|personal|both] [--dry-run] [--json]\n"
                     "Push each bot's registry-derived \"/\" list via setMyCommands "
                     "(gated: first 100 public commands; personal: its 100-command "
                     "owner+public list). The same sync the adapter runs at startup."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    menu.add_argument("task", nargs="*", default=[], help="verb and arguments")
    menu.add_argument("--json", action="store_true", help="Output as JSON")
    menu.add_argument("--bot", default="both",
                      choices=["gated", "personal", "both"],
                      help="which bot to sync (default: both)")
    menu.add_argument("--dry-run", action="store_true",
                      help="build and validate the list without calling the API")


def _build_cmd_search_226(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: search."""
    search = sub.add_parser("search", aliases=CLI_ALIASES["search"],
        help="universal federated search across memory, books, wisdom, docs, code, timeline",
        description=("nm search <query> [--source NAME]... [--type TYPE]...\n"
                     "            [--since DATE] [--before DATE] [--limit N]\n"
                     "            [--dir DIR] [--json]\n"
                     "sources: memory wisdom books docs code timeline\n"
                     "types:   memory passage book doc code event\n"
                     "dates: ISO-8601 or epoch seconds"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    search.add_argument("task", nargs="*", default=[], help="the search query")
    search.add_argument("--source", action="append", default=[],
                        help="source to search (repeatable; default: all)")
    search.add_argument("--type", action="append", default=[],
                        help="result type filter (repeatable)")
    search.add_argument("--since", default=None,
                        help="only hits on/after this date")
    search.add_argument("--before", default=None,
                        help="only hits on/before this date")
    search.add_argument("--limit", type=int, default=10, help="max hits")
    search.add_argument("--dir", default="",
                        help="docs: build an ad-hoc index from this directory")
    search.add_argument("--fusion", default="",
                        choices=["", "legacy", "rrf"],
                        help="fusion: legacy|rrf (default NM_SEARCH_FUSION or legacy)")
    search.add_argument("--parallel", action="store_true",
                        help="fan sources out on a thread pool")
    search.add_argument("--status", action="store_true",
                        help="honest backend/source status, no search")
    search.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_trigger_227(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: trigger."""
    trigger = sub.add_parser("trigger", aliases=CLI_ALIASES["trigger"],
        help="event-condition-action automation: triggers",
        description=("nm trigger add --name NAME --source SRC --action ACT [...]\n"
                     "nm trigger list [--json]\n"
                     "nm trigger remove <id>\n"
                     "nm trigger enable|disable <id>\n"
                     "nm trigger history [<id>] [--limit N] [--json]\n"
                     "nm trigger run <id>\n"
                     "sources: schedule|file|price|message|webhook\n"
                     "actions: notify|message|command|mission"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    trigger.add_argument("task", nargs="*", default=[], help="verb and arguments")
    trigger.add_argument("--name", default="", help="add: trigger name")
    trigger.add_argument("--source", default="", help="add: trigger source")
    trigger.add_argument("--action", default="", help="add: trigger action")
    trigger.add_argument("--condition", default="",
                         help="add: condition as JSON")
    trigger.add_argument("--params", default="",
                         help="add: action params as JSON")
    trigger.add_argument("--cooldown", type=float, default=0.0,
                         help="add: minimum seconds between fires")
    trigger.add_argument("--cron", default="",
                         help="schedule: cron expression")
    trigger.add_argument("--interval", default="",
                         help="schedule: interval like 30m, 2h, 1d")
    trigger.add_argument("--daily", default="",
                         help="schedule: daily time HH:MM")
    trigger.add_argument("--weekly", default="",
                         help="schedule: weekly 'DAY HH:MM'")
    trigger.add_argument("--once", default="",
                         help="schedule: one-time ISO datetime or epoch")
    trigger.add_argument("--path", default="", help="file: path to watch")
    trigger.add_argument("--on", default="",
                         help="file: change|create|delete")
    trigger.add_argument("--symbol", default="", help="price: symbol e.g. BTC")
    trigger.add_argument("--market", default="",
                         help="price: crypto|stocks|forex")
    trigger.add_argument("--op", default="",
                         help="price: lt|lte|gt|gte|eq|ne|changed|changed_by_pct")
    trigger.add_argument("--value", default="",
                         help="price: threshold value")
    trigger.add_argument("--pattern", default="",
                         help="message: regex pattern")
    trigger.add_argument("--chat", default="",
                         help="message source: only this chat key; "
                              "message action: destination chat key")
    trigger.add_argument("--sender", default="",
                         help="message: only this sender")
    trigger.add_argument("--secret", default="",
                         help="webhook: shared secret")
    trigger.add_argument("--title", default="", help="notify: title")
    trigger.add_argument("--body", default="", help="notify: body")
    trigger.add_argument("--text", default="", help="message action: text")
    trigger.add_argument("--command", dest="command_text", default="",
                         help="command action: nm command string")
    trigger.add_argument("--argv", nargs="*", default=None,
                         help="command action: nm argv words")
    trigger.add_argument("--goal", default="", help="mission action: goal")
    trigger.add_argument("--max-iterations", type=int, default=0,
                         help="mission action: max iterations")
    trigger.add_argument("--limit", type=int, default=0,
                         help="history: max rows")
    trigger.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_schedule_228(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: schedule."""
    schedule = sub.add_parser("schedule", aliases=CLI_ALIASES["schedule"],
        help="cron-style jobs that run in-process: at / every / daily",
        description=("nm schedule list [--json]\n"
                     "nm schedule add <name> <when> message <text...>\n"
                     "nm schedule add <name> <when> tool <tool-name> [<json-args>]\n"
                     "nm schedule add <name> <when> command <shell-command...>\n"
                     "nm schedule rm <name-or-id>\n"
                     "nm schedule enable|disable <name-or-id>\n"
                     "nm schedule run <name-or-id>\n"
                     "nm schedule cron <minute hour day month weekday> [tz <IANA>] [n <1..10>]\n"
                     "when: 'at 2026-12-25 09:00' | 'every 30m' | "
                     "'daily 02:00' | '22:00' | '30m'"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    schedule.add_argument("task", nargs="*", default=[], help="verb and arguments")
    schedule.add_argument("--json", action="store_true", help="Output as JSON")
    schedule.add_argument("--dry-run", action="store_true",
                          help="with migrate: preview the move without writing")


def _build_cmd_db_229(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: db."""
    db = sub.add_parser("db", aliases=CLI_ALIASES["db"],
        help="inspect the database: tables, schema, counts, or a query",
        description=("nm db tables [--json]\n"
                     "nm db schema <table> [--json]\n"
                     "nm db query <select sql>\n"
                     "nm db counts [--top N]\n"
                     "nm db vacuum|check [full]|migrate-status|optimize"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    db.add_argument("task", nargs="*", default=[], help="verb and arguments")
    db.add_argument("--top", type=int, default=12,
                    help="counts: number of largest tables to show")
    db.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_storage_230(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: storage."""
    storage = sub.add_parser("storage", aliases=CLI_ALIASES["storage"],
        help="storage dashboard: DB/WAL, migrations, both backups, blobs, disk; check/vacuum/prune",
        description=("nm storage status [--json]   unified dashboard (read-only, never migrates)\n"
                     "nm storage check [full]      integrity (+ foreign keys when full)\n"
                     "nm storage vacuum|optimize   reclaim freelist / refresh planner stats\n"
                     "nm storage migrations        current/latest/pending/problems\n"
                     "nm storage backups           both backup systems, labelled\n"
                     "nm storage prune [--dry-run] retention housekeeping sweep"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    storage.add_argument("task", nargs="*", default=[], help="verb and arguments")
    storage.add_argument("--dry-run", action="store_true",
                         help="prune: count only, delete nothing")
    storage.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_analytics_231(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: analytics."""
    analytics = sub.add_parser("analytics", aliases=CLI_ALIASES["analytics"],
        help="analytical queries over the store: status, tables, query, describe, sample, histogram, profile, export",
        description=("nm analytics status [--json]\n"
                     "nm analytics tables [--json]\n"
                     "nm analytics query \"<select sql>\" [--limit N] [--json]\n"
                     "nm analytics describe <table> [--json]\n"
                     "nm analytics sample <table> [--rows N] [--json]\n"
                     "nm analytics histogram <table> <column> [--bins N] [--json]\n"
                     "nm analytics profile \"<select sql>\" [--json]\n"
                     "nm analytics export <table> [--format csv|parquet] [--out <path>]\n"
                     "nm analytics export query \"<select sql>\" [--format csv|parquet] [--out <path>] [--limit N]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    analytics.add_argument("task", nargs="*", default=[],
                           help="verb and arguments")
    analytics.add_argument("--limit", type=int, default=100,
                           help="query/export: max rows (default 100; 0 = unlimited)")
    analytics.add_argument("--rows", type=int, default=100,
                           help="sample: rows to sample (default 100)")
    analytics.add_argument("--bins", type=int, default=20,
                           help="histogram: number of bins (default 20)")
    analytics.add_argument("--format", default="csv",
                           help="export: file format (csv|parquet)")
    analytics.add_argument("--out", default="",
                           help="export: output path (default <home>/exports/...)")
    analytics.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_completion_232(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: completion."""
    completion = sub.add_parser(
        "completion", aliases=CLI_ALIASES["completion"],
        help="print shell completion scripts (bash/zsh/fish/powershell)",
        description=("nm completion bash > ~/.local/share/bash-completion/completions/nm\n"
                     "nm completion zsh > ~/.zsh/completions/_nm\n"
                     "nm completion fish > ~/.config/fish/completions/nm.fish\n"
                     "Generated from the live parser — always in sync with the CLI."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    completion.add_argument("shell", nargs="?", default="bash",
                            choices=["bash", "zsh", "fish", "powershell"],
                            help="which shell's script to print (default: bash)")


def _build_cmd_learn_233(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: learn."""
    learn = sub.add_parser("learn", aliases=CLI_ALIASES["learn"],
        help="tutoring, flashcards, mastery, WAEC/JAMB; 'system' = Devon's own learning",
        description=("nm learn tutor [guide me] <topic> | answer <text> | hint | status | stop\n"
                     "nm learn quiz formats | quiz start <exam> <subject>\n"
                     "nm learn flashcards due [n] | stats | list | review <id> <1-4> | export <path>\n"
                     "nm learn mastery [weakest]\n"
                     "nm learn waec <subject> | waec grade <pct>\n"
                     "nm learn jamb <subject> | jamb formats\n"
                     "nm learn system status | skills [module] | teach <area> [module] | tick | modules | reverify <module> <skill> — Devon's own learning"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    learn.add_argument("task", nargs="*", default=[], help="verb and arguments")
    learn.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_legal_234(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: legal."""
    legal = sub.add_parser("legal", aliases=CLI_ALIASES["legal"],
        help="legal information, never legal advice",
        description=("nm legal contract review [tenancy|employment|freelance] <paste contract text>\n"
                     "nm legal portfolio — obligation tracker (renewals, notice deadlines, SLA)\n"
                     "nm legal regulatory regulators | add <REG> [topics] | list | check | calendar\n"
                     "nm legal aid [en|pcm|yo|ha|ig] <question> — plain-language aid\n"
                     "nm legal research <question> — grounded research with citations\n"
                     "nm legal citations — why information-only (precedent citations)\n"
                     "nm legal [en|pcm|yo|ha|ig] <question> — ask directly (aid)\n"
                     "Every output carries the 'not legal advice' disclaimer."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    legal.add_argument("task", nargs="*", default=[], help="verb and arguments")
    legal.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_legacy_235(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: legacy."""
    legacy = sub.add_parser("legacy", aliases=CLI_ALIASES["legacy"],
        help="digital will — sealed, owner-only, with a dead-man's watch",
        description=("nm legacy show | create <owner> | <executor> [| contact | backup]\\n"
                     "nm legacy executor <name> [| contact | backup] | beneficiary <name> [| relationship | share note]\\n"
                     "nm legacy asset <label> [| kind | location hint | instruction] | instruction <text> | witness <name>\\n"
                     "nm legacy seal <text> | reveal | checkin | watch [days|off] | reset yes"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    legacy.add_argument("task", nargs="*", default=[], help="verb and arguments")
    legacy.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_matching_236(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: matching."""
    matching = sub.add_parser("matching", aliases=CLI_ALIASES["matching"],
        help="curated daily picks + stable matching: gigs, community, mentoring",
        description=("nm matching gigs | community | mentoring — today's picks\\n"
                     "nm matching <surface> daily [n] | add <id> | <title> | tags | attrs\\n"
                     "nm matching <surface> like|pass <id> | why <id> | stats\\n"
                     "nm matching <surface> questionnaire | answer <qid> <1-5> | dealbreaker <name> <attr> <pred> <value>\\n"
                     "nm matching <surface> rank <proposer|reviewer> <who> <ids> | capacity <who> <n> | run\\n"
                     "nm matching <surface> roommates <ids> | assign | ttc ... | draft <agents>\\n"
                     "nm matching daily [surface] [n] — same verbs without the surface first"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    matching.add_argument("task", nargs="*", default=[], help="surface and/or verb and arguments")
    matching.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_ledger_237(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: ledger, commerce, marketing, property."""
    for _verb, _help, _desc in (
        ("ledger", "personal finance ledger (nm finance is bank linking)",
         "nm ledger status|log|income|summary|search|budget|insights|"
         "recurring|alerts|goals|digest|import|help"),
        ("commerce", "commerce status, cart recovery, dunning",
         "nm commerce status|cart_stats|cart_funnel|cart_expire|dunning_tick"),
        ("marketing", "marketing: AEO, send engine, briefs, guardrails",
         "nm marketing status|aeo|send|send-queue|brief|content|"
         "guardrails|competitor [tail ...]"),
        ("property", "property: scamcheck, passport, true cost, valuation",
         "nm property status|scamcheck|passport|truecost|value|valuepick "
         "[tail ...]"),
    ):
        _p = sub.add_parser(_verb, aliases=CLI_ALIASES[_verb], help=_help,
                            description=_desc,
                            formatter_class=argparse.RawDescriptionHelpFormatter)
        _p.add_argument("task", nargs="*", default=[],
                        help="verb and arguments")
        _p.add_argument("--json", action="store_true",
                        help="Output as JSON")


def _build_cmd_immune_238(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: immune."""
    immune = sub.add_parser("immune", aliases=CLI_ALIASES["immune"],
        help="defensive immune system (revoke-only, never acquire)",
        description=("nm immune status | scan <text> | antibodies list | add <pattern> <reason> | retire <id> <reason> | test <pattern>\n"
                     "nm immune quarantine <artifact> | disarm <grant-id> | arrest <process-id> [system]\n"
                     "nm immune fever status | start <reason> <seconds> | end\n"
                     "nm immune drift add <tokens> <spawned> <grants> <errors> | report\n"
                     "nm immune casefile list | add <text> | seal <id-prefix>"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    immune.add_argument("task", nargs="*", default=[], help="verb and arguments")
    immune.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_repair_239(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: repair."""
    repair = sub.add_parser("repair", aliases=CLI_ALIASES["repair"],
        help="repair pipeline: sandbox-tested, canaried, gated patch promotion",
        description=("nm repair run --incident <id> --patch <file.diff> [--probe \"<cmd>\"] [--producer <name>]\n"
                     "nm repair approve <run-id> | reject <run-id> [reason] | rollback <run-id> [reason]\n"
                     "nm repair runs [--incident <id>]"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    repair.add_argument("task", nargs="*", default=[], help="verb and arguments")
    repair.add_argument("--incident", type=int, default=None,
                        help="incident id the repair answers (run / runs)")
    repair.add_argument("--patch", default="", help="candidate unified-diff file (run)")
    repair.add_argument("--probe", action="append", default=[],
                        help="canary reproduction command (run; repeatable)")
    repair.add_argument("--producer", default="", help="who authored the candidate (run)")
    repair.add_argument("--repo", default="", help="repository tree (default: NM_REPO_DIR or the install tree)")
    repair.add_argument("--config", default=None, help="config file for snapshot state")
    repair.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_impossible_240(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: impossible."""
    impossible = sub.add_parser("impossible", aliases=CLI_ALIASES["impossible"],
        help="Impossible Made Possible — always-on conceive-and-solve",
        description=("nm impossible solve <problem> [--software] [--fetch-art] | status <id> | attempt <id> | dossier <id> | queue | charter | lattice | examples"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    impossible.add_argument("task", nargs="*", default=[], help="verb and arguments")
    impossible.add_argument("--json", action="store_true", help="Output as JSON")


def _build_cmd_tier0_rollback_241(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: tier0-rollback."""
    p = sub.add_parser("tier0-rollback", aliases=CLI_ALIASES["tier0-rollback"],
        help="Tier0 rollback department: demo, doctor, health, metrics, learning, journal",
        description=("nm tier0-rollback [demo|doctor|health|json|list|recover|history|plan|audit|metrics|learning|specialists|verify-journal|compact-journal]"),
    )
    p.add_argument("studio_args", nargs=argparse.REMAINDER, default=[],
                   help="department action and flags, passed through")


def _build_cmd_museum_failures_242(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: museum-failures."""
    p = sub.add_parser("museum-failures", aliases=CLI_ALIASES["museum-failures"],
        help="Museum failures department: demo, doctor, health, metrics, learning, trend",
        description=("nm museum-failures [demo|doctor|health|json|recent|groups|metrics|trend|alerts|learning|specialists]"),
    )
    p.add_argument("studio_args", nargs=argparse.REMAINDER, default=[],
                   help="department action and flags, passed through")


def _build_cmd_archives_243(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: archives."""
    p = sub.add_parser("archives", aliases=CLI_ALIASES["archives"],
        help="Archives department: demo, doctor, health, metrics, learning, specialists",
        description=("nm archives [demo|doctor|health|json|metrics|learning|specialists]"),
    )
    p.add_argument("studio_args", nargs=argparse.REMAINDER, default=[],
                   help="department action and flags, passed through")


def _build_cmd_verification_244(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: verification."""
    p = sub.add_parser("verification", aliases=CLI_ALIASES["verification"],
        help="Verification department: demo, doctor, health, metrics, learning, gaps, ledger",
        description=("nm verification [demo|doctor|health|json|metrics|learning|specialists|gaps|ledger]"),
    )
    p.add_argument("studio_args", nargs=argparse.REMAINDER, default=[],
                   help="department action and flags, passed through")


def _build_cmd_console_245(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: console."""
    p = sub.add_parser("console", aliases=CLI_ALIASES["console"],
        help="Console department: demo, doctor, health, json, tool-spec",
        description=("nm console [demo|doctor|health|json|tool-spec]"),
    )
    p.add_argument("studio_args", nargs=argparse.REMAINDER, default=[],
                   help="department action and flags, passed through")


def _build_cmd_careers_246(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: careers."""
    p = sub.add_parser("careers", aliases=CLI_ALIASES["careers"],
        help="Careers department: demo, doctor, health, pipeline verbs",
        description=("nm careers [demo|doctor|health|json|board|list|add|move|funnel|reminders|...]"),
    )
    p.add_argument("studio_args", nargs=argparse.REMAINDER, default=[],
                   help="department action and flags, passed through")


def _build_cmd_assets_247(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: assets."""
    p = sub.add_parser("assets", aliases=CLI_ALIASES["assets"],
        help="Assets department: demo, doctor, health, list, due, costs, metrics",
        description=("nm assets [demo|doctor|health|json|list|due|costs|summary|integrity|metrics|learning] [--path PATH]"),
    )
    p.add_argument("studio_args", nargs=argparse.REMAINDER, default=[],
                   help="department action and flags, passed through")


def _build_cmd_retrieval_248(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: retrieval."""
    p = sub.add_parser("retrieval", aliases=CLI_ALIASES["retrieval"],
        help="Retrieval department: demo, doctor, health, spine verbs",
        description=("nm retrieval [demo|doctor|health|json|search|chunk|index_stats|...]"),
    )
    p.add_argument("studio_args", nargs=argparse.REMAINDER, default=[],
                   help="department action and flags, passed through")


def _build_cmd_hijack_guard_249(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: hijack-guard."""
    p = sub.add_parser("hijack-guard", aliases=CLI_ALIASES["hijack-guard"],
        help="Hijack guard: demo, check, health, metrics, learning, qa",
        description=("nm hijack-guard [demo|check|health|metrics|learning|qa]"),
    )
    p.add_argument("studio_args", nargs=argparse.REMAINDER, default=[],
                   help="guard action and flags, passed through")



def _build_cmd_calendar_251(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: calendar."""
    calendar_p = sub.add_parser("calendar", aliases=CLI_ALIASES["calendar"],
        help="owner's personal Google Calendar, read-only "
             "(agenda/search/calendars/get; writes refuse "
             "write gate)",
        description=("nm calendar [status|home]\n"
                     "nm calendar agenda [--days N] "
                     "[--limit N] [--offset N] "
                     "[--calendar-id ID]\n"
                     "nm calendar search QUERY... "
                     "[--days N] [--limit N] [--offset N] "
                     "[--calendar-id ID]\n"
                     "nm calendar calendars\n"
                     "nm calendar get EVENT_ID "
                     "[--calendar-id ID]\n"
                     "nm calendar add|create|update|delete "
                     "... (refuses write gate — read-only)\n"
                     "Personal calendar only (gcalendar): "
                     "chat /calendar is the CONTENT calendar "
                     "and the household shared calendar is "
                     "separate; status names every stack. "
                     "Attendee addresses are never echoed."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    # No argparse choices: unknown and write-shaped actions must
    # reach the handler so they refuse by name (usage /
    # write_gate) identically to the brain and HTTP doors, not
    # as a bare argparse choice error.
    calendar_p.add_argument("calendar_action", nargs="?",
                            default="status",
                            help="status|home|agenda|search|"
                                 "calendars|get")
    calendar_p.add_argument("calendar_rest", nargs="*",
                            default=[],
                            help="search text, or EVENT_ID "
                                 "for get")
    # Strings, not type=int: garbage refuses named in the handler
    # and range refusal stays the composition's bad_input.
    calendar_p.add_argument("--days", default=None,
                            help="agenda/search window 1-31 "
                                 "days (default 7)")
    calendar_p.add_argument("--limit", default=None,
                            help="page size 1-50 "
                                 "(default 20)")
    calendar_p.add_argument("--offset", default=None,
                            help="paging offset (default 0)")
    calendar_p.add_argument("--calendar-id", default=None,
                            help="calendar id (default "
                                 "primary)")
    calendar_p.add_argument("--json", action="store_true",
                            help="Output as JSON")


def _build_cmd_places_252(sub: Any, _shared: dict[str, Any]) -> None:
    """Parser wiring for: places."""
    places_p = sub.add_parser("places", aliases=CLI_ALIASES["places"],
        help="food, hotels and places search over the keyless "
             "OpenStreetMap federation (search only; booking "
             "refuses spend gate)",
        description=("nm places [status|home]\n"
                     "nm places search [query...] [--category "
                     "food|cafe|hotel|grocery|pharmacy|place] "
                     "[--near PLACE] [--limit N] [--offset N]\n"
                     "nm places food|cafe|hotel|grocery|pharmacy|"
                     "place [query...] [--near PLACE]\n"
                     "nm places book|reserve|order ... (refuses "
                     "spend gate — search only)\n"
                     "Live search runs only when owner policy "
                     "NM_MAPS_GEOCODE_FEDERATION permits the "
                     "federation; rating/price/hours/availability "
                     "are unknown from OSM, never invented."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    # No argparse choices: unknown and booking-shaped actions must
    # reach the handler so they refuse by name (usage / spend_gate)
    # identically to the brain and HTTP doors, not as a bare
    # argparse choice error.
    places_p.add_argument("places_action", nargs="?",
                          default="status",
                          help="status|home|search|food|cafe|hotel|"
                               "grocery|pharmacy|place")
    places_p.add_argument("places_rest", nargs="*", default=[],
                          help="search text (query words)")
    places_p.add_argument("--category", default=None,
                          help="food|cafe|hotel|grocery|pharmacy|"
                               "place (aliases collapse)")
    places_p.add_argument("--near", default=None,
                          help="place to search in/near, e.g. "
                               "Lekki (no default city)")
    # Strings, not type=int: garbage refuses named in the handler
    # and range refusal stays the composition's bad_input.
    places_p.add_argument("--limit", default=None,
                          help="page size 1-50 (default 10)")
    places_p.add_argument("--offset", default=None,
                          help="paging offset (default 0)")
    places_p.add_argument("--json", action="store_true",
                          help="Output as JSON")


_CHUNK_BUILDERS: tuple[tuple[tuple[str, ...], Any], ...] = (
    (('doctor',), _build_cmd_doctor_0),
    (('consent',), _build_cmd_consent_1),
    (('bench',), _build_cmd_bench_2),
    (('organs',), _build_cmd_organs_3),
    (('config',), _build_cmd_config_4),
    (('core',), _build_cmd_core_5),
    (('context',), _build_cmd_context_6),
    (('setup',), _build_cmd_setup_7),
    (('brain',), _build_cmd_brain_8),
    (('models',), _build_cmd_models_9),
    (('data',), _build_cmd_data_10),
    (('tools',), _build_cmd_tools_11),
    (('ci',), _build_cmd_ci_12),
    (('memory',), _build_cmd_memory_13),
    (('owner',), _build_cmd_owner_14),
    (('power',), _build_cmd_power_15),
    (('pulse',), _build_cmd_pulse_16),
    (('benchmark',), _build_cmd_benchmark_17),
    (('run',), _build_cmd_run_18),
    (('agent',), _build_cmd_agent_19),
    (('ask',), _build_cmd_ask_20),
    (('backup',), _build_cmd_backup_21),
    (('snapshot',), _build_cmd_snapshot_22),
    (('recover',), _build_cmd_recover_23),
    (('update',), _build_cmd_update_24),
    (('golden',), _build_cmd_golden_25),
    (('missions',), _build_cmd_missions_26),
    (('serve',), _build_cmd_serve_27),
    (('tui',), _build_cmd_tui_28),
    (('stream',), _build_cmd_stream_29),
    (('anime',), _build_cmd_anime_30),
    (('characters',), _build_cmd_characters_31),
    (('shows',), _build_cmd_shows_32),
    (('extensions',), _build_cmd_extensions_33),
    (('publicface',), _build_cmd_publicface_34),
    (('pulses',), _build_cmd_pulses_35),
    (('queue',), _build_cmd_queue_36),
    (('sent',), _build_cmd_sent_37),
    (('commands',), _build_cmd_commands_38),
    (('status',), _build_cmd_status_39),
    (('sysprofile',), _build_cmd_sysprofile_40),
    (('session',), _build_cmd_session_41),
    (('chat',), _build_cmd_chat_42),
    (('mind',), _build_cmd_mind_43),
    (('zip',), _build_cmd_zip_44),
    (('file',), _build_cmd_file_45),
    (('deliver',), _build_cmd_deliver_46),
    (('autonomy',), _build_cmd_autonomy_47),
    (('cognition',), _build_cmd_cognition_48),
    (('why',), _build_cmd_why_49),
    (('agency',), _build_cmd_agency_50),
    (('goal',), _build_cmd_goal_51),
    (('idea',), _build_cmd_idea_52),
    (('goals',), _build_cmd_goals_53),
    (('mission',), _build_cmd_mission_54),
    (('skill',), _build_cmd_skill_55),
    (('control',), _build_cmd_control_56),
    (('mcp',), _build_cmd_mcp_57),
    (('project',), _build_cmd_project_58),
    (('kg',), _build_cmd_kg_59),
    (('simulate',), _build_cmd_simulate_60),
    (('research-loop',), _build_cmd_research_loop_61),
    (('arena-research',), _build_cmd_arena_research_62),
    (('code',), _build_cmd_code_63),
    (('graph',), _build_cmd_graph_64),
    (('fleet',), _build_cmd_fleet_65),
    (('trace',), _build_cmd_trace_66),
    (('prompt',), _build_cmd_prompt_67),
    (('media',), _build_cmd_media_68),
    (('artist',), _build_cmd_artist_69),
    (('trendops',), _build_cmd_trendops_70),
    (('studio',), _build_cmd_studio_71),
    (('account',), _build_cmd_account_72),
    (('captcha',), _build_cmd_captcha_73),
    (('fonts',), _build_cmd_fonts_74),
    (('bet',), _build_cmd_bet_75),
    (('apk',), _build_cmd_apk_76),
    (('braineval',), _build_cmd_braineval_77),
    (('sandbox',), _build_cmd_sandbox_78),
    (('godtier',), _build_cmd_godtier_79),
    (('verify-matrix',), _build_cmd_verify_matrix_80),
    (('deep-eval',), _build_cmd_deep_eval_81),
    (('wiki',), _build_cmd_wiki_82),
    (('recruit',), _build_cmd_recruit_83),
    (('re',), _build_cmd_re_84),
    (('desk',), _build_cmd_desk_85),
    (('health',), _build_cmd_health_86),
    (('household',), _build_cmd_household_87),
    (('family',), _build_cmd_family_88),
    (('iddocs',), _build_cmd_iddocs_89),
    (('life',), _build_cmd_life_90),
    (('people',), _build_cmd_people_91),
    (('prefs',), _build_cmd_prefs_92),
    (('profile',), _build_cmd_profile_93),
    (('decisions',), _build_cmd_decisions_94),
    (('commitments',), _build_cmd_commitments_95),
    (('markets',), _build_cmd_markets_96),
    (('pattern',), _build_cmd_pattern_97),
    (('pump',), _build_cmd_pump_98),
    (('weather',), _build_cmd_weather_99),
    (('scene',), _build_cmd_scene_100),
    (('voice',), _build_cmd_voice_101),
    (('mocap',), _build_cmd_mocap_102),
    (('cloudcam',), _build_cmd_cloudcam_103),
    (('show',), _build_cmd_show_104),
    (('vtuber',), _build_cmd_vtuber_105),
    (('sceneproject',), _build_cmd_sceneproject_106),
    (('facemcap',), _build_cmd_facemcap_107),
    (('facemesh',), _build_cmd_facemesh_108),
    (('g2p',), _build_cmd_g2p_109),
    (('sentence',), _build_cmd_sentence_110),
    (('smarthome',), _build_cmd_smarthome_111),
    (('installed',), _build_cmd_installed_112),
    (('host',), _build_cmd_host_113),
    (('os',), _build_cmd_os_114),
    (('computer',), _build_cmd_computer_115),
    (('game',), _build_cmd_game_116),
    (('camwall',), _build_cmd_camwall_117),
    (('env',), _build_cmd_env_118),
    (('robot',), _build_cmd_robot_119),
    (('inbox',), _build_cmd_inbox_120),
    (('vision',), _build_cmd_vision_121),
    (('imggen',), _build_cmd_imggen_122),
    (('shorts',), _build_cmd_shorts_123),
    (('animato',), _build_cmd_animato_124),
    (('download',), _build_cmd_download_125),
    (('video',), _build_cmd_video_126),
    (('board',), _build_cmd_board_127),
    (('director',), _build_cmd_director_128),
    (('audio',), _build_cmd_audio_129),
    (('room',), _build_cmd_room_130),
    (('briefing',), _build_cmd_briefing_131),
    (('outcomes',), _build_cmd_outcomes_132),
    (('notify',), _build_cmd_notify_133),
    (('offline',), _build_cmd_offline_134),
    (('kinect',), _build_cmd_kinect_135),
    (('hardware',), _build_cmd_hardware_136),
    (('hubserver',), _build_cmd_hubserver_137),
    (('av',), _build_cmd_av_138),
    (('errors',), _build_cmd_errors_139),
    (('heal',), _build_cmd_heal_140),
    (('redteam',), _build_cmd_redteam_141),
    (('airports',), _build_cmd_airports_142),
    (('compute',), _build_cmd_compute_143),
    (('soundtrack',), _build_cmd_soundtrack_144),
    (('evidence',), _build_cmd_evidence_145),
    (('devask',), _build_cmd_devask_146),
    (('explain',), _build_cmd_explain_147),
    (('regex',), _build_cmd_regex_148),
    (('fmt',), _build_cmd_fmt_149),
    (('consensus',), _build_cmd_consensus_150),
    (('papergraph',), _build_cmd_papergraph_151),
    (('visuals',), _build_cmd_visuals_152),
    (('scholar',), _build_cmd_scholar_153),
    (('readpaper',), _build_cmd_readpaper_154),
    (('soundscape',), _build_cmd_soundscape_155),
    (('flight',), _build_cmd_flight_156),
    (('i18n',), _build_cmd_i18n_157),
    (('location',), _build_cmd_location_158),
    (('travel',), _build_cmd_travel_159),
    (('breach',), _build_cmd_breach_160),
    (('scam',), _build_cmd_scam_161),
    (('engage',), _build_cmd_engage_162),
    (('burn',), _build_cmd_burn_163),
    (('focus',), _build_cmd_focus_164),
    (('planning',), _build_cmd_planning_165),
    (('workflow',), _build_cmd_workflow_166),
    (('plan',), _build_cmd_plan_167),
    (('museum',), _build_cmd_museum_168),
    (('community',), _build_cmd_community_169),
    (('groups',), _build_cmd_groups_170),
    (('fed',), _build_cmd_fed_171),
    (('fedban',), _build_cmd_fedban_172),
    (('digest',), _build_cmd_digest_173),
    (('timeline',), _build_cmd_timeline_174),
    (('improve',), _build_cmd_improve_175),
    (('trade',), _build_cmd_trade_176),
    (('proxy',), _build_cmd_proxy_177),
    (('sources',), _build_cmd_sources_178),
    (('maps',), _build_cmd_maps_179),
    (('swarm',), _build_cmd_swarm_180),
    (('book',), _build_cmd_book_181),
    (('books',), _build_cmd_books_182),
    (('hub',), _build_cmd_hub_183),
    (('cipher',), _build_cmd_cipher_184),
    (('osint',), _build_cmd_osint_185),
    (('sec',), _build_cmd_sec_186),
    (('security',), _build_cmd_security_187),
    (('structure',), _build_cmd_structure_188),
    (('money',), _build_cmd_money_189),
    (('arena',), _build_cmd_arena_190),
    (('trial',), _build_cmd_trial_191),
    (('train',), _build_cmd_train_192),
    (('render',), _build_cmd_render_193),
    (('help',), _build_cmd_help_194),
    (('cookies',), _build_cmd_cookies_195),
    (('workspace',), _build_cmd_workspace_196),
    (('reason',), _build_cmd_reason_197),
    (('partner',), _build_cmd_partner_198),
    (('monitor',), _build_cmd_monitor_199),
    (('watch',), _build_cmd_watch_200),
    (('crack',), _build_cmd_crack_201),
    (('decode',), _build_cmd_decode_202),
    (('music',), _build_cmd_music_203),
    (('exec',), _build_cmd_exec_204),
    (('apps',), _build_cmd_apps_205),
    (('build',), _build_cmd_build_206),
    (('webgame',), _build_cmd_webgame_207),
    (('craft',), _build_cmd_craft_208),
    (('connectors',), _build_cmd_connectors_209),
    (('integrations',), _build_cmd_integrations_210),
    (('finance',), _build_cmd_finance_211),
    (('fx',), _build_cmd_fx_212),
    (('native',), _build_cmd_native_213),
    (('cards',), _build_cmd_cards_214),
    (('doc',), _build_cmd_doc_215),
    (('browse',), _build_cmd_browse_216),
    (('repo',), _build_cmd_repo_217),
    (('wisdom',), _build_cmd_wisdom_218),
    (('datasci',), _build_cmd_datasci_219),
    (('plugin',), _build_cmd_plugin_220),
    (('mesh',), _build_cmd_mesh_221),
    (('sync',), _build_cmd_sync_222),
    (('ticket',), _build_cmd_ticket_223),
    (('failures',), _build_cmd_failures_224),
    (('menu',), _build_cmd_menu_225),
    (('search',), _build_cmd_search_226),
    (('trigger',), _build_cmd_trigger_227),
    (('schedule',), _build_cmd_schedule_228),
    (('db',), _build_cmd_db_229),
    (('storage',), _build_cmd_storage_230),
    (('analytics',), _build_cmd_analytics_231),
    (('completion',), _build_cmd_completion_232),
    (('learn',), _build_cmd_learn_233),
    (('legal',), _build_cmd_legal_234),
    (('legacy',), _build_cmd_legacy_235),
    (('matching',), _build_cmd_matching_236),
    (('ledger', 'commerce', 'marketing', 'property'), _build_cmd_ledger_237),
    (('immune',), _build_cmd_immune_238),
    (('repair',), _build_cmd_repair_239),
    (('impossible',), _build_cmd_impossible_240),
    (('tier0-rollback',), _build_cmd_tier0_rollback_241),
    (('museum-failures',), _build_cmd_museum_failures_242),
    (('archives',), _build_cmd_archives_243),
    (('verification',), _build_cmd_verification_244),
    (('console',), _build_cmd_console_245),
    (('careers',), _build_cmd_careers_246),
    (('assets',), _build_cmd_assets_247),
    (('retrieval',), _build_cmd_retrieval_248),
    (('hijack-guard',), _build_cmd_hijack_guard_249),
    (('ladder',), _build_cmd_ladder_250),
    (('calendar',), _build_cmd_calendar_251),
    (('places',), _build_cmd_places_252),
    (('personal-health', 'personal-finance'), _build_cmd_personal_253),
)

_COMMAND_COMPONENT: dict[str, tuple[int, ...]] = {'doctor': [0], 'consent': [1], 'bench': [2], 'organs': [3], 'config': [4], 'core': [5], 'context': [6], 'setup': [7], 'brain': [8], 'models': [9], 'data': [10], 'tools': [11], 'ci': [12], 'memory': [13], 'owner': [14], 'power': [15, 16], 'pulse': [15, 16], 'benchmark': [17], 'run': [18], 'agent': [19], 'ask': [20], 'backup': [21], 'snapshot': [22], 'recover': [23], 'update': [24], 'golden': [25], 'missions': [26], 'serve': [27], 'tui': [28], 'stream': [29], 'anime': [30], 'characters': [31], 'shows': [32], 'extensions': [33], 'publicface': [34], 'pulses': [35], 'queue': [36], 'sent': [37], 'commands': [38], 'status': [39], 'sysprofile': [40], 'session': [41], 'chat': [42], 'mind': [43], 'zip': [44], 'file': [45], 'deliver': [46], 'autonomy': [47], 'cognition': [48], 'why': [49], 'agency': [50], 'goal': [51], 'idea': [52], 'goals': [53], 'mission': [54], 'skill': [55], 'control': [56], 'mcp': [57], 'project': [58], 'kg': [59], 'simulate': [60], 'research-loop': [61], 'arena-research': [62], 'code': [63], 'graph': [64], 'fleet': [65], 'trace': [66], 'prompt': [67], 'media': [68], 'artist': [69], 'trendops': [70], 'studio': [71, 72], 'account': [71, 72], 'captcha': [73], 'fonts': [74], 'bet': [75], 'apk': [76, 84], 're': [76, 84], 'braineval': [77, 78], 'sandbox': [77, 78], 'godtier': [79], 'verify-matrix': [80], 'deep-eval': [81], 'wiki': [82], 'recruit': [83], 'desk': [85], 'health': [86], 'household': [87], 'family': [88], 'iddocs': [89], 'life': [90], 'people': [91], 'prefs': [92], 'profile': [93], 'decisions': [94], 'commitments': [95], 'markets': [96], 'pattern': [97], 'pump': [98], 'weather': [99], 'scene': [100], 'voice': [101], 'mocap': [102, 103], 'cloudcam': [102, 103], 'show': [104], 'vtuber': [105], 'sceneproject': [106], 'facemcap': [107], 'facemesh': [108], 'g2p': [109], 'sentence': [110], 'smarthome': [111], 'installed': [112], 'host': [113], 'os': [114], 'computer': [115], 'game': [116], 'camwall': [117], 'env': [118], 'robot': [119], 'inbox': [120], 'vision': [121], 'imggen': [122], 'shorts': [123], 'animato': [124], 'download': [125], 'video': [126], 'board': [127], 'director': [128], 'audio': [129], 'room': [130, 174], 'timeline': [130, 174], 'briefing': [131], 'outcomes': [132], 'notify': [133], 'offline': [134], 'kinect': [135], 'hardware': [136], 'hubserver': [137], 'av': [138], 'errors': [139], 'heal': [140], 'redteam': [141], 'airports': [142], 'compute': [143], 'soundtrack': [144], 'evidence': [145], 'devask': [146], 'explain': [147], 'regex': [148], 'fmt': [149], 'consensus': [150], 'papergraph': [151], 'visuals': [152], 'scholar': [153], 'readpaper': [154], 'soundscape': [155], 'flight': [156], 'i18n': [157], 'location': [158], 'travel': [159], 'breach': [160], 'scam': [161], 'engage': [162], 'burn': [163], 'focus': [164], 'planning': [165], 'workflow': [166], 'plan': [167], 'museum': [168], 'community': [169], 'groups': [170], 'fed': [171], 'fedban': [172], 'digest': [173], 'improve': [175], 'trade': [176], 'proxy': [177], 'sources': [178], 'maps': [179], 'swarm': [180], 'book': [181], 'books': [182], 'hub': [183], 'cipher': [184], 'osint': [185], 'sec': [186], 'security': [187], 'structure': [188, 189], 'money': [188, 189], 'arena': [190], 'trial': [191], 'train': [192], 'render': [193], 'help': [194], 'cookies': [195], 'workspace': [196], 'reason': [197], 'partner': [198], 'monitor': [199], 'watch': [200], 'crack': [201], 'decode': [202], 'music': [203], 'exec': [204], 'apps': [205], 'build': [206], 'webgame': [207], 'craft': [208], 'connectors': [209], 'integrations': [210], 'finance': [211], 'fx': [212], 'native': [213], 'cards': [214], 'doc': [215], 'browse': [216], 'repo': [217], 'wisdom': [218], 'datasci': [219], 'plugin': [220], 'mesh': [221], 'sync': [222], 'ticket': [223], 'failures': [224], 'menu': [225], 'search': [226], 'trigger': [227], 'schedule': [228], 'db': [229], 'storage': [230], 'analytics': [231], 'completion': [232], 'learn': [233], 'legal': [234], 'legacy': [235], 'matching': [236], 'ledger': [237], 'commerce': [237], 'marketing': [237], 'property': [237], 'immune': [238], 'repair': [239], 'impossible': [240], 'tier0-rollback': [241], 'museum-failures': [242], 'archives': [243], 'verification': [244], 'console': [245], 'careers': [246], 'assets': [247], 'retrieval': [248], 'hijack-guard': [249], 'ladder': [250], 'calendar': [251], 'places': [252], 'personal-health': [253], 'personal-finance': [253]}


# ── lazy-tree infrastructure ──────────────────────────────────────────

_ALIAS_TO_COMMAND: dict[str, str] = {
    alias: name
    for name, aliases, _help in _COMMAND_INDEX
    for alias in (name, *aliases)
}


def command_index() -> tuple[tuple[str, tuple[str, ...], str], ...]:
    """(command, aliases, help) for every top-level command, in order.

    The cheap census: no subparser tree is built to answer this.
    """
    return _COMMAND_INDEX


def _base_parser() -> tuple[argparse.ArgumentParser, Any]:
    """Top-level parser + subparsers action, global options only."""
    parser = argparse.ArgumentParser(
        prog="nm", description="NoMorals Core — self-hosted multi-agent AI substrate.",
        epilog=("exit codes: 0 ok · 1 command failed · 2 usage error · "
                "130 interrupted"),
    )
    parser.add_argument("--version", action="version", version=f"nomorals {__version__}")
    parser.add_argument("--config", help="path to a TOML config file")
    parser.add_argument("--log-level", default=None,
                        help="log level (default: log.level from config)")
    parser.add_argument("--json", action="store_true", help="emit JSON instead of prose")
    parser.add_argument("--no-color", action="store_true",
                        help="disable colored/styled output (also: NO_COLOR=1)")
    sub = parser.add_subparsers(dest="command", required=True)
    return parser, sub


def _parser() -> argparse.ArgumentParser:
    """The full argparse tree: every command builder, in order.

    Census surfaces (meta, completion, help-sync) use this; the boot
    path uses :func:`parse_cli_args`, which materialises only the
    chosen command.  Both produce identical parses.
    """
    parser, sub = _base_parser()
    shared: dict[str, Any] = {}
    for _cmds, builder in _CHUNK_BUILDERS:
        builder(sub, shared)
    # Every subparser re-declares --json (store_true, default
    # False); argparse applies that default when the subparser is
    # entered, clobbering a global ``nm --json <command>`` parsed
    # before it. SUPPRESS defaults on every non-root --json make
    # the full tree agree with the boot path's global-json rule:
    # global or command-level --json both land True, neither
    # leaves the root default False.
    stack = [parser]
    seen: set[int] = set()
    while stack:
        current = stack.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        for action in current._actions:
            if current is not parser and action.dest == "json":
                action.default = argparse.SUPPRESS
            choices = getattr(action, "choices", None)
            if isinstance(choices, dict):
                stack.extend(
                    v for v in choices.values()
                    if isinstance(v, argparse.ArgumentParser))
    return parser


def _shallow_parser() -> argparse.ArgumentParser:
    """Index-only parser: identical top-level help / version / unknown
    -command error to the full tree, at a fraction of the build cost.
    Placeholders carry name+aliases+help and no arguments — never
    used to parse a real command's arguments."""
    parser, sub = _base_parser()
    for name, aliases, help_text in _COMMAND_INDEX:
        sub.add_parser(name, aliases=list(aliases), help=help_text)
    return parser


def _lazy_parser(command: str) -> argparse.ArgumentParser:
    """Shallow placeholders + the chosen command's real builder(s).

    Interleaved sibling builders (a later chunk adding subcommands
    to an earlier command) materialise together as one component, in
    original order, sharing the cross-chunk namespace exactly as the
    monolith did.
    """
    parser, sub = _base_parser()
    placeholders: dict[str, Any] = {}
    for name, aliases, help_text in _COMMAND_INDEX:
        placeholders[name] = sub.add_parser(
            name, aliases=list(aliases), help=help_text)
    component = _COMMAND_COMPONENT[command]
    materialised = {cmd for i in component
                    for cmd in _CHUNK_BUILDERS[i][0]}
    # Remove placeholders the real builders will replace, so help /
    # choice listings never show a command twice.
    sub._choices_actions = [  # noqa: SLF001 - argparse internals
        action for action in sub._choices_actions  # noqa: SLF001
        if action.dest not in materialised]
    for name in materialised:
        placeholder = placeholders[name]
        for key in [k for k, v in sub.choices.items()
                    if v is placeholder]:
            del sub.choices[key]
    shared: dict[str, Any] = {}
    for i in component:
        _CHUNK_BUILDERS[i][1](sub, shared)
    # Restore index order (materialised commands were re-added last):
    # usage/error choice listings and help order must match the full
    # tree byte for byte.
    sub.choices = {
        key: sub.choices[key]
        for name, aliases, _help in _COMMAND_INDEX
        for key in (name, *aliases)}
    actions = {action.dest: action
               for action in sub._choices_actions}  # noqa: SLF001
    sub._choices_actions = [  # noqa: SLF001
        actions[name] for name, _aliases, _help in _COMMAND_INDEX]
    return parser


# Global options that may precede the command token.  argparse's
# allow_abbrev makes unambiguous prefixes legal (--vers, --jso, …);
# every global has a distinct first letter, so prefix matching is
# exact.  Anything the scan cannot classify falls back to the full
# tree, whose error text is then definitionally identical.
_GLOBAL_VALUE_OPTS = ("--config", "--log-level")
_GLOBAL_FLAG_OPTS = ("--help", "--version", "--json", "--no-color")
_GLOBAL_OPTS = _GLOBAL_VALUE_OPTS + _GLOBAL_FLAG_OPTS


def _match_global(token: str) -> str | None:
    name = token.split("=", 1)[0]
    if name in _GLOBAL_OPTS:
        return name
    matches = [opt for opt in _GLOBAL_OPTS if opt.startswith(name)]
    return matches[0] if len(matches) == 1 and len(name) > 2 else None


def _scan_command(argv: Sequence[str]) -> str | None:
    """The canonical command token in ``argv``, or None when the
    shallow parser should handle it (help/version/no command/unknown
    command) — or the sentinel ``""`` when only the full tree can
    classify it (unknown global flag, ``--``, …)."""
    i = 0
    while i < len(argv):
        token = str(argv[i])
        if token in ("-h", "--help") or _match_global(token) in (
                "--help", "--version"):
            return None  # shallow prints identical help/version
        if token.startswith("--"):
            matched = _match_global(token)
            if matched is None:
                return ""
            if matched in _GLOBAL_VALUE_OPTS and "=" not in token:
                i += 2  # option + its value
                continue
            i += 1
            continue
        if token.startswith("-") and token != "-":
            return ""  # unknown short flag: full tree errors
        # First positional token is the command (known or unknown).
        return _ALIAS_TO_COMMAND.get(token)
    return None


# ── parser cache (console / dispatch_many boot speed) ───────────────
# Building 252 placeholder subparsers costs ~20-30ms; parsing with a
# built parser costs ~0.04ms.  A one-shot `nm` process parses once
# (cache is neutral there), but the GodConsole / dispatch_many /
# chat bridge parse repeatedly in one process — rebuilding the tree
# per command was the queue.  Parsers are cached per command and
# parse under a lock (argparse is not documented thread-safe; the
# lock is held for the ~0.04ms parse, never for handler execution,
# so parallel dispatch still flies).  Mutable namespace defaults
# (task=[] etc.) are copied on return so a handler mutating
# args.task cannot pollute the cached parser's default for the
# next parse — the exact bug naive parser reuse introduces.
_PARSER_CACHE: dict[str, argparse.ArgumentParser] = {}
_PARSER_CACHE_LOCK = threading.RLock()


def _cached_parser(command: str | None) -> argparse.ArgumentParser:
    key = command or "__shallow__"
    with _PARSER_CACHE_LOCK:
        parser = _PARSER_CACHE.get(key)
        if parser is None:
            parser = (_shallow_parser() if command is None
                      else _lazy_parser(command))
            _PARSER_CACHE[key] = parser
        return parser


def _parse_cached(command: str | None,
                  args: list[str]) -> argparse.Namespace:
    parser = _cached_parser(command)
    with _PARSER_CACHE_LOCK:
        namespace = parser.parse_args(args)
    for name, value in list(vars(namespace).items()):
        if isinstance(value, (list, dict, set)):
            setattr(namespace, name, copy.copy(value))
    return namespace


def _global_json_requested(args: Sequence[str]) -> bool:
    """``nm --json <command>``: the global flag precedes the
    command token. Every subparser re-declares ``--json`` with
    default False, which clobbered the global value during the
    parse (wave-36 queue: ``--json doctor`` printed prose)."""
    i = 0
    while i < len(args):
        token = args[i]
        if not token.startswith("--"):
            return False  # the command token: globals end here
        matched = _match_global(token)
        if matched is None:
            return False
        if matched == "--json":
            return True
        if matched in _GLOBAL_VALUE_OPTS and "=" not in token:
            i += 1  # skip the option's value too
        i += 1
    return False


def parse_cli_args(argv: Sequence[str] | None = None
                   ) -> argparse.Namespace:
    """Parse ``nm`` arguments on the fast boot path.

    Help/version/unknown/no-command go through the shallow index
    parser; a known command materialises only its own builder
    component.  Namespace, help text, error text and exit codes are
    identical to ``_parser().parse_args(argv)`` (proven in tests);
    only the build cost changes.  No command or capability is
    removed — the full tree remains one ``_parser()`` call away.
    """
    args = list(sys.argv[1:] if argv is None else argv)
    command = _scan_command(args)
    if command == "":
        namespace = _parser().parse_args(args)
    else:
        namespace = _parse_cached(command, args)
    if _global_json_requested(args):
        namespace.json = True
    return namespace
