"""The one pinned layering-baseline snapshot.

``tests/test_layering.py``'s ``KNOWN_VIOLATIONS`` is the accepted
grandfathered set the suite and the update health gate read. This
module is the ratchet snapshot of that set: it exists so an edit to
``KNOWN_VIOLATIONS`` cannot slip in silently — whoever moves the
baseline re-pins here, in the same change, with the accounting.

Before wave 16 the snapshot was copy-pasted into two files
(``test_gapfix_updategate.KNOWN_AT_B9CA7AE4`` and
``test_update_health_layering.EXPECTED_BASELINE``, both the 23-pair
slice-144 set), so when later waves grew the live set to 71 pairs
(department tool wrappers importing their departments, endpoint
backends, screen_join, ...) both pins went red and neither could be
re-pinned without the other drifting. One snapshot, imported by
both, is the fix — the same ruling as ``tests/registry_census.py``
and ``tests/caps_census.py``.

Re-pinned wave 16 (2026-12-23, base a8fe1d6d): 23 -> 71 pairs,
89 known violation lines on the live scan. This re-pin records the
set as it stands; it does not bless the growth — shrinking the set
is the layering repair lane's work, and every removal must land
here in the same change.
"""

from __future__ import annotations

EXPECTED_KNOWN_VIOLATIONS = frozenset({
    ('nomorals.agents.benchmark', 'nomorals.cli'),
    ('nomorals.builders.verify', 'nomorals.builders.department'),
    ('nomorals.commerce.commands', 'nomorals.connectors.registry'),
    ('nomorals.community.group_exchange', 'nomorals.games.economy'),
    ('nomorals.community.group_gangs', 'nomorals.games.join_codes'),
    ('nomorals.computer.screen_join', 'nomorals.system_profile.apps'),
    ('nomorals.computer.screen_join', 'nomorals.visuals.render'),
    ('nomorals.core.endpoint_backends', 'nomorals.accounts.vault'),
    ('nomorals.core.endpoint_backends', 'nomorals.browser.fallback'),
    ('nomorals.core.endpoint_backends', 'nomorals.integrations.stt'),
    ('nomorals.core.endpoint_backends', 'nomorals.media.videogen.pipeline'),
    ('nomorals.core.endpoint_backends', 'nomorals.media_edit'),
    ('nomorals.core.endpoint_backends', 'nomorals.media_edit.generate'),
    ('nomorals.core.endpoint_backends', 'nomorals.media_edit.intent'),
    ('nomorals.core.endpoint_backends', 'nomorals.media_edit.segment'),
    ('nomorals.core.endpoint_backends', 'nomorals.storage.db'),
    ('nomorals.core.error_system', 'nomorals.scheduler.ensure'),
    ('nomorals.finance.trading_journal', 'nomorals.finance.department'),
    ('nomorals.identity.chat', 'nomorals.social.chat.owner_system'),
    ('nomorals.learn.chat', 'nomorals.learning.surface'),
    ('nomorals.media.edit_engine.render3d_software', 'nomorals.visuals.raster3d'),
    ('nomorals.media.facemesh.capture', 'nomorals.os.host_access'),
    ('nomorals.media.motion_studio.diagram3d', 'nomorals.visuals.raster3d'),
    ('nomorals.media.motion_studio.diagram3d', 'nomorals.visuals.spec'),
    ('nomorals.media.trendclip.exhibitor', 'nomorals.museum'),
    ('nomorals.memory.total_recall', 'nomorals.partner.chat_profile'),
    ('nomorals.music.download', 'nomorals.connectors.spotify'),
    ('nomorals.music.search', 'nomorals.connectors.soundcloud'),
    ('nomorals.music.search', 'nomorals.connectors.spotify'),
    ('nomorals.music.search', 'nomorals.connectors.wiring'),
    ('nomorals.os.update', 'nomorals.os.verify_install'),
    ('nomorals.social.chat.tgbot_buttons', 'nomorals.games.fairness'),
    ('nomorals.social.chat.tgbot_buttons', 'nomorals.games.skills'),
    ('nomorals.social.chat.tgbot_buttons', 'nomorals.games.stats'),
    ('nomorals.social.chat.tgbot_buttons', 'nomorals.games.titles'),
    ('nomorals.storage.artifacts', 'nomorals.archives'),
    ('nomorals.storage.backup', 'nomorals.archives'),
    ('nomorals.tools.agency_department', 'nomorals.agency'),
    ('nomorals.tools.api_department', 'nomorals.api'),
    ('nomorals.tools.autonomy_department', 'nomorals.autonomy'),
    ('nomorals.tools.backup_department', 'nomorals.backup.department'),
    ('nomorals.tools.builders_department', 'nomorals.builders.department'),
    ('nomorals.tools.cmdline_department', 'nomorals.cmdline'),
    ('nomorals.tools.codews_department', 'nomorals.codews'),
    ('nomorals.tools.console_department', 'nomorals.console'),
    ('nomorals.tools.context_department', 'nomorals.context'),
    ('nomorals.tools.economy', 'nomorals.games.achievements'),
    ('nomorals.tools.economy', 'nomorals.games.economy'),
    ('nomorals.tools.economy', 'nomorals.games.gear'),
    ('nomorals.tools.economy', 'nomorals.games.players'),
    ('nomorals.tools.economy', 'nomorals.tools.games'),
    ('nomorals.tools.health_department', 'nomorals.health.department'),
    ('nomorals.tools.host_access', 'nomorals.os'),
    ('nomorals.tools.immune_department', 'nomorals.immune.department'),
    ('nomorals.tools.impossible_department', 'nomorals.impossible'),
    ('nomorals.tools.installed_apps', 'nomorals.system_profile.apps'),
    ('nomorals.tools.learning_department', 'nomorals.learning'),
    ('nomorals.tools.mcp_client', 'nomorals.api.mcp_server'),
    ('nomorals.tools.mesh_department', 'nomorals.mesh'),
    ('nomorals.tools.missions_department', 'nomorals.missions.department'),
    ('nomorals.tools.partner_department', 'nomorals.agents.partner.department'),
    ('nomorals.tools.partner_department', 'nomorals.partner.department'),
    ('nomorals.tools.power_department', 'nomorals.power'),
    ('nomorals.tools.relay_department', 'nomorals.relay'),
    ('nomorals.tools.stream_department', 'nomorals.stream'),
    ('nomorals.tools.sync_department', 'nomorals.sync.department'),
    ('nomorals.tools.system_profile', 'nomorals.system_profile'),
    ('nomorals.tools.system_profile_department', 'nomorals.system_profile.department'),
    ('nomorals.tools.travel_department', 'nomorals.travel.department'),
    ('nomorals.tools.triage_department', 'nomorals.triage'),
    ('nomorals.tools.triggers_department', 'nomorals.triggers.department'),
})

#: Known violation LINES the live scan produces (pairs can produce
#: several lines); the update health detail quotes this number.
EXPECTED_KNOWN_LINES = 89
