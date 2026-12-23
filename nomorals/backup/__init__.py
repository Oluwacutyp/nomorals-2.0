"""GitHub backup coordinator: encrypted offsite backups, 3-2-1.

Repo holds manifests/checksums/schema/restore recipe ONLY (text, KB,
diffs). Blobs — encrypted gzipped snapshots — go to GitHub Releases
(2GB per asset, split into 100MB parts). Binary snapshots NEVER in
commit history.

Encryption is MANDATORY: the backup contains live session cookies
(= credentials). Key lives in the vault, never in the repo, never in
.env. Lose the key, lose the backup — keep an offline copy
(paper / password manager).
"""

from __future__ import annotations

from .coordinator import (
    BackupCoordinator,
    register_jobs,
    run_scheduled_backup,
    run_scheduled_drill,
    schedule_specs,
)
from .errors import (
    KEY_LOSS_WARNING,
    BackupError,
    BackupKeyError,
    ChecksumMismatchError,
    CorruptBackupError,
    DiskFullError,
    RateLimitedBackupError,
    TokenExpiredError,
    TokenScopeError,
)
from .manifest import (
    BACKUP_REPO_GITIGNORE,
    BACKUP_REPO_README,
    build_manifest,
    load_manifest,
    render_restore_recipe,
    write_manifest,
)
from .plan import REPO_NAME, SCHEMA_VERSION, build_plan
from .policy import KEEP_DAILY, KEEP_LAST, KEEP_MONTHLY, select_keepers
from .protect import (
    generate_backup_key,
    load_backup_key,
    load_session_passphrase,
    store_backup_key,
    store_session_passphrase,
)
from .ship import Outbox, check_token_scopes, ensure_repo
from .snapshot import take_snapshot
from .verify import DrillReport, drill, run_monthly_drill

__all__ = [
    "BackupCoordinator",
    "BackupError",
    "BackupKeyError",
    "ChecksumMismatchError",
    "CorruptBackupError",
    "DiskFullError",
    "DrillReport",
    "KEY_LOSS_WARNING",
    "KEEP_DAILY",
    "KEEP_LAST",
    "KEEP_MONTHLY",
    "Outbox",
    "REPO_NAME",
    "SCHEMA_VERSION",
    "BACKUP_REPO_GITIGNORE",
    "BACKUP_REPO_README",
    "RateLimitedBackupError",
    "TokenExpiredError",
    "TokenScopeError",
    "build_manifest",
    "build_plan",
    "check_token_scopes",
    "drill",
    "ensure_repo",
    "generate_backup_key",
    "load_backup_key",
    "load_manifest",
    "load_session_passphrase",
    "register_jobs",
    "render_restore_recipe",
    "run_monthly_drill",
    "run_scheduled_backup",
    "run_scheduled_drill",
    "schedule_specs",
    "select_keepers",
    "store_backup_key",
    "store_session_passphrase",
    "take_snapshot",
    "write_manifest",
]

# Corporation organ: pipeline departments, durable ledger, metrics,
# health, learning/evolution, parallel outbox drain, QA, proof.
from .department import (
    PIPELINE as BACKUP_PIPELINE,
)
from .department import (
    SPECIALISTS as BACKUP_SPECIALISTS,
)
from .department import (
    drain_outbox_parallel,
    generations_inventory,
    run_backup_department,
)
from .department import (
    health as backup_department_health,
)
from .department import (
    learning_stats as backup_learning_stats,
)
from .department import (
    metrics as backup_department_metrics,
)
from .department import (
    qa_self_check as backup_qa_self_check,
)
from .department import (
    self_proof as backup_self_proof,
)

__all__ += [
    "BACKUP_PIPELINE", "BACKUP_SPECIALISTS", "backup_department_health",
    "backup_department_metrics", "backup_learning_stats",
    "backup_qa_self_check", "backup_self_proof",
    "drain_outbox_parallel", "generations_inventory",
    "run_backup_department",
]
