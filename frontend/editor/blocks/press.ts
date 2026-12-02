/**
 * **One question, one answer: what does this press mean, and what happens?**
 *
 * This module exists because a single press was being answered by six mechanisms that each
 * answered a *different* question, and every rule about presses in this app was stated against
 * whichever one the author happened to be reading:
 *
 * | mechanism | the question it actually answered |
 * |---|---|
 * | `blockPosForElement` (`posAtDOM`) | which block does the *target* sit in? |
 * | class markers on the strip | margin or content? |
 * | a node view's `stopEvent` | does this view own the event? (asks ProseMirror to stay out) |
 * | `posAtCoords` (**coordinate geometry**) | what *position* is at these coordinates? |
 * | CSS `pointer-events` | which element is the event's *target*? |
 *
 * **The two that disagree are `posAtDOM` and `posAtCoords`**, and they disagree exactly when
 * `pointer-events` is in play. That is not a subtlety: `pointer-events: none` changes which
 * element a press's target is, and changes **nothing** about how coordinates map to a position —
 * `posAtCoords` → `posFromElement` → `findOffsetInNode` walks an element's children by geometry
 * and has no notion of `pointer-events` at all. **A press's own DOM containment and a press's own
 * coordinates are two different questions, and a rule stated against one of them is a rule about
 * that one.**
 *
 * **So this module asks the press's geometry where geometry is what is wanted.** A press lands in
 * the block *nearest* it — the same answer, needing no hit test, and decidable in any environment:
 * the rule can be unit-tested because it does not depend on a browser's caret.
 *
 * ## What a press is
 *
 * - **`control`** — a button belonging to the block (its cluster, its own chrome). The press is
 *   the control's own and nothing else answers it.
 * - **`content`** — inside the block's content: a Visual table's cells, a CodeMirror editor, a
 *   diagram's drawing. **The default** for anything inside a block, because most blocks have no
 *   margin to declare (a diagram is drawn to its content; there is nothing beside it).
 * - **`margin`** — the space *around* the block, which a block declares with
 *   `BLOCK_MARGIN_CLASS`: a Visual table's scroller is as wide as the block while its grid is
 *   not, so most of that block is white space. A press here is a request for a caret **beside**
 *   the block, and the block's node view claims it so no block selection is born of it.
 * - **`space`** — the editor's own white space, with the nearest block and **which side of it**
 *   the press was on.
 * - **`none`** — not this editor, or names nothing and resolves nowhere.
 *
 * ## What happens
 *
 * **What happens: one answer, and it never changes the document.** A press in a block's
 * **margin** gets the answer a press anywhere else in the white space gets — the caret at the
 * nearest text, on the side that was pressed — because the margin is the white space beside the
 * block and sits *inside* the block's DOM, where ProseMirror's own mapping cannot reach it.
 * **The same answer is given for the editor's own white space when ProseMirror would give a
 * block selection instead**: in the white space beside a short atom, the press's coordinates
 * map onto the atom itself, and a press there is a request for a caret beside it, not a request
 * to select it (§ *the answer* below). Everywhere else the white space is ProseMirror's, which
 * lands the caret on the words the reader aimed at.
 *
 * **A press never inserts anything.** It used to: a document of nothing but tables and code
 * blocks has nowhere to type, so a click in the white space made a paragraph — marking the file
 * dirty, which is a lot to ask of a stray click. *"Clicking around a document shouldn't create
 * blocks."* So in a document with nowhere to type, a press does nothing, and the way to write in
 * such a document is to open a table as a **sheet**: a surface that takes a caret, one click away
 * in the block's own cluster.
 *
 * **Everything else is a refusal, and refusals are stated, not implied:** a `content` press is
 * the block's business (§3.1), a `control` press is the button's, and any of
 * `Shift`/`Ctrl`/`Alt`/`Meta` is a selection being extended or the block-mode toggle.
 */
import { NodeSelection, Plugin, Selection, TextSelection } from 'prosemirror-state'
import { GapCursor } from 'prosemirror-gapcursor'
import type { EditorView } from 'prosemirror-view'
import type { Node as ProseNode } from 'prosemirror-model'


/**
 * The top-level block `target` sits in, as a document position, or -1 when it is
 * not in this editor at all.
 *
 * This is the **one** DOM→position authority (§6.4). It replaced two: a
 * `data-block-pos` snapshot written into every handle when it was built, and a
 * walk that re-derived the position by scanning the document for a wrapper. The
 * snapshot is a number read at build time — stale the moment the document moves
 * under it — so every control now closes over the node view's `getPos()` and
 * asks at press time; this is the same question asked in the other direction,
 * for the two entry points that start from a DOM event (the context menu and the
 * Alt+click gesture) and have no node view to ask.
 *
 * `posAtDOM` is the primitive that answers it, and it needs no layout — which
 * matters, because the alternative (`posAtCoords`) needs a hit test and the real
 * engine is the only place a hit test exists. The containment check is not
 * redundant: an unlocked encrypted block is a *second* editor inside this one,
 * and a position in its document means nothing here.
 */
export function blockPosForElement(view: EditorView, target: EventTarget | null): number {
  if (!(target instanceof Element) || !view.dom.contains(target)) return -1
  // **The editor's own box names no block, and `posAtDOM` cannot say so.** `contains`
  // accepts it (a node contains itself), so it used to fall through to
  // `posAtDOM(view.dom, 0)`, and ProseMirror answers that with `posAtStart` — **0**,
  // which the walk below then reads as *the first block of the document*. So any
  // press that landed on the editor's own box named an unrelated block, and the
  // position depended on nothing but where the document starts.
  //
  // **Any press outside every block lands there** — the editor's own padding and
  // background are the scroller's white space wearing the editor's box, and
  // `posAtDOM` cannot tell the two apart. So this one line is what makes "a press
  // naming no block" true of the white space as well as of a node view's own DOM,
  // and it is here rather than a `pointer-events` exception at each of the two
  // callers.
  if (target === view.dom) return -1
  let inside: number
  try {
    inside = view.posAtDOM(target, 0)
  } catch {
    return -1
  }
  if (inside < 0) return -1
  const doc = view.state.doc
  const blockEndingAt = (at: number): number => {
    let found = -1
    doc.forEach((node, offset) => {
      if (found < 0 && at === offset + node.nodeSize) found = offset
    })
    return found
  }
  let blockPos = -1
  doc.forEach((node, offset) => {
    if (blockPos >= 0) return
    if (inside >= offset && inside < offset + node.nodeSize) blockPos = offset
  })
  // A block's own DOM can report the position at its *end* boundary rather than
  // inside it, and for an atom — a table, a diagram, a rule — that boundary is
  // also where the next block starts. Left alone, a click in a table would name
  // whatever follows it, which is the same class of bug the old
  // `data-block-pos` snapshot had and this replaced.
  if (blockPos < 0) blockPos = blockEndingAt(inside)
  return blockPos
}

/**
 * The space **around** a block's content, declared by the block that has one.
 *
 * **Most blocks have none and declare nothing:** a diagram is drawn to its content, a rule is
 * its content, an image is its content — there is nothing beside any of them to press. A Visual
 * table declares one on its scroller, because the block is the whole row while its grid is as
 * wide as its content: the strip that is scroller-but-not-grid is white space rather than table.
 *
 * **The white space beside a block with no margin is the editor's**, which is why `answerPress`
 * has to answer for `space` as well as for `margin` — see below.
 *
 * **It is a declaration because "this part of me is not my content" is a fact only the block
 * knows**, and it is a *margin* rather than a "gutter" because the word named the symptom once
 * and hid the question.
 */
export const BLOCK_MARGIN_CLASS = 'block-margin'

/**
 * The content of a block that has a margin — **and the half that makes the margin mean
 * something**, because the margin element *contains* the content it surrounds.
 *
 * Without it, "inside the margin" is true of every cell of a table, and a press in a cell — which
 * is the *browser's* text selection (§3.1) — would be answered as a request for a caret. So a
 * block with a margin says which part is which, and `pressTarget` asks **content first**.
 */
export const BLOCK_CONTENT_CLASS = 'block-content'

/**
 * The control cluster — **and the third press-facing marker**, so all three live in
 * `frontend/editor/blocks/press.ts`: `content`, `margin` and `controls` are the parts of a block a press is
 * classified by, and a module that cannot name them cannot ask the question.
 *
 * The cluster is **the block's whole right margin** (`.block-controls` in
 * `frontend/editor/blocks/block-controls.css`),
 * not just the pill of buttons drawn at the top of it, because the margin is where the
 * pointer has to be able to travel: the pill is the block's `:hover` away from being
 * invisible, and a pointer that leaves the block for the buttons spends that journey over
 * the margin. So a press anywhere in that strip is classified here, and the answer for
 * everything in it that is not a button is `space` — white space beside the block, exactly
 * like the page past the margin.
 */
export const BLOCK_CONTROLS_CLASS = 'block-controls'


/** What a press is, and where it points. */
export type PressTarget =
  | { kind: 'control'; pos: number }
  /** A code block's frame: `pos` is the top-level block, as for `content`; `code` is the code block. */
  | { kind: 'frame'; pos: number; code: number }
  | { kind: 'content'; pos: number }
  | { kind: 'margin'; pos: number; before: boolean }
  | { kind: 'space'; pos: number; before: boolean }
  | { kind: 'none' }

/** A top-level block, and whether a press was on its leading or trailing side. */
export interface GapTarget {
  pos: number
  before: boolean
}

/**
 * The top-level block a press in the white space belongs to: the nearest one, and **which side
 * of it**, because that is where the reader's caret should appear.
 *
 * Nearest by distance to the block's own box, so a press above or below a block belongs to it as
 * much as one beside it — the same gesture on a document laid out differently.
 */
export function gapTargetAt(view: EditorView, x: number, y: number): GapTarget | null {
  // Collected and reduced rather than compared against a variable the callback closes over:
  // "the nearest" is a fold over every block, and writing it as one keeps the question — which
  // block, and which side? — in a single place.
  const candidates: { target: GapTarget; distance: number }[] = []
  view.state.doc.forEach((_node, offset) => {
    const dom = view.nodeDOM(offset)
    if (!(dom instanceof HTMLElement)) return
    const box = dom.getBoundingClientRect()
    const dx = x < box.left ? box.left - x : x > box.right ? x - box.right : 0
    const dy = y < box.top ? box.top - y : y > box.bottom ? y - box.bottom : 0
    // **The side the reader pressed.** Beside the block the side follows x — the case a wide
    // document makes, and the one a reader aims at; otherwise it follows y.
    const beside = x < box.left ? true : x > box.right ? false : null
    candidates.push({
      target: { pos: offset, before: beside !== null ? beside : y < box.top },
      distance: Math.hypot(dx, dy),
    })
  })
  if (candidates.length === 0) return null
  return candidates.reduce((nearest, other) =>
    other.distance < nearest.distance ? other : nearest).target
}

/**
 * Is this press target in a block's own margin — the space *around* its content?
 *
 * **Both markers, because a margin element *contains* the content it surrounds**: a Visual
 * table's scroller is the margin and the grid is inside it, so "inside the margin" alone is true
 * of every cell — and a press in a cell is the browser's text selection (§3.1), not a request for
 * a caret. Excluding the content here rather than in each caller is what makes the predicate safe
 * for *any* reader, and there are two: `pressTarget` and the node view's `stopEvent`.
 */
export function onBlockMargin(target: EventTarget | null): boolean {
  return target instanceof Element &&
    target.closest(`.${BLOCK_MARGIN_CLASS}`) !== null &&
    target.closest(`.${BLOCK_CONTENT_CLASS}`) === null
}

/** Classify a press. */
export function pressTarget(view: EditorView, event: MouseEvent): PressTarget {
  const { dom } = view
  const target = event.target
  // **Is this press in this editor at all?** The editor's own box, or the scroll container's own
  // box: a toolbar button and a dialog are as far from the document as a press can get, and a
  // press on either is not a request for a caret. Stated here rather than left to the listener's
  // scope, so the answer does not depend on having noticed where that listener is bound.
  const scroller = dom.parentElement
  if (scroller === null || !(target instanceof Node)) return { kind: 'none' }
  if (target !== scroller && !dom.contains(target)) return { kind: 'none' }

  // **The nearest block, folded once**, because both remaining questions need it and folding it
  // twice would be two geometry rules that could disagree.
  const nearest = gapTargetAt(view, event.clientX, event.clientY)

  // --- **1. The block the press's target names**, by DOM containment.
  const named = blockPosForElement(view, target)
  if (named === -1) {
    // --- **2. White space**: the nearest block and the side, which is what a caret beside it
    // needs. No block to name and no block near means no caret to place: `none` is the honest
    // answer for a press in an empty editor.
    if (nearest === null) return { kind: 'none' }
    return { kind: 'space', pos: nearest.pos, before: nearest.before }
  }

  if (target instanceof Element) {
    if (target.closest(`.${BLOCK_CONTROLS_CLASS}`) !== null) {
      // **A press on the strip but not on one of its buttons is a press on the page.**
      // The cluster is the block's right margin, so the box it occupies is white space with
      // pictures in it; only the buttons are controls. Without this the strip around them
      // swallowed the "put a caret beside this block" gesture — which is exactly the gesture
      // that stops a press in the margin beside a block's narrow content from selecting the
      // block. It is also why an *unrevealed* row is safe: its pill is `pointer-events: none`,
      // so a press on a button the reader cannot see arrives here as the strip and is answered
      // as space.
      if (target.closest('button') !== null) return { kind: 'control', pos: named }
      if (nearest === null) return { kind: 'none' }
      return { kind: 'space', pos: nearest.pos, before: nearest.before }
    }
  }
  // **A code block's frame** — after the strip, whose white space is the page's, not the block's.
  const frame = codeBlockFrameAt(view, target)
  if (frame !== -1) return { kind: 'frame', pos: named, code: frame }
  // **And the margin** — `onBlockMargin` excluding the content itself, because a margin element
  // *contains* the content it surrounds: "inside the margin" alone is true of every cell, and a
  // press in a cell is the browser's text selection rather than a request for a caret.
  if (onBlockMargin(target)) {
    // **The side, from the same fold as the white-space case** so there is one geometry rule: a
    // press in a block's own margin is closest to that block by definition, and a press whose
    // nearest block is some *other* one (a tall block's margin beside its neighbour) follows the
    // fold rather than the block it happens to be inside.
    return {
      kind: 'margin',
      pos: named,
      before: nearest !== null && nearest.pos === named
        ? nearest.before
        : !(target instanceof Element) ||
          target.getBoundingClientRect().left + target.getBoundingClientRect().width / 2 <
            (view.nodeDOM(named) as HTMLElement).getBoundingClientRect().left,
    }
  }
  // **Everything else inside a block is its content**, which is the default because most blocks
  // have no margin to declare: a diagram is drawn to its content, a rule *is* its content, and
  // there is nothing beside either of them to press.
  return { kind: 'content', pos: named }
}

/**
 * **A press on a code block's frame selects the block**, the way a press on a diagram does.
 *
 * A code block's text has to take a press as a caret, so the whole block cannot be what a press
 * on it means, as it is for an atom. The frame can: the border and padding round the code and the
 * language bar above it are the block and nothing in it. Not a frame: the code itself (the plain
 * renderer's `<code>`, which is `display: block` and so covers the space beside a short line, and
 * all of a CodeMirror, line numbers included), the buttons, and the run output, whose text a
 * reader selects to copy.
 *
 * Returns the block's position, or -1. The position is found from the element, not from
 * `blockPosForElement`, which names the *top-level* block: a code block in a list item is
 * selected itself, not its list.
 */
function codeBlockFrameAt(view: EditorView, target: EventTarget | null): number {
  if (!(target instanceof Element)) return -1
  const block = target.closest('.runnable-block')
  if (block === null || !view.dom.contains(block)) return -1
  if (target.closest('code, .cm-editor, button, .runnable-controls, .formula-errors') !== null) return -1
  return codeBlockPosForElement(view, block)
}

/** The position of the `code_block` whose node view is `block` (a `.runnable-block`), or -1. */
export function codeBlockPosForElement(view: EditorView, block: Element): number {
  let found = -1
  view.state.doc.descendants((node, pos) => {
    if (found !== -1) return false
    if (node.type.name === 'code_block' && view.nodeDOM(pos) === block) found = pos
    return found === -1
  })
  return found
}

/** Is this press a plain one, with no gesture riding on it? */
function plainPress(event: MouseEvent): boolean {
  return event.button === 0 &&
    !event.shiftKey && !event.altKey && !event.metaKey && !event.ctrlKey
}

/**
 * Answer a press, if this module has an answer for it. Returns whether it did, which is also how
 * the press is taken away from ProseMirror's own handler.
 *
 * **The refusals are the point as much as the answers**, and each one is a rule that used to be
 * a mechanism somewhere else: a press in a block's *content* is the block's business, a press on
 * a *control* is the button's, and a press with a modifier is extending a selection or is the
 * block-mode toggle.
 */
export function answerPress(view: EditorView, event: MouseEvent, target: PressTarget): boolean {
  switch (target.kind) {
    case 'none':
    case 'content':
    case 'control':
      return false
    case 'frame':
      if (!plainPress(event)) return false
      view.dispatch(view.state.tr.setSelection(NodeSelection.create(view.state.doc, target.code)))
      event.preventDefault()
      view.focus()
      return true
    case 'margin':
    case 'space':
      break
  }
  if (!plainPress(event)) return false
  // **A press in the editor's own white space is ProseMirror's**, and it answers it better than
  // this module could: it maps the press's *coordinates* onto the text, so a click inside a long
  // paragraph lands between the words the reader aimed at. So a `space` press is left to it —
  // **unless what it would answer with is a block selection rather than a caret.** `posAtCoords`
  // returns a position either way, and in the white space beside a **short** atom that position
  // is the atom next to it: a `NodeSelection`, all of the block's pixels painted and no caret
  // anywhere. That is the shape of a narrow atom in a wide row, so pressing in the editor's white
  // space beside one is a press beside a block, and this module answers it exactly as it answers
  // one beside a wide block's margin.
  //
  // The gate is the answer, not the ability to answer: a position inside text is handed back,
  // a position on an atom is taken.
  if (target.kind === 'space') {
    const hit = view.posAtCoords({ left: event.clientX, top: event.clientY })
    const inside = hit === null ? null : hit.inside >= 0 ? hit.inside : hit.pos
    const node = inside === null ? null : view.state.doc.nodeAt(inside)
    if (node === null || node.isTextblock) return pressBesideLine(view, event, target.pos)
  }
  if (target.kind !== 'margin' && target.kind !== 'space') return false

  const caret = caretBeside(view.state.doc, target.pos, target.before)
  if (caret === null) return false
  view.dispatch(view.state.tr.setSelection(caret))
  // A press this handled focused nothing by itself, and a caret in an unfocused editor is one
  // keystroke away from going nowhere.
  event.preventDefault()
  view.focus()
  return true
}

/**
 * **A press in a block's control strip, beside its text, is a press at the end of that line.**
 *
 * The strip (`.block-controls`) is the block's right margin and sits *inside* the block's DOM,
 * outside its content and not editable. Handed to ProseMirror, a press there fell through to the
 * browser's own caret placement for a non-editable box, which put the caret at the start of the
 * **next** block — so pressing beside line three of a paragraph typed into the paragraph below
 * it, while the same press in the left gutter lands on line three. This answers it the way the
 * left gutter is answered: the position at the block's own right edge, at the press's height.
 *
 * Only for prose. A code block is a textblock too, but its text is a CodeMirror editor's, and an
 * atom never reaches here; both keep the answer they had. Returns whether it answered.
 */
function pressBesideLine(view: EditorView, event: MouseEvent, pos: number): boolean {
  const target = event.target
  if (!(target instanceof Element) || target.closest(`.${BLOCK_CONTROLS_CLASS}`) === null) {
    return false
  }
  const dom = view.nodeDOM(pos)
  if (!(dom instanceof HTMLElement)) return false
  const box = dom.getBoundingClientRect()
  const top = Math.min(Math.max(event.clientY, box.top + 1), box.bottom - 1)
  const hit = view.posAtCoords({ left: box.right - 1, top })
  if (hit === null) return false
  const $hit = view.state.doc.resolve(hit.pos)
  if (!$hit.parent.isTextblock || $hit.parent.type.spec.code === true) return false
  view.dispatch(view.state.tr.setSelection(TextSelection.create(view.state.doc, hit.pos)))
  event.preventDefault()
  view.focus()
  return true
}

/**
 * A caret beside the top-level block at `pos` — before it or after it — **never a selection of
 * a block**, or null when there is nowhere to put one.
 *
 * Shared by every press that means "put me beside this block": the white space and margin
 * presses here, and a click in a Visual table's cell (`TablePlainView`), which has to drop a
 * selection rather than turn it into a selected table.
 */
export function caretBeside(doc: ProseNode, pos: number, before: boolean): Selection | null {
  const node = doc.nodeAt(pos)
  if (node === null) return null
  const $at = doc.resolve(before ? pos : pos + node.nodeSize)
  // **The nearest *text*, asked with `textOnly`.** `Selection.near` does not pass it, so it
  // answers with a `NodeSelection` on the nearest atom — which in a document of tables is the
  // very thing the press was avoiding, and for a press in a table is the table itself.
  const near = Selection.findFrom($at, before ? -1 : 1, true) ??
    Selection.findFrom($at, before ? 1 : -1, true)
  if (near !== null) return near
  // **No textblock anywhere in the document** — nothing but tables and code blocks — and then
  // the caret this document has is a gap cursor on the pressed side of the block. Doing nothing
  // left whatever block was selected selected, with no press anywhere that could clear it. A
  // gap cursor creates nothing by itself, which is why a click still never creates a block;
  // typing at it does.
  return $at.depth === 0 ? new GapCursor($at) : null
}

/**
 * **The one listener every press goes through.**
 *
 * **It is a plugin prop, so it runs before ProseMirror's own `mousedown`** — which is what makes
 * a refusal here *true* rather than merely intended. `prosemirror-view`'s `initInput` consults
 * `runCustomHandler` before its own handler, so returning `true` means ProseMirror never maps the
 * press's coordinates to a position at all.
 *
 * **It is also bound to the scroll container, not only to `view.dom`**, because the white space of
 * a short document is on the *scroller* and a plugin prop is bound to `view.dom`, which would
 * miss exactly the region with the most white space on the page. A press inside `view.dom` bubbles
 * to the container, so one listener on the container sees both regions, and it sees them *after*
 * ProseMirror's own handler, which is harmless: a press this answers has already had ProseMirror
 * try, and what it finds is either nothing or something this press then replaces. **A press on
 * the container's own box never reached ProseMirror at all**, so for that region "after" is the
 * only order there is.
 */
export function pressPlugin(): Plugin {
  return new Plugin({
  props: {
    handleDOMEvents: {
      mousedown(view, event) {
        return answerPress(view, event as MouseEvent, pressTarget(view, event as MouseEvent))
      },
    },
  },
  view(editorView) {
    const scroller = editorView.dom.parentElement
    if (scroller === null) return {}
    const onMouseDown = (event: MouseEvent): void => {
      answerPress(editorView, event, pressTarget(editorView, event))
    }
    scroller.addEventListener('mousedown', onMouseDown)
    return {
      destroy() {
        scroller.removeEventListener('mousedown', onMouseDown)
      },
    }
  },
  })
}