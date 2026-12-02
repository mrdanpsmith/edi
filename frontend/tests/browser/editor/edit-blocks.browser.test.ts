// Block markers and undo/redo typed with real keys.
//
// `frontend/editor/blocks/block-start.test.ts` runs the input rules on a view in jsdom. These type
// the marker through Playwright's keyboard, so the space that fires a rule is a
// real keystroke that Blink inserts and ProseMirror reads back from the DOM,
// and Enter/Tab/Backspace and Mod+Z go through the keymaps in their real order
// (block keymaps before the base keymap, history before the input-rule undo).

import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { bootApp, settle, type BootedApp } from '../../support/app'
import { MOD, blockTypes, caretAfter, emptyDocument, md, press, type } from '../../support/edit-helpers'

let app: BootedApp

beforeEach(() => {
  app = bootApp()
})

afterEach(() => app.dispose())

describe('typing a block marker', () => {
  it('"## " makes a heading and the words land in it', async () => {
    await emptyDocument(app)
    await type('## Title')
    expect(blockTypes(app)).toEqual(['heading'])
    expect(app.doc().firstChild!.attrs.level).toBe(2)
    expect(md(app)).toBe('## Title')
  })

  it('"- " makes a bullet list, Enter continues it and Enter on an empty item ends it', async () => {
    await emptyDocument(app)
    await type('- one{Enter}two{Enter}{Enter}after')
    expect(md(app)).toBe('- one\n- two\n\nafter')
  })

  it('"1. " makes an ordered list, and Tab nests the next item', async () => {
    await emptyDocument(app)
    await type('1. first{Enter}')
    await press('Tab')
    await type('inner')
    const list = app.doc().firstChild!
    expect(list.type.name).toBe('ordered_list')
    expect(list.firstChild!.lastChild!.type.name).toBe('ordered_list')
    expect(md(app)).toMatch(/^1\. first\n\s+1\. inner$/)
  })

  it('"- [ ] " makes an unchecked task item', async () => {
    await emptyDocument(app)
    await type('- [[ ] buy milk')
    expect(md(app)).toBe('- [ ] buy milk')
  })

  it('"> " makes a blockquote holding what is typed', async () => {
    await emptyDocument(app)
    await type('> quoted')
    expect(blockTypes(app)).toEqual(['blockquote'])
    expect(md(app)).toBe('> quoted')
  })

  it('"```js " makes a code block whose editor takes the typing', async () => {
    // A language block is a CodeMirror node view with no contentDOM: the rule
    // parks ProseMirror's caret inside it, and the keys after the space have to
    // reach CodeMirror. They used to go nowhere (RunnableBlockNodeView had no
    // `setSelection` to hand the caret over), so the block stayed empty.
    await emptyDocument(app)
    await type('```js const a = 1')
    expect(blockTypes(app)).toEqual(['code_block'])
    expect(app.doc().firstChild!.attrs.language).toBe('js')
    expect(app.doc().firstChild!.textContent).toBe('const a = 1')
    expect(document.activeElement?.closest('.cm-editor')).not.toBeNull()
  })

  // A shebang fence fires on the space inside the shebang, so the reader is
  // still mid-line: the caret used to land *before* `#!` and the rest of the
  // line went in front of it.
  it('"```#!/usr/bin/env python3" carries on typing the shebang line', async () => {
    await emptyDocument(app)
    await type('```#!/usr/bin/env python3{Enter}print(1)')
    expect(blockTypes(app)).toEqual(['code_block'])
    expect(app.doc().firstChild!.textContent).toBe('#!/usr/bin/env python3\nprint(1)')
  })

  it('finishing the interpreter switches a plain shebang block to highlighting, and typing carries on', async () => {
    // `#!/usr/bin/env` names no grammar, so the block opens plain; `python`
    // gives it one, and the rest of the typing has to reach the CodeMirror
    // that replaced the plain block mid-word.
    await emptyDocument(app)
    await type('```#!/usr/bin/env pyt')
    expect(app.editor.querySelector('.runnable-block .cm-editor')).toBeNull()
    expect(app.editor.querySelector('.code-lang-badge')?.textContent).toBe('pyt')
    await type('hon3{Enter}print(1)')
    expect(app.doc().firstChild!.textContent).toBe('#!/usr/bin/env python3\nprint(1)')
    expect(app.editor.querySelector('.runnable-block .cm-editor')).not.toBeNull()
    expect(document.activeElement?.closest('.cm-editor')).not.toBeNull()
    expect(app.editor.querySelector('.code-lang-badge')?.textContent).toBe('python3')
  })

  it('removing the interpreter switches back to plain text, and back again, without losing the caret', async () => {
    await emptyDocument(app)
    await type('```#!/bin/sh{Enter}echo hi')
    expect(app.editor.querySelector('.runnable-block .cm-editor')).not.toBeNull()
    await press('ArrowUp')
    await press('End')
    await press('Backspace')
    await press('Backspace')
    expect(app.editor.querySelector('.runnable-block .cm-editor')).toBeNull()
    await type('xx')
    expect(app.doc().firstChild!.textContent).toBe('#!/bin/xx\necho hi')
    await press('Backspace')
    await press('Backspace')
    await type('bash')
    expect(app.doc().firstChild!.textContent).toBe('#!/bin/bash\necho hi')
    expect(app.editor.querySelector('.runnable-block .cm-editor')).not.toBeNull()
    expect(document.activeElement?.closest('.cm-editor')).not.toBeNull()
  })

  it('"```#!/usr/bin/python3 " hands CodeMirror the caret at the end of the shebang', async () => {
    // This shebang names a grammar, so the block is drawn by CodeMirror.
    await emptyDocument(app)
    await type('```#!/usr/bin/python3 -u')
    expect(app.doc().firstChild!.textContent).toBe('#!/usr/bin/python3 -u')
    expect(document.activeElement?.closest('.cm-editor')).not.toBeNull()
  })

  it('"---" on its own line becomes a horizontal rule', async () => {
    await emptyDocument(app)
    await type('---')
    expect(blockTypes(app)).toContain('horizontal_rule')
  })

  it('a marker typed after text on the line stays literal', async () => {
    await emptyDocument(app)
    await type('x # not a heading')
    expect(blockTypes(app)).toEqual(['paragraph'])
  })
})

describe('undo and redo', () => {
  it('Mod+Z takes a converted block back, and Mod+Y puts it back', async () => {
    await emptyDocument(app)
    await type('## Title')
    expect(blockTypes(app)).toEqual(['heading'])
    await press('z', MOD)
    expect(blockTypes(app)).toEqual(['paragraph'])
    expect(md(app)).toBe('')
    await press('y', MOD)
    expect(md(app)).toBe('## Title')
  })

  it('Mod+Z undoes typing and Mod+Shift+Z redoes it', async () => {
    await app.setDocument('start')
    await emptyDocument(app)
    await type('hello world')
    expect(md(app)).toBe('hello world')
    await press('z', MOD)
    expect(md(app)).toBe('')
    await press('z', MOD, 'Shift')
    expect(md(app)).toBe('hello world')
  })

  it('the Edit menu’s Undo and Redo act on the document the caret is in', async () => {
    await emptyDocument(app)
    await type('menu typed')
    app.menu('undo')
    await settle()
    expect(md(app)).toBe('')
    app.menu('redo')
    await settle()
    expect(md(app)).toBe('menu typed')
  })

  it('loading a document is not an undoable step', async () => {
    // A freshly loaded file must not undo back to the previous document.
    await app.setDocument('first file')
    await app.setDocument('second file')
    app.editor.focus()
    await press('z', MOD)
    expect(md(app)).toBe('second file')
  })
})

// `frontend/code/delete.test.ts` runs the commands on a bare state. These press
// the keys for real, which is the only place the CodeMirror-drawn block can be
// tested: Backspace and Escape there are CodeMirror's keys, handed back across.
describe('code block keys (Notion\'s model)', () => {
  const selected = () => app.editor.querySelector('.ProseMirror-selectednode')

  it('Backspace at the start of a highlighted block turns it into text', async () => {
    await emptyDocument(app)
    await type('before{Enter}```py{Enter}x = 1{Enter}y = 2')
    expect(document.activeElement?.closest('.cm-editor')).not.toBeNull()
    await press('ArrowUp')
    await press('Home')
    await press('Backspace')
    expect(blockTypes(app)).toEqual(['paragraph', 'paragraph', 'paragraph'])
    expect(md(app)).toBe('before\n\nx = 1\n\ny = 2')
    expect(selected()).toBeNull()
    // The caret is in the first of them, so typing goes there.
    await type('!')
    expect(md(app)).toBe('before\n\n!x = 1\n\ny = 2')
  })

  it('Backspace at the start of a plain block does the same', async () => {
    await app.setDocument('before\n\n```\nplain\n```\n\nafter')
    await caretAfter(app, 'plain')
    await press('Home')
    await press('Backspace')
    expect(md(app)).toBe('before\n\nplain\n\nafter')
  })

  it('Escape selects a highlighted block, and Backspace removes it', async () => {
    await emptyDocument(app)
    await type('before{Enter}```py{Enter}x = 1')
    await press('Escape')
    expect(selected()?.classList.contains('runnable-block')).toBe(true)
    expect(document.activeElement).toBe(app.editor)
    await press('Backspace')
    expect(md(app)).toBe('before')
  })

  it('Escape selects a plain block, and Delete removes it', async () => {
    await app.setDocument('before\n\n```\nplain\n```\n\nafter')
    await caretAfter(app, 'plain')
    await press('Escape')
    expect(selected()).not.toBeNull()
    await press('Delete')
    expect(md(app)).toBe('before\n\nafter')
  })

  it('Backspace at the start of the line after selects the block instead of joining the line into it', async () => {
    await app.setDocument('```py\nx = 1\n```\n\nafter')
    await caretAfter(app, 'after')
    await press('Home')
    await press('Backspace')
    expect(selected()).not.toBeNull()
    expect(md(app)).toBe('```py\nx = 1\n```\n\nafter')
    await press('Backspace')
    expect(md(app)).toBe('after')
  })

  it('Delete at the end of the line before selects the block, and again removes it', async () => {
    await app.setDocument('before\n\n```py\nx = 1\n```')
    await caretAfter(app, 'before')
    await press('Delete')
    expect(selected()).not.toBeNull()
    await press('Delete')
    expect(md(app)).toBe('before')
  })

  it('Delete at the end of a highlighted block stays put instead of pulling the next line in', async () => {
    await emptyDocument(app)
    await type('```py{Enter}x = 1')
    await press('ArrowDown') // leaves the block: the empty paragraph a fence at the end gets
    await type('after')
    await press('ArrowUp')
    await press('End')
    await press('Delete')
    expect(md(app)).toBe('```py\nx = 1\n```\n\nafter')
    expect(selected()).toBeNull()
    expect(document.activeElement?.closest('.cm-editor')).not.toBeNull()
  })

  it('Delete at the end of a plain block does the same', async () => {
    await app.setDocument('```\nplain\n```\n\nafter')
    await caretAfter(app, 'plain')
    await press('End')
    await press('Delete')
    expect(md(app)).toBe('```\nplain\n```\n\nafter')
    expect(selected()).toBeNull()
  })
})
