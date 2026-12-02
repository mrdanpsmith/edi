import { Plugin, PluginKey, type EditorState } from 'prosemirror-state'
import { Decoration, DecorationSet, type EditorView } from 'prosemirror-view'

/**
 * A brief highlight on the blocks Go to Line landed on, so the eye finds them
 * after the jump. Plugin state, not document content: it is not an edit and
 * never enters undo.
 *
 * The flash carries its own expiry. A tab switched away from before the timer
 * clears it keeps the decoration in its state, and drawing it again when the
 * tab comes back would replay the animation on a jump made minutes ago.
 */
interface LineFlash {
  set: DecorationSet
  until: number
}

const lineFlashKey = new PluginKey<LineFlash>('EDI_LINE_FLASH')

export const LINE_FLASH_CLASS = 'edi-line-flash'
/** The length of the `edi-line-flash` animation in `block-selection.css`. */
const FLASH_MS = 1600

const NO_FLASH: LineFlash = { set: DecorationSet.empty, until: 0 }

export const lineFlashPlugin = new Plugin<LineFlash>({
  key: lineFlashKey,
  state: {
    init: () => NO_FLASH,
    apply: (tr, flash) => {
      const next = tr.getMeta(lineFlashKey) as LineFlash | undefined
      if (next) return next
      return flash.set === DecorationSet.empty ? flash : { ...flash, set: flash.set.map(tr.mapping, tr.doc) }
    },
  },
  props: {
    decorations: (state) => {
      const flash = lineFlashKey.getState(state)
      return flash && Date.now() < flash.until ? flash.set : DecorationSet.empty
    },
  },
})

let generation = 0

/** Highlight the nodes starting at `positions` for a moment. */
export function flashNodes(view: EditorView, positions: readonly number[]): void {
  const flash = ++generation
  const next: LineFlash = { set: flashSet(view.state, positions), until: Date.now() + FLASH_MS }
  view.dispatch(view.state.tr.setMeta(lineFlashKey, next).setMeta('addToHistory', false))
  window.setTimeout(() => {
    // A later flash owns the highlight now, and clears it itself.
    if (flash !== generation || view.isDestroyed) return
    if (lineFlashKey.getState(view.state)?.set === DecorationSet.empty) return
    view.dispatch(view.state.tr.setMeta(lineFlashKey, NO_FLASH).setMeta('addToHistory', false))
  }, FLASH_MS)
}

function flashSet(state: EditorState, positions: readonly number[]): DecorationSet {
  const decorations: Decoration[] = []
  for (const pos of positions) {
    const node = state.doc.nodeAt(pos)
    if (node) decorations.push(Decoration.node(pos, pos + node.nodeSize, { class: LINE_FLASH_CLASS }))
  }
  return DecorationSet.create(state.doc, decorations)
}
