"""L2 persistence: SQLite substrate, migrations, search, vectors, blobs, backups."""

from __future__ import annotations

from .analytics import AnalyticsBackend, DuckDBAnalytics, SQLiteAnalytics, open_analytics
from .backup import BackupInfo, BackupManager, RetentionPolicy
from .blob import BlobInfo, BlobStore
from .carry import (
                 MAPPING_VERSION as CARRY_MAPPING_VERSION,
)
from .carry import (
                 CarryReport,
                 RowDocumentView,
                 parity_gate_status,
                 run_parity_gate,
)
from .carry import (
                 inventory as carry_inventory,
)
from .db import AsyncDatabase, Database, Row, ThreadLocalSQLite, organ_connection, transaction
from .docstore import (
                 BackendHealth,
                 DocumentStore,
                 MongoDocumentStore,
                 ShadowDocumentStore,
                 SQLiteDocumentStore,
                 StoreResolution,
                 ambient_document_store,
                 attach_document_store,
                 open_document_store,
                 resolve_document_store,
                 set_ambient_document_store,
                 storage_backend_status,
)
from .failures import (
                 Failure,
                 clear_failures,
                 failure_count,
                 format_failures,
                 recent_failures,
                 record_failure,
)
from .fts import FTSIndex, SearchHit, build_match_query, escape_fts, near_query, phrase_query
from .kv import KVStore
from .parity import (
                 ParityReport,
                 check_document_parity,
                 collection_checksum,
                 ensure_shadow_parity_job,
                 run_kv_parity_housekeeping,
)
from .queue import (
                 CronNeverMatchesError,
                 CronTimezoneError,
                 Job,
                 QueueFull,
                 WorkQueue,
                 next_cron_fire,
                 parse_cron,
)
from .replication import SnapshotInfo, SqliteReplicator
from .rowstore import RowTable, attached_rows
from .s3blob import S3BlobStore, S3Config, open_blob_store, presign_url
from .schedule_claim import ScheduleClaimStore
from .schema import Migration, MigrationRunner, SchemaError
from .sidecars import (
                 SIDECAR_STORES,
                 SidecarPort,
                 SidecarSpec,
                 sidecar_port,
                 sidecar_status,
)
from .vectors import VectorRecord, VectorSearchHit, VectorStore, cosine, normalize

__all__ = [
    "AnalyticsBackend",
    "AsyncDatabase",
    "BackendHealth",
    "BackupInfo",
    "BackupManager",
    "BlobInfo",
    "BlobStore",
    "CARRY_MAPPING_VERSION",
    "CarryReport",
    "CronNeverMatchesError",
    "CronTimezoneError",
    "Database",
    "DocumentStore",
    "DuckDBAnalytics",
    "FTSIndex",
    "Failure",
    "Job",
    "KVStore",
    "Migration",
    "MigrationRunner",
    "MongoDocumentStore",
    "ParityReport",
    "QueueFull",
    "RetentionPolicy",
    "Row",
    "RowDocumentView",
    "RowTable",
    "S3BlobStore",
    "ScheduleClaimStore",
    "S3Config",
    "SIDECAR_STORES",
    "SQLiteAnalytics",
    "SQLiteDocumentStore",
    "SchemaError",
    "SidecarPort",
    "SidecarSpec",
    "SearchHit",
    "ShadowDocumentStore",
    "SnapshotInfo",
    "SqliteReplicator",
    "StoreResolution",
    "VectorRecord",
    "VectorSearchHit",
    "VectorStore",
    "ambient_document_store",
    "attach_document_store",
    "attached_rows",
    "build_match_query",
    "carry_inventory",
    "check_document_parity",
    "clear_failures",
    "collection_checksum",
    "cosine",
    "ensure_shadow_parity_job",
    "escape_fts",
    "failure_count",
    "format_failures",
    "near_query",
    "next_cron_fire",
    "normalize",
    "open_analytics",
    "open_blob_store",
    "open_document_store",
    "parity_gate_status",
    "parse_cron",
    "phrase_query",
    "presign_url",
    "recent_failures",
    "record_failure",
    "resolve_document_store",
    "run_kv_parity_housekeeping",
    "set_ambient_document_store",
    "sidecar_port",
    "sidecar_status",
    "run_parity_gate",
    "storage_backend_status",
    "transaction",
    "ThreadLocalSQLite",
    "organ_connection",
]

# Wave 9 department corporation (registry/lanes/learning/QA/proofs).
from . import department as department  # noqa: E402,F401
