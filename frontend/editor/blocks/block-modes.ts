import { Plugin, PluginKey, TextSelection } from 'prosemirror-state'
import type { EditorState, Transaction } from 'prosemirror-state'
import type { Node as ProseNode } from 'prosemirror-model'
import { Decoration, DecorationSet } from 'prosemirror-view'
import type { EditorView } from 'prosemirror-view'
import { EditorView as CMEditorView } from '@codemirror/view'
import { markdownToProse, serializeBlock } from '../../markdown/markdown'
import { BLOCK_CONTROLS_CLASS, pressTarget } from './press'
import {
  CHECK_ICON,
  EDIT_ICON,
  LOCK_ICON,
  SOURCE_ICON,
  UNLOCK_ICON,
  VISUAL_ICON,
  paintIcon,
} from '../../app/icons'

/**
 * The press-facing names are **`frontend/editor/blocks/press.ts`'s**, and they are re-exported here because they
 * used to live here: they are the three markers a press is classified by and the two DOM→position
 * helpers, and this module is where the record of which block is in which mode lives. `press.ts`
 * is below it in the stack — it knows about DOM events and positions, not about modes — so the
 * dependency runs one way and every other importer of these names keeps its import.
 */
export {
  BLOCK_CONTENT_CLASS,
  BLOCK_CONTROLS_CLASS,
  BLOCK_MARGIN_CLASS,
  blockPosForElement,
} from './press'

/**
 * The two axes every block mode is expressed in, and the single record that
 * holds the one block in a non-default state.
 *
 * The axes are orthogonal: a mermaid block is `visual` *and* `editing`, which
 * is why they live on one record rather than in two. At most one block in a
 * document is in a non-default state at a time, and that invariant lives here
 * rather than in three places that each held one position and each invalidated
 * it differently.
 *
 * **The record is the whole of a block's mode; no node carries one.** There is
 * no `_source` or `_edit` attr on any node type, so:
 *
 * - a mode flip is not an edit — not undoable, and it does not mark the user's
 *   document dirty (`dispatchTransaction` only calls `onChange` for a doc
 *   change), where opening a block's source used to be an undoable edit to the
 *   file;
 * - undo can no longer desynchronise plugin state from the document, which it
 *   could: the attr change and the meta landed in one transaction, but history
 *   restores the *document* and replays `apply` without the meta, so undoing an
 *   entry left the block drawing visually while the record still said otherwise;
 * - nothing on disk moves, because the attrs were invisible to the serializer
 *   anyway.
 *
 * What it costs is that a mode flip no longer changes the document, so
 * ProseMirror has no reason to re-ask the node views about it; `BLOCK_MODE_CLASS`
 * is how they find out.
 */

export type Representation = 'visual' | 'source'
export type Interaction = 'viewing' | 'editing'

export interface BlockMode {
  /** The one block in a non-default state, as a document position. */
  pos: number
  /**
   * The node type of that block, which is what makes the record recognisable
   * after the document has moved underneath it. Positions alone cannot say
   * whether the block they used to name is still there: deleting a heading hands
   * its position to the paragraph that followed, and that paragraph supports the
   * source form perfectly well.
   */
  type: string
  representation: Representation
  interaction: Interaction
  /**
   * Which rendered form the block is drawn in, when it has more than one and is
   * not in its default one — a table as a sheet.
   *
   * This used to be a document attr (`_plain`) on the reasoning that a form is
   * per-block and non-exclusive, so no single record could hold it. That
   * reasoning described the *old* behaviour rather than a constraint, and taking
   * the form onto the record is what makes the app's own rule true: **at most one
   * block in a non-visual state, in the whole document** (§2.1). It also
   * deletes three things the attr needed — a `setNodeMarkup` that dirtied the
   * user's file for what is a view preference, an `addToHistory: false` to keep
   * that edit out of undo, and a hand-written carry of the value across a source
   * round-trip, which the record now does for free by simply still holding it.
   *
   * A block in its **default** form holds no record at all, which is what lets a
   * document have any number of tables: plain text is a table's rendering, not a
   * mode, and only the sheet is one.
   *
   * The value is meaningful only while the block is being viewed, but it is
   * *kept* while it is in its source form, so a table that entered source as a
   * sheet comes back as a sheet.
   */
  form?: string
}

export const BLOCK_MODE_KEY = new PluginKey<BlockMode | null>('EDI_BLOCK_MODE')

/**
 * The class the block the record names wears, and the reason a mode flip reaches
 * the node views at all.
 *
 * This is not decoration for its own sake. A mode is no longer an edit, so
 * flipping it leaves the document byte-identical — and ProseMirror only walks
 * the tree when the document changed *or a node's decorations did*
 * (`ViewDesc.matchesNode` compares them by value), so a node view whose rendering
 * depends on the mode would never be asked again and the block would keep drawing
 * the way it was. A node decoration on the block is what makes the walk happen;
 * the views answer it by asking `modeFor`.
 *
 * **It has to say *which* mode.** A decoration that only said "there is a mode"
 * would be byte-identical across two different modes, and a mode flip from one to
 * another while the record stays held would not be a change at all: pressing
 * Source on a diagram that is already in its edit mode left the record on Source
 * and the board still drawn, because nothing asked the node view. So the class
 * carries the axis, which is §7.2's accent rule doing the load-bearing half as
 * well as the legible one.
 */
export const BLOCK_MODE_CLASS = 'edi-block-mode'

/**
 * `…-visual` / `…-source`, plus `…-editing` while the interaction axis is on,
 * and `…-form` while a block is in a non-default rendered form.
 *
 * Both are what §7.2's accent rule is drawn from, and the difference between them
 * is what makes a mode flip reach the node views.
 *
 * **`…-form` is load-bearing in exactly the way §7.2 describes.** A table drawn
 * as a sheet differs from the same table drawn as text in nothing else the
 * decoration can see — both are `visual` and `viewing` — so without this marker
 * the flip is a byte-identical decoration, `ViewDesc.matchesNode` returns "no
 * change", the tree is not re-walked, and the table keeps drawing as text. That
 * is the whole of `setNodeMarkup`'s old behaviour, which the node view's
 * `update()` caught by diffing an attr; now that the form is plugin state, this
 * class is what catches it.
 */
export const BLOCK_MODE_VISUAL_CLASS = `${BLOCK_MODE_CLASS}-visual`
export const BLOCK_MODE_SOURCE_CLASS = `${BLOCK_MODE_CLASS}-source`
export const BLOCK_MODE_EDITING_CLASS = `${BLOCK_MODE_CLASS}-editing`
export const BLOCK_MODE_FORM_CLASS = `${BLOCK_MODE_CLASS}-form`

/** The node types whose rendered form carries an interaction state of its own. */
const INTERACTIVE_BLOCKS = new Set(['mermaid_block', 'encrypted_block'])

/**
 * A block that *is* its source: a raw code block (`code_block` with `raw`, the
 * markdown the editor has no model for, such as an HTML block or front matter)
 * is written with no fences, so its Source form would be its own text again. It
 * has one state and never takes part in the record. Everything else can be
 * shown as markdown, which is why this is an exclusion rather than a list — the
 * list would drift.
 */
function isSourceOnly(node: ProseNode): boolean {
  return node.type.name === 'code_block' && node.attrs.raw === true
}

/**
 * A table's forms, named in **the app's own vocabulary for modes** rather than a
 * second one.
 *
 * They used to be `Show as text` / `Show as sheet`, then `Text` / `Sheet` — both
 * of which describe the *rendering* and neither of which says which mode the
 * block is in. So a table said "Sheet" where a diagram said "Edit", three
 * surfaces had to be taught both vocabularies, and the chip had to special-case
 * which of the two it was in.
 *
 * A spreadsheet **is** a table's edit mode: it is the form you change the table
 * in, exactly as a diagram's editing layer is the form you change a diagram in,
 * and its markdown is its form either way. So the labels are the app's: plain
 * text is the table's **Visual** (its rendering as a document, which is what it
 * is by default), and the sheet is its **Edit**. One vocabulary, one pair, and
 * `Visual` is the end every block starts at — which is what makes a table's
 * Alt+click read exactly like a diagram's.
 *
 * The ids stay `text` and `sheet`: they are internal, and renaming them would
 * churn every assertion about a form for no gain.
 */
const TABLE_FORMS: BlockModeDescriptor['forms'] = [
  { id: 'text', label: 'Visual', isDefault: true },
  { id: 'sheet', label: 'Edit', isDefault: false },
]

/**
 * The form a block is drawn in when nothing has asked for another — its
 * rendering rather than a mode, so it holds no record and any number of blocks
 * may be in it. `forms` is written with the default first, so this could be
 * `forms[0]`, but the descriptor is a declaration and `isDefault` is what it
 * declares;
 * reading the flag keeps the two from disagreeing if the list is reordered.
 */
function defaultFormOf(descriptor: BlockModeDescriptor): string | undefined {
  return descriptor.forms?.find((entry) => entry.isDefault)?.id
}

/** Is `form` this block's own rendering rather than a mode? */
function isDefaultForm(descriptor: BlockModeDescriptor, form: string): boolean {
  return form === defaultFormOf(descriptor)
}

export function blockModeFor(node: ProseNode): BlockModeDescriptor {
  if (isSourceOnly(node)) {
    return { representation: false, interaction: 'none' }
  }
  return {
    representation: true,
    interaction: INTERACTIVE_BLOCKS.has(node.type.name) ? 'toggle' : 'none',
    ...(node.type.name === 'table' ? { forms: TABLE_FORMS } : {}),
  }
}

/** Does `node` still support the mode `mode` describes, and is it still that block? */
function supportsMode(node: ProseNode, mode: BlockMode): boolean {
  if (node.type.name !== mode.type) return false
  const descriptor = blockModeFor(node)
  if (mode.representation === 'source' && !descriptor.representation) return false
  if (mode.interaction === 'editing' && descriptor.interaction === 'none') return false
  // A form the block no longer has is as stale as a mode it can no longer take:
  // a table whose forms were narrowed must not keep naming one of them.
  if (mode.form !== undefined && !descriptor.forms?.some((entry) => entry.id === mode.form)) {
    return false
  }
  return true
}

/**
 * **The outline belongs to the deepest rung of the focus path, and only to it.**
 *
 * A working state inside a working state — a sheet opened inside an unlocked encrypted
 * block — has two blocks with a record, one in each editor, and both were given the
 * shared dashed `--accent` outline. So the reader was shown *two* "you are working here"
 * marks at once, which is the one thing a mark of that kind must never say: it is a claim
 * about the one place the reader is, and two of them make it mean nothing.
 *
 * The ancestor therefore keeps the **record** and loses only the **outline**, and which
 * half is which is the whole of the change:
 *
 * - it keeps `BLOCK_MODE_CLASS`, so the hover band still stands down (a block being
 *   worked in is not something to hover) and the cluster's button still reads the record
 *   and still offers `Lock`;
 * - it keeps its representation class, because *how the block is being viewed* is a fact
 *   about the block and still true;
 * - it loses `-editing` / `-form`, which are the classes the outline rule selects.
 *
 * **A block's source form has no inside to hold a working state**, so a block with a
 * focused descendant is always being *viewed* — which is why dropping the two interaction
 * classes is exactly "no outline", with no new class and no change to the stylesheet.
 */
export const DEEPER_FOCUS_KEY = new PluginKey<boolean>('EDI_BLOCK_MODE_DEEPER_FOCUS')

/**
 * Whether a **descendant** of the block this editor's record names holds the focus.
 *
 * A second plugin, and not a field on the record, because this is not a mode: the record
 * says how a block is being viewed, and this says where the reader's attention *is*, which
 * is a property of the page's focus path and can change without the block's own mode
 * changing at all (a sheet opened inside an already open block).
 */
export const blockModeFocusPlugin = new Plugin<boolean>({
  key: DEEPER_FOCUS_KEY,
  state: {
    init: () => false,
    apply(tr, prev) {
      const meta = tr.getMeta(DEEPER_FOCUS_KEY)
      return typeof meta === 'boolean' ? meta : prev
    },
  },
})

/** Is the focus deeper than the block this editor's record names? */
export function focusIsDeeper(state: EditorState): boolean {
  return DEEPER_FOCUS_KEY.getState(state) === true
}

function blockModeDecorations(state: EditorState): Decoration[] {
  const mode = currentBlockMode(state)
  if (mode === null) return []
  const node = state.doc.nodeAt(mode.pos)
  if (node === null || !supportsMode(node, mode)) return []
  const classes = [
    BLOCK_MODE_CLASS,
    mode.representation === 'source' ? BLOCK_MODE_SOURCE_CLASS : BLOCK_MODE_VISUAL_CLASS,
  ]
  // **One outline for the page's one working state**, however many editors hold a record
  // for it — see this function's own docstring for which half of the record survives.
  if (!focusIsDeeper(state)) {
    if (mode.interaction === 'editing') classes.push(BLOCK_MODE_EDITING_CLASS)
    if (mode.form !== undefined) classes.push(BLOCK_MODE_FORM_CLASS)
  }
  return [Decoration.node(mode.pos, mode.pos + node.nodeSize, { class: classes.join(' ') })]
}

/**
 * What a block type needs the record for, registered by the node view that owns
 * it.
 *
 * `blockModeFor` says a block type *has* an interaction axis; this says how it is
 * entered and left, and what the Alt+click gesture does to it. It is a table
 * rather than an import because the two node views that have one — the diagram
 * and the table — both import this module, and what entering costs is a
 * subsystem concern: finishing a pending label before an interaction mode
 * changes is an ordering rule of `mermaid/edit.ts`, and switching a table's
 * rendered form is a document edit of `spreadsheet/table/table.ts`.
 */
export interface BlockModeHandlers {
  /** Enter the interaction axis, in that subsystem's own order. */
  enter?: (view: EditorView, pos: number) => void
  /** Leave it, the same way — the ladder's third step, and the active control. */
  exit?: (view: EditorView, pos: number) => void
  /** Toggle it, from either end — the cluster's interaction button, and the menu. */
  toggle?: (view: EditorView, pos: number) => void
  /** What this block calls its interaction axis, where the default verbs do not fit. */
  labels?: InteractionLabels
  /**
   * Told that the record now names this form, so the owning subsystem can do what
   * only it can.
   *
   * A notification, **not** an entry point: the record write has already happened
   * and been dispatched by the time this runs, so a handler that wrote the record
   * again would undo the caller's own transition — and one that delegated back
   * would recurse. It exists because a sheet is a *live* editing surface: taking
   * one deselects the table, because a `NodeSelection` on a block means typing
   * replaces the block, and focuses the grid. Neither is the record's business.
   *
   * It is a quarter of what this hook was before the form moved onto the record.
   * The reading half is gone because the record answers that now, and the writing
   * half because the record *is* the write.
   */
  forms?: {
    /** `pos` is now drawn in `form`; do whatever that form's surface needs. */
    entered?: (view: EditorView, pos: number, form: string) => void
  }
}

export const BLOCK_MODE_HANDLERS: Record<string, BlockModeHandlers> = {}

/**
 * What a block calls its interaction axis — **three words, and they are not
 * interchangeable**.
 *
 * The two *controls* name the step a press takes, because every button in the
 * cluster names the step it goes to: a diagram resting shows `Edit` and an edited
 * diagram shows `Done`, so the button always reads as what it will do. The third
 * word is the engaged **state**'s own name, and it is what the status chip shows —
 * and for most block types it happens to be the same word as `idle`, because `Edit`
 * names both the act and the mode and nothing needs more.
 *
 * That coincidence is not free, and it is the whole reason this is a declaration
 * rather than three hardcoded strings. Decrypting a secret and editing a diagram are
 * **the same axis** — one working state, one gesture, one keyboard — and not the
 * same act, so this block says `Unlock` / `Lock` where a diagram says `Edit` /
 * `Done`. A vocabulary with one word per axis cannot say both, and a type forced
 * through the wrong one is how an encrypted block's tooltip came to talk about
 * diagrams.
 */
export interface InteractionLabels {
  /** The control while the axis is at rest — `Edit`. */
  idle: string
  /** The control while it is engaged — `Done`. */
  active: string
  /** The engaged state's own name, which the chip shows — `Edit`, *not* `Done`. */
  engaged: string
}

/**
 * What an interactive block says when it declares no vocabulary of its own: a
 * diagram's editing layer, and the answer for any type added to
 * `INTERACTIVE_BLOCKS` without thinking about words.
 */
const DEFAULT_INTERACTION_LABELS: InteractionLabels = {
  idle: 'Edit',
  active: 'Done',
  engaged: 'Edit',
}

/**
 * The three names of `type`'s interaction axis, and **the one accessor all three
 * surfaces read** — the cluster's button, the context menu's item and the status
 * chip.
 *
 * Defaulting here rather than at each call site is what makes the promise the chip's
 * comment already makes for a table's forms ("the chip, the cluster button and the
 * context menu cannot drift into three spellings of the same word") true of this
 * axis too. A block type renames its axis in one object and every surface follows.
 */
export function interactionLabels(type: string): InteractionLabels {
  return BLOCK_MODE_HANDLERS[type]?.labels ?? DEFAULT_INTERACTION_LABELS
}

/**
 * **The picture of the same axis**, paired with `interactionLabels` and read by
 * the same button.
 *
 * It is a second table rather than a field on `InteractionLabels` because the
 * labels are *words* and this is *art*: the context menu and the chip read the
 * first and can have nothing to say about the second. What ties them together is
 * that both are looked up by block type, on the same key, in the same repaint —
 * so a type that renames its axis without a picture gets the default pencil,
 * which is wrong-looking rather than wrong.
 */
interface ControlFaces {
  idle: string
  active: string
}

/** A pencil while idle, a tick once engaged — an editing layer, generically. */
const DEFAULT_INTERACTION_FACES: ControlFaces = {
  idle: EDIT_ICON,
  active: CHECK_ICON,
}

const INTERACTION_FACES: Record<string, ControlFaces> = {
  // A secret says Unlock/Lock, so it draws an open and a closed padlock.
  encrypted_block: { idle: UNLOCK_ICON, active: LOCK_ICON },
}


/** Clicks an editor's mode gesture has already answered, so no outer editor answers again. */
const claimedGestures = new WeakSet<Event>()

export const blockModePlugin = new Plugin<BlockMode | null>({
  key: BLOCK_MODE_KEY,
  props: {
    decorations: (state: EditorState): DecorationSet => {
      const decos = blockModeDecorations(state)
      return decos.length ? DecorationSet.create(state.doc, decos) : DecorationSet.empty
    },
  },
  view(view: EditorView) {
    const onClick = (event: MouseEvent): void => {
      // **One press, one editor: the innermost.** An unlocked encrypted block is an
      // editor inside this one, and its scroller is inside ours, so the same click
      // bubbles to both listeners — the reveal's first. Without the claim an Alt+click
      // on a cell in a reveal opened the sheet *and* toggled the encrypted block shut
      // around it. (Slow saves used to hide this: the block stayed on screen while
      // its lock awaited PBKDF2.)
      // Claimed only by the editor the press is *in*: editors can share a scroller,
      // and one that the press is not in must leave it for the one it is.
      if (claimedGestures.has(event)) return
      const target = event.target
      if (target instanceof Node && (target === view.dom.parentElement || view.dom.contains(target))) {
        claimedGestures.add(event)
      }
      blockModeGesture(view, event)
    }
    // The editor's *scroll container*: the editor's own box is only as tall as
    // its content, so a document that is one short block leaves the white space
    // under it on the scroller, where a `view.dom` listener sees nothing — and
    // that space is where a click aimed at the page *under* a lone board lands.
    // It is the scroller and not `document` (which the old table handler could
    // afford) so that an Alt+click in a dialog sitting on top of the editor
    // cannot reach through it.
    // `Document` is in the union for a mount into a fragment or a shadow root,
    // which ProseMirror allows and which has no `parentElement`.
    const host = view.dom.parentElement ?? document
    host.addEventListener('click', onClick as EventListener)
    return { destroy: () => host.removeEventListener('click', onClick as EventListener) }
  },
  state: {
    init: (): BlockMode | null => null,
    /**
     * One invalidation policy for every mode, taken from the strictest of the
     * three this replaces.
     *
     * The position is mapped **forwards** (`assoc` 1), and the direction is the
     * point: a block's position is a *block start*, so an insertion landing
     * exactly on it has to push the recorded position along with its own block
     * rather than leave it on the block that was inserted. ProseMirror ignores
     * the association at a replacement boundary anyway (`StepMap._map` pins
     * `side` to -1 when the position is the range's start), so this costs
     * nothing: a block being rewritten in place maps to its own start either
     * way, and the old source-mode policy — a bounds check and nothing else —
     * simply parked the record on whatever shifted into it.
     */
    apply(tr: Transaction, prev: BlockMode | null): BlockMode | null {
      const meta = tr.getMeta(BLOCK_MODE_KEY)
      if (meta !== undefined) return meta
      if (prev === null) return prev
      const pos = tr.mapping.map(prev.pos, 1)
      if (pos >= tr.doc.content.size) return null
      const node = tr.doc.nodeAt(pos)
      if (node === null || !supportsMode(node, prev)) return null
      return pos === prev.pos ? prev : { ...prev, pos }
    },
  },
})

/**
 * Write the record into `tr`. Subsystems whose mode is their own set it here
 * rather than minting a registry of their own (`mermaid/node-view.ts`), which is the
 * whole of what "one record" means.
 */
export function setBlockMode(tr: Transaction, mode: BlockMode | null): void {
  tr.setMeta(BLOCK_MODE_KEY, mode)
}

/**
 * Record a mode for the block at `pos`, stamping the record with that block's
 * node type so `apply` can still recognise it after the document moves. A block
 * that is not there, or cannot take the mode, releases the record instead.
 */
/**
 * Record a mode for the block at `pos`, stamping the record with that block's
 * node type so `apply` can still recognise it after the document moves. A block
 * that is not there, or cannot take the mode, releases the record instead.
 *
 * `state` is the state `tr` was built from, and it is here for one reason: **a
 * form is sticky.** A caller that says nothing about the form keeps the one the
 * block already has, so entering a table's source form does not quietly turn it
 * back into plain text on the way out. That is the whole of what carrying a form
 * across a source round-trip needs, and it used to need a hand-written carry of
 * an attribute for exactly this reason (§4.3).
 *
 * Every caller has the view it is building `tr` from, so there is no case where
 * the state is unavailable and the form has to be dropped.
 */
export function setBlockModeAt(
  state: EditorState,
  tr: Transaction,
  pos: number,
  changes: { representation?: Representation; interaction?: Interaction; form?: string },
): void {
  const node = tr.doc.nodeAt(pos)
  if (node === null) {
    setBlockMode(tr, null)
    return
  }
  const descriptor = blockModeFor(node)
  const representation = changes.representation ?? 'visual'
  const interaction = changes.interaction ?? 'viewing'
  if ((representation === 'source' && !descriptor.representation)
    || (interaction === 'editing' && descriptor.interaction === 'none')) {
    setBlockMode(tr, null)
    return
  }
  const named = changes.form
  const kept = modeFor(state, pos)?.form
  const form = named === undefined ? kept : formId(descriptor, named)
  // **Taking a mode drops the selection.** A mode is a fresh start on one block, and
  // carrying a document-wide selection into it is what made the mode's mark
  // invisible: with everything selected, *every* block wore the selection outline, and
  // the dashed one underneath it was never seen. Selection wins the shared `outline`
  // property (§7.2), so a mode on a still-selected block reads as merely selected.
  //
  // Collapsed rather than cleared, and to the nearest text position at the block's
  // own start, because a mode needs a caret: `enterSourceMode` refines this into its
  // buffer immediately afterwards, `enterSpreadsheetMode` focuses the grid, and a
  // diagram's edit mode places its own. Doing it here rather than in each of those
  // is the point — this is the one place every route into a mode goes through, and a
  // per-subscriber version is a list that grows a gap.
  //
  // Skipped when the selection is already collapsed *inside* this block, so a route
  // that has deliberately placed a caret there is not fought over.
  if (!tr.selection.empty && !selectionIsInside(tr, pos, node.nodeSize)) {
    tr.setSelection(TextSelection.near(tr.doc.resolve(Math.min(pos, tr.doc.content.size))))
  }
  setBlockMode(tr, { pos, type: node.type.name, representation, interaction, form })
}

/** Is `tr`'s selection a collapsed caret within the block at `pos`? */
function selectionIsInside(tr: Transaction, pos: number, size: number): boolean {
  const sel = tr.selection
  return sel.empty && sel.from >= pos && sel.from <= pos + size
}

/** The stored form for `form`, or undefined when it is the block's own default. */
function formId(descriptor: BlockModeDescriptor, form: string): string | undefined {
  return isDefaultForm(descriptor, form) ? undefined : form
}

/**
 * Put the block at `pos` into the named rendered form, taking or releasing the
 * one record as that requires.
 *
 * A form in the block's **default** is its rendering rather than a mode, so it
 * releases the record instead of taking it — which is the whole of why a document
 * may hold any number of tables while only one of them may be a sheet.
 *
 * A form is only ever held by a block that is being *viewed*, so asking for a
 * form of a block in its source form is a no-op: the value is still remembered
 * there (the record keeps it), it is simply not drawn.
 *
 * Everything else about a block is dropped, because the record holds one block:
 * a table that was in its source form and is asked for a sheet comes back
 * rendered, as a sheet.
 */
export function setBlockForm(view: EditorView, pos: number, form: string): void {
  const node = view.state.doc.nodeAt(pos)
  if (node === null) return
  const type = node.type.name
  const descriptor = blockModeFor(node)
  const mode = modeFor(view.state, pos)
  const tr = view.state.tr
  if (form === defaultFormOf(descriptor)) {
    // The block's own rendering: the record goes, and it goes *entirely*. A
    // formless record naming a block that is merely being viewed is not a
    // weaker version of the same thing — it is a block in the one slot that
    // nothing else may occupy, which is exactly what the slot is for.
    if (mode === null || mode.form === undefined) return
    if (mode.representation === 'visual' && mode.interaction === 'viewing') {
      setBlockMode(tr, null)
    } else {
      const { form: _released, ...rest } = mode
      setBlockMode(tr, rest)
    }
  } else {
    setBlockModeAt(view.state, tr, pos, { form })
  }
  view.dispatch(tr)
  BLOCK_MODE_HANDLERS[type]?.forms?.entered?.(view, pos, form)
}

/** The form the block at `pos` is drawn in, default included. */
export function blockFormOf(state: EditorState, pos: number | undefined): string | undefined {
  if (pos === undefined) return undefined
  const node = state.doc.nodeAt(pos)
  return node === null ? undefined : defaultFormOf(blockModeFor(node))
}

/** The non-default form the record names for `pos`, if any. */
export function blockFormMode(state: EditorState, pos: number | undefined): string | undefined {
  return pos === undefined ? undefined : modeFor(state, pos)?.form
}

/**
 * The **focus path**: the block the reader is working in, and every block that
 * contains it, up to the root.
 *
 * One path and not one block, and the reason is §2.4's exclusivity meeting §2.6's
 * sub-document. A table held as a sheet *inside* an unlocked encrypted block is a
 * working state in the reveal's editor, while the reveal itself is a working state
 * in the outer one — two rungs, one of them in a different document. The old one-slot
 * `holder` could not say that: it named the *deepest* editor, so releasing the outer
 * editor's record from inside the inner one would **lock the block the sheet lives
 * in**. That was unreachable while a reveal held no record; it is exactly what a
 * reveal holding one makes reachable.
 *
 * **The chain lives here, not in the record, and that placement is the decision.**
 * The record names one block in one document; a path through several documents is not
 * that. Putting a chain in per-editor plugin state would have every editor claiming a
 * focus that is not its own and repainting on a change it did not cause — the exact
 * coupling `blockModePlugin` was written to avoid.
 *
 * **The chain is for exclusivity and nothing else.** Each editor's own record already answers
 * for its own document at every level, so the only question two editors have to agree about is
 * *which* one holds the focus — and that is why it holds views and the record does not.
 *
 * The surface is four functions:
 *
 * - `keepOneNonVisualBlock(view, above)` — publish this editor's rung and release
 *   any rival chain. Called from the one `dispatchTransaction` every editor shares.
 * - `extendFocusPath` / `dropFocusPath` — the two halves of publishing and forgetting.
 * - `rivalChains(view)` — who competes, which is everything that is not this chain.
 */
interface FocusRung {
  view: EditorView
  pos: number
  type: string
}

/** Every editor's chain, root first. */
const focusChains = new Map<EditorView, FocusRung[]>()

/**
 * Drop the chains of editors that no longer exist.
 *
 * `view.isDestroyed` is ProseMirror's own answer, which is the question — not
 * `dom.isConnected`, which a destroyed view can still answer yes to, because destroying
 * a view does not detach its DOM. A stale entry is not a wasted comparison: a dead
 * editor left in the map is a *rival* of everything, so the next working state anywhere
 * on the page tries to release it, and whether that works depends on a DOM that no
 * longer belongs to anything.
 *
 * Pruned on every publish, so it cannot leak: the chain map is written on every
 * transaction and this is the only way it grows.
 */
function pruneChains(): void {
  for (const [view] of focusChains) {
    if (view.isDestroyed) focusChains.delete(view)
  }
}

/**
 * Publish this editor's chain: its own focused block, and the block above it when
 * this editor is nested.
 *
 * `above` is what a nested editor knows and its parent does not — the reveal's node
 * view has its own `getPos()` in the outer document — and it is what makes this
 * editor a *rung* of the page's focus path rather than the root of a rival one.
 * Publishing it is what stops a sheet opened inside an open encrypted block from
 * releasing that block's record, which would lock the very thing the sheet lives in.
 *
 * Idempotent by design: this is called from `dispatchTransaction`, so every keystroke
 * re-publishes the same chain.
 */
export function extendFocusPath(
  view: EditorView,
  above?: { view: EditorView; pos: number; type: string },
): void {
  pruneChains()
  const mode = currentBlockMode(view.state)
  if (mode === null) {
    focusChains.delete(view)
    return
  }
  const own: FocusRung = { view, pos: mode.pos, type: mode.type }
  focusChains.set(view, above === undefined
    ? [own]
    : [{ view: above.view, pos: above.pos, type: above.type }, own])
}

/** Forget `view`'s chain: it has dropped its record. */
export function dropFocusPath(view: EditorView): void {
  focusChains.delete(view)
}

/** Forget everything this module knows about a view that has gone away. */
export function forgetView(view: EditorView): void {
  const chain = focusChains.get(view)
  focusChains.delete(view)
  // **A destroyed editor cannot be the deepest rung any more**, so the block it lived in
  // is the deepest again — and if that block's record outlives the editor, it would keep
  // no outline with nothing inside it to justify one. The published chain is the only
  // thing that remembers what was above it, so it is read before it is dropped.
  if (chain !== undefined && chain.length > 1) markFocusDeeper(chain[0], false)
}

/**
 * `view`'s chain, root first.
 *
 * **Falls back to the record it is holding right now**, which is not a nicety. The
 * first transaction that takes a mode asks for its rivals *before* it has published
 * its own chain — `keepOneNonVisualBlock` releases, then publishes — and with an empty
 * chain every comparison reads as "same path", so the very editor that just took the
 * page's working state would find no rival to release.
 */
export function chainOf(view: EditorView): readonly FocusRung[] {
  const published = focusChains.get(view)
  if (published !== undefined) return published
  const mode = currentBlockMode(view.state)
  return mode === null ? [] : [{ view, pos: mode.pos, type: mode.type }]
}

/**
 * Do two chains describe one path, rather than two?
 *
 * Compared **as rungs, not as editors**, and that is the whole of what stops a
 * nested editor looking like a rival of the document it lives in. A reveal's chain
 * is `[the encrypted block, in the outer document] ++ [the sheet, in the reveal]`,
 * and the outer document's is `[the same encrypted block]`; the two agree on their
 * first rung, so they are one path with a descendant, and the second is free to work
 * without disturbing the first. Comparing by editor reported the reveal as a rival
 * of its own parent, and **every transaction in the outer document closed the block
 * out from under it** — which is precisely the case the chain exists to survive.
 */
function samePath(a: readonly FocusRung[], b: readonly FocusRung[]): boolean {
  const shared = Math.min(a.length, b.length)
  for (let i = 0; i < shared; i++) {
    if (a[i]!.view !== b[i]!.view || a[i]!.pos !== b[i]!.pos) return false
  }
  return true
}

/**
 * Every chain on the page that is not `view`'s own, **deepest rung first**.
 *
 * Deepest first because a chain is a path *out*: a sheet inside a block has to be
 * put back before the block holding it is locked, or the block is torn out from
 * under a grid that is still live.
 *
 * Every rung is released, not only the one in the editor that published it: putting
 * the outer block back is the outer document's job and putting the inner sheet back
 * is the reveal's, and the close that actually matters — destroying a reveal's
 * nested editor — belongs to the node view that owns that editor and to nobody else.
 */
export function rivalChains(view: EditorView): FocusRung[][] {
  pruneChains()
  const mine = chainOf(view)
  const out: FocusRung[][] = []
  for (const [other, chain] of focusChains) {
    if (other === view || chain.length === 0) continue
    if (samePath(mine, chain)) continue
    out.push([...chain].reverse())
  }
  return out
}

/**
 * Keep the page to **one focus path**, from an editor's `dispatchTransaction`.
 *
 * This is the whole cross-editor mechanism, and it is one function called after
 * every transaction rather than a list of the routes that can take a mode: the
 * Alt+click gesture, the cluster's buttons, the keymap, the context menu and a
 * node view's own `enterDiagramEditMode` are five today and a sixth is a bug.
 *
 * **A descendant extends the chain; only a rival competes.** `releaseOtherEditors`
 * releases editors whose chain is not this one's, so taking a sheet *inside* an open
 * encrypted block keeps the block open — which is the whole reason the record is a
 * path rather than a slot, and the case the old one-`holder` version got wrong by
 * construction: it would have released the outer editor, whose record *is* the open
 * block, and locked the very thing the sheet was opened in.
 *
 * **An editor that does not call this opts out of the rule**, silently — nothing
 * about it is invalid, it simply never publishes a rung and so can never be
 * released from one. That is a real caveat and the reason it is stated here rather
 * than left to be discovered: every editor in the app comes from
 * `createBlockEditor`, which calls it, so there is exactly one place to remember.
 *
 * `above` is published by the same call and is the one thing a nested editor knows
 * that this one does not: the block it lives in.
 */
export function keepOneNonVisualBlock(
  view: EditorView,
  above?: { view: EditorView; pos: number; type: string },
): void {
  // **Publish, then release** — and the order is the whole of the nested case. Until
  // this editor has published its chain, all it has is its own rung, which shares no
  // root with the parent it lives in and therefore looks like a *rival* of it: a
  // sheet opened inside an open encrypted block would release that block, and
  // releasing its record is locking it. Asking "who competes with me" is only a
  // meaningful question once "me" is the path I am actually in.
  extendFocusPath(view, above)
  releaseOtherEditors(view)
  // **Then tell the block above where the reader is**, which is this call's one other job
  // and the reason it is here rather than inside `extendFocusPath`: the flag is about the
  // *block above*, so it has to be written on that editor, and it has to be written after
  // this editor's own record has settled — the dispatch that took it has already run by
  // the time this is called.
  markFocusDeeper(above, currentBlockMode(view.state) !== null)
}

/**
 * Write (or clear) "the focus is deeper than the block above", on the editor that owns it.
 *
 * **Only when it changes**, and that is not an optimisation: the write is a transaction on
 * another editor, whose own `dispatchTransaction` calls this function again with *its*
 * parent link, so a write on every keystroke would be a write on every keystroke for ever.
 * Idempotent, it converges — the inner editor says it, the outer notices it is already
 * said, and the chain stops.
 */
function markFocusDeeper(above: { view: EditorView; pos: number } | undefined, deeper: boolean): void {
  if (above === undefined || above.view.isDestroyed) return
  if (focusIsDeeper(above.view.state) === deeper) return
  above.view.dispatch(above.view.state.tr.setMeta(DEEPER_FOCUS_KEY, deeper))
}

/**
 * Release every chain that is not `view`'s own, so the caller's next transaction
 * can take the page's one working state without two blocks being in one at once.
 *
 * Called from the one `dispatchTransaction` every editor shares (`editor.ts`),
 * after the transaction has been applied, rather than from each route that takes
 * a mode. That placement is the point: a mode can be taken by the Alt+click
 * gesture, by the cluster's buttons, by the keymap, by the context menu, or by a
 * node view's own `enterDiagramEditMode`, and a list of them is a list that will
 * grow a gap.
 *
 * The release goes through `leaveBlockMode`, so a block being dropped out of its
 * source form has its buffer committed rather than discarded — the same rule §3
 * puts on every other route out. Not through `exitBlockMode`, which is the Escape
 * rung and would leave an editing layer or a sheet exactly where they were, which
 * would be no release at all.
 *
 * Whichever editor takes a mode last wins, which is what makes the gesture feel
 * like a decision rather than a refusal: the one you just did is the one that
 * counts, and the earlier one is committed and put back.
 */
export function releaseOtherEditors(view: EditorView): void {
  for (const chain of rivalChains(view)) {
    for (const rung of chain) {
      // A rung whose editor has gone away (a closed tab, a document swap, a re-locked
      // block) cannot be dispatched to, and holding a dead reference must not stop the
      // page.
      if (rung.view.isDestroyed) continue
      leaveBlockMode(rung.view, rung.pos)
    }
  }
}



export function currentBlockMode(state: EditorState): BlockMode | null {
  return BLOCK_MODE_KEY.getState(state) ?? null
}

/** The mode of the block at `pos`, or null when some *other* block holds the record. */
export function modeFor(state: EditorState, pos: number | undefined): BlockMode | null {
  if (pos === undefined) return null
  const mode = currentBlockMode(state)
  return mode !== null && mode.pos === pos ? mode : null
}


/**
 * A click Chrome already owns: a button, a text field, a link, a diagram's own
 * layer. Such a click is the control's own business — Alt+click on a button is
 * that button's, not a request about the block it happens to sit on.
 *
 * The two diagram classes are spelled out rather than imported from
 * `mermaid/edit.ts`, which would put the whole rendering library behind this
 * module; they are the chrome layer's public names, and the kanban builder and
 * the diagram's `stopEvent` match the same ones.
 *
 * **A CodeMirror is deliberately *not* on this list**, which it was, and which
 * cost the gesture two whole blocks. A block in its source form is a raw-markdown
 * editor, so a click in one looked like a click in a text field; but so is a
 * **code block's visual form**, and a *code block's text is the entire block* —
 * claiming it meant Alt+click did nothing on the one block type a reader most
 * wants to see as markdown, aimed at the only part of it anyone clicks. It then
 * cost the gesture its own way back out: the block that Alt+click had just opened
 * could not be Alt+clicked closed, because by then its editor *was* the source
 * form and so was claimed. A toggle that can only be entered is not a toggle.
 *
 * What Alt+click does inside a buffer is the block's, and that is the right
 * answer for a modifier gesture: a raw-markdown editor is selected with a plain
 * drag or double click, so Alt+click there is nobody's business but the block's.
 * The genuinely interactive fields are still claimed, and each is a real control
 * — `input`/`textarea` for a masked field or a table cell editor, and the
 * diagram's own label field and kanban composers, which are the modes' fields.
 */
function chromeOwnsClick(event: MouseEvent): boolean {
  return (
    event.target instanceof Element &&
    event.target.closest(
      'a[href], button, input, textarea, select, .block-controls,'
      + ' .mermaid-kanban-chrome, .mermaid-edit-field',
    ) !== null
  )
}


/**
 * The Alt+click gesture (§5.2), for every block type at once: **toggle the block
 * under the pointer between the two modes it has.**
 *
 * What "two modes" means is the descriptor's answer, not a fixed list:
 *
 * - **a block with an edit step toggles that step** — a diagram's editing layer,
 *   a table's sheet: **visual ⇄ edit**, in both directions, and *never* into its
 *   source form. Source is not on this gesture's list at all; it is what
 *   `Ctrl+Shift+E` and the cluster's **Source** button are for, and the reason it
 *   is kept off is that going out through Source is not free — it commits the
 *   buffer, re-parses the block and re-renders the drawing. A toggle that had to
 *   walk through it to reach its own other end was the complaint, not the fix.
 * - **a block with no edit step toggles visual ⇄ source**, which is every
 *   paragraph, heading, list and code block.
 *
 * **A block already in its source form is committed and left**, whichever kind of
 * block it is. Alt+click has always been the way out of a raw-markdown buffer —
 * it is aimed at the buffer itself, and `chromeOwnsClick` deliberately does not
 * claim CodeMirror — so the gesture that opens a code block's source has to be
 * the gesture that closes it. A table keeps the form it left, since a form is
 * sticky (§4.3), so a sheet table Alt+clicked into source comes back a sheet.
 *
 * `Alt+Shift+click` used to walk the same three steps the other way. It does not
 * any more: with every pair of modes two-way, a backwards gesture had nothing
 * left to be backwards *from*, and Shift is not read here at all — it is an
 * ignored modifier, so Alt+Shift+click is exactly Alt+click.
 *
 * **The gesture acts on the block it names, and on nothing else.** A press that
 * names no block does nothing, and neither does one naming a block that has no
 * modes to toggle (a raw code block, which *is* its source form and so has one state).
 *
 * That used to be a fallback that finished whatever was open, and it looked like the
 * cheap way out of a working state: a click anywhere on the page, without having to find
 * the block that opened it. It was also **one press that ended the state of the block a
 * reader was in and that a reader could reasonably expect to begin another's** — and the
 * two together is how a sheet got closed by a press aimed at whatever was behind it.
 * A press below a lone board lands on the scroller and names nothing, which is the
 * same case. **Every way out that was designed is still there:** **Escape** (§5.3's
 * ladder), the block's own **Done** / **Lock** button, Alt+click *on the block*, and
 * leaving the tab. Moving from one block to another costs two presses — the first ends
 * the state of the one you were in, the second opens the other — which is what a
 * deliberate move looks like.
 *
 * The click is never swallowed — a word to select, a caret to place and a cell to
 * mark all still happen, which is the whole reason the mode gestures moved off
 * double click in the first place.
 */
export function blockModeGesture(view: EditorView, event: MouseEvent): boolean {
  if (!event.altKey || event.button !== 0) return false
  if (chromeOwnsClick(event)) return false
  // **The press is classified, not sniffed** (§`frontend/editor/blocks/press.ts`): the gesture acts on a block and
  // on nothing else, and `pressTarget` is the one answer to "which block is that?".
  const press = pressTarget(view, event)
  // **Alt+click is one gesture with one meaning: the mode.** On a block, it toggles the mode that
  // block has. Anywhere else — the white space — it **closes**, which is the only thing a press
  // that names no block can sensibly mean, and the only way out of a working state that does not
  // require aiming at the block you are already in.
  //
  // It was a fallback once, removed as "a press aimed at some other block closed a live sheet" —
  // which was a real complaint, and the fix was never to forbid the gesture but to give it one
  // meaning: *it closes, and that is what a press that names nothing is for.* Alt+click has no
  // other meaning in the app, so this is the whole of it.
  if (press.kind === 'content' || press.kind === 'frame' || press.kind === 'margin') {
    return toggleBlockModeFromGesture(view, press.pos)
  }
  if (press.kind === 'space' || press.kind === 'none') {
    return leaveBlockMode(view)
  }
  return false
}



/**
 * Toggle the block at `pos` between the two modes it has, and report whether the
 * block has modes to toggle at all.
 *
 * Which two is the descriptor's answer, and the two cases are not variants of
 * one thing — they are the two shapes of block the app has:
 *
 * - **a block with an edit step toggles that step.** A diagram's editing layer
 *   (`interaction: 'toggle'`) and a table's sheet (`forms`) are the same step in
 *   §5.1's vocabulary, so the gesture is `visual ⇄ edit` for both, and it is the
 *   subsystem's own handler that says which: a diagram's `enter`/`exit` and a
 *   table's `setBlockForm`. Neither is a walk *through* source to reach its own
 *   other end, which is the whole of what changed: leaving a diagram's edit mode
 *   used to commit its source buffer and re-render the drawing on the way, so a
 *   gesture whose job was "put this back" cost a document edit.
 * - **a block with no edit step toggles its representation**, `visual ⇄ source`,
 *   which is every paragraph, heading, list and code block.
 *
 * The checks fall through rather than being exclusive, so a block that carried
 * both an interaction axis and a form would spend its edit step on the form
 * first — the same order the old three-step cycle used, kept so a block type
 * gaining an axis does not change what Alt+click does to the form it already
 * had.
 *
 * Three transitions carry the ordering rule of §3 with them:
 *
 * - **source → visual**, from either direction of the toggle, and the one case
 *   shared by both kinds of block: the buffer is the only copy of what was typed
 *   there, so this has to be `exitBlockMode` (which commits it) rather than a
 *   plain record write. A form is sticky (§4.3), so a sheet table Alt+clicked
 *   into its source form comes back a sheet, and the next Alt+click puts it back
 *   to plain text — the toggle's own two ends, in the order the press asked for.
 * - **editing → visual**, for a diagram. The subsystem's own `exit` runs, which
 *   accepts a pending diagram field: `enterSourceMode` could not do it (it is in
 *   the other direction of the import, and finishing a field is a commit rather
 *   than a mode change), and a field accepted after the mode moved commits to a
 *   block that is no longer editable.
 * - **visual → editing**, for the same block, through the same handler.
 */
export function toggleBlockModeFromGesture(view: EditorView, pos: number): boolean {
  const node = view.state.doc.nodeAt(pos)
  if (node === null) return false
  const type = node.type.name
  const descriptor = blockModeFor(node)
  if (!descriptor.representation) return false

  const mode = modeFor(view.state, pos)

  // A block in its source form is being shown as markdown, which is neither of
  // the two modes this gesture toggles — so it is the way *out*, whichever kind
  // of block it is, and it commits rather than forgets. `exitBlockMode` is the
  // right function for it, and not by accident: this is the same rung Escape
  // pulls (§5.3), because the two questions are the same one — a raw-markdown
  // buffer you opened and do not want.
  if (mode?.representation === 'source') {
    exitBlockMode(view)
    return true
  }

  if (mode?.interaction === 'editing') {
    BLOCK_MODE_HANDLERS[type]?.exit?.(view, pos)
    return true
  }

  // Visual, on a block that has an edit step: take it. The form is checked
  // first for a block carrying both, and `setBlockForm` releases the record
  // outright for a table's default form, which is what makes text ⇄ sheet a
  // toggle of two states rather than a step somewhere in a longer list.
  if (descriptor.forms !== undefined) {
    const current = mode?.form ?? defaultFormOf(descriptor)
    const other = descriptor.forms.find((entry) => entry.id !== current)
    if (other !== undefined) {
      setBlockForm(view, pos, other.id)
      return true
    }
  }
  if (descriptor.interaction === 'toggle') {
    BLOCK_MODE_HANDLERS[type]?.enter?.(view, pos)
    return true
  }
  enterSourceMode(view, pos)
  return true
}

/**
 * Put the block at `pos` into a mode.
 *
 * The ordering rule is not here but in the two entries below it, and it is the
 * same one: commit the outgoing source block, *then* build this transaction,
 * *then* dispatch it. Every route in the app goes through one of these, so no
 * route can move the record while an edit is still sitting in a buffer.
 */
export function enterBlockMode(
  view: EditorView,
  pos: number,
  changes: { representation?: Representation; interaction?: Interaction },
): void {
  if (changes.representation === 'source') {
    enterSourceMode(view, pos)
    return
  }
  if (changes.interaction === 'editing') {
    const node = view.state.doc.nodeAt(pos)
    const enter = node === null ? undefined : BLOCK_MODE_HANDLERS[node.type.name]?.enter
    enter?.(view, pos)
  }
}

/**
 * The **Escape** rung of the ladder (§5.3): leave a block's **source** form, and
 * nothing else.
 *
 * This is deliberately narrower than "leave whatever this block is in", and the
 * narrowing is the point rather than a gap. Escape is a *cancel*, and the only
 * mode of a block's that reads as a cancel is a raw-markdown editor you opened
 * and do not want: it has a buffer whose only copy of what you typed lives in a
 * CodeMirror instance, so committing it **is** the exit, and discarding it is the
 * bug §1.5 exists about.
 *
 * A block's other mode is **not** Escape's to undo. Leaving a diagram's editing
 * layer, or dropping a sheet back to plain text, are moves between modes rather
 * than cancellations, so they belong to the Alt+click toggle (§5.2) and to the
 * controls on the block. Escape hands on instead — which is what keeps a cell
 * editor, a kanban field and a menu able to claim it first without a mode handler
 * getting in front of them.
 *
 * Returns whether it did anything, so the ladder's last rung can hand Escape on to
 * every other handler.
 */
export function exitBlockMode(view: EditorView): boolean {
  const mode = currentBlockMode(view.state)
  if (mode === null) return false
  if (mode.representation !== 'source') return false
  return commitSourceMode(view)
}

/**
 * Leave whatever non-default state the block at `pos` is in, whichever way round
 * that is, and what the page's one-slot rule releases through (§2.1).
 *
 * Where `exitBlockMode` is Escape and only Escape, this is whichever way *out* a
 * block's mode goes: source commits, an editing layer finishes accepting what was
 * typed, and a form goes back to the block's rendering. A block that is merely
 * being viewed is left alone and reported as such, so the gesture that calls this
 * does not consume a click that was not about anything.
 */
export function leaveBlockMode(view: EditorView, pos?: number): boolean {
  // **With no `pos`, it closes whatever the record holds** — which is what `Alt`+click needs,
  // because a press that names no block has no position to hand and the gesture's whole job is
  // to close. With one, the early-out keeps a caller that aimed at a block from closing some
  // *other* block's mode.
  if (pos !== undefined && modeFor(view.state, pos) === null) return false
  const mode = currentBlockMode(view.state)
  if (mode === null) return false
  if (mode.representation === 'source') return commitSourceMode(view)
  if (mode.interaction === 'editing') {
    const exit = BLOCK_MODE_HANDLERS[mode.type]?.exit
    if (exit !== undefined) {
      exit(view, mode.pos)
      return true
    }
  }
  view.dispatch(view.state.tr.setMeta(BLOCK_MODE_KEY, null))
  return true
}

/**
 * The block that **used to** hold this editor's record, released — because the slot has
 * already moved on to a *different* block.
 *
 * **This is the same release `leaveBlockMode` performs, and it cannot be `leaveBlockMode`.**
 * That function's early-out (`modeFor(state, pos) === null`) exists so a caller that aimed at
 * a block cannot close some *other* block's mode — and by the time a block has been displaced
 * it is by definition not the one holding the record, so that early-out refuses exactly the
 * call this needs. Hence the mode is handed in: it is the state that was there, read before
 * the transaction that took it.
 *
 * **Why it is needed at all is the withdrawn overlay.** The record is one slot per editor, and
 * `releaseOtherEditors` arbitrates only *between* editors — two blocks in one document never met
 * there. A working state was therefore *displaced* rather than released: an overlay that faded
 * the document refused the press that could have done it, so nothing ever found out. With the
 * overlay gone the press is ordinary, and opening a paragraph's Source beside an open block left
 * the reveal on screen with no record and no way to Lock it.
 */
export function releaseDisplacedBlock(view: EditorView, displaced: BlockMode): void {
  // A source form's buffer is read on the way *in*, by `releaseSourceBlock`, because the buffer
  // only exists while the block holds the record. Nothing is left here to commit.
  if (displaced.representation === 'source') return
  // An editing layer is **not** drawn from the record: an open block owns a nested editor and a
  // diagram owns its own editing chrome, so only the subsystem can tear either down. This is the
  // one case that needs a call.
  if (displaced.interaction === 'editing') {
    BLOCK_MODE_HANDLERS[displaced.type]?.exit?.(view, displaced.pos)
  }
  // **A form is drawn from the record, and the record has already moved.** A sheet's teardown is
  // the record naming another block, so this function has nothing to do for one — and the obvious
  // thing to write, `setMeta(BLOCK_MODE_KEY, null)`, would be the bug: the slot belongs to the
  // block that *took* it, and clearing it here left the reader with no mode at all and the
  // paragraph that had just opened its markdown closing again.
}

/** Toggle one axis of the block at `pos`, in both directions. */
export function toggleBlockMode(
  view: EditorView,
  pos: number,
  axis: 'representation' | 'interaction',
): void {
  if (axis === 'representation') {
    toggleSourceMode(view, pos)
    return
  }
  const node = view.state.doc.nodeAt(pos)
  if (node === null) return
  BLOCK_MODE_HANDLERS[node.type.name]?.toggle?.(view, pos)
}

/**
 * Set a caret (collapsed text selection) near `pos`, preferring `pos` itself.
 * `replaceWith`/`delete` behind the block attrs remap a caret that sat inside
 * the replaced node onto the node's *end*; when that endpoint does not point
 * into inline content, `TextSelection.map` snaps forward via `Selection.near`
 * and lands on the next selectable node — e.g. a table directly below, which
 * then lights up as a bogus NodeSelection. Restoring an explicit caret keeps
 * mode enter/exit from hijacking the selection of the following block.
 */
export function placeCaretInText(tr: Transaction, pos: number, fromBound: number, toBound: number): void {
  const size = tr.doc.content.size
  const clamp = (p: number): number => Math.min(Math.max(p, 0), size)
  const tryPos = (p: number): boolean => {
    const $p = tr.doc.resolve(clamp(p))
    if ($p.parent.inlineContent) {
      tr.setSelection(TextSelection.create(tr.doc, clamp(p)))
      return true
    }
    return false
  }
  if (tryPos(pos)) return
  for (let p = Math.min(pos - 1, size); p >= Math.max(fromBound, 1); p--) {
    if (tryPos(p)) return
  }
  for (let p = pos + 1; p <= Math.min(toBound, size); p++) {
    if (tryPos(p)) return
  }
}

/**
 * Reparse a block's markdown into the document, as one transaction, so undo
 * takes the whole edit back.
 *
 * A table's **form** has to survive this, because a re-parse rebuilds the table
 * from its markdown and a form is not part of its markdown. The record is cleared
 * here — the block left its source form, and the round-trip is a document edit
 * that must not be holding a mode — so the form is read off the outgoing record
 * and written onto the one that replaces it.
 *
 * That is the same special case §4.3 described as the *cost* of a form living in
 * the document, and the debt did not go away when the attr did: the carry is still
 * needed. What did go away is the half where it had to reconstruct an attribute
 * and the half where the switch was a document edit at all — this now moves one
 * field of one plugin record, and only for a block that had one.
 */
function buildSourceCommitTransaction(
  view: EditorView,
  pos: number,
  nodeSize: number,
  markdown: string,
): Transaction {
  const tr = view.state.tr
  const outgoing = modeFor(view.state, pos)
  const carriedForm = outgoing?.form
  const node = view.state.doc.nodeAt(pos)
  const newDoc = markdownToProse(markdown, view.state.schema)
  const nodes: ProseNode[] = []
  newDoc.forEach((child) => nodes.push(child))
  if (node !== null && markdown === sourceMarkdownFor(node)) {
    // The buffer is what the block opened with: leaving is a mode change only.
    // Re-parsing it anyway would dirty the file, add an undo step and could
    // rewrite text the user never touched.
    placeCaretInText(tr, pos + nodeSize - 1, pos + 1, pos + nodeSize)
  } else if (nodes.length > 0) {
    tr.replaceWith(pos, pos + nodeSize, nodes)
    const insertedSize = nodes.reduce((sum, n) => sum + n.nodeSize, 0)
    placeCaretInText(tr, pos + insertedSize - 1, pos + 1, pos + insertedSize)
  } else {
    tr.delete(pos, pos + nodeSize)
    placeCaretInText(tr, pos, 0, tr.doc.content.size)
  }
  // A re-parse can produce any number of blocks, so the form only survives onto
  // the one at the old position — and only if what landed there is still a block
  // that can take it.
  if (carriedForm !== undefined && tr.doc.nodeAt(pos)?.type.name === outgoing?.type) {
    setBlockModeAt(view.state, tr, pos, { form: carriedForm })
  } else {
    setBlockMode(tr, null)
  }
  return tr
}

/** The markdown a block's source editor opens with. */
export function sourceMarkdownFor(node: ProseNode): string {
  return (node.attrs.markdown as string | undefined) || serializeBlock(node)
}

/** Exported for the source node view, which commits on Escape and on its banner. */
export function commitSourceBlock(view: EditorView, pos: number, markdown: string): void {
  const node = view.state.doc.nodeAt(pos)
  if (node === null) return
  view.dispatch(buildSourceCommitTransaction(view, pos, node.nodeSize, markdown))
}

/**
 * Build the transaction that writes the open source block's live CodeMirror
 * buffer to the document and clears the record. Null when there is nothing to
 * commit, which is how the callers know a transaction was not dispatched.
 */
function buildCommitFromBuffer(view: EditorView): Transaction | null {
  const mode = currentBlockMode(view.state)
  if (mode === null || mode.representation !== 'source') return null
  const pos = mode.pos
  if (pos >= view.state.doc.content.size) return null
  const node = view.state.doc.nodeAt(pos)
  if (node === null) return null
  const dom = view.nodeDOM(pos)
  const cmEl = dom instanceof HTMLElement ? dom.querySelector('.cm-editor') : null
  const cmView = cmEl instanceof HTMLElement ? CMEditorView.findFromDOM(cmEl) : undefined
  const value = cmView?.state.doc.toString()
  if (value === undefined) return null
  return buildSourceCommitTransaction(view, pos, node.nodeSize, value)
}

/**
 * Write the block's live buffer to the document, clearing the record.
 *
 * This is the only way out of the source form that keeps what was typed: the
 * buffer is not in the document until it is read here, so any path that moves
 * the record without calling this throws the edit away.
 */
export function commitSourceMode(view: EditorView): boolean {
  const tr = buildCommitFromBuffer(view)
  if (tr === null) return false
  view.dispatch(tr)
  return true
}

/**
 * Commit the open source block, if the record is in the source form, and report
 * where the block that was at `pos` ended up.
 *
 * Every caller that is about to move the record calls this first, and it takes
 * the incoming position for a reason: **the commit is a document edit**, so a
 * block above the one being opened moves, and a caller that kept its old
 * position would set the mode on whatever shifted into it. A commit that
 * reparses to a different shape moves it by an arbitrary amount.
 */
export function releaseSourceBlock(view: EditorView, pos: number): number {
  const outgoing = currentBlockMode(view.state)
  if (outgoing === null || outgoing.representation !== 'source') return pos
  const tr = buildCommitFromBuffer(view)
  if (tr === null) return pos
  view.dispatch(tr)
  // Reparsing the recorded block keeps it where it was; anything else is a
  // position in the rest of the document, mapped forwards like the record's own.
  return pos === outgoing.pos ? pos : tr.mapping.map(pos, 1)
}

function sourceCaret(state: EditorState, tr: Transaction, blockPos: number): number {
  const node = tr.doc.nodeAt(blockPos)
  const end = blockPos + (node?.nodeSize ?? 0)
  const caret = state.selection.from
  return caret > blockPos && caret < end ? caret : blockPos + 1
}

/**
 * Put the block at `pos` into the source form, committing whichever block is in
 * it first.
 *
 * The order is the whole point, and it is the same rule `mermaid/node-view.ts` pays
 * for with `finishMermaidLabelEditing`: commit, *then* build the mode change's
 * transaction, *then* dispatch it. Committing afterwards would read a buffer
 * the block no longer owns, and building the mode transaction before committing
 * would land it on a document that has already moved — ProseMirror raises
 * `Applying a mismatched transaction`. Every entry point goes through here, so
 * no route can move the record while an edit is still sitting in a buffer.
 */
export function enterSourceMode(view: EditorView, pos: number): void {
  const mode = currentBlockMode(view.state)
  if (mode !== null && mode.pos === pos && mode.representation === 'source') return
  // A block switched to its source *from its own editing layer* — a diagram's
  // Source control pressed with a label field open — leaves that layer first,
  // through the subsystem: the control cancels the press, so the field is never
  // blurred, and the mode change would otherwise be dispatched with the field
  // still open and its commit arriving from inside the next render. The block's
  // own edit cannot move where the block starts, so `pos` still names it.
  if (mode !== null && mode.pos === pos && mode.interaction === 'editing') {
    BLOCK_MODE_HANDLERS[mode.type]?.exit?.(view, pos)
  }
  const at = releaseSourceBlock(view, pos)

  const tr = view.state.tr
  setBlockModeAt(view.state, tr, at, { representation: 'source' })
  const end = at + (tr.doc.nodeAt(at)?.nodeSize ?? 0)
  placeCaretInText(tr, sourceCaret(view.state, tr, at), at + 1, end)
  view.dispatch(tr)
}

/**
 * Toggle the block at `pos` in and out of the source form, in both directions
 * and from either block: a block already in it goes back to its rendering, and
 * opening a second block commits the first.
 */
export function toggleSourceMode(view: EditorView, pos: number): void {
  const mode = currentBlockMode(view.state)
  if (mode !== null && mode.pos === pos && mode.representation === 'source') {
    exitBlockMode(view)
    return
  }
  enterSourceMode(view, pos)
}

/**
 * What a block type supports. This is the declaration a block makes about
 * itself, and the control cluster (§6), the context menu and the Escape ladder
 * are all generated from it rather than from the block's wrapper class names.
 */
export interface BlockModeDescriptor {
  /** Can this block be shown as its raw markdown? True for every top-level block. */
  representation: boolean
  /** Does interacting with its rendered form have a state of its own? */
  interaction: 'none' | 'toggle'
  /** Rendered forms, for a block that can be drawn more than one way. */
  forms?: readonly { id: string; label: string; isDefault: boolean }[]
}

// ── the control cluster ─────────────────────────────────────────────────────

/** One button in the cluster, as the record and the node view describe it. */
interface ControlButton {
  button: HTMLButtonElement
  /** Repaint from the record — the label is the mode, so it follows it. */
  paint(): void
}

export interface BlockControls {
  dom: HTMLElement
  /** Re-read the record and repaint the mode buttons. */
  refresh(): void
  /** Take the cluster down: the block is showing its source, or is going away. */
  remove(): void
}

/**
 * Build a block's one control cluster: whatever actions the node view contributes
 * and its own mode buttons, with **Source last**.
 *
 * This replaces five places controls used to be built and four of them had a
 * hover rule and a geometry of their own (§6.2). Every top-level block now gets
 * the same row at the same place, so which control a block has is a question
 * about what the block *can do* rather than about which node view drew it.
 *
 * **Source is always the right-most control**, and that is a position rather than
 * an accident of what a block happens to have: it is the one button every block
 * has, so pinning it right means the eye finds it in the same place on a
 * paragraph, a diagram, a table and a code block — and a block's own actions
 * (a code block's **Copy** and **Run**) read to its left in the order the block
 * itself does, instead of the row being split either side of a button that used
 * to come first.
 *
 * Every button reads its position from `getPos()` **when it is pressed**. That is
 * the single position authority (§6.4): the alternative every one of these had
 * was a `data-block-pos` written into the DOM when the control was built, which
 * is a snapshot of a position the document is free to move.
 *
 * Returns null when there is nothing to put in it — a nested block (§6.7), or a
 * block with no modes and no actions of its own. A raw code block has no modes
 * but keeps its code block's actions (Copy), so it gets a cluster without Source.
 *
 * **A block in its source form gets the same cluster**, not a toolbar inside the
 * editor chrome: the source node views attach this, and its representation button
 * is the way back. The interaction button is omitted while the block is in source
 * because the raw-markdown buffer is not the rendered block's editing layer.
 */
export function attachBlockControls(
  node: ProseNode,
  view: EditorView,
  getPos: () => number | undefined,
  actions: readonly HTMLElement[] = [],
): BlockControls | null {
  const pos = getPos()
  // A cluster on every list item would clutter exactly the dense structures where
  // it is least useful, so controls stay on top-level blocks — and nested blocks
  // reach Source through `Mod-Shift-e`, the status chip and the context menu,
  // none of which need a control to exist.
  if (pos === undefined || view.state.doc.resolve(pos).parent.type.name !== 'doc') return null

  const descriptor = blockModeFor(node)
  // Everything the row carries but Source, then Source itself: the order is the
  // answer, so it is read here and nowhere else. `source` is null for a block with
  // one state (a raw code block), which contributes its actions and nothing else.
  //
  // **A block in its source form has no interaction axis on screen.** The raw
  // markdown editor is not the block's editing layer, so offering Edit there
  // would leave the source form only to re-enter it through a commit, a re-parse
  // and a re-render. The representation button is the way back; the interaction
  // button belongs to the rendered form.
  const inSource = modeFor(view.state, pos)?.representation === 'source'
  const rest: ControlButton[] = []
  if (descriptor.interaction === 'toggle' && !inSource) {
    rest.push(interactionButton(view, getPos, node.type.name))
  }
  const source = descriptor.representation ? representationButton(view, getPos) : null
  const buttons = source === null ? rest : [...rest, source]
  if (buttons.length === 0 && actions.length === 0) return null

  // **Two boxes, and the split is what makes the row reachable.** `dom` is the
  // block's whole right margin — as tall as the block, painting nothing, and
  // always hit-testable — so a pointer travelling from the content to the buttons
  // never leaves the block and its own cluster; the pill inside it is the visible
  // face and is inert until the row is revealed. See `.block-controls` in
  // `frontend/editor/blocks/block-controls.css` for why each half is the size it is.
  const dom = document.createElement('div')
  dom.className = BLOCK_CONTROLS_CLASS
  const pill = document.createElement('div')
  pill.className = 'block-control-pill'
  const actionSlot = document.createElement('span')
  actionSlot.className = 'block-control-actions'
  pill.append(...rest.map((entry) => entry.button), actionSlot)
  if (source !== null) pill.append(source.button)
  dom.append(pill)
  // Keep the caret out of the buttons: clicking a <button> natively puts the text
  // cursor inside it, and a press that moved the caret into a control would
  // deselect the block the user was working on. **Only the buttons** — the rest of
  // the strip is the page's white space, so a press there has to reach
  // `frontend/editor/blocks/press.ts` and get a caret beside the block rather than nothing at all.
  dom.addEventListener('mousedown', (event) => {
    const target = event.target
    if (!(target instanceof Element) || target.closest('button') === null) return
    event.preventDefault()
    event.stopPropagation()
  })

  actionSlot.replaceChildren(...actions)
  for (const entry of buttons) entry.paint()

  return {
    dom,
    refresh: () => {
      for (const entry of buttons) entry.paint()
    },
    remove: () => dom.remove(),
  }
}

function controlButton(className: string): HTMLButtonElement {
  const button = document.createElement('button')
  button.type = 'button'
  button.className = `block-control ${className}`
  return button
}

function representationButton(
  view: EditorView,
  getPos: () => number | undefined,
): ControlButton {
  const button = controlButton('block-control-representation')
  button.addEventListener('click', (event) => {
    event.preventDefault()
    event.stopPropagation()
    const at = getPos()
    if (at === undefined) return
    // Through the shared toggle, which is what makes this the two-way control the
    // one-way dot grid of §1.5 could not be: opening another block commits this
    // one first, so a press here can never throw away what was typed in it.
    toggleBlockMode(view, at, 'representation')
  })
  return {
    button,
    paint: () => {
      const at = getPos()
      const source = at !== undefined && modeFor(view.state, at)?.representation === 'source'
      // **The face is the action, and both halves are written in one call.** A
      // button whose picture said "go to Source" while its name said "Visual"
      // would be two answers to one question, and the pair is repainted from the
      // record on every mode change, so a slip shows up as a control that lies
      // for exactly one mode.
      paintIcon(button, source ? VISUAL_ICON : SOURCE_ICON, source ? 'Visual' : 'Source')
      button.title = source
        ? 'Back to the rendered block (Esc)'
        : 'Show this block as markdown (Ctrl+Shift+E)'
      button.setAttribute('aria-pressed', String(source))
    },
  }
}

function interactionButton(
  view: EditorView,
  getPos: () => number | undefined,
  type: string,
): ControlButton {
  const button = controlButton('block-control-interaction')
  const toggle = (): void => {
    const at = getPos()
    if (at === undefined) return
    toggleBlockMode(view, at, 'interaction')
  }
  button.addEventListener('click', (event) => {
    event.preventDefault()
    event.stopPropagation()
    toggle()
  })
  return {
    button,
    paint: () => {
      const at = getPos()
      const editing = at !== undefined && modeFor(view.state, at)?.interaction === 'editing'
      const labels = interactionLabels(type)
      const faces = INTERACTION_FACES[type] ?? DEFAULT_INTERACTION_FACES
      // **The picture comes from the same declaration the words do**, so a block
      // that renames its axis (an encrypted block says Unlock/Lock) also gets the
      // padlock rather than a pencil that describes a diagram's edit.
      paintIcon(button, editing ? faces.active : faces.idle, editing ? labels.active : labels.idle)
      // **The hover title is built from the same two words the label is**, so it
      // cannot describe a step this button does not offer. It used to name one block
      // type — "the diagram" — on the button every `interaction: 'toggle'` block
      // gets, which is a tooltip describing a block that was not on the screen.
      //
      // Not "(Esc)" on the engaged side: Escape is a cancel and answers only a
      // source form (§5.3), so naming it here would offer an exit the key does
      // not provide. Alt+click is what actually toggles this axis.
      button.title = editing
        ? `${labels.active} this block (Alt+click)`
        : `${labels.idle} this block (Alt+click)`
      button.classList.toggle('block-control-on', editing)
      button.setAttribute('aria-pressed', String(editing))
    },
  }
}
