"""Devon Image Studio — the high-level API over the imggen organ.

This is what chat (``/image``) and the CLI (``nm imggen``) talk to.
Everything here is honest about profile limits: capabilities are
gated at call time with clear messages, never silently missing.

- :class:`Studio`: generate/batch/img2img/inpaint/outpaint/upscale,
  backed by the best available pipeline (native checkpoint first,
  then the legacy generative backends).
- Documents (Echelon Wave 2): the edit methods are
  :class:`~.document.ImageDocument` renders underneath, and the
  ``*_document`` builders + :meth:`Studio.render_document` expose
  the same edits as unrendered, non-destructive documents whose
  sidecars record which rung produced each stage.
- Checkpoint management: list, describe, merge (EMA + LoRA bake).
- Deferred generation: :meth:`Studio.defer_generate` records a
  generate request as a durable job when this box cannot render
  (no torch / no checkpoint / no forwarded GPU); ``deferred_jobs``
  lists it and ``run_deferred`` renders it when the box can — the
  job keeps its attempts + last error until it succeeds or is
  cancelled, never a silent drop.
- LoRA management: list trained adapters, train new ones.
- :func:`training_dashboard`: read a run's loss.jsonl → summary with
  sparkline, for chat/CLI display.
- Character consistency: :func:`character_sheet` generates a
  multi-pose reference grid locked to one seed + prompt anchor; the
  same anchor reproduces the character later.
"""

from __future__ import annotations

import glob
import json
import os
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from . import ImgGenError, TORCH_AVAILABLE, checkpoint_dir
from .failures import record_failure

__all__ = [
    "Studio",
    "StudioConfig",
    "training_dashboard",
    "character_sheet",
    "merge_checkpoints",
]


def _profile_kind() -> str:
    try:
        from ...core.profiles import get_profile_kind

        return get_profile_kind()
    except Exception as e:
        record_failure("studio._profile_kind", e)
        return "laptop"


@dataclass
class StudioConfig:
    """Studio-wide defaults, overridable per call."""

    checkpoint: str = ""      # run name, registry model name, or path;
                              # "" = registry default (native, then SD1.5)
    lora: str = ""            # LoRA adapter name to apply
    lora_scale: float = 1.0
    device: str = ""
    dtype: str = ""           # "fp32"|"fp16"|"bf16"; "" = profile default
                              # (bf16 on CUDA, fp32 on CPU)
    quant: str = ""           # "none"|"int8"; "" = none


class Studio:
    """The image studio. Lazily builds the pipeline on first use."""

    def __init__(self, config: StudioConfig | None = None) -> None:
        self.config = config or StudioConfig()
        self._pipeline = None
        self._pipeline_key: tuple = ()
        #: Progress callback for a stock-checkpoint provision
        #: (``progress(downloaded, total)``) — set by a caller that
        #: can show it (chat's slow-command working message covers
        #: the wait live). None means log-only.
        self.provision_progress = None
        #: Facts from the most recent stock-checkpoint provision
        #: on this Studio (None when no provision ran) — the
        #: caller reports it so the owner sees what landed.
        self.last_provision: dict | None = None
        #: Disclosures from the most recent generate() (e.g. the
        #: hashing-tokenizer fallback warning for SD1.5 models whose
        #: checkpoint has no BPE vocab nearby). Also written into the
        #: output sidecar and the imggen log — never silent.
        self.last_warnings: list[str] = []
        #: Where the most recent generate() actually rendered: "local",
        #: or "forwarded <url>" when the job routed to the attested
        #: forwarded GPU. ``generate_document`` names it in the rung.
        self.last_route: str = "local"
        #: The dtype/quant the cached pipeline was actually built
        #: with ("" until a pipeline is built). The sidecar records
        #: these for local renders.
        self.last_dtype: str = ""
        self.last_quant: str = ""
        #: Timing store override (tests inject a tmp-path store);
        #: None means the default store beside the checkpoints.
        #: The store records every successful local render's
        #: duration, and the median decides the CPU-slow route.
        self.timing_store = None

    def _timing_store(self):
        """The render-timing store: the injected one, else the default."""
        if self.timing_store is None:
            from .timing import default_timing_store

            self.timing_store = default_timing_store()
        return self.timing_store

    def timing_line(self) -> str | None:
        """Local render median for the checkpoints displays, or None
        when no local render has been timed yet."""
        from .timing import local_timing_line

        return local_timing_line(self._timing_store())

    # -- pipeline ----------------------------------------------------
    def _resolve_entry(self, *, provision: bool = False) -> dict:
        """Resolve StudioConfig.checkpoint through the registry.

        Accepts a native run name, a registry model name, or a path.
        "" (default) picks the registry's default loadable model —
        Devon's native class first, then SD1.5, then SDXL, then
        FLUX. A registered but not-yet-loadable model (e.g. a
        diffusers-layout FLUX transformer) raises with its registry
        reason instead of vanishing.

        With ``provision=True`` and no loadable entry at all, the
        stock SD1.5 checkpoint is fetched for her (see
        :mod:`.provision`) and the re-listed registry decides —
        a bare generate works out of the box. Display probes
        (``readiness``, ``checkpoints``) call with ``provision=False``:
        a listing must never start a 4 GB download. An explicit
        checkpoint name never provisions — a name that is not
        there is still "not found". Provision is skipped when
        torch is absent: weights this box cannot load are waste,
        and the caller falls through to the next rung (the
        serverless backend) instead.
        """
        from .registry import list_models, resolve

        want = self.config.checkpoint
        if want:
            entry = resolve(want)
            if entry is None:
                names = ", ".join(e["name"] for e in list_models()) \
                    or "none installed"
                raise ImgGenError(
                    f"checkpoint {want!r} not found in the imggen "
                    f"registry; available: {names}")
            if not entry["loadable"]:
                raise ImgGenError(
                    f"{entry['name']} ({entry['model_class']}) is "
                    f"installed but not loadable: "
                    f"{entry['loadable_reason']}")
            return entry
        entries = list_models()
        loadable = [e for e in entries if e["loadable"]]
        if loadable:
            return loadable[0]
        if provision and TORCH_AVAILABLE:
            from .provision import ensure_stock_checkpoint

            try:
                facts = ensure_stock_checkpoint(
                    progress=self.provision_progress)
            except ImgGenError as exc:
                raise ImgGenError(
                    "no loadable image checkpoint — and fetching "
                    f"the stock one failed: {exc}") from exc
            self.last_provision = facts
            entries = list_models()
            loadable = [e for e in entries if e["loadable"]]
            if loadable:
                return loadable[0]
            raise ImgGenError(
                "stock checkpoint fetched but the registry still "
                "lists no loadable image model — refusing to "
                "pretend it landed")
        if entries:
            first = entries[0]
            raise ImgGenError(
                f"image models are installed but none is loadable "
                f"yet — e.g. {first['name']} ({first['model_class']}): "
                f"{first['loadable_reason']}")
        raise ImgGenError(
            "no native checkpoint yet — train one with "
            "`nm imggen train --data <folder>` (needs torch; "
            "a tiny 64px model trains on CPU in minutes), or drop an "
            "SD1.5, SDXL or FLUX .safetensors into the imggen "
            "checkpoint dir")

    def _effective_dtype_quant(self, entry: dict) -> tuple[str, str]:
        """(dtype, quant) this Studio will load ``entry`` with.

        Config "" means the profile default (bf16 on CUDA, fp32 on
        CPU — see dtype.resolve_request). A native checkpoint is
        fp32-only: an explicit dtype/quant on one is refused by
        name instead of silently ignored. The combination is
        validated (fp16 needs CUDA, int8 is CPU-only) before any
        weight is touched, so the refusal is cheap.
        """
        from .dtype import normalize_dtype, normalize_quant, resolve_request

        want_dtype = normalize_dtype(self.config.dtype)
        want_quant = normalize_quant(self.config.quant)
        if entry["model_class"] == "native" and (
                want_dtype is not None or want_quant != "none"):
            raise ImgGenError(
                "native checkpoints are fp32-only — dtype/quant "
                "do not apply to Devon's own tiny trained models; "
                "pick an SD1.5, SDXL or FLUX checkpoint for dtype "
                "selection")
        dtype, quant, _device = resolve_request(
            self.config.dtype, self.config.quant,
            device=self.config.device)
        return dtype, quant

    def pipeline(self):
        """The resolved pipeline, built once and cached.

        Native entries load through the original native loader;
        SD1.5 entries load through Devon's own SD implementation
        behind the Studio-protocol adapter; SDXL entries load
        through the SDXL loader the same way; FLUX entries load
        through the FLUX loader the same way.
        """
        from .pipeline import load_native_checkpoint

        # The real render path provisions: a bare generate with no
        # loadable checkpoint fetches the stock one (see
        # _resolve_entry). Display probes call _resolve_entry
        # directly with provision=False and never download.
        entry = self._resolve_entry(provision=True)
        dtype, quant = self._effective_dtype_quant(entry)
        key = (self.config.checkpoint, self.config.device, dtype,
               quant)
        if self._pipeline is None or self._pipeline_key != key:
            if not TORCH_AVAILABLE:
                raise ImgGenError(
                    "native image generation needs torch: "
                    "pip install torch")
            if entry["model_class"] == "native":
                self._pipeline = load_native_checkpoint(
                    entry["path"], device=self.config.device)
            elif entry["model_class"] in ("sd15", "sdxl", "flux"):
                # VRAM fit check BEFORE loading: a FLUX bf16 load is
                # ~34 GB of weights — refusing here beats an OOM
                # mid-load. The device is CUDA when explicitly
                # requested, or when auto and a local GPU was
                # detected; detect_gpu() never raises and probes
                # torch only in a subprocess, so this stays safe
                # when torch is absent. Unknown VRAM is "not
                # verified", never an invented number.
                from ...core.gpu import detect_gpu
                from .dtype import check_fit

                info = detect_gpu()
                device = self.config.device
                is_cuda = (device.startswith("cuda")
                           or (not device
                               and info.path == "local"))
                if is_cuda:
                    fits, reason = check_fit(
                        entry["model_class"], dtype, quant,
                        vram_gb=info.vram_gb)
                    if not fits:
                        raise ImgGenError(reason)
                if entry["model_class"] == "sd15":
                    from .sdcompat import SD15Pipeline, SD15StudioAdapter

                    self._pipeline = SD15StudioAdapter(
                        SD15Pipeline.from_safetensors(
                            entry["path"], device=self.config.device,
                            dtype=dtype, quant=quant))
                elif entry["model_class"] == "sdxl":
                    from .sdxl import SDXLPipeline, SDXLStudioAdapter

                    self._pipeline = SDXLStudioAdapter(
                        SDXLPipeline.from_safetensors(
                            entry["path"], device=self.config.device,
                            dtype=dtype, quant=quant))
                else:
                    from .flux import FLUXPipeline, FLUXStudioAdapter

                    self._pipeline = FLUXStudioAdapter(
                        FLUXPipeline.from_safetensors(
                            entry["path"], device=self.config.device,
                            dtype=dtype, quant=quant))
            else:  # registry said loadable; classes are native|sd15|sdxl|flux
                raise ImgGenError(
                    f"registry marks {entry['name']} "
                    f"({entry['model_class']}) loadable but Studio has "
                    f"no loader for that class")
            self._pipeline_key = key
            self.last_dtype = dtype
            self.last_quant = quant
        return self._pipeline

    def _gate(self, capability: str, min_profile: str = "laptop") -> None:
        """Profile gate with an honest message. Never silent."""
        order = ["termux", "laptop", "workstation"]
        have = _profile_kind()
        if have not in order:
            have = "laptop"
        if order.index(have) < order.index(min_profile):
            raise ImgGenError(
                f"{capability} needs at least a {min_profile} profile "
                f"(current: {have}); the capability exists, this "
                f"machine just can't run it well")

    # -- generation --------------------------------------------------
    def _local_ready(self) -> tuple[bool, str]:
        """Can this box render locally, without loading weights?

        ``True`` when torch imports and the registry resolves a
        loadable checkpoint (``_resolve_entry`` raises
        :class:`ImgGenError` with the reason otherwise — no torch, no
        checkpoint, or the named checkpoint missing). This is the
        routing probe: it never loads the pipeline, so it is cheap
        enough to run on every generate().
        """
        if not TORCH_AVAILABLE:
            return False, "torch is not installed on this box"
        try:
            self._resolve_entry()
        except ImgGenError as exc:
            return False, str(exc)
        return True, ""

    def readiness(self) -> tuple[bool, str]:
        """(ready, line) for display: checkpoint + dtype/quant + device.

        Without torch: (False, "torch is not installed on this
        box"). Otherwise the resolved registry entry plus the
        effective dtype/quant, e.g.
        ``sd15 at bf16, quant none, on cuda`` — the choice is
        always visible, never silent. A refusal (unknown dtype,
        fp16 on CPU, native + dtype) returns (False, reason).
        """
        if not TORCH_AVAILABLE:
            return False, "torch is not installed on this box"
        try:
            entry = self._resolve_entry()
            dtype, quant = self._effective_dtype_quant(entry)
        except ImgGenError as exc:
            return False, str(exc)
        from .dtype import describe_load

        device = self.config.device or "auto"
        line = describe_load(entry["model_class"], dtype, quant,
                             device)
        return True, (f"{entry['name']} — {line}")

    def _generate_remote(self, prompt: str, *, save_to, local_reason,
                         **kwargs) -> list[str]:
        """Render on the attested forwarded GPU and save locally.

        Only the single-image sampling knobs travel (see
        :mod:`.remote`); the returned PNG is decoded with PIL and
        saved through the same :meth:`_finalize` as a local render,
        so the sidecar prompt + warnings land exactly as usual. A
        remote failure raises naming both failures — the remote one
        and the local unavailability that caused the routing — never
        a faked image and never a silent fall-through.
        """
        from .remote import remote_generate

        params = {k: kwargs[k] for k in (
            "seed", "steps", "guidance_scale", "width", "height",
            "negative_prompt", "sampler",
        ) if kwargs.get(k) is not None}
        try:
            raw, info = remote_generate(
                prompt, checkpoint=self.config.checkpoint, **params)
        except ImgGenError as exc:
            raise ImgGenError(
                f"remote render failed: {exc}; "
                f"local unavailable: {local_reason}") from exc
        from io import BytesIO

        from PIL import Image

        try:
            image = Image.open(BytesIO(raw))
            image.load()
        except Exception as exc:  # noqa: BLE001 - undecodable is a failure
            raise ImgGenError(
                "remote render returned undecodable image bytes: "
                f"{exc}") from exc
        url = str(info.get("endpoint") or "")
        model = str(info.get("model") or "")
        self.last_warnings = [
            "rendered on the forwarded GPU at " + url
            + (f" ({model})" if model else "")
        ]
        self.last_route = f"forwarded {url}"
        return self._finalize([image], prompt, save_to)

    def generate(self, prompt: str, **kwargs):
        """Text-to-image. kwargs → PipelineConfig fields + save path.

        ``aspect_ratio`` ("16:9", "9:16", …) is accepted and translated
        to width/height via :func:`resolve_aspect_ratio` — it is not a
        PipelineConfig field, so without the translation it was
        silently dropped by the field filter below and a 16:9 request
        rendered square. Explicit width/height always win.

        ``allow_remote`` (default True): when this box cannot render
        locally and an attested forwarded GPU clears the generating
        floor, the job routes there (see :mod:`.remote`). The endpoint
        passes ``allow_remote=False`` — a forwarded request is never
        forwarded on. A multi-image request (``batch_size`` > 1) never
        routes: the wire carries one image.
        """
        from .pipeline import PipelineConfig, resolve_aspect_ratio

        save_to = kwargs.pop("save_to", None)
        allow_remote = kwargs.pop("allow_remote", True)
        aspect = kwargs.pop("aspect_ratio", None)
        # dtype/quant per render: validated BEFORE the torch check,
        # so a bad dtype is refused by name instead of hiding
        # behind "torch is not installed". Applied to this Studio's
        # config (dataclasses.replace) so the pipeline build below
        # picks them up — and the choice sticks for later renders
        # on this Studio.
        req_dtype = kwargs.pop("dtype", None)
        req_quant = kwargs.pop("quant", None)
        explicit = bool(req_dtype) or bool(req_quant)
        if explicit:
            import dataclasses

            from .dtype import resolve_request

            resolve_request(req_dtype or self.config.dtype,
                            req_quant or self.config.quant,
                            device=self.config.device)
            self.config = dataclasses.replace(
                self.config,
                dtype=req_dtype or self.config.dtype,
                quant=req_quant or self.config.quant)
        if aspect:
            aw, ah = resolve_aspect_ratio(str(aspect))
            kwargs.setdefault("width", aw)
            kwargs.setdefault("height", ah)
        ready, local_reason = self._local_ready()
        batch = kwargs.get("batch_size", 1)
        # CPU-slow trigger: a local box that CAN render but takes
        # longer than the threshold on the median render routes the
        # same way the not-ready case does — the forwarded GPU is
        # plainly faster. No history means not slow: the box renders
        # locally exactly as before. The slow check is skipped when
        # local is not ready (the not-ready branch already routes).
        from .timing import local_is_slow

        slow, slow_reason = ((False, "")
                             if not ready
                             else local_is_slow(self._timing_store()))
        route_reason = local_reason if not ready else slow_reason
        if ((not ready or slow) and allow_remote
                and (batch == 1 or batch is None)):
            if explicit:
                raise ImgGenError(
                    "dtype/quant cannot be forwarded — the "
                    "forwarded GPU renders with its own dtype; "
                    "render locally or drop the dtype/quant "
                    "request")
            from .remote import remote_available

            ok, _why = remote_available()
            if ok:
                return self._generate_remote(
                    prompt, save_to=save_to, local_reason=route_reason,
                    **kwargs)
        pipe = self.pipeline()
        cfg = PipelineConfig(**{k: v for k, v in kwargs.items()
                                 if k in PipelineConfig.__dataclass_fields__})
        started = time.monotonic()
        images = pipe.generate(prompt, cfg)
        # Only a successful local render seeds the median — a failed
        # render's duration is not a render duration. A forwarded
        # render never reaches here, so it never feeds the local p50.
        self._timing_store().record(time.monotonic() - started)
        self.last_route = "local"
        self.last_warnings = list(
            getattr(pipe, "last_warnings", None) or [])
        if self.last_warnings:
            import logging

            log = logging.getLogger("nomorals.media.imggen")
            for w in self.last_warnings:
                log.warning("studio generate: %s", w)
        return self._finalize(images, prompt, save_to)

    def batch(self, prompts: list[str], **kwargs) -> list[str]:
        """Batch generation → list of saved paths."""
        paths: list[str] = []
        for p in prompts:
            paths.extend(self.generate(p, **kwargs))
        return paths

    # -- deferred generation (the honest no-torch path) ---------------
    #: JSON-safe generate kwargs a deferred job may carry. Anything
    #: else is refused at defer time, not silently dropped at run
    #: time — a job file must mean exactly what it will run.
    _DEFERRED_KEYS = ("steps", "guidance_scale", "seed", "width",
                      "height", "negative_prompt", "sampler",
                      "batch_size", "aspect_ratio", "checkpoint",
                      "device", "dtype", "quant")

    def _deferred_dir(self) -> Path:
        """Where deferred-job records live.

        Tests inject ``studio.deferred_dir``; otherwise it is the
        checkpoint dir's ``deferred/`` (never /tmp — a deferred job
        is a promise that must survive a reboot)."""
        override = getattr(self, "deferred_dir", None)
        if override:
            directory = Path(override)
        else:
            directory = Path(checkpoint_dir()) / "deferred"
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    def _deferred_path(self, job_id: str) -> Path:
        return self._deferred_dir() / f"{job_id}.json"

    def _load_job(self, path: Path) -> dict:
        with open(path) as fh:
            job = json.load(fh)
        if not isinstance(job, dict) or "id" not in job:
            raise ImgGenError(f"deferred job file {path} is not a job")
        return job

    def _save_job(self, job: dict) -> None:
        path = self._deferred_path(job["id"])
        tmp = path.with_suffix(".tmp")
        with open(tmp, "w") as fh:
            json.dump(job, fh, indent=2, default=str)
        os.replace(tmp, path)

    def defer_generate(self, prompt: str, *, save_to: str | None = None,
                       **kwargs) -> dict:
        """Record a generate request to run later — the honest path
        when this box cannot render right now (no torch, no
        checkpoint, no forwarded GPU). The job is a durable JSON
        record, not a silent drop: :meth:`deferred_jobs` lists it,
        :meth:`run_deferred` renders it when the box can, and the
        record keeps its attempts + last error until it succeeds
        or is cancelled. Raises ImgGenError for an empty prompt or
        an unknown kwarg."""
        if not (prompt or "").strip():
            raise ImgGenError("defer_generate needs a prompt")
        unknown = sorted(set(kwargs) - set(self._DEFERRED_KEYS))
        if unknown:
            raise ImgGenError(
                "deferred generate does not take "
                + ", ".join(unknown) + " — allowed: "
                + ", ".join(self._DEFERRED_KEYS))
        job = {
            "id": uuid.uuid4().hex[:12],
            "kind": "generate",
            "prompt": prompt,
            "kwargs": {k: kwargs[k] for k in self._DEFERRED_KEYS
                       if k in kwargs and kwargs[k] is not None},
            "save_to": save_to,
            "status": "pending",
            "attempts": 0,
            "last_error": "",
            "created_at": datetime.now(UTC).isoformat(),
            "finished_at": "",
            "paths": [],
        }
        self._save_job(job)
        return dict(job)

    def deferred_jobs(self, *, status: str | None = None) -> list[dict]:
        """All deferred jobs, oldest first (``status`` filters)."""
        jobs = []
        for path in sorted(self._deferred_dir().glob("*.json")):
            try:
                jobs.append(self._load_job(path))
            except (OSError, ValueError, ImgGenError) as exc:
                record_failure("studio.deferred_jobs", exc)
        jobs.sort(key=lambda j: j.get("created_at", ""))
        if status:
            jobs = [j for j in jobs if j.get("status") == status]
        return jobs

    def cancel_deferred(self, job_id: str) -> dict:
        """Drop a pending deferred job. Done jobs are refused —
        their record is the receipt of a render that happened."""
        path = self._deferred_path(job_id)
        if not path.exists():
            raise ImgGenError(f"no deferred job {job_id!r}")
        job = self._load_job(path)
        if job.get("status") == "done":
            raise ImgGenError(
                f"deferred job {job_id!r} already rendered — its "
                "record is the receipt; it cannot be cancelled")
        path.unlink()
        return {"ok": True, "id": job_id, "cancelled": True}

    def run_deferred(self, job_id: str | None = None) -> list[dict]:
        """Render pending deferred jobs — one (``job_id``) or all.

        A job that renders becomes ``done`` with its paths. A job
        that cannot render yet stays ``pending`` with ``attempts``
        + 1 and ``last_error`` set — the failure is recorded on
        the job, never swallowed, and the next run retries it.
        A job with a bad prompt/params fails the same way (the
        record names the refusal); nothing here raises for a
        single job, so one bad job never blocks the rest. Returns
        the updated records."""
        jobs = (self.deferred_jobs(status="pending")
                if job_id is None else
                [j for j in self.deferred_jobs()
                 if j["id"] == job_id])
        if job_id is not None and not jobs:
            raise ImgGenError(f"no deferred job {job_id!r}")
        outcomes: list[dict] = []
        for job in jobs:
            if job.get("status") != "pending":
                outcomes.append(job)
                continue
            job["attempts"] = int(job.get("attempts") or 0) + 1
            job_kwargs = dict(job.get("kwargs") or {})
            config_keys = ("checkpoint", "device", "dtype", "quant")
            config_over = {k: job_kwargs.pop(k) for k in config_keys
                           if job_kwargs.get(k)}
            previous_config = self.config
            try:
                if config_over:
                    import dataclasses

                    self.config = dataclasses.replace(
                        self.config, **config_over)
                paths = self.generate(job["prompt"],
                                      save_to=job.get("save_to"),
                                      **job_kwargs)
                job["status"] = "done"
                job["paths"] = list(paths)
                job["last_error"] = ""
                job["finished_at"] = datetime.now(UTC).isoformat()
            except Exception as exc:  # noqa: BLE001 — recorded, retried
                job["last_error"] = str(exc)
            finally:
                self.config = previous_config
            self._save_job(job)
            outcomes.append(dict(job))
        return outcomes

    def img2img(self, image_path: str, prompt: str,
                strength: float = 0.6, **kwargs):
        save_to = kwargs.pop("save_to", None)
        doc = self.img2img_document(image_path, prompt,
                                    strength=strength, **kwargs)
        return self.render_document(doc, save_to=save_to,
                                    prompt=prompt)

    def inpaint(self, image_path: str, mask_path: str, prompt: str,
                **kwargs):
        save_to = kwargs.pop("save_to", None)
        doc = self.inpaint_document(image_path, mask_path, prompt,
                                    method="neural", **kwargs)
        return self.render_document(doc, save_to=save_to,
                                    prompt=prompt)

    def remove_object(self, image_path: str, *, mask=None,
                      description: str | None = None, prompt: str = "",
                      method: str = "auto", locator=None,
                      save_to: str | None = None) -> dict:
        """Remove what ``mask`` or ``description`` names — the
        Cleanup.pictures loop as one call.

        Builds the remove-object document and renders it through the
        document's own executor (neural rung when a pipeline is
        available, CPU tiers otherwise); the op composites the
        source pixels back outside the mask, so the delivered image
        is byte-identical to the source everywhere except the
        removed region. The document stays open for the Studio to
        continue from — see :meth:`remove_object_document`.
        Returns ``{"paths", "mask_rung", "mask_detail", "inpaint",
        "mask_fraction", "synthesised", "description", "notes"}``.
        """
        from PIL import Image

        from .cleanup import (
            SYNTHESISED_FRACTION,
            box_predictor_from_locator,
            default_locator,
            mask_fraction,
            remove_object_document,
        )
        from .masks import MaskRef

        locator = locator or default_locator
        doc = remove_object_document(
            image_path, mask=mask, description=description,
            prompt=prompt, method=method, locator=locator)
        # Resolve the mask once for the report (the op resolves the
        # same recipe again at render — deterministic, same mask).
        ref = MaskRef.from_dict(doc.ops[0].params["mask"])
        with Image.open(image_path) as _im:
            resolved = ref.resolve(_im.convert("RGB"))
        pipeline = None
        notes: list[str] = []
        if method == "neural":
            pipeline = self.pipeline()
        elif method == "auto":
            try:
                pipeline = self.pipeline()
            except ImgGenError as exc:
                notes.append(
                    f"neural pipeline unavailable ({exc}); "
                    "CPU rungs used")
        rendered = doc.render(
            pipeline=pipeline,
            box_predictor=box_predictor_from_locator(locator))
        frac = mask_fraction(resolved.mask)
        synthesised = frac >= SYNTHESISED_FRACTION
        paths = self._finalize(
            [rendered.image], prompt or description or "remove object",
            save_to)
        lines = [
            f"remove_object: mask rung {resolved.tier} "
            f"({resolved.detail})",
            "remove_object: inpaint "
            + (rendered.rungs[0] if rendered.rungs else "?"),
            f"remove_object: mask covers {frac:.1%} of the image"
            + (" — synthesised content" if synthesised else ""),
        ]
        lines += [f"note: {n}" for n in notes]
        lines += [f"note: {n}" for n in rendered.notes]
        if lines:
            for path in paths:
                with open(path + ".txt", "a") as f:
                    f.write("\n" + "\n".join(lines))
        return {"paths": paths, "mask_rung": resolved.tier,
                "mask_detail": resolved.detail,
                "inpaint": rendered.rungs[0] if rendered.rungs else "",
                "mask_fraction": round(frac, 4),
                "synthesised": synthesised,
                "description": description or "",
                "notes": notes + list(rendered.notes)}

    def outpaint(self, image_path: str, prompt: str, **kwargs):
        save_to = kwargs.pop("save_to", None)
        ext = {k: kwargs.pop(k) for k in
               ("left", "right", "top", "bottom") if k in kwargs}
        doc = self.outpaint_document(image_path, prompt,
                                     tier="neural", **ext, **kwargs)
        return self.render_document(doc, save_to=save_to,
                                    prompt=prompt)

    def upscale(self, image_path: str, scale: float = 2.0,
                diffusion: bool = False, prompt: str = "",
                creativity: float | None = None,
                save_to: str | None = None) -> list[str]:
        """Upscale. Classical is instant; diffusion synthesizes detail.

        ``creativity`` (0..1, diffusion only): structure-preserving →
        creative reinterpretation slider (see upscale.upscale_diffusion).
        """
        if not diffusion and creativity is not None:
            raise ImgGenError(
                "creativity needs diffusion=True (classical "
                "upscale is always structure-preserving)")
        doc = self.upscale_document(image_path, scale=scale,
                                    diffusion=diffusion, prompt=prompt,
                                    creativity=creativity)
        return self.render_document(
            doc, save_to=save_to, prompt=f"upscale x{scale}")

    def remove_background(self, image_path: str, *,
                          tier: str = "auto", model: str = "",
                          margin: float = 0.06, feather: int = 2,
                          save_to: str | None = None) -> list[str]:
        """One-shot background removal → transparent PNG cutout.

        The Studio document flow: builds the ImageDocument
        holding one remove_background op and renders it. No
        neural pipeline is needed — every rung is local (the
        rembg model rung where provisioned, then the classical
        mask ladder). The sidecar records the rung that served
        the cutout.
        """
        doc = self.remove_background_document(
            image_path, tier=tier, model=model, margin=margin,
            feather=feather)
        return self.render_document(
            doc, save_to=save_to, prompt="remove background")

    # -- documents (Echelon Wave 2 · plan §2.1a) ----------------------
    # The classic methods above are document renders underneath:
    # each builds an ImageDocument (source ref + op list) and
    # render_document() replays it. The *_document builders expose
    # the same edits as unrendered, non-destructive documents —
    # chain more ops, undo, branch, save the project, render later.

    def document(self, image_path: str, *, title: str = ""):
        """Open an :class:`ImageDocument` session over a file."""
        from .document import ImageDocument

        return ImageDocument(image_path, title=title)

    def generate_document(self, prompt: str, **kwargs):
        """Generate, then hand back the result as an ImageDocument
        whose source provenance names the producing rung."""
        from .document import ImageDocument

        paths = self.generate(prompt, **kwargs)
        pipe = self._pipeline
        if self.last_route != "local":
            rung = f"imggen generate via {self.last_route}"
        elif pipe is not None:
            rung = f"imggen generate via {type(pipe).__name__}"
        else:
            rung = "imggen generate"
        notes = list(self.last_warnings)
        if kwargs.get("seed") is not None:
            notes.append(f"seed={kwargs['seed']}")
        return ImageDocument(
            paths[0], title=prompt[:48], source_prompt=prompt,
            source_rung=rung, notes=notes)

    def img2img_document(self, image_path: str, prompt: str,
                         strength: float = 0.6, **kwargs):
        """An unrendered document holding one img2img op."""
        from .document import ImageDocument

        return ImageDocument(image_path).img2img(
            prompt, strength=strength, **kwargs)

    def inpaint_document(self, image_path: str, mask, prompt: str,
                         *, method: str = "auto", **kwargs):
        """An unrendered document holding one inpaint op.

        ``mask``: a mask file path, a :class:`MaskRef`, or its
        dict. A PIL mask cannot be embedded — a document is data;
        save the mask and pass its path instead.
        """
        from .document import ImageDocument
        from .masks import MaskRef

        if isinstance(mask, MaskRef):
            ref = mask
        elif isinstance(mask, dict):
            ref = MaskRef.from_dict(mask)
        elif isinstance(mask, (str, os.PathLike)):
            ref = MaskRef.file(str(mask))
        else:
            raise ImgGenError(
                "inpaint mask must be a file path or a MaskRef — "
                "a document is data and cannot embed mask pixels; "
                "save the mask and pass its path")
        feather = kwargs.pop("feather", 8)
        return ImageDocument(image_path).inpaint(
            prompt, mask=ref, method=method, feather=feather, **kwargs)

    def remove_object_document(self, image_path: str, *, mask=None,
                               description: str | None = None,
                               prompt: str = "", method: str = "auto",
                               locator=None):
        """An unrendered document holding one remove-object op.

        ``mask``: a mask file path, a :class:`MaskRef`, or its dict;
        ``description``: located once at build time through the
        locator (default: the vision rungs) and stored as a MaskRef
        recipe, so the document replays without re-locating. A PIL
        mask cannot be embedded — save it and pass its path.
        """
        from .cleanup import remove_object_document as _build

        return _build(image_path, mask=mask, description=description,
                      prompt=prompt, method=method, locator=locator)

    def outpaint_document(self, image_path: str, prompt: str, *,
                          tier: str = "auto", **kwargs):
        """An unrendered document holding one outpaint op
        (extents as left/right/top/bottom kwargs)."""
        from .document import ImageDocument

        feather = kwargs.pop("feather", 12)
        return ImageDocument(image_path).outpaint(
            prompt, tier=tier, feather=feather, **kwargs)

    def upscale_document(self, image_path: str, scale: float = 2.0,
                         *, diffusion: bool = False, prompt: str = "",
                         creativity: float | None = None):
        """An unrendered document holding one upscale op."""
        from .document import ImageDocument

        if diffusion:
            self._gate("diffusion upscaling", "laptop")
        return ImageDocument(image_path).upscale(
            scale=scale, diffusion=diffusion, prompt=prompt,
            creativity=creativity)

    def remove_background_document(self, image_path: str, *,
                                   tier: str = "auto", model: str = "",
                                   margin: float = 0.06,
                                   feather: int = 2):
        """An unrendered document holding one remove_background
        op — chain more ops, undo, branch, save the project,
        render later."""
        from .document import ImageDocument

        return ImageDocument(image_path).remove_background(
            tier=tier, model=model, margin=margin, feather=feather)

    def optimize(self, image_path: str, *, target: str = "whatsapp",
                 max_bytes: int | None = None,
                 save_to: str | None = None,
                 timeout_s: float = 90.0) -> list[str]:
        """Codec-ladder optimisation → the best trial under the
        target's constraint, saved in the winning codec.

        The Studio document flow: builds the ImageDocument holding
        the resize (when the target resizes) + optimize op and
        renders it — the saved file carries the chosen encoding,
        and the document beside it lets Studio work continue from
        the optimised image. The sidecar records the trial table.
        """
        doc = self.optimize_document(
            image_path, target=target, max_bytes=max_bytes,
            timeout_s=timeout_s)
        return self.render_document(
            doc, save_to=save_to, prompt=f"optimize for {target}")

    def optimize_document(self, image_path: str, *,
                          target: str = "whatsapp",
                          max_bytes: int | None = None,
                          timeout_s: float = 90.0):
        """An unrendered document holding the ladder's winning
        encoding as an ``optimize`` op (plus a ``resize`` op when
        the target resized) — chain more ops, undo, branch, save
        the project, render later."""
        from .optimize import optimize_document as _build

        return _build(image_path, target=target, max_bytes=max_bytes,
                      timeout_s=timeout_s)

    def _code_card_document(self, rendered, save_to):
        """An ImageDocument over one already-rendered card."""
        from .document import ImageDocument

        paths = self._finalize(
            [rendered.image],
            f"code card ({rendered.language}, {rendered.theme})",
            save_to)
        notes = [f"theme: {rendered.theme} "
                 f"(pygments {rendered.style})",
                 f"language: {rendered.language} "
                 f"(lexer {rendered.lexer})",
                 f"font: {rendered.font}",
                 f"render_hash: {rendered.render_hash}"]
        notes += list(rendered.notes)
        return ImageDocument(
            paths[0],
            title=f"code card ({rendered.language})",
            source_prompt="",
            source_rung=f"codecard (pygments {rendered.style}, "
                        f"{rendered.font})",
            notes=notes)

    def code_card_document(self, code: str, *, language: str = "",
                           theme: str | None = None,
                           preset: str = "carbon",
                           chrome: bool | None = None,
                           watermark: bool | None = None, title: str = "",
                           font_size: int | None = None,
                           line_numbers: bool | None = None,
                           save_to: str | None = None):
        """A code card as an unrendered document (Carbon core,
        52-websites #19): the organ renders the code to a PNG
        (real Pygments tokenisation, deterministic — same card,
        same render hash), the document's source is that PNG and
        its provenance names the code, language, theme, lexer and
        font. Chain more ops, undo, branch, save the project,
        render later — :meth:`render_document` replays it.
        ``preset`` is the Ray.so fold (#20): "carbon" honours
        every knob as passed; a "ray*" preset fixes the look
        (theme, gradient backdrop, chrome, watermark, line
        numbers, font size) and names any knob it overrode.
        """
        from .codecard import render_code_image

        rendered = render_code_image(
            code, language=language, theme=theme, preset=preset,
            chrome=chrome, watermark=watermark, title=title,
            font_size=font_size, line_numbers=line_numbers)
        doc = self._code_card_document(rendered, save_to)
        doc.source_prompt = code
        if title:
            doc.title = title
        return doc

    def code_card(self, code: str, *, language: str = "",
                  theme: str | None = None,
                  preset: str = "carbon",
                  chrome: bool | None = None,
                  watermark: bool | None = None, title: str = "",
                  font_size: int | None = None,
                  line_numbers: bool | None = None,
                  save_to: str | None = None) -> dict:
        """Render a code card and hand back the result — the
        Carbon loop as one call. Builds the code-card document
        and renders it through the document's own executor, so
        the delivered PNG is a replay of the document (the same
        path Studio effects continue from). The document is
        saved beside the delivered PNG (<same stem>.json).
        Returns {"paths", "document", "theme", "language",
        "lexer", "font", "render_hash", "preset", "notes"}.
        """
        from .codecard import render_code_image

        rendered = render_code_image(
            code, language=language, theme=theme, preset=preset,
            chrome=chrome, watermark=watermark, title=title,
            font_size=font_size, line_numbers=line_numbers)
        doc = self._code_card_document(rendered, save_to)
        doc.source_prompt = code
        if title:
            doc.title = title
        paths = self.render_document(
            doc, save_to=save_to,
            prompt=f"code card ({doc.source_rung})")
        doc_path = paths[0].rsplit(".", 1)[0] + ".json"
        doc.save(doc_path)
        return {"paths": paths, "document": doc_path,
                "theme": rendered.theme,
                "language": rendered.language,
                "lexer": rendered.lexer, "font": rendered.font,
                "render_hash": rendered.render_hash,
                "preset": rendered.preset,
                "notes": list(rendered.notes)}

    def render_document(self, doc, save_to: str | None = None,
                        prompt: str = "", box_predictor=None
                        ) -> list[str]:
        """Replay an ImageDocument and save the result.

        ``box_predictor`` is passed to the render for description
        masks (a (image, text) -> box locator); documents whose
        MaskRefs already carry a located box/point never call it.

        The Studio pipeline is built when an op requires it
        (img2img, neural inpaint/outpaint, diffusion upscale) —
        its absence then raises honestly. Tiered ops (inpaint /
        outpaint ``auto``) get the pipeline opportunistically: if
        it cannot be built, they render on their CPU rungs and the
        reason is written into the output sidecar, never silent.
        The sidecar also records every op's rung.
        """
        required = any(
            o.op == "img2img"
            or (o.op == "inpaint"
                and o.params.get("method") == "neural")
            or (o.op == "outpaint"
                and o.params.get("tier") == "neural")
            or (o.op == "upscale" and o.params.get("diffusion"))
            for o in doc.ops)
        opportunistic = any(
            (o.op == "inpaint"
             and o.params.get("method", "auto") == "auto")
            or (o.op == "outpaint"
                and o.params.get("tier", "auto") == "auto")
            for o in doc.ops)
        pipeline = None
        notes: list[str] = []
        if required:
            pipeline = self.pipeline()
        elif opportunistic:
            try:
                pipeline = self.pipeline()
            except ImgGenError as exc:
                notes.append(
                    f"neural pipeline unavailable ({exc}); "
                    "CPU rungs used where they exist")
        rendered = doc.render(pipeline=pipeline,
                              box_predictor=box_predictor)
        sidecar_prompt = (prompt or doc.source_prompt or doc.title
                          or "image document")
        # An optimize op decides the encoding of the saved file:
        # its codec becomes the format (and the file extension)
        # and its quality the save quality. An explicit save_to
        # path keeps its stem but takes the codec's extension, so
        # the file never claims a format it is not.
        opt = next((o.params for o in reversed(doc.ops)
                    if o.op == "optimize"), None)
        fmt = None
        quality = None
        lossless = False
        if opt is not None:
            from .optimize import CODEC_EXT, CODEC_FORMAT

            fmt = CODEC_FORMAT[opt["codec"]]
            quality = opt.get("quality")
            lossless = bool(quality is None
                            and opt["codec"] in ("webp", "png"))
            if save_to and not (os.path.isdir(save_to)
                                or save_to.endswith(("/", os.sep))):
                stem, ext = os.path.splitext(save_to)
                want = CODEC_EXT[opt["codec"]]
                if ext.lower() != want:
                    save_to = stem + want
        paths = self._finalize([rendered.image], sidecar_prompt,
                               save_to, fmt=fmt, quality=quality,
                               lossless=lossless)
        lines = [f"rung: {p['op']}: {p['rung']}"
                 + (f" — {p['note']}" if p["note"] else "")
                 for p in rendered.provenance]
        lines += [f"note: {n}" for n in notes]
        if lines:
            for path in paths:
                with open(path + ".txt", "a") as f:
                    f.write("\n" + "\n".join(lines))
        return paths

    @staticmethod
    def _default_name(i: int, ext: str = ".png") -> str:
        # Nanosecond stamp: the old 1-second name made back-to-back
        # generations (batch loops, character sheets) overwrite each
        # other's file AND sidecar prompt.
        return f"imggen_{time.time_ns()}_{i}{ext}"

    def _target_name(self, save_to: str | None, i: int, count: int,
                     out_dir: str, fmt: str | None = None) -> str:
        """Resolve where image ``i`` of ``count`` lands.

        ``save_to`` conventions across callers:
        - a directory (existing, or trailing "/") → a unique generated
          name inside it (the tools pass their out-dir this way; the
          old code treated it as a file path and died in PIL);
        - a file path with a multi-image batch → indexed siblings
          (``name_1.png``, ``name_2.png``…) so no image in the batch
          overwrites another;
        - a file path, single image → exactly that path;
        - None → a unique generated name under the default out dir.
        ``fmt`` (an optimize op's encoding) gives generated names
        the codec's extension instead of ".png".
        """
        ext = {None: ".png", "JPEG": ".jpg", "WEBP": ".webp",
               "PNG": ".png", "AVIF": ".avif"}.get(fmt, ".png")
        if save_to and (os.path.isdir(save_to)
                        or save_to.endswith(("/", os.sep))):
            os.makedirs(save_to, exist_ok=True)
            return os.path.join(save_to, self._default_name(i, ext))
        if save_to:
            if count > 1:
                stem, old = os.path.splitext(save_to)
                return f"{stem}_{i + 1}{old or '.png'}"
            return save_to
        return os.path.join(out_dir, self._default_name(i, ext))

    def _finalize(self, images, prompt: str,
                  save_to: str | None, *, fmt: str | None = None,
                  quality: int | None = None,
                  lossless: bool = False) -> list[str]:
        """Save rendered images. Without ``fmt`` this is the old
        behaviour (PIL saves by extension, PNG by default). With
        ``fmt`` — an optimize op's encoding — the save goes through
        the media-edit save path (metadata stripped, JPEG alpha
        flattened) or the AVIF rung (ffmpeg, since Pillow cannot
        write AVIF on this box)."""
        # NM_HOME-aware (explicit home > NM_HOME > ~/.nomorals
        # via the shared seam), never a hardcoded ~/.nomorals.
        from ...core.failure_store import home_dir as _home_dir

        out_dir = str(_home_dir() / "imggen" / "output")
        os.makedirs(out_dir, exist_ok=True)
        paths = []
        for i, img in enumerate(images):
            name = self._target_name(save_to, i, len(images), out_dir,
                                     fmt=fmt)
            if not os.path.isabs(name):
                name = os.path.join(out_dir, name)
            if fmt is None:
                img.save(name)
            elif fmt == "AVIF":
                from .optimize import save_optimized

                save_optimized(img, name, codec="avif",
                               quality=quality)
            else:
                from ...media_edit.images import save_image

                save_image(img, name, fmt=fmt,
                           quality=quality if quality is not None
                           else 90, lossless=lossless)
            # Sidecar prompt for reproducibility — plus any standing
            # disclosures from the pipeline (e.g. tokenizer fallback),
            # so a saved image never hides how it was made. Local
            # renders also record the dtype/quant the pipeline was
            # built with; forwarded renders name their own dtype on
            # the far side, so nothing is recorded here.
            with open(name + ".txt", "w") as f:
                f.write(prompt)
                for w in self.last_warnings:
                    f.write(f"\nwarning: {w}")
                if (self._pipeline is not None
                        and self.last_route == "local"
                        and self.last_dtype):
                    f.write(f"\ndtype: {self.last_dtype} · "
                            f"quant: {self.last_quant or 'none'}")
            paths.append(name)
        return paths

    # -- checkpoints -------------------------------------------------
    def list_checkpoints(self) -> list[dict]:
        from .pipeline import list_native_checkpoints

        return list_native_checkpoints()

    def describe_checkpoint(self, path_or_run: str) -> dict:
        """Architecture, step, loss tail — no model load needed."""
        import torch

        path = self._resolve_run(path_or_run)
        payload = torch.load(path, map_location="cpu",
                             weights_only=True)
        if not isinstance(payload, dict) or payload.get("format") != "devon-imggen-1":
            raise ImgGenError(f"not a Devon checkpoint: {path}")
        hist = payload.get("loss_history", [])
        return {
            "path": path,
            "format": payload["format"],
            "step": payload.get("step"),
            "model_config": payload.get("model_config", {}),
            "train_config": payload.get("train_config", {}),
            "loss_tail": hist[-5:] if hist else [],
            "loss_min": min(hist) if hist else None,
        }

    def _resolve_run(self, path_or_run: str) -> str:
        from .pipeline import list_native_checkpoints

        for c in list_native_checkpoints():
            if path_or_run in (c["path"], c["run"]):
                return c["path"]
        if os.path.exists(path_or_run):
            return path_or_run
        raise ImgGenError(f"checkpoint not found: {path_or_run}")


def merge_checkpoints(base_path: str, other_path: str,
                      alpha: float = 0.5, out_path: str = "") -> str:
    """Weighted merge of two checkpoints: W = (1-a)*W_base + a*W_other.

    Same architecture required. Useful for blending a base model with
    a fine-tune, or two style adapters, without retraining.
    """
    import torch

    if not 0.0 <= alpha <= 1.0:
        raise ImgGenError("alpha must be in [0, 1]")
    if not TORCH_AVAILABLE:
        raise ImgGenError("merging needs torch")
    a = torch.load(base_path, map_location="cpu", weights_only=True)
    b = torch.load(other_path, map_location="cpu", weights_only=True)
    for name, p in (("base", a), ("other", b)):
        if not isinstance(p, dict) or p.get("format") != "devon-imggen-1":
            raise ImgGenError(f"{name} is not a Devon checkpoint")
    sa, sb = a["model_state"], b["model_state"]
    if set(sa) != set(sb):
        raise ImgGenError("checkpoints have different architectures; "
                          "cannot merge")
    merged = {k: (1 - alpha) * sa[k].float() + alpha * sb[k].float()
              for k in sa}
    out = out_path or os.path.join(
        os.path.dirname(base_path),
        f"merged_a{alpha:.2f}.pt")
    payload = dict(a)
    payload["model_state"] = merged
    payload["merged_from"] = [base_path, other_path]
    payload["merge_alpha"] = alpha
    tmp = out + ".tmp"
    torch.save(payload, tmp)
    os.replace(tmp, out)
    return out


def training_dashboard(run_name: str) -> str:
    """Render a run's loss.jsonl as a text dashboard (chat/CLI)."""
    run_dir = os.path.join(checkpoint_dir(), run_name)
    log_path = os.path.join(run_dir, "loss.jsonl")
    if not os.path.exists(log_path):
        # Maybe it's a checkpoint path.
        if os.path.isdir(run_name):
            run_dir = run_name
            log_path = os.path.join(run_dir, "loss.jsonl")
        if not os.path.exists(log_path):
            raise ImgGenError(f"no training log for run {run_name!r}")
    steps, losses = [], []
    with open(log_path) as f:
        for line in f:
            try:
                rec = json.loads(line)
                steps.append(rec["step"])
                losses.append(rec["loss"])
            except (json.JSONDecodeError, KeyError):
                continue
    if not losses:
        return f"run {run_name}: log exists but has no entries yet"
    # Sparkline of loss (downsampled to 40 points).
    blocks = "▁▂▃▄▅▆▇█"
    n = min(40, len(losses))
    idx = [round(i * (len(losses) - 1) / (n - 1)) for i in range(n)] \
        if n > 1 else [0]
    vals = [losses[i] for i in idx]
    lo, hi = min(vals), max(vals)
    span = hi - lo or 1.0
    spark = "".join(blocks[min(7, int((v - lo) / span * 7))]
                       for v in vals)
    ckpts = sorted(glob.glob(os.path.join(run_dir, "ckpt_*.pt")))
    lines = [
        f"📊 training dashboard: {run_name}",
        f"steps: {steps[-1]} · points: {len(losses)}",
        f"loss: start {losses[0]:.4f} → now {losses[-1]:.4f} "
        f"(min {min(losses):.4f})",
        f"trend: {spark}",
        f"checkpoints: {len(ckpts)}"
        + (f" (latest: {os.path.basename(ckpts[-1])})" if ckpts else ""),
    ]
    return "\n".join(lines)


def character_sheet(studio: Studio, anchor: str, poses: list[str],
                    seed: int = 42, **kwargs) -> list[str]:
    """Character consistency: one seed + prompt anchor, many poses.

    The anchor (e.g. "a yoruba warrior woman, red aso-oke, scar on
    left cheek") stays fixed; each pose appends to it. Same seed →
    same face structure across the sheet; the sheet doubles as the
    reference for future generations with the same anchor+seed.
    """
    paths: list[str] = []
    for i, pose in enumerate(poses):
        prompt = f"{anchor}, {pose}"
        paths.extend(studio.generate(
            prompt, seed=seed + i, **kwargs))
    return paths
