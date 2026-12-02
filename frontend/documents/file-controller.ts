import type { Node as ProseNode } from 'prosemirror-model'
import { confirmAction, hasBridge, isChangedOnDisk, isFolderMissing, isNoDrive, isNotPermitted } from '../shell/bridge'
import type { Exists } from './relink'
import {
  clearHistory,
  confirmWritePath,
  dirname,
  fileName,
  getPendingFiles,
  imageReference,
  isSupportedFile,
  listHistory,
  pathsExist,
  pickExportPath,
  pickImageImportPath,
  pickImportPath,
  pickOpenPath,
  pickRenamePath,
  pickSavePath,
  pickTextImportPath,
  pickTypedOpenPath,
  printHtml,
  readAnyTextFile,
  readHistoryVersion,
  readTextFile,
  renameTextFile,
  trashDocument,
  UNTITLED,
  writeTextFile,
} from './files'
import { adoptPreference, currentPreferences } from '../app/preferences'
import { applyHoverBand } from '../editor/blocks/hover-band'
import { buildExportHtml, serializeDocToHtml } from './export'
import { parseTableFile, toMarkdownTable } from '../spreadsheet/import'
import { copyText } from '../shell/clipboard'
import { bumpImageReload } from '../editor/image'
import { fileTextForDisplay, fileTextToMarkdown, markdownToFileText } from './document-format'
import { mermaidPngSnapshots } from '../mermaid/export'
import { formulaEnvFor } from '../spreadsheet/formulas/definitions'
import { addRecentFile, getRecentFiles } from './recents'
import { getSession } from '../app/session'
import {
  findSessionByPath,
  getActive,
  getActiveDocument,
  getState,
  markSaved,
  setActiveDirty,
} from '../app/state'
import { openHistoryDialog } from './history-dialog'
import type { AppContext } from '../app/app-context'

export interface FileController {
  openFile(): Promise<void>
  openTypedPath(): Promise<void>
  openPendingFiles(): Promise<void>
  openPaths(paths: string[]): Promise<void>
  openDocument(path: string, options?: { remember?: boolean }): Promise<void>
  onNativeEvent(payload: string): void
  saveFile(): Promise<void>
  saveFileAs(): Promise<void>
  renameFile(): Promise<void>
  moveToTrash(): Promise<void>
  revertFile(): Promise<void>
  showHistory(): Promise<void>
  copyFilePath(): void
  rememberRecent(path: string): Promise<void>
  refreshRecents(): void
  importTable(): Promise<void>
  importTextFile(): Promise<void>
  insertImage(): Promise<void>
  exportHtml(): Promise<void>
  printDocument(): Promise<void>
}

interface NativeEvent {
  type?: unknown
  paths?: unknown
  path?: unknown
  message?: unknown
  allowed?: unknown
  version?: unknown
  url?: unknown
  name?: unknown
  value?: unknown
}

/** What a save writes, and which tab, edit and document it was read from. */
interface SaveSnapshot {
  id: string
  revision: number
  markdown: string
  doc: ProseNode | null
}

/**
 * The file lifecycle: open, save, rename and revert, plus the import/export
 * commands that read and write the same files through the same dialogs.
 *
 * The context is the only state this module touches; `openingPaths` is per
 * instance, so two booted pages (or two tests) cannot share an in-flight open.
 */
export function createFileController(ctx: AppContext): FileController {
  const openingPaths = new Set<string>()

  async function openFile(): Promise<void> {
    const paths = await pickOpenPath()
    if (!paths || paths.length === 0) {
      return
    }
    for (const path of paths) {
      await openDocument(path)
    }
  }

  /**
   * Open a document by a path the user types (File → Open Path…). A relative
   * path resolves against the active document's folder; an untitled document
   * has none, so the shell falls back to the home directory.
   */
  async function openTypedPath(): Promise<void> {
    const activePath = getActive()?.path
    const path = await pickTypedOpenPath(activePath ? dirname(activePath) : null)
    if (path) await openDocument(path)
  }

  /**
   * Open files Edi was launched with (e.g. a .md double-clicked in the file
   * manager, delivered as command-line arguments and surfaced via the bridge).
   * Runs after the bridge is up; unsupported extensions are ignored so a stray
   * argument never pops an error dialog on an otherwise clean launch.
   */
  async function openPendingFiles(): Promise<void> {
    // First the documents open at the last quit (`frontend/app/session.ts`), in their
    // tab order, then any Edi was launched with. Asked for before the pending
    // files, whose request is what marks the page ready for open events.
    const restored = await getSession().catch(() => undefined)
    const paths = await getPendingFiles().catch(() => undefined)
    for (const path of restored?.paths ?? []) {
      if (isSupportedFile(path)) await openDocument(path, { remember: false })
    }
    if (paths && paths.length > 0) {
      await openPaths(paths)
      return
    }
    // Launched with nothing in particular: back to the tab that was in view.
    const active = restored?.active
    if (active && findSessionByPath(active)) await openDocument(active)
  }

  /** Open the supported paths in `paths`, in order, as tabs. */
  async function openPaths(paths: string[]): Promise<void> {
    for (const path of paths) {
      if (isSupportedFile(path)) {
        await openDocument(path)
      }
    }
  }

  /**
   * Events the native shell pushes outside a request/response pair.
   *
   * macOS delivers a double-clicked file to a *running* app as an open-document
   * Apple Event, not as an argument to a new process (`QFileOpenEvent` in
   * `backend/main.py`). The shell forwards it here so the file opens as a tab in
   * this window instead of launching a second Edi.
   */
  function onNativeEvent(payload: string): void {
    let parsed: unknown
    try {
      parsed = JSON.parse(payload)
    } catch {
      return
    }
    if (typeof parsed !== 'object' || parsed === null) return
    const event = parsed as NativeEvent
    // A document changed or vanished on disk (`backend/documents/watcher.py`).
    if ((event.type === 'diskChanged' || event.type === 'diskDeleted') && typeof event.path === 'string') {
      ctx.disk?.onEvent(event.type, event.path)
      return
    }
    // Settings… changed a preference the page applies. The shell has
    // already stored it, so it is adopted rather than saved again.
    if (event.type === 'preferenceChanged' && typeof event.name === 'string') {
      if (adoptPreference(event.name, event.value) && event.name === 'hoverBand') {
        applyHoverBand(currentPreferences().hoverBand)
      }
      return
    }
    // Settings › Forget Allowed Image Sites… (`backend/shell/remote.py`).
    if (event.type === 'imageHostsChanged' && Array.isArray(event.allowed)) {
      ctx.remoteImages?.allowedChanged(event.allowed.filter((host): host is string => typeof host === 'string'))
      return
    }
    // The automatic update check found a newer Edi (`backend/settings/updates.py`).
    if (event.type === 'updateAvailable' && typeof event.version === 'string' && typeof event.url === 'string') {
      ctx.updateNotice?.show(event.version, event.url)
      return
    }
    // The shell's Manage or Clear Recent Documents changed the list.
    if (event.type === 'recentsChanged') {
      refreshRecents()
      return
    }
    // The shell reporting the outcome of one of its own dialogs.
    if (event.type === 'flashStatus' && typeof event.message === 'string') {
      ctx.flashStatus(event.message)
      return
    }
    if (event.type !== 'openFiles' || !Array.isArray(event.paths)) return
    const paths = event.paths.filter((path): path is string => typeof path === 'string')
    void openPaths(paths)
  }

  /**
   * Open `path` as a tab, or switch to it if it is open. `remember: false`
   * keeps it off the top of the recent list: a reopened session is not the
   * reader choosing those documents again.
   */
  async function openDocument(path: string, { remember = true } = {}): Promise<void> {
    const existing = findSessionByPath(path)
    if (existing) {
      // Already-open *and* already-active is not a swap, so there is no settle
      // to be called from — the one case the caller speaks for itself.
      if (existing.id === ctx.tabs.activeId) {
        ctx.afterActivate()
        return
      }
      // Picked from a launcher tab: the launcher has done its job, so it goes
      // rather than staying behind as a second way to reach the same file.
      const launcher = getActive()?.launcher ? ctx.tabs.activeId : null
      ctx.tabs.activate(existing.id)
      if (launcher) ctx.tabs.close(launcher)
      return
    }
    // A path can be asked for twice before its read finishes: a cold-launch
    // event is in the pending list and a warm one arrives while that list is
    // still being opened. One document is the answer to both.
    if (openingPaths.has(path)) return
    openingPaths.add(path)
    try {
      const content = await readTextFile(path)
      ctx.disk?.noteDiskText(path, content)
      // The path is set before the content is rendered so that relative image
      // references in opened documents resolve against the document's directory.
      ctx.tabs.addSession(fileTextToMarkdown(path, content), path)
      if (remember) void rememberRecent(path)
    } catch (error) {
      ctx.reportError(`Failed to open ${path}`, error)
      // A file deleted while the launcher was showing it leaves the list now.
      refreshRecents()
    } finally {
      openingPaths.delete(path)
    }
  }

  async function saveFile(): Promise<void> {
    const active = getActiveDocument()
    if (!active) return
    let path = active.path ?? null
    if (!path) {
      path = await pickSavePath(UNTITLED)
      if (!path) {
        return
      }
    }
    await saveTo(path)
  }

  async function saveFileAs(): Promise<void> {
    const active = getActiveDocument()
    if (!active) return
    const defaultName = active.path?.split('/').pop() ?? UNTITLED
    const path = await pickSavePath(defaultName)
    if (!path) {
      return
    }
    await saveTo(path)
  }

  async function saveTo(path: string, confirmed = false, makeFolders = false): Promise<void> {
    if (
      !makeFolders &&
      !isSupportedFile(path) &&
      !(await confirmAction(`"${path}" does not have a supported extension.\n\nContinue anyway?`))
    ) {
      return
    }
    const name = path.split('/').pop() ?? path
    try {
      const snapshot = await snapshotForSave()
      if (snapshot === null) return
      const text = markdownToFileText(path, snapshot.markdown)
      if (text === null) {
        await offerMarkdownInstead(path)
        return
      }
      await writeTextFile(path, text, makeFolders ? { history: true, makeFolders } : { history: true })
      afterSave(path, snapshot, text)
    } catch (error) {
      if (isFolderMissing(error) && !makeFolders) {
        // The document's folder was deleted. The backend makes no folder it
        // was not asked to, so a deleted tree is not silently grown back; the
        // message names the folders a yes would create.
        const message = error instanceof Error ? error.message : String(error)
        if (await confirmAction(`${message}\n\nCreate it again and save “${name}” there?`)) {
          await saveTo(path, confirmed, true)
        } else {
          ctx.flashStatus(`Not saved: ${name}`)
        }
        return
      }
      if (isNoDrive(error)) {
        // Never written into a folder of that name on the main disk: offer
        // another place instead, through the Save dialog (which grants it).
        const message = error instanceof Error ? error.message : String(error)
        if (await confirmAction(`Not saved: ${message}.\n\nSave “${name}” somewhere else?`)) {
          const chosen = await pickSavePath(name)
          if (chosen) await saveTo(chosen, true)
        } else {
          ctx.flashStatus(`Not saved: ${name}`)
        }
        return
      }
      if (isChangedOnDisk(error)) {
        // Something else wrote the file since Edi read it. Not overwritten:
        // the bar this raises offers Compare, Take theirs and Keep mine.
        ctx.disk?.saveRefused(path)
        return
      }
      if (isNotPermitted(error) && !confirmed) {
        // The shell only writes files the user named outside the page (see
        // `PathGrants` in backend/bridge.py) — a document opened by following
        // a link was not. The shell asks about that one file in its own
        // prompt, once; a yes grants it and the save goes ahead.
        let allowed: boolean
        try {
          allowed = await confirmWritePath(path)
        } catch (confirmError) {
          ctx.reportError(`Failed to save ${path}`, confirmError)
          return
        }
        if (allowed) await saveTo(path, true)
        return
      }
      ctx.reportError(`Failed to save ${path}`, error)
    }
  }

  /**
   * The active document as it is to be written, and which tab and edit it is.
   *
   * An open encrypted block's last keystrokes are only written into the
   * document after a debounce, so they are flushed first or the save writes the
   * text from before them and marks the tab clean. The tab is read *after* that
   * await, together with the markdown, so the two always describe one document.
   */
  async function snapshotForSave(): Promise<SaveSnapshot | null> {
    await ctx.blockEditor?.flushReveals()
    const session = getActiveDocument()
    if (!session) return null
    return {
      id: session.id,
      revision: session.revision,
      markdown: ctx.blockEditor?.getMarkdown() ?? '',
      doc: ctx.blockEditor?.getView().state.doc ?? null,
    }
  }

  /**
   * `path` is a Mermaid file, which holds one diagram and nothing else, and the
   * document is more than that. Nothing is written; the reader may save it as
   * Markdown under another name instead.
   */
  async function offerMarkdownInstead(path: string): Promise<void> {
    const name = path.split('/').pop() ?? path
    const yes = await confirmAction(
      `“${name}” is a Mermaid file, which can only hold a single diagram, and this document now has more than the diagram.\n\nSave it as Markdown instead?`,
    )
    if (!yes) {
      ctx.flashStatus(`Not saved: ${name}`)
      return
    }
    const chosen = await pickSavePath(`${fileName(path)}.md`)
    if (chosen) await saveTo(chosen, true)
  }

  /**
   * The document is on disk under `path`, written as `text`: everything that
   * follows. A save under a new name counts as opening that file for the
   * recent list; saving the same file again does not, nor does a rename,
   * whose history the backend moves to the new name itself.
   */
  function afterSave(path: string, snapshot: SaveSnapshot, text: string, { renamed = false } = {}): void {
    const before = getState().sessions.find((session) => session.id === snapshot.id)?.path
    ctx.disk?.noteDiskText(path, text)
    markSaved(snapshot.id, path, snapshot.revision)
    // The editor's saved point is the document the save read. Only for the tab
    // in view: another tab's state is stored away, and is not this editor's.
    if (snapshot.doc && getActive()?.id === snapshot.id) ctx.blockEditor?.markSavedPoint(snapshot.doc)
    ctx.updateTitle()
    ctx.updateStatus()
    ctx.syncDirty()
    ctx.syncMenuState()
    if (renamed) refreshRecents()
    else if (before !== path) void rememberRecent(path)
  }

  /**
   * Rename or move the document: a new name, a new folder or both, and the old
   * file gone. The write and the delete are one backend call, so the document is
   * never left on disk under both names or under neither — a rename is not a
   * Save As plus a delete the page can fail between.
   *
   * The new path is typed into the shell's own prompt (`pickRenamePath`), which
   * is what lets it name another folder: the shell trusts a path the user typed
   * there, not one the page sends. Relative images and links are rebased so they
   * still name the same files from the new folder; the editor takes that rewrite
   * only once the file is on disk, so a refused move changes nothing.
   *
   * A reference whose target does not exist at the old location is left as
   * written (`relink.ts`). Which targets exist is asked of the shell *before*
   * the snapshot, so the rebase still runs right after it, on the document the
   * snapshot read.
   */
  /**
   * The `exists` a move's rebase uses: the shell's answer for every target the
   * document references now. A target it was not asked about (a reference typed
   * since) is treated as missing, so it is left as written. Without the shell
   * (the dev server) nothing can be checked, and every reference is rebased.
   */
  async function targetsThatExist(oldPath: string, newPath: string): Promise<Exists | undefined> {
    if (!hasBridge()) return undefined
    const targets = ctx.blockEditor?.rebaseTargets(oldPath, newPath) ?? []
    if (targets.length === 0) return () => false
    const answers = await pathsExist(oldPath, targets)
    const present = new Set(targets.filter((_target, i) => answers[i] === true))
    return (target) => present.has(target)
  }

  async function renameFile(): Promise<void> {
    const oldPath = getActive()?.path
    if (!oldPath) return
    const newPath = await pickRenamePath(oldPath)
    if (!newPath) return
    const name = newPath.split('/').pop() ?? newPath
    if (
      !isSupportedFile(newPath) &&
      !(await confirmAction(`"${name}" does not have a supported extension.\n\nContinue anyway?`))
    ) {
      return
    }
    try {
      const exists = await targetsThatExist(oldPath, newPath)
      let snapshot = await snapshotForSave()
      if (snapshot === null) return
      const rebased = ctx.blockEditor?.rebaseLinks(oldPath, newPath, exists) ?? null
      const markdown = rebased?.markdown ?? snapshot.markdown
      const text = markdownToFileText(newPath, markdown)
      if (text === null) {
        // Renaming to `.mmd` is a change of format the document cannot take.
        ctx.flashStatus(`Not renamed: “${name}” is a Mermaid file, which can only hold a single diagram`)
        return
      }
      await renameTextFile(oldPath, newPath, text)
      ctx.disk?.renamed(oldPath, newPath)
      if (rebased) {
        // Only the editor in view can take the rewrite. A tab switched away
        // from mid-move keeps its stored state's old links (the file on disk
        // has the new ones), so it is left dirty rather than marked saved.
        if (getActive()?.id === snapshot.id && rebased.apply()) {
          // Nothing was typed during the move: the editor holds exactly what
          // was written, including the revision the rebase itself made.
          snapshot = { ...snapshot, markdown, doc: rebased.doc, revision: getActive()!.revision }
        } else {
          snapshot = { ...snapshot, markdown, doc: rebased.doc, revision: -1 }
        }
      }
      afterSave(newPath, snapshot, text, { renamed: true })
      ctx.flashStatus(dirname(newPath) === dirname(oldPath) ? `Renamed to ${name}` : `Moved to ${newPath}`)
    } catch (error) {
      if (isChangedOnDisk(error)) {
        ctx.disk?.saveRefused(oldPath)
        return
      }
      ctx.reportError(`Failed to rename ${oldPath}`, error)
    }
  }

  /**
   * Move the document's file to the Trash and close its tab.
   *
   * The confirmation is the shell's (`trashDocument`), not `confirmAction`: a
   * page-drawn yes is one a script in the page could give, so the shell asks,
   * naming the file, before it touches anything. The tab closes only once the
   * file is gone, and without the usual unsaved-changes question, because the
   * shell's prompt has already said those changes go with it.
   */
  async function moveToTrash(): Promise<void> {
    const active = getActive()
    const path = active?.path
    if (!active || !path) return
    const name = path.split('/').pop() ?? path
    try {
      if (!(await trashDocument(path, active.dirty))) return
    } catch (error) {
      ctx.reportError(`Failed to delete ${path}`, error)
      return
    }
    ctx.disk?.dismiss(path)
    // By id, not "the active tab": the reader may have switched while the
    // prompt was up, and it is this document's tab that has nothing left.
    ctx.tabs.close(active.id)
    // The shell's prompt named the place (Trash, or Recycle Bin on Windows),
    // which the page does not know.
    ctx.flashStatus(`Deleted ${name}`)
  }

  async function revertFile(): Promise<void> {
    if (!getActive()) return
    const active = getActive()!
    const path = active.path ?? null
    if (!path) {
      return
    }
    if (
      active?.dirty &&
      !(await confirmAction('Discard unsaved changes and revert to the saved version?'))
    ) {
      return
    }
    try {
      const content = await readTextFile(path)
      ctx.disk?.noteDiskText(path, content)
      // Images may have changed on disk too: give them fresh URLs so the
      // engine's image cache cannot serve the old pixels.
      bumpImageReload()
      ctx.tabs.setActiveContent(fileTextToMarkdown(path, content))
      ctx.blockEditor?.resolveImages()
      setActiveDirty(false)
      ctx.tabs.snapshotActive()
    } catch (error) {
      ctx.reportError(`Failed to revert ${path}`, error)
    }
  }

  /**
   * File › Version History: browse the document's saved versions and restore one.
   *
   * A restore replaces the document as an ordinary edit — undoable, and leaving
   * the tab dirty — rather than as a revert, so nothing is lost until the reader
   * saves, and that save records the restored text as the newest version.
   */
  async function showHistory(): Promise<void> {
    const session = getActive()
    const path = session?.path
    if (!session || !path) return
    // Looking at the history is looking at what changed: the marker has done its job.
    ctx.disk?.dismiss(path)
    await ctx.blockEditor?.flushReveals()
    const name = path.split('/').pop() ?? path
    const restored = await openHistoryDialog({
      name,
      // Versions are file text, so the document is compared as the file it would write.
      current: fileTextForDisplay(path, ctx.blockEditor?.getMarkdown() ?? ''),
      list: () => listHistory(path, { git: currentPreferences().gitHistory }),
      read: (version) => readHistoryVersion(path, version.id, version.source ?? 'edi'),
      clear: async () => {
        const confirmed = await confirmAction(
          `Delete every saved version of ${name}?\n\nThe document as it is on disk is kept as the first version of a new history. This cannot be undone.`,
        )
        if (!confirmed) return false
        try {
          await clearHistory(path)
        } catch (error) {
          ctx.reportError(`Failed to clear the history of ${name}`, error)
          return false
        }
        ctx.flashStatus(`Cleared the history of ${name}`)
        return true
      },
    })
    if (restored === null || getActive()?.id !== session.id) return
    await ctx.blockEditor?.flushReveals()
    ctx.blockEditor?.replaceMarkdown(fileTextToMarkdown(path, restored))
    ctx.blockEditor?.focus()
    ctx.flashStatus('Restored a saved version')
  }

  /** Copy the path of the document in view; a no-op for an unsaved one. */
  function copyFilePath(): void {
    const path = getActive()?.path
    if (path) void copyText(path)
  }

  async function importTable(): Promise<void> {
    const path = await pickImportPath()
    if (!path) {
      return
    }
    try {
      const table = await parseTableFile(path)
      insertTable(toMarkdownTable(table.rows))
      ctx.flashStatus(`Imported ${table.name}`)
    } catch (error) {
      ctx.reportError(`Failed to import ${path}`, error)
    }
  }

  async function importTextFile(): Promise<void> {
    const path = await pickTextImportPath()
    if (!path) {
      return
    }
    try {
      const content = await readAnyTextFile(path)
      // A Mermaid file goes in as a diagram, not as a paragraph of its source.
      insertMarkdown(`\n${fileTextToMarkdown(path, content)}\n`)
      ctx.flashStatus(`Inserted ${fileName(path)}`)
    } catch (error) {
      ctx.reportError(`Failed to insert ${path}`, error)
    }
  }

  async function insertImage(): Promise<void> {
    const path = await pickImageImportPath()
    if (!path) {
      return
    }
    const reference = imageReference(getActive()?.path ?? null, path)
    const destination = /[ ()]/u.test(reference) ? `<${reference}>` : reference
    insertMarkdown(`\n![${fileName(path)}](${destination})\n`)
    ctx.flashStatus(`Inserted ${fileName(path)}`)
  }

  /** The active document as a standalone page: what export writes and print prints. */
  async function documentHtml(title: string): Promise<string | null> {
    const state = ctx.blockEditor?.getView().state
    if (!state) {
      return null
    }
    const snapshots = await mermaidPngSnapshots(state.doc)
    const bodyHtml = serializeDocToHtml(state.doc, formulaEnvFor(state), snapshots)
    return buildExportHtml(title, bodyHtml)
  }

  async function exportHtml(): Promise<void> {
    const active = getActiveDocument()
    if (!active) return
    const base = active.path ? fileName(active.path) : UNTITLED
    const path = await pickExportPath(base)
    if (!path) {
      return
    }
    try {
      const html = await documentHtml(fileName(path))
      if (html === null) {
        return
      }
      await writeTextFile(path, html)
      ctx.flashStatus(`Exported ${path}`)
    } catch (error) {
      ctx.reportError(`Failed to export ${path}`, error)
    }
  }

  async function printDocument(): Promise<void> {
    const active = getActiveDocument()
    if (!active) return
    const title = active.path ? fileName(active.path) : UNTITLED
    try {
      const html = await documentHtml(title)
      if (html === null) {
        return
      }
      if (await printHtml(html, active.path ?? null)) {
        ctx.flashStatus(`Printed ${title}`)
      }
    } catch (error) {
      ctx.reportError(`Failed to print ${title}`, error)
    }
  }

  function insertMarkdown(markdown: string): void {
    ctx.blockEditor?.insertMarkdown(markdown)
  }

  function insertTable(markdown: string): void {
    insertMarkdown(`\n${markdown}\n`)
  }

  function refreshRecents(): void {
    getRecentFiles()
      .then((paths) => ctx.homeScreen?.setRecents(paths))
      .catch(() => undefined)
  }

  async function rememberRecent(path: string): Promise<void> {
    try {
      await addRecentFile(path)
    } catch {
      // Recent-files persistence is best-effort (e.g. no native bridge).
    }
    refreshRecents()
  }

  return {
    openFile,
    openTypedPath,
    openPendingFiles,
    openPaths,
    openDocument,
    onNativeEvent,
    saveFile,
    saveFileAs,
    renameFile,
    moveToTrash,
    revertFile,
    showHistory,
    copyFilePath,
    rememberRecent,
    refreshRecents,
    importTable,
    importTextFile,
    insertImage,
    exportHtml,
    printDocument,
  }
}
