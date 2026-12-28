// Bundles src/app.jsx with React into one script for the explorer page. The output is committed
// (src/regkg/explorer_app.js), so `build-explorer` and `build-site` need Python only; a test rebuilds it and
// compares. Usage: node build.mjs [output file]
import { build } from "esbuild";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";
import { readFileSync, writeFileSync } from "node:fs";

const here = dirname(fileURLToPath(import.meta.url));
const out = process.argv[2] ? resolve(process.argv[2]) : resolve(here, "../src/regkg/explorer_app.js");
// React, React DOM and the scheduler are MIT-licensed: their notice travels with every copy of the bundle.
const notice = ["react", "react-dom", "scheduler"].map(name => readFileSync(resolve(here, "node_modules", name, "LICENSE"), "utf8").trim());
if (new Set(notice).size !== 1 || notice[0].includes("*/")) throw new Error("the bundled packages no longer share one plain licence text");
const banner = "/*! This script bundles React, React DOM and Scheduler under the following licence.\n\n" + notice[0] + "\n*/";
await build({ banner: { js: banner },
  entryPoints: [resolve(here, "src/app.jsx")], outfile: out, bundle: true, minify: true, format: "iife", target: "es2019",
  jsx: "automatic", charset: "ascii", legalComments: "none", logLevel: "warning",
  define: { "process.env.NODE_ENV": '"production"' },
});
// The script sits inside a script element of the page: it may not end that element or open a comment.
const text = readFileSync(out, "utf8");
for (const bad of ["</script", "<!--", "__DATA__", "__APP__"]) {
  if (text.toLowerCase().includes(bad.toLowerCase())) throw new Error("the bundle contains " + bad + ", which the page cannot hold inline");
}
writeFileSync(out, text.endsWith("\n") ? text : text + "\n");
console.log(JSON.stringify({ written: out, bytes: Buffer.byteLength(text) }));
