"""Optional wear on a Principled material: uneven gloss, hairline scratches, dust on the faces that look up, and stains
running down from a named point. Off unless asked for: nothing here runs on its own.

    wear.add_to(obj, 0.5, seed=3, stains=[((0.03, -0.11, 0.05), 0.10, 0.016)])   # every material slot
    wear.remove(obj.data.materials[0])                                          # the material exactly as it was

The wear sits between the material's own values (or the links into Base Color, Roughness, Metallic and Normal, which
stay as its input) and the Principled BSDF, so `remove` puts it back. The arguments are stamped on the material, so
`restore` can build it again after a restyle. Every length here is in metres of the real thing: object coordinates are
multiplied by `unit_m` / `scale` before anything is measured, and `scale` enlarges every length for a model built
bigger than life. A material shared by objects of different sizes keeps one set of sizes: give each its own copy."""

from __future__ import annotations

import json
import math
import numbers
from dataclasses import dataclass

import bpy
from mathutils import Vector

from bsa.blender.bake import _fcurves

STAMP = "bsa_wear"  # on a material: the arguments as JSON. On a node: it is part of the wear
WEAR_IN = "bsa_wear_in"  # on a reroute: the Principled input whose own link it carries into the wear
PRINCIPLED_INPUTS = ("Base Color", "Roughness", "Metallic", "Normal")
NOT_ANIMATED = ("Base Color", "Roughness", "Metallic")  # wear copies these values, so they must hold still

TINT = (0.12, 0.07, 0.035, 1.0)  # stain colour
SEED_STEP = (7.31, 3.17, 5.77)  # metres the noise moves per seed, per axis
SEED_SPAN_M = 97.0  # the move wraps here, so a big seed keeps the noise's fine detail
CLOUD = (14.0, 4.0)  # noise scale (per metre), detail: the uneven gloss and grime
FINE = (160.0, 3.0)
NOISE_ROUGHNESS = 0.55
# Scratches: (angle, noise frequency across, along), three directions. A ridge is where a stretched noise crosses 0.5.
SCRATCH_LAYERS = ((0.35, 62.0, 3.0), (1.9, 85.0, 5.0), (2.75, 48.0, 2.5))
SCRATCH_PROBE = 0.05  # offset for the noise's slope
SCRATCH_MIN_SLOPE = 0.05
SCRATCH_WIDTH = 0.02  # half width of a ridge, in the stretched noise's units
SCRATCH_SLOPE_FROM = (0.15, 0.4)  # flat noise makes blotches, not lines
SCRATCH_KEEP = (0.52, 0.62)  # a mask that breaks the lines up
SCRATCH_MASK = (9.0, 4.0, 9.1, 2.0)  # noise scale, added per layer; metres between layers' masks; detail
SCRATCH_ROUGH = 0.40  # roughness added along a scratch, x amount
SCRATCH_PAINT = 0.45  # on paint: share of a lighter tone along a scratch, x amount x (1 - metallic)
SCRATCH_LIGHTEN = 0.5  # the lighter tone: this far from the base colour to white
SCRATCH_DEPTH = -0.00006  # bump, metres
DIRT_COLOUR = (0.05, 0.045, 0.04, 1.0)
DIRT_FROM = (0.35, 0.7)
DIRT_SHARE = 0.22  # x amount
CLOUD_ROUGH, FINE_ROUGH = (0.45, 0.55), (0.5, 0.28)  # (centre, roughness swing x amount)
DUST_COLOUR = (0.42, 0.37, 0.31, 1.0)
DUST_UP = (0.6, 0.98)  # dot of the normal with up: none below the first, full above the second
DUST_PATCH = (0.7, 0.3)  # share of cloud and fine noise in the dust's patchiness
DUST_PATCH_FROM = (0.38, 0.62, 0.25)  # noise range, and the share left where it is thinnest
DUST_SHARE = 0.38  # x amount
DIRTY_ROUGH = 0.5  # roughness added where dust or a stain lies
STAIN_STRENGTH = 1.15  # x amount, at most 1
STAIN_WOBBLE = (26.0, 3.0, 0.35, 2.2)  # noise scale, detail, stretch along down; sideways move x width
STAIN_HALF_WIDTH = (0.45, 0.9)  # x width: at the source, and added per length travelled
STAIN_START = (-0.002, 0.004)  # metres below the source where the stain fades in
STAIN_END = 0.15  # share of the length where it starts to fade out
STAIN_STREAKS = (210.0, 3.0, 0.12, 0.3, 0.62, 0.35)  # noise scale, detail, stretch along down; range; thinnest share
WAVE_HEIGHT = (6.0, 1.0, 0.0016)  # noise scale, detail, bump height in metres: an uneven surface


class _DefaultDown(tuple):
    """The default down, told apart from one the caller passed: `add_to` replaces it with the world's down."""


DOWN = _DefaultDown((0.0, 0.0, -1.0))


@dataclass(frozen=True)
class Stain:
    """A stain running from `at` (object units, the object's own space) toward `down` (a direction in that space),
    `length` and `width` in metres of the real thing. Give it a visible source: a rivet, a seam, a hole."""

    at: tuple
    length: float = 0.10
    width: float = 0.016
    down: tuple = DOWN


# --- arguments ----------------------------------------------------------------------------------------------------


def _bad(name: str, value, allowed: str) -> ValueError:
    return ValueError(f"{name} {value!r} is not allowed: give {allowed}")


def _is_number(value) -> bool:
    return isinstance(value, numbers.Real) and not isinstance(value, bool) and math.isfinite(value)


def _number(name: str, value, lo: float = 0.0, hi: float = math.inf) -> float:
    """`value` as a float from `lo` to `hi`; with no `hi`, over `lo`."""
    allowed = f"a number greater than {lo:g}" if hi == math.inf else f"a number from {lo:g} to {hi:g}"
    if not _is_number(value) or not (lo < value if hi == math.inf else lo <= value <= hi):
        raise _bad(name, value, allowed)
    return float(value)


def _vector(name: str, value, direction: bool = False) -> list[float]:
    allowed = "3 finite numbers" + (", not all zero" if direction else "")
    try:
        out = None if isinstance(value, str | dict) else list(value)
    except TypeError:
        out = None
    if out is None or len(out) != 3 or not all(_is_number(v) for v in out) or (direction and not any(out)):
        raise _bad(name, value, allowed)
    return [float(v) for v in out]


def _units(value) -> list[float]:
    if _is_number(value) or isinstance(value, bool | str) or value is None:
        return [_number("unit_m", value)] * 3
    out = _vector("unit_m", value)
    if min(out) <= 0:
        raise _bad("unit_m", value, "a number greater than 0, or 3 of them")
    return out


def _colour(value) -> list[float]:
    try:
        out = None if isinstance(value, str | dict) else list(value)
    except TypeError:
        out = None
    if out is None or len(out) not in (3, 4) or not all(_is_number(v) and 0 <= v <= 1 for v in out):
        raise _bad("tint", value, "3 or 4 numbers from 0 to 1")
    return [float(v) for v in out[:3]] + [1.0]


def _stain(value) -> Stain:
    allowed = "a Stain, or a tuple or dict of at, length, width, down"
    if isinstance(value, Stain):
        stain = value
    else:
        try:
            stain = Stain(**value) if isinstance(value, dict) else Stain(*value)
        except TypeError:
            raise _bad("stains", value, allowed) from None
    down = stain.down if stain.down is DOWN else tuple(_vector("stain down", stain.down, direction=True))
    return Stain(tuple(_vector("stain at", stain.at)), _number("stain length", stain.length),
                 _number("stain width", stain.width), down)  # fmt: skip


def _stains(value) -> list[Stain]:
    if not isinstance(value, list | tuple):
        raise _bad("stains", value, "a list of stains")
    return [_stain(v) for v in value]


def _arguments(amount, seed, stains, scale, unit_m, up, tint, scale_length) -> dict:
    """Every argument checked, as plain JSON values: what the stamp holds."""
    if not isinstance(seed, numbers.Integral) or isinstance(seed, bool):
        raise _bad("seed", seed, "a whole number")
    return {
        "amount": _number("amount", amount, 0.0, 1.0),
        "seed": int(seed),
        "stains": [{"at": list(s.at), "length": s.length, "width": s.width, "down": list(s.down)}
                   for s in _stains(stains)],
        "scale": _number("scale", scale),
        "unit_m": _units(unit_m),
        "up": _vector("up", up, direction=True),
        "tint": _colour(tint),
        "scale_length": _number("scale_length", scale_length),
    }  # fmt: skip


# --- what can be worn ---------------------------------------------------------------------------------------------


def _surface(nt):
    """The one Principled BSDF wired straight to the output(s), or None."""
    found = set()
    for node in nt.nodes:
        if node.type == "OUTPUT_MATERIAL" and node.inputs["Surface"].is_linked:
            found.add(node.inputs["Surface"].links[0].from_node)
    if len(found) != 1:
        return None
    node = found.pop()
    return node if node.type == "BSDF_PRINCIPLED" else None


def _animated_paths(nt) -> set[str]:
    anim = nt.animation_data
    if anim is None:
        return set()
    actions = [anim.action] + [strip.action for track in anim.nla_tracks for strip in track.strips]
    paths = {fc.data_path for action in actions if action is not None for fc in _fcurves(action)}
    return paths | {fc.data_path for fc in anim.drivers}


def _skip_reason(mat) -> str:
    """Why `mat` is left untouched, or "" when it can wear."""
    if mat.library is not None:
        return "it is linked from a library: make it local first"
    if mat.node_tree is None or (bpy.app.version < (5, 0, 0) and not mat.use_nodes):
        return "it has no node tree"
    bsdf = _surface(mat.node_tree)
    if bsdf is None:
        return "its surface is not one Principled BSDF wired straight to the output"
    paths = _animated_paths(mat.node_tree)
    for name in NOT_ANIMATED:
        socket = bsdf.inputs[name]
        if {socket.path_from_id("default_value"), f'nodes["{bsdf.name}"].inputs["{name}"].default_value'} & paths:
            return f"its {name} has keys or a driver"
    return ""


# --- the nodes ----------------------------------------------------------------------------------------------------


class _Nodes:
    """Small node helpers; every node made is tagged as wear. Values are output sockets or plain numbers."""

    def __init__(self, nt):
        self.nt = nt

    def add(self, kind: str, name: str | None = None, **props):
        node = self.nt.nodes.new(kind)
        node[STAMP] = True
        if name:
            node.name = f"wear {name}"
        for key, value in props.items():
            setattr(node, key, value)
        return node

    def put(self, socket, value) -> None:
        if isinstance(value, bpy.types.NodeSocket):
            self.nt.links.new(value, socket)
        else:
            socket.default_value = value

    def math(self, operation: str, a, b=0.0, c=0.0, clamp: bool = False):
        node = self.add("ShaderNodeMath", operation=operation, use_clamp=clamp)
        for i, value in enumerate((a, b, c)):
            self.put(node.inputs[i], value)
        return node.outputs[0]

    def vector(self, operation: str, a, b=(0.0, 0.0, 0.0), name: str | None = None):
        node = self.add("ShaderNodeVectorMath", name, operation=operation)
        self.put(node.inputs[0], a)
        self.put(node.inputs[1], b)
        return node.outputs["Value" if operation in ("LENGTH", "DOT_PRODUCT") else "Vector"]

    def scaled(self, vector, factor):
        node = self.add("ShaderNodeVectorMath", operation="SCALE")
        self.put(node.inputs[0], vector)
        self.put(node.inputs["Scale"], factor)
        return node.outputs["Vector"]

    def noise(self, vector, scale: float, detail: float):
        node = self.add("ShaderNodeTexNoise")
        for name, value in (("Vector", vector), ("Scale", scale), ("Detail", detail), ("Roughness", NOISE_ROUGHNESS)):
            self.put(node.inputs[name], value)
        return node.outputs[0]

    def ramp(self, x, a: float, b: float, lo: float = 0.0, hi: float = 1.0):
        node = self.add("ShaderNodeMapRange", interpolation_type="SMOOTHSTEP")
        for name, value in (("Value", x), ("From Min", a), ("From Max", b), ("To Min", lo), ("To Max", hi)):
            self.put(node.inputs[name], value)
        return node.outputs[0]

    def mix(self, factor, a, b, name: str | None = None):
        node = self.add("ShaderNodeMix", name, data_type="RGBA")

        def sock(sockets, ident):
            return next(s for s in sockets if s.identifier == ident)

        for ident, value in (("Factor_Float", factor), ("A_Color", a), ("B_Color", b)):
            self.put(sock(node.inputs, ident), value)
        return sock(node.outputs, "Result_Color")

    def separate(self, vector):
        node = self.add("ShaderNodeSeparateXYZ")
        self.put(node.inputs[0], vector)
        return node.outputs


def _input(nodes: _Nodes, bsdf, name: str):
    """What drives the Principled input now: its link (moved through a tagged reroute, so `remove` finds it again),
    or its own value."""
    socket = bsdf.inputs[name]
    if not socket.is_linked:
        return tuple(socket.default_value) if socket.type == "RGBA" else socket.default_value
    reroute = nodes.add("NodeReroute")
    reroute[WEAR_IN] = name
    nodes.nt.links.new(socket.links[0].from_socket, reroute.inputs[0])
    return reroute.outputs[0]


def _unit(v) -> Vector:
    return Vector(v).normalized()


def _scratches(n: _Nodes, p):
    """0..1: hairlines, the thin ridges of a stretched noise in three directions, broken up by a mask."""
    scratch = 0.0
    scale, per_layer, apart, detail = SCRATCH_MASK
    for k, (angle, across, along) in enumerate(SCRATCH_LAYERS):
        turn = n.add("ShaderNodeVectorRotate", rotation_type="EULER_XYZ")
        n.put(turn.inputs["Vector"], p)
        n.put(turn.inputs["Rotation"], (0.4 * k, 0.7 + angle, angle))
        q = n.vector("MULTIPLY", turn.outputs[0], (across, along, along))
        v0 = n.noise(q, 1.0, 0.0)
        v1 = n.noise(n.vector("ADD", q, (SCRATCH_PROBE, 0.0, 0.0)), 1.0, 0.0)
        slope = n.math("DIVIDE", n.math("ABSOLUTE", n.math("SUBTRACT", v1, v0)), SCRATCH_PROBE)
        distance = n.math("DIVIDE", n.math("ABSOLUTE", n.math("SUBTRACT", v0, 0.5)),
                          n.math("MAXIMUM", slope, SCRATCH_MIN_SLOPE))  # fmt: skip
        ridge = n.math("MULTIPLY", n.ramp(distance, 0.0, SCRATCH_WIDTH, 1.0, 0.0),
                       n.ramp(slope, *SCRATCH_SLOPE_FROM))  # fmt: skip
        mask = n.noise(n.vector("ADD", p, (k * apart, 0.0, 0.0)), scale + per_layer * k, detail)
        scratch = n.math("MAXIMUM", scratch, n.math("MULTIPLY", ridge, n.ramp(mask, *SCRATCH_KEEP)))
    return scratch


def _stretched(n: _Nodes, p, down: Vector, factor: float):
    """`p` squeezed by `factor` along `down`, so noise read there makes streaks that run down."""
    along = n.vector("DOT_PRODUCT", p, tuple(down))
    return n.vector("SUBTRACT", p, n.scaled(tuple(down), n.math("MULTIPLY", along, 1.0 - factor)))


def _stain_mask(n: _Nodes, p, metres, stain: dict, k: list[float], unit_m: list[float]):
    """0..1: one stain, widening and fading as it runs down from its source."""
    down = _unit([d * u for d, u in zip(stain["down"], unit_m)])
    axis = Vector((1.0, 0.0, 0.0)) if abs(down.x) < 0.9 else Vector((0.0, 1.0, 0.0))
    side = (axis - down * axis.dot(down)).normalized()
    length, width = stain["length"], stain["width"]
    d = n.vector("SUBTRACT", metres, tuple(a * f for a, f in zip(stain["at"], k)), name="stain from")
    along = n.vector("DOT_PRODUCT", d, tuple(down))
    t = n.math("DIVIDE", along, length)
    scale, detail, squeeze, sway = STAIN_WOBBLE
    wobble = n.math("MULTIPLY", n.math("SUBTRACT", n.noise(_stretched(n, p, down, squeeze), scale, detail), 0.5),
                    width * sway)  # fmt: skip
    across = n.vector("SUBTRACT", d, n.scaled(tuple(down), along))
    across = n.vector("ADD", across, n.scaled(tuple(side), wobble))
    start, grow = STAIN_HALF_WIDTH
    half = n.math("MULTIPLY_ADD", n.math("MAXIMUM", t, 0.0), width * grow, width * start)
    lateral = n.math("DIVIDE", n.vector("LENGTH", across), half)
    fade = n.math("MULTIPLY", n.ramp(along, *STAIN_START), n.ramp(t, STAIN_END, 1.0, 1.0, 0.0))
    body = n.math("MULTIPLY", n.ramp(lateral, 0.0, 1.0, 1.0, 0.0), fade)
    scale, detail, squeeze, lo, hi, thinnest = STAIN_STREAKS
    streaks = n.ramp(n.noise(_stretched(n, p, down, squeeze), scale, detail), lo, hi, thinnest, 1.0)
    return n.math("MULTIPLY", body, streaks)


def _build(mat, args: dict) -> None:
    nt = mat.node_tree
    n = _Nodes(nt)
    bsdf = _surface(nt)
    base, rough, metal = (_input(n, bsdf, name) for name in NOT_ANIMATED)
    normal = _input(n, bsdf, "Normal") if bsdf.inputs["Normal"].is_linked else None
    amount, unit_m = args["amount"], args["unit_m"]
    k = [u / args["scale"] for u in unit_m]  # object units -> metres of the real thing
    coords = n.add("ShaderNodeTexCoord")
    metres = n.vector("MULTIPLY", coords.outputs["Object"], tuple(k), name="metres")
    offset = tuple((args["seed"] * step) % SEED_SPAN_M for step in SEED_STEP)
    p = n.vector("ADD", metres, offset, name="seed")
    cloud, fine = n.noise(p, *CLOUD), n.noise(p, *FINE)
    scratch = _scratches(n, p)

    # dust: on faces whose own (object space) normal looks up, so it never slides on a turning part
    facing = n.vector("MULTIPLY", coords.outputs["Normal"], tuple(min(unit_m) / u for u in unit_m))
    facing = n.vector("NORMALIZE", facing)
    up = n.vector("DOT_PRODUCT", facing, tuple(_unit([a * u for a, u in zip(args["up"], unit_m)])), name="dust up")
    lo, hi, thinnest = DUST_PATCH_FROM
    patches = n.math("ADD", n.math("MULTIPLY", cloud, DUST_PATCH[0]), n.math("MULTIPLY", fine, DUST_PATCH[1]))
    dust = n.math("MULTIPLY", n.ramp(up, *DUST_UP), n.ramp(patches, lo, hi, thinnest, 1.0))
    dust = n.math("MULTIPLY", dust, DUST_SHARE * amount)

    stain = 0.0
    for spec in args["stains"]:
        stain = n.math("MAXIMUM", stain, _stain_mask(n, p, metres, spec, k, unit_m))
    if args["stains"]:
        stain = n.math("MULTIPLY", stain, min(1.0, STAIN_STRENGTH * amount))

    colour = n.mix(n.math("MULTIPLY", n.ramp(cloud, *DIRT_FROM), DIRT_SHARE * amount), base, DIRT_COLOUR)
    paint = n.math("SUBTRACT", 1.0, metal, clamp=True)
    lighter = n.mix(SCRATCH_LIGHTEN, base, (1.0, 1.0, 1.0, 1.0), name="scratch tone")
    share = n.math("MULTIPLY", n.math("MULTIPLY", scratch, SCRATCH_PAINT * amount), paint, clamp=True)
    colour = n.mix(share, colour, lighter, name="scratch paint")
    colour = n.mix(stain, colour, tuple(args["tint"]), name="stain colour")
    colour = n.mix(dust, colour, DUST_COLOUR, name="dust colour")

    r = rough
    for noise, (centre, swing) in ((cloud, CLOUD_ROUGH), (fine, FINE_ROUGH)):
        r = n.math("ADD", r, n.math("MULTIPLY", n.math("SUBTRACT", noise, centre), swing * amount))
    r = n.math("ADD", r, n.math("MULTIPLY", scratch, SCRATCH_ROUGH * amount))
    r = n.math("ADD", r, n.math("MULTIPLY", n.math("ADD", dust, stain), DIRTY_ROUGH), clamp=True)
    bare = n.math("SUBTRACT", 1.0, n.math("MAXIMUM", dust, stain), clamp=True)
    metallic = n.math("MULTIPLY", metal, bare)

    scale, detail, wave = WAVE_HEIGHT
    height = n.math("ADD", n.math("MULTIPLY", n.noise(p, scale, detail), wave),
                    n.math("MULTIPLY", scratch, SCRATCH_DEPTH))  # fmt: skip
    bump = n.add("ShaderNodeBump", "bump")
    n.put(bump.inputs["Height"], height)
    n.put(bump.inputs["Distance"], args["scale"] / args["scale_length"])  # Blender units per real metre
    n.put(bump.inputs["Strength"], amount)
    if normal is not None:
        n.put(bump.inputs["Normal"], normal)

    for name, socket in zip(PRINCIPLED_INPUTS, (colour, r, metallic, bump.outputs["Normal"])):
        n.put(bsdf.inputs[name], socket)


def _strip(mat) -> bool:
    """Delete the wear nodes and link the material's own sources back; True when there were any."""
    nt = mat.node_tree
    if nt is None:
        return False
    worn = [node for node in nt.nodes if STAMP in node]
    if not worn:
        return False
    own = [(node[WEAR_IN], node.inputs[0].links[0].from_socket) for node in worn
           if WEAR_IN in node and node.inputs[0].is_linked]  # fmt: skip
    # the BSDF the wear feeds, found from its own links: the surface may have been rewired since
    bsdf = next((link.to_node for link in nt.links
                 if STAMP in link.from_node and link.to_node.type == "BSDF_PRINCIPLED"), None)  # fmt: skip
    for node in worn:
        nt.nodes.remove(node)
    if bsdf is not None:
        for name, source in own:
            nt.links.new(source, bsdf.inputs[name])
    return True


# --- the calls ----------------------------------------------------------------------------------------------------


def _apply(mat, args: dict) -> dict:
    out = {"material": mat.name, "applied": False, "reason": ""}
    if args["amount"] == 0:
        remove(mat)
        out["reason"] = "amount is 0"
        return out
    out["reason"] = _skip_reason(mat)
    if out["reason"]:
        return out
    remove(mat)
    _build(mat, args)
    mat[STAMP] = json.dumps(args)
    out["applied"] = True
    return out


def add(mat, amount, *, seed=0, stains=(), scale=1.0, unit_m=1.0, up=(0, 0, 1), tint=TINT) -> dict:
    """Wear `mat` by `amount` (0 none .. 1 heavy); adding again replaces it. `unit_m`: metres per object unit, one
    number or one per axis; `up`: up in the object's space, for dust. Returns {"material", "applied", "reason"}; a
    material that cannot wear is left untouched and the reason says why. ValueError for a bad argument."""
    if not isinstance(mat, bpy.types.Material):
        raise _bad("mat", mat, "a material")
    args = _arguments(amount, seed, stains, scale, unit_m, up, tint, bpy.context.scene.unit_settings.scale_length)
    return _apply(mat, args)


def add_to(obj, amount, *, seed=0, stains=(), scale=1.0, tint=TINT) -> list[dict]:
    """`add` on every material slot of `obj`, with the sizes and the way up taken from where the object is now: its
    world scale and the scene's unit scale, and a stain given no `down` runs down the world. One result per slot."""
    if not isinstance(obj, bpy.types.Object):
        raise _bad("obj", obj, "an object")
    scene = bpy.context.scene
    if obj.name not in scene.objects and obj.users_scene:
        scene = obj.users_scene[0]
    for layer in scene.view_layers:
        layer.update()
    matrix = obj.matrix_world.to_3x3()
    scale_length = scene.unit_settings.scale_length
    unit_m = [matrix.col[i].length * scale_length for i in range(3)]
    if min(unit_m) <= 0:
        raise _bad("obj", obj.name, "an object whose world scale is not 0 on any axis")
    up = tuple((matrix.inverted() @ Vector((0.0, 0.0, 1.0))).normalized())
    down = tuple(-v for v in up)
    stains = [Stain(s.at, s.length, s.width, down) if s.down is DOWN else s for s in _stains(stains)]
    args = _arguments(amount, seed, stains, scale, unit_m, up, tint, scale_length)
    out = []
    for slot in obj.material_slots:
        if slot.material is None:
            out.append({"material": None, "applied": False, "reason": "empty material slot"})
        else:
            out.append(_apply(slot.material, args))
    return out


def remove(mat) -> bool:
    """Put `mat` back as it was: the same links, no wear nodes, no stamp. False when it was not worn."""
    if not isinstance(mat, bpy.types.Material):
        raise _bad("mat", mat, "a material")
    if mat.library is not None:
        return False
    worn = _strip(mat)
    if STAMP in mat:
        del mat[STAMP]
        worn = True
    return worn


def restore(mat) -> bool:
    """Build the wear again from the stamp on `mat` (after a restyle rebuilt its nodes). False with no stamp, or when
    the material cannot wear now (the stamp is kept)."""
    if mat is None or STAMP not in mat:
        return False
    args = json.loads(mat[STAMP])
    return _apply(mat, args)["applied"]
