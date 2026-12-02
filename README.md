# Edi

[![CI](https://github.com/mrdanpsmith/edi/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/mrdanpsmith/edi/actions/workflows/ci.yml)
[![TypeScript coverage](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fmrdanpsmith%2Fedi%2Fbadges%2Fcoverage-ts.json)](https://github.com/mrdanpsmith/edi/actions/workflows/ci.yml)
[![Python coverage](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fmrdanpsmith%2Fedi%2Fbadges%2Fcoverage-py.json)](https://github.com/mrdanpsmith/edi/actions/workflows/ci.yml)
[![Latest release](https://img.shields.io/github/v/release/mrdanpsmith/edi)](https://github.com/mrdanpsmith/edi/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/mrdanpsmith/edi/total)](https://github.com/mrdanpsmith/edi/releases)
[![License GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](./LICENSE)
[![Platforms](https://img.shields.io/badge/platforms-Linux%20%7C%20Windows%20%7C%20macOS-lightgrey)](#installing-a-release)
[![Runtime](https://img.shields.io/badge/runtime-Python%203.10%2B%20%C2%B7%20Node%2020.19%2B-blue)](#development)

Markdown has grown into a format for writing text, drawing diagrams and holding
tables — but the editors for it still treat it as a way to make some words look
a little nicer.

Edi is a fast native desktop markdown editor that takes that further. The
document stays plain markdown (that is still the source of truth), while the
live preview turns three block types into real tools: tables become a
spreadsheet that computes as you type, Mermaid diagrams are edited by clicking
the labels *in* the picture, and fenced code blocks can be run from the document
and show their output next to themselves.

Available for Linux, Windows and macOS.

## Contents

- [Features](#features)
- [Keyboard shortcuts](#keyboard-shortcuts)
- [Installing a release](#installing-a-release)
- [Upgrading](#upgrading)
- [Development](#development)
- [License](#license)

## Features

**Everything in the app is documented in-app**: `Help → Edi Guide…` is the
tour, and `Help → Formula Reference…` lists every spreadsheet function with a
signature and an example. This section is the short version.

### Live markdown editing

- The preview renders as you write, and every block carries one row of controls
  at its right edge: **Source** shows that block's markdown and **Visual** brings
  the rendering back, so the rendered document and the markdown behind it are
  never more than a hover apart. `Ctrl+Shift+E` does the same for the block the
  caret is in.
- `Alt+click` a block to toggle it: a diagram between the drawing and
  **Edit**, a table between plain text and the spreadsheet, and any other block
  between its rendering and its **Source**. `Esc` leaves a block's source form.
- Click a link to open it, right-click one to edit its address — clearing the
  address leaves the text behind, unlinked. A link whose text and destination
  disagree is underlined, and opening it asks first.
- A launcher with new/open/recent documents and the help documents. It opens in
  a New Tab from the tab strip's `+` (or `Ctrl+T`), and shows on its own when no
  document is open. The appearance is light or dark, following the system.
- Documents open in tabs, each with its own undo history and scroll position.

### Spreadsheet tables

A markdown table renders as a grid you can actually work in — click and drag to
select cells, add or remove rows and columns, paste TSV from a spreadsheet.
Any cell starting with `=` is computed live, with a formula bar that autocompletes
function names:

```markdown
| Item | Q1 | Q2 | Total |
| --- | --- | --- | --- |
| Widget | 120 | 180 | =SUM(B2:C2) |
| Gadget | 90 | 110 | =B3+C3 |
| **Total** | =SUM(B2:B3) | =SUM(C2:C3) | =SUM(D2:D3) |
```

- Built-in functions span aggregates, math, logic, text, date/time, lookups
  (`VLOOKUP`, `XLOOKUP`, `INDEX`/`MATCH`, …) and utilities — every one of them
  listed with a signature and an example by `Help → Formula Reference…`.
- **Use values** freezes the selected cells to their computed results (handy for
  volatile ones like `RAND` or `UUID`), and **Resolve formulas?** does the same
  for the whole table, keeping the formulas in a comment for when it reopens.
- Your own functions live in the document, in a fenced block tagged
  `edi-formula` — one `NAME(params) = expression` per line, callable like any
  built-in.

### Mermaid you edit in place

Fenced blocks tagged `mermaid` render as diagrams you can edit without touching
the source: press **Edit** on the diagram, `Alt+click` it, or right-click →
**Edit diagram**, then click a label to retype it. Renaming a name the diagram
uses in more than one place (an ER entity, a state, a class, a git branch, a
requirement…) renames the references with it.

**Kanban boards** are the one diagram you build from the board itself: every
column is drawn with an empty **+ Add a card**, and an empty **+ Add a column**
stands at the right where the next one goes. Cards and whole columns are
dragged with a drop line marking the exact slot. A **⋯** on a column deletes it
(after asking, naming what goes with it); a card is deleted by dropping it on
the bin at the end of the board. Either way it is one edit, so undo brings the
whole thing back.

Only labels that can genuinely be rewritten are clickable: a value Mermaid
computed rather than read (a treemap total, an axis tick, a bit range) stays
put. A diagram that stops parsing keeps its last good rendering with a short
note, so a half-typed label never leaves a blank block behind.

### Runnable code blocks

A code block with a shebang line — in the fence info or as its first line —
gets a **Run** button, and its output, stderr and exit code land in a result
cell under it (**Stop** cancels a hung run, and a run is killed after 30
seconds). The cell shows output as a terminal would, colors and
self-updating progress bars included. `#!python3`, `#!/bin/bash -e`, `#!/usr/bin/env node`, … all work in
either place; the line is split on whitespace, without shell quoting.

Code can do anything you can, so the first Run of a block asks first, showing
the interpreter and the code. Edi remembers the code you agreed to, so that
block runs again without asking until its code changes; "Don't ask again for
this document until Edi quits" covers a document you are writing code in.
`Settings → Forget Approved Code…` makes every block ask again.

### Encrypted fields

The toolbar's **Encrypted field** stores a value as ciphertext: the markdown
holds only `!masked[…]{label="…"}` and renders a masked pill. Click one to
reveal, copy or edit it (one password prompt per session) — the plaintext never
enters the document.

### Emoji

Type `:` in body text, a table cell or the block source editor to search
Unicode emoji by name (`:smile`, `:+1`, `:tada`); Enter/Tab accepts, Esc
dismisses and leaves what you typed.

### Find and replace

`Ctrl+F` / `Ctrl+H` search the document's own text, including the markup of
tables and diagrams, with whole-document matches highlighted in the preview. Enter
and Shift+Enter step through them, and replacing keeps the formatting around the
match.

### Line numbers

Edi shows no line numbers, but it counts them the way the file on disk does,
so you can review a document with an agent that names `path:42`.
`Edit → Go to Line…` (`Ctrl+L`, or `Ctrl+G`) takes `42`, `40-47` or a pasted
reference to the document, puts the caret on that line and highlights it. A line
inside a diagram or a table opens that block's source with the caret on it.
The dialog opens on where you are, as the document's path and the selected
lines (`/notes/plan.md:40-47`), and `Ctrl+C` there copies that reference;
`Edit → Copy Line Reference` and the right-click menu copy it too. With unsaved
changes, the lines count the document as it would be saved.

### Import and export

- `Insert → Import Spreadsheet…` reads CSV, TSV, ODS and XLSX files as a table.
- `Insert → Import Text File…` and `Insert → Image…` insert a file at the cursor;
  a local image is referenced relatively, so the document stays portable.
- An image from the web loads only once you allow its site: a bar above the
  document names the sites and offers **Load images** (until Edi quits) or
  **Always load from these sites**. `Settings → Forget Allowed Image Sites…` takes
  them back. Loading one tells that site you opened the document, so nothing
  remote is requested before then.
- Every table has a **Copy** button that puts HTML *and* tab-separated text on
  the clipboard, for Word, Excel and email.
- Right-click a rendered diagram for **Copy image** / **Save image…**.
- `File → Export HTML…` exports the whole rendered document — diagrams,
  computed values and code output included — as one self-contained HTML file.
  Mermaid diagrams are embedded as PNG snapshots, each followed by a
  collapsible block holding its source. It carries no keyboard shortcut, so
  `Ctrl+Shift+E` stays the block-source toggle.
- `File → Print…` (`Ctrl+P`) prints that same page through the system print
  dialog, always in light colours. Checklist boxes print at about 5mm with a
  solid outline, big enough to tick with a pen, and headings, tables and
  diagrams are kept off page breaks where they fit.
- Copying or cutting a selection uses the same representation: other apps get
  each diagram as a PNG with its source underneath, while Edi also puts the
  selection's markdown on the clipboard and prefers it when pasting back, so
  an Edi-to-Edi round trip stays a Mermaid block.

### Menus and toolbar

Document actions live in the native menu bar, with the most common ones
(New, Open, Save, Save As, Print) also as toolbar buttons; the rest of the toolbar
toggles markdown formatting on the selection. Hide the row with
`View → Toolbar`. The toolbar, the zoom level and every setting are remembered
between runs (`~/.config/Edi/Edi.conf`).

| Menu | Items |
| --- | --- |
| **File** | New, Open…, Open Path…, Open Recent ▸, Save, Save As…, Revert, Rename or Move…, Copy File Path, Version History…, Export HTML…, Print…, Move to Trash…, Quit Edi |
| **Edit** | Undo, Redo, Cut, Copy, Copy as Markdown, Paste, Paste as Markdown, Select All, Encrypt Selection…, Find…, Replace…, Go to Line…, Copy Line Reference, Settings… |
| **Insert** | Table…, Kanban Board…, Image…, Import Spreadsheet…, Import Text File… |
| **View** | Toolbar, Zoom In, Zoom Out, Reset Zoom, Zoom ▸ |
| **Window** | New Tab, Close Tab, Next Tab, Previous Tab, then each open tab |
| **Help** | Edi Guide…, Formula Reference…, About Edi…, Check for Updates… |

On macOS, About Edi…, Check for Updates…, Settings… and Quit Edi are in the
system's Edi menu instead, and the Window menu also has Minimize and Zoom.
Next and Previous Tab are `Ctrl+Tab` and `Ctrl+Shift+Tab` on every platform,
macOS included.

`Edit → Settings…` (`Ctrl+,`; `Edi → Settings…` on macOS) holds the options
and the stored-data actions:

- **Show the hover band** marks the block the pointer is over; it is on by
  default.
- **Include git commits in Version History** lists a git-tracked document's
  commits beside Edi's own versions.
- **Check for updates automatically** (see [Upgrading](#upgrading)).
- **Manage Version History…**, **Manage Recent Documents…**, **Forget Allowed
  Image Sites…** and **Forget Approved Code…**.

`Revert`, `Rename or Move…` and `Move to Trash…` need a document that has been
saved somewhere.

Move to Trash asks first, naming the file, and warns when the document has
unsaved changes; Cancel is the default. A yes moves the file to the system
Trash (the Recycle Bin on Windows, where the item is also named for it) and
closes its tab. It never deletes outright: on a drive with no Trash the file
stays put and Edi says why. The document's saved versions are kept, so
Settings › Manage Version History can still recover it after the Trash is emptied.

Rename or Move opens on the current name with the stem selected, so typing
renames in place. A path moves the document instead: relative to its folder,
`~` or absolute. A folder on its own keeps the name (`../archive/`). The
destination folder must exist, and an existing file there is never replaced.
The document is written to its new path and the old file deleted in one step,
so it is never left under both names. When it moves to another folder, relative
images, links and link definitions are rewritten so they still point at the
same files.

## Keyboard shortcuts

Shortcuts on **file and app commands** (`Ctrl+N`, `Ctrl+S`, `Ctrl+Q`, …) are Qt
menubar actions. The **document** ones — `Ctrl+C`, `Ctrl+V`, `Ctrl+Z`, `Ctrl+A`,
`Ctrl+F` — belong to the editor instead, because it is the only thing that knows
about a CodeMirror buffer's own selection or a spreadsheet grid's; a menubar
shortcut would shadow exactly that.

| Shortcut | Action |
| --- | --- |
| `Ctrl+N` | New document (in a new tab) |
| `Ctrl+T` | New Tab (the launcher) |
| `Ctrl+W` | Close tab |
| `Ctrl+Tab` / `Ctrl+Shift+Tab` | Next / previous tab (the Control key on macOS too) |
| `Ctrl+O` | Open file (in a new tab) |
| `Ctrl+Shift+O` | Open a typed file path (`~`, `$VARS` and paths relative to the current document work) |
| `Ctrl+S` | Save |
| `Ctrl+Shift+S` | Save As |
| `Ctrl+Shift+C` | Copy selection as Markdown |
| `Ctrl+Alt+Shift+C` | Copy file path |
| `Ctrl+Shift+V` | Paste as Markdown |
| `Ctrl+Shift+E` | Toggle a block's source / visual view |
| `Ctrl+B` / `Ctrl+I` | Bold / italic |
| `Ctrl+Alt+C` | Inline code |
| `Ctrl+Z` / `Ctrl+Shift+Z` | Undo / redo |
| `Ctrl+X` / `Ctrl+C` / `Ctrl+V` | Cut / copy / paste |
| `Ctrl+A` | Select all |
| `Ctrl+=` / `Ctrl+-` / `Ctrl+0` | Zoom document in / out / reset |
| `Ctrl+Shift+Up` / `Ctrl+Shift+Down` | Extend / shrink selection across blocks |
| `Ctrl+F` | Find in current document |
| `Ctrl+H` | Find & replace in current document |
| `Ctrl+L` (or `Ctrl+G`) | Go to a line of the file, or a pasted `path:42-47` reference |
| `Ctrl+L`, then `Ctrl+C` | Copy a line reference (`/path/to/file.md:42`) for the selection |
| `Ctrl+,` | Settings |
| `Ctrl+Q` | Quit |

## Installing a release

Each `vX.Y.Z` tag publishes the artifacts below. A `vX.Y.Z-rc.N` tag publishes
the same set as a GitHub prerelease, a release candidate for testing: Edi's
update check and the curl installer never offer one, and its release notes say
how to install it.

**Linux** — the `package-linux` job wraps the onedir bundle (it never rebuilds it, so
the portability guarantee is inherited):

| Artifact | Install |
| --- | --- |
| `edi_X.Y.Z_amd64.deb` | `sudo apt install ./edi_X.Y.Z_amd64.deb` |
| `edi-X.Y.Z-1.x86_64.rpm` | `sudo dnf install ./edi-X.Y.Z-1.x86_64.rpm` |
| `Edi-X.Y.Z-x86_64.AppImage` | `chmod +x && ./Edi-X.Y.Z-x86_64.AppImage` |
| `edi-X.Y.Z-linux-x86_64.tar.gz` | extract; run `./edi` or `./install.sh` |

They install the binary, the desktop entry and the icon set system-wide. Running
the bare binary instead? The dock/taskbar icon on Linux comes from a
`.desktop` file rather than the window icon, so install one for the current user:

```sh
./scripts/install-desktop.sh [path/to/edi]   # defaults to ./dist-app/edi/edi
```

That writes `edi.png` into `~/.local/share/icons/hicolor` and an `edi.desktop`
entry into `~/.local/share/applications` (respecting `XDG_DATA_HOME`); log out
and back in if the gear icon persists.

**Windows** — built natively on a GitHub-hosted Windows runner (PyInstaller
cannot cross-compile), so a real Windows host is needed to cut a release:

| Artifact | Install |
| --- | --- |
| `Edi-X.Y.Z-win64-setup.exe` | run it; installs to `%ProgramFiles%\Edi` with Start Menu / desktop shortcuts and a Settings → Apps uninstall entry |
| `Edi-X.Y.Z-win64.zip` | extract; run `Edi\Edi.exe` in place; nothing is installed (settings are still shared via the registry) |

**macOS** — Apple Silicon only. The curl installer downloads over HTTPS, checks
the SHA-256 and the code signature, and replaces the installed app (`/Applications`
when writable, otherwise `~/Applications`) without the Gatekeeper "Open Anyway"
prompt a browser download gets (curl does not add the quarantine flag):

```sh
curl -fsSL https://github.com/mrdanpsmith/edi/releases/latest/download/install.sh | bash
```

Pin a version with
`curl -fsSL https://github.com/mrdanpsmith/edi/releases/latest/download/install.sh | EDI_VERSION=X.Y.Z bash`;
set `EDI_FORCE=1` the same way to reinstall the same version. Or use
`Edi-X.Y.Z-macos-arm64.dmg` and drag it to Applications — the app is ad-hoc
code-signed (arm64 will not launch unsigned) but not notarized, so the first
open of a browser-downloaded copy warns: right-click → Open, or clear it with
`xattr -dr com.apple.quarantine Edi.app`.

When it installs or reinstalls, the installer asks before taking over as the
default app for Markdown files, and asks whether to keep it when Edi is
already the default. A non-interactive run leaves the association alone;
answering no restores the previous handler or the plain-text fallback. Set
`EDI_SET_DEFAULT=1` or `0` to answer without the prompt. Finder can also make Edi the default: Get Info on a file → **Open with:
Edi → Change All…**. See [docs/macos-installer.md](docs/macos-installer.md) for
the details.

## Upgrading

There is no in-app updater — install the newest release artifact. Your settings
and documents are never touched.

`Help → Check for Updates…` (`Edi → Check for Updates…` on macOS) asks GitHub
for the newest release and says whether it is newer than yours. On a release
candidate it also looks at newer candidates; on a release it never offers one.
**Check for updates automatically** in Settings does the same
at launch, at most once a day, and shows "Edi X.Y.Z is available" in the status
bar when there is one. It is off until you turn it on, because the request
tells GitHub your address; it sends nothing else about you.

- **Windows (installer):** run the new setup over the existing install. It
  replaces the app in `%ProgramFiles%\Edi`, refreshes the shortcuts and the
  Settings → Apps entry, and needs no uninstall first.
- **Windows (portable):** extract the new `.zip` and delete the old `Edi`
  folder (or, from releases before the zip, the old single `.exe`). Nothing
  was installed, so there is nothing to uninstall.
- **Linux:** upgrade through your package manager with the new `.deb`/`.rpm`;
  AppImage and tar.gz users just download the new archive.
- **macOS:** run the curl installer again (it quits Edi, verifies the download
  and replaces the app), or drag the new `Edi.app` over the old one in
  Applications. The curl path avoids the Gatekeeper prompt on every upgrade.

Nothing enforces version order — installing an older artifact over a newer
install downgrades it.

## Development

Requirements: Python 3.10+ with `venv`, Node.js 20.19+/22.12+, and a desktop
session for running the real app.

```sh
./scripts/install-deps.sh
npm run build
.venv/bin/python run_edi.py
```

`npm run dev` runs only the Vite server, not the app.

The developer guides live in [`docs/`](docs/README.md):

- [Architecture](docs/architecture.md) — frontend/backend split and repository map.
- [Development](docs/development.md) — setup, commands, local CI and testing quirks.
- [Distribution](docs/distribution.md) — platform builds and packaging.
- [Releasing](docs/releasing.md) — version bumps, tags and changelogs.

Both `npm run check` and `.venv/bin/pytest tests/` (after `npm run build:test`) must
be green before a change lands. CI runs the same gate; pushing a `vX.Y.Z` tag
starts the release.

## License

Edi is GPLv3 (or later) licensed.
