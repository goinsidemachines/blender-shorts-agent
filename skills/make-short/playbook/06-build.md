# 06 Build

Goal: every scene built to the final timing in `blend/short.blend`, at full quality, plus the sound mix. You first
wrote `source/build.py` for the storyboard; now finish it and rebuild, because narration changed the timing.

## The build.py contract

`<short>/source/build.py` is yours to write. It must:

- build **every scene named in `short.json` shots' `scene`** (one Blender scene per `scene` name; several shots may
  share one), each with its own camera, lights and world;
- animate in the **short's own frame numbers**: shot `s03` runs frames `f0..f1` from `source/timeline.json` in its
  scene. Never hard-code frame numbers: read them from the timeline, so a re-timed short rebuilds correctly.
  `from bsa.timeline import at` does it: `at("s07", 1.5)` is the frame 1.5 s into `s07`, `at("s07", "end")` its last
  frame, `at("s07", 0.5, fraction=True)` its middle. It refuses a time past the shot instead of landing in the next;
- call `bsa.blender.scene.setup_scene(scene, short, engine, "preview")` on each scene (1080×1920, 30 fps, AgX), with
  the engine approved at the engine stage (before that stage, the saved `render.engine`, else the engine that suits the
  look); the render commands apply the approved engine anyway, but stills and the MCP viewport use the scene's own;
- use `bsa.blender.look` for materials (`material`, `image_material` for downloaded maps, `bevel`, `smooth`) and
  give **every** visible mesh a real material;
- bake motion from a simulation or model with `bsa.blender.bake.keyframe_series` (never eyeballed keyframes for a
  mechanism; see `fields/*.md`), and move anything that travels along a multi-leg path with
  `bsa.blender.bake.keyframe_path(obj, points, f0, f1, ease="smooth")` (by arc length, see "Parts that move against
  each other"). `keyframe_series`, `keyframe_path` and `keyframe_matrices` put the property back to the value it had
  before keying, so code that reads it next (a hook's inverse) sees the rest pose (rebuilding an older short whose
  build.py parents or hooks a part right after keying it, reading the last key's pose: check its first preview);
- tag objects for the checks with `bsa.blender.bake.tag(obj, ...)`: `"hero"` for the subject(s) each shot is about
  (must stay inside the frame; `"hero:s03,s04"` makes it a hero only in those shots, for a subject the camera leaves
  on purpose elsewhere; `"hero:s07@0.6"` a hero of s07 from 60% of the shot on, for a subject the camera reaches later), `"grounded"` for things that rest on something (must not float or sink),
  `"contact:<other object name>"` for parts that really touch (a foot on a floor, a ball in its cradle, a cable at
  its anchor; `"contact:<other>:<max_depth_m>"` for the rare part that sits deeper by design;
  `"contact:<other>:moves"` for parts that touch and move against each other by design), with a comment next to
  the tag saying why (see "Quality bar" below), and `"overlay"` for what is drawn on the scene rather than built in
  it (a glow halo round a pivot, a distance line, an arrow): the overlap, z-fighting, grounding and pop checks leave
  it out, and it must still stay inside the frame (`07-checks.md`); `"overlay:may-exit"` for an overlay that leaves
  the frame on purpose (water falling out of shot down a pipe): an overlay that `frame_edge` does not warn about;
  `"surface"` for an open water surface that
  things float in or dip into (the overlap checks leave it out; a closed mesh is still checked);
  `"category:<name>"` (a category of the brand kit, `brand.categories`; e.g. `bake.tag(obj, "category:spark")`)
  on a part a label points at: with a brand kit the label's dot takes that category's colour;
  `"lines:off"` on a part that should have no ink lines round it (a glow, a thin wire); `"fast"` on a part whose
  real motion is quicker than the pop limit in one frame (a flick, a snap: no `pops` error, every other check still
  runs); `"swap:<other>"` on a part that takes over from `<other>` in place (a straight blade swapped for a bent
  one: switch the new one on and the old one off on the same frame, at exactly the same place; `swap` checks it,
  not `pop_in`); `"rigid"` on a forged part built from several meshes (a crank and its pin): it and everything
  under it that doesn't move on its own is one solid (a keyed or constrained child, and what is under it, is not),
  its meshes are not tested against each other, and each is still checked against everything outside (joining the
  meshes into one is simpler); `"assembly:<name>"` on each member of a group whose parts touch
  or mesh with each other only (a gear train, a balance and its arbor; `"assembly:<name>:<max depth m>"` caps how
  deep members may go): a member against anything outside the assembly is checked as usual;
  `"volume"` on gas, flame or smoke round solids (no overlap, z-fighting or floating; `pops` and `pop_in` still
  checked; it is scene, not an overlay); `"set:floor"`,
  `"set:wall"`, `"set:backdrop"` and `"set:prop"` mark the scenery a brand kit's set makes (never a hero);
- read the look option from the `BSA_STYLE` environment variable when it is set (story-page thumbnails);
- start by removing its old scenes with `bsa.blender.scene.remove_scenes(names)` (it also purges their objects,
  so a rebuild in the same Blender keeps exact object names; see `mcp-mode.md`). It and `setup_scene` also remove
  the untouched factory scene ("Scene" with only its Cube, Light and Camera), so a camera you name "Camera" keeps
  that name instead of becoming "Camera.001". A "Scene" the user changed is kept;
- stamp every scene it builds with the timeline it animated: `sc["bsa_timeline"] = timeline_hash(tl)` (from
  `bsa.timeline`). Every `BLENDER` command recomputes the timing from `short.json` and the takes, compares it with
  `source/timeline.json` and with each scene's stamp, and refuses a mismatch with "timing changed: run CLI timeline
  SHORT, then rebuild" (or "built for another timing"): run `CLI timeline SHORT`, rebuild, then carry on;
- **Callouts:** call `bsa.blender.callouts.glow(short_dir)` at the very end of `build()`, after the styles and
  materials and before the save (as the skeleton below does; with no callouts in short.json it does nothing).
  It reads `source/callouts.json` (made by `CLI timeline SHORT`), gives each named object its own copy of its
  materials (only that object glows, even when its mesh is shared with scattered copies) and adds an Emission to the
  existing shader, keyed to the callout's frames; the part's own look and emission are never changed. It returns
  notes for a part that cannot glow (no shader): the build step lists them under `callouts` in its result, tell the
  user. It refuses (stale) when `callouts.json` is missing or made for another timing: run `CLI timeline SHORT`,
  then rebuild. Re-timing the narration moves the glow, so rebuild after `narrate`; only the shots whose callout
  frames moved render again. A callout's object must exist, be rendered and not scaled to nothing at the frame the
  word is said (the checks name it otherwise). The glow strength and colour follow `brand.callout.glow` and
  `brand.callout.color` (default: the caption highlight colour);
- give every object that a `near` label points at exactly that name (`{"text": "Light", "near": "Light bob"}`); to
  point at a spot on it use the label's `"at": [x, y, z]` (local space) or an Empty there, never a helper sphere
  (it would show in the video);
- avoid what makes a scene heavy: right after a build the result lists `heavy` warnings (also the build step's
  summary). A live Boolean on an animated object, parent or operand is evaluated every frame: apply it once at build
  time. A .blend over 300 MB is often many copied meshes: scattered assets (bolts, rivets, tiles, leaves, a
  row of the same part) share one mesh between copies, linked duplicates (`bpy.data.objects.new(name, shared_mesh)`:
  one mesh datablock, many objects), never `mesh.copy()` or a duplicate that copies the data once per copy. Freestyle over a long range is slow: see
  `render.chunk_frames`;
- save to `blend/short.blend`. Rebuild after every edit to build.py or a script it imports: when `source/build.py`,
  or a local script under `source/` that it imports (followed through their imports), is newer than
  `blend/short.blend`, every `BLENDER` command warns "build.py changed since the scene was built: rebuild" (or
  "source/parts.py (imported by build.py) changed ...") in its result's `warnings` (`build_warnings` for `check` and
  `frame-check`) and on one stderr line, `BLENDER preview` rebuilds, and the final render and edit refuse to run;
- import only `bpy`, the standard library, numpy and the plugin's own `bsa` modules. Blender runs with
  `--factory-startup`, which leaves the user's own site-packages folder off its path: a third-party package such as
  Pillow is not importable inside Blender, even when it is installed for the very Python that Blender ships (it
  imports in `python` on its own, then fails in the build). Draw images with numpy (and save them through
  `bpy.data.images`), and do any other work with numpy or the standard library. The same holds for any other script
  that runs inside Blender.

Skeleton:

```python
import json, os, sys
from pathlib import Path

if "--" in sys.argv:  # script mode: blender -b --python build.py -- PLUGIN_ROOT SHORT_DIR
    PLUGIN_ROOT, SHORT_DIR = sys.argv[sys.argv.index("--") + 1 :][:2]
    sys.path.insert(0, PLUGIN_ROOT)

import bpy
from bsa import setplace
from bsa.blender import bake, look, scene as bsa_scene, sets, styles
from bsa.kit import kit_for
from bsa.settings import load_settings
from bsa.short import load_short
from bsa.timeline import timeline_hash, timeline_from_json
from bsa.blender import callouts  # the callouts' glow (only does anything when short.json has callouts)

STYLE = int(os.environ.get("BSA_STYLE", "0") or 0)
ENGINE = "cycles"  # the engine approved at the engine stage (or the saved preference); "eevee" if that was chosen


def build(short_dir):
    short_dir = Path(short_dir)
    short = load_short(short_dir / "source" / "short.json")
    tl = json.loads((short_dir / "source" / "timeline.json").read_text(encoding="utf-8"))
    span = {s["id"]: (s["f0"], s["f1"]) for s in tl["shots"]}
    kit = kit_for(load_settings(), short)  # None without a brand kit: sets and styles then do nothing at all
    tl_obj = timeline_from_json(tl)  # sets.dress reads shot spans from this
    size_m = 1.0  # the subject's largest real dimension in metres (from your sourced dimensions)
    names = sorted({s.scene for s in short.shots})
    bsa_scene.remove_scenes(names)  # old scenes and their objects, so a rebuild keeps exact object names
    for name in names:
        sc = bpy.data.scenes.new(name)
        bsa_scene.setup_scene(sc, short, ENGINE, "preview")
        measuring = any(isinstance(lb, dict) and lb.get("kind") == "measure"
                        for s in short.shots if s.scene == name for lb in s.labels)  # a measure label in the scene
        set_name = setplace.resolve(kit.set, size_m, measuring) if kit else None  # "auto" picks; "none" is None
        sets.base(sc, kit, set_name, size_m)  # the floor and walls first, before the subject (no kit: nothing)
        # ... models (parts from look.kit_material(name, kind, colour) with category: tags; `hero` is the
        # subject's main object), lights, camera moves, baked motion, tags ...
        sets.dress(sc, kit, short, tl_obj, short_dir)  # after the motion is baked: sizes the set, places the props
        styles.apply(sc, kit, target=hero, size=size_m, key=[hero.name])  # last: restyles the finished scene
        sc.frame_start, sc.frame_end = 1, tl["n_frames"]
        sc["bsa_timeline"] = timeline_hash(tl)  # the Blender commands refuse a scene built for another timing
    callout_notes = callouts.glow(short_dir)  # last, after styles and materials: keys the glow of every callout
    bpy.ops.wm.save_as_mainfile(filepath=str(short_dir / "blend" / "short.blend"))


if __name__ == "__main__" and "--" in sys.argv:
    build(SHORT_DIR)
```

Relative paths in a `blender -b` script do not mean "beside the .blend". Python's own file calls (`open("x")`) use
the working folder; a plain relative path that Blender itself writes (`scene.render.filepath`, `Image.save` or
`filepath_raw`, compositor file outputs) resolves to the drive root (`C:\out.png`, which fails without write rights).
Use absolute paths (from `SHORT_DIR`), or write `//` explicitly to mean beside the .blend (`"//renders/f####"`,
`bpy.path.abspath("//textures/wood.png")`) once the file is saved.

Run it (script mode):

```
"<blender>" -b --factory-startup --python-exit-code 1 --python "<short>/source/build.py" -- "<root>" "<short>"
```

For a style thumbnail, set `BSA_STYLE=<n>` in that command's environment. In MCP mode run the same file through the
MCP instead, always with `import runpy; runpy.run_path(r"<root>/bsa_mcp_build.py")["build_short"](r"<short>")` so the
open Blender uses the plugin's current code (`mcp-mode.md`).

### One-take shorts: the camera from the windows

A short with `"camera": {"style": "one-take", "seconds": ...}` is one continuous camera move, and each shot is a
fixed window on it (its `at`, `03-storyboard.md`). The picture sets the clock, so build.py drives the camera from
the windows, never from the narration:

- read the frames with `bsa.timeline.window_frames(short)` (shot id -> `(f0, f1)`, 1-based, inclusive). It rounds
  exactly as the timeline does, so the camera path and the shot spans in `timeline.json` always agree. Never
  recompute frames from `at` or `camera.seconds` yourself, and never from line times: redoing the narration must not
  move the camera;
- key the camera per window, one stretch each, with `camera.move` (a push-in, an orbit) or `camera.follow` (track
  or ride a moving part), from that window's `f0` to its `f1`: each call keys the window's start, so every window
  starts on a key;
- start each stretch where the last one ended: before `camera.follow` (or `camera.move`) set the scene to the
  window's first frame (`sc.frame_set(f0)`), so the call starts from the pose the camera holds there. No jump, no
  cut;
- one scene and one camera for the whole short (every shot's `scene` is the same); stamp it with the timeline as
  for cuts.

```python
from bsa.blender import camera
from bsa.timeline import window_frames

windows = window_frames(short)
(a0, a1), (b0, b1), (c0, c1) = windows["s01"], windows["s02"], windows["s03"]
camera.frame_objects(cam, [rod, bob], frames=list(range(a0, a1 + 1, 6)), key=a0, shot="s01")  # the whole swing
camera.move(cam, [rod, bob], a0, a1, orbit=-15, to=[bob], shot="s01")  # push in to the bob
for shot, (f0, f1) in (("s02", (b0, b1)), ("s03", (c0, c1))):
    sc.frame_set(f0)  # the pose the last stretch ended on
    camera.follow(cam, bob, f0, f1, mode="track", shot=shot)  # turn to keep the swinging bob in the band
```

The windows are contiguous frame ranges, so the stills, render, checks, edit, captions, labels and cards work per
shot exactly as for cuts; the joins are invisible because the camera never cuts. When `CLI timeline SHORT` refuses
with "s02's lines need ... but its window is ...", shorten that shot's lines or move the next shot's `at` later (the
last window: make `camera.seconds` longer), then rebuild: the camera follows the new windows.

### Sets, styles and kit materials (brand kit only)

With a brand kit (`brand.style`, `look-and-brand.md`) build.py also makes the short's set and puts the style on it.
Without a kit all three calls do nothing, so one build.py serves both. The order in the skeleton is fixed:

1. `kit = kit_for(load_settings(), short)` once, then for each scene `set_name = setplace.resolve(kit.set, size_m,
   measuring) if kit else None`. `size_m` is the subject's real size. `measuring` is true when a shot of that scene has
   a label with `"kind": "measure"` (the scene explains by measuring): `auto` then gives `graph` for a subject under
   5 m. `"none"` gives `None`. `BLENDER look` never chooses a set itself: it shows the set build.py made (or the
   `--set` the user asked for), so the preview and the build always agree.
2. `sets.base(sc, kit, set_name, size_m)` **before** the subject: the floor (its top at z = 0), walls and backdrop,
   tagged `set:floor`, `set:wall`, `set:backdrop`, in the kit's colours. Build the subject on that floor.
3. Parts with `look.kit_material(name, kind, colour)` and a `category:<name>` tag when a label points at them. The
   `colour` is a `#RRGGBB` from the kit (`kit.categories`, `kit.palette`), never a hand-picked one. The kinds are
   `plastic`, `metal`, `glass`, `emissive`, `toy`, `toy_water` and `matte`; the optional `pattern=` is `dots`, `grid`
   or `wood`. `glass` does not work in EEVEE: use `toy_water` (`look-and-brand.md`). A part made another way is left
   as made by every style, and `styles.apply` lists it.
4. After the motion is baked and the cameras are framed: `sets.dress(sc, kit, short, tl_obj, short_dir)` sizes the
   set to what the cameras see and places the props clear of the subject and of the cards, captions and labels. It
   saves the arrangement to `source/sets.json` (once the storyboard is approved, later builds reuse it). To place
   one prop again, after asking the user: `sets.dress(..., replace=["toolbox"])` (names as the `set_clearance`
   check gives them; `replace=True` places all).
5. `styles.apply(sc, kit, target=..., size=..., key=[...])` **last**. `target` is the subject (an object, its name
   or a point), `size` its largest dimension in metres, `key` the names of the parts the shot is about. `blueprint`
   and `pencil` draw colour only on `key=[...]` parts, so pass them for those styles.
   It restyles the materials, lights, world and ink lines for the engine the scene renders with, and returns
   `warnings`: read them.

Tag parts that should have no ink line with `"lines:off"` (a glow, a thin wire). Never tag scenery yourself: the set
tags its own objects (`set:floor`, `set:wall`, `set:backdrop`, `set:prop`) and a set object is never a hero.
`BLENDER look SHORT` (`03-storyboard.md`) restyles the open scenes in memory with `--style` / `--set`, so build.py
needs nothing for the look preview. A different style or set, once chosen, is a setting (`look-and-brand.md`): rebuild.
The render engine is never set here: `setup_scene` is told the user's engine as before.

## Quality bar for the build (no half-done work)

- **Hard rules** (`CLI settings rules`) hold in every scene. Name objects, meshes and materials for what they are:
  `BLENDER check` warns ("hard_rule") when a scene name has a word a rule may forbid (a "Worker" object or a "Skin"
  material under `no_humans`); remove the thing, or, when the name is innocent (a clock's "HourHand"), clear the
  word in `short.json` `rules_check` (`02-story.md`).
- **Real proportions** from sourced dimensions where they exist; a familiar object for scale (a door, a car, a
  bench, a standard container). Under a `no_humans` rule people never appear, not even as a silhouette.
- **Every surface finished:** bevels on hard edges (nothing is razor-sharp in life), smooth shading on curved
  surfaces, micro-bump or a real texture so materials do not look like plastic. No default grey, no pink.
- **Motion from simulation or computed contact** (`fields/physics.md`): mechanisms move because the physics or the
  geometry says so, and the timing of the motion follows the timeline (a swing peaks when the line says "and pulls
  it back").
- **Camera:** frame for vertical; keep the subject and any labels inside the safe area and off the overlays (see
  "Where the overlays sit" below). Smooth moves, no cuts mid-motion unless the story needs one.
- **Exaggeration is a decision, not an accident:** if real motion is too small to see, scale it, put the factor in
  your notes, and set the shot's `badge` ("Motion exaggerated").
- Downloaded assets come only from the approved plan (`assets.md`); find their files with
  `bsa.assets.polyhaven.asset_files(short_dir, asset)` (`<workspace>/.assets-cache/<file path>`), append models'
  objects (never collection instances), and pack images (`look.image_material` does).

### Parts that move against each other

The checks pass geometry that is wrong to the eye if you excuse it, so build it right:

1. **Moving parts live in hollow parts.** A rod that slides into a cylinder needs a hollow tube with a hole larger
   than the rod and a head smaller than the bore, never a solid body the rod disappears into.
2. **Linkages start and end on surfaces, computed in code.** A rod pinned to a hub starts at the hub's radius, not
   its axis; a cable ends on a sphere at `sqrt(R^2 - offset^2)`; a bracket's top is the tube's underside. Never a
   guessed length.
3. **Two parts never share a volume unless they are one part.** Two rods that meet in a hub each end at the hub.
4. **Fluids are bounded by what moves them.** Oil fills the gap between a piston head and the cap, and that gap is
   animated from the same motion data, so the fluid shortens and lengthens with the stroke.
5. **Paths for overlays and effects go around walls or through openings**, via a waypoint in the opening, never
   straight through solid structure; test the path for intersections over the whole shot.
6. **Clearances are computed:** place icons, bars and labels-in-3D from their neighbours' sizes plus a margin
   (moving and static neighbours alike), never by eye.
7. **`contact:` only for real contact, with a reason.** A foot on a floor, a ball in its cradle, a cable at its
   anchor. Never to silence an overlap you have not looked at; write why next to every tag. Contact is depth-limited:
   `contact:<name>` allows a touch, and the checks still report a part that sits deep inside the other;
   `contact:<name>:<max_depth_m>` allows a stated depth for the rare deep-by-design case.
   `contact:<name>:moves` (or `contact:<name>:<max_depth_m>:moves`) is for parts that touch at some point and move
   against each other by design: pendulum balls that strike and swing apart, a string hinged at its rail, a pawl
   sliding on a turning ratchet, a tyre rolling on a scrolling floor. The depth limit still holds; only the
   `contact_parent` warning is left out.
8. **Run the checks** (`BLENDER check SHORT`, `07-checks.md`) and read every overlap pair they list, even the ones
   your tags allow: most are intended touches, the rest are your artifacts.
9. **Look at full-resolution frames at the extremes of the motion** (max stroke, max swing, a hinge fully open) of
   everything that slides, hinges, hangs or joins: `BLENDER extremes SHORT` renders each hero there. Mid-shot
   contact sheets hide thin parts passing through each other.
10. **Each effect gets its own lane.** Particles, sparks or arrows sent through one shared waypoint merge into a
    blob there. Give each its own offset waypoint and end point, and stagger their timing; never send several
    objects through one point.
11. **Move along paths by arc length.** A multi-leg path eased over one parameter (per leg or per point) races on
    the long legs and crawls on the short ones, and the `pops` check flags the jump at each corner. Use
    `bake.keyframe_path(obj, points, f0, f1, ease="smooth")`: it keys every frame at an even distance along the
    whole polyline, with one easing over the whole length.
12. **Every fix can make a new artifact.** After each geometry or motion fix, run `BLENDER check SHORT` again (and
    the unfiltered intersection pass in `07-checks.md`), not only the stills: moving one part puts it against
    another.
13. **Build openings into the mesh; no live Booleans.** A Boolean modifier (an EXACT cut on a hand-built or
    non-manifold mesh above all) is evaluated again for every render and can come out differently: a window that
    shows in the stills can be gone in the final render. Leave the faces out and close the edges in the mesh
    itself; if a Boolean is unavoidable, apply it in build.py and check the face count. Apply it only to a closed,
    single solid and keep other parts as their own objects: a mesh left with holes or open parts has no inside, and
    the overlap check then says it is not closed instead of giving a depth. The checks warn on any live Boolean on a
    rendered mesh.
    **Cutaway (section) models.** To show the inside, open the cut in the mesh, not with a live Boolean: build the
    part with the cut already in it (or apply the Boolean in build.py), and close it with a section face, a flat cap
    on the cut plane in its own flat colour, with the inner detail (hatching, labels) on it, tagged `overlay` when it
    is only drawn on. Then cut the gas at the same plane: a `volume` (flame, steam) is clipped to the same cut as the
    solids, or it floats in front of the opened part. See `07-checks.md` for the checks a cutaway meets.
    **Rigid parts: join, or tag the parent `rigid`.** A forged part built from several meshes (a crank and its pin)
    is one solid: join the meshes into one (`bpy.ops.object.join()`), or, when they must stay separate objects, tag
    the parent `rigid` so `overlap` does not test them against each other. The group is a parent and its children
    that don't move on their own: a keyed child (a piston under the block) is still checked against the rest.
14. **Parts in contact share the moving parent.** When two parts touch (a rod in its cylinder, a part on a moving
    deck), parent both to the moving part that carries them. When you replace a part's constructor, keep its
    parenting: have part builders return parented parts. A dropped parent leaves one part standing while the other
    sways through it; the checks warn when a `contact:` pair follows different moving parents and drifts apart.
15. **Never let two faces share a plane, even inside one mesh.** Two faces on one plane flicker in the render
    (z-fighting), between two objects and inside one joined object alike. Joined boxes in one object are the usual
    cause: a ledge whose top is flush with the body's top, a column whose outer face is flush with the wall's, a
    band whose side faces lie on its neighbour's. Tuck one face inside the other (make the smaller part 0.5 to 1 mm
    thinner, or sink it that far into the body) or stop one part at the other's face. The checks report it as
    `self_zfight` (an error when the two faces have different materials).

`BLENDER preview SHORT` runs the whole rebuild chain after a change (build, `state done build`, mix, check, preview
render, frame-check, edit), so even a one-number camera tweak is one command; then look at the edited video itself
with `BLENDER grab SHORT --preset preview --at <s>...` (or `--sheet` for a contact sheet of the whole edit).

### Where the overlays sit (1080x1920, pixel rows from the top)

Frame the heroes around the overlays the edit draws (`bsa/layout.py`, `bsa/blender/edit.py`):

- **Safe area:** x 60-940, y 220-1500. The bottom 420 px and the right 140 px are under the platform's buttons.
- **Caption band: rows about 1165-1395 (61-73% down the frame)** whenever a caption shows, full safe width. That
  is a two-line card (default 64 px captions: a card wraps at about 22 characters, so most cards are two lines) with
  its box (with `caption.style outline` there is no box and a card is as wide as its text, but the band is the same
  height: plan for it as if the box were there); a one-line card covers about 1245-1395. A larger `style.caption.size` makes the band taller upward. Keep
  heroes, the parts the line talks about, scale figures and comparison bars out of this band while captions show:
  the band is not the bottom fifth, it is two-thirds of the way down.
- **Badge: top-left, rows about 221-297**, x from 61 to about 100 + 17 px per character (about 400 for "MOTION
  EXAGGERATED"); stacked (plain) labels follow below it, about 88 px each.
- **Frame with `bsa.blender.camera.frame_objects`, not by trial and error.** Set the camera's angle, then
  `camera.frame_objects(cam, [objects...], frames=[f0, ..., f1])` moves it along its view axis (an orthographic
  camera: its `ortho_scale`) and slides it in its own plane until the objects' bounding boxes, at every frame you
  give (the extremes of the motion), just fill the band between the top cards and the caption band, centred in it
  (`bsa.layout.target_area`: x 60-940, rows about 321 to 1141: below the badge row, above the captions, 24 px inside;
  `margin=` to change that, `avoid=None` for a shot with no captions, `top=None` for a shot with no badge,
  `top=layout.top_cards_band(labels=2)` for a badge and two stacked labels, `aim=True` to turn the camera to the
  objects first, `center=False` to keep them where they sit). To put the subject on chosen screen rows instead, pass
  `px_top=` / `px_bottom=` (pixels from the top of the 1080x1920 frame): a tall subject's top and bottom land on
  them, a wide one is centred between them, so a wide shot can sit low, just above the captions, instead of leaving
  an empty floor under it. Add `px_left=` / `px_right=` for a whole target box per shot (rows 820-1250 under a
  title card, say). `shift=True` centres with the lens shift (`shift_x` / `shift_y`, keyed with `key=`) instead of
  sliding the camera: it keeps its angle and only moves along its view axis. The camera's real lens and sensor fit are used for the 1080x1920 frame, whatever the
  scene's resolution is while building. Pass `shot="s02"` so messages and findings name the shot. It returns the
  box it reached; then look at the still. `key=FRAME` keys the framed position: it is safe on an already animated
  camera (it starts from the camera's pose now, measuring other frames does not snap it back, existing keys stay).
  Without `key` the new position is lost at the next frame change on a keyed camera.
- **Shots with kit cards.** With a brand kit the top cards (logo, category tag, corner stack, title card, value
  bars) take more rows than a badge. Measure them and frame under them:

  ```python
  kit = bsa.kit.kit_for(bsa.settings.load_settings(), short)   # None without a kit
  font = bsa.cards.card_font(kit, bsa.fonts.font_caches(short_dir)) if kit else None  # the edit's font
  top = bsa.kitlayout.top_band(short, shot, kit, font) if kit else layout.top_cards_band(labels=2)  # None: no top cards
  camera.frame_objects(cam, [hero], top=top, shot=shot.id)
  ```

  Pass the same `top=` to `camera.move`. A shot with a `title_card` or `bars` takes rows under the other top
  cards, so the subject starts lower: the band includes them. Without a kit, keep using
  `top=layout.top_cards_band(labels=2)` as above.
- **Camera moves: `camera.move`, never two keyed ends.** Framing only the two ends of an orbit or a swing and
  letting Blender interpolate goes wrong: location and rotation interpolate apart, and the framing also slides the
  camera sideways, so the in-between poses look past the subject (a shot can lose its subject halfway and still
  pass both end stills). Re-framing every 8 frames by hand is no cure either: the distance bumps between keys.
  Frame the start (`frame_objects(cam, objs, key=f0)`), then `camera.move(cam, objs, f0, f1, orbit=90)` (degrees
  about the vertical through the subject; `tilt=` degrees up or down; `end_at=(x, y, z)` to end where a camera
  position says; `to=[part]` to push in to a part, or with `orbit` too). It turns the start pose about the subject
  on a smoothstep, frames a pose every 2 frames (`every=`) into the same band with the same options as
  `frame_objects` (`px_top=`, `shift=`, `above_ground`...), eases the distance so it never bumps, keys Euler
  rotations without flips, and replaces the camera's keys between `f0` and `f1`. The subject stays in the band the
  whole way; read its `warnings` as for `frame_objects`. `frame_edge` errors when most of a hero leaves the frame
  for half a second or more (`07-checks.md`).
  `camera.frame_box(cam, lo, hi, of=obj)` frames a box instead (`lo`, `hi` its corners, in `obj`'s own coordinates,
  following it; in the world without `of`): a part of one long mesh, with no helper object. The camera never ends
  up under the ground: centring slides it along its own up axis, so a camera aimed up from low down would sink;
  instead it is lifted just above the ground's top and pitched down so the subject is still framed in the band (the
  result's `lifted` names the ground). A subject wholly under the ground, or ground it cannot get above, raises
  `FramingError` naming the shot, the camera and the ground (`above_ground=False` only warns, the old way). Read the
  result's `warnings` (also printed as a `FramingWarning`, kept on the scene, named by the preview chain's build
  step and listed by the checks as `framing` findings on the review page): the camera sent far off (more than 5
  times the box's size or new distance: the objects are not where the camera looked, often because a parent moved
  or turned them), the box outside the view or past the clip end, or the fit not settling. Fix the cause, never
  ignore it: such a camera renders black or empty stills. A box with no size (an object with no geometry) is
  refused. It measures the objects
  in the scene they are in, also while build.py builds a scene that is not the window's; objects the given (or the
  camera's) scene does not have are refused instead of measured at the origin.
  Judge framing on `--guides` frames (`BLENDER test-frames SHORT --at s01:0.5 --guides`, also on `stills` and
  `grab`): they show the caption zone, the top cards and the framing band the edit and the checks use, outlined on a
  `<name>-guides.png` copy beside each frame.
- **A camera that follows a moving part: `camera.follow`, never keyed by hand.** Hand keys on a camera riding a
  part jitter with every bump of the part, or lag it and lose it. Frame the start (`frame_objects(cam, [part],
  key=f0)`), then one call keys the whole follow every 2 frames (`every=`), aim and position smoothed with the same
  Gaussian as `camera.move` (`smooth=` frames, its sigma; 0 for none), the part kept in the band (`band=True`,
  the same `top=`, `margin=`, `avoid=` as `frame_objects`; where it would not fit, the camera backs off along its
  view axis just enough), the keys between `f0` and `f1` replaced. `target` is an object or a list (their joint
  box). Two modes:

  ```python
  # track a gear's tooth: the camera stays where it is and turns to keep the tooth in the band
  camera.follow(cam, tooth, f0, f1, mode="track", shot=shot.id)
  # ride a piston: the camera keeps its offset in the piston's own space (default: where it is now at f0)
  camera.follow(cam, piston, f0, f1, mode="ride", shot=shot.id)
  ```

  `offset=(x, y, z)` gives the riding offset in the part's own coordinates instead. Perspective cameras only. It
  returns `keys`, `distances` and `warnings` (read them as for `frame_objects`; they are kept for the checks).
- **Wide subjects in a tall frame** (a row of balls, a train, a bridge, a long machine): side-on, a wide subject
  fills the 1080 px width and only a third of the height, and looks small. Instead:
  - Shoot it at a 3/4 angle **along the row** (camera 30-45 degrees off its long axis, a little above): the row
    recedes into depth, so it takes height as well as width and the near end reads large.
  - Use the space it leaves above and below for the overlays (a velocity arrow, an energy bar, a live plot, the
    "1 in, 1 out" label), never for the captions' band.
  - Push in on the part that is acting (the ball being released, the far ball flying out) and cut or move back to
    the whole row only when the whole row matters; `frame_objects` on just that part (with its motion's extreme
    frames) frames the push-in.
- **Near labels** sit just above their object's top and are moved off the captions, the badge, the stacked labels
  and the near labels placed before them, so an object high in the frame or two labelled objects side by side push
  a label sideways or down onto the picture. Leave room above a labelled object, below the badge rows.

## No helper fits

Never refuse a topic because no field helper exists. Write the model or simulation yourself in `source/model.py`
(numpy only; `bsa.fields.physics.integrate.rk4` integrates any ODE), and before animating, **verify it against a
sourced number** (a period, a peak, a speed, a ratio from your facts) with the `bsa.fields.physics.verify` helpers
or your own check; note the comparison in `source/notes.md`. If you had to simplify (2D for 3D, a lumped mass, a
slowed-down process), the shot carries a badge ("Simplified" / "Motion slowed"). Build the motion from the model's
output, exactly as with a ready-made helper.

## Loop endings

A short can end seamlessly back into its first frame, so the picture repeats with no visible seam. Turn it on with
`"loop": true` in short.json, `CLI settings set loop true` for every short, or a style preset that has it
(`fast-loop`); the short's own value wins over the preset, the preset over the setting. With loop on there is no
end card and no closing card (the last shot is not held longer for one), and `CLI mix` wraps the room tone and
effects bed: their last 150 ms fade into the start, the voice is untouched.

Build the picture to loop:

- Start every motion already running at frame 1, at the speed it has at the end. A move that begins from rest and
  ends moving jumps when the short repeats.
- Write cyclic values as a function of the frames from the end: `from bsa.blender.loop import loop_phase,
  whole_turns, hermite_join`; `e = loop_phase(frame, n_frames)` is 0 on the last frame and negative before it. A
  value that is a function of `e` meets itself at the loop.
- Turn things a whole number of times: `whole_turns(rate, n_frames)` gives the turn rate nearest to the one you
  want that completes whole turns, so a wheel or a fan is where it started.
- A move that does not return by itself (a slide, a zoom) is brought back with `hermite_join(v_end, d_end,
  v_start, d_start, t)` over the last frames, matching the slopes at both ends.
- Keep the camera in the loop too: its position, rotation, focal length and focus distance are measured.

The check: `loop` (see the checks) predicts the frame after the last one from the last two and compares it with
frame 1, for the camera, every animated object, shape keys and the bones of armatures: positions within 0.5% of the
scene's size, rotations within 0.5 degrees (whole turns count as equal), focal length within 0.5 mm, shape keys
within 0.01. It warns, naming the object, the channel and the frames; fix it in build.py. It also warns when the
speed changes at the loop point. A short whose first and last shots are in different scenes cannot be measured:
look at the last frame next to the first.

## Animating geometry-nodes values

Do not key a geometry-nodes modifier's own inputs (`mod.properties.inputs[...]["value"]` plus `keyframe_insert`). The
keys are written and survive saving, but on Blender 5.3 a frame-by-frame render (`render_range`, so every background
render) shows every frame as frame 1: the modifier is not re-evaluated when the frame changes. Tested with a plain
`bpy.ops.render.render(animation=True)` as well, so it is Blender, not the plugin; rendering one frame at a time after
`frame_set` does move, which is why it can look fine in the viewport and in a single still.

Key the values on a control Empty's **location** and read them inside the node group instead. Never use scale:
Object Info's Scale output loses the sign (a negative key comes back positive), which is why a value is never stored
as `value + 1` any more.

```python
from bsa.blender import controls

chans = controls.ControlSet("Wave", ["Lo", "Hi", "Phase", "A1", "A2"], collection=coll)  # 5 channels: 2 Empties
chans.key("Phase", frames, phase_values)       # signed floats, any frames; linear between keys
out = chans.wire(node_group)                   # once per group: adds Object inputs "Control 1", "Control 2",
                                               # and returns {"Lo": socket, ...} to link inside the group
chans.bind(modifier, node_group)               # points one modifier at this set's Empties
```

Three signed floats fit on one Empty (X, Y, Z); more channels get more Empties automatically. One node group serves
every object: `wire` it once, then give each object its own `ControlSet` and `bind` it. Values that do not change
over time can stay ordinary modifier inputs.

## Dust, steam and rain

Three optional effects in `bsa.blender.particles`. They work in EEVEE and Cycles; the engine is the user's choice.
Look at a still in the engine the short uses. Call them after the scene's frame rate is set.

`box` and `at` are in scene units. All other sizes and speeds are metres of the real thing. For a model built bigger
than life, pass `scale` (a 2 cm gear built 2 units wide is `scale=100`). `seed` gives another arrangement. Each call
returns the objects, the controls and notes. Read the notes: steam and haze raise EEVEE's volume quality.

These effects do not loop seamlessly. Do not use them in a looping short unless the jump is hidden.

Dust needs a light beam to show. Put a narrow spot light across the box, against a dim background.

```python
from bsa.blender import particles

particles.dust("Dust", ((-0.8, -0.45, 0.0), (0.8, 0.55, 1.2)), haze=0.1)  # haze 0 = no thin air volume
```

Steam needs a light behind it. `spans` are the frames where steam leaves the nozzle; leave it out for always on.

```python
particles.steam("Steam", (0.0, 0.0, 0.19), spans=[(30, 150), (240, None)])  # None: to the end
```

Rain needs a darker background. The floor of the box is the ground. Drops stop and splash on the mesh objects in
`blockers`. Make the box top higher than every blocker. The rain streaks already contain the motion blur.

```python
particles.rain("Rain", ((-2.5, -2.2, 0.0), (2.5, 2.2, 3.6)), blockers=[house], wind=(0.55, 0.0))
```

## Sound mix

Write the mix after the build (it needs the final timing): `CLI mix SHORT` writes `audio/mix.wav` (voice at -15
dBFS while speaking, effects at -23 dBFS where they sound, ducked 10 dB under speech, a room tone floor when one is
cached, peak -1 dBFS) and runs
`source/sound.py` if present (`sound.md`). Check the returned `levels`, measured on the finished mix the way the
targets are set: `voice_dbfs` is the mix while the voice is speaking (pauses don't count), about -15 (-14 to -17);
`bed_dbfs` is the mix where the effects sound clear of speech (silence between sparse effects doesn't count), about
-23 (-21 to -27: it reads lower when the loudest effects land under speech, where they duck); `peak_dbfs` at or
under -1; `effects_under_voice_db` 10 or more (`sound.md`). `null` means there is no voice or no effects. Far outside those
ranges: look at `level_db` and `sound.py`.

## Test the camera first

For a camera-led short (the camera's move is the story: a fly-through, a one-take, a camera riding a part), and
before any long render of a complex move, look at the move itself before the look and the checks:
`BLENDER camtest SHORT [--scale 0.33] [--shots s01,s02]`. It renders the camera path in Workbench grey (solid
grey, no textures, cards, captions or Freestyle lines) into `review/camtest/camtest.mp4`, with a contact sheet
(`camtest-sheet.png`) and `camtest.json`, in minutes. It is a draft view of the camera, never a picture: the user's
engine and every setting it touches are restored, and the .blend is never saved. It refuses, before anything
renders, a short that is not built for this timing (build first) and a shot whose scene has no camera. The clip is
out of date once the .blend or the timing changes: run it again after a rebuild. Show the user the clip and the
sheet; fix the move in build.py, never by hand in the .blend.

## Finish

Re-render the stills (`BLENDER stills SHORT`) and look at them again: the final build must still match what the user
approved. Then `CLI state SHORT done build` and go to the checks. Marking `build` done clears `checks`, `preview` and
`final`: a rebuilt scene must be checked and rendered again (the final render and edit also refuse checks that ran on
an older build or timing).
