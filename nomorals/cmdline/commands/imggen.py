"""``nm imggen`` — Devon's own image studio on the command line.

    nm imggen generate "a danfo bus at sunset" [--steps 50] [--seed 42]
                     [--ar 16:9] [--negative "blurry"] [--batch 4]
                     [--dtype bf16] [--quant int8]
    nm imggen img2img in.png "make it sunset" --strength 0.6
    nm imggen inpaint in.png mask.png "a cat"
    nm imggen outpaint in.png "city skyline" --right 200
    nm imggen upscale in.png --scale 2 [--diffusion]
    nm imggen train --data ./my_photos [--steps 5000] [--size 64]
    nm imggen lora-train --data ./style --base <ckpt> --rank 8
    nm imggen checkpoints [--json]
    nm imggen masks [--json] [--accept | --refuse | --reopen]
    nm imggen dashboard <run>
    nm imggen merge base.pt other.pt --alpha 0.5
    nm imggen character "anchor prompt" "pose 1" "pose 2" --seed 42
    nm imggen defer "a danfo bus at sunset" [--steps 50] [--seed 42]
    nm imggen deferred [list|run [JOB]|cancel JOB]

Deferred jobs are the honest no-torch path: ``defer`` records a
generate request as a durable job (nothing renders yet), and
``deferred run`` renders it when the box can — a job that still
cannot render stays pending with its last error, never dropped.

Every subcommand degrades honestly when torch is missing or no
checkpoint exists — the error says what to do, never a traceback.
"""

from __future__ import annotations

__all__ = [
    "_cmd_imggen_generate",
    "_cmd_imggen_img2img",
    "_cmd_imggen_inpaint",
    "_cmd_imggen_outpaint",
    "_cmd_imggen_upscale",
    "_cmd_imggen_train",
    "_cmd_imggen_lora_train",
    "_cmd_imggen_checkpoints",
    "_cmd_imggen_masks",
    "_cmd_imggen_dashboard",
    "_cmd_imggen_merge",
    "_cmd_imggen_character",
    "_cmd_imggen_defer",
    "_cmd_imggen_deferred",
    "HANDLERS",
    "cmd_imggen",
]

import argparse
import json
import sys

from ...core.logging_setup import get_logger

_log = get_logger(__name__)


def _err(msg: str) -> int:
    print(f"imggen: {msg}", file=sys.stderr)
    return 1


def _studio(args) -> object:
    from ...media.imggen.studio import Studio, StudioConfig

    # getattr defaults: not every subcommand defines --dtype/--quant
    # (train, merge, dashboard, masks, checkpoints don't render).
    return Studio(StudioConfig(
        checkpoint=getattr(args, "checkpoint", "") or "",
        device=getattr(args, "device", "") or "",
        dtype=getattr(args, "dtype", "") or "",
        quant=getattr(args, "quant", "") or "",
    ))


def _cmd_imggen_generate(args: argparse.Namespace, context) -> int:
    try:
        studio = _studio(args)
        kwargs = dict(
            steps=args.steps, guidance_scale=args.guidance,
            seed=args.seed, batch_size=args.batch,
            negative_prompt=args.negative or "",
            sampler=args.sampler,
        )
        if args.ar:
            from ...media.imggen.pipeline import resolve_aspect_ratio

            w, h = resolve_aspect_ratio(args.ar,
                                        base=args.size)
            kwargs["width"], kwargs["height"] = w, h
        else:
            kwargs["width"], kwargs["height"] = args.size, args.size
        paths = studio.generate(args.prompt, **kwargs)
    except Exception as exc:  # noqa: BLE001 - CLI surfaces as text
        return _err(str(exc))
    for p in paths:
        print(p)
    return 0


def _cmd_imggen_img2img(args: argparse.Namespace, context) -> int:
    try:
        studio = _studio(args)
        paths = studio.img2img(args.image, args.prompt,
                               strength=args.strength,
                               steps=args.steps, seed=args.seed)
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc))
    for p in paths:
        print(p)
    return 0


def _cmd_imggen_inpaint(args: argparse.Namespace, context) -> int:
    try:
        studio = _studio(args)
        paths = studio.inpaint(args.image, args.mask, args.prompt,
                               steps=args.steps, seed=args.seed)
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc))
    for p in paths:
        print(p)
    return 0


def _cmd_imggen_outpaint(args: argparse.Namespace, context) -> int:
    try:
        studio = _studio(args)
        paths = studio.outpaint(
            args.image, args.prompt, steps=args.steps,
            seed=args.seed, left=args.left, right=args.right,
            top=args.top, bottom=args.bottom)
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc))
    for p in paths:
        print(p)
    return 0


def _cmd_imggen_upscale(args: argparse.Namespace, context) -> int:
    try:
        studio = _studio(args)
        paths = studio.upscale(args.image, scale=args.scale,
                               diffusion=args.diffusion,
                               prompt=args.prompt or "")
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc))
    for p in paths:
        print(p)
    return 0


def _cmd_imggen_train(args: argparse.Namespace, context) -> int:
    try:
        from ...media.imggen import TORCH_AVAILABLE
        from ...media.imggen.data import ImageFolderDataset, build_dataset_manifest
        from ...media.imggen.pipeline import TextEncoder
        from ...media.imggen.train import TrainConfig, train_text_conditional
        from ...media.imggen.unet import UNet, count_parameters
    except Exception as exc:  # noqa: BLE001 - missing torch
        return _err(str(exc))
    if not TORCH_AVAILABLE:
        return _err("training needs torch: pip install torch")
    try:
        print(f"building dataset manifest for {args.data} ...")
        # Vision captions: the seer is injected (media may not import
        # agents); a failed import falls back to filename captions.
        try:
            from ...agents.seer import see as _see
        except Exception:  # noqa: BLE001 - vision captions are optional
            _see = None
        summary = build_dataset_manifest(args.data, see_fn=_see)
        print(f"  {summary['images']} images "
              f"({summary['vision_captions']} vision-captioned, "
              f"{summary['filename_captions']} filename-captioned)")
        from torch.utils.data import DataLoader

        ds = ImageFolderDataset(summary["manifest"],
                                image_size=args.size)
        loader = DataLoader(ds, batch_size=args.batch, shuffle=True,
                            num_workers=0)

        # Profile-aware defaults: termux gets the tiny model.
        try:
            from ...core.profiles import get_profile_kind

            profile = get_profile_kind()
        except Exception as _exc:
            _log.debug("imggen._cmd_imggen_train failed", exc_info=True)
            profile = "laptop"
        if profile == "termux":
            base_ch, depth, temb = 32, 2, 128
            print("termux profile: tiny 64px model "
                  "(honest limits apply)")
        else:
            base_ch, depth, temb = 64, 3, 256

        unet = UNet(in_channels=3, base_channels=base_ch,
                    depth=depth, temb_dim=temb,
                    ctx_dim=256, image_size=args.size)
        encoder = TextEncoder(dim=256)
        print(f"UNet params: {count_parameters(unet):,} | "
              f"encoder params: {count_parameters(encoder):,}")
        cfg = TrainConfig(
            run_name=args.run, timesteps=args.timesteps,
            image_size=args.size, base_channels=base_ch,
            depth=depth, temb_dim=temb,
            lr=args.lr, batch_size=args.batch, steps=args.steps,
            checkpoint_every=args.checkpoint_every,
            seed=args.seed or 0)
        result = train_text_conditional(unet, encoder, loader, cfg)
        print(f"done: {result['steps']} steps, "
              f"final loss {result['final_loss']:.4f}")
        print(f"checkpoint: {result['final_checkpoint']}")
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc))
    return 0


def _cmd_imggen_lora_train(args: argparse.Namespace, context) -> int:
    try:
        from ...media.imggen import TORCH_AVAILABLE
        from ...media.imggen.data import ImageFolderDataset
        from ...media.imggen.lora import inject_lora
        from ...media.imggen.pipeline import load_native_checkpoint
        from ...media.imggen.train import TrainConfig, train
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc))
    if not TORCH_AVAILABLE:
        return _err("LoRA training needs torch: pip install torch")
    try:
        try:
            from ...core.profiles import get_profile_kind

            if get_profile_kind() == "termux":
                return _err("LoRA training needs at least a laptop "
                            "profile (termux can't hold the gradients)")
        except Exception as _exc:
            _log.debug("imggen._cmd_imggen_lora_train failed", exc_info=True)
        from torch.utils.data import DataLoader

        pipe = load_native_checkpoint(args.base)
        wrapped = inject_lora(pipe.unet, r=args.rank,
                              alpha=args.alpha)
        print(f"LoRA injected into {len(wrapped)} modules "
              f"(rank {args.rank})")
        ds = ImageFolderDataset(args.data, image_size=args.size)
        loader = DataLoader(ds, batch_size=args.batch, shuffle=True,
                            num_workers=0)
        # LoRA training reuses train() with lora_only=True; captions
        # flow through the pipeline's text encoder at sample time, so
        # we train the UNet adapters with unconditional dropout only.
        # For captioned data, pair with the encoder:
        from ...media.imggen.train import train_text_conditional

        cfg = TrainConfig(
            run_name=args.run, lr=args.lr, batch_size=args.batch,
            steps=args.steps, checkpoint_every=args.checkpoint_every,
            seed=args.seed or 0)
        result = train_text_conditional(
            pipe.unet, pipe.text_encoder, loader, cfg)
        print(f"done: {result['steps']} steps, "
              f"final loss {result['final_loss']:.4f}")
        print(f"adapter checkpoint: {result['final_checkpoint']}")
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc))
    return 0


def _cmd_imggen_checkpoints(args: argparse.Namespace, context) -> int:
    try:
        from ...media.imggen.pipeline import list_native_checkpoints

        cks = list_native_checkpoints()
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc))
    if args.json:
        print(json.dumps(cks, indent=2))
    elif not cks:
        print("no native checkpoints yet — "
              "`nm imggen train --data <folder>` builds one")
    else:
        for c in cks:
            mb = c["bytes"] / 1e6
            print(f"{c['run']}: {c['path']} ({mb:.1f} MB)")
    # Readiness names the model that would actually load, at which
    # dtype/quant, on which device — the choice is visible here,
    # not only at render time. JSON output stays machine-clean.
    if not args.json:
        try:
            ok, line = _studio(args).readiness()
        except Exception as exc:  # noqa: BLE001 - CLI surfaces as text
            return _err(str(exc))
        print("readiness: " + line if ok
              else f"readiness: not ready — {line}")
        # The local render median, when any local render has been
        # timed — the number behind the CPU-slow route trigger.
        timing = _studio(args).timing_line()
        if timing:
            print(timing)
    return 0


def _cmd_imggen_masks(args: argparse.Namespace, context) -> int:
    """Mask ladder status + the SAM consent-to-download flow.

    Bare: every rung's usability + reason, and the flow's state
    (with the offer text when SAM is missing-but-installable).
    --accept runs the install herself and re-probes; --refuse
    records the owner's no; --reopen clears a past refusal.
    """
    try:
        from ...media.imggen.mask_provision import default_flow
        from ...media.imggen.masks import mask_status

        flow = default_flow()
        if args.accept:
            record = flow.accept()
        elif args.refuse:
            record = flow.refuse()
        elif args.reopen:
            record = flow.reopen()
        else:
            record = flow.assess()
        rungs = mask_status()
    except Exception as exc:  # noqa: BLE001 - CLI surfaces as text
        return _err(str(exc))
    if args.json:
        print(json.dumps({"rungs": rungs, "sam_provision": record},
                         indent=2))
    else:
        for rung, info in rungs.items():
            mark = "ok " if info["usable"] else "-- "
            print(f"{mark}{rung}: {info['reason']}")
        print(f"sam provision: {record['state']}"
              + (f" — {record['detail']}" if record["detail"] else ""))
        if record["state"] == "offered":
            print(record["offer"])
        for attempt in record["attempts"]:
            print(f"  tried: {attempt}")
    return 1 if record["state"] == "failed" else 0


def _cmd_imggen_dashboard(args: argparse.Namespace, context) -> int:
    try:
        from ...media.imggen.studio import training_dashboard

        print(training_dashboard(args.run))
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc))
    return 0


def _cmd_imggen_merge(args: argparse.Namespace, context) -> int:
    try:
        from ...media.imggen.studio import merge_checkpoints

        out = merge_checkpoints(args.base, args.other,
                                alpha=args.alpha,
                                out_path=args.out or "")
        print(out)
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc))
    return 0


def _cmd_imggen_character(args: argparse.Namespace, context) -> int:
    try:
        from ...media.imggen.studio import character_sheet

        studio = _studio(args)
        paths = character_sheet(
            studio, args.anchor, args.poses, seed=args.seed,
            steps=args.steps)
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc))
    for p in paths:
        print(p)
    return 0


def _cmd_imggen_defer(args: argparse.Namespace, context) -> int:
    try:
        studio = _studio(args)
        kwargs: dict = {}
        for key in ("steps", "guidance", "seed", "batch", "ar",
                    "negative", "sampler"):
            value = getattr(args, key, None)
            if value is None or value == "":
                continue
            kwargs[{"guidance": "guidance_scale",
                    "ar": "aspect_ratio",
                    "negative": "negative_prompt"}.get(key, key)] = value
        for key in ("checkpoint", "device", "dtype", "quant"):
            value = getattr(args, key, "") or ""
            if value:
                kwargs[key] = value
        job = studio.defer_generate(
            args.prompt, save_to=getattr(args, "save_to", "") or None,
            **kwargs)
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc))
    print(f"deferred {job['id']}: {job['prompt']!r} — run it with "
          f"`nm imggen deferred run {job['id']}` "
          "(or `nm imggen deferred run` for all pending jobs)")
    return 0


def _cmd_imggen_deferred(args: argparse.Namespace, context) -> int:
    action = (getattr(args, "deferred_action", "") or "list").lower()
    if action not in ("list", "run", "cancel"):
        return _err(f"unknown deferred action {action!r} "
                    "(list|run|cancel)")
    try:
        studio = _studio(args)
        if action == "list":
            jobs = studio.deferred_jobs()
            if getattr(args, "json", False):
                print(json.dumps(jobs, indent=2, default=str))
                return 0
            if not jobs:
                print("no deferred image jobs.")
                return 0
            for job in jobs:
                line = (f"  {job['id']} [{job['status']}] "
                        f"{job['prompt']!r}")
                if job.get("attempts"):
                    line += f" (attempts {job['attempts']}"
                    if job.get("last_error"):
                        line += f"; last error: {job['last_error']}"
                    line += ")"
                if job.get("paths"):
                    line += f" -> {', '.join(job['paths'])}"
                print(line)
            return 0
        if action == "run":
            outcomes = studio.run_deferred(
                getattr(args, "job", "") or None)
            for job in outcomes:
                if job["status"] == "done":
                    print(f"{job['id']}: rendered -> "
                          f"{', '.join(job['paths'])}")
                else:
                    print(f"{job['id']}: still pending — "
                          f"{job.get('last_error') or 'not rendered'}")
            return 0
        job = getattr(args, "job", "") or ""
        if not job:
            return _err("deferred cancel needs a job id")
        studio.cancel_deferred(job)
        print(f"cancelled deferred job {job}")
        return 0
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc))


# Map action → handler for dispatch.py.
HANDLERS = {
    "generate": _cmd_imggen_generate,
    "img2img": _cmd_imggen_img2img,
    "inpaint": _cmd_imggen_inpaint,
    "outpaint": _cmd_imggen_outpaint,
    "upscale": _cmd_imggen_upscale,
    "train": _cmd_imggen_train,
    "lora-train": _cmd_imggen_lora_train,
    "checkpoints": _cmd_imggen_checkpoints,
    "masks": _cmd_imggen_masks,
    "dashboard": _cmd_imggen_dashboard,
    "merge": _cmd_imggen_merge,
    "character": _cmd_imggen_character,
    "defer": _cmd_imggen_defer,
    "deferred": _cmd_imggen_deferred,
}


def cmd_imggen(args: argparse.Namespace, context) -> int:
    handler = HANDLERS.get(args.imggen_action)
    if handler is None:
        return _err(f"unknown imggen action {args.imggen_action!r}")
    return handler(args, context)
