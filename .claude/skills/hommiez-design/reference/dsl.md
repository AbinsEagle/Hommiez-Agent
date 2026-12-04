# Hommiez form spec (DSL)

Generated from `hommie/vendor/spec-core.js` by `scripts/gen-docs.js`. Do not edit by hand: change the code and regenerate.

## Axes and units
- Millimetres everywhere. **Y is up, +Z is the front, +X is the right side.** The origin is the centre of the footprint, on the floor.
- Views: FRONT looks from +z (x to the right, y up). SIDE looks from the left, so the front (+z) is on the **right** of the picture.
  TOP looks down with the front at the **bottom** of the picture (x to the right, z downward).

## A spec file
```json
{
  "name": "Desk console",
  "note": "One line on the intent, shown under the title.",
  "units": "mm",
  "body": { "id": "shell", "shape": "chamferedSlab", "width": 220, "depth": 140, "height": 40, "chamfer": 12, "chamferFaces": ["front"] },
  "parts": [ { "type": "button", "face": "top", "x": 80, "diameter": 12 } ]
}
```
- Use `"body"` for one body or `"bodies": [...]` for a stack. Bodies stack bottom to top: a body without `y` starts where the one
  below it ends. Give `y` only for an intended overlap; a gap is an error.
- Every body is a **loft**: its plan outline (TOP view) swept up the height, scaled at each height to the FRONT width and the SIDE depth.
  So a shape is three orthographic curves. The parametric shapes below build those curves for you; `sketchBody` takes them directly.
- Spec files live in `projects/<project>/specs/<name>.json`.

## Fields every body takes
| field | default | range | meaning |
|---|---|---|---|
| `width` | required | 2 to 3000 | size along X (left to right) |
| `depth` | required | 2 to 3000 | size along Z (back to front) |
| `height` | required | 1 to 3000 | size along Y (up) |
| `y` | none | -3000 to 3000 | height of the base; leave out to stack on the body below |
| `x` | 0 | -3000 to 3000 | centre offset along X |
| `z` | 0 | -3000 to 3000 | centre offset along Z |
| `wall` | 2 | 0.5 to 20 | shell thickness, must be at least 1.5 |
| `id` | none |  | name, used by parts (`"body": "<id>"`) and in messages |
| `material` | "abs-white" |  | one of the materials below |
| `color` | none |  | any CSS colour, overrides the material colour |

## `box`
Straight box. With radius it has rounded vertical edges.

Plan outline: rectangle with optional corner radius.

| field | default | range | meaning |
|---|---|---|---|
| `radius` | 0 | 0 to 500 | plan corner radius (vertical edges) |

Example:
```json
{"shape":"box","width":120,"depth":80,"height":30,"radius":4}
```

## `softBox`
Box with every edge rounded: the friendly appliance look.

Plan outline: rectangle with optional corner radius.

| field | default | range | meaning |
|---|---|---|---|
| `radius` | 8 | 0 to 500 | plan corner radius |
| `edge` | 6 | 0 to 200 | rounding of the top and bottom edges |
| `edgeBottom` | none | 0 to 200 | bottom edge rounding if different from edge |

Example:
```json
{"shape":"softBox","width":180,"depth":130,"height":36,"radius":18,"edge":8}
```

## `chamferedSlab`
Slab with a cut top edge. Chamfer only the front for a console that leans toward the user.

Plan outline: rectangle with optional corner radius.

| field | default | range | meaning |
|---|---|---|---|
| `radius` | 0 | 0 to 500 | plan corner radius |
| `chamfer` | 6 | 0 to 500 | how far the top edge is cut in |
| `chamferHeight` | none | 0 to 500 | how far down the cut goes (default = chamfer, a 45 degree cut) |
| `chamferFaces` | ["front","back","left","right"] |  | which top edges are cut: any of front, back, left, right |

Example:
```json
{"shape":"chamferedSlab","width":220,"depth":140,"height":40,"chamfer":12,"chamferHeight":18,"chamferFaces":["front"]}
```

## `doubleChamferSlab`
Slab cut at the top and bottom edges, optionally floating on a recessed plinth (undercut).

Plan outline: rectangle with optional corner radius.

| field | default | range | meaning |
|---|---|---|---|
| `radius` | 0 | 0 to 500 | plan corner radius |
| `chamferTop` | 6 | 0 to 500 | top edge cut-in |
| `chamferTopHeight` | none | 0 to 500 | top cut height (default = chamferTop) |
| `chamferBottom` | 4 | 0 to 500 | bottom edge cut-in |
| `chamferBottomHeight` | none | 0 to 500 | bottom cut height (default = chamferBottom) |
| `undercut` | 0 | 0 to 500 | inset of the plinth under the body; 0 = none |
| `undercutHeight` | 0 | 0 to 500 | height of that plinth |
| `undercutCurve` | false |  | true = the undercut curves in (quarter ellipse) instead of a step |

Example:
```json
{"shape":"doubleChamferSlab","width":180,"depth":150,"height":46,"chamferTop":8,"chamferBottom":6,"undercut":16,"undercutHeight":8}
```

## `pebble`
River-stone: soft plan, widest low down, domed top, flat underside to sit on.

Plan outline: superellipse (roundness).

| field | default | range | meaning |
|---|---|---|---|
| `roundness` | 2.6 | 2 to 12 | plan squareness: 2 = ellipse, 4 = squircle, 10 = nearly a rounded rectangle |
| `crown` | 0.55 | 0.1 to 1 | how domed the top is: 1 = a full half-ellipse, 0.1 = nearly flat |
| `foot` | 0.8 | 0.3 to 1 | size of the flat underside as a share of the full plan |
| `belly` | 0.35 | 0.05 to 0.9 | height of the widest point as a share of the height |

Example:
```json
{"shape":"pebble","width":160,"depth":120,"height":70,"roundness":2.6,"crown":0.6,"foot":0.75,"belly":0.35}
```

## `wedge`
Front is lower than the back; the top slopes down toward the user. height is the FRONT height.

Plan outline: rectangle with optional corner radius.

| field | default | range | meaning |
|---|---|---|---|
| `radius` | 0 | 0 to 500 | plan corner radius |
| `heightBack` | none | 1 to 3000 | height at the back (height is the front) |
| `topDepth` | 0 | 0 to 3000 | depth of a flat strip left at the top back |

Example:
```json
{"shape":"wedge","width":200,"depth":140,"height":22,"heightBack":50}
```

## `tower`
Tall vertical body, optionally tapering. For speakers, purifiers, lamps.

Plan outline: rectangle with optional corner radius.

| field | default | range | meaning |
|---|---|---|---|
| `radius` | 0 | 0 to 500 | plan corner radius |
| `taper` | 1 | 0.2 to 1.5 | top size as a share of the bottom size |

Example:
```json
{"shape":"tower","width":110,"depth":110,"height":300,"radius":30,"taper":0.92}
```

## `dome`
Half-ellipsoid on a flat base.

Plan outline: superellipse (roundness).

| field | default | range | meaning |
|---|---|---|---|
| `roundness` | 2 | 2 to 12 | plan squareness (2 = round) |
| `apexFlat` | 0 | 0 to 0.9 | flat top as a share of the width |

Example:
```json
{"shape":"dome","width":140,"depth":140,"height":90,"apexFlat":0.25}
```

## `sketchBody`
Defined by the three drawn curves. The plan is swept up the height and scaled to the front width and side depth.

Plan outline: the drawn plan curve.

| field | default | range | meaning |
|---|---|---|---|
| `side` | required |  | side profile, points [z, y] (or [z, y, 1] for a sharp point), outline of the body seen from the right |
| `plan` | required |  | top plan, points [x, z] (or [x, z, 1]), outline seen from above |
| `front` | required |  | front section, points [x, y] (or [x, y, 1]), outline seen from the front |
| `locked` | [] |  | curves the user drew by hand: side, plan or front; the agent must not change them unless asked |

Example:
```json
{"shape":"sketchBody","side":[[-60,0,1],[40,0,1],[55,6],[60,14,1],[60,30,1],[45,40,1],[-60,40,1]],"plan":[[-90,-60,1],[90,-60,1],[90,60,1],[-90,60,1]],"front":[[-90,0,1],[90,0,1],[90,40,1],[-90,40,1]],"locked":["side"]}
```

### sketchBody curves
- `side`: points `[z, y]`, the outline seen from the side. `plan`: points `[x, z]`, seen from above. `front`: points `[x, y]`, seen from the front.
- Each curve is closed and smoothed with Catmull-Rom. Add a third value `1` to make a point sharp (a crease): `[45, 40, 1]`.
- At each height y the plan shape is scaled so its width equals the front curve's width at y and its depth equals the side curve's depth at y.
  The plan only gives the shape of the section; its size comes from the side and front curves.
- `locked` lists the curves the user drew by hand. Never change a locked curve unless the user asks for that curve by name.
- The three curves share sizes: side and front give the height, side and plan the depth, front and plan the width. When the user
  draws one curve in the sketch panel, the other two are stretched to match it.
- The user draws these in the Canvas sketch panel (Side, Top and Front canvases). The first touch turns a parametric body into
  a sketchBody with the same form; every drawn or dragged curve is added to `locked` and saved back into the spec file.

## Face parts
Parts sit on the body's surface: on a chamfer or a curve they follow the surface and tilt with it.
- On `front`, `back`, `left`, `right`: give the centre height `y` and the offset across the face (`x` on front/back, `z` on left/right),
  measured from the body's axis.
- On `top`: give `x` and `z`. The part sits where you would see it from above: a flat top, a dome, or the slope of a wedge.
- When the body changes (an edit, a drawn curve), parts re-seat on the new surface by themselves. The validator says when one no longer fits.

| field | default | meaning |
|---|---|---|
| `face` | "front" | front, back, left, right or top |
| `y` |  | centre height (not used on top) |
| `x` | 0 | offset along X (front/back/top) |
| `z` | 0 | offset along Z (left/right/top) |
| `body` |  | id of the body it sits on (default: the one at its height) |
| `material` |  | material name |
| `type` | required | grille, button, slot |

### `grille`
Row of slots, e.g. a speaker grille.

| field | default | range | meaning |
|---|---|---|---|
| `width` | 30 | 2 to 1000 | overall width |
| `height` | 20 | 2 to 1000 | overall height |
| `slots` | 6 | 1 to 200 | number of slots |
| `slotWidth` | 2 | 0.5 to 50 | width of each slot |
| `depth` | 1 | 0 to 50 | recess depth |
| `through` | true |  | slots cut through the wall |

Example:
```json
{"type":"grille","face":"front","y":26,"width":60,"height":14,"slots":10,"slotWidth":2,"through":true}
```

### `button`
Round push button.

| field | default | range | meaning |
|---|---|---|---|
| `diameter` | 12 | 2 to 200 | diameter |
| `proud` | 1.5 | -10 to 30 | how far it stands out (negative = sunk) |

Example:
```json
{"type":"button","face":"top","x":60,"z":-20,"diameter":12,"proud":1}
```

### `slot`
Rectangular opening or recess (port, card slot, vent).

| field | default | range | meaning |
|---|---|---|---|
| `width` | 20 | 1 to 1000 | width |
| `height` | 4 | 0.5 to 1000 | height |
| `depth` | 0.5 | 0 to 100 | recess depth |
| `through` | false |  | cuts through the wall |

Example:
```json
{"type":"slot","face":"back","y":14,"x":-40,"width":30,"height":6,"through":true}
```

## Materials
`abs-white` #EDEBE6, `abs-grey` #8C8F94, `abs-black` #2A2B2E, `abs-sand` #D8CBB4, `teak` #A8693A, `oak` #C9A06A, `walnut` #6B4A33, `aluminium` #B9BEC4, `steel` #8E949B, `rubber` #26272A, `glass` #9FC3D1, `accent-orange` #E8772E, `accent-green` #4FB286.

## Rules the validator enforces
- Valid JSON, known shapes and fields (unknown fields are warned with a "did you mean").
- Walls at least 1.5 mm; a recess must leave 1.5 mm of wall unless it goes through; grille ribs at least 1.5 mm.
- No section inverted or too small for two walls (except a shape's own closing tip).
- Stacked bodies without gaps.
- Every face part inside its face at its height, with a wall-thick margin; a warning when the surface bends under it.
