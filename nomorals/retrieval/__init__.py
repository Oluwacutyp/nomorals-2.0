"""One retrieval spine (L3) — public package surface.

Spine (embed/index/fuse/rerank), durable index, department
corporation and tool/CLI surface.  ``python -m nomorals.retrieval
<action>`` drives the whole department standalone.
"""

from .chunking import Chunk, chunk_document, chunk_documents, chunk_text
from .index import IndexError_, RetrievalIndex, index_path
from .spine import (
                    HashEmbedder,
                    Hit,
                    RetrievalSpine,
                    adapt_corpus,
                    adapt_library,
                    cosine_sim,
                    mmr_rerank,
                    rrf_fuse,
                    tokenize,
)

__all__ = [
    "Chunk", "chunk_document", "chunk_documents", "chunk_text",
    "Hit", "HashEmbedder", "RetrievalSpine", "adapt_corpus",
    "adapt_library", "cosine_sim", "mmr_rerank", "rrf_fuse",
    "tokenize", "RetrievalIndex", "IndexError_", "index_path",
]
