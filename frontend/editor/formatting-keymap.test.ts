import { describe, it, expect, beforeEach } from 'vitest'
import type { EditorView } from 'prosemirror-view'
import { createBlockEditor } from './editor'
import { proseToMarkdown } from '../markdown/markdown'
import { TextSelection } from 'prosemirror-state'
import { dispatchKeydown } from '../tests/support/view-input'

beforeEach(() => {
  document.body.innerHTML = ''
})

function selectText(view: EditorView, needle: string): void {
  const { doc } = view.state
  const text = doc.textContent
  const from = text.indexOf(needle) + 1
  const to = from + needle.length
  const tr = view.state.tr.setSelection(TextSelection.create(doc, from, to))
  view.dispatch(tr)
}

describe('formatting keyboard shortcuts', () => {
  it('toggles bold with Ctrl+B', () => {
    const editor = createBlockEditor(document.body, 'hello world')
    const view = editor.getView()
    selectText(view, 'hello')

    const handled = dispatchKeydown(view, 'b', { ctrlKey: true })
    expect(handled).toBe(true)
    expect(proseToMarkdown(view.state.doc)).toContain('**hello**')
    editor.destroy()
  })

  it('toggles italic with Ctrl+I', () => {
    const editor = createBlockEditor(document.body, 'hello world')
    const view = editor.getView()
    selectText(view, 'hello')

    const handled = dispatchKeydown(view, 'i', { ctrlKey: true })
    expect(handled).toBe(true)
    expect(proseToMarkdown(view.state.doc)).toContain('*hello*')
    editor.destroy()
  })

  it('toggles inline code with Ctrl+Alt+C', () => {
    const editor = createBlockEditor(document.body, 'hello world')
    const view = editor.getView()
    selectText(view, 'hello')

    const handled = dispatchKeydown(view, 'c', { ctrlKey: true, altKey: true })
    expect(handled).toBe(true)
    expect(proseToMarkdown(view.state.doc)).toContain('`hello`')
    editor.destroy()
  })

  it('leaves Ctrl+Alt+C to the browser when only one of its modifiers is held', () => {
    const editor = createBlockEditor(document.body, 'hello world')
    const view = editor.getView()
    selectText(view, 'hello')

    expect(dispatchKeydown(view, 'c', { ctrlKey: true })).toBe(false)
    expect(dispatchKeydown(view, 'c', { altKey: true })).toBe(false)
    expect(proseToMarkdown(view.state.doc).trim()).toBe('hello world')
    editor.destroy()
  })
})
