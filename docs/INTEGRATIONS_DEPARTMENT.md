# Integrations department

Every external service the system touches. Specialists: `email`
(Gmail API + IMAP/SMTP), `calendar` (Google Calendar, incremental
sync cursors under `$NM_HOME`), `shopping` / `naija_deals` /
`naija_shopping`, `smarthome` + native `home` backends (WeMo/Z-Wave,
per-device control gate), `mqtt` (Zigbee2MQTT bridge, condition-wait
state confirmation), `digital_twin`, `routines`, `market_data`
(keyless-first, provider health/circuit breaker, parallel
`batch_quotes`), `payments`, `voice` / `stt`, `sentinel_bridge`,
assembled by the `expose` facade with honest backend descriptors
(unimplemented backends are never advertised as available).

Corporation organ: `nomorals/integrations/department.py` —
specialists registry, catalog + backends, health/doctor (parallel
import probe; no network/credentials/device commands), 
`dispatch_batch` on priority lanes (per-key FIFO per account/device,
reserved owner lane, aging, backpressure, error isolation),
metrics, department learning (success AND failure, true labels),
`IntegrationsLedger` atomic snapshot with migration + corrupt
quarantine, QA self-check, tool spec (`integrations_department`,
coordinator registers it).

Standalone (fake integrations, no real traffic):

    python -m nomorals.integrations demo|doctor|health|json

Width: `NM_INTEGRATIONS_WORKERS` / `workers=` (0 = sized to the
work); profile-aware sizing adapts width only, never capability.
