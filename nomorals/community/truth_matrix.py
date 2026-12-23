"""Community command truth matrix — what is enforced, what is
decoration, with evidence (wave 17, builder K).

Stephanie's charge: almost everything groups/communities is
decoration.  This module is the audit's answer in data: every
command on the groups & communities surface (control.LIST_GROUPS)
plus every direct game command (control.GAME_COMMANDS), each with
where it is declared, where its handler lives, what actually
enforces it, where its state persists, a proof test, and a
verdict:

* ``enforced`` — handler + enforcement point + persistence all
  real; the command does what its help says.
* ``read-only`` — renders real recorded/computed state; changes
  nothing (not decoration: the data is live).
* ``partial`` — works, but a named slice is missing, capped, or
  display-only; ``note`` says which, ``seam`` says the exact
  integrator change (outside community/) that closes it.
* ``platform-limited`` — real where the platform supports it,
  honestly absent/refused where it does not.
* ``decoration`` — declared/stored/displayed with no enforcement
  behind it.  No command currently earns this verdict; the
  settings that do are in :data:`SETTING_TRUTH`.

Public-first multi-tenant law (Stephanie 2026-12-23): groups are
not Stephanie's rooms — group owner/admins are the principals,
config/data are tenant-isolated per group, and a stranger admin
must be able to trust that a setting they flip does something.
A dead switch is therefore a tenant-facing lie, not a cosmetic
bug; every dead/partial setting is labelled here until wired.

The matrix is data, not prose: ``tests/test_wave17_community_truth.py``
pins it complete against the live catalog (a new group/game
command with no row fails), pins every handler/declared/proof
path to a real file, and renders ``docs/COMMUNITY_TRUTH_MATRIX.md``
from :func:`render_markdown` so doc and data cannot drift.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any

__all__ = [
    "TruthRow",
    "ROWS",
    "SETTING_TRUTH",
    "DOMAIN_TRUTH",
    "PRINCIPAL_TRUTH",
    "TENANT_ISOLATION",
    "BOT_RIGHTS_CHECKLIST",
    "ONBOARDING_TRUTH",
    "onboarding_checklist",
    "verdict_counts",
    "games_allowed",
    "game_gate",
    "digest_policy",
    "digest_decision",
    "DIGEST_POLICIES",
    "render_markdown",
]

VERDICTS = ("enforced", "read-only", "partial",
            "platform-limited", "decoration")


@dataclass(frozen=True)
class TruthRow:
    command: str
    family: str
    declared: str      # file:line in the catalog
    handler: str       # file:line of the handler
    enforcement: str   # what actually makes it true
    persistence: str   # where state lives across restart
    proof_test: str    # test file that exercises it
    verdict: str
    note: str = ""
    seam: str = ""     # exact integrator change for partial rows


# (command, family, declared, handler, enforcement, persistence,
#  proof_test, verdict, note, seam)
_RAW: tuple[tuple[str, ...], ...] = (
    ('rules', 'group', 'nomorals/social/chat/control.py:1061', 'nomorals/agents/partner/runtime_group.py:4093', 'handler over group surface state', 'group store JSON', 'tests/test_group_surface.py', 'partial', 'wave19: /rules renders moderation_truth_lines (flood action, repeats, link-open/allowlist, filters incl. OFF stages) and labels written rules admin-enforced; prose itself is still never machine-enforced', 'none for the render (group_surface.rules_text); prose enforcement is an admin act by design'),
    ('member', 'governance-read', 'nomorals/social/chat/control.py:1062', 'nomorals/agents/partner/runtime_group.py:4114', 'surface member ledger / roster records', 'group store JSON (per-group entry)', 'tests/test_group_surface.py', 'read-only', '', ''),
    ('lookup', 'dossier', 'nomorals/social/chat/control.py:1063', 'nomorals/agents/partner/runtime_group.py:4148', 'live platform reads + recorded dossier; estimates labelled, some rungs consent/operator-gated', 'member ledger + lookup records', 'tests/test_group_member_resolution.py', 'partial', 'some rungs operator/consent-gated; account-age is a labelled estimate, phone shown only to operator/group-admin/self', 'none (labelled at runtime)'),
    ('phone', 'dossier', 'nomorals/social/chat/control.py:1064', 'nomorals/agents/partner/runtime_group.py:5057', 'live platform reads + recorded dossier; estimates labelled, some rungs consent/operator-gated', 'member ledger + lookup records', 'tests/test_group_member_resolution.py', 'partial', 'carrier/identity rungs depend on external providers and consent; labelled estimates, never faked', 'none (labelled at runtime)'),
    ('glog', 'audit-log', 'nomorals/social/chat/control.py:1065', 'nomorals/agents/partner/runtime_group.py:6990', 'held audit ring written by every sanction/settings path; log channel is pull-only by design', 'group store audit ring + log_channel settings', 'tests/test_group_loglocks.py', 'enforced', '', ''),
    ('gsettings', 'group', 'nomorals/social/chat/control.py:1091', 'nomorals/agents/partner/runtime_group.py:7497', 'handler over group surface state', 'group store JSON', 'tests/test_group_surface.py', 'partial', 'wave19: group_surface.apply_setting_verb owns games/goodbye/digest/captcha-question verbs (write+audit+persist); captcha rotates, goodbye_text renders; games purse gated in surface, game-command dispatch not yet gated', 'integrator: runtime /gsettings dispatch tries surface.apply_setting_verb(key, verb, rest) first (None = fall through); runtime game dispatch refuses when not surface.game_gate(key, command)[allowed] in group chats'),
    ('strikes', 'governance-read', 'nomorals/social/chat/control.py:1073', 'nomorals/agents/partner/runtime_group.py:20275', 'surface member ledger / roster records', 'group store JSON (per-group entry)', 'tests/test_group_surface.py', 'read-only', '', ''),
    ('setlog', 'audit-log', 'nomorals/social/chat/control.py:1066', 'nomorals/agents/partner/runtime_group.py:7122', 'held audit ring written by every sanction/settings path; log channel is pull-only by design', 'group store audit ring + log_channel settings', 'tests/test_group_loglocks.py', 'enforced', '', ''),
    ('unsetlog', 'audit-log', 'nomorals/social/chat/control.py:1067', 'nomorals/agents/partner/runtime_group.py:7168', 'held audit ring written by every sanction/settings path; log channel is pull-only by design', 'group store audit ring + log_channel settings', 'tests/test_group_loglocks.py', 'enforced', '', ''),
    ('log', 'audit-log', 'nomorals/social/chat/control.py:1068', 'nomorals/agents/partner/runtime_group.py:7242', 'held audit ring written by every sanction/settings path; log channel is pull-only by design', 'group store audit ring + log_channel settings', 'tests/test_group_loglocks.py', 'enforced', '', ''),
    ('nolog', 'audit-log', 'nomorals/social/chat/control.py:1069', 'nomorals/agents/partner/runtime_group.py:7246', 'held audit ring written by every sanction/settings path; log channel is pull-only by design', 'group store audit ring + log_channel settings', 'tests/test_group_loglocks.py', 'enforced', '', ''),
    ('lock', 'locks', 'nomorals/social/chat/control.py:1070', 'nomorals/agents/partner/runtime_group.py:7262', 'media/content lock check on the message path (group_defense)', 'group settings locks block', 'tests/test_group_loglocks.py', 'enforced', '', ''),
    ('unlock', 'locks', 'nomorals/social/chat/control.py:1071', 'nomorals/agents/partner/runtime_group.py:7335', 'media/content lock check on the message path (group_defense)', 'group settings locks block', 'tests/test_group_loglocks.py', 'enforced', '', ''),
    ('locks', 'locks', 'nomorals/social/chat/control.py:1072', 'nomorals/agents/partner/runtime_group.py:7378', 'media/content lock check on the message path (group_defense)', 'group settings locks block', 'tests/test_group_loglocks.py', 'enforced', '', ''),
    ('recheck', 'join-gate', 'nomorals/social/chat/control.py:1074', 'nomorals/agents/partner/runtime_group.py:15257', 'join acceptance criteria + raid burst sensor on join events', 'group settings acceptance block + join queue records', 'tests/test_group_join_acceptance.py', 'enforced', '', ''),
    ('joinq', 'join-gate', 'nomorals/social/chat/control.py:1075', 'nomorals/agents/partner/runtime_group.py:15608', 'join acceptance criteria + raid burst sensor on join events', 'group settings acceptance block + join queue records', 'tests/test_group_join_acceptance.py', 'enforced', '', ''),
    ('captcha', 'group', 'nomorals/social/chat/control.py:1076', 'nomorals/agents/partner/runtime_group.py:15306', 'handler over group surface state', 'group store JSON', 'tests/test_group_surface.py', 'partial', 'wave19: question mode rotates valid questions in order across joins and failed attempts (durable per-group sequence); hold/attempts cap/blocked persisted; standalone CaptchaGate admitted-set is in-memory', 'integrator: on captcha_answer pending+rotated, re-send result[challenge] to the member'),
    ('raidtime', 'join-gate', 'nomorals/social/chat/control.py:1077', 'nomorals/agents/partner/runtime_group.py:15690', 'join acceptance criteria + raid burst sensor on join events', 'group settings acceptance block + join queue records', 'tests/test_group_join_acceptance.py', 'enforced', '', ''),
    ('raidactiontime', 'join-gate', 'nomorals/social/chat/control.py:1078', 'nomorals/agents/partner/runtime_group.py:15722', 'join acceptance criteria + raid burst sensor on join events', 'group settings acceptance block + join queue records', 'tests/test_group_join_acceptance.py', 'enforced', '', ''),
    ('autoantiraid', 'join-gate', 'nomorals/social/chat/control.py:1079', 'nomorals/agents/partner/runtime_group.py:15755', 'join acceptance criteria + raid burst sensor on join events', 'group settings acceptance block + join queue records', 'tests/test_group_join_acceptance.py', 'enforced', '', ''),
    ('console', 'admin-console', 'nomorals/social/chat/control.py:1080', 'nomorals/agents/partner/runtime_group.py:10757', 'admin-gated handlers over the same settings/sanction stores the message path reads', 'group store + sanction ledger', 'tests/test_group_controls.py', 'enforced', '', ''),
    ('groups', 'governance-read', 'nomorals/social/chat/control.py:1081', 'nomorals/agents/partner/runtime_group.py:10832', 'surface member ledger / roster records', 'group store JSON (per-group entry)', 'tests/test_group_surface.py', 'read-only', '', ''),
    ('ghealth', 'governance-read', 'nomorals/social/chat/control.py:1082', 'nomorals/agents/partner/runtime_group.py:10882', 'surface member ledger / roster records', 'group store JSON (per-group entry)', 'tests/test_group_surface.py', 'read-only', '', ''),
    ('digest', 'group', 'nomorals/social/chat/control.py:1083', 'nomorals/agents/partner/runtime_group.py:11015', 'handler over group surface state', 'group store JSON', 'tests/test_group_surface.py', 'partial', 'wave19: surface.digest_policy/digest_decision is the platform-agnostic decision (always|only-when-mentioned|never) and /gsettings digest verb writes it; WhatsApp tick enforces it, Telegram digest path not proven to consult it', 'integrator: telegram digest tick/command consults surface.digest_decision(key, mentions=..., decisions=...) before building/sending'),
    ('community', 'admin-console', 'nomorals/social/chat/control.py:1084', 'nomorals/agents/partner/runtime_group.py:12266', 'admin-gated handlers over the same settings/sanction stores the message path reads', 'group store + sanction ledger', 'tests/test_group_controls.py', 'enforced', '', ''),
    ('gbackup', 'admin-console', 'nomorals/social/chat/control.py:1085', 'nomorals/agents/partner/runtime_group.py:11349', 'admin-gated handlers over the same settings/sanction stores the message path reads', 'group store + sanction ledger', 'tests/test_group_controls.py', 'enforced', '', ''),
    ('undonotice', 'admin-console', 'nomorals/social/chat/control.py:1086', 'nomorals/agents/partner/runtime_group.py:15087', 'admin-gated handlers over the same settings/sanction stores the message path reads', 'group store + sanction ledger', 'tests/test_group_controls.py', 'enforced', '', ''),
    ('flag', 'reputation', 'nomorals/social/chat/control.py:1087', 'nomorals/agents/partner/runtime_group.py:15832', 'staged flags admin-confirmed; reputation record restricts until cleared; appeals lift bans on approval', 'reputation book + BanList appeals (bans.json)', 'tests/test_group_reputation.py', 'enforced', '', ''),
    ('rep', 'reputation', 'nomorals/social/chat/control.py:1088', 'nomorals/agents/partner/runtime_group.py:16013', 'staged flags admin-confirmed; reputation record restricts until cleared; appeals lift bans on approval', 'reputation book + BanList appeals (bans.json)', 'tests/test_group_reputation.py', 'enforced', '', ''),
    ('repclear', 'reputation', 'nomorals/social/chat/control.py:1089', 'nomorals/agents/partner/runtime_group.py:16103', 'staged flags admin-confirmed; reputation record restricts until cleared; appeals lift bans on approval', 'reputation book + BanList appeals (bans.json)', 'tests/test_group_reputation.py', 'enforced', '', ''),
    ('repdismiss', 'reputation', 'nomorals/social/chat/control.py:1090', 'nomorals/agents/partner/runtime_group.py:16136', 'staged flags admin-confirmed; reputation record restricts until cleared; appeals lift bans on approval', 'reputation book + BanList appeals (bans.json)', 'tests/test_group_reputation.py', 'enforced', '', ''),
    ('balance', 'economy-read', 'nomorals/social/chat/control.py:1092', 'nomorals/agents/partner/runtime_group.py:21284', 'computed live from the ledger (treasury = pseudo-member balance, circulation, holders, policy)', 'per-group economy ledger JSON', 'tests/test_group_economy_system.py', 'read-only', '', ''),
    ('mine', 'economy', 'nomorals/social/chat/control.py:1094', 'nomorals/agents/partner/runtime_group.py:21606', 'GroupEconomy ledger: paired legs, balance-checked, op-id idempotent; governance threshold gates big treasury spends', 'per-group economy ledger JSON', 'tests/test_group_economy_system.py', 'enforced', '', ''),
    ('work', 'economy', 'nomorals/social/chat/control.py:1095', 'nomorals/agents/partner/runtime_group.py:21640', 'GroupEconomy ledger: paired legs, balance-checked, op-id idempotent; governance threshold gates big treasury spends', 'per-group economy ledger JSON', 'tests/test_group_economy_system.py', 'enforced', '', ''),
    ('pay', 'economy', 'nomorals/social/chat/control.py:1097', 'nomorals/agents/partner/runtime_group.py:21712', 'GroupEconomy ledger: paired legs, balance-checked, op-id idempotent; governance threshold gates big treasury spends', 'per-group economy ledger JSON', 'tests/test_group_economy_system.py', 'enforced', '', ''),
    ('gshop', 'economy', 'nomorals/social/chat/control.py:1098', 'nomorals/agents/partner/runtime_group.py:21758', 'GroupEconomy ledger: paired legs, balance-checked, op-id idempotent; governance threshold gates big treasury spends', 'per-group economy ledger JSON', 'tests/test_group_economy_system.py', 'enforced', '', ''),
    ('thanks', 'economy', 'nomorals/social/chat/control.py:1096', 'nomorals/agents/partner/runtime_group.py:21674', 'GroupEconomy ledger: paired legs, balance-checked, op-id idempotent; governance threshold gates big treasury spends', 'per-group economy ledger JSON', 'tests/test_group_economy_system.py', 'enforced', '', ''),
    ('quests', 'group', 'nomorals/social/chat/control.py:1099', 'nomorals/agents/partner/runtime_group.py:22109', 'handler over group surface state', 'group store JSON', 'tests/test_group_surface.py', 'partial', 'progress from recorded activity + claim once/period enforced; activity rows capped at 5000/group so busy groups can lose quest progress; event_attend only from party/event organs', 'community: activity retention is the cap; integrator records event_attend from RSVP attendance'),
    ('treasury', 'economy-read', 'nomorals/social/chat/control.py:1106', 'nomorals/agents/partner/runtime_group.py:22446', 'computed live from the ledger (treasury = pseudo-member balance, circulation, holders, policy)', 'per-group economy ledger JSON', 'tests/test_group_economy_system.py', 'read-only', '', ''),
    ('tokens', 'economy', 'nomorals/social/chat/control.py:1093', 'nomorals/agents/partner/runtime_group.py:21422', 'GroupEconomy ledger: paired legs, balance-checked, op-id idempotent; governance threshold gates big treasury spends', 'per-group economy ledger JSON', 'tests/test_group_economy_system.py', 'enforced', '', ''),
    ('deposit', 'economy', 'nomorals/social/chat/control.py:1109', 'nomorals/agents/partner/runtime_group.py:22718', 'GroupEconomy ledger: paired legs, balance-checked, op-id idempotent; governance threshold gates big treasury spends', 'per-group economy ledger JSON', 'tests/test_group_economy_system.py', 'enforced', '', ''),
    ('withdraw', 'economy', 'nomorals/social/chat/control.py:1110', 'nomorals/agents/partner/runtime_group.py:22764', 'GroupEconomy ledger: paired legs, balance-checked, op-id idempotent; governance threshold gates big treasury spends', 'per-group economy ledger JSON', 'tests/test_group_economy_system.py', 'enforced', '', ''),
    ('rob', 'economy', 'nomorals/social/chat/control.py:1111', 'nomorals/agents/partner/runtime_group.py:23095', 'GroupEconomy ledger: paired legs, balance-checked, op-id idempotent; governance threshold gates big treasury spends', 'per-group economy ledger JSON', 'tests/test_group_economy_system.py', 'enforced', '', ''),
    ('bail', 'economy', 'nomorals/social/chat/control.py:1112', 'nomorals/agents/partner/runtime_group.py:23192', 'GroupEconomy ledger: paired legs, balance-checked, op-id idempotent; governance threshold gates big treasury spends', 'per-group economy ledger JSON', 'tests/test_group_economy_system.py', 'enforced', '', ''),
    ('coinflip', 'economy', 'nomorals/social/chat/control.py:1134', 'nomorals/agents/partner/runtime_group.py:25505', 'GroupEconomy ledger: paired legs, balance-checked, op-id idempotent; governance threshold gates big treasury spends', 'per-group economy ledger JSON', 'tests/test_group_economy_system.py', 'enforced', '', ''),
    ('top', 'economy-read', 'nomorals/social/chat/control.py:1135', 'nomorals/agents/partner/runtime_group.py:25548', 'computed live from the ledger (treasury = pseudo-member balance, circulation, holders, policy)', 'per-group economy ledger JSON', 'tests/test_group_economy_system.py', 'read-only', '', ''),
    ('tax', 'economy-read', 'nomorals/social/chat/control.py:1136', 'nomorals/agents/partner/runtime_group.py:25592', 'computed live from the ledger (treasury = pseudo-member balance, circulation, holders, policy)', 'per-group economy ledger JSON', 'tests/test_group_economy_system.py', 'read-only', '', ''),
    ('grant', 'economy', 'nomorals/social/chat/control.py:1137', 'nomorals/agents/partner/runtime_group.py:25629', 'GroupEconomy ledger: paired legs, balance-checked, op-id idempotent; governance threshold gates big treasury spends', 'per-group economy ledger JSON', 'tests/test_group_economy_system.py', 'enforced', '', ''),
    ('drop', 'economy', 'nomorals/social/chat/control.py:1107', 'nomorals/agents/partner/runtime_group.py:22520', 'GroupEconomy ledger: paired legs, balance-checked, op-id idempotent; governance threshold gates big treasury spends', 'per-group economy ledger JSON', 'tests/test_group_economy_system.py', 'enforced', '', ''),
    ('claim', 'economy', 'nomorals/social/chat/control.py:1108', 'nomorals/agents/partner/runtime_group.py:22640', 'GroupEconomy ledger: paired legs, balance-checked, op-id idempotent; governance threshold gates big treasury spends', 'per-group economy ledger JSON', 'tests/test_group_economy_system.py', 'enforced', '', ''),
    ('property', 'property', 'nomorals/social/chat/control.py:1138', 'nomorals/agents/partner/runtime_group.py:26002', 'group_real_estate organ: escrow, anti-snipe, bank-debited instalments, repossession', 'estate store + economy ledger', 'tests/test_group_real_estate.py', 'enforced', '', ''),
    ('buyproperty', 'property', 'nomorals/social/chat/control.py:1139', 'nomorals/agents/partner/runtime_group.py:26139', 'group_real_estate organ: escrow, anti-snipe, bank-debited instalments, repossession', 'estate store + economy ledger', 'tests/test_group_real_estate.py', 'enforced', '', ''),
    ('sellproperty', 'property', 'nomorals/social/chat/control.py:1140', 'nomorals/agents/partner/runtime_group.py:26270', 'group_real_estate organ: escrow, anti-snipe, bank-debited instalments, repossession', 'estate store + economy ledger', 'tests/test_group_real_estate.py', 'enforced', '', ''),
    ('rent', 'property', 'nomorals/social/chat/control.py:1141', 'nomorals/agents/partner/runtime_group.py:26319', 'group_real_estate organ: escrow, anti-snipe, bank-debited instalments, repossession', 'estate store + economy ledger', 'tests/test_group_real_estate.py', 'enforced', '', ''),
    ('listproperty', 'property', 'nomorals/social/chat/control.py:1142', 'nomorals/agents/partner/runtime_group.py:26389', 'group_real_estate organ: escrow, anti-snipe, bank-debited instalments, repossession', 'estate store + economy ledger', 'tests/test_group_real_estate.py', 'enforced', '', ''),
    ('auctions', 'property', 'nomorals/social/chat/control.py:1143', 'nomorals/agents/partner/runtime_group.py:26502', 'group_real_estate organ: escrow, anti-snipe, bank-debited instalments, repossession', 'estate store + economy ledger', 'tests/test_group_real_estate.py', 'enforced', '', ''),
    ('mortgage', 'property', 'nomorals/social/chat/control.py:1144', 'nomorals/agents/partner/runtime_group.py:26638', 'group_real_estate organ: escrow, anti-snipe, bank-debited instalments, repossession', 'estate store + economy ledger', 'tests/test_group_real_estate.py', 'enforced', '', ''),
    ('insure', 'property', 'nomorals/social/chat/control.py:1145', 'nomorals/agents/partner/runtime_group.py:26772', 'group_real_estate organ: escrow, anti-snipe, bank-debited instalments, repossession', 'estate store + economy ledger', 'tests/test_group_real_estate.py', 'enforced', '', ''),
    ('gear', 'conflict', 'nomorals/social/chat/control.py:1113', 'nomorals/agents/partner/runtime_games.py:3632', 'group_conflict/group_gangs organs settle through the economy ledger; jail/hospital timers enforced on verbs', 'conflict + gangs stores + economy ledger', 'tests/test_group_conflict.py', 'enforced', '', ''),
    ('heist', 'conflict', 'nomorals/social/chat/control.py:1114', 'nomorals/agents/partner/runtime_group.py:23605', 'group_conflict/group_gangs organs settle through the economy ledger; jail/hospital timers enforced on verbs', 'conflict + gangs stores + economy ledger', 'tests/test_group_conflict.py', 'enforced', '', ''),
    ('bunker', 'conflict', 'nomorals/social/chat/control.py:1115', 'nomorals/agents/partner/runtime_group.py:23980', 'group_conflict/group_gangs organs settle through the economy ledger; jail/hospital timers enforced on verbs', 'conflict + gangs stores + economy ledger', 'tests/test_group_conflict.py', 'enforced', '', ''),
    ('shoot', 'conflict', 'nomorals/social/chat/control.py:1116', 'nomorals/agents/partner/runtime_group.py:23532', 'group_conflict/group_gangs organs settle through the economy ledger; jail/hospital timers enforced on verbs', 'conflict + gangs stores + economy ledger', 'tests/test_group_conflict.py', 'enforced', '', ''),
    ('kill', 'conflict', 'nomorals/social/chat/control.py:1117', 'nomorals/agents/partner/runtime_group.py:23535', 'group_conflict/group_gangs organs settle through the economy ledger; jail/hospital timers enforced on verbs', 'conflict + gangs stores + economy ledger', 'tests/test_group_conflict.py', 'enforced', '', ''),
    ('assassinate', 'conflict', 'nomorals/social/chat/control.py:1118', 'nomorals/agents/partner/runtime_group.py:23538', 'group_conflict/group_gangs organs settle through the economy ledger; jail/hospital timers enforced on verbs', 'conflict + gangs stores + economy ledger', 'tests/test_group_conflict.py', 'enforced', '', ''),
    ('sabotage', 'conflict', 'nomorals/social/chat/control.py:1119', 'nomorals/agents/partner/runtime_group.py:23541', 'group_conflict/group_gangs organs settle through the economy ledger; jail/hospital timers enforced on verbs', 'conflict + gangs stores + economy ledger', 'tests/test_group_conflict.py', 'enforced', '', ''),
    ('gang', 'conflict', 'nomorals/social/chat/control.py:1120', 'nomorals/agents/partner/runtime_group.py:24192', 'group_conflict/group_gangs organs settle through the economy ledger; jail/hospital timers enforced on verbs', 'conflict + gangs stores + economy ledger', 'tests/test_group_conflict.py', 'enforced', '', ''),
    ('war', 'conflict', 'nomorals/social/chat/control.py:1121', 'nomorals/agents/partner/runtime_group.py:24921', 'group_conflict/group_gangs organs settle through the economy ledger; jail/hospital timers enforced on verbs', 'conflict + gangs stores + economy ledger', 'tests/test_group_conflict.py', 'enforced', '', ''),
    ('police', 'conflict', 'nomorals/social/chat/control.py:1122', 'nomorals/agents/partner/runtime_group.py:25160', 'group_conflict/group_gangs organs settle through the economy ledger; jail/hospital timers enforced on verbs', 'conflict + gangs stores + economy ledger', 'tests/test_group_conflict.py', 'enforced', '', ''),
    ('bounty', 'conflict', 'nomorals/social/chat/control.py:1123', 'nomorals/agents/partner/runtime_group.py:25251', 'group_conflict/group_gangs organs settle through the economy ledger; jail/hospital timers enforced on verbs', 'conflict + gangs stores + economy ledger', 'tests/test_group_conflict.py', 'enforced', '', ''),
    ('claimdrop', 'economy', 'nomorals/social/chat/control.py:1124', 'nomorals/agents/partner/runtime_group.py:25333', 'GroupEconomy ledger: paired legs, balance-checked, op-id idempotent; governance threshold gates big treasury spends', 'per-group economy ledger JSON', 'tests/test_group_economy_system.py', 'enforced', '', ''),
    ('poll', 'boards-polls', 'nomorals/social/chat/control.py:1125', 'nomorals/agents/partner/runtime_group.py:3185', 'one vote per member; treasury polls execute via governance; boards publish on schedule', 'group extras polls/boards state', 'tests/test_group_channels_boards.py', 'enforced', '', ''),
    ('vote', 'boards-polls', 'nomorals/social/chat/control.py:1126', 'nomorals/agents/partner/runtime_group.py:3321', 'one vote per member; treasury polls execute via governance; boards publish on schedule', 'group extras polls/boards state', 'tests/test_group_channels_boards.py', 'enforced', '', ''),
    ('milestones', 'memory-read', 'nomorals/social/chat/control.py:1127', 'nomorals/agents/partner/runtime_group.py:3372', 'rendered from recorded group memory/contribution rows', 'group extras memory/contributions', 'tests/test_group_context.py', 'read-only', '', ''),
    ('contributions', 'memory-read', 'nomorals/social/chat/control.py:1128', 'nomorals/agents/partner/runtime_group.py:3391', 'rendered from recorded group memory/contribution rows', 'group extras memory/contributions', 'tests/test_group_context.py', 'read-only', '', ''),
    ('boards', 'boards-polls', 'nomorals/social/chat/control.py:1129', 'nomorals/agents/partner/runtime_group.py:9174', 'one vote per member; treasury polls execute via governance; boards publish on schedule', 'group extras polls/boards state', 'tests/test_group_channels_boards.py', 'enforced', '', ''),
    ('webshot', 'group', 'nomorals/social/chat/control.py:1130', 'nomorals/agents/partner/runtime_group.py:9603', 'handler over group surface state', 'group store JSON', 'tests/test_group_surface.py', 'partial', 'real browser capture, not group state; depends on browser pipeline availability', 'none (external dependency, labelled at runtime)'),
    ('webrec', 'group', 'nomorals/social/chat/control.py:1131', 'nomorals/agents/partner/runtime_group.py:9843', 'handler over group surface state', 'group store JSON', 'tests/test_group_surface.py', 'partial', 'real browser recording, not group state; depends on browser pipeline availability', 'none (external dependency, labelled at runtime)'),
    ('mute', 'group', 'nomorals/social/chat/control.py:1146', 'nomorals/agents/partner/runtime_group.py:18456', 'handler over group surface state', 'group store JSON', 'tests/test_group_surface.py', 'platform-limited', 'Telegram restrict enforced + local muted_until record + delete-on-sight; WhatsApp has no per-member mute (wa_mute_mode chooses the equivalent, command absent from WA menu)', 'none (platform truth already surfaced)'),
    ('unmute', 'group', 'nomorals/social/chat/control.py:1147', 'nomorals/agents/partner/runtime_group.py:18532', 'handler over group surface state', 'group store JSON', 'tests/test_group_surface.py', 'platform-limited', 'lifts restrict + local record; WhatsApp has no mute to lift', 'none'),
    ('ban', 'moderation', 'nomorals/social/chat/control.py:1148', 'nomorals/agents/partner/runtime_group.py:18701', 'admin gate + platform verb via sanction seam; warn ladder fires mute/kick/ban steps; bans checked on every message and join', 'bans.json BanList + sanction ledger + strike spine + audit ring', 'tests/test_group_moderation_commands.py', 'enforced', '', ''),
    ('unban', 'moderation', 'nomorals/social/chat/control.py:1149', 'nomorals/agents/partner/runtime_group.py:18783', 'admin gate + platform verb via sanction seam; warn ladder fires mute/kick/ban steps; bans checked on every message and join', 'bans.json BanList + sanction ledger + strike spine + audit ring', 'tests/test_group_moderation_commands.py', 'enforced', '', ''),
    ('kick', 'moderation', 'nomorals/social/chat/control.py:1150', 'nomorals/agents/partner/runtime_group.py:18866', 'admin gate + platform verb via sanction seam; warn ladder fires mute/kick/ban steps; bans checked on every message and join', 'bans.json BanList + sanction ledger + strike spine + audit ring', 'tests/test_group_moderation_commands.py', 'enforced', '', ''),
    ('warn', 'moderation', 'nomorals/social/chat/control.py:1151', 'nomorals/agents/partner/runtime_group.py:18905', 'admin gate + platform verb via sanction seam; warn ladder fires mute/kick/ban steps; bans checked on every message and join', 'bans.json BanList + sanction ledger + strike spine + audit ring', 'tests/test_group_moderation_commands.py', 'enforced', '', ''),
    ('unwarn', 'moderation', 'nomorals/social/chat/control.py:1152', 'nomorals/agents/partner/runtime_group.py:19010', 'admin gate + platform verb via sanction seam; warn ladder fires mute/kick/ban steps; bans checked on every message and join', 'bans.json BanList + sanction ledger + strike spine + audit ring', 'tests/test_group_moderation_commands.py', 'enforced', '', ''),
    ('perms', 'governance-read', 'nomorals/social/chat/control.py:1153', 'nomorals/agents/partner/runtime_group.py:19038', 'surface member ledger / roster records', 'group store JSON (per-group entry)', 'tests/test_group_surface.py', 'read-only', '', ''),
    ('pin', 'moderation', 'nomorals/social/chat/control.py:1168', 'nomorals/agents/partner/runtime_group.py:20345', 'admin gate + platform verb via sanction seam; warn ladder fires mute/kick/ban steps; bans checked on every message and join', 'bans.json BanList + sanction ledger + strike spine + audit ring', 'tests/test_group_moderation_commands.py', 'enforced', '', ''),
    ('unpin', 'moderation', 'nomorals/social/chat/control.py:1169', 'nomorals/agents/partner/runtime_group.py:20365', 'admin gate + platform verb via sanction seam; warn ladder fires mute/kick/ban steps; bans checked on every message and join', 'bans.json BanList + sanction ledger + strike spine + audit ring', 'tests/test_group_moderation_commands.py', 'enforced', '', ''),
    ('purge', 'moderation', 'nomorals/social/chat/control.py:1170', 'nomorals/agents/partner/runtime_group.py:21207', 'admin gate + platform verb via sanction seam; warn ladder fires mute/kick/ban steps; bans checked on every message and join', 'bans.json BanList + sanction ledger + strike spine + audit ring', 'tests/test_group_moderation_commands.py', 'enforced', '', ''),
    ('slowmode', 'group', 'nomorals/social/chat/control.py:1171', 'nomorals/agents/partner/runtime_group.py:18639', 'handler over group surface state', 'group store JSON', 'tests/test_group_surface.py', 'platform-limited', 'Telegram MTProto only; Bot API/WhatsApp cannot set it', 'none'),
    ('report', 'reputation', 'nomorals/social/chat/control.py:1172', 'nomorals/agents/partner/runtime_group.py:20382', 'staged flags admin-confirmed; reputation record restricts until cleared; appeals lift bans on approval', 'reputation book + BanList appeals (bans.json)', 'tests/test_group_reputation.py', 'enforced', '', ''),
    ('appeal', 'reputation', 'nomorals/social/chat/control.py:1173', 'nomorals/agents/partner/runtime_group.py:20954', 'staged flags admin-confirmed; reputation record restricts until cleared; appeals lift bans on approval', 'reputation book + BanList appeals (bans.json)', 'tests/test_group_reputation.py', 'enforced', '', ''),
    ('massreport', 'group', 'nomorals/social/chat/control.py:1174', 'nomorals/agents/partner/runtime_group.py:21073', 'handler over group surface state', 'group store JSON', 'tests/test_group_surface.py', 'platform-limited', 'evidence-gated candidate set; submission is a Telegram platform act', 'none'),
    ('tban', 'moderation', 'nomorals/social/chat/control.py:1154', 'nomorals/agents/partner/runtime_group.py:19098', 'admin gate + platform verb via sanction seam; warn ladder fires mute/kick/ban steps; bans checked on every message and join', 'bans.json BanList + sanction ledger + strike spine + audit ring', 'tests/test_group_moderation_commands.py', 'enforced', '', ''),
    ('resetwarns', 'moderation', 'nomorals/social/chat/control.py:1155', 'nomorals/agents/partner/runtime_group.py:19187', 'admin gate + platform verb via sanction seam; warn ladder fires mute/kick/ban steps; bans checked on every message and join', 'bans.json BanList + sanction ledger + strike spine + audit ring', 'tests/test_group_moderation_commands.py', 'enforced', '', ''),
    ('newfed', 'federation', 'nomorals/social/chat/control.py:1156', 'nomorals/agents/partner/runtime_group.py:19331', 'fed bans fan out to subscribed groups and are checked at join/message via BanList fed scope', 'federations store + bans.json', 'tests/test_group_defense_system.py', 'enforced', '', ''),
    ('delfed', 'federation', 'nomorals/social/chat/control.py:1157', 'nomorals/agents/partner/runtime_group.py:19354', 'fed bans fan out to subscribed groups and are checked at join/message via BanList fed scope', 'federations store + bans.json', 'tests/test_group_defense_system.py', 'enforced', '', ''),
    ('fban', 'federation', 'nomorals/social/chat/control.py:1158', 'nomorals/agents/partner/runtime_group.py:19519', 'fed bans fan out to subscribed groups and are checked at join/message via BanList fed scope', 'federations store + bans.json', 'tests/test_group_defense_system.py', 'enforced', '', ''),
    ('funban', 'federation', 'nomorals/social/chat/control.py:1159', 'nomorals/agents/partner/runtime_group.py:19591', 'fed bans fan out to subscribed groups and are checked at join/message via BanList fed scope', 'federations store + bans.json', 'tests/test_group_defense_system.py', 'enforced', '', ''),
    ('myfeds', 'federation', 'nomorals/social/chat/control.py:1160', 'nomorals/agents/partner/runtime_group.py:19635', 'fed bans fan out to subscribed groups and are checked at join/message via BanList fed scope', 'federations store + bans.json', 'tests/test_group_defense_system.py', 'enforced', '', ''),
    ('fedinfo', 'federation', 'nomorals/social/chat/control.py:1161', 'nomorals/agents/partner/runtime_group.py:19673', 'fed bans fan out to subscribed groups and are checked at join/message via BanList fed scope', 'federations store + bans.json', 'tests/test_group_defense_system.py', 'enforced', '', ''),
    ('fedjoin', 'federation', 'nomorals/social/chat/control.py:1162', 'nomorals/agents/partner/runtime_group.py:19395', 'fed bans fan out to subscribed groups and are checked at join/message via BanList fed scope', 'federations store + bans.json', 'tests/test_group_defense_system.py', 'enforced', '', ''),
    ('fedleave', 'federation', 'nomorals/social/chat/control.py:1163', 'nomorals/agents/partner/runtime_group.py:19446', 'fed bans fan out to subscribed groups and are checked at join/message via BanList fed scope', 'federations store + bans.json', 'tests/test_group_defense_system.py', 'enforced', '', ''),
    ('fedadmin', 'federation', 'nomorals/social/chat/control.py:1164', 'nomorals/agents/partner/runtime_group.py:19693', 'fed bans fan out to subscribed groups and are checked at join/message via BanList fed scope', 'federations store + bans.json', 'tests/test_group_defense_system.py', 'enforced', '', ''),
    ('fedsync', 'federation', 'nomorals/social/chat/control.py:1165', 'nomorals/agents/partner/runtime_group.py:19469', 'fed bans fan out to subscribed groups and are checked at join/message via BanList fed scope', 'federations store + bans.json', 'tests/test_group_defense_system.py', 'enforced', '', ''),
    ('fedauto', 'federation', 'nomorals/social/chat/control.py:1166', 'nomorals/agents/partner/runtime_group.py:19744', 'fed bans fan out to subscribed groups and are checked at join/message via BanList fed scope', 'federations store + bans.json', 'tests/test_group_defense_system.py', 'enforced', '', ''),
    ('fedban', 'federation', 'nomorals/social/chat/control.py:1167', 'nomorals/agents/partner/runtime_group.py:19942', 'fed bans fan out to subscribed groups and are checked at join/message via BanList fed scope', 'federations store + bans.json', 'tests/test_group_defense_system.py', 'enforced', '', ''),
    ('cleanup', 'group', 'nomorals/social/chat/control.py:1175', 'nomorals/agents/partner/runtime_group.py:17000', 'handler over group surface state', 'group store JSON', 'tests/test_group_surface.py', 'platform-limited', 'Telegram-only scan, dry-run by design (removes nothing)', 'none'),
    ('rmdeleted', 'group', 'nomorals/social/chat/control.py:1176', 'nomorals/agents/partner/runtime_group.py:18219', 'handler over group surface state', 'group store JSON', 'tests/test_group_surface.py', 'platform-limited', 'Telegram-only removal, journaled per member', 'none'),
    ('rminactive', 'group', 'nomorals/social/chat/control.py:1177', 'nomorals/agents/partner/runtime_group.py:18222', 'handler over group surface state', 'group store JSON', 'tests/test_group_surface.py', 'platform-limited', 'Telegram-only removal past inactivity window', 'none'),
    ('tag', 'group', 'nomorals/social/chat/control.py:1178', 'nomorals/agents/partner/runtime_group.py:17479', 'handler over group surface state', 'group store JSON', 'tests/test_group_surface.py', 'platform-limited', 'Telegram bot-surface member tags only', 'none'),
    ('bansender', 'group', 'nomorals/social/chat/control.py:1179', 'nomorals/agents/partner/runtime_group.py:17662', 'handler over group surface state', 'group store JSON', 'tests/test_group_surface.py', 'platform-limited', 'Telegram channel-identity ban only', 'none'),
    ('unbansender', 'group', 'nomorals/social/chat/control.py:1180', 'nomorals/agents/partner/runtime_group.py:17662', 'handler over group surface state', 'group store JSON', 'tests/test_group_surface.py', 'platform-limited', 'Telegram channel-identity unban only', 'none'),
    ('reactwipe', 'group', 'nomorals/social/chat/control.py:1181', 'nomorals/agents/partner/runtime_group.py:17714', 'handler over group surface state', 'group store JSON', 'tests/test_group_surface.py', 'platform-limited', 'Telegram reaction wipe only', 'none'),
    ('boosters', 'group', 'nomorals/social/chat/control.py:1182', 'nomorals/agents/partner/runtime_group.py:17749', 'handler over group surface state', 'group store JSON', 'tests/test_group_surface.py', 'platform-limited', 'Telegram boost board only', 'none'),
    ('party', 'party-ajo', 'nomorals/social/chat/control.py:1029', 'nomorals/community/parties.py:2010', 'parties/ajo organs: real queues, ballots, rotating savings rounds settled in sparks', 'party/ajo stores', 'tests/test_community_sweep.py', 'enforced', '', ''),
    ('ajo', 'party-ajo', 'nomorals/social/chat/control.py:1030', 'nomorals/community/ajo.py:486', 'parties/ajo organs: real queues, ballots, rotating savings rounds settled in sparks', 'party/ajo stores', 'tests/test_community_sweep.py', 'enforced', '', ''),
    ('addbot', 'group', 'nomorals/social/chat/control.py:1104', 'nomorals/agents/partner/runtime_group.py:22358', 'handler over group surface state', 'group store JSON', 'tests/test_group_surface.py', 'partial', 'generates add links/presets; actual install + admin grant happen on the platform', 'none (platform step)'),
    ('directory', 'governance-read', 'nomorals/social/chat/control.py:1102', 'nomorals/agents/partner/runtime_group.py:22286', 'surface member ledger / roster records', 'group store JSON (per-group entry)', 'tests/test_group_surface.py', 'read-only', '', ''),
    ('modsync', 'admin-console', 'nomorals/social/chat/control.py:1105', 'nomorals/agents/partner/runtime_group.py:22396', 'admin-gated handlers over the same settings/sanction stores the message path reads', 'group store + sanction ledger', 'tests/test_group_controls.py', 'enforced', '', ''),
    ('motw', 'governance-read', 'nomorals/social/chat/control.py:1103', 'nomorals/agents/partner/runtime_group.py:22328', 'surface member ledger / roster records', 'group store JSON (per-group entry)', 'tests/test_group_surface.py', 'read-only', '', ''),
    ('referral', 'growth', 'nomorals/social/chat/control.py:1101', 'nomorals/agents/partner/runtime_group.py:22224', 'referral vests only when invitee stays/active; clawback reverses the vesting earn', 'growth records + economy ledger', 'tests/test_gapfix_group_growth.py', 'enforced', '', ''),
    ('welcomequests', 'group', 'nomorals/social/chat/control.py:1100', 'nomorals/agents/partner/runtime_group.py:22181', 'handler over group surface state', 'group store JSON', 'tests/test_group_surface.py', 'partial', 'chain order + once-ever claim enforced; play_along counts only paid game wins (game_play recorded in game_award when coins>0), a losing game does not advance it', 'integrator: record game_play on game start/finish in runtime_games, not only on payout'),
    ('wordchain', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('hangman', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('numberguess', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('two_truths', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('wyrr', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('spy', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('auction', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('trivia', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('20q', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('rps', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('digits', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('mafia', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('king', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('story', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('rpg', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('market', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('duel', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('case', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('quizduel', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('pvp', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('raid', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('world', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('escape', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('political', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('poker', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('ttt', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('bulls', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('craps', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('memory', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('mines', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('wordle', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('bingo', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('2048', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('snake', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('connect4', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('battleship', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('laser', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('clicker', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('blackjack', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('roulette', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('slots', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('uno', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('guesssong', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('namethetune', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('gomoku', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('reversi', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('checkers', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('sudoku', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('anagram', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('cryptogram', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('math', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('inventory', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('equip', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('unequip', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('repair', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('level', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('skill', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('title', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('stats', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('daily', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('mastery', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
    ('gift', 'games', 'nomorals/social/chat/control.py:129', 'nomorals/agents/partner/runtime_games.py:2171', 'game engine session per chat; group payout via surface.game_award when economy on; wave19: games_enabled verb + surface purse gate (game_award/wager) enforced; dispatch gate is the named seam', 'game session store + economy ledger for payouts', 'tests/test_group_games.py', 'enforced', 'command works; games-off refuses purse payout/wager in surface, command dispatch gate pending integrator', 'integrator: runtime game dispatch checks surface.game_gate(key, command) before _control_game in group chats (DMs ungated)'),
)
ROWS: tuple[TruthRow, ...] = tuple(TruthRow(*row) for row in _RAW)

#: Settings truth: stored/displayed switches audited one by one.
#: verdict decoration = nothing reads it at an enforcement point.
SETTING_TRUTH: tuple[dict[str, str], ...] = (
    {"setting": "games_enabled", "verdict": "partial",
     "evidence": "wave19: /gsettings games on|off verb "
                 "(group_surface.apply_setting_verb) writes+audits "
                 "it; surface.games_enabled/game_gate read it; "
                 "game_award and game_wager_available refuse "
                 "while off (no payout, no game_play progress, "
                 "no wager stake; wager CREDIT stays ungated so "
                 "settled money is never trapped). Game-command "
                 "dispatch itself is not yet gated",
     "seam": "integrator: runtime game dispatch (group chats "
             "only) refuses with surface.game_gate(key, "
             "command)['reply'] when not allowed"},
    {"setting": "rules (free text)", "verdict": "partial",
     "evidence": "wave19: /rules renders "
                 "moderation_truth_lines (every structured stage "
                 "incl. OFF ones: links open, no filters) and "
                 "labels written rules admin-enforced; prose is "
                 "never machine-enforced — only the structured "
                 "stages (flood/links/filters/repeats/locks) "
                 "enforce",
     "seam": "none for the render; prose enforcement is an "
             "admin act by design"},
    {"setting": "captcha_questions", "verdict": "enforced",
     "evidence": "wave19: _captcha_challenge rotates valid "
                 "questions in order via a durable per-group "
                 "sequence across joins; a failed attempt "
                 "rotates to the next question on the persisted "
                 "record; /gsettings captcha-question "
                 "add|list|remove|clear manages them",
     "seam": ""},
    {"setting": "goodbye_text", "verdict": "enforced",
     "evidence": "wave19: goodbye_text setting + /gsettings "
                 "goodbye on|off|<text>|clear verb; record_leave "
                 "renders it brace-safely ({member}/{group} "
                 "only) when goodbye_enabled",
     "seam": ""},
    {"setting": "welcome_enabled/welcome_text", "verdict": "enforced",
     "evidence": "group_surface.welcome_text_for renders through "
                 "community render_welcome on join; wave17 made "
                 "rendering brace-safe for admin templates",
     "seam": ""},
    {"setting": "moderation.flood_*", "verdict": "enforced",
     "evidence": "group_surface._moderator builds ModerationConfig "
                 "from settings; Moderator.check_message counts "
                 "the sliding window and fires the configured "
                 "mode; windows persist across restart",
     "seam": ""},
    {"setting": "moderation.link_allowlist", "verdict": "enforced",
     "evidence": "Moderator link stage; wave17 closed the "
                 "bare-domain bypass (t.me/x, www.host, host/path "
                 "now count, not only https://)",
     "seam": ""},
    {"setting": "moderation.word_filters/filter_action",
     "verdict": "enforced",
     "evidence": "Moderator word-filter stage; wave17 fixed "
                 "broken-regex filters silently never matching",
     "seam": ""},
    {"setting": "moderation.repeat_threshold", "verdict": "enforced",
     "evidence": "Moderator repeat stage, warn-then-remove; "
                 "repeat_window_s/warn_before_mute have no "
                 "settings verb (fixed defaults)",
     "seam": ""},
    {"setting": "warn ladder (escalation)", "verdict": "enforced",
     "evidence": "_control_warn records on the strike spine and "
                 "fires the group's ladder step; final action "
                 "resets warns",
     "seam": ""},
    {"setting": "economy_enabled", "verdict": "enforced",
     "evidence": "surface.economy_on gates accrual, game awards "
                 "and economy commands per group",
     "seam": ""},
    {"setting": "transfer_tax_pct/governance_threshold/"
                "fine_amount/mute_default_s",
     "verdict": "enforced",
     "evidence": "read at /pay, /grant+treasury proposals, "
                 "auto-mute fine, and /mute default length "
                 "respectively",
     "seam": ""},
    {"setting": "digest_policy", "verdict": "partial",
     "evidence": "wave19: truth_matrix.digest_policy/"
                 "digest_decision + surface.digest_policy/"
                 "digest_decision are the platform-agnostic "
                 "decision; /gsettings digest verb writes it; "
                 "whatsapp_digest enforces it; telegram digest "
                 "path not proven to consult it",
     "seam": "integrator: telegram digest tick/command "
             "consults surface.digest_decision(...) before "
             "building/sending"},
    {"setting": "economy_claims notifications",
     "verdict": "partial",
     "evidence": "wave19: economy_jobs claims every DM event "
                 "(quest/daily/mining auto+nudge+cap) and the "
                 "one group summary through the notification "
                 "ledger when one is resolved (explicit arg, "
                 "surface.notification_ledger, or context.db); "
                 "suppressed events drop out of the aggregated "
                 "card; claimants already exclude bot/self/"
                 "system/left and phone labels never render. "
                 "Without a ledger the per-group stamps remain "
                 "the dedupe (single-surface only)",
     "seam": "integrator: autonomy __economy_claim_tick__ "
             "passes notification_ledger=gateway."
             "notification_ledger (or rely on context.db "
             "resolution) so bot/userbot/public surfaces share "
             "one exactly-once claim"},
    {"setting": "cgroup visibility=private", "verdict": "enforced",
     "evidence": "wave17: private themed groups refuse self-join, "
                 "are hidden from list/search/show for "
                 "non-members, owner/admin adds via /cgroup add "
                 "(was: directory-only, id was a join key)",
     "seam": ""},
    {"setting": "cgroup join_question", "verdict": "enforced",
     "evidence": "wave17: joiners sit in pending_gate and cannot "
                 "post until they answer (was: answer recorded, "
                 "posting never gated; answer_join_question "
                 "returned True for non-members)",
     "seam": ""},
    {"setting": "cgroup language", "verdict": "enforced",
     "evidence": "wave17: /cgroup lang now requires owner/admin "
                 "(was: anyone who knew the id)",
     "seam": ""},
)

#: Domain verdicts for the audited surfaces (rules/games/quests/
#: treasury/settings/audit/welcome/warn/mute/ban/flood/captcha).
DOMAIN_TRUTH: tuple[dict[str, str], ...] = (
    {"domain": "rules", "verdict": "partial",
     "evidence": "structured stages enforced in "
                 "welcome_moderation.Moderator.check_message; "
                 "wave19 /rules renders moderation_truth_lines "
                 "incl. OFF stages and labels prose "
                 "admin-enforced"},
    {"domain": "games", "verdict": "partial",
     "evidence": "62 game commands dispatch to real engines with "
                 "group payout; wave19 games_enabled verb + "
                 "purse gate enforced in surface, dispatch gate "
                 "is the named seam (SETTING_TRUTH)"},
    {"domain": "quests", "verdict": "partial",
     "evidence": "group_economy claim/progress enforced once per "
                 "period; activity cap 5000 rows/group and "
                 "win-only game_play can stall progress"},
    {"domain": "treasury", "verdict": "enforced",
     "evidence": "ledger pseudo-member balance; grants/drops/"
                 "governance move real sparks; wave17 refused "
                 "pseudo-member grant/contribute journaling"},
    {"domain": "settings", "verdict": "partial",
     "evidence": "gsettings verbs mostly read at enforcement; "
                 "wave19 games/goodbye/digest/captcha-question "
                 "verbs live in group_surface.apply_setting_verb; "
                 "runtime dispatch wiring is the seam "
                 "(SETTING_TRUTH)"},
    {"domain": "audit", "verdict": "enforced",
     "evidence": "held audit ring + sanction ledger + bans.json; "
                 "wave17 bounded Moderator.log (was unbounded "
                 "in-memory) — durable audit is the surface ring"},
    {"domain": "welcome", "verdict": "enforced",
     "evidence": "join renders welcome+rules; wave17 made admin "
                 "templates brace-safe (unknown placeholders no "
                 "longer crash the join path)"},
    {"domain": "warn", "verdict": "enforced",
     "evidence": "strike spine + per-group ladder steps fire "
                 "mute/kick/ban; unwarn/resetwarns honest"},
    {"domain": "mute", "verdict": "platform-limited",
     "evidence": "Telegram restrict + local record + WA "
                 "delete-on-sight mode; WhatsApp has no "
                 "per-member mute and the command is absent "
                 "from its menu"},
    {"domain": "ban", "verdict": "enforced",
     "evidence": "BanList checked on message+join, fed scope, "
                 "appeals, temp-ban expiry sweep; wave17 deduped "
                 "stacked bans that survived unban"},
    {"domain": "flood", "verdict": "enforced",
     "evidence": "sliding window per (group,user), configured "
                 "mode/seconds, windows persist across restart, "
                 "exempt/uncounted lanes explicit"},
    {"domain": "captcha", "verdict": "partial",
     "evidence": "persisted holds + attempt cap + blocked state "
                 "enforced; wave19 question rotation across "
                 "joins and failed attempts; wave17 release() "
                 "no longer admits unknown users"},
)

#: Principal truth (public-first multi-tenant correction): who is
#: a principal in a stranger's group, and where a Stephanie-only
#: assumption still sits.  Group owner/admins are the principals
#: for their room; the operator is Devon's owner, not the room's.
PRINCIPAL_TRUTH: tuple[dict[str, str], ...] = (
    {"assumption": "group admin authority",
     "verdict": "enforced",
     "evidence": "runtime_group._group_admin_ok: platform word "
                 "(creator/administrator) authorizes a stranger "
                 "admin; _mod_gate/_control_gsettings use it — a "
                 "non-Stephanie admin can run their room",
     "seam": ""},
    {"assumption": "group owner authority (autonomy switch)",
     "verdict": "enforced",
     "evidence": "_group_owner_ok: Telegram creator / Discord "
                 "owner / WhatsApp admin flips the defense "
                 "autonomy switch, not only the operator",
     "seam": ""},
    {"assumption": "operator is admin in every group",
     "verdict": "partial",
     "evidence": "_group_admin_ok returns True for the operator "
                 "before the platform check, and _group_owner_ok "
                 "likewise: Stephanie outranks a stranger room's "
                 "own owner/admins with no per-group opt-out or "
                 "disclosure in /gsettings",
     "seam": "integrator: per-group operator_override setting "
             "(default on for Devon's own rooms, disclosed in "
             "/gsettings + onboarding checklist; stranger owner "
             "can turn it off) consulted in _group_admin_ok/"
             "_group_owner_ok"},
    {"assumption": "Devon/owner accounts are unmoderatable",
     "verdict": "partial",
     "evidence": "_is_protected_enforcement_target refuses a "
                 "stranger admin's /mute /ban /kick /warn on "
                 "Devon's accounts or the owner — the room "
                 "cannot remove the bot's own accounts by "
                 "command (platform removal still works)",
     "seam": "integrator: disclose in onboarding checklist; "
             "keep platform removal as the tenant's remedy and "
             "say so in the refusal text"},
    {"assumption": "system-output designation is owner's call",
     "verdict": "partial",
     "evidence": "/gsettings system output on|off requires the "
                 "operator (runtime_group system-output verb): "
                 "on WhatsApp Devon rides the owner's account so "
                 "this is honest, but a stranger WhatsApp group "
                 "cannot self-serve switch-on; Telegram rooms "
                 "claim via bot presence+admin instead",
     "seam": "integrator: onboarding checklist states this per "
             "platform; Telegram stranger path is /addbot + "
             "promote, WhatsApp path names the owner-designation "
             "step instead of implying self-serve"},
    {"assumption": "fed ownership",
     "verdict": "enforced",
     "evidence": "community.federations: a fed's owner/admins "
                 "are whoever created it; groups subscribe "
                 "opt-in; owner_fed is per group-owner id, not "
                 "hardcoded to Stephanie",
     "seam": ""},
    {"assumption": "themed-group (cgroup) roles",
     "verdict": "partial",
     "evidence": "groups.GroupStore roles are per-group "
                 "owner/admin/member, but identity is the "
                 "display-name string (who = sender or sender_id): "
                 "two strangers sharing a display name share "
                 "membership/roles across tenants",
     "seam": "integrator/community: key cgroup identity on "
             "platform sender_id with display name as label; "
             "migrate name-keyed rosters on first id-seen join"},
    {"assumption": "lookup/phone dossier rungs",
     "verdict": "partial",
     "evidence": "public card for anyone; phone + full "
                 "economy/moderation detail only operator, "
                 "group admin, or the account itself — tenant "
                 "admins get their room's view, operator rungs "
                 "stay operator-only",
     "seam": "none (labelled at runtime; operator rungs are "
             "not tenant features)"},
    {"assumption": "console/groups DM scope",
     "verdict": "enforced",
     "evidence": "/console and /groups list groups the sender "
                 "admins (platform-checked), so a stranger admin "
                 "configures their rooms in DM without Stephanie",
     "seam": ""},
)

#: Tenant isolation truth: what is per-group, what deliberately
#: crosses groups, and what leaks.
TENANT_ISOLATION: tuple[dict[str, str], ...] = (
    {"surface": "settings/members/audit/extras",
     "verdict": "enforced",
     "evidence": "group store keyed by group_key; settings, "
                 "member ledger, audit ring, captcha holds, "
                 "polls are per-group entries",
     "seam": ""},
    {"surface": "economy/quests/treasury/property/conflict",
     "verdict": "enforced",
     "evidence": "GroupEconomy and estate/conflict stores are "
                 "per group_id; balances never pool across rooms",
     "seam": ""},
    {"surface": "moderation windows",
     "verdict": "enforced",
     "evidence": "Moderator windows keyed (group,user); "
                 "per-group Moderator config from that group's "
                 "settings only",
     "seam": ""},
    {"surface": "bans (global/fed scope)",
     "verdict": "enforced",
     "evidence": "cross-group by design and labelled: group "
                 "scope stays in the room, global is operator "
                 "scope, fed scope only reaches subscribed "
                 "groups (BanList.is_banned fed_ids)",
     "seam": ""},
    {"surface": "reputation/flags",
     "verdict": "partial",
     "evidence": "cross-group record by design; staged + "
                 "admin-confirmed, and each group chooses its "
                 "join-warning mode (public/admins/restricted/"
                 "off) — but the record itself is not "
                 "tenant-scoped or tenant-deletable",
     "seam": "integrator: per-group reputation opt-out that "
             "also stops contributing records, disclosed in "
             "onboarding"},
    {"surface": "directory",
     "verdict": "enforced",
     "evidence": "only groups that opted public are listed; "
                 "unlisted/private never appear (cgroup wave17 "
                 "also hides private from list/search/show)",
     "seam": ""},
    {"surface": "themed groups (cgroup)",
     "verdict": "partial",
     "evidence": "one global registry visible from any chat "
                 "by design; identity is display-name keyed "
                 "(see PRINCIPAL_TRUTH) so tenant boundaries "
                 "are name-deep, not id-deep",
     "seam": "sender_id identity + roster migration (above)"},
    {"surface": "gangs chapters",
     "verdict": "enforced",
     "evidence": "cross-group chapters are the feature; "
                 "chapter capacity/HQ/prices are per-group "
                 "settings, vaults settle per group ledger",
     "seam": ""},
)

#: Bot admin-rights checklist per feature.  ``rights`` are the
#: Telegram Bot API admin rights (startgroup preset names);
#: ``remedy`` is the exact fix a stranger admin performs;
#: ``degraded`` is what honestly happens without the right.
#: WhatsApp has no bot/rights split: Devon acts as the account
#: in the group, so admin-ness of that account is the gate.
BOT_RIGHTS_CHECKLIST: tuple[dict[str, Any], ...] = (
    {"feature": "welcome/goodbye/rules/games/quests/treasury/"
                "economy/boards/digest posts",
     "rights": (), "preset": "none (member suffices)",
     "remedy": "none — posting needs no admin right; if the "
               "group is admins-only-posting, promote Devon",
     "degraded": "system output stays off until the room is "
                 "claimed (Telegram: bot present; WhatsApp: "
                 "owner-designated)"},
    {"feature": "clean service messages (join/leave hygiene)",
     "rights": ("delete_messages",), "preset": "minimal+",
     "remedy": "Group settings → Administrators → Devon → "
               "enable 'Delete messages'",
     "degraded": "raw join/leave service messages remain; "
                 "welcome still posts"},
    {"feature": "flood/link/word-filter/repeat deletion",
     "rights": ("delete_messages",), "preset": "minimal+",
     "remedy": "Group settings → Administrators → Devon → "
               "enable 'Delete messages'",
     "degraded": "offending message stays; the strike/action "
                 "is still recorded and audited"},
    {"feature": "mute/unmute/tmute (restrict)",
     "rights": ("restrict_members",), "preset": "minimal+",
     "remedy": "Group settings → Administrators → Devon → "
               "enable 'Ban users' (restrict members)",
     "degraded": "sanction stays pending/refused in /modsync; "
                 "local muted_until record + delete-on-sight "
                 "still apply where configured"},
    {"feature": "ban/unban/kick/tban/cleanup removals",
     "rights": ("restrict_members",), "preset": "minimal+",
     "remedy": "Group settings → Administrators → Devon → "
               "enable 'Ban users'",
     "degraded": "platform refusal journaled; BanList record "
                 "still blocks rejoin through Devon-gated "
                 "paths, member is not removed"},
    {"feature": "warn ladder steps (mute/kick/ban)",
     "rights": ("restrict_members",), "preset": "minimal+",
     "remedy": "Group settings → Administrators → Devon → "
               "enable 'Ban users'",
     "degraded": "warn counts and ladder step is recorded; "
                 "the step action is refused and named in the "
                 "reply + /glog"},
    {"feature": "captcha holds / join queue approve-decline",
     "rights": ("restrict_members", "invite_users"),
     "preset": "minimal+",
     "remedy": "Group settings → Administrators → Devon → "
               "enable 'Ban users' and 'Invite users via link' "
               "(join-request decisions ride invite rights)",
     "degraded": "hold is recorded but the member is not "
                 "restricted/approved on the platform; admins "
                 "decide manually via /joinq"},
    {"feature": "pin/unpin",
     "rights": ("pin_messages",), "preset": "recommended+",
     "remedy": "Group settings → Administrators → Devon → "
               "enable 'Pin messages'",
     "degraded": "/pin refuses honestly; nothing is pinned"},
    {"feature": "purge / reactwipe",
     "rights": ("delete_messages",), "preset": "minimal+",
     "remedy": "Group settings → Administrators → Devon → "
               "enable 'Delete messages'",
     "degraded": "message/reactions remain; refusal audited"},
    {"feature": "referral invite links",
     "rights": ("invite_users",), "preset": "minimal+",
     "remedy": "Group settings → Administrators → Devon → "
               "enable 'Invite users via link'",
     "degraded": "no per-member invite link; referral falls "
                 "back to code attribution only"},
    {"feature": "member tags (/tag)",
     "rights": ("manage_tags",), "preset": "recommended+ "
               "(wave17: was in no preset)",
     "remedy": "Group settings → Administrators → Devon → "
               "enable 'Manage tags'",
     "degraded": "setChatMemberTag refused by Telegram; "
                 "/tag reports the refusal"},
    {"feature": "bansender/unbansender (channel identity)",
     "rights": ("restrict_members",), "preset": "minimal+",
     "remedy": "Group settings → Administrators → Devon → "
               "enable 'Ban users'",
     "degraded": "channel identity keeps posting; refusal "
                 "audited"},
    {"feature": "forum topic rename duty (p5)",
     "rights": ("manage_topics",), "preset": "recommended+",
     "remedy": "Group settings → Administrators → Devon → "
               "enable 'Manage topics'",
     "degraded": "topics are not renamed; duty stays off"},
    {"feature": "group info edits (title/photo/description)",
     "rights": ("change_info", "manage_chat"),
     "preset": "recommended+",
     "remedy": "Group settings → Administrators → Devon → "
               "enable 'Change group info'",
     "degraded": "info edits refuse; chat features unaffected"},
    {"feature": "slowmode",
     "rights": (), "preset": "none — Bot API cannot set it",
     "remedy": "no bot right fixes this: slowmode is set via "
               "the MTProto userbot path or by a human admin "
               "in Group settings → Permissions → Slow mode",
     "degraded": "/slowmode reports the platform truth; "
                 "delay unchanged"},
    {"feature": "log channel pull view",
     "rights": (), "preset": "none in-group",
     "remedy": "make Devon an admin of the log channel with "
               "post rights, then /setlog <channel id> in the "
               "group",
     "degraded": "/glog still works in-group; channel pull "
                 "view is empty"},
    {"feature": "boosters board",
     "rights": (), "preset": "none (read)",
     "remedy": "none",
     "degraded": "board shows only boosts Telegram exposes"},
)

#: Stranger-group onboarding truth: the path a group owner who
#: is not Stephanie actually walks, and where it breaks.
ONBOARDING_TRUTH: tuple[dict[str, str], ...] = (
    {"step": "discover + add (Telegram)",
     "verdict": "enforced",
     "evidence": "/addbot mints startgroup links with rights "
                 "pre-ticked per preset (minimal/recommended/"
                 "full); admin can untick any right",
     "seam": ""},
    {"step": "promote + rights",
     "verdict": "partial",
     "evidence": "presets request the rights features need "
                 "(wave17 added manage_tags); but no in-group "
                 "checklist verifies granted rights per feature "
                 "after promotion — failures surface one "
                 "refusal at a time",
     "seam": "integrator: /ghealth or console renders "
             "truth_matrix.onboarding_checklist(rights=adapter."
             "admin_rights(chat), platform=..., claimed=...) "
             "with the exact remedy per missing right"},
    {"step": "switch-on / claim",
     "verdict": "partial",
     "evidence": "Telegram: claimed by bot presence/admin; "
                 "WhatsApp: owner-designation only (Devon rides "
                 "the owner's account) — a stranger WhatsApp "
                 "owner cannot self-serve",
     "seam": "state per-platform in onboarding; do not imply "
             "WhatsApp self-serve"},
    {"step": "first configuration",
     "verdict": "enforced",
     "evidence": "stranger admin runs /gsettings (welcome, "
                 "rules, flood, links, filters, captcha, "
                 "economy) and /console in DM; defaults are "
                 "sane without Stephanie",
     "seam": ""},
    {"step": "verify enforcement",
     "verdict": "partial",
     "evidence": "no guided self-test (test warn/delete/"
                 "captcha) for a new admin; /glog + /modsync "
                 "show refusals after the fact",
     "seam": "integrator: onboarding checklist ends with a "
             "dry-run probe per granted right"},
    {"step": "tenant disclosures",
     "verdict": "partial",
     "evidence": "operator override, unmoderatable Devon "
                 "accounts, cross-group reputation/bans are "
                 "not disclosed during onboarding",
     "seam": "integrator: checklist disclosures section "
             "(PRINCIPAL_TRUTH/TENANT_ISOLATION partial rows)"},
)


def onboarding_checklist(
        *, platform: str = "telegram",
        rights: dict[str, Any] | None = None,
        claimed: bool | None = None,
        designated: bool | None = None) -> list[dict[str, str]]:
    """Stranger-admin onboarding checklist with exact remedies.

    ``rights`` is the adapter's admin_rights shape
    (``can_delete_messages`` etc.) or None when unverifiable;
    ``claimed``/``designated`` are the surface claim facts.
    Each step: {step, status: ok|missing|unknown|info, remedy}.
    Community owns the checklist; the integrator renders it in
    /ghealth/console and feeds it live rights."""
    plat = str(platform or "").lower()
    steps: list[dict[str, str]] = []
    if plat.startswith("whatsapp") or plat == "wa":
        steps.append({
            "step": "switch-on (WhatsApp)",
            "status": "ok" if designated else "missing",
            "remedy": "" if designated else
            "WhatsApp has no Devon bot: group systems switch "
            "on only when Devon's owner designates this room "
            "(/gsettings system output on, owner-only). "
            "Telegram groups self-serve via /addbot instead."})
        steps.append({
            "step": "admin account",
            "status": "unknown",
            "remedy": "make Devon's number a group admin; "
                      "without it removals/mutes cannot land "
                      "(WhatsApp mute = delete-on-sight mode)"})
        return steps
    steps.append({
        "step": "add Devon + promote to admin",
        "status": "ok" if claimed else "missing",
        "remedy": "" if claimed else
        "run /addbot, pick the Recommended preset, add Devon "
        "to the group and keep the pre-ticked rights"})
    for item in BOT_RIGHTS_CHECKLIST:
        needed = item["rights"]
        if not needed:
            continue
        if rights is None:
            status = "unknown"
        elif all(rights.get(f"can_{r}") for r in needed):
            status = "ok"
        else:
            status = "missing"
        steps.append({
            "step": f"right: {item['feature']}",
            "status": status,
            "remedy": "" if status == "ok" else item["remedy"]
            + f" Without it: {item['degraded']}"})
    steps.append({
        "step": "disclosures",
        "status": "info",
        "remedy": "Devon's operator can administer this room "
                  "and Devon's own accounts cannot be muted/"
                  "banned by command (remove them via platform "
                  "settings if ever needed); fed/global bans "
                  "and reputation records cross groups by "
                  "design — see the truth matrix."})
    return steps



def verdict_counts() -> dict[str, int]:
    """Row counts per verdict (all verdicts present, zero-filled)."""
    counts = Counter(row.verdict for row in ROWS)
    return {verdict: int(counts.get(verdict, 0))
            for verdict in VERDICTS}


_OFF_VALUES = (False, 0, "0", "off", "false", "no", "never")


def games_allowed(settings: dict[str, Any] | None) -> bool:
    """The games_enabled gate (wave 19 enforcement helper).

    Default True (the shipped default); only an explicit off
    value in THIS group's settings closes its games — a tenant
    switch, never a global one.  String spellings other verbs
    may have written ("off"/"false"/"no") count as off, so the
    gate cannot be bypassed by a representation drift."""
    if not settings:
        return True
    value = settings.get("games_enabled", True)
    if isinstance(value, str):
        value = value.strip().lower()
    return value not in _OFF_VALUES


def game_gate(settings: dict[str, Any] | None,
              command: str = "") -> dict[str, Any]:
    """Dispatch verdict for one game command: {allowed, reply}.

    The pure-settings twin of ``GroupSurface.game_gate`` for
    callers that already hold the settings dict.  ``reply`` is
    the member-facing refusal naming the reopening verb."""
    if games_allowed(settings):
        return {"allowed": True, "reply": ""}
    name = f"/{command} " if command else ""
    return {"allowed": False,
            "reply": (f"🎮 {name}games are off in this group "
                      "— an admin can reopen them with "
                      "/gsettings games on.")}


#: The digest policies a group may choose (wave 19: one
#: platform-agnostic vocabulary; whatsapp_digest.GROUP_POLICIES
#: is the same tuple for the WhatsApp tick).
DIGEST_POLICIES: tuple[str, ...] = (
    "always", "only-when-mentioned", "never")
DIGEST_DEFAULT = "only-when-mentioned"


def digest_policy(settings: dict[str, Any] | None) -> str:
    """This group's digest policy, normalized.  Unknown or
    missing values fail closed to the default — a corrupt
    setting must not turn into an always-on digest firehose."""
    raw = str((settings or {}).get("digest_policy")
              or DIGEST_DEFAULT).strip().lower()
    raw = raw.replace("_", "-").replace(" ", "-")
    return raw if raw in DIGEST_POLICIES else DIGEST_DEFAULT


def digest_decision(settings: dict[str, Any] | None, *,
                    mentions: int = 0,
                    decisions: int = 0) -> dict[str, Any]:
    """Whether a group earns a digest now: {policy, included,
    reason}.  ``only-when-mentioned`` includes on a mention OR
    a decision needing the reader (the whatsapp_digest
    semantics, now shared by every platform's tick)."""
    policy = digest_policy(settings)
    if policy == "never":
        return {"policy": policy, "included": False,
                "reason": "policy is never"}
    if policy == "always":
        return {"policy": policy, "included": True,
                "reason": "policy is always"}
    included = int(mentions or 0) > 0 or int(decisions or 0) > 0
    return {"policy": policy, "included": included,
            "reason": ("mentioned or a decision is waiting"
                       if included else
                       "no mentions and no decisions waiting")}


def render_markdown() -> str:
    """The full truth matrix as markdown (docs/ is generated
    from this; the wave17 test pins them identical)."""
    counts = verdict_counts()
    lines = [
        "# Community truth matrix (wave 19)",
        "",
        "Every groups & communities command plus every direct "
        "game command: declared where, handled where, enforced "
        "by what, persisted where, proven by which test, and "
        "the honest verdict. Generated from "
        "`nomorals/community/truth_matrix.py` — edit the data, "
        "not this file.",
        "",
        "Verdicts: **enforced** (does what help says) · "
        "**read-only** (live data, changes nothing) · "
        "**partial** (named slice missing/display-only) · "
        "**platform-limited** (real where the platform allows) · "
        "**decoration** (declared/stored, nothing enforces it).",
        "",
        f"Counts ({len(ROWS)} commands): "
        + " · ".join(f"{k} {v}" for k, v in counts.items())
        + ".",
        "",
        "## Domain verdicts",
        "",
        "| domain | verdict | evidence |",
        "|---|---|---|",
    ]
    for row in DOMAIN_TRUTH:
        lines.append(f"| {row['domain']} | {row['verdict']} | "
                     f"{row['evidence']} |")
    lines += ["", "## Settings truth", "",
              "| setting | verdict | evidence | integrator seam |",
              "|---|---|---|---|"]
    for row in SETTING_TRUTH:
        lines.append(f"| {row['setting']} | {row['verdict']} | "
                     f"{row['evidence']} | {row['seam']} |")
    lines += ["", "## Principals (public-first multi-tenant)", "",
              "| assumption | verdict | evidence | seam |",
              "|---|---|---|---|"]
    for row in PRINCIPAL_TRUTH:
        lines.append(f"| {row['assumption']} | {row['verdict']} | "
                     f"{row['evidence']} | {row['seam']} |")
    lines += ["", "## Tenant isolation", "",
              "| surface | verdict | evidence | seam |",
              "|---|---|---|---|"]
    for row in TENANT_ISOLATION:
        lines.append(f"| {row['surface']} | {row['verdict']} | "
                     f"{row['evidence']} | {row['seam']} |")
    lines += ["", "## Bot admin-rights checklist (per feature)", "",
              "| feature | rights needed | preset | exact remedy "
              "when missing | degraded without it |",
              "|---|---|---|---|---|"]
    for row in BOT_RIGHTS_CHECKLIST:
        lines.append(
            f"| {row['feature']} | "
            f"{', '.join(row['rights']) or 'none'} | "
            f"{row['preset']} | {row['remedy']} | "
            f"{row['degraded']} |")
    lines += ["", "## Stranger-group onboarding", "",
              "| step | verdict | evidence | seam |",
              "|---|---|---|---|"]
    for row in ONBOARDING_TRUTH:
        lines.append(f"| {row['step']} | {row['verdict']} | "
                     f"{row['evidence']} | {row['seam']} |")
    lines += ["", "## Command matrix", "",
              "| command | declared | handler | enforcement | "
              "persistence | proof test | verdict | note / seam |",
              "|---|---|---|---|---|---|---|---|"]
    for row in ROWS:
        note = row.note
        if row.seam:
            note = (note + " — " if note else "") + row.seam
        cells = [f"/{row.command}", row.declared, row.handler,
                 row.enforcement, row.persistence, row.proof_test,
                 row.verdict, note]
        lines.append("| " + " | ".join(
            str(c).replace("|", "\\|") for c in cells) + " |")
    lines.append("")
    return "\n".join(lines)
