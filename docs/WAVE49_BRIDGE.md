# Wave 49 — WA bridge rebuild pipeline + button emission

## Live bug / audit

Devon WA self-chat `/help`: plain list, no buttons, `wa_page`
token in text. Wave 48 root-fixed the Python evidence ladder and
both bridges' `buttonLines` nav filter **in source** — and noted
"bridge binaries must be rebuilt". Audit of what actually runs:

- **Committed Go binary is a month stale.** `bridge/bin/
  whatsapp-bridge-linux --version` → commit `99fb54ce`, built
  `2026-11-23`; bridge sources moved through waves 26/48 since
  (button pagination, nav-token filter). Nothing detected it: the
  supervisor probe only proved the binary *ran*, the program
  marker `gobridge/1.0.0` is identical in every build, the `status`
  verb reply carried no build block at all (both bridges), and
  `build.sh` overwrote binaries in place stamping commit/built
  only. A stale binary verified exactly like a current one.
- **Node bridge relayed buttons without the `<biz>` node.**
  Interactive/list protobufs alone don't render: receivers require
  the biz binary node beside the message (upstream Baileys later
  grew `getBizNodeForMessage` for this; whatsmeow's
  `GenerateWABinary` adds its own, so Go needs none). Pinned
  Baileys 6.7.24 `relayMessage` added nothing — native/list
  payloads went out structurally invisible on the Node rung.
- **Tap routing double-slash**: a button id authored `/cmd`
  re-entered as `//cmd` on both bridges.
- Payload shapes otherwise correct on both bridges: NativeFlow
  `quick_reply` (`{id, display_text}`, label ≤25, messageVersion
  3, ≤3/page), ListMessage single-select (rowId = command, title
  ≤24, ≤10 rows/page), taps return via list-response /
  interactive-response params → `/<id>` (incl. `wa_page` nav).

## Fix

- **Handshake** (both bridges): build block + Go `--version` now
  carry `source_hash` (sha256 of the exact bridge sources —
  Go: `gobridge/*.go` non-test + `go.mod/go.sum`, stamped via
  `-ldflags`; Node: `bridge/*.mjs` + `package.json`, computed at
  startup; identical digest algorithm, parity-tested) and
  capability flags `unwrap_inbound, buttons_native, buttons_list,
  nav_token_filter, biz_node`. `status` verb replies carry the
  build block on both bridges.
- **Rebuild pipeline** `nomorals/social/chat/
  whatsapp_bridge_rebuild.py` (CLI + `bridge/rebuild.sh` /
  `rebuild.bat`; `gobridge/build.sh` delegates to it):
  `assess_bridge` stale verdict (missing / no stamp / hash
  mismatch / missing caps / manifest sha256 tamper);
  `rebuild_bridge` / `ensure_bridge_current` — Devon
  self-provisions: toolchain check (Go, Node ≥18, deps reported),
  `node --check` all bridge scripts, staged linux+windows builds
  (`GOPROXY=off`, no network; `npm ci` only via `--install-deps`),
  staged `--version` handshake verification **before** swap,
  atomic `os.replace` swap of the pair, previous pair kept in
  `bridge/bin/.backup/`, `bridge/bin/bridge-manifest.json`
  (source hash, commit, per-binary sha256) written atomically,
  any swap failure rolls back, `--rollback` restores,
  `--dry-run` plans only, no-Go machine = named refusal with the
  stale verdict attached, never a silent stale serve. Restarting
  a running bridge onto the new binary stays the supervisor's
  job — a rebuild never kills a live session holder.
- **Adapter names stale bridges**: `WhatsAppAdapter` compares the
  running bridge's status build block against sources on disk
  (cached per identity) → `bridge_stale` reasons + one warning
  log naming the rebuild command.
- **Node biz nodes**: `bizNodesFor` in `relayContent` —
  interactive: `biz > interactive[type=native_flow v=1] >
  native_flow[v=9 name=mixed]`; list: `biz > list
  [type=single_select v=2]`; private chats also carry
  `bot[biz_bot=1]`, groups don't. Edits (protocolMessage) unwrap
  to the edited content.
- **Tap normalisation** both bridges: exactly one leading slash;
  `wa_page` nav taps route as `/wa_page <key> <n>`; nav tokens
  still filtered from every text degradation (`buttonLines`).

## Tests / proof

- `tests/test_wave49_bridge.py` (19) + wave48 suite — **29 passed**
  isolated venv. Fake toolchain legs: handshake parse (old line
  stale), assess verdicts, staged rebuild → atomic swap →
  manifest → already-current no-op → rollback, build-failure and
  bad-handshake never swap, no-Go refusal, dry-run touches
  nothing, Node/Go wire-shape pins, adapter stale verdict,
  Node/Python source-hash parity (real node).
- `node --check` clean on all `bridge/*.mjs`.
- Real check on this tree: `python -m
  nomorals.social.chat.whatsapp_bridge_rebuild --check` →
  **STALE** (commit 99fb54ce, built 2026-11-23, no source stamp,
  all caps unreported), exit 1; toolchain: node v24.22.1 present,
  **no Go toolchain in this VM**, Node deps absent — so the actual
  binary rebuild could not run here and is not claimed.

## Live proof owed

1. On a machine with Go: `bridge/rebuild.sh` (or Devon
   `ensure_bridge_current`), commit rebuilt `bridge/bin/` pair +
   manifest with the sources, restart bridge; `--check` green.
2. Go compile of the wave-49 changes (`go test ./...` in
   `bridge/gobridge`, incl. new buildinfo/messages pins) —
   unverified by compiler in this VM, same as wave 48.
3. Stephanie live: WA self-chat `/help` tappable native buttons,
   Next/Back paging, no `wa_page` text; tap category; monopoly
   menu in a WA group; Node rung buttons render with biz node
   (private + group).
4. Integrator: supervisor/pairing calling `ensure_bridge_current`
   before launch and surfacing `bridge_stale` in /pair + /health
   (outside this builder's file scope).
