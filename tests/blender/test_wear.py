"""Wear on Principled materials (bsa.blender.wear): what it adds, that remove puts the material back, what it skips,
real sizes on scaled objects and in centimetre scenes, and the restyle round trip. Nothing renders."""

import json
import math
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kitfix import KIT

from bsa.blender import look, styles, wear
from bsa.kit import kit_from

STAINS = [((0.035, -0.115, 0.055), 0.10, 0.016)]


def _fresh():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    return bpy.context.scene


def _value(v):
    if isinstance(v, str):
        return v
    try:
        return tuple(round(float(c), 6) for c in v)
    except TypeError:
        return round(float(v), 6)


def _snap(mat):
    """Every node with its settings and input values, and every link."""
    nodes = sorted(
        (n.name, n.bl_idname, getattr(n, "operation", ""),
         tuple((s.identifier, _value(s.default_value)) for s in n.inputs
               if hasattr(s, "default_value") and s.type in ("VALUE", "VECTOR", "RGBA", "ROTATION")))
        for n in mat.node_tree.nodes
    )  # fmt: skip
    links = sorted((ln.from_node.name, ln.from_socket.identifier, ln.to_node.name, ln.to_socket.identifier)
                   for ln in mat.node_tree.links)  # fmt: skip
    return nodes, links


def _worn_nodes(mat):
    return [n for n in mat.node_tree.nodes if wear.STAMP in n]


def _bsdf(mat):
    return next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")


def _upstream(socket):
    """Every node feeding `socket`."""
    seen, todo = set(), [ln.from_node for ln in socket.links]
    while todo:
        node = todo.pop()
        if node.name not in seen:
            seen.add(node.name)
            todo += [ln.from_node for s in node.inputs for ln in s.links]
    return seen


def _cube(name="c", size=1.0, mats=()):
    bpy.ops.mesh.primitive_cube_add(size=size)
    obj = bpy.context.object
    obj.name = name
    for m in mats:
        obj.data.materials.append(m)
    return obj


def _raises(fn, *parts):
    try:
        fn()
    except ValueError as exc:
        for part in parts:
            assert part in str(exc), (part, str(exc))
        return
    raise AssertionError("no ValueError")


def test_amount_zero_changes_nothing_and_removes_earlier_wear():
    _fresh()
    mat = look.material("m", (0.5, 0.5, 0.5))
    clean = _snap(mat)
    got = wear.add(mat, 0)
    assert got == {"material": "m", "applied": False, "reason": "amount is 0"}
    assert _snap(mat) == clean and wear.STAMP not in mat
    wear.add(mat, 0.5)
    assert _snap(mat) != clean
    wear.add(mat, 0.0)
    assert _snap(mat) == clean and wear.STAMP not in mat


def test_add_and_remove_leave_the_same_nodes_links_and_values():
    _fresh()
    for mat in (look.material("plain", (0.6, 0.1, 0.05), 0.35), look.kit_material("wood", "matte", "#B0855A", "wood")):
        clean = _snap(mat)
        got = wear.add(mat, 0.6, seed=2, stains=STAINS)
        assert got["applied"] and not got["reason"], got
        assert _worn_nodes(mat) and json.loads(mat[wear.STAMP])["amount"] == 0.6
        for name in wear.PRINCIPLED_INPUTS:
            assert _bsdf(mat).inputs[name].is_linked, name
        assert wear.remove(mat) is True
        assert _snap(mat) == clean, mat.name
        assert wear.STAMP not in mat and wear.remove(mat) is False


def test_adding_twice_is_adding_once():
    _fresh()
    mat = look.kit_material("wood", "matte", "#B0855A", "wood")
    wear.add(mat, 0.6, seed=2, stains=STAINS)
    once = _snap(mat)
    wear.add(mat, 0.9, seed=5)
    wear.add(mat, 0.6, seed=2, stains=STAINS)
    assert _snap(mat) == once


def test_linked_roughness_texture_and_normal_map_are_kept():
    _fresh()
    mat = look.material("m", (0.5, 0.5, 0.5))
    nt, bsdf = mat.node_tree, _bsdf(mat)
    tex = nt.nodes.new("ShaderNodeTexImage")
    nmap = nt.nodes.new("ShaderNodeNormalMap")
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Roughness"])
    nt.links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])
    clean = _snap(mat)
    assert wear.add(mat, 0.5)["applied"]
    assert tex.name in _upstream(bsdf.inputs["Roughness"])
    bump = nt.nodes["wear bump"]
    assert nmap.name in _upstream(bump.inputs["Normal"]) and bsdf.inputs["Normal"].links[0].from_node == bump
    wear.remove(mat)
    assert _snap(mat) == clean
    assert bsdf.inputs["Roughness"].links[0].from_node == tex


def test_without_a_linked_normal_the_bump_keeps_the_mesh_normal():
    _fresh()
    mat = look.material("m", (0.5, 0.5, 0.5))
    wear.add(mat, 0.5)
    assert not mat.node_tree.nodes["wear bump"].inputs["Normal"].is_linked


def _skipped(mat, part):
    before = _snap(mat)
    got = wear.add(mat, 0.5)
    assert got["applied"] is False and part in got["reason"], got
    assert _snap(mat) == before and wear.STAMP not in mat, got


def test_skip_surface_that_is_not_one_principled_wired_straight():
    _fresh()
    for kind in ("emission", "mix", "two", "none"):
        mat = look.material(kind, (0.5, 0.5, 0.5))
        nt = mat.node_tree
        out = next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL")
        if kind == "emission":
            nt.links.new(nt.nodes.new("ShaderNodeEmission").outputs[0], out.inputs["Surface"])
        elif kind == "mix":
            mix = nt.nodes.new("ShaderNodeMixShader")
            nt.links.new(_bsdf(mat).outputs[0], mix.inputs[1])
            nt.links.new(mix.outputs[0], out.inputs["Surface"])
        elif kind == "two":
            out.target = "EEVEE"
            other = nt.nodes.new("ShaderNodeOutputMaterial")
            other.target = "CYCLES"
            nt.links.new(nt.nodes.new("ShaderNodeBsdfPrincipled").outputs[0], other.inputs["Surface"])
        else:
            nt.links.remove(out.inputs["Surface"].links[0])
        _skipped(mat, "Principled")


def test_two_outputs_fed_by_the_same_principled_wear():
    _fresh()
    mat = look.material("m", (0.5, 0.5, 0.5))
    nt = mat.node_tree
    next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL").target = "EEVEE"
    other = nt.nodes.new("ShaderNodeOutputMaterial")
    other.target = "CYCLES"
    nt.links.new(_bsdf(mat).outputs[0], other.inputs["Surface"])
    assert wear.add(mat, 0.5)["applied"]


def test_skip_keys_and_drivers_on_a_value():
    _fresh()
    for name in wear.NOT_ANIMATED:
        keyed = look.material(f"key {name}", (0.5, 0.5, 0.5))
        _bsdf(keyed).inputs[name].keyframe_insert("default_value", frame=1)
        _skipped(keyed, f"{name} has keys or a driver")
        driven = look.material(f"drive {name}", (0.5, 0.5, 0.5))
        _bsdf(driven).inputs[name].driver_add("default_value")
        _skipped(driven, f"{name} has keys or a driver")
    other = look.material("other", (0.5, 0.5, 0.5))
    _bsdf(other).inputs["IOR"].keyframe_insert("default_value", frame=1)
    assert wear.add(other, 0.5)["applied"]


def test_skip_library_material_and_material_without_nodes():
    _fresh()
    path = Path(tempfile.mkdtemp()) / "lib.blend"
    look.material("shared", (0.5, 0.5, 0.5)).use_fake_user = True
    bpy.ops.wm.save_as_mainfile(filepath=str(path))
    _fresh()
    with bpy.data.libraries.load(str(path), link=True) as (_src, dst):
        dst.materials = ["shared"]
    mat = dst.materials[0]
    assert mat.library is not None
    _skipped(mat, "library")
    assert wear.remove(mat) is False
    # Blender 5 gives every material a node tree, so the no-tree case is checked on the rule itself
    assert "no node tree" in wear._skip_reason(SimpleNamespace(library=None, node_tree=None, use_nodes=False))


def test_two_seeds_differ_and_one_seed_repeats():
    _fresh()
    a, b, c = (look.material(n, (0.5, 0.5, 0.5)) for n in "abc")
    wear.add(a, 0.5, seed=1, stains=STAINS)
    wear.add(b, 0.5, seed=1, stains=STAINS)
    wear.add(c, 0.5, seed=2, stains=STAINS)
    assert _snap(a) == _snap(b)
    assert _snap(a) != _snap(c)
    big = look.material("big", (0.5, 0.5, 0.5))
    wear.add(big, 0.5, seed=10**9)
    moved = big.node_tree.nodes["wear seed"].inputs[1].default_value
    assert all(0 <= v < wear.SEED_SPAN_M for v in moved), tuple(moved)


def test_paint_scratches_lighten_and_dust_reads_the_object_normal():
    _fresh()
    mat = look.material("paint", (0.45, 0.06, 0.035), 0.35)
    wear.add(mat, 1.0)
    nt = mat.node_tree
    tone = nt.nodes["wear scratch tone"]
    assert abs(tone.inputs[0].default_value - wear.SCRATCH_LIGHTEN) < 1e-6
    paint = nt.nodes["wear scratch paint"]
    factor = next(s for s in paint.inputs if s.identifier == "Factor_Float")
    assert factor.is_linked and tone.name in _upstream(next(s for s in paint.inputs if s.identifier == "B_Color"))
    assert not [n for n in nt.nodes if n.type == "NEW_GEOMETRY"], "dust must not use the world normal"
    coords = next(n for n in _worn_nodes(mat) if n.type == "TEX_COORD")
    assert coords.outputs["Normal"].is_linked and coords.name in _upstream(nt.nodes["wear dust up"].inputs[0])


def _sizes(obj, at):
    """(object units -> real metres, Blender units per real metre of bump, the stain source in real metres, every
    other constant of the wear)."""
    got = wear.add_to(obj, 0.5, seed=4, stains=[(at, 0.10, 0.016)], scale=obj.get("s", 1.0))
    assert got[0]["applied"], got
    nodes = obj.material_slots[0].material.node_tree.nodes
    metres = tuple(nodes["wear metres"].inputs[1].default_value)
    distance = nodes["wear bump"].inputs["Distance"].default_value
    source = tuple(nodes["wear stain from"].inputs[1].default_value)
    skip = {"wear metres", "wear bump", "wear stain from"}
    rest = [(n[0], n[2], n[3]) for n in _snap(obj.material_slots[0].material)[0]
            if n[0] not in skip and n[0] not in ("Principled BSDF", "Material Output")]  # fmt: skip
    return metres, distance, source, rest


def test_scaled_objects_and_centimetre_scenes_keep_real_sizes():
    """A 1 m cube built three ways, and one 100 times life size: the same real sizes."""
    cases = (  # mesh size, object scale, scale_length, scale=, the stain source in object units
        (1.0, 1.0, 1.0, 1.0, (0.1, 0.0, 0.2)),
        (0.5, 2.0, 1.0, 1.0, (0.05, 0.0, 0.1)),
        (100.0, 1.0, 0.01, 1.0, (10.0, 0.0, 20.0)),
        (100.0, 1.0, 1.0, 100.0, (10.0, 0.0, 20.0)),
    )
    base = None
    for size, factor, scale_length, scale, at in cases:
        sc = _fresh()
        sc.unit_settings.scale_length = scale_length
        obj = _cube(size=size, mats=[look.material("m", (0.5, 0.5, 0.5))])
        obj.scale = (factor,) * 3
        obj["s"] = scale
        metres, distance, source, rest = _sizes(obj, at)
        unit = factor * scale_length / scale  # real metres per object unit
        assert all(math.isclose(v, unit, rel_tol=1e-5) for v in metres), (metres, unit)
        assert math.isclose(distance, scale / scale_length, rel_tol=1e-5), (distance, scale, scale_length)
        assert all(math.isclose(a, b, abs_tol=1e-6) for a, b in zip(source, (0.1, 0.0, 0.2))), source
        base = base or rest
        assert rest == base, [(a, b) for a, b in zip(rest, base) if a != b]


def test_up_and_down_follow_an_object_turned_90_degrees():
    _fresh()
    mats = [look.material(n, (0.5, 0.5, 0.5)) for n in ("turned", "given")]
    obj = _cube(mats=mats[:1])
    obj.rotation_euler = (math.radians(90), 0, 0)  # world +Z is the object's +Y
    wear.add_to(obj, 0.5, stains=STAINS)
    args = json.loads(mats[0][wear.STAMP])
    assert all(math.isclose(a, b, abs_tol=1e-5) for a, b in zip(args["up"], (0, 1, 0))), args["up"]
    assert all(math.isclose(a, b, abs_tol=1e-5) for a, b in zip(args["stains"][0]["down"], (0, -1, 0))), args
    dot = mats[0].node_tree.nodes["wear dust up"].inputs[1].default_value
    assert all(math.isclose(a, b, abs_tol=1e-5) for a, b in zip(dot, (0, 1, 0))), tuple(dot)
    other = _cube("other", mats=mats[1:])
    other.rotation_euler = obj.rotation_euler
    at = STAINS[0][0]
    wear.add_to(other, 0.5, stains=[wear.Stain(at, down=(0, 0, -1)), {"at": at}])
    downs = [s["down"] for s in json.loads(mats[1][wear.STAMP])["stains"]]
    assert downs[0] == [0.0, 0.0, -1.0], "a down the caller gave is kept"
    assert math.isclose(downs[1][1], -1.0, abs_tol=1e-5), downs


def test_add_to_wears_every_slot():
    _fresh()
    obj = _cube(mats=[look.material("a", (0.5, 0.5, 0.5)), look.material("b", (0.2, 0.2, 0.2))])
    obj.data.materials.append(None)
    got = wear.add_to(obj, 0.4)
    assert [r["material"] for r in got] == ["a", "b", None]
    assert [r["applied"] for r in got] == [True, True, False] and got[2]["reason"]


def test_bad_arguments_raise_and_change_nothing():
    _fresh()
    mat = look.material("m", (0.5, 0.5, 0.5))
    obj = _cube(mats=[mat])
    clean = _snap(mat)
    at = (0, 0, 0)
    bad = {
        "amount": (None, "1", True, -0.1, 1.1, float("nan"), float("inf")),
        "seed": (None, "1", True, 1.5, float("nan")),
        "scale": (None, "1", True, 0, -1, float("nan"), float("inf")),
        "unit_m": (None, "1", True, 0, -1, float("nan"), (1, 1), (1, 0, 1), (1, 1, float("inf"))),
        "up": (None, "z", True, (0, 0), (0, 0, 0), (0, 0, float("nan")), (True, 0, 1)),
        "tint": (None, "red", True, (1, 0), (0, 0, 2), (0, 0, float("nan"))),
        "stains": (None, "x", True, [None], [("a", 0.1, 0.1)], [(at, 0, 0.1)], [(at, 0.1, float("inf"))],
                   [(at, True, 0.1)], [(at, 0.1, 0.1, (0, 0, 0))], [{"at": at, "size": 1}], [{"length": 1}]),
    }  # fmt: skip
    for name, values in bad.items():
        part = "stain" if name == "stains" else name  # a stain's own fields are named "stain at" and so on
        for value in values:
            kwargs = {"amount": 0.5, name: value}
            _raises(lambda k=kwargs: wear.add(mat, k.pop("amount"), **dict(k)), part)
            if name not in ("unit_m", "up"):
                kwargs = {"amount": 0.5, name: value}
                _raises(lambda k=kwargs: wear.add_to(obj, k.pop("amount"), **dict(k)), part)
            assert _snap(mat) == clean and wear.STAMP not in mat, (name, value)
    _raises(lambda: wear.add(None, 0.5), "mat")
    _raises(lambda: wear.add_to(None, 0.5), "obj")
    _raises(lambda: wear.remove("m"), "mat")
    obj.scale = (1, 0, 1)
    _raises(lambda: wear.add_to(obj, 0.5), "obj")
    assert _snap(mat) == clean


def test_restore_builds_it_again_from_the_stamp():
    _fresh()
    mat = look.material("m", (0.5, 0.5, 0.5))
    assert wear.restore(mat) is False and wear.restore(None) is False
    wear.add(mat, 0.5, seed=3, stains=STAINS, scale=2.0, unit_m=(1.0, 2.0, 3.0), up=(0, 1, 0))
    worn = _snap(mat)
    stamp = mat[wear.STAMP]
    look._principled(mat)  # a rebuild: the nodes are gone, the stamp is not
    look._set(_bsdf(mat), "Base Color", (0.5, 0.5, 0.5, 1.0))
    assert wear.restore(mat) is True
    assert _snap(mat) == worn and mat[wear.STAMP] == stamp


def _styled_scene():
    sc = _fresh()
    mats = [look.kit_material("painted", "plastic", "#D9483B"), look.kit_material("steel", "metal", "#A0A4A8")]
    for i, mat in enumerate(mats):
        _cube(f"part{i}", size=0.2, mats=[mat]).location.x = i * 0.3
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    cam.location = (0, -2, 1)
    sc.collection.objects.link(cam)
    sc.camera = cam
    return sc, mats


def _apply(sc, style):
    styles.apply(sc, kit_from({**KIT, "style": style}))


def test_restyle_realistic_toon_realistic_brings_the_wear_back():
    sc, mats = _styled_scene()
    _apply(sc, "realistic")
    for i, mat in enumerate(mats):
        assert wear.add(mat, 0.6, seed=i, stains=STAINS)["applied"]
    worn = [_snap(m) for m in mats]
    _apply(sc, "toon")
    for mat in mats:
        assert not _worn_nodes(mat) and wear.STAMP in mat, mat.name
    _apply(sc, "realistic")
    assert [_snap(m) for m in mats] == worn
    _apply(sc, "realistic")
    assert [_snap(m) for m in mats] == worn


def test_a_scene_with_no_stamps_is_restyled_as_before():
    sc, mats = _styled_scene()
    real = wear.restore
    wear.restore = lambda mat: False  # the styles without any wear code
    try:
        _apply(sc, "realistic")
        before = [_snap(m) for m in mats]
    finally:
        wear.restore = real
    _apply(sc, "realistic")
    assert [_snap(m) for m in mats] == before
    assert not any(_worn_nodes(m) or wear.STAMP in m for m in mats)
