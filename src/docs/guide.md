# Edi Guide

Edi is a fast markdown editor in a desktop window. Markdown is the source;
the preview renders it live — and a few block types go much further.

## Tabs, menus, and shortcuts

- Documents open in tabs: `Ctrl+N` new, `Ctrl+W` close, `Ctrl+O` open,
  `Ctrl+Shift+O` open a typed path, `Ctrl+S` save, `Ctrl+Shift+S` save as, `Ctrl+Q` quit.
- `Ctrl+T` (or the `+` at the end of the tabs) opens a **New Tab** with your
  recent documents, Open and the help documents. Whatever you pick opens in
  that tab. Use the arrow keys and `Enter` to pick a recent document.
- `Ctrl+Tab` and `Ctrl+Shift+Tab` move to the next and previous tab (the
  Control key on a Mac too). The `Window` menu lists every open tab.
- Recent documents are ranked by how often and how lately you open them, so
  one you open every day stays near the top. Files that are gone are left off.
  `File → Open Recent → Manage Recent Documents…` shows how each one ranks and
  how often you have opened it, sorts by any column, recovers deleted ones from
  their version history, and removes some or all; `Clear Recent Documents…`
  forgets them all.
- `File → Rename or Move…` takes a new name or a path (`../archive/`
  keeps the name). Relative images and links are rewritten so they still
  point at the same files.
- `File → Move to Trash…` asks first, then moves the document's file to the
  Trash (the Recycle Bin on Windows) and closes its tab. `Settings → Manage
  Version History…` can still recover it after the Trash is emptied.
- File actions also live as toolbar buttons; hide that row with
  `View → Toolbar`.
- `Edit → Settings…` (`Ctrl+,`) holds Edi's options and lets you manage or
  forget what it has stored: version history, recent documents, allowed image
  sites and approved code. On a Mac it is `Edi → Settings…`.
- `Help → Check for Updates…` (`Edi → Check for Updates…` on a Mac) tells you
  whether a newer Edi is out. Turn on
  **Check for updates automatically** in Settings to have Edi look at launch,
  once a day; a newer version shows in the status bar. It's off by default
  because the check contacts GitHub.
- Hovering a block puts a faint band behind it, marking which block
  `Alt+click` would alter. **Show the hover band** in Settings turns that band
  off; it is on by default and the answer is remembered.
- Hover a block for its controls at the right edge: **Source** shows that
  block's markdown and **Visual** brings the rendering back. `Ctrl+Shift+E`
  does the same for the block the caret is in.
- `Alt+click` a block to toggle it: a diagram between the drawing and
  **Edit**, a table between plain text and the spreadsheet, and any other block
  between its rendering and its **Source**. `Esc` leaves a block's source form.
- Click a link to open it; right-click one to edit its address. Clearing
  the address removes the link and keeps the text.
- `Ctrl+Shift+V` pastes clipboard text as markdown (parsed into real blocks);
  the right-click menu offers the same as "Paste as Markdown". Inside a code
  block, both pastes insert the clipboard text as it is, every line included.
- `Edit → Go to Line…` (`Ctrl+L`, or `Ctrl+G`) goes to a line of the file as
  it is on disk: type `42` or `40-47`, or paste a reference such as
  `notes.md:42`. A line inside a diagram or a table opens that block's
  **Source** with the caret on it. The dialog opens showing where you are, such
  as `/notes/plan.md:40-47`: `Ctrl+C` copies that reference, ready to paste to
  an agent. `Edit → Copy Line Reference` and the right-click menu copy it too.
- Bold `Ctrl+B`, italic `Ctrl+I`, inline code `Ctrl+Alt+C`.
- Every mark also has an end you can walk out of: `→` at the end of one and
  `←` at the start leave it, so what you type next is plain text. The text
  already written keeps its formatting.

## Spreadsheet tables

`Insert → Table…` (or the toolbar's **Table** button) drops a spreadsheet
grid into the document; `Insert → Import Spreadsheet…` imports a CSV/TSV/ODS/XLSX
file as a table.

A cell whose text starts with `=` is a formula:

- References (`B2`, or freeze an axis with `$` — `$B$2`) and ranges
  (`B2:C4`)
- Functions such as `SUM`, `AVERAGE`, `IF`, `VLOOKUP`, `TODAY`, or `UUID` —
  the `fx` bar above the grid edits the active cell and autocompletes names
- Values recompute live; `Help → Formula Reference…` lists every function

**Use values** freezes the selected cells' formulas to their computed
values (handy for volatile cells like `RAND`/`UUID`). **Resolve formulas?**
does the same for the whole table: each value is stored in the cell with the
formula kept in a comment and restored when the document reopens.

Right-click a cell for undo/redo, cut, copy, paste, select all, clear
contents, and inserting a row above or a column left; the block's
`Visual`/`Edit` (which form the table is in) and `Source` sit below them. A
right-click inside the current selection keeps it, and a column letter or row
number offers to delete that column or row.

Wrap a formula in inline marks to style the result without breaking the
calculation: `**=SUM(B2:B3)**`, `*…*`, `` `…` ``, `==…==`, `~…~`, `^…^`.

## Defining your own functions

A fenced code block tagged `edi-formula` defines document-wide functions,
one per line:

````
```edi-formula
TAX(amount) = ROUND(amount * 0.2, 2)
```
````

Call them like any built-in: `=TAX(B2)`. A parameter can be a number, a
cell, or a range (delivered to `SUM`/`AVERAGE`/… as its values). Names may
not repeat or form a loop. A name that is also a built-in makes every call to
it an error in this document until you rename your function.

## Encryption

**Encrypt…** — the toolbar's lock, `Edit → Encrypt Selection…`, or a block's
right-click menu — encrypts what you have selected:

- **Nothing selected, or text within one line**: an encrypted field, holding
  the selected text if there is any. The markdown holds only
  `!masked[…]{label="…"}`, rendered as a masked pill. Click a pill to reveal,
  copy, or edit it, and the plaintext never appears in the document source.
  Each asks for the password again — nothing is kept between reveals.
- **Anything larger**: an encrypted block holding every block the selection
  touches. Unlock it to read and edit its contents in place; **Normalize**
  turns it back into ordinary blocks.

One dialog asks for an optional label and the password (and, for a field,
the value), with a hint at how guessable the password is. Encryption is one
level deep: an encrypted block cannot hold another encrypted block, though it
can hold fields.

A secret is sealed to its label: change a label by hand in the markdown and
the secret will no longer open, exactly as if the password were wrong. Put
the label back to open it again.

## Mermaid diagrams

A fenced code block tagged `mermaid` renders as a diagram in the preview.

To edit the picture, press **Edit** on the diagram's hover toolbar,
`Alt+click` it, or use the right-click menu's **Edit diagram**. The button
reads **Done** while you are in edit mode, and only one diagram is editable
at a time.

Click a label to retype it — the source is patched in place. `Enter` or a
click elsewhere commits, `Esc` cancels. In a **kanban** diagram the board is
drawn with somewhere to add: every column holds an empty **+ Add a card** and
an empty **+ Add a column** stands at the right, where the next column goes.
A click on a card's own place turns it into a field that writes the title, and
the new column is named through its own header. A place to add is not a card,
so pressing one asks for a title rather than lifting anything.

A field taller than the column it fills grows the document to hold it, so the
bottom of it is never cut off, and a card title is written rather than
replaced, so the field grows as you type.

A card is dragged by its text: the card itself is lifted out of the board
under your pointer, with a line in the slot it will drop into. A column is
dragged by its header or its cards and moves whole, cards and all.

A card has no control of its own. Drop it on the **+ Add a column** column at
the right and it is deleted — that column becomes a bin for as long as you are
holding a card, and says so.

A column's own actions live in its **⋯**: rename it, or delete it with every
card in it. The last column on a board is not offered a delete, because it
would leave no board. The drawn column at the right is not a column yet, so it
has no **⋯** of its own.

A delete asks first, naming what goes and how many cards go with it — it is
one edit, so **undo** brings it all back.

Only labels that can be rewritten are clickable. Anything Mermaid computed
rather than read — a treemap's totals, a packet field's bit range, an xy
chart's axis ticks, a card's assignee, a stereotype — stays put, and so
does a label the source repeats with no way to tell the copies apart.
Renaming a name the diagram uses elsewhere (an ER entity, a state, a class,
a branch, a requirement) renames the references with it.

The source is always the document: open the block with **Source** to edit it
as text, and **Visual** (or `Esc`) to bring the rendering back. A diagram that stops parsing keeps its last good rendering plus
a short note, so nothing disappears while you type.

`Insert → Kanban Board…` (or the toolbar's **Kanban** button) starts a new
board: name the columns, one per line, `Ctrl+Enter` to add it. It arrives
open in edit mode, drawn with its places to add, so the cards can be typed
straight into it.

Card and column titles are free text. A title holding a character Mermaid
cannot read in a plain label — a bracket or a parenthesis — is quoted in the
source for you and drawn without the quotes; a `"` is carried as `&quot;`, so
it needs no quoting of its own. The one title refused is one broken across
two lines, which Mermaid has no way to read back.

Right-click the diagram for Copy image / Save image…

## Images from the web

An image from a website tells that site you opened the document, so Edi
doesn't load one until you say so. Until then it shows a placeholder, and a bar
above the document names the sites its images come from:

- **Load images** loads them until you quit Edi.
- **Always load from these sites** loads images from those sites in every
  document.
- **Not now** hides the bar for this tab.

Images on your own computer always load. `Settings → Forget Allowed Image Sites…`
takes back every site you allowed.

## Runnable code blocks

A fenced code block whose first line is a shebang becomes runnable:

````
```python
#!/usr/bin/env python3
print("Hello from Edi!")
```
````

Hovering a code block shows a **Run** button in its controls; output lands
beneath the block and **Stop** cancels a hung run. The output shows what a
terminal would, so colored output and progress bars that update in place look
the way they do in your shell.

Code can read and change your files, so the first time you run a block Edi
shows you the code and asks. It won't ask again for that exact code; change
the code and it asks again. Tick **Don't ask again for this document until Edi
quits** while you're writing code, and `Settings → Forget Approved Code…` makes
every block ask again.

## Selecting and deleting a code block

Click a code block's frame (its border or the language bar along the top) to
select the whole block; clicking the code itself puts the caret there. Dragging
a selection into or out of a highlighted block takes in the whole block.

`Esc` inside a code block selects the whole block; `Backspace` or `Delete` then
deletes it. `Backspace` at the start of a code block turns it back into ordinary
text, one paragraph per line.

Next to a code block, `Backspace` at the start of the line after it (or `Delete`
at the end of the line before it) selects the block, just as it does next to a
diagram or a table.

## Export

`File → Export HTML…` exports the rendered document — Mermaid diagrams,
computed spreadsheet values, and code output included — as one self-contained
HTML file you can share or archive. Each Mermaid diagram is embedded as a PNG
snapshot, with its source in a collapsible block underneath.

Copying a selection uses the same HTML, so pasting into another app carries
each diagram as a picture with its source below. The selection's markdown is
also put on the clipboard, and Edi prefers it when pasting back — an
Edi-to-Edi copy and paste keeps the diagram as a Mermaid block.

