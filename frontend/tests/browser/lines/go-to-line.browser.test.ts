// Go to Line and Copy Line Reference (docs/line-numbers.md), with the real
// dialog, real keys, real CodeMirror and the real source mode.
//
// `frontend/lines/source-lines.test.ts` covers the line arithmetic. These check where the
// caret and the focus actually end up, and that going to a line and copying
// its reference give back the same line.

import { EditorView as CMEditorView } from '@codemirror/view'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { bootApp, settle, waitFor, type BootedApp } from '../../support/app'
import { MOD, caretAfter, contextMenuItem, press, type } from '../../support/edit-helpers'
import { BLOCK_MODE_SOURCE_CLASS } from '../../../editor/blocks/block-modes'
import { LINE_FLASH_CLASS } from '../../../lines/flash'
import { getActive } from '../../../app/state'

const PATH = '/docs/review.md'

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
  '```js', //                  10
  'const a = 1', //            11
  'const b = 2', //            12
  'const c = 3', //            13
  '```', //                    14
  '', //                       15
  '```mermaid', //             16
  'flowchart LR', //           17
  '  A --> B', //              18
  '```', //                    19
  '', //                       20
  '| a | b |', //              21
  '| - | - |', //              22
  '| 1 | 2 |', //              23
  '', //                       24
  'Last words.', //            25
  '',
].join('\n')

let app: BootedApp

beforeEach(async () => {
  app = bootApp()
  app.bridge.answer('readTextFile', () => REVIEW)
  app.menu('openRecent', PATH)
  await waitFor(() => document.querySelector<HTMLElement>('#app')!.dataset.view === 'editor')
  await settle()
})

afterEach(() => app.dispose())

const dialog = (): HTMLElement | null => document.querySelector<HTMLElement>('.edi-dialog')
const field = (): HTMLInputElement => dialog()!.querySelector<HTMLInputElement>('.edi-dialog-input')!

async function goTo(text: string): Promise<void> {
  app.menu('goToLine')
  await waitFor(() => dialog() !== null, { message: 'Go to line dialog' })
  await waitFor(() => document.activeElement === field(), { message: 'dialog focus' })
  await type(text)
  await press('Enter')
}

/** The text of the line the caret is on: the DOM selection's, wherever it is. */
function caretLineText(): string {
  const selection = document.getSelection()!
  const node = selection.focusNode!
  const text = node.textContent ?? ''
  const offset = node.nodeType === Node.TEXT_NODE ? selection.focusOffset : 0
  const start = text.lastIndexOf('\n', offset - 1) + 1
  const end = text.indexOf('\n', offset)
  return text.slice(start, end < 0 ? undefined : end)
}

function focusedCodeMirror(): CMEditorView | null {
  const host = document.activeElement?.closest<HTMLElement>('.cm-editor')
  return host ? CMEditorView.findFromDOM(host) : null
}

async function copiedReference(): Promise<string> {
  const before = app.bridge.callsTo('copyText').length
  app.menu('copyLineReference')
  await waitFor(() => app.bridge.callsTo('copyText').length > before, { message: 'copyText' })
  return String(app.bridge.callsTo('copyText').at(-1)!.payload.text)
}

describe('Go to Line', () => {
  it('puts the caret on the line of a wrapped paragraph, and highlights it', async () => {
    await goTo('4')
    expect(document.activeElement).toBe(app.editor)
    expect(caretLineText()).toBe('wrapped paragraph.')
    const flashed = app.editor.querySelector(`.${LINE_FLASH_CLASS}`)
    expect(flashed?.textContent).toContain('First line of a')
  })

  it('finds a line inside a list item', async () => {
    await goTo('8')
    expect(caretLineText()).toBe('continued')
  })

  it('takes a pasted reference to this file', async () => {
    await goTo('`docs/review.md:25`')
    expect(caretLineText()).toBe('Last words.')
  })

  it('puts the caret on the line in a code block, and selects a range', async () => {
    await goTo('12')
    let cm = focusedCodeMirror()!
    expect(cm).not.toBeNull()
    expect(cm.state.doc.lineAt(cm.state.selection.main.head).text).toBe('const b = 2')

    await goTo('11-13')
    cm = focusedCodeMirror()!
    const { from, to } = cm.state.selection.main
    expect(cm.state.sliceDoc(from, to)).toBe('const a = 1\nconst b = 2\nconst c = 3')
  })

  it('opens a diagram in its source form on the line', async () => {
    await goTo('18')
    const cm = focusedCodeMirror()!
    expect(cm).not.toBeNull()
    expect(cm.dom.closest(`.${BLOCK_MODE_SOURCE_CLASS}`)).not.toBeNull()
    expect(cm.state.doc.lineAt(cm.state.selection.main.head).text).toBe('  A --> B')
  })

  it('opens a table in its source form on the row', async () => {
    await goTo('23')
    const cm = focusedCodeMirror()!
    expect(cm).not.toBeNull()
    expect(cm.state.doc.lineAt(cm.state.selection.main.head).text.replace(/\s+/g, '')).toBe('|1|2|')
  })

  it('leaves the file clean after visiting a diagram and a table in their source forms', async () => {
    const before = app.doc()
    await goTo('18')
    await goTo('23')
    await goTo('25')
    expect(document.querySelector(`.${BLOCK_MODE_SOURCE_CLASS}`)).toBeNull()
    expect(getActive()!.dirty).toBe(false)
    expect(app.doc().eq(before)).toBe(true)
  })

  it('refuses a reference to another file and stays open', async () => {
    await goTo('other.md:3')
    expect(dialog()).not.toBeNull()
    expect(dialog()!.querySelector('.edi-dialog-error')!.textContent).toBe(
      'That reference is to other.md, and this document is review.md.',
    )
    await press('Escape')
    expect(dialog()).toBeNull()
  })

  it('opens on the caret’s reference, selected', async () => {
    await caretAfter(app, 'wrapped')
    app.menu('goToLine')
    await waitFor(() => dialog() !== null)
    expect(field().value).toBe(`${PATH}:4`)
    expect([field().selectionStart, field().selectionEnd]).toEqual([0, field().value.length])
    await press('Escape')
  })

  it('opens on Mod+L and Ctrl+G, even inside a code block, where CodeMirror would select the line', async () => {
    await goTo('12')
    const cm = focusedCodeMirror()!
    const before = cm.state.selection.main
    await press('l', MOD)
    await waitFor(() => dialog() !== null, { message: 'Mod+L' })
    expect(field().value).toBe(`${PATH}:12`)
    await press('Escape')
    expect(focusedCodeMirror()).toBe(cm)
    expect(cm.state.selection.main.eq(before)).toBe(true)

    await press('g', 'Control')
    await waitFor(() => dialog() !== null, { message: 'Ctrl+G' })
    await press('Escape')
  })
})

describe('Copy Line Reference', () => {
  it('copies the path and the caret’s line', async () => {
    await caretAfter(app, 'continued')
    expect(await copiedReference()).toBe(`${PATH}:8`)
  })

  it('copies a range for lines selected in a code block', async () => {
    await goTo('11-12')
    expect(await copiedReference()).toBe(`${PATH}:11-12`)
  })

  it('copies the right-clicked line from the context menu', async () => {
    const paragraph = [...app.editor.querySelectorAll('p')].find((p) => p.textContent === 'Last words.')!
    const before = app.bridge.callsTo('copyText').length
    await contextMenuItem(paragraph, 'Copy Line Reference')
    await waitFor(() => app.bridge.callsTo('copyText').length > before, { message: 'copyText' })
    expect(app.bridge.callsTo('copyText').at(-1)!.payload.text).toBe(`${PATH}:25`)
  })

  it('copies with Mod+L then Mod+C, closing the dialog and keeping the caret', async () => {
    await goTo('11-12')
    const cm = focusedCodeMirror()!
    const before = app.bridge.callsTo('copyText').length
    await press('l', MOD)
    await waitFor(() => dialog() !== null, { message: 'Mod+L' })
    await press('c', MOD)
    await waitFor(() => app.bridge.callsTo('copyText').length > before, { message: 'Mod+C' })
    expect(app.bridge.callsTo('copyText').at(-1)!.payload.text).toBe(`${PATH}:11-12`)
    expect(dialog()).toBeNull()
    expect(focusedCodeMirror()).toBe(cm)
  })

  it('copies only the part of the field selected, and stays open', async () => {
    await caretAfter(app, 'wrapped')
    app.menu('goToLine')
    await waitFor(() => dialog() !== null)
    field().setSelectionRange(0, PATH.length)
    const before = app.bridge.callsTo('copyText').length
    await press('c', MOD)
    await waitFor(() => app.bridge.callsTo('copyText').length > before, { message: 'Mod+C' })
    expect(app.bridge.callsTo('copyText').at(-1)!.payload.text).toBe(PATH)
    expect(dialog()).not.toBeNull()
    await press('Escape')
  })

  it('leaves Mod+Shift+L alone, which macOS gives to a system service', async () => {
    await caretAfter(app, 'wrapped')
    const before = app.bridge.callsTo('copyText').length
    await press('l', MOD, 'Shift')
    expect(dialog()).toBeNull()
    expect(app.bridge.callsTo('copyText').length).toBe(before)
  })

  it('gives back the line Go to Line went to, on every line with one', async () => {
    const lines = [1, 3, 4, 6, 7, 8, 11, 12, 13, 17, 18, 21, 23, 25]
    const copied: number[] = []
    for (const line of lines) {
      await goTo(String(line))
      const reference = await copiedReference()
      copied.push(Number(reference.slice(`${PATH}:`.length)))
    }
    expect(copied).toEqual(lines)
  })
})
