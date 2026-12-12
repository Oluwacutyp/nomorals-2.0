# Triggers + Sync + Relay (standalone round, census queue #7)

## Triggers — Devon's automations
- Chat: `/trigger list|show <id>|add …|remove|enable|disable|run|history|status|templates|failures`
  (owner-only, designed output, copyable commands, buttons + Home).
- Brain tool: `trigger` (action-dispatched, DB_WRITE) — Devon creates/lists/fires her own.
- CLI: `nm trigger add|list|remove|enable|disable|history|run|show|status|templates|failures`.
- API: `GET/POST /triggers`; webhooks via `register_trigger_routes` (HMAC GitHub/Stripe/plain).
- Sources: schedule/file/price/message/webhook/entity_state/bus/url/saved-search.
  Actions: notify/message/command/mission. Templates exposed; `webhook_relay`
  generates a secret shown once (`allow_open=true` is explicit opt-in).
- `/watch` saved searches actually alert: matchers over the federated web-search
  spine, hourly sweep registered at boot, owner-DM push, `/watch status`
  reports honestly when no web backend is configured. Brain tool: `saved_watch`.
- Entity feeders: HA/MQTT attach at boot only when configured
  (`NM_HOME_ASSISTANT_URL`+`NM_HOME_ASSISTANT_TOKEN`, `NM_MQTT_HOST`).
- Caps: `NM_TRIGGER_*` env knobs, `0` = unlimited (fetch/hash bytes, retention,
  truncations unlimited by default; bus depth/failure ring/digest floor keep
  legacy defaults, env-removable — see `nomorals/triggers/config.py`).

## Sync — multi-device replication
- Chat: `/sync status|keys|get|put|delete|push|pull|both|preview|history|gc|digest|peer|publish|apply|ns …|auto …`
  Push pushes, pull pulls. Brain tool: `sync` (+ `__sync_tick__`).
- CLI: `nm sync …` (same verbs, `--json`, `--peer-db`, `--hub`).
- Engine: HLC per-field LWW; typed namespaces (map/list/counter) merge
  typed-ly even on plain push/pull/hub — no silent key-drop, conflicts visible
  and resolvable (`/sync ns conflicts|resolve`).
- Producers: `devon:preferences` replicates learned preference weights
  (publish on push, apply on pull); `register_producer` seam for other organs.
  Empty namespaces never persist/ride a push.
- Automation: `NM_SYNC_MODE=off|interval|live`, `NM_SYNC_JOB_SPEC`,
  AutoSync lifecycle; job name `device sync` (distinct from offline queue tick).
- Caps: `NM_SYNC_*` env, `0` = unlimited. Hub guards: `NM_HUB_MAX_BODY_BYTES`,
  `NM_HUB_PULL_MAX_LIMIT`, `NM_HUB_MAX_WAIT_SECONDS`, `NM_HUB_RATE_LIMIT` (0 = unlimited).

## Relay — Discord tickets ↔ GitHub issues
- Chat `/ticket`, brain tool `ticket_relay`, CLI `nm ticket list|open|status|comment|close|sync`,
  hourly job (`NM_RELAY_JOB_SPEC`). Buttons + copyable commands.
- A transient comment/sync/close failure no longer orphans a filed ticket:
  only create failure marks `failed`. Replies carry real repo/issue/counts.
- Caps: `NM_RELAY_COMMENT_PREVIEW` (0 = whole), `NM_RELAY_REASON_CAP`, `NM_RELAY_BOARD_LIMIT`.
