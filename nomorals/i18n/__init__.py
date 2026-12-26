"""Devon's internationalization system (Echelon Wave 7).

Greenfield adoption of craft-i18n's shape, at L3 beside ``llm``:

* **Catalogs are data** — one TSV per locale under ``catalogs/``,
  rows keyed by the English source string, ``@plural`` rows for
  count-shaped messages.  Adding a locale is adding a file;
  catalogs are a pinned in-repo input, never a runtime service.
* **Fallback is a recorded fact** — lookups walk
  ``pt-BR → pt → en`` and the returned :class:`Translation` names
  the locale that actually served.  A missing translation never
  blocks and is never dressed up as the requested locale.
* **Plurals are per-locale** — CLDR integer cardinal rules, so a
  Russian member count picks among four forms and a Japanese one
  among one, by rule rather than by English habit.
* **The checker is the gate** — every row valid, placeholders at
  parity with the source, chains resolving, completeness reported
  per locale (``i18n/PARITY.md``; ``tests/test_i18n_check.py``).

Incumbents are mapped, not replaced: ``family/locales.py`` region
packs and the ``llm`` translation ladder keep their jobs;
:mod:`nomorals.i18n.bridge` is the explicit seam, and
``llm/translation_quality.py`` remains the quality bridge for
machine-translated catalog contributions.

First consumer (the plan's deliberate pick): the community group
surfaces — ``community/groups.py`` membership messages render from
these catalogs.  Surfaces landed in the i18n standalone round:
``/i18n`` chat control, ``nm i18n``, the ``i18n`` brain tool, and
the formatting rung below.

Formatting rung (``i18n/format.py``): stdlib-only, no ICU —
per-locale number grouping (incl. Indian grouping for ``hi``),
Arabic-Indic digits, month-name tables for all 16 locales,
short-date orders, 12/24-hour clocks, currency symbols and
percent spacing.  No ICU still means no locale-aware collation
or unit/relative-time formatting — those stay out of scope, and
``pcm`` borrows English month names (documented in the module).
"""

from __future__ import annotations

from .bidi import (
    fmt,
    fmt_plain,
    has_bidi_control,
    has_rtl,
    isolate,
    ltr,
    strip_isolates,
)
from .catalog import (
    Catalog,
    CatalogError,
    CatalogIssue,
    CatalogSet,
    Entry,
    catalog_cache_info,
    dir_from_env,
    invalidate_catalog_cache,
    load_catalogs,
    load_catalogs_cached,
    load_upstream_tree,
    parse_catalog,
    parse_upstream_catalog,
    placeholders,
)
from .check import (
    CheckReport,
    check_catalogs,
    check_upstream_text,
    check_upstream_tree,
    render_parity,
    upstream_coverage,
)
from .control import USAGE as I18N_USAGE
from .control import VERBS as I18N_VERBS
from .control import control_i18n
from .department import (
    SPECIALISTS,
    i18n_health,
    learning_stats,
    metrics,
    parallel_map,
    qa_self_check,
    resolve_workers,
    self_proof,
)
from .fold import Folded, Folder
from .format import (
    FORMAT_LOCALES,
    format_currency,
    format_date,
    format_datetime,
    format_info,
    format_number,
    format_percent,
    format_time,
    supported_format_locales,
)
from .locale import DEFAULT_LOCALE, fallback_chain, language_of, normalize_locale
from .parity import run_case, run_i18n_parity
from .plural import plural_categories, plural_category
from .runtime import (
    I18nError,
    Translation,
    Translator,
    default_translator,
    reset_default_translator,
    translate,
    translate_detailed,
)
from .scripts import (
    Direction,
    base_direction,
    direction,
    han,
    region_script,
    scripts,
    usual_script,
)
from .store import LocaleStore, StoreError, default_store
from .upstream import UpstreamCatalogSet, candidates

__all__ = [
    "Catalog",
    "CatalogError",
    "CatalogIssue",
    "CatalogSet",
    "Entry",
    "dir_from_env",
    "load_catalogs",
    "load_catalogs_cached",
    "catalog_cache_info",
    "invalidate_catalog_cache",
    "load_upstream_tree",
    "parse_catalog",
    "parse_upstream_catalog",
    "placeholders",
    "CheckReport",
    "check_catalogs",
    "check_upstream_text",
    "check_upstream_tree",
    "render_parity",
    "upstream_coverage",
    "Folded",
    "Folder",
    "DEFAULT_LOCALE",
    "fallback_chain",
    "language_of",
    "normalize_locale",
    "run_case",
    "run_i18n_parity",
    "plural_categories",
    "plural_category",
    "I18nError",
    "Translation",
    "Translator",
    "default_translator",
    "reset_default_translator",
    "translate",
    "translate_detailed",
    "LocaleStore",
    "StoreError",
    "default_store",
    "Direction",
    "base_direction",
    "direction",
    "han",
    "region_script",
    "scripts",
    "usual_script",
    "UpstreamCatalogSet",
    "candidates",
    "fmt",
    "fmt_plain",
    "has_bidi_control",
    "has_rtl",
    "isolate",
    "ltr",
    "strip_isolates",
    "FORMAT_LOCALES",
    "format_currency",
    "format_date",
    "format_datetime",
    "format_info",
    "format_number",
    "format_percent",
    "format_time",
    "supported_format_locales",
    "control_i18n",
    "I18N_USAGE",
    "I18N_VERBS",
    "SPECIALISTS",
    "i18n_health",
    "learning_stats",
    "metrics",
    "parallel_map",
    "qa_self_check",
    "resolve_workers",
    "self_proof",
]
