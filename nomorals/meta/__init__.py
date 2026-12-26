"""Meta tooling: inventories and self-description of the codebase.

Two halves, both served by ``nm organs`` (and the chat/brain surface):

* :mod:`.dormant_inventory` — mechanical source-tree scan for modules
  nothing in production references (``scan`` / ``dormant_modules``).
* :mod:`.expose_dormant` — hand-verified catalogue of organs with an
  honest per-entry status (``wired`` / ``dormant`` / ``partial``),
  evidence, and AST-verified symbols (``entries`` / ``find`` /
  ``verify_all``).
"""

from . import department, dormant_inventory, expose_dormant
from .dormant_inventory import DormantModule, ScanResult, dormant_modules, scan
from .expose_dormant import Entry, entries, find, status_counts, verify_all
from .query import format_meta_query, meta_is_write, meta_query

__all__ = [
    "department",
    "dormant_inventory",
    "expose_dormant",
    "format_meta_query",
    "meta_is_write",
    "meta_query",
    "DormantModule",
    "ScanResult",
    "dormant_modules",
    "scan",
    "Entry",
    "entries",
    "find",
    "status_counts",
    "verify_all",
]
