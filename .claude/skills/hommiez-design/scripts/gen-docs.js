#!/usr/bin/env node
// gen-docs.js: writes reference/dsl.md from the shape table in hommie/vendor/spec-core.js and reference/form-recipes.md from the
// tested recipe files in reference/recipes/, so the docs never drift from the code. Run it after changing either.
"use strict";
const fs = require("fs"), path = require("path");
const { core } = require("./lib");
const C = core();

const EX = {
  box: { shape: "box", width: 120, depth: 80, height: 30, radius: 4 },
  softBox: { shape: "softBox", width: 180, depth: 130, height: 36, radius: 18, edge: 8 },
  chamferedSlab: { shape: "chamferedSlab", width: 220, depth: 140, height: 40, chamfer: 12, chamferHeight: 18, chamferFaces: ["front"] },
  doubleChamferSlab: { shape: "doubleChamferSlab", width: 180, depth: 150, height: 46, chamferTop: 8, chamferBottom: 6, undercut: 16, undercutHeight: 8 },
  pebble: { shape: "pebble", width: 160, depth: 120, height: 70, roundness: 2.6, crown: 0.6, foot: 0.75, belly: 0.35 },
  wedge: { shape: "wedge", width: 200, depth: 140, height: 22, heightBack: 50 },
  tower: { shape: "tower", width: 110, depth: 110, height: 300, radius: 30, taper: 0.92 },
  dome: { shape: "dome", width: 140, depth: 140, height: 90, apexFlat: 0.25 },
  sketchBody: { shape: "sketchBody",
    side: [[-60, 0, 1], [40, 0, 1], [55, 6], [60, 14, 1], [60, 30, 1], [45, 40, 1], [-60, 40, 1]],
    plan: [[-90, -60, 1], [90, -60, 1], [90, 60, 1], [-90, 60, 1]],
    front: [[-90, 0, 1], [90, 0, 1], [90, 40, 1], [-90, 40, 1]], locked: ["side"] },
};
const PEX = {
  grille: { type: "grille", face: "front", y: 26, width: 60, height: 14, slots: 10, slotWidth: 2, through: true },
  button: { type: "button", face: "top", x: 60, z: -20, diameter: 12, proud: 1 },
  slot: { type: "slot", face: "back", y: 14, x: -40, width: 30, height: 6, through: true },
};
const REQ = new Set(["width", "depth", "height", "side", "plan", "front"]);
const fmtK = (k, v) => v === null || v === undefined ? (REQ.has(k) ? "required" : "none") : JSON.stringify(v);
const range = (f) => f.min == null ? "" : `${f.min} to ${f.max}`;
const table = (fields) => "| field | default | range | meaning |\n|---|---|---|---|\n" +
  Object.entries(fields).map(([k, f]) => `| \`${k}\` | ${fmtK(k, f.def)} | ${range(f)} | ${f.help} |`).join("\n");

let md = `# Hommiez form spec (DSL)

Generated from \`hommie/vendor/spec-core.js\` by \`scripts/gen-docs.js\`. Do not edit by hand: change the code and regenerate.

## Axes and units
- Millimetres everywhere. **Y is up, +Z is the front, +X is the right side.** The origin is the centre of the footprint, on the floor.
- Views: FRONT looks from +z (x to the right, y up). SIDE looks from the left, so the front (+z) is on the **right** of the picture.
  TOP looks down with the front at the **bottom** of the picture (x to the right, z downward).

## A spec file
\`\`\`json
{
  "name": "Desk console",
  "note": "One line on the intent, shown under the title.",
  "units": "mm",
  "body": { "id": "shell", "shape": "chamferedSlab", "width": 220, "depth": 140, "height": 40, "chamfer": 12, "chamferFaces": ["front"] },
  "parts": [ { "type": "button", "face": "top", "x": 80, "diameter": 12 } ]
}
\`\`\`
- Use \`"body"\` for one body or \`"bodies": [...]\` for a stack. Bodies stack bottom to top: a body without \`y\` starts where the one
  below it ends. Give \`y\` only for an intended overlap; a gap is an error.
- Every body is a **loft**: its plan outline (TOP view) swept up the height, scaled at each height to the FRONT width and the SIDE depth.
  So a shape is three orthographic curves. The parametric shapes below build those curves for you; \`sketchBody\` takes them directly.
- Spec files live in \`projects/<project>/specs/<name>.json\`.

## Fields every body takes
${table(C.COMMON)}
| \`id\` | none |  | name, used by parts (\`"body": "<id>"\`) and in messages |
| \`material\` | "abs-white" |  | one of the materials below |
| \`color\` | none |  | any CSS colour, overrides the material colour |

`;
for (const [k, S] of Object.entries(C.SHAPES)) {
  md += `## \`${k}\`\n${S.help}\n\nPlan outline: ${{ rect: "rectangle with optional corner radius", super: "superellipse (roundness)", points: "the drawn plan curve" }[S.plan]}.\n\n` +
    table(S.fields) + "\n\nExample:\n```json\n" + JSON.stringify(EX[k]) + "\n```\n\n";
}
md += `### sketchBody curves
- \`side\`: points \`[z, y]\`, the outline seen from the side. \`plan\`: points \`[x, z]\`, seen from above. \`front\`: points \`[x, y]\`, seen from the front.
- Each curve is closed and smoothed with Catmull-Rom. Add a third value \`1\` to make a point sharp (a crease): \`[45, 40, 1]\`.
- At each height y the plan shape is scaled so its width equals the front curve's width at y and its depth equals the side curve's depth at y.
  The plan only gives the shape of the section; its size comes from the side and front curves.
- \`locked\` lists the curves the user drew by hand. Never change a locked curve unless the user asks for that curve by name.
- The three curves share sizes: side and front give the height, side and plan the depth, front and plan the width. When the user
  draws one curve in the sketch panel, the other two are stretched to match it.
- The user draws these in the Canvas sketch panel (Side, Top and Front canvases). The first touch turns a parametric body into
  a sketchBody with the same form; every drawn or dragged curve is added to \`locked\` and saved back into the spec file.

## Face parts
Parts sit on the body's surface: on a chamfer or a curve they follow the surface and tilt with it.
- On \`front\`, \`back\`, \`left\`, \`right\`: give the centre height \`y\` and the offset across the face (\`x\` on front/back, \`z\` on left/right),
  measured from the body's axis.
- On \`top\`: give \`x\` and \`z\`. The part sits where you would see it from above: a flat top, a dome, or the slope of a wedge.
- When the body changes (an edit, a drawn curve), parts re-seat on the new surface by themselves. The validator says when one no longer fits.

| field | default | meaning |
|---|---|---|
${Object.entries(C.PART_COMMON).map(([k, f]) => `| \`${k}\` | ${f.def == null ? "" : JSON.stringify(f.def)} | ${f.help} |`).join("\n")}
| \`type\` | required | ${Object.keys(C.PARTS).join(", ")} |

`;
for (const [k, P] of Object.entries(C.PARTS)) md += `### \`${k}\`\n${P.help}.\n\n` + table(P.fields) + "\n\nExample:\n```json\n" + JSON.stringify(PEX[k]) + "\n```\n\n";
md += `## Materials
${Object.entries(C.MATERIALS).map(([k, v]) => `\`${k}\` ${v}`).join(", ")}.

## Rules the validator enforces
- Valid JSON, known shapes and fields (unknown fields are warned with a "did you mean").
- Walls at least ${C.MIN_WALL} mm; a recess must leave ${C.MIN_WALL} mm of wall unless it goes through; grille ribs at least ${C.MIN_WALL} mm.
- No section inverted or too small for two walls (except a shape's own closing tip).
- Stacked bodies without gaps.
- Every face part inside its face at its height, with a wall-thick margin; a warning when the surface bends under it.
`;
fs.writeFileSync(path.join(__dirname, "..", "reference", "dsl.md"), md);
console.log("wrote reference/dsl.md");

// ---------- form-recipes.md ----------
const R = [
  ["chamfered-slab", "Chamfered slab", "A slab with one or more top edges cut at an angle.",
   "Desk consoles, keyboards, docks: anything whose top should lean toward the user. Front-only chamfer = leaning; all four = a lighter, faceted lid.",
   "chamfer (cut-in), chamferHeight (how far down), chamferFaces. Steeper = larger chamferHeight for the same chamfer."],
  ["double-chamfer-undercut", "Double-chamfer slab with undercut", "Top and bottom edges chamfered; optional recessed plinth so it floats.",
   "Hubs, routers, base stations, speakers that sit on a table and should look light. The undercut hides the foot and casts a shadow line.",
   "chamferTop, chamferBottom, undercut (plinth inset), undercutHeight, undercutCurve (true = curved, false = stepped)."],
  ["pebble", "River-stone pebble", "Soft superellipse plan, widest low down, domed top, flat foot.",
   "Hand-held or palm objects, soft speakers, remotes, sensors meant to feel friendly. Not for things with flat faces for screens.",
   "roundness (2 ellipse .. 10 rounded rectangle), crown (dome), foot (flat underside), belly (height of the widest point)."],
  ["wedge", "Wedge", "Low front, high back: the top is one slope facing the user.",
   "Control panels, alarm clocks, mixers, anything read or touched from the front at a desk.",
   "height (front), heightBack, topDepth (flat strip at the back). Parts on the slope use face front with y above height."],
  ["vertical-tower", "Vertical tower", "Tall body, rounded corners, slight taper, on a plinth.",
   "Purifiers, tower speakers, lamps, routers standing upright: small footprint, presence in a room.",
   "taper (top / bottom size), radius (corner softness), a plinth body underneath for a shadow line."],
  ["dome", "Dome", "Half-ellipsoid on a flat base, optional flat top.",
   "Smart speakers, night lights, sensors that are approached from any side.",
   "height vs width (squat or tall), apexFlat (flat top for controls), roundness (round or squarish plan)."],
  ["soft-box", "Soft-edged box", "A box with every edge rounded.",
   "Friendly appliances, chargers, routers, power banks: the safe default when nothing else fits.",
   "radius (plan corners), edge (top edge roll), edgeBottom (0 = flat sharp foot)."],
];
let rm = `# Form recipes

Tested starting points. Every one passes \`validate.js\` and renders cleanly. Generated by \`scripts/gen-docs.js\` from \`reference/recipes/*.json\`.
**Start every new form from the closest recipe.** Copy the file into \`projects/<project>/specs/\`, rename, then change numbers.
If none fits, use \`sketchBody\` (three drawn curves, see dsl.md) and start from the recipe whose views look closest.

| recipe | shape |
|---|---|
` + R.map(([f, t, d]) => `| [${t}](#${f}) | ${d} |`).join("\n") + "\n\n";
for (const [f, t, d, when, knobs] of R) {
  const file = path.join(__dirname, "..", "reference", "recipes", f + ".json"), spec = JSON.parse(fs.readFileSync(file, "utf8")), v = C.validate(spec);
  if (!v.ok) throw new Error(f + " does not validate: " + v.errors.join("; "));
  rm += `<a id="${f}"></a>\n## ${t}\n${d}\n\n**When:** ${when}\n\n**Knobs:** ${knobs}\n\nFile: \`reference/recipes/${f}.json\`\n\`\`\`json\n${JSON.stringify(spec, null, 1)}\n\`\`\`\n\n`;
}
fs.writeFileSync(path.join(__dirname, "..", "reference", "form-recipes.md"), rm);
console.log("wrote reference/form-recipes.md");
