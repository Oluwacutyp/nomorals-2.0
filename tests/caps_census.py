"""The one pinned caps census — registry totals + per-area counts.

Before wave 16 this pin was copy-pasted into 18
``tests/test_caps_slice*.py`` files (identical EXPECTED_AREAS dicts
plus 1015/265/284 totals in every file), so four caps added by later
lanes drifted all 18 pins red at once and no single edit could
re-pin them. Same ruling as ``tests/registry_census.py``: a census
move is a one-file edit here, with the accounting below.

Re-pinned wave 16 (2026-12-23, base a8fe1d6d), measured live via
``nomorals.tools.core_surfaces.caps_data()`` in an isolated venv:
1015 -> 1019 caps, unlimited 265 -> 266, protective 284 unchanged.
The +4, by area: context 11 -> 13 (NM_CONTEXT_BUDGET_TOKENS,
NM_CONTEXT_WORKERS — the latter default 0, hence unlimited +1),
wiki 1 -> 2 (NM_WIKI_AUDIT_MAX), workspace 8 -> 9
(NM_INBOX_SWEEP_WORKERS). No cap was removed or re-defaulted;
``caps_data()["unavailable"]`` is empty.

Re-pinned wave 27 (2026-12-23, base cbb6ab22), measured live the
same way: 1019 -> 1021 caps, unlimited 266 and protective 284
unchanged. The +2, both social 61 -> 63, landed wave 17 with the
pending-input prompt store (``social/chat/control.py``):
NM_SOCIAL_CONTROL_PENDING_INPUT_TTL_S (default 300) and
NM_SOCIAL_CONTROL_PENDING_INPUT_MAX (default 1024) — finite,
non-protective defaults (0 is each one's unlimited opt-in, not its
default), hence neither subtotal moves. This was the wave-26 suite
queue's census item, held for the integrator then; no cap was
removed or re-defaulted, ``unavailable`` still empty. If a parallel
wave-27 lane adds caps, the integrator re-pins once more from the
live measurement — the accounting rule does not change.

Re-pinned Golden Swing focus 3 (2026-12-24, base 8eb91c2f),
measured live the same way: 1021 -> 1027 caps, unlimited 266
unchanged, protective 284 -> 288. The +6, by area: agents 137 ->
141 (NM_AGENTS_EXECUTION_FRICTION_LIMIT 0.10 and
NM_AGENTS_EXECUTION_MAX_DRAWDOWN_PCT 15.0, both protective;
NM_AGENTS_JUDGMENT_MAX_TARGET_R 3.0 and
NM_AGENTS_JUDGMENT_MIN_TARGET_R 0.25, both non-protective),
finance 15 -> 16 (NM_FINANCE_FEED_MAX_WORKERS 32, protective),
tools 44 -> 45 (NM_TOOLS_TRADING_ERROR_BUDGET 3, protective).
All six keep their old numbers as defaults (0 is each one's
unlimited/disabled opt-in, not its default), hence unlimited is
unchanged. No cap was removed or re-defaulted, ``unavailable``
still empty.

Re-pinned wave 59 (2026-12-24, base 7be87464): 1027 -> 1028,
unlimited 266 -> 267 (connectors 16 -> 17:
NM_CONNECTORS_MAX_ACCOUNTS_PER_SERVICE, default 0 = unlimited;
owner cap replacing the one-account-per-service refusal).

Re-pinned wave 74 (2026-12-25, base 9d6bf8ab): 1028 -> 1030,
unlimited 267 -> 269 (core 42 -> 44: NM_CORE_INTAKE_MAX_BYTES/
MAX_DEPTH, wave-62 intake caps finally in CAP_OWNER_MODULES so
registry is import-order independent; both default 0).

Re-pinned fade lane (2026-12-28, base 72dcb26d): 1030 -> 1031
(social 63 -> 64: NM_SOCIAL_FADE_MAX_SECONDS, default 172800,
finite non-protective; 0 is its unlimited opt-in).  Measured
live count reads 1029 in this tree because
nomorals.impossible.library fails to import on the base
(constants name missing), hiding its 2 impossible caps —
pre-existing, not this lane; the pin counts the registry as
declared.
"""

from __future__ import annotations

CAPS_TOTAL = 1031
CAPS_UNLIMITED = 269
CAPS_PROTECTIVE = 288

EXPECTED_AREAS = {
    "accounts": 3, "adaptive": 2, "agents": 141, "anime": 2,
    "api": 5, "archive": 2, "archives": 2, "arena": 7,
    "audio": 10, "autonomy": 1, "books": 33, "browser": 30,
    "characters": 5, "chat-jobs": 1, "cmdline": 2, "codews": 10,
    "cognition": 2, "commerce": 12, "commitments": 1, "community": 7,
    "computer": 1, "connectors": 17, "console": 1, "context": 13,
    "core": 44, "craftlibs": 32, "decisions": 1, "decoder": 2,
    "documents": 11, "execbox": 1, "failure": 1, "family": 2,
    "finance": 16, "focus": 1, "games": 36, "goals": 2,
    "heal": 1, "health": 9, "household": 2, "hub": 4,
    "identity": 1, "immune": 5, "impossible": 2, "learn": 2,
    "legal": 4, "life": 1, "llm": 4, "maps": 11,
    "marketing": 8, "media": 152, "memory": 10, "mesh": 1,
    "missions": 3, "museum": 3, "music": 3, "music_sources": 2,
    "native": 1, "novel": 4, "partner": 3, "people": 2,
    "planning": 4, "plugins": 2, "power": 1, "preferences": 3,
    "prompt": 4, "property": 7, "relay": 4, "research": 14,
    "resource": 1, "retrieval": 2, "scam": 3, "scheduler": 8,
    "search": 7, "security": 16, "shows": 5, "skill": 9,
    "social": 64, "specialist": 1, "storage": 11, "stream": 2,
    "studio": 15, "sync": 14, "ta": 2, "tools": 45,
    "train": 6, "training": 2, "travel": 7, "triage": 1,
    "trigger": 26, "tui": 2, "vision": 1, "visuals": 16,
    "voice": 16, "webgames": 1, "wiki": 2, "wisdom": 1,
    "workspace": 9,
}
