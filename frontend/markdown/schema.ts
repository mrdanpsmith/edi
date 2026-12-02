import { Schema } from 'prosemirror-model'
import type { SchemaSpec } from 'prosemirror-model'
import { domTableToPipes, richTableDom } from '../spreadsheet/pipe-table'
import { isScriptUrl } from '../editor/link-security'

export function headingSlug(text: string): string | undefined {
  const id = text
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
  return id === '' ? undefined : id
}

/**
 * What a raw code block holds — markdown the editor keeps as written — named for
 * its badge the way a fenced block's badge names its language.
 */
export function rawBlockLabel(markdown: string): string {
  if (/^---[ \t]*\n/.test(markdown)) return 'Front matter'
  if (/^ {0,3}\[\^[^\]\n]+\]:/.test(markdown)) return 'Footnote'
  if (/^ {0,3}\[[^\]\n]+\]:/.test(markdown)) return 'Link definition'
  if (/^ {0,3}</.test(markdown)) return 'HTML'
  return 'Markdown'
}

/** The grammar a raw code block is highlighted with, from what it holds. */
export function rawBlockLanguage(markdown: string): string {
  const label = rawBlockLabel(markdown)
  if (label === 'Front matter') return 'yaml'
  if (label === 'HTML') return 'html'
  return 'markdown'
}

const nodes: SchemaSpec['nodes'] = {
  doc: {
    content: 'block+',
  },

  paragraph: {
    group: 'block',
    content: 'inline*',
    parseDOM: [{ tag: 'p' }],
    toDOM() {
      return ['p', 0]
    },
  },

  heading: {
    group: 'block',
    content: 'inline*',
    attrs: { level: { default: 1 }, id: { default: null } },
    parseDOM: [
      { tag: 'h1', getAttrs: (dom: HTMLElement) => ({ level: 1, id: dom.getAttribute('id') }) },
      { tag: 'h2', getAttrs: (dom: HTMLElement) => ({ level: 2, id: dom.getAttribute('id') }) },
      { tag: 'h3', getAttrs: (dom: HTMLElement) => ({ level: 3, id: dom.getAttribute('id') }) },
      { tag: 'h4', getAttrs: (dom: HTMLElement) => ({ level: 4, id: dom.getAttribute('id') }) },
      { tag: 'h5', getAttrs: (dom: HTMLElement) => ({ level: 5, id: dom.getAttribute('id') }) },
      { tag: 'h6', getAttrs: (dom: HTMLElement) => ({ level: 6, id: dom.getAttribute('id') }) },
    ],
    toDOM(node) {
      const level = node.attrs.level as number
      const text = node.textContent
      let id: string | undefined | null = node.attrs.id as string | null
      if (!id && text) id = headingSlug(text)
      return id ? [`h${level}`, { id }, 0] : [`h${level}`, 0]
    },
  },

  blockquote: {
    group: 'block',
    content: 'block+',
    parseDOM: [{ tag: 'blockquote' }],
    toDOM() {
      return ['blockquote', 0]
    },
  },

  bullet_list: {
    group: 'block',
    content: 'list_item+',
    parseDOM: [{ tag: 'ul' }],
    toDOM() {
      return ['ul', 0]
    },
  },

  ordered_list: {
    group: 'block',
    content: 'list_item+',
    attrs: { order: { default: 1 } },
    parseDOM: [{
      tag: 'ol',
      getAttrs(dom: HTMLElement) {
        const start = dom.getAttribute('start')
        return { order: start ? Number(start) : 1 }
      },
    }],
    toDOM(node) {
      const order = node.attrs.order as number
      return order === 1 ? ['ol', 0] : ['ol', { start: order }, 0]
    },
  },

  list_item: {
    content: 'block+',
    attrs: { checked: { default: null } },
    parseDOM: [{
      tag: 'li',
      getAttrs(dom: HTMLElement) {
        const checked = dom.getAttribute('data-checked')
        return { checked: checked !== null ? checked === 'true' : null }
      },
    }],
    toDOM(node) {
      const checked = node.attrs.checked as boolean | null
      if (checked !== null) {
        return [
          'li', { 'data-checked': String(checked) },
          ['input', { type: 'checkbox', 'data-task-check': '', ...(checked ? { checked: true } : {}) }],
          ['div', 0],
        ]
      }
      return ['li', 0]
    },
  },

  code_block: {
    group: 'block',
    content: 'text*',
    marks: '',
    code: true,
    // A gap cursor may sit beside a code block, as beside a table or a diagram, so a
    // press below one that ends the document has a caret to give that inserts nothing
    // (`attachScrollerCaretFallback` in `editor.ts`). prosemirror-gapcursor reads it.
    createGapCursor: true,
    // `meta` is the rest of the fence's info string (` ```js title="a.js" `).
    //
    // `raw` marks markdown the editor has no model for (an HTML block, front
    // matter, a link or footnote definition): it is shown and edited as a code
    // block, and written back as its text with no fences (`rawCodeBlock`).
    attrs: { language: { default: '' }, meta: { default: '' }, raw: { default: false } },
    parseDOM: [{
      tag: 'pre',
      preserveWhitespace: 'full',
      getAttrs(dom: HTMLElement) {
        const code = dom.querySelector('code')
        const lang = code?.className?.match(/language-(\S+)/)?.[1] ?? ''
        return { language: lang, raw: dom.hasAttribute('data-raw') }
      },
    }, {
      // The clipboard form older builds wrote for raw markdown.
      tag: '[data-source-block]',
      preserveWhitespace: 'full',
      getAttrs(dom: HTMLElement) {
        return { language: rawBlockLanguage(dom.textContent ?? ''), raw: true }
      },
    }],
    toDOM(node) {
      const lang = node.attrs.language as string
      // Confluence reads a pasted block's language from `pre[data-language]`.
      const attrs: Record<string, string> = lang ? { 'data-language': lang } : {}
      if (node.attrs.raw === true) attrs['data-raw'] = ''
      return ['pre', attrs, ['code', { class: lang ? `language-${lang}` : '' }, 0]]
    },
  },

  horizontal_rule: {
    group: 'block',
    atom: true,
    parseDOM: [{ tag: 'hr' }],
    toDOM() {
      return ['hr']
    },
  },

  table: {
    group: 'block',
    marks: '',
    code: true,
    atom: true,
    attrs: { value: { default: '' }, _resolved: { default: false } },
    parseDOM: [
      {
        tag: 'div[data-edi-table]',
        getAttrs(dom: HTMLElement) {
          // toDOM used to write the raw pipe-table text into the element
          // (mermaid pattern), so a copy/paste round trip preserved the cell
          // markup. Kept for clipboards written by older builds.
          return { value: dom.textContent ?? '' }
        },
      },
      {
        tag: 'table',
        getAttrs(dom: HTMLElement) {
          // **This app's own copies ride an attribute.** `toDOM` leaves the raw
          // pipe-table value (formulas, cell markup, quoted pipes) on
          // `data-edi-table`, so a copy/paste round trip inside the editor puts
          // the very same `value` back; a table copied from *anything else*
          // (Confluence, a web page, Excel) has no such attribute, and its
          // rendered cells are what is read.
          const carried = (dom as HTMLTableElement).getAttribute('data-edi-table')
          return { value: carried !== null ? carried : domTableToPipes(dom as HTMLTableElement) }
        },
      },
    ],
    toDOM(node) {
      // The table *outside* this editor is a real grid, not its markdown:
      // Confluence, Docs and Word render cells, not pipe rows. The raw value
      // rides the attribute at parse time (above). `richTableDom`'s docstring
      // is the whole story.
      return { dom: richTableDom(node.attrs.value as string) }
    },
  },

  hard_break: {
    inline: true,
    group: 'inline',
    atom: true,
    parseDOM: [{ tag: 'br' }],
    toDOM() {
      return ['br']
    },
  },

  image: {
    group: 'inline',
    inline: true,
    atom: true,
    // `reference` as on a link: set on an image read from a reference
    // (`![alt][label]`, …), so it is written back in that form while `src`
    // still matches its definition.
    attrs: {
      src: { default: '' },
      alt: { default: '' },
      title: { default: null },
      reference: { default: null },
    },
    parseDOM: [{
      tag: 'img',
      getAttrs(dom: HTMLElement) {
        return {
          src: dom.getAttribute('src') ?? '',
          alt: dom.getAttribute('alt') ?? '',
          title: dom.getAttribute('title'),
        }
      },
    }],
    toDOM(node) {
      const attrs: Record<string, string> = { src: node.attrs.src as string, alt: node.attrs.alt as string }
      if (node.attrs.title) attrs.title = node.attrs.title as string
      return ['img', attrs]
    },
  },

  // Inline markdown the editor has no model for (inline HTML, a footnote
  // reference), kept byte-for-byte so a save never drops it.
  inline_source: {
    inline: true,
    atom: true,
    group: 'inline',
    attrs: {
      markdown: { default: '' },
    },
    parseDOM: [{
      tag: 'span[data-inline-source]',
      getAttrs(dom: HTMLElement) {
        return { markdown: dom.textContent ?? '' }
      },
    }],
    toDOM(node) {
      return ['span', { 'data-inline-source': '', class: 'inline-source' }, node.attrs.markdown as string]
    },
  },

  masked_field: {
    inline: true,
    atom: true,
    group: 'inline',
    attrs: {
      content: { default: '' },
      label: { default: '' },
    },
    parseDOM: [{
      tag: 'span[data-masked-field]',
      getAttrs(dom: HTMLElement) {
        return {
          content: dom.getAttribute('data-content') ?? '',
          label: dom.getAttribute('data-label') ?? '',
        }
      },
    }],
    toDOM(node) {
      const label = node.attrs.label as string
      const text = label ? `•••••••••••• (${label})` : '••••••••••••'
      return ['span', {
        'data-masked-field': 'true',
        'data-content': node.attrs.content as string,
        'data-label': label,
      }, text]
    },
  },

  mermaid_block: {
    group: 'block',
    marks: '',
    code: true,
    atom: true,
    attrs: { value: { default: '' } },
    parseDOM: [{
      tag: '[data-mermaid-block]',
      getAttrs(dom: HTMLElement) {
        return { value: dom.getAttribute('data-mermaid-source') ?? dom.textContent ?? '' }
      },
    }],
    toDOM(node) {
      return ['div', { 'data-mermaid-block': '', style: 'white-space:pre' }, node.attrs.value as string]
    },
  },

  encrypted_block: {
    group: 'block',
    marks: '',
    code: true,
    atom: true,
    attrs: {
      type: { default: '' },
      label: { default: '' },
      content: { default: '' },
    },
    parseDOM: [{
      tag: '[data-encrypted-block]',
      getAttrs(dom: HTMLElement) {
        return {
          type: dom.getAttribute('data-type') ?? '',
          label: dom.getAttribute('data-label') ?? '',
          content: dom.querySelector('pre')?.textContent ?? '',
        }
      },
    }],
    toDOM(node) {
      return ['div', {
        'data-encrypted-block': 'true',
        'data-type': node.attrs.type as string,
        'data-label': node.attrs.label as string,
      }, ['pre', { style: 'white-space:pre-wrap' }, node.attrs.content as string]]
    },
  },

  text: {
    inline: true,
    group: 'inline',
  },
}

const marks: SchemaSpec['marks'] = {
  strong: {
    parseDOM: [{ tag: 'strong' }],
    toDOM() {
      return ['strong', 0]
    },
  },

  em: {
    parseDOM: [{ tag: 'em' }],
    toDOM() {
      return ['em', 0]
    },
  },

  code: {
    // `raw` marks inline HTML the editor has no model for (`<a href="…">link</a>`):
    // shown and edited as inline code, written back as its text with no backticks.
    // The inline counterpart of a raw code block.
    attrs: { raw: { default: false } },
    parseDOM: [{
      tag: 'code',
      getAttrs(dom: HTMLElement) {
        return { raw: dom.hasAttribute('data-raw') }
      },
    }],
    toDOM(mark) {
      return mark.attrs.raw === true ? ['code', { 'data-raw': '' }, 0] : ['code', 0]
    },
  },

  strikethrough: {
    parseDOM: [{ tag: 'del' }],
    toDOM() {
      return ['del', 0]
    },
  },

  link: {
    // `reference` is set on a link read from a reference (`[text][label]`,
    // `[label][]`, `[label]`): { type, label, url } with the url its definition
    // gave. The serializer writes the reference form back while href still
    // matches, so a file's definitions keep being the links' targets.
    attrs: { href: { default: '' }, title: { default: null }, reference: { default: null } },
    parseDOM: [
      {
        tag: 'a',
        getAttrs(dom: HTMLElement) {
          const href = dom.getAttribute('href') ?? ''
          // toDOM always writes title = href for the hover tooltip; ignore
          // that synthetic value so a copy/paste round trip never bakes a
          // spurious `title="<url>"` into the mark (and thus saved Markdown).
          const title = dom.getAttribute('title')
          return { href, title: title && title !== href ? title : null }
        },
      },
    ],
    toDOM(mark) {
      const href = mark.attrs.href as string
      const attrs: Record<string, string> = {
        // Native browser tooltip on hover: show the real destination.
        title: href,
      }
      // Every HTML copy of the document is built from this, Export and Copy
      // included, and a browser follows a `javascript:` href on a click.
      if (!isScriptUrl(href)) attrs['href'] = href
      return ['a', attrs, 0]
    },
  },

  highlight: {
    parseDOM: [{ tag: 'mark' }],
    toDOM() {
      return ['mark', 0]
    },
  },

  sub: {
    parseDOM: [{ tag: 'sub' }],
    toDOM() {
      return ['sub', 0]
    },
  },

  sup: {
    parseDOM: [{ tag: 'sup' }],
    toDOM() {
      return ['sup', 0]
    },
  },
}

export const schema = new Schema({ nodes, marks } as SchemaSpec)
