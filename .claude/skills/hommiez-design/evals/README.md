# Evals for the hommiez-design skill

Each case is a prompt, reference views and the spec we expect. A case is scored by rendering a candidate spec and comparing its
silhouettes with the reference views.

```
evals/cases/<case>/
  case.json        prompt, the recipe it should start from, pass thresholds
  expected.json    the spec a good designer would write (used for the size check)
  ref-front.png    reference silhouettes: dark shape on a plain light background, any size
  ref-side.png     (side = seen from the left, front on the right)
  ref-top.png      (top = from above, front at the bottom)
  candidate.json   optional: the spec under test (for example, the agent's answer)
```

## Run

```
node evals/score.js                          # every case: candidate.json if present, else expected.json
node evals/score.js pebble-speaker my.json   # one case, a given spec
node evals/score.js --make-refs <case>       # draw ref-*.png from expected.json
```
Run from `.claude/skills/hommiez-design/`. Needs `npm install` there once (playwright-core, uses the system Chromium).

## What the scores mean
- **IoU** per view: overlap of the two silhouettes (intersection over union). Each silhouette is cropped to its own bounding box
  and fitted into the same square, so a photo or a sketch at any scale can be the reference. IoU judges the mass and the proportions.
- **Outline deviation** per view: the farthest the two outlines get from each other (Hausdorff distance), as a share of the
  longer side. IoU hardly notices a missing chamfer or undercut; this does.
- **Size off**: the largest relative difference in overall width, height or depth against `expected.json`.

A case passes when the worst view has IoU at least `pass` (default 0.9), the worst outline deviation is at most `maxDeviation`
(default 0.03, that is 3 percent), the size is within `sizeTolerance` (default 0.1) and the spec passes validate.js.
The worst view counts, not the average, because a chamfer may show in one view only.

How the thresholds were set (December 2026): the wrong recipe (a soft box for the pebble) scores IoU 0.54 and 13 percent deviation;
near misses (a 5 mm chamfer where 15 was asked, a missing undercut, a flat crown on the pebble) score IoU 0.93 to 0.98 but 6 percent
deviation; honest small differences (4 mm off in width, a slightly different crown) score under 1.5 percent deviation.

## Add a case
1. `mkdir evals/cases/<name>` and write `case.json`:
   ```json
   { "prompt": "what the user would say", "recipe": "closest recipe file name", "pass": 0.9, "maxDeviation": 0.03, "sizeTolerance": 0.1 }
   ```
2. Write `expected.json`: start from the recipe, set the numbers the prompt implies, and check it with `scripts/validate.js`.
3. Reference views, either:
   - from a real product photo or sketch: cut the shape out onto a plain white background, one image per view, and save as
     `ref-front.png`, `ref-side.png`, `ref-top.png` (leave out a view you do not have), or
   - from the expected spec: `node evals/score.js --make-refs <name>`.
4. `node evals/score.js <name>` must pass with `expected.json` before the case is useful.

To test the agent: give it `prompt` (and the reference images), let it follow SKILL.md, save its spec as `candidate.json`, then run the scorer.

The three starting cases (`pebble-speaker`, `leaning-console`, `floating-hub`) use references rendered from their expected specs,
so for now they test the pipeline and the agent's numbers, not its eye. Replace them with real photo silhouettes as you collect them.

## The sketch panel test
`node evals/sketch.test.js` opens the spec viewer headless and uses the mouse like a person: it draws a side profile with a sharp
top chamfer and a curved undercut, and a pebble-shaped plan, then checks the 3D side and top views against the drawings
(IoU at least 0.97, outline deviation at most 2 percent). It also checks live updates (under 50 ms), undo and redo, dragging and
double-tapping points, that face parts re-seat on the new surface, and that turning each recipe into curves keeps its form.

## The curve tool test
`node evals/curve.test.js` runs `scripts/curve.js` on `fixtures/drawn-console.json`, a sketchBody whose side profile the user drew
(`"locked": ["side"]`), with a sharp top chamfer and a curved undercut. It checks that:
- a locked curve is refused without the user's words (`--asked`), with exit code 3;
- "Make the top chamfer 10 mm steeper" moves only the side curve's top point (inset 16 to 6 mm, 36.9 to 63.4 degrees), leaves the plan
  and front untouched, and keeps the side locked;
- "make the side profile undercut deeper" moves only the undercut points;
- a size change never stretches another locked curve (it reports a CONFLICT), but does stretch unlocked ones to match;
- `--dry` saves nothing, a parametric body is refused (exit 4), and an edit that makes a curve cross itself fails and is not saved;
- `show` names the chamfers and undercuts in mm and degrees.
