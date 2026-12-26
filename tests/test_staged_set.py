"""Staged-set tests (all-crafts build #3) — failing-first: every
check below fails on the tree WITHOUT nomorals/media/directed/
staged_set.py (ImportError), and passes with it. The set is the
195 room: one location, one costume, one bottle, one static camera
across all ten beats — the run-8 failures (dress change, furniture
swap, the turn) are what the set pins down.
"""

import hashlib
import json
import os
import sys

import pytest
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from nomorals.media.directed.staged_set import (
    SET_BOTTLE,
    SET_COSTUME,
    SET_LOCATION,
    StagedSetError,
    build_realroom_set,
    generation_inputs,
    grade_frame,
    grade_frames,
    set_reference_text,
    stage_for_realroom,
)


@pytest.fixture(scope="module")
def master(tmp_path_factory):
    """A real 1280x720 master still, painted deterministically in
    tmp — never a path in one machine's cache (the hardcoded
    ~/.cache master errored every leg on any other box / isolated
    HOME, wave-53 campaign). The bottle box (x 490..590,
    y 420..610) carries a white pump bottle shape, as the set's
    cutout coordinates are measured from that composition."""
    from PIL import ImageDraw

    path = tmp_path_factory.mktemp("master") / "master.png"
    img = Image.new("RGB", (1280, 720), (42, 33, 24))
    draw = ImageDraw.Draw(img)
    for y in range(720):  # warm wall gradient, deterministic
        draw.line([(0, y), (1280, y)],
                  fill=(42 + y // 24, 33 + y // 32, 24 + y // 48))
    draw.rectangle([900, 60, 1180, 560], fill=(210, 205, 195))  # door
    draw.rectangle([40, 40, 300, 620], fill=(150, 128, 92))     # curtain
    draw.ellipse([520, 90, 760, 330], fill=(196, 160, 128))     # Ana
    draw.rectangle([500, 330, 780, 720], fill=(24, 32, 64))     # navy top
    # Bottle fills its measured cutout box near-uniformly (white
    # pump bottle, pale label): the staged cutout lands back on it
    # at projection scale, so hard synthetic edges inside the box
    # would read as a doubled bottle in the pixel check.
    draw.rectangle([490, 420, 590, 610], fill=(242, 240, 236))
    draw.rectangle([505, 480, 575, 560], fill=(228, 224, 216))  # label
    draw.rectangle([532, 420, 548, 450], fill=(236, 234, 230))  # pump
    img.save(str(path), format="PNG")
    return str(path)


@pytest.fixture(scope="module")
def staged(tmp_path_factory, master):
    # Module-scoped: the build is deterministic and read-only, and
    # each build paints five procedural tiles (the textures organ
    # evaluates per pixel in Python). Rebuilding per test would
    # make the suite minutes long on this box for no extra proof;
    # the determinism test builds twice on its own.
    return build_realroom_set(
        master, workdir=str(tmp_path_factory.mktemp("set")))


def test_one_location_across_all_shots(staged):
    """The set's location is ONE object shared by the scene — not
    a per-shot room. A second room is how run 8 swapped furniture."""
    locations = {staged.scene.location.name}
    assert locations == {SET_LOCATION}
    assert staged.scene.location.backdrop == staged.master_png
    assert len(staged.scene.shots) == 10


def test_costume_pinned_verbatim_in_every_shot(staged):
    """Run 8's dress changed mid-clip (navy gown into a crop-top
    from f-13) because the costume was vague. Every shot prompt
    carries the exact costume words."""
    for shot in staged.scene.shots:
        assert SET_COSTUME in shot.prompt, shot.name
    assert SET_COSTUME in staged.set_reference


def test_bottle_in_every_shot_and_the_reference(staged):
    """The bottle is held from the first frame (run 5's side-table
    reach is what turned her) — every shot names it."""
    for shot in staged.scene.shots:
        assert SET_BOTTLE in shot.prompt, shot.name
    assert SET_BOTTLE in staged.set_reference
    names = [item.name for item in staged.scene.staging]
    assert "lotion bottle" in names


def test_camera_static_across_all_shots(staged):
    """One static camera: the same fov on the scene and on every
    shot. A moving camera is a second room by another name."""
    assert staged.scene.camera.fov == 50.0
    for shot in staged.scene.shots:
        assert shot.camera == {"fov": 50.0}, shot.name


def test_character_posed_with_identity_reference(staged):
    """Ana is posed (frontal, arms forward — nothing in the action
    asks her torso to turn) and carries the master still as her
    identity reference across shots."""
    ana = staged.scene.characters[0]
    assert ana.name == "Ana"
    assert ana.ref_image == staged.master_png
    assert "facing camera" in ana.pose
    assert "forward" in ana.pose
    for shot in staged.scene.shots:
        assert shot.character == "Ana"


def test_staged_frame_renders_deterministic(staged, master, tmp_path):
    """The staged frame renders and is deterministic: the same set
    built twice gives the same pixels — staging is data, not luck."""
    first = Image.open(staged.start_frame)
    assert first.size == (1280, 720)
    again = build_realroom_set(master, workdir=str(tmp_path / "set2"))
    second = Image.open(again.start_frame)
    assert second.size == (1280, 720)
    h1 = hashlib.md5(first.tobytes()).hexdigest()
    h2 = hashlib.md5(second.tobytes()).hexdigest()
    assert h1 == h2


def test_materials_are_built_graphs_not_names(staged):
    """Every surface carries a built PBR graph (hash recorded),
    not a colour word. The door is painted wood — the wood graph
    plus a white coat."""
    assert set(staged.materials) == {
        "side table", "curtain", "door", "window", "wall"}
    for surface, record in staged.materials.items():
        assert record["graph_hash"], surface
        assert len(record["graph_hash"]) == 16
    assert staged.materials["side table"]["preset"] == "wood"
    assert staged.materials["curtain"]["preset"] == "fabric"
    assert staged.materials["window"]["preset"] == "glass"


def test_textures_are_painted_plates(staged):
    """Every surface carries a painted tile exported as a PNG
    plate — inspectable pixels, and the weave/grain plates differ
    from each other (a swatch would be identical)."""
    assert set(staged.textures) == {
        "side table", "curtain", "door", "window", "wall"}
    hashes = set()
    for surface, record in staged.textures.items():
        assert os.path.isfile(record["plate"]), surface
        with Image.open(record["plate"]) as img:
            assert img.size == (128, 128)
            hashes.add(hashlib.md5(img.tobytes()).hexdigest())
    assert len(hashes) == len(staged.textures)


def test_set_reference_stable_and_complete(staged):
    """The set reference is stable text carrying room, costume,
    bottle, camera and light — the single description every
    diffusion prompt must match."""
    ref = set_reference_text()
    assert ref == staged.set_reference
    for needle in (SET_LOCATION, SET_COSTUME, SET_BOTTLE,
                   "white panel door", "beige curtain",
                   "wooden side table", "static camera"):
        assert needle in ref, needle


def test_generation_inputs_read_the_set(staged):
    """The generation step reads the set — image, prompt prefix,
    grade, beats — and invents nothing of its own."""
    inputs = generation_inputs(staged)
    assert inputs["image"] == staged.master_png
    assert inputs["prompt_prefix"] == staged.set_reference
    assert inputs["grade"] == staged.grade
    assert len(inputs["beats"]) == 10
    for beat_prompt in inputs["beats"]:
        assert beat_prompt.startswith(staged.set_reference)


def test_grade_is_deterministic_and_real(staged):
    """The warm-night grade is deterministic (same frame twice,
    same pixels) and real (it changes pixels); the identity grade
    is a copy."""
    frame = Image.open(staged.start_frame)
    once = grade_frame(frame)
    twice = grade_frame(frame)
    assert hashlib.md5(once.tobytes()).hexdigest() == \
        hashlib.md5(twice.tobytes()).hexdigest()
    assert hashlib.md5(once.tobytes()).hexdigest() != \
        hashlib.md5(frame.tobytes()).hexdigest()
    from nomorals.media.imggen.develop import develop_defaults
    identity = grade_frame(frame, {f: 0.0 for f in develop_defaults()})
    assert hashlib.md5(identity.tobytes()).hexdigest() == \
        hashlib.md5(frame.tobytes()).hexdigest()
    assert frame.tobytes() == Image.open(staged.start_frame).tobytes()


def test_grade_frames_grades_a_directory(tmp_path, staged):
    """The grade pass runs over a frame listing in order and
    refuses loudly on a missing frame file."""
    frames = []
    for i in range(3):
        path = tmp_path / f"f-{i:02d}.png"
        Image.open(staged.start_frame).save(str(path))
        frames.append(str(path))
    out = grade_frames(frames, out_dir=str(tmp_path / "graded"))
    assert len(out) == 3
    assert all(p.endswith("-graded.png") for p in out)
    assert all(os.path.isfile(p) for p in out)
    with pytest.raises(StagedSetError):
        grade_frames([str(tmp_path / "nope.png")])


def test_missing_master_and_empty_beats_refuse(master, tmp_path):
    """A set staged from nothing is a lie — both refusals name
    the problem."""
    with pytest.raises(StagedSetError):
        build_realroom_set("/nonexistent/master.png",
                           workdir=str(tmp_path / "x"))
    with pytest.raises(StagedSetError):
        build_realroom_set(master, beats=(),
                           workdir=str(tmp_path / "y"))


def test_staged_frame_matches_master_outside_the_bottle(staged, master):
    """The staged frame IS the master composition: outside the
    bottle's box the pixels are identical to the master (nothing
    else was drawn), and inside it the cutout lands on the bottle
    (mean difference small — resampling only). A wrong staging
    position would double the bottle and blow the inside number."""
    import numpy as np
    master = np.asarray(
        Image.open(master).convert("RGB"), dtype=np.float64)
    frame = np.asarray(
        Image.open(staged.start_frame).convert("RGB"),
        dtype=np.float64)
    assert master.shape == frame.shape
    diff = np.abs(master - frame).mean(axis=2)
    # The bottle tile spans x 492..588, y 424..606 (cutout 100x190
    # centred on the bottle's centre (540, 515) at projection
    # scale ~0.95); the exclusion box carries margin around it.
    box = (485, 410, 600, 615)
    outside = diff.copy()
    outside[box[1]:box[3], box[0]:box[2]] = 0.0
    # Outside the bottle box the only difference is the backdrop's
    # LANCZOS identity resize (the artist organ always resamples) —
    # resampling noise, not a drawn item. A mannequin or a second
    # bottle would blow these numbers by two orders of magnitude.
    assert outside.max() < 3.0, f"outside max diff {outside.max():.2f}"
    assert outside.mean() < 0.5, f"outside mean diff {outside.mean():.2f}"
    inside = diff[box[1]:box[3], box[0]:box[2]]
    assert inside.mean() < 5.0, f"inside-box mean diff {inside.mean():.2f}"


def test_hookup_entry_is_the_same_build(master, tmp_path):
    """stage_for_realroom — the hookup the 195 chain calls at step
    0 — builds the same set as the builder."""
    via_hookup = stage_for_realroom(master, workdir=str(tmp_path / "h"))
    direct = build_realroom_set(master, workdir=str(tmp_path / "d"))
    assert via_hookup.set_reference == direct.set_reference
    assert via_hookup.materials == direct.materials
    assert via_hookup.textures.keys() == direct.textures.keys()
    record = json.loads(
        (tmp_path / "h" / "staged-set.json").read_text(encoding="utf-8"))
    assert record["location"]["name"] == SET_LOCATION
    assert len(record["shots"]) == 10
