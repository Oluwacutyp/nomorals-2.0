"""What the user does most → arena topic weights.

A lightweight activity log plus an interest profiler. Signals:

* **arena digest history** — categories the arena already researched
  (the owner kept the loop running on them).
* **custom topics** — owner-added topics, keyword-matched to categories.
* **recent searches** — ``SearchEngine.history()`` queries, keyword-matched.
* **goals** — goal titles, keyword-matched.
* **command usage** — ``record("command", "<verb>")`` calls from the
  control dispatcher; arena/game-adjacent verbs count double.

``interest_profile()`` returns ``{category: weight}`` — base 1.0,
boosted by the signals above. The topic sampler in ``topics.py``
consumes it. Everything degrades gracefully when a signal is missing.
"""

from __future__ import annotations

import re
import time
from contextlib import nullcontext as _nullcontext
from typing import Any

from ...storage.kv import KVStore
from .failures import record_failure

__all__ = [
    "CATEGORY_KEYWORDS",
    "interest_profile",
    "match_category",
    "record",
    "recent_commands",
]

# Keyword → category hints. Kept broad on purpose: a search for
# "postgres indexes" should nudge the data category, "rust borrow
# checker" the languages one.
CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "web": ("http", "cdn", "browser", "frontend", "websocket", "website",
            "web ", "css", "javascript", "react", "ssr", "edge"),
    "security": ("security", "hack", "exploit", "malware", "phish",
                 "vulnerab", "mfa", "pentest", "rootkit", "sandbox"),
    "networking": ("network", "bgp", "dns", "tcp", "quic", "routing",
                   "wifi", "5g", "latency", "packet"),
    "data": ("database", "postgres", "sql", "kafka", "vector db",
             "data ", "etl", "parquet", "redis", "index"),
    "ai": ("ai", "llm", "gpt", "model", "training", "inference",
           "diffusion", "rag", "agent", "token", "prompt"),
    "automation": ("ci", "cd", "pipeline", "deploy", "terraform",
                   "kubernetes", "k8s", "cron", "sre", "devops"),
    "systems": ("linux", "kernel", "container", "docker", "process",
                "memory", "concurrency", "unix"),
    "history": ("history", "retro", "1980", "1990", "mainframe",
                "usenet", "vintage"),
    "crypto": ("crypto", "bitcoin", "blockchain", "ethereum", "defi",
               "wallet", "zk", "zero knowledge", "smart contract", "web3"),
    "mobile": ("mobile", "ios", "android", "iphone", "app ", "flutter",
               "push notification"),
    "devtools": ("ide", "vscode", "debug", "lsp", "build", "cli",
                 "git", "package", "compiler"),
    "os": ("windows", "macos", "boot", "filesystem", "kernel",
           "operating system"),
    "hardware": ("cpu", "gpu", "ram", "ssd", "chip", "raspberry",
                 "server", "datacenter", "nvidia"),
    "languages": ("rust", "python", "go ", "golang", "typescript",
                  "javascript", "java ", "c++", "zig", "erlang",
                  "programming language"),
    "systems_design": ("system design", "systems design", "architecture",
                       "scalability", "tradeoff", "trade-off",
                       "capacity planning", "microservice", "monolith"),
    "distributed": ("distributed", "consensus", "raft", "paxos",
                    "replication", "partition", "quorum", "gossip"),
    "concurrency": ("concurrency", "parallel", "thread", "lock",
                    "mutex", "race condition", "deadlock", "async"),
    "databases": ("database", "postgres", "mysql", "sqlite", "mongodb",
                  "cassandra", "indexing", "query plan", "transaction",
                  "acid"),
    "compilers": ("compiler", "compilers", "lexer", "parser", "ast",
                  "codegen", "bytecode", "optimization"),
    "runtimes": ("runtime", "interpreter", "jit", "garbage collection",
                 "event loop", "scheduler", "bytecode"),
    "packaging": ("packaging", "package manager", "wheel", "npm", "pypi",
                  "cargo", "docker image", "container image"),
    "web_fullstack": ("fullstack", "full-stack", "frontend", "backend",
                      "ssr", "next.js", "django", "web app", "api"),
    "apis": ("api", "rest", "graphql", "grpc", "openapi", "swagger",
             "webhook", "endpoint", "sdk"),
    "auth": ("auth", "authentication", "oauth", "jwt", "sso", "mfa",
             "passwordless", "session"),
    "realtime": ("realtime", "real-time", "websocket", "sse",
                 "streaming", "live update", "pubsub", "push"),
    "termux": ("termux", "android terminal", "proot", "phone",
               "mobile shell", "on-device", "offline"),
    "performance": ("performance", "perf", "benchmark", "profiling",
                    "latency", "throughput", "optimization",
                    "bottleneck"),
    "memory": ("memory", "ram", "heap", "stack", "leak", "oom",
               "allocator", "cache"),
    "security_eng": ("security engineering", "hardening", "threat",
                     "vulnerability", "exploit", "sandbox",
                     "defense in depth", "least privilege"),
    "threat_modeling": ("threat model", "threat modeling",
                        "attack surface", "attacker", "adversary",
                        "stride", "risk assessment"),
    "secure_defaults": ("secure default", "secure defaults",
                        "default deny", "encryption", "tls", "https",
                        "secrets", "key management"),
    "ml_ops": ("mlops", "ml ops", "model serving", "inference",
               "deployment", "feature store", "pipeline",
               "monitoring"),
    "evals": ("eval", "evals", "evaluation", "benchmark",
              "leaderboard", "metric", "ground truth", "human eval"),
    "finetune": ("finetune", "fine-tune", "fine-tuning", "lora",
                 "qlora", "training", "checkpoint", "dataset"),
    "rag": ("rag", "retrieval", "embedding", "vector", "chunking",
            "rerank", "knowledge base"),
    "agents": ("agent", "agents", "tool calling", "function calling",
               "planner", "autonomous", "multi-agent",
               "orchestration"),
    "ux_chat": ("chat ux", "chatbot", "conversation", "dialogue",
                "prompt", "persona", "tone", "ui"),
    "latency": ("latency", "p99", "p95", "tail latency", "round trip",
                "rtt", "cold start", "jitter"),
    "routing": ("routing", "router", "load balancer", "gateway",
                "proxy", "service mesh", "traffic", "failover"),
    "media_pipelines": ("media pipeline", "ffmpeg", "transcode",
                        "encoding", "video", "audio",
                        "image processing", "thumbnail"),
    "ocr": ("ocr", "optical character", "text extraction",
            "tesseract", "document", "scan", "handwriting"),
    "vision_edit": ("image edit", "image editing", "inpainting",
                    "upscale", "style transfer", "diffusion", "photo",
                    "render"),
    "research_methods": ("research", "methodology", "literature",
                         "paper", "citation", "experiment",
                         "hypothesis", "survey"),
    "source_trust": ("source", "trust", "credibility",
                     "primary source", "verification", "fact check",
                     "bias", "provenance"),
    "distillation": ("distillation", "distill", "teacher model",
                     "student model", "compression", "quantization",
                     "pruning", "small model"),
}

# Control verbs that smell like a category interest (verb → category).
VERB_CATEGORY: dict[str, str] = {
    "search": "web", "investigate": "security", "monitor": "automation",
    "structure": "data", "decode": "security", "cipher": "crypto",
    "music": "mobile", "play": "mobile", "arena": "ai", "game": "ai",
    "briefing": "automation", "watch": "automation", "room": "devtools",
    "code": "devtools", "vision": "ai", "media": "mobile",
    "benchmark": "performance", "profile": "performance",
    "finetune": "finetune", "evaluate": "evals", "route": "routing",
    "distill": "distillation",
}


_TABLE_SQL = (
    "CREATE TABLE IF NOT EXISTS arena_activity "
    "(ts REAL, kind TEXT, detail TEXT)")
_INDEX_SQL = (
    "CREATE INDEX IF NOT EXISTS idx_arena_activity_ts "
    "ON arena_activity (ts)")

# Dbs whose DDLs have already been handed to the write agents.
# Keyed by id(db) WITH a weakref finalizer: a bare id set leaks
# across db lifetimes — a freed db's id is reused by the next
# Database, whose table DDL then never runs and every INSERT
# silently dies in the write agent (recent_commands empty).
_ensured_dbs: set[int] = set()


def _mark_ensured(db: Any) -> None:
    key = id(db)
    _ensured_dbs.add(key)
    try:
        import weakref

        weakref.finalize(db, _ensured_dbs.discard, key)
    except TypeError:
        pass  # non-weakref-able fake: id pin is the best available


def _ensure_table(db: Any) -> bool:
    """Hand the activity table's DDLs to the write agents, once.

    Fire-and-forget: the DDLs used to run inside a synchronous
    transaction on EVERY record() call, so a held writer made a
    control command (and any message routed through the control
    path, like a game move typed after its table finished) burn
    the full 30s write-lock timeout here — despite record()'s
    own contract ("never blocks the caller"). The actor applies
    jobs FIFO, so an INSERT submitted after the DDLs lands once
    the table exists.
    """
    if db is None:
        return False
    key = id(db)
    if key in _ensured_dbs:
        return True
    submit = getattr(db, "submit", None)
    if callable(submit):
        try:
            submit(_TABLE_SQL)
            submit(_INDEX_SQL)
        except Exception as exc:  # noqa: BLE001
            record_failure("activity._ensure_table", exc)
            return False
        _mark_ensured(db)
        return True
    try:
        _wt = getattr(db, "write_timeout", None)
        _ctx = _wt(0.5) if callable(_wt) else _nullcontext()
        with _ctx:
            db.execute(_TABLE_SQL)
            db.execute(_INDEX_SQL)
        _mark_ensured(db)
        return True
    except Exception as exc:  # noqa: BLE001
        record_failure("activity._ensure_table", exc)
        return False


def record(db: Any, kind: str, detail: str = "") -> None:
    """Log one activity event. Never raises, never blocks the caller.

    The INSERT is fire-and-forget (the write agents applies it
    FIFO behind the DDLs above), so a held writer never holds a
    command's reply for it.
    """
    if not _ensure_table(db):
        return
    submit = getattr(db, "submit", None)
    if callable(submit):
        try:
            submit(
                "INSERT INTO arena_activity (ts, kind, detail) VALUES (?, ?, ?)",
                (time.time(), str(kind)[:40], str(detail)[:300]),
            )
        except Exception as exc:  # noqa: BLE001
            record_failure("activity.record", exc)
        return
    try:
        _wt = getattr(db, "write_timeout", None)
        _ctx = _wt(0.5) if callable(_wt) else _nullcontext()
        with _ctx:
            db.execute(
                "INSERT INTO arena_activity (ts, kind, detail) VALUES (?, ?, ?)",
                (time.time(), str(kind)[:40], str(detail)[:300]),
            )
    except Exception as exc:  # noqa: BLE001
        record_failure("activity.record", exc)


def recent_commands(db: Any, limit: int = 200) -> list[str]:
    """Most recent recorded control verbs, newest first.

    Read-your-writes: record() is fire-and-forget through the
    write agents, so drain (bounded) before reading or a just-
    recorded command is invisible under load."""
    if db is None:
        return []
    drain = getattr(db, "drain", None)
    if callable(drain):
        try:
            drain(timeout=2.0)
        except Exception as exc:  # noqa: BLE001
            record_failure("activity.recent_commands.drain", exc)
    try:
        rows = db.query(
            "SELECT detail FROM arena_activity WHERE kind = 'command' "
            "ORDER BY ts DESC LIMIT ?", (max(1, min(int(limit), 2000)),))
        return [str(r.get("detail", "")) for r in rows]
    except Exception as exc:  # noqa: BLE001
        record_failure("activity.recent_commands", exc)
        return []


def match_category(text: str) -> str | None:
    """Best-guess category for free text, or None.

    Keywords match on word boundaries, so "ram" doesn't fire on
    "programming" and "go" doesn't fire on "golang".
    """
    lowered = text.lower()
    best: str | None = None
    best_hits = 0
    for cat, keywords in CATEGORY_KEYWORDS.items():
        hits = 0
        for kw in keywords:
            kw = kw.strip().lower()
            if not kw:
                continue
            if re.search(r"(?<![a-z0-9])" + re.escape(kw) + r"(?![a-z0-9])",
                         lowered):
                hits += 1
        if hits > best_hits:
            best_hits = hits
            best = cat
    return best


def _bump(scores: dict[str, float], category: str | None, amount: float) -> None:
    if category:
        scores[category] = scores.get(category, 0.0) + amount


def interest_profile(db: Any = None,
                     search_queries: list[str] | None = None,
                     goal_texts: list[str] | None = None) -> dict[str, float]:
    """Build ``{category: weight}`` from every available signal.

    Base weight is 1.0 everywhere; signals add on top (capped per
    signal so no single source dominates). Missing signals are
    skipped silently.
    """
    from .topics import CATEGORIES

    scores: dict[str, float] = {c: 1.0 for c in CATEGORIES}

    # 1. arena digest history — what the loop already researched.
    if db is not None:
        try:
            rows = db.query(
                "SELECT category, COUNT(*) AS n FROM arena_knowledge "
                "GROUP BY category")
            for row in rows:
                cat = str(row.get("category", ""))
                if cat in scores:
                    scores[cat] += min(float(row.get("n", 0)) * 0.4, 3.0)
        except Exception as exc:  # noqa: BLE001
            record_failure("activity.interest_profile.history", exc)
        # 2. custom topics — explicit owner interest.
        try:
            data = KVStore(db).get("arena.custom_topics")
            if data:
                topics = data.get("topics", [])
                for t in topics[:50]:
                    _bump(scores, match_category(str(t)), 1.0)
        except Exception as exc:  # noqa: BLE001
            record_failure("activity.interest_profile.custom_topics", exc)
        # 3. command usage — what the owner actually runs.
        try:
            for verb in recent_commands(db, 300):
                _bump(scores, VERB_CATEGORY.get(verb), 0.15)
        except Exception as exc:  # noqa: BLE001
            record_failure("activity.interest_profile.commands", exc)

    # 4. recent searches — strongest topical signal.
    for q in (search_queries or [])[:60]:
        _bump(scores, match_category(q), 0.6)

    # 5. goals — durable interests.
    for g in (goal_texts or [])[:40]:
        _bump(scores, match_category(g), 0.8)

    # Hard cap so one obsession can't starve the other 13 categories.
    return {c: min(w, 6.0) for c, w in scores.items()}
