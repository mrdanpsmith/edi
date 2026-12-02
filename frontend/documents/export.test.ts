import { describe, expect, it } from 'vitest'
import { Node as ProseNode } from 'prosemirror-model'
import { buildExportHtml, serializeDocToHtml } from './export'
import { markdownToProse } from '../markdown/markdown'
import { schema } from '../markdown/schema'

function docFrom(md: string): ProseNode {
  return markdownToProse(md, schema)
}

describe('buildExportHtml', () => {
  it('builds a standalone document with escaped title', () => {
    const html = buildExportHtml('Notes & Stuff', '<div class="md-preview"><h1>Hi</h1></div>')
    expect(html).toContain('<!DOCTYPE html>')
    expect(html).toContain('<title>Notes &amp; Stuff</title>')
    expect(html).toContain('<meta charset="UTF-8" />')
  })

  it('embeds a self-contained stylesheet', () => {
    const html = buildExportHtml('T', '<div class="md-preview"></div>')
    expect(html).toContain('<style>')
    expect(html).toContain('prefers-color-scheme: dark')
    expect(html).toContain('.md-preview')
    expect(html).toContain('overflow-wrap: break-word')
  })

  it('includes the rendered body verbatim', () => {
    const body = '<div class="md-preview"><table><td>42</td></table></div>'
    const html = buildExportHtml('T', body)
    expect(html).toContain(body)
    expect(html).toMatch(/<body>\n<div/)
  })

  it('loads mermaid from CDN when a diagram still needs client-side rendering', () => {
    const html = buildExportHtml('T', '<div class="md-preview"><div class="mermaid">graph TD</div></div>')
    expect(html).toContain('cdn.jsdelivr.net/npm/mermaid@11')
    expect(html).toContain('mermaid.initialize')
    expect(html).toContain('startOnLoad:false')
    expect(html).toContain('mermaid.run')
  })

  it('omits the mermaid runtime when every diagram is a PNG snapshot', () => {
    const html = buildExportHtml('T', '<div class="md-preview"><figure class="mermaid-figure"></figure></div>')
    expect(html).not.toContain('cdn.jsdelivr.net')
    expect(html).not.toContain('mermaid.run')
  })

  it('runs mermaid after the body is parsed so diagrams are found', () => {
    const body = '<div class="md-preview"><div class="mermaid">graph TD</div></div>'
    const html = buildExportHtml('T', body)
    expect(html.indexOf('<script src="https://cdn.jsdelivr.net')).toBeGreaterThan(html.indexOf('<body>'))
    expect(html.indexOf('mermaid.run')).toBeGreaterThan(body.length)
  })

  it('styles task list items beside their checkbox without a bullet', () => {
    const html = buildExportHtml('T', '')
    expect(html).toContain('.md-preview li[data-checked]')
    expect(html).toContain('list-style: none')
    expect(html).toContain('display: flex')
    expect(html).toContain('align-items: baseline')
  })

  it('prints in the light palette with pen-sized checkboxes', () => {
    const html = buildExportHtml('T', '')
    // The dark palette is screen-only, so paper never inherits it.
    expect(html).toContain('@media screen and (prefers-color-scheme: dark)')
    expect(html).not.toMatch(/@media \(prefers-color-scheme: dark\)/)
    const print = html.slice(html.indexOf('@media print'))
    expect(print).toContain('width: max(1.3em, 5mm)')
    expect(print).toContain('border: 1.5px solid #000')
    expect(print).toContain(":checked")
  })

  it('does not set loose security level', () => {
    const html = buildExportHtml('T', '')
    expect(html).not.toContain('securityLevel')
  })
})

describe('serializeDocToHtml', () => {
  it('wraps content in a md-preview div', () => {
    const html = serializeDocToHtml(docFrom('hello'))
    expect(html).toMatch(/^<div class="md-preview">/)
    expect(html).toContain('hello')
  })

  it('renders headings', () => {
    const html = serializeDocToHtml(docFrom('# Hello\n## World'))
    expect(html).toContain('<h1>Hello</h1>')
    expect(html).toContain('<h2>World</h2>')
  })

  it('renders bold text', () => {
    const html = serializeDocToHtml(docFrom('**bold**'))
    expect(html).toContain('<strong>bold</strong>')
  })

  it('renders code blocks with language class', () => {
    const html = serializeDocToHtml(docFrom('```js\nconst x = 1\n```'))
    expect(html).toContain('<pre data-language="js">')
    expect(html).toContain('language-js')
    expect(html).toContain('const x = 1')
  })

  it('renders inline code', () => {
    const html = serializeDocToHtml(docFrom('use `console.log`'))
    expect(html).toContain('<code>console.log</code>')
  })

  it('renders blockquotes', () => {
    const html = serializeDocToHtml(docFrom('> quoted text'))
    expect(html).toContain('<blockquote>')
    expect(html).toContain('quoted text')
  })

  it('renders horizontal rules', () => {
    const html = serializeDocToHtml(docFrom('---'))
    expect(html).toContain('<hr>')
  })

  it('renders bullet lists', () => {
    const html = serializeDocToHtml(docFrom('- one\n- two'))
    expect(html).toContain('<ul>')
    expect(html).toContain('<li>')
    expect(html).toContain('one')
    expect(html).toContain('two')
  })

  it('renders ordered lists', () => {
    const html = serializeDocToHtml(docFrom('1. first\n2. second'))
    expect(html).toContain('<ol>')
    expect(html).toContain('<li>')
    expect(html).toContain('first')
  })

  it('renders task list items with data-checked attribute', () => {
    const html = serializeDocToHtml(docFrom('- [x] done\n- [ ] todo'))
    expect(html).toContain('data-checked="true"')
    expect(html).toContain('data-checked="false"')
    expect(html).toContain('done')
    expect(html).toContain('todo')
  })

  it('renders task list checkboxes disabled but with checked state preserved', () => {
    const html = serializeDocToHtml(docFrom('- [x] done\n- [ ] todo'))
    const inputs = html.match(/<input[^>]*data-task-check[^>]*>/g) ?? []
    expect(inputs).toHaveLength(2)
    for (const input of inputs) {
      expect(input).toContain('disabled="true"')
    }
    expect(inputs[0]).toContain('checked="true"')
    expect(inputs[1]).not.toContain('checked=')
  })

  it('renders tables', () => {
    const html = serializeDocToHtml(docFrom('| A | B |\n| --- | --- |\n| 1 | 2 |'))
    // The schema's own `toDOM` draws the export table (`richTableDom`), and the
    // raw pipe value rides its `data-edi-table` attribute.
    expect(html).toContain('<table data-edi-table=')
    expect(html).toContain('<th>A</th>')
    expect(html).toContain('<td>1</td>')
    expect(html).toContain('<td>2</td>')
  })

  it('renders inline formatting inside table cells instead of escaping it', () => {
    const doc = schema.node('doc', {}, [
      schema.node('table', {
        value:
          '| Name | Notes |\n| --- | --- |\n' +
          '| **bold** | *italic* |\n' +
          '| ~~strike~~ | `code` |\n' +
          '| [link](https://example.com) | !masked[c1]{label="PIN"} |',
      }),
    ])
    const html = serializeDocToHtml(doc)
    expect(html).toContain('<strong>bold</strong>')
    expect(html).toContain('<em>italic</em>')
    expect(html).toContain('<del>strike</del>')
    expect(html).toContain('<code>code</code>')
    expect(html).toContain('<a href="https://example.com">link</a>')
    expect(html).toContain('class="masked-field"')
    expect(html).not.toContain('&lt;strong&gt;')
    expect(html).not.toContain('&lt;em&gt;')
    const links = (html.match(/<a/g) ?? []).length
    expect(links).toBeGreaterThanOrEqual(1)
  })

  it('renders combined inline marks inside table cells', () => {
    const doc = schema.node('doc', {}, [
      schema.node('table', {
        value:
          '| A |\n| --- |\n' +
          '| ***bold italic*** |\n' +
          '| **bold `code`** |\n' +
          '| ~~strike **bold**~~ |',
      }),
    ])
    const html = serializeDocToHtml(doc)
    expect(html).toContain('<strong><em>bold italic</em></strong>')
    expect(html).toContain('<strong><code>code</code></strong>')
    expect(html).toContain('<del>strike </del><strong><del>bold</del></strong>')
    expect(html).not.toContain('<em>bold <strong>') // no mangled delimiter leaks
  })

  it('renders highlight, subscript, and superscript inside table cells', () => {
    const doc = schema.node('doc', {}, [
      schema.node('table', {
        value:
          '| A |\n| --- |\n' +
          '| ==mark== |\n' +
          '| H~2~O |\n' +
          '| x^2^ |',
      }),
    ])
    const html = serializeDocToHtml(doc)
    expect(html).toContain('<mark>mark</mark>')
    expect(html).toContain('H<sub>2</sub>O')
    expect(html).toContain('x<sup>2</sup>')
    expect(html).not.toContain('&lt;mark&gt;')
  })

  it('renders inline formatting in table header cells', () => {
    const doc = schema.node('doc', {}, [
      schema.node('table', { value: '| **Q1** | ~~2026~~ |\n| --- | --- |\n| 1 | 2 |' }),
    ])
    const html = serializeDocToHtml(doc)
    expect(html).toContain('<th><strong>Q1</strong></th>')
    expect(html).toContain('<th><del>2026</del></th>')
  })

  it('falls back to div.mermaid when no PNG snapshot is available', () => {
    const html = serializeDocToHtml(docFrom('```mermaid\ngraph TD\n  A-->B\n```'))
    expect(html).toContain('<div class="mermaid">')
    expect(html).toContain('graph TD')
    expect(html).not.toMatch(/<pre/)
  })

  it('renders a mermaid block as a PNG snapshot with collapsible source', () => {
    const source = 'graph TD\n  A-->B'
    const html = serializeDocToHtml(
      docFrom(`\`\`\`mermaid\n${source}\n\`\`\``),
      undefined,
      new Map([[source, { data: 'iVBORw0KGgo=', width: 800, height: 450 }]]),
    )
    expect(html).toContain('<figure class="mermaid-figure">')
    expect(html).toContain('src="data:image/png;base64,iVBORw0KGgo="')
    expect(html).toContain('width="800"')
    expect(html).toContain('height="450"')
    expect(html).toContain('<details class="mermaid-source">')
    expect(html).toContain('<summary>Mermaid source</summary>')
    expect(html).toContain('<pre><code class="language-mermaid">graph TD\n  A--&gt;B</code></pre>')
    expect(html).not.toContain('<div class="mermaid">')
  })

  it('escapes mermaid source in the collapsible code block', () => {
    const source = 'graph TD\n  A["<script>"]'
    const html = serializeDocToHtml(
      docFrom(`\`\`\`mermaid\n${source}\n\`\`\``),
      undefined,
      new Map([[source, { data: 'png', width: 1, height: 1 }]]),
    )
    expect(html).toContain('&lt;script&gt;')
    expect(html).not.toContain('<script>')
  })

  it('renders code blocks as pre/code', () => {
    const html = serializeDocToHtml(docFrom('```python\nprint("hi")\n```'))
    expect(html).toContain('<pre data-language="python">')
    expect(html).toContain('<code')
    expect(html).toContain('print')
  })

  it('renders a runnable code block with its shebang on the first content line', () => {
    const doc = schema.node('doc', {}, [
      schema.node('code_block', {}, [schema.text('#!/bin/bash\necho hello')]),
    ])
    const html = serializeDocToHtml(doc)
    expect(html).toContain('#!/bin/bash')
    expect(html).toContain('echo hello')
    const occurrences = (html.match(/#!\/bin\/bash/g) ?? []).length
    expect(occurrences).toBe(1)
  })

  it('renders a runnable code block as a single pre/code', () => {
    const doc = schema.node('doc', {}, [
      schema.node('code_block', {}, [schema.text('#!/bin/bash\necho hello')]),
    ])
    const html = serializeDocToHtml(doc)
    expect(html).toMatch(/<pre[^>]*><code/)
    expect(html).toContain('#!/bin/bash\necho hello')
  })

  it('computes spreadsheet formulas instead of showing raw text', () => {
    const doc = schema.node('doc', {}, [
      schema.node('table', {
        value: '| A | B |\n| --- | --- |\n| 10 | 20 |\n| =SUM(A2:B2) | =B2-A2 |',
      }),
    ])
    const html = serializeDocToHtml(doc)
    expect(html).toContain('>30<')
    expect(html).toContain('>10<')
    expect(html).toContain('>20<')
    expect(html).not.toContain('>SUM(A2:B2)<')
    expect(html).not.toContain('>B2-A2<')
  })

  it('writes no script link into the exported page, in text or in a table', () => {
    const md =
      '[click](javascript:alert(1)) and <javascript:alert(2)> and [ok](https://example.com)\n\n' +
      '| a |\n| --- |\n| [c](JavaScript:alert(4)) |\n'
    const div = document.createElement('div')
    div.innerHTML = serializeDocToHtml(docFrom(md))
    const hrefs = [...div.querySelectorAll('a')].map((a) => a.getAttribute('href'))
    expect(hrefs.filter((href) => href !== null)).toEqual(['https://example.com'])
    expect(div.textContent).toContain('click')
    expect(div.querySelector('td a')?.textContent).toBe('c')
  })
})
