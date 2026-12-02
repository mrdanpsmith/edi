/**
 * The document's file was changed (or deleted) on disk by something else while
 * Edi had it open: the marker on its tab and in the status bar, until the
 * reader is done with it (`frontend/documents/disk-changes.ts`).
 */
export interface DiskNote {
  kind: 'changed' | 'deleted'
  /** When the latest change was noticed, in milliseconds since the epoch. */
  at: number
  /** How many changes since the marker was last dismissed. */
  count: number
}

/** "Changed on disk at 14:32 (3 changes)": the marker's words, for the tab and the status bar. */
export function describeDiskNote(note: DiskNote): string {
  const time = new Date(note.at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
  const what = note.kind === 'deleted' ? 'Deleted on disk' : 'Changed on disk'
  return note.count > 1 ? `${what} at ${time} (${note.count} changes)` : `${what} at ${time}`
}

export interface SessionMeta {
  id: string
  path: string | null
  dirty: boolean
  /** Bumped on every edit, so a save can tell whether the document it wrote is
   * still the document (see `markSaved`). */
  revision: number
  diskNote: DiskNote | null
  /**
   * A launcher tab ("New Tab"): the launcher in a tab of its own, holding no document. It is
   * never dirty, has no path, and becomes a document in place when something
   * is opened from it (see `Tabs.addSession`).
   */
  launcher: boolean
}

export interface StateSnapshot {
  sessions: SessionMeta[]
  activeId: string
}

type Listener = (state: StateSnapshot) => void

const listeners = new Set<Listener>()

const sessions: SessionMeta[] = []
const activeId = { value: '' }
const nextId = { value: 1 }

export function getState(): StateSnapshot {
  return {
    sessions: sessions.map((session) => ({
      ...session,
      diskNote: session.diskNote ? { ...session.diskNote } : null,
    })),
    activeId: activeId.value,
  }
}

export function getActive(): SessionMeta | undefined {
  return sessions.find((session) => session.id === activeId.value)
}

/** The active session if it holds a document, so not on a launcher tab or the home screen. */
export function getActiveDocument(): SessionMeta | undefined {
  const active = getActive()
  return active && !active.launcher ? active : undefined
}

export function findSessionByPath(path: string): SessionMeta | undefined {
  return sessions.find((session) => session.path === path)
}

export function subscribe(listener: Listener): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function createSession({ launcher = false } = {}): string {
  const id = `tab-${nextId.value++}`
  sessions.push({ id, path: null, dirty: false, revision: 0, diskNote: null, launcher })
  activeId.value = id
  emit()
  return id
}

/** The active launcher tab now holds a document: it shows the editor from here on. */
export function settleActiveLauncher(): void {
  const active = getActive()
  if (active?.launcher) {
    active.launcher = false
    emit()
  }
}

export function activateSession(id: string): boolean {
  const session = sessions.find((entry) => entry.id === id)
  if (!session) {
    return false
  }
  activeId.value = id
  emit()
  return true
}

export function closeSession(id: string): string | null {
  const index = sessions.findIndex((session) => session.id === id)
  if (index < 0) {
    return null
  }
  sessions.splice(index, 1)
  if (sessions.length === 0) {
    activeId.value = ''
    emit()
    return null
  }
  if (activeId.value === id) {
    activeId.value = sessions[Math.max(0, index - 1)]!.id
  }
  emit()
  return activeId.value
}

/**
 * Move session `id` to position `index` in the tab order (clamped to the ends).
 *
 * Order only: the active tab, every path and every dirty flag are untouched, so
 * nothing about the editor has to change. Returns whether the order changed.
 */
export function moveSession(id: string, index: number): boolean {
  const from = sessions.findIndex((session) => session.id === id)
  if (from < 0) return false
  const to = Math.max(0, Math.min(sessions.length - 1, Math.trunc(index)))
  if (to === from) return false
  const [session] = sessions.splice(from, 1)
  sessions.splice(to, 0, session!)
  emit()
  return true
}

export function setActivePath(path: string | null): void {
  const active = getActive()
  if (active) {
    active.path = path
    emit()
  }
}

export function setActiveDirty(dirty: boolean): void {
  const active = getActive()
  // A launcher tab's hidden editor is replaced whole when a document arrives, so
  // nothing typed or pasted into it is a change worth asking about on close.
  if (!active || active.launcher) return
  if (dirty) active.revision++
  if (active.dirty !== dirty) {
    active.dirty = dirty
    emit()
  }
}

/**
 * A save of session `id`, taken at `revision`, has reached disk as `path`.
 *
 * The session is named rather than "the active one" because the write is
 * asynchronous: the user can switch tabs while it is in flight, and the tab
 * that was saved is the one that becomes clean. It becomes clean only if it was
 * not edited after the markdown was read — otherwise those edits are not on
 * disk, and a clean flag would let the tab close without asking.
 */
export function markSaved(id: string, path: string, revision: number): void {
  const session = sessions.find((entry) => entry.id === id)
  if (!session) return
  session.path = path
  if (session.revision === revision) session.dirty = false
  emit()
}

/** Set or clear session `id`'s changed-on-disk marker. */
export function setDiskNote(id: string, note: DiskNote | null): void {
  const session = sessions.find((entry) => entry.id === id)
  if (!session || (session.diskNote === null && note === null)) return
  session.diskNote = note
  emit()
}

export function isAnyDirty(): boolean {
  return sessions.some((session) => session.dirty)
}

function emit(): void {
  const snapshot = getState()
  for (const listener of listeners) {
    listener(snapshot)
  }
}

/**
 * Remove every session and reset the id sequence. Tests boot the app more than
 * once in a process; production boots it once and never calls this.
 */
export function resetState(): void {
  sessions.length = 0
  activeId.value = ''
  nextId.value = 1
}
