"""Pluggable generative (AI) image-edit backends for the studio.

Natural-language instruction → AI-modified image ("make a bird sit on the
tree", "put him in a grand room", "make it sunset"). There is no image
generation elsewhere in the repo (``nomorals/media/`` is music/playback
only), so this module is the single home for it.

Interface::

    backend = get_backend()  # auto: diffusers → hf → clear error
    out = backend.edit(image, "make it sunset", mask=None,
                       strength=0.75, seed=42)

Backends:

- ``hf`` (:class:`HFInferenceBackend`): serverless image-to-image through
  ``huggingface_hub.InferenceClient.image_to_image``. Model from
  ``MEDIA_GEN_MODEL`` (default ``black-forest-labs/FLUX.1-Kontext-dev``,
  the documented instruction-editing model), provider from
  ``MEDIA_GEN_PROVIDER``, token from ``HF_TOKEN`` env only — never chat,
  never logs.
- ``diffusers`` (:class:`DiffusersBackend`): local pipeline, active only
  when ``diffusers`` + ``torch`` import. Model from
  ``MEDIA_GEN_DIFFUSERS_MODEL`` (default ``timbrooks/instruct-pix2pix``).
- ``comfy`` (:class:`nomorals.media_edit.comfy.ComfyUIBackend`): drives a
  running ComfyUI server over HTTP (stdlib only). Host/port from
  ``COMFYUI_HOST`` / ``COMFYUI_PORT``; workflows in
  ``nomorals/media_edit/workflows/``; one GPU job at a time.
- ``leonardo`` (:class:`LeonardoBackend`), ``stability_ai``
  (:class:`StabilityAIBackend`), ``nano_banana`` (:class:`NanoBananaBackend`):
  paid API backends driving the matching connectors in
  ``nomorals/connectors/``. Explicit opt-in only (never "auto") — every
  call costs real money/credits. Keys live in the credential vault
  (``nm connectors connect --name <backend>``); the vault unlocks with
  any owner credential (seal, power key, or ``NM_VAULT_PASSPHRASE``).
- ``off`` / unconfigured: :class:`GenerativeEditError` naming the fix —
  never a fake edit.

``mask`` targets a region: a ``(l, t, r, b)`` box, a path to a mask image,
or a PIL ``L`` image. Both backends apply it as a feathered composite of
the generated result over the original (honest region targeting; HF
providers don't take masks natively).

No backend is contacted at import time, and no real model call happens
without explicit configuration.

Every backend also honors the §1.1e contract (the craft-ai provider
trait, Devon-shaped): ``models()`` / ``estimate()`` / ``submit()`` /
``poll()`` / ``cancel()`` returning comparable data — see
:class:`ModelInfo`, :class:`Estimate`, :class:`JobStatus` — and every
failure is a :class:`GenerativeEditError` carrying a machine-readable
``kind`` (see :data:`ERROR_KINDS`) separate from its human message.
"""

from __future__ import annotations

import difflib
import os
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..core.errors import NoMoralsError
from ..core.logging_setup import get_logger
from .images import MediaEditError, _require_pillow

_log = get_logger(__name__)


class GenerativeEditError(MediaEditError, NoMoralsError):
    """Generative edit unavailable or failed.

    Also a :class:`~nomorals.core.errors.NoMoralsError`, so every failure
    carries the repo's typed shape — ``code`` (stable, machine-readable),
    ``details`` and ``retryable`` — plus a contract ``kind`` (see
    :data:`ERROR_KINDS`) kept separate from the human message: callers
    branch on ``exc.kind`` / ``exc.code``, never on message text.
    """

    code = "media.generative"

    def __init__(self, message: str = "", *,
                 kind: str = "backend_error",
                 details: dict[str, Any] | None = None,
                 retryable: bool | None = None) -> None:
        super().__init__(message, details=details, retryable=retryable)
        self.kind = kind
        self.details.setdefault("kind", kind)


#: Machine-readable failure kinds for the backend contract (the Echelon
#: rule: kinds are data, messages are prose). ``contract_error_kind()``
#: maps any exception a backend raises onto one of these.
ERROR_KINDS = (
    "backend_error",       # unclassified backend failure
    "invalid_request",     # caller error: bad op name, bad parameters
    "unsupported_op",      # the backend does not implement this op
    "unavailable",         # backend cannot run here: dep/server/key absent
    "missing_credential",  # a credential is not configured at all
    "provider_error",      # the upstream provider ran and failed
    "busy",                # a bounded resource (GPU lock) is held
    "timeout",             # the job exceeded its time budget
    "cancelled",           # the job was cancelled
    "unknown_job",         # poll/cancel named a job this backend never saw
)


def contract_error_kind(exc: BaseException) -> str:
    """The contract kind for any exception escaping a backend verb.

    ``GenerativeEditError`` carries its kind; the repo's typed errors map
    by class/code (a missing credential stays distinguishable from a
    rejected one); anything else is an unclassified backend error.
    """
    kind = getattr(exc, "kind", None)
    if isinstance(kind, str) and kind:
        return kind
    from ..core.errors import MissingCredentialError
    if isinstance(exc, MissingCredentialError):
        return "missing_credential"
    if isinstance(exc, NoMoralsError):
        return exc.code
    return "backend_error"


DEFAULT_HF_MODEL = "black-forest-labs/FLUX.1-Kontext-dev"
DEFAULT_DIFFUSERS_MODEL = "timbrooks/instruct-pix2pix"


# ---------------------------------------------------------------------------
# style / aspect / quality presets
# ---------------------------------------------------------------------------

STYLES: dict[str, str] = {
    "photorealistic": ("ultra photorealistic, professional photography, "
                       "sharp focus, natural lighting"),
    "cinematic": ("cinematic film still, dramatic lighting, shallow depth "
                  "of field, 35mm film look"),
    "anime": "anime style, cel shaded, vibrant colors, detailed background",
    "digital-art": "digital art, highly detailed, dramatic composition",
    "oil-painting": "classical oil painting, visible brushstrokes, canvas texture",
    "watercolor": "watercolor painting, soft washes, paper texture",
    "cyberpunk": "cyberpunk aesthetic, neon lights, futuristic, moody atmosphere",
    "3d-render": "3d render, soft studio lighting, high detail, octane render",
    "pixel-art": "pixel art, 16-bit retro game style, crisp pixels",
    "sketch": "pencil sketch, detailed linework, cross-hatching",
    "portrait": "professional portrait photography, 85mm lens, bokeh background",
    "product": "commercial product photography, studio lighting, clean background",
    # --- sweep additions: mined creator looks --------------------------------
    "noir-film": "film noir still, hard shadows, venetian blind lighting, "
                 "high contrast black and white, 1940s cinema",
    "ghibli": "studio ghibli style animation cel, lush painterly background, "
              "soft warm light, whimsical detail",
    "ukiyo-e": "ukiyo-e japanese woodblock print, flat colors, bold outlines, "
               "wave and cloud motifs",
    "double-exposure": "double exposure photography, silhouette filled with "
                       "landscape, dreamy blend, fine art",
    "isometric": "isometric 3d illustration, tiny diorama world, soft "
                 "pastel palette, clean geometry",
    "vaporwave": "vaporwave aesthetic, retro 80s sunset grid, chrome and "
                 "neon, nostalgic surrealism",
    "storybook": "children's storybook illustration, warm watercolor and ink, "
                 "gentle whimsical characters, cozy lighting",
    "blueprint": "architectural blueprint drawing, white linework on deep "
                 "blue, technical schematic style",
}


def list_styles() -> list[str]:
    """All available txt2img/img2img style preset names."""
    return sorted(STYLES)


#: Opt-in prompt polish (``enhance=True``): appended quality tags.
QUALITY_TAGS = "highly detailed, sharp focus, professional composition"
#: Opt-in negative prompt used when the caller passes none.
DEFAULT_NEGATIVE = ("blurry, low quality, watermark, signature, text, "
                    "deformed, disfigured, oversaturated")


def enhance_prompt(prompt: str, *, quality_tags: bool = True) -> str:
    """Polish a raw prompt: strip junk whitespace, append quality tags.

    Pure string work — no model call. Idempotent (won't double-append).
    """
    p = " ".join(str(prompt or "").split())
    if quality_tags and QUALITY_TAGS not in p:
        p = f"{p}, {QUALITY_TAGS}" if p else QUALITY_TAGS
    return p

def _resolve_image_style(style: str) -> str:
    """Resolve an image style name with fuzzy matching. Never hard-fails
    on close matches — returns the canonical style key."""
    key = (style or "").strip().lower()
    if key in STYLES:
        return key
    matches = difflib.get_close_matches(key, list(STYLES.keys()), n=1, cutoff=0.6)
    if matches:
        return matches[0]
    raise GenerativeEditError(
        f"unknown style {style!r}; use: {sorted(STYLES)}")


ASPECT_RATIOS: dict[str, tuple[int, int]] = {
    "1:1": (1024, 1024),
    "16:9": (1344, 768),
    "9:16": (768, 1344),
    "4:3": (1152, 864),
    "3:2": (1216, 832),
    "21:9": (1536, 640),
}

QUALITY: dict[str, dict[str, int]] = {
    "draft": {"steps": 15},
    "standard": {"steps": 30},
    "ultra": {"steps": 50},
}


def _resolve_gen_params(prompt: str,
                        style: str | None = None,
                        aspect: str | None = None,
                        quality: str | None = None,
                        width: int | None = None,
                        height: int | None = None,
                        steps: int | None = None,
                        enhance: bool = False,
                        ) -> tuple[str, int | None, int | None, int | None]:
    """Apply style/aspect/quality presets → (prompt, width, height, steps).

    Explicit width/height/steps always win over presets. Unknown preset
    names fail fast. ``enhance=True`` polishes the prompt with quality
    tags (opt-in — default behavior is unchanged).
    """
    if enhance:
        prompt = enhance_prompt(prompt)
    if style is not None:
        style = _resolve_image_style(style)
        prompt = f"{prompt}, {STYLES[style]}"
    if aspect is not None:
        if aspect not in ASPECT_RATIOS:
            raise GenerativeEditError(
                f"unknown aspect {aspect!r}; use: {sorted(ASPECT_RATIOS)}")
        aw, ah = ASPECT_RATIOS[aspect]
        width = aw if width is None else width
        height = ah if height is None else height
    if quality is not None:
        if quality not in QUALITY:
            raise GenerativeEditError(
                f"unknown quality {quality!r}; use: {sorted(QUALITY)}")
        if steps is None:
            steps = QUALITY[quality]["steps"]
    return prompt, width, height, steps


# ---------------------------------------------------------------------------
# backend contract (INTEGRATION_PLAN §1.1e — the craft-ai provider trait,
# Devon-shaped: models / estimate / submit / poll / cancel)
# ---------------------------------------------------------------------------

#: The ops every backend contract speaks about. A backend declares the
#: subset it truly implements in ``supported_ops``; the rest fail typed.
CONTRACT_OPS = ("edit", "generate", "img2img", "inpaint")

#: Job states a ``poll()`` can report (craft-ai's JobState, Devon words).
JOB_STATES = ("queued", "running", "succeeded", "failed",
              "cancelled", "unknown")

#: States after which a job never changes again.
_TERMINAL_STATES = ("succeeded", "failed", "cancelled")


@dataclass(frozen=True)
class ModelInfo:
    """One model a backend can serve — comparable data, not prose."""

    id: str
    #: subset of CONTRACT_OPS this model serves on this backend
    ops: tuple[str, ...] = ()
    #: "local" (this machine), "server" (a host we run), "remote" (API)
    locality: str = ""
    #: True when each call costs real money/credits
    paid: bool = False
    notes: str = ""


@dataclass(frozen=True)
class Estimate:
    """What one call will cost — honestly.

    Every field is either a real number with its source named in
    ``basis`` or ``None`` with its name and reason in ``unknowns``.
    A fabricated number is a contract violation: when a backend cannot
    know, it says so here instead of guessing.
    """

    money: float | None = None    # USD per call
    credits: float | None = None  # provider credits per call
    seconds: float | None = None  # expected wall-clock per call
    basis: str = ""               # where every non-None number came from
    unknowns: tuple[str, ...] = ()

    @classmethod
    def unknown(cls, *reasons: str) -> "Estimate":
        """An estimate that knows nothing — every field a named unknown."""
        return cls(unknowns=(
            "money: " + (reasons[0] if reasons else "no price data"),
            "credits: " + (reasons[1] if len(reasons) > 1
                           else "no price data"),
            "seconds: " + (reasons[2] if len(reasons) > 2
                           else "no timing data"),
        ))


@dataclass(frozen=True)
class JobRef:
    """Handle for one submitted job. ``job_id`` is the backend's own id
    (for comfy it is the server's prompt id, so refs survive instances)."""

    backend: str
    job_id: str
    op: str


@dataclass
class JobStatus:
    """The comparable truth about one job (craft-ai's JobState + result).

    ``state`` is one of :data:`JOB_STATES`; ``progress`` is 0..1 or
    ``None`` when the backend cannot know; on failure ``error_kind`` is
    a machine-readable :data:`ERROR_KINDS` value and ``error`` the human
    text — the two never swap roles.
    """

    state: str
    progress: float | None = None
    result: Any = None
    error_kind: str | None = None
    error: str | None = None
    detail: str = ""


@dataclass
class _JobRecord:
    """One job in a synchronous backend's in-memory table."""

    ref: JobRef
    state: str = "running"
    result: Any = None
    exc: BaseException | None = None
    detail: str = ""


# ---------------------------------------------------------------------------
# backend interface
# ---------------------------------------------------------------------------

class GenerativeBackend:
    """edit(image, instruction, ...) -> new PIL image.
    generate(prompt, ...) -> new PIL image (text-to-image).

    Plus the §1.1e contract every backend honors —
    ``models() / estimate() / submit() / poll() / cancel()`` — so status
    and planning read comparable data instead of per-backend prose. The
    synchronous ops above stay the execution path; the contract verbs
    are introspection and job handles over them.
    """

    name = "base"

    #: Ops (subset of CONTRACT_OPS) this backend truly implements.
    supported_ops: tuple[str, ...] = CONTRACT_OPS
    #: True only when cancel() can really stop a running job (comfy).
    #: Everyone else reports the inability through cancel()'s status.
    cancellable: bool = False
    #: Named contract gaps that remain after this port — declared here,
    #: in code, never discovered by callers the hard way.
    contract_gaps: tuple[str, ...] = ()

    # -- synchronous ops (the original interface) ------------------------

    def _unsupported(self, op: str) -> GenerativeEditError:
        return GenerativeEditError(
            f"generative backend '{self.name}' does not support {op}",
            kind="unsupported_op")

    def edit(self, image: Any, instruction: str, *,
             mask: Any | None = None,
             strength: float = 0.75,
             seed: int | None = None,
             negative_prompt: str | None = None,
             steps: int | None = None,
             guidance_scale: float | None = None,
             width: int | None = None,
             height: int | None = None) -> Any:
        raise self._unsupported("edit")

    def generate(self, prompt: str, *,
                 seed: int | None = None,
                 negative_prompt: str | None = None,
                 steps: int | None = None,
                 guidance_scale: float | None = None,
                 width: int | None = None,
                 height: int | None = None,
                 n: int = 1) -> list[Any]:
        """Text-to-image. Returns a list of PIL images (length n)."""
        raise self._unsupported("generate")

    def img2img(self, image: Any, prompt: str, *,
                strength: float = 0.6,
                seed: int | None = None,
                negative_prompt: str | None = None,
                steps: int | None = None,
                guidance_scale: float | None = None) -> Any:
        """Image-to-image: regenerate ``image`` guided by ``prompt``.

        strength 0 = near-copy, 1 = near-total regeneration. Used for
        style transfer and variations.
        """
        raise self._unsupported("img2img")

    def inpaint(self, image: Any, mask: Any, prompt: str, *,
                seed: int | None = None,
                negative_prompt: str | None = None,
                steps: int | None = None,
                guidance_scale: float | None = None) -> Any:
        """Regenerate the masked region of ``image`` per ``prompt``.

        ``mask``: (l,t,r,b) box, mask image path, or PIL L image
        (white = regenerate). The unmasked region is preserved.
        """
        raise self._unsupported("inpaint")

    def describe(self) -> str:
        return f"generative backend '{self.name}'"

    # -- contract verbs (§1.1e) ------------------------------------------

    def _contract_model_id(self) -> str | None:
        """The configured model id, when the backend has exactly one.

        Backends with a real catalogue (native's registry, comfy's
        server) override :meth:`models` instead.
        """
        return None

    def models(self) -> list[ModelInfo]:
        """Models this backend can serve right now, as data.

        Default: the single configured model (or an empty list when the
        backend declares none — an honest empty, never an invented id).
        """
        mid = self._contract_model_id()
        if not mid:
            return []
        return [ModelInfo(id=mid, ops=tuple(self.supported_ops))]

    def estimate(self, op: str = "generate", **params: Any) -> Estimate:
        """Cost/time for one ``op`` call — real numbers or named unknowns.

        Default: the backend publishes no price/timing data, so every
        field is a named unknown. Backends override with what they can
        actually know (local backends know the call is free; nobody
        here invents a duration).
        """
        if op not in CONTRACT_OPS:
            raise GenerativeEditError(
                f"unknown generative op {op!r}; use {CONTRACT_OPS}",
                kind="invalid_request")
        return Estimate.unknown(
            f"backend '{self.name}' publishes no price data",
            f"backend '{self.name}' publishes no price data",
            f"backend '{self.name}' publishes no timing data")

    # -- synchronous job machinery (submit/poll/cancel over the ops) -----

    @property
    def _job_table(self) -> dict[str, _JobRecord]:
        table = self.__dict__.get("_contract_job_table")
        if table is None:
            table = self.__dict__["_contract_job_table"] = {}
        return table

    @property
    def _job_lock(self) -> threading.Lock:
        lock = self.__dict__.get("_contract_job_lock")
        if lock is None:
            lock = self.__dict__["_contract_job_lock"] = threading.Lock()
        return lock

    def _new_job_ref(self, op: str) -> JobRef:
        return JobRef(backend=self.name,
                      job_id=f"{self.name}-{uuid.uuid4().hex[:16]}",
                      op=op)

    def _record_job(self, record: _JobRecord) -> JobRef:
        with self._job_lock:
            self._job_table[record.ref.job_id] = record
        return record.ref

    def _lookup_job(self, job: JobRef | str) -> _JobRecord:
        job_id = job.job_id if isinstance(job, JobRef) else str(job)
        record = self._job_table.get(job_id)
        if record is None:
            raise GenerativeEditError(
                f"backend '{self.name}' has no job {job_id!r} — jobs are "
                "known to the instance that submitted them",
                kind="unknown_job")
        return record

    @staticmethod
    def _status_of(record: _JobRecord) -> JobStatus:
        if record.state == "succeeded":
            return JobStatus(state="succeeded", progress=1.0,
                             result=record.result, detail=record.detail)
        if record.state == "failed":
            exc = record.exc
            return JobStatus(
                state="failed", progress=1.0,
                error_kind=contract_error_kind(exc) if exc else "backend_error",
                error=str(exc) if exc else None,
                detail=record.detail)
        return JobStatus(state=record.state, detail=record.detail)

    def submit(self, op: str, **params: Any) -> JobRef:
        """Start one ``op`` job and return its ref.

        Synchronous backends execute inline (craft-ai's trait is
        synchronous by design): the job is already terminal when this
        returns, and :meth:`poll` reports the outcome — a failed op is
        a failed *job* (``error_kind`` + message via poll), never a
        hidden exception. Only a malformed request raises: an op name
        outside :data:`CONTRACT_OPS`. A known op this backend does not
        implement becomes a failed job with kind ``unsupported_op``.
        """
        if op not in CONTRACT_OPS:
            raise GenerativeEditError(
                f"unknown generative op {op!r}; use {CONTRACT_OPS}",
                kind="invalid_request")
        ref = self._new_job_ref(op)
        record = _JobRecord(ref=ref)
        if op not in self.supported_ops:
            record.state = "failed"
            record.exc = self._unsupported(op)
            return self._record_job(record)
        try:
            record.result = getattr(self, op)(**params)
            record.state = "succeeded"
        except Exception as exc:  # noqa: BLE001 - the job records it
            record.state = "failed"
            record.exc = exc
        return self._record_job(record)

    def poll(self, job: JobRef | str) -> JobStatus:
        """Current status of a job submitted through this instance."""
        return self._status_of(self._lookup_job(job))

    def cancel(self, job: JobRef | str) -> JobStatus:
        """Cancel a job — actually, or with the inability stated.

        Synchronous backends run each job to completion inside
        :meth:`submit`, so there is never a running job to stop: the
        returned status keeps the job's real (terminal) state and its
        ``detail`` says plainly that a running call cannot be
        interrupted on this backend. Backends with a real job queue
        (comfy) override this and cancel for real.
        """
        record = self._lookup_job(job)
        status = self._status_of(record)
        if status.state in _TERMINAL_STATES:
            status.detail = (
                f"job already {status.state}; backend '{self.name}' "
                "executes synchronously, so a running call cannot be "
                "interrupted")
        return status


def _as_mask(image_size: tuple[int, int], mask: Any) -> Any:
    """Normalize mask → L-mode PIL image (white = regenerate)."""
    Image = _require_pillow()
    from PIL import ImageFilter
    w, h = image_size
    if isinstance(mask, (list, tuple)):
        m = Image.new("L", (w, h), 0)
        from PIL import ImageDraw
        d = ImageDraw.Draw(m)
        d.rectangle([int(v) for v in mask], fill=255)
    elif isinstance(mask, (str, Path)):
        m = Image.open(mask).convert("L").resize((w, h), Image.BILINEAR)
    else:  # assume PIL image
        m = mask.convert("L").resize((w, h), Image.BILINEAR)
    # feather the edge so the composite doesn't show a hard seam
    return m.filter(ImageFilter.GaussianBlur(6))


def _apply_mask(original: Any, generated: Any, mask: Any | None) -> Any:
    """Composite ``generated`` over ``original`` through ``mask``."""
    Image = _require_pillow()
    gen = generated.convert("RGB").resize(original.size, Image.LANCZOS)
    if mask is None:
        return gen
    m = _as_mask(original.size, mask)
    return Image.composite(gen, original.convert("RGB"), m)


# ---------------------------------------------------------------------------
# Hugging Face inference backend
# ---------------------------------------------------------------------------

class HFInferenceBackend(GenerativeBackend):
    """Serverless img2img via huggingface_hub.InferenceClient.image_to_image."""

    name = "hf"

    def __init__(self, model: str | None = None,
                 provider: str | None = None,
                 token: str | None = None,
                 installer: Any = None) -> None:
        self.model = model or os.environ.get("MEDIA_GEN_MODEL",
                                             DEFAULT_HF_MODEL)
        self.provider = provider or os.environ.get("MEDIA_GEN_PROVIDER")
        # env only — never accept a token from chat/logs
        self.token = token or os.environ.get("HF_TOKEN", "") or None
        #: pip runner for the self-install of huggingface_hub
        #: (tests inject a fake); None means the real pip run.
        self._installer = installer

    def _client(self) -> Any:
        try:
            from huggingface_hub import InferenceClient
        except ImportError as exc:
            # The rung provisions its own library (small,
            # pure-python) instead of dead-ending on the import —
            # the shared seam (core/provision), same shape as the
            # mask organ's pip-install step.
            from ..core.provision import ProvisionError, ensure_package

            try:
                ensure_package("huggingface_hub",
                               runner=self._installer)
            except ProvisionError as pexc:
                raise GenerativeEditError(
                    "generative edit needs huggingface_hub: "
                    "pip install huggingface_hub (or set "
                    "MEDIA_GEN_BACKEND=diffusers with diffusers+torch "
                    f"installed); self-install failed: {pexc}",
                    kind="unavailable") from exc
            try:
                from huggingface_hub import InferenceClient
            except ImportError as exc2:
                raise GenerativeEditError(
                    "generative edit needs huggingface_hub: "
                    "pip install huggingface_hub (or set "
                    "MEDIA_GEN_BACKEND=diffusers with diffusers+torch "
                    "installed)",
                    kind="unavailable") from exc2
        kwargs: dict[str, Any] = {}
        if self.provider:
            kwargs["provider"] = self.provider
        if self.token:
            kwargs["api_key"] = self.token
        return InferenceClient(**kwargs)

    def _raise_translated(self, exc: Exception, action: str) -> None:
        """Re-raise a provider failure, typed when it is a missing key.

        When no token is configured and the provider refused the call
        on auth grounds (an HTTP 401/403 via ``is_auth_error``, or the
        provider's own no-api-key complaint — the fal-ai route answers
        "You must provide an api_key ..." with no typed signal at all),
        the actionable fact is "no credential configured": raise
        :class:`MissingCredentialError` so the caller can offer to
        provision one (``nomorals.accounts.provisioning``) instead of
        dead-ending. Token-less calls that SUCCEED (anonymous routes)
        never reach here. With a token present, the failure is the
        provider's and stays a plain GenerativeEditError.
        """
        from ..core.errors import MissingCredentialError, is_auth_error

        if self.token is None:
            text = str(exc).lower()
            if is_auth_error(exc) or "api_key" in text or "api key" in text \
                    or "hf auth login" in text or "unauthorized" in text \
                    or "authentication" in text:
                raise MissingCredentialError(
                    f"HF {action} needs a Hugging Face token — none is "
                    f"configured (set HF_TOKEN; model {self.model!r}). "
                    f"Provider said: {exc}",
                    service="huggingface", env_key="HF_TOKEN",
                    feature="media_edit.hf") from exc
        raise GenerativeEditError(
            f"HF {action} failed for model {self.model!r}: {exc}",
            kind="provider_error") from exc

    def edit(self, image: Any, instruction: str, *,
             mask: Any | None = None,
             strength: float = 0.75,
             seed: int | None = None,
             negative_prompt: str | None = None,
             steps: int | None = None,
             guidance_scale: float | None = None,
             width: int | None = None,
             height: int | None = None) -> Any:
        if not instruction or not instruction.strip():
            raise GenerativeEditError("generative edit needs an instruction", kind="invalid_request")
        client = self._client()
        params: dict[str, Any] = {"strength": float(strength)}
        if seed is not None:
            params["seed"] = int(seed)
        if negative_prompt:
            params["negative_prompt"] = negative_prompt
        if steps:
            params["num_inference_steps"] = int(steps)
        if guidance_scale:
            params["guidance_scale"] = float(guidance_scale)
        if width:
            params["width"] = int(width)
        if height:
            params["height"] = int(height)
        _log.info("generative edit via hf model=%s instruction=%.60r",
                  self.model, instruction)
        try:
            # Documented API: image_to_image(image, prompt, model=..., **kwargs)
            # → PIL.Image. Extra params (strength/seed) pass through **kwargs.
            result = client.image_to_image(
                image, prompt=instruction, model=self.model, **params)
        except Exception as exc:
            self._raise_translated(exc, "inference")
        return _apply_mask(image, result, mask)

    def generate(self, prompt: str, *,
                 seed: int | None = None,
                 negative_prompt: str | None = None,
                 steps: int | None = None,
                 guidance_scale: float | None = None,
                 width: int | None = None,
                 height: int | None = None,
                 n: int = 1) -> list[Any]:
        """Text-to-image via huggingface_hub.InferenceClient.text_to_image."""
        if not prompt or not prompt.strip():
            raise GenerativeEditError("text-to-image needs a prompt", kind="invalid_request")
        if n < 1:
            raise GenerativeEditError("n must be >= 1", kind="invalid_request")
        client = self._client()
        params: dict[str, Any] = {}
        if seed is not None:
            params["seed"] = int(seed)
        if negative_prompt:
            params["negative_prompt"] = negative_prompt
        if steps:
            params["num_inference_steps"] = int(steps)
        if guidance_scale:
            params["guidance_scale"] = float(guidance_scale)
        if width:
            params["width"] = int(width)
        if height:
            params["height"] = int(height)
        _log.info("text-to-image via hf model=%s n=%d prompt=%.60r",
                  self.model, n, prompt)
        out: list[Any] = []
        try:
            for i in range(n):
                # Vary seed per image in batch when a seed is given.
                p = dict(params)
                if seed is not None and n > 1:
                    p["seed"] = int(seed) + i
                result = client.text_to_image(
                    prompt, model=self.model, **p)
                out.append(result)
        except Exception as exc:
            self._raise_translated(exc, "text-to-image")
        return out

    def img2img(self, image: Any, prompt: str, *,
                strength: float = 0.6,
                seed: int | None = None,
                negative_prompt: str | None = None,
                steps: int | None = None,
                guidance_scale: float | None = None) -> Any:
        """Image-to-image / style transfer via image_to_image."""
        if not prompt or not prompt.strip():
            raise GenerativeEditError("img2img needs a prompt", kind="invalid_request")
        if not 0 < strength <= 1:
            raise GenerativeEditError(
                f"img2img strength must be in (0, 1], got {strength}", kind="invalid_request")
        client = self._client()
        params: dict[str, Any] = {"strength": float(strength)}
        if seed is not None:
            params["seed"] = int(seed)
        if negative_prompt:
            params["negative_prompt"] = negative_prompt
        if steps:
            params["num_inference_steps"] = int(steps)
        if guidance_scale:
            params["guidance_scale"] = float(guidance_scale)
        _log.info("img2img via hf model=%s strength=%.2f prompt=%.60r",
                  self.model, strength, prompt)
        try:
            result = client.image_to_image(
                image, prompt=prompt, model=self.model, **params)
        except Exception as exc:
            raise GenerativeEditError(
                f"HF img2img failed for model {self.model!r}: {exc}",
                kind="provider_error") from exc
        return result.convert("RGB")

    def inpaint(self, image: Any, mask: Any, prompt: str, *,
                seed: int | None = None,
                negative_prompt: str | None = None,
                steps: int | None = None,
                guidance_scale: float | None = None) -> Any:
        """Region-targeted regeneration.

        HF serverless exposes no native inpainting endpoint, so this
        regenerates the whole image at high strength guided by ``prompt``
        and composites the result through the feathered mask — the
        unmasked region is pixel-identical to the original.
        """
        if not prompt or not prompt.strip():
            raise GenerativeEditError("inpaint needs a prompt", kind="invalid_request")
        regenerated = self.img2img(
            image, prompt, strength=0.85, seed=seed,
            negative_prompt=negative_prompt, steps=steps,
            guidance_scale=guidance_scale)
        return _apply_mask(image, regenerated, mask)

    def describe(self) -> str:
        return (f"generative backend 'hf' (model={self.model}, "
                f"provider={self.provider or 'default'})")

    # -- contract (§1.1e) --------------------------------------------------

    def _contract_model_id(self) -> str | None:
        return self.model

    def models(self) -> list[ModelInfo]:
        return [ModelInfo(
            id=self.model, ops=tuple(self.supported_ops), locality="remote",
            notes=("serverless; billing depends on the configured "
                   "provider and the account's HF plan"))]

    def estimate(self, op: str = "generate", **params: Any) -> Estimate:
        if op not in CONTRACT_OPS:
            raise GenerativeEditError(
                f"unknown generative op {op!r}; use {CONTRACT_OPS}",
                kind="invalid_request")
        return Estimate.unknown(
            "HF Inference pricing depends on the provider and plan; "
            "no price table is published in-repo",
            "HF Inference pricing depends on the provider and plan; "
            "no price table is published in-repo",
            "serverless latency varies with provider load and cold starts")


# ---------------------------------------------------------------------------
# local diffusers backend (optional)
# ---------------------------------------------------------------------------

class DiffusersBackend(GenerativeBackend):
    """Local img2img via diffusers. Activates only if diffusers+torch import."""

    name = "diffusers"

    def __init__(self, model: str | None = None,
                 device: str | None = None) -> None:
        self.model = model or os.environ.get("MEDIA_GEN_DIFFUSERS_MODEL",
                                             DEFAULT_DIFFUSERS_MODEL)
        self.device = device  # resolved lazily
        self._pipe: Any = None

    @staticmethod
    def available() -> bool:
        try:
            import diffusers  # noqa: F401
            import torch  # noqa: F401
            return True
        except ImportError:
            return False

    def _load_pipe(self, pipeline_cls: Any, cache_attr: str) -> Any:
        """Load (and cache) a diffusers pipeline of the given class."""
        cached = getattr(self, cache_attr, None)
        if cached is not None:
            return cached
        import torch
        device = self.device or ("cuda" if torch.cuda.is_available()
                                 else "cpu")
        dtype = torch.float16 if device == "cuda" else torch.float32
        _log.info("loading diffusers model %s (%s) on %s", self.model,
                  pipeline_cls.__name__, device)
        pipe = pipeline_cls.from_pretrained(
            self.model, torch_dtype=dtype, use_safetensors=True)
        pipe = pipe.to(device)
        setattr(self, cache_attr, pipe)
        return pipe

    def _pipe_for(self, image: Any) -> Any:
        if self._pipe is not None:
            return self._pipe
        try:
            import torch  # noqa: F401
            from diffusers import AutoPipelineForImage2Image
        except ImportError as exc:
            raise GenerativeEditError(
                "generative edit needs diffusers+torch: "
                "pip install diffusers torch (or set MEDIA_GEN_BACKEND=hf "
                "with HF_TOKEN in the environment)",
                kind="unavailable") from exc
        self._pipe = self._load_pipe(AutoPipelineForImage2Image, "_i2i_pipe")
        return self._pipe

    def edit(self, image: Any, instruction: str, *,
             mask: Any | None = None,
             strength: float = 0.75,
             seed: int | None = None,
             negative_prompt: str | None = None,
             steps: int | None = None,
             guidance_scale: float | None = None,
             width: int | None = None,
             height: int | None = None) -> Any:
        if not instruction or not instruction.strip():
            raise GenerativeEditError("generative edit needs an instruction", kind="invalid_request")
        import torch
        pipe = self._pipe_for(image)
        rgb = image.convert("RGB")
        kwargs: dict[str, Any] = {"strength": float(strength)}
        if negative_prompt:
            kwargs["negative_prompt"] = negative_prompt
        if steps:
            kwargs["num_inference_steps"] = int(steps)
        if guidance_scale:
            kwargs["guidance_scale"] = float(guidance_scale)
        if width:
            kwargs["width"] = int(width)
        if height:
            kwargs["height"] = int(height)
        generator = torch.Generator().manual_seed(int(seed)) \
            if seed is not None else None
        try:
            result = pipe(instruction, image=rgb,
                          generator=generator, **kwargs).images[0]
        except Exception as exc:
            raise GenerativeEditError(
                f"diffusers edit failed for model {self.model!r}: {exc}",
                kind="provider_error") from exc
        return _apply_mask(image, result, mask)

    def generate(self, prompt: str, *,
                 seed: int | None = None,
                 negative_prompt: str | None = None,
                 steps: int | None = None,
                 guidance_scale: float | None = None,
                 width: int | None = None,
                 height: int | None = None,
                 n: int = 1) -> list[Any]:
        """Text-to-image via diffusers AutoPipelineForText2Image."""
        if not prompt or not prompt.strip():
            raise GenerativeEditError("text-to-image needs a prompt", kind="invalid_request")
        if n < 1:
            raise GenerativeEditError("n must be >= 1", kind="invalid_request")
        import torch
        try:
            from diffusers import AutoPipelineForText2Image
        except ImportError as exc:
            raise GenerativeEditError(
                "text-to-image needs diffusers: pip install diffusers torch",
                kind="unavailable") from exc
        device = self.device or ("cuda" if torch.cuda.is_available()
                                 else "cpu")
        dtype = torch.float16 if device == "cuda" else torch.float32
        _log.info("loading diffusers txt2img model %s on %s", self.model,
                  device)
        pipe = AutoPipelineForText2Image.from_pretrained(
            self.model, torch_dtype=dtype, use_safetensors=True)
        pipe = pipe.to(device)
        kwargs: dict[str, Any] = {}
        if negative_prompt:
            kwargs["negative_prompt"] = negative_prompt
        if steps:
            kwargs["num_inference_steps"] = int(steps)
        if guidance_scale:
            kwargs["guidance_scale"] = float(guidance_scale)
        if width:
            kwargs["width"] = int(width)
        if height:
            kwargs["height"] = int(height)
        if n > 1:
            kwargs["num_images_per_prompt"] = n
        generators = [torch.Generator().manual_seed(int(seed) + i)
                      for i in range(n)] if seed is not None else None
        try:
            result = pipe(prompt, generator=generators, **kwargs).images
        except Exception as exc:
            raise GenerativeEditError(
                f"diffusers txt2img failed for model {self.model!r}: {exc}",
                kind="provider_error") from exc
        return list(result)

    def img2img(self, image: Any, prompt: str, *,
                strength: float = 0.6,
                seed: int | None = None,
                negative_prompt: str | None = None,
                steps: int | None = None,
                guidance_scale: float | None = None) -> Any:
        """Image-to-image / style transfer via AutoPipelineForImage2Image."""
        if not prompt or not prompt.strip():
            raise GenerativeEditError("img2img needs a prompt", kind="invalid_request")
        if not 0 < strength <= 1:
            raise GenerativeEditError(
                f"img2img strength must be in (0, 1], got {strength}", kind="invalid_request")
        import torch
        pipe = self._pipe_for(image)
        kwargs: dict[str, Any] = {"strength": float(strength)}
        if negative_prompt:
            kwargs["negative_prompt"] = negative_prompt
        if steps:
            kwargs["num_inference_steps"] = int(steps)
        if guidance_scale:
            kwargs["guidance_scale"] = float(guidance_scale)
        generator = torch.Generator().manual_seed(int(seed)) \
            if seed is not None else None
        try:
            result = pipe(prompt, image=image.convert("RGB"),
                          generator=generator, **kwargs).images[0]
        except Exception as exc:
            raise GenerativeEditError(
                f"diffusers img2img failed for model {self.model!r}: {exc}",
                kind="provider_error") from exc
        return result.convert("RGB")

    def inpaint(self, image: Any, mask: Any, prompt: str, *,
                seed: int | None = None,
                negative_prompt: str | None = None,
                steps: int | None = None,
                guidance_scale: float | None = None) -> Any:
        """Native inpainting via AutoPipelineForInpainting.

        Falls back to masked img2img composite when the configured model
        is not an inpainting model.
        """
        if not prompt or not prompt.strip():
            raise GenerativeEditError("inpaint needs a prompt", kind="invalid_request")
        import torch
        try:
            from diffusers import AutoPipelineForInpainting
        except ImportError as exc:
            raise GenerativeEditError(
                "inpainting needs diffusers: pip install diffusers torch",
                kind="unavailable") from exc
        m = _as_mask(image.size, mask)
        kwargs: dict[str, Any] = {}
        if negative_prompt:
            kwargs["negative_prompt"] = negative_prompt
        if steps:
            kwargs["num_inference_steps"] = int(steps)
        if guidance_scale:
            kwargs["guidance_scale"] = float(guidance_scale)
        generator = torch.Generator().manual_seed(int(seed)) \
            if seed is not None else None
        try:
            pipe = self._load_pipe(AutoPipelineForInpainting, "_inpaint_pipe")
            result = pipe(prompt, image=image.convert("RGB"), mask_image=m,
                          generator=generator, **kwargs).images[0]
        except Exception as exc:
            # Not an inpainting-capable model — degrade honestly to
            # masked img2img instead of failing the whole op.
            _log.warning("diffusers inpainting pipeline failed (%s); "
                         "falling back to masked img2img", exc)
            regenerated = self.img2img(
                image, prompt, strength=0.85, seed=seed,
                negative_prompt=negative_prompt, steps=steps,
                guidance_scale=guidance_scale)
            return _apply_mask(image, regenerated, m)
        return _apply_mask(image, result, m)

    def describe(self) -> str:
        return f"generative backend 'diffusers' (model={self.model})"

    # -- contract (§1.1e) --------------------------------------------------

    def _contract_model_id(self) -> str | None:
        return self.model

    def models(self) -> list[ModelInfo]:
        return [ModelInfo(id=self.model, ops=tuple(self.supported_ops),
                          locality="local")]

    def estimate(self, op: str = "generate", **params: Any) -> Estimate:
        if op not in CONTRACT_OPS:
            raise GenerativeEditError(
                f"unknown generative op {op!r}; use {CONTRACT_OPS}",
                kind="invalid_request")
        return Estimate(
            money=0.0, credits=0.0,
            basis="local diffusers inference on this machine; "
                  "no per-call charge",
            unknowns=("seconds: depends on the host GPU/CPU, the model "
                      "and the step count — not measurable in advance",))


# ---------------------------------------------------------------------------
# Devon native backend — our own diffusion code (nomorals.media.imggen)
# ---------------------------------------------------------------------------

class NativeBackend(GenerativeBackend):
    """Devon's own image generation: hand-built diffusion, local weights.

    Preferred automatically when a native checkpoint exists. Needs
    torch; without it (or without a checkpoint) it raises a clear
    GenerativeEditError telling the user exactly what to do — never
    a fake image, never a traceback.
    """

    name = "native"

    #: The native pipeline generates; it has no edit/img2img/inpaint
    #: path, so the contract declares generate only — the other ops
    #: fail typed (unsupported_op) instead of leaking NotImplementedError.
    supported_ops = ("generate",)

    @staticmethod
    def available() -> bool:
        try:
            from ..media.imggen import TORCH_AVAILABLE
            from ..media.imggen.registry import list_models
        except Exception as exc:
            _log.debug("generate.available#2 failed", exc_info=True)
            return False
        if not TORCH_AVAILABLE:
            return False
        try:
            return any(e["loadable"] for e in list_models())
        except Exception as exc:
            _log.debug("generate.available failed", exc_info=True)
            return False

    @staticmethod
    def readiness() -> tuple[bool, str]:
        """(ready, reason) — for honest chat messages."""
        try:
            from ..media.imggen import TORCH_AVAILABLE
        except Exception as exc:
            return False, f"imggen organ not importable: {exc}"
        if not TORCH_AVAILABLE:
            return False, ("torch not installed — native image "
                           "generation needs it: pip install torch")
        try:
            from ..media.imggen.registry import list_models
        except Exception as exc:
            return False, f"native pipeline broken: {exc}"
        entries = list_models()
        loadable = [e for e in entries if e["loadable"]]
        if loadable:
            first = loadable[0]
            msg = (f"{len(loadable)} loadable image model(s) in "
                   f"Devon's registry; default: {first['name']} "
                   f"({first['model_class']})")
            if first["model_class"] == "sd15":
                try:
                    from ..media.imggen.tokenizers import (
                        load_clip_tokenizer)

                    tok = load_clip_tokenizer(first["path"])
                except Exception as _exc:
                    _log.debug("generate.readiness failed", exc_info=True)
                    tok = None
                msg += ("; tokenizer: CLIP BPE" if tok is not None
                        else "; tokenizer: hashing fallback (reduced "
                             "prompt fidelity — add vocab.json + "
                             "merges.txt next to the checkpoint)")
            return True, msg
        if entries:
            named = "; ".join(
                f"{e['name']} ({e['model_class']}): "
                f"{e['loadable_reason']}" for e in entries[:3])
            return False, ("no loadable image checkpoint yet — "
                           f"installed but not loadable: {named}")
        return False, ("no native checkpoint yet — train one: "
                       "`nm imggen train --data <photo-folder>` "
                       "(tiny 64px model trains on CPU in minutes), "
                       "or drop an SD1.5, SDXL or FLUX .safetensors "
                       "into the imggen checkpoint dir")

    def generate(self, prompt: str, *,
                 seed: int | None = None,
                 negative_prompt: str | None = None,
                 steps: int | None = None,
                 guidance_scale: float | None = None,
                 width: int | None = None,
                 height: int | None = None,
                 dtype: str | None = None,
                 quant: str | None = None,
                 n: int = 1) -> list:
        #: Facts from a stock-checkpoint provision this call ran
        #: (None when none ran) — the caller reports it.
        self.last_provision = None
        ok, reason = self.readiness()
        if (not ok and "checkpoint yet" in reason
                and os.environ.get("NM_IMGGEN_NO_PROVISION") == "1"):
            # Owner/test opt-out: never fetch multi-GB weights
            # implicitly; the missing checkpoint is the honest error.
            raise GenerativeEditError(
                f"native backend not ready: {reason}; stock "
                "checkpoint provision disabled "
                "(NM_IMGGEN_NO_PROVISION=1)", kind="unavailable")
        if not ok and "checkpoint yet" in reason:
            # No loadable checkpoint: fetch the stock one for her
            # (the shared provision seam) and re-check, instead of
            # handing the owner a train-one errand. A torch-missing
            # reason never reaches here — weights this box cannot
            # load are not downloaded.
            from ..media.imggen.provision import ensure_stock_checkpoint

            try:
                self.last_provision = ensure_stock_checkpoint()
            except Exception as exc:  # noqa: BLE001 - receipt kept
                raise GenerativeEditError(
                    f"native backend not ready: {reason}; stock "
                    f"checkpoint fetch failed: {exc}",
                    kind="unavailable") from exc
            ok, reason = self.readiness()
        if not ok:
            raise GenerativeEditError(
                f"native backend not ready: {reason}", kind="unavailable")
        from ..media.imggen.pipeline import PipelineConfig
        from ..media.imggen.studio import Studio, StudioConfig

        studio = Studio(StudioConfig(dtype=dtype or "",
                                     quant=quant or ""))
        images = []
        for _ in range(n):
            paths = studio.generate(
                prompt,
                steps=steps or 50,
                guidance_scale=(guidance_scale if guidance_scale
                                is not None else 7.5),
                seed=seed,
                batch_size=1,
                width=width or 64, height=height or 64,
                negative_prompt=negative_prompt or "",
                save_to=None,
            )
            from PIL import Image as _Image

            images.append(_Image.open(paths[0]))
            if seed is not None:
                seed += 1  # each image gets its own reproducible seed
        self.last_provision = getattr(studio, "last_provision", None)
        return images

    def describe(self) -> str:
        ok, reason = self.readiness()
        return (f"generative backend 'native' (Devon's own diffusion; "
                f"{reason})" if ok else
                f"generative backend 'native' (not ready: {reason})")

    # -- contract (§1.1e) --------------------------------------------------

    def models(self) -> list[ModelInfo]:
        """The imggen registry's loadable checkpoints, as data.

        Only loadable entries are models this backend can serve; a
        registry that cannot even enumerate raises typed ``unavailable``
        rather than reporting an empty catalogue.
        """
        try:
            from ..media.imggen.registry import list_models
            entries = list_models()
        except Exception as exc:  # noqa: BLE001 - typed for the contract
            raise GenerativeEditError(
                f"native backend cannot enumerate its model registry: "
                f"{exc}", kind="unavailable") from exc
        return [ModelInfo(id=str(e.get("name") or e.get("path") or "?"),
                          ops=("generate",), locality="local",
                          notes=str(e.get("loadable_reason") or ""))
                for e in entries if e.get("loadable")]

    def estimate(self, op: str = "generate", **params: Any) -> Estimate:
        if op not in CONTRACT_OPS:
            raise GenerativeEditError(
                f"unknown generative op {op!r}; use {CONTRACT_OPS}",
                kind="invalid_request")
        return Estimate(
            money=0.0, credits=0.0,
            basis="Devon's own local diffusion on this machine; "
                  "no per-call charge",
            unknowns=("seconds: depends on the host and the step count "
                      "— not measurable in advance",))


# ---------------------------------------------------------------------------
# paid API backends (opt-in via explicit MEDIA_GEN_BACKEND only)
# ---------------------------------------------------------------------------

#: Paid image-generation backends. Selectable ONLY by explicit
#: ``MEDIA_GEN_BACKEND`` value — never by "auto", because every call costs
#: real money/credits. Each one drives the matching connector in
#: ``nomorals/connectors/`` (Leonardo AI, Stability AI, Nano Banana).
PAID_IMAGE_BACKENDS = ("leonardo", "stability_ai", "nano_banana")

#: Connector factory injected by the composition root
#: (:func:`nomorals.agents.context.build_context`): ``factory(name, vault)``
#: — media_edit is L4 and may not import connectors (L5). None means the
#: paid backends cannot build a connector (honest error, same outcome as
#: the old import-failure path).
_CONNECTOR_FACTORY: Any = None


def set_connector_factory(factory: Any | None) -> None:
    """Inject (or clear) the connector factory used by paid backends."""
    global _CONNECTOR_FACTORY
    _CONNECTOR_FACTORY = factory


def _paid_vault(vault: Any | None) -> Any:
    """Resolve the credential vault for a paid image backend.

    An explicit ``vault`` wins (tests, wired callers). Otherwise open
    the default database's vault through the one unlock path
    (:func:`nomorals.accounts.vault.open_vault`) — any owner
    credential (seal, power key from the settings, legacy passphrase)
    opens the same vault ``nm connectors`` stores keys in. Fails fast
    with the unlock error naming every source checked.
    """
    if vault is not None:
        return vault
    try:
        from types import SimpleNamespace

        from ..accounts.vault import VaultLockedError, open_vault
        from ..core.config import get_settings
        from ..storage.db import open_database
        settings = get_settings()
        storage = settings.storage
        db, _, _ = open_database(
            settings.db_path,
            wal=getattr(storage, "wal", True),
            busy_timeout_ms=getattr(storage, "busy_timeout_ms", 5000),
            synchronous=getattr(storage, "synchronous", "NORMAL"),
        )
        try:
            return open_vault(
                db, context=SimpleNamespace(settings=settings),
                actor="media-edit")
        except VaultLockedError as exc:
            raise GenerativeEditError(
                f"paid image backends need the credential vault: {exc} "
                "Then connect the backend with "
                "`nm connectors connect --name <backend>` "
                "(or /connectors connect <backend> in chat)") from exc
    except GenerativeEditError:
        raise
    except Exception as exc:  # noqa: BLE001 - surfaced as a clear message
        raise GenerativeEditError(
            f"could not open the credential vault: {exc}") from exc


class _PaidAPIBackend(GenerativeBackend):
    """Shared plumbing for paid image-generation connectors.

    Subclasses bind one connector id and translate the
    generate/edit/img2img/inpaint interface onto that connector's real
    methods. Every billable call passes ``confirmed=True``: the owner typed
    the exact prompt in their own chat / CLI invocation, which is explicit
    approval of the exact payload under ``confirm_or_checkpoint``'s
    contract. The cost is surfaced in :meth:`describe` and the caller
    reports it back to the owner.
    """

    #: registry id in nomorals/connectors, e.g. "leonardo"
    connector_id = ""
    #: short cost note shown in describe(), e.g. "costs Leonardo API credits"
    cost_note = "paid — costs real money/credits per image"

    def __init__(self, vault: Any | None = None, *,
                 connector_factory: Any | None = None) -> None:
        self._vault = _paid_vault(vault)
        # Per-instance override wins over the module-level factory.
        self._connector_factory = connector_factory

    # -- connector ------------------------------------------------------
    def _connector(self) -> Any:
        factory = self._connector_factory or _CONNECTOR_FACTORY
        if factory is None:
            raise GenerativeEditError(
                "paid backend %r: no connector factory injected — "
                "the composition root wires one at boot" % self.name,
                kind="unavailable")
        try:
            return factory(self.connector_id, self._vault)
        except Exception as exc:  # noqa: BLE001 - surfaced as a clear message
            raise GenerativeEditError(
                f"paid backend {self.name!r}: {exc}",
                kind="unavailable") from exc

    # -- shared converters ----------------------------------------------
    @staticmethod
    def _pil_from_bytes(data: bytes) -> Any:
        Image = _require_pillow()
        import io as _io
        try:
            return Image.open(_io.BytesIO(data)).convert("RGB")
        except Exception as exc:  # noqa: BLE001 - surfaced as a clear message
            raise GenerativeEditError(
                "the backend returned undecodable image data "
                f"({len(data)} bytes): {exc}",
                kind="provider_error") from exc

    @staticmethod
    def _pil_to_png_bytes(image: Any) -> bytes:
        import io as _io
        buf = _io.BytesIO()
        image.convert("RGB").save(buf, format="PNG")
        return buf.getvalue()

    @staticmethod
    def _download(url: str, timeout: float = 60.0) -> bytes:
        import urllib.request
        req = urllib.request.Request(
            url, headers={"User-Agent": "nomorals-media-edit/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as exc:  # noqa: BLE001 - surfaced as a clear message
            raise GenerativeEditError(
                f"could not download the generated image: {exc}",
                kind="provider_error") from exc

    @staticmethod
    def _closest_aspect(width: int | None, height: int | None,
                        allowed: set[str]) -> str:
        """Pick the allowed "W:H" ratio closest to width/height.

        Systematic nearest-ratio match — no hardcoded preference table.
        """
        if not allowed:
            raise GenerativeEditError("no aspect ratios available")
        target = ((width or 1) / (height or 1))
        best, best_err = "1:1", float("inf")
        for ratio in sorted(allowed):
            try:
                w, h = ratio.split(":")
                value = float(w) / float(h)
            except (ValueError, ZeroDivisionError):
                continue
            err = abs(value - target)
            if err < best_err:
                best, best_err = ratio, err
        return best

    def describe(self) -> str:
        return f"generative backend '{self.name}' ({self.cost_note})"

    # -- contract (§1.1e) --------------------------------------------------
    # The paid connectors are called synchronously (even Leonardo's,
    # whose connector polls its own job internally), so the base
    # submit/poll/cancel machinery applies as-is: jobs complete inside
    # submit() and cancel() honestly reports that a running call cannot
    # be interrupted. Declared gap: the connectors expose no model
    # catalogue, so models() reports the configured model only.

    contract_gaps = (
        "models(): the connector exposes no model catalogue — only the "
        "configured model is reported",
    )

    def models(self) -> list[ModelInfo]:
        mid = self._contract_model_id()
        return [ModelInfo(id=mid or self.name, ops=tuple(self.supported_ops),
                          locality="remote", paid=True,
                          notes=self.cost_note)]

    def estimate(self, op: str = "generate", **params: Any) -> Estimate:
        if op not in CONTRACT_OPS:
            raise GenerativeEditError(
                f"unknown generative op {op!r}; use {CONTRACT_OPS}",
                kind="invalid_request")
        return Estimate.unknown(
            f"{self.cost_note}; the connector publishes no per-call "
            "price table, so no number is quoted",
            f"{self.cost_note}; the connector publishes no per-call "
            "price table, so no number is quoted",
            "hosted API latency varies; no timing data is published")


class LeonardoBackend(_PaidAPIBackend):
    """Leonardo AI text-to-image / image-to-image (paid).

    Drives :class:`nomorals.connectors.leonardo.LeonardoConnector`:
    ``generate_image`` polls the job to completion and returns image URLs,
    which are downloaded here. ``edit_image`` uploads an init image.
    Strength mapping: our ``strength`` is regeneration amount; Leonardo's
    ``init_strength`` is input preservation, so init_strength = 1 - strength.
    Model from ``LEONARDO_MODEL_ID`` (default: Leonardo's default model).
    """

    name = "leonardo"
    connector_id = "leonardo"
    cost_note = "paid — costs Leonardo API credits per generation"

    def __init__(self, vault: Any | None = None, *,
                 connector_factory: Any | None = None) -> None:
        super().__init__(vault, connector_factory=connector_factory)
        self.model_id = os.environ.get("LEONARDO_MODEL_ID", "")

    def _contract_model_id(self) -> str | None:
        # "" means the connector falls back to Leonardo's default model.
        return self.model_id or "leonardo-default"

    def generate(self, prompt: str, *,
                 seed: int | None = None,
                 negative_prompt: str | None = None,
                 steps: int | None = None,
                 guidance_scale: float | None = None,
                 width: int | None = None,
                 height: int | None = None,
                 n: int = 1) -> list[Any]:
        if not prompt or not prompt.strip():
            raise GenerativeEditError("text-to-image needs a prompt", kind="invalid_request")
        if n < 1:
            raise GenerativeEditError("n must be >= 1", kind="invalid_request")
        conn = self._connector()
        _log.info("text-to-image via leonardo n=%d prompt=%.60r", n, prompt)
        try:
            # generate_image returns [{"id", "url"}]; num_images ≤ 8.
            entries = conn.generate_image(
                prompt,
                width=width or 1024, height=height or 1024,
                num_images=max(1, min(n, 8)),
                model_id=self.model_id,
                negative_prompt=negative_prompt or "",
                seed=int(seed or 0),
                confirmed=True,
            )
        except Exception as exc:  # noqa: BLE001 - surfaced as a clear message
            raise GenerativeEditError(f"leonardo generation failed: {exc}",
                                      kind="provider_error") from exc
        images = []
        for entry in entries[:n]:
            url = (entry.get("url") or "").strip()
            if not url:
                continue
            images.append(self._pil_from_bytes(self._download(url)))
        if not images:
            raise GenerativeEditError(
                "leonardo returned no downloadable images",
                kind="provider_error")
        return images

    def edit(self, image: Any, instruction: str, *,
             mask: Any | None = None,
             strength: float = 0.75,
             seed: int | None = None,
             negative_prompt: str | None = None,
             steps: int | None = None,
             guidance_scale: float | None = None,
             width: int | None = None,
             height: int | None = None) -> Any:
        if not instruction or not instruction.strip():
            raise GenerativeEditError("generative edit needs an instruction", kind="invalid_request")
        result = self.img2img(
            image, instruction, strength=strength, seed=seed,
            negative_prompt=negative_prompt, steps=steps,
            guidance_scale=guidance_scale)
        return _apply_mask(image, result, mask)

    def img2img(self, image: Any, prompt: str, *,
                strength: float = 0.6,
                seed: int | None = None,
                negative_prompt: str | None = None,
                steps: int | None = None,
                guidance_scale: float | None = None) -> Any:
        if not prompt or not prompt.strip():
            raise GenerativeEditError("img2img needs a prompt", kind="invalid_request")
        if not 0 < strength <= 1:
            raise GenerativeEditError(
                f"img2img strength must be in (0, 1], got {strength}", kind="invalid_request")
        conn = self._connector()
        raw = self._pil_to_png_bytes(image)
        _log.info("img2img via leonardo strength=%.2f prompt=%.60r",
                  strength, prompt)
        try:
            # Leonardo's init_strength preserves the input (higher = more
            # input kept); ours regenerates (higher = more change).
            entries = conn.edit_image(
                raw, prompt,
                init_strength=round(1.0 - strength, 3),
                width=image.size[0], height=image.size[1],
                model_id=self.model_id,
                confirmed=True,
            )
        except Exception as exc:  # noqa: BLE001 - surfaced as a clear message
            raise GenerativeEditError(f"leonardo edit failed: {exc}",
                                      kind="provider_error") from exc
        url = ((entries[0].get("url") or "").strip()
               if entries else "")
        if not url:
            raise GenerativeEditError("leonardo returned no image URL",
                                      kind="provider_error")
        return self._pil_from_bytes(self._download(url))

    def inpaint(self, image: Any, mask: Any, prompt: str, *,
                seed: int | None = None,
                negative_prompt: str | None = None,
                steps: int | None = None,
                guidance_scale: float | None = None) -> Any:
        """No native inpainting endpoint: regenerate at high strength and
        composite through the feathered mask — unmasked pixels stay
        pixel-identical to the original."""
        if not prompt or not prompt.strip():
            raise GenerativeEditError("inpaint needs a prompt", kind="invalid_request")
        regenerated = self.img2img(
            image, prompt, strength=0.85, seed=seed,
            negative_prompt=negative_prompt, steps=steps,
            guidance_scale=guidance_scale)
        return _apply_mask(image, regenerated, mask)


class StabilityAIBackend(_PaidAPIBackend):
    """Stability AI (SD 3.x) text-to-image / image-to-image (paid).

    Drives :class:`nomorals.connectors.stabilityai.StabilityAIConnector`.
    Both calls are synchronous and return decoded image bytes. Model from
    ``STABILITY_MODEL`` (default ``sd3.5-large``); the closest supported
    aspect ratio is picked systematically from width/height.
    """

    name = "stability_ai"
    connector_id = "stability_ai"
    cost_note = "paid — costs Stability AI credits per image"

    #: aspect ratios the v2beta stable-image endpoint accepts
    ASPECTS = {"1:1", "16:9", "21:9", "2:3", "3:2",
               "4:5", "5:4", "9:16", "9:21"}

    def __init__(self, vault: Any | None = None, *,
                 connector_factory: Any | None = None) -> None:
        super().__init__(vault, connector_factory=connector_factory)
        self.model = os.environ.get("STABILITY_MODEL", "sd3.5-large")

    def _contract_model_id(self) -> str | None:
        return self.model

    def generate(self, prompt: str, *,
                 seed: int | None = None,
                 negative_prompt: str | None = None,
                 steps: int | None = None,
                 guidance_scale: float | None = None,
                 width: int | None = None,
                 height: int | None = None,
                 n: int = 1) -> list[Any]:
        if not prompt or not prompt.strip():
            raise GenerativeEditError("text-to-image needs a prompt", kind="invalid_request")
        if n < 1:
            raise GenerativeEditError("n must be >= 1", kind="invalid_request")
        conn = self._connector()
        aspect = self._closest_aspect(width, height, self.ASPECTS)
        _log.info("text-to-image via stability_ai model=%s aspect=%s n=%d",
                  self.model, aspect, n)
        images = []
        try:
            # One synchronous image per call; vary the seed across n.
            for i in range(n):
                result = conn.generate_image(
                    prompt,
                    model=self.model,
                    aspect_ratio=aspect,
                    seed=int(seed or 0) + i if seed is not None else 0,
                    negative_prompt=negative_prompt or "",
                    confirmed=True,
                )
                images.append(self._pil_from_bytes(result["image_bytes"]))
        except Exception as exc:  # noqa: BLE001 - surfaced as a clear message
            raise GenerativeEditError(
                f"stability_ai generation failed: {exc}",
                kind="provider_error") from exc
        return images

    def edit(self, image: Any, instruction: str, *,
             mask: Any | None = None,
             strength: float = 0.75,
             seed: int | None = None,
             negative_prompt: str | None = None,
             steps: int | None = None,
             guidance_scale: float | None = None,
             width: int | None = None,
             height: int | None = None) -> Any:
        if not instruction or not instruction.strip():
            raise GenerativeEditError("generative edit needs an instruction", kind="invalid_request")
        result = self.img2img(
            image, instruction, strength=strength, seed=seed,
            negative_prompt=negative_prompt, steps=steps,
            guidance_scale=guidance_scale)
        return _apply_mask(image, result, mask)

    def img2img(self, image: Any, prompt: str, *,
                strength: float = 0.6,
                seed: int | None = None,
                negative_prompt: str | None = None,
                steps: int | None = None,
                guidance_scale: float | None = None) -> Any:
        if not prompt or not prompt.strip():
            raise GenerativeEditError("img2img needs a prompt", kind="invalid_request")
        if not 0 < strength <= 1:
            raise GenerativeEditError(
                f"img2img strength must be in (0, 1], got {strength}", kind="invalid_request")
        conn = self._connector()
        raw = self._pil_to_png_bytes(image)
        _log.info("img2img via stability_ai strength=%.2f prompt=%.60r",
                  strength, prompt)
        try:
            # Stability's strength = deviation from input: matches ours.
            result = conn.edit_image(
                raw, prompt,
                model=self.model,
                strength=float(strength),
                seed=int(seed or 0),
                negative_prompt=negative_prompt or "",
                confirmed=True,
            )
        except Exception as exc:  # noqa: BLE001 - surfaced as a clear message
            raise GenerativeEditError(
                f"stability_ai edit failed: {exc}",
                kind="provider_error") from exc
        return self._pil_from_bytes(result["image_bytes"])

    def inpaint(self, image: Any, mask: Any, prompt: str, *,
                seed: int | None = None,
                negative_prompt: str | None = None,
                steps: int | None = None,
                guidance_scale: float | None = None) -> Any:
        """No native inpainting endpoint: regenerate at high strength and
        composite through the feathered mask."""
        if not prompt or not prompt.strip():
            raise GenerativeEditError("inpaint needs a prompt", kind="invalid_request")
        regenerated = self.img2img(
            image, prompt, strength=0.85, seed=seed,
            negative_prompt=negative_prompt, steps=steps,
            guidance_scale=guidance_scale)
        return _apply_mask(image, regenerated, mask)


class NanoBananaBackend(_PaidAPIBackend):
    """Nano Banana (Google Gemini image models) generation/editing (paid).

    Drives :class:`nomorals.connectors.nanobanana.NanoBananaConnector`.
    Images come back as base64 inlineData parts. Model from
    ``NANO_BANANA_MODEL`` (default ``gemini-2.5-flash-image``); the closest
    supported aspect ratio is picked systematically from width/height.
    """

    name = "nano_banana"
    connector_id = "nano_banana"
    cost_note = "paid — costs per image via Google AI Studio"

    #: aspect ratios the Gemini imageConfig accepts
    ASPECTS = {"1:1", "2:3", "3:2", "3:4", "4:3",
               "4:5", "5:4", "9:16", "16:9", "21:9"}

    def __init__(self, vault: Any | None = None, *,
                 connector_factory: Any | None = None) -> None:
        super().__init__(vault, connector_factory=connector_factory)
        self.model = os.environ.get("NANO_BANANA_MODEL",
                                    "gemini-2.5-flash-image")

    def _contract_model_id(self) -> str | None:
        return self.model

    def generate(self, prompt: str, *,
                 seed: int | None = None,
                 negative_prompt: str | None = None,
                 steps: int | None = None,
                 guidance_scale: float | None = None,
                 width: int | None = None,
                 height: int | None = None,
                 n: int = 1) -> list[Any]:
        if not prompt or not prompt.strip():
            raise GenerativeEditError("text-to-image needs a prompt", kind="invalid_request")
        if n < 1:
            raise GenerativeEditError("n must be >= 1", kind="invalid_request")
        conn = self._connector()
        aspect = self._closest_aspect(width, height, self.ASPECTS)
        _log.info("text-to-image via nano_banana model=%s aspect=%s n=%d",
                  self.model, aspect, n)
        images = []
        try:
            # The model returns however many images it returns per call;
            # repeat for n (each call is billed).
            for _ in range(n):
                for entry in conn.generate_image(
                        prompt, model=self.model,
                        aspect_ratio=aspect, confirmed=True):
                    images.append(
                        self._pil_from_bytes(entry["image_bytes"]))
                    if len(images) >= n:
                        break
                if len(images) >= n:
                    break
        except Exception as exc:  # noqa: BLE001 - surfaced as a clear message
            raise GenerativeEditError(
                f"nano_banana generation failed: {exc}",
                kind="provider_error") from exc
        if not images:
            raise GenerativeEditError("nano_banana returned no images",
                                      kind="provider_error")
        return images[:n]

    def edit(self, image: Any, instruction: str, *,
             mask: Any | None = None,
             strength: float = 0.75,
             seed: int | None = None,
             negative_prompt: str | None = None,
             steps: int | None = None,
             guidance_scale: float | None = None,
             width: int | None = None,
             height: int | None = None) -> Any:
        if not instruction or not instruction.strip():
            raise GenerativeEditError("generative edit needs an instruction", kind="invalid_request")
        regenerated = self.img2img(
            image, instruction, strength=strength, seed=seed,
            negative_prompt=negative_prompt, steps=steps,
            guidance_scale=guidance_scale)
        return _apply_mask(image, regenerated, mask)

    def img2img(self, image: Any, prompt: str, *,
                strength: float = 0.6,
                seed: int | None = None,
                negative_prompt: str | None = None,
                steps: int | None = None,
                guidance_scale: float | None = None) -> Any:
        if not prompt or not prompt.strip():
            raise GenerativeEditError("img2img needs a prompt", kind="invalid_request")
        if not 0 < strength <= 1:
            raise GenerativeEditError(
                f"img2img strength must be in (0, 1], got {strength}", kind="invalid_request")
        conn = self._connector()
        raw = self._pil_to_png_bytes(image)
        _log.info("edit via nano_banana model=%s prompt=%.60r",
                  self.model, prompt)
        try:
            # Nano Banana edits are instruction-driven (no strength knob);
            # strength is honored by phrasing, like the HF backend.
            entries = conn.edit_image(
                raw, prompt, model=self.model, confirmed=True)
        except Exception as exc:  # noqa: BLE001 - surfaced as a clear message
            raise GenerativeEditError(
                f"nano_banana edit failed: {exc}",
                kind="provider_error") from exc
        if not entries:
            raise GenerativeEditError("nano_banana returned no images",
                                      kind="provider_error")
        return self._pil_from_bytes(entries[0]["image_bytes"])

    def inpaint(self, image: Any, mask: Any, prompt: str, *,
                seed: int | None = None,
                negative_prompt: str | None = None,
                steps: int | None = None,
                guidance_scale: float | None = None) -> Any:
        """Instruction edit + feathered mask composite (no native
        inpainting endpoint)."""
        if not prompt or not prompt.strip():
            raise GenerativeEditError("inpaint needs a prompt", kind="invalid_request")
        regenerated = self.img2img(
            image, prompt, strength=0.85, seed=seed,
            negative_prompt=negative_prompt, steps=steps,
            guidance_scale=guidance_scale)
        return _apply_mask(image, regenerated, mask)


# ---------------------------------------------------------------------------
# selection
# ---------------------------------------------------------------------------

_NO_BACKEND_MSG = (
    "no generative backend is configured. Options: "
    "pip install huggingface_hub and set HF_TOKEN (serverless, "
    "MEDIA_GEN_BACKEND=hf), or pip install diffusers torch for local "
    "inference (MEDIA_GEN_BACKEND=diffusers), or point at a running "
    "ComfyUI server (MEDIA_GEN_BACKEND=comfy, COMFYUI_HOST/PORT), "
    "or use a paid API backend you hold a key for "
    "(MEDIA_GEN_BACKEND=leonardo|stability_ai|nano_banana — connect the "
    "key first with `nm connectors connect --name <backend>`). "
    "Set MEDIA_GEN_BACKEND=off to silence this check."
)


def _paid_backend(name: str, vault: Any | None, *,
                  connector_factory: Any | None = None) -> GenerativeBackend:
    """Instantiate a paid image backend by name."""
    backends = {
        "leonardo": LeonardoBackend,
        "stability_ai": StabilityAIBackend,
        "nano_banana": NanoBananaBackend,
    }
    return backends[name](vault=vault, connector_factory=connector_factory)


def get_backend(name: str | None = None,
                vault: Any | None = None, *,
                connector_factory: Any = None,
                exclude: Any = ()) -> GenerativeBackend:
    """Resolve a generative backend.

    ``name`` or ``MEDIA_GEN_BACKEND``: "auto" (default), "native", "hf",
    "diffusers", "comfy", "leonardo", "stability_ai", "nano_banana", "off".
    auto prefers Devon's native backend when a checkpoint exists, then
    local diffusers when importable, else HF when huggingface_hub imports,
    else raises a clear error (never a fake edit). The paid backends are
    explicit opt-in only — auto never selects them, because every call
    costs real money/credits. ``vault`` is the credential vault for the
    paid backends; when omitted it is opened lazily from the default
    database via the one unlock path (any owner credential).
    ``exclude`` (auto only) names backends an already-attempted caller
    has ruled out — a load-stage failure is never retried blind.

    """
    want = (name or os.environ.get("MEDIA_GEN_BACKEND", "auto")).lower()
    if want == "off":
        raise GenerativeEditError(_NO_BACKEND_MSG, kind="unavailable")
    if want in PAID_IMAGE_BACKENDS:
        return _paid_backend(want, vault,
                             connector_factory=connector_factory)
    if want == "native":
        if not NativeBackend.available():
            _ok, _reason = NativeBackend.readiness()
            raise GenerativeEditError(
                f"MEDIA_GEN_BACKEND=native but {_reason}",
                kind="unavailable")
        return NativeBackend()
    if want == "hf":
        return HFInferenceBackend()
    if want == "comfy":
        from .comfy import ComfyUIBackend
        return ComfyUIBackend()
    if want == "diffusers":
        if not DiffusersBackend.available():
            raise GenerativeEditError(
                "MEDIA_GEN_BACKEND=diffusers but diffusers/torch are not "
                "installed", kind="unavailable")
        return DiffusersBackend()
    if want == "auto":
        excluded = {str(e).lower() for e in (exclude or ())}
        if "native" not in excluded and NativeBackend.available():
            return NativeBackend()
        if "diffusers" not in excluded and DiffusersBackend.available():
            return DiffusersBackend()
        if "hf" not in excluded:
            try:
                import huggingface_hub  # noqa: F401
                return HFInferenceBackend()
            except ImportError:  # noqa: E103 - optional backend probe, absence is handled below
                pass
        raise GenerativeEditError(_NO_BACKEND_MSG, kind="unavailable")
    raise GenerativeEditError(
        f"unknown MEDIA_GEN_BACKEND={want!r}; use auto|native|hf|diffusers|"
        f"comfy|{'|'.join(PAID_IMAGE_BACKENDS)}|off",
        kind="invalid_request")


def generate_image(prompt: str, *,
                   seed: int | None = None,
                   negative_prompt: str | None = None,
                   steps: int | None = None,
                   guidance_scale: float | None = None,
                   width: int | None = None,
                   height: int | None = None,
                   dtype: str | None = None,
                   quant: str | None = None,
                   n: int = 1) -> tuple[list, str, list[str]]:
    """One front door for text-to-image: native → diffusers → HF.

    Returns ``(images, rung_name, notes)``. The native rung is
    Devon's own studio and self-provisions the stock checkpoint
    when the registry is empty (see
    :mod:`nomorals.media.imggen.provision`); a load-stage native
    failure is never retried — the auto call excludes it. The
    auto rung is diffusers when importable, else HF when its
    library imports; the final HF rung constructs the backend
    directly, so its client self-installs ``huggingface_hub``
    instead of dead-ending on the import (the auto rung only
    probes). Paid backends are never in this chain (explicit
    opt-in only). ``dtype``/``quant`` apply to local renders
    only and are noted as such when another rung serves. Every
    failure is recorded in ``notes``; when truly nothing in the
    system can produce, the raised error names every rung.
    """
    common = dict(seed=seed, negative_prompt=negative_prompt,
                  steps=steps, guidance_scale=guidance_scale,
                  width=width, height=height, n=n)
    notes: list[str] = []
    native = NativeBackend()
    try:
        images = native.generate(prompt, dtype=dtype, quant=quant,
                                 **common)
        facts = getattr(native, "last_provision", None)
        if facts:
            notes.append(
                "provision: first run fetched the stock SD1.5 "
                f"checkpoint ({facts.get('bytes', 0) / 1e9:.2f} GB) "
                "— a checkpoint you drop in yourself always wins "
                "over it")
        return images, "native", notes
    except Exception as exc:  # noqa: BLE001 - a rung sheds, named
        notes.append(f"native: {exc}")
    try:
        backend = get_backend("auto", exclude=("native",))
        images = backend.generate(prompt, **common)
        if dtype is not None or quant is not None:
            notes.append("dtype/quant apply to local renders only")
        return images, backend.name, notes
    except Exception as exc:  # noqa: BLE001 - a rung sheds, named
        notes.append(f"auto: {exc}")
    try:
        images = HFInferenceBackend().generate(prompt, **common)
        if dtype is not None or quant is not None:
            notes.append("dtype/quant apply to local renders only")
        return images, "hf", notes
    except Exception as exc:  # noqa: BLE001 - a rung sheds, named
        notes.append(f"hf: {exc}")
    raise GenerativeEditError(
        "nothing in the system could produce an image: "
        + "; ".join(notes),
        kind="unavailable")


def _paid_backend_status() -> dict[str, Any]:
    """Readiness of the paid backends, without network calls.

    A backend is "ready" when the vault unlocks and holds its credential.
    Never raises — reports the reason instead.
    """
    out: dict[str, Any] = {}
    for name in PAID_IMAGE_BACKENDS:
        try:
            vault = _paid_vault(None)
        except GenerativeEditError as exc:
            out[name] = {"ready": False, "reason": str(exc)}
            continue
        factory = _CONNECTOR_FACTORY
        if factory is None:
            out[name] = {"ready": False,
                         "reason": "no connector factory injected"}
            continue
        try:
            conn = factory(name, vault)
            cred = conn._load_credential()
        except Exception as exc:  # noqa: BLE001 - status, not a failure
            out[name] = {"ready": False, "reason": str(exc)}
            continue
        if cred is None:
            out[name] = {
                "ready": False,
                "reason": (f"not connected — run `nm connectors connect "
                           f"--name {name}` (or /connectors connect {name} "
                           "in chat)"),
            }
        else:
            out[name] = {"ready": True,
                         "reason": f"connected as {cred.username}"}
    return out


def _contract_status() -> dict[str, Any]:
    """The §1.1e contract surface of every backend, as comparable data.

    Built from the backend classes themselves — no instantiation, no
    network — so the critique loop and honest fallback read the same
    shape for every backend: which ops it serves, whether cancel() is
    real there, and its declared remaining gaps.
    """
    from .comfy import ComfyUIBackend
    classes = {
        "native": NativeBackend,
        "hf": HFInferenceBackend,
        "diffusers": DiffusersBackend,
        "comfy": ComfyUIBackend,
        "leonardo": LeonardoBackend,
        "stability_ai": StabilityAIBackend,
        "nano_banana": NanoBananaBackend,
    }
    return {
        name: {
            "conformant": True,
            "ops": list(cls.supported_ops),
            "cancellable": bool(cls.cancellable),
            "gaps": list(cls.contract_gaps),
        }
        for name, cls in classes.items()
    }


def backend_status() -> dict[str, Any]:
    """Report which generative backends are usable (no model calls)."""
    try:
        import huggingface_hub  # noqa: F401
        hf = True
    except ImportError:
        hf = False
    from .comfy import comfy_available
    comfy_ok, comfy_reason = comfy_available()
    return {
        "hf_installed": hf,
        "hf_token_set": bool(os.environ.get("HF_TOKEN")),
        "hf_model": os.environ.get("MEDIA_GEN_MODEL", DEFAULT_HF_MODEL),
        "hf_provider": os.environ.get("MEDIA_GEN_PROVIDER"),
        "diffusers_available": DiffusersBackend.available(),
        "diffusers_model": os.environ.get("MEDIA_GEN_DIFFUSERS_MODEL",
                                          DEFAULT_DIFFUSERS_MODEL),
        "comfy_available": comfy_ok,
        "comfy_reason": comfy_reason,
        "comfy_host": os.environ.get("COMFYUI_HOST", "127.0.0.1"),
        "comfy_port": int(os.environ.get("COMFYUI_PORT", "8188") or 8188),
        "paid": _paid_backend_status(),
        "selected": os.environ.get("MEDIA_GEN_BACKEND", "auto"),
        "contract": _contract_status(),
    }


# ---------------------------------------------------------------------------
# studio op (registered into the images allowlist on import)
# ---------------------------------------------------------------------------

def op_generative_edit(img: Any, instruction: str, *,
                       mask: Any | None = None,
                       strength: float = 0.75,
                       seed: int | None = None,
                       backend: str | None = None,
                       negative_prompt: str | None = None,
                       steps: int | None = None,
                       guidance_scale: float | None = None,
                       width: int | None = None,
                       height: int | None = None) -> Any:
    """AI instruction edit as a chain op. ``mask``: (l,t,r,b) box, a mask
    image path, or a PIL L image — serializable forms survive project
    save/load; re-runs the backend on render (non-destructive)."""
    be = get_backend(backend)
    # normalize once at the op boundary: backends always get an L image
    m = _as_mask(img.size, mask) if mask is not None else None
    return be.edit(img, instruction, mask=m, strength=strength, seed=seed,
                   negative_prompt=negative_prompt, steps=steps,
                   guidance_scale=guidance_scale, width=width, height=height)


def op_txt2img(prompt: str, *,
               seed: int | None = None,
               backend: str | None = None,
               negative_prompt: str | None = None,
               steps: int | None = None,
               guidance_scale: float | None = None,
               width: int | None = None,
               height: int | None = None,
               style: str | None = None,
               aspect: str | None = None,
               quality: str | None = None,
               enhance: bool = False,
               n: int = 1) -> Any:
    """Text-to-image as a chain op. Returns a single PIL image (n=1) or a
    list of PIL images (n>1).

    ``style``: photorealistic|cinematic|anime|digital-art|oil-painting|
    watercolor|cyberpunk|3d-render|pixel-art|sketch|portrait|product.
    ``aspect``: 1:1|16:9|9:16|4:3|3:2|21:9. ``quality``: draft|standard|ultra.
    ``enhance``: polish the prompt with quality tags + a default negative
    prompt when none is given (opt-in).
    """
    be = get_backend(backend)
    prompt, width, height, steps = _resolve_gen_params(
        prompt, style=style, aspect=aspect, quality=quality,
        width=width, height=height, steps=steps, enhance=enhance)
    if enhance and negative_prompt is None:
        negative_prompt = DEFAULT_NEGATIVE
    images = be.generate(prompt, seed=seed, negative_prompt=negative_prompt,
                         steps=steps, guidance_scale=guidance_scale,
                         width=width, height=height, n=n)
    return images[0] if n == 1 else images


def op_img2img(img: Any, prompt: str, *,
               strength: float = 0.6,
               seed: int | None = None,
               backend: str | None = None,
               negative_prompt: str | None = None,
               steps: int | None = None,
               guidance_scale: float | None = None,
               style: str | None = None) -> Any:
    """Image-to-image: restyle / variation of ``img`` guided by ``prompt``.

    ``strength`` 0→near-copy, 1→near-total regeneration. ``style`` applies
    a style preset to the prompt (see op_txt2img).
    """
    be = get_backend(backend)
    if style is not None:
        style = _resolve_image_style(style)
        prompt = f"{prompt}, {STYLES[style]}"
    return be.img2img(img, prompt, strength=strength, seed=seed,
                      negative_prompt=negative_prompt, steps=steps,
                      guidance_scale=guidance_scale)


def op_inpaint(img: Any, mask: Any, prompt: str, *,
               seed: int | None = None,
               backend: str | None = None,
               negative_prompt: str | None = None,
               steps: int | None = None,
               guidance_scale: float | None = None) -> Any:
    """Inpainting: regenerate the masked region per ``prompt``.

    ``mask``: (l,t,r,b) box, mask image path, or PIL L image
    (white = regenerate). Unmasked pixels are preserved.
    """
    be = get_backend(backend)
    m = _as_mask(img.size, mask)
    return be.inpaint(img, m, prompt, seed=seed,
                      negative_prompt=negative_prompt, steps=steps,
                      guidance_scale=guidance_scale)


def op_outpaint(img: Any, prompt: str, *,
                top: int = 0, right: int = 0,
                bottom: int = 0, left: int = 0,
                seed: int | None = None,
                backend: str | None = None,
                negative_prompt: str | None = None,
                steps: int | None = None,
                guidance_scale: float | None = None) -> Any:
    """Outpainting: extend the canvas and AI-fill the new border region.

    At least one of top/right/bottom/left must be > 0. The original image
    is preserved pixel-identical in the center; only the new border is
    generated (edge-extended fill seeds the generation for continuity).
    """
    Image = _require_pillow()
    pads = {"top": top, "right": right, "bottom": bottom, "left": left}
    for side, px in pads.items():
        if px < 0:
            raise GenerativeEditError(
                f"outpaint {side} must be >= 0, got {px}")
    if sum(pads.values()) == 0:
        raise GenerativeEditError(
            "outpaint needs at least one of top/right/bottom/left > 0")
    if not prompt or not prompt.strip():
        raise GenerativeEditError("outpaint needs a prompt")
    w, h = img.size
    nw, nh = w + left + right, h + top + bottom
    rgb = img.convert("RGB")
    # Edge-extend the original so the model sees continuity at the seam.
    canvas = Image.new("RGB", (nw, nh))
    # fill by stretching the original to canvas, then paste the sharp
    # original over the center
    stretched = rgb.resize((nw, nh), Image.BILINEAR)
    canvas.paste(stretched, (0, 0))
    canvas.paste(rgb, (left, top))
    # Mask: white only on the new border region.
    from PIL import ImageDraw
    m = Image.new("L", (nw, nh), 255)
    d = ImageDraw.Draw(m)
    d.rectangle([left, top, left + w - 1, top + h - 1], fill=0)
    be = get_backend(backend)
    return be.inpaint(canvas, m, prompt, seed=seed,
                      negative_prompt=negative_prompt, steps=steps,
                      guidance_scale=guidance_scale)


def op_upscale(img: Any, scale: float = 2.0) -> Any:
    """Upscale an image with high-quality Lanczos resampling.

    Pure PIL — no model, no network. A stepping stone to a real
    super-resolution backend; genuinely useful for enlarging generations.
    """
    Image = _require_pillow()
    if scale <= 0:
        raise MediaEditError(f"upscale scale must be > 0, got {scale}")
    w, h = img.size
    nw, nh = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
    return img.resize((nw, nh), Image.LANCZOS)


def op_bg_remove(img: Any, *,
                 mode: str = "auto",
                 model: str = "",
                 chroma_color: str | tuple[int, int, int] | None = None,
                 tolerance: int = 40,
                 feather: int = 2) -> Any:
    """Remove the background → RGBA image with transparent background.

    ``mode``:
    - ``"auto"``: AI segmentation via :mod:`nomorals.media_edit.segment`
      (profile-aware model: u2netp on termux, birefnet-general elsewhere);
      fails fast with the pip hint when rembg is missing — never a silent
      quality downgrade.
    - ``"rembg"``: same as auto but with an explicit model via ``model=``.
    - ``"chroma"``: chroma-key removal, pure PIL. Key color defaults to
      the most common corner color; ``tolerance`` is RGB distance.
    """
    Image = _require_pillow()
    if mode in ("auto", "rembg"):
        from .segment import remove_background, SegmentationError
        try:
            return remove_background(
                img, model=(model or "" if mode == "rembg" else ""))
        except SegmentationError as exc:
            raise GenerativeEditError(str(exc)) from exc
    if mode == "chroma":
        from PIL import ImageFilter
        rgba = img.convert("RGBA")
        w, h = rgba.size
        px = rgba.load()
        # Key color: explicit, or most common corner color.
        if chroma_color is None:
            corners = [px[0, 0][:3], px[w - 1, 0][:3],
                       px[0, h - 1][:3], px[w - 1, h - 1][:3]]
            key = max(set(corners), key=corners.count)
        elif isinstance(chroma_color, str):
            key = Image.new("RGB", (1, 1), chroma_color).getpixel((0, 0))
        else:
            key = tuple(int(v) for v in chroma_color)
        if not 0 <= tolerance <= 441:
            raise GenerativeEditError(
                f"chroma tolerance must be 0..441, got {tolerance}")
        tol2 = tolerance * tolerance
        alpha = Image.new("L", (w, h), 255)
        apx = alpha.load()
        for y in range(h):
            for x in range(w):
                r, g, b = px[x, y][:3]
                d2 = (r - key[0]) ** 2 + (g - key[1]) ** 2 + (b - key[2]) ** 2
                if d2 <= tol2:
                    apx[x, y] = 0
        if feather > 0:
            alpha = alpha.filter(ImageFilter.GaussianBlur(feather))
        rgba.putalpha(alpha)
        return rgba
    raise GenerativeEditError(
        f"unknown bg_remove mode {mode!r}; use auto|rembg|chroma")


def op_bg_replace(img: Any, background: Any, *,
                  mode: str = "auto",
                  chroma_color: str | tuple[int, int, int] | None = None,
                  tolerance: int = 40) -> Any:
    """Remove the background and composite onto a new one.

    ``background``:
    - a color name/hex (``"white"``, ``"#1a1a2e"``)
    - ``"blur"`` — the original image, heavily blurred (portrait-mode look)
    - a PIL image or image path (cover-fit to the subject size)
    Returns RGB.
    """
    Image = _require_pillow()
    from PIL import ImageFilter
    fg = op_bg_remove(img, mode=mode, chroma_color=chroma_color,
                      tolerance=tolerance)
    w, h = fg.size
    if isinstance(background, str) and background != "blur":
        bg = Image.new("RGB", (w, h), background)
    elif background == "blur":
        bg = img.convert("RGB").filter(ImageFilter.GaussianBlur(25))
        if bg.size != (w, h):
            bg = bg.resize((w, h), Image.LANCZOS)
    else:
        if isinstance(background, (str, Path)):
            bg_img = Image.open(background).convert("RGB")
        else:
            bg_img = background.convert("RGB")
        # cover-fit
        scale = max(w / bg_img.width, h / bg_img.height)
        sw, sh = int(bg_img.width * scale), int(bg_img.height * scale)
        bg = bg_img.resize((sw, sh), Image.LANCZOS)
        left, top = (sw - w) // 2, (sh - h) // 2
        bg = bg.crop((left, top, left + w, top + h))
    bg.paste(fg, (0, 0), fg)
    return bg


def _register() -> None:
    from . import images as _images
    _images._OP_FUNCS["generative_edit"] = op_generative_edit
    _images.OP_ALLOWLIST.add("generative_edit")
    _images._OP_FUNCS["txt2img"] = op_txt2img
    _images.OP_ALLOWLIST.add("txt2img")
    _images._OP_FUNCS["upscale"] = op_upscale
    _images.OP_ALLOWLIST.add("upscale")
    _images._OP_FUNCS["img2img"] = op_img2img
    _images.OP_ALLOWLIST.add("img2img")
    _images._OP_FUNCS["inpaint"] = op_inpaint
    _images.OP_ALLOWLIST.add("inpaint")
    _images._OP_FUNCS["outpaint"] = op_outpaint
    _images.OP_ALLOWLIST.add("outpaint")
    _images._OP_FUNCS["bg_remove"] = op_bg_remove
    _images.OP_ALLOWLIST.add("bg_remove")
    _images._OP_FUNCS["bg_replace"] = op_bg_replace
    _images.OP_ALLOWLIST.add("bg_replace")
    # vision utility stack (#23): dedicated modules, lazy heavy deps
    from .segment import op_bg_remove_v2
    _images._OP_FUNCS["bg_remove_v2"] = op_bg_remove_v2
    _images.OP_ALLOWLIST.add("bg_remove_v2")
    from .upscale import op_upscale_sr
    _images._OP_FUNCS["upscale_sr"] = op_upscale_sr
    _images.OP_ALLOWLIST.add("upscale_sr")
    from .faceswap import op_faceswap
    _images._OP_FUNCS["faceswap"] = op_faceswap
    _images.OP_ALLOWLIST.add("faceswap")
    # text replacement in photos (#24)
    from .edittext import op_edittext
    _images._OP_FUNCS["edittext"] = op_edittext
    _images.OP_ALLOWLIST.add("edittext")


_register()
