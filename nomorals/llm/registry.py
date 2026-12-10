"""Model registry and catalog.

Two jobs:

1. **Catalog** — a curated list of good open-weights starting points, so "give me
   a capable uncensored instruct model" is a lookup rather than a research task.
2. **Registry** — persistent records of every model this system knows about:
   foundation checkpoints it downloaded, and personal fine-tunes it produced, with
   their provenance, checksums, and eval scores.

The registry is what makes promotion safe: a fine-tune only becomes the active
model after its eval row says it beat the incumbent.

The gate has three modes (CR-13 — all implemented, default safe):

* ``"strict"`` (default): :meth:`ModelRegistry.activate` refuses a
  ``finetune`` with no passing gate record, and ``force`` is not
  accepted at all — there is no override in strict mode.
* ``"approval"``: the gate is enforced, but a force override is
  accepted when it carries a named approver, a reason, and a
  confirmation token (which must match the registry's expected token
  when one is configured). The override is logged and recorded.
* ``"disabled"``: the gate is not enforced — activation works as
  before, with a loud warning every time. For tests and recovery only;
  never the production default.

A note on what "uncensored" means here: these are models published without an
vendor-side refusal layer, chosen because you are running them on your own
hardware and want the model to follow *your* instructions rather than a vendor's.
They are ordinary open-weight checkpoints from Hugging Face; the capability
policy in :mod:`nomorals.core.policy` still governs what the *agent* may do with
them.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

from ..core.errors import NotFound, ValidationError
from ..core.ids import new_id
from ..core.logging_setup import get_logger
from ..storage.db import Database
from ..storage.repository import Repository

__all__ = ["CatalogEntry", "GATE_MODES", "MODEL_CATALOG", "ModelRecord", "ModelRegistry", "search_catalog"]

#: Promotion-gate modes (CR-13). ``"strict"`` is the default: no gate
#: record, no activation, no override. ``"approval"`` allows a force
#: override with approver + reason + confirmation token. ``"disabled"``
#: enforces nothing (loud warning per activation).
GATE_MODES = ("strict", "approval", "disabled")

_log = get_logger(__name__)


@dataclass(frozen=True)
class CatalogEntry:
    """A known-good starting point."""

    repo_id: str
    family: str
    params: int
    context_length: int
    kind: str  # instruct | base | vlm | embedding
    license: str
    notes: str
    tags: tuple[str, ...] = ()

    @property
    def size_hint_gb(self) -> float:
        """Rough fp16 weight size, for capacity planning before a download."""
        return round(self.params * 2 / 1e9, 1)


#: Curated catalog. Params are approximate; sizes are for planning only.
MODEL_CATALOG: tuple[CatalogEntry, ...] = (
    CatalogEntry(
        "cognitivecomputations/dolphin-2.9.1-llama-3-8b",
        "llama3", 8_000_000_000, 8192, "instruct", "llama3",
        "Dolphin on Llama-3 8B. Strong general instruct baseline.",
        ("dolphin", "8b", "general"),
    ),
    CatalogEntry(
        "cognitivecomputations/dolphin-2.9.2-qwen2-72b",
        "qwen2", 72_000_000_000, 32768, "instruct", "qwen2",
        "Dolphin on Qwen2 72B. Highest capability, needs real hardware.",
        ("dolphin", "72b", "general"),
    ),
    CatalogEntry(
        "cognitivecomputations/dolphin-2.9.4-llama3.1-8b",
        "llama3.1", 8_000_000_000, 131072, "instruct", "llama3.1",
        "Dolphin on Llama-3.1 8B with a long context window.",
        ("dolphin", "8b", "long-context"),
    ),
    CatalogEntry(
        "cognitivecomputations/dolphin-2.9.3-qwen2.5-1.5b",
        "qwen2.5", 1_500_000_000, 32768, "instruct", "qwen2",
        "Small Dolphin. Runs on a phone; the Termux default.",
        ("dolphin", "1.5b", "mobile"),
    ),
    CatalogEntry(
        "cognitivecomputations/dolphin-2.9.4-phi-4",
        "phi4", 14_000_000_000, 16384, "instruct", "mit",
        "Dolphin on Phi-4. Good reasoning per parameter.",
        ("dolphin", "14b", "reasoning"),
    ),
    CatalogEntry(
        "NousResearch/Hermes-3-Llama-3.1-8B",
        "llama3.1", 8_000_000_000, 131072, "instruct", "llama3.1",
        "Hermes 3. Strong tool use and structured output.",
        ("hermes", "8b", "tool-use"),
    ),
    CatalogEntry(
        "mistralai/Mistral-7B-Instruct-v0.3",
        "mistral", 7_000_000_000, 32768, "instruct", "apache-2.0",
        "Apache-licensed baseline for commercial-friendly fine-tunes.",
        ("mistral", "7b", "apache"),
    ),
    CatalogEntry(
        "Qwen/Qwen2.5-7B-Instruct",
        "qwen2.5", 7_000_000_000, 131072, "instruct", "apache-2.0",
        "Strong multilingual instruct model, permissive license.",
        ("qwen", "7b", "multilingual"),
    ),
    CatalogEntry(
        "Qwen/Qwen2.5-Coder-7B-Instruct",
        "qwen2.5", 7_000_000_000, 131072, "instruct", "apache-2.0",
        "Code-specialized. The coding agent's default.",
        ("qwen", "7b", "code"),
    ),
    CatalogEntry(
        "microsoft/Phi-3.5-mini-instruct",
        "phi3.5", 3_800_000_000, 128000, "instruct", "mit",
        "Very small, long context, MIT licensed.",
        ("phi", "3.8b", "mobile"),
    ),
    CatalogEntry(
        "llava-hf/llava-1.5-7b-hf",
        "llava", 7_000_000_000, 4096, "vlm", "llama2",
        "Vision-language model for image understanding.",
        ("llava", "7b", "vision"),
    ),
    CatalogEntry(
        "Qwen/Qwen2-VL-7B-Instruct",
        "qwen2vl", 7_000_000_000, 32768, "vlm", "apache-2.0",
        "Strong open VLM with long-context image handling.",
        ("qwen", "7b", "vision"),
    ),
    CatalogEntry(
        "sentence-transformers/all-MiniLM-L6-v2",
        "minilm", 22_000_000, 256, "embedding", "apache-2.0",
        "Fast 384-dim embeddings. The default retrieval embedder.",
        ("embedding", "384d"),
    ),
    CatalogEntry(
        "BAAI/bge-m3",
        "bge", 568_000_000, 8192, "embedding", "mit",
        "Multilingual, long-context embeddings.",
        ("embedding", "multilingual"),
    ),
    # ── curated GGUF mirrors for llama.cpp (nm models / local_server) ──
    # TheBloke's GGUF repos were DELETED upstream (anonymous 401) — every
    # entry below is a live bartowski mirror, kind="gguf" so
    # resolve_gguf_repo(kind="gguf") finds exactly these.  Order matters:
    # the first kind=gguf hit for a family is what fetches.
    CatalogEntry(
        "bartowski/Meta-Llama-3-8B-Instruct-GGUF",
        "llama3", 8_000_000_000, 8192, "gguf", "llama3",
        "GGUF quants of Meta Llama-3 8B Instruct (Q4_K_M and friends).",
        ("gguf", "llama", "llama-3-8b", "8b", "quantized"),
    ),
    CatalogEntry(
        "bartowski/dolphin-2.9.1-llama-3-8b-GGUF",
        "llama3", 8_000_000_000, 8192, "gguf", "llama3",
        "Live GGUF mirror of the deleted TheBloke dolphin-2.9.1-llama-3-8b.",
        ("gguf", "dolphin", "dolphin-8b", "8b", "quantized"),
    ),
    CatalogEntry(
        "bartowski/Qwen2.5-7B-Instruct-GGUF",
        "qwen2.5", 7_600_000_000, 32768, "gguf", "apache-2.0",
        "GGUF mirror of Qwen2.5-7B-Instruct — the persona finetune base.",
        ("gguf", "qwen", "7b", "quantized"),
    ),
    CatalogEntry(
        "bartowski/Phi-3.5-mini-instruct-GGUF",
        "phi-3.5", 3_800_000_000, 131072, "gguf", "mit",
        "GGUF quants of Phi-3.5-mini — strong for the phone's RAM.",
        ("gguf", "phi", "phi-3.5", "mini", "quantized"),
    ),
    CatalogEntry(
        "bartowski/Mistral-Nemo-Instruct-2407-GGUF",
        "mistral", 12_200_000_000, 32768, "gguf", "apache-2.0",
        "GGUF quants of Mistral Nemo 12B.",
        ("gguf", "mistral", "nemo", "quantized"),
    ),
)


def search_catalog(
    query: str = "",
    *,
    kind: str = "",
    max_params: int | None = None,
    min_context: int = 0,
    tag: str = "",
    limit: int = 10,
) -> list[CatalogEntry]:
    """Filter the catalog. Empty query returns everything up to ``limit``."""
    needle = query.lower()
    out: list[CatalogEntry] = []
    for entry in MODEL_CATALOG:
        if kind and entry.kind != kind:
            continue
        if max_params is not None and entry.params > max_params:
            continue
        if entry.context_length < min_context:
            continue
        if tag and tag.lower() not in {t.lower() for t in entry.tags}:
            continue
        if needle:
            haystack = " ".join(
                [entry.repo_id.lower(), entry.family.lower(), entry.notes.lower(), *entry.tags]
            )
            if needle not in haystack:
                continue
        out.append(entry)
    out.sort(key=lambda e: -e.params)
    return out[:limit]


def _scores_of(record: Any) -> dict[str, Any]:
    """Read eval_scores from either a ModelRecord or a raw row.

    ``by_name()`` returns a dataclass while ``repo.get()`` returns a dict, and
    both can reach the promotion gate. Calling ``.get()`` on the dataclass was an
    AttributeError waiting to happen on every gated promotion.
    """
    raw = getattr(record, "eval_scores", None)
    if raw is None and isinstance(record, dict):
        raw = record.get("eval_scores")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "{}")
        except json.JSONDecodeError:
            raw = {}
    return raw if isinstance(raw, dict) else {}


@dataclass
class ModelRecord:
    """A model this system knows about."""

    id: str
    name: str
    family: str = ""
    kind: str = "foundation"
    source: str = ""
    revision: str = ""
    params: int = 0
    context_length: int = 0
    quantization: str = ""
    license: str = ""
    sha256: str = ""
    path: str = ""
    size_bytes: int = 0
    active: bool = False
    base_model: str = ""
    eval_scores: dict[str, Any] = field(default_factory=dict)
    created_at: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "ModelRecord":
        return cls(
            id=row["id"],
            name=row["name"],
            family=row.get("family", "") or "",
            kind=row.get("kind", "foundation") or "foundation",
            source=row.get("source", "") or "",
            revision=row.get("revision", "") or "",
            params=int(row.get("params") or 0),
            context_length=int(row.get("context_length") or 0),
            quantization=row.get("quantization", "") or "",
            license=row.get("license", "") or "",
            sha256=row.get("sha256", "") or "",
            path=row.get("path", "") or "",
            size_bytes=int(row.get("size_bytes") or 0),
            active=bool(row.get("active")),
            base_model=row.get("base_model", "") or "",
            eval_scores=row.get("eval_scores") or {},
            created_at=float(row.get("created_at") or 0.0),
            metadata=row.get("metadata") or {},
        )

    @property
    def is_local(self) -> bool:
        return bool(self.path)

    @property
    def price_in_per_1m(self) -> float:
        """USD per 1M input tokens (metadata-backed; 0 = free/unknown)."""
        try:
            return float((self.metadata or {}).get("price_in_per_1m", 0.0))
        except (TypeError, ValueError):
            return 0.0

    @property
    def price_out_per_1m(self) -> float:
        try:
            return float((self.metadata or {}).get("price_out_per_1m", 0.0))
        except (TypeError, ValueError):
            return 0.0

    @property
    def quality(self) -> float:
        """Quality prior 0..1 (metadata-backed; 0.5 = unknown)."""
        try:
            return max(0.0, min(1.0, float(
                (self.metadata or {}).get("quality", 0.5))))
        except (TypeError, ValueError):
            return 0.5

    def estimated_cost(self, prompt_tokens: int = 0,
                       completion_tokens: int = 1000) -> float:
        """USD estimate for one call of the given size."""
        return round(
            max(0, prompt_tokens) / 1_000_000 * self.price_in_per_1m
            + max(0, completion_tokens) / 1_000_000 * self.price_out_per_1m,
            9,
        )


class ModelRegistry:
    """Persistent model registry backed by the ``models`` table.

    ``gate_mode`` selects the promotion-gate posture (CR-13):
    ``"strict"`` (default), ``"approval"``, or ``"disabled"`` — see
    the module docstring. ``force_token`` is the expected confirmation
    token for force overrides in ``"approval"`` mode; when empty, the
    ``NM_PROMOTION_FORCE_TOKEN`` env var is used, and when neither is
    set any non-empty token counts as confirmation (deliberate, but
    weak — configure a token in production).
    """

    def __init__(self, db: Database, *, gate_mode: str = "strict",
                 force_token: str | None = None) -> None:
        if gate_mode not in GATE_MODES:
            raise ValidationError(
                f"unknown gate_mode {gate_mode!r}; choose from "
                f"{', '.join(GATE_MODES)}",
                field="gate_mode",
            )
        self.repo = Repository(
            db, "models", json_columns=("eval_scores", "metadata"), timestamp_columns=("created_at",)
        )
        self.db = db
        self.gate_mode = gate_mode
        self.force_token = (
            force_token if force_token is not None
            else os.environ.get("NM_PROMOTION_FORCE_TOKEN", "")
        )

    # ── registration ─────────────────────────────────────────────────────────
    def register(
        self,
        name: str,
        *,
        source: str = "",
        kind: str = "foundation",
        path: str = "",
        sha256: str = "",
        size_bytes: int = 0,
        base_model: str = "",
        revision: str = "",
        metadata: dict[str, Any] | None = None,
        activate: bool = False,
    ) -> ModelRecord:
        if not name:
            raise ValidationError("model name is required")
        catalog = next((e for e in MODEL_CATALOG if e.repo_id == name or e.repo_id == source), None)
        values: dict[str, Any] = {
            "name": name,
            "source": source or name,
            "kind": kind,
            "path": path,
            "sha256": sha256,
            "size_bytes": size_bytes,
            "base_model": base_model,
            "revision": revision,
            "family": catalog.family if catalog else "",
            "params": catalog.params if catalog else 0,
            "context_length": catalog.context_length if catalog else 0,
            "license": catalog.license if catalog else "",
            "metadata": metadata or {},
            "eval_scores": {},
            "created_at": time.time(),
        }
        existing = self.repo.find_one(name=name, revision=revision)
        if existing is not None:
            self.repo.update(existing["id"], values)
            record_id = existing["id"]
        else:
            record_id = self.repo.create(values)["id"]
        if activate:
            self.activate(record_id)
        return self.get(record_id)

    def register_finetune(
        self,
        name: str,
        *,
        base_model: str,
        output_path: str,
        run_id: str = "",
        eval_scores: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> ModelRecord:
        """Record a model this system trained itself."""
        record_id = self.repo.create(
            {
                "name": name,
                "source": "self-trained",
                "kind": "finetune",
                "path": output_path,
                "base_model": base_model,
                "family": base_model.split("/")[0] if "/" in base_model else "",
                "eval_scores": eval_scores or {},
                "metadata": {**(metadata or {}), "training_run": run_id},
                "created_at": time.time(),
            }
        )["id"]
        return self.get(record_id)

    # ── reads ────────────────────────────────────────────────────────────────
    def get(self, record_id: str) -> ModelRecord:
        return ModelRecord.from_row(self.repo.require(record_id))

    def by_name(self, name: str) -> ModelRecord | None:
        row = self.repo.find_one(name=name)
        return ModelRecord.from_row(row) if row else None

    def list(self, *, kind: str = "", active_only: bool = False, limit: int = 100) -> list[ModelRecord]:
        filters: dict[str, Any] = {}
        if kind:
            filters["kind"] = kind
        if active_only:
            filters["active"] = 1
        rows = self.repo.all(order_by="created_at DESC", limit=limit)
        records = [ModelRecord.from_row(r) for r in rows]
        for key, value in filters.items():
            records = [r for r in records if getattr(r, key) == value or (key == "active" and r.active == bool(value))]
        return records

    def active(self) -> ModelRecord | None:
        row = self.repo.find_one(active=1)
        return ModelRecord.from_row(row) if row else None

    # ── activation ───────────────────────────────────────────────────────────
    def _has_passing_gate_record(self, model_name: str) -> bool:
        """True when a training run for this model passed the gate.

        The gate record is the ``training_runs`` row with
        ``output_model == name`` and ``gate_passed == 1`` — the evidence
        :meth:`nomorals.training.registry.TrainingRegistry.evaluate`
        writes. Never raises: a missing table (or any read failure) is
        "no record", not a pass.
        """
        try:
            rows = self.db.query(
                "SELECT 1 FROM training_runs "
                "WHERE output_model = ? AND gate_passed = 1 LIMIT 1",
                (model_name,),
            )
            return bool(rows)
        except Exception:  # noqa: BLE001 — no evidence is not a pass
            return False

    def _check_force_token(self, confirmation_token: str) -> bool:
        """True when the supplied token confirms a force override.

        When the registry has an expected token configured it must
        match exactly; otherwise any non-empty token counts (the
        caller still had to deliberately supply one).
        """
        token = (confirmation_token or "").strip()
        if not token:
            return False
        if self.force_token:
            return token == self.force_token
        return True

    def gate_status(self, name_or_id: str) -> dict[str, Any]:
        """The gate evidence for a model, shaped for diagnostics."""
        row = self.repo.get(name_or_id) or self.repo.find_one(name=name_or_id)
        if row is None:
            raise NotFound(f"model {name_or_id!r} is not registered")
        record = ModelRecord.from_row(row)
        return {
            "name": record.name,
            "kind": record.kind,
            "gate_mode": self.gate_mode,
            "has_passing_gate_record": (
                self._has_passing_gate_record(record.name)
                if record.kind == "finetune" else True
            ),
            "gate_required": record.kind == "finetune"
            and self.gate_mode != "disabled",
        }

    def _activate_row(self, row: dict[str, Any]) -> ModelRecord:
        """The raw active-switch, no gate. Used by :meth:`activate`
        after the gate passes, and by the demote/restore path
        (:meth:`nomorals.training.registry.TrainingRegistry.demote`),
        which restores a model that already served — restoring is not
        a promotion, so the gate does not apply to it."""
        with self.db.transaction():
            self.db.execute("UPDATE models SET active = 0 WHERE active = 1")
            self.db.execute("UPDATE models SET active = 1 WHERE id = ?", (row["id"],))
        return self.get(row["id"])

    def activate(
        self,
        name_or_id: str,
        *,
        force: bool = False,
        approver: str = "",
        reason: str = "",
        confirmation_token: str = "",
    ) -> ModelRecord:
        """Make one model active, deactivating all others. Atomic.

        The promotion gate lives here (CR-13), not just in the training
        registry — any caller that activates a ``finetune`` goes through
        it, including ``register(activate=True)`` and the CLI. A
        ``finetune`` activates only with a passing gate record, unless:

        * ``gate_mode == "disabled"`` (loud warning, no enforcement), or
        * ``gate_mode == "approval"`` and the call is a force override
          carrying a named ``approver``, a ``reason``, and a valid
          ``confirmation_token`` (all three; the override is logged).

        In ``"strict"`` mode (the default) ``force`` is not accepted at
        all. Foundation models are unaffected — the gate is about
        self-trained models regressing the system, not about choosing a
        downloaded checkpoint.
        """
        row = self.repo.get(name_or_id) or self.repo.find_one(name=name_or_id)
        if row is None:
            raise NotFound(f"model {name_or_id!r} is not registered")
        record = ModelRecord.from_row(row)
        if record.kind == "finetune" and self.gate_mode != "disabled":
            if self._has_passing_gate_record(record.name):
                pass  # gate evidence exists — proceed
            elif self.gate_mode == "strict":
                raise ValidationError(
                    f"refusing to activate finetune {record.name!r}: no "
                    "passing gate record (no training run with "
                    "gate_passed=1 for this model); force is not accepted "
                    "in strict gate mode — evaluate the run first, or "
                    "rebuild the registry with gate_mode='approval' for "
                    "an approver-backed override",
                    field="gate",
                )
            else:  # approval mode: force needs all three, or refuse
                missing = [
                    part for part, value in (
                        ("force=True", force),
                        ("approver", (approver or "").strip()),
                        ("reason", (reason or "").strip()),
                        ("confirmation_token",
                         self._check_force_token(confirmation_token)),
                    )
                    if not value
                ]
                if missing:
                    raise ValidationError(
                        f"refusing to activate finetune {record.name!r} "
                        "without a passing gate record: force override "
                        f"is missing {', '.join(missing)} (approval mode "
                        "requires force=True plus a named approver, a "
                        "reason, and a valid confirmation token)",
                        field="gate",
                    )
                _log.warning(
                    "force-activating finetune %s (no passing gate "
                    "record) — approver=%r reason=%r token=%s",
                    record.name, approver, reason,
                    hashlib.sha256(
                        confirmation_token.encode()).hexdigest()[:16],
                )
        elif record.kind == "finetune":
            _log.warning(
                "activating finetune %s with the promotion gate DISABLED "
                "(gate_mode='disabled'); no gate evidence was checked",
                record.name,
            )
        activated = self._activate_row(row)
        _log.info("activated model %s (%s)", activated.name, activated.kind)
        return activated

    def deactivate(self, name_or_id: str) -> int:
        row = self.repo.get(name_or_id) or self.repo.find_one(name=name_or_id)
        if row is None:
            return 0
        return self.db.execute("UPDATE models SET active = 0 WHERE id = ?", (row["id"],)).rowcount

    # ── evaluation ───────────────────────────────────────────────────────────
    def record_eval(self, name_or_id: str, scores: dict[str, Any]) -> ModelRecord:
        row = self.repo.get(name_or_id) or self.repo.find_one(name=name_or_id)
        if row is None:
            raise NotFound(f"model {name_or_id!r} is not registered")
        merged = {**(row.get("eval_scores") or {}), **scores}
        if isinstance(merged, str):
            merged = json.loads(merged or "{}")
        self.repo.update(row["id"], {"eval_scores": merged})
        return self.get(row["id"])

    def beats_incumbent(
        self, candidate: str, metric: str = "score", *, tolerance: float = 0.0,
        metrics: Sequence[str] | None = None,
    ) -> bool:
        """The promotion gate: is the candidate at least as good as what is live?

        Without this check, an auto-finetune loop monotonically degrades the
        system: every run that "trains successfully" gets promoted regardless of
        whether it actually improved anything.

        True only when *both* models are scored on the same metric set
        (CR-13): an unscored champion used to pass by default
        (``margin is None`` → pass), and an unscored candidate used to
        pass when there was no incumbent at all. Now a missing score on
        either side is a fail, not a pass. ``metrics`` compares on a
        whole set at once — the candidate must win on *every* metric in
        it; ``metric`` is the single-metric shorthand for the same rule.
        With no incumbent live, the candidate still has to be scored —
        "nothing to beat" is not evidence it is any good.
        """
        wanted = tuple(metrics) if metrics is not None else (metric,)
        candidate_record = self.by_name(candidate) or self.repo.get(candidate)
        if candidate_record is None:
            raise NotFound(f"model {candidate!r} is not registered")
        candidate_scores = _scores_of(candidate_record)
        for name in wanted:
            if name not in candidate_scores:
                return False
        current = self.active()
        if current is None:
            return True
        current_scores = _scores_of(current)
        for name in wanted:
            if name not in current_scores:
                return False
            try:
                if float(candidate_scores[name]) < float(current_scores[name]) - tolerance:
                    return False
            except (TypeError, ValueError):
                return False
        return True

    # ── maintenance ──────────────────────────────────────────────────────────
    def delete(self, name_or_id: str) -> int:
        row = self.repo.get(name_or_id) or self.repo.find_one(name=name_or_id)
        if row is None:
            return 0
        return self.repo.delete(row["id"])

    def local_models(self) -> list[ModelRecord]:
        return [m for m in self.list(limit=500) if m.is_local]

    def set_pricing(self, name_or_id: str, *, price_in: float = 0.0,
                    price_out: float = 0.0,
                    quality: float | None = None) -> ModelRecord:
        """Stamp OpenRouter-shaped pricing onto a record's metadata.

        No schema migration — pricing lives in the metadata JSON column.
        """
        row = self.repo.get(name_or_id) or self.repo.find_one(name=name_or_id)
        if row is None:
            raise NotFound(f"model {name_or_id!r} is not registered")
        metadata = dict(row.get("metadata") or {})
        metadata["price_in_per_1m"] = max(0.0, float(price_in))
        metadata["price_out_per_1m"] = max(0.0, float(price_out))
        if quality is not None:
            metadata["quality"] = max(0.0, min(1.0, float(quality)))
        self.repo.update(row["id"], {"metadata": metadata})
        return self.get(row["id"])

    def cheapest_local(self) -> ModelRecord | None:
        """Cheapest local model (free first) — for cost-aware local picks."""
        models = self.local_models()
        if not models:
            return None
        return min(models,
                   key=lambda m: (m.price_in_per_1m, m.price_out_per_1m,
                                  m.name))

    def best_eval(self, metric: str = "score") -> ModelRecord | None:
        """Highest eval-score record for ``metric`` (None when unscored)."""
        scored: list[tuple[float, ModelRecord]] = []
        for m in self.list(limit=500):
            try:
                value = float(_scores_of(m).get(metric, float("nan")))
            except (TypeError, ValueError):
                continue
            if value == value:  # drop NaN
                scored.append((value, m))
        if not scored:
            return None
        return max(scored, key=lambda t: (t[0], t[1].name))[1]

    def stats(self) -> dict[str, Any]:
        active = self.active()
        return {
            "total": self.repo.count(),
            "finetunes": len(self.list(kind="finetune")),
            "local": len(self.local_models()),
            "active": active.name if active else None,
            "bytes": sum(m.size_bytes for m in self.list(limit=1000)),
        }
