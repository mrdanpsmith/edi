import { Plugin, PluginKey, TextSelection } from 'prosemirror-state'
import type { EditorState } from 'prosemirror-state'
import type { Node as ProseNode } from 'prosemirror-model'
import type { NodeView, EditorView } from 'prosemirror-view'
import { blockNodeView, showsSource } from '../editor/blocks/block-view'
import { attachBlockControls, type BlockControls } from '../editor/blocks/block-modes'
import { BridgeError, hasBridge, invoke, invokeStream, type StreamHandle } from '../shell/bridge'
import { getActive } from '../app/state'
import type { CodeResult } from './exec'
import { createCodeEditor, type BlockCodeMirror } from './codemirror'
import { exitCodeBlock } from './exit'
import { codeBlockKey } from './delete'
import { EditorView as CMEditorView } from '@codemirror/view'
import { FENCE_OPENED_META } from '../editor/blocks/block-start'
import { codeLanguageFor, codeLanguageLabel, shebangLanguage } from './languages'
import { rawBlockLabel } from '../markdown/schema'
import { collectFormulaBlocks, formulaDefsKey, subscribeFormulaEnv } from '../spreadsheet/formulas/definitions'
import { buildDocumentFunctions, countDefinitions, type FormulaDefIssue } from '../spreadsheet/formulas/dsl'
import { CHECK_ICON, COPY_ICON, RUN_ICON, STOP_ICON, paintIcon } from '../app/icons'
import { TerminalOutput } from './terminal'
import { keepsRuns, recordRun, runRecordAt, runsChanged, type RunRecord } from './run-results'

// A runnable code block is an ordinary `code_block` whose first line starts
// with `#!`. Code blocks whose language tag (or shebang) resolves to a code
// grammar render their content in an embedded CodeMirror editor so they get
// syntax highlighting while typing; everything else keeps the plain native
// `<pre><code>` contenteditable. Runnable blocks add a Run button and an
// output area in both renderers.

function shebangOf(text: string): string | null {
  const line = text.split('\n', 1)[0] ?? ''
  return line.startsWith('#!') ? line : null
}

/** The document a run comes from, as the shell's run prompt keys it: its path,
 * or `untitled:<tab>` for a tab never saved. */
function runDocument(): string {
  const active = getActive()
  if (!active) return ''
  return active.path ?? `untitled:${active.id}`
}

/** A code block's shebang. A raw block (markdown kept as written) is never run. */
function shebangOfNode(node: ProseNode): string | null {
  return node.attrs.raw === true ? null : shebangOf(node.textContent)
}

function sourceOf(text: string, shebang: string): string {
  return text.slice(shebang.length).replace(/^\n/, '')
}

async function copyPlainText(text: string): Promise<void> {
  if (hasBridge()) {
    try {
      await invoke('copyText', { text })
      return
    } catch {
      // Fall through to the web/execCommand paths.
    }
  }
  try {
    if (typeof navigator.clipboard?.writeText === 'function') {
      await navigator.clipboard.writeText(text)
      return
    }
  } catch {
    // Fall through to the legacy execCommand path.
  }
  const textarea = document.createElement('textarea')
  textarea.value = text
  textarea.style.position = 'fixed'
  textarea.style.opacity = '0'
  document.body.append(textarea)
  textarea.select()
  document.execCommand('copy')
  textarea.remove()
}

/**
 * A **Copy** button: it copies and says so.
 *
 * This is the whole of it, and deliberately so. It used to float over the block's
 * source with a JS-driven `:hover` reveal, which meant it and the block's control
 * cluster both sat in the same corner — and made room for itself by pushing
 * `padding-right` onto the source. A control that lives *in* the cluster needs
 * none of that: the cluster already reveals itself and already holds a row of
 * buttons, so Copy is one of them and the collision cannot happen.
 *
 * `outputActions` below holds the floating kind, for the one control that
 * genuinely floats over something the reader is looking at — and **that one keeps
 * its word**. A floating pill over the run output is 8px from the text it copies
 * and has room for a word; the cluster's Copy is a 24px square in the page gutter,
 * where a word would push the row past the gutter. So `spelled` is the whole
 * difference, and it is passed by the one caller that floats.
 */
function copyButton(
  getText: () => string,
  onCopied?: () => void,
  spelled = false,
): HTMLButtonElement {
  const btn = document.createElement('button')
  btn.type = 'button'
  btn.className = 'code-copy'
  const face = (copied: boolean): void => {
    if (spelled) {
      btn.textContent = copied ? 'Copied!' : 'Copy'
      btn.title = 'Copy to clipboard'
      return
    }
    paintIcon(btn, copied ? CHECK_ICON : COPY_ICON, copied ? 'Copied' : 'Copy')
    btn.title = 'Copy to clipboard'
  }
  face(false)
  // Keep the caret out of the button's label and stop the editor from treating
  // the click as a selection change.
  btn.addEventListener('mousedown', (e) => e.preventDefault())
  btn.addEventListener('click', () => {
    void copyPlainText(getText()).then(() => {
      face(true)
      // **The face is the whole of the feedback.** Fading the button out was a
      // floating control getting out of the reader's way, and in the cluster it
      // did the opposite: the row kept the button's width, so it left a hole with
      // nothing in it and the row jumped back when the label came back. Only the
      // floating kind fades, and it asks for that itself.
      onCopied?.()
      window.setTimeout(() => {
        face(false)
      }, 500)
    })
  })
  return btn
}

/**
 * The cluster's **Run** / **Stop**, as a picture: a play triangle, then a square.
 *
 * Both the face and the name are written here so the button cannot show a play
 * triangle while calling itself Stop — the state changes from a stream callback and
 * from the click that starts the run, so two separate writes would be two places
 * for it to slip.
 */
function paintRunButton(button: HTMLButtonElement, running: boolean): void {
  paintIcon(button, running ? STOP_ICON : RUN_ICON, running ? 'Stop' : 'Run')
  button.title = running ? 'Stop the run' : 'Run this block'
}

interface OutputActions {
  /** The floating row, Clear then Copy. */
  dom: HTMLElement
  copy: HTMLButtonElement
  clear: HTMLButtonElement
}

/**
 * The run output's own controls, **Clear** and **Copy**, a row floating over the
 * output's top-right corner and revealed by hovering the output — and only the
 * output: they appear over text the reader is in the middle of, so they must not
 * sit there once their job is done.
 *
 * The reveal is JS-driven rather than CSS `:hover` so that after a copy the row
 * stays hidden even while the cursor is still over the area, until the pointer
 * leaves and comes back. `elementFromPoint` is what tells the output apart from
 * the source, since the row itself floats over it. Hidden, the row takes no
 * clicks, so a click on the output while it fades cannot land on Clear.
 *
 * Copy is the rightmost, where it was before Clear joined it.
 */
function outputActions(
  getText: () => string,
  onClear: () => void,
  root: HTMLElement,
  revealSelector: string,
): OutputActions {
  const dom = document.createElement('div')
  dom.className = 'exec-output-actions'
  let locked = false
  const copy = copyButton(getText, () => {
    dom.classList.add('exec-output-actions-fade')
    dom.classList.remove('exec-output-actions-show')
    locked = true
    window.setTimeout(() => {
      dom.classList.remove('exec-output-actions-fade')
      locked = false
    }, 500)
  }, true)
  copy.classList.add('exec-output-action')

  const clear = document.createElement('button')
  clear.type = 'button'
  clear.className = 'exec-clear exec-output-action'
  clear.textContent = 'Clear'
  clear.title = 'Clear the output'
  // As Copy does: keep the caret where it was and out of the button's label.
  clear.addEventListener('mousedown', (e) => e.preventDefault())
  clear.addEventListener('click', onClear)

  dom.append(clear, copy)
  let x = 0
  let y = 0
  const refresh = (): void => {
    if (locked) return
    const under = document.elementFromPoint(x, y)
    const over = under instanceof Element && !!under.closest(revealSelector)
    dom.classList.toggle('exec-output-actions-show', over)
  }
  root.addEventListener('mousemove', (e) => {
    x = e.clientX
    y = e.clientY
    refresh()
  })
  root.addEventListener('mouseleave', () => dom.classList.remove('exec-output-actions-show'))
  return { dom, copy, clear }
}

/** Issues reported against one `edi-formula` block, resolved through the
 * document-wide compiled state (so a call into another block validates). */
function formulaIssuesForBlock(state: EditorState, pos: number): FormulaDefIssue[] {
  const blocks = collectFormulaBlocks(state.doc)
  const index = blocks.findIndex((block) => block.from === pos)
  if (index < 0) return []
  const value = formulaDefsKey.getState(state)
  const issues = value
    ? value.issues
    : buildDocumentFunctions(blocks.map((block) => block.source)).issues
  return issues.filter((issue) => issue.sourceIndex === index)
}

class RunnableBlockNodeView implements NodeView {
  dom: HTMLElement
  contentDOM: HTMLElement | null = null
  private node: ProseNode
  private view: EditorView
  private getPos: () => number | undefined
  private editor: BlockCodeMirror | null = null
  private editorBusy = false
  private langBar: HTMLElement | null = null
  private formulaErrors: HTMLElement | null = null
  private unsubscribeEnv: (() => void) | null = null
  private runButton: HTMLButtonElement | null = null
  private output: HTMLPreElement | null = null
  /** The current run's screen, drawn into `output` (`frontend/code/terminal.ts`). */
  private terminal: TerminalOutput | null = null
  /** The kept run `output` is showing (`frontend/code/run-results.ts`), or null. */
  private shownRecord: RunRecord | null = null
  private outputCopy: HTMLButtonElement | null = null
  /** Shown only beside a finished run's output: Stop is the control during one. */
  private outputClear: HTMLButtonElement | null = null
  private controlsLayer: HTMLElement | null = null
  private controls: BlockControls | null = null
  private shebang: string | null
  /** The grammar this view was built for (`codeLanguageLabel`), null for plain text. */
  private grammar: string | null
  private lastContent: string
  private running = false
  private activeHandle: StreamHandle<CodeResult> | null = null
  private runStopped = false
  private runEpoch = 0

  constructor(node: ProseNode, view: EditorView, getPos: () => number | undefined) {
    this.node = node
    this.view = view
    this.getPos = getPos
    this.shebang = shebangOfNode(node)
    this.lastContent = node.textContent
    let live = liveBlockViews.get(view)
    if (!live) liveBlockViews.set(view, (live = new Set()))
    live.add(this)

    this.dom = document.createElement('div')
    this.dom.className = 'runnable-block'

    const langTag = String(node.attrs.language ?? '').trim()
    const info = codeLanguageFor(langTag || null, node.textContent)
    this.grammar = info?.label ?? null
    this.syncBadge()

    if (info) {
      const host = document.createElement('div')
      host.className = 'code-editor-host'
      this.editor = createCodeEditor(
        host,
        node.textContent,
        info.extension,
        (value) => {
          this.commitEditorText(value)
        },
        (dir) => {
          const pos = this.getPos()
          if (pos !== undefined) exitCodeBlock(this.view, pos, dir)
        },
        (key) => {
          // Backspace at the start turns the block into paragraphs; Escape selects
          // it. Either way the answer is ProseMirror's now, so the next key has to
          // reach ProseMirror's keymap rather than this editor.
          const pos = this.getPos()
          if (pos === undefined) return
          const view = this.view
          if (codeBlockKey(view.state, view.dispatch, pos, key)) view.focus()
        },
      )
      this.dom.appendChild(host)
    } else {
      const pre = document.createElement('pre')
      pre.className = 'runnable-source'
      const code = document.createElement('code')
      if (langTag && !langTag.startsWith('#')) code.className = `language-${langTag}`
      this.contentDOM = code
      pre.appendChild(code)
      this.dom.appendChild(pre)
    }

    this.attachControls()
    if (info?.formula) this.buildFormulaStatus()
  }

  /**
   * The language badge: the tag, else a formula block's label, else the shebang's
   * interpreter. It follows the text in place — typing `#!/usr/bin/env pyt…`
   * renames it on every key, which must not rebuild the block.
   */
  private syncBadge(): void {
    const langTag = String(this.node.attrs.language ?? '').trim()
    // A raw block (markdown kept as written) names what it holds rather than the
    // grammar it is highlighted with: "HTML", "Front matter", "Link definition".
    const badge =
      (this.node.attrs.raw === true ? rawBlockLabel(this.node.textContent) : '') ||
      langTag ||
      (this.grammar === 'edi-formula' ? this.grammar : '') ||
      (this.shebang ? shebangLanguage(this.shebang) ?? '' : '')
    this.dom.classList.toggle('has-code-lang', badge !== '')
    if (!badge) {
      this.langBar?.remove()
      this.langBar = null
      return
    }
    if (!this.langBar) {
      this.langBar = document.createElement('div')
      this.langBar.className = 'code-lang-bar'
      const label = document.createElement('span')
      label.className = 'code-lang-badge'
      this.langBar.appendChild(label)
      this.dom.prepend(this.langBar)
    }
    if (this.langBar.getAttribute('data-language') === badge) return
    this.langBar.setAttribute('data-language', badge)
    this.langBar.firstElementChild!.textContent = badge
  }

  /**
   * The block's one control cluster, and the output area a run prints into.
   *
   * Both a plain code block and a runnable one get the cluster — it carries the
   * block's Source control, which every top-level block has — and only a runnable
   * one gets the Run button and somewhere to print. Only the output stays in flow,
   * because it has to push the document down as it grows.
   */
  private attachControls(): void {
    const shebang = this.shebang
    // Copy before Run, which is the order the block reads in: its source, then
    // what you can do with it.
    const actions: HTMLElement[] = [this.sourceCopyButton()]
    if (shebang !== null) {
      const button = document.createElement('button')
      button.type = 'button'
      button.className = 'block-control exec-run'
      paintRunButton(button, false)
      this.runButton = button
      button.addEventListener('click', () => {
        if (this.running) void this.stopRun()
        else void this.run(shebang)
      })
      actions.push(button)
    }
    this.controls = attachBlockControls(this.node, this.view, this.getPos, actions)
    if (this.controls) this.dom.appendChild(this.controls.dom)
    if (shebang === null) return

    const layer = document.createElement('div')
    layer.className = 'runnable-controls'
    this.controlsLayer = layer

    const output = document.createElement('pre')
    output.className = 'exec-output'
    output.hidden = true
    this.output = output

    const outputWrap = document.createElement('div')
    outputWrap.className = 'exec-output-wrap'
    const outputRow = outputActions(
      () => output.textContent ?? '',
      () => this.clearOutput(),
      this.dom,
      '.exec-output-wrap',
    )
    this.outputCopy = outputRow.copy
    this.outputClear = outputRow.clear
    outputWrap.append(output, outputRow.dom)
    this.outputCopy.style.display = 'none'
    this.outputClear.style.display = 'none'

    layer.appendChild(outputWrap)
    this.dom.appendChild(layer)
    this.restoreOutput()
  }

  /** Keep the ProseMirror document in lock-step with the embedded editor.
   * Runs while `editorBusy` is set only when a PM-side change is being
   * mirrored back into CodeMirror, so it never echoes its own dispatch. */
  private commitEditorText(value: string): void {
    if (this.editorBusy) return
    if (value === this.node.textContent) return
    const pos = this.getPos()
    if (pos === undefined) return
    // schema.text('') throws, so a cleared editor becomes an empty block.
    const content = value ? this.node.type.schema.text(value) : null
    const newNode = this.node.type.create(this.node.attrs, content)
    const tr = this.view.state.tr
      .replaceWith(pos, pos + this.node.nodeSize, newNode)
      .setMeta('addToHistory', true)

    const langTag = String(this.node.attrs.language ?? '').trim()
    if (codeLanguageLabel(langTag || null, value) === this.grammar) {
      this.view.dispatch(tr)
      return
    }
    // **This edit changes the grammar, so it rebuilds the block — and this
    // CodeMirror, which has the caret, goes with it.** ProseMirror's selection is
    // put where CodeMirror's caret was, and the replacement takes it: a new
    // CodeMirror if the block still has a grammar, ProseMirror's contentDOM if it
    // is plain text now. Deferred out of CodeMirror's own update, which this runs
    // inside of and which must not see its view destroyed under it.
    const head = Math.min(this.editor?.view.state.selection.main.head ?? value.length, value.length)
    tr.setSelection(TextSelection.create(tr.doc, pos + 1 + head))
    const view = this.view
    queueMicrotask(() => {
      if (view.state.doc !== tr.before) return
      view.dispatch(tr)
      if (!focusCodeEditorAt(view, pos, head)) view.focus()
    })
  }

  private buildFormulaStatus(): void {
    this.formulaErrors = document.createElement('div')
    this.formulaErrors.className = 'formula-errors'
    this.dom.appendChild(this.formulaErrors)
    this.unsubscribeEnv = subscribeFormulaEnv(this.view, () => this.renderFormulaStatus())
    this.renderFormulaStatus()
  }

  private renderFormulaStatus(): void {
    const errors = this.formulaErrors
    if (!errors) return
    const pos = this.getPos()
    const issues = pos === undefined ? [] : formulaIssuesForBlock(this.view.state, pos)
    if (this.langBar) {
      const badge = this.langBar.querySelector('.code-lang-badge')
      if (badge) {
        const count = countDefinitions(this.node.textContent)
        const parts = ['edi-formula']
        if (count > 0) parts.push(`${count} ${count === 1 ? 'function' : 'functions'}`)
        if (issues.length > 0) parts.push(`${issues.length} ${issues.length === 1 ? 'error' : 'errors'}`)
        badge.textContent = parts.join(' · ')
        this.dom.classList.toggle('edi-formula-invalid', issues.length > 0)
      }
    }
    errors.replaceChildren()
    for (const issue of issues) {
      const row = document.createElement('div')
      row.className = 'formula-error-row'
      row.textContent = `line ${issue.line}: ${issue.message}`
      errors.appendChild(row)
    }
    errors.hidden = issues.length === 0
  }

  /**
   * Copy the block's source. It is one of the cluster's actions rather than a
   * button floating over the code: two controls in the block's top-right corner
   * is one too many, and the cluster is where a block's own controls live.
   */
  private sourceCopyButton(): HTMLButtonElement {
    const btn = copyButton(() => this.node.textContent)
    btn.classList.add('block-control', 'code-copy-source')
    return btn
  }

  private clearControls(): void {
    // Cancelling a run here (as opposed to just disposing the handle) is what
    // stops the backend process. When a run is in flight and the view is
    // rebuilt — a tab switch, a document swap, or an edit to the block's body
    // via `update()` — ProseMirror reuses/replaces the node view and calls this.
    // If we only disposed the JS stream handle, `stopCodeBlock` would never be
    // sent and the child process would keep running in the background, letting
    // repeated switches pile up orphaned processes.
    if (this.running && this.activeHandle) {
      void this.stopRun()
    }
    this.running = false
    this.runEpoch++
    this.activeHandle?.dispose()
    this.activeHandle = null
    // The cluster carries the Run button and the Source control, so it is part of
    // what a content change rebuilds: a stale button would carry the previous
    // body's closure.
    this.controls?.remove()
    this.controls = null
    if (this.controlsLayer) this.controlsLayer.remove()
    this.controlsLayer = null
    this.runButton = null
    this.output = null
    this.terminal = null
    this.shownRecord = null
    this.outputCopy = null
    this.outputClear = null
  }

  private setRunState(running: boolean): void {
    const button = this.runButton
    if (!button) return
    this.running = running
    button.disabled = false
    paintRunButton(button, running)
    button.classList.toggle('exec-stop', running)
  }

  private async run(shebang: string): Promise<void> {
    if (!this.runButton || !this.output || this.running) return
    // If the controls are rebuilt (tab switch, document swap, editing the body)
    // while this run is in flight, the result of a stale run must never be
    // published onto the newly rebuilt UI. We snapshot the current epoch and
    // drop the result if it no longer matches when the run resolves. ProseMirror
    // reuses this node view across such swaps, so without this guard the old
    // run's output would land on the new document's fresh result cell.
    const epoch = this.runEpoch
    const source = sourceOf(this.node.textContent, shebang)
    // The previous run is replaced: a tab switch mid-run (which stops it) must
    // not bring the old output back.
    const pos = this.getPos()
    this.shownRecord = null
    if (pos !== undefined) recordRun(this.view, pos, null)
    this.runStopped = false
    this.output.hidden = false
    this.output.classList.remove('exec-error')
    // Interleaved as it arrives, the way a terminal shows stdout and stderr.
    const terminal = new TerminalOutput(this.output)
    this.terminal = terminal
    if (this.outputCopy) this.outputCopy.style.display = ''
    if (this.outputClear) this.outputClear.style.display = 'none'
    this.setRunState(true)
    let handle: StreamHandle<CodeResult> | null = null
    try {
      // The shell asks before running code it has not seen approved
      // (`backend/running/approvals.py`); `document` names where it lives in that prompt.
      handle = invokeStream<CodeResult>('streamCodeBlock', { shebang, source, document: runDocument() })
      // capture before `await` so Stop knows the live handle
      this.activeHandle = handle
      handle.onChunk((event) => {
        if (!this.output || epoch !== this.runEpoch) return
        // stderr is not a failure: progress bars and logs are written there.
        // How the run ended says whether it failed (`showOutput`).
        if (event.kind === 'output' && event.text) terminal.write(event.text)
      })
      const result = await handle.result
      if (epoch !== this.runEpoch) return
      this.showOutput(this.runStopped ? ({ stopped: true } as CodeResult) : result)
    } catch (error) {
      if (epoch !== this.runEpoch) return
      // The reader said no in the shell's prompt: nothing ran, so there is
      // nothing to show.
      if (error instanceof BridgeError && error.code === 'runDeclined') {
        this.hideOutput()
        return
      }
      this.showOutput({ error: error instanceof Error ? error.message : String(error) })
    } finally {
      if (handle) {
        handle.dispose()
        if (this.activeHandle === handle) this.activeHandle = null
      }
      if (epoch === this.runEpoch) this.setRunState(false)
    }
  }

  private async stopRun(): Promise<void> {
    const handle = this.activeHandle
    if (!handle || !this.running) return
    this.runStopped = true
    try {
      await invoke('stopCodeBlock', { id: handle.id })
    } catch {
      // The run may have already finished; that's fine.
    }
  }

  /**
   * The run is over: what it printed stays as streamed (colors, overwritten
   * progress lines and all), with how it ended appended. A run that failed to
   * start shows only the error.
   */
  private showOutput(cached: CodeResult | { error: string }): void {
    const out = this.output
    if (!out) return
    const terminal = this.terminal && !('error' in cached) ? this.terminal : new TerminalOutput(out)
    this.terminal = terminal
    const status: string[] = []
    if ('error' in cached) {
      status.push(`Error: ${cached.error}`)
    } else {
      // Nothing streamed (a result that arrived without its chunks): print the
      // result's own text.
      if (terminal.isEmpty) terminal.write([cached.stdout, cached.stderr].filter(Boolean).join(''))
      if (cached.timedOut) status.push('Execution timed out after 30 seconds')
      if ((cached as CodeResult).stopped) status.push('Process stopped')
      if (cached.exitCode && cached.exitCode !== 0) status.push(`Process exited with code ${cached.exitCode}`)
    }
    terminal.appendStatus(status)
    // A failure is a run that did not exit 0: it exited non-zero, was killed
    // (stopped or timed out, so no exit code), or never started.
    const failed = 'error' in cached || cached.exitCode !== 0
    out.classList.toggle('exec-error', failed)
    if (this.outputClear) this.outputClear.style.display = ''
    // Kept with the editor state, so the output outlives this view: a tab
    // switch rebuilds every node view (`frontend/code/run-results.ts`).
    const pos = this.getPos()
    if (pos !== undefined) {
      const record = { source: this.node.textContent, output: terminal.written, status, failed }
      this.shownRecord = record
      recordRun(this.view, pos, record)
    }
  }

  /** Draw the block's last run, as it ended, when this view is built after it (a tab switch). */
  private restoreOutput(): void {
    const pos = this.getPos()
    if (!this.output || pos === undefined) return
    const record = runRecordAt(this.view.state, pos)
    if (record === null) return
    this.output.hidden = false
    if (this.outputCopy) this.outputCopy.style.display = ''
    if (this.outputClear) this.outputClear.style.display = ''
    const terminal = new TerminalOutput(this.output)
    terminal.write(record.output)
    terminal.appendStatus(record.status)
    this.terminal = terminal
    this.output.classList.toggle('exec-error', record.failed)
    this.shownRecord = record
  }

  /**
   * Show the run the editor state holds for this block, when it is not the one
   * on screen. ProseMirror reuses this view across a tab switch when the other
   * document has an identical block in the same place, without calling `update`,
   * and then the output on screen is the other tab's. So the plugin's view asks
   * every live block view whenever the kept runs change
   * (`codeBlockNodeViewPlugin`).
   */
  syncOutput(): void {
    if (this.running || !this.output || !keepsRuns(this.view.state)) return
    const pos = this.getPos()
    const record = pos === undefined ? null : runRecordAt(this.view.state, pos)
    if (record === this.shownRecord) return
    if (record !== null) {
      this.restoreOutput()
      return
    }
    this.hideOutput()
  }

  /**
   * **Clear**: the block goes back to how it looked before it ever ran, and its
   * kept run is forgotten, so a tab switch does not bring the output back. Like
   * recording a run, forgetting one is plugin state: it neither dirties the file
   * nor enters undo.
   */
  private clearOutput(): void {
    if (this.running) return
    this.hideOutput()
    const pos = this.getPos()
    if (pos !== undefined) recordRun(this.view, pos, null)
  }

  /** Empty and hide the output area and its controls. */
  private hideOutput(): void {
    if (!this.output) return
    this.output.hidden = true
    this.output.textContent = ''
    this.output.classList.remove('exec-error')
    if (this.outputCopy) this.outputCopy.style.display = 'none'
    if (this.outputClear) this.outputClear.style.display = 'none'
    this.terminal = null
    this.shownRecord = null
  }

  update(node: ProseNode): boolean {
    // Source mode is a different node view entirely, so a change of it rebuilds
    // rather than reconciles — asked of the mode record, which is where the
    // representation lives now that no node carries one.
    if (showsSource(this.view, this.getPos())) return false
    // A change to the language tag can swap the grammar, the badge, or the
    // code/plaintext renderer — rebuild from scratch rather than reconcile.
    if (node.attrs.language !== this.node.attrs.language) return false
    if (node.attrs.raw !== this.node.attrs.raw) return false
    // So can the text, through the shebang: finishing `#!/usr/bin/env python3`
    // turns a plain block into a Python one, and deleting the interpreter turns
    // it back. The view that is taking the typing goes, so the caret is handed to
    // its replacement (`handCaretToCodeEditor`, `commitEditorText`).
    const langTag = String(node.attrs.language ?? '').trim()
    if (codeLanguageLabel(langTag || null, node.textContent) !== this.grammar) return false
    this.node = node
    const newShebang = shebangOfNode(node)
    // Rebuild the controls/output whenever the block's text changes, not just
    // when the shebang line changes. ProseMirror reuses this node view across
    // updates at the same position (including whole-document swaps when tabs
    // switch), so a different body must not inherit the previous block's
    // result cell — fresh code always starts with no output.
    if (node.textContent !== this.lastContent) {
      this.lastContent = node.textContent
      this.clearControls()
      this.shebang = newShebang
      if (this.editor) {
        const current = this.editor.getValue()
        if (current !== node.textContent) {
          // PM-side change (undo, a swap, or a formatting command): mirror it
          // into the embedded editor without echo-dispatching back.
          this.editorBusy = true
          this.editor.setDoc(node.textContent)
          this.editorBusy = false
        }
      }
      this.attachControls()
      this.syncBadge()
    }
    if (this.formulaErrors) this.renderFormulaStatus()
    return true
  }

  getContentDOM(): { dom: HTMLElement; contentDOM?: HTMLElement } {
    return { dom: this.dom, contentDOM: this.contentDOM ?? undefined }
  }

  ignoreMutation(mutation: unknown): boolean {
    const target = (mutation as { target: Node }).target
    // CM-backed blocks manage their own DOM completely — CodeMirror mutates it
    // on every keystroke and ProseMirror must never try to reconcile it.
    if (this.editor) return true
    // Only content edits to the `<code>` element matter to ProseMirror. Our own
    // UI mutations (Run button text/disabled, unhiding/filling the output, the
    // block's control cluster) live outside the contentDOM; if PM treats them as
    // external edits it remounts the view and wipes the transient output before
    // the async run resolves.
    return this.contentDOM === null || !this.contentDOM.contains(target)
  }

  stopEvent(event: Event): boolean {
    const t = event.target
    if (!(t instanceof Element)) return false
    return (
      t.closest('.exec-run') !== null ||
      t.closest('.code-copy') !== null ||
      t.closest('.cm-editor') !== null
    )
  }

  destroy(): void {
    liveBlockViews.get(this.view)?.delete(this)
    this.unsubscribeEnv?.()
    // clearControls stops any in-flight run (sends stopCodeBlock to kill the
    // backend process) and tears the DOM down.
    this.clearControls()
    this.editor?.destroy()
  }
}

export function isRunnableCodeBlock(node: ProseNode): boolean {
  return node.type.name === 'code_block' && shebangOfNode(node) !== null
}

const codeBlockNodeViewKey = new PluginKey<number | null>('EDI_CODEBLOCK_NODEVIEW')

/** Each editor's live block views, for `syncOutput`; weak, so a closed editor takes its set with it. */
const liveBlockViews = new WeakMap<EditorView, Set<RunnableBlockNodeView>>()

/**
 * **A fence typed in prose puts the caret in the new block's CodeMirror.**
 *
 * The fence rule (`editor/blocks/block-start.ts`) parks ProseMirror's selection inside the new
 * `code_block`, but a block shown by CodeMirror has no contentDOM, so that
 * selection has no DOM caret to become and the next keystrokes went nowhere.
 * The rule tags its transaction with {@link FENCE_OPENED_META}; once the view
 * has drawn the block, this hands the focus to that block's CodeMirror, once.
 *
 * Deliberately not a node view `setSelection`: ProseMirror calls that on every
 * update while it counts as focused, and a document's opening selection often
 * sits in a leading code block, so it took the focus from a sheet grid, from
 * Select All, from anything else inside the editor.
 */
function focusOpenedFence(view: EditorView): void {
  const pos = codeBlockNodeViewKey.getState(view.state)
  if (pos === null || pos === undefined) return
  // A fresh fence holds only what was typed on the marker line (a shebang), so
  // the end of the document is where the reader was typing.
  focusCodeEditorAt(view, pos, Infinity)
}

/**
 * Focus the CodeMirror drawing the code block at `pos`, caret at `offset` into
 * its text (clamped). False when that block is not drawn by CodeMirror.
 */
function focusCodeEditorAt(view: EditorView, pos: number, offset: number): boolean {
  const dom = view.nodeDOM(pos)
  const host = dom instanceof HTMLElement ? dom.querySelector<HTMLElement>('.cm-editor') : null
  const cm = host ? CMEditorView.findFromDOM(host) : null
  if (!cm) return false
  cm.focus()
  cm.dispatch({ selection: { anchor: Math.min(offset, cm.state.doc.length) } })
  return true
}

/**
 * **A plain block that becomes a CodeMirror one keeps the caret.**
 *
 * Typing the end of `#!/usr/bin/env python3` into a plain block gives it a
 * grammar, and its node view is rebuilt around CodeMirror (see `update`). The
 * typing was in ProseMirror's own contentDOM, so the focus is still on
 * ProseMirror's root, holding a selection inside a block that now has no DOM
 * caret. Only on a change to the document, and only when ProseMirror's own root
 * has the focus — so this cannot take it from a grid, a dialog or another
 * CodeMirror, which is what a node view `setSelection` did (see above).
 */
function handCaretToCodeEditor(view: EditorView, prev: EditorState): void {
  if (prev.doc === view.state.doc || document.activeElement !== view.dom) return
  focusSelectionCodeEditor(view)
}

/** If ProseMirror's caret is inside a CodeMirror-drawn block, give that editor the focus there. */
function focusSelectionCodeEditor(view: EditorView): boolean {
  const { selection } = view.state
  if (!(selection instanceof TextSelection)) return false
  const { $head } = selection
  if ($head.parent.type.name !== 'code_block') return false
  return focusCodeEditorAt(view, $head.before(), $head.parentOffset)
}

export const codeBlockNodeViewPlugin = new Plugin<number | null>({
  key: codeBlockNodeViewKey,
  state: {
    init: () => null,
    apply: (tr) => {
      const pos = tr.getMeta(FENCE_OPENED_META) as number | undefined
      return typeof pos === 'number' ? pos : null
    },
  },
  view: (created) => {
    const syncOutputs = (view: EditorView): void => {
      for (const blockView of liveBlockViews.get(view) ?? []) blockView.syncOutput()
    }
    // A document swap (a tab switch) brings a state with its own plugin
    // instances, so ProseMirror makes this view again rather than updating it,
    // after the block views have been reused or rebuilt.
    syncOutputs(created)
    return {
      update(view, prev) {
        focusOpenedFence(view)
        handCaretToCodeEditor(view, prev)
        if (runsChanged(prev, view.state)) syncOutputs(view)
      },
    }
  },
  props: {
    nodeViews: {
      code_block(node: ProseNode, view: EditorView, getPos: () => number | undefined): NodeView {
        // `blockNodeView` answers "is this fence showing its source" from the
        // mode record (a raw code block never is: it has one state).
        if (showsSource(view, getPos())) {
          return blockNodeView(node, view, getPos) as unknown as NodeView
        }
        return new RunnableBlockNodeView(node, view, getPos)
      },
    },
  },
})
