"""Memory namespaces with provenance — canonical public surface.

The implementation lives in :mod:`nomorals.core.namespaces` (L1):
it is a stdlib-only leaf whose lowest consumer is the L1 organ bus,
so housing it in memory (L3) made ``nomorals.organs`` import upward.
This module re-exports it unchanged — the memory department stays
the canonical surface (``nomorals.memory.NamespaceDB`` etc.) and
every existing ``nomorals.memory.namespaces`` import keeps working,
with one shared class and one shared live registry.
"""

from __future__ import annotations

from ..core.namespaces import (
    MemoryNamespace,
    NamespaceDB,
    namespace_descriptor,
    open_namespace,
    registered_namespaces,
)

__all__ = [
    "MemoryNamespace",
    "NamespaceDB",
    "namespace_descriptor",
    "open_namespace",
    "registered_namespaces",
]
