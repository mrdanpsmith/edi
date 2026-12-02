import { describe, expect, it, beforeEach } from 'vitest'
import { schema } from '../markdown/schema'
import { markdownToProse, proseToMarkdown } from '../markdown/markdown'
import { EditorState, TextSelection } from 'prosemirror-state'
import { GapCursor } from 'prosemirror-gapcursor'
import { EditorView } from 'prosemirror-view'
import { createBlockEditor } from './editor'
import { currentBlockMode, modeFor, toggleSourceMode } from './blocks/block-modes'

/** The position the single block-mode record names, or null. */
function sourcePos(view: EditorView): number | null {
  return currentBlockMode(view.state)?.pos ?? null
}

function createEditor(initialMarkdown: string) {
  const doc = markdownToProse(initialMarkdown, schema)
  const view = new EditorView(document.body, {
    state: EditorState.create({ doc }),
  })
  return view
}

function setMarkdown(view: EditorView, markdown: string) {
  const newDoc = markdownToProse(markdown, view.state.schema)
  view.dispatch(view.state.tr.replaceWith(0, view.state.doc.content.size, newDoc.content))
}

beforeEach(() => {
  document.body.innerHTML = ''
})

describe('editor setMarkdown round-trip', () => {
  it('setMarkdown("") clears the editor', () => {
    const view = createEditor('# Welcome\n\nHello world')
    // Verify content is there
    expect(proseToMarkdown(view.state.doc)).toContain('Welcome')

    // Clear it
    setMarkdown(view, '')
    const result = proseToMarkdown(view.state.doc)
    expect(result.trim()).toBe('')
    view.destroy()
  })

  it('full new-tab flow: set content then set empty', () => {
    const view = createEditor('# Welcome\n\nHello world')
    expect(proseToMarkdown(view.state.doc)).toContain('Welcome')

    // Simulate what addSession does: snapshot, then setMarkdown('')
    setMarkdown(view, '')

    // The editor MUST be empty now
    const afterEmpty = proseToMarkdown(view.state.doc)
    expect(afterEmpty.trim()).toBe('')
    expect(view.state.doc.textContent).toBe('')
    view.destroy()
  })

  it('setMarkdown with new content replaces old content entirely', () => {
    const view = createEditor('# Welcome\n\nHello world')
    setMarkdown(view, '# New Doc\n\nDifferent content')
    const result = proseToMarkdown(view.state.doc)
    expect(result).toContain('New Doc')
    expect(result).not.toContain('Welcome')
    expect(result).not.toContain('Hello world')
    view.destroy()
  })
})

describe('where a fresh document puts the caret', () => {
  const TABLE = '| A | B |\n| --- | --- |\n| 1 | 2 |'

  it('on its first text, past a table it starts with — not on the table', () => {
    // `Selection.atStart` selects a leading atom, so a file opening with a table arrived
    // with the table selected.
    const editor = createBlockEditor(document.body, `${TABLE}\n\nAfter the table.`)
    const { selection } = editor.getView().state
    expect(selection).toBeInstanceOf(TextSelection)
    expect(selection.$from.parent.textContent).toBe('After the table.')
    editor.destroy()
  })

  it('on a gap cursor when the document has no text at all', () => {
    // The reveal of an encrypted table is exactly this document, and so is a file of tables.
    const editor = createBlockEditor(document.body, TABLE)
    expect(editor.getView().state.selection).toBeInstanceOf(GapCursor)
    editor.setMarkdown(`${TABLE}\n\n${TABLE}`)
    expect(editor.getView().state.selection).toBeInstanceOf(GapCursor)
    editor.destroy()
  })
})

describe('source mode is scoped to a single document', () => {
  function firstBlockPos(view: import('prosemirror-view').EditorView): number {
    let pos = -1
    view.state.doc.forEach((_node, offset) => {
      if (pos < 0) pos = offset
    })
    return pos
  }

  it('setMarkdown releases a source-mode block across tabs', () => {
    const editor = createBlockEditor(document.body, '# First\n\nSecond paragraph')
    const view = editor.getView()
    const pos = firstBlockPos(view)

    toggleSourceMode(view, pos)
    expect(sourcePos(view)).toBe(pos)

    // Simulate activating a different tab: the whole document is swapped.
    editor.setMarkdown('# Other doc\n\nMore content')

    // The lock must not leak into the other document.
    expect(sourcePos(view)).toBeNull()

    // And opening the editor in the new document must work again.
    toggleSourceMode(view, pos)
    expect(sourcePos(view)).toBe(pos)
    editor.destroy()
  })

  it('commitSource releases source mode at a tab boundary', () => {
    const editor = createBlockEditor(document.body, '# First\n\nSecond paragraph')
    const view = editor.getView()
    const pos = firstBlockPos(view)

    toggleSourceMode(view, pos)
    expect(sourcePos(view)).toBe(pos)

    expect(editor.commitSource()).toBe(true)
    expect(sourcePos(view)).toBeNull()
    expect(modeFor(view.state, pos)).toBeNull()
    editor.destroy()
  })
})
