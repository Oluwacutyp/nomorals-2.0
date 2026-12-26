"""WisdomKeeper — the esoteric study companion and practice organ (L5)."""
from __future__ import annotations

from .autonomy import WisdomOrgan, mmr_order, textrank
from .chat_session import ChatPracticeSession, WisdomChatManager
from .corpus import Answer, CanonCorpus, ManifestEntry, ProvenanceHit
from .embeddings import (
                         BACKENDS,
                         EmbeddingBackend,
                         FastEmbedBackend,
                         HashEmbedBackend,
                         OllamaBackend,
                         SentenceTransformersBackend,
                         auto_backend,
                         available_backends,
                         embed_texts,
                         truncate_dim,
)
from .errors import (
                         CorpusError,
                         EmbeddingError,
                         HistoryError,
                         IngestError,
                         PracticeError,
                         VectorStoreError,
                         WisdomError,
)
from .history import ERAS, HistoryEngine, era_of
from .hybrid import fuse_hits, reciprocal_rank_fusion, weighted_rrf
from .ingestor import ArchiveIngestor
from .keeper import WisdomKeeper
from .oral import MissingTranscriberError, OralError, OralIngest, PermissionRecord
from .practice import SAFETY_TEXT, PracticeGuide
from .reading import (
                         PAGE_CHARS,
                         SEEDS,
                         TRADITION_INFO,
                         dehyphenate,
                         normalize_tradition,
                         paginate_text,
                         parse_read_args,
                         parse_timeline_args,
                         sentence_passage,
                         tradition_description,
                         tradition_label,
                         trim_to_sentences,
)
from .vectorstore import VectorIndex, open_index

__all__ = [
    "Answer",
    "ArchiveIngestor",
    "BACKENDS",
    "ERAS",
    "CanonCorpus",
    "CorpusError",
    "EmbeddingBackend",
    "EmbeddingError",
    "FastEmbedBackend",
    "HashEmbedBackend",
    "HistoryError",
    "HistoryEngine",
    "IngestError",
    "ManifestEntry",
    "MissingTranscriberError",
    "OllamaBackend",
    "OralError",
    "OralIngest",
    "PermissionRecord",
    "PracticeError",
    "ProvenanceHit",
    "SAFETY_TEXT",
    "SentenceTransformersBackend",
    "VectorIndex",
    "VectorStoreError",
    "ChatPracticeSession",
    "PracticeGuide",
    "WisdomChatManager",
    "WisdomError",
    "WisdomKeeper",
    "WisdomOrgan",
    "auto_backend",
    "available_backends",
    "dehyphenate",
    "embed_texts",
    "era_of",
    "fuse_hits",
    "mmr_order",
    "normalize_tradition",
    "open_index",
    "paginate_text",
    "parse_read_args",
    "parse_timeline_args",
    "reciprocal_rank_fusion",
    "sentence_passage",
    "textrank",
    "tradition_description",
    "tradition_label",
    "trim_to_sentences",
    "truncate_dim",
    "weighted_rrf",
    "PAGE_CHARS",
    "SEEDS",
    "TRADITION_INFO",
]
