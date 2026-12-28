# ADR 0026: The explorer page's script is React, bundled into the one file

Status: accepted, twenty-seventh session (2026-12-28).

## Context

The explorer page drew itself with about 560 lines of hand-written script inside the Python template. The owner asked
for the page to be migrated to React and chose, of three shapes offered, "React, one self-contained file per page":
the page stays one file that loads nothing, and the site stays a home page and one page per part.

## Decision

1. **Source in `ui/`, bundle committed.** `ui/src/app.jsx` holds the components. `ui/build.mjs` (esbuild, pinned with
   React in `ui/package-lock.json`) bundles it with React into `src/regkg/explorer_app.js`, which is committed and
   shipped as package data. Building a page therefore still needs Python only; Node is needed to change the script.
2. **The shell stays in Python.** `explorer.TEMPLATE` is the head, the styles, a root element, the data block and a
   marker for the script. `explorer.page_template()` puts the script in; `build-explorer` and `build-site` use it.
3. **The committed bundle is checked.** A test rebuilds it from source and compares bytes (required in CI's `browser`
   job with `REGKG_REQUIRE_UI_BUILD=1`, skipped where Node or `ui/node_modules` is missing). The bundler and the
   Python loader both refuse a script that could close its script element, open a comment or hold a page marker.
4. **Same page.** Element IDs, class names, addresses (`#s=`, `#p=`, `#i=`, `v`, `t`), wording and styles are
   unchanged, so the browser tests apply as they were. Before the change was committed the old and the new page were
   compared on the synthetic corpus: ten views at two widths in both themes, 40 of 40 screenshots identical.
5. **What the safety checks now cover.** React's own code names `innerHTML` and three namespace addresses, so the
   checks for forbidden words and for "no URL" apply to what this project writes (the shell and `ui/src/app.jsx`) and
   to a built page with the bundle taken out (`explorer.without_app`). Our components never use
   `dangerouslySetInnerHTML`; every string from the store is a React text child. What keeps the whole script from
   loading anything is unchanged: the page's policy (`default-src 'none'`), and the browser tests still fail on any
   request.
6. **Only React is bundled.** The components import `react`, `react-dom` and `react-dom/client` and nothing else (a
   test checks). Their MIT notice is written at the top of the bundle.

## Consequences

- Each page is about 235 KB larger (about 72 KB compressed).
- Two bugs went with the old script, both visible on the published site until it is republished. With a search
  typed, a paragraph that opens with a designator ("(a) ...") was drawn with its marked hits replaced by the text
  "[object HTMLElement]" and commas. And a section with one observed version showed the word "false" above its text,
  where the version picker would be. The React page does neither; browser tests now check both.
- A page still shows nothing without JavaScript; it now says so. Pre-rendering the text into the HTML was offered and
  not chosen.
- Changing the page means editing `ui/src/app.jsx`, running `npm run build` in `ui/`, and committing both files.
