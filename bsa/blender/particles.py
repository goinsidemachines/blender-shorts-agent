"""Procedural particles: dust in light, steam and rain (all optional).

    info = particles.dust("Dust", ((-0.8, -0.5, 0.0), (0.8, 0.5, 1.2)), haze=0.1)
    info = particles.steam("Steam", (0.0, 0.0, 0.19), spans=[(30, 150)])
    info = particles.rain("Rain", ((-2.5, -2.2, 0.0), (2.5, 2.2, 3.6)), blockers=[house])

Each returns {"objects": [names], "controls": [names], "notes": [str]}. Objects are tagged obj["bsa_fx"] = kind.
`box` and `at` are in scene units. Every other length and speed is in metres of the real thing, times `scale` for a
model built bigger than life.

Everything is a function of time and seed only, so a frame rendered alone equals the same frame in a sequence.
Time in seconds is keyed (not Scene Time): a control Empty for geometry nodes (bsa.blender.controls), and linear keys
on a Value node for steam's material. Both are keyed from the scene's fps at the time of the call.

The pure parts (argument checks, counts, speeds) need no Blender; bpy is imported on use. The render engine is never
read or set.
"""

from __future__ import annotations

import math
import random

from bsa.blender import controls

MAX_INSTANCES = 200_000
MAX_SEED = 999_999
MAX_WIND = 30.0  # m/s
KEY_END_FRAME = 18_000  # ten minutes at 30 fps; the keys extrapolate past it
TIME_CHANNEL = "Time"

# dust
DUST_MIN_RADIUS = 0.0004  # m
DUST_EXTRA_RADIUS = 0.001  # m, on top of the minimum for the few big motes
DUST_RADIUS_POWER = 4.0  # mostly small
DUST_DRIFT = (0.42, 0.42, 0.30)  # m, peak to peak
DUST_SWAY = 0.04  # m
DUST_SWAY_RATE = 0.25  # rad/s
DUST_NOISE_SCALE = 1.6  # per m
DUST_NOISE_RATE = 0.10  # per s
DUST_NOISE_SPREAD = 0.35
MOTE_COLOUR = (0.9, 0.85, 0.78)
HAZE_ANISOTROPY = 0.3
HAZE_INSET = 0.005  # m the haze stays inside the box: a face lying on the floor leaves holes in it in Cycles

# steam
STEAM_REF_HEIGHT = 0.75  # m: the trial's plume
STEAM_REF_RADIUS = 0.15  # m
STEAM_RISE_S = 0.9  # seconds a parcel takes to climb the reference height
STEAM_RISE_POWER = 1.5  # fast at the nozzle, slower as it spreads
STEAM_SPREAD_POWER = 0.9
STEAM_SWAY = 0.34  # m at the reference radius, peak to peak
STEAM_SWAY_RATE = 1.3  # sway noise per second of birth time
STEAM_RADIUS_VARIATION = 0.25
STEAM_RADIUS_RATE = 3.0  # radius noise per second of birth time
STEAM_BREAKUP = 1.6  # how far the noise pushes the edge, in radii
STEAM_BREAKUP_RATE = 6.0  # break-up noise per second of birth time
STEAM_BREAKUP_STEP = 5.0  # break-up noise over the height, so it shows right from the nozzle
STEAM_DENSITY = 0.9
STEAM_CORE_M = 0.012  # keeps the density finite at the nozzle
STEAM_COLOUR = (0.95, 0.96, 1.0, 1.0)
STEAM_ANISOTROPY = 0.35
STEAM_FRONT = (0.10, 0.25)  # s the start and end of a puff lag at the edge, and by the noise: a ragged, rounded front
STEAM_EDGE_S = 0.1  # a span starts and ends softly over this much birth time

# rain
RAIN_DROPS_PER_M2 = 4200 / (5.0 * 4.4)  # the trial's drops in the air over each square metre of floor
RAIN_MIN_D = 0.9  # mm
RAIN_MAX_D = 3.2  # mm
RAIN_D_POWER = 3.0  # mostly small
RAIN_SPEED = (9.65, 10.3, 0.6)  # speed = a - b * exp(-c * D), m/s with D in mm
RAIN_SHUTTER = 0.5  # a streak is this many frames of travel: the motion blur is in the shape
RAIN_HIDE_FRAMES = 2.05  # hidden this long on both sides of a jump
SPLASHES = 4  # droplets per drop
SPLASH_UP = (0.5, 1.3)  # m/s
SPLASH_OUT = 0.5  # m/s at most
SPLASH_RADIUS = (0.0005, 0.0012)  # m
GRAVITY = 9.81
SPLASH_MAX_S = 2 * SPLASH_UP[1] / GRAVITY
DROP_COLOUR = (0.75, 0.82, 0.9)
DROP_ROUGHNESS = 0.15
DROP_GLOW = 0.25
DROP_ALPHA = 0.38

# EEVEE volume settings steam and haze raise to
VOLUME_TILE_PX = 2
VOLUME_SAMPLES = 128


# --------------------------------------------------------------------------- pure parts


def _number(name: str, value, lo: float = -math.inf, hi: float = math.inf, above: bool = False) -> float:
    """`value` as a float in [lo, hi] ((lo, hi] when `above`), else ValueError."""
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    ok = ok and (value > lo if above else value >= lo) and value <= hi
    if not ok:
        low = "above" if above else "from"
        allowed = "a finite number"
        if lo != -math.inf:
            allowed += f" {low} {lo:g}"
        if hi != math.inf:
            allowed += f" up to {hi:g}"
        raise ValueError(f"{name}={value!r} is not allowed: use {allowed}")
    return float(value)


def _whole(name: str, value, lo: int, hi: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not lo <= value <= hi:
        raise ValueError(f"{name}={value!r} is not allowed: use a whole number from {lo} to {hi}")
    return value


def _flag(name: str, value) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{name}={value!r} is not allowed: use True or False")  # noqa: TRY004 - one error type for bad arguments
    return value


def _vector(name: str, value, size: int, lo: float = -math.inf, hi: float = math.inf) -> tuple[float, ...]:
    try:
        items = None if isinstance(value, str) else tuple(value)
    except TypeError:
        items = None
    if items is None or len(items) != size:
        raise ValueError(f"{name}={value!r} is not allowed: use {size} finite numbers")
    return tuple(_number(f"{name}[{i}]", v, lo, hi) for i, v in enumerate(items))


def check_box(box) -> tuple[tuple[float, ...], tuple[float, ...]]:
    """((x0, y0, z0), (x1, y1, z1)) with every high corner above its low one."""
    try:
        lo, hi = box
    except (TypeError, ValueError):
        raise ValueError(f"box={box!r} is not allowed: use ((x0, y0, z0), (x1, y1, z1))") from None
    lo, hi = _vector("box[0]", lo, 3), _vector("box[1]", hi, 3)
    if any(h <= low for low, h in zip(lo, hi, strict=True)):
        raise ValueError(f"box={box!r} is not allowed: every number of the second corner must be above the first's")
    return lo, hi


def check_spans(spans) -> list[tuple[float, float | None]] | None:
    """[(first frame, last frame or None)], or None for always on."""
    if spans is None:
        return None
    try:
        items = list(spans)
    except TypeError:
        items = []
    out = []
    for i, span in enumerate(items):
        try:
            first, last = span
        except (TypeError, ValueError):
            raise ValueError(f"spans[{i}]={span!r} is not allowed: use (first frame, last frame or None)") from None
        first = _number(f"spans[{i}] first frame", first)
        last = None if last is None else _number(f"spans[{i}] last frame", last, lo=first)
        out.append((first, last))
    if not out:
        raise ValueError(f"spans={spans!r} is not allowed: use None (always on) or at least one (first, last) pair")
    return out


def check_instances(count: float, lower: str) -> int:
    """`count` rounded, or ValueError when it is over MAX_INSTANCES (`lower` says what to lower)."""
    if not count <= MAX_INSTANCES:
        raise ValueError(f"{count:,.0f} instances is over the limit of {MAX_INSTANCES:,}: {lower}")
    return round(count)


def units_per_metre(scale: float, unit_length: float) -> float:
    """Scene units for one metre of the real thing (`unit_length`: metres per scene unit)."""
    return scale / unit_length


def dust_count(size_m, density: float) -> int:
    """Motes in a box of `size_m` metres at `density` per cubic metre."""
    count = check_instances(density * math.prod(size_m), "lower density or make the box smaller")
    if count < 1:
        raise ValueError(f"density={density!r} puts no mote in this box: raise density or make the box bigger")
    return count


def drop_diameter(u: float) -> float:
    """Drop diameter in mm for a random `u` in 0..1."""
    return RAIN_MIN_D + (RAIN_MAX_D - RAIN_MIN_D) * u**RAIN_D_POWER


def fall_speed(diameter_mm: float) -> float:
    """Terminal fall speed in m/s."""
    a, b, c = RAIN_SPEED
    return a - b * math.exp(-c * diameter_mm)


def air_fraction(height_m: float, fps: float) -> float:
    """The share of the drops that are falling (not splashing or hidden) at any moment, without blockers."""
    hide = 2 * RAIN_HIDE_FRAMES / fps + SPLASH_MAX_S
    falls = [height_m / fall_speed(drop_diameter((i + 0.5) / 64)) for i in range(64)]
    return sum(t / (t + hide) for t in falls) / len(falls)


def rain_count(area_m2: float, height_m: float, rate: float, fps: float, splashes: bool) -> int:
    """Drops to make so that RAIN_DROPS_PER_M2 x `rate` are in the air over each square metre."""
    drops = rate * RAIN_DROPS_PER_M2 * area_m2 / air_fraction(height_m, fps)
    total = drops * (1 + (SPLASHES if splashes else 0))
    check_instances(total, "lower rate, make the box smaller or pass splashes=False")
    if round(drops) < 1:
        raise ValueError(f"rate={rate!r} makes no drop over this box: raise rate or make the box bigger")
    return round(drops)


# --------------------------------------------------------------------------- Blender helpers


def _scene_setup(scene, scale):
    """(scene, scene units per real metre, frames per second)."""
    import bpy

    scene = scene or bpy.context.scene
    unit_length = float(f"{scene.unit_settings.scale_length:.6g}") or 1.0
    return scene, units_per_metre(scale, unit_length), scene.render.fps / scene.render.fps_base


def _linear(tree_or_object) -> None:
    """Linear keys that carry on past the last one."""
    from bsa.blender.bake import _fcurves

    for fc in _fcurves(tree_or_object.animation_data.action):
        fc.extrapolation = "LINEAR"
        for key in fc.keyframe_points:
            key.interpolation = "LINEAR"


def _time_control(name: str, fps: float, collection) -> controls.ControlSet:
    chans = controls.ControlSet(name, [TIME_CHANNEL], collection=collection)
    chans.key(TIME_CHANNEL, [0, KEY_END_FRAME], [0.0, KEY_END_FRAME / fps])
    _linear(chans.empties[0])
    return chans


def _object(name: str, mesh, scene, collection, kind: str):
    import bpy

    obj = bpy.data.objects.new(name, mesh)
    (collection or scene.collection).objects.link(obj)
    obj["bsa_fx"] = kind
    return obj


def _box_mesh(name: str, lo, hi, material):
    import bpy

    corners = [(x, y, z) for z in (lo[2], hi[2]) for y in (lo[1], hi[1]) for x in (lo[0], hi[0])]
    faces = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(corners, [], faces)
    mesh.materials.append(material)
    return mesh


def _volume_object(name: str, lo, hi, material, scene, collection, kind: str, location=(0, 0, 0)):
    """A box that holds a volume material: tagged "volume" (no overlap or z-fighting checks) with no outlines."""
    from bsa.blender import bake

    obj = _object(name, _box_mesh(name, lo, hi, material), scene, collection, kind)
    obj.location = location
    bake.tag(obj, "volume", "lines:off")
    return obj


def _empty_material(name: str):
    """A node material with no nodes."""
    import bpy

    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    mat.node_tree.nodes.clear()
    return mat


def _surface_material(name: str, colour, roughness: float, glow: float = 0.0, alpha: float = 1.0):
    import bpy

    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*colour, 1.0)
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Emission Color"].default_value = (*colour, 1.0)
    bsdf.inputs["Emission Strength"].default_value = glow
    bsdf.inputs["Alpha"].default_value = alpha
    if alpha < 1.0:
        if hasattr(mat, "surface_render_method"):
            mat.surface_render_method = "BLENDED"
        else:
            mat.blend_method = "BLEND"
    return mat


def _raise_volumes(scene) -> list[str]:
    """Raise (never lower) EEVEE's volume quality to what thin steam and haze need; what changed, as notes."""
    eevee, notes = scene.eevee, []

    def change(name, value):
        notes.append(f"EEVEE {name}: {getattr(eevee, name)} -> {value}")
        setattr(eevee, name, value)

    if hasattr(eevee, "volumetric_tile_size") and int(eevee.volumetric_tile_size) > VOLUME_TILE_PX:
        change("volumetric_tile_size", str(VOLUME_TILE_PX))
    if hasattr(eevee, "volumetric_samples") and eevee.volumetric_samples < VOLUME_SAMPLES:
        change("volumetric_samples", VOLUME_SAMPLES)
    if hasattr(eevee, "use_volumetric_shadows") and not eevee.use_volumetric_shadows:
        change("use_volumetric_shadows", True)
    return notes


class _Graph:
    """A small builder for a geometry-nodes or shader node tree. A value given for an input is either a socket
    (linked) or a constant."""

    def __init__(self, tree):
        self.tree = tree

    def add(self, kind: str, inputs=(), label: str = "", **props):
        import bpy

        node = self.tree.nodes.new(kind)
        for key, value in props.items():
            setattr(node, key, value)
        for key, value in dict(inputs).items():
            socket = node.inputs[key]
            if isinstance(value, bpy.types.NodeSocket):
                self.tree.links.new(value, socket)
            else:
                socket.default_value = value
        node.label = label
        return node

    def math(self, op: str, *values):
        return self.add("ShaderNodeMath", dict(enumerate(values)), operation=op).outputs[0]

    def vec(self, op: str, a, b=None):
        inputs = {0: a} if b is None else {0: a, 1: b}
        return self.add("ShaderNodeVectorMath", inputs, operation=op).outputs[0]

    def scaled(self, vector, factor):
        return self.add("ShaderNodeVectorMath", {0: vector, "Scale": factor}, operation="SCALE").outputs[0]

    def length(self, vector):
        return self.add("ShaderNodeVectorMath", {0: vector}, operation="LENGTH").outputs["Value"]

    def xyz(self, x=0.0, y=0.0, z=0.0):
        return self.add("ShaderNodeCombineXYZ", {0: x, 1: y, 2: z}).outputs[0]

    def split(self, vector):
        return self.add("ShaderNodeSeparateXYZ", {0: vector}).outputs

    def random(self, seed: int, lo: float = 0.0, hi: float = 1.0, ident=None):
        """A float per element; `ident` (a socket) picks which element's value."""
        node = self.add("FunctionNodeRandomValue", data_type="FLOAT")
        floats = [s for s in node.inputs if s.type == "VALUE"]
        floats[0].default_value, floats[1].default_value = lo, hi
        node.inputs["Seed"].default_value = seed
        if ident is not None:
            self.tree.links.new(ident, node.inputs["ID"])
        return next(s for s in node.outputs if s.type == "VALUE")

    def ramp(self, value, lo, hi, out_lo=0.0, out_hi=1.0, label: str = ""):
        """A smooth step from out_lo to out_hi while value goes from lo to hi."""
        inputs = {"Value": value, "From Min": lo, "From Max": hi, "To Min": out_lo, "To Max": out_hi}
        return self.add("ShaderNodeMapRange", inputs, label, interpolation_type="SMOOTHSTEP").outputs[0]

    def visible(self, *conditions):
        """1.0 where every condition socket (1.0 or 0.0) holds, else 0.0."""
        out = conditions[0]
        for c in conditions[1:]:
            out = self.math("MULTIPLY", out, c)
        return out

    def at_least(self, value, limit):
        return self.math("SUBTRACT", 1.0, self.math("LESS_THAN", value, limit))


def _particle_tree(name: str, chans: controls.ControlSet):
    """A geometry node group with a geometry output and the time channel wired; (graph, time socket)."""
    import bpy

    tree = bpy.data.node_groups.new(name, "GeometryNodeTree")
    tree.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    return _Graph(tree), chans.wire(tree)[TIME_CHANNEL]


def _instances(g: _Graph, count: int, position, shape, material, scale, rotation=None) -> None:
    """`count` copies of `shape` (a mesh primitive socket) with `material`, as the tree's output."""
    points = g.add("GeometryNodePoints", {"Count": count, "Position": position}).outputs[0]
    shape = g.add("GeometryNodeSetMaterial", {"Geometry": shape, "Material": material}).outputs[0]
    inputs = {"Points": points, "Instance": shape, "Scale": scale}
    if rotation is not None:
        inputs["Rotation"] = rotation
    instances = g.add("GeometryNodeInstanceOnPoints", inputs).outputs[0]
    g.add("NodeGroupOutput", {0: instances})


def _bind(chans, modifier, tree) -> None:
    """Point the modifier's control inputs at the Empties. Before Blender 5 a modifier keeps its inputs as ID
    properties, which ControlSet.bind does not write."""
    if hasattr(modifier, "properties"):
        chans.bind(modifier, tree)
        return
    ids = {it.name: it.identifier for it in tree.interface.items_tree if it.item_type == "SOCKET"}
    for i, empty in enumerate(chans.empties):
        modifier[ids[controls.socket_name(i)]] = empty


def _particle_object(name: str, chans, graph: _Graph, scene, collection, kind: str):
    import bpy

    obj = _object(name, bpy.data.meshes.new(name), scene, collection, kind)
    modifier = obj.modifiers.new("particles", "NODES")
    modifier.node_group = graph.tree
    _bind(chans, modifier, graph.tree)
    return obj


def _result(objects, chans=None, notes=()) -> dict:
    return {
        "objects": [o.name for o in objects],
        "controls": [] if chans is None else [e.name for e in chans.empties],
        "notes": list(notes),
    }


# --------------------------------------------------------------------------- dust


def dust(name, box, *, density=1500, seed=0, haze=0.0, scale=1.0, scene=None, collection=None) -> dict:
    """Motes drifting in `box`, `density` per cubic metre; `haze` adds a thin volume filling the box (0 = none)."""
    lo, hi = check_box(box)
    density = _number("density", density, 0.0, above=True)
    seed = _whole("seed", seed, 0, MAX_SEED)
    haze = _number("haze", haze, 0.0)
    scale = _number("scale", scale, 0.0, above=True)
    scene, unit, fps = _scene_setup(scene, scale)
    size = tuple((h - low) / unit for low, h in zip(lo, hi, strict=True))
    count = dust_count(size, density)

    chans = _time_control(name, fps, collection or scene.collection)
    g, time = _particle_tree(name, chans)
    mote = _surface_material(f"{name} mote", MOTE_COLOUR, 0.9)
    ball = g.add("GeometryNodeMeshIcoSphere", {"Radius": 1.0, "Subdivisions": 1}).outputs["Mesh"]
    radius = g.math("POWER", g.random(seed * 8 + 5), DUST_RADIUS_POWER)
    radius = g.math("ADD", g.math("MULTIPLY", radius, DUST_EXTRA_RADIUS), DUST_MIN_RADIUS)
    radius = g.math("MULTIPLY", radius, unit)
    _instances(g, count, _dust_positions(g, time, lo, size, unit, seed), ball, mote, g.xyz(radius, radius, radius))
    objects = [_particle_object(name, chans, g, scene, collection, "dust")]

    notes = []
    if haze > 0:
        mat = _haze_material(f"{name} haze", haze / unit)
        inset = min(HAZE_INSET * unit, 0.01 * min(h - low for low, h in zip(lo, hi, strict=True)))
        inner = [tuple(v + d for v in c) for c, d in ((lo, inset), (hi, -inset))]
        objects.append(_volume_object(f"{name} haze", *inner, mat, scene, collection, "dust"))
        notes = _raise_volumes(scene)
    return _result(objects, chans, notes)


def _dust_positions(g: _Graph, time, origin, size, unit: float, seed: int):
    """Each mote: a fixed place in the box plus a slow noise drift and a small sway."""
    base = g.xyz(*(g.random(seed * 8 + 1 + i, 0.0, size[i]) for i in range(3)))
    noise = g.add("ShaderNodeTexNoise", {"Vector": base, "Scale": DUST_NOISE_SCALE, "Detail": 1.0},
                  noise_dimensions="4D")  # fmt: skip
    w = g.math("ADD", g.math("MULTIPLY", time, DUST_NOISE_RATE), g.random(seed * 8 + 4, 0.0, DUST_NOISE_SPREAD))
    g.tree.links.new(w, noise.inputs["W"])
    drift = g.vec("MULTIPLY", g.vec("SUBTRACT", noise.outputs["Color"], (0.5, 0.5, 0.5)), DUST_DRIFT)
    sway = g.math("MULTIPLY", g.math("SINE", g.math("MULTIPLY", time, DUST_SWAY_RATE)), DUST_SWAY)
    metres = g.vec("ADD", g.vec("ADD", base, drift), g.xyz(sway))
    return g.vec("ADD", g.scaled(metres, unit), origin)


def _haze_material(name: str, density: float):
    mat = _empty_material(name)
    g = _Graph(mat.node_tree)
    volume = g.add("ShaderNodeVolumePrincipled", {"Density": density, "Anisotropy": HAZE_ANISOTROPY})
    g.add("ShaderNodeOutputMaterial", {"Volume": volume.outputs[0]})
    return mat


# --------------------------------------------------------------------------- steam


def steam(name, at, *, height=STEAM_REF_HEIGHT, radius=STEAM_REF_RADIUS, nozzle=0.010, density=1.0, spans=None,
          seed=0, scale=1.0, scene=None, collection=None) -> dict:  # fmt: skip
    """A plume rising along +Z from `at`. `spans` = [(first frame, last frame or None)], None = always on: a parcel
    exists when its birth time is inside a span, so steam starts at the nozzle and the last of it drifts away."""
    at = _vector("at", at, 3)
    height = _number("height", height, 0.0, above=True)
    radius = _number("radius", radius, 0.0, above=True)
    nozzle = _number("nozzle", nozzle, 0.0, above=True)
    density = _number("density", density, 0.0)
    spans = check_spans(spans)
    seed = _whole("seed", seed, 0, MAX_SEED)
    scale = _number("scale", scale, 0.0, above=True)
    scene, unit, fps = _scene_setup(scene, scale)

    sway = STEAM_SWAY * radius / STEAM_REF_RADIUS
    # wide enough for the widest radius, the noisy edge and the sway
    half = ((nozzle + radius) * (1 + STEAM_RADIUS_VARIATION) * 1.35 + 0.25 * sway) * unit
    mat = _steam_material(name, fps, unit, height, radius, nozzle, sway, density, spans, seed)
    obj = _volume_object(name, (-half, -half, 0.0), (half, half, height * unit), mat, scene, collection, "steam", at)
    return _result([obj], notes=_raise_volumes(scene))


def _time_value(g: _Graph, fps: float):
    """A Value node keyed with the time in seconds (a material can't read a control Empty)."""
    node = g.add("ShaderNodeValue", label="bsa time")
    out = node.outputs[0]
    for frame in (0, KEY_END_FRAME):
        out.default_value = frame / fps
        out.keyframe_insert("default_value", frame=frame)
    _linear(g.tree)
    return out


def _span_mask(g: _Graph, born, spans, fps: float):
    """1.0 for a parcel born inside a span, 0.0 outside, soft over STEAM_EDGE_S at both ends."""
    mask = 0.0
    for i, (first, last) in enumerate(spans):
        start = first / fps
        on = g.ramp(born, start, start + STEAM_EDGE_S, label=f"bsa span {i} from")
        if last is not None:
            end = (last + 1) / fps  # the whole of the last frame
            off = g.ramp(born, end - STEAM_EDGE_S, end, 1.0, 0.0, label=f"bsa span {i} to")
            on = g.math("MULTIPLY", on, off)
        mask = g.math("MAXIMUM", mask, on)
    return mask


def _noise(g: _Graph, vector, **inputs):
    return g.add("ShaderNodeTexNoise", {"Vector": vector, "Scale": 1.0, **inputs})


def _steam_material(name, fps, unit, height, radius, nozzle, sway, density, spans, seed):
    """The volume: all maths in metres of the real thing, from the nozzle at the object's origin."""
    mat = _empty_material(name)
    g = _Graph(mat.node_tree)
    rng = random.Random(seed)
    off_sway, off_radius, off_x, off_z = (rng.uniform(0.0, 100.0) for _ in range(4))

    time = _time_value(g, fps)
    place = g.scaled(g.add("ShaderNodeTexCoord").outputs["Object"], 1.0 / unit)
    h = g.math("DIVIDE", g.split(place)[2], height)
    up = g.math("MAXIMUM", h, 0.0)
    rise = STEAM_RISE_S * height / STEAM_REF_HEIGHT
    age = g.math("MULTIPLY", g.math("POWER", up, STEAM_RISE_POWER), rise)
    born = g.math("SUBTRACT", time, age)

    # sway: grows with the square root of the height, so the wobble starts near the nozzle
    swaying = _noise(g, g.xyz(off_sway, 0.0, g.math("MULTIPLY", born, STEAM_SWAY_RATE)), Detail=1.0).outputs["Color"]
    reach = g.math("MULTIPLY", g.math("SQRT", up), sway)
    offset = g.vec("MULTIPLY", g.vec("SUBTRACT", swaying, (0.5, 0.5, 0.5)), g.xyz(reach, reach, 0.0))
    centred = g.vec("SUBTRACT", place, offset)

    wide = _noise(g, g.xyz(off_radius, 0.0, g.math("MULTIPLY", born, STEAM_RADIUS_RATE)), Detail=0.0).outputs[0]
    wide = g.ramp(wide, 0.3, 0.7, 1 - STEAM_RADIUS_VARIATION, 1 + STEAM_RADIUS_VARIATION)
    rad = g.math("ADD", nozzle, g.math("MULTIPLY", g.math("POWER", up, STEAM_SPREAD_POWER), radius))
    rad = g.math("MULTIPLY", rad, wide)

    q = g.split(g.vec("DIVIDE", centred, g.xyz(rad, rad, 1.0)))
    r2 = g.math("SQRT", g.math("ADD", g.math("POWER", q[0], 2.0), g.math("POWER", q[1], 2.0)))
    along = g.math("SUBTRACT", g.math("MULTIPLY", born, STEAM_BREAKUP_RATE), g.math("MULTIPLY", h, STEAM_BREAKUP_STEP))
    broken = g.xyz(g.math("ADD", g.math("MULTIPLY", q[0], 1.1), off_x), g.math("MULTIPLY", q[1], 1.1),
                   g.math("ADD", along, off_z))  # fmt: skip
    noise = g.add("ShaderNodeTexNoise", {"Vector": broken, "W": g.math("MULTIPLY", time, 0.5), "Scale": 1.0,
                                         "Detail": 5.0, "Roughness": 0.6, "Distortion": 0.6},
                  noise_dimensions="4D").outputs[0]  # fmt: skip
    edge = g.math("ADD", r2, g.math("MULTIPLY", g.math("SUBTRACT", noise, 0.5), STEAM_BREAKUP))

    dens = g.math("MULTIPLY", g.ramp(edge, 0.15, 1.05, 1.0, 0.0), g.ramp(noise, 0.32, 0.68))
    ends = g.math("MULTIPLY", g.ramp(h, 0.0, 0.03), g.ramp(h, 0.35, 1.0, 1.0, 0.0))
    dens = g.math("MULTIPLY", dens, ends)
    dens = g.math("DIVIDE", g.math("MULTIPLY", dens, STEAM_DENSITY), g.math("ADD", rad, STEAM_CORE_M))
    dens = g.math("MULTIPLY", dens, density / unit)
    if spans is not None:
        lag = g.math("ADD", g.math("MULTIPLY", g.math("MINIMUM", r2, 1.5), STEAM_FRONT[0]),
                     g.math("MULTIPLY", noise, STEAM_FRONT[1]))  # fmt: skip
        dens = g.math("MULTIPLY", dens, _span_mask(g, g.math("SUBTRACT", born, lag), spans, fps))
    volume = g.add("ShaderNodeVolumePrincipled", {"Color": STEAM_COLOUR, "Density": dens,
                                                  "Anisotropy": STEAM_ANISOTROPY})  # fmt: skip
    g.add("ShaderNodeOutputMaterial", {"Volume": volume.outputs[0]})
    return mat


# --------------------------------------------------------------------------- rain


def _blockers(value) -> list:
    import bpy

    items = list(value) if isinstance(value, (list, tuple)) else None
    if items is None or not all(isinstance(o, bpy.types.Object) and o.type == "MESH" for o in items):
        raise ValueError(f"blockers={value!r} is not allowed: use a list of mesh objects")
    return items


def rain(name, box, *, rate=1.0, seed=0, wind=(0.55, 0.0), blockers=(), splashes=True, scale=1.0, scene=None,
         collection=None) -> dict:  # fmt: skip
    """Rain falling through `box` (its floor is the ground), `wind` m/s sideways. A drop stops at the ground or at a
    blocker (mesh objects) and splashes there. Streaks already hold the motion blur."""
    lo, hi = check_box(box)
    rate = _number("rate", rate, 0.0, above=True)
    seed = _whole("seed", seed, 0, MAX_SEED)
    wind = _vector("wind", wind, 2, -MAX_WIND, MAX_WIND)
    blockers = _blockers(blockers)
    splashes = _flag("splashes", splashes)
    scale = _number("scale", scale, 0.0, above=True)
    scene, unit, fps = _scene_setup(scene, scale)
    size = tuple((h - low) / unit for low, h in zip(lo, hi, strict=True))
    count = rain_count(size[0] * size[1], size[2], rate, fps, splashes)

    fall = _Rain(lo, size, unit, fps, wind, seed, blockers)
    chans = _time_control(name, fps, collection or scene.collection)
    drop = _surface_material(f"{name} drop", DROP_COLOUR, DROP_ROUGHNESS, DROP_GLOW, DROP_ALPHA)
    objects = []

    g, time = _particle_tree(name, chans)
    fall.drops(g, time, count, drop)
    objects.append(_particle_object(name, chans, g, scene, collection, "rain"))
    if splashes:
        g, time = _particle_tree(f"{name} splash", chans)
        # opaque: droplets this small need no blending, and blending thousands is slow
        droplet = _surface_material(f"{name} droplet", DROP_COLOUR, DROP_ROUGHNESS, DROP_GLOW)
        fall.splashes(g, time, count, droplet)
        objects.append(_particle_object(f"{name} splash", chans, g, scene, collection, "rain"))
    for obj in objects:
        if hasattr(obj, "cycles") and hasattr(obj.cycles, "use_motion_blur"):
            obj.cycles.use_motion_blur = False
    return _result(objects, chans)


class _Rain:
    """The fields of one rain shower. A drop cycles: hidden, falls to where its ray hits, stays hidden while its
    splash plays, jumps back. `_drop` builds the same sockets for both node groups, so drops and splashes agree."""

    def __init__(self, origin, size, unit, fps, wind, seed, blockers):
        self.origin, self.size, self.unit, self.fps = origin, size, unit, fps
        self.wind, self.seed, self.blockers = wind, seed, blockers
        self.hide = RAIN_HIDE_FRAMES / fps

    def _drop(self, g: _Graph, time, index) -> dict:
        """Sockets for the drop number `index`: speed, streak, start, direction, hit distance and cycle time."""
        seed = self.seed * 16
        a, b, c = RAIN_SPEED
        mm = g.math("POWER", g.random(seed + 1, ident=index), RAIN_D_POWER)
        mm = g.math("ADD", RAIN_MIN_D, g.math("MULTIPLY", mm, RAIN_MAX_D - RAIN_MIN_D))
        fall = g.math("SUBTRACT", a, g.math("MULTIPLY", g.math("EXPONENT", g.math("MULTIPLY", mm, -c)), b))
        velocity = g.xyz(self.wind[0], self.wind[1], g.math("MULTIPLY", fall, -1.0))
        speed = g.length(velocity)
        direction = g.vec("NORMALIZE", velocity)
        streak = g.math("MULTIPLY", speed, RAIN_SHUTTER / self.fps)

        # it appears at the box top once the hidden time has passed
        lift = g.math("ADD", self.size[2], g.math("MULTIPLY", fall, self.hide))
        period = g.math("ADD", g.math("DIVIDE", lift, fall), SPLASH_MAX_S + self.hide)
        tau = g.math("ADD", time, g.math("MULTIPLY", g.random(seed + 2, ident=index), period))
        cycle = g.math("FLOOR", g.math("DIVIDE", tau, period))
        local = g.math("SUBTRACT", tau, g.math("MULTIPLY", cycle, period))

        where = g.xyz(g.random(seed + 3, 0.0, 99.0, index), g.random(seed + 4, 0.0, 99.0, index), cycle)
        noise = g.add("ShaderNodeTexWhiteNoise", {"Vector": where}, noise_dimensions="3D").outputs["Color"]
        xy = g.split(noise)
        metres = g.xyz(g.math("MULTIPLY", xy[0], self.size[0]), g.math("MULTIPLY", xy[1], self.size[1]), lift)
        start = g.vec("ADD", g.scaled(metres, self.unit), self.origin)

        # distance along the fall to the ground, shortened by a blocker in the way (scene units)
        down = g.math("MULTIPLY", g.split(direction)[2], -1.0)
        hit = g.math("DIVIDE", g.math("MULTIPLY", lift, self.unit), down)
        if self.blockers:
            hit = self._raycast(g, start, direction, hit)
        return {"diameter": mm, "speed": speed, "direction": direction, "streak": streak, "local": local,
                "start": start, "hit": hit}  # fmt: skip

    def _raycast(self, g: _Graph, start, direction, ground):
        """The nearer of the ground and the blockers along the fall."""
        join = g.add("GeometryNodeJoinGeometry")
        for obj in self.blockers:
            info = g.add("GeometryNodeObjectInfo", {"Object": obj}, transform_space="RELATIVE")
            g.tree.links.new(info.outputs["Geometry"], join.inputs["Geometry"])
        target = g.add("GeometryNodeRealizeInstances", {"Geometry": join.outputs[0]}).outputs[0]
        ray = g.add("GeometryNodeRaycast", {"Target Geometry": target, "Source Position": start,
                                            "Ray Direction": direction, "Ray Length": ground})  # fmt: skip
        # hit ? distance : ground
        miss = g.math("SUBTRACT", 1.0, ray.outputs["Is Hit"])
        return g.math("ADD", g.math("MULTIPLY", ray.outputs["Hit Distance"], ray.outputs["Is Hit"]),
                      g.math("MULTIPLY", ground, miss))  # fmt: skip

    def _landing(self, g: _Graph, d: dict):
        """(distance the drop's centre travels, seconds into the cycle it takes): its lower end then touches."""
        half = g.math("MULTIPLY", d["streak"], 0.5 * self.unit)
        travel = g.math("MAXIMUM", g.math("SUBTRACT", d["hit"], half), 0.0)
        return travel, g.math("DIVIDE", travel, g.math("MULTIPLY", d["speed"], self.unit))

    def drops(self, g: _Graph, time, count: int, material) -> None:
        d = self._drop(g, time, g.add("GeometryNodeInputIndex").outputs["Index"])
        end, landed = self._landing(g, d)
        gone = g.math("MULTIPLY", g.math("MULTIPLY", d["local"], d["speed"]), self.unit)
        position = g.vec("ADD", d["start"], g.scaled(d["direction"], g.math("MINIMUM", gone, end)))
        shown = g.visible(g.at_least(d["local"], self.hide), g.at_least(landed, d["local"]))
        radius = g.math("MULTIPLY", d["diameter"], 0.0005 * self.unit)  # mm diameter to radius
        radius = g.math("MULTIPLY", radius, shown)
        length = g.math("MULTIPLY", g.math("MULTIPLY", d["streak"], self.unit), shown)
        streak = g.add("GeometryNodeMeshCylinder", {"Vertices": 6, "Radius": 1.0, "Depth": 1.0}).outputs["Mesh"]
        along = g.add("FunctionNodeAlignRotationToVector", {"Vector": d["direction"]}, axis="Z").outputs[0]
        _instances(g, count, position, streak, material, g.xyz(radius, radius, length), along)

    def splashes(self, g: _Graph, time, count: int, material) -> None:
        index = g.add("GeometryNodeInputIndex").outputs["Index"]
        drop = g.math("FLOOR", g.math("DIVIDE", g.math("ADD", index, 0.5), float(SPLASHES)))
        d = self._drop(g, time, drop)
        _, landed = self._landing(g, d)
        seed = self.seed * 16
        since = g.math("SUBTRACT", d["local"], landed)
        s = g.math("MAXIMUM", since, 0.0)
        up = g.random(seed + 5, *SPLASH_UP)
        out = g.random(seed + 6, 0.0, SPLASH_OUT)
        angle = g.random(seed + 7, 0.0, math.tau)
        x = g.math("MULTIPLY", g.math("MULTIPLY", out, g.math("COSINE", angle)), s)
        y = g.math("MULTIPLY", g.math("MULTIPLY", out, g.math("SINE", angle)), s)
        z = g.math("SUBTRACT", g.math("MULTIPLY", up, s), g.math("MULTIPLY", g.math("MULTIPLY", s, s), GRAVITY / 2))
        point = g.vec("ADD", d["start"], g.scaled(d["direction"], d["hit"]))
        position = g.vec("ADD", point, g.scaled(g.xyz(x, y, z), self.unit))
        flight = g.math("MULTIPLY", up, 2.0 / GRAVITY)  # back at the hit height
        shown = g.visible(g.at_least(d["local"], self.hide), g.at_least(since, 0.0), g.at_least(flight, since))
        radius = g.math("MULTIPLY", g.random(seed + 8, *SPLASH_RADIUS), g.math("MULTIPLY", shown, self.unit))
        ball = g.add("GeometryNodeMeshIcoSphere", {"Radius": 1.0, "Subdivisions": 1}).outputs["Mesh"]
        _instances(g, count * SPLASHES, position, ball, material, g.xyz(radius, radius, radius))
