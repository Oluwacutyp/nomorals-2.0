# scam department

Descriptor-driven scam-signal scoring over any text/URL/listing,
plus the complete corporation around it.

## Surface

- Library: `from nomorals.scam import assess, assess_listing,
  assess_url, extract_urls, status, caps` (unchanged), chat
  surface `control_scam` / `scam_buttons` (`/scam`), CLI `nm scam`,
  brain tool `scam_assess`.
- Department surface: `python -m nomorals.scam
  [demo|doctor|health|json]`.

## Corporation

| Specialist | Responsibility |
|---|---|
| signals | descriptor table (data), token-overlap scoring, structural URL checks, corroboration thresholds |
| surface | `/scam` chat rendering, buttons, options |
| verdict_store | `intel.VerdictStore`: durable verdict journal (text hash, not body), owner feedback precision/recall, allow/block lists |
| identity | homoglyph/typosquat domains, email-header SPF/DKIM/DMARC + alignment, indicator extraction |
| campaign | parallel batch assessment, shared-indicator clustering, auditable explain |
| pipeline | parallel lanes, profile-aware sizing, owner override unlimited |
| metrics/learning | per-action counters, health, shared `department_learning.record_outcome` success **and** failure |
| qa | `qa_self_check` gate + standalone proof |

Heuristic honesty: a clean score does not prove safety; sender
identity and live feeds are separate evidence, stated in every
verdict. Owner allow/block lists always win over heuristics and
are recorded as owner decisions. Lane width:
`NM_SCAM_WORKERS` or `workers=` overrides without limit
(`0` = unlimited); capability never shrinks with the profile.

Standalone proof: `python -m nomorals.scam demo`.
