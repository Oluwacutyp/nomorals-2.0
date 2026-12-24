"""Directed video animation tools — plain-language access to the spine.

- animate_photo: "make the person raise two fingers, selfie style" just works.
- camera_look: apply a camera look to any footage.
- list_actions: the directed action vocabulary.
"""

from __future__ import annotations

from typing import Any

from ..core.logging_setup import get_logger

_log = get_logger(__name__)


def register(registry: Any) -> None:
    from ..core.policy import Capability

    context = registry.context

    def _suggest(prompt: str) -> str:
        """Brain as SuggestFn for motion direction."""
        from ..llm.base import Message, SamplingParams
        from ..llm.brain import brain_for
        try:
            resp = brain_for(context).chat(
                [Message.user(prompt)],
                SamplingParams(temperature=0.7, max_tokens=2500),
                task_kind="creative")
            return (resp.text or "").strip()
        except Exception as exc:
            _log.debug("directed._suggest failed", exc_info=True)
            return ""

    @registry.register(
        "animate_photo",
        description=(
            "Animate a still photo with a DIRECTED action. ('make the person "
            "in this photo raise two fingers', 'animate her shadow boxing', "
            "'make him do a backflip', 'collapse crying'). ANY describable "
            "human action works — the brain directs the motion, not a fixed "
            "list. Optional camera look: phone_selfie, phone, handheld, "
            "cctv, dashcam, cinema. Optional voice: say=<words> + voice=<a "
            "catalogue voice> makes the person speak the words on camera "
            "(animate -> lip-sync -> voice, one video back). backend: auto "
            "(stableanimator -> mimicmotion -> warp by profile) | "
            "stableanimator | mimicmotion | warp. Returns the video path."
        ),
        capability=Capability.MEDIA,
    )
    def animate_photo(image: str, action: str, *, camera: str = "",
                      duration_s: float = 4.0,
                      workdir: str | None = None,
                      say: str = "", voice: str = "",
                      backend: str = "auto") -> dict[str, Any]:
        try:
            from ..media.directed.animator import direct_animate
            from ..media.directed.motion_score import generate_track
        except ImportError as exc:
            return {"ok": False,
                    "error": f"directed animation unavailable: {exc}"}
        if bool(say) != bool(voice):
            return {"ok": False,
                    "error": "speaking needs both say=<words> and "
                             "voice=<a catalogue voice>"}
        if backend not in ("auto", "neural", "stableanimator",
                           "mimicmotion", "warp"):
            return {"ok": False,
                    "error": f"unknown backend {backend!r} — auto | "
                             "stableanimator | mimicmotion | warp"}
        n_frames = max(8, int(duration_s * 10))
        try:
            track, meta = generate_track(
                action, suggest=_suggest, n_frames=n_frames, fps=10.0)
        except (ValueError, RuntimeError, ImportError) as exc:
            return {"ok": False, "error": str(exc)}
        try:
            if say and voice:
                from ..media.directed.animator import animate_and_speak
                chain = animate_and_speak(
                    image, track, say, voice, workdir=workdir,
                    prefer=backend)
                path, backend_name = chain.path, chain.animate_backend
                note = chain.note
                extra = {"lipsync_backend": chain.lipsync_backend,
                         "voice": chain.voice}
            else:
                res = direct_animate(image, track, workdir=workdir,
                                     prefer=backend)
                path, backend_name, note = res.path, res.backend, res.note
                extra = {}
        except Exception as exc:  # noqa: BLE001 - includes ImportError
            # and ModelUnavailable (both surface as an honest error);
            # the say path can also raise KeyError (unknown voice) or a
            # TTS failure — those surface the same way, never crash.
            return {"ok": False, "error": str(exc)}
        if meta.get("notes"):
            note += " | direction notes: " + "; ".join(meta["notes"][:3])
        if camera:
            try:
                from ..media.directed.camera import LOOKS, camera_look_video
            except ImportError as exc:
                return {"ok": False,
                        "error": f"camera looks unavailable: {exc}"}
            if camera not in LOOKS:
                return {"ok": False,
                        "error": f"unknown camera look {camera!r}",
                        "looks": LOOKS}
            import os
            styled = os.path.splitext(path)[0] + f"_{camera}.mp4"
            path = camera_look_video(path, camera, styled, fps=10)
            note += f" + {camera} look"
        return {"ok": True, "path": path, "backend": backend_name,
                "action": meta.get("action", action),
                "source": meta.get("source", "?"), "note": note, **extra}

    @registry.register(
        "camera_look",
        description=(
            "Apply a camera look to any video file. ('make this look shot "
            "on a phone', 'cctv footage style', 'cinema look'). Looks: "
            "phone_selfie (front-cam selfie video), phone, handheld, cctv, "
            "dashcam, cinema, tripod. Real post-process, works on generated "
            "or real footage."
        ),
        capability=Capability.MEDIA,
    )
    def camera_look(video: str, look: str, *,
                    out_path: str = "") -> dict[str, Any]:
        try:
            from ..media.directed.camera import LOOKS, camera_look_video
        except ImportError as exc:
            return {"ok": False,
                    "error": f"camera looks unavailable: {exc}"}
        if look not in LOOKS:
            return {"ok": False, "error": f"unknown look {look!r}",
                    "looks": LOOKS}
        import os
        out = out_path or os.path.splitext(video)[0] + f"_{look}.mp4"
        try:
            path = camera_look_video(video, look, out)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "path": path, "look": look}

    @registry.register(
        "list_actions",
        description=("List example directed-animation actions ('what can you "
                     "make the person do'). Any describable human action "
                     "works — these are fast offline presets, not the limit."),
        capability=Capability.MEDIA,
    )
    def list_actions() -> dict[str, Any]:
        try:
            from ..media.directed.pose_rig import list_actions as _la
        except ImportError as exc:
            return {"ok": False,
                    "error": f"directed actions unavailable: {exc}"}
        return {"ok": True, "preset_examples": _la(),
                "note": "presets are instant and offline; describe ANY "
                        "action and the brain directs it"}

    @registry.register(
        "structure_prompt",
        description=(
            "Run a plain description through the prompt engine -> "
            "model-optimized structured prompt (action-first, time-stamped "
            "beats, camera specs, lighting, physical details, negatives). "
            "('make this prompt hit harder for LTX'). backend: ltx | wan "
            "| motion | image."
        ),
        capability=Capability.MEDIA,
    )
    def structure_prompt(plain: str, *, backend: str = "ltx",
                         duration_s: float = 5.0) -> dict[str, Any]:
        from ..media.directed.prompt_engine import structure
        try:
            sp = structure(plain, backend=backend, duration_s=duration_s)
            r = sp.render(backend)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "prompt": r["prompt"],
                "negative_prompt": r["negative_prompt"],
                "beats": sp.beats, "backend": r["backend"]}

    @registry.register(
        "edit_image",
        description=(
            "AI image editing arsenal, one op at a time. op: inpaint | "
            "outpaint | style | faceswap | bgreplace | remove | add | "
            "relight | expression. ('remove the trash can from this photo', "
            "'swap this face onto that photo', 'relight this portrait "
            "rembrandt style'). mask_path marks the region (white = edit) "
            "for inpaint/remove/add. expression takes expression= "
            "(smile|grin|laugh|frown|sad|surprise|anger|disgust) or "
            "source_path (a reference face, read via FaceMesh when "
            "MediaPipe is installed), plus optional face_box= "
            "'x0,y0,x1,y1'; without torch it runs the parametric CPU "
            "warp, labelled param-expression(...). Honest backend labels; "
            "neural ops raise a clear error when the model isn't installed."
        ),
        capability=Capability.MEDIA,
    )
    def edit_image(image: str, op: str, *,
                   mask_path: str = "",
                   prompt: str = "",
                   source_path: str = "",
                   bg_path: str = "",
                   direction: str = "left",
                   warmth: float = 0.0,
                   width: int = 0, height: int = 0,
                   expression: str = "",
                   face_box: str = "") -> dict[str, Any]:
        try:
            from PIL import Image as _I

            from ..media.directed import ai_edit as _ae
            img = _I.open(image).convert("RGB")
            mask = _I.open(mask_path).convert("L") if mask_path else None
            o = (op or "").lower().strip()
            if o == "inpaint":
                if mask is None:
                    return {"ok": False, "error":
                            "inpaint needs mask_path (white = fill region)"}
                out, backend = _ae.inpaint(img, mask, prompt)
            elif o == "outpaint":
                out, backend = _ae.outpaint(img, width or img.width * 2,
                                            height or img.height,
                                            prompt=prompt)
            elif o == "style":
                out, backend = _ae.style_transfer(img, prompt)
            elif o == "faceswap":
                if not source_path:
                    return {"ok": False, "error":
                            "faceswap needs source_path (the face to use)"}
                out, backend = _ae.face_swap(_I.open(source_path), img)
            elif o == "bgreplace":
                if not bg_path or mask is None:
                    return {"ok": False, "error":
                            "bgreplace needs bg_path + mask_path"}
                out, backend = _ae.background_replace(
                    img, _I.open(bg_path), mask)
            elif o == "remove":
                if mask is None:
                    return {"ok": False, "error":
                            "remove needs mask_path (white = object)"}
                out, backend = _ae.object_removal(img, mask, prompt=prompt)
            elif o == "add":
                if mask is None or not prompt:
                    return {"ok": False, "error":
                            "add needs mask_path + prompt (what to add)"}
                out, backend = _ae.object_addition(img, mask, prompt)
            elif o == "relight":
                out, backend = _ae.relight_photo(img, direction, warmth)
            elif o == "expression":
                if not source_path and not expression:
                    return {"ok": False, "error":
                            "expression needs source_path (expression ref "
                            "image) or expression= "
                            "(smile|grin|laugh|frown|sad|surprise|anger|"
                            "disgust)"}
                box = None
                if face_box:
                    try:
                        parts = [float(v) for v in str(face_box).split(",")]
                        if len(parts) != 4:
                            raise ValueError("need four numbers")
                        box = tuple(parts)
                    except ValueError:
                        return {"ok": False, "error":
                                "face_box must be 'x0,y0,x1,y1' "
                                "(normalized 0..1 or pixels)"}
                source = _I.open(source_path) if source_path else None
                out, backend = _ae.expression_edit(
                    img, source, expression=expression or None,
                    face_box=box)
            else:
                return {"ok": False, "error":
                        f"unknown op {op!r}"}
            import tempfile as _t
            from pathlib import Path as _P
            out_path = str(_P(_t.mkdtemp(prefix="edit_")) / f"{o}.png")
            out.save(out_path)
        except Exception as exc:  # noqa: BLE001 - includes ImportError
            # and ModelUnavailable (both surface as an honest error)
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "path": out_path, "op": o,
                "backend": backend}

    @registry.register(
        "fill_media",
        description=(
            "img2img filler: synthesize in-between frames (fill_frames), "
            "extend an image's background (extend_bg), or repair a dropped "
            "video segment (fill_gap). ('fill the gap between 2s and 4s', "
            "'make this photo wider')."
        ),
        capability=Capability.MEDIA,
    )
    def fill_media(kind: str, *, image: str = "", video: str = "",
                   t0: float = 0.0, t1: float = 0.0,
                   width: int = 0, height: int = 0,
                   prompt: str = "") -> dict[str, Any]:
        try:
            from ..media.directed import filler as _f
            k = (kind or "").lower().strip()
            if k == "extend_bg":
                from PIL import Image as _I
                out, backend = _f.extend_background(
                    _I.open(image).convert("RGB"), width, height,
                    prompt=prompt)
                import tempfile as _t
                from pathlib import Path as _P
                p = str(_P(_t.mkdtemp(prefix="fill_")) / "extended.png")
                out.save(p)
                return {"ok": True, "path": p, "backend": backend}
            if k == "fill_gap":
                p = _f.fill_video_gap(video, t0, t1)
                return {"ok": True, "path": p,
                        "backend": _f.interpolation_backend()}
            return {"ok": False, "error": f"unknown kind {kind!r}"}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}

    @registry.register(
        "direct_to_timeline",
        description=("Drop a directed-animation clip into an edit timeline "
                     "file (grading/cutting like any footage)."),
        capability=Capability.MEDIA,
    )
    def direct_to_timeline(shot_path: str, timeline_path: str, *,
                           at: int = -1) -> dict[str, Any]:
        try:
            from ..media.genedit import GenShot, shot_to_timeline
            shot = GenShot(path=shot_path, mode="directed",
                           backend="directed")
            path = shot_to_timeline(shot, timeline_path, at=at)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "timeline": path}

    # ── lip sync ─────────────────────────────────────────────────────

    @registry.register(
        "lip_sync",
        description=(
            "Lip-sync a video to new audio — the subject's lips move in "
            "sync with the audio. ('sync this video to the new voiceover', "
            "'make her lips match this audio'). Neural when a GPU backend "
            "is installed (Wav2Lip/LatentSync), honest CPU envelope warp "
            "otherwise. face_box is (x0,y0,x1,y1) normalized; omit it and "
            "the tool estimates from the pose track when animating, or "
            "asks."
        ),
        capability=Capability.MEDIA,
    )
    def lip_sync(video: str, audio: str, *,
                 face_box: list[float] | None = None,
                 prefer: str = "auto") -> dict[str, Any]:
        try:
            from ..media.directed.lipsync import ModelUnavailable
            from ..media.directed.lipsync import lip_sync as _ls
            res = _ls(video, audio,
                      face_box=tuple(face_box) if face_box else None,
                      prefer=prefer)
        except Exception as exc:  # noqa: BLE001 - includes ImportError
            # and ModelUnavailable (both surface as an honest error)
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "path": res.path, "backend": res.backend,
                "note": res.note}

    @registry.register(
        "lip_sync_provision",
        description=(
            "Install the lip-sync backends on this box (LatentSync, "
            "Wav2Lip, SadTalker) — Devon installs them herself: clone + "
            "deps + checkpoints, no setup from you. ('install the "
            "lip-sync models', 'set up lip sync'). LatentSync needs a "
            "GPU host (18GB+ VRAM); Wav2Lip runs on CPU; SadTalker needs "
            "a GPU (4GB+ VRAM). Use 'status' to see what is installed now."
        ),
        capability=Capability.MEDIA,
        # Per-action narrowing: status only reports what is
        # installed; installing keeps the media.gen maximum.
        action_capabilities={"status": Capability.FS_READ},
    )
    def lip_sync_provision(rest: str = "",
                           action: str = "") -> dict[str, Any]:
        # action= is the sibling tools' verb slot; rest= is the
        # historical free-text slot. Either names the verb, and
        # capability_for() judges the action= value (wave-47).
        if action and not rest:
            rest = action
        from ..media.directed.lipsync import (
            BACKENDS,
            latentsync_status,
            provision_backends,
            provision_report_text,
            sadtaker_status,
            wav2lip_status,
        )
        args = (rest or "").strip().lower().split()
        if args and args[0] == "status":
            lines = ["🎬 lip-sync backends — installed now:"]
            for name, fn in (("latentsync", latentsync_status),
                             ("wav2lip", wav2lip_status),
                             ("sadtaker", sadtaker_status)):
                info = fn()
                state = ("installed" if info.get("available")
                         else "not installed")
                lines.append(f"• {name}: {state} — {info.get('reason', '')}")
            lines.append("run lip_sync_provision [latentsync|wav2lip|"
                         "sadtaker|all] to install.")
            return {"ok": True, "report": "\n".join(lines)}
        wanted = (list(BACKENDS) if not args or args[0] == "all"
                  else [a for a in args if a in BACKENDS])
        if not wanted:
            return {"ok": False,
                    "error": "which backend? lip_sync_provision "
                             "[latentsync|wav2lip|sadtaker|all|status]"}
        result = provision_backends(wanted)
        return {"ok": result["ok"], "report": provision_report_text(result)}

    @registry.register(
        "direct_action",
        description=(
            "Direct ANY action into a motion score without rendering "
            "('show me how you'd direct a backflip'). Returns the phase "
            "breakdown the brain choreographed, plus any plausibility "
            "notes. Inspect before animating."
        ),
        capability=Capability.MEDIA,
    )
    def direct_action(action: str) -> dict[str, Any]:
        try:
            from ..media.directed.motion_score import generate_motion_score
            from ..media.directed.pose_rig import resolve_action
        except ImportError as exc:
            return {"ok": False,
                    "error": f"directed actions unavailable: {exc}"}
        if resolve_action(action) is not None:
            return {"ok": True, "source": "preset",
                    "note": "preset action — parametric, instant, offline"}
        try:
            score = generate_motion_score(action, _suggest)
        except (ValueError, RuntimeError, ImportError) as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "source": "generated", "score": score}

    @registry.register(
        "talk_photo",
        description=(
            "Animate a still photo into a talking head from audio. "
            "('make this photo speak this audio'). SadTalker backend: full "
            "head motion + lip movement. Needs GPU + SadTalker install; "
            "honest error otherwise."
        ),
        capability=Capability.MEDIA,
    )
    def talk_photo(image: str, audio: str) -> dict[str, Any]:
        try:
            from ..media.directed.lipsync import ModelUnavailable, sadtaker_animate
            res = sadtaker_animate(image, audio)
        except Exception as exc:  # noqa: BLE001 - includes ImportError
            # and ModelUnavailable (both surface as an honest error)
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "path": res.path, "backend": res.backend,
                "note": res.note}

    @registry.register(
        "character_video",
        description=(
            "Make a character speak on camera — the human-character "
            "video chain. ('make Ana say hello', 'have Devon introduce "
            "herself'). character: a name from the character store, a "
            "Character, or a dict (name/voice_name/rvc_model/face_ref). "
            "script: the words the character speaks. face: a photo or "
            "video of the character (defaults to the character's "
            "face_ref). voice: a catalogue voice (defaults to the "
            "character's voice). diffusion: auto (Wan, then LTX) | wan "
            "| ltx | none — a diffusion establishing clip renders when "
            "a GPU backend is available and is refused honestly "
            "otherwise; the talking head still delivers. realism: auto "
            "| space | none — the full-frame realistic render on free "
            "GPU Spaces (Wan motion + LatentSync lip-sync); when no "
            "free GPU answers it refuses honestly and the CPU talking "
            "head delivers as the fallback. Returns the "
            "MP4 path, the backends that actually rendered, and the "
            "honest note."
        ),
        capability=Capability.MEDIA,
    )
    def character_video(character: str, script: str, *, face: str = "",
                        voice: str = "", diffusion: str = "auto",
                        diffusion_prompt: str = "",
                        realism: str = "auto",
                        workdir: str | None = None) -> dict[str, Any]:
        # lazy import (the directed tools import their organs inside
        # the function, at the top of the body — isort flags a
        # try-nested import block).
        from ..media.directed.character_chain import character_video as _chain
        try:
            res = _chain(character, script, face=face, voice=voice,
                         diffusion=diffusion,
                         diffusion_prompt=diffusion_prompt,
                         realism=realism,
                         workdir=workdir)
        except Exception as exc:  # noqa: BLE001 - includes ImportError
            # and ModelUnavailable (both surface as an honest error);
            # a missing character/face/script surfaces the same way.
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "path": res.path,
                "backend": res.lipsync_backend,
                "voice": res.voice,
                "voice_backend": res.voice_backend,
                "rvc_applied": res.rvc_applied,
                "diffusion_backend": res.diffusion_backend,
                "diffusion_refused": res.diffusion_refused,
                "realistic": res.realistic,
                "realism_backend": res.realism_backend,
                "realism_refused": res.realism_refused,
                "duration_s": res.duration_s, "note": res.note}

    @registry.register(
        "dub_video",
        description=(
            "Dub a video: translated text is spoken in a catalogue voice, "
            "then lip-synced to the footage. ('dub this video into Yoruba "
            "with my voice'). Pass the already-translated text — the brain "
            "translates, this tool voices + syncs + muxes."
        ),
        capability=Capability.MEDIA,
    )
    def dub_video(video: str, translated_text: str, voice: str, *,
                  face_box: list[float] | None = None,
                  prefer: str = "auto") -> dict[str, Any]:
        try:
            from ..media.directed.lipsync import ModelUnavailable
            from ..media.directed.lipsync import dub_video as _dub
            res = _dub(video, translated_text, voice,
                       face_box=tuple(face_box) if face_box else None,
                       prefer=prefer)
        except Exception as exc:  # noqa: BLE001 - includes ImportError
            # and ModelUnavailable (both surface as an honest error)
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "path": res.path, "backend": res.backend,
                "note": res.note}

    @registry.register(
        "directed_critique",
        description=(
            "Render-critique dream loop for directed motion: render the "
            "pose track, measure it against the motion score, adjust, "
            "re-render until it passes or the pass budget is spent. "
            "action=loop (description= free-text action, brain directs; "
            "or score_json= motion score dict) | history (recent "
            "critique journal) | status. CPU PIL+ffmpeg, no GPU."
        ),
        capability=Capability.MEDIA,
    )
    def directed_critique(action: str = "status", description: str = "",
                          score_json: str = "",
                          max_iterations: int = 3) -> dict[str, Any]:
        from ..media.directed import render_critique as rc

        act = (action or "status").strip().lower()
        if act == "history":
            return {"ok": True, "count": rc.critique_count(),
                    "recent": rc.recent_critiques(),
                    "reply": rc.format_critiques()}
        if act == "status":
            return {"ok": True, "critiques_recorded": rc.critique_count(),
                    "renderer": "pose (PIL+ffmpeg skeleton)"}
        if act != "loop":
            return {"ok": False,
                    "error": f"unknown directed_critique action {action!r}"}
        score = None
        if score_json.strip():
            import json as _json

            try:
                score = _json.loads(score_json)
            except ValueError as exc:
                return {"ok": False, "error": f"score_json: {exc}"}
        return rc.critique_loop(
            score=score, description=description or None,
            suggest=_suggest if description else None,
            max_iterations=max_iterations)

    @registry.register(
        "directed_staged_set",
        description=(
            "Stage a real-room set from a master still: blocking scene, "
            "real PBR material graphs, painted texture plates, staged "
            "frame PNG + record JSON. action=build (image= master still, "
            "workdir=) | reference (the set reference text). Refuses "
            "loudly on a missing still — never stages from nothing."
        ),
        capability=Capability.MEDIA,
    )
    def directed_staged_set(action: str = "build", image: str = "",
                            workdir: str = "") -> dict[str, Any]:
        from ..media.directed import staged_set as ss

        act = (action or "build").strip().lower()
        if act == "reference":
            return {"ok": True, "reference": ss.set_reference_text()}
        if act != "build":
            return {"ok": False,
                    "error": f"unknown directed_staged_set action {action!r}"}
        try:
            staged = ss.build_realroom_set(
                image, workdir=workdir or None)
        except Exception as exc:  # noqa: BLE001 — named refusal
            return {"ok": False, "error": str(exc)}
        return {"ok": True, **staged.to_dict()}
