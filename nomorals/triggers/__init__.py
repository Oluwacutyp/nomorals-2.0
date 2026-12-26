"""Event-condition-action automation for Devon.

A trigger is ``when <source> says so, do <action>``:

* **sources** — ``schedule`` (cron/interval, via the existing scheduler),
  ``file`` (path change), ``price`` (keyless market-data threshold),
  ``message`` (regex on inbound chat), ``webhook`` (HTTP POST, plain /
  GitHub-HMAC / Stripe-HMAC + replay dedup), ``entity_state`` (Home
  Assistant state_changed, event-driven), ``bus`` (event-bus glob),
  ``url`` (website change watch, changedetection.io-style).
* **actions** — ``notify`` (owner-only channel), ``message`` (send to a
  chat), ``command`` (run an ``nm`` command), ``mission`` (start a mission).
  ``notify``/``message``/``mission`` params support ``{{evidence}}``
  templates; ``notify``/``message`` support ``digest: true`` batching.
* **gates** — HA-style ``conditions`` (``time_window`` / ``rate`` /
  ``evidence``) evaluated after a source match, before the action.
* **modes** — ``parallel`` (default) | ``single`` | ``queued`` overlap control.
* **templates** — built-in blueprints via ``add_from_template``.

Definitions persist in SQLite (``storage.db.Database``, the same pattern
the scheduler uses) and survive restarts.  Every evaluation outcome —
fired, no-match, skipped, error — lands in the history table; nothing is
dropped silently.  Invalid definitions fail fast at creation time.

Layer: L5, peers with scheduler/missions.  Only imports downward (L4 and
below) and sideways (L5 peers: agents, integrations, missions, scheduler).
"""

from __future__ import annotations

from . import config, display
from .chat import control_trigger
from .engine import (
    ENGINE_KEY,
    TriggerEngine,
    attach,
    message_hook,
    resolve_engine,
    verify_webhook_signature,
)
from .entity_feed import attach_entity_feeders, stop_entity_feeders
from .failures import failure_count, format_failures, recent_failures
from .models import (
    ACTION_COMMAND,
    ACTION_MESSAGE,
    ACTION_MISSION,
    ACTION_NOTIFY,
    ACTIONS,
    CONDITION_EVIDENCE,
    CONDITION_RATE,
    CONDITION_TIME_WINDOW,
    CONDITION_TYPES,
    MODE_PARALLEL,
    MODE_QUEUED,
    MODE_SINGLE,
    MODES,
    OUTCOME_ERROR,
    OUTCOME_FIRED,
    OUTCOME_NO_MATCH,
    OUTCOME_SKIPPED,
    SKIP_ALREADY_RUNNING,
    SKIP_CONDITION,
    SKIP_COOLDOWN,
    SKIP_DISABLED,
    SOURCE_BUS,
    SOURCE_ENTITY_STATE,
    SOURCE_FILE,
    SOURCE_MESSAGE,
    SOURCE_PRICE,
    SOURCE_SCHEDULE,
    SOURCE_URL,
    SOURCE_WEBHOOK,
    SOURCES,
    WEBHOOK_SCHEME_GITHUB,
    WEBHOOK_SCHEME_PLAIN,
    WEBHOOK_SCHEME_STRIPE,
    WEBHOOK_SCHEMES,
    Trigger,
    TriggerError,
    TriggerSpec,
    WebhookAuthError,
    WebhookReplayError,
    public_condition,
    validate_definition,
    validate_trigger_spec,
    webhook_protection,
)
from .saved_search import (
    control_watch,
    install_default_matchers,
    matcher_status,
    register_saved_search,
)
from .sources import to_cloudevent
from .store import TriggerStore
from .templates import list_templates, render_template

__all__ = [
    "TriggerEngine",
    "TriggerStore",
    "Trigger",
    "TriggerError",
    "TriggerSpec",
    "WebhookAuthError",
    "WebhookReplayError",
    "attach",
    "message_hook",
    "ENGINE_KEY",
    "resolve_engine",
    "control_trigger",
    "control_watch",
    "register_saved_search",
    "install_default_matchers",
    "matcher_status",
    "attach_entity_feeders",
    "stop_entity_feeders",
    "recent_failures",
    "failure_count",
    "format_failures",
    "config",
    "public_condition",
    "validate_definition",
    "validate_trigger_spec",
    "webhook_protection",
    "verify_webhook_signature",
    "to_cloudevent",
    "list_templates",
    "render_template",
    "display",
    "SOURCES",
    "ACTIONS",
    "SOURCE_SCHEDULE",
    "SOURCE_FILE",
    "SOURCE_PRICE",
    "SOURCE_MESSAGE",
    "SOURCE_WEBHOOK",
    "SOURCE_ENTITY_STATE",
    "SOURCE_BUS",
    "SOURCE_URL",
    "ACTION_NOTIFY",
    "ACTION_MESSAGE",
    "ACTION_COMMAND",
    "ACTION_MISSION",
    "MODE_PARALLEL",
    "MODE_SINGLE",
    "MODE_QUEUED",
    "MODES",
    "CONDITION_TIME_WINDOW",
    "CONDITION_RATE",
    "CONDITION_EVIDENCE",
    "CONDITION_TYPES",
    "OUTCOME_FIRED",
    "OUTCOME_NO_MATCH",
    "OUTCOME_SKIPPED",
    "OUTCOME_ERROR",
    "SKIP_DISABLED",
    "SKIP_COOLDOWN",
    "SKIP_CONDITION",
    "SKIP_ALREADY_RUNNING",
    "WEBHOOK_SCHEME_PLAIN",
    "WEBHOOK_SCHEME_GITHUB",
    "WEBHOOK_SCHEME_STRIPE",
    "WEBHOOK_SCHEMES",
]

# corporation organ (wave 9): specialists/pipeline/metrics/learning/QA/proof
from .department import (  # noqa: E402
    department_status as triggers_department_status,
)
from .department import (
    health as triggers_department_health,
)
from .department import (
    qa_self_check as triggers_qa_self_check,
)
from .department import (
    record_triggers_outcome,
    run_triggers_department,
)
from .department import (
    self_proof as triggers_self_proof,
)
