"""Motion blur at a camera cut (render_range): tiny Cycles renders on the CPU. A lit cube seen by a perspective camera
(Cycles blurs no orthographic one) that jumps sideways between frames 9 and 10: a smear shows as a wider cube in the
middle row."""

import contextlib
import json
import math
import tempfile
import types
from pathlib import Path

import bpy

from bsa.blender import look, render
from bsa.blender import scene as scene_mod
from bsa.timeline import Span, Timeline, timeline_hash, to_json

SPANS = [Span("a", 1, 9), Span("b", 10, 18)]
SIZE = 96


def make_scene(keys, spans=SPANS, shot_scenes=None, stamp=True, engine="cycles"):
    """A saved short (blend/short.blend, source/timeline.json and short.json) whose camera's x is keyed (linear) at
    `keys` [(frame, x)]. Returns (scene, folder)."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    bpy.ops.mesh.primitive_cube_add(size=1.0)
    look.assign(bpy.context.object, look.material("glow", (1.0, 1.0, 1.0), kind="emissive"))
    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
    sc.collection.objects.link(cam)
    cam.data.angle = 2 * math.atan(2 / 6)  # 4 units across at the cube: a 1 unit cube is about 26 px
    cam.rotation_euler = (1.5707963, 0, 0)
    for frame, x in keys:
        cam.location = (x, -6, 0)
        cam.keyframe_insert("location", frame=frame)
    from bsa.blender.extremes import fcurves

    for fc in fcurves(cam):
        for k in fc.keyframe_points:
            k.interpolation = "LINEAR"
    sc.camera = cam
    sc.world = bpy.data.worlds.new("black")
    sc.world.use_nodes = True  # a new world's node background is grey, whatever its `color` says
    sc.world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.0
    sc.view_settings.view_transform = "Standard"
    r = sc.render
    r.resolution_x = r.resolution_y = SIZE
    r.image_settings.file_format = "PNG"
    r.image_settings.color_mode = "RGB"
    r.threads_mode, r.threads = "FIXED", 2
    r.motion_blur_shutter = 0.5
    r.engine = "CYCLES" if engine == "cycles" else scene_mod.eevee_id()

    root = Path(tempfile.mkdtemp())
    (root / "source").mkdir()
    (root / "blend").mkdir()
    tl = to_json(Timeline(30, spans[-1].f1, list(spans), [], []))
    (root / "source" / "timeline.json").write_text(json.dumps(tl), encoding="utf-8")
    shots = [{"id": s.id, "scene": (shot_scenes or {}).get(s.id, sc.name)} for s in spans]
    (root / "source" / "short.json").write_text(json.dumps({"shots": shots}), encoding="utf-8")
    if stamp:
        sc["bsa_timeline"] = timeline_hash(tl)
    bpy.ops.wm.save_as_mainfile(filepath=str(root / "blend" / "short.blend"))
    return sc, root


@contextlib.contextmanager
def tiny_final(cpu=True):
    """The "final" preset (the one with motion blur) with 4 samples, Cycles on the CPU."""
    cfg = scene_mod.PRESETS["final"]
    real_gpu = scene_mod.use_gpu
    scene_mod.PRESETS["final"] = {"percent": 100, "cycles": {"samples": 8, "denoise": False, "motion_blur": True},
                                  "eevee": {"samples": 8, "motion_blur": True}}  # fmt: skip
    if cpu:
        scene_mod.use_gpu = lambda: "NONE"
    try:
        yield
    finally:
        scene_mod.PRESETS["final"], scene_mod.use_gpu = cfg, real_gpu


@contextlib.contextmanager
def recorded_renders(fail_at=None):
    """The list of (first, last, position, blur) of every render call render_range makes; with `fail_at`, that call
    (from 0) raises instead."""
    real = render.bpy
    calls = []

    def run(**kw):
        sc = bpy.data.scenes[kw["scene"]]
        if len(calls) == fail_at:
            raise RuntimeError("render failed")
        calls.append((sc.frame_start, sc.frame_end, sc.render.motion_blur_position, sc.render.use_motion_blur))
        return real.ops.render.render(**kw)

    render.bpy = types.SimpleNamespace(app=bpy.app, data=bpy.data,
                                       ops=types.SimpleNamespace(render=types.SimpleNamespace(render=run)))  # fmt: skip
    try:
        yield calls
    finally:
        render.bpy = real


def width(png: Path) -> int:
    """Lit pixels in the frame's middle row."""
    img = bpy.data.images.load(str(png))
    w, h = img.size
    px = list(img.pixels)
    row = (h // 2) * w
    lit = sum(1 for x in range(w) if px[(row + x) * 4] > 0.1)
    bpy.data.images.remove(img)
    return lit


CUT = [(1, -0.5), (9, -0.5), (10, 0.5), (18, 0.5)]
ONE_TAKE = [(1, -0.9), (18, 0.9)]


def _frames(sc, root, f0, f1, engine="cycles", on_start=None, name="frames"):
    with tiny_final(cpu=engine == "cycles"):
        return render.render_range(sc, f0, f1, root / name, "final", engine=engine, on_start=on_start)


def check_widths(engine):
    sc, root = make_scene(CUT, engine=engine)
    with recorded_renders() as calls:
        paths = _frames(sc, root, 8, 11, engine)
    widths = [width(p) for p in paths]
    still = widths[0]
    assert still > 0 and all(abs(w - still) <= 1 for w in widths), widths  # a smear is 6 px or more
    assert [c[:3] for c in calls] == [(8, 8, "CENTER"), (9, 9, "END"), (10, 10, "START"), (11, 11, "CENTER")], calls
    # each shot rendered by itself, as the render command does: the cut is at the range's own end
    for f0, f1 in ((8, 9), (10, 11)):
        ends = _frames(sc, root, f0, f1, engine, name=f"shot{f0}")
        assert all(abs(width(p) - still) <= 1 for p in ends), (f0, [width(p) for p in ends])


def test_the_frames_beside_a_cut_are_as_sharp_as_still_frames():
    check_widths("cycles")


def test_the_scene_is_rendered_on_the_cpu_and_the_blur_is_real():
    seen, widths = [], []
    for keys in ([(4, -0.5), (6, 0.5)], CUT):  # running on at 13 px a frame, and still
        sc, root = make_scene(keys, stamp=False)
        path = _frames(sc, root, 5, 5, on_start=lambda s: seen.append(s.cycles.device))[0]
        widths.append(width(path))
    assert seen == ["CPU"] * 2
    assert widths[0] >= widths[1] + 3, widths  # without this the sharpness test above would prove nothing


def test_a_one_take_boundary_renders_in_one_call():
    sc, root = make_scene(ONE_TAKE)
    with recorded_renders() as calls:
        _frames(sc, root, 8, 11)
    assert [c[:3] for c in calls] == [(8, 11, "CENTER")], calls


def test_no_stamp_or_a_neighbour_in_another_scene_renders_in_one_call():
    for kwargs in ({"stamp": False}, {"shot_scenes": {"a": "Elsewhere"}}):
        sc, root = make_scene(CUT, **kwargs)
        with recorded_renders() as calls:
            _frames(sc, root, 10, 11)
        assert [c[:3] for c in calls] == [(10, 11, "CENTER")], (kwargs, calls)


def test_blur_off_renders_in_one_call():
    sc, root = make_scene(CUT)
    with recorded_renders() as calls, tiny_final():
        scene_mod.PRESETS["final"]["cycles"]["motion_blur"] = False
        render.render_range(sc, 8, 11, root / "frames", "final", engine="cycles")
    assert len(calls) == 1 and calls[0][:2] == (8, 11) and calls[0][3] is False, calls


def test_a_one_frame_shot_between_cuts_has_no_blur():
    spans = [Span("a", 1, 9), Span("b", 10, 10), Span("c", 11, 18)]
    sc, root = make_scene([(9, -0.5), (10, 0.5), (11, -0.5)], spans=spans)
    with recorded_renders() as calls:
        _frames(sc, root, 9, 11)
    assert [(c[0], c[1], c[3]) for c in calls] == [(9, 9, True), (10, 10, False), (11, 11, True)], calls
    assert [c[2] for c in (calls[0], calls[2])] == ["END", "START"], calls


def test_the_users_blur_settings_come_back():
    sc, root = make_scene(CUT)
    sc.render.motion_blur_position, sc.render.use_motion_blur = "START", False
    with recorded_renders() as calls:
        _frames(sc, root, 8, 11)
    assert calls[0][2] == "START" and calls[-1][2] == "START", calls
    assert (sc.render.motion_blur_position, sc.render.use_motion_blur) == ("START", False)
    assert (sc.frame_start, sc.frame_end) != (11, 11)
    sc.render.motion_blur_position = "CENTER"
    with recorded_renders(fail_at=1):
        try:
            _frames(sc, root, 8, 11, name="failed")
        except RuntimeError as e:
            assert "render failed" in str(e)
        else:
            raise AssertionError("the render's error was swallowed")
    assert (sc.render.motion_blur_position, sc.render.use_motion_blur) == ("CENTER", False)


def test_resume_keeps_frames_and_calls_on_start_once():
    sc, root = make_scene(CUT)
    first = _frames(sc, root, 8, 9)
    stamps = [p.stat().st_mtime_ns for p in first]
    starts = []
    sc.frame_set(3)
    paths = _frames(sc, root, 8, 11, on_start=starts.append)
    assert [p.name for p in paths] == ["0008.png", "0009.png", "0010.png", "0011.png"]
    assert [p.stat().st_mtime_ns for p in paths[:2]] == stamps and len(starts) == 1
