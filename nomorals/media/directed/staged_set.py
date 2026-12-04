"""The staged set for the realism render — ArtCraft staging wired
into the real-room chain (all-crafts build #3).

ArtCraft stages the shot BEFORE generating: one consistent location,
the character posed, the camera placed. The 195 run-8 verdict is a
staging failure — the dress changes mid-clip (solid navy gown into
a crop-top from f-13), the room swaps its furniture (lamp +
nightstand + lotion bottle vanish after f-11, a different table
with jars appears), the turn melts the face. This module is the set
pipeline that stops that class of failure at the source: the set is
blocked once, in data, and every generation step reads from it.

What the pipeline is
--------------------
* :func:`build_realroom_set` — the 195 room as an ArtCraft
  :class:`~nomorals.media.artist.scene.Scene`: one
  :class:`~nomorals.media.artist.scene.Location` shared by every
  shot, Ana posed with her identity reference, one static
  :class:`~nomorals.media.artist.scene.Camera`, one
  :class:`~nomorals.media.artist.scene.Shot` per ritual beat, and
  the set pieces (lotion bottle, wooden side table) staged at
  depths. The set facts come from the 195 scene description
  (``REALROOM_SCENE`` in the 195 chain) — warm bedroom at night,
  dark navy long-sleeve top, white panel door, beige curtain,
  wooden side table, warm lamplight + cool blue window light —
  not invented here.
* Materials (MaterialCraft) — every set surface carries a real PBR
  material graph: wood for the side table, fabric for the curtain,
  glass for the window, painted wood for the door. The graph is
  built, not named: :func:`build_preset` resolves it and the
  record keeps the graph hash.
* Textures (TextureCraft) — every surface carries a painted tile:
  weave for the curtain, wood grain for the table, a white coat
  for the door, warm paint for the wall. Painted with the
  textures ``paint`` functions onto real tiles and exported as
  PNG plates, so the set's look is inspectable pixels, not a
  colour word in a prompt.
* Grade (LightCraft develop engine) — one warm-night grade preset,
  applied to the rendered frames after generation with
  :func:`develop_image`. Deterministic and pure: the same frame in
  gives the same frame out.
* :func:`generation_inputs` — the exact dict the generation step
  reads: the SDXL input image, the set-reference prompt prefix
  every diffusion prompt must carry, and the grade. No step
  invents its own room, costume, bottle or light: it reads the
  set.

Two frames, named honestly
---------------------------
* ``staged_frame`` — the blocking render: the master still as the
  backdrop with the bottle cutout drawn at its staged position.
  The inspectable proof the set was blocked before generating —
  and self-checking: the cutout comes from the master itself, so
  placed right it lands exactly on the bottle and the frame reads
  as the master; placed wrong, the bottle visibly doubles. A set
  piece with no cutout image would render as a labelled mannequin
  placeholder (the artist organ's blocking aid) — never presented
  as the piece itself. A named set piece that is not visible in
  the master at all (the wooden side table — the master shows a
  floor lamp where the description names a table) is NOT staged
  as pixels: it stays in the record with its material and paint,
  and the set notes say why.
* ``master_png`` — the generation input (the SDXL start frame).
  The staged frame is the composition the generation starts
  from; the master is the image fed to diffusion. The set
  reference binds them: every beat prompt carries it verbatim,
  and the prove judges the master against the staged set by
  viewing, frame by frame.

Hookup (the 195 chain)
----------------------
The chain calls :func:`stage_for_realroom` at step 0, before the
SDXL stills, and reads :func:`generation_inputs` for the stills
call, the film call and the grade pass. The chain itself is not
in this tree yet (it lives in the gapfix195 lane tree, unshipped
— the 195 real-room chain is not on main), so the hookup is a
contract, not a call site: this module depends only on organs
that ARE on main (artist, material, textures, develop), and the
prove judges the real run-11 clip against the staged set.
When the chain lands, the hookup is one call; nothing here needs
rebuilding.

No paid providers, no new port. Upstream: storytold/artcraft
(MIT OR Apache-2.0), MaterialCraft, TextureCraft, LightCraft —
all already ported; licence facts recorded, never a gate.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..artist.compose import render_staged_frame
from ..artist.scene import (
    Camera,
    Character,
    Location,
    Scene,
    Shot,
    StageItem,
)
from ..imggen.develop import develop_image
from ..material import library as material_library
from ..textures import paint as texture_paint
from ..textures.patterns import Procedural, ProceduralKind
from ..textures.tiles import TileImage

_log = logging.getLogger(__name__)

#: The set, as the 195 chain describes it (REALROOM_SCENE facts).
SET_LOCATION = "warm bedroom at night"
SET_CHARACTER = "Ana"
SET_COSTUME = "dark navy long-sleeve top"
SET_BOTTLE = "white pump lotion bottle"
SET_ROOM = (
    "white panel door and beige curtain behind her, "
    "wooden side table beside her, mixed warm lamplight "
    "and cool blue window light"
)
SET_CAMERA_NOTE = "static camera, head to waist in frame, facing the camera"
SET_LIGHT = "mixed warm lamplight and cool blue window light"

#: The ritual, as ten beats (the action half of the 195 segments —
#: the scene prefix is the set reference, carried once, not repeated
#: per beat). Front-of-body only: nothing in the action asks her
#: torso to turn (run 8's turn is what melted the face).
REALROOM_BEATS: tuple[str, ...] = (
    "She holds the lotion pump bottle in one hand in front of her "
    "body, her other hand resting on her forearm, facing the camera, "
    "calm and unhurried.",
    "She pumps a little lotion into her palm, both hands in front "
    "of her chest, fingers visible.",
    "She rubs her palms together gently in front of her chest, "
    "lotion catching the warm light.",
    "She smooths lotion over her forearm with her opposite hand, "
    "both arms held forward in front of her body.",
    "She draws her hand slowly down her forearm in long smooth "
    "strokes, skin glistening softly, arms held forward.",
    "She smooths lotion over her other forearm, both hands in front "
    "of her, looking directly at the camera.",
    "She rubs her palms together once more in front of her chest, "
    "slow small circles.",
    "She smooths lotion onto the back of her hand, fingers spread, "
    "her hand held forward toward the camera.",
    "She lets her hands rest in front of her, palms up, the lotion "
    "smoothed into her skin, a gentle smile.",
    "She stands facing the camera, breathing softly, hands relaxed "
    "in front of her, the room warm and still.",
)

#: One surface per set piece: the PBR material preset, the paint
#: (procedural kind + base colour), and the words the set reference
#: must carry for it. The door is painted wood — the wood graph
#: plus a white paint coat, not a separate material.
SURFACES: dict[str, dict[str, Any]] = {
    "side table": {
        "material": "wood",
        "paint_kind": ProceduralKind.WOOD,
        "base": (122, 84, 44),
        "words": "wooden side table",
    },
    "curtain": {
        "material": "fabric",
        "paint_kind": ProceduralKind.WEAVE,
        "base": (198, 178, 144),
        "words": "beige curtain",
    },
    "door": {
        "material": "wood",
        "paint_kind": ProceduralKind.GRADIENT,
        "base": (235, 235, 230),
        "words": "white panel door",
    },
    "window": {
        "material": "glass",
        "paint_kind": ProceduralKind.GRADIENT,
        "base": (90, 120, 160),
        "words": "cool blue window light",
    },
    "wall": {
        "material": "stone",
        "paint_kind": ProceduralKind.GRUNGE,
        "base": (176, 148, 118),
        "words": "warm bedroom wall",
    },
}

#: The grade pass: warm night. Every slider inside the develop
#: engine's own ranges (temperature/highlights/saturation/vibrance
#: -1..1, exposure -2..2).
WARM_NIGHT_GRADE: dict[str, float] = {
    "temperature": 0.25,
    "highlights": -0.20,
    "saturation": 0.10,
    "vibrance": 0.10,
    "exposure": 0.05,
}

#: The staged frame size (the 195 chain's film size).
STAGED_SIZE = (1280, 720)

#: Texture tile size (px) — small, inspectable, deterministic.
TILE_SIZE = 128


class StagedSetError(Exception):
    """A staged-set problem, named in plain words."""


def set_reference_text() -> str:
    """The canonical set reference — the text every diffusion
    prompt must carry verbatim. Room, costume, bottle, camera,
    light, materials: one description, no per-beat drift."""
    return (
        "Photorealistic video, young woman with dark hair in a "
        f"{SET_COSTUME} standing in a {SET_LOCATION}, facing the "
        f"camera, head to waist in frame, holding a {SET_BOTTLE} "
        f"in one hand in front of her body, {SET_ROOM}, {SET_LIGHT}, "
        f"natural skin, {SET_CAMERA_NOTE}."
    )


def _graph_hash(graph: Any) -> str:
    """A stable hash of a material graph, for the set record."""
    from ..material.model import canonical_json

    return hashlib.sha256(canonical_json(graph.to_dict())).hexdigest()[:16]


def _paint_tile(kind: ProceduralKind, base: tuple[int, int, int],
                *, seed: int = 7, size: int = TILE_SIZE):
    """Paint one texture tile and return it as a PIL image. The
    procedural pattern is painted with the textures organ's own
    function, then read back in bulk (numpy over the tile bytes —
    never a per-pixel ``get`` loop) and used as relief over the
    base colour: ``base * (0.55 + 0.45 * pattern)``. The pattern
    modulates the colour; it must not replace it — ``fill_pattern``
    writes the same value to every component, so a naive readback
    would come out grey and the beige curtain would lose its
    beige. The tint step is what keeps the material truth."""
    import numpy as np
    from PIL import Image

    tile = TileImage(size, size, 3)
    texture_paint.fill_pattern(
        tile, Procedural(kind=kind, scale=4.0, seed=seed))
    pattern = np.zeros((size, size), dtype=np.float64)
    for ty in range(tile.tiles_y):
        for tx in range(tile.tiles_x):
            raw = tile.tile(tx, ty)
            if raw is None:
                continue
            block = np.frombuffer(raw, dtype="<u2").reshape(64, 64, 3)
            y0, x0 = ty * 64, tx * 64
            y1, x1 = min(size, y0 + 64), min(size, x0 + 64)
            pattern[y0:y1, x0:x1] = (
                block[: y1 - y0, : x1 - x0, 0].astype(np.float64)
                / 65535.0)
    relief = 0.55 + 0.45 * pattern
    rgb = np.stack(
        [np.clip(np.asarray(base[c]) * relief, 0, 255)
         for c in range(3)], axis=-1).astype(np.uint8)
    return Image.fromarray(rgb, mode="RGB")


def _cut_bottle(master_png: str, workdir: Path) -> str:
    """Cut the lotion bottle out of the master still (the same
    cut-once shape the 195 chain uses for its bottle asset). The
    staged frame draws this cutout at the bottle's staged
    position: placed right, it lands exactly on the bottle in the
    master and the frame reads as the master; placed wrong, the
    bottle visibly doubles — the coordinates are self-checking.
    The box is measured from the master still itself (1280x720):
    the white pump bottle in her hands, roughly x 490..590,
    y 420..610."""
    from PIL import Image

    with Image.open(master_png) as img:
        w, h = img.size
        box = (490, 420, 590, 610)
        box = (max(0, box[0]), max(0, box[1]),
               min(w, box[2]), min(h, box[3]))
        cutout = img.crop(box)
    path = workdir / "bottle-cutout.png"
    cutout.save(str(path), format="PNG")
    return str(path)


def _build_scene(master_png: str, beats: tuple[str, ...],
                 bottle_png: str) -> Scene:
    """The ArtCraft scene: one location, one posed character, one
    static camera, one shot per beat. Ana is posed in the character
    record (frontal, arms forward); the bottle cutout is staged at
    the bottle's place in the master (world coords are pixels from
    frame centre: the bottle's centre sits ~105 px left and ~163 px
    below centre in the 1280x720 master). The wooden side table is
    NOT a pixel item: the master shows a floor lamp where the
    description names a side table, and staging a marker over the
    frame would invent furniture that is not there. The table
    stays a named set piece — material, paint, words — in the
    record, and the set notes say so."""
    camera = Camera(fov=50.0)
    shots = [
        Shot(
            name=f"beat-{i + 1}",
            prompt=set_reference_text() + " " + beat,
            mode="i2v",
            duration_s=2.8,
            character=SET_CHARACTER,
            camera={"fov": 50.0},
        )
        for i, beat in enumerate(beats)
    ]
    return Scene(
        title="Real room — lotion ritual",
        width=STAGED_SIZE[0],
        height=STAGED_SIZE[1],
        backdrop_color="#2a2118",
        location=Location(
            name=SET_LOCATION,
            backdrop=master_png,
            notes=f"{SET_ROOM}. {SET_LIGHT}.",
        ),
        camera=camera,
        characters=[
            Character(
                name=SET_CHARACTER,
                ref_image=master_png,
                pose="standing, facing camera, lotion ritual, "
                     "arms forward in front of her body",
                joints={
                    "head": 0.0,
                    "shoulder_l": 20.0,
                    "elbow_l": 45.0,
                    "shoulder_r": 20.0,
                    "elbow_r": 45.0,
                },
            )
        ],
        staging=[
            StageItem(
                name="lotion bottle",
                image=bottle_png,
                depth=0.7,
                # World coords are pixels from frame centre; the
                # projection scale at depth 0.7 is ~0.9515, and the
                # bottle's centre in the 1280x720 master is (540,
                # 515) — so (-105.1, 162.9) centres the tile on it.
                # A few px off here doubles the bottle in the
                # staged frame (the test measures it).
                x=-105.1,
                y=162.9,
                scale=1.0,
            ),
        ],
        shots=shots,
    )


@dataclass
class StagedSet:
    """A staged set: the blocked scene plus its material truth,
    its paint, its grade, and the generation inputs the chain
    reads. JSON-serialisable through :meth:`to_dict`."""

    scene: Scene
    set_reference: str
    master_png: str
    start_frame: str
    materials: dict[str, dict[str, Any]] = field(default_factory=dict)
    textures: dict[str, dict[str, Any]] = field(default_factory=dict)
    grade: dict[str, float] = field(default_factory=dict)
    workdir: str = ""
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "location": self.scene.location.to_dict(),
            "camera": self.scene.camera.to_dict(),
            "characters": [c.to_dict() for c in self.scene.characters],
            "staging": [s.to_dict() for s in self.scene.staging],
            "shots": [s.to_dict() for s in self.scene.shots],
            "set_reference": self.set_reference,
            "master_png": self.master_png,
            "start_frame": self.start_frame,
            "materials": self.materials,
            "textures": self.textures,
            "grade": self.grade,
            "workdir": self.workdir,
            "notes": self.notes,
        }


def build_realroom_set(master_png: str, *,
                       beats: tuple[str, ...] | None = None,
                       workdir: str | None = None) -> StagedSet:
    """Block the 195 room as a staged set and render its staged
    frame. Refuses loudly on a missing master still or an empty
    beat list — a set staged from nothing is a lie."""
    if not master_png or not os.path.isfile(master_png):
        raise StagedSetError(
            f"staged set needs a real master still, got {master_png!r}")
    beats = REALROOM_BEATS if beats is None else tuple(beats)
    if not beats:
        raise StagedSetError("staged set needs at least one beat")
    wd = Path(workdir) if workdir else Path(
        os.path.join(os.path.dirname(master_png), "staged-set"))
    wd.mkdir(parents=True, exist_ok=True)

    bottle_png = _cut_bottle(master_png, wd)
    scene = _build_scene(master_png, beats, bottle_png)

    # Materials: real PBR graphs, built not named.
    materials: dict[str, dict[str, Any]] = {}
    for surface, spec in SURFACES.items():
        try:
            graph = material_library.build_preset(spec["material"])
        except Exception as exc:  # noqa: BLE001 - named below
            raise StagedSetError(
                f"staged set: material preset {spec['material']!r} "
                f"for {surface} could not build: {exc}") from exc
        materials[surface] = {
            "preset": spec["material"],
            "graph_hash": _graph_hash(graph),
            "words": spec["words"],
        }

    # Textures: real painted tiles, exported as PNG plates.
    textures: dict[str, dict[str, Any]] = {}
    for surface, spec in SURFACES.items():
        plate = wd / f"texture-{surface.replace(' ', '-')}.png"
        tile = _paint_tile(spec["paint_kind"], spec["base"])
        tile.save(str(plate), format="PNG")
        textures[surface] = {
            "procedural": spec["paint_kind"].value,
            "base": list(spec["base"]),
            "plate": str(plate),
        }

    # The staged frame: the blocking render.
    frame_path = wd / "staged-frame.png"
    frame = render_staged_frame(scene, size=STAGED_SIZE)
    frame.save(str(frame_path), format="PNG")

    staged = StagedSet(
        scene=scene,
        set_reference=set_reference_text(),
        master_png=master_png,
        start_frame=str(frame_path),
        materials=materials,
        textures=textures,
        grade=dict(WARM_NIGHT_GRADE),
        workdir=str(wd),
        notes=[
            "wooden side table: named set piece with wood material "
            "and wood-grain paint, but NOT a pixel item — the master "
            "still shows a floor lamp where the scene description "
            "names a side table, and staging a marker would invent "
            "furniture that is not there.",
        ],
    )
    record_path = wd / "staged-set.json"
    record_path.write_text(
        json.dumps(staged.to_dict(), indent=1), encoding="utf-8")
    _log.info("staged set built: %s (%d shots, %d surfaces)",
              record_path, len(beats), len(SURFACES))
    return staged


def stage_for_realroom(master_png: str, *,
                       beats: tuple[str, ...] | None = None,
                       workdir: str | None = None) -> StagedSet:
    """The hookup entry the 195 chain calls at step 0, before the
    SDXL stills. Same as :func:`build_realroom_set`, named for the
    call site: ``stage_for_realroom(master, workdir=...)``."""
    return build_realroom_set(master_png, beats=beats, workdir=workdir)


def generation_inputs(staged: StagedSet) -> dict[str, Any]:
    """The exact dict the generation step reads from the set: the
    SDXL input image, the set-reference prompt prefix every beat
    prompt must carry, and the grade for the finished frames."""
    return {
        "image": staged.master_png,
        "prompt_prefix": staged.set_reference,
        "grade": dict(staged.grade),
        "beats": [s.prompt for s in staged.scene.shots],
    }


def grade_frame(image: Any, grade: dict[str, float] | None = None) -> Any:
    """The grade pass: one warm-night develop grade over a frame.
    Pure and deterministic — the same frame in gives the same
    frame out, and the input is never mutated."""
    return develop_image(image, **(grade or WARM_NIGHT_GRADE))


def grade_frames(frame_paths: list[str], *,
                 grade: dict[str, float] | None = None,
                 out_dir: str | None = None) -> list[str]:
    """Grade every frame in a directory listing, in order. Returns
    the graded paths. Refuses loudly on a missing frame file."""
    from PIL import Image

    out: list[str] = []
    for path in frame_paths:
        if not os.path.isfile(path):
            raise StagedSetError(
                f"grade pass: frame file missing: {path!r}")
        dest_dir = Path(out_dir) if out_dir else Path(path).parent
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / (Path(path).stem + "-graded.png")
        with Image.open(path) as img:
            grade_frame(img, grade).save(str(dest), format="PNG")
        out.append(str(dest))
    return out
