# Overlay delivery14 audit14 + audit-watch14 recount

Stacked successor over PR752 (plain-word overlay delivery14,
head 338686c50091443fd1216f62c5d8d9e52d234d13). This layer is a
delivery audit plus audit-watch recount over delivery14 outputs
and receipts. It sends nothing, stores nothing, registers no
census tool, and earns no census credit:
`census_credit` is `none_overlay_audit_only` everywhere, because
the overlay is NOT census credit. `fixed_claimed` is False, ack
is not fixed, watch/cleared is not fixed, fixture is not live,
and the unkeyed sha256 audit/watch ids are consistency checks,
not authenticity proofs. A caller who rehashes a softened
receipt is named only where re-derivation under the sealed
thresholds contradicts the claimed status, events, findings or
totals; that limit is stated rather than hidden.

## Surfaces

- `ov14_audit(receipts, plan, watch)` — read-only recount.
- `verify_ov14_audit(audit, receipts, plan, watch)` — exact
  re-derivation and comparison, refusing by name.
- `ov14_watch(previous_audit, receipts, plan, watch, ...)` —
  receipt-only audit-watch with sealed zero thresholds.
- `verify_ov14_watch(receipt, previous_audit, receipts, plan,
  watch)` — thresholds read from the sealed core, re-derived.
- `ov14_audit_spec()` — sealed spec, pure read.
- `ov14_dispatch(phrase, ...)` — plain-word dispatcher over
  exact sealed phrases only.

Identifiers are abbreviated (`ov14_*`, every new ref at most
255 bytes); the delivery14 public names are resolved by
construction inside the module instead of being re-spelled at
their full length. The dispatcher is library wiring: it is not
a registered census tool (`register` is
`not_registered_no_census_credit`) and it is not claimed wired
HTTP (`endpoint_wiring` is `library_only_not_wired_http`).
Endpoint parity is named honestly in the spec: audit, watch,
verify and spec are GET pure reads; delivery is POST-only and,
over HTTP or plain words, has no sender seam, so the delivery
phrase refuses `sender_not_injected` and never fakes a send.
Only a host-injected sender in code may send, through the
delivery14 execute path.

## Envelope keys re-derived

The audit core seals `envelope_keys` with the sorted plan keys,
the sorted watch keys, and the sealed delivery14 receipt
envelope key list. Every receipt whose key set differs from
that envelope increments `envelope_mismatch_total` and raises
the critical `envelope_keys_mismatch` finding. Unknown or
secret-shaped keys are counted, never echoed: neither the key
name nor its value enters the audit, the watch, the spec or a
refusal. Non-mapping receipts count as envelope mismatches and
tampered receipts. The plan itself is re-verified against its
audit-watch before any receipt is trusted; a tampered plan
refuses `plan_tampered` with no partial audit.

## Present-or-null totals, unknown never zero-filled

Derived totals are present-or-null. With no verified receipt,
`acknowledged_chunks_total`, `attempts_total`,
`retry_attempts_total`, `dead_letter_chunks_total`,
`nack_receipts_total`, `partial_receipts_total`,
`retry_exhausted_receipts_total`,
`cooldown_violation_pairs_total`, `ack_replay_receipts_total`,
`unattempted_chunks_total`, `zero_ack_receipts_total`,
`host_zero_ack_receipts_total`,
`duplicate_ack_hash_set_total` and
`duplicate_host_acknowledged_total` are all `None`, and the
matching present flags (`ack_replay_present` unless the sealed
plan already proves it, `unattempted_chunks_present`,
`zero_ack_present`, `host_zero_ack_present`) are `None` too.
Unknown is never zero-filled: an empty or fully tampered
receipt set does not read as zero dead letters, zero nacks or
zero host zero-ack. Direct counts of the input itself
(`receipts`, `verified`, `tampered`, `host_acknowledged`,
`fixture_delivered`, `duplicate_receipt_id_total`,
`envelope_mismatch_total`, forged-claim totals) stay integers
because they are known from the input, not inferred.

`host_zero_ack_present` / `host_zero_ack_receipts_total` carry
the delivery14 present-or-null semantics forward: re-derived
only from verified host receipts whose acknowledged chunk
count is a verified integer zero with chunks present. No
verified receipts means null. A verified fixture receipt, even
a fixture zero-ack, is not host zero-ack and leaves the flag
`False` when other verified receipts exist. Malformed or
unknown acknowledged counts are never counted as zero.

## Duplicate keys counted

Duplicates are counted, not merely named.
`duplicate_receipt_id_total` counts receipt ids beyond the
first occurrence. `duplicate_ack_hash_set_total` counts
distinct verified receipts replaying an identical non-empty
ack-hash set. `duplicate_host_acknowledged_total` counts
verified host acknowledgements beyond the first. The matching
findings (`duplicate_receipt_id`, `duplicate_ack_hash_set`,
`duplicate_host_acknowledged_delivery`) stay in the closed
findings vocabulary, and the ack-hash and host-ack duplicates
are critical. A second host acknowledgement is therefore
visible as a number an operator can trend, not only a flag.

## Forged claims are critical

A receipt claiming `fixed` or `resolved` raises the critical
`ack_claimed_fixed` finding and increments
`fixed_claims_total`. A fixture receipt claiming
sender-acknowledged proof or an external send raises the
critical `fixture_claimed_live` finding and increments
`fixture_live_claims_total`. `forged_claims_present` summarizes
both. The audit and watch themselves always carry
`fixed: False`, `resolved: False`, `fixed_claimed: False`,
`ack_is_fixed: False` and `fixture_is_live: False`; a previous
audit that flips any of those fails the intact check and the
watch refuses `previous_audit_tampered`. Softened findings, a
forged clean status, zero-filled unknown totals, or receipts
that moved since the audit refuse in verify by exact key name.

## Completeness recount

Per verified receipt the recount re-derives dead-letter chunks,
terminal nacks (`sender_raised` / `ack_shape_invalid`), retry
attempts (attempts minus acknowledged minus dead-letter),
partial acknowledgement, acknowledged-chunk gap, ack replay
sealed in plan and receipt core, unattempted chunks
(chunk count minus a verified in-range attempted count),
zero-ack, host zero-ack, and retry exhaustion against the
sealed `max_attempts`. Across receipts it re-derives multiple
host attempts, duplicate host acknowledgement, duplicate
ack-hash sets, missing delivery time, and cooldown violation
pairs from adjacent time-ordered distinct verified host
receipts inside the sealed plan cooldown. Unknown or
out-of-range inputs to any of these derivations are never
counted and never zero-filled as the benign value. Status is
`clean` only with at least one verified host
sender-acknowledged receipt and no findings; otherwise
`attention`. Counts and hashes only: no recipient ref, chunk
text, ack ref or raw error ever enters the audit.

## Sealed zero thresholds and the watch

The watch defaults are sealed zero thresholds:
`max_tampered` is 0 and every `require_*` /
`require_no_*` threshold is True. Thresholds are sealed into
the watch core hash, validated strict-bool / strict-int, and
refuse named (`*_must_be_bool`, `max_tampered_not_int`,
`max_tampered_negative`, `max_tampered_cap_exceeded`), never
clamped. A `require_no_*` threshold alerts when its total is
not verified zero, `None` included, and
`require_no_host_zero_ack_delivery` alerts when
`host_zero_ack_present` is not `False`; unknown cannot pass a
zero threshold by being absent. Events are a closed vocabulary
(baseline, no_change, status change, new/resolved findings,
critical present/cleared, threshold breach, host-ack
gain/loss/missing, receipt count change, and the completeness
present events). The previous audit is hash-verified against
the closed envelope, findings vocabulary and critical subset
before comparison and must bind the same delivery plan, else
`previous_audit_plan_mismatch`. A quiet watch proves sender
acknowledgement at most, never recipient receipt and never
fixed; fixture delivery never satisfies the host-ack
requirement.

## Plain words

Sealed phrases: `audit overlay delivery14 receipts`,
`watch overlay delivery14 audit`,
`verify overlay delivery14 audit`,
`verify overlay delivery14 watch`,
`overlay delivery14 audit spec`, and
`deliver overlay delivery14` (which refuses
`sender_not_injected`). Unknown phrases refuse
`unknown_plain_word` with no echo of the input. Missing
dispatch inputs refuse `dispatch_inputs_missing`. These
phrases are declarations for the dispatcher, not census
examples and not census credit.

## Honesty limits

This layer is encoded proof over receipts the caller supplies.
It does not prove a recipient received anything, does not make
fixture evidence live, does not turn an ack into a fix, and
does not authenticate receipts: the hashes are unkeyed.
Live proof, host sender behaviour and recipient receipt remain
separate jobs, named rather than claimed. Census is unchanged
and ceilings are never raised by this layer; doc counts in
README and SUITE_RUNTIME are delta-derived from the added test
file and code, and remain CI-unproven until the exact-head
measurement run completes. Queued measurement is not green.

## Finding-by-finding operator notes

- `receipt_tampered`: closed-vocabulary finding, re-derived from verified receipts or forged-claim inspection as described above; it blocks `clean`, appears in new/resolved watch diffs, and is never softened by verify. Its presence is evidence about the supplied receipts only, not about recipient receipt, not a fix claim, and not census credit.
- `fixture_claimed_live`: closed-vocabulary finding, re-derived from verified receipts or forged-claim inspection as described above; it blocks `clean`, appears in new/resolved watch diffs, and is never softened by verify. Its presence is evidence about the supplied receipts only, not about recipient receipt, not a fix claim, and not census credit.
- `ack_claimed_fixed`: closed-vocabulary finding, re-derived from verified receipts or forged-claim inspection as described above; it blocks `clean`, appears in new/resolved watch diffs, and is never softened by verify. Its presence is evidence about the supplied receipts only, not about recipient receipt, not a fix claim, and not census credit.
- `envelope_keys_mismatch`: closed-vocabulary finding, re-derived from verified receipts or forged-claim inspection as described above; it blocks `clean`, appears in new/resolved watch diffs, and is never softened by verify. Its presence is evidence about the supplied receipts only, not about recipient receipt, not a fix claim, and not census credit.
- `partial_delivery_present`: closed-vocabulary finding, re-derived from verified receipts or forged-claim inspection as described above; it blocks `clean`, appears in new/resolved watch diffs, and is never softened by verify. Its presence is evidence about the supplied receipts only, not about recipient receipt, not a fix claim, and not census credit.
- `failed_delivery_present`: closed-vocabulary finding, re-derived from verified receipts or forged-claim inspection as described above; it blocks `clean`, appears in new/resolved watch diffs, and is never softened by verify. Its presence is evidence about the supplied receipts only, not about recipient receipt, not a fix claim, and not census credit.
- `duplicate_receipt_id`: closed-vocabulary finding, re-derived from verified receipts or forged-claim inspection as described above; it blocks `clean`, appears in new/resolved watch diffs, and is never softened by verify. Its presence is evidence about the supplied receipts only, not about recipient receipt, not a fix claim, and not census credit.
- `duplicate_host_acknowledged_delivery`: closed-vocabulary finding, re-derived from verified receipts or forged-claim inspection as described above; it blocks `clean`, appears in new/resolved watch diffs, and is never softened by verify. Its presence is evidence about the supplied receipts only, not about recipient receipt, not a fix claim, and not census credit.
- `duplicate_ack_hash_set`: closed-vocabulary finding, re-derived from verified receipts or forged-claim inspection as described above; it blocks `clean`, appears in new/resolved watch diffs, and is never softened by verify. Its presence is evidence about the supplied receipts only, not about recipient receipt, not a fix claim, and not census credit.
- `acknowledged_chunk_gap`: closed-vocabulary finding, re-derived from verified receipts or forged-claim inspection as described above; it blocks `clean`, appears in new/resolved watch diffs, and is never softened by verify. Its presence is evidence about the supplied receipts only, not about recipient receipt, not a fix claim, and not census credit.
- `multiple_host_attempts`: closed-vocabulary finding, re-derived from verified receipts or forged-claim inspection as described above; it blocks `clean`, appears in new/resolved watch diffs, and is never softened by verify. Its presence is evidence about the supplied receipts only, not about recipient receipt, not a fix claim, and not census credit.
- `cooldown_violation`: closed-vocabulary finding, re-derived from verified receipts or forged-claim inspection as described above; it blocks `clean`, appears in new/resolved watch diffs, and is never softened by verify. Its presence is evidence about the supplied receipts only, not about recipient receipt, not a fix claim, and not census credit.
- `delivery_time_missing`: closed-vocabulary finding, re-derived from verified receipts or forged-claim inspection as described above; it blocks `clean`, appears in new/resolved watch diffs, and is never softened by verify. Its presence is evidence about the supplied receipts only, not about recipient receipt, not a fix claim, and not census credit.
- `no_host_acknowledged_delivery`: closed-vocabulary finding, re-derived from verified receipts or forged-claim inspection as described above; it blocks `clean`, appears in new/resolved watch diffs, and is never softened by verify. Its presence is evidence about the supplied receipts only, not about recipient receipt, not a fix claim, and not census credit.
- `only_fixture_delivery`: closed-vocabulary finding, re-derived from verified receipts or forged-claim inspection as described above; it blocks `clean`, appears in new/resolved watch diffs, and is never softened by verify. Its presence is evidence about the supplied receipts only, not about recipient receipt, not a fix claim, and not census credit.
- `dead_letter_present`: closed-vocabulary finding, re-derived from verified receipts or forged-claim inspection as described above; it blocks `clean`, appears in new/resolved watch diffs, and is never softened by verify. Its presence is evidence about the supplied receipts only, not about recipient receipt, not a fix claim, and not census credit.
- `retry_attempts_present`: closed-vocabulary finding, re-derived from verified receipts or forged-claim inspection as described above; it blocks `clean`, appears in new/resolved watch diffs, and is never softened by verify. Its presence is evidence about the supplied receipts only, not about recipient receipt, not a fix claim, and not census credit.
- `fixture_delivery_present`: closed-vocabulary finding, re-derived from verified receipts or forged-claim inspection as described above; it blocks `clean`, appears in new/resolved watch diffs, and is never softened by verify. Its presence is evidence about the supplied receipts only, not about recipient receipt, not a fix claim, and not census credit.
- `nack_present`: closed-vocabulary finding, re-derived from verified receipts or forged-claim inspection as described above; it blocks `clean`, appears in new/resolved watch diffs, and is never softened by verify. Its presence is evidence about the supplied receipts only, not about recipient receipt, not a fix claim, and not census credit.
- `partial_present`: closed-vocabulary finding, re-derived from verified receipts or forged-claim inspection as described above; it blocks `clean`, appears in new/resolved watch diffs, and is never softened by verify. Its presence is evidence about the supplied receipts only, not about recipient receipt, not a fix claim, and not census credit.
- `retry_exhausted_present`: closed-vocabulary finding, re-derived from verified receipts or forged-claim inspection as described above; it blocks `clean`, appears in new/resolved watch diffs, and is never softened by verify. Its presence is evidence about the supplied receipts only, not about recipient receipt, not a fix claim, and not census credit.
- `cooldown_violation_present`: closed-vocabulary finding, re-derived from verified receipts or forged-claim inspection as described above; it blocks `clean`, appears in new/resolved watch diffs, and is never softened by verify. Its presence is evidence about the supplied receipts only, not about recipient receipt, not a fix claim, and not census credit.
- `ack_replay_present`: closed-vocabulary finding, re-derived from verified receipts or forged-claim inspection as described above; it blocks `clean`, appears in new/resolved watch diffs, and is never softened by verify. Its presence is evidence about the supplied receipts only, not about recipient receipt, not a fix claim, and not census credit.
- `unattempted_chunks_present`: closed-vocabulary finding, re-derived from verified receipts or forged-claim inspection as described above; it blocks `clean`, appears in new/resolved watch diffs, and is never softened by verify. Its presence is evidence about the supplied receipts only, not about recipient receipt, not a fix claim, and not census credit.
- `zero_ack_present`: closed-vocabulary finding, re-derived from verified receipts or forged-claim inspection as described above; it blocks `clean`, appears in new/resolved watch diffs, and is never softened by verify. Its presence is evidence about the supplied receipts only, not about recipient receipt, not a fix claim, and not census credit.
- `host_zero_ack_present`: closed-vocabulary finding, re-derived from verified receipts or forged-claim inspection as described above; it blocks `clean`, appears in new/resolved watch diffs, and is never softened by verify. Its presence is evidence about the supplied receipts only, not about recipient receipt, not a fix claim, and not census credit.
