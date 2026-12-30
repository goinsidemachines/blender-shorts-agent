"""Dust, steam and rain rendered small (160x160, 16 samples) in EEVEE and Cycles: they show, they move, and a frame
rendered alone is the frame rendered in a run."""

import tempfile
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

from bsa.blender import particles, render

SIZE = 160
SAMPLES = 16
ENGINES = ("eevee", "cycles")
SAME = 0.02  # mean-free: the most two renders of one frame may differ anywhere (renderer noise)


def _aim(ob, at, target):
    ob.location = at
    ob.rotation_euler = (Vector(target) - Vector(at)).to_track_quat("-Z", "Y").to_euler()


def _stage(camera_at, target, lens=50.0):
    """A dark stage: a floor, a camera and a spot light from the side and behind."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.fps = 30
    sc.render.resolution_x = sc.render.resolution_y = SIZE
    sc.eevee.taa_render_samples = SAMPLES
    world = bpy.data.worlds.new("w")
    sc.world = world
    world.use_nodes = True
    background = world.node_tree.nodes["Background"]
    background.inputs[0].default_value = (0.02, 0.025, 0.03, 1.0)
    bpy.ops.mesh.primitive_plane_add(size=6)
    floor = bpy.data.materials.new("floor")
    floor.diffuse_color = (0.05, 0.05, 0.05, 1.0)
    bpy.context.object.data.materials.append(floor)
    camera = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    camera.data.lens = lens
    sc.collection.objects.link(camera)
    _aim(camera, camera_at, target)
    sc.camera = camera
    lamp = bpy.data.lights.new("spot", "SPOT")
    lamp.energy, lamp.spot_size = 60.0, 1.2
    spot = bpy.data.objects.new("spot", lamp)
    sc.collection.objects.link(spot)
    _aim(spot, (-1.0, 0.6, 1.4), target)
    return sc


def _dust():
    sc = _stage((0, -0.55, 0.25), (0, 0, 0.2))
    particles.dust("Dust", ((-0.15, -0.15, 0.05), (0.15, 0.15, 0.35)), density=40000, haze=0.2)
    return sc


def _steam(spans=None):
    sc = _stage((0, -1.9, 0.55), (0, 0, 0.45), lens=45.0)
    particles.steam("Steam", (0, 0, 0.19), spans=spans)
    return sc


def _rain():
    sc = _stage((0, -2.4, 0.8), (0, 0, 0.6), lens=45.0)
    particles.rain("Rain", ((-0.8, -0.8, 0.0), (0.8, 0.8, 1.5)), rate=2.0)
    return sc


BUILDERS = {"dust": _dust, "steam": _steam, "rain": _rain}


def _pixels(path: Path) -> np.ndarray:
    image = bpy.data.images.load(str(path))
    out = np.empty(len(image.pixels), np.float32)
    image.pixels.foreach_get(out)
    bpy.data.images.remove(image)
    return out


def _render(sc, engine, first, last) -> dict[int, np.ndarray]:
    out = Path(tempfile.mkdtemp())
    if engine == "cycles":
        sc.cycles.seed = 0
    render.render_range(sc, first, last, out, "still", percent=100, engine=engine)  # still: 16 Cycles samples
    return {f: _pixels(out / f"{f:04d}.png") for f in range(first, last + 1)}


def _differs(a, b) -> bool:
    return bool(np.abs(a - b).max() > SAME)


def test_six_frames_all_differ_in_eevee():
    for kind, build in BUILDERS.items():
        frames = list(_render(build(), "eevee", 35, 40).values())
        for i, a in enumerate(frames):
            for j in range(i + 1, len(frames)):
                assert _differs(a, frames[j]), (kind, 35 + i, 35 + j)


def test_frame_40_alone_equals_frame_40_in_a_run_in_both_engines():
    for engine in ENGINES:
        for kind, build in BUILDERS.items():
            first = 35 if engine == "eevee" else 39
            run = _render(build(), engine, first, 40)[40]
            alone = _render(build(), engine, 40, 40)[40]
            assert not _differs(run, alone), (kind, engine, float(np.abs(run - alone).max()))


def test_steam_before_its_span_is_the_same_as_no_steam():
    for engine in ENGINES:
        waiting = _render(_steam(spans=[(60, None)]), engine, 30, 30)[30]
        sc = _steam()
        sc.objects["Steam"].hide_render = True
        none = _render(sc, engine, 30, 30)[30]
        assert not _differs(waiting, none), (engine, float(np.abs(waiting - none).max()))
        assert _differs(_render(_steam(), engine, 30, 30)[30], none), engine  # and it does show when on
