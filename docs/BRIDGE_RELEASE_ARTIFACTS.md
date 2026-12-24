# Bridge release artifacts — binaries out of git (wave 63)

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
needs owner credentials and is never done implicitly. It refuses
unpinned/mismatched bytes and refuses a stale pin unless
`--allow-stale`.

### Current pin state (wave 63, honest)

`bridge/ARTIFACTS.json` pins the last git-committed binaries
under tag `bridge-2026.12.24.1`, status **`unpublished`** — no
release exists yet, so the fetch leg currently 404s into the
build/setup-card legs. The pinned WhatsApp pair is **stale**
(built 2026-11-23, commit `99fb54ce`, no wave-49 source stamp).
Preferred order: rebuild on a Go host → `--repin` → publish.
Publishing the current pins is only a labelled continuity
release (`--allow-stale`) so an RDP with no Go toolchain keeps
today's behaviour instead of none.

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
