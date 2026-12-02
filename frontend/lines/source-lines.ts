import type { Node as ProseNode } from 'prosemirror-model'

import { leafBlockLines } from '../markdown/markdown'

/**
 * Line numbers of the file, mapped onto the document and back.
 *
 * An agent reviewing a document names places in it as `path:42` or
 * `path:40-47`, counting lines of the file. The editor has no lines: a
 * paragraph wraps, a diagram is a drawing, a table is a grid. So the lines are
 * counted in the markdown a save would write (`proseToMarkdownWithSpans`),
 * which for an unedited document is the file byte for byte, and each line is
 * resolved to the **leaf block** that holds it: a paragraph, heading, code
 * block or table, inside however many lists and quotes.
 *
 * Leaves are found by parsing each top-level block's text again and pairing
 * the parser's leaves with the editor's, in order. The editor builds lists,
 * items and quotes the same way the parser nests them, so the two sequences
 * are the same length unless something was folded (a table's formula comment);
 * then the whole top-level block stands as the one leaf.
 */

/** A top-level block or a leaf inside one: `first`/`last` are 1-based lines of the markdown. */
export interface LineSpan {
  /** Position before the node. */
  pos: number
  node: ProseNode
  first: number
  last: number
}

export interface LineMap {
  /** The markdown the lines are counted in. */
  text: string
  /** Offset at which each line of `text` starts. */
  starts: number[]
  blocks: LineSpan[]
  /** Lines in `text`, not counting the empty one after a final newline. */
  lineCount: number
  /**
   * Markdown lines before the file's first line: 1 for a Mermaid file, whose
   * opening fence exists only in the editor (`documents/document-format.ts`), else 0.
   */
  offset: number
}

/** Where a line of the file lands. */
export interface LineTarget {
  block: LineSpan
  leaf: LineSpan
  /** 0-based line inside the top-level block. */
  lineInBlock: number
  lineInLeaf: number
}

/** Block nodes the editor nests leaves in, mirroring `leafBlockLines`'s containers. */
const CONTAINERS = new Set(['bullet_list', 'ordered_list', 'list_item', 'blockquote'])

export function buildLineMap(
  doc: ProseNode,
  text: string,
  spans: ReadonlyArray<[number, number]>,
  offset = 0,
): LineMap {
  const starts = lineStarts(text)
  const lineAt = (at: number): number => upperBound(starts, at)
  const blocks: LineSpan[] = []
  doc.forEach((node, at, index) => {
    const span = spans[index]
    if (!span) return
    const [start, end] = span
    blocks.push({ pos: at, node, first: lineAt(start), last: lineAt(Math.max(start, end - 1)) })
  })
  const lineCount = text.endsWith('\n') ? starts.length - 1 : starts.length
  return { text, starts, blocks, lineCount: Math.max(lineCount, 1), offset }
}

/**
 * The block and leaf holding line `line` of the file (1-based; clamped to the
 * file). A blank line between blocks belongs to the block after it, and a line
 * past the last block to the last block.
 */
export function locateLine(map: LineMap, line: number): LineTarget | null {
  if (map.blocks.length === 0) return null
  const wanted = clamp(Math.round(line) + map.offset, 1 + map.offset, map.lineCount)
  const block = map.blocks.find((entry) => entry.last >= wanted) ?? map.blocks[map.blocks.length - 1]!
  const leaves = leavesOf(map, block)
  const leaf = leaves.find((entry) => entry.last >= wanted) ?? leaves[leaves.length - 1]!
  const at = clamp(wanted, leaf.first, leaf.last)
  return { block, leaf, lineInBlock: at - block.first, lineInLeaf: at - leaf.first }
}

/** The top-level block and the leaf in it that hold document position `pos`. */
export function spansAtPos(map: LineMap, pos: number): { block: LineSpan; leaf: LineSpan } | null {
  const block = spanAt(map.blocks, pos)
  if (!block) return null
  return { block, leaf: spanAt(leavesOf(map, block), pos) ?? block }
}

/**
 * The file lines (1-based, `[first, last]`) document position `pos` is on: one
 * line in text, and the whole leaf for a block with no lines of its own to
 * hold a caret (a diagram, a table, a rule).
 */
export function linesAtPos(map: LineMap, pos: number): [number, number] {
  const spans = spansAtPos(map, pos)
  if (!spans) return [1, 1]
  const { leaf } = spans
  const name = leaf.node.type.name
  if (name === 'code_block') {
    const offset = clamp(pos - leaf.pos - 1, 0, leaf.node.content.size)
    const line = leaf.node.textBetween(0, offset).split('\n').length - 1
    const at = fileLineOf(map, leaf, line + codeLineShift(map, leaf))
    return [at, at]
  }
  if (leaf.node.isTextblock) {
    const at = fileLineOf(map, leaf, breaksBefore(leaf.node, pos - leaf.pos - 1))
    return [at, at]
  }
  return [fileLine(map, leaf.first), fileLine(map, leaf.last)]
}

/** The file line `lineInLeaf` of `leaf` is (the inverse of {@link locateLine}). */
export function fileLineOf(map: LineMap, leaf: LineSpan, lineInLeaf: number): number {
  return fileLine(map, clamp(leaf.first + lineInLeaf, leaf.first, leaf.last))
}

/**
 * Lines of the file before a code block's text: 1 for the opening fence of a
 * fenced block, 0 for an indented or raw one (front matter, HTML), whose text
 * is its lines.
 */
export function codeLineShift(map: LineMap, leaf: LineSpan): number {
  return !leaf.node.attrs.raw && isFence(lineText(map, leaf.first)) ? 1 : 0
}

/** The leaf blocks of `block`, each with its own lines; the block itself when they cannot be paired. */
export function leavesOf(map: LineMap, block: LineSpan): LineSpan[] {
  const nodes: Array<{ node: ProseNode; pos: number }> = []
  collectLeaves(block.node, block.pos, nodes)
  if (nodes.length === 1 && nodes[0]!.node === block.node) return [block]
  const start = map.starts[block.first - 1] ?? 0
  const end = map.starts[block.last] ?? map.text.length
  const ranges = leafBlockLines(map.text.slice(start, end))
  if (!ranges || ranges.length !== nodes.length) return [block]
  return nodes.map(({ node, pos }, k) => ({
    node,
    pos,
    first: block.first + ranges[k]![0],
    last: block.first + ranges[k]![1],
  }))
}

/**
 * The position at the start of line `line` (0-based) of a textblock that
 * starts at `pos`: after that many soft breaks (a `\n` in its text) or hard
 * breaks, or the end of its content when it has fewer.
 */
export function textblockLinePos(node: ProseNode, pos: number, line: number): number {
  if (line <= 0) return pos + 1
  let seen = 0
  let found = -1
  node.forEach((child, offset) => {
    if (found >= 0) return
    if (child.type.name === 'hard_break') {
      seen += 1
      if (seen === line) found = offset + child.nodeSize
    } else if (child.isText) {
      const text = child.text ?? ''
      for (let i = 0; i < text.length && found < 0; i++) {
        if (text[i] === '\n' && ++seen === line) found = offset + i + 1
      }
    }
  })
  return pos + 1 + (found >= 0 ? found : node.content.size)
}

/** The offset of the start of line `line` (0-based, clamped) in `text`. */
export function lineOffsetIn(text: string, line: number): number {
  let at = 0
  for (let k = 0; k < line; k++) {
    const next = text.indexOf('\n', at)
    if (next < 0) break
    at = next + 1
  }
  return at
}

/** A reference to file lines as agents write them: `path:42` or `path:40-47`. */
export function formatLineReference(path: string, first: number, last: number): string {
  const [a, b] = first <= last ? [first, last] : [last, first]
  return a === b ? `${path}:${a}` : `${path}:${a}-${b}`
}

export interface LineReference {
  /** The path written before the line, if any (`docs/foo.md` of `docs/foo.md:42`). */
  path: string | null
  first: number
  last: number
}

/**
 * The lines named by what a reader types or pastes into Go to Line: `42`,
 * `L42`, `42-58`, `L42-L58`, `line 42`, `42:7` (a column, ignored), or any of
 * them after a path (`docs/foo.md:42`, `` `docs/foo.md:42-58` ``,
 * `foo.md#L42`). Null when it names none.
 */
export function parseLineReference(input: string): LineReference | null {
  const text = input.trim().replace(/^[`'"(<[]+|[`'")>\].,;]+$/g, '').trim()
  const match =
    /^(?:(.*?)[:#])?L?(\d+)(?:\s*[-–—]\s*L?(\d+))?(?::\d+)?$/i.exec(text) ??
    /^()lines?\s+(\d+)(?:\s*(?:[-–—]|to)\s*(\d+))?$/i.exec(text)
  if (!match) return null
  const first = Number(match[2])
  const last = match[3] === undefined ? first : Number(match[3])
  if (!Number.isSafeInteger(first) || !Number.isSafeInteger(last) || first < 1 || last < 1) return null
  const path = match[1]?.trim() || null
  return first <= last ? { path, first, last } : { path, first: last, last: first }
}

function collectLeaves(node: ProseNode, pos: number, out: Array<{ node: ProseNode; pos: number }>): void {
  if (!CONTAINERS.has(node.type.name)) {
    out.push({ node, pos })
    return
  }
  node.forEach((child, offset) => collectLeaves(child, pos + 1 + offset, out))
}

/** The span whose node holds `pos`, else the last one starting before it. */
function spanAt(spans: readonly LineSpan[], pos: number): LineSpan | undefined {
  let best: LineSpan | undefined
  for (const span of spans) {
    if (span.pos > pos) break
    best = span
    if (pos < span.pos + span.node.nodeSize) return span
  }
  return best ?? spans[0]
}

function breaksBefore(node: ProseNode, offset: number): number {
  let seen = 0
  const end = clamp(offset, 0, node.content.size)
  node.forEach((child, at) => {
    if (at >= end) return
    if (child.type.name === 'hard_break') seen += 1
    else if (child.isText) {
      const text = (child.text ?? '').slice(0, end - at)
      for (const ch of text) if (ch === '\n') seen += 1
    }
  })
  return seen
}

function fileLine(map: LineMap, line: number): number {
  const last = Math.max(map.lineCount - map.offset, 1)
  return clamp(line - map.offset, 1, last)
}

function lineText(map: LineMap, line: number): string {
  const start = map.starts[line - 1] ?? 0
  const next = map.starts[line]
  return map.text.slice(start, next === undefined ? undefined : next - 1)
}

function isFence(line: string): boolean {
  return /^\s*(```|~~~)/.test(line)
}

/** Offsets at which each line of `text` starts. */
function lineStarts(text: string): number[] {
  const starts = [0]
  for (let i = text.indexOf('\n'); i >= 0; i = text.indexOf('\n', i + 1)) starts.push(i + 1)
  return starts
}

/** 1-based index of the last entry `<= at`. */
function upperBound(sorted: readonly number[], at: number): number {
  let lo = 0
  let hi = sorted.length
  while (lo < hi) {
    const mid = (lo + hi) >> 1
    if (sorted[mid]! <= at) lo = mid + 1
    else hi = mid
  }
  return lo
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(Math.max(value, min), Math.max(min, max))
}
