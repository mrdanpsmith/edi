import { EditorSelection } from '@codemirror/state'
import { EditorView as CMEditorView } from '@codemirror/view'
import { NodeSelection, TextSelection } from 'prosemirror-state'
import type { EditorView } from 'prosemirror-view'

import { blockModeFor, commitSourceMode, enterSourceMode, modeFor } from '../editor/blocks/block-modes'
import { documentFormat } from '../documents/document-format'
import { markdownWithSpans } from '../editor/editor'
import { flashNodes } from './flash'
import {
  buildLineMap,
  codeLineShift,
  fileLineOf,
  leavesOf,
  linesAtPos,
  lineOffsetIn,
  locateLine,
  spansAtPos,
  textblockLinePos,
  type LineMap,
  type LineSpan,
} from './source-lines'

/**
 * Go to Line and Copy Line Reference: the editor side of `frontend/lines/source-lines.ts`.
 * See docs/line-numbers.md.
 */

/** The line map of the document in `view`, as the file at `path` counts its lines. */
export function lineMapFor(view: EditorView, path: string | null | undefined): LineMap {
  const { text, spans } = markdownWithSpans(view.state)
  return buildLineMap(view.state.doc, text, spans, documentFormat(path) === 'mermaid' ? 1 : 0)
}

/**
 * Show lines `first`–`last` of the file: put the caret at the start of `first`
 * where a caret can be, scroll it into view and highlight what holds the lines.
 *
 * - **Text** (paragraphs, headings, list items, quotes): the caret goes to that
 *   line of the block, counting soft and hard breaks.
 * - **Code** (code blocks, front matter, raw HTML): the line in its CodeMirror;
 *   a range inside one block is selected there.
 * - **A diagram or a table**, which has no line to put a caret on: its block
 *   opens in its source form with the caret on the line. Escape goes back.
 * - **Anything else** (a rule, an encrypted block) is selected whole.
 */
export function goToLines(view: EditorView, path: string | null | undefined, first: number, last = first): void {
  // An open source buffer is not in the document until committed, so its
  // lines would be counted as they were before it was opened.
  commitSourceMode(view)
  const map = lineMapFor(view, path)
  const start = locateLine(map, first)
  if (!start) return
  const end = last > first ? locateLine(map, last) : start
  const { block, leaf, lineInBlock, lineInLeaf } = start
  const name = leaf.node.type.name

  if (name === 'code_block') {
    const line = lineInLeaf - codeLineShift(map, leaf)
    const endLine = end && end.leaf.pos === leaf.pos ? end.lineInLeaf - codeLineShift(map, leaf) : line
    if (!showCodeLines(view, leaf.pos, line, endLine)) {
      placeCaret(view, leaf.pos + 1 + lineOffsetIn(leaf.node.textContent, Math.max(line, 0)))
    }
  } else if (leaf.node.isTextblock) {
    placeCaret(view, textblockLinePos(leaf.node, leaf.pos, lineInLeaf))
  } else if (opensInSource(block, leaf)) {
    enterSourceMode(view, block.pos)
    const endLine = end && end.block.pos === block.pos ? end.lineInBlock : lineInBlock
    showCodeLines(view, block.pos, lineInBlock, endLine)
  } else {
    const tr = view.state.tr.setSelection(NodeSelection.create(view.state.doc, leaf.pos))
    view.dispatch(tr)
    view.focus()
    scrollToMiddle(view, view.nodeDOM(leaf.pos))
  }
  flashNodes(view, flashedLeaves(map, start.leaf, end?.leaf ?? start.leaf))
}

/** The file lines the selection covers, or the line at `at` (a right-click with nothing selected). */
export function selectedLines(view: EditorView, path: string | null | undefined, at?: number): [number, number] {
  const map = lineMapFor(view, path)
  const cm = focusedCodeMirror(view)
  if (cm) {
    const lines = codeMirrorLines(view, map, cm)
    if (lines) return lines
  }
  const { from, to, empty } = view.state.selection
  if (empty && at !== undefined) return linesAtPos(map, at)
  const [first] = linesAtPos(map, from)
  // A selection ending at the start of a block ends in the block before it.
  const [, last] = linesAtPos(map, empty ? to : Math.max(from, to - 1))
  return [first, Math.max(first, last)]
}

/** The lines a CodeMirror inside the document has selected: a code block's, or a block's source form. */
function codeMirrorLines(view: EditorView, map: LineMap, cm: CMEditorView): [number, number] | null {
  let inside: number
  try {
    inside = view.posAtDOM(cm.dom, 0)
  } catch {
    return null
  }
  const spans = spansAtPos(map, inside)
  if (!spans) return null
  const { from, to } = cm.state.selection.main
  const firstLine = cm.state.doc.lineAt(from).number - 1
  const lastLine = cm.state.doc.lineAt(to).number - 1
  if (modeFor(view.state, spans.block.pos)?.representation === 'source') {
    // The source form's text is the block's markdown, line for line.
    return [fileLineOf(map, spans.block, firstLine), fileLineOf(map, spans.block, lastLine)]
  }
  const { leaf } = spans
  if (leaf.node.type.name !== 'code_block') return null
  const shift = codeLineShift(map, leaf)
  return [fileLineOf(map, leaf, firstLine + shift), fileLineOf(map, leaf, lastLine + shift)]
}

function focusedCodeMirror(view: EditorView): CMEditorView | null {
  const active = document.activeElement
  if (!(active instanceof HTMLElement) || !view.dom.contains(active)) return null
  const host = active.closest<HTMLElement>('.cm-editor')
  return host ? CMEditorView.findFromDOM(host) : null
}

/** A diagram or a table, which shows its lines only in its block's source form. */
function opensInSource(block: LineSpan, leaf: LineSpan): boolean {
  const name = leaf.node.type.name
  return (name === 'mermaid_block' || name === 'table') && blockModeFor(block.node).representation
}

/** The leaves from `first` to `last`, by position. */
function flashedLeaves(map: LineMap, first: LineSpan, last: LineSpan): number[] {
  const out: number[] = []
  for (const block of map.blocks) {
    if (block.pos + block.node.nodeSize <= first.pos || block.pos > last.pos) continue
    for (const leaf of leavesOf(map, block)) {
      if (leaf.pos >= first.pos && leaf.pos <= last.pos) out.push(leaf.pos)
    }
  }
  return out.length > 0 ? out : [first.pos]
}

/**
 * Put the caret on line `line` (0-based) of the CodeMirror drawing the block at
 * `pos`, selecting through line `endLine`, and scroll it to the middle. False
 * when no CodeMirror draws that block.
 */
function showCodeLines(view: EditorView, pos: number, line: number, endLine: number): boolean {
  const dom = view.nodeDOM(pos)
  const host = dom instanceof HTMLElement ? dom.querySelector<HTMLElement>('.cm-editor') : null
  const cm = host ? CMEditorView.findFromDOM(host) : null
  if (!cm) return false
  const doc = cm.state.doc
  const from = doc.line(Math.min(Math.max(line, 0), doc.lines - 1) + 1)
  const to = doc.line(Math.min(Math.max(endLine, line, 0), doc.lines - 1) + 1)
  cm.focus()
  cm.dispatch({
    selection: to.number > from.number ? EditorSelection.range(from.from, to.to) : EditorSelection.cursor(from.from),
    effects: CMEditorView.scrollIntoView(from.from, { y: 'center' }),
  })
  return true
}

function placeCaret(view: EditorView, pos: number): void {
  const doc = view.state.doc
  const at = Math.min(Math.max(pos, 0), doc.content.size)
  view.dispatch(view.state.tr.setSelection(TextSelection.near(doc.resolve(at))))
  view.focus()
  try {
    const coords = view.coordsAtPos(view.state.selection.head)
    scrollToMiddle(view, null, coords.top)
  } catch {
    scrollToMiddle(view, view.nodeDOM(at))
  }
}

/** Scroll the editor so `top` (or `target`'s top) sits a third of the way down. */
function scrollToMiddle(view: EditorView, target: Node | null, top?: number): void {
  const scroller = scrollParent(view.dom)
  if (!scroller) return
  const y = top ?? (target instanceof Element ? target.getBoundingClientRect().top : undefined)
  if (y === undefined) return
  const box = scroller.getBoundingClientRect()
  scroller.scrollTop += y - (box.top + box.height / 3)
}

function scrollParent(element: HTMLElement): HTMLElement | null {
  for (let node = element.parentElement; node; node = node.parentElement) {
    const overflow = getComputedStyle(node).overflowY
    if ((overflow === 'auto' || overflow === 'scroll') && node.scrollHeight > node.clientHeight) return node
  }
  return document.scrollingElement instanceof HTMLElement ? document.scrollingElement : null
}
