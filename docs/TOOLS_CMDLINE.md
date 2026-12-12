# Tools + cmdline parity

The surface every other round plugs into: Devon's brain-tool registry
(`nomorals/tools/`, 837-tool census from the registry round) and the
`nm` CLI (`nomorals/cmdline/`, 186 canonical verbs incl. `partner`/`ci`,
parser = dispatch = `CLI_ALIASES`, enforced by test).

## Revived dead surfaces

- `nm models setup <hf-repo> [--gguf-file X]` — register → download →
  verify → promote → boot contract. The handler always existed; the
  parser rejected it.
- `nm models doctor` — ping every provider for real (`_cmd_models_doctor`
  had zero callers).
- `nm models --set-provider <p> [--fallback-chain a,b]` /
  `--clear-provider` — the CLI twin of chat `/model`, writing the same
  kv override store. Documented for a long time before it existed.
- `nm partner ask "<msg>"` · `proposals` · `approve <id>` · `deny <id>`
  · `mode [off|suggest|auto]` · `status` — handler and docs existed,
  no verb did.
- `nm reason "<question>" [--strategy …] [--depth N] [--json]` and
  `nm reason eval` — real reasoning engine + trace (was a stub
  returning ok). `nm workspace [status|stores|disk]` — measured home,
  stores, database, disk (was a stub).
- `nm ci check [paths] [--json]` + `ci_contract` brain tool — the
  thin-caller workflow contract checker was test-only.
- `nm commands --parity [--json]` — CLI vs chat vs brain-tool audit
  with named gaps. `core.command_inventory.inventory()` now computes
  real `unclassified` drift when given a reviewed known set (it used
  to hardcode `[]`), and classifies brain tools against both surfaces.
- `nm tools --search <q> [--limit N]` (0 = unlimited) and `--json`
  for the plain listing.

Discovery: `tools_list`/`help` brain tools now exist (the brain was
told to call them; they didn't), string-form parameter specs parse to
real types+descriptions (`any` params 1,636 → 96), junk `wave50_ping`
removed, stale tool-count pins (814/821 in 60 files) re-pinned to 886.

## Caps

No hard caps: analytics `--limit 0` = unlimited (operator cap only via
`NM_ANALYTICS_MAX_LIMIT>0`), autonomy ledger / proxy receipts limits
uncapped (0 = unlimited), failures grade window via `NM_FAILURES_RING`
(0 = unlimited, default), analytics tables respects `--limit`.
Completion recurses the full parser tree (nested groups complete in
bash/zsh/fish/powershell; zsh carries real help text).

## Try it

```
nm models doctor
nm models --set-provider groq --fallback-chain openrouter
nm partner status
nm partner ask "what are you working on?"
nm reason "should the scheduler retry or page first?" --strategy critique
nm workspace stores
nm ci check
nm commands --parity
nm tools --search memory
nm completion zsh > ~/.zsh/completions/_nm
```
