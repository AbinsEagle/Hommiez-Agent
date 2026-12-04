#!/usr/bin/env node
// validate.js <spec.json> [more.json ...]
// Checks a Hommiez form spec: JSON schema, face parts inside the face at their height, stacked bodies without gaps,
// no section too small or inverted, walls at least 1.5 mm. Prints one fixable line per problem. Exit 1 if any spec fails.
"use strict";
const { core, readSpec } = require("./lib");
const C = core();

const files = process.argv.slice(2);
if (!files.length) { console.error("usage: validate.js <spec.json> [more.json ...]"); process.exit(2); }
let bad = 0;
for (const f of files) {
  let v;
  try { v = C.validate(readSpec(f)); } catch (e) { v = { ok: false, errors: [e.message], warnings: [] }; }
  console.log((v.ok ? "PASS " : "FAIL ") + f);
  v.errors.forEach((e) => console.log("  error: " + e));
  v.warnings.forEach((w) => console.log("  warning: " + w));
  if (!v.ok) bad++;
}
if (files.length > 1) console.log(`${files.length - bad}/${files.length} passed`);
process.exit(bad ? 1 : 0);
