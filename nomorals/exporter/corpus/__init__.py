"""Corpus department of exporter: sources, splits, dataset card.

Beyond Telegram: importers for WhatsApp / Discord / generic
JSONL / CSV chat exports into the one dialog shape, deterministic
stratified train/validation/test splits with simhash leakage
checking, and auditable dataset cards (sources, hygiene,
lineage, limitations, checksum; JSON + Markdown from one
record).  Everything feeds the same windowing/scrub/dedup/
exclusion pipeline; outcomes record into department learning;
health/QA/standalone proof in ``nomorals.exporter.department``
cover this package.
"""

from .card import (
    CARD_SCHEMA,
    build_dataset_card,
    card_checksum,
    render_card_markdown,
    write_dataset_card,
)
from .sources import (
    SOURCES,
    ImportResult,
    import_csv,
    import_discord_json,
    import_file,
    import_jsonl,
    import_whatsapp,
    merge_imports,
)
from .splits import (
    SplitResult,
    kfold,
    leakage_report,
    split_examples,
    stratified_split,
)

__all__ = [
    "CARD_SCHEMA",
    "SOURCES",
    "ImportResult",
    "SplitResult",
    "build_dataset_card",
    "card_checksum",
    "import_csv",
    "import_discord_json",
    "import_file",
    "import_jsonl",
    "import_whatsapp",
    "kfold",
    "leakage_report",
    "merge_imports",
    "render_card_markdown",
    "split_examples",
    "stratified_split",
    "write_dataset_card",
]
