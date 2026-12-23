"""Dataset-card department: provenance a fine-tune can be audited by.

An export manifest says bytes and counts; a dataset card says
*what this corpus is*: sources and their contributions, split
distribution, role/length statistics, hygiene applied (PII scrub,
dedup, exclusions), lineage (parent dataset, export ledger id,
seed), known limitations stated honestly, and a content checksum
over the canonical example rendering so two cards can be diffed.
Cards render as JSON (machine) and Markdown (human) from the
same record — one truth, two surfaces.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

__all__ = [
    "CARD_SCHEMA",
    "build_dataset_card",
    "card_checksum",
    "render_card_markdown",
    "write_dataset_card",
]

CARD_SCHEMA = 1


def _record(action: str, success: bool, *, detail: str = "",
            status: Optional[str] = None) -> None:
    """Department-learning hook, fail-open, true labels."""
    try:
        from ..department import record_outcome

        record_outcome(action, success, detail=detail, status=status)
    except Exception:  # noqa: BLE001 — fail-open by contract
        pass


def _canonical(example: Any) -> str:
    turns = getattr(example, "turns", None)
    if turns is not None:
        return json.dumps(
            {"messages": [{"role": t.role, "content": t.content}
                          for t in turns],
             "source": getattr(example, "source", "")},
            sort_keys=True, ensure_ascii=False)
    return json.dumps(example, sort_keys=True, ensure_ascii=False,
                      default=str)


def card_checksum(examples: Iterable[Any]) -> str:
    """Order-independent content checksum over the corpus."""
    hashes = sorted(
        hashlib.sha256(_canonical(e).encode("utf-8")).hexdigest()
        for e in examples)
    return hashlib.sha256(
        "\n".join(hashes).encode("utf-8")).hexdigest()


def build_dataset_card(examples: Sequence[Any], *,
                       name: str,
                       sources: Optional[Sequence[str]] = None,
                       split: Optional[dict[str, Any]] = None,
                       hygiene: Optional[dict[str, Any]] = None,
                       lineage: Optional[dict[str, Any]] = None,
                       limitations: Sequence[str] = (),
                       ) -> dict[str, Any]:
    """Build the dataset card record for ``examples``.

    Statistics are measured from the examples themselves; hygiene
    and lineage are recorded as supplied by the pipeline that did
    the work (never invented here).  An empty corpus produces an
    honest empty card, not an error.
    """
    seq = list(examples)
    source_counts: Counter[str] = Counter()
    role_counts: Counter[str] = Counter()
    lengths: list[int] = []
    for example in seq:
        source_counts[str(getattr(example, "source", "")
                          or "unknown")] += 1
        for turn in getattr(example, "turns", []) or []:
            role_counts[turn.role] += 1
            lengths.append(len(turn.content))
    total_turns = sum(role_counts.values())
    card = {
        "schema": CARD_SCHEMA,
        "name": name,
        "created_at_s": time.time(),
        "examples": len(seq),
        "turns": total_turns,
        "checksum": card_checksum(seq),
        "sources": dict(sorted(source_counts.items())),
        "declared_sources": list(sources or []),
        "roles": dict(sorted(role_counts.items())),
        "owner_turn_ratio": round(
            role_counts.get("assistant", 0) / total_turns, 4)
        if total_turns else 0.0,
        "turn_chars": {
            "mean": round(sum(lengths) / len(lengths), 1)
            if lengths else 0.0,
            "min": min(lengths) if lengths else 0,
            "max": max(lengths) if lengths else 0,
        },
        "split": split or {},
        "hygiene": hygiene or {},
        "lineage": lineage or {},
        "limitations": list(limitations) or [
            "owner-voice corpus: reflects the owner's phrasing "
            "and history, not a general population",
            "PII scrub is pattern-based; residue is possible and "
            "validate_examples re-checks it",
        ],
        "privacy": {
            "local_only": True,
            "uploaded": False,
            "note": "corpus stays under the local training "
                    "directory; removable by unregistering the "
                    "dataset id",
        },
    }
    _record("dataset_card", True,
            detail=f"name={name} examples={len(seq)} "
                   f"sources={len(source_counts)}")
    return card


def render_card_markdown(card: dict[str, Any]) -> str:
    """Human rendering of a dataset card (same record as JSON)."""
    lines = [
        f"# Dataset card: {card['name']}",
        "",
        f"- schema: {card['schema']}",
        f"- examples: {card['examples']}  turns: {card['turns']}",
        f"- checksum: `{card['checksum']}`",
        f"- owner turn ratio: {card['owner_turn_ratio']}",
        f"- turn chars mean/min/max: "
        f"{card['turn_chars']['mean']}/"
        f"{card['turn_chars']['min']}/"
        f"{card['turn_chars']['max']}",
        "",
        "## Sources",
        "",
    ]
    for source, count in card["sources"].items():
        lines.append(f"- {source}: {count}")
    if card.get("split"):
        lines += ["", "## Split", "",
                  f"```json\n{json.dumps(card['split'], indent=2)}"
                  f"\n```"]
    if card.get("hygiene"):
        lines += ["", "## Hygiene", ""]
        for key, value in sorted(card["hygiene"].items()):
            lines.append(f"- {key}: {value}")
    if card.get("lineage"):
        lines += ["", "## Lineage", ""]
        for key, value in sorted(card["lineage"].items()):
            lines.append(f"- {key}: {value}")
    lines += ["", "## Limitations", ""]
    for item in card["limitations"]:
        lines.append(f"- {item}")
    lines += ["", "## Privacy", "",
              f"- local only: {card['privacy']['local_only']}",
              f"- uploaded: {card['privacy']['uploaded']}",
              f"- {card['privacy']['note']}", ""]
    return "\n".join(lines)


def write_dataset_card(card: dict[str, Any], directory: str | Path
                       ) -> dict[str, str]:
    """Write ``dataset-card.json`` + ``dataset-card.md`` atomically."""
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    written: dict[str, str] = {}
    for filename, payload in (
            ("dataset-card.json",
             json.dumps(card, indent=2, sort_keys=True)),
            ("dataset-card.md", render_card_markdown(card))):
        path = target / filename
        tmp = target / f"{filename}.tmp"
        tmp.write_text(payload, encoding="utf-8")
        tmp.replace(path)
        written[filename] = str(path)
    _record("dataset_card_write", True,
            detail=f"name={card.get('name')} dir={target}")
    return written
