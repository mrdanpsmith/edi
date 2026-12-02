# Restructuring Edi's source tree

Status: proposal. Nothing has moved yet.

## Why

The folder tree should tell a reader what Edi is made of. Today it does not:

- `src/` holds 105 modules and 87 unit tests in one flat folder. Mermaid
  (12 files), spreadsheets and formulas (17), encryption, code blocks, find,
  tabs and the app shell all sit side by side, told apart only by name
  prefixes that are themselves inconsistent (`mermaid-edit.ts` but
  `mermaidCdn.ts`, `formula-builtins.ts` but `formulaDsl.ts`).
- `src/node/` groups node views by *kind* rather than feature, so the table's
  nine files live apart from the spreadsheet code they belong to.
- `backend/` holds 27 modules in one folder: the window, file IO, version
  history, code execution and settings.
- `tests/` mixes the languages: Python tests (`test_*.py`, `tests/window/`)
  sit beside the TypeScript browser tests (`tests/browser/`) and the
  TypeScript test harness (`tests/harness/`), while TypeScript unit tests live
  in `src/`. A frontend developer and a backend developer each have to know
  which half of `tests/` is theirs.
- `tests/window/test_window.py` is one file of 10,843 lines and 190 tests.

The repository map in `docs/architecture.md` exists to make up for this, and
a map nobody reads is not a fix.

## Goals and non-goals

Goals:

- **Frontend and backend are separate trees**, each with its own source and
  its own tests, so each half can be worked on without knowing the other's
  layout.
- **Inside each, group by feature.** Everything about diagrams in one folder,
  everything about spreadsheets in another, node views, styles and tests
  included.
- **Names say what a file is within its folder.** `mermaid/edit.ts`, not
  `mermaid-edit.ts` beside forty unrelated files. One naming case throughout.
- **Every commit is a pure move**: files moved and imports fixed, with no
  change to what any file does. `git log --follow` and blame then survive, and
  a reviewer can trust a move commit without reading every line.

Non-goals:

- No behaviour change, no refactoring inside files, no new abstractions. Where
  a file wants splitting (as `window.py` did), that is a separate commit after
  the move.
- No change to the bundle (still one JS file, no code splitting), the file
  format, the contract or the shipped artefacts.

## Decisions for you

Each has a recommendation; the tree below assumes them.

1. **How separate is the frontend?**
    - (a) *Recommended.* A `frontend/` folder holds the TypeScript source
      and the frontend tests. `package.json`, the lockfile and
      the Vite, Vitest, TypeScript and ESLint configs stay at the root,
      pointed at `frontend/`. Every `npm run …` command works as today, from
      the root.
    - (b) `frontend/` is a self-contained npm project with its own
      `package.json`. Cleaner on paper, but every script, CI step, Dockerfile
      and doc that runs npm from the root changes too, for no gain to a
      reader.

2. **Where do the Python tests go?**
    - (a) *Recommended.* `backend/tests/`, mirroring `frontend/tests/`, so
      each half carries its own. PyInstaller bundles only the modules the app
      imports, so the tests never ship.
    - (b) The top-level `tests/` becomes Python-only. Smaller move, but the
      two halves then put their tests in different kinds of place.

3. **Frontend unit tests: beside the module, or in `frontend/tests/`?**
    *Recommended:* beside the module (`frontend/mermaid/edit.ts` and
    `frontend/mermaid/edit.test.ts`), as today and as Vitest projects
    usually do. The browser tests, the window-test harness and their shared
    helpers go in `frontend/tests/`, grouped into the same feature folders.

4. **One naming case.** Today it is half kebab-case (`block-modes.ts`,
    `mermaid-edit.ts`) and half camelCase (`blockDrag.ts`, `formulaDsl.ts`).
    *Recommended:* kebab-case, which the stylesheets and browser tests already
    use. Inside a feature folder the prefix goes too: `mermaid-edit.ts`
    becomes `mermaid/edit.ts`.

5. **Stylesheets.** *Recommended:* each sheet moves beside its feature
    (`mermaid/mermaid.css`), and `frontend/styles.css` keeps importing them in
    today's cascade order, so nothing renders differently. App-wide sheets
    (`base.css`, `dialogs.css`, `menus.css`) stay together in `app/styles/`.

6. **How the imports get rewritten.** About 760 TypeScript import lines,
    43 relative imports inside `backend/` and 46 test imports of `backend.*`
    change. Hand-editing 850 imports is neither reviewable nor safe, and
    neither is a throwaway `sed` or Python rewrite run once and lost.
    *Recommended:* one script, kept as a named file and read before it runs
    (`scripts/move-modules.mjs`). It takes a table of old
    and new paths, `git mv`s each file, and rewrites only the import
    specifiers that resolve to a moved file, using TypeScript's own module
    resolution. Python imports are few enough to edit by hand. Every
    commit's diff is then renames plus import lines, which `git diff -M`
    shows as such.

7. **The repository map.** *Recommended:* once the tree explains itself,
    drop the per-file rows from `docs/architecture.md` and keep the document
    to what a tree cannot show: how the page and the shell talk, and what a
    document may make the machine do. Each feature folder's main module
    keeps a docstring saying what the folder owns; no per-folder README.

## Proposed tree

### Top level

```text
edi/
├── frontend/      the page: TypeScript and the frontend tests
├── index.html     at the root: see below
├── backend/       the shell: Python package, backend tests
├── shared/        edi-contract.json, read by both halves
├── scripts/       build, packaging, release and dev scripts
├── packaging/     installers and desktop files (unchanged)
├── docs/          developer documentation
├── run_edi.py, edi.spec, Dockerfile*, pyproject.toml, requirements*.txt
└── package.json, package-lock.json, vite/vitest/tsconfig/eslint configs
```

The top-level `tests/` goes away. Build output (`dist/`, `dist-app/`,
`coverage*/`) stays where it is.

`index.html` stays at the root (decided in step 2). Vite treats the folder
holding `index.html` as its project root, so moving it into `frontend/` would
move the build's root, its output folder and every test glob Vitest resolves
from that root, for one file that holds no code. It loads
`/frontend/entry.ts`.

### Frontend

One folder per feature. Each line is *new path ← old path*; a file with no
arrow keeps its name and only changes folder. Unit tests (`*.test.ts`) move
with their module and take its new name.

```text
frontend/
├── styles.css                      the cascade: imports every sheet, in order
├── app/                            boot, the window's chrome, app state
│   ├── entry.ts, main.ts
│   ├── app-context.ts              ← appContext.ts
│   ├── state.ts, session.ts, tabs.ts
│   ├── home.ts                     the launcher
│   ├── toolbar.ts, menus.ts, icons.ts
│   ├── context-menu.ts             ← contextmenu.ts
│   ├── context-menu-controller.ts  ← contextMenuController.ts
│   ├── edit-controller.ts          ← editController.ts
│   ├── dialogs.ts                  ← urlDialog.ts (the dialog shell and its prompts)
│   ├── zoom.ts, zoom-controller.ts ← zoomController.ts
│   ├── theme.ts, preferences.ts, utils.ts
│   ├── update-notice.ts            ← updateNotice.ts
│   └── styles/                     base, workspace, tabbar, tabs, toolbar,
│                                   statusbar, dialogs, menus, home, and
│                                   autocomplete (the emoji picker's and the
│                                   formula autocomplete's, shared)
├── shell/                          talking to Python
│   ├── bridge.ts, contract.ts, clipboard.ts
├── documents/                      files and what happens to them
│   ├── files.ts, recents.ts, relink.ts, export.ts
│   ├── file-controller.ts          ← fileController.ts
│   ├── document-format.ts          ← documentFormat.ts
│   ├── disk-changes.ts             ← diskChanges.ts (+ disk-changes.css)
│   └── history-dialog.ts           ← historyDialog.ts (+ history.css)
├── markdown/                       the document model and the format
│   ├── markdown.ts, schema.ts
│   └── remark/                     highlight, sub, sup, mermaid, …  ← remark/
├── editor/                         ProseMirror: editing that is not a block type
│   ├── editor.ts, paste.ts
│   ├── formatting.ts               ← format.ts
│   ├── mark-exit.ts                ← markExit.ts
│   ├── selection-expand.ts         ← selectionExpand.ts
│   ├── image.ts
│   ├── remote-images.ts            ← remoteImages.ts
│   ├── link-security.ts            ← linkSecurity.ts
│   ├── blocks/                     what every block shares
│   │   ├── block-modes.ts
│   │   ├── block-view.ts           ← blockview.ts
│   │   ├── block-drag.ts           ← blockDrag.ts
│   │   ├── block-start.ts          ← blockstart.ts
│   │   ├── press.ts
│   │   ├── hover-band.ts           ← hoverBand.ts
│   │   └── *.css                   block-controls, block-hover, block-selection
│   ├── emoji/                      emoji.ts, plugin.ts ← emojiPlugin.ts,
│   │                               token.ts ← emojiToken.ts
│   └── *.css                       editor, markdown, preview
├── find/                           search.ts, panel.ts ← searchPanel.ts (+ find-bar.css)
├── lines/                          Go to Line
│   ├── source-lines.ts             ← sourceLines.ts
│   ├── go-to-line.ts               ← goToLine.ts
│   ├── commands.ts                 ← lineCommands.ts
│   └── flash.ts                    ← lineFlash.ts
├── code/                           code blocks, running them, their output
│   ├── codemirror.ts               ← codemirror-block.ts
│   ├── languages.ts                ← codeLanguages.ts
│   ├── code-block-view.ts          ← node/execblock.ts
│   ├── delete.ts, exit.ts, mouse.ts  ← codeBlockDelete/Exit/Mouse.ts
│   ├── exec.ts, terminal.ts
│   ├── run-results.ts              ← runResults.ts
│   ├── run-output-selection.ts     ← runOutputSelection.ts
│   └── code.css
├── mermaid/                        diagrams and kanban boards
│   ├── mermaid.ts
│   ├── node-view.ts                ← node/mermaid.ts
│   ├── bake.ts, chrome.ts, colors.ts, composer.ts, dom.ts, drag.ts,
│   │   edit.ts, export.ts, layout.ts, patch.ts, session.ts  ← mermaid-*.ts
│   ├── cdn.ts                      ← mermaidCdn.ts
│   ├── kanban-model.ts
│   └── mermaid.css
├── spreadsheet/                    tables, sheets and formulas
│   ├── spreadsheet.ts
│   ├── pipe-table.ts               ← spreadsheet-util.ts
│   ├── cell-ref.ts                 ← cellRef.ts
│   ├── series.ts, import.ts
│   ├── cell-formatting.ts          ← inline-format.ts
│   ├── cell-markdown.ts            ← inline-md.ts
│   ├── table-copy.ts               ← tablecopy.ts
│   ├── table-text-selection.ts     ← tableTextSelection.ts
│   ├── table/                      ← node/table*.ts: table.ts, editing.ts,
│   │                               plain.ts, render.ts, selection.ts,
│   │                               shared.ts, sheet.ts (+ tables.css)
│   └── formulas/                   ← formula*.ts, formulas.ts, ediFormulaLanguage.ts:
│                                   formulas.ts, builtins.ts, types.ts,
│                                   values.ts, scanner.ts, dsl.ts,
│                                   definitions.ts, autocomplete.ts,
│                                   language.ts, reference.ts,
│                                   reference.md ← docs/formula-reference.md
├── encryption/                     masked fields and encrypted blocks
│   ├── crypto.ts, encrypt.ts
│   ├── password-dialog.ts          ← crypto-dialog.ts
│   ├── password-strength.ts        ← passwordStrength.ts
│   ├── encrypted-block.ts          ← node/encryptedblock.ts
│   ├── masked-field.ts             ← node/masked.ts
│   └── encrypted.css
├── help/                           the documents Help opens
│   ├── guide.ts ← helpGuide.ts, guide.md ← docs/guide.md
│   └── welcome.ts ← welcomeDoc.ts, welcome.md ← docs/welcome.md
└── tests/                          see Tests
```

Placement rules where a file could go two ways:

- A **node view** lives with its feature (`spreadsheet/table/`,
  `mermaid/node-view.ts`), not in a folder of node views.
- The **remark plugins** stay together in `markdown/remark/`, Mermaid's
  included: together they are the format `docs/format.md` specifies.
- `app/` is the chrome around documents; `documents/` is what happens to a
  document as a file (open, save, move, export, history, disk changes).

### Backend

Module names become snake_case (PEP 8), which they mostly are not today
(`nativedialogs.py`, `recentsmanager.py`). The package stays importable as
`backend`, so `run_edi.py` and PyInstaller's entry point do not change.

```text
backend/
├── __init__.py, main.py
├── bridge.py                       the page's one door into Python
├── shell/                          the window and everything it draws
│   ├── window.py, menubar.py, about.py, theme.py, printing.py
│   ├── dialogs.py                  ← nativedialogs.py
│   ├── app_actions.py              ← appactions.py
│   ├── remote.py                   which sites the page may load from
│   └── qwebchannel.js
├── documents/                      files on disk
│   ├── files.py, watcher.py, session.py, recents.py
│   ├── recents_manager.py          ← recentsmanager.py
│   └── tables.py                   reading CSV, ODS and XLSX for import
├── history/                        each document's saved versions
│   ├── history.py, recovery.py
│   ├── git_history.py              ← githistory.py
│   └── manager.py                  ← historymanager.py
├── running/                        code blocks: approval, execution, the prompt
│   ├── exec.py, approvals.py
│   └── run_dialog.py               ← rundialog.py
├── settings/                       what persists between runs
│   ├── preferences.py, updates.py
│   └── settings_dialog.py          ← settingsdialog.py
└── tests/                          see Tests
```

### Tests

Each half owns its tests, in its own language, under its own tree. No folder
holds both Python and TypeScript.

**Frontend** (`npm test`, `npm run test:browser`):

```text
frontend/
├── <feature>/*.test.ts             unit tests, beside their modules (jsdom)
└── tests/
    ├── unit-setup.ts               ← src/test-setup.ts
    ├── support/                    app.ts, commands.ts, fake-bridge.ts and
    │                               the *-helpers.ts  ← tests/browser/
    ├── browser/                    ← tests/browser/*.browser.test.ts, by feature:
    │   ├── app/                    launcher-tab, tabs-switching, zoom-document, fake-bridge
    │   ├── editor/                 block-*, caret-placement, edit-*, hover-band,
    │   │                           link-click, dialog-link
    │   ├── code/                   code-block-keys, code-block-mouse, run-output
    │   ├── mermaid/                kanban-* (8), mermaid-* (3)
    │   ├── spreadsheet/            sheet-* (3), table-press, table-selection
    │   ├── encryption/             dialog-encrypt
    │   ├── find/                   find-replace
    │   └── lines/                  go-to-line
    └── harness/                    the window tests' page harness  ← tests/harness/
```

**Backend** (`pytest`):

```text
backend/tests/
├── conftest.py, fixtures/
├── shell/                          test_menus, test_theme, test_printing, test_remote,
│                                   test_browser_launch
├── documents/                      test_files, test_watcher, test_session,
│                                   test_recents, test_recentsmanager, test_tables
├── history/                        test_history, test_githistory, test_historymanager
├── running/                        test_exec, test_approvals
├── settings/                       test_preferences, test_updates, test_settingsdialog
├── test_bridge.py, test_contract.py, test_main.py
└── window/                         real-WebEngine tests (pytest-qt)
    ├── conftest.py, harness_loader.py, mermaid_render.py
    ├── test_shell.py               menus, pickers, Settings, recents, About (~80)
    ├── test_editing.py             tables, code blocks, keys, copy and paste (~60)
    └── test_mermaid.py             diagrams and kanban (~30), with
                                    test_mermaid_templates and the dark probe
```

Two kinds of test are about the repository, not either half, and move to
`scripts/tests/`: `test_changelog.py` and `test_version.py`, which test release
scripts, and `test_docs_paths.py`, which checks the docs. `pytest`'s
`testpaths` becomes `backend/tests` and `scripts/tests`.

The window tests drive the whole app through Python, but most of the editing
and Mermaid ones test page behaviour that needs Qt only because QtWebEngine
is the browser. Once they are split into three files, the ones that need
nothing from Python are candidates to become browser tests. That is a later,
separate change; this one only moves and splits them.

## What breaks when files move

Everything that names a path, found by searching the repository:

- **Build:** `index.html` loads `/src/entry.ts`; `vite.config.ts` builds the
  harness from `tests/harness/index.ts`; `Dockerfile` and `Dockerfile.pyzip`
  copy `src/` (and the harness) into the frontend stage.
- **Frontend tests:** `vitest.config.ts` names `src/test-setup.ts`,
  `tests/browser/**`, `tests/browser/fake-bridge.ts`,
  `tests/browser/commands.ts` and the coverage glob `src/**`; `tsconfig.json`
  includes `src`, `tests/harness` and `tests/browser`; `.gitignore` names
  `tests/browser/__screenshots__/`.
- **Python tests:** `pyproject.toml`'s `testpaths = ["tests"]`; `pytest tests/`
  in `scripts/simulate-ci-test.sh`, `scripts/install-deps.sh`,
  `.github/workflows/ci.yml` and `release.yml`.
- **Python tooling, once the tests live inside `backend/`:**
    - coverage (`--cov=backend`) would count the tests as code, so it needs an
      `omit` for `backend/tests/*`;
    - bandit (`-r backend`) would flag every `assert`, so it needs an exclude;
    - pyright (`include: ["backend"]`) would start checking the tests, which
      carry 124 errors it has never been asked about, so it needs an exclude
      too. Fixing those is a separate job.
- **The Qt test environment:** `tests/conftest.py` sets the offscreen
  variables before anything imports PySide6, so it becomes
  `backend/tests/conftest.py`, and the window tests' own conftest moves with
  them.
- **Packaging:** `edi.spec` bundles `backend/qwebchannel.js`; it moves to
  `backend/shell/`, and `_QWEBCHANNEL_JS` in `window.py` already finds it
  beside the module.
- **Docs:** about 220 backticked `src/…` and `backend/…` paths in `docs/`,
  `AGENTS.md` and `README.md`. `tests/test_docs_paths.py` fails on any that
  no longer exist, so none can be missed. Paths named in code comments have no
  such check; the move script prints every old path still mentioned anywhere,
  for fixing in the same commit.
- **`AGENTS.md`** rules that name places (`tests/browser/`, `tests/window/`,
  "Python tests must run from the repository root").

## Order of work

One commit per step, each green before the next starts. The plumbing goes
first, while few imports change, so a broken build points at configuration
rather than at one of 760 import lines.

1. **The move script and this plan.** `scripts/move-modules.mjs`, with a dry
   run that prints the moves and the import lines it would change, reviewed
   before it touches anything. Each step's moves are a table in
   `scripts/moves/`, committed with that step, so the commit records what it
   moved. This plan is committed beside it as `docs/plans/restructure.md`, so
   each step's commit can point at it.
2. **`src/` becomes `frontend/`, unchanged inside.** One folder rename:
   imports between source files are relative, so they do not change. The
   browser tests, their helpers, the harness and the unit-test setup move
   under `frontend/tests/`, and the configs, `index.html`, Dockerfiles and
   `.gitignore` follow. Run the CI simulation here: this is the step that can
   break the build.
3. **Backend packages and `backend/tests/`.** 27 modules into five packages,
   imports edited by hand (43 inside `backend/`, 46 in tests), the Python
   tests moved out of `tests/`, the repository tests to `scripts/tests/`, and
   the coverage, bandit and pyright excludes. Run the CI simulation and a
   packaged build: PyInstaller is the part most likely to miss a module.
4. **Frontend features, one per commit,** least depended-on first, so each
   commit's import changes stay small: `encryption/`, `mermaid/`,
   `spreadsheet/`, `code/`, then `lines/`, `find/` and `help/`, then
   `editor/`, and last `documents/`, `shell/` and `app/`, which everything
   imports. Each commit moves the feature's stylesheet and browser tests with
   it.
5. **Split `test_window.py`** into `test_shell.py`, `test_editing.py` and
   `test_mermaid.py`. Whole tests move, none change.
6. **Docs, and clearing up.** Trim the repository map in
   `docs/architecture.md`, update the documentation map and rules in
   `AGENTS.md`, and fix the moved paths in `docs/development.md`. Delete the
   move script, `scripts/moves/`, the split script
   (`scripts/split_window_tests.py`) and this plan: they describe the move, not the
   project, and git history keeps them.

Steps 2 and 3 are independent; 4 to 6 need 2.

## How each step is checked

Every commit:

- `npm run check`, `npm run test:browser`, `npm run build:test` and the full
  `pytest` suite, with pyright and bandit, all green.
- `git diff -M --stat` lists the moves as renames, and the move script checks
  that every other changed line in a moved file is an import. A commit whose
  diff shows anything else is not a move commit and is split.
- `tests/test_docs_paths.py` (in its new place) passes, so no doc names a file
  that is gone, and the script's leftover-path report is empty.

At steps 2 and 3, and at the end:

- `./scripts/simulate-ci-test.sh`.
- A packaged build and its smoke test (`docs/distribution.md`).
- You run the app from the tree (`.venv/bin/python run_edi.py`) and try a
  diagram, a sheet, an encrypted block, Go to Line and Settings.
