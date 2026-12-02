# Line numbers

Edi shows no line numbers, but an agent reviewing a document names places in
it as `path:42` or `path:40-47`. Two Edit commands bridge that:

- **Go to Line…** (`Mod+L`, or `Ctrl+G`) takes a line, a range or a pasted
  reference and shows it. It opens on where the reader is, as
  `<absolute path>:<lines>` selected, and `Mod+C` there copies that reference
  and closes the dialog;
- **Copy Line Reference** (the menu item, or the context menu) copies the same
  reference for the selection, or for the line right-clicked when nothing is
  selected.

`frontend/lines/source-lines.ts` is the pure mapping, `frontend/lines/go-to-line.ts` the editor side
(caret, source mode, scrolling) and `frontend/lines/commands.ts` the two commands.
`frontend/lines/flash.ts` is the brief highlight on what Go to Line landed on.

## What the lines count

Lines are counted in the markdown a save would write: `markdownWithSpans`
(`frontend/editor/editor.ts`), which is `proseToMarkdown` with the source record, plus the
`[start, end)` span of each top-level block in the text it wrote. An unedited
document writes back byte for byte ([architecture.md](architecture.md)), so
for a clean tab the numbers are the file's. With unsaved changes they count the
document as it would be saved; the dialog and the copy's status message both
say so.

A Mermaid file (`.mmd`, `.mermaid`) is bare diagram source on disk, but the
editor sees it with an opening fence (`frontend/documents/document-format.ts`). The map's
`offset` of 1 takes that line off both directions.

Go to Line commits an open source buffer first (`commitSourceMode`): its edit
is not in the document until then, so the lines would otherwise be counted as
they were before the block was opened.

## From a line to a place

A line belongs to a top-level block by its span. A blank line between blocks
belongs to the block after it, and a line past the end to the last block.

Inside the block, the line belongs to a **leaf**: a paragraph, heading, code
block, table, diagram, rule or raw block, however deep in lists and quotes.
`leafBlockLines` (`frontend/markdown/markdown.ts`) parses the block's text again for the
parser's leaves and their lines; `leavesOf` pairs them in order with the
editor's leaves, descending the same containers (`bullet_list`,
`ordered_list`, `list_item`, `blockquote`). The two sequences agree because
the parser builds the document that way. When they do not (a table folded with
its formula comment), the whole top-level block stands as the one leaf.

Where the caret goes depends on the leaf:

| Leaf | Go to Line |
| --- | --- |
| Paragraph, heading | The caret at the start of that line, counting `\n` soft breaks and `hard_break`s. |
| Code block, front matter, raw HTML | The line in its CodeMirror (after the opening fence of a fenced block). A range inside one block is selected there. A plain code block that CodeMirror does not draw gets a text caret. |
| Diagram, table | No line to put a caret on, so the top-level block enters its source form (`enterSourceMode`) and the caret goes on that line of the source. A range in the block is selected. Escape goes back. |
| Anything else (a rule, an encrypted block) | A `NodeSelection`. |

The target is scrolled to a third of the way down the editor, and the leaves
the range covers are flashed (`.edi-line-flash`, 1.6s). The flash is plugin
state, not content, and carries its own expiry, so a tab switched back to does
not replay an old flash.

The field accepts `42`, `L42`, `40-47`, `L40-L47`, `line 42`, `lines 40 to
47`, `42:7` (the column is ignored) and any of them after a path, with or
without backticks: `notes/plan.md:42`, `plan.md#L40-L47`. A path whose file
name is not the document's is refused in the dialog, which stays open.

## From a place to a line

`selectedLines` turns the selection back into lines:

- **A focused CodeMirror** gives its own selection. In a block's source form,
  its lines are the block's lines. In a code block they follow the fence.
- **Text** gives the line of each end. A selection ending at the start of a
  block ends in the block before it.
- **A leaf with no lines of its own** (a diagram, a table, a rule) gives all of
  its lines.

The reference is `formatLineReference(path, first, last)`: `path:42` or
`path:40-47`, with the absolute path Copy File Path copies, so an agent reads
it whatever its working folder is. The command needs a saved document, and the
shell enables it with Copy File Path (`canCopyPath`).

## Keys

Both commands are page commands in the Edit menu, so their `QAction`s carry no
shortcut (see the module docstring of `backend/shell/menubar.py`). The page takes Go to
Line's keys in the **capture phase** (`onLineKey` in `frontend/app/main.ts`), as it does
`Ctrl+A`: inside a code block CodeMirror binds `Mod-l` to "select line", and the
dialog opens on that CodeMirror's selection. `Ctrl+G` is the Windows and Linux
convention for Go to Line; on macOS it is the Control key, and `Cmd+G` is left
unbound.

Copy Line Reference has no key of its own. On macOS, `Cmd+Shift+L` belongs to
the "Search With Google" service, which takes it before the page sees it, and
any other chord would be one nobody remembers. Instead `Mod+C` in the dialog
copies the reference it opened with, through the bridge's `copyText` like
every copy in Edi, and closes the dialog. With only part of the field
selected, it copies that part and stays open. A dialog cancelled or closed by
a copy gives the focus back to where it was.

## Tests

- `frontend/lines/source-lines.test.ts`: spans, leaves inside lists, fences, tables,
  Mermaid files, the reverse mapping and the reference syntax.
- `frontend/tests/browser/lines/go-to-line.browser.test.ts`: the real dialog and keys, the
  caret in prose, CodeMirror and source mode, a clean file after visiting a
  diagram and a table, copying from the dialog and the context menu, and a
  round trip: going to each line and copying its reference gives that line
  back.
