"""M-14 lease adjudication for destructive tools (slice 42).

``ToolRegistry.register`` treats a destructive capability
(``fs.delete`` / ``exec.shell`` / ``exec.code`` / ``exec.install`` /
``db.admin`` / ``sys.shutdown`` / ``social.dm`` / ``social.bulk``)
without ``lease_needs`` as undeclared and records it in
``_lease_needs_missing``. Slice 18 measured 74 such tools; this
module adjudicates every one of them, tool by tool, against its
actual destructive scope: (Rebase onto main 7b6a339: +4 tools
main added after slice 42 — host_access, installed_apps,
redteam_run, run_code — adjudicated below, 74 -> 78.)

* ``LEASE_NEEDS`` — tools that genuinely mutate a STATIC named
  resource a second actor could concurrently mutate. A lease on
  that name fences the resource; the call refuses (fail-closed)
  when no lease store is available, so a name goes here only when
  the tool runs with a store AND the fence protects a real race.
  Empty today: none of the 78 qualifies — see the per-tool
  reasons. The table stays so the next genuinely-shared resource
  has somewhere to go instead of a new mechanism.

* ``LEASE_NONE_REASONS`` — tools that genuinely need no lease,
  each with the evidence. ``register`` applies ``lease_needs=()``
  (declared none — visible in the schema, distinct from
  undeclared) for these, so the M-14 summary only ever lists
  tools nobody has adjudicated yet.

Why no tool takes a real lease (checked per tool, not assumed):

* The social bulk family (48 tools) addresses its target at call
  time — a runtime ``chat_key`` / group / user / message. A lease
  names a STATIC resource, and there is no static name for "the
  group this call happens to address"; a lease on ``social`` or
  ``telegram`` would fence nothing real while refusing every
  db-less call under fail-closed. The platform adapter serializes
  per-chat admin actions; the gate is the owner-only capability
  plus confirm, not a resource lease.
* The exec family (23 tools) are execution primitives: the
  command / snippet / plan / repo is a runtime argument. Two
  concurrent runs do not mutate one named thing — the sandbox /
  workspace is the shared surface and it is gated by capability
  + confirm + the caller's grant, not by a lease.
* The db.admin family (5 tools) mutates the state DB, but the
  engine is the fence: SQLite serializes VACUUM / checkpoint
  single-writer (a concurrent attempt errors, never corrupts),
  and the sweeps delete by expiry (idempotent — a re-run is a
  no-op). ``trivia_bank_purge`` is additionally proven invoked
  db-less (``tests/test_wave_burndown.py`` owner-success on a
  bare registry), so a lease would refuse legitimate calls.
* The fs.delete pair: ``fs_delete`` takes a runtime path
  (fingerprint approval gates it); the snapshot prune is
  idempotent and suppresses ``OSError`` on every unlink, so a
  concurrent second prune is a benign no-op by construction.
* ``provisioning_install`` is the sole install actor — the
  provisioning tick never installs (drift / key health / disk
  only) — so there is no second installer to fence against.
* The send-queue drain tick is single-instance (one 15m
  scheduler job) and its seam drain CAS-claims each row
  (a lost CAS skips the row — another engine owns it).

Every reason below was checked against the tool's registration
(module + description in the live registry dump) and, for the
non-obvious ones, the implementation it calls.
"""

from __future__ import annotations

#: Tools with a genuine static named resource to fence.
#: Empty: no tool among the slice-18 74 mutates a static named
#: resource without its own fence (see the reasons). Add entries
#: here — never a blanket lease — when a new tool does.
LEASE_NEEDS: dict[str, tuple[str, ...]] = {}

#: Tool -> why it genuinely needs no lease. Every entry is a
#: declaration (``lease_needs=()``), not a suppressed warning.
LEASE_NONE_REASONS: dict[str, str] = {
    # ── social.bulk: one adapter call, runtime-addressed ──
    "__marketing_send_drain_tick__": (
        "Single-instance 15m scheduler job; the seam drain "
        "CAS-claims each queue row (a lost CAS skips the row — "
        "another engine owns it), so no tool-level lease can "
        "fence anything the row claim does not already fence."),
    "group_cleanup": (
        "Acts on one claimed group (runtime arg) via the "
        "Telegram adapter; no static resource — the group is "
        "addressed at call time."),
    "group_heist": (
        "Game-state moves on a runtime heist/group; the target "
        "is addressed at call time, no static resource."),
    "group_mute": (
        "Mutes one member of one group (runtime args); a local "
        "sanction record plus a platform call, no static "
        "resource to fence."),
    "group_warn": (
        "Warns one member of one group (runtime args); the "
        "sanction is a single-row append on the strike spine, "
        "no multi-step read-modify-write a lease could fence."),
    "marketing": (
        "Action-dispatched organ (AEO/GEO/queue/briefs); the "
        "only mutating send path drains through the CAS-claimed "
        "queue, the rest are reads/briefs — no single static "
        "resource across its actions."),
    "telegram_admin_rights": (
        "Read-only: checks OUR OWN admin rights in a runtime "
        "chat_key. No mutation at all; the SOCIAL_BULK "
        "capability label is coarse."),
    "telegram_ban": (
        "One adapter ban call addressed to a runtime chat_key "
        "+ user; Telegram serializes per-chat admin actions, "
        "no local named resource."),
    "telegram_delete": (
        "One adapter delete call addressed to a runtime "
        "chat_key + message; no local named resource."),
    "telegram_demote": (
        "One adapter demote call addressed to a runtime "
        "chat_key + user; no local named resource."),
    "telegram_forum_topic": (
        "Creates one forum topic in a runtime supergroup; no "
        "local named resource."),
    "telegram_invite_link": (
        "Read-only: returns the invite link of a runtime "
        "chat_key. No mutation; the SOCIAL_BULK label is coarse."),
    "telegram_members": (
        "Read-only: lists members of a runtime chat_key. No "
        "mutation; the SOCIAL_BULK label is coarse."),
    "telegram_pin": (
        "One adapter pin call addressed to a runtime chat_key "
        "+ message; no local named resource."),
    "telegram_promote": (
        "One adapter promote call addressed to a runtime "
        "chat_key + user; no local named resource."),
    "telegram_restrict": (
        "One adapter restrict call addressed to a runtime "
        "chat_key + user; no local named resource."),
    "telegram_unban": (
        "One adapter unban call addressed to a runtime "
        "chat_key + user; no local named resource."),
    "telegram_unpin": (
        "One adapter unpin call addressed to a runtime "
        "chat_key; no local named resource."),
    "tgbot_admin_rights": (
        "Read-only: checks the BOT's own admin rights in a "
        "runtime chat_key. No mutation; SOCIAL_BULK label is "
        "coarse."),
    "tgbot_admins": (
        "Read-only: lists a runtime group/channel's admins via "
        "the bot. No mutation; SOCIAL_BULK label is coarse."),
    "tgbot_ban": (
        "One bot-API ban addressed to a runtime chat_key + "
        "user; no local named resource."),
    "tgbot_copy_message": (
        "One bot-API copy into a runtime chat_key; the copy "
        "stands as the bot's own post, no local resource."),
    "tgbot_create_invite_link": (
        "Mints one additional invite link for a runtime "
        "chat_key; the link is per-chat state on Telegram, no "
        "local named resource."),
    "tgbot_delete": (
        "One bot-API delete addressed to a runtime chat_key + "
        "message; no local named resource."),
    "tgbot_demote": (
        "One bot-API demote addressed to a runtime chat_key + "
        "user; no local named resource."),
    "tgbot_edit_invite_link": (
        "Retunes one invite link the bot created, addressed "
        "to a runtime chat_key + link; no local resource."),
    "tgbot_forum_topic_create": (
        "Creates one forum topic in a runtime supergroup via "
        "the bot; no local named resource."),
    "tgbot_invite_link": (
        "Read-only: returns a runtime group's invite link via "
        "the bot. No mutation; SOCIAL_BULK label is coarse."),
    "tgbot_pin": (
        "One bot-API pin addressed to a runtime chat_key + "
        "message; no local named resource."),
    "tgbot_promote": (
        "One bot-API promote addressed to a runtime chat_key "
        "+ user; no local named resource."),
    "tgbot_restrict": (
        "One bot-API restrict addressed to a runtime chat_key "
        "+ user; no local named resource."),
    "tgbot_revoke_invite_link": (
        "Revokes one invite link of a runtime chat_key; the "
        "link dies on Telegram, no local named resource."),
    "tgbot_set_chat_photo": (
        "Sets one runtime group/channel's photo from a local "
        "image file; no local named resource."),
    "tgbot_unban": (
        "One bot-API unban addressed to a runtime chat_key + "
        "user; no local named resource."),
    "tgbot_unpin": (
        "One bot-API unpin addressed to a runtime chat_key; "
        "no local named resource."),
    "whatsapp_account_label": (
        "One atomic label write on the owner's own paired "
        "account; a single actor, no concurrent renamer to "
        "fence against."),
    "whatsapp_channel_create": (
        "Creates one channel (runtime args) via the WhatsApp "
        "adapter; the channel lives on WhatsApp, no local "
        "named resource."),
    "whatsapp_channel_post": (
        "Posts to one runtime channel via the adapter; no "
        "local named resource."),
    "whatsapp_community_broadcast": (
        "Posts one announcement to a runtime community's "
        "announcement group; no local named resource."),
    "whatsapp_community_create": (
        "Creates one community (runtime args) via the "
        "adapter; no local named resource."),
    "whatsapp_community_link": (
        "Links/unlinks one subgroup into a runtime community; "
        "no local named resource."),
    "whatsapp_group_create": (
        "Creates one group (runtime args) via the adapter; "
        "no local named resource."),
    "whatsapp_group_describe": (
        "Sets one runtime group's description; no local named "
        "resource."),
    "whatsapp_group_invite": (
        "Revokes one runtime group's invite link and mints a "
        "fresh one; the link lives on WhatsApp, no local "
        "named resource."),
    "whatsapp_group_leave": (
        "Leaves one runtime group; no local named resource."),
    "whatsapp_group_members": (
        "Adds/removes/promotes/demotes members of one runtime "
        "group; the members live on WhatsApp, no local named "
        "resource."),
    "whatsapp_group_rename": (
        "Renames one runtime group; no local named resource."),
    "whatsapp_group_settings": (
        "Sets announce/restrict on one runtime group; no "
        "local named resource."),
    # ── exec.code: execution primitives, runtime-addressed ──
    "__redteam_tick__": (
        "Sandboxed loop with fake tools; findings are "
        "appended to the FailureKB (appends never conflict) "
        "and the tick is a single weekly job."),
    "__trigger_fire__": (
        "Fires one trigger by runtime id through the live "
        "engine; the engine owns trigger state and serializes "
        "firing, no registry-level resource to fence."),
    "build_swarm": (
        "Splits a build job into workers over a runtime repo; "
        "the repo is addressed at call time, no static "
        "resource."),
    "code": (
        "Runs Python in a named sandbox session (runtime "
        "arg); the session is the scope, addressed at call "
        "time, no static resource."),
    "code_session": (
        "Read-only: inspects a code-interpreter session "
        "(files, persisted state). No mutation; the "
        "exec.code capability label is coarse."),
    "execute_plan": (
        "Executes a validated JSON coding plan over a runtime "
        "repo with automatic rollback; the repo is addressed "
        "at call time, no static resource."),
    "fleet": (
        "Runs parallel coding agents over a runtime repo; the "
        "repo is addressed at call time, no static resource."),
    "hash_crack": (
        "Pure offline compute: tests candidate plaintexts "
        "against runtime hashes, returns candidates. No "
        "shared mutable state at all."),
    "python_run": (
        "Runs a runtime Python snippet in the sandbox and "
        "returns stdout/stderr; no named resource."),
    "redteam_run": (
        "Runs the defensive self-attack suite against a "
        "sandboxed copy of the agent loop; each run is its own "
        "sandbox and the output is a report. No shared mutable "
        "state, no static named resource."),
    "regex_lab": (
        "Pure compute over runtime input (test/explain/debug "
        "regexes, generate code); no shared mutable state."),
    # ── exec.shell: shell primitives / read-only gates ──
    "apkforge_build": (
        "Builds an APK from runtime inputs; each call yields "
        "a fresh artifact, no shared named resource."),
    "computer": (
        "Drives Devon's own desktop; single actor (Devon "
        "herself) by design, and a per-call lease cannot fence "
        "a multi-call desktop session — a static lease would "
        "be fiction that only adds db-less refusals."),
    "host_access": (
        "Reaches the host machine directly: processes (kill by "
        "runtime PID), services, clipboard, volume, brightness, "
        "camera/mic. Every target is a runtime argument — there "
        "is no static named resource a lease could fence; the "
        "shared surface (the host) is gated by capability + "
        "confirm + the caller's grant, not by a lease."),
    "installed_apps": (
        "Mostly read (inventory list/search); the mutating "
        "action launches one installed app by runtime name "
        "through the computer organ. No static named resource "
        "— the app is addressed at call time."),
    "lint": (
        "Read-only: ruff check + ruff format --check on "
        "runtime paths. No mutation; the exec.shell label is "
        "coarse (it shells out to read)."),
    "ruff_ratchet": (
        "Read-only: compares live ruff findings against "
        "ruff-ratchet.json and returns a report (the tool "
        "calls check_ratchet, never update_ratchet)."),
    "run_tests": (
        "Runs pytest/unittest over runtime paths; each run is "
        "its own invocation with its own output, no shared "
        "named resource."),
    "run_code": (
        "Runs a runtime code snippet in the sandbox and returns "
        "stdout/stderr; the snippet is the runtime arg, no "
        "static resource — same shape as python_run/shell_run."),
    "shell_run": (
        "Runs a runtime shell command in the sandboxed "
        "workspace; the command is the runtime arg, no static "
        "resource."),
    "speak": (
        "Synthesizes runtime text to one audio file per call; "
        "no shared named resource."),
    "transcribe": (
        "Transcribes a runtime audio file and returns text; "
        "no shared mutable state."),
    # ── db.admin: the engine is the fence ──
    "__storage_housekeeping_tick__": (
        "Retention sweep (expired rows — a re-run is a no-op) "
        "plus backup-if-due; single scheduler job, deletes "
        "are by expiry so a concurrent sweep is benign."),
    "__wal_checkpoint__": (
        "PASSIVE checkpoint on the workspace DB; SQLite "
        "serializes checkpoints single-writer and the call "
        "never blocks — the engine is the fence."),
    "storage_prune": (
        "Retention sweep: expired KV/docstore rows, finished "
        "queue rows past retention, blob trash/orphans. "
        "Deletes are by expiry, idempotent by construction."),
    "storage_vacuum": (
        "VACUUM on the state DB; SQLite serializes VACUUM "
        "single-writer — a concurrent attempt errors, never "
        "corrupts — so the engine is the fence."),
    "trivia_bank_purge": (
        "Purge by exact question text (an idempotent delete) "
        "and proven invoked db-less — the owner-success test "
        "calls it on a bare registry — so a lease would refuse "
        "legitimate calls under fail-closed."),
    "games_stat_points": (
        "Owner stat-point reconciliation: backfill applies "
        "pending keyed XP awards and grants owed points "
        "exactly-once (idempotent rerun grants 0, never claws "
        "back, level_applied fences re-grants) and ledger is "
        "a read. SQLite single-writer plus the award ledger "
        "is the fence; no static resource a lease could name."),
    # ── fs.delete ──
    "__snapshot_prune_tick__": (
        "Prune suppresses OSError on every unlink, so a "
        "concurrent second prune is a benign no-op by "
        "construction; single daily job, retention-gated."),
    "fs_delete": (
        "Deletes a runtime path inside the workspace; the "
        "path is the runtime arg and fingerprint approval "
        "gates the call — no static resource to fence."),
    # ── exec.install ──
    "provisioning_install": (
        "Sole install actor: the provisioning tick never "
        "installs (drift / key health / disk only), so there "
        "is no second installer to fence against; pip is the "
        "installer."),
}


def declared_lease_needs(name: str) -> tuple[str, ...] | None:
    """The adjudicated ``lease_needs`` for *name*, or None.

    Returns the real resource tuple for ``LEASE_NEEDS`` tools,
    ``()`` (declared none) for ``LEASE_NONE_REASONS`` tools, and
    ``None`` when the tool has never been adjudicated — the
    caller then records it as M-14 missing, as before.
    """
    if name in LEASE_NEEDS:
        return tuple(LEASE_NEEDS[name])
    if name in LEASE_NONE_REASONS:
        return ()
    return None
