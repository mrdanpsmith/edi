// Input helpers for the jsdom unit tests: they call ProseMirror's own input
// props the way a key press or typed character would reach them, without a
// browser. The browser tests use real input instead (`edit-helpers.ts`).

import type { EditorView } from 'prosemirror-view'

/** Offer a keydown to the view's `handleKeyDown` props; true when one took it. */
export function dispatchKeydown(view: EditorView, key: string, opts: KeyboardEventInit = {}): boolean {
  const event = new KeyboardEvent('keydown', { key, bubbles: true, ...opts })
  let handled = false
  view.someProp('handleKeyDown', (fn) => {
    if (fn(view, event)) {
      handled = true
      return true
    }
    return false
  })
  return handled
}

/**
 * Type `text` one character at a time over the selection, through the
 * `handleTextInput` props (where input rules run), inserting the character
 * plainly when none takes it.
 */
export function typeText(view: EditorView, text: string): void {
  for (const char of text) {
    const { from, to } = view.state.selection
    let handled = false
    view.someProp('handleTextInput', (fn) => {
      if (fn(view, from, to, char, () => view.state.tr)) handled = true
    })
    if (!handled) {
      view.dispatch(view.state.tr.insertText(char))
    }
  }
}
