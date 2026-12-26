# Gallery audit watch delivery audit

Stacked successor on PR #174 (`anu/world-gallery-audit-watch-delivery`,
the delivery seam over the canonical PR #162 gallery audit watch
line; PR #159 remains the duplicate whose unique semantics were
folded forward and is **not** closed by this slice). The delivery
seam attempts one hash-verified watch receipt through a
caller-injected sender and issues hash-chained ack/nack receipts.
This slice is the independent read-only audit over those receipts:
the layer that re-derives, after the fact and from caller-owned
state only, whether a delivery history is internally honest.

Same `world_render` tool, no new tool, census 1188/83 unchanged.
Two new actions on the existing organ:

- `action=gallery_audit_watch_delivery_audit` — audit a
  caller-owned sequence of delivery receipts (1..50), with an
  optional `prior_delivery` anchor receipt preceding the sequence
  and an optional `watch_receipt` for cross-binding. Issues a
  hash-bound `world-gallery-audit-watch-delivery-audit/1` receipt.
- `action=gallery_audit_watch_delivery_audit_verify` — re-derive
  an audit receipt (hash, closed finding vocabulary and
  severities, verdict/count consistency, forged-claim fields);
  when the audited receipts ride along it re-runs the audit and
  compares hashes.

No sender is called. No socket is opened. Auditing a delivery
sends nothing, fixes nothing, deploys nothing and publishes
nothing: `live`, `deployed` and `published` are always `False`
and `publish_status` is always `not_published` on every output.

## Why a separate audit

The delivery seam's own verify
(`gallery_audit_watch_delivery_verify`) re-derives one receipt in
isolation: hash, spec seal, attempt chain, status shape. That is
necessary but not sufficient for a caller holding a delivery
*history*:

- A sequence can be individually hash-valid and collectively
  dishonest: the same dedupe key delivered twice inside the
  sealed cooldown, a prior chain that does not bind its
  predecessor, a spec that changed without being marked, a
  clock that runs backwards.
- Status completeness is an algebra, not a shape: `acked` means
  every sealed target's final attempt acked; `partial` means
  some target acked/partial and not all; `dead_letter` means
  every target exhausted its bounded retry or nacked
  non-retryably. A receipt can carry a valid hash over a status
  its own attempt rows contradict — the hash proves the receipt
  was not altered after issue, not that the issuer was honest.
- The expected envelope for each attempt is re-derivable from
  the sealed spec plus the classification. An attempt row whose
  channel, target hash or fixture flag disagrees with the sealed
  spec is evidence the sender was handed something other than
  what the spec sealed, even if every hash recomputes.
- Two claims must stay critical no matter how clean the hashes
  are: a fixture delivery claimed live, and an ack claimed as a
  fix. An ack is the sender's claim that a message landed. It is
  never evidence that the underlying gallery finding is fixed,
  and a fixture sender's ack is never live delivery.

The audit is therefore a second, independent derivation over the
same artifacts, in the same spirit as `gallery_audit` over the
publish packet and `gallery_audit_watch` over audit receipts.

## Inputs and surfaces

Tool / kernel (`world_render`):

```text
action=gallery_audit_watch_delivery_audit
delivery_receipts=<receipt | [receipt, ...] | JSON>   (<= 50)
prior_delivery=<delivery receipt>     (optional anchor)
watch_receipt=<watch receipt>         (optional cross-binding)

action=gallery_audit_watch_delivery_audit_verify
delivery_audit_receipt=<audit receipt>
delivery_receipts=[...]               (optional re-audit)
prior_delivery=...  watch_receipt=... (optional, as above)
```

Plain words name the action; payloads ride POST-only:

- "audit gallery delivery receipts"
- "audit watch delivery receipts"
- "verify audit gallery delivery receipts"

Existing phrases keep their actions: "deliver gallery audit
watch" still delivers (plans), "verify deliver gallery audit
watch" still verifies a delivery receipt, "audit publish packet"
still audits the packet, "watch publish packet audit" still
watches. The audit phrase requires the audit word to govern the
delivery word, so the older verify phrase is not captured.

HTTP (`/v1/devon/world-render`):

- `GET ?action=gallery_audit_watch_delivery_audit` and
  `GET ?action=gallery_audit_watch_delivery_audit_verify` are
  pure-read: with no payload they return a named `rung_down`
  (`valid: false`), never a clean claim. Receipt payloads on a
  query string are refused POST-only, exactly like the packet,
  manifest, watch and delivery payloads before them — receipts
  never ride a URL into logs and history.
- `POST` carries `delivery_receipts`, `delivery_audit_receipt`,
  `prior_delivery` and `watch_receipt` in the JSON body.
  Unknown fields refuse named; inapplicable parameters refuse
  named at the kernel (`delivery_receipts` on `render`,
  `delivery_audit_receipt` on the audit action, a delivery spec
  on the audit action, and so on) — refused, never silently
  ignored.

Register parity: both actions are `MEM_READ`, the graph gains
output `render.gallery_audit_watch_delivery_audit_receipt`, and
the tool function audits from JSON strings. `describe` names the
contract, the receipt cap (50) and the closed finding codes.

An empty sequence is `rung_down` with finding
`delivery_receipts_missing` (info), and a missing audit receipt
on verify is `rung_down` with
`delivery_audit_receipt_missing`. Absence of evidence is named,
never rounded up to clean. A sequence over 50 receipts refuses
named; the audit is never truncated to fit.

## Hash-chain recomputation

For every receipt in the sequence the audit recomputes:

- `delivery_hash` from the receipt core;
- the sealed spec: `spec_hash` from the sealed spec core,
  target count 1..8, channel allowlist
  (`webhook|email|chat|log|pager`), `max_attempts` 1..5,
  `cooldown_seconds` 0..86400, `min_severity` in the severity
  vocabulary, and `retry_delays_s` re-derived from
  `max_attempts` (`0, 30, 120, 600, 1800` prefix);
- the attempt hash chain: the genesis link
  `hash({dedupe_key, prior: prior_delivery_hash})`, each row's
  `prev_attempt_hash` and `attempt_hash`, and the final
  `attempt_chain_hash`;
- `dedupe_key` from `watch_hash + spec_hash`;
- the classification shape: provision in
  `None|provision_regression|provision_appeared`, forged codes
  inside the closed forged set, `forged_claim` consistent with
  `forged_codes`, severity in vocabulary. An unverifiable-watch
  `rung_down` must carry no classification — it could not have
  derived one;
- across the sequence: each receipt's `prior_delivery_hash`
  binds its predecessor (or the supplied anchor for the first),
  `spec_changed` matches sealed-spec movement when the chain
  binds, `delivery_now` never regresses, and no `delivery_hash`
  repeats.

## Expected envelopes re-derived

The seam hands the injected sender an envelope binding channel,
raw `target_ref`, label, fixture flag, watch hash, primary
event, events, provision direction, forged codes, severity,
alert, digest, attempt number, dedupe key, `deployed: false`,
`published: false` and `ack_is_not_fixed: true`. Raw target
refs never ride in receipts, so the audit re-derives the
expected envelope with the sealed `target_hash` in place of the
raw ref and hashes it; the audit receipt records the expected
envelope hashes per receipt. Every attempt row must match its
expected envelope on channel, target hash and fixture flag —
drift is `envelope_mismatch` (high), even when the row's own
hash recomputes, because a rehashed lie is still a lie about
what was sealed.

## Ack/nack/partial/dead-letter completeness

Per sealed target, attempt rows must be numbered `1..n` in
order, `n` within the sealed `max_attempts`, with the terminal
algebra the seam can actually produce:

- `acked` / `partial` rows are terminal: no later attempt for
  that target (`attempt_after_terminal`);
- a retryable `nacked` / `failed` row before the bound must be
  followed by a retry row (`retry_missing`); a non-retryable
  nack/fail is terminal;
- a target ending `failed`/`nacked` is `dead_letter` only when
  non-retryable or the bound is exhausted, otherwise
  `dead_letter_without_exhaustion`;
- every sealed target has attempt rows on an attempted receipt
  (`target_missing_attempts`), and unattempted statuses
  (`planned`, `suppressed`, `rung_down`) carry none
  (`attempts_on_unattempted_status`), while attempted statuses
  without rows are `attempted_status_without_attempts`.

The overall status is then re-derived with the seam's exact
algebra — all targets acked → `acked`; any acked/partial →
`partial`; all dead-letter → `dead_letter`; otherwise
`failed` — and compared with the recorded status
(`status_inconsistent`) and the recorded `target_statuses`
(`target_status_inconsistent`). Reason and authorization must
agree with the path taken: `planned` only when not authorized,
attempt rows only under strict authorization, `no_sender_injected`
rung-down only when authorized, suppression only for
`below_min_severity` or `dedupe_cooldown`, and the severity
gate is re-checked against the sealed `min_severity`
(`severity_gate_violation`, `suppressed_without_cause`).
`ack_ref_hash`, when present, must be a sha256 hex digest —
raw ack references never ride a receipt.

## Dedupe/cooldown, forged exempt

Across the sequence, a repeat of the same `dedupe_key` inside
the sealed cooldown after an `acked`/`partial`/`planned`/
`attempted` predecessor must have been suppressed; a second
delivery is `dedupe_cooldown_violation` (high). The one
exemption is the PR #159 fold the seam already implements:
a standing forged claim alarms every poll and is exempt from
dedupe/cooldown suppression. The audit mirrors it in both
directions — a forged repeat inside cooldown audits clean, and
a forged claim recorded as suppressed by `dedupe_cooldown` is
`forged_claim_suppressed`, **critical**: silencing a forged
publish alarm is exactly the failure the exemption exists to
prevent. A suppression claiming `dedupe_cooldown` that the
prior receipt does not establish (different dedupe key, or
outside cooldown) is `suppressed_without_cause`. When either
clock reading is absent the seam treats the repeat as inside
cooldown, and the audit does the same — absence of a timestamp
never manufactures permission to re-deliver.

## Critical claims

These findings are critical regardless of hash validity,
because no recomputation can make them true:

- `deployed_claim_forged`, `published_claim_forged`,
  `publish_status_claim_forged` — this organ never deploys or
  publishes; only a host receipt outside it can change that,
  and a delivery ack is not a host receipt;
- `live_claim_forged` — live delivery is not verifiable by
  this organ and is never claimed;
- `fixture_as_live` — a fixture-spec delivery claimed live, or
  carrying a non-fixture outcome reason; a fixture sender's
  ack is a rehearsal, never live delivery;
- `ack_as_fixed_claim` — any `fixed`/`ack_fixed`/
  `finding_fixed`/`resolved_by_ack`/`remediated` claim riding
  the receipt, or an envelope asserting `ack_is_not_fixed:
  false`. Ack != fixed, always;
- `forged_claim_suppressed` — above.

Verdicts follow the gallery audit convention: any critical →
`critical`; else any high → `failed`; else medium/low →
`warnings`; else `clean`. `valid` is true only for `clean` or
`warnings`. The digest is a single escaped line naming verdict,
receipt count, statuses and severity counts, ending
`ack!=fixed fixture!=live deployed=false published=false`.

## Secret/path refusal, no echo

Before any finding is recorded, the whole input — receipts,
anchor, watch receipt — is scanned for secrets and filesystem
paths: private-key blocks, provider token shapes, bearer
tokens, `api_key`/`password`/`secret`/`token`-style assignments
(including a sealed label naming a token, matching the seam's
own label refusal), home/root/etc/tmp/private paths, Windows
paths and `file://` URLs, plus secret-named keys. A hit
refuses the audit outright naming only the field path; the
value is never echoed in the refusal, a finding, the digest or
the audit receipt. The audit receipt itself contains only
hashes, counts, statuses, closed finding codes and fixed detail
strings — no caller free text rides it at all, so there is
nothing to escape and nothing to leak. Verify applies the same
scan to the audit receipt.

## Closed finding vocabulary

Findings are `{code, severity, receipt_index, detail}` with
code and severity pinned in one table
(`DELIVERY_AUDIT_FINDING_SEVERITY`, named in `describe` caps).
Critical: the six claims above. High: kind/shape mismatch,
delivery/spec/attempt hash and chain mismatches, channel
outside allowlist, status/reason outside vocabulary, attempts
missing/invalid, sequence gaps, attempts after terminal,
missing retries, retry bound exceeded, attempts on
unattempted status, attempted status without attempts, status
and target-status inconsistency, missing target attempts,
dead-letter without exhaustion, envelope mismatch, dedupe-key
mismatch, classification mismatch, watch binding mismatch,
unverifiable watch delivered anyway, severity-gate violation,
suppression without cause, dedupe/cooldown violation, prior
chain break, duplicate receipt, fixture-flag mismatch,
authorization inconsistency. Medium: unknown fields,
unmarked spec change, clock regression, retry-delay drift,
carried-prior mismatch. Low: malformed `ack_ref_hash`. Verify
rejects any audit receipt whose findings leave this vocabulary
or whose severities drift from the table.

## Watch cross-binding

When the caller supplies the watch receipt, it is hash-verified
first. If it verifies, every audited receipt must bind its
`watch_hash` and its classification must re-derive exactly
from it (`_delivery_classify`: events, primary event, alert,
provision direction, regressed/appeared formats, forged codes,
severity) — a classification the watch cannot produce is
`classification_mismatch`. If the supplied watch does not
verify, any receipt that was not `rung_down` is
`watch_receipt_unverifiable` (high): delivery proceeded on a
watch nobody could check. Without a supplied watch, the audit
still recomputes everything internal to the receipts and names
the absent binding by recording `watch_hash: null` in the
audit receipt rather than claiming a check it did not run.

## Receipt and verify

The audit receipt (`world-gallery-audit-watch-delivery-audit/1`)
binds: receipts checked, their delivery hashes in order,
status counts, attempts checked, expected envelope hashes per
receipt, anchor and watch hashes, findings, severity counts,
verdict, validity, digest, the always-false claim fields, the
proof line, and `delivery_audit_hash` over the core. Verify
re-derives the hash, vocabulary, severities, counts, verdict
and validity, and the claim fields; with the audited receipts
(and anchor/watch) supplied it re-runs the audit and requires
the identical `delivery_audit_hash` (`reaudit_hash_mismatch`
otherwise). A tampered audit receipt therefore fails verify
named, and a clean verify still certifies only internal
consistency of caller-owned receipts — never live delivery,
never a fix, never deployment.

## Census and recount

No new tool: two actions on `world_render`, census 1188 tools /
83 needs-brain unchanged, pinned in `tests/registry_census.py`.
Recount is delta-derived on the PR #174 head and CI-unproven
until exact-head measurement: +6 test functions (61,249 →
61,255, same 3,095 test files), +1,590 non-blank non-comment
Python lines (2,894,300 → 2,895,890; `nomorals/` 1,942,229 →
1,943,340), same 7,201 files / 4,063 `nomorals/` files (this
doc is markdown). README and `docs/SUITE_RUNTIME.md` carry the
delta-derived numbers with the measurement still owed, per the
standing convention on this stack.
