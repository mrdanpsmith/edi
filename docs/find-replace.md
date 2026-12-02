# Find and replace

`frontend/find/search.ts` is the ProseMirror plugin and pure matching layer.
`frontend/find/panel.ts` is the `#edi-search-bar` UI.

## What is searched

Search runs over the document's raw flat text:

- every text node, including fenced code blocks and raw blocks (HTML, front
  matter, link and footnote definitions);
- the `attrs.value` markup of `table` and `mermaid_block` atoms.

Masked fields and images contribute no searchable text.

Matches are highlighted on the rendered editor with inline decorations.
Matches that land on an atom use a whole-block `NodeSelection`.

## Replacement

Replace preserves marks: the replacement takes the marks of the match's own
first character (`marksAt`). `$pos.marks()` is what typing would get, the marks
of the text *before* the match, so it dropped a mid-paragraph bold and spread
the bold of `**bold**foo` onto a replaced `foo`.

A table's pipe value refuses a replacement containing `\n`, because a newline
would corrupt the row.

## Focus and navigation

The document focus follows the search:

- typing or toggling a flag jumps the caret and scroll to the first match
  while the panel keeps keyboard focus. ProseMirror's own `scrollIntoView()`
  does nothing while the DOM selection is in the find field, so
  `selectSearchMatch` scrolls the painted `.edi-search-match-current` itself;
- plain document edits do **not** reset the active match;
- `SearchPanel.refresh()` re-applies only after a document swap;
- Enter and Shift+Enter step through matches;
- spreadsheet and plain-view tables scroll the cell under the match into view
  (`onSearchChange`/`scrollActiveCellIntoView` in `frontend/spreadsheet/table/table.ts`).

Esc closes the bar. `Ctrl+F` opens find (the replace row hidden),
`Ctrl+H` opens find and replace. The
bindings are wired in `frontend/app/main.ts` and `frontend/app/menus.ts`, and the Edit menu in
`backend/shell/menubar.py` mirrors them.
