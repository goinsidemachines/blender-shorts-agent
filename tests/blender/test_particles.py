"""Dust, steam and rain (bsa.blender.particles). Nothing here renders: instances and node values are read from the
evaluated scene."""

import itertools
import math

import bpy
import numpy as np

from bsa.blender import bake, particles
from bsa.blender.fingerprint import scene_fingerprints
from bsa.timeline import Span

BOX = ((-0.8, -0.45, 0.0), (0.8, 0.55, 1.2))
RAIN_BOX = ((-0.6, -0.6, 0.0), (0.6, 0.6, 1.5))
TOP = 0.5  # the blocker's top


def _fresh(fps=30, fps_base=1.0, unit_length=1.0):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.fps, sc.render.fps_base = fps, fps_base
    sc.unit_settings.scale_length = unit_length
    return sc


def _cube(name, location, size):
    bpy.ops.mesh.primitive_cube_add(size=size, location=location)
    ob = bpy.context.object
    ob.name = name
    return ob


def _instances(name):
    """{instance id: (world position, scale)} of the object `name` at the current frame."""
    dg = bpy.context.evaluated_depsgraph_get()
    out = {}
    for inst in dg.object_instances:
        if inst.is_instance and inst.parent is not None and inst.parent.original.name == name:
            m = inst.matrix_world
            out[tuple(inst.persistent_id)] = (tuple(m.translation), tuple(m.to_scale()))
    return out


def _at(sc, frame, name):
    sc.frame_set(frame)
    return _instances(name)


def _shown(instances):
    return {i: v for i, v in instances.items() if max(abs(s) for s in v[1]) > 1e-9}


def _rain(sc, blocker=True, unit=1.0, box=RAIN_BOX, **kw):
    """Rain over a blocker cube whose top is at TOP metres (in scene units: `unit` per metre)."""
    cube = _cube("Block", (0, 0, TOP * unit / 2), TOP * unit) if blocker else None
    kw.setdefault("wind", (0.0, 0.0))
    return particles.rain("Rain", box, blockers=[cube] if cube else [], **kw)


def test_dust_count_objects_controls_and_tags():
    _fresh()
    info = particles.dust("Dust", BOX, density=1500, haze=0.1)
    assert info["objects"] == ["Dust", "Dust haze"] and info["controls"] == ["Dust control"]
    assert len(_at(bpy.context.scene, 1, "Dust")) == 2880
    assert all(bpy.data.objects[n]["bsa_fx"] == "dust" for n in info["objects"])
    assert "volume" in bake.tags(bpy.data.objects["Dust haze"])


def test_same_seed_same_picture_other_seed_another():
    for kind in ("dust", "rain"):
        shots = []
        for seed in (3, 3, 4):
            sc = _fresh()
            if kind == "dust":
                particles.dust("P", BOX, seed=seed)
            else:
                particles.rain("P", RAIN_BOX, seed=seed)
            shots.append(_at(sc, 20, "P"))
        assert shots[0] == shots[1], kind
        assert shots[0] != shots[2], kind


def test_a_frame_reached_by_jumping_equals_it_reached_in_order():
    sc = _fresh()
    particles.dust("Dust", BOX)
    _rain(sc)
    names = ("Dust", "Rain", "Rain splash")
    for f in range(1, 41):
        in_order = {n: _at(sc, f, n) for n in names}
    assert {n: _at(sc, 1, n) for n in names} != in_order
    assert {n: _at(sc, 40, n) for n in names} == in_order
    assert all(_at(sc, 41, n) != in_order[n] for n in names)


def test_motes_stay_in_the_box_plus_their_drift():
    sc = _fresh()
    particles.dust("Dust", BOX)
    margin = [d / 2 + particles.DUST_SWAY for d in particles.DUST_DRIFT]
    for f in (1, 47, 400, 19000):
        for pos, _ in _at(sc, f, "Dust").values():
            for i in range(3):
                assert BOX[0][i] - margin[i] <= pos[i] <= BOX[1][i] + margin[i], (f, i, pos)


def test_no_drop_below_the_ground_or_under_a_blocker_and_splashes_start_on_top():
    sc = _fresh()
    _rain(sc)
    lowest, over_top = math.inf, []
    for f in range(1, 61):
        for pos, scale in _shown(_at(sc, f, "Rain")).values():
            low = pos[2] - abs(scale[2]) / 2
            assert low >= -1e-4, (f, pos, scale)
            if abs(pos[0]) < TOP / 2 and abs(pos[1]) < TOP / 2:
                assert low >= TOP - 1e-4, (f, pos, scale)
        for pos, _ in _shown(_at(sc, f, "Rain splash")).values():
            assert pos[2] >= -1e-4, (f, pos)
            lowest = min(lowest, pos[2])
            # droplets travel at most 0.5 m/s out for 0.27 s: well inside the footprint means they began on the top
            if abs(pos[0]) < 0.1 and abs(pos[1]) < 0.1:
                assert pos[2] >= TOP - 1e-4, (f, pos)
                over_top.append(pos[2])
    assert over_top and min(over_top) < TOP + 0.02, min(over_top, default=None)
    assert lowest < 0.02, lowest  # and on the ground elsewhere


def test_no_visible_instance_jumps_and_every_jump_is_hidden_two_frames_each_side():
    fps = 30
    sc = _fresh(fps)
    _rain(sc, wind=(0.55, 0.0))
    frames = [(_at(sc, f, "Rain"), _at(sc, f, "Rain splash")) for f in range(1, 76)]
    splash_speed = math.hypot(particles.SPLASH_OUT, particles.SPLASH_UP[1])
    moved = 0
    for a, b in itertools.pairwise(frames):
        for which in (0, 1):
            prev, now = _shown(a[which]), _shown(b[which])
            for i in prev.keys() & now.keys():
                # a drop's streak is half a frame of travel
                travel = 2 * abs(now[i][1][2]) if which == 0 else splash_speed / fps
                step = math.dist(prev[i][0], now[i][0])
                assert step <= 1.5 * travel + 1e-5, (which, i, step, travel)
                moved += 1
    assert moved > 100
    jumps = 0
    for i in frames[0][0]:
        track = [(f[0][i][0][2], abs(f[0][i][1][2]) > 1e-9) for f in frames]
        for k in range(2, len(track) - 1):
            if track[k][0] > track[k - 1][0] + 0.2:  # it went back up: the frames k-2, k-1 and k, k+1 are hidden
                assert not any(track[j][1] for j in (k - 2, k - 1, k, k + 1)), (i, k, track[k - 2 : k + 2])
                jumps += 1
    assert jumps > 20


def test_steam_span_values_and_time_keys():
    sc = _fresh(24)
    info = particles.steam("Steam", (0, 0, 0.19), spans=[(24, 48), (96, None)])
    assert info["objects"] == ["Steam"] and info["controls"] == []
    obj = sc.objects["Steam"]
    assert obj["bsa_fx"] == "steam" and "volume" in bake.tags(obj)
    nodes = obj.data.materials[0].node_tree.nodes
    spans = {n.label: n for n in nodes if n.label.startswith("bsa span")}
    assert sorted(spans) == ["bsa span 0 from", "bsa span 0 to", "bsa span 1 from"]
    assert abs(spans["bsa span 0 from"].inputs["From Min"].default_value - 1.0) < 1e-5
    assert abs(spans["bsa span 0 to"].inputs["From Max"].default_value - 49 / 24) < 1e-5
    assert abs(spans["bsa span 1 from"].inputs["From Min"].default_value - 4.0) < 1e-5
    time = next(n for n in nodes if n.label == "bsa time")
    tree = obj.data.materials[0].node_tree
    for f in (0, 12, 48, 18000, 19200):
        sc.frame_set(f)
        value = tree.evaluated_get(bpy.context.evaluated_depsgraph_get()).nodes[time.name].outputs[0].default_value
        assert abs(value - f / 24) < 1e-3, (f, value)


def test_steam_is_always_on_without_spans():
    sc = _fresh()
    particles.steam("Steam", (0, 0, 0))
    assert not [n for n in sc.objects["Steam"].data.materials[0].node_tree.nodes if n.label.startswith("bsa span")]


def test_time_keys_follow_the_frame_rate_and_carry_on():
    for fps, base in ((24, 1.0), (30, 1.0), (30, 1.001)):
        sc = _fresh(fps, base)
        ctl = particles.dust("Dust", BOX)["controls"][0]
        for f in (0, 90, 18000, 20000):
            sc.frame_set(f)
            assert abs(sc.objects[ctl].location[0] - f * base / fps) < 1e-3, (fps, base, f)


def test_real_sizes_hold_in_centimetre_scenes_and_scaled_models():
    """The same real thing at three unit setups: the same instances, only measured in other units."""

    def shot(unit_length, scale):
        sc = _fresh(unit_length=unit_length)
        unit = scale / unit_length
        grown = tuple(tuple(v * unit for v in c) for c in RAIN_BOX)
        particles.dust("Dust", grown, scale=scale, haze=0.1)
        _rain(sc, unit=unit, box=grown, scale=scale)
        particles.steam("Steam", (0, 0, 0), scale=scale)
        steam = sc.objects["Steam"]
        seen = {n: _at(sc, 33, n) for n in ("Dust", "Rain", "Rain splash")}
        haze = sc.objects["Dust haze"].data.materials[0].node_tree.nodes
        density = next(n for n in haze if n.type == "PRINCIPLED_VOLUME").inputs["Density"].default_value
        return unit, seen, max(v.co.z for v in steam.data.vertices), density

    _, base, base_top, base_density = shot(1.0, 1.0)
    for unit_length, scale in ((0.01, 1.0), (1.0, 10.0)):
        unit, seen, top, density = shot(unit_length, scale)
        assert abs(top / unit - base_top) < 1e-5 and abs(density * unit - base_density) < 1e-5
        for name, want in base.items():
            assert len(seen[name]) == len(want), name
            for i, (pos, size) in want.items():
                got_pos, got_size = seen[name][i]
                assert math.dist([c / unit for c in got_pos], pos) < 2e-3, (name, i, pos, got_pos)
                assert math.dist([c / unit for c in got_size], size) < 2e-4, (name, i, size, got_size)


def test_volume_quality_is_raised_never_lowered():
    sc = _fresh()
    engine = sc.render.engine
    sc.eevee.volumetric_tile_size, sc.eevee.volumetric_samples = "16", 64
    sc.eevee.use_volumetric_shadows = False
    notes = particles.steam("Steam", (0, 0, 0))["notes"]
    assert len(notes) == 3, notes
    assert sc.eevee.volumetric_tile_size == "2" and sc.eevee.volumetric_samples == 128
    assert sc.eevee.use_volumetric_shadows
    sc.eevee.volumetric_tile_size, sc.eevee.volumetric_samples = "1", 200
    assert particles.dust("Dust", BOX, haze=0.1)["notes"] == []
    assert sc.eevee.volumetric_tile_size == "1" and sc.eevee.volumetric_samples == 200
    assert sc.render.engine == engine


def test_rain_turns_cycles_object_motion_blur_off():
    sc = _fresh()
    for name in particles.rain("Rain", RAIN_BOX)["objects"]:
        ob = sc.objects[name]
        if hasattr(ob, "cycles") and hasattr(ob.cycles, "use_motion_blur"):
            assert not ob.cycles.use_motion_blur, name
    assert particles.rain("Dry", RAIN_BOX, splashes=False)["objects"] == ["Dry"]


def test_fingerprints_change_with_the_seed_and_the_frames():
    def prints(seed):
        sc = _fresh()
        particles.dust("Dust", BOX, seed=seed)
        particles.rain("Rain", RAIN_BOX, seed=seed)
        particles.steam("Steam", (0, 0, 0), seed=seed)
        return scene_fingerprints(sc, [Span("a", 1, 3), Span("b", 4, 6)])

    one, again, other = prints(1), prints(1), prints(2)
    assert one == again
    assert one["a"] != one["b"]
    assert one["a"] != other["a"] and one["b"] != other["b"]


def test_bad_arguments_say_what_and_build_nothing():
    _fresh()
    bad = [
        ("box", lambda: particles.dust("A", None)),
        ("density", lambda: particles.dust("A", BOX, density="many")),
        ("density", lambda: particles.dust("A", BOX, density=0)),
        ("200,000", lambda: particles.dust("A", BOX, density=1e9)),
        ("haze", lambda: particles.dust("A", BOX, haze=float("nan"))),
        ("seed", lambda: particles.dust("A", BOX, seed=1.5)),
        ("scale", lambda: particles.dust("A", BOX, scale=True)),
        ("at", lambda: particles.steam("A", (0, 0))),
        ("height", lambda: particles.steam("A", (0, 0, 0), height=0)),
        ("radius", lambda: particles.steam("A", (0, 0, 0), radius=None)),
        ("nozzle", lambda: particles.steam("A", (0, 0, 0), nozzle=float("inf"))),
        ("spans", lambda: particles.steam("A", (0, 0, 0), spans=[(9, 2)])),
        ("rate", lambda: particles.rain("A", RAIN_BOX, rate=-1)),
        ("200,000", lambda: particles.rain("A", RAIN_BOX, rate=1000)),
        ("wind", lambda: particles.rain("A", RAIN_BOX, wind=1.0)),
        ("wind", lambda: particles.rain("A", RAIN_BOX, wind=(99, 0))),
        ("blockers", lambda: particles.rain("A", RAIN_BOX, blockers=["Cube"])),
        ("splashes", lambda: particles.rain("A", RAIN_BOX, splashes=1)),
    ]
    for word, call in bad:
        try:
            call()
        except ValueError as exc:
            assert word in str(exc), (word, str(exc))
        else:
            raise AssertionError(f"{word}: no error")
    assert not bpy.data.objects and not bpy.data.materials and not bpy.data.node_groups


def test_an_effect_is_no_subject_no_ground_and_nothing_labels_keep_off():
    from bsa.blender import anchors, checks, sets
    from bsa.timeline import Span, Timeline

    def scene(tagged):
        sc = _fresh()
        cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
        sc.collection.objects.link(cam)
        cam.location, cam.rotation_euler = (0, -4, 0.5), (math.pi / 2, 0, 0)
        sc.camera = cam
        sc.render.resolution_x, sc.render.resolution_y = 1080, 1920
        bpy.ops.mesh.primitive_cube_add(size=0.2, location=(0, 1.0, 0.5))  # behind the steam on screen
        prop = bpy.context.object
        prop.name = "Jar"
        prop["bsa_tags"] = "set:prop"
        steam = sc.objects[particles.steam("Steam", (0, 0, 0.1))["objects"][0]]
        if not tagged:
            del steam["bsa_fx"]
        return sc, steam

    def clearance(sc):
        found = checks.run_checks(sc, Timeline(30, 10, [Span("s1", 1, 10)], [], []))
        return [f for f in found if f.check == "set_clearance"]

    sc, steam = scene(tagged=False)
    assert clearance(sc) and steam in sets._subjects(sc, None)  # a plain box there would count
    plain = anchors.scenery_boxes(sc, 1, 1)["boxes"][0]
    sc, steam = scene(tagged=True)
    assert not clearance(sc) and steam not in sets._subjects(sc, None)
    assert len(anchors.scenery_boxes(sc, 1, 1)["boxes"][0]) == len(plain) - 1


def test_haze_does_not_lie_on_the_box_faces():
    for unit_length, density in ((1.0, 500), (0.01, 5e8)):  # a box in metres, and the same numbers in centimetres
        sc = _fresh(unit_length=unit_length)
        particles.dust("Dust", BOX, density=density, haze=0.1)
        zs = [v.co.z for v in sc.objects["Dust haze"].data.vertices]
        assert 0.0 < min(zs) <= 0.0121 and 1.1879 <= max(zs) < 1.2, (unit_length, zs)


def test_a_camera_inside_the_haze_is_not_under_the_ground():
    from bsa.blender import camera

    sc = _fresh()
    particles.dust("Dust", BOX, density=500, haze=0.1)
    bpy.context.view_layer.update()
    assert camera._ground(sc, np.array([0.0, 0.0, 0.5])) is None
    del sc.objects["Dust haze"]["bsa_fx"]
    assert camera._ground(sc, np.array([0.0, 0.0, 0.5])) is not None  # a plain box there does count
