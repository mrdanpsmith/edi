// Shared pipe-table utilities for the spreadsheet table atom. The `table` node
// stores its whole grid as the attribute `value` (pipe-table markdown, mermaid
// style); this module converts between that text and the 2-D string grid the
// solver and the visual grid node-view work on.
import { renderCellHtml } from './cell-markdown'
import { BUILTIN_ENV, type FormulaEnv } from './formulas/formulas'
import { colToLetters } from './cell-ref'
import { isFormula, parseCellRef, solve } from './spreadsheet'

export const DELIMITER_CELL = /^:?-+:?$/

/** Column alignment as expressed by the GFM delimiter row's colons. `none`
 * (plain `---`) means the default, left-aligned content. */
export type TableAlign = 'left' | 'center' | 'right' | 'none'

const ALIGN_TOKEN: Record<TableAlign, string> = {
  none: '---',
  left: ':---',
  center: ':---:',
  right: '---:',
}

function delimiterAlign(cell: string): TableAlign {
  const left = cell.startsWith(':')
  const right = cell.endsWith(':')
  if (left && right) return 'center'
  if (left) return 'left'
  if (right) return 'right'
  return 'none'
}

function splitRow(line: string): string[] {
  // Split on `|` unless it is escaped (`\|`). Backslashes are kept verbatim so
  // a round-trip preserves them.
  const cells: string[] = []
  let buf = ''
  let prev = ''
  for (const ch of line) {
    if (ch === '|' && prev !== '\\') {
      cells.push(buf)
      buf = ''
    } else {
      buf += ch
    }
    prev = ch
  }
  cells.push(buf)
  return cells
}

function trimOuterPipes(line: string): string {
  let s = line.trim()
  if (s.startsWith('|')) s = s.slice(1)
  if (s.endsWith('|')) s = s.slice(0, -1)
  return s
}

function unescapeCell(cell: string): string {
  return cell.replace(/\\\|/g, '|').trim()
}

/**
 * Parse normalized pipe-table markdown (`| a | b |` lines with the GFM `| --- |`
 * delimiter after the header row) into a 2-D grid of raw cell text. The header
 * row is index 0; the delimiter row is dropped; ragged rows are padded with
 * `''` to the widest row.
 */
export function parsePipes(value: string): string[][] {
  const rows: string[][] = []
  let delimiterSeen = false
  for (const line of value.split('\n')) {
    if (line.trim() === '') continue
    const cells = splitRow(trimOuterPipes(line)).map(unescapeCell)
    // Drop the GFM delimiter row (`| --- |`, `| :---: |`, …). Only the line
    // straight after the header is one; a later `| - | - |` is data.
    if (isDelimiterRow(cells, rows.length, delimiterSeen)) {
      delimiterSeen = true
      continue
    }
    rows.push(cells)
  }
  const maxCols = rows.reduce((max, row) => Math.max(max, row.length), 0)
  for (const row of rows) {
    while (row.length < maxCols) row.push('')
  }
  return rows
}

/**
 * Column alignments declared by the delimiter row (`| :--- | ---: | :---: |`).
 * Returns an empty array when the table has no delimiter row.
 */
export function parsePipesAlign(value: string): TableAlign[] {
  const lines = value.split('\n').filter((line) => line.trim() !== '')
  const cells = lines.length > 1 ? splitRow(trimOuterPipes(lines[1]!)).map(unescapeCell) : []
  return isDelimiterRow(cells, 1, false) ? cells.map(delimiterAlign) : []
}

/** Whether `cells` is the GFM delimiter row: dash-shaped cells on the line
 * straight after the header (`rowsBefore` rows already read), and only once. */
export function isDelimiterRow(cells: readonly string[], rowsBefore: number, delimiterSeen: boolean): boolean {
  return (
    !delimiterSeen &&
    rowsBefore === 1 &&
    cells.length > 0 &&
    cells.every((cell) => DELIMITER_CELL.test(cell))
  )
}

/**
 * Re-emit a 2-D grid as normalized pipe-table markdown: a delimiter row after
 * the header (row 0), pipes escaped (`|` → `\|`), ragged rows padded with `''`.
 * When `align` is given, each delimiter cell carries that column's colons.
 */
export function tableToPipes(
  rows: string[][],
  align?: readonly (TableAlign | null | undefined)[] | null,
): string {
  if (rows.length === 0) return ''
  const maxCols = rows.reduce((max, row) => Math.max(max, row.length), 0)
  const formatRow = (cells: readonly string[]): string => {
    const padded = [...cells]
    while (padded.length < maxCols) padded.push('')
    return `| ${padded.map((cell) => cell.replace(/\|/g, '\\|')).join(' | ')} |`
  }
  const lines = [formatRow(rows[0]!)]
  if (rows.length > 1) {
    const tokens = Array.from(
      { length: maxCols },
      (_, c) => ALIGN_TOKEN[align?.[c] ?? 'none'],
    )
    lines.push(`| ${tokens.join(' | ')} |`)
  }
  for (const row of rows.slice(1)) lines.push(formatRow(row))
  return lines.join('\n')
}

function htmlCellAlign(cell: HTMLTableCellElement): TableAlign {
  const attr = (cell.getAttribute('align') ?? '').toLowerCase()
  if (attr === 'center' || attr === 'left' || attr === 'right') return attr
  const style = (cell.style?.textAlign ?? '').toLowerCase()
  if (style === 'center' || style === 'left' || style === 'right') return style
  return 'none'
}

/**
 * Read an HTML `<table>` (as pasted from a real page/app) into pipe-table
 * markdown. Cell text is trimmed like every other parse path; the header
 * row's `align`/`text-align` is carried into the delimiter row.
 */
export function domTableToPipes(dom: HTMLTableElement): string {
  const rows: string[][] = []
  let align: TableAlign[] = []
  for (const tr of Array.from(dom.querySelectorAll('tr'))) {
    const cells = Array.from(tr.children).filter(
      (child): child is HTMLTableCellElement =>
        child.tagName === 'TD' || child.tagName === 'TH',
    )
    if (cells.length === 0) continue
    if (rows.length === 0) align = cells.map(htmlCellAlign)
    rows.push(cells.map((cell) => (cell.textContent ?? '').trim()))
  }
  return tableToPipes(rows, align)
}

const MASKED_TOKEN = /!masked\[([^\]\n]*)\](?:\{label="((?:[^"\\]|\\.)*)"\})?/g

export interface MaskedToken {
  content: string
  label: string
  raw: string
}

/** List every ``!masked[…]`` token in a cell's raw text, in order, with the
 * quote-unescaped label and the original token text (for round-trip editing). */
export function listMaskedTokens(text: string): MaskedToken[] {
  const out: MaskedToken[] = []
  for (const match of text.matchAll(new RegExp(MASKED_TOKEN.source, 'g'))) {
    out.push({
      content: match[1] ?? '',
      label: (match[2] ?? '').replace(/\\(.)/g, '$1'),
      raw: match[0],
    })
  }
  return out
}

/**
 * Tiny, safe renderer for the inline markdown a spreadsheet cell can hold.
 * Cells are parsed with the same micromark pipeline as the document editor, so
 * every CommonMark construct (including combined marks like `***bold***` or
 * `` **bold `code`** ``) renders correctly; everything else is HTML-escaped
 * text. When ``opts.indexedMasked`` is set, mask pills get a `data-edi-masked`
 * index so the grid can attach interactivity.
 */
export function inlineMarkdownToHtml(
  text: string,
  opts?: { indexedMasked?: boolean; markMisleading?: boolean },
): string {
  return renderCellHtml(text, opts?.indexedMasked ?? false, opts?.markMisleading ?? false)
}

/**
 * Render a pipe-table `value` as the real `<table>` everything outside this
 * editor should see — HTML export, and the `text/html` leg of every copy.
 *
 * This is the answer to "regular copy became markdown": the table atom used to
 * serialize its raw pipe text into a `div[data-edi-table]`, which is exactly
 * what this app needs to round-trip a *copy* (formulas, cell markup and quoted
 * pipes stay byte-exact) and is exactly what an external editor cannot read —
 * Confluence pastes the pipes as literal text. So the visible markup is a real
 * grid (cells rendered through `inlineMarkdownToHtml`, the same as the export
 * does), and the pipes ride in a `data-edi-table` *attribute*, which the
 * schema's parse rule reads back first — the round trip survives the copy; the
 * external reader takes the table.
 *
 * The rendered cells do not carry alignment — HTML has no column-level spelling
 * for it here — but the delimiter row's colons still ride the attribute, so this
 * app reads them back with `parsePipesAlign`. That matches the export table this
 * builder replaced.
 */
export function richTableDom(value: string): HTMLTableElement {
  const rows = parsePipes(value)
  const table = document.createElement('table')
  table.setAttribute('data-edi-table', value)
  if (rows.length === 0) return table
  const cell = (text: string, tag: 'th' | 'td'): HTMLElement => {
    // `inlineMarkdownToHtml` returns an HTML string; a text node would escape
    // the markup it renders, so the parsed HTML becomes the cell's content.
    const el = document.createElement(tag)
    el.innerHTML = inlineMarkdownToHtml(text)
    return el
  }
  const head = document.createElement('thead')
  const header = document.createElement('tr')
  for (const text of rows[0]!) header.appendChild(cell(text, 'th'))
  head.appendChild(header)
  table.appendChild(head)
  const body = document.createElement('tbody')
  for (const row of rows.slice(1)) {
    const tr = document.createElement('tr')
    for (const text of row) tr.appendChild(cell(text, 'td'))
    body.appendChild(tr)
  }
  table.appendChild(body)
  return table
}

// --- Resolved tables (markdown without live formulas) ---

const TABLE_CARRIER_OPEN = '<!-- edi-fml '
const TABLE_CARRIER_CLOSE = ' -->'

function cellRef(row: number, col: number): string {
  return `${colToLetters(col + 1)}${row + 1}`
}

/**
 * Resolve a formula-form pipe-table `value` into its computed markdown plus the
 * per-cell formula map needed to restore it. Formula cells (`=…`) become the
 * solved display they would show in the grid; every other cell stays verbatim
 * (marks included). The returned `pipes` keep the same shape, dimensions, and
 * alignment as the input.
 */
export function resolveTableValue(
  value: string,
  env: FormulaEnv = BUILTIN_ENV,
): { pipes: string; formulas: Record<string, string> } {
  const rows = parsePipes(value)
  const align = parsePipesAlign(value)
  const solution = solve(rows, env)
  const formulas: Record<string, string> = {}
  const resolved = rows.map((row, r) =>
    row.map((raw, c) => {
      const trimmed = raw.trim()
      if (isFormula(trimmed)) {
        formulas[cellRef(r, c)] = trimmed
        return solution.cells[r]?.[c]?.display ?? ''
      }
      return raw
    }),
  )
  return { pipes: tableToPipes(resolved, align), formulas }
}

/** The carrier comment line that carries a table's formulas. */
export function formatTableCarrier(formulas: Record<string, string>): string {
  return TABLE_CARRIER_OPEN + JSON.stringify(formulas) + TABLE_CARRIER_CLOSE
}

/**
 * Restore the formula-form pipe-table `value` of a table parsed from a
 * resolved (baked) table plus its carrier formulas. Each known formula is laid
 * back into its cell; out-of-bounds refs are skipped so a resolved table that
 * was hand-edited elsewhere still loads.
 */
export function hydrateResolvedTable(
  rows: string[][],
  align: readonly (TableAlign | null | undefined)[] | null,
  formulas: Record<string, string>,
): string {
  const maxCols = rows.reduce((max, row) => Math.max(max, row.length), 0)
  const grid = rows.map((row) => {
    const copy = [...row]
    while (copy.length < maxCols) copy.push('')
    return copy
  })
  for (const [ref, formula] of Object.entries(formulas)) {
    const parsed = parseCellRef(ref)
    if (
      parsed !== null &&
      parsed.row >= 1 &&
      parsed.col >= 1 &&
      parsed.row <= grid.length &&
      parsed.col <= maxCols
    ) {
      grid[parsed.row - 1]![parsed.col - 1] = formula
    }
  }
  return tableToPipes(grid, align)
}

/**
 * Read the formula map out of a carrier comment (the `html` mdast node that
 * follows a resolved table). Returns `null` when the comment is not one of
 * ours or its payload is malformed, so an ordinary HTML comment still imports
 * as a literal paragraph.
 */
export function parseTableCarrier(html: string): Record<string, string> | null {
  const trimmed = html.trim()
  if (
    !trimmed.startsWith(TABLE_CARRIER_OPEN) ||
    !trimmed.endsWith(TABLE_CARRIER_CLOSE)
  ) {
    return null
  }
  const payload = trimmed.slice(TABLE_CARRIER_OPEN.length, -TABLE_CARRIER_CLOSE.length)
  let parsed: unknown
  try {
    parsed = JSON.parse(payload)
  } catch {
    return null
  }
  if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) {
    return null
  }
  const formulas: Record<string, string> = {}
  for (const [key, value] of Object.entries(parsed as Record<string, unknown>)) {
    if (typeof value !== 'string' || parseCellRef(key) === null) return null
    formulas[key] = value
  }
  return formulas
}