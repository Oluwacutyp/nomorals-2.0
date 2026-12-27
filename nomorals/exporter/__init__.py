"""Account-history export into the training pipeline.

The live-use collector (``nomorals/training/collect.py``) only sees the
conversations the companion herself had.  The owner's own account
history — their Telegram account, read through the saved userbot
session — is a much larger corpus of *how they talk and the world they
live in*.  This module harvests it, PII-scrubs it exactly like the
collector does, and registers it as a durable training dataset so
``python -m nomorals train --run --dataset <id>`` can fine-tune on it.

What the pipeline learns from it: the owner's own replies become the
``assistant`` turns, so the model's voice material shifts toward the
owner's phrasing, rhythms, and references — personalization toward the
people who share the relationship.  That is the intended effect; the
dataset is removable (unregister it or simply stop passing its id), and
nothing exported is ever sent back out to any chat platform.

Privacy rules (same contract as the collector, enforced here too):
  * every turn passes through ``scrub_pii`` (numbers, emails, urls,
    addresses, currency) before it is persisted;
  * near-duplicate conversations are dropped by the simhash dedup;
  * the corpus is written only under the local training directory and
    referenced by dataset id — it is never uploaded anywhere.
The corporation around these verbs — pipeline lanes, export
ledger/checkpoints, format converters, validation/QA, metrics,
health, department learning (success AND failure) and the
standalone proof — lives in ``nomorals.exporter.department``
(``python -m nomorals.exporter demo|doctor|health|json``).  This
package ``__init__`` keeps the original module surface exactly:
``from nomorals.exporter import export_telegram`` and the tool
``register`` hook are unchanged.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from ..core.logging_setup import get_logger
from ..training.collect import _example_simhash, scrub_example
from ..training.dataset import Example, Turn, write_jsonl
from ..training.preprocess import clean_text, hamming

_log = get_logger(__name__)


def _record(action: str, success: bool, *, detail: str = "",
            latency_ms: float | None = None) -> None:
    """Department-learning hook: success AND failure, true labels.

    Lazy + fail-open — learning never breaks an export, and the
    corporation organ (``.department``) owns the local ledger +
    shared ``core.department_learning.record_outcome`` call.
    """
    try:
        from .department import record_outcome

        record_outcome(action, success, detail=detail,
                       latency_ms=latency_ms)
    except Exception:  # noqa: BLE001 — fail-open by contract
        pass

__all__ = [
    "ExportResult",
    "ExportStats",
    "export_telegram",
    "history_to_examples",
    "scrub_examples",
]

# Simhash dedup distance: same threshold as TrainingCollector.
_DEDUP_THRESHOLD = 3


@dataclass
class ExportStats:
    """Counts for one export pass, safe to persist (no raw text)."""

    dialogs: int = 0
    messages: int = 0
    examples: int = 0
    pii_scrubbed: int = 0
    duplicates: int = 0
    excluded: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "dialogs": self.dialogs,
            "messages": self.messages,
            "examples": self.examples,
            "pii_scrubbed": self.pii_scrubbed,
            "duplicates": self.duplicates,
            "excluded": self.excluded,
        }


@dataclass
class ExportResult:
    """Outcome of one export: stats, dataset path and registered id."""

    stats: ExportStats
    path: str = ""
    dataset_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "stats": self.stats.to_dict(),
            "path": self.path,
            "dataset_id": self.dataset_id,
        }


def _entries_to_turns(entries: Iterable[tuple[bool, str]]) -> list[Turn]:
    """Merge consecutive messages from the same side into single turns.

    ``entries`` are ``(is_owner, text)`` pairs in chronological order.
    Owner messages become ``assistant`` turns — they are the voice
    material the fine-tune imitates.  Every other sender (the other
    person in a DM, any member in a group, any channel post) becomes a
    ``user`` turn, so each window reads like a normal conversation.
    """
    turns: list[Turn] = []
    for is_owner, text in entries:
        text = text.strip()
        if not text:
            continue
        role = "assistant" if is_owner else "user"
        if turns and turns[-1].role == role:
            turns[-1].content = f"{turns[-1].content}\n{text}"
        else:
            turns.append(Turn(role=role, content=text))
    return turns


def history_to_examples(
    dialogs: Iterable[tuple[str, list[tuple[bool, str]]]],
    *,
    window_turns: int = 12,
    min_turns: int = 2,
) -> list[Example]:
    """Chunk per-dialog turn sequences into fine-tune windows.

    ``dialogs`` is an iterable of ``(title, entries)`` where ``entries``
    are ``(is_owner, text)`` pairs in chronological order.  Each dialog
    is split into non-overlapping windows of ``window_turns``; a window
    is kept only when it contains at least one owner reply *and* at
    least one other-side message — a fine-tune window needs both
    something to respond to and something to imitate.  Windows of pure
    owner text (e.g. Saved Messages notes) and pure other-side text
    (channels nobody replied in) are dropped.
    """
    examples: list[Example] = []
    for title, entries in dialogs:
        turns = _entries_to_turns(entries)
        if len(turns) < min_turns:
            continue
        source = clean_text(title) or "chat"
        for start in range(0, len(turns), window_turns):
            window = turns[start : start + window_turns]
            if len(window) < min_turns:
                continue
            roles = {t.role for t in window}
            if roles != {"user", "assistant"}:
                continue
            examples.append(Example(turns=list(window), source=source))
    return examples


def scrub_examples(examples: list[Example]) -> tuple[list[Example], int, int]:
    """Apply the collector's exact hygiene pass: PII scrub, whitespace
    normalization, then simhash dedup.  Returns ``(kept, pii_count,
    duplicates)``."""
    scrubbed: list[Example] = []
    pii_count = 0
    for example in examples:
        clean = scrub_example(example)
        if clean.to_dict() != example.to_dict():
            pii_count += 1
        for turn in clean.turns:
            turn.content = clean_text(turn.content)
        clean.source = clean_text(clean.source)
        if any(turn.content for turn in clean.turns):
            scrubbed.append(clean)

    kept: list[Example] = []
    seen: list[int] = []
    duplicates = 0
    for example in scrubbed:
        fingerprint = _example_simhash(example)
        if any(hamming(fingerprint, prior) <= _DEDUP_THRESHOLD for prior in seen):
            duplicates += 1
            continue
        seen.append(fingerprint)
        kept.append(example)
    return kept, pii_count, duplicates


def _telegram_credentials(settings: Any) -> tuple[str, int, str]:
    """Session path + api id/hash from Settings, with a clear error when
    the account was never configured or never logged in."""
    chat = settings.chat
    missing = [
        name
        for name, value in (
            ("NM_TELEGRAM_API_ID (telegram_api_id)", chat.telegram_api_id),
            ("NM_TELEGRAM_API_HASH (telegram_api_hash)", chat.telegram_api_hash),
        )
        if not value
    ]
    if missing:
        raise RuntimeError(
            "Telegram is not configured: missing " + ", ".join(missing)
            + " in ~/.nomorals/.env (get credentials at https://my.telegram.org)"
        )
    session = str(settings.resolve(chat.telegram_session))
    return session, int(chat.telegram_api_id), chat.telegram_api_hash


def _export_telegram_impl(
    settings: Any,
    *,
    db: Any,
    max_dialogs: int = 50,
    max_per_chat: int = 300,
    only_chats: str = "",
    register: bool = True,
    owner_override_exclusions: bool = False,
    workers: int | None = None,
) -> ExportResult:
    """Harvest the owner's Telegram account history and register it as a
    training dataset.

    Uses the same authenticated session as the running chat (the one
    created at first login).  Reads only — it never sends anything.
    Caps keep a phone-sized device sane: ``max_dialogs`` dialogs, at
    most ``max_per_chat`` recent messages each, oldest first.

    ``only_chats`` (comma-separated numeric chat ids) restricts the
    harvest; the chat id appears in the userbot log and in the
    ``/status`` command.
    """
    try:
        from telethon import TelegramClient
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise RuntimeError(
            "telethon is not installed; run: pip install telethon"
        ) from exc

    session, api_id, api_hash = _telegram_credentials(settings)
    wanted = {c.strip() for c in only_chats.split(",") if c.strip()}

    stats = ExportStats()
    harvested: list[tuple[str, list[tuple[bool, str]]]] = []

    async def _harvest() -> None:
        client = TelegramClient(session, api_id, api_hash)
        # An authenticated session connects silently.  A missing/expired
        # session falls back to the same interactive login the chat uses
        # (phone number + code), so running this in a terminal is safe.
        await client.start()
        try:
            seen = 0
            async for dialog in client.iter_dialogs():
                if seen >= max_dialogs:
                    break
                if wanted and str(dialog.id) not in wanted:
                    continue
                title = (dialog.title or f"chat-{dialog.id}").strip()
                blocked, reason = is_excluded_dialog(title, chat_id=str(dialog.id))
                if blocked and not owner_override_exclusions:
                    # Tier-3 hard exclusion beats --only-chats (only the
                    # owner's explicit override_exclusions lifts it): the dialog
                    # is refused before any message is read, and does not
                    # consume the max_dialogs budget (a refusal is not a
                    # harvest). The reason names the marker, never content.
                    stats.excluded += 1
                    _log.info(
                        "telegram export: skipping excluded dialog %s (%s)",
                        dialog.id, reason)
                    continue
                seen += 1
                entries: list[tuple[bool, str]] = []
                # reverse=True => oldest first, which is the order the
                # conversation windowing below expects.
                async for msg in client.iter_messages(dialog.entity, limit=max_per_chat, reverse=True):
                    text = (getattr(msg, "raw_text", None) or "").strip()
                    if not text:
                        continue  # media-only / service messages
                    stats.messages += 1
                    entries.append((bool(getattr(msg, "out", False)), text))
                if entries:
                    harvested.append((title, entries))
                    stats.dialogs += 1
        finally:
            await client.disconnect()

    _log.info("telegram export: harvesting (dialogs<=%d, per-chat<=%d)", max_dialogs, max_per_chat)
    asyncio.run(_harvest())

    # Parallel pipeline lanes (per-dialog ordering preserved,
    # deterministic dedup merge); serial verbs are the fallback.
    try:
        from .department import run_export_pipeline

        kept, pii_count, duplicates = run_export_pipeline(
            harvested, workers=workers,
            owner_override_exclusions=owner_override_exclusions)
    except Exception:  # noqa: BLE001 — pipeline fallback, never lose export
        examples = history_to_examples(harvested)
        kept, pii_count, duplicates = scrub_examples(examples)
    stats.pii_scrubbed = pii_count
    stats.duplicates = duplicates
    stats.examples = len(kept)
    _log.info(
        "telegram export: %d dialogs, %d messages -> %d examples (%d pii, %d dupes)",
        stats.dialogs,
        stats.messages,
        stats.examples,
        pii_count,
        duplicates,
    )

    if not kept:
        return ExportResult(stats=stats)

    train_dir = Path(str(settings.resolve("data/training")))
    train_dir.mkdir(parents=True, exist_ok=True)
    name = f"exported-{time.strftime('%Y%m%d-%H%M%S')}"
    path = train_dir / f"{name}.jsonl"
    write_jsonl(path, (example.to_dict() for example in kept))

    # Manifest + export ledger (state/checkpoint/recovery organ),
    # fail-open: provenance must never sink a finished export.
    try:
        from .department import record_export_manifest

        record_export_manifest(train_dir, name=name, path=path,
                               stats=stats.to_dict(),
                               examples=len(kept))
    except Exception:  # noqa: BLE001
        pass
    result = ExportResult(stats=stats, path=str(path))
    if register:
        from ..training.dataset import DatasetRegistry

        dataset = DatasetRegistry(db).register_examples(
            name,
            kept,
            str(train_dir),
            kind="chat",
            metadata={
                "source": "telegram-export",
                "collected": True,
                "collected_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "collector_stats": stats.to_dict(),
            },
        )
        result.dataset_id = dataset.id
    return result


def export_telegram(
    settings: Any,
    *,
    db: Any,
    max_dialogs: int = 50,
    max_per_chat: int = 300,
    only_chats: str = "",
    register: bool = True,
    owner_override_exclusions: bool = False,
    workers: int | None = None,
) -> ExportResult:
    """Harvest + register, recording the outcome either way.

    Same contract as before (see ``_export_telegram_impl``), plus:
    department learning records success AND failure under true
    labels; ``owner_override_exclusions`` is the owner's explicit,
    unlimited override of the default hard-exclusion protection
    (default off — protection stands unless the owner lifts it);
    ``workers`` sizes the parallel pipeline lanes (``0`` =
    unlimited, sized to the work; capability never shrinks).
    """
    started = time.perf_counter()
    try:
        result = _export_telegram_impl(
            settings, db=db, max_dialogs=max_dialogs,
            max_per_chat=max_per_chat, only_chats=only_chats,
            register=register,
            owner_override_exclusions=owner_override_exclusions,
            workers=workers)
    except Exception as exc:
        _record("export_telegram", False,
                detail=f"errored: {type(exc).__name__}: {exc}",
                latency_ms=(time.perf_counter() - started) * 1000)
        raise
    _record("export_telegram", True,
            detail=(f"dialogs={result.stats.dialogs} "
                    f"examples={result.stats.examples} "
                    f"excluded={result.stats.excluded}"),
            latency_ms=(time.perf_counter() - started) * 1000)
    return result


def register(registry: Any) -> None:
    """Expose Telegram history export as an agent tool for training datasets."""

    @registry.register(
        "export_training_data",
        description=(
            "Harvest the owner's Telegram chat history (read-only) and register "
            "it as a training dataset for fine-tuning. PII-scrubbed. "
            "Useful for personalizing a model toward the owner's voice."
        ),
        capability="training.export",
        parameters={
            "max_dialogs": "int — max dialogs to harvest (default 50)",
            "max_per_chat": "int — max messages per chat (default 300)",
            "only_chats": "str — comma-separated chat ids to restrict to (optional)",
        },
    )
    def _export_training_data(
        max_dialogs: int = 50,
        max_per_chat: int = 300,
        only_chats: str = "",
    ) -> dict[str, Any]:
        context = registry.context
        settings = getattr(context, "settings", None)
        db = getattr(context, "db", None)
        try:
            result = export_telegram(
                settings,
                db=db,
                max_dialogs=int(max_dialogs),
                max_per_chat=int(max_per_chat),
                only_chats=only_chats or "",
            )
            return {
                "ok": True,
                "dataset_id": getattr(result, "dataset_id", ""),
                "examples": getattr(result, "examples", 0),
                "stats": result.to_dict() if hasattr(result, "to_dict") else str(result),
            }
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    @registry.register(
        "exporter_corpus",
        description=(
            "Corpus department: preview-import a local chat export "
            "(whatsapp/discord/jsonl/csv text) into dialogs with "
            "honest parse accounting, without persisting anything. "
            "Imported dialogs feed the same windowing/PII/dedup/"
            "exclusion pipeline as Telegram harvest."
        ),
        capability="training.export",
        parameters={
            "source": "str — whatsapp|discord|jsonl|csv",
            "text": "str — export file contents",
            "owner_names": "str — comma-separated owner sender names",
        },
    )
    def _exporter_corpus(source: str = "jsonl", text: str = "",
                         owner_names: str = "") -> dict[str, Any]:
        from .corpus import SOURCES
        from .corpus.sources import _IMPORTERS

        importer = _IMPORTERS.get(source)
        if importer is None:
            return {"ok": False,
                    "error": f"unknown source {source!r}",
                    "sources": list(SOURCES)}
        names = [n.strip() for n in owner_names.split(",")
                 if n.strip()]
        result = importer(text, owner_names=names)
        return {"ok": bool(result.dialogs), **result.to_dict()}


# ── Tier 3: hard exclusions + consent namespaces + contribution report ───
# Added without touching existing APIs.  The exporter harvests the
# owner's own account history; these guards make sure some of it can
# NEVER become training data, no matter what ``only_chats`` says.

#: Hard exclusion list: dialog titles / namespaces matching any of these
#: are refused at harvest time.  Partner conversations, vault material,
#: and community (semi-public) chats are not the owner's voice to train
#: on — and vault content must never leak into a dataset, even scrubbed.
HARD_EXCLUSIONS: tuple[str, ...] = (
    "partner",
    "vault",
    "community",
    "trial",
    "secret",
    "private",
    "password",
    "credential",
)

#: Consent namespaces: the only harvest scopes that may be exported.
#: A dialog outside these namespaces needs an explicit per-dialog opt-in
#: (which this module does not grant — it only reports).
CONSENT_NAMESPACES: tuple[str, ...] = (
    "owner-dm",        # 1:1 chats the owner consented to export
    "owner-chat",      # owner-authored chat history
    "owner-saved",     # the owner's own Saved Messages / notes
)


def is_excluded_dialog(title: str, *, chat_id: str = "") -> tuple[bool, str]:
    """True + reason when a dialog must never be exported.

    Matching is case-insensitive substring on the title plus a
    ``partner:`` / ``vault:`` / ``community:`` namespace prefix on the
    title or chat id.  Empty titles are NOT excluded here (they fail
    later validation) — exclusion is about named sensitive scopes.
    """
    haystack = f"{title or ''} {chat_id or ''}".lower()
    for marker in HARD_EXCLUSIONS:
        if marker in haystack:
            return True, f"hard exclusion: matches {marker!r}"
    for prefix in ("partner:", "vault:", "community:", "trial:"):
        if haystack.strip().startswith(prefix) or f" {prefix}" in haystack:
            return True, f"hard exclusion: namespace {prefix}"
    return False, ""


def filter_excluded_dialogs(
    dialogs: Iterable[tuple[str, list[tuple[bool, str]]]],
    *,
    owner_override: bool = False,
) -> tuple[list[tuple[str, list[tuple[bool, str]]]], list[dict[str, str]]]:
    """Split dialogs into ``(kept, excluded)``.  ``excluded`` entries
    carry ``{"title", "reason"}`` — the refusal is visible, never
    silent.  Pure: the input list is not mutated."""
    kept: list[tuple[str, list[tuple[bool, str]]]] = []
    excluded: list[dict[str, str]] = []
    for title, entries in dialogs:
        blocked, reason = is_excluded_dialog(title)
        if blocked and not owner_override:
            excluded.append({"title": title, "reason": reason})
        else:
            kept.append((title, entries))
    return kept, excluded


def contribution_report(examples: list[Example]) -> dict[str, Any]:
    """"What did I contribute?" — the report on an export's examples.

    Counts only what THIS export harvested: per-source example/turn
    counts, owner (assistant-role) vs other-side (user-role) turns, and
    the hard-exclusion guarantee (sources matching
    :data:`HARD_EXCLUSIONS` must be absent — the report flags any that
    slipped through instead of hiding them).
    """
    by_source: dict[str, dict[str, int]] = {}
    owner_turns = 0
    other_turns = 0
    total_turns = 0
    for example in examples:
        source = getattr(example, "source", "") or "unknown"
        bucket = by_source.setdefault(
            source, {"examples": 0, "turns": 0, "owner_turns": 0})
        bucket["examples"] += 1
        for turn in getattr(example, "turns", []) or []:
            total_turns += 1
            bucket["turns"] += 1
            if getattr(turn, "role", "") == "assistant":
                owner_turns += 1
                bucket["owner_turns"] += 1
            else:
                other_turns += 1
    leaked = [s for s in by_source if is_excluded_dialog(s)[0]]
    return {
        "total_examples": len(examples),
        "total_turns": total_turns,
        "owner_turns": owner_turns,
        "other_turns": other_turns,
        "by_source": by_source,
        "hard_exclusions": list(HARD_EXCLUSIONS),
        "consent_namespaces": list(CONSENT_NAMESPACES),
        "excluded_sources_present": leaked,
        "clean": not leaked,
    }


__all__ += ["HARD_EXCLUSIONS", "CONSENT_NAMESPACES", "is_excluded_dialog",
            "filter_excluded_dialogs", "contribution_report"]


# ── Corporation surface (department organ, additive) ─────────────────────
# Imported last: .department builds on the verbs above.  Failure to
# load the corporation must never break the export verbs themselves.
try:
    from .department import (  # noqa: E402,F401
        SPECIALISTS as EXPORTER_SPECIALISTS,
    )
    from .department import (
        convert_examples,
        exporter_health,
        run_export_pipeline,
        validate_examples,
    )
    from .department import (
        learning_stats as exporter_learning_stats,
    )
    from .department import (
        metrics as exporter_metrics,
    )
    from .department import (
        qa_self_check as exporter_qa_self_check,
    )
    from .department import (
        resolve_workers as exporter_resolve_workers,
    )
    from .department import (
        self_proof as exporter_self_proof,
    )
    __all__ += ["EXPORTER_SPECIALISTS", "convert_examples",
                "exporter_health", "exporter_learning_stats",
                "exporter_metrics", "exporter_qa_self_check",
                "exporter_resolve_workers", "run_export_pipeline",
                "exporter_self_proof", "validate_examples"]
except Exception:  # noqa: BLE001 — verbs stand alone without the organ
    pass

# Parity query surface (Wave 252): one validated composition for
# chat, brain, CLI and the HTTP endpoint. Imported last; failure to
# load it must never break the export verbs themselves.
try:
    from .query import (  # noqa: E402,F401
        EXPORTER_QUERY_ACTIONS,
        exporter_is_write,
        exporter_query,
        format_exporter_query,
    )
    __all__ += ["EXPORTER_QUERY_ACTIONS", "exporter_is_write",
                "exporter_query", "format_exporter_query"]
except Exception:  # noqa: BLE001 — verbs stand alone without it
    pass
