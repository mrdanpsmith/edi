# Inline marks

`frontend/editor/mark-exit.ts` owns one rule:

> A mark ends at its closing delimiter or when you walk out of it with an
> arrow key. Both are about the *next* character, never about the text already
> written.

`**bold** and more` is a sentence with two bold words in it, not a bold block.
Neither the delimiter path nor the arrow path touches the document:

- `stopMarking` (wrapped onto every inline input rule in `frontend/editor/editor.ts`)
  writes `storedMarks`;
- `markExitPlugin` does the same for `ArrowRight`/`ArrowLeft`.

A span keeps the marks it was typed in: the rule gives the new text the
opening delimiter's own marks plus its mark, so `` `x` `` typed inside bold is
bold code, not a hole in the bold.

This started as a code-span rule and was generalized. The tests are in
`frontend/editor/mark-exit.test.ts`, and the same paths typed with real keys are in
`frontend/tests/browser/editor/edit-marks.browser.test.ts`.

## Typed spaces

The editor is `white-space: normal` (see `frontend/editor/editor.css`), so Blink
types a space that would collapse (end of line, edge of an inline element) as
U+00A0, and ProseMirror keeps it. Two known consequences are pinned as
`it.fails` in `frontend/tests/browser/editor/edit-whitespace.browser.test.ts`: a U+00A0 after an
inline span reaches the saved markdown, and a mark toggled right after a space
(`a `, `Mod+B`, `bold`) takes the space into the mark (`a** bold**`, which is
not strong emphasis on reload).

## Why `storedMarks`

The whole mechanism is `storedMarks`, and three properties are load-bearing:

- It wins over the document for exactly as long as it stays set. That is why
  one write is what a closing delimiter means.
- Any step clears it.
- `Transaction.setSelection` clears it too. Anything that moves the selection
  *and* wants to keep a mark must call `setSelection` first and
  `setStoredMarks` second. The reverse order loses it, silently.

"What the next character inherits" is:

```ts
state.storedMarks ?? $from.marks()
```

At the *end* of a run, `$from.marks()` reports that run's marks, because the
position is still its boundary. That is exactly why a finished span used to
drag the rest of the sentence into itself.

## When the arrow fires

A mark boundary is two caret stops at one document position: inside the run
and outside it. The browser only knows one, and at the end of a run it is the
inside one, so `` `code`tail `` had no way to type between `code` and `tail`.
`arrowStep` adds the second stop:

- **Leaving.** If the next character would inherit a mark that the node on
  the arrow's side lacks (plain text after a span, or the edge of the
  textblock, wherever it is in the document), the first press drops the
  innermost such mark and the caret stays put. The next press is the
  browser's and moves.
- **Arriving.** `←` onto the end of a run from the text after it moves the
  caret itself and keeps only the marks of the character it crossed, so it
  lands outside. The step is one grapheme (`Intl.Segmenter`), never half an
  emoji.

The start of a run mid-sentence needs neither: `$from.marks()` there reads
the text before it, so the caret is already outside.

Only the **innermost** mark is left. A mark set is rank-ordered and `code` is
innermost per `orderedMarks`, so `→` out of a code span inside bold leaves the
bold.

## Whole-run delimiter guards

Every delimiter's opening run has to be a whole run on **both** sides of it:

- a lookbehind, so the pattern cannot start inside a longer run;
- a lookahead, so it cannot start one.

Without both, a shorter sibling pattern steals the pair mid-typing. Typing
`~~strike~~` reaches `~~strike~` first, and the subscript rule's `~…~$` matches
`~strike~` inside it (its inner group is `(.*?)`, so it may swallow a `~` of
its own), which made strikethrough a subscript.

`createPairedDelimiterMark` carries both guards for `==`/`~`/`^`.
`inlineMarkRules` carries the lookbehind for `**`/`*`/`` ` ``/`~~`, whose inner
groups already exclude their own character.

## Shortcuts

`Ctrl+Alt+C` (`Alt-Mod-c` in `formattingKeymap`) is the only keyboard shortcut
for inline code. `formattingKeymap` also has `Mod-b`/`Mod-i`.

`Mod-Shift-C` is **copy selection as Markdown** in `frontend/app/edit-controller.ts`,
not a formatting toggle. Copy file path is `Ctrl+Alt+Shift+C`, and `Mod-L` and
`Ctrl-G` are Go to Line ([line-numbers.md](line-numbers.md)). Do not reach for
any of them when adding an inline-mark shortcut, nor for `Mod-Shift-L`, which
macOS gives to its "Search With Google" service.
