# Spreadsheet formulas

## The function registry

`frontend/spreadsheet/formulas/formulas.ts` is the single source of truth for the function registry and
the value/coercion helpers. `frontend/spreadsheet/spreadsheet.ts` is the parser/evaluator and
evaluates through a `FormulaEnv`:

```ts
{ functions: ReadonlyMap<string, FormulaFunction> }
```

Functions are looked up case-insensitively, and so are a document function's
parameters. Every function declares `minArgs`/`maxArgs`, and `invokeFunction`
enforces them for builtins and document functions alike: a call outside them
is `#ERROR!` with a hint such as `ABS takes 1 argument`.

Where Excel has an answer, the builtins follow it:

- **Criteria** (`COUNTIF`, `SUMIF`, `AVERAGEIF`): a blank is not 0. `""` and
  `"="` match blanks, `"<>"` matches non-blanks, `"<>x"` matches blanks too,
  and every comparison with a value skips them. A number or date criterion is
  compared by value, not by its display text.
- **Rounding** (`ROUND`, `ROUNDUP`, `ROUNDDOWN`): the digits argument is
  truncated and its errors pass through, and the scaled value goes through 15
  significant digits, so `ROUND(1.005, 2)` is `1.01`.
- **Display**: four decimals, except past 1e15 or under 0.0001, which show ten
  significant digits rather than `Infinity` or `0`.

`solve`, `computeSpreadsheet`, `resolveTableValue`, `proseToMarkdown` and
`serializeDocToHtml` all take an optional env that defaults to `BUILTIN_ENV`.
Any path that re-serializes a resolved table must thread the document's env
through: the editor's `getMarkdown`, export and the table node view all do.

`frontend/spreadsheet/series.ts` derives `FORMULA_FUNCTIONS` from `BUILTIN_FUNCTION_NAMES`, and
`frontend/spreadsheet/formulas/reference.ts` generates the Help → Formula Reference document from
`BUILTIN_FORMULAS`. A new builtin therefore cannot drift between the evaluator,
reference-shifting and the documentation.

## Document-local functions

Document-local functions come from `code_block` nodes with
`language === 'edi-formula'`, one `NAME(params) = expression` per line. `#`
starts a comment.

`frontend/spreadsheet/formulas/dsl.ts` parses and compiles them. It rejects:

- builtin-name collisions;
- duplicate names;
- cycles.

A builtin-name collision is also returned in `conflicts`, and `frontend/spreadsheet/formulas/definitions.ts`
maps each such name to `conflictFunction`, which answers every call with
`#NAME?`. In that document neither the builtin nor the definition runs, so a
document cannot pass its own `SUM` off as Edi's, and a new builtin cannot
silently change a document's results ([format.md](format.md)).

`frontend/spreadsheet/formulas/definitions.ts` is an editor plugin that compiles every such block
(document-wide) into a `FormulaEnv` in plugin state. It decorates rejected
blocks with `.edi-formula-invalid` and exposes the environment through
`formulaEnvFor(state)` and `documentFunctionsFor(state)`.

Builtins are never overridable. A rejected definition makes cells that call it
resolve the usual `#NAME?` error.

Function-name autocomplete lives in `frontend/spreadsheet/formulas/autocomplete.ts` and is fed by
the table node view's `formulaFunctions()` — builtins plus document
definitions.

## Two parsers, one scanner

There are two recursive-descent parsers:

- `FormulaParser` in `spreadsheet.ts`, which reads a cell expression such as
  `=B2*2`;
- `BodyParser` in `formulas/dsl.ts`, which reads the right-hand side of a
  definition.

They are separate because a body has to mean in a body exactly what it means in
a cell. What they share is the **lexing**, in `frontend/spreadsheet/formulas/scanner.ts`:

- `pos`;
- `match`/`peek`/`skipWs`;
- `readNumber`;
- `readString` (a doubled `""` is an escaped quote);
- `matchComparisonOp` (two-character forms first, so `<=` is not read as `<`
  then a stray `=`);
- `skipArgument`, which steps over a lazy function's argument (`IF`,
  `IFERROR`, …) without evaluating it. The argument's thunk is the only place it
  is evaluated; evaluating it while parsing as well doubled the work at every
  level of nesting.

## Evaluation cost

Within one solve, each formula cell is evaluated once: `SpreadsheetGrid` keeps
its result, and every later reference reads that. This is safe with cycle
detection, because a cell evaluated while another is mid-evaluation can only see
that one by depending on it, and then it is part of the cycle too.

## Rewriting references

`series.ts` rewrites A1 references when cells are filled, cut and pasted, or
when rows and columns are inserted or deleted. It works on the formula text, so
`referenceGuard` decides what a match is: never text inside a string literal,
and never part of a longer name (`B64ENCODE`, a document function `VAT2(`).

- A fill past row or column 1 becomes `#REF!`; it does not clamp to another cell.
- An insert grows a range only along an axis the range spans. A range one cell
  thick along that axis, such as a row total `SUM(B2:D2)`, moves like a single
  reference.
- A cut and paste repoints references to the moved cells everywhere, the pasted
  block included; references to cells outside the cut stay where they were.

What they do **not** share is what a token means. The cell parser resolves `B2`
against a grid; the body parser resolves a name against its parameter scope and
can run in validate-only mode. `atom`/`comparison` therefore stay in each
subclass.

The A1 conversions (`lettersToCol`/`colToLetters`) are shared in
`frontend/spreadsheet/cell-ref.ts`, not exported from `spreadsheet.ts`. That lets `series.ts`'s
reference shifter use them without importing the grid and the DOM table
rendering.

Duplicating either the scanner or the A1 conversions is how the evaluator and
the definition language silently diverge. Both modules' own tests are the
backstop.
