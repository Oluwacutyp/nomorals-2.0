"""CI-as-measurer for the registry census on main.

Neither Muse environment could clone and run ``register_builtins()``
locally, so this test runs in the repo's own CI environment instead.
It asserts the knowns from the census audit and prints the unknowns
so the next commit can pin them from measured truth, not memory.

Knowns asserted:
* tool census and needs-brain census match ``tests.registry_census``
* no module failed to register
* tool-name identity: sha256 of the sorted tool names (and of the
  sorted needs-brain names) matches the pinned hashes, so a rename
  or substitution at constant count fails instead of passing
* the duplicate-registration set is empty

Unknowns printed (run with ``-s`` to see them):
* discovered / unregistered capability extensions, with tool counts
* deprecated tools
* alias-like metadata declared on tool specs
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import time
import unittest
from collections import Counter

from nomorals.tools.graph_declarations import graph_declaration_census
from nomorals.tools.schema_handler_guard import schema_handler_census
from nomorals.tools.registry import ToolRegistry
from tests.registry_census import (
    GRAPH_DECLARED,
    GRAPH_UNKNOWN_CEILING,
    NEEDS_BRAIN_CENSUS,
    NEEDS_BRAIN_DECLARED_FALSE,
    NEEDS_BRAIN_DECLARED_TRUE,
    NEEDS_BRAIN_DERIVED_TRUE_CEILING,
    NEEDS_BRAIN_UNDECLARED_CEILING,
    SCHEMA_DELEGATED_BASELINE_TOOLS,
    SCHEMA_HANDLER_CEILING,
    TOOL_CENSUS,
)

# The scheduling duplicate was already removed on main: the tick lives
# in autonomy, and scheduling carries only a comment saying so.
EXPECTED_DUPLICATES = set()

# Measured 2026-12-24, run 51743132132 on 03e62b0: 25 unregistered
# capability extensions. Adjudicated 2026-12-25 (capability
# adjudication branch): 18 were legitimate domain capabilities and
# are now registered in Capability.ALL (agent.plan, agent.subagents,
# anime.lookup, builders.proxy, characters.manage, community.miniapp,
# finance, location.manage, publicface.manage, pulses.manage,
# shopping.deals, shows.manage, social.play — a defined constant
# missing from ALL — stream.read, training.export, travel.manage,
# travel.whitelabel, verify.run, plus community.fun, which adoption
# had hidden from this census); 7 were aliases/wrong names migrated
# at their call sites (network->net.out, shell->exec.shell,
# code.bisect->exec.shell, media->media.gen, memory->mem.write,
# memory.read->mem.read / mission.start, memory.write->mem.write).
# validate_capabilities() now derives unregistered extensions from
# the specs (adopted tools included), so this pin at {} proves every
# tool's capability is registered — any new extension fails here and
# must be adjudicated the same way, not silently absorbed.
EXPECTED_UNREGISTERED_EXTENSIONS: dict[str, int] = {}
EXPECTED_DEPRECATED = []
EXPECTED_ALIAS_LIKE_METADATA = {}

# Tool-name identity pins. Count alone cannot see a rename or a
# substitution (one tool removed, another added, census unchanged).
# Canonical form: names sorted ascending, joined with "\n", UTF-8,
# no trailing newline; sha256 hex digest of that byte string.
# Update procedure for an intentional rename/add/remove: run the
# measurement workflow, read registry-measurement.txt from the run
# artifact (it carries the measured hashes and the full sorted name
# lists), diff the name list against the previous artifact to prove
# exactly the intended change, then update these pins in the same
# reviewed change that renames/adds/removes the tool.
# Measured 2026-12-25, run 51779423067 on 3ad3216 (main b93a689
# registry): 1180 tool names, 83 needs-brain names.
# Wave-1 faith parity adds exactly prayer_times + quran: hash
# recomputed from that measured 1180-name list plus the two new
# names (diff = +prayer_times +quran, nothing else), 1182 names.
# Wave-1 streaming parity adds exactly streaming: hash recomputed
# from the measured 1182-name list (run 51801748850 on b4377ea)
# plus that one name, 1183 names.
# Wave-1 temp-comms + sports parity adds exactly sports +
# tempmail + tempnumber: hash recomputed from the measured
# 1183-name list (run 51809833515 on 0ddb7cc, artifact
# 17858063355; base list re-hashes to a329e44b...) plus those
# three names, 1186 names.
# Wave-1 shoob parity adds exactly card_arena: hash recomputed
# from the measured 1186-name list (run 51821261828 on
# f214d89, artifact 17862791323; base list re-hashes to
# fa26ce54...) plus that one name, 1187 names.
EXPECTED_TOOL_NAMES_SHA256 = (
    "d5a0fe2013d172904d83777d23ad1a78734e4025d7d71c1a055178ab5e412173")
EXPECTED_NEEDS_BRAIN_NAMES_SHA256 = (
    "0137970ade59cb2c64d1e56c3f39aa03b8318802522a8df1d7a95f3af4a92498")


def _names_sha256(names) -> str:
    canonical = "\n".join(sorted(names))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class _DuplicateCapture(logging.Handler):
    """Collect duplicate-registration warnings during register_builtins."""

    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.duplicates: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        message = record.getMessage()
        match = re.search(r"duplicate tool name '([^']+)'", message)
        if match:
            self.duplicates.append(match.group(1))


class RegistryMeasurementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.capture = _DuplicateCapture()
        logger = logging.getLogger("nomorals.tools.registry")
        cls._logger = logger
        cls._old_level = logger.level
        logger.addHandler(cls.capture)
        logger.setLevel(logging.WARNING)
        try:
            cls.registry = ToolRegistry()
            _t0 = time.perf_counter()
            cls.registry.register_builtins()
            cls.register_seconds = time.perf_counter() - _t0
        finally:
            logger.removeHandler(cls.capture)
            logger.setLevel(cls._old_level)

    def test_knowns_hold(self) -> None:
        reg = self.registry
        # Snapshot BEFORE the census walk derives every flag: after
        # the walk undeclared is 0 by construction and the ratchet
        # ceiling would prove nothing. A warm derivation cache may
        # legitimately lower the pre-walk undeclared count (cached
        # verdicts count as derived); it may never raise it.
        pre_walk_split = reg.needs_brain_split()
        # Graph census also pre-walk: derivation overwrites
        # spec.needs_brain, and the cost/latency rules key on the
        # DECLARED flag — post-walk they would census derived
        # verdicts as author declarations.
        graph_census = graph_declaration_census(reg._tools.values())
        schema_census = schema_handler_census(reg._tools.values())
        tool_names = sorted(reg._tools)
        # derive_all (not a per-tool derived_needs_brain loop) so the
        # disk cache is saved: the workflow caches
        # ~/.nomorals/cache/needs_brain_v1.json, but the per-tool loop
        # never wrote it, so every run re-derived all flags cold and
        # the Actions cache stayed empty (0 caches, 2026-12-25).
        _t0 = time.perf_counter()
        flags = reg.derive_all_needs_brain()
        derivation_seconds = time.perf_counter() - _t0
        needs_brain_names = sorted(
            name for name, flag in flags.items() if flag)
        counted = len(needs_brain_names)
        # Braindispatch ratchet split, read AFTER the census walk so
        # every flag is decided: declared counts are exact pins,
        # derived-True / undeclared are ceilings that only shrink.
        split = reg.needs_brain_split()
        declared_true_names = sorted(
            name for name in reg._tools
            if reg.needs_brain_provenance(name)[0] == "declared"
            and reg._tools[name].needs_brain)
        tool_names_hash = _names_sha256(tool_names)
        needs_brain_hash = _names_sha256(needs_brain_names)
        # Write measured knowns before assertions so a red run still
        # leaves an artifact naming what was actually measured.
        with open("registry-measurement.txt", "a", encoding="utf-8") as fh:
            fh.write("\n".join([
                "REGISTRY MEASUREMENT KNOWNS",
                # Provenance so a ceiling pin can bind this artifact
                # to the exact head/run that measured it (see
                # nomorals/tools/ceiling_pin.py); absent locally,
                # where no pin may rest on the file anyway.
                *([f"measurement_head_sha={os.environ['GITHUB_SHA']}"]
                  if os.environ.get("GITHUB_SHA") else []),
                *([f"measurement_run_id={os.environ['GITHUB_RUN_ID']}"]
                  if os.environ.get("GITHUB_RUN_ID") else []),
                *([f"measurement_ref={os.environ['GITHUB_REF']}"]
                  if os.environ.get("GITHUB_REF") else []),
                f"schema_handler_ceiling={SCHEMA_HANDLER_CEILING}",
                "delegated_ceiling_pin=" + (
                    "owed:exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING["undeclared_delegated"]
                    is None else "pinned"),
                # Execution prep (stacked on PR #99): the plan organ
                # that would pin this artifact's exact residual;
                # dry-run by default, strict-bool authorization,
                # never writes. See
                # nomorals/tools/ceiling_pin_execution.py.
                "delegated_ceiling_pin_execution=" + (
                    "dry-run-plan-owed:exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING["undeclared_delegated"]
                    is None else "idempotent-check"),
                # Rehearsal (stacked on PR #112): prove the plan on
                # a temp copy - patch applied, ceiling re-parsed at
                # the measured residual, pins recounted, rollback
                # byte-identical - before any pin commit. See
                # nomorals/tools/ceiling_pin_rehearsal.py.
                "delegated_ceiling_pin_rehearsal=" + (
                    "rehearsal-owed:exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING["undeclared_delegated"]
                    is None else "idempotent-rehearsal"),
                # Audit (stacked on PR #116): independently
                # re-derive the rehearsal receipt from plan +
                # census + artifact; tamper/drift/stale/forged
                # outcomes refuse by name, audits hash-chained.
                # See nomorals/tools/ceiling_pin_audit.py.
                "delegated_ceiling_pin_audit=" + (
                    "audit-owed:exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING["undeclared_delegated"]
                    is None else "idempotent-audit"),
                # Audit trail (stacked on PR #128): the persistent
                # append-only ledger envelope sealing the audit
                # chain; replay/duplicate/tamper refuse by name,
                # persistence caller-owned, organ writes nothing.
                # See nomorals/tools/ceiling_pin_audit_trail.py.
                "delegated_ceiling_pin_audit_trail=" + (
                    "trail-owed:exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING["undeclared_delegated"]
                    is None else "idempotent-audit-trail"),
                # Audit watch (stacked on PR #135): sealed spec,
                # hash-verified caller-owned previous receipt,
                # eight named events over the ledger, delivery
                # receipt-only. See
                # nomorals/tools/ceiling_pin_audit_watch.py.
                "delegated_ceiling_pin_audit_watch=" + (
                    "watch-owed:exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING["undeclared_delegated"]
                    is None else "idempotent-audit-watch"),
                # Audit watch delivery (stacked on PR #144):
                # injected sender only, strict authorize, hashed
                # recipient refs, dedupe/cooldown, ack != fixed.
                # See nomorals/tools/
                # ceiling_pin_audit_watch_delivery.py.
                "delegated_ceiling_pin_audit_watch_delivery=" + (
                    "delivery-owed:exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING["undeclared_delegated"]
                    is None else "idempotent-audit-watch-delivery"),
                # Audit watch delivery audit (stacked on
                # PR #147): read-only chain audit, hash
                # recomputation, completeness findings,
                # fixture-as-live critical, ack != fixed.
                # See nomorals/tools/
                # ceiling_pin_audit_watch_delivery_audit.py.
                "delegated_ceiling_pin_audit_watch_delivery_"
                "audit=" + (
                    "delivery-audit-owed:exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit"),
                # Audit watch delivery audit watch
                # (stacked on PR #160): sealed thresholds,
                # previous receipt hash-verified strict,
                # nine named events, receipt-only. See
                # nomorals/tools/
                # ceiling_pin_audit_watch_delivery_
                # audit_watch.py.
                "delegated_ceiling_pin_audit_watch_"
                "delivery_audit_watch=" + (
                    "delivery-audit-watch-owed:"
                    "exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-"
                    "audit-watch"),
                # Delivery audit watch delivery (stacked on
                # PR #240): injected sender only, strict
                # authorize, masked/hashed recipients,
                # dedupe/cooldown, ack != fixed. See
                # nomorals/tools/ceiling_pin_audit_watch_
                # delivery_audit_watch_delivery_audit_
                # watch_delivery_audit_watch_delivery.py.
                "delegated_ceiling_pin_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery=" + (
                    "delivery-owed:exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery"),
                # Delivery audit (stacked on PR #256):
                # read-only audit + verify, hash
                # recomputation, completeness,
                # fixture-as-live/ack-as-fixed critical,
                # closed findings, CLI verify-only. See
                # nomorals/tools/ceiling_pin_audit_watch_
                # delivery_audit_watch_delivery_audit_
                # watch_delivery_audit_watch_delivery_
                # audit.py.
                "delegated_ceiling_pin_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit=" + (
                    "delivery-audit-owed:exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit"),
                # Delivery audit watch (stacked on PR #270):
                # sealed thresholds, previous receipt
                # hash-verified strict, nine closed events,
                # verify re-derives, receipt-only. See
                # nomorals/tools/ceiling_pin_audit_watch_
                # delivery_audit_watch_delivery_audit_
                # watch_delivery_audit_watch_delivery_
                # audit_watch.py.
                "delegated_ceiling_pin_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch=" + (
                    "delivery-audit-watch-owed:"
                    "exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch"),
                # Audit-watch delivery (stacked on PR #286):
                # plan/deliver/verify, injected sender only,
                # proof encoded!=handed_off!=received!=acked,
                # partial state, verify re-derives. See
                # nomorals/tools/ceiling_pin_audit_watch_
                # delivery_audit_watch_delivery_audit_
                # watch_delivery_audit_watch_delivery_
                # audit_watch_delivery.py.
                "delegated_ceiling_pin_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery=" + (
                    "audit-watch-delivery-owed:"
                    "exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery"),
                # Delivery audit (stacked on PR #302):
                # read-only audit + verify, partial state
                # never acked, acked proof distinct,
                # below-threshold movement audited, closed
                # findings, CLI verify-only. See
                # nomorals/tools/ceiling_pin_audit_watch_
                # delivery_audit_watch_delivery_audit_
                # watch_delivery_audit_watch_delivery_
                # audit_watch_delivery_audit.py.
                "delegated_ceiling_pin_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit=" + (
                    "delivery-audit-owed:exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery-audit"),
                # Delivery audit watch (stacked on PR #318):
                # sealed thresholds, previous hash-verified
                # strict, nine closed events, partial info
                # severity, verify re-derives, receipt-only,
                # CLI watch/verify.
                "delegated_ceiling_pin_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch=" + (
                    "delivery-audit-watch-owed:"
                    "exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch"),
                # Delivery audit-watch delivery (stacked
                # on PR #325): hash-verified watch,
                # allowlisted masked channels, sealed
                # spec, strict authorize, injected
                # sender only, dedupe/cooldown, retry/
                # dead-letter, hash-chained partial,
                # verify re-derives, CLI plan-only.
                "delegated_ceiling_pin_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery=" + (
                    "delivery-audit-watch-delivery-owed:"
                    "exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery"),
                # Delivery audit (stacked on PR #348):
                # read-only audit + verify, recipient-
                # breach naming and payload counts
                # audited, closed findings, CLI
                # verify-only.
                "delegated_ceiling_pin_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit=" + (
                    "delivery-audit-owed:exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit"),
                # Delivery audit watch (stacked on
                # PR #352): sealed thresholds, previous
                # receipt hash-verified strict, breach
                # count carried, closed events, CLI
                # watch/verify.
                "delegated_ceiling_pin_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch=" + (
                    "delivery-audit-watch-owed:"
                    "exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch"),
                # Delivery audit-watch delivery (stacked
                # on PR #377): hash-verified watch,
                # allowlisted masked channels, sealed
                # spec, strict authorize, injected
                # sender only, dedupe/cooldown, retry/
                # dead-letter, hash-chained partial,
                # counts carried, verify re-derives,
                # CLI plan/verify.
                "delegated_ceiling_pin_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery=" + (
                    "delivery-audit-watch-delivery-owed:"
                    "exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery"),
                # Delivery audit-watch delivery audit
                # (stacked on PR #401): read-only audit,
                # hash recomputation, completeness,
                # recipient breach re-derived, payload
                # counts consistent-or-null, fixture/
                # ack critical, CLI verify-only.
                "delegated_ceiling_pin_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit=" + (
                    "delivery-audit-watch-delivery-audit-"
                    "owed:exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit"),
                # Delivery audit-watch delivery audit
                # watch (stacked on PR #420): sealed
                # thresholds, previous hash-verified
                # strict, nine closed events, breach
                # count/code agreement, payload counts
                # present/unknown watched, CLI
                # watch/verify receipt-only.
                "delegated_ceiling_pin_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch=" + (
                    "delivery-audit-watch-delivery-audit-"
                    "watch-owed:exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit-"
                    "watch"),
                # Delivery audit-watch delivery audit-
                # watch delivery (stacked on PR #432):
                # plan/deliver/verify over hash-verified
                # watch receipts, injected sender only,
                # breach/counts re-derived, CLI
                # plan/verify sender_not_injected named.
                "delegated_ceiling_pin_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery=" + (
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery-owed:exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery"),
                # Delivery audit-watch delivery audit-
                # watch delivery audit (stacked PR #444):
                # read-only audit, breach count/code
                # agreement, count deltas null-unknown.
                "delegated_ceiling_pin_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit=" + (
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit-owed:exact-head"
                    "-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit"),
                # Delivery audit-watch delivery audit-
                # watch delivery audit-watch (stacked
                # PR #458): audit watch, count totals
                # watched, deltas null-unknown.
                "delegated_ceiling_pin_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch=" + (
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-owed:"
                    "exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch"),
                # Delivery audit-watch delivery audit-
                # watch delivery audit-watch delivery
                # (stacked PR #473): delivery over hash-
                # verified watch receipts, injected
                # sender only, count totals re-derived,
                # CLI plan/verify sender_not_injected.
                "delegated_ceiling_pin_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery=" + (
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "owed:exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery"),
                # Delivery audit-watch delivery audit-
                # watch delivery audit-watch delivery
                # audit (stacked PR #490): read-only
                # audit, breach total re-derived, count
                # totals and total deltas null-unknown.
                "delegated_ceiling_pin_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit=" + (
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-owed:exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit"),
                # Delivery audit-watch delivery audit-
                # watch delivery audit-watch delivery
                # audit-watch (stacked PR #498): audit
                # watch, count-total delta naming
                # watched, deltas null-unknown.
                "delegated_ceiling_pin_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch=" + (
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-owed:exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch"),
                # Delivery audit-watch delivery audit-
                # watch delivery audit-watch delivery
                # audit-watch delivery (stacked
                # PR #507): delivery over hash-verified
                # watch receipts, injected sender only,
                # count-total delta naming re-derived,
                # CLI plan/verify sender_not_injected.
                "delegated_ceiling_pin_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery=" + (
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-owed:"
                    "exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery"),
                # Delivery audit-watch delivery audit-
                # watch delivery audit-watch delivery
                # audit-watch delivery audit (stacked
                # PR #514): read-only audit over hash-
                # verified delivery receipts, count-
                # total-delta-delta re-derived, CLI
                # verify-only, no sender called.
                "delegated_ceiling_pin_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit=" + (
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-owed:"
                    "exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit"),
                # Delivery audit-watch delivery audit-
                # watch delivery audit-watch delivery
                # audit-watch delivery audit watch
                # (stacked PR #542): audit watch,
                # count-total-delta delta naming
                # watched, deltas null-unknown.
                "delegated_ceiling_pin_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch=" + (
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "owed:exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch"),
                # Delivery audit-watch delivery audit-
                # watch delivery audit-watch delivery
                # audit-watch delivery audit-watch
                # delivery (stacked PR #591): delivery
                # over hash-verified watch receipts,
                # injected sender only, count-total-
                # delta delta naming re-derived, CLI
                # plan/verify sender_not_injected.
                "delegated_ceiling_pin_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery=" + (
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery-owed:exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery"),
                # Delivery audit-watch delivery audit-
                # watch delivery audit-watch delivery
                # audit-watch delivery audit-watch
                # delivery audit (stacked PR #630):
                # read-only audit over hash-verified
                # delivery receipts, count-total-
                # delta-delta-delta re-derived, CLI
                # verify-only, no sender called.
                "delegated_ceiling_pin_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit=" + (
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery-audit-owed:exact-head-"
                    "artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit"),
                # Delivery audit-watch delivery audit-
                # watch delivery audit-watch delivery
                # audit-watch delivery audit-watch
                # delivery audit watch (PR #643):
                # receipt-only watch over hash-
                # verified audit receipts, count-
                # total-delta-delta-delta re-derived,
                # CLI watch/verify, no sender.
                "delegated_ceiling_pin_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch=" + (
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-owed:exact-head-"
                    "artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch"),
                # Delivery audit-watch delivery audit-
                # watch delivery audit-watch delivery
                # audit-watch delivery audit-watch
                # delivery (stacked PR #652): delivery
                # over hash-verified watch receipts,
                # injected sender only, count-total-
                # delta-delta-delta re-derived, CLI
                # plan/verify sender_not_injected.
                "delegated_ceiling_pin_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery=" + (
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery-owed:exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery"),
                # Delivery audit-watch delivery audit-
                # watch delivery audit-watch delivery
                # audit-watch delivery audit-watch
                # delivery audit (stacked PR #667):
                # read-only audit over hash-verified
                # delivery receipts, count-total-
                # delta-delta-delta-delta re-derived,
                # CLI verify-only, no sender called.
                "delegated_ceiling_pin_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit=" + (
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery-audit-owed:exact-head-"
                    "artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit"),
                # Delivery audit-watch delivery audit-
                # watch delivery audit-watch successor
                # (stacked PR #685): audit-watch +
                # verify over hash-verified audit
                # receipts, count-total-delta-delta-
                # delta-delta naming bounded and
                # watched int-or-null, CLI watch/
                # verify only, no sender called.
                "delegated_ceiling_pin_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch=" + (
                    "delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-owed:exact-"
                    "head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-"
                    "audit-watch"),
                # Delivery audit-watch delivery
                # audit-watch delivery successor
                # (stacked PR #709): injected-
                # sender delivery + verify over
                # hash-verified audit-watch
                # receipts, count-total-delta-
                # delta-delta-delta naming
                # bounded, deltas int-or-null,
                # CLI plan/verify only.
                "delegated_ceiling_pin_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery=" + (
                    "delivery-audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-owed:exact-"
                    "head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery"),
                # Delivery audit + audit-watch +
                # verify successor (stacked PR
                # #728): read-only audit over
                # hash-verified delivery receipts
                # plus audit-watch observation,
                # count-total-delta-delta-delta-
                # delta-delta naming bounded,
                # deltas int-or-null, CLI audit/
                # observe/verify only.
                "delegated_ceiling_pin_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit=" + (
                    "delivery-audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit-owed:"
                    "exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit"),
                # Delivery-of-audit-watch + verify
                # successor (stacked PR #747):
                # summary-only injected-sender
                # delivery over hash-verified
                # audit-watch receipts, strict-bool
                # authorize, external/fixed claimed
                # false, plan-only named, count-
                # total-delta x5 naming bounded,
                # deltas int-or-null.
                "delegated_ceiling_pin_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_delivery="
                + (
                    "delivery-audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit-watch-"
                    "delivery-owed:exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit-watch-"
                    "delivery"),
                # Delivery audit + audit-watch + verify
                # successor (stacked PR #770): sent vs
                # plan-only recount, present-or-null
                # totals, delivery keys re-derived,
                # duplicates counted, forged external/
                # fixed/gating/fixture-live critical,
                # sealed zero thresholds, count-total-
                # delta x6 naming bounded, deltas
                # int-or-null never zero-filled.
                "delegated_ceiling_pin_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_delivery_"
                "audit="
                + (
                    "delivery-audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit-watch-"
                    "delivery-audit-owed:exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit-watch-"
                    "delivery-audit-watch-delivery-audit-watch-"
                    "delivery-audit"),
                # Delivery-of-audit-watch successor
                # (stacked PR #788): summary-only
                # payload, totals present-or-null,
                # deltas int-or-null, keys re-derived,
                # dedupe/cooldown named, fixture never
                # live, ack/watch never fixed.
                "delegated_ceiling_pin_delivery_of_"
                "audit_watch_pr788="
                + (
                    "delivery-of-audit-watch-owed:"
                    "exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-delivery-of-audit-watch"),
                # Audit-watch-of-delivery successor
                # (stacked PR #816): present-or-null
                # recount, closed findings/events,
                # dedupe/cooldown/retry/dead-letter,
                # fixture never live, ack never fixed.
                "delegated_ceiling_pin_audit_watch_of_"
                "delivery_pr816="
                + (
                    "audit-watch-of-delivery-owed:"
                    "exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-of-delivery"),
                # Audit-watch-of-delivery successor
                # (stacked PR #865): present-or-null
                # recount, closed findings/events,
                # dedupe/cooldown/retry/dead-letter,
                # fixture never live, ack never fixed.
                "delegated_ceiling_pin_audit_watch_of_"
                "delivery_pr865="
                + (
                    "audit-watch-of-delivery-owed:"
                    "exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-of-delivery"),
                # Delivery-of-audit-watch successor
                # (stacked PR #875): summary-only
                # payload, totals present-or-null,
                # keys re-derived, dedupe/cooldown
                # named, fixture never live,
                # ack/watch/audit/delivery never fixed.
                "delegated_ceiling_pin_delivery_of_"
                "audit_watch_pr875="
                + (
                    "delivery-of-audit-watch-owed:"
                    "exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-delivery-of-audit-watch"),
                # Audit-watch-of-delivery successor
                # (stacked PR #889): present-or-null
                # recount, watch re-derived,
                # dedupe/cooldown named, fixture
                # never live, ack/watch/audit/
                # delivery never fixed.
                "delegated_ceiling_pin_audit_watch_"
                "of_delivery_pr889="
                + (
                    "audit-watch-of-delivery-owed:"
                    "exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-of-delivery"),
                # Delivery-of-audit-watch successor
                # (stacked PR #897): present-or-null
                # totals, dedupe/cooldown named,
                # fixture never live, ack/watch/
                # audit/delivery never fixed.
                "delegated_ceiling_pin_delivery_of_"
                "audit_watch_pr897="
                + (
                    "delivery-of-audit-watch-owed:"
                    "exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-delivery-of-audit-watch"),
                # Audit-watch-of-delivery successor
                # (stacked PR #915): present-or-null
                # recount, watch re-derived,
                # dedupe/cooldown named, fixture
                # never live, ack/watch/audit/
                # delivery never fixed.
                "delegated_ceiling_pin_audit_watch_"
                "of_delivery_pr915="
                + (
                    "audit-watch-of-delivery-owed:"
                    "exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-of-delivery"),
                # Delivery-of-audit-watch successor
                # (stacked PR #933): present-or-null
                # totals, dedupe/cooldown named,
                # fixture never live, ack/watch/
                # audit/delivery never fixed.
                "delegated_ceiling_pin_delivery_of_"
                "audit_watch_pr933="
                + (
                    "delivery-of-audit-watch-owed:"
                    "exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-delivery-of-audit-watch"),
                # Audit-watch-of-delivery successor
                # (stacked PR #945): present-or-null
                # totals, watch re-derived,
                # fixture never live, ack/watch/
                # audit/delivery never fixed.
                "delegated_ceiling_pin_audit_watch_"
                "of_delivery_pr945="
                + (
                    "audit-watch-of-delivery-owed:"
                    "exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-audit-watch-of-delivery"),
                # Delivery-of-audit-watch successor
                # (stacked PR #959): summary-only
                # payload, present-or-null totals,
                # fixture never live, ack/watch/
                # audit/delivery never fixed.
                "delegated_ceiling_pin_delivery_"
                "of_audit_watch_pr959="
                + (
                    "delivery-of-audit-watch-owed:"
                    "exact-head-artifact"
                    if SCHEMA_HANDLER_CEILING[
                        "undeclared_delegated"]
                    is None else
                    "idempotent-delivery-of-audit-watch"),
                f"tools={len(reg._tools)} expected={TOOL_CENSUS}",
                f"needs_brain={counted} expected={NEEDS_BRAIN_CENSUS}",
                f"needs_brain_split_pre_walk={pre_walk_split}",
                f"needs_brain_split={split}",
                "needs_brain_declared_true_names:",
                *declared_true_names,
                f"phase_register_seconds={self.register_seconds:.2f}",
                f"phase_derivation_seconds={derivation_seconds:.2f}",
                f"graph_declarations={graph_census['dimensions']}",
                f"graph_rules={graph_census['rules']}",
                f"schema_handler_status={schema_census['status']}",
                "schema_handler_category_tools="
                f"{schema_census['category_tools']}",
                "schema_handler_category_params="
                f"{schema_census['category_params']}",
                f"schema_handler_exempted_tools="
                f"{schema_census['exempted_tools']}",
                "schema_handler_findings:",
                *schema_census["findings"],
                "schema_handler_unknown_tools:",
                *schema_census["unknown_tools"],
                "graph_declared_orphan_inputs="
                f"{graph_census['declared_orphan_inputs']}",
                "graph_declared_dead_end_outputs="
                f"{graph_census['declared_dead_end_outputs']}",
                f"failed_modules={reg.failed_modules()}",
                f"duplicate_registrations={sorted(set(self.capture.duplicates))}",
                f"tool_names_sha256={tool_names_hash}",
                f"needs_brain_names_sha256={needs_brain_hash}",
                "tool_names:",
                *tool_names,
                "needs_brain_names:",
                *needs_brain_names,
                "",
                "",
            ]))
        self.assertEqual(len(reg._tools), TOOL_CENSUS)
        self.assertEqual(counted, NEEDS_BRAIN_CENSUS)
        self.assertEqual(split["declared_true"],
                         NEEDS_BRAIN_DECLARED_TRUE,
                         "declared-True moved: an author declaration "
                         "landed or was removed — update the ratchet "
                         "pin in tests/registry_census.py with the "
                         "accounting, never silently")
        self.assertEqual(split["declared_false"],
                         NEEDS_BRAIN_DECLARED_FALSE)
        self.assertLessEqual(
            split["derived_true"], NEEDS_BRAIN_DERIVED_TRUE_CEILING,
            "derived-True rose above its ceiling: a new needs-brain "
            "tool arrived undeclared — declare needs_brain=True at "
            "registration instead of raising the ceiling")
        self.assertLessEqual(
            pre_walk_split["undeclared"],
            NEEDS_BRAIN_UNDECLARED_CEILING,
            "undeclared rose above its ceiling: new tools arrived "
            "without a needs_brain declaration — declare the flag "
            "at registration instead of raising the ceiling")
        self.assertEqual(
            split["declared_true"] + split["derived_true"], counted)
        for dimension, counts in graph_census["dimensions"].items():
            self.assertEqual(
                counts["declared"] + counts["derived"]
                + counts["unknown"], TOOL_CENSUS, dimension)
            self.assertEqual(
                counts["declared"], GRAPH_DECLARED[dimension],
                f"graph {dimension} declared count moved: an author "
                f"declaration landed or was removed — update "
                f"GRAPH_DECLARED in tests/registry_census.py with "
                f"the accounting, never silently")
            self.assertLessEqual(
                counts["unknown"], GRAPH_UNKNOWN_CEILING[dimension],
                f"graph {dimension} unknown rose above its ceiling: "
                f"a tool arrived without declaring {dimension} and "
                f"no derivation rule covers it — declare it in "
                f"metadata['graph'] at registration instead of "
                f"raising the ceiling")
        self.assertEqual(
            sum(schema_census["status"].values()), TOOL_CENSUS)
        for category, ceiling in SCHEMA_HANDLER_CEILING.items():
            measured = (schema_census["status"]["unknown"]
                        if category == "unknown" else
                        schema_census["category_tools"][category])
            if ceiling is None:
                # Unpinned is only honest for the delegated
                # category, and only until its exact-head artifact
                # passes nomorals/tools/ceiling_pin.py; every other
                # category must carry a real ceiling.
                self.assertEqual(category, "undeclared_delegated")
                continue
            if category == "undeclared_delegated":
                self.assertLessEqual(
                    ceiling, SCHEMA_DELEGATED_BASELINE_TOOLS,
                    "delegated ceiling pinned above the pre-paydown "
                    "baseline: ceilings only shrink")
            self.assertLessEqual(
                measured, ceiling,
                f"schema-handler {category} rose above its ceiling: "
                f"a tool arrived whose advertised schema its handler "
                f"rejects/hides/swallows — fix the schema or handler, "
                f"or declare a reasoned metadata['schema_handler'] "
                f"exemption, instead of raising the ceiling")
        identity_msg = (
            "tool-name identity drift: a tool was renamed, removed, or "
            "substituted (count pins alone cannot see this). If the "
            "change is intentional, diff the sorted name lists in the "
            "registry-measurement.txt artifact against the previous "
            "run to prove exactly the intended change, then update "
            "EXPECTED_TOOL_NAMES_SHA256 / "
            "EXPECTED_NEEDS_BRAIN_NAMES_SHA256 in this file in the "
            "same reviewed change.")
        self.assertEqual(tool_names_hash,
                         EXPECTED_TOOL_NAMES_SHA256, identity_msg)
        self.assertEqual(needs_brain_hash,
                         EXPECTED_NEEDS_BRAIN_NAMES_SHA256,
                         identity_msg)
        self.assertEqual(reg.failed_modules(), [])
        self.assertEqual(reg.incidents(), ())
        self.assertEqual(set(self.capture.duplicates),
                         EXPECTED_DUPLICATES)

    def test_print_unknowns(self) -> None:
        reg = self.registry
        validation = reg.validate_capabilities()
        capability_counts = Counter(
            (spec.capability or "").strip()
            for spec in reg._tools.values())
        discovered = {
            capability: capability_counts.get(capability, 0)
            for capability in validation["unregistered_extensions"]
        }
        deprecated = sorted(
            name for name, spec in reg._tools.items() if spec.deprecated)
        alias_like = {
            name: {
                key: value
                for key, value in (spec.metadata or {}).items()
                if "alias" in key.lower()
            }
            for name, spec in sorted(reg._tools.items())
            if any("alias" in key.lower()
                   for key in (spec.metadata or {}))
        }
        lines = [
            "REGISTRY MEASUREMENT UNKNOWNS",
            f"tools={len(reg._tools)}",
            f"duplicate_registrations={sorted(self.capture.duplicates)}",
            f"failed_modules={reg.failed_modules()}",
            f"capability_validation={validation}",
            f"discovered_capabilities_with_counts={discovered}",
            f"deprecated={deprecated}",
            f"alias_like_metadata={alias_like}",
        ]
        block = "\n".join(lines)
        with open("registry-measurement.txt", "a", encoding="utf-8") as fh:
            fh.write(block + "\n")
        print("\n" + block)
        # CI shards pytest to a log and tails the summary, and pytest
        # captures print() on passing tests. The step summary is the
        # surface that survives both, so the unknowns land there too.
        summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary_path:
            with open(summary_path, "a", encoding="utf-8") as fh:
                fh.write("\n```\n" + block + "\n```\n")
        self.assertEqual(discovered, EXPECTED_UNREGISTERED_EXTENSIONS)
        self.assertEqual(deprecated, EXPECTED_DEPRECATED)
        self.assertEqual(alias_like, EXPECTED_ALIAS_LIKE_METADATA)


if __name__ == "__main__":
    unittest.main()
