"""The Studio extension store — the craft-extensions contract,
ported to Devon.

The store (``StudioStore``) installs, removes, enables and themes
extensions for the Studio; the reader (``Reader``) is the side the
Studio pages use and never writes. The rules are the upstream
ones (``craft-extensions``, dual MIT/Apache): a package manifest
(``craft-extension.json``), validated ids, a theme palette with a
WCAG contrast check, trust tiers the host assigns, and bounded,
hash-verified unpacking into ``packages/<id>/<version>/`` with an
atomic, generation-bumped ``state.json``.

Devon's Studio is one app (``studio``, interface 1). A theme wears
the Studio's look; a plug-in adds a declarative panel to a Studio
page; a resource pack is data the Studio lists. Themes carry no
code and plug-ins ask for no permissions, in version 1.

The corporation around the specialists — lanes, batch install/
audit, integrity verify, recovery, metrics, health, learning,
QA, standalone proof — lives in ``department.py``;
``python -m nomorals.studio`` proves it alone. See README.md.
"""

from __future__ import annotations

from .department import (
    SPECIALISTS as STUDIO_SPECIALISTS,
)
from .department import (
    audit_batch,
    audit_package,
    install_batch,
    recover_store,
    studio_health,
    verify_store,
)
from .department import (
    department_action as studio_department_action,
)
from .department import (
    learning_stats as studio_learning_stats,
)
from .department import (
    metrics as studio_metrics,
)
from .department import (
    parallel_map as studio_parallel_map,
)
from .department import (
    qa_self_check as studio_qa_self_check,
)
from .department import (
    resolve_workers as studio_resolve_workers,
)
from .department import (
    self_proof as studio_self_proof,
)
from .ids import AppId, ExtensionId
from .manifest import Kind, Manifest, ManifestError
from .palette import Palette, Rgb, ThemeFile
from .panel import PanelFile
from .store import (
    ActiveTheme,
    Found,
    Installed,
    Reader,
    State,
    StateError,
    StoreError,
    StudioStore,
    UnpackError,
    default_extensions_dir,
)
from .tier import Policy, Tier
from .version import Version

__all__ = [
    "ActiveTheme",
    "AppId",
    "ExtensionId",
    "Found",
    "Installed",
    "Kind",
    "Manifest",
    "ManifestError",
    "Palette",
    "PanelFile",
    "Policy",
    "Reader",
    "Rgb",
    "State",
    "StateError",
    "StoreError",
    "StudioStore",
    "ThemeFile",
    "Tier",
    "UnpackError",
    "STUDIO_SPECIALISTS",
    "Version",
    "audit_batch",
    "audit_package",
    "default_extensions_dir",
    "install_batch",
    "recover_store",
    "studio_department_action",
    "studio_health",
    "studio_learning_stats",
    "studio_metrics",
    "studio_parallel_map",
    "studio_qa_self_check",
    "studio_resolve_workers",
    "studio_self_proof",
    "verify_store",
]
