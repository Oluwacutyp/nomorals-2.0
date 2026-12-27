"""Multi-person / Family mode — MORE_TO_ADD gap 4.

Second person, one level down from community: the household is a
*private* multi-person space, not a public group. The architectural
axis this adds over community/ is per-person state + roles:

ISOLATION CONTRACT (enforced by ``tests/test_more_gaps456.py``):

* Nothing in this package may import ``nomorals.memory``,
  ``nomorals.accounts``, any vault module, or any private connector
  (``nomorals.connectors.*``). Family state is its own world.
* Family state lives under ``~/.devon/family/`` — one directory per
  person (``~/.devon/family/<person_id>/``) plus a household-level
  ``members.json`` / ``audit.jsonl``. It NEVER lives in the owner's
  single-owner memory tables, and a lookup for person B physically
  cannot read person A's directory.
* Per-person state never crosses: a private item is readable only by
  its owner and by the household owner (audit). Shared items are
  visible to every household member. Nothing else crosses.
* Closed tool allowlist (``registry.py`` + ``policy.py``): everything
  not listed is denied. When in doubt, exclude.
* Roles (``roles.py``): owner > adult > teen > child. Only the owner
  can add / revoke members, change roles, or read the audit log.
  Revoking a member cuts their access immediately; the last owner
  cannot be revoked.
* Safety (``safety.py``): filtering for child/teen members is the
  household owner's own configuration — per-role off/mask/refuse,
  owner term add/remove over the locale pack, entirely disable-able
  (``Household.set_safety_config``). The shipped default
  (child=refuse, teen=mask) applies only to roles the owner
  explicitly assigned; adult/owner always pass unchanged. Every
  item carries a ``kid_safe`` flag and every check reports its
  mode + config source.

UNIVERSAL — N PACKS, NIGERIA DEFAULT, NEVER A BOUNDARY: locale packs
(``locales.py``) are data, not gates. The default pack is ``ng``
(Nigeria: Lagos, Africa/Lagos). Any pack — or a caller-supplied one —
works through exactly the same code paths; no pack is ever rejected
for not being Nigeria, and no feature is Nigeria-only.

``department`` is the corporation around the specialists, built so
nothing private can leak through it: scope-isolated pipeline
(owner-private vs group vs visible-to-actor), counts-only digest
cache, scope-labelled exports with a leak validator, integrity
supervision, per-person parallel lanes, metrics/health (counts
only), learning that cannot leak (no free-text detail exists), QA
and the standalone proof (``python -m nomorals.family``). The
closed tool allowlist above is unchanged by it.
"""

from __future__ import annotations

from . import department, locales, members, policy, registry, roles, safety, store
from .department import (
               SCOPES,
               SPECIALISTS,
               TOOL_SPEC,
               DigestCache,
               audit_digest,
               department_tool_spec,
               export_household,
               family_health,
               integrity_check,
               keyed_parallel_map,
               kid_safe_scan_many,
               learning_stats,
               locale_matrix,
               member_digests,
               metrics,
               parallel_map,
               qa_self_check,
               record_outcome,
               resolve_workers,
               run_department_action,
               safety_config,
               search_visible,
               self_proof,
               set_safety_config,
               shared_board,
               validate_export,
)
from .locales import DEFAULT_LOCALE, LOCALE_PACKS, get_locale_pack, list_locale_packs
from .members import Household
from .policy import FAMILY_CAPABILITIES, check_capability, family_policy
from .query import FAMILY_QUERY_ACTIONS, family_is_write, family_query, format_family_query
from .registry import FAMILY_TOOL_NAMES, family_registry
from .roles import ADULT, CHILD, OWNER, TEEN, can, role_rank
from .safety import (
               default_safety_config,
               effective_mode,
               effective_terms,
               filter_for_role,
               is_kid_safe,
               normalize_safety_config,
               scan_text,
)
from .store import FamilyItem, PerPersonStore, default_family_root

__all__ = [
    "department", "locales", "members", "policy", "registry", "roles",
    "safety", "store",
    "SCOPES", "SPECIALISTS", "TOOL_SPEC", "DigestCache",
    "audit_digest", "department_tool_spec", "export_household",
    "family_health", "integrity_check", "keyed_parallel_map",
    "kid_safe_scan_many", "safety_config", "set_safety_config",
    "learning_stats", "locale_matrix",
    "member_digests", "metrics", "parallel_map", "qa_self_check",
    "record_outcome", "resolve_workers", "run_department_action",
    "search_visible", "self_proof", "shared_board", "validate_export",
    "DEFAULT_LOCALE", "LOCALE_PACKS", "get_locale_pack", "list_locale_packs",
    "Household", "FAMILY_QUERY_ACTIONS", "family_query",
    "family_is_write", "format_family_query", "FAMILY_CAPABILITIES", "check_capability", "family_policy",
    "FAMILY_TOOL_NAMES", "family_registry",
    "CHILD", "ADULT", "OWNER", "TEEN", "can", "role_rank",
    "filter_for_role", "is_kid_safe", "scan_text",
    "default_safety_config", "normalize_safety_config",
    "effective_mode", "effective_terms",
    "FamilyItem", "PerPersonStore", "default_family_root",
]
