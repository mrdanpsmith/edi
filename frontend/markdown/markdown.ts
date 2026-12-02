import { diffArrays } from 'diff'
import { unified } from 'unified'
import remarkParse from 'remark-parse'
import remarkStringify from 'remark-stringify'
import remarkGfm from 'remark-gfm'
import type { Fragment, Node as ProseNode, Schema, Mark } from 'prosemirror-model'
import { highlight } from './remark/highlight'
import { subscript } from './remark/sub'
import { superscript } from './remark/sup'
import { MERMAID_TYPE, remarkPlugin as mermaidRemarkPlugin } from './remark/mermaid'
import {
  remarkPlugin as maskedFieldRemarkPlugin,
  maskedFieldToMarkdown,
} from '../encryption/masked-field'
import { shebangFromFenceInfo } from '../code/exec'
import { isFormula } from '../spreadsheet/spreadsheet'
import { BUILTIN_ENV, type FormulaEnv } from '../spreadsheet/formulas/formulas'
import { headingSlug, rawBlockLanguage } from './schema'
import {
  formatTableCarrier,
  hydrateResolvedTable,
  parseTableCarrier,
  resolveTableValue,
  tableToPipes,
  type TableAlign,
} from '../spreadsheet/pipe-table'

export interface BlockOffset {
  id: string
  start: number
  end: number
  nodePos: number
}

// Block ids are generated per document (see buildBlockOffsets) rather than from a
// process-wide counter, so two documents never share or depend on each other's
// numbering — the module carries no mutable state of its own.

function createProcessor() {
  return unified()
    .use(remarkParse)
    .use(remarkGfm)
    .use(remarkStringify)
    .use(highlight.remarkPlugin)
    .use(subscript.remarkPlugin)
    .use(superscript.remarkPlugin)
    .use(mermaidRemarkPlugin)
    .use(maskedFieldRemarkPlugin)
}

const MARK_TYPES = new Set([
  'strong',
  'emphasis',
  'em',
  'code',
  'strikethrough',
  'delete',
  'link',
  'highlight',
  'sub',
  'sup',
])

// remark/mdast names some emphasis nodes differently from their ProseMirror
// mark type: italics are `emphasis` (not `em`) and GFM strikethrough is
// `delete` (not `strikethrough`).
const MARK_TYPE_ALIASES: Record<string, string> = {
  emphasis: 'em',
  delete: 'strikethrough',
}

function isMarkType(type: string): boolean {
  return MARK_TYPES.has(type)
}

/** What a parse needs beyond the tree: the source text (for constructs kept
 * verbatim) and the document's link definitions (to resolve references). */
interface ParseContext {
  source: string
  definitions: Map<string, { url: string; title: string | null }>
}

function collectDefinitions(node: MdastNode, into: ParseContext['definitions']): void {
  if (node.type === 'definition' && node.identifier && !into.has(node.identifier)) {
    into.set(node.identifier, { url: node.url ?? '', title: node.title ?? null })
  }
  for (const child of node.children ?? []) collectDefinitions(child, into)
}

/**
 * The markdown a node was parsed from, with its container's indent taken off
 * every line after the first (the first line starts at the node itself). The
 * container prefix is whatever precedes the node on its first line — spaces for
 * a list item, `> ` for a quote — and is stripped where a later line repeats it.
 */
function sourceOf(node: MdastNode, ctx: ParseContext): string | null {
  const start = node.position?.start
  const end = node.position?.end
  if (start?.offset == null || end?.offset == null) return null
  const text = ctx.source.slice(start.offset, end.offset)
  const lineStart = ctx.source.lastIndexOf('\n', start.offset - 1) + 1
  const lead = ctx.source.slice(lineStart, start.offset)
  if (lead === '') return text
  const blank = lead.replace(/[^\t]/g, ' ')
  return text
    .split('\n')
    .map((line, i) => {
      if (i === 0) return line
      if (line.startsWith(lead)) return line.slice(lead.length)
      if (line.startsWith(blank)) return line.slice(blank.length)
      return line.replace(/^[ \t]+/, '')
    })
    .join('\n')
}

/** Extract the cell grid and delimiter-row alignment from a mdast table. */
function tableRowsAndAlign(
  node: MdastNode,
  schema: Schema,
  ctx: ParseContext,
): { rows: string[][]; align: TableAlign[] } {
  const rows = (node.children ?? []).map((row) =>
    (row.children ?? []).map((cell) =>
      serializeCellText(cell.children ?? [], schema, ctx),
    ),
  )
  const align = (node.align ?? []).map((value) =>
    value === 'left' || value === 'center' || value === 'right' ? value : 'none',
  )
  return { rows, align }
}

/** Map mdast children to prose nodes, folding any table's immediately
 * following carrier comment back into that table's formulas.
 *
 * With `spans`, each output node's `[start, end)` source offsets are pushed to
 * it in step (`null` where the parser gave no position). */
function mapChildrenWithCarriers(
  children: MdastNode[],
  schema: Schema,
  ctx: ParseContext,
  spans?: Array<[number, number] | null>,
): ProseNode[] {
  const out: ProseNode[] = []
  const span = (first: MdastNode, last: MdastNode): [number, number] | null => {
    const start = first.position?.start.offset
    const end = last.position?.end.offset
    return start == null || end == null ? null : [start, end]
  }
  let i = 0
  while (i < children.length) {
    const child = children[i]!
    if (child.type === 'table') {
      const next = children[i + 1]
      const carrier = next?.type === 'html' ? parseTableCarrier(next.value ?? '') : null
      if (carrier !== null) {
        const { rows, align } = tableRowsAndAlign(child, schema, ctx)
        out.push(
          schema.node('table', {
            value: hydrateResolvedTable(rows, align, carrier),
            _resolved: true,
          }),
        )
        spans?.push(span(child, next!))
        i += 2
        continue
      }
    }
    out.push(mdastToProse(child, schema, ctx))
    spans?.push(span(child, child))
    i++
  }
  return out
}

// --- Parse: MDAST → ProseMirror ---

// A closing fence must have at least as many backticks as the opener, and a
// content line can't be the closing fence while it also appears inside the
// block only if it holds more backticks than the opener. So an opening fence
// length of (longest backtick run in the content) + 1 — minimum 3 — always
// round-trips in CommonMark.
export function codeFence(content: string): string {
  let maxRun = 0
  const re = /`+/g
  let match: RegExpExecArray | null
  while ((match = re.exec(content)) !== null) {
    if (match[0].length > maxRun) maxRun = match[0].length
  }
  return '`'.repeat(Math.max(3, maxRun + 1))
}

interface MdastNode {
  type: string
  value?: string
  children?: MdastNode[]
  depth?: number
  ordered?: boolean | null
  start?: number | null
  lang?: string | null
  meta?: string | null
  url?: string
  title?: string | null
  alt?: string
  src?: string
  // custom types
  shebang?: string
  content?: string
  label?: string
  // GFM table
  align?: (string | null)[]
  // GFM task list
  checked?: boolean | null
  // references and definitions
  identifier?: string
  referenceType?: 'shortcut' | 'collapsed' | 'full'
  position?: {
    start: { offset?: number; line?: number }
    end: { offset?: number; line?: number }
  }
}

function mdastToProse(node: MdastNode, schema: Schema, ctx: ParseContext): ProseNode {
  switch (node.type) {
    case 'root': {
      const children = mapChildrenWithCarriers(node.children ?? [], schema, ctx)
      if (children.length === 0) children.push(schema.node('paragraph'))
      return schema.node('doc', {}, children)
    }

    case 'paragraph':
      return schema.node('paragraph', {}, parseInline(node.children ?? [], schema, ctx))

    case 'heading': {
      const attrs: Record<string, unknown> = { level: node.depth ?? 1 }
      const children = parseInline(node.children ?? [], schema, ctx)
      // Pandoc-style explicit id: {#custom-id} at the end of the heading text.
      const last = children[children.length - 1]
      if (last && last.isText) {
        const match = /\s*\{#([^{}\s]+)\}\s*$/.exec(last.text ?? '')
        if (match) {
          attrs.id = match[1]
          const trimmed = (last.text ?? '').slice(0, match.index).replace(/\s+$/, '')
          if (trimmed === '' && children.length === 1) {
            // The id marker was the only "text"; keep an empty inline
            // (headings require inline* content anyway).
            children.pop()
          } else {
            children[children.length - 1] = schema.text(trimmed, last.marks)
          }
        }
      }
      return schema.node('heading', attrs, children)
    }

    case 'blockquote': {
      const children = mapChildrenWithCarriers(node.children ?? [], schema, ctx)
      // A bare `>` is an empty quote, and `blockquote` is `block+`.
      if (children.length === 0) children.push(schema.node('paragraph'))
      return schema.node('blockquote', {}, children)
    }

    case 'list': {
      const type = node.ordered ? 'ordered_list' : 'bullet_list'
      const attrs: Record<string, unknown> = {}
      if (node.ordered && node.start != null && node.start !== 1) {
        attrs.order = node.start
      }
      const children = (node.children ?? []).map((c) => mdastToProse(c, schema, ctx))
      return schema.node(type, attrs, children)
    }

    case 'listItem': {
      const children = mapChildrenWithCarriers(node.children ?? [], schema, ctx)
      const attrs: Record<string, unknown> = {}
      if (node.checked != null) attrs.checked = node.checked
      // GFM only reads a checkbox as a task marker when the item has *inline*
      // content after it, so a task item whose first block is a block of its own
      // — a code fence, a table — has no GFM spelling: written `- [x]` it reads
      // back as the literal text `[x]` in a plain bullet, which puts our own
      // output into the reader's file as words. That exact shape, a first
      // paragraph that is nothing but the checkbox token, is what
      // `serializeListItemContent` writes, so it is read back as the task it came
      // from. The trade is that a bullet whose whole text *is* `[x]` is read as a
      // task item — which is the reading GFM declines, since a marker with no
      // content after it is not one. Words after it (`- [x] noted`) stay text.
      if (attrs.checked == null && children.length > 0) {
        const first = children[0]!
        const only = first.type.name === 'paragraph' && first.childCount === 1 ? first.firstChild : null
        const token = only?.isText ? only.text : null
        if (token != null && /^\[[ xX]\]$/.test(token)) {
          attrs.checked = token !== '[ ]'
          children.shift()
        }
      }
      // An item can be empty in the source — a bare `-` on its own line is a
      // list item, and so is a step whose text has all been deleted — while
      // `list_item` is `block+`. An empty fragment is not a legal one, so
      // `schema.node` throws and takes the **whole document** down with it: one
      // empty bullet anywhere in a file and the file will not open at all. An
      // empty paragraph is what an empty item means, and it is what the editor
      // puts its caret in.
      if (children.length === 0) children.push(schema.node('paragraph'))
      return schema.node('list_item', attrs, children)
    }

    case 'code': {
      const lang = node.lang ?? ''
      if (lang === 'mermaid') {
        return schema.node(MERMAID_TYPE, { value: node.value ?? '' })
      }
      if (lang === 'encrypted') {
        const info: Record<string, string> = {}
        for (const match of (node.meta ?? '').matchAll(/(\w+)="([^"]*)"/g)) {
          info[match[1]!] = match[2]!
        }
        return schema.node('encrypted_block', {
          type: info['type'] ?? '',
          label: info['label'] ?? '',
          content: node.value ?? '',
        })
      }
      const value = node.value ?? ''
      const infoShebang = shebangFromFenceInfo(lang, node.meta ?? '')
      if (infoShebang) {
        // Normalize an info-string shebang (```#!cmd) into the content as the
        // first line so a runnable block is just a code_block whose first line
        // starts with `#!`.
        const firstLine = value.split('\n', 1)[0] ?? ''
        const content = firstLine.startsWith('#!') ? value : infoShebang + '\n' + value
        return schema.node('code_block', { language: '' }, content ? [schema.text(content)] : [])
      }
      // An empty fence (``` + `` with nothing between) yields empty content;
      // schema.text('') is invalid, so emit the block without children instead
      // of crashing the whole parse.
      return schema.node(
        'code_block',
        { language: lang, meta: node.meta ?? '' },
        value ? [schema.text(value)] : [],
      )
    }

    case 'thematicBreak':
      return schema.node('horizontal_rule')

    case 'table': {
      // GFM: the first row is the header. The whole grid becomes the atom's
      // `value` as normalized pipe-table markdown; each cell holds its inline
      // markdown text (the strong/code/etc. marks survive the round trip).
      // When the table carries a resolving comment, that comment restores any
      // formulas the cells were resolved from.
      const { rows, align } = tableRowsAndAlign(node, schema, ctx)
      return schema.node('table', { value: tableToPipes(rows, align) })
    }

    case 'html':
      // Raw HTML is kept as written: as paragraph text it would be escaped on
      // save and stop being HTML.
      return rawCodeBlock(schema, node.value ?? '')

    case 'break':
      return schema.node('hard_break')

    case 'image':
      return imageNode(node, schema)

    case MERMAID_TYPE:
      return schema.node(MERMAID_TYPE, { value: node.value ?? '' })

    case 'masked_field':
      return schema.node('masked_field', {
        content: node.content ?? '',
        label: node.label ?? '',
      })

    default: {
      // A block the editor has no model for (a link or footnote definition, …)
      // is kept as the markdown it was written as.
      const source = sourceOf(node, ctx)
      if (source) return rawCodeBlock(schema, source)
      const text = node.value ?? ''
      if (text) return schema.node('paragraph', {}, [schema.text(text)])
      return schema.node('paragraph')
    }
  }
}

/**
 * Markdown the editor has no model for (an HTML block, front matter, a link or
 * footnote definition), kept exactly as written. It is a code block marked `raw`,
 * so it is shown, selected and edited as one; the serializer writes its text with
 * no fences, which is what keeps the file byte for byte.
 */
function rawCodeBlock(schema: Schema, markdown: string): ProseNode {
  return schema.node(
    'code_block',
    { language: rawBlockLanguage(markdown), raw: true },
    markdown ? [schema.text(markdown)] : [],
  )
}

/** An image from an `image` node, or an `imageReference` resolved through its
 * definition. mdast exposes the destination on `url`, not `src`. */
function imageNode(node: MdastNode, schema: Schema, ctx?: ParseContext, marks: readonly Mark[] = []): ProseNode {
  const isReference = node.type === 'imageReference' && Boolean(node.identifier)
  const target = isReference
    ? ctx?.definitions.get(node.identifier!)
    : { url: node.url ?? node.src ?? '', title: node.title ?? null }
  const reference = isReference
    ? { type: node.referenceType ?? 'full', label: node.label ?? '', url: target?.url ?? '' }
    : null
  return schema.node(
    'image',
    { src: target?.url ?? '', alt: node.alt ?? '', title: target?.title ?? null, reference },
    undefined,
    marks,
  )
}

function parseInline(
  children: MdastNode[],
  schema: Schema,
  ctx: ParseContext,
  marks: Mark[] = [],
): ProseNode[] {
  const result: ProseNode[] = []
  // An inline HTML span consumes the siblings up to its closing tag.
  let skipTo = -1
  for (const [index, child] of children.entries()) {
    if (index <= skipTo) continue
    if (child.type === 'text') {
      // `schema.text('')` throws; an empty run is nothing to keep.
      if (child.value) result.push(schema.text(child.value, marks))
    } else if (child.type === 'inlineCode') {
      const codeMark = schema.marks.code.create()
      if (child.value) result.push(schema.text(child.value, [...marks, codeMark]))
    } else if (child.type === 'break') {
      result.push(schema.node('hard_break'))
    } else if (child.type === 'image' || child.type === 'imageReference') {
      // An image inside a link keeps the link: that is every README badge.
      result.push(imageNode(child, schema, ctx, marks))
    } else if (child.type === 'masked_field') {
      result.push(schema.node('masked_field', { content: child.content ?? '', label: child.label ?? '' }))
    } else if (child.type === 'linkReference') {
      const target = child.identifier ? ctx.definitions.get(child.identifier) : undefined
      const mark = schema.marks.link.create({
        href: target?.url ?? '',
        title: target?.title ?? null,
        reference: { type: child.referenceType ?? 'full', label: child.label ?? '', url: target?.url ?? '' },
      })
      result.push(...parseInline(child.children ?? [], schema, ctx, [...marks, mark]))
    } else if (child.type === 'html') {
      // Inline HTML is raw inline code: an opening tag runs to its own closing tag,
      // so `<a href="…">link</a>` is one editable run, written back exactly as read.
      let close = closingTagIndex(children, index)
      const span = close === -1 ? null : rawSpanSource(child, children[close]!, ctx)
      if (span === null) close = -1
      const markdown = span ?? child.value ?? ''
      const rawCode = schema.marks.code.create({ raw: true })
      if (markdown) result.push(schema.text(markdown, [...marks, rawCode]))
      if (close !== -1) skipTo = close
    } else if (child.type === 'footnoteReference') {
      const markdown = sourceOf(child, ctx) ?? `[^${child.label ?? ''}]`
      if (markdown) result.push(schema.node('inline_source', { markdown }, undefined, marks))
    } else if (isMarkType(child.type)) {
      const markType = schema.marks[MARK_TYPE_ALIASES[child.type] ?? child.type]
      if (markType) {
        const markAttrs: Record<string, unknown> = {}
        if (child.type === 'link') {
          // mdast exposes the destination on `url`, not `href`.
          if (child.url != null) markAttrs.href = child.url
          if (child.title != null) markAttrs.title = child.title
        }
        const mark = markType.create(markAttrs)
        const inner = parseInline(child.children ?? [], schema, ctx, [...marks, mark])
        result.push(...inner)
      } else if (child.children) {
        result.push(...parseInline(child.children, schema, ctx, marks))
      }
    } else if (child.children) {
      result.push(...parseInline(child.children, schema, ctx, marks))
    } else {
      const markdown = sourceOf(child, ctx)
      if (markdown) result.push(schema.node('inline_source', { markdown }, undefined, marks))
    }
  }
  return result
}

/** The tag name an inline HTML node opens, or null for a closing, self-closing or other tag. */
function openedTag(html: string): string | null {
  const m = /^<([A-Za-z][A-Za-z0-9-]*)(?:\s[^>]*)?>$/s.exec(html)
  return m && !html.endsWith('/>') ? m[1]!.toLowerCase() : null
}

/**
 * The index of the sibling that closes the inline HTML tag at `open`, counting
 * nested tags of the same name, or -1 when it opens nothing or is never closed.
 */
function closingTagIndex(children: MdastNode[], open: number): number {
  const name = openedTag(children[open]!.value ?? '')
  if (name === null) return -1
  let depth = 0
  for (let i = open + 1; i < children.length; i++) {
    const node = children[i]!
    if (node.type !== 'html') continue
    const value = node.value ?? ''
    if (openedTag(value) === name) depth++
    else if (new RegExp(`^</${name}\\s*>$`, 'i').test(value)) {
      if (depth === 0) return i
      depth--
    }
  }
  return -1
}

/**
 * The source text from an opening tag through its closing tag, exactly as written,
 * or null when the parse did not record where they are.
 */
function rawSpanSource(open: MdastNode, close: MdastNode, ctx: ParseContext): string | null {
  if (!open.position || !close.position) return null
  return sourceOf({ ...open, position: { start: open.position.start, end: close.position.end } }, ctx)
}

/** A table cell's inline markdown. A formula cell is written raw — it is the
 * formula's source (`=A1*2`), and escaping it would change the formula — and
 * any other cell is escaped like prose, so `\*x\*` stays text rather than
 * coming back italic. */
function serializeCellText(children: MdastNode[], schema: Schema, ctx: ParseContext): string {
  const para = schema.node('paragraph', {}, parseInline(children, schema, ctx))
  const raw = serializeContent(para, false)
  return isFormula(raw) ? raw : serializeContent(para, true)
}

// --- Serialize: ProseMirror → markdown ---

function collectChildren(node: ProseNode): ProseNode[] {
  const children: ProseNode[] = []
  node.forEach((child) => children.push(child))
  return children
}

/**
 * Prefix every line of a serialized block with `indent`.
 *
 * **A block is indented in every line, not only the first, and that is what a
 * list needs to survive a save.** A list item's children live inside it, so a
 * line of one of them that starts in column 0 has left the item: the closing
 * fence of a code block written at column 0 ends the *list*, not the block, and
 * the next parse reads the code as prose and the rest of the item as a document
 * of its own. An empty line is left empty — indenting it would add trailing
 * spaces to a line that means to hold nothing, which is how a blank line inside
 * a fenced block grows whitespace nothing will ever read.
 */
function indentLines(text: string, indent: string): string {
  if (!indent) return text
  return text
    .split('\n')
    .map((line) => (line ? indent + line : line))
    .join('\n')
}

/** A fenced block: fence, content, fence — with the content indented as well. */
/**
 * An encrypted block's label as its fence can carry it: no `"` (it would end the
 * attribute) and no backtick (a backtick fence's info string may not contain one).
 * The envelope is bound to this form, so it is applied before encrypting too.
 */
export function savedBlockLabel(label: string): string {
  return label.replace(/["`]/g, '')
}

function fencedBlock(content: string, info: string, indent: string): string {
  const fence = codeFence(content)
  const lines = [`${fence}${info}`, ...content.split('\n'), fence]
  return indentLines(lines.join('\n'), indent)
}

function serializeNode(node: ProseNode, indent = '', env: FormulaEnv = BUILTIN_ENV): string {
  switch (node.type.name) {
    case 'doc':
      return collectChildren(node).map((c) => serializeNode(c, '', env)).join('\n\n') + '\n'

    case 'paragraph': {
      // A hard break inside the paragraph starts a new line, and a new line
      // inside a list item has to carry the item's own indent to stay in it.
      return indentLines(serializeContent(node), indent)
    }

    case 'heading': {
      const level = node.attrs.level as number
      // An explicit id that matches the text's natural slug is implicit: it
      // may have been re-derived from the DOM id on a clipboard round-trip and
      // does not need to be written out.
      const explicitId = node.attrs.id as string | null | undefined
      const suffix = explicitId && explicitId !== headingSlug(node.textContent) ? ` {#${explicitId}}` : ''
      // A trailing ` ###` is an ATX closing sequence and would be read away.
      const content = serializeContent(node).replace(/(^|[ \t])(#+[ \t]*)$/, '$1\\$2')
      return indentLines('#'.repeat(level) + ' ' + content + suffix, indent)
    }

    case 'blockquote': {
      const inner = collectChildren(node).map((c) => serializeNode(c, '', env)).join('\n\n')
      return indentLines(
        inner
          .split('\n')
          .map((line: string) => (line ? '> ' + line : '>'))
          .join('\n'),
        indent,
      )
    }

    case 'bullet_list':
      return serializeList(node, false, indent, env)

    case 'ordered_list':
      return serializeList(node, true, indent, env)

    case 'list_item':
      return serializeListItem(node, indent, env)

    case 'encrypted_block': {
      const content = node.attrs.content as string
      const typeAttr = node.attrs.type ? ` type="${node.attrs.type as string}"` : ''
      const label = savedBlockLabel(node.attrs.label as string)
      const labelAttr = label ? ` label="${label}"` : ''
      return fencedBlock(content, `encrypted${typeAttr}${labelAttr}`, indent)
    }

    case 'code_block': {
      // Raw markdown is written exactly as it was read: no fences.
      if (node.attrs.raw === true) return indentLines(node.textContent, indent)
      const lang = (node.attrs.language as string) ?? ''
      // A runnable block just has its shebang as the first content line; the
      // info string must stay empty so it round-trips as a bare fence.
      const language = lang.startsWith('#!') ? '' : lang
      const meta = (node.attrs.meta as string | undefined) ?? ''
      const info = meta && language ? `${language} ${meta}` : language
      // Match the fence to the content so embedded fences (e.g. a ```example```
      // shown inside a ```markdown fence) survive a save/reload round-trip.
      return fencedBlock(node.textContent, info, indent)
    }


    case 'inline_source':
      return (node.attrs.markdown as string) ?? ''

    case 'horizontal_rule':
      return indent + '---'

    case 'hard_break':
      return '  \n'

    case 'image': {
      const rawAlt = (node.attrs.alt as string) ?? ''
      const alt = rawAlt.replace(/[\\[\]]/g, '\\$&')
      const src = (node.attrs.src as string) ?? ''
      // Written back as the reference it was read from while it still points
      // where its definition does, as a link is (`markCloseDelimiter`).
      const ref = node.attrs.reference as LinkReference | null
      if (ref && ref.url === src) {
        if (ref.type === 'full') return `![${alt}][${ref.label}]`
        if (normalizeLabel(rawAlt) === normalizeLabel(ref.label)) return ref.type === 'collapsed' ? `![${alt}][]` : `![${alt}]`
      }
      return `![${alt}](${linkDestination(src) + linkTitle(node.attrs.title)})`
    }

    case 'masked_field':
      return maskedFieldToMarkdown(node.attrs.content as string, node.attrs.label as string)

    case MERMAID_TYPE: {
      const val = (node.attrs.value as string) ?? ''
      return fencedBlock(val, 'mermaid', indent)
    }

    case 'table': {
      const val = (node.attrs.value as string) ?? ''
      if (!val) return ''
      let text = val
      if (node.attrs._resolved) {
        const { pipes, formulas } = resolveTableValue(val, env)
        text =
          Object.keys(formulas).length === 0
            ? pipes
            : `${pipes}\n\n${formatTableCarrier(formulas)}`
      }
      return indentLines(text, indent)
    }

    case 'text':
      return serializeInlineRun([node], true)

    default:
      return node.textContent
  }
}

/**
 * A block's inline content as markdown. `escape` is off only for table cells,
 * whose text is also formula source and is written raw.
 */
function serializeContent(node: ProseNode, escape = true): string {
  return serializeInlineRun(collectChildren(node), escape)
}

/** Inline nodes that sit inside the marks around them (`[![badge](i)](url)`).
 * Others — hard breaks, masked fields — are written outside every mark. */
const INLINE_ATOMS_IN_MARKS = new Set(['image', 'inline_source'])

function serializeInlineRun(nodes: readonly ProseNode[], escape: boolean): string {
  // Inline content is a run of ProseMirror text nodes whose marks can overlap
  // (e.g. `**`code` words**` = [strong, code] then [strong]). Wrapping each
  // text node independently would emit a fresh `**` per node (`**`code`****
  // words**`). Instead stream the run: keep the marks shared by adjacent nodes
  // open across the boundary and only open/close the delimiters that differ.
  //
  // Code is not one of the streamed marks: a code span is literal, so it is
  // written whole around its own text node, innermost, with a fence chosen
  // for that text.
  const out: string[] = []
  const stack: Mark[] = []
  // The text each open mark has covered so far, for a reference link's label.
  const covered: string[] = []
  const delimiters = escape ? delimiterEscapes(nodes) : []
  let lineStart = true

  const syncTo = (target: readonly Mark[]) => {
    // Close open marks (innermost first) that the target atom doesn't carry.
    while (stack.length && !target.some((m) => m.eq(stack[stack.length - 1]!))) {
      out.push(markCloseDelimiter(stack.pop()!, covered.pop()!))
    }
    // Open marks the target carries that aren't open yet, in ProseMirror's
    // rank order (outer→inner); links nest fine around other emphasis because
    // their `[..](href)` delimiters wrap the whole run.
    for (const m of target) {
      if (m.type.name === 'code') continue
      if (!stack.some((s) => s.eq(m))) {
        out.push(markOpenDelimiter(m))
        stack.push(m)
        covered.push('')
      }
    }
  }

  nodes.forEach((child, index) => {
    const before = out.length
    if (child.isText) {
      syncTo(child.marks)
      const text = child.text ?? ''
      const atLineStart = lineStart && out.length === before
      const code = child.marks.find((m) => m.type.name === 'code')
      // Raw inline code (inline HTML) is written exactly as it was read.
      const written = code ? (code.attrs.raw === true ? text : codeSpan(text)) : null
      out.push(written ?? (escape ? escapeText(text, atLineStart, delimiters[index]!) : text))
      for (let i = 0; i < covered.length; i++) covered[i] += text
    } else {
      syncTo(INLINE_ATOMS_IN_MARKS.has(child.type.name) ? child.marks : [])
      out.push(serializeNode(child))
    }
    lineStart = child.type.name === 'hard_break'
  })
  syncTo([])
  return out.join('')
}

const DELIMITER_CHARS = ['*', '_', '~', '=', '^', '`'] as const

/** The delimiter each mark is written with: a text run of one of these is only
 * ever read as markup when the block holds something it could pair with. */
const MARK_DELIMITER_CHAR: Record<string, string> = {
  strong: '*',
  em: '*',
  strikethrough: '~',
  sub: '~',
  highlight: '=',
  sup: '^',
  code: '`',
}

interface DelimiterRun {
  node: number
  start: number
  end: number
  ch: string
  canOpen: boolean
  canClose: boolean
}

/**
 * Which delimiter characters in each text node need escaping, as offsets into
 * that node's text.
 *
 * A run is only read as markup if it pairs: an opener with a later closer of
 * the same character, or a mark in the block written with that character
 * (which pairs with anything). A run that can open needs whitespace-free text
 * after it, one that can close needs it before. So `5 * 3`, `~5 min` and
 * `~9px … ~48px` (openers with no closer) are left as typed rather than
 * escaped on every save. The test is looser than CommonMark's flanking rules,
 * which only ever means an escape more than strictly needed.
 */
function delimiterEscapes(nodes: readonly ProseNode[]): Set<number>[] {
  const marked = new Set<string>()
  const runs: DelimiterRun[] = []
  nodes.forEach((node, index) => {
    for (const m of node.marks) {
      // Raw inline code is written with no backticks, so it pairs with nothing.
      if (m.type.name === 'code' && m.attrs.raw === true) continue
      const ch = MARK_DELIMITER_CHAR[m.type.name]
      if (ch) marked.add(ch)
    }
    if (!node.isText || node.marks.some((m) => m.type.name === 'code')) return
    const text = node.text ?? ''
    for (let i = 0; i < text.length; ) {
      const ch = text[i]!
      if (!(DELIMITER_CHARS as readonly string[]).includes(ch)) {
        i++
        continue
      }
      let j = i
      while (j < text.length && text[j] === ch) j++
      // A node's edge is not known to be whitespace, so it counts as text.
      const before = text[i - 1]
      const after = text[j]
      const intraword = ch === '_' && isAlphanumeric(before) && isAlphanumeric(after)
      const inert = intraword || (ch === '=' && j - i < 2)
      // Backtick runs pair without regard to what is around them.
      const any = ch === '`'
      runs.push({
        node: index,
        start: i,
        end: j,
        ch,
        canOpen: !inert && (any || !isWhitespace(after)),
        canClose: !inert && (any || !isWhitespace(before)),
      })
      i = j
    }
  })
  const escapes = nodes.map(() => new Set<number>())
  runs.forEach((run, k) => {
    const pairs =
      (marked.has(run.ch) && (run.canOpen || run.canClose)) ||
      (run.canOpen && runs.some((other, l) => l > k && other.ch === run.ch && other.canClose)) ||
      (run.canClose && runs.some((other, l) => l < k && other.ch === run.ch && other.canOpen))
    if (pairs) for (let i = run.start; i < run.end; i++) escapes[run.node]!.add(i)
  })
  return escapes
}

const ASCII_PUNCTUATION = /[!-/:-@[-`{-~]/
const ENTITY = /^&(?:#[0-9]{1,7}|#[xX][0-9a-fA-F]{1,6}|[A-Za-z][A-Za-z0-9]{1,31});/
const isWhitespace = (ch: string | undefined) => ch !== undefined && /\s/.test(ch)
const isAlphanumeric = (ch: string | undefined) => ch !== undefined && /[\p{L}\p{N}]/u.test(ch)

/**
 * Text as markdown that reads back as the same text. Only what could start a
 * construct is escaped, so prose such as `snake_case`, `AT&T` or `a < b` is
 * written exactly as typed.
 *
 * `delimiters` are the offsets of emphasis-like delimiters that would pair
 * (`delimiterEscapes`). `lineStart` says the text begins a line, where block
 * syntax (`# `, `- `, `1. `, `> `, a fence) would turn it into a different block.
 */
function escapeText(text: string, lineStart: boolean, delimiters: ReadonlySet<number>): string {
  const escapeAt = new Set(delimiters)
  const n = text.length
  for (let i = 0; i < n; i++) {
    const ch = text[i]!
    const next = text[i + 1]
    if (ch === '\\' && (next === undefined || next === '\n' || ASCII_PUNCTUATION.test(next))) escapeAt.add(i)
    else if (ch === '<' && next !== undefined && /[A-Za-z/!?]/.test(next)) escapeAt.add(i)
    else if (ch === '&' && ENTITY.test(text.slice(i))) escapeAt.add(i)
    else if (ch === '[' && /^\[[^\]]*\](?:[([:]|$)/.test(text.slice(i))) escapeAt.add(i)
  }

  // Block syntax at the start of each line the text begins.
  let start = lineStart ? 0 : text.indexOf('\n') + 1 || n
  while (start < n) {
    const end = text.indexOf('\n', start)
    const line = text.slice(start, end === -1 ? n : end)
    const lead = /^[ \t]*/.exec(line)![0].length
    const rest = line.slice(lead)
    const at = start + lead
    if (/^(?:#{1,6}|[-+*]|>|\[[ xX]\])(?:[ \t]|$)/.test(rest) || /^>/.test(rest)) escapeAt.add(at)
    else if (/^\d{1,9}[.)](?:[ \t]|$)/.test(rest)) escapeAt.add(at + rest.search(/[.)]/))
    else if (/^(?:[-*_][ \t]*){3,}$/.test(rest) || /^=+[ \t]*$/.test(rest) || /^(?:`{3,}|~{3,})/.test(rest)) {
      escapeAt.add(at)
    }
    if (end === -1) break
    start = end + 1
  }

  if (escapeAt.size === 0) return text
  let out = ''
  for (let i = 0; i < n; i++) out += (escapeAt.has(i) ? '\\' : '') + text[i]
  return out
}

/** A code span for `text`: a fence of backticks no run inside matches, and a
 * space of padding where the text's own edges would otherwise be read away. */
function codeSpan(text: string): string {
  const runs = new Set((text.match(/`+/g) ?? []).map((run) => run.length))
  let size = 1
  while (runs.has(size)) size++
  const fence = '`'.repeat(size)
  const pad = /^`|`$/.test(text) || (/^ [\s\S]* $/.test(text) && /[^ ]/.test(text)) ? ' ' : ''
  return fence + pad + text + pad + fence
}

/** A link or image destination, in angle brackets when it would not survive
 * bare (a space, a `<`, unbalanced parentheses). */
function linkDestination(url: string): string {
  let depth = 0
  let balanced = true
  for (const ch of url) {
    if (ch === '(') depth++
    else if (ch === ')' && --depth < 0) balanced = false
  }
  if (balanced && depth === 0 && !/[\s<>]/.test(url)) return url
  return '<' + url.replace(/[<>\\]/g, '\\$&') + '>'
}

function linkTitle(title: unknown): string {
  if (typeof title !== 'string' || title === '') return ''
  return ' "' + title.replace(/["\\]/g, '\\$&') + '"'
}

/** Labels match case-insensitively and with whitespace collapsed (CommonMark). */
function normalizeLabel(label: string): string {
  return label.trim().replace(/\s+/g, ' ').toLowerCase()
}

function markOpenDelimiter(mark: Mark): string {
  switch (mark.type.name) {
    case 'strong':
      return '**'
    case 'em':
      return '*'
    case 'code':
      return '`'
    case 'strikethrough':
      return '~~'
    case 'link':
      return '['
    case 'highlight':
      return '=='
    case 'sub':
      return '~'
    case 'sup':
      return '^'
    default:
      return ''
  }
}

interface LinkReference {
  type: 'shortcut' | 'collapsed' | 'full'
  label: string
  url: string
}

/** `text` is what the mark covered, which a shortcut or collapsed reference
 * uses as its label. */
function markCloseDelimiter(mark: Mark, text: string): string {
  if (mark.type.name !== 'link') return markOpenDelimiter(mark)
  const href = (mark.attrs.href as string) ?? ''
  // Written back as the reference it was read from while it still points where
  // its definition does — and, for the forms whose label is the text, while
  // the text is still that label.
  const ref = mark.attrs.reference as LinkReference | null
  if (ref && ref.url === href) {
    if (ref.type === 'full') return `][${ref.label}]`
    if (normalizeLabel(text) === normalizeLabel(ref.label)) return ref.type === 'collapsed' ? '][]' : ']'
  }
  return '](' + linkDestination(href) + linkTitle(mark.attrs.title) + ')'
}

function serializeList(node: ProseNode, ordered: boolean, indent: string, env: FormulaEnv): string {
  const items: string[] = []
  let counter = ordered ? ((node.attrs.order as number) ?? 1) : 0
  node.content.forEach((child) => {
    if (child.type.name === 'list_item') {
      let bullet: string
      if (ordered) {
        bullet = `${counter}.`
      } else {
        const checked = child.attrs.checked as boolean | null
        bullet = checked !== null ? (checked ? '- [x]' : '- [ ]') : '-'
      }
      items.push(serializeListItemContent(child, bullet, indent, env))
      counter++
    }
  })
  return items.join('\n')
}

function serializeListItem(node: ProseNode, indent: string, env: FormulaEnv): string {
  return serializeListItemContent(node, '-', indent, env)
}

/**
 * A list item's bullet, split into the part that says where the item's content
 * begins and the part written in front of that content.
 *
 * **These are not the same string, and the difference is a task item.** `- [x]`
 * is a two-column marker (`- `) with `[x]` written as the item's own first
 * words, so the content of `- [ ] Step:` starts at column 2 — not at column 6.
 * Measuring the content indent off the whole bullet put every one of the item's
 * other blocks four columns too far in, and four columns past the content start
 * is exactly what turns a *fenced* code block into an **indented** one: the
 * opening ``` stopped being a fence, landed in the item's prose, and the block
 * came back from the next parse as an indented code block holding the fence text.
 */
function listBulletParts(bullet: string): { marker: string; prefix: string } {
  return { marker: /^-\s+\[[ xX]\]/.test(bullet) ? '-' : bullet, prefix: bullet }
}

/** Put `text`'s first line on the item's bullet line, keeping every other line. */
function firstLineOnto(text: string, bulletLine: string, contentIndent: string): string {
  const nl = text.indexOf('\n')
  const first = nl === -1 ? text : text.slice(0, nl)
  const rest = nl === -1 ? '' : text.slice(nl)
  const body = first.startsWith(contentIndent) ? first.slice(contentIndent.length) : first
  return (body ? bulletLine + body : bulletLine.trimEnd()) + rest
}

/**
 * Blocks whose markdown can begin on the item's own marker line.
 *
 * Only the ones that start with their content's own syntax can: a fence, a table
 * and a list all have to open on a line of their own, and a fenced block whose
 * ``` shares a line with `- ` is not a fence at all — it is a backtick run inside
 * the item's paragraph, which is where the block's own text used to end up when
 * the item began with one. Those get the marker line to themselves.
 */
const OPENS_ON_THE_MARKER_LINE = new Set(['paragraph', 'heading', 'blockquote'])

function serializeListItemContent(
  node: ProseNode,
  bullet: string,
  indent: string,
  env: FormulaEnv,
): string {
  const { marker, prefix } = listBulletParts(bullet)
  const contentIndent = indent + ' '.repeat(marker.length + 1)
  const parts: string[] = []
  node.content.forEach((child) => {
    const content = serializeNode(child, contentIndent, env)
    if (content === '') return
    if (parts.length > 0) {
      // A blank line between blocks: without it two paragraphs are read as one
      // long one. It is the one place a list needs a blank line of its own.
      parts.push('\n\n', content)
      return
    }
    // The item's own line. A block that cannot open on it gets the marker to
    // itself, and **no blank line** under it: a blank line there ends the item,
    // and everything below it is read as the document rather than as the item.
    parts.push(
      OPENS_ON_THE_MARKER_LINE.has(child.type.name)
        ? firstLineOnto(content, indent + prefix + ' ', contentIndent)
        : indent + prefix + '\n' + content,
    )
  })
  // An item whose blocks all serialize to nothing is still an item: written as
  // the empty string it is a line of the file with no marker on it, and a list
  // item that is written nowhere is one the next parse does not have back.
  return parts.length === 0 ? indent + prefix : parts.join('')
}

// --- Public API ---

/** YAML front matter: a `---` fence opening the file around `key: value` lines.
 * Without the `key:` line it is a rule and a setext heading, as CommonMark says. */
const FRONT_MATTER = /^---[ \t]*\n[A-Za-z0-9_-]+[ \t]*:.*\n(?:.*\n)*?(?:---|\.\.\.)[ \t]*(?:\n|$)/

/**
 * The text a document was parsed from, kept per top-level block, so a save
 * writes the blocks nobody changed exactly as they were written.
 *
 * The editor has no model for a file's own layout: how far a wrapped list line
 * is indented, `*` or `-` bullets, how many blank lines separate two blocks.
 * Serializing writes all of that in Edi's own style, so without this record
 * opening and saving a file in any other style rewrote it, every block of it,
 * though nothing had been edited. The record is the editor's plugin state
 * (`editor.ts`), never document content.
 *
 * `gaps[i]` is the text before `blocks[i]` (so `gaps[0]` leads the file) and
 * `gaps[blocks.length]` is the text after the last block.
 */
export interface MarkdownSource {
  readonly blocks: ReadonlyArray<{ readonly node: ProseNode; readonly source: string }>
  readonly gaps: readonly string[]
}

export function markdownToProse(markdown: string, mdSchema: Schema): ProseNode {
  return parseMarkdown(markdown, mdSchema).doc
}

/** {@link markdownToProse}, plus the record a save needs to keep unedited
 * blocks as written (`null` when the parser gave a block no position). */
export function parseMarkdown(
  markdown: string,
  mdSchema: Schema,
): { doc: ProseNode; source: MarkdownSource | null } {
  // One line ending throughout: a CRLF file would otherwise keep `\r` inside
  // soft breaks and code while the blocks between them are written with `\n`.
  const normalized = markdown.replace(/\r\n?/g, '\n')
  const frontMatter = FRONT_MATTER.exec(normalized)?.[0] ?? ''
  const body = normalized.slice(frontMatter.length)
  const tree = createProcessor().parse(body) as MdastNode
  const ctx: ParseContext = { source: body, definitions: new Map() }
  collectDefinitions(tree, ctx.definitions)
  const bodySpans: Array<[number, number] | null> = []
  const children = mapChildrenWithCarriers(tree.children ?? [], mdSchema, ctx, bodySpans)
  const spans = bodySpans.map((s) => (s ? ([s[0] + frontMatter.length, s[1] + frontMatter.length] as [number, number]) : null))
  if (frontMatter) {
    const markdownOfBlock = frontMatter.replace(/\n$/, '')
    children.unshift(rawCodeBlock(mdSchema, markdownOfBlock))
    spans.unshift([0, markdownOfBlock.length])
  } else if (children.length === 0) {
    // A document always holds a block; an empty file's is written nowhere.
    children.push(mdSchema.node('paragraph'))
  }
  const doc = mdSchema.node('doc', {}, children)
  return { doc, source: sourceRecord(normalized, children, spans) }
}

function sourceRecord(
  text: string,
  nodes: readonly ProseNode[],
  spans: ReadonlyArray<[number, number] | null>,
): MarkdownSource | null {
  if (spans.length !== nodes.length) return null
  const blocks: Array<{ node: ProseNode; source: string }> = []
  const gaps: string[] = []
  let at = 0
  for (let i = 0; i < spans.length; i++) {
    const span = spans[i]
    if (!span || span[0] < at) return null
    gaps.push(text.slice(at, span[0]))
    blocks.push({ node: nodes[i]!, source: text.slice(span[0], span[1]) })
    at = span[1]
  }
  gaps.push(text.slice(at))
  return { blocks, gaps }
}

/** A table whose cells hold formulas is written with freshly computed values,
 * so its saved text can change while the node does not: never kept as written. */
function writtenFromEnv(node: ProseNode): boolean {
  let computed = node.type.name === 'table' && Boolean(node.attrs._resolved)
  if (!computed) {
    node.descendants((child) => {
      if (child.type.name === 'table' && child.attrs._resolved) computed = true
      return !computed
    })
  }
  return computed
}

/**
 * Markdown for `doc`. With `source` (the record of the text it was parsed
 * from), a top-level block that would still be written exactly as the block it
 * was read from is written as it was read, and so is the text between two such
 * blocks that are still neighbours. Everything else is written in Edi's style.
 */
export function proseToMarkdown(
  doc: ProseNode,
  env: FormulaEnv = BUILTIN_ENV,
  source: MarkdownSource | null = null,
): string {
  return writeMarkdown(doc, env, source).text
}

/**
 * {@link proseToMarkdown}, plus where each top-level block of `doc` was written:
 * `spans[i]` is the `[start, end)` offset range of child `i` in `text`. Line
 * numbers (`frontend/lines/source-lines.ts`) are counted in exactly the text a save writes.
 */
export function proseToMarkdownWithSpans(
  doc: ProseNode,
  env: FormulaEnv = BUILTIN_ENV,
  source: MarkdownSource | null = null,
): { text: string; spans: Array<[number, number]> } {
  return writeMarkdown(doc, env, source)
}

function writeMarkdown(
  doc: ProseNode,
  env: FormulaEnv,
  source: MarkdownSource | null,
): { text: string; spans: Array<[number, number]> } {
  const current = collectChildren(doc)
  const written = current.map((child) => serializeNode(child, '', env))
  const spans: Array<[number, number]> = []
  if (!source) {
    // `serializeNode`'s own `doc` case, spelled out so each block's span is known.
    let text = ''
    written.forEach((block, k) => {
      if (k > 0) text += '\n\n'
      spans.push([text.length, text.length + block.length])
      text += block
    })
    return { text: text + '\n', spans }
  }
  const original = source.blocks.map((block) =>
    // A block written from the formula environment never matches, so it is
    // always written fresh. `\0` cannot appear in serialized markdown.
    writtenFromEnv(block.node) ? '\0' : serializeNode(block.node, '', env),
  )
  // Pair the blocks still written as they were, in order, so an inserted or
  // deleted block does not stop the ones around it from keeping their text.
  const matched: Array<number | null> = current.map(() => null)
  // Where each block stands in the original, for the text around it: a block
  // still written as it was, or one edited in place — the same kind of block,
  // in a run of edits that replaced as many blocks as it removed. An edited
  // block keeps the blank lines around it, so rewriting one link definition in
  // a run of them does not pull it apart from its neighbours.
  const slot: Array<number | null> = current.map(() => null)
  let a = 0
  let b = 0
  let removedAt = -1
  let removedCount = 0
  for (const part of diffArrays(original, written)) {
    const count = part.count ?? part.value.length
    if (part.added) {
      if (removedCount === count && removedAt + count === a) {
        for (let k = 0; k < count; k++) {
          if (source.blocks[removedAt + k]!.node.type === current[b + k]!.type) slot[b + k] = removedAt + k
        }
      }
      b += count
      removedCount = 0
    } else if (part.removed) {
      removedAt = a
      removedCount = count
      a += count
    } else {
      removedCount = 0
      for (let k = 0; k < count; k++) {
        slot[b] = a
        matched[b++] = a++
      }
    }
  }
  // The text between two blocks: theirs when they are still neighbours. Next to
  // an edited block only when it is blank lines, which any two blocks of the
  // same kinds can be separated by.
  const gapAt = (from: number, ...blocks: number[]): string | null => {
    const gap = source.gaps[from]!
    return blocks.every((k) => matched[k] != null) || /^\s*$/.test(gap) ? gap : null
  }
  const last = source.blocks.length - 1
  let out = ''
  for (let k = 0; k < current.length; k++) {
    const from = slot[k]
    const before = k === 0 ? null : slot[k - 1]
    if (k === 0) out += from === 0 ? (gapAt(0, k) ?? '') : ''
    else out += (from != null && before != null && from === before + 1 ? gapAt(from, k - 1, k) : null) ?? '\n\n'
    const block = matched[k] != null ? source.blocks[matched[k]!]!.source : written[k]!
    spans.push([out.length, out.length + block.length])
    out += block
  }
  const end = current.length - 1
  const tail = slot[end]
  return { text: out + ((tail != null && tail === last ? gapAt(last + 1, end) : null) ?? '\n'), spans }
}

/** Block nodes a leaf lies inside: the ones {@link leafBlockLines} descends into. */
const MDAST_CONTAINERS = new Set(['root', 'list', 'listItem', 'blockquote'])

/**
 * The leaf blocks of `markdown` (paragraphs, headings, code, tables, HTML,
 * definitions…) in document order, as 0-based `[first, last]` line ranges.
 * Lists, list items and quotes are descended into, the same nesting the editor
 * builds (`bullet_list`, `list_item`, `blockquote`). `null` when the parser gave
 * a leaf no position.
 */
export function leafBlockLines(markdown: string): Array<[number, number]> | null {
  const tree = createProcessor().parse(markdown) as MdastNode
  const out: Array<[number, number]> = []
  let positioned = true
  const walk = (node: MdastNode): void => {
    if (MDAST_CONTAINERS.has(node.type)) {
      for (const child of node.children ?? []) walk(child)
      return
    }
    const start = node.position?.start.line
    const end = node.position?.end.line
    if (start == null || end == null) positioned = false
    else out.push([start - 1, end - 1])
  }
  walk(tree)
  return positioned ? out : null
}

export function serializeBlock(node: ProseNode, env: FormulaEnv = BUILTIN_ENV): string {
  return serializeNode(node, '', env)
}

/**
 * Markdown for the content of a selection (`view.state.selection.content()`),
 * so "Copy as Markdown" copies exactly the selected blocks/inlines. The slice's
 * fragment is wrapped in a throwaway doc and serialized with the same path the
 * document itself saves through.
 */
export function sliceMarkdown(
  content: Fragment,
  mdSchema: Schema,
  env: FormulaEnv = BUILTIN_ENV,
): string {
  const doc = mdSchema.nodes.doc.create(null, content)
  return serializeNode(doc, '', env).trim()
}

export function extractBlockMarkdown(
  doc: ProseNode,
  blockOffsets: BlockOffset[],
  blockId: string,
  env: FormulaEnv = BUILTIN_ENV,
): string {
  const offset = blockOffsets.find((o) => o.id === blockId)
  if (!offset) return ''
  const node = doc.resolve(offset.nodePos).node()
  return serializeNode(node, '', env)
}

export function buildBlockOffsets(doc: ProseNode): BlockOffset[] {
  const offsets: BlockOffset[] = []
  let pos = 1
  let counter = 0
  doc.forEach((node) => {
    const globalPos = pos
    offsets.push({
      id: `block-${++counter}`,
      start: 0,
      end: 0,
      nodePos: globalPos,
    })
    pos += node.nodeSize
  })
  return offsets
}
