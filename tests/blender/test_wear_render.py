"""Wear as rendered, in EEVEE and in Cycles: a worn material differs from a clean one, a stain darkens under its
source and not above it, and turning the whole set (object, camera, lights) gives the same picture. Small renders."""

import os
import tempfile
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix

from bsa.blender import look, wear
from bsa.blender.pixels import read_png

OUT = Path(os.environ.get("BSA_WEAR_TEST_OUT") or tempfile.mkdtemp())
ENGINES = ("eevee", "cycles")
SIZE, SPAN = 160, 0.24  # pixels square, and the metres of the real thing they show


def _scene(engine: str, turn: Matrix, **worn):
    """A 16 cm cube seen from the front and a little above by an orthographic camera, under one sun; the whole set is
    turned by `turn`. `worn`: wear.add's arguments, or nothing for a clean cube."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    r = sc.render
    if engine == "cycles":
        r.engine = "CYCLES"
        sc.cycles.device, sc.cycles.samples, sc.cycles.use_denoising = "CPU", 16, False
    else:
        names = [e.identifier for e in r.bl_rna.properties["engine"].enum_items]
        r.engine = "BLENDER_EEVEE" if "BLENDER_EEVEE" in names else "BLENDER_EEVEE_NEXT"
        sc.eevee.taa_render_samples = 16
    r.resolution_x = r.resolution_y = SIZE
    r.resolution_percentage = 100
    sc.view_settings.view_transform = "Standard"
    world = bpy.data.worlds.new("w")
    sc.world = world
    world.use_nodes = True
    back = world.node_tree.nodes["Background"]
    back.inputs["Color"].default_value = (0.2, 0.2, 0.2, 1.0)
    back.inputs["Strength"].default_value = 1.0
    bpy.ops.mesh.primitive_cube_add(size=0.16)
    cube = bpy.context.object
    mat = look.material("m", (0.55, 0.53, 0.5), 0.45)
    cube.data.materials.append(mat)
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    cam.data.type, cam.data.ortho_scale = "ORTHO", SPAN * 1.2
    sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
    sun.data.energy, sun.data.angle = 2.5, 0.02
    for obj, at in (
        (cam, Matrix.Translation((0.0, -0.9, 0.42)) @ Matrix.Rotation(np.radians(65), 4, "X")),
        (sun, Matrix.Rotation(np.radians(40), 4, "X") @ Matrix.Rotation(np.radians(15), 4, "Y")),
    ):
        sc.collection.objects.link(obj)
        obj.matrix_world = turn @ at
    cube.matrix_world = turn
    sc.camera = cam
    if worn:
        assert wear.add(mat, **worn)["applied"]
    return sc


def _render(sc, tag: str) -> np.ndarray:
    path = OUT / f"{tag}.png"
    sc.render.image_settings.file_format = "PNG"
    sc.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    return read_png(path)[..., :3].astype(np.float64) / 255.0


def _box(img: np.ndarray, sc, lo_x: float, hi_x: float, lo_z: float, hi_z: float) -> np.ndarray:
    """The pixels of a box on the cube's front face (y = -0.08), in the cube's own metres."""
    from bpy_extras.object_utils import world_to_camera_view
    from mathutils import Vector

    sc.view_layers[0].update()
    uv = [world_to_camera_view(sc, sc.camera, Vector((x, -0.08, z))) for x, z in ((lo_x, lo_z), (hi_x, hi_z))]
    x0, x1 = sorted(round(u.x * SIZE) for u in uv)
    y0, y1 = sorted(round((1.0 - u.y) * SIZE) for u in uv)
    return img[y0:y1, x0:x1]


def test_worn_differs_from_clean_in_both_engines():
    for engine in ENGINES:
        clean = _render(_scene(engine, Matrix()), f"clean_{engine}")
        worn = _render(_scene(engine, Matrix(), amount=0.8, seed=1), f"worn_{engine}")
        diff = np.abs(worn - clean)
        print(f"WORN {engine} mean {diff.mean():.4f} max {diff.max():.3f}")
        assert diff.mean() > 0.004 and diff.max() > 0.05, (engine, diff.mean(), diff.max())


def test_a_stain_darkens_under_its_source_and_not_above_it():
    stain = [((0.0, -0.08, 0.02), 0.08, 0.016)]
    for engine in ENGINES:
        without = _render(_scene(engine, Matrix(), amount=0.8, seed=1), f"nostain_{engine}")
        sc = _scene(engine, Matrix(), amount=0.8, seed=1, stains=stain)
        stained = _render(sc, f"stain_{engine}")
        below = [_box(img, sc, -0.012, 0.012, -0.02, 0.012).mean() for img in (without, stained)]
        above = [_box(img, sc, -0.012, 0.012, 0.03, 0.07).mean() for img in (without, stained)]
        print(f"STAIN {engine} below {below[0]:.4f} -> {below[1]:.4f} above {above[0]:.4f} -> {above[1]:.4f}")
        assert below[0] - below[1] > 0.02, (engine, below)
        assert abs(above[0] - above[1]) < 0.005, (engine, above)


def test_turning_the_object_with_camera_and_lights_gives_the_same_picture():
    turn = Matrix.Rotation(np.radians(90), 4, "Y") @ Matrix.Rotation(np.radians(35), 4, "Z")
    for engine in ENGINES:
        worn = {"amount": 0.9, "seed": 2, "stains": [((0.0, -0.08, 0.02), 0.08, 0.016)]}
        still = _render(_scene(engine, Matrix(), **worn), f"still_{engine}")
        turned = _render(_scene(engine, turn, **worn), f"turned_{engine}")
        diff = np.abs(still - turned)
        print(f"TURN {engine} mean {diff.mean():.4f}")
        assert diff.mean() < 0.006, (engine, diff.mean())
