import { describe, it, expect } from 'vitest'
import { EditorState, TextSelection } from 'prosemirror-state'
import { EditorView } from 'prosemirror-view'
import { DOMParser as ProseMirrorDOMParser } from 'prosemirror-model'
import { schema } from '../markdown/schema'
import { markdownToProse, proseToMarkdown } from '../markdown/markdown'
import { isRawUrl, containsRawUrl, insertPastedText, pasteAsMarkdown, pasteIntoCode } from './paste'

function linkifySerialized(pasted: string): string {
  // Paste at a position strictly inside a paragraph ("abc" text spans 1-3),
  // mirroring how a user's cursor sits within text when they paste.
  const doc = markdownToProse('abc', schema)
  const host = document.createElement('div')
  document.body.appendChild(host)
  const view = new EditorView(host, {
    state: EditorState.create({
      doc,
      selection: new TextSelection(doc.resolve(3)),
    }),
  })
  insertPastedText(view, pasted)
  const out = proseToMarkdown(view.state.doc)
  view.destroy()
  host.remove()
  return out
}

describe('isRawUrl', () => {
  it('recognizes http(s) URLs', () => {
    expect(isRawUrl('https://example.com')).toBe(true)
    expect(isRawUrl('http://example.com/path?q=1')).toBe(true)
  })

  it('recognizes ftp, mailto, and www links', () => {
    expect(isRawUrl('ftp://files.example.com')).toBe(true)
    expect(isRawUrl('mailto:hi@example.com')).toBe(true)
    expect(isRawUrl('www.example.com')).toBe(true)
  })

  it('rejects plain words', () => {
    expect(isRawUrl('example')).toBe(false)
    expect(isRawUrl('hello world')).toBe(false)
  })
})

describe('containsRawUrl', () => {
  it('finds a URL inside mixed text', () => {
    expect(containsRawUrl('see https://example.com now')).toBe(true)
    expect(containsRawUrl('just words')).toBe(false)
  })
})

describe('insertPastedText', () => {
  it('wraps a raw URL in a link', () => {
    expect(linkifySerialized('https://example.com').trim()).toBe(
      'ab[https://example.com](https://example.com)c',
    )
  })

  it('prepends https for a bare www link', () => {
    expect(linkifySerialized('www.example.com').trim()).toBe(
      'ab[www.example.com](https://www.example.com)c',
    )
  })

  it('links only the URL token and keeps surrounding words plain', () => {
    expect(linkifySerialized('see https://example.com now').trim()).toBe(
      'absee [https://example.com](https://example.com) nowc',
    )
  })

  it('splits multi-line pastes into separate paragraphs', () => {
    expect(linkifySerialized('line1\nline2').trim()).toBe('abline1\n\nline2c')
  })

  it('keeps a single-line paste inline in the current paragraph', () => {
    expect(linkifySerialized('XYZ').trim()).toBe('abXYZc')
  })

  it('splits multi-line pastes into paragraphs while linkifying URLs', () => {
    expect(linkifySerialized('first https://example.com\nsecond').trim()).toBe(
      'abfirst [https://example.com](https://example.com)\n\nsecondc',
    )
  })
})

describe('rich-text HTML paste', () => {
  it('converts an <a> element into a link mark via the DOM parser', () => {
    const tmp = document.createElement('div')
    tmp.innerHTML = 'See <a href="https://example.com">link</a> here'
    const pm = ProseMirrorDOMParser.fromSchema(schema).parse(tmp)
    expect(proseToMarkdown(pm)).toBe('See [link](https://example.com) here\n')
  })
})

describe('pasteAsMarkdown', () => {
  function pasteAtStartOf(markdown: string, pasted: string): EditorView {
    const doc = markdownToProse(markdown, schema)
    const host = document.createElement('div')
    document.body.appendChild(host)
    const view = new EditorView(host, {
      state: EditorState.create({ doc, selection: new TextSelection(doc.resolve(1)) }),
    })
    pasteAsMarkdown(view, pasted)
    return view
  }

  it('inserts real markdown structure, not plain text', () => {
    const view = pasteAtStartOf('abc', '# Title\n\n- one\n- two\n\n> quoted')
    const types = view.state.doc.content.content.map((n) => n.type.name)
    expect(types.slice(0, 4)).toEqual(['heading', 'bullet_list', 'blockquote', 'paragraph'])
    expect(view.state.doc.firstChild?.textContent).toBe('Title')
    view.destroy()
  })

  it('parses fenced code blocks', () => {
    const view = pasteAtStartOf('abc', '```\nconst x = 1\n```')
    expect(view.state.doc.firstChild?.type.name).toBe('code_block')
    expect(view.state.doc.firstChild?.textContent).toBe('const x = 1')
    view.destroy()
  })

  it('is a no-op for empty or whitespace-only clipboard text', () => {
    const view = pasteAtStartOf('abc', '   \n ')
    expect(proseToMarkdown(view.state.doc)).toBe('abc\n')
    view.destroy()
  })

  it('returns false for empty input so callers can fall back', async () => {
    const { pasteAsMarkdown } = await import('./paste')
    const doc = markdownToProse('abc', schema)
    const host = document.createElement('div')
    const view = new EditorView(host, { state: EditorState.create({ doc }) })
    expect(pasteAsMarkdown(view, null)).toBe(false)
    expect(pasteAsMarkdown(view, '')).toBe(false)
    view.destroy()
  })
})

describe('paste into a code block', () => {
  // "```\nab\n```": the code block's text "ab" spans 1-3; 2 is between a and b.
  function codeView(): EditorView {
    const doc = markdownToProse('```\nab\n```\n\nafter', schema)
    const host = document.createElement('div')
    document.body.appendChild(host)
    return new EditorView(host, {
      state: EditorState.create({ doc, selection: new TextSelection(doc.resolve(2)) }),
    })
  }

  function blocks(view: EditorView): string[] {
    const out: string[] = []
    view.state.doc.forEach((n) => out.push(`${n.type.name}:${n.textContent}`))
    return out
  }

  it('keeps every line of a plain-text paste inside the block', () => {
    const view = codeView()
    insertPastedText(view, 'one\r\ntwo\nthree')
    expect(blocks(view)).toEqual(['code_block:aone\ntwo\nthreeb', 'paragraph:after'])
    view.destroy()
  })

  it('does not linkify a URL pasted into code', () => {
    const view = codeView()
    insertPastedText(view, 'curl https://example.com\nnext')
    expect(blocks(view)).toEqual(['code_block:acurl https://example.com\nnextb', 'paragraph:after'])
    expect(proseToMarkdown(view.state.doc)).not.toContain('](')
    view.destroy()
  })

  it('pastes markdown literally rather than parsing it', () => {
    const view = codeView()
    expect(pasteAsMarkdown(view, '# not a heading\n- nor a list')).toBe(true)
    expect(blocks(view)).toEqual(['code_block:a# not a heading\n- nor a listb', 'paragraph:after'])
    view.destroy()
  })

  it('leaves a paste outside code to the normal routes', () => {
    const doc = markdownToProse('abc', schema)
    const view = new EditorView(document.createElement('div'), {
      state: EditorState.create({ doc, selection: new TextSelection(doc.resolve(2)) }),
    })
    expect(pasteIntoCode(view, 'x\ny')).toBe(false)
    expect(proseToMarkdown(view.state.doc)).toBe('abc\n')
    view.destroy()
  })
})

describe('pasteAsMarkdown undo', () => {
  it('a single undo restores the pre-paste document', async () => {
    const { history, undo } = await import('prosemirror-history')
    const doc = markdownToProse('abc', schema)
    const host = document.createElement('div')
    document.body.appendChild(host)
    const view = new EditorView(host, {
      state: EditorState.create({ doc, plugins: [history()], selection: new TextSelection(doc.resolve(1)) }),
    })
    pasteAsMarkdown(view, '# Title\n\n- one\n- two')
    expect(proseToMarkdown(view.state.doc)).toContain('# Title')
    undo(view.state, view.dispatch)
    expect(proseToMarkdown(view.state.doc)).toBe('abc\n')
    view.destroy()
    host.remove()
  })
})
