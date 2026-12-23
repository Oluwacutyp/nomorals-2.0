"""Wave-14 exporter corpus: auditable dataset card."""

from __future__ import annotations

import json

from nomorals.exporter.corpus import card as card_mod
from nomorals.exporter.corpus.card import (
    build_dataset_card,
    card_checksum,
    render_card_markdown,
    write_dataset_card,
)
from nomorals.training.dataset import Example, Turn


def _examples():
    return [
        Example(turns=[Turn("user", "hi there"),
                       Turn("assistant", "hello friend")],
                source="alpha"),
        Example(turns=[Turn("user", "lunch tomorrow?"),
                       Turn("assistant", "yes at noon")],
                source="beta"),
    ]


def test_card_measured_truth_and_checksum():
    rows = _examples()
    card = build_dataset_card(
        rows, name="voice-v1", sources=["telegram", "whatsapp"],
        split={"train": 2}, hygiene={"pii_scrubbed": 1},
        lineage={"seed": 7, "parent": "voice-v0"})
    assert card["examples"] == 2 and card["turns"] == 4
    assert card["sources"] == {"alpha": 1, "beta": 1}
    assert card["owner_turn_ratio"] == 0.5
    assert card["privacy"]["local_only"] is True
    assert card["privacy"]["uploaded"] is False
    assert card["limitations"]
    # Checksum is order-independent but content-sensitive.
    assert card_checksum(rows) == card_checksum(rows[::-1])
    changed = _examples()
    changed[0].turns[1].content = "different"
    assert card_checksum(changed) != card["checksum"]
    assert card_mod.CARD_SCHEMA == 1


def test_card_markdown_and_write(tmp_path):
    card = build_dataset_card(_examples(), name="voice-v1",
                              hygiene={"duplicates": 3})
    markdown = render_card_markdown(card)
    assert "# Dataset card: voice-v1" in markdown
    assert "alpha: 1" in markdown
    assert "duplicates: 3" in markdown
    written = write_dataset_card(card, tmp_path / "dataset")
    loaded = json.loads(
        (tmp_path / "dataset" / "dataset-card.json").read_text())
    assert loaded["checksum"] == card["checksum"]
    assert (tmp_path / "dataset" / "dataset-card.md").exists()
    assert set(written) == {"dataset-card.json", "dataset-card.md"}


def test_empty_corpus_honest_card():
    card = build_dataset_card([], name="empty")
    assert card["examples"] == 0
    assert card["owner_turn_ratio"] == 0.0
    assert card["sources"] == {}
