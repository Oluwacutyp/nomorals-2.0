# family department

The complete family corporation: a private multi-person household
with per-person state, roles, a closed tool allowlist and kid-safe
filtering — plus the corporation around the specialists, built so
nothing private can leak through it.

- `members.py` — household roster, owner controls, audit log.
- `store.py` — per-person directories; shared/private visibility
  enforced on every read; profiles; atomic writes.
- `roles.py` / `policy.py` — owner > adult > teen > child;
  permissions in code; closed capability allowlist, default-deny.
- `registry.py` — the closed family tool allowlist; authority is
  always the roster record, never a claimed role. Every tool
  outcome records into department learning (counts/error types
  only; denied = access-path slice).
- `safety.py` / `locales.py` — locale-aware kid-safe filtering
  (child refused, teen masked); N locale packs, Nigeria default,
  never a boundary.
- `department.py` — the corporation: `SPECIALISTS` registry,
  scope-isolated pipeline (owner-private vs group vs
  visible-to-actor: `member_digests`, `shared_board`,
  `search_visible`, `kid_safe_scan_many`, `audit_digest`),
  counts-only scope-keyed `DigestCache`, schema-versioned
  scope-labelled exports with a leak validator
  (`export_household` / `validate_export`), integrity supervision
  (`integrity_check`, corrupt per-person file quarantine),
  per-person parallel lanes with per-key FIFO and an owner lane,
  metrics/health (counts only), recovery, department learning that
  cannot leak (no free-text detail parameter exists), QA
  (`qa_self_check`) and the standalone proof.
  `run_department_action` + `TOOL_SPEC` are the owner-side
  department surface for coordinator wiring — they must **never**
  be added to the family tool allowlist or capabilities.

Scope isolation: group scope is shared-items only (even for the
owner), owner-private scope is roster-owner only, and digests/search
return only what the actor may already see. Learning, metrics and
health carry counts and error types only — no person ids, item ids,
titles or bodies.

Standalone: `python -m nomorals.family [demo|doctor|health|json]`
— isolated temp household, no credentials or network, serial-vs-
parallel digest timing with identical counts, isolation checks in QA.

Owner sovereignty: `NM_FAMILY_WORKERS` overrides lane width without
limit (`0` = unlimited, sized to the work); profile-aware
runtime-tune sizing adapts width only — capability is invariant on
every profile.
