import type { EditorView } from 'prosemirror-view'
import { Slice, Fragment } from 'prosemirror-model'
import type { Node as ProseNode, Schema } from 'prosemirror-model'
import { markdownToProse } from '../markdown/markdown'

const URL_TOKEN = /^(https?:\/\/|ftp:\/\/|mailto:|www\.)[^\s]+$/i
const NEWLINE_RE = /\r\n?/g

/**
 * Parse clipboard text as markdown and insert it as real structure (headings,
 * lists, fences, tables — everything `markdownToProse` produces) in a single
 * transaction, so one undo restores the pre-paste document.
 *
 * Returns false when the clipboard holds no usable text, so the caller can
 * fall back to the normal paste path (which handles HTML and images).
 */
export function pasteAsMarkdown(view: EditorView, text: string | null): boolean {
  if (!text || text.trim() === '') return false
  if (pasteIntoCode(view, text)) return true
  const doc = markdownToProse(text.replace(NEWLINE_RE, '\n'), view.state.schema)
  if (doc.content.size === 0) return false
  const slice = new Slice(Fragment.from(doc.content), 0, 0)
  view.dispatch(view.state.tr.replaceSelection(slice))
  return true
}

/**
 * **A paste into a code block is the clipboard's characters, newlines and all.**
 *
 * Every other paste route builds blocks — one paragraph per line, or parsed
 * markdown or HTML — and splices them in open at depth 1. Inside a code block
 * that splice merges the first line into the block and closes it, so the rest
 * of the paste landed as paragraphs *after* the code. A `code: true` block
 * holds plain text only, so the text goes in as text.
 *
 * Returns false when the selection is not wholly inside one code block, so the
 * caller carries on with its normal paste.
 */
export function pasteIntoCode(view: EditorView, text: string | null): boolean {
  if (text === null || text === '') return false
  const { $from, $to } = view.state.selection
  if (!$from.parent.type.spec.code || !$from.sameParent($to)) return false
  view.dispatch(view.state.tr.insertText(text.replace(NEWLINE_RE, '\n')).scrollIntoView())
  return true
}

export function isRawUrl(text: string): boolean {
  return URL_TOKEN.test(text.trim())
}

export function containsRawUrl(text: string): boolean {
  return text.split(/\s+/).some((token) => isRawUrl(token))
}

export function hrefForUrl(text: string): string {
  const trimmed = text.trim()
  return /^www\./i.test(trimmed) ? `https://${trimmed}` : trimmed
}

function linkifiedInline(line: string, schema: Schema): ProseNode[] {
  const linkType = schema.marks.link
  const inline: ProseNode[] = []
  for (const part of line.split(/(\s+)/)) {
    if (part === '') continue
    if (isRawUrl(part)) {
      inline.push(schema.text(part, [linkType.create({ href: hrefForUrl(part), title: null })]))
    } else {
      inline.push(schema.text(part))
    }
  }
  return inline
}

/**
 * Insert pasted text, automatically wrapping any raw URL tokens in a link mark
 * so pasting e.g. `https://example.com` becomes a clickable link. Non-URL
 * tokens (words, spaces) are preserved as plain text. Newlines split the paste
 * across real paragraphs rather than embedding literal newlines in one block.
 */
export function insertPastedText(view: EditorView, text: string): void {
  const schema = view.state.schema
  const normalized = text.replace(NEWLINE_RE, '\n')
  if (normalized.trim() === '') return
  if (pasteIntoCode(view, normalized)) return

  const paragraphs = normalized.split('\n').map((line) =>
    schema.nodes.paragraph.create(null, linkifiedInline(line, schema)),
  )

  // Open depth 1 lets a single-line paste merge back into the surrounding
  // paragraph, while multi-line pastes become separate blocks (the built-in
  // plain-text paste behavior we want).
  const slice = new Slice(Fragment.fromArray(paragraphs), 1, 1)
  view.dispatch(view.state.tr.replaceSelection(slice))
}
