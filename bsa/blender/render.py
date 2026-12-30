"""Resumable PNG frame rendering and render-time estimation."""

from __future__ import annotations

import json
import math
import time
from collections.abc import Callable
from pathlib import Path

import bpy

from bsa import freshness, motionblur
from bsa.blender import look
from bsa.blender.camera import _depsgraph
from bsa.blender.scene import apply_preset, preserved_render_state, resolve_engine
from bsa.timeline import timeline_from_json, timeline_hash


def _stamped_shots(scene) -> tuple[list, dict[str, str]]:
    """The shots (bsa.timeline.Span) of the timeline stamped on `scene` and each shot's scene name, read from the
    open short's source/ folder (beside blend/). Empty when the scene has no stamp, no file matches it, or short.json
    can't be read."""
    stamp = scene.get(freshness.TIMELINE_PROP)
    if stamp is None or not bpy.data.filepath:
        return [], {}
    source = Path(bpy.data.filepath).resolve().parent.parent / "source"
    try:
        data = json.loads((source / "timeline.json").read_text(encoding="utf-8"))
        if timeline_hash(data) != str(stamp):
            return [], {}
        short = json.loads((source / "short.json").read_text(encoding="utf-8"))
        return timeline_from_json(data).shots, {str(s["id"]): str(s["scene"]) for s in short["shots"]}
    except (OSError, ValueError, KeyError, TypeError):
        return [], {}


def _camera_at(scene, frame: int) -> tuple | None:
    """(position, rotation, kind, size of the view, shift) of the active camera at `frame` (camera markers may switch
    it)."""
    scene.frame_set(frame)
    depsgraph = _depsgraph(scene)
    depsgraph.update()  # a scene that is not the context scene is not evaluated by frame_set alone
    if scene.camera is None:
        return None
    cam = scene.camera.evaluated_get(depsgraph)
    m, data = cam.matrix_world, cam.data
    size = data.ortho_scale if data.type == "ORTHO" else math.tan(data.angle / 2)
    return m.translation.copy(), m.to_quaternion(), data.type, size, (data.shift_x, data.shift_y)


def _camera_step(a: tuple, b: tuple) -> tuple[float, float, float]:
    """(movement, turn in radians, lens change) between two _camera_at states."""
    turn = a[1].rotation_difference(b[1]).angle
    lens = abs(math.log(b[3] / a[3])) + math.dist(a[4], b[4]) if a[2] == b[2] else math.inf
    return (b[0] - a[0]).length, min(turn, 2 * math.pi - turn), lens


def _cuts(scene, f0: int, f1: int) -> set[int]:
    """The first frame after each camera cut that touches f0..f1: a boundary of the stamped timeline, between two
    shots of this scene, where the camera jumps. The scene comes back to its frame."""
    spans, scenes = _stamped_shots(scene)
    found = motionblur.boundaries(spans, scenes, scene.name, f0, f1)
    if not found:
        return set()
    cuts, original = set(), scene.frame_current
    try:
        for a, b in found:
            last, first = _camera_at(scene, b.f0 - 1), _camera_at(scene, b.f0)
            if last is None or first is None:
                continue
            before = _camera_at(scene, b.f0 - 2) if b.f0 - 2 >= a.f0 else None
            after = _camera_at(scene, b.f0 + 1) if b.f0 + 1 <= b.f1 else None
            if motionblur.is_jump(_camera_step(last, first), before and _camera_step(before, last),
                                  after and _camera_step(first, after)):  # fmt: skip
                cuts.add(b.f0)
    finally:
        scene.frame_set(original)
    return cuts


def _render_segments(scene, segments: list[tuple[int, int, str | None]]) -> set:
    """One animation render per (first, last, blur position) run, stopping at a cancelled one. A single run with no
    position is the plain render. Returns the last render's result."""
    r = scene.render
    position = getattr(r, "motion_blur_position", None)
    blur = r.use_motion_blur
    result: set = set()
    try:
        for first, last, where in segments:
            if len(segments) > 1 or where is not None:
                on = blur and where != "OFF"
                r.use_motion_blur = on
                if hasattr(scene.eevee, "use_motion_blur"):
                    scene.eevee.use_motion_blur = on
                if position is not None:
                    r.motion_blur_position = position if where in (None, "OFF") else where
            scene.frame_start, scene.frame_end = first, last
            result = bpy.ops.render.render(animation=True, scene=scene.name)
            if "CANCELLED" in result:
                break
    finally:
        if position is not None:
            r.motion_blur_position = position
    return result


def render_range(
    scene, f0: int, f1: int, out_dir: Path, preset: str, percent: int | None = None, engine: str | None = None,
    on_start: Callable[[object], None] | None = None,
) -> list[Path]:
    """Render frames f0..f1 as ####.png into out_dir, skipping frames already on disk.

    `engine` is "cycles" | "eevee"; None uses the scene's current engine. Zero-byte PNGs (placeholders left by an
    interrupted render) are deleted first. `on_start(scene)` runs once the preset is applied, just before rendering
    (the live render status reads the settings in effect there). Returns every frame path; raises RuntimeError if
    any is missing or empty, or if a frame it wrote is not a complete PNG (deleted, so the next run renders it).

    With motion blur on, the frames beside a camera cut blur on their own side only (bsa.motionblur): the range is
    then rendered in consecutive runs.

    Blender writes each frame straight to its ####.png name, and skipping finished frames (use_overwrite off) needs
    those names, so frames can't be written under a temporary name and renamed: they are validated afterwards
    instead, and kept frames are verified before a resume (bsa_blender._drop_damaged).
    """
    from bsa.image_checks import png_problem

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for p in out_dir.glob("*.png"):
        if p.stat().st_size == 0:
            p.unlink()
    kept = {p.name for p in out_dir.glob("*.png")}
    engine = resolve_engine(scene, engine)
    r = scene.render
    saved = (r.filepath, r.use_overwrite, r.use_placeholder, scene.frame_start, scene.frame_end)
    try:
        with preserved_render_state(scene):
            apply_preset(scene, engine, preset, percent)
            look.match_engine(scene)  # a brand style's lights and world for the engine these frames render with
            r.filepath = str(out_dir) + "/"
            r.use_overwrite = False
            r.use_placeholder = True
            cuts = _cuts(scene, f0, f1) if r.use_motion_blur and hasattr(r, "motion_blur_position") else set()
            scene.frame_start, scene.frame_end = f0, f1
            if on_start is not None:
                on_start(scene)
            result = _render_segments(scene, motionblur.blur_segments(f0, f1, cuts))
    finally:
        r.filepath, r.use_overwrite, r.use_placeholder = saved[0], saved[1], saved[2]
        scene.frame_start, scene.frame_end = saved[3], saved[4]
    paths = [out_dir / f"{f:04d}.png" for f in range(f0, f1 + 1)]
    bad = [p.name for p in paths if not p.exists() or p.stat().st_size == 0]
    if bad:
        raise RuntimeError(f"render {sorted(result)} left missing or empty frames: {', '.join(bad)}")
    broken = [(p, why) for p in paths if p.name not in kept and (why := png_problem(p))]
    if broken:
        for p, _ in broken:
            p.unlink(missing_ok=True)
        raise RuntimeError("render wrote incomplete frames (deleted; run the render again to redo them): "
                           + "; ".join(f"{p.name}: {why}" for p, why in broken))  # fmt: skip
    return paths


MARGIN = 1.1  # the estimate's safety margin over the measured time per frame


def _timed_render(scene, frame: int) -> float:
    scene.frame_set(frame)
    t0 = time.perf_counter()
    bpy.ops.render.render(write_still=True, scene=scene.name)
    return time.perf_counter() - t0


def estimate_seconds(scene, frame: int, engine: str, n_frames: int, percent: int | None = None) -> float:
    """Seconds to render n_frames at the "final" preset, from timing one frame. Scene state is restored.

    Cycles: one frame's time * n_frames * MARGIN. EEVEE: its first render compiles the scene's shaders, which can take
    as long as many frames, so timing that cold frame made the estimate about twice the real render (22 min estimated,
    11.5 min real for 1,556 frames). It renders a warm frame next (frame + 1) and returns the cold start once plus the
    warm frame's time * n_frames * MARGIN."""
    engine = resolve_engine(scene, engine)
    r = scene.render
    saved = (r.filepath, scene.frame_current)
    tmp = Path(bpy.app.tempdir or ".") / "bsa_estimate.png"
    try:
        with preserved_render_state(scene):
            apply_preset(scene, engine, "final", percent)
            look.match_engine(scene)  # timed with the lights and world of the engine it estimates
            r.filepath = str(tmp)
            first = _timed_render(scene, frame)
            if engine != "eevee":
                return first * n_frames * MARGIN
            warm = _timed_render(scene, frame + 1)
            return max(first - warm, 0.0) + warm * n_frames * MARGIN
    finally:
        r.filepath = saved[0]
        scene.frame_set(saved[1])
        tmp.unlink(missing_ok=True)
