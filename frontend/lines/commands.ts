import type { AppContext } from '../app/app-context'
import { copyText } from '../shell/clipboard'
import { goToLines, lineMapFor, selectedLines } from './go-to-line'
import { formatLineReference, parseLineReference } from './source-lines'
import { getActiveDocument, type SessionMeta } from '../app/state'
import { promptForLine } from '../app/dialogs'

/**
 * The two commands that let a reader and an agent talk about a document by
 * line: Edit › Go to Line… and Edit › Copy Line Reference. See
 * docs/line-numbers.md.
 */

/** What the numbers mean while the document has edits the file does not. */
const UNSAVED_NOTE = 'Unsaved changes: lines count the document as it would be saved.'

/** The copy key as the reader's keyboard labels it. */
const COPY_KEY = /Mac|iPhone|iPad/.test(navigator.platform) ? 'Cmd+C' : 'Ctrl+C'

/**
 * Go to Line, opened on where the reader is: the selection's reference,
 * selected, so typing goes somewhere else and the copy key copies it.
 */
export async function openGoToLine(ctx: AppContext): Promise<void> {
  const active = getActiveDocument()
  const view = ctx.blockEditor?.getView()
  if (!active || !view) return
  const map = lineMapFor(view, active.path)
  const [first, last] = selectedLines(view, active.path)
  const focused = document.activeElement
  const lines = await promptForLine({
    initial: active.path ? formatLineReference(active.path, first, last) : first === last ? `${first}` : `${first}-${last}`,
    lineCount: Math.max(map.lineCount - map.offset, 1),
    hint: active.path ? `${COPY_KEY} copies this reference.` : undefined,
    note: active.dirty ? UNSAVED_NOTE : undefined,
    check: (text) => {
      const reference = parseLineReference(text)
      if (!reference) return { error: 'Type a line number, like 42 or 40-47.' }
      const named = reference.path === null ? null : baseName(reference.path)
      const own = active.path ? baseName(active.path) : null
      if (named !== null && named !== own) {
        return { error: own ? `That reference is to ${named}, and this document is ${own}.` : `That reference is to ${named}, and this document is not saved yet.` }
      }
      return { value: reference }
    },
    copy: active.path ? (text) => copyReference(ctx, active, text) : undefined,
  })
  if (ctx.blockEditor?.getView() !== view || getActiveDocument() !== active) return
  if (!lines) {
    // Cancelled or copied: back to where the reader was, a CodeMirror's caret included.
    if (focused instanceof HTMLElement && focused.isConnected) focused.focus()
    return
  }
  goToLines(view, active.path, lines.first, lines.last)
}

/**
 * Copy `path:42` (or `path:40-47`) for the selection, or for document position
 * `at` when nothing is selected (a right-click). The path is the one Copy File
 * Path copies, so an agent reads it whatever its working folder is.
 */
export function copyLineReference(ctx: AppContext, at?: number): void {
  const active = getActiveDocument()
  const view = ctx.blockEditor?.getView()
  if (!active?.path || !view) return
  const [first, last] = selectedLines(view, active.path, at)
  copyReference(ctx, active, formatLineReference(active.path, first, last))
}

function copyReference(ctx: AppContext, active: SessionMeta, reference: string): void {
  void copyText(reference).then((copied) => {
    if (!copied) return
    ctx.flashStatus(active.dirty ? `Copied ${reference} (unsaved changes: lines count the document as it would be saved)` : `Copied ${reference}`)
  })
}

function baseName(path: string): string {
  return path.split(/[\\/]/).pop() ?? path
}
