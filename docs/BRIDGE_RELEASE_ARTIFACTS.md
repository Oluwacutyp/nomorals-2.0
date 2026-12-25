# Bridge release artifacts — binaries out of git (wave 63; publish gates wave 81)

## Why

The four Go bridge binaries in `bridge/bin/` total ~64 MB
(`whatsapp-bridge-linux` 27.8 MB, `whatsapp-bridge.exe` 28.0 MB,
`desktop-bridge-linux` 5.6 MB, `desktop-bridge.exe` 5.0 MB) and
were committed to git. Every rebuild re-committed them, so packs
grew forever and pulls onto a nearly-full RDP had to replace a
running 28 MB exe — a major cause of the disk-full pull pain.

Going forward the binaries are **not tracked**:
`.gitignore` covers `bridge/bin/*` (only `.gitkeep` is tracked),
and wave 63 `git rm --cached`'d the four binaries (local files
kept). **History is not rewritten** — that needs Stephanie's
separate approval. Old packs still carry the old blobs, so an
existing clone does not shrink and a fresh clone still downloads
history; this stops the growth and makes every future pull small.
A history rewrite (e.g. `git filter-repo`) remains an owner
decision with force-push consequences for every clone.

## The route (one ladder, every surface)

`nomorals/bridge_artifacts.py` owns provisioning. The install
path never changes — every existing locator (pairing supervisor,
computer provision, wave-49 rebuild, chat doctor) still resolves
`bridge/bin/<name>`:

1. **Present** — binary already in `bridge/bin/` → used as-is.
   (A present binary that differs from the pin is kept; staleness
   verdicts stay with the wave-49 rebuild pipeline.)
2. **Fetch** — versioned GitHub Release asset, verified against
   the sha256 + size pin in the tracked `bridge/ARTIFACTS.json`
   before an atomic install. No pin → no fetch (Devon never
   installs an unverified binary). Checksum/size mismatch →
   download discarded, nothing installed, fall through.
   **Unpublished pin → fetch skipped entirely** (wave 81): while
   `status` is not `published` there is no release to download,
   so Devon goes straight to build instead of burning a
   guaranteed-404 round-trip. An explicit owner coordinate
   override (`NM_BRIDGE_ARTIFACT_REPO`/`_TAG`/`_BASE_URL`)
   re-enables fetch — the owner is pointing at a real release.
3. **Build** — from in-repo Go sources: WhatsApp via the wave-49
   pipeline (`bridge/rebuild.sh|.bat`), desktop via
   `computer.provision.build_bridge`.
4. **Setup card** — labelled fallback naming the reason, the one
   command, the build-from-source route, and the release state.
   Never a silent stub; never "re-pull the repo" (the binaries
   are no longer in the repo to pull).

Wiring: pairing supervisor self-provisions once per missing
state before `/pair` can fail; `computer.provision.ensure_bridge`
fetches before building; the rebuild pipeline fetches when no Go
toolchain exists and re-assesses (fetched-but-stale stays
refused). One command on the owner host:

```
bridge/fetch.sh            # Windows: bridge\fetch.bat
python -m nomorals.bridge_artifacts --ensure --all [--check|--fetch-only|--all-platforms|--json]
```

Profile-aware sizing: capability is identical on termux / laptop
/ workstation; only fetch chunk size, timeout and parallelism
adapt (serial on termux, up to 4 parallel on workstation).

## Owner controls (env, read fresh)

| Variable | Effect |
|---|---|
| `NM_BRIDGE_PROVISION_STOP=1` | Owner stop: no fetch, no build. A present binary still serves. Labelled everywhere. |
| `NM_BRIDGE_FETCH=off` | Fetch leg only off; build-from-source remains. |
| `NM_BRIDGE_ARTIFACT_REPO` / `_TAG` / `_BASE_URL` | Release coordinates override (fork, mirror, older pinned release). Base URL must be https on a GitHub host. |
| `NM_BRIDGE_ARTIFACT_TOKEN` | Bearer token for a private repo's release download; sent only to github.com, never logged. |

## Cutting a release (producer)

```
bridge/rebuild.sh --force        # fresh, source-stamped binaries (needs Go)
python -m nomorals.bridge_artifacts --repin --tag bridge-YYYY.MM.DD.N
python -m nomorals.bridge_artifacts --publish-plan
# run the printed `gh release create …` with owner credentials,
# then flip "status" to "published" in bridge/ARTIFACTS.json and commit
```

`--publish-plan` stages the four pinned binaries +
`SHA256SUMS` + `ARTIFACTS.json` under `bridge/bin/release-assets/`
(gitignored) and prints the exact `gh` command; upload itself
needs owner credentials and is never done implicitly.

Wave-81 publish gates (every failure named; stale-class gates
downgrade to labelled warnings only under `--allow-stale`
continuity, completeness/pin-byte/target gates never do):

* **Completeness** — exactly the four expected assets pinned
  (whatsapp+desktop × linux+windows), pin identity
  bridge/platform/arch + sha256 + size well-formed, tag/repo
  valid, present bytes matching their pin.
* **Source-hash** — `sources_hash_at_pin` equals the current
  `bridge/gobridge` + `bridge/desktopbridge` source hash.
* **Pins** — recorded `bridge_pins` equals the current registry
  (Baileys/whatsmeow/sqlite/Go/Node floor).
* **Native handshake** — each native-platform binary's
  `--version` is executed and must prove the current source
  hash (WhatsApp: + capabilities + whatsmeow pin; desktop: +
  protocol 1 — desktop gained `--version` in wave 81, stamped
  via `-ldflags` commit/built/source by
  `computer.provision.build_bridge`, mirroring WhatsApp).
  Cross-platform assets cannot execute on the producer host;
  their proof is the sha256 pin + completeness, named in the
  plan (`handshake_scope`).
* **Target** — the printed command is
  `gh release create <tag> … --target <full HEAD sha>` and the
  bridge tree (manifest, both Go source dirs, `package.json`)
  must be clean vs HEAD: commit the repin/sources first so the
  tag describes the pinned bytes. Release `--notes` carry the
  target commit, every asset sha256, source hashes and pins
  (plus the continuity warnings under `--allow-stale`), so the
  release page itself is auditable.

### Current pin state (wave 81, honest)

`bridge/ARTIFACTS.json` pins tag **`bridge-2026.12.25.1`**,
status **`unpublished`** — no release exists yet, so fetch is
skipped (wave 81) and hosts build from source or land on the
setup card. `stale_pin: false`. Recorded pins: Baileys 7.3.0,
whatsmeow `v0.0.0-20261222190848-64f7de68a738`, sqlite v1.64.0,
Go 1.27.3, Node floor 20 — matching the current registry.
WhatsApp pair (28,550,453 / 28,759,552 bytes) is current with
gobridge sources (`45060db5…`). **Desktop pair is now behind**:
wave 81 added the desktop `--version` handshake, so
desktopbridge sources moved (`69a9e30c…` at pin →
`f119941a…` current) and the pinned desktop binaries print no
handshake. `--publish-plan` therefore refuses today naming
exactly that (source-hash + handshake + dirty-tree gates).
Producer order to publish: commit wave 81 → rebuild desktop
(both platforms, stamped) → `--repin --tag bridge-YYYY.MM.DD.N`
→ commit manifest → `--publish-plan` → run the printed
`gh release create … --target <HEAD>` → flip `status` to
`published` and commit. Publishing the current pins as-is is
only a labelled continuity release (`--allow-stale`, warnings
in the release notes).

### ⚠ Pulling the wave-63 commit deletes local binaries

Git removes tracked files deleted upstream: when a host pulls
the commit that untracks `bridge/bin/*`, its local copies are
deleted (if unmodified). Devon self-provisions at next launch
(fetch → build), but until a release is published a host with
no Go toolchain lands on the setup card. So: **publish the
release before/with the wave landing**, or copy `bridge/bin/`
aside before pulling and run `bridge/fetch.bat` after.

## Tests

`tests/test_wave63_bridge_artifacts.py` — fake fetcher/builder
legs only (no network, no credentials): fetch+verify, checksum
and size rejection, no-pin refusal, 404→build, no-build→setup
card, owner stop, fetch-off, present-binary untouched, profile
sizing, repin/publish-plan gates, pairing + provision + rebuild
wiring, gitignore/untracked pins.
`tests/test_wave81_bridge_legacy_prep.py` — wave-81 gates:
unpublished fetch-skip (+ override re-enables), publish
completeness/source-hash/pins/native-handshake/target gates,
`--target` + notes hashes in the `gh` command, desktop
`--version` parser, legacy-gate custom storage path,
department `live_rows` count. Desktop Go handshake:
`bridge/desktopbridge/main_test.go`.
