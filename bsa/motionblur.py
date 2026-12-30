"""Motion blur at camera cuts. Blender's default CENTER shutter samples between two camera poses, so when shots share
a scene and a camera, the last frame before a cut and the first after it are smeared: they must blur on their own side
only. Which frames those are is decided here. Pure: no bpy."""

from __future__ import annotations

import math
from itertools import pairwise

from bsa.timeline import Span

RATIO = 5.0  # a jump is this many times the camera's steps on either side of the boundary
# and at least this much, so float noise on a still camera is nothing: (movement in scene units, turn in radians,
# lens: relative change of the view's size)
FLOORS = (1e-3, math.radians(0.5), 0.01)


def boundaries(spans: list[Span], scenes: dict[str, str], scene: str, f0: int, f1: int) -> list[tuple[Span, Span]]:
    """The (shot, next shot) boundaries that touch frames f0..f1 (at an end of the range too) where both shots are in
    `scene` (`scenes`: shot id -> scene name)."""
    return [
        (a, b)
        for a, b in pairwise(spans)
        if f0 <= b.f0 <= f1 + 1 and scenes.get(a.id) == scene and scenes.get(b.id) == scene
    ]


def is_jump(cut: tuple, before: tuple | None, after: tuple | None) -> bool:
    """Whether the camera jumps across a boundary. Each argument is a step between two frames as (movement, turn, lens
    change): `cut` from the last frame of a shot to the first of the next, `before` / `after` the steps inside each
    shot next to it (None for a one-frame shot)."""
    for i, floor in enumerate(FLOORS):
        near = max((s[i] for s in (before, after) if s is not None), default=0.0)
        if cut[i] > floor and cut[i] > RATIO * near:
            return True
    return False


def blur_segments(f0: int, f1: int, cuts) -> list[tuple[int, int, str | None]]:
    """f0..f1 split into consecutive (first, last, position) runs for the render. `cuts` holds the first frame after
    each cut. Position: "END" for the last frame before a cut, "START" for the first after one, "OFF" (no blur) for a
    frame that is both, None (the user's own setting) for every other."""
    cuts = set(cuts)
    out: list[tuple[int, int, str | None]] = []
    for f in range(f0, f1 + 1):
        first, last = f in cuts, f + 1 in cuts
        position = "OFF" if first and last else "START" if first else "END" if last else None
        if out and out[-1][2] == position:
            out[-1] = (out[-1][0], f, position)
        else:
            out.append((f, f, position))
    return out
