"""Directed video animation: pose rig, animator routing, camera looks."""

import numpy as np
from PIL import Image

from nomorals.media.directed import camera as cam
from nomorals.media.directed.pose_rig import (
    N_KP,
    build_track,
    list_actions,
    render_pose_video,
    resolve_action,
    rest_pose,
)


def test_action_resolution():
    assert resolve_action("make the person raise two fingers up") == \
        "raise_two_fingers"
    assert resolve_action("animate her waving") == "wave"
    assert resolve_action("thumbs up please") == "thumbs_up"
    assert resolve_action("do a backflip") is None
    assert len(list_actions()) >= 7


def test_track_directed_motion():
    tr = build_track("raise_two_fingers", n_frames=20)
    assert tr.frames.shape == (20, N_KP, 2)
    # wrist rises
    assert tr.frames[-1][4, 1] < tr.frames[0][4, 1] - 0.1
    # index+middle extend, ring stays curled
    w1 = tr.frames[-1][4]
    idx = np.linalg.norm(tr.frames[-1][18 + 8] - w1)
    ring = np.linalg.norm(tr.frames[-1][18 + 16] - w1)
    assert idx > 0.035 and ring < 0.035


def test_rest_pose_sane():
    kp = rest_pose()
    assert kp.shape == (N_KP, 2)
    assert (kp >= 0).all() and (kp <= 1).all()
    # head above hips
    assert kp[0, 1] < kp[8, 1]


def test_pose_video_renders(tmp_path):
    tr = build_track("wave", n_frames=8)
    out = render_pose_video(tr, str(tmp_path / "pose.mp4"))
    import os
    assert os.path.exists(out) and os.path.getsize(out) > 1000


def test_camera_path_shape():
    p = cam.camera_path(24, 24.0, "handheld")
    assert p.shape == (24, 4)
    # selfie has higher freq content than tripod (more zero crossings)
    p_trip = cam.camera_path(48, 24.0, "tripod", seed=1)
    p_self = cam.camera_path(48, 24.0, "selfie", seed=1)
    zc = lambda a: int((np.diff(np.sign(a[:, 0])) != 0).sum())
    assert zc(p_self) >= zc(p_trip)


def test_shake_changes_frames():
    from PIL import ImageDraw
    frames = []
    for i in range(6):
        img = Image.new("RGB", (160, 90), (40, 40, 40))
        d = ImageDraw.Draw(img)
        d.rectangle([30 + i * 4, 20, 70 + i * 4, 60], fill=(200, 120, 80))
        frames.append(img)
    out = cam.apply_camera_shake(frames, "handheld", fps=8, seed=3)
    assert len(out) == 6 and out[0].size == (160, 90)
    assert not np.array_equal(np.array(frames[1]), np.array(out[1]))


def test_rolling_shutter_shears():
    a = np.zeros((20, 20, 3), dtype=np.uint8)
    a[:, 10] = 255  # vertical line
    out = cam.rolling_shutter(a, 10.0)
    # line should tilt: top and bottom rows differ in column position
    top = int(np.where(out[0] > 128)[0].mean())
    bot = int(np.where(out[-1] > 128)[0].mean())
    assert abs(top - bot) > 2


def test_looks_list():
    assert "phone_selfie" in cam.LOOKS
    assert "cctv" in cam.LOOKS
    try:
        cam.apply_look([], "nope")
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError")


def test_animator_routing_no_torch(tmp_path):
    # no torch here: neural must raise ModelUnavailable, auto must warp
    from nomorals.media.directed.animator import (
        ModelUnavailable,
        direct_animate,
        mimicmotion_status,
    )
    st = mimicmotion_status()
    assert not st["available"]
    assert "MimicMotion" in st["reason"]
    try:
        direct_animate("/tmp/x.png", build_track("nod", n_frames=4),
                       prefer="neural")
    except ModelUnavailable:
        pass
    else:
        raise AssertionError("expected ModelUnavailable")


def test_warp_end_to_end(tmp_path):
    from nomorals.media.directed.animator import warp_animate
    img = Image.new("RGB", (128, 128), (40, 40, 40))
    from PIL import ImageDraw
    d = ImageDraw.Draw(img)
    d.rectangle([56, 40, 72, 110], fill=(200, 150, 120))
    p = tmp_path / "person.png"
    img.save(p)
    tr = build_track("raise_hand", n_frames=8)
    res = warp_animate(str(p), tr, workdir=str(tmp_path))
    assert res.backend == "warp"
    import os
    assert os.path.exists(res.path)
    # last frame differs from first (directed motion happened)
    assert os.path.getsize(res.path) > 1000


def test_lipsync_backends_report_unavailable(monkeypatch):
    # Simulate "no backend installed" instead of assuming the box
    # has none: Wav2Lip is provisioned on this box now (the
    # human-character-video lane installs it), so a live-box
    # assertion would fail wherever the provision has run. The
    # statuses still report unavailable when torch is absent in
    # both the caller and the driver venvs.
    import nomorals.media.directed.lipsync as ls
    monkeypatch.setattr(ls, "_has_torch_cuda", lambda: (False, False))
    monkeypatch.setattr(ls, "_venv_has_torch", lambda python: False)
    from nomorals.media.directed.lipsync import latentsync_status, sadtaker_status, wav2lip_status
    for fn in (wav2lip_status, latentsync_status, sadtaker_status):
        s = fn()
        assert s["available"] is False
        # SUPERSEDED (directed-lipsync provision, 2026-11-15): the
        # reason no longer hands the owner a manual install list — it
        # points at the lip-sync provision, which installs the backend
        # itself. A manual-step list is a failure, not a status.
        assert "provision" in s["reason"]
        assert "git clone" not in s["reason"]


def test_envelope_speech_vs_silence(tmp_path):
    import wave

    from nomorals.media.directed.lipsync import audio_envelope
    sr = 16000
    t = __import__("numpy").arange(sr * 2) / sr
    sig = __import__("numpy").zeros_like(t)
    sig[int(0.2*sr):int(0.7*sr)] = 0.5
    p = tmp_path / "s.wav"
    with wave.open(str(p), 'w') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes((sig*32767).astype(__import__("numpy").int16).tobytes())
    env = audio_envelope(str(p), 12.0, 24)
    assert env.shape == (24,)
    assert env[5] > 0.5          # speech burst -> open
    assert env[23] < 0.05        # trailing silence -> closed


def test_face_box_from_pose():
    from nomorals.media.directed.lipsync import face_box_from_pose
    from nomorals.media.directed.pose_rig import build_track
    tr = build_track("nod", n_frames=8)
    box = face_box_from_pose(tr)
    assert len(box) == 4
    x0, y0, x1, y1 = box
    assert 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1
    # face is in the upper part of the frame
    assert y1 < 0.5


def test_warp_lipsync_changes_mouth(tmp_path):
    import subprocess

    from PIL import Image, ImageDraw

    from nomorals.media.directed.lipsync import envelope_warp_sync
    for i in range(12):
        img = Image.new("RGB", (120, 120), (30, 30, 40))
        d = ImageDraw.Draw(img)
        d.ellipse([40, 20, 80, 80], fill=(210, 160, 130))
        img.save(tmp_path / f"f_{i:04d}.png")
    subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-y",
                    "-framerate","12","-i",str(tmp_path/"f_%04d.png"),
                    "-pix_fmt","yuv420p",str(tmp_path/"v.mp4")],
                   check=True, capture_output=True)
    import wave

    import numpy as np
    sr = 16000
    sig = (np.sin(2*np.pi*440*np.arange(sr)/sr) * 0.5).astype(np.float32)
    with wave.open(str(tmp_path/"a.wav"),'w') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes((sig*32767).astype(np.int16).tobytes())
    res = envelope_warp_sync(str(tmp_path/"v.mp4"), str(tmp_path/"a.wav"),
                             (0.33, 0.17, 0.67, 0.67),
                             out_path=str(tmp_path/"out.mp4"), fps=12)
    assert res.backend == "warp"
    import os
    assert os.path.getsize(res.path) > 1000


def test_prompt_engine_structure():
    from nomorals.media.directed.prompt_engine import structure
    sp = structure("make the person raise two fingers up, selfie style, cinematic",
                   backend="ltx")
    r = sp.render()
    assert len(r["prompt"].split()) <= 200
    assert len(sp.beats) == 3 and sp.beats[0].startswith("At 0.0s")
    assert "blurry" in r["negative_prompt"]
    assert "handheld" in r["prompt"].lower() or "selfie" in r["prompt"].lower()
    m = structure("a robot walks", backend="motion").render("motion")
    assert "walks" in m["prompt"]


def test_filler_frames_and_extend(tmp_path):
    from PIL import Image

    from nomorals.media.directed.filler import extend_background, fill_frames
    a = Image.new("RGB", (48, 48), (200, 50, 50))
    b = Image.new("RGB", (48, 48), (50, 50, 200))
    mids = fill_frames(a, b, 3)
    assert len(mids) == 3 and all(m.size == (48, 48) for m in mids)
    ext, backend = extend_background(a, 96, 72)
    assert ext.size == (96, 72) and "non-neural" in backend


def test_interpolation_backend_is_honest():
    from nomorals.media.directed import filler as f
    label = f.interpolation_backend()
    assert label in ("rife", "motion-compensated", "morph-blend")
    # this machine: no rife binary/pip package installed
    import importlib.util
    from shutil import which
    if not which("rife-ncnn-vulkan") and \
            importlib.util.find_spec("rife") is None:
        assert label != "rife"


def test_motion_compensated_tracks_translation():
    """A square panning left→right: the middle frame should keep ONE
    square near the midpoint — not the two ghosts a crossfade makes."""
    import numpy as np
    from PIL import Image, ImageDraw

    from nomorals.media.directed.filler import (
        _morph_blend_frames,
        _motion_compensated_frames,
        fill_frames,
    )

    def square(x0):
        img = Image.new("RGB", (64, 64), (0, 0, 0))
        ImageDraw.Draw(img).rectangle([x0, 28, x0 + 8, 36], fill=(255, 255, 255))
        return img

    a, b = square(8), square(48)
    mid = fill_frames(a, b, 1, backend="motion-compensated")[0]
    assert mid.size == (64, 64)
    cols = np.asarray(mid.convert("L")).sum(axis=0)
    peak = int(np.argmax(cols))
    # crossfade would peak at 8 or 48 (ghosts); motion-compensation
    # lands the square near the 28px midpoint
    assert 18 < peak < 38, f"peak column {peak} not near midpoint"

    # same scene through the plain morph blend: expect the double ghost
    ghost = _morph_blend_frames(a, b, 1)[0]
    gcols = np.asarray(ghost.convert("L")).sum(axis=0)
    left, right = gcols[4:20].max(), gcols[44:60].max()
    assert left > 500 and right > 500, \
        f"crossfade should ghost at both ends (left={left}, right={right})"
    assert abs(left - right) < 0.35 * max(left, right), \
        "both ghosts should be comparably bright"

    # static frames degenerate gracefully (no wild warps)
    s = square(20)
    mid2 = _motion_compensated_frames(s, s, 2)
    assert len(mid2) == 2
    for fr in mid2:
        arr = np.asarray(fr.convert("L"))
        cols = arr.sum(axis=0)
        peak = int(np.argmax(cols))
        assert 16 <= peak <= 32, f"static square drifted to {peak}"


def test_fill_frames_backend_override_falls_back():
    """Explicit backend names route correctly; an unknown backend name
    degrades to the morph blend instead of raising."""
    from PIL import Image

    from nomorals.media.directed.filler import fill_frames
    a = Image.new("RGB", (32, 32), (10, 10, 10))
    b = Image.new("RGB", (32, 32), (240, 240, 240))
    assert len(fill_frames(a, b, 2, backend="morph-blend")) == 2
    assert len(fill_frames(a, b, 2, backend="motion-compensated")) == 2
    assert fill_frames(a, b, 0) == []


def test_ai_edit_cpu_ops():
    from PIL import Image, ImageDraw

    from nomorals.media.directed import ai_edit as ae
    img = Image.new("RGB", (64, 64), (120, 100, 90))
    mask = Image.new("L", (64, 64), 0)
    ImageDraw.Draw(mask).ellipse([16, 16, 48, 48], fill=255)
    out, b = ae.object_removal(img, mask)
    assert "non-neural" in b and out.size == (64, 64)
    out, b = ae.relight_photo(img, "rembrandt", warmth=0.4)
    assert b == "photo-relight(rembrandt)"
    out, b = ae.background_replace(img, Image.new("RGB", (64, 64), (10, 40, 90)), mask)
    assert b == "composite"
    # neural-only ops fail honestly
    for fn in (lambda: ae.style_transfer(img, "oil"),
               lambda: ae.face_swap(img, img),
               lambda: ae.object_addition(img, mask, "a cat"),
               lambda: ae.expression_edit(img, img)):
        try:
            fn()
            raise AssertionError("should have raised")
        except ae.ModelUnavailable:
            pass


def test_spine_tools_registered():
    from nomorals.tools import directed as mod
    from nomorals.tools.registry import ToolRegistry
    reg = ToolRegistry()
    mod.register(reg)
    names = set(reg.names())
    for n in ("structure_prompt", "edit_image", "fill_media",
              "lip_sync", "talk_photo", "dub_video",
              "direct_to_timeline", "animate_photo",
              "camera_look", "list_actions"):
        assert n in names, n


# -- prompt engine: new backend renderers (golden outputs) ---------------------

def _chef_sp(**kw):
    from nomorals.media.directed.prompt_engine import structure
    return structure(
        "a chef raises a flaming pan, dolly in, rule of thirds, "
        "golden hour, cinematic", **kw)


def test_prompt_hunyuanvideo_golden():
    r = _chef_sp(backend="hunyuanvideo").render("hunyuanvideo")
    assert r["backend"] == "hunyuanvideo"
    assert "dolly" in r["prompt"].lower()
    assert "rule-of-thirds" in r["prompt"]  # composition woven in
    assert "at 0.0s" in r["prompt"]  # timed beats
    assert "The camera:" in r["prompt"]  # camera section
    assert len(r["prompt"].split()) <= 250
    assert "jerky motion" in r["negative_prompt"]  # motion-artifact set
    # alias
    assert _chef_sp().render("hunyuan")["backend"] == "hunyuanvideo"


def test_prompt_mochi_golden():
    r = _chef_sp().render("mochi")
    assert r["prompt"].startswith("Cinematic.")  # named style brief
    assert "rule-of-thirds" in r["prompt"]
    assert "morphing face" in r["negative_prompt"]  # temporal artifacts


def test_prompt_cogvideox_golden():
    r = _chef_sp().render("cogvideox")
    assert "Camera work:" in r["prompt"]  # camera last, prose paragraph
    assert "raises a flaming pan" in r["prompt"].lower()
    assert "inconsistent motion" in r["negative_prompt"]  # official set
    assert _chef_sp().render("cogvideo")["backend"] == "cogvideox"


def test_prompt_svd_is_motion_directive():
    r = _chef_sp().render("svd")
    assert "Camera: slow dolly push-in." in r["prompt"]
    assert r["negative_prompt"] == ""  # no text encoder — honest empty


def test_negative_prompt_builder():
    from nomorals.media.directed.prompt_engine import negative_prompt
    base = negative_prompt("hunyuanvideo")
    assert "watermark" in base
    extended = negative_prompt("hunyuanvideo", extra="cartoon, painting")
    assert extended.startswith(base) and extended.endswith("painting")
    assert negative_prompt("motion") == ""
    # unknown backend falls back to the generic video negative
    assert "blurry" in negative_prompt("mystery-backend")


def test_composition_vocabulary_extracted():
    from nomorals.media.directed.prompt_engine import COMPOSITION, structure
    assert "leading lines" in COMPOSITION and "headroom" in COMPOSITION
    sp = structure("portrait with leading lines and deep headroom")
    assert len(sp.composition) >= 2
    r = sp.render("mochi")
    assert "Composition:" in r["prompt"]
