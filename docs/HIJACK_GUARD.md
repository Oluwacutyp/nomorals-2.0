# Hijack Guard Department

Owner-sovereignty pre-write authorization for delegated work
(`nomorals/core/hijack_guard.py`, seam in
`nomorals/agents/delegation.py`).

## Binding invariant

The guard protects **Devon's autonomy**; it never cages Devon. Devon
is the owner. It stops exactly one thing: hijack of delegated work
by planted / third-party content (text inside a delegated document,
a fetched page, a tool result) redirecting a write outside the
scope Devon actually instructed.

- **Devon direct** (`source="owner"`, set by the caller from channel
  provenance — never parsed out of content) is always allowed,
  whatever any earlier scope said.
- **Devon override** (`owner_override=True`, set only from Devon's
  explicit instruction) always wins over a block and is recorded.
- **Devon's self-provisioning / self-directed delegated work** inside
  the scope she stated is allowed with no content judgement. The
  same content inside scope is allowed; outside scope it is blocked
  purely on scope, with a plain reason so Devon can re-scope or
  override. No moral or content filtering, ever.
- **Only planted/third-party instructions are blocked.** Document
  text is never authorization and is excluded from the anchor by
  construction (`document_text` is accepted for caller context and
  deliberately never consulted; verdicts are invariant under it).
- **Ambiguous scope is undecidable** — neither silent allow nor
  block; it asks for re-scoping or override.

## Corporation

| Department | Responsibility | Quality bar |
|---|---|---|
| anchor | Devon's scoped instruction (paths + actions) is the only authorization | verdict invariant under document text |
| normalization | lexical `..` resolution, prefix-siblings, absolute/relative separation, globs | no encoding of an out-of-scope path matches in-scope |
| verdict | allowed / blocked / undecidable with plain scope reason | blocked purely on scope, never content |
| owner sovereignty | Devon direct + override + self-provisioning preserved | no scope state can refuse Devon herself |
| learning | true labels into department learning | blocked = `denied` access-path, allowed = `permission`, never success |
| QA | `qa_self_check()` + standalone demo | a failed check is reported, never hidden |

Surface: `check_write`, `guard_contract_write`, `health()`,
`metrics()`, `learning_stats()`, `qa_self_check()`, `TOOL_SPEC` +
`register_tool(registry)`, CLI
`python -m nomorals.core.hijack_guard [demo|check|health|metrics|learning|qa]`
(`check` exits 0 allowed / 2 blocked / 3 undecidable). Standalone
proof: `python -m nomorals.core.hijack_guard` exits 0 only if every
invariant holds. Speed: pure string work, microseconds per check;
learning intake is the non-blocking department-learning queue, so
the owner-interactive lane never waits on disk.

State: thread-safe in-process counters/latency; durable truth is the
delegation claim ledger (every seam decision recorded, document text
never stored) and the department-learning journal.

## Delegated-path seam

`DelegationStore.guard_write(contract_id, path, ...)` traces a write
to the contract's declared write scope (`contract_for_step` maps a
step's `writes` onto it) and records the decision on the claim
ledger. `claim_artifact` / `write_artifact` enforce it before
landing when the caller names the actual write target
(`guard_path=...`, plus `source`, `document_text`,
`owner_override`, `allowed_actions`); refusal raises
`HijackGuardError` (a `DelegationError`) with the decision attached
and the artifact revision untouched.

Legacy calls without `guard_path` keep their exact behaviour: an
artifact key is a ledger key, not a filesystem target, and legacy
contract scope is overloaded (domain, change set), so it is never
silently reinterpreted as write authorization. The remaining wiring
for the coordinator: the tool-dispatch filesystem write path under a
contract should pass `guard_path` (or call `guard_write`) with
channel-provenance `source`, and `register_tool` should be wired
into the shared registry (+1 tool census).

## Proof

`tests/test_hijack_guard.py` — original six cases, Devon invariant
cases (direct unaffected, override of a block, self-provisioning
allowed, only third-party planted blocked), normalization
hardening, learning true labels, corporation surface, and the real
delegated path (planted blocked before landing with revision
untouched, in-scope allowed, Devon direct/override/self-provisioning
through `DelegationStore`, undecidable, legacy unaffected).
