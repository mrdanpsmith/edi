import { describe, expect, it } from 'vitest'

import { parseMarkdown, proseToMarkdown, proseToMarkdownWithSpans } from '../markdown/markdown'
import { schema } from '../markdown/schema'
import {
  buildLineMap,
  formatLineReference,
  linesAtPos,
  locateLine,
  parseLineReference,
  textblockLinePos,
  type LineMap,
} from './source-lines'

function mapOf(markdown: string, offset = 0): LineMap {
  const { doc, source } = parseMarkdown(markdown, schema)
  const { text, spans } = proseToMarkdownWithSpans(doc, undefined, source)
  return buildLineMap(doc, text, spans, offset)
}

/** The text of the leaf a line lands in, and the line inside it. */
function landing(map: LineMap, line: number): [string, number] {
  const target = locateLine(map, line)!
  return [target.leaf.node.textContent, target.lineInLeaf]
}

const REVIEW = [
  '# Title', //                1
  '', //                       2
  'First line of a', //        3
  'wrapped paragraph.', //     4
  '', //                       5
  '- one', //                  6
  '- two', //                  7
  '  continued', //            8
  '', //                       9
  '  second paragraph', //     10
  '', //                       11
  '```js', //                  12
  'const a = 1', //            13
  'const b = 2', //            14
  '```', //                    15
  '', //                       16
  '> quoted', //               17
  '', //                       18
  '| a | b |', //              19
  '| - | - |', //              20
  '| 1 | 2 |', //              21
  '',
].join('\n')

describe('the text lines are counted in', () => {
  it('is what a save writes, whether or not the file is kept as written', () => {
    for (const markdown of [REVIEW, '* odd   bullets\n\n\n\nfar   apart\n']) {
      const { doc, source } = parseMarkdown(markdown, schema)
      expect(proseToMarkdownWithSpans(doc, undefined, source).text).toBe(proseToMarkdown(doc, undefined, source))
      expect(proseToMarkdownWithSpans(doc).text).toBe(proseToMarkdown(doc))
    }
  })

  it('records each top-level block where it was written', () => {
    const { doc, source } = parseMarkdown(REVIEW, schema)
    const { text, spans } = proseToMarkdownWithSpans(doc, undefined, source)
    expect(spans.map(([start, end]) => text.slice(start, end).split('\n')[0])).toEqual([
      '# Title',
      'First line of a',
      '- one',
      '```js',
      '> quoted',
      '| a | b |',
    ])
  })
})

describe('locateLine', () => {
  const map = mapOf(REVIEW)

  it('finds the leaf inside lists and quotes, and the line inside it', () => {
    expect(landing(map, 1)).toEqual(['Title', 0])
    expect(landing(map, 4)).toEqual(['First line of a\nwrapped paragraph.', 1])
    expect(landing(map, 7)).toEqual(['two\ncontinued', 0])
    expect(landing(map, 8)).toEqual(['two\ncontinued', 1])
    expect(landing(map, 10)).toEqual(['second paragraph', 0])
    expect(landing(map, 17)).toEqual(['quoted', 0])
  })

  it('gives a blank line to the block after it, and a line past the end to the last', () => {
    expect(landing(map, 2)).toEqual(['First line of a\nwrapped paragraph.', 0])
    expect(landing(map, 9)).toEqual(['second paragraph', 0])
    expect(locateLine(map, 500)!.block.node.type.name).toBe('table')
    expect(locateLine(map, 0)!.leaf.node.textContent).toBe('Title')
  })

  it('counts a code block from its opening fence', () => {
    const target = locateLine(map, 14)!
    expect(target.leaf.node.type.name).toBe('code_block')
    expect(target.lineInLeaf).toBe(2)
  })

  it('places the line in the block for a table', () => {
    const target = locateLine(map, 21)!
    expect(target.block.node.type.name).toBe('table')
    expect(target.lineInBlock).toBe(2)
  })

  it('counts a Mermaid file without the fence only the editor has', () => {
    const fileMap = mapOf('```mermaid\nflowchart LR\n  A --> B\n```\n', 1)
    expect(fileMap.lineCount - fileMap.offset).toBe(3)
    expect(locateLine(fileMap, 2)!.lineInBlock).toBe(2)
  })
})

describe('linesAtPos', () => {
  const map = mapOf(REVIEW)

  function posIn(text: string, line: number): number {
    let found = -1
    const { doc } = parseMarkdown(REVIEW, schema)
    doc.descendants((node, pos) => {
      if (found < 0 && node.isTextblock && node.textContent.startsWith(text)) {
        found = textblockLinePos(node, pos, line)
        return false
      }
      return found < 0
    })
    return found
  }

  it('is the inverse of locateLine in text', () => {
    expect(linesAtPos(map, posIn('First line', 1))).toEqual([4, 4])
    expect(linesAtPos(map, posIn('two', 1))).toEqual([8, 8])
    expect(linesAtPos(map, posIn('quoted', 0))).toEqual([17, 17])
  })

  it('counts lines of code after the fence', () => {
    const code = map.blocks.find((block) => block.node.type.name === 'code_block')!
    // Inside "const b = 2": the second line of the code, the file's line 14.
    expect(linesAtPos(map, code.pos + 1 + 'const a = 1\nconst'.length)).toEqual([14, 14])
  })

  it('covers a whole table, which has no lines of its own to put a caret on', () => {
    const table = map.blocks.find((block) => block.node.type.name === 'table')!
    expect(linesAtPos(map, table.pos)).toEqual([19, 21])
  })
})

describe('references', () => {
  it('reads what agents write', () => {
    expect(parseLineReference('42')).toEqual({ path: null, first: 42, last: 42 })
    expect(parseLineReference('L42')).toEqual({ path: null, first: 42, last: 42 })
    expect(parseLineReference('40-47')).toEqual({ path: null, first: 40, last: 47 })
    expect(parseLineReference('47-40')).toEqual({ path: null, first: 40, last: 47 })
    expect(parseLineReference('line 12')).toEqual({ path: null, first: 12, last: 12 })
    expect(parseLineReference('lines 12 to 14')).toEqual({ path: null, first: 12, last: 14 })
    expect(parseLineReference('docs/format.md:42')).toEqual({ path: 'docs/format.md', first: 42, last: 42 })
    expect(parseLineReference('`docs/format.md:40-47`')).toEqual({ path: 'docs/format.md', first: 40, last: 47 })
    expect(parseLineReference('src/a.md:42:7')).toEqual({ path: 'src/a.md', first: 42, last: 42 })
    expect(parseLineReference('notes.md#L3-L9')).toEqual({ path: 'notes.md', first: 3, last: 9 })
    expect(parseLineReference('C:\\docs\\a.md:5')).toEqual({ path: 'C:\\docs\\a.md', first: 5, last: 5 })
  })

  it('refuses text that names no line', () => {
    for (const text of ['', 'abc', '0', 'docs/format.md', '-3']) expect(parseLineReference(text)).toBeNull()
  })

  it('writes one line or a range', () => {
    expect(formatLineReference('/a/b.md', 4, 4)).toBe('/a/b.md:4')
    expect(formatLineReference('/a/b.md', 9, 4)).toBe('/a/b.md:4-9')
  })
})
