import type { BridgeErrorCode, BridgeMethod, PreferenceName } from './contract'

interface PendingRequest {
  resolve: (value: unknown) => void
  reject: (reason: Error) => void
}

export interface BridgeObject {
  invoke: (method: string, requestId: number, payload: string) => void
  result: {
    connect: (callback: (payload: string) => void) => void
  }
  stream?: {
    connect: (callback: (payload: string) => void) => void
  }
  notify?: {
    connect: (callback: (payload: string) => void) => void
    disconnect?: (callback: (payload: string) => void) => void
  }
}

export interface StreamEvent {
  id: number
  kind: 'output' | 'done'
  stream?: 'stdout' | 'stderr'
  text?: string
  ok?: boolean
}

export interface StreamHandle<T> {
  /** The id shared by the request/response and the stream events. */
  id: number
  /** Resolves with the final CodeResult when the run finishes. */
  result: Promise<T>
  /** Register a callback for each streamed chunk. */
  onChunk: (callback: (event: StreamEvent) => void) => void
  /** Release the stream routing. */
  dispose: () => void
}

declare global {
  interface Window {
    qt?: { webChannelTransport: unknown }
    bridge?: BridgeObject
    QWebChannel?: new (
      transport: unknown,
      callback: (channel: { objects: { bridge: BridgeObject } }) => void,
    ) => unknown
    ediMenuCommand?: (command: string, argument?: string) => void
    ediSetContent?: (markdown: string) => void
    /**
     * The persisted preferences, injected by `backend/shell/window.py` before this
     * bundle runs. Absent when there is no shell (`npm run dev` in a browser).
     */
    ediPreferences?: Partial<Record<PreferenceName, unknown>>
  }
}

const requestId = { value: 0 }
const pending = new Map<number, PendingRequest>()
const streamHandlers = new Map<number, (event: StreamEvent) => void>()
const channelPromise = { value: null as Promise<void> | null }

/** A failed bridge call. `code` says what kind of failure it was, when the
 * shell names one (`errorCodes` in the contract). */
export class BridgeError extends Error {
  constructor(
    message: string,
    readonly code: BridgeErrorCode | null = null,
  ) {
    super(message)
  }
}

/** The shell refused a file the user never gave it (see `PathGrants`). */
export function isNotPermitted(error: unknown): boolean {
  return error instanceof BridgeError && error.code === 'notPermitted'
}

/** The shell refused a save because the file changed on disk since Edi read it. */
export function isChangedOnDisk(error: unknown): boolean {
  return error instanceof BridgeError && error.code === 'changedOnDisk'
}

/** A save into a folder that no longer exists; saving again with `makeFolders` makes it. */
export function isFolderMissing(error: unknown): boolean {
  return error instanceof BridgeError && error.code === 'folderMissing'
}

/** A save to a drive that isn't connected. Its folder is never made again. */
export function isNoDrive(error: unknown): boolean {
  return error instanceof BridgeError && error.code === 'noDrive'
}

interface ResultMessage {
  id: number
  ok: boolean
  data?: unknown
  error?: string
  code?: BridgeErrorCode
}

function connectResult(bridge: BridgeObject): void {
  bridge.result.connect((payload) => {
    let message: ResultMessage
    try {
      message = JSON.parse(payload) as ResultMessage
    } catch {
      return
    }
    const entry = pending.get(message.id)
    if (!entry) {
      return
    }
    pending.delete(message.id)
    if (message.ok) {
      entry.resolve(message.data)
    } else {
      entry.reject(new BridgeError(message.error ?? 'Bridge call failed', message.code ?? null))
    }
  })
  bridge.stream?.connect((payload) => {
    let event: StreamEvent
    try {
      event = JSON.parse(payload) as StreamEvent
    } catch {
      return
    }
    const handler = streamHandlers.get(event.id)
    if (handler) {
      handler(event)
    }
  })
}

function ensureChannel(): Promise<void> {
  if (channelPromise.value) {
    return channelPromise.value
  }
  channelPromise.value = new Promise<void>((resolve) => {
    if (window.bridge) {
      connectResult(window.bridge)
      resolve()
      return
    }
    const { qt, QWebChannel } = window
    if (!qt?.webChannelTransport || typeof QWebChannel !== 'function') {
      resolve()
      return
    }
    new QWebChannel(qt.webChannelTransport, (channel) => {
      window.bridge = channel.objects.bridge
      connectResult(window.bridge as BridgeObject)
      resolve()
    })
  })
  return channelPromise.value
}

export function hasBridge(): boolean {
  return Boolean(window.bridge)
}

/**
 * Whether the page runs inside Edi's shell, even before the channel is up: the
 * shell injects the transport before the page's first script runs. Plain
 * `vite dev` in a browser has neither.
 */
export function inNativeShell(): boolean {
  return Boolean(window.bridge || window.qt?.webChannelTransport)
}

export function onBridgeReady(callback: (bridge: BridgeObject | undefined) => void): void {
  void ensureChannel().then(() => callback(window.bridge))
}

/**
 * Call one native bridge method and await its reply.
 *
 * `method` is a `shared/edi-contract.json` name (`BridgeMethod`), so a typo or
 * a rename is a compile error here rather than an `Unknown method` reply or a
 * silent no-op at runtime.
 */
export async function invoke<T = unknown>(
  method: BridgeMethod,
  payload: unknown = {},
  explicitId?: number,
): Promise<T> {
  await ensureChannel()
  const bridge = window.bridge
  if (!bridge) {
    throw new Error('Native shell bridge is not available')
  }
  const id = explicitId ?? ++requestId.value
  return new Promise<T>((resolve, reject) => {
    pending.set(id, { resolve: resolve as (value: unknown) => void, reject })
    bridge.invoke(method, id, JSON.stringify(payload ?? {}))
  })
}

/**
 * Invoke a native call whose result arrives both as the normal request/response
 * on ``result`` *and* as incremental chunks on the ``stream`` signal. The run
 * id is shared by both channels so chunks route to the right caller.
 */
export function invokeStream<T = unknown>(
  method: BridgeMethod,
  payload: unknown = {},
): StreamHandle<T> {
  const id = ++requestId.value
  const callbacks = new Set<(event: StreamEvent) => void>()
  streamHandlers.set(id, (event) => {
    callbacks.forEach((callback) => callback(event))
  })
  const result = invoke<T>(method, payload, id)
  const dispose = (): void => {
    streamHandlers.delete(id)
    callbacks.clear()
  }
  result.finally(dispose).catch(() => undefined)
  return {
    id,
    result,
    onChunk: (callback) => {
      callbacks.add(callback)
    },
    dispose,
  }
}

export function confirmAction(message: string): Promise<boolean> {
  if (hasBridge()) {
    return invoke<boolean>('confirm', { message })
  }
  return Promise.resolve(window.confirm(message))
}

export async function showError(message: string): Promise<void> {
  if (hasBridge()) {
    await invoke('alert', { message })
    return
  }
  window.alert(message)
}

void ensureChannel()
