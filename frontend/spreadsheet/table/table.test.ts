import { describe, expect, it, afterEach, beforeEach, vi } from 'vitest'
import { EditorState } from 'prosemirror-state'
import { EditorView } from 'prosemirror-view'
import { Plugin } from 'prosemirror-state'
import { AllSelection, NodeSelection, TextSelection } from 'prosemirror-state'
import { history } from 'prosemirror-history'
import { schema } from '../../markdown/schema'
import { markdownToProse, proseToMarkdown } from '../../markdown/markdown'
import { parsePipes } from '../pipe-table'
import {
  blockModePlugin,
  blockPosForElement,
  currentBlockMode,
  enterSourceMode,
  exitBlockMode,
  modeFor,
  setBlockModeAt,
} from '../../editor/blocks/block-modes'
import { blockNodeView, BLOCK_NODE_TYPES } from '../../editor/blocks/block-view'
import {
  tableNodeViewPlugin,
  insertTable,
  enterSpreadsheetMode,
  spreadsheetMenuEntries,
  tableFormOf,
} from './table'
import { ContextMenu, type ContextMenuEntry } from '../../app/context-menu'
import { formulaDefsPlugin } from '../formulas/definitions'
import { getActiveCellHost } from '../cell-formatting'
import { encryptField } from '../../encryption/crypto'
import { createBlockEditor } from '../../editor/editor'
import { copyText, readText } from '../../shell/clipboard'

// The cell menu writes through the app's clipboard bridge, which jsdom has no
// bridge (or navigator.clipboard) for.
vi.mock('../../shell/clipboard', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../shell/clipboard')>()
  return { ...actual, copyText: vi.fn(() => Promise.resolve(true)), readText: vi.fn(() => Promise.resolve('1')) }
})

function createEditor(md: string, withHistory = false): EditorView {
  const doc = markdownToProse(md, schema)
  const nodeViewPlugin = new Plugin({
    props: {
      nodeViews: Object.fromEntries(
        [...BLOCK_NODE_TYPES].map((name) => [name, blockNodeView]),
      ),
    },
  })
  const view = new EditorView(document.body, {
    state: EditorState.create({
      doc,
      plugins: [
        blockModePlugin,
        nodeViewPlugin,
        ...(withHistory ? [history()] : []),
        tableNodeViewPlugin,
        formulaDefsPlugin,
      ],
    }),
  })
  // A table's rendering is plain text; a sheet is a *mode*, and it is on the one
  // record — so the existing suite enters it the way the app does. Nothing to
  // keep out of the undo stack any more: taking the record is not a document edit
  // at all, which is what the `_plain` attr used to need `addToHistory: false` for.
  if (view.state.doc.child(0)?.type.name === 'table') {
    const tr = view.state.tr
    setBlockModeAt(view.state, tr, 0, { form: 'sheet' })
    view.dispatch(tr)
  }
  return view
}

/** Build an editor that leaves the table in its default plain view mode. */
function createPlainTable(md: string): EditorView {
  const doc = markdownToProse(md, schema)
  const nodeViewPlugin = new Plugin({
    props: {
      nodeViews: Object.fromEntries(
        [...BLOCK_NODE_TYPES].map((name) => [name, blockNodeView]),
      ),
    },
  })
  return new EditorView(document.body, {
    state: EditorState.create({
      doc,
      plugins: [blockModePlugin, nodeViewPlugin, tableNodeViewPlugin, formulaDefsPlugin],
    }),
  })
}

function tableGrid(view: EditorView): HTMLElement {
  const grid = view.dom.querySelector('.ss-grid') as HTMLElement
  if (!grid) throw new Error('no .ss-grid rendered')
  return grid
}

function cell(view: EditorView, row: number, col: number): HTMLElement {
  const rows = tableGrid(view).querySelectorAll('tbody tr')
  return rows[row]!.querySelectorAll('td')[col]! as HTMLElement
}

function colHeader(view: EditorView, col: number): HTMLElement {
  return tableGrid(view).querySelectorAll('thead th')[col + 1]! as HTMLElement
}

function rowGutter(view: EditorView, row: number): HTMLElement {
  const rows = tableGrid(view).querySelectorAll('tbody tr')
  return rows[row]!.querySelector('th.ss-row')! as HTMLElement
}

/** The mode gesture: Alt+click, which toggles a table's rendered form. */
function altClick(target: Element): void {
  target.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, altKey: true }))
}

/** The block's own form control, in the cluster every block has. */
function formControl(view: EditorView): HTMLButtonElement {
  const button = view.dom.querySelector<HTMLButtonElement>('.block-control-form')
  if (!button) throw new Error('no form control rendered')
  return button
}

function tool(view: EditorView, label: string): HTMLElement {
  const buttons = view.dom.querySelectorAll<HTMLElement>('.ss-tool')
  for (const button of buttons) {
    if (button.textContent === label) return button
  }
  throw new Error(`no tool ${label}`)
}

function alignTool(view: EditorView, align: 'left' | 'center' | 'right'): HTMLElement {
  const button = view.dom.querySelector<HTMLElement>(`.ss-tool[data-align='${align}']`)
  if (!button) throw new Error(`no align tool ${align}`)
  return button
}

/** Right-click `el` and pick the context-menu item with `label`. */
function deleteViaMenu(el: Element, label: string): void {
  el.dispatchEvent(
    new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 30, clientY: 30 }),
  )
  menuItem(label).click()
}

function menuItem(label: string): HTMLButtonElement {
  for (const item of document.querySelectorAll<HTMLButtonElement>('.edi-menu-item')) {
    if (item.textContent === label) return item
  }
  throw new Error(`no context-menu item ${label}`)
}

function menuLabels(): string[] {
  return Array.from(document.querySelectorAll<HTMLButtonElement>('.edi-menu-item')).map(
    (button) => button.textContent ?? '',
  )
}

/** Right-click a grid cell the way a browser does — mousedown first, which is
 *  what moves the selection onto the clicked cell — then open the app-level
 *  menu on the entries the node view hands over. */
function openCellMenu(view: EditorView, row: number, col: number): void {
  const el = cell(view, row, col)
  mousedown(el, { button: 2 })
  document.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }))
  el.dispatchEvent(
    new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 30, clientY: 30 }),
  )
  const entries: ContextMenuEntry[] | null = spreadsheetMenuEntries(el)
  if (!entries) throw new Error('no spreadsheet menu entries')
  new ContextMenu().show(entries, 30, 30)
}

/** Right-click a cell and pick one of the app-level menu's items. */
function pickCellMenuItem(view: EditorView, row: number, col: number, label: string): void {
  openCellMenu(view, row, col)
  menuItem(label).click()
}

function mousedown(el: Element, init: MouseEventInit = {}): void {
  el.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true, ...init }))
}

function fillHandle(view: EditorView): HTMLElement {
  const handle = view.dom.querySelector('.ss-fill-handle') as HTMLElement | null
  if (!handle) throw new Error('no .ss-fill-handle rendered')
  return handle
}

/** Press the fill handle of the current selection and drag it out to
 * (row, col), releasing there. */
function dragFill(view: EditorView, row: number, col: number): void {
  mousedown(fillHandle(view))
  cell(view, row, col).dispatchEvent(new MouseEvent('mousemove', { bubbles: true }))
  document.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }))
}

/** Select a rectangular region by drag, then release. */
function selectRegion(view: EditorView, r1: number, c1: number, r2: number, c2: number): void {
  mousedown(cell(view, r1, c1))
  cell(view, r2, c2).dispatchEvent(new MouseEvent('mousemove', { bubbles: true }))
  document.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }))
}

function gridkey(view: EditorView, key: string, mod = false): void {
  tableGrid(view).dispatchEvent(
    new KeyboardEvent('keydown', {
      key,
      bubbles: true,
      cancelable: true,
      ctrlKey: mod,
      metaKey: mod,
    }),
  )
}

function docValue(view: EditorView): string {
  const table = view.state.doc.firstChild
  return String(table?.attrs.value ?? '')
}

describe('TableNodeView grid', () => {
  beforeEach(() => {
    document.body.innerHTML = ''
    vi.mocked(copyText).mockClear()
    vi.mocked(readText).mockClear()
  })

  afterEach(() => {
    document.body.innerHTML = ''
  })

  it('renders column letters, row numbers, and a name box', () => {
    const view = createEditor('| A | B | C |\n| --- | --- | --- |\n| 1 | 2 | 3 |')
    const headers = tableGrid(view).querySelectorAll('thead th')
    expect(headers[1]!.querySelector('.ss-cell-content')!.textContent).toBe('A')
    expect(headers[2]!.querySelector('.ss-cell-content')!.textContent).toBe('B')
    expect(headers[3]!.querySelector('.ss-cell-content')!.textContent).toBe('C')
    const gutters = tableGrid(view).querySelectorAll('tbody th.ss-row')
    expect(Array.from(gutters).map((g) => g.querySelector('.ss-gutter-label')?.textContent)).toEqual(['1', '2'])
    const namebox = view.dom.querySelector('.ss-namebox')
    expect(namebox?.textContent).toBe('A1')
    view.destroy()
  })

  it('renders the GFM header row as a header, not a plain data row', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    expect(cell(view, 0, 0).classList.contains('ss-header')).toBe(true)
    expect(cell(view, 0, 1).classList.contains('ss-header')).toBe(true)
    expect(cell(view, 1, 0).classList.contains('ss-header')).toBe(false)
    view.destroy()
  })

  it('renders computed formula values and error cells', () => {
    const view = createEditor(
      '| A | B |\n| --- | --- |\n| 5 | =A2*3 |\n| =SUM(A2:B2) | 0 |',
    )
    expect(cell(view, 1, 1).textContent).toBe('15')
    expect(cell(view, 1, 1).classList.contains('ss-formula')).toBe(true)
    expect(cell(view, 2, 0).textContent).toBe('20')
    expect(cell(view, 2, 1).textContent).toBe('0')

    const errView = createEditor('| A |\n| --- |\n| 0 |\n| =1/A2 |')
    expect(cell(errView, 2, 0).textContent).toBe('#DIV/0!')
    expect(cell(errView, 2, 0).classList.contains('ss-error')).toBe(true)
    expect(cell(errView, 2, 0).title).toBe('=1/A2 — Division by zero')
    errView.destroy()
    view.destroy()
  })

  it('Use values is enabled when any selected cell is a formula and freezes a range in one commit', () => {
    const view = createEditor(
      '| A | B | C |\n| --- | --- | --- |\n| 5 | =A2*3 | =SUM(A2:B3) |\n| 2 | 0 | =UUID() |',
    )
    // The values on screen before the click are the ones that must be baked —
    // never a fresh solve, so a volatile cell can't change between looking at
    // it and freezing it.
    const shown = {
      b2: cell(view, 1, 1).textContent,
      c2: cell(view, 1, 2).textContent,
      c3: cell(view, 2, 2).textContent,
    }
    const btn = tool(view, 'Use values')
    mousedown(cell(view, 1, 0))
    expect((btn as HTMLButtonElement).disabled).toBe(true)
    selectRegion(view, 1, 1, 2, 2)
    expect((btn as HTMLButtonElement).disabled).toBe(false)
    btn.click()
    expect(cell(view, 1, 1).textContent).toBe(shown.b2)
    expect(cell(view, 1, 2).textContent).toBe(shown.c2)
    expect(cell(view, 2, 2).textContent).toBe(shown.c3)
    expect(cell(view, 1, 0).textContent).toBe('5')
    expect(cell(view, 1, 0).classList.contains('ss-formula')).toBe(false)
    const value = view.state.doc.child(0).attrs.value as string
    expect(value).toContain(shown.b2!)
    expect(value).toContain(shown.c2!)
    expect(value).not.toContain('=A2*3')
    expect(value).not.toContain('=SUM(A2:B3)')
    expect(value).not.toContain('=UUID()')
    view.destroy()
  })

  it('Use values freezes a volatile UUID cell to its generated value', () => {
    const view = createEditor('| A |\n| --- |\n| =UUID() |')
    const shown = cell(view, 1, 0).textContent
    mousedown(cell(view, 1, 0))
    const btn = tool(view, 'Use values')
    expect((btn as HTMLButtonElement).disabled).toBe(false)
    btn.click()
    const text = cell(view, 1, 0).textContent ?? ''
    expect(text).toBe(shown)
    expect(text).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/)
    const value = view.state.doc.child(0).attrs.value as string
    expect(value).toContain(text)
    expect(value).not.toContain('=UUID()')
    view.destroy()
  })

  it('evaluates a function defined in an edi-formula block', () => {
    const view = createEditor(
      '| A | B |\n| --- | --- |\n| 5 | =DOUBLE(A2) |\n\n```edi-formula\nDOUBLE(x) = x * 2\n```',
    )
    expect(cell(view, 1, 1).textContent).toBe('10')
    view.destroy()
  })

  it('updates computed cells when an edi-formula definition changes', () => {
    const view = createEditor(
      '| A | B |\n| --- | --- |\n| 5 | =DOUBLE(A2) |\n\n```edi-formula\nDOUBLE(x) = x * 2\n```',
    )
    expect(cell(view, 1, 1).textContent).toBe('10')

    let blockPos = -1
    view.state.doc.forEach((node, offset) => {
      if (node.type.name === 'code_block') blockPos = offset
    })
    const block = view.state.doc.nodeAt(blockPos)!
    view.dispatch(
      view.state.tr.replaceWith(
        blockPos + 1,
        blockPos + 1 + block.content.size,
        view.state.schema.text('DOUBLE(x) = x * 3'),
      ),
    )
    expect(cell(view, 1, 1).textContent).toBe('15')
    view.destroy()
  })

  it('marks an invalid edi-formula block in the DOM', () => {
    const view = createEditor('```edi-formula\nSUM(x) = x\n```')
    expect(view.dom.querySelector('.edi-formula-invalid')).not.toBeNull()
    view.destroy()
  })

  it('flags a reference to a column that does not exist', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | =F2+C2 |')
    expect(cell(view, 1, 1).textContent).toBe('#REF!')
    expect(cell(view, 1, 1).classList.contains('ss-error')).toBe(true)
    view.destroy()
  })

  it('makes a cell active on click and labels it in the name box', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    mousedown(cell(view, 1, 1))
    expect(cell(view, 1, 1).classList.contains('ss-active')).toBe(true)
    expect(cell(view, 1, 0).classList.contains('ss-active')).toBe(false)
    expect(view.dom.querySelector('.ss-namebox')?.textContent).toBe('B2')
    view.destroy()
  })

  it('extends a range with drag and Shift+click', () => {
    const view = createEditor('| A | B | C |\n| --- | --- | --- |\n| 1 | 2 | 3 |\n| 4 | 5 | 6 |')
    mousedown(cell(view, 0, 0))
    cell(view, 2, 2).dispatchEvent(new MouseEvent('mousemove', { bubbles: true }))
    document.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }))
    expect(cell(view, 0, 0).classList.contains('ss-range')).toBe(true)
    expect(cell(view, 2, 2).classList.contains('ss-range')).toBe(true)
    expect(cell(view, 2, 2).classList.contains('ss-active')).toBe(true)

    mousedown(cell(view, 1, 1), { shiftKey: true })
    expect(cell(view, 0, 0).classList.contains('ss-range')).toBe(true)
    expect(cell(view, 1, 1).classList.contains('ss-range')).toBe(true)
    view.destroy()
  })

  it('toggles cells with Mod+click', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    mousedown(cell(view, 1, 1), { ctrlKey: true })
    expect(cell(view, 1, 1).classList.contains('ss-selected')).toBe(true)
    mousedown(cell(view, 1, 1), { ctrlKey: true })
    expect(cell(view, 1, 1).classList.contains('ss-selected')).toBe(false)
    view.destroy()
  })

  it('selects whole columns, rows, and every cell from the corner', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |')
    mousedown(colHeader(view, 1))
    expect(cell(view, 0, 1).classList.contains('ss-range')).toBe(true)
    expect(cell(view, 2, 1).classList.contains('ss-range')).toBe(true)
    expect(cell(view, 0, 0).classList.contains('ss-range')).toBe(false)

    mousedown(rowGutter(view, 0))
    expect(cell(view, 0, 0).classList.contains('ss-range')).toBe(true)
    expect(cell(view, 0, 1).classList.contains('ss-range')).toBe(true)
    expect(cell(view, 1, 0).classList.contains('ss-range')).toBe(false)

    mousedown(tableGrid(view).querySelector('.ss-corner')!)
    for (let r = 0; r < 3; r++) {
      for (let c = 0; c < 2; c++) {
        expect(cell(view, r, c).classList.contains('ss-range')).toBe(true)
      }
    }
    view.destroy()
  })

  it('shows the raw cell in the formula bar and commits edits', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 5 | =A2*3 |')
    mousedown(cell(view, 1, 1))
    const fx = view.dom.querySelector('.ss-fx-input') as HTMLInputElement
    expect(fx.value).toBe('=A2*3')
    fx.value = '=A2+2'
    fx.dispatchEvent(
      new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }),
    )
    expect(docValue(view)).toContain('=A2+2')
    expect(cell(view, 1, 1).textContent).toBe('7')
    view.destroy()
  })

  it('recalculates totals when an input cell changes', () => {
    const view = createEditor(
      '| A | B |\n| --- | --- |\n| 10 | 5 |\n| =SUM(A2:B2) | x |',
    )
    expect(cell(view, 2, 0).textContent).toBe('15')
    mousedown(cell(view, 1, 0))
    const fx = view.dom.querySelector('.ss-fx-input') as HTMLInputElement
    fx.value = '5'
    fx.dispatchEvent(
      new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }),
    )
    expect(cell(view, 2, 0).textContent).toBe('10')
    view.destroy()
  })

  it('removes columns and rows from the chrome context menu', () => {
    const view = createEditor('| A | B | C |\n| --- | --- | --- |\n| 1 | 2 | 3 |')
    deleteViaMenu(colHeader(view, 0), 'Delete column')
    expect(tableGrid(view).querySelectorAll('thead th').length).toBe(3)
    expect(docValue(view)).not.toContain('| 1 ')
    expect(docValue(view)).toContain('| 2 | 3 |')

    deleteViaMenu(rowGutter(view, 1), 'Delete row')
    expect(tableGrid(view).querySelectorAll('tbody tr').length).toBe(1)
    expect(docValue(view)).not.toContain('| 2 | 3 |')
    view.destroy()
  })

  it('deletes the clicked column from its header context menu', () => {
    const view = createEditor('| A | B | C |\n| --- | --- | --- |\n| 1 | 2 | 3 |')
    colHeader(view, 1).dispatchEvent(
      new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 30, clientY: 30 }),
    )
    const menu = document.querySelector('.edi-context-menu')
    expect(menu).not.toBeNull()
    const items = menu!.querySelectorAll<HTMLButtonElement>('.edi-menu-item')
    expect(items).toHaveLength(1)
    expect(items[0]!.textContent).toBe('Delete column')
    items[0]!.click()
    expect(parsePipes(docValue(view))).toEqual([
      ['A', 'C'],
      ['1', '3'],
    ])
    expect(document.querySelector('.edi-context-menu')).toBeNull()
    view.destroy()
  })

  it('deletes the clicked row from its gutter context menu', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |')
    rowGutter(view, 1).dispatchEvent(
      new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 30, clientY: 30 }),
    )
    const item = document.querySelector<HTMLButtonElement>('.edi-menu-item')
    expect(item?.textContent).toBe('Delete row')
    item!.click()
    expect(parsePipes(docValue(view))).toEqual([
      ['A', 'B'],
      ['3', '4'],
    ])
    view.destroy()
  })

  it('disables deleting the last remaining column', () => {
    const view = createEditor('| A |\n| --- |\n| 1 |')
    colHeader(view, 0).dispatchEvent(
      new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 30, clientY: 30 }),
    )
    const colItem = document.querySelector<HTMLButtonElement>('.edi-menu-item')
    expect(colItem?.textContent).toBe('Delete column')
    expect(colItem?.disabled).toBe(true)
    rowGutter(view, 0).dispatchEvent(
      new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 30, clientY: 30 }),
    )
    const rowItem = document.querySelector<HTMLButtonElement>('.edi-menu-item')
    expect(rowItem?.textContent).toBe('Delete row')
    expect(rowItem?.disabled).toBe(false)
    rowItem!.click()
    expect(parsePipes(docValue(view))).toEqual([['1']])
    view.destroy()
  })

  it('offers the spreadsheet editing commands on a cell right-click', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |', true)
    openCellMenu(view, 1, 0)
    expect(menuLabels()).toEqual([
      'Undo',
      'Redo',
      'Cut',
      'Copy',
      'Paste',
      'Select all',
      'Clear contents',
      'Insert row above',
      'Insert column left',
    ])
    // Nothing has been edited yet, so there is nothing to undo or redo; the
    // right-click has moved the selection, so the cell commands are live.
    expect(menuItem('Undo').disabled).toBe(true)
    expect(menuItem('Redo').disabled).toBe(true)
    expect(menuItem('Cut').disabled).toBe(false)
    expect(menuItem('Insert row above').disabled).toBe(false)
    view.destroy()
  })

  it('will not grow a row above the header from the cell menu', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    openCellMenu(view, 0, 0)
    expect(menuItem('Insert row above').disabled).toBe(true)
    expect(menuItem('Insert column left').disabled).toBe(false)
    view.destroy()
  })

  it('copies the right-clicked selection as TSV from the menu', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |')
    selectRegion(view, 1, 0, 2, 1)
    pickCellMenuItem(view, 1, 0, 'Copy')
    expect(copyText).toHaveBeenCalledWith('1\t2\r\n3\t4')
    view.destroy()
  })

  it('cuts from the menu and pastes the cell somewhere else', async () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |')
    pickCellMenuItem(view, 1, 0, 'Cut')
    expect(copyText).toHaveBeenCalledWith('1')
    expect(cell(view, 1, 0).classList.contains('ss-cut')).toBe(true)

    pickCellMenuItem(view, 2, 1, 'Paste')
    await vi.waitFor(() =>
      expect(parsePipes(docValue(view))).toEqual([
        ['A', 'B'],
        ['', '2'],
        ['3', '1'],
      ]),
    )
    expect(tableGrid(view).querySelector('td.ss-cut')).toBeNull()
    view.destroy()
  })

  it('clears the right-clicked selection from the menu', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |')
    selectRegion(view, 1, 0, 2, 1)
    pickCellMenuItem(view, 2, 1, 'Clear contents')
    expect(parsePipes(docValue(view))).toEqual([
      ['A', 'B'],
      ['', ''],
      ['', ''],
    ])
    view.destroy()
  })

  it('selects every cell from the menu and hands focus back to the grid', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |')
    openCellMenu(view, 1, 0)
    menuItem('Select all').click()
    expect(tableGrid(view).querySelectorAll('td.ss-range')).toHaveLength(6)
    expect(document.activeElement).toBe(tableGrid(view))
    view.destroy()
  })

  it('inserts a row above the right-clicked cell from the menu', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    pickCellMenuItem(view, 1, 0, 'Insert row above')
    expect(parsePipes(docValue(view))).toEqual([
      ['A', 'B'],
      ['', ''],
      ['1', '2'],
    ])
    view.destroy()
  })

  it('inserts a column left of the right-clicked cell from the menu', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    pickCellMenuItem(view, 1, 1, 'Insert column left')
    expect(parsePipes(docValue(view))).toEqual([
      ['A', '', 'B'],
      ['1', '', '2'],
    ])
    view.destroy()
  })

  it('undoes a cell-menu edit from the menu', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |', true)
    pickCellMenuItem(view, 1, 0, 'Clear contents')
    expect(docValue(view)).toContain('|  | 2 |')

    openCellMenu(view, 1, 0)
    expect(menuItem('Undo').disabled).toBe(false)
    menuItem('Undo').click()
    expect(parsePipes(docValue(view))).toEqual([
      ['A', 'B'],
      ['1', '2'],
    ])
    view.destroy()
  })

  it('has no cell menu outside a live spreadsheet view', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    const el = cell(view, 1, 0)
    expect(spreadsheetMenuEntries(el)).not.toBeNull()
    view.destroy()
    expect(spreadsheetMenuEntries(el)).toBeNull()

    const plain = createPlainTable('| A | B |\n| --- | --- |\n| 1 | 2 |')
    expect(spreadsheetMenuEntries(plain.dom.querySelector('table'))).toBeNull()
    expect(spreadsheetMenuEntries(null)).toBeNull()
    expect(spreadsheetMenuEntries(document.createElement('p'))).toBeNull()
    plain.destroy()
  })

  it('adjusts a sum range when a row inside it is removed', () => {
    const view = createEditor(
      '| Item | Qty |\n| --- | --- |\n| A | 1 |\n| B | 2 |\n| C | 3 |\n| Total | =SUM(B2:B4) |',
    )
    expect(cell(view, 4, 1).textContent).toBe('6')
    deleteViaMenu(rowGutter(view, 3), 'Delete row')
    expect(parsePipes(docValue(view))).toEqual([
      ['Item', 'Qty'],
      ['A', '1'],
      ['B', '2'],
      ['Total', '=SUM(B2:B3)'],
    ])
    expect(cell(view, 3, 1).textContent).toBe('3')
    expect(cell(view, 3, 1).classList.contains('ss-error')).toBe(false)
    view.destroy()
  })

  it('adjusts a sum range when a column inside it is removed', () => {
    const view = createEditor('| A | B | C |\n| --- | --- | --- |\n| 1 | 2 | =SUM(A2:B2) |')
    expect(cell(view, 1, 2).textContent).toBe('3')
    deleteViaMenu(colHeader(view, 1), 'Delete column')
    expect(parsePipes(docValue(view))).toEqual([
      ['A', 'C'],
      ['1', '=SUM(A2:A2)'],
    ])
    expect(cell(view, 1, 1).textContent).toBe('1')
    view.destroy()
  })

  it('collapses a reference to a removed row into #REF!', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |\n| 3 | =A2 |')
    deleteViaMenu(rowGutter(view, 1), 'Delete row')
    expect(parsePipes(docValue(view))).toEqual([
      ['A', 'B'],
      ['3', '=#REF!'],
    ])
    expect(cell(view, 1, 1).textContent).toBe('#REF!')
    view.destroy()
  })

  it('clears a selection with the Delete key', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    mousedown(cell(view, 1, 0), { ctrlKey: true })
    mousedown(cell(view, 1, 1), { ctrlKey: true })
    tableGrid(view).dispatchEvent(
      new KeyboardEvent('keydown', { key: 'Delete', bubbles: true, cancelable: true }),
    )
    expect(docValue(view)).toContain('|  |  |')

    mousedown(cell(view, 0, 0))
    tableGrid(view).dispatchEvent(
      new KeyboardEvent('keydown', { key: 'Delete', bubbles: true, cancelable: true }),
    )
    expect(docValue(view)).toContain('|  | B |')
    view.destroy()
  })

  it('keeps grid focus across a rebuild so typing still starts an edit', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    mousedown(cell(view, 1, 0))
    gridkey(view, 'Delete')
    expect(document.activeElement).toBe(tableGrid(view))
    gridkey(view, 'x')
    expect((view.dom.querySelector('.ss-edit-input') as HTMLInputElement).value).toBe('x')
    view.destroy()
  })

  it('copies the selection as TSV', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |')
    mousedown(cell(view, 1, 0))
    cell(view, 2, 1).dispatchEvent(new MouseEvent('mousemove', { bubbles: true }))
    document.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }))
    const calls: Array<[string, string]> = []
    const event = new Event('copy', { bubbles: true, cancelable: true }) as ClipboardEvent
    Object.defineProperty(event, 'clipboardData', {
      value: {
        setData: (type: string, data: string) => calls.push([type, data]),
        getData: () => '',
      },
    })
    tableGrid(view).dispatchEvent(event)
    expect(calls).toEqual([['text/plain', '1\t2\r\n3\t4']])
    view.destroy()
  })

  it('cut copies the selection as TSV and marquees the source cells', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |')
    mousedown(cell(view, 1, 0))
    cell(view, 2, 1).dispatchEvent(new MouseEvent('mousemove', { bubbles: true }))
    document.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }))
    const calls: Array<[string, string]> = []
    const event = new Event('cut', { bubbles: true, cancelable: true }) as ClipboardEvent
    Object.defineProperty(event, 'clipboardData', {
      value: { setData: (type: string, data: string) => calls.push([type, data]), getData: () => '' },
    })
    tableGrid(view).dispatchEvent(event)
    expect(calls).toEqual([['text/plain', '1\t2\r\n3\t4']])
    expect(cell(view, 1, 0).classList.contains('ss-cut')).toBe(true)
    expect(cell(view, 2, 1).classList.contains('ss-cut')).toBe(true)
    expect(cell(view, 0, 0).classList.contains('ss-cut')).toBe(false)
    view.destroy()
  })

  it('cut then paste moves the cells and leaves the source blank', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |')
    mousedown(cell(view, 1, 0))
    cell(view, 2, 1).dispatchEvent(new MouseEvent('mousemove', { bubbles: true }))
    document.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }))
    const cutEvent = new Event('cut', { bubbles: true, cancelable: true }) as ClipboardEvent
    Object.defineProperty(cutEvent, 'clipboardData', {
      value: { setData: () => {}, getData: () => '' },
    })
    tableGrid(view).dispatchEvent(cutEvent)
    mousedown(cell(view, 0, 0))
    const pasteEvent = new Event('paste', { bubbles: true, cancelable: true }) as ClipboardEvent
    Object.defineProperty(pasteEvent, 'clipboardData', {
      value: { getData: (t: string) => (t === 'text/plain' ? '1\t2\r\n3\t4' : ''), setData: () => {} },
    })
    tableGrid(view).dispatchEvent(pasteEvent)
    expect(parsePipes(docValue(view))).toEqual([
      ['1', '2'],
      ['3', '4'],
      ['', ''],
    ])
    expect(tableGrid(view).querySelector('td.ss-cut')).toBeNull()
    view.destroy()
  })

  it('updates references when the referenced cell is cut and pasted', () => {
    const view = createEditor('| A | B | C |\n| --- | --- | --- |\n| 5 | =A2 |  |')
    mousedown(cell(view, 1, 0))
    const cutEvent = new Event('cut', { bubbles: true, cancelable: true }) as ClipboardEvent
    Object.defineProperty(cutEvent, 'clipboardData', {
      value: { setData: () => {}, getData: () => '' },
    })
    tableGrid(view).dispatchEvent(cutEvent)
    mousedown(cell(view, 1, 2))
    const pasteEvent = new Event('paste', { bubbles: true, cancelable: true }) as ClipboardEvent
    Object.defineProperty(pasteEvent, 'clipboardData', {
      value: { getData: (t: string) => (t === 'text/plain' ? '5' : ''), setData: () => {} },
    })
    tableGrid(view).dispatchEvent(pasteEvent)
    expect(parsePipes(docValue(view))[1]).toEqual(['', '=C2', '5'])
    view.destroy()
  })

  it('moves references inside the cut block with it', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 5 | =A2*2 |\n|  |  |')
    mousedown(cell(view, 1, 0))
    cell(view, 1, 1).dispatchEvent(new MouseEvent('mousemove', { bubbles: true }))
    document.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }))
    const cutEvent = new Event('cut', { bubbles: true, cancelable: true }) as ClipboardEvent
    Object.defineProperty(cutEvent, 'clipboardData', {
      value: { setData: () => {}, getData: () => '' },
    })
    tableGrid(view).dispatchEvent(cutEvent)
    mousedown(cell(view, 2, 0))
    const pasteEvent = new Event('paste', { bubbles: true, cancelable: true }) as ClipboardEvent
    Object.defineProperty(pasteEvent, 'clipboardData', {
      value: { getData: (t: string) => (t === 'text/plain' ? '5\t=A2*2' : ''), setData: () => {} },
    })
    tableGrid(view).dispatchEvent(pasteEvent)
    expect(parsePipes(docValue(view)).slice(1)).toEqual([
      ['', ''],
      ['5', '=A3*2'],
    ])
    view.destroy()
  })

  it('leaves references unchanged when the cell is copied and pasted', () => {
    const view = createEditor('| A | B | C |\n| --- | --- | --- |\n| 5 | =A2 |  |')
    mousedown(cell(view, 1, 0))
    const copyEvent = new Event('copy', { bubbles: true, cancelable: true }) as ClipboardEvent
    Object.defineProperty(copyEvent, 'clipboardData', {
      value: { setData: () => {}, getData: () => '' },
    })
    tableGrid(view).dispatchEvent(copyEvent)
    mousedown(cell(view, 1, 2))
    const pasteEvent = new Event('paste', { bubbles: true, cancelable: true }) as ClipboardEvent
    Object.defineProperty(pasteEvent, 'clipboardData', {
      value: { getData: (t: string) => (t === 'text/plain' ? '5' : ''), setData: () => {} },
    })
    tableGrid(view).dispatchEvent(pasteEvent)
    expect(parsePipes(docValue(view))[1]).toEqual(['5', '=A2', '5'])
    view.destroy()
  })

  it('pastes tile the pattern across a selection larger than the data', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |\n| 5 | 6 |')
    mousedown(cell(view, 1, 0))
    cell(view, 2, 1).dispatchEvent(new MouseEvent('mousemove', { bubbles: true }))
    document.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }))
    const event = new Event('paste', { bubbles: true, cancelable: true }) as ClipboardEvent
    Object.defineProperty(event, 'clipboardData', {
      value: { getData: (t: string) => (t === 'text/plain' ? 'x\ty\nz' : ''), setData: () => {} },
    })
    tableGrid(view).dispatchEvent(event)
    expect(parsePipes(docValue(view))).toEqual([
      ['A', 'B'],
      ['x', 'y'],
      ['z', ''],
      ['5', '6'],
    ])
    view.destroy()
  })

  it('does not hijack copy or paste while editing a cell', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    const grid = tableGrid(view)
    grid.focus()
    mousedown(cell(view, 1, 0))
    grid.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    const editInput = grid.querySelector('.ss-edit-input') as HTMLInputElement
    editInput.focus()
    editInput.value = 'FOO'
    let calls = 0
    const copyEvent = new Event('copy', { bubbles: true, cancelable: true }) as ClipboardEvent
    Object.defineProperty(copyEvent, 'clipboardData', {
      value: { setData: () => { calls += 1 }, getData: () => '' },
    })
    editInput.dispatchEvent(copyEvent)
    expect(copyEvent.defaultPrevented).toBe(false)
    expect(calls).toBe(0)
    const pasteEvent = new Event('paste', { bubbles: true, cancelable: true }) as ClipboardEvent
    Object.defineProperty(pasteEvent, 'clipboardData', {
      value: { getData: () => 'CLIP', setData: () => {} },
    })
    editInput.dispatchEvent(pasteEvent)
    expect(pasteEvent.defaultPrevented).toBe(false)
    expect(docValue(view)).not.toContain('CLIP')
    view.destroy()
  })

  // `registerShortcuts` in `main.ts` binds Mod-c/Mod-x/Mod-v on `window` and
  // routes them to the *document*'s selection, so a keydown that reaches it from
  // here copies nothing (the cell range is `anchor`/`active`, not a ProseMirror
  // selection) and pastes a paragraph into the document beside the grid. The
  // grid claims them instead, which `reached` below is the whole claim about.
  describe('clipboard keys', () => {
    function reached(press: () => void): string[] {
      const seen: string[] = []
      const listener = (event: Event): void => {
        seen.push((event as KeyboardEvent).key)
      }
      window.addEventListener('keydown', listener)
      try {
        press()
      } finally {
        window.removeEventListener('keydown', listener)
      }
      return seen
    }

    it('Ctrl+C copies the cells, not the document', () => {
      const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |')
      selectRegion(view, 1, 0, 2, 1)
      const keys = reached(() => gridkey(view, 'c', true))
      expect(copyText).toHaveBeenCalledWith('1\t2\r\n3\t4')
      // Stopped at the grid: `main.ts` never sees a clipboard key from a cell.
      expect(keys).toEqual([])
      view.destroy()
    })

    it('Ctrl+X cuts the cells and marquees the source', () => {
      const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |')
      selectRegion(view, 1, 0, 2, 1)
      const keys = reached(() => gridkey(view, 'x', true))
      expect(copyText).toHaveBeenCalledWith('1\t2\r\n3\t4')
      expect(cell(view, 1, 0).classList.contains('ss-cut')).toBe(true)
      expect(keys).toEqual([])
      view.destroy()
    })

    it('Ctrl+V pastes the clipboard into the cells, not the document', async () => {
      const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
      mousedown(cell(view, 1, 0))
      vi.mocked(readText).mockResolvedValue('x\ty')
      const keys = reached(() => gridkey(view, 'v', true))
      await vi.waitFor(() =>
        expect(parsePipes(docValue(view))).toEqual([
          ['A', 'B'],
          ['x', 'y'],
        ]),
      )
      expect(keys).toEqual([])
      view.destroy()
    })

    it('the as-markdown Shift variants are the same command', async () => {
      // A cell range *is* the cells' raw markdown and there is no rich-text
      // rendering of a range, so there is one payload and one command. What
      // must not happen is the window handler copying the document instead.
      const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
      selectRegion(view, 1, 0, 1, 1)
      vi.mocked(copyText).mockClear()
      expect(reached(() => gridkey(view, 'C', true))).toEqual([])
      expect(copyText).toHaveBeenCalledWith('1\t2')

      mousedown(cell(view, 1, 0))
      vi.mocked(readText).mockResolvedValue('x\ty')
      expect(reached(() => gridkey(view, 'V', true))).toEqual([])
      await vi.waitFor(() =>
        expect(parsePipes(docValue(view))).toEqual([
          ['A', 'B'],
          ['x', 'y'],
        ]),
      )
      view.destroy()
    })

    it('leaves Ctrl+Alt+Shift+C for the page', () => {
      // That is copy *file path* in `main.ts`, not a clipboard-content command.
      const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
      mousedown(cell(view, 1, 0))
      const keys = reached(() =>
        tableGrid(view).dispatchEvent(
          new KeyboardEvent('keydown', {
            key: 'c',
            bubbles: true,
            cancelable: true,
            ctrlKey: true,
            shiftKey: true,
            altKey: true,
          }),
        ),
      )
      expect(keys).toEqual(['c'])
      expect(copyText).not.toHaveBeenCalled()
      view.destroy()
    })

    it('leaves Ctrl+C alone inside the in-cell editor', () => {
      const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
      const grid = tableGrid(view)
      grid.focus()
      mousedown(cell(view, 1, 0))
      gridkey(view, 'Enter')
      const editInput = grid.querySelector('.ss-edit-input') as HTMLInputElement
      editInput.focus()
      editInput.value = 'FOO'
      const keys = reached(() =>
        editInput.dispatchEvent(
          new KeyboardEvent('keydown', { key: 'c', bubbles: true, cancelable: true, ctrlKey: true }),
        ),
      )
      // A selection made inside a text field is the field's to copy, and the
      // page's own handler stands down for form fields too.
      expect(keys).toEqual(['c'])
      expect(copyText).not.toHaveBeenCalled()
      view.destroy()
    })
  })

  it('pastes TSV over the grid, growing it as needed', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |')
    mousedown(cell(view, 1, 1))
    const event = new Event('paste', { bubbles: true, cancelable: true }) as ClipboardEvent
    Object.defineProperty(event, 'clipboardData', {
      value: { getData: (type: string) => (type === 'text/plain' ? 'x\ty\nz' : ''), setData: () => {} },
    })
    tableGrid(view).dispatchEvent(event)
    expect(parsePipes(docValue(view))).toEqual([
      ['A', 'B', ''],
      ['1', 'x', 'y'],
      ['3', 'z', ''],
    ])
    view.destroy()
  })

  it('round-trips through source mode', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    const pos = 0
    enterSourceMode(view, pos)
    expect(view.dom.querySelector('.spreadsheet')).toBeNull()
    expect(view.dom.querySelector('.cm-content')).toBeTruthy()
    exitBlockMode(view)
    expect(view.dom.querySelector('.spreadsheet')).toBeTruthy()
    expect(proseToMarkdown(view.state.doc)).toBe('| A | B |\n| --- | --- |\n| 1 | 2 |\n')
    view.destroy()
  })

  it('returns to spreadsheet mode after a source edit', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    expect(tableFormOf(view.state, 0)).toBe('sheet')
    enterSourceMode(view, 0)
    const exitBtn = (view.nodeDOM(0) as HTMLElement).querySelector<HTMLElement>('.block-control-representation')
    exitBtn?.click()
    expect(tableFormOf(view.state, 0)).toBe('sheet')
    expect(view.dom.querySelector('.spreadsheet')).toBeTruthy()
    expect(view.dom.querySelector('.ss-plain')).toBeNull()
    view.destroy()
  })

  it('returns to plain view after a source edit when it started there', () => {
    const view = createPlainTable('| A | B |\n| --- | --- |\n| 1 | 2 |')
    expect(tableFormOf(view.state, 0)).toBe('text')
    enterSourceMode(view, 0)
    const exitBtn = (view.nodeDOM(0) as HTMLElement).querySelector<HTMLElement>('.block-control-representation')
    exitBtn?.click()
    expect(tableFormOf(view.state, 0)).toBe('text')
    expect(view.dom.querySelector('.ss-plain')).toBeTruthy()
    view.destroy()
  })

  it('claims the cells, its own controls and its margin', () => {
    // **The `stopEvent` contract, which is the whole of why a Visual table could not be
    // undone from inside.** It used to return `true` for every event in the block, so no
    // press inside a table ever reached ProseMirror: a `Ctrl+A` painted every cell in the
    // document from ProseMirror's selection, and nothing could change that selection
    // (measured: 27 cells lit, and no press anywhere cleared them).
    //
    // This is the shape the other node views already have, and `mermaid.ts` states it
    // outright: *"the rest of the diagram keeps its normal behaviour — clicking it still
    // selects the block."*
    const view = createPlainTable('| A | B |\n| --- | --- |\n| 1 | 2 |')
    // The node view from the plugin's own factory: `EditorView.nodeViews` is not part of this
    // ProseMirror's public surface, and a document has no layout here for a hit test to use
    // (`stopEvent` is the DOM→ProseMirror gate and reads only the event).
    // The plugin's factory takes three arguments; the cast is because `nodeViews` is typed
    // as the whole `NodeViews` union, whose other members take more.
    const factory = tableNodeViewPlugin.props.nodeViews?.table as unknown as
      | ((node: import('prosemirror-model').Node, view: EditorView,
          getPos: () => number | undefined) => unknown)
      | undefined
    if (factory === undefined) throw new Error('no table node view factory')
    const nodeView = factory(
      view.state.doc.firstChild!, view, () => 0,
    ) as { stopEvent(event: Event): boolean }
    const block = view.dom.querySelector<HTMLElement>('.ss-plain')!

    /** What the view would claim for a press whose target is `target`. */
    const claim = (target: Element | null): boolean => {
      // An undispatched event's own `target` is null, so the null case needs no target.
      const event = new MouseEvent('click', { bubbles: true, cancelable: true })
      if (target !== null) Object.defineProperty(event, 'target', { value: target })
      return nodeView.stopEvent(event)
    }

    // **Claimed:** the cells — a range inside `contenteditable=false` is the browser's, and
    // a press ProseMirror answered would fight the selection a drag is making — and the
    // block's own controls, whose buttons are the app's.
    expect(claim(block.querySelector('th'))).toBe(true)
    expect(claim(block.querySelector('td'))).toBe(true)
    expect(claim(block.querySelector('.block-controls'))).toBe(true)
    expect(claim(block.querySelector('.block-controls button'))).toBe(true)

    // **Claimed: the margin**, the empty strip beside the grid. Claimed rather than released
    // because releasing it is what the report was about — ProseMirror answered such a press by
    // *selecting* the table, which painted the whole width of the block around a tiny grid and
    // left nowhere to click for a caret. `press.ts` answers it as the white space it is.
    const strip = block.querySelector('.ss-plain-scroll')!
    expect(strip.classList.contains('block-margin')).toBe(true)
    expect(claim(strip)).toBe(true)

    // **Not claimed:** the block itself and the grid element — so a press there reaches
    // ProseMirror and behaves like a press anywhere else in the editor.
    expect(claim(block)).toBe(false)
    expect(claim(block.querySelector('.ss-plain-table'))).toBe(false)

    // **Not claimed:** a target that is not an element, and anything outside the block.
    expect(claim(null)).toBe(false)
    expect(claim(view.dom)).toBe(false)
    view.destroy()
  })

  it('drops its own selection on a click that selected nothing, and not on a drag', () => {
    // The fill over every cell is driven by **ProseMirror's** selection even though a range
    // inside a cell is the browser's (§3.1), so a click in a cell has to answer for the
    // app's half — and it is the only listener there, which is what this view's `stopEvent`
    // above leaves in place.
    const view = createPlainTable('| A | B |\n| --- | --- |\n| 1 | 2 |')
    const td = view.dom.querySelector<HTMLElement>('.ss-plain td')!
    const select_all = (): void => {
      view.dispatch(view.state.tr.setSelection(new AllSelection(view.state.doc)))
      expect(view.state.selection).toBeInstanceOf(AllSelection)
    }
    const press = (init: MouseEventInit): void => {
      td.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, button: 0, ...init }))
      td.dispatchEvent(new MouseEvent('mouseup', { bubbles: true, button: 0, ...init }))
    }

    // **A click**: the document-wide selection is gone, and the table is not left selected as
    // an object either — that took a second click to clear. This document has no textblock at
    // all, so what it gets is a gap cursor beside the table.
    select_all()
    press({ clientX: 10, clientY: 10 })
    expect(view.state.selection).not.toBeInstanceOf(AllSelection)
    expect(view.state.selection).not.toBeInstanceOf(NodeSelection)
    expect(view.state.selection.empty).toBe(true)

    // **A drag** is not answered: the press at one point, the release 40px away, which is
    // the browser making a text selection rather than a click wanting something done.
    select_all()
    td.dispatchEvent(new MouseEvent('mousedown',
      { bubbles: true, button: 0, clientX: 10, clientY: 10 }))
    td.dispatchEvent(new MouseEvent('mouseup',
      { bubbles: true, button: 0, clientX: 50, clientY: 10 }))
    expect(view.state.selection).toBeInstanceOf(AllSelection)

    // **Ctrl+click** extends a selection, so it is not answered either.
    press({ clientX: 10, clientY: 10, ctrlKey: true })
    expect(view.state.selection).toBeInstanceOf(AllSelection)

    // **Shift+click** likewise.
    press({ clientX: 10, clientY: 10, shiftKey: true })
    expect(view.state.selection).toBeInstanceOf(AllSelection)

    // And with nothing selected there is nothing to drop, which is the ordinary case.
    press({ clientX: 10, clientY: 10 })
    const before = view.state.selection.from
    press({ clientX: 10, clientY: 10 })
    expect(view.state.selection.from).toBe(before)
    view.destroy()
  })

  it('drops its cell paint as soon as the model selection leaves it', () => {
    // **A press in prose after a drag across prose and table.** The browser's `selectionchange`
    // fires before ProseMirror commits the caret, so a repaint driven only by that event read the
    // old range and left the cells lit until a second click. The model's own selection change
    // has to repaint.
    const view = createPlainTable('Above.\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\n\nBelow.')
    const lit = (): number => view.dom.querySelectorAll('.ss-cell-in-selection').length
    view.dispatch(view.state.tr.setSelection(
      TextSelection.create(view.state.doc, 2, view.state.doc.content.size - 2)))
    expect(lit()).toBe(4)
    view.dispatch(view.state.tr.setSelection(TextSelection.create(view.state.doc, 2)))
    expect(lit()).toBe(0)
    view.destroy()
  })

  it('inserts an empty table of the requested size', () => {
    const view = createEditor('hello')
    insertTable(view, 3, 4)
    const table = view.state.doc.child(view.state.doc.childCount - 1)
    expect(table.type.name).toBe('table')
    expect(proseToMarkdown(view.state.doc)).toContain(
      '|  |  |  |\n| --- | --- | --- |\n|  |  |  |\n|  |  |  |',
    )
    view.destroy()
  })

  it('opens a newly inserted table directly in spreadsheet mode', () => {
    const view = createEditor('')
    insertTable(view, 3, 2)
    expect(tableFormOf(view.state, 0)).toBe('sheet')
    expect(view.state.selection).not.toBeInstanceOf(NodeSelection)
    expect(view.dom.querySelector('.spreadsheet')).toBeTruthy()
    expect(view.dom.querySelector('.ss-grid')).toBeTruthy()
    view.destroy()
  })

  it('keeps a single spreadsheet open at a time, like block source mode', () => {
    const view = createPlainTable('| A |\n| --- |\n| 1 |\n\n| B |\n| --- |\n| 2 |')
    // Every top-level block carries one cluster, so the tables are found the way
    // the context menu finds them: from the DOM, not from a position attribute
    // written into a handle when it was built.
    const clusters = view.dom.querySelectorAll('.block-controls')
    expect(clusters.length).toBe(2)
    const tables = view.dom.querySelectorAll('.ss-plain')
    enterSpreadsheetMode(view, blockPosForElement(view, tables[0]!))
    expect(view.dom.querySelectorAll('.spreadsheet').length).toBe(1)
    enterSpreadsheetMode(view, blockPosForElement(view, view.dom.querySelector('.ss-plain')!))
    expect(view.dom.querySelectorAll('.spreadsheet').length).toBe(1)
    expect(tableFormOf(view.state, 0)).toBe('text')
    expect(tableFormOf(view.state, view.state.doc.child(0).nodeSize)).toBe('sheet')
    view.destroy()
  })

  it('toggles a table text ⇄ sheet on Alt+click, from anywhere on it', () => {
    const view = createPlainTable('| A |\n| --- |\n| 1 |')
    const plain = view.dom.querySelector('.ss-plain-table') as HTMLElement
    const table = blockPosForElement(view, plain)
    altClick(plain)
    expect(view.dom.querySelector('.spreadsheet')).toBeTruthy()

    // Anywhere on the table, the gesture toggles the block's edit mode, so the
    // press from a cell goes back to text rather than into the block's source:
    // a sheet *is* a table's Edit, and there is no "inside the grid but outside
    // the block" corner, because a double click inside a cell used to mean
    // "select this word".
    altClick(view.dom.querySelector('.ss-grid tbody td') as HTMLElement)
    expect(view.dom.querySelector('.spreadsheet')).toBeNull()
    expect(view.dom.querySelector('.ss-plain')).toBeTruthy()
    expect(modeFor(view.state, table)).toBeNull()
    view.destroy()
  })

  it('a bare double click in the grid is the cell editor, not a way out of the sheet', () => {
    const view = createPlainTable('| A |\n| --- |\n| 1 |')
    altClick(view.dom.querySelector('.ss-plain-table') as HTMLElement)
    expect(view.dom.querySelector('.spreadsheet')).toBeTruthy()
    // A double click inside the grid is the grid's own business — it edits the
    // cell in place — and it no longer doubles as "leave the sheet", which is
    // what the document-level handler used to make it.
    const gridCell = view.dom.querySelector('.ss-grid tbody td') as HTMLElement
    gridCell.dispatchEvent(new MouseEvent('dblclick', { bubbles: true, cancelable: true }))
    expect(view.dom.querySelector('.spreadsheet')).toBeTruthy()
    expect(view.state.doc.childCount).toBe(1)
    expect(view.state.doc.firstChild?.type.name).toBe('table')
    view.destroy()
  })

  it('a bare double click in a plain table selects the word instead of opening the sheet', () => {
    const view = createPlainTable('| A |\n| --- |\n| Alpha |')
    const td = view.dom.querySelector('.ss-plain-table tbody td') as HTMLElement
    // This is what the mode double click was stealing: a plain table is text, and
    // a double click on a word is the browser selecting it. `preventDefault` came
    // back as false while this node view owned the table, which is exactly the
    // theft §5.2 exists to undo.
    const notPrevented = td.dispatchEvent(new MouseEvent('dblclick', { bubbles: true, cancelable: true }))
    expect(notPrevented).toBe(true)
    expect(view.dom.querySelector('.ss-plain')).toBeTruthy()
    expect(view.dom.querySelector('.spreadsheet')).toBeNull()
    view.destroy()
  })

  it('a sheet takes the one slot, as a source form and an edit mode do', () => {
    // A sheet used to live in a document attr, per-block and non-exclusive, so a
    // table could be a sheet while a diagram elsewhere was being edited. It is on
    // the record now, which is what makes "one block in a non-visual state" a
    // statement the app can actually keep.
    const view = createPlainTable('| A |\n| --- |\n| 1 |')
    altClick(view.dom.querySelector('.ss-plain-table') as HTMLElement)
    expect(view.dom.querySelector('.spreadsheet')).toBeTruthy()
    expect(currentBlockMode(view.state)).toMatchObject({
      pos: 0,
      type: 'table',
      representation: 'visual',
      interaction: 'viewing',
      form: 'sheet',
    })
    // ...and it is not a document edit, so it never marked the file dirty and
    // never reached the undo stack.
    expect(view.state.doc.child(0).attrs).not.toHaveProperty('_plain')
    view.destroy()
  })

  it('spreadsheet mode deselects the table so typing cannot replace it', () => {
    const view = createPlainTable('| A |\n| --- |\n| 1 |')
    altClick(view.dom.querySelector('.ss-plain-table') as HTMLElement)
    expect(view.state.selection).not.toBeInstanceOf(NodeSelection)
    const grid = view.dom.querySelector('.ss-grid') as HTMLElement
    grid.dispatchEvent(new KeyboardEvent('keydown', { key: 'x', bubbles: true }))
    expect(view.state.doc.childCount).toBe(1)
    expect(view.state.doc.firstChild?.type.name).toBe('table')
    view.destroy()
  })

  it('inserts a table at the start of a new document without a leading paragraph', () => {
    const view = createEditor('')
    insertTable(view, 3, 2)
    expect(view.state.doc.childCount).toBe(1)
    expect(view.state.doc.firstChild?.type.name).toBe('table')
    view.destroy()
  })

  it('leaves data column widths to table layout and fixes only the row gutter', () => {
    // Widths from content are the browser's job, as for a plain table
    // (frontend/tests/browser/spreadsheet/sheet-mode.browser.test.ts checks the real layout).
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    const grid = tableGrid(view)
    const cols = Array.from(grid.querySelectorAll<HTMLTableColElement>('colgroup col'))
    expect(cols.map((col) => col.style.width)).toEqual(['30px', '', ''])
    view.destroy()
  })

  it('renders masked fields and formatting inside cells', () => {
    const view = createEditor(
      '| A | B |\n| --- | --- |\n| **bold** | !masked[c1]{label="PIN"} |',
    )
    const a = cell(view, 1, 0)
    expect(a.querySelector('strong')?.textContent).toBe('bold')
    expect(a.innerHTML).toContain('<strong>bold</strong>')
    const b = cell(view, 1, 1)
    expect(b.querySelector('.masked-field')?.textContent).toBe(
      '•••••••••••• (PIN)',
    )
    view.destroy()
  })

  it('Tab moves right and wraps to the next row column 0', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |')
    const grid = tableGrid(view)
    grid.focus()
    mousedown(cell(view, 0, 0))
    grid.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', bubbles: true }))
    expect(cell(view, 0, 1).classList.contains('ss-active')).toBe(true)
    grid.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', bubbles: true }))
    expect(cell(view, 1, 0).classList.contains('ss-active')).toBe(true)
    grid.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', bubbles: true }))
    expect(cell(view, 1, 1).classList.contains('ss-active')).toBe(true)
    grid.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', bubbles: true }))
    expect(cell(view, 2, 0).classList.contains('ss-active')).toBe(true)
    grid.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', bubbles: true }))
    expect(cell(view, 2, 1).classList.contains('ss-active')).toBe(true)
    grid.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', bubbles: true }))
    expect(cell(view, 0, 0).classList.contains('ss-active')).toBe(true)
    view.destroy()
  })

  it('Shift+Tab moves left and wraps to the previous row last col', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    const grid = tableGrid(view)
    grid.focus()
    mousedown(cell(view, 0, 0))
    grid.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', shiftKey: true, bubbles: true }))
    expect(cell(view, 1, 1).classList.contains('ss-active')).toBe(true)
    grid.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', shiftKey: true, bubbles: true }))
    expect(cell(view, 1, 0).classList.contains('ss-active')).toBe(true)
    view.destroy()
  })

  it('Tab in the edit overlay commits and moves right', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    const grid = tableGrid(view)
    grid.focus()
    mousedown(cell(view, 1, 0))
    grid.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    const editInput = grid.querySelector('.ss-edit-input') as HTMLInputElement
    expect(editInput.value).toBe('1')
    editInput.value = 'FOO'
    editInput.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', bubbles: true }))
    expect(cell(view, 1, 1).classList.contains('ss-active')).toBe(true)
    expect(docValue(view)).toContain('FOO')
    view.destroy()
  })

  it('undoes and redoes cell edits with Ctrl+Z / Ctrl+Shift+Z', () => {
    const ed = createBlockEditor(document.body, '| A |\n| --- |\n| 1 |')
    const view = ed.getView()
    enterSpreadsheetMode(view, 0)
    let grid = tableGrid(view)
    grid.focus()
    mousedown(cell(view, 1, 0))
    grid.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    const editInput = grid.querySelector('.ss-edit-input') as HTMLInputElement
    editInput.value = '2'
    editInput.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    expect(parsePipes(docValue(view))[1]).toEqual(['2'])

    grid = tableGrid(view)
    grid.dispatchEvent(new KeyboardEvent('keydown', { key: 'z', ctrlKey: true, bubbles: true, cancelable: true }))
    expect(parsePipes(docValue(view))[1]).toEqual(['1'])
    expect(cell(view, 1, 0).classList.contains('ss-active')).toBe(true)

    grid = tableGrid(view)
    grid.dispatchEvent(new KeyboardEvent('keydown', { key: 'z', ctrlKey: true, shiftKey: true, bubbles: true, cancelable: true }))
    expect(parsePipes(docValue(view))[1]).toEqual(['2'])
    expect(cell(view, 1, 0).classList.contains('ss-active')).toBe(true)
    ed.destroy()
  })

  it('undoes table actions without scrolling the editor', () => {
    const ed = createBlockEditor(document.body, '| A |\n| --- |\n| 1 |')
    const view = ed.getView()
    enterSpreadsheetMode(view, 0)
    let grid = tableGrid(view)
    grid.focus()
    mousedown(cell(view, 1, 0))
    grid.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    const editInput = grid.querySelector('.ss-edit-input') as HTMLInputElement
    editInput.value = '2'
    editInput.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))

    const dispatch = vi.spyOn(view, 'dispatch')
    grid = tableGrid(view)
    grid.dispatchEvent(new KeyboardEvent('keydown', { key: 'z', ctrlKey: true, bubbles: true, cancelable: true }))
    expect(parsePipes(docValue(view))[1]).toEqual(['1'])
    // The history transaction must not request scrollIntoView, or the document
    // viewport jumps to the restored selection after a table action.
    expect((dispatch.mock.calls[0]![0] as { scrolledIntoView: boolean }).scrolledIntoView).toBe(false)
    ed.destroy()
  })

  it('a blur arriving during edit teardown does not swallow the Tab move', () => {
    // Chromium fires `blur` synchronously when the focused edit input is
    // removed mid-commit (teardownEdit). The blur handler re-enters
    // commitCellEdit, which must be a safe no-op (edit/overlay already
    // nulled in teardownEdit) so the Tab handler's move still runs. The
    // previous remove-after-null ordering let that reentrant commit swallow
    // the outer handler, leaving the active cell stuck on the first Tab.
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    const grid = tableGrid(view)
    grid.focus()
    mousedown(cell(view, 1, 0))
    grid.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    const editInput = grid.querySelector('.ss-edit-input') as HTMLInputElement
    editInput.value = 'FOO'
    const realRemove = editInput.remove.bind(editInput)
    let commitsDuringTeardown = 0
    const blurHandler = () => {
      commitsDuringTeardown += 1
    }
    editInput.addEventListener('blur', blurHandler)
    ;(editInput as unknown as { remove: () => void }).remove = () => {
      // Model Chromium: removal of the focused element fires blur on the
      // input before the input is actually detached.
      editInput.dispatchEvent(new Event('blur'))
      realRemove()
    }
    editInput.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', bubbles: true }))
    expect(commitsDuringTeardown).toBe(1)
    expect(cell(view, 1, 1).classList.contains('ss-active')).toBe(true)
    expect(docValue(view)).toContain('FOO')
    editInput.removeEventListener('blur', blurHandler)
    view.destroy()
  })

  it('Tab in the fx bar commits and moves right', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    const grid = tableGrid(view)
    grid.focus()
    mousedown(cell(view, 1, 0))
    const fxInput = view.dom.querySelector('.ss-fx-input') as HTMLInputElement
    fxInput.focus()
    fxInput.value = 'FOO'
    fxInput.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', bubbles: true }))
    expect(cell(view, 1, 1).classList.contains('ss-active')).toBe(true)
    expect(docValue(view)).toContain('FOO')
    view.destroy()
  })

  it('applyInline wraps and unwraps bold in the active cell', () => {
    const view = createEditor('| A |\n| --- |\n| hello |')
    const grid = tableGrid(view)
    grid.focus()
    mousedown(cell(view, 1, 0))
    const host = getActiveCellHost()
    expect(host).toBeTruthy()
    host!.applyInline('bold')
    expect(docValue(view)).toContain('**hello**')
    host!.applyInline('bold')
    expect(docValue(view)).toContain('hello')
    expect(docValue(view)).not.toContain('**')
    view.destroy()
  })

  it('bold on a formula cell keeps the formula live and styles its result', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 2 | 3 |\n| =A2*2 | 9 |')
    const grid = tableGrid(view)
    grid.focus()
    mousedown(cell(view, 2, 0))
    const host = getActiveCellHost()
    expect(host).toBeTruthy()
    host!.applyInline('bold')
    expect(docValue(view)).toContain('**=A2*2**')
    const bold = cell(view, 2, 0).querySelector('strong')
    expect(bold?.textContent).toBe('4')
    expect(cell(view, 2, 0).classList.contains('ss-formula')).toBe(true)
    host!.applyInline('bold')
    expect(docValue(view)).toContain('=A2*2')
    expect(docValue(view)).not.toContain('**')
    expect(cell(view, 2, 0).querySelector('strong')).toBeNull()
    view.destroy()
  })

  it('renders a pre-existing marked formula as a live styled result', () => {
    const view = createEditor(
      '| A | B |\n| --- | --- |\n| 2 | 3 |\n| **=A2+B2** | `=A2*B2` |',
    )
    expect(cell(view, 2, 0).querySelector('strong')?.textContent).toBe('5')
    expect(cell(view, 2, 1).querySelector('code')?.textContent).toBe('6')
    expect(cell(view, 2, 0).classList.contains('ss-formula')).toBe(true)
    view.destroy()
  })

  it('shifts references inside a marked formula when a row is inserted', () => {
    const view = createEditor(
      '| A | B |\n| --- | --- |\n| 2 | 3 |\n| 4 | **=SUM(A2:A3)** |',
    )
    expect(cell(view, 2, 1).querySelector('strong')?.textContent).toBe('6')
    rowGutter(view, 2).dispatchEvent(
      new MouseEvent('mousemove', { bubbles: true, clientX: 0, clientY: 0 }),
    )
    view.dom.querySelector('.ss-insert-plus')!.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    expect(parsePipes(docValue(view))[3]).toEqual(['4', '**=SUM(A2:A4)**'])
    expect(cell(view, 3, 1).querySelector('strong')?.textContent).toBe('6')
    view.destroy()
  })

  it('applyInline wraps link with url', () => {
    const view = createEditor('| A |\n| --- |\n| clickme |')
    const grid = tableGrid(view)
    grid.focus()
    mousedown(cell(view, 1, 0))
    getActiveCellHost()!.applyInline('link', 'https://example.com')
    expect(docValue(view)).toContain('[clickme](https://example.com)')
    view.destroy()
  })

  it('flags a misleading cell link in the grid', () => {
    const view = createEditor(
      '| A |\n| --- |\n| [https://www.google.com](https://attacker.address) |',
    )
    const anchor = cell(view, 1, 0).querySelector<HTMLAnchorElement>('a')!
    expect(anchor.classList.contains('ml-misleading')).toBe(true)
    view.destroy()
  })

  it('does not flag a matching cell link', () => {
    const view = createEditor('| A |\n| --- |\n| [https://example.com](https://example.com) |')
    const anchor = cell(view, 1, 0).querySelector<HTMLAnchorElement>('a')!
    expect(anchor.classList.contains('ml-misleading')).toBe(false)
    view.destroy()
  })

  it('opens a cell link through the block editor link handler', () => {
    const onOpenLink = vi.fn()
    const editor = createBlockEditor(
      document.body,
      '| A |\n| --- |\n| [go](https://example.com) |',
      { onOpenLink },
    )
    const view = editor.getView()
    enterSpreadsheetMode(view, 0)
    const anchor = tableGrid(view).querySelector<HTMLAnchorElement>('a[href]')!
    expect(anchor.textContent).toBe('go')
    anchor.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }))
    expect(onOpenLink).toHaveBeenCalledWith('https://example.com', 'go')
    editor.destroy()
  })

  it('links the selected text of an in-cell edit', () => {
    const view = createEditor('| A |\n| --- |\n| foo bar |')
    const grid = tableGrid(view)
    grid.focus()
    mousedown(cell(view, 1, 0))
    grid.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    const input = grid.querySelector<HTMLInputElement>('.ss-edit-input')!
    input.setSelectionRange(4, 7)
    const host = getActiveCellHost()!
    expect(host.beginCellLink()).toEqual({ text: 'bar', url: '' })
    expect(host.applyCellLink('', 'https://example.com')).toBe(true)
    expect(docValue(view)).toContain('foo [bar](https://example.com)')
    view.destroy()
  })

  it('prefills and rewrites a whole-cell link', () => {
    const view = createEditor('| A |\n| --- |\n| [go](https://old.example) |')
    const grid = tableGrid(view)
    grid.focus()
    mousedown(cell(view, 1, 0))
    const host = getActiveCellHost()!
    expect(host.beginCellLink()).toEqual({
      text: '[go](https://old.example)',
      url: 'https://old.example',
    })
    expect(host.applyCellLink('', 'https://new.example')).toBe(true)
    expect(docValue(view)).toContain('[go](https://new.example)')
    view.destroy()
  })

  it('removes a cell link when the URL is cleared', () => {
    const view = createEditor('| A |\n| --- |\n| [go](https://example.com) |')
    const grid = tableGrid(view)
    grid.focus()
    mousedown(cell(view, 1, 0))
    const host = getActiveCellHost()!
    host.beginCellLink()
    expect(host.applyCellLink('', '')).toBe(true)
    expect(docValue(view)).not.toContain('](https://example.com)')
    view.destroy()
  })

  it('prefills the href and rewrites a link when the edit selection sits inside it', () => {
    const view = createEditor('| A |\n| --- |\n| [go](https://example.com) |')
    const grid = tableGrid(view)
    grid.focus()
    mousedown(cell(view, 1, 0))
    grid.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    const input = grid.querySelector<HTMLInputElement>('.ss-edit-input')!
    input.setSelectionRange(1, 3)
    const host = getActiveCellHost()!
    expect(host.beginCellLink()).toEqual({ text: 'go', url: 'https://example.com' })
    expect(host.applyCellLink('', 'https://new.example')).toBe(true)
    expect(docValue(view)).toContain('[go](https://new.example)')
    view.destroy()
  })

  it('inserts a link with the dialog text at a collapsed caret', () => {
    const view = createEditor('| A |\n| --- |\n| foo bar |')
    const grid = tableGrid(view)
    grid.focus()
    mousedown(cell(view, 1, 0))
    grid.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    const input = grid.querySelector<HTMLInputElement>('.ss-edit-input')!
    input.setSelectionRange(4, 4)
    const host = getActiveCellHost()!
    expect(host.beginCellLink()).toEqual({ text: '', url: '' })
    expect(host.applyCellLink('My site', 'https://example.com')).toBe(true)
    expect(docValue(view)).toContain('foo [My site](https://example.com)bar')
    view.destroy()
  })

  it('links an empty cell with the dialog text (defaulted to the URL)', () => {
    const view = createEditor('| A |\n| --- |\n|  |')
    const grid = tableGrid(view)
    grid.focus()
    mousedown(cell(view, 1, 0))
    const host = getActiveCellHost()!
    expect(host.beginCellLink()).toEqual({ text: '', url: '' })
    expect(host.applyCellLink('', 'https://example.com')).toBe(true)
    expect(docValue(view)).toContain('[https://example.com](https://example.com)')
    view.destroy()
  })

  it('applyInline combines bold with italic as nested marks', () => {
    const view = createEditor('| A |\n| --- |\n| hello |')
    const grid = tableGrid(view)
    grid.focus()
    mousedown(cell(view, 1, 0))
    const host = getActiveCellHost()!
    host.applyInline('bold')
    host.applyInline('italic')
    expect(docValue(view)).toContain('***hello***')
    const pill = cell(view, 1, 0).querySelector('.ss-cell-content')!
    expect(pill.innerHTML).toContain('<strong><em>hello</em></strong>')
    // Redundant apply keeps the composition instead of mangling it.
    host.applyInline('bold')
    host.applyInline('italic')
    expect(docValue(view)).toContain('hello')
    expect(docValue(view)).not.toContain('*')
    view.destroy()
  })

  it('applyInline combines code inside bold', () => {
    const view = createEditor('| A |\n| --- |\n| hello |')
    const grid = tableGrid(view)
    grid.focus()
    mousedown(cell(view, 1, 0))
    const host = getActiveCellHost()!
    host.applyInline('code')
    host.applyInline('bold')
    expect(docValue(view)).toContain('**`hello`**')
    expect(cell(view, 1, 0).querySelector('.ss-cell-content')!.innerHTML).toContain(
      '<strong><code>hello</code></strong>',
    )
    view.destroy()
  })

  it('applyInline toggles highlight, sub, and sup in the active cell', () => {
    const view = createEditor('| A |\n| --- |\n| hello |')
    const grid = tableGrid(view)
    grid.focus()
    mousedown(cell(view, 1, 0))
    const host = getActiveCellHost()!
    host.applyInline('highlight')
    host.applyInline('sub')
    host.applyInline('sup')
    expect(docValue(view)).toContain('==~^hello^~==')
    expect(cell(view, 1, 0).querySelector('.ss-cell-content')!.innerHTML).toContain(
      '<mark><sub><sup>hello</sup></sub></mark>',
    )
    // All marks still toggle off together.
    host.applyInline('highlight')
    host.applyInline('sub')
    host.applyInline('sup')
    expect(docValue(view)).toContain('hello')
    expect(docValue(view)).not.toContain('==')
    expect(docValue(view)).not.toContain('~')
    expect(docValue(view)).not.toContain('^')
    view.destroy()
  })

  it('applyInline renders pre-existing sub/sup/highlight cells', () => {
    const view = createEditor('| A |\n| --- |\n| H~2~O and x^2^ and ==y== |')
    const grid = tableGrid(view)
    grid.focus()
    mousedown(cell(view, 1, 0))
    const content = cell(view, 1, 0).querySelector('.ss-cell-content')!.innerHTML
    expect(content).toContain('H<sub>2</sub>O')
    expect(content).toContain('x<sup>2</sup>')
    expect(content).toContain('<mark>y</mark>')
    view.destroy()
  })

  it('applyInline bold round-trips a mixed-marks cell through the streaming serializer', () => {
    const view = createEditor('| A |\n| --- |\n| ***start** middle* |')
    const grid = tableGrid(view)
    grid.focus()
    mousedown(cell(view, 1, 0))
    const host = getActiveCellHost()!
    // The importer normalizes the slightly-off form into a uniform strong+em
    // run, so the bold toggle flips it to italic-only…
    expect(docValue(view)).toContain('***start middle***')
    host.applyInline('bold')
    expect(docValue(view)).toContain('*start middle*')
    expect(cell(view, 1, 0).querySelector('.ss-cell-content')!.innerHTML).toContain(
      '<em>start middle</em>',
    )
    // …and back on again, keeping the marks composed.
    host.applyInline('bold')
    expect(docValue(view)).toContain('***start middle***')
    view.destroy()
  })

  it('Mod+b / Mod+i keyboard shortcuts toggle bold and italic in the grid', () => {
    const view = createEditor('| A |\n| --- |\n| hello |')
    const grid = tableGrid(view)
    grid.focus()
    mousedown(cell(view, 1, 0))
    gridkey(view, 'b', true)
    expect(docValue(view)).toContain('**hello**')
    gridkey(view, 'i', true)
    expect(docValue(view)).toContain('***hello***')
    gridkey(view, 'b', true)
    gridkey(view, 'i', true)
    expect(docValue(view)).toContain('hello')
    expect(docValue(view)).not.toContain('*')
    view.destroy()
  })

  it('Mod+b / Mod+i keyboard shortcuts work across a grid selection', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |')
    const grid = tableGrid(view)
    grid.focus()
    selectRegion(view, 1, 0, 2, 1)
    gridkey(view, 'b', true)
    expect(docValue(view)).toContain('**1**')
    expect(docValue(view)).toContain('**2**')
    expect(docValue(view)).toContain('**3**')
    expect(docValue(view)).toContain('**4**')
    view.destroy()
  })

  it('Mod+b while editing a cell toggles bold on the edited value', () => {
    const view = createEditor('| A |\n| --- |\n| hello |')
    const grid = tableGrid(view)
    grid.focus()
    mousedown(cell(view, 1, 0))
    grid.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    const editInput = view.dom.querySelector('.ss-edit-input') as HTMLInputElement
    expect(editInput).toBeTruthy()
    editInput.value = 'world'
    editInput.dispatchEvent(
      new KeyboardEvent('keydown', { key: 'b', ctrlKey: true, bubbles: true }),
    )
    expect(docValue(view)).toContain('**world**')
    view.destroy()
  })

  it('Mod+b in the fx bar wraps the active cell in bold', () => {
    const view = createEditor('| A |\n| --- |\n| hello |')
    const grid = tableGrid(view)
    grid.focus()
    mousedown(cell(view, 1, 0))
    const fx = view.dom.querySelector('.ss-fx-input') as HTMLInputElement
    fx.focus()
    fx.value = 'world'
    fx.dispatchEvent(new KeyboardEvent('keydown', { key: 'b', ctrlKey: true, bubbles: true }))
    expect(docValue(view)).toContain('**world**')
    view.destroy()
  })

  it('cell masked pill gets interactive actions', async () => {
    const envelope = await encryptField('s3cret', 'pw', { kind: 'field', label: 'Key' })
    const view = createEditor(`| A |\n| --- |\n| !masked[${envelope}]{label="Key"} |`)
    const pill = cell(view, 1, 0).querySelector('.masked-field') as HTMLElement
    expect(pill).toBeTruthy()
    expect(pill.classList.contains('masked-field-cell')).toBe(true)
    expect(pill.querySelector('.masked-field-eye')).toBeTruthy()
    expect(pill.querySelector('.masked-field-copy')).toBeTruthy()
    expect(pill.querySelector('.masked-field-edit-btn')).toBeTruthy()
    ;(pill.querySelector('.masked-field-eye') as HTMLButtonElement).click()
    const overlay = document.body.querySelector('.edi-dialog-overlay') as HTMLElement
    expect(overlay).toBeTruthy()
    const input = overlay.querySelector('.edi-dialog-input') as HTMLInputElement
    input.value = 'pw'
    ;(overlay.querySelector('.toolbar-primary') as HTMLButtonElement).click()
    await vi.waitFor(() => {
      expect(document.body.querySelector('.edi-dialog-overlay')).toBeNull()
    }, { timeout: 5000 })
    expect(pill.querySelector('.masked-field-value')?.textContent).toBe('s3cret')
    expect(pill.classList.contains('masked-field-revealed')).toBe(true)
    view.destroy()
  })

  it('cell masked pill edits inline like a body masked field', async () => {
    const envelope = await encryptField('s3cret', 'pw', { kind: 'field', label: 'Key' })
    const view = createEditor(`| A |\n| --- |\n| !masked[${envelope}]{label="Key"} |`)
    const pill = cell(view, 1, 0).querySelector('.masked-field') as HTMLElement
    ;(pill.querySelector('.masked-field-edit-btn') as HTMLButtonElement).click()

    const overlay = document.body.querySelector('.edi-dialog-overlay') as HTMLElement
    expect(overlay).toBeTruthy()
    const pwInput = overlay.querySelector('.edi-dialog-input') as HTMLInputElement
    pwInput.value = 'pw'
    ;(overlay.querySelector('.toolbar-primary') as HTMLButtonElement).click()
    await vi.waitFor(() => {
      expect(document.body.querySelector('.edi-dialog-overlay')).toBeNull()
    }, { timeout: 5000 })

    const editInput = pill.querySelector('.masked-field-input') as HTMLInputElement
    expect(editInput).toBeTruthy()
    expect(editInput.value).toBe('s3cret')
    editInput.value = 'updated'
    editInput.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))

    // Saving re-encrypts with the same password: no second prompt.
    expect(document.body.querySelector('.edi-dialog-overlay')).toBeNull()
    await vi.waitFor(() => {
      expect(docValue(view)).toContain('!masked[')
    }, { timeout: 5000 })
    expect(docValue(view)).toContain(']{label="Key"}')
    view.destroy()
  })

  it('cell masked pill edit with a wrong password shows the error and never opens the editor', async () => {
    const envelope = await encryptField('s3cret', 'pw', { kind: 'field', label: 'Key' })
    const view = createEditor(`| A |\n| --- |\n| !masked[${envelope}]{label="Key"} |`)
    const pill = cell(view, 1, 0).querySelector('.masked-field') as HTMLElement
    ;(pill.querySelector('.masked-field-edit-btn') as HTMLButtonElement).click()

    const overlay = document.body.querySelector('.edi-dialog-overlay') as HTMLElement
    const pwInput = overlay.querySelector('.edi-dialog-input') as HTMLInputElement
    pwInput.value = 'wrong'
    ;(overlay.querySelector('.toolbar-primary') as HTMLButtonElement).click()
    await vi.waitFor(() => {
      const err = overlay.querySelector('.edi-dialog-error') as HTMLElement
      expect(err.hidden).toBe(false)
    }, { timeout: 15000 })
    expect(overlay.querySelector('.edi-dialog-error')?.textContent).toBe('Incorrect password, or the label was changed after encrypting')
    expect(pill.querySelector('.masked-field-input')).toBeNull()

    const cancel = overlay.querySelector('.edi-dialog-actions .toolbar-btn:not(.toolbar-primary)') as HTMLButtonElement
    cancel.click()
    await vi.waitFor(() => {
      expect(document.body.querySelector('.edi-dialog-overlay')).toBeNull()
    }, { timeout: 15000 })
    expect(pill.querySelector('.masked-field-input')).toBeNull()
    view.destroy()
  }, 30000)

  it('format toolbar inserts an encrypted field into the active cell', async () => {
    const view = createEditor('| A |\n| --- |\n|  |')
    mousedown(cell(view, 0, 0))
    expect(getActiveCellHost()).toBeTruthy()
    expect(getActiveCellHost()!.applyInline('secret')).toBe(true)

    const createOverlay = document.body.querySelector('.edi-dialog-overlay') as HTMLElement
    expect(createOverlay).toBeTruthy()
    const createInputs = createOverlay.querySelectorAll<HTMLInputElement>('.edi-dialog-input')
    createInputs[0]!.value = 'Api'
    createInputs[1]!.value = 'hunter2'
    createInputs[2]!.value = 'pw3'
    createInputs[3]!.value = 'pw3'
    ;(createOverlay.querySelector('.toolbar-primary') as HTMLButtonElement).click()
    await vi.waitFor(() => {
      expect(docValue(view)).toContain('!masked[')
    }, { timeout: 5000 })

    expect(docValue(view)).toContain(']{label="Api"}')
    const pill = cell(view, 0, 0).querySelector('.masked-field') as HTMLElement
    expect(pill.classList.contains('masked-field-cell')).toBe(true)
    view.destroy()
  })

  it('renders the default plain table view without spreadsheet chrome', () => {
    const view = createPlainTable('| A | B |\n| --- | --- |\n| 1 | 2 |')
    expect(view.dom.querySelector('.ss-plain')).toBeTruthy()
    expect(view.dom.querySelector('.spreadsheet')).toBeNull()
    expect(view.dom.querySelector('.ss-grid')).toBeNull()
    expect(view.dom.querySelector('.ss-tools')).toBeNull()
    expect(view.dom.querySelector('.ss-fxbar')).toBeNull()
    expect(view.dom.querySelector('.ss-namebox')).toBeNull()

    const ths = view.dom.querySelectorAll('.ss-plain-table thead th')
    expect(ths.length).toBe(2)
    expect(ths[0]!.textContent).toBe('A')
    expect(ths[1]!.textContent).toBe('B')
    const tds = view.dom.querySelectorAll('.ss-plain-table tbody td')
    expect(tds.length).toBe(2)
    expect(tds[0]!.textContent).toBe('1')
    expect(tds[1]!.textContent).toBe('2')

    // The form control is in the one cluster every block has, labelled from the
    // descriptor's own form list rather than from a per-call-site string.
    const cluster = view.dom.querySelector('.block-controls') as HTMLElement
    expect(cluster.querySelector('.block-control-representation')?.getAttribute('aria-label'))
      .toBe('Source')
    // A table's pair of modes reads like a diagram's: Edit, then Source.
    expect(cluster.querySelector('.block-control-form')?.getAttribute('aria-label')).toBe('Edit')
    view.destroy()
  })

  it('toggles from plain view to spreadsheet mode and back', () => {
    const view = createPlainTable('| A |\n| --- |\n| 1 |')
    formControl(view).click()
    expect(view.dom.querySelector('.spreadsheet')).toBeTruthy()
    expect(view.dom.querySelector('.ss-plain')).toBeNull()
    expect(view.dom.querySelector('.ss-grid')).toBeTruthy()

    formControl(view).click()
    expect(view.dom.querySelector('.ss-plain')).toBeTruthy()
    expect(view.dom.querySelector('.spreadsheet')).toBeNull()
    expect(proseToMarkdown(view.state.doc)).toBe('| A |\n| --- |\n| 1 |\n')
    view.destroy()
  })

  it('Alt+clicking a plain table opens the spreadsheet view', () => {
    const view = createPlainTable('| A | B |\n| --- | --- |\n| 1 | 2 |')
    altClick(view.dom.querySelector('.ss-plain-table') as HTMLElement)
    expect(view.dom.querySelector('.spreadsheet')).toBeTruthy()
    expect(view.dom.querySelector('.ss-plain')).toBeNull()
    view.destroy()
  })

  it('double-clicking a masked-field pill in a plain table keeps its actions', async () => {
    const envelope = await encryptField('s3cret', 'pw', { kind: 'field', label: 'Key' })
    const view = createPlainTable(`| A |\n| --- |\n| !masked[${envelope}]{label="Key"} |`)
    const pill = view.dom.querySelector('.masked-field') as HTMLElement
    pill.dispatchEvent(new MouseEvent('dblclick', { bubbles: true, cancelable: true }))
    expect(view.dom.querySelector('.ss-plain')).toBeTruthy()
    expect(view.dom.querySelector('.spreadsheet')).toBeNull()
    view.destroy()
  })

  it('keeps the row gutter a small fixed width', () => {
    const view = createEditor('| A |\n| --- |\n| 1 |')
    const gutter = view.dom.querySelector('.ss-gutter') as HTMLTableColElement
    expect(gutter).toBeTruthy()
    expect(gutter.style.width).toBe('30px')
    view.destroy()
  })

  it('renders computed formulas and masked pills in the plain view', async () => {
    const envelope = await encryptField('s3cret', 'pw', { kind: 'field', label: 'Key' })
    const view = createPlainTable(
      `| A | B |\n| --- | --- |\n| 5 | =A2*3 |\n| **bold** | !masked[${envelope}]{label="Key"} |`,
    )
    const tds = Array.from(view.dom.querySelectorAll('.ss-plain-table tbody td'))
    expect(tds[1]!.textContent).toBe('15')
    expect(tds[1]!.classList.contains('ss-formula')).toBe(true)
    expect(tds[2]!.querySelector('strong')?.textContent).toBe('bold')
    const pill = tds[3]!.querySelector('.masked-field') as HTMLElement
    expect(pill).toBeTruthy()
    expect(pill.classList.contains('masked-field-cell')).toBe(true)
    ;(pill.querySelector('.masked-field-eye') as HTMLButtonElement).click()
    const overlay = document.body.querySelector('.edi-dialog-overlay') as HTMLElement
    const input = overlay.querySelector('.edi-dialog-input') as HTMLInputElement
    input.value = 'pw'
    ;(overlay.querySelector('.toolbar-primary') as HTMLButtonElement).click()
    await vi.waitFor(() => {
      expect(document.body.querySelector('.edi-dialog-overlay')).toBeNull()
    }, { timeout: 5000 })
    expect(pill.querySelector('.masked-field-value')?.textContent).toBe('s3cret')
    view.destroy()
  })

  it('applyInline bold applies to the whole selection', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| x | **y** |\n| 1 | 2 |')
    const grid = tableGrid(view)
    grid.focus()
    mousedown(cell(view, 1, 0))
    mousedown(cell(view, 1, 1), { shiftKey: true })
    const host = getActiveCellHost()
    expect(host).toBeTruthy()
    host!.applyInline('bold')
    expect(docValue(view)).toContain('**x**')
    expect(docValue(view)).toContain('**y**')
    host!.applyInline('bold')
    expect(docValue(view)).not.toContain('**x**')
    expect(docValue(view)).not.toContain('**y**')
    expect(docValue(view)).toContain('x')
    expect(docValue(view)).toContain('y')
    view.destroy()
  })

  it('applyInline link sets the same URL across the selection', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| a | b |\n| 1 | 2 |')
    const grid = tableGrid(view)
    grid.focus()
    mousedown(cell(view, 1, 0))
    mousedown(cell(view, 1, 1), { shiftKey: true })
    getActiveCellHost()!.applyInline('link', 'https://example.com')
    expect(docValue(view)).toContain('[a](https://example.com)')
    expect(docValue(view)).toContain('[b](https://example.com)')
    view.destroy()
  })
})

describe('TableNodeView fill handle', () => {
  beforeEach(() => {
    document.body.innerHTML = ''
  })

  it('draws the handle on the selected corner and hides it while editing', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    mousedown(cell(view, 0, 0))
    expect(fillHandle(view).parentElement).toBe(cell(view, 0, 0))
    mousedown(cell(view, 1, 1))
    expect(fillHandle(view).parentElement).toBe(cell(view, 1, 1))

    gridkey(view, 'Enter')
    expect(view.dom.querySelector('.ss-fill-handle')).toBeNull()
    view.destroy()
  })

  it('fills a numeric series down the column', () => {
    const view = createEditor('| A |\n| --- |\n| 1 |\n| 2 |\n|  |')
    selectRegion(view, 1, 0, 2, 0)
    dragFill(view, 3, 0)
    expect(parsePipes(docValue(view))).toEqual([['A'], ['1'], ['2'], ['3']])
    view.destroy()
  })

  it('duplicates a single text value down the column', () => {
    const view = createEditor('| A |\n| --- |\n| hi |\n|  |\n|  |')
    mousedown(cell(view, 1, 0))
    dragFill(view, 3, 0)
    expect(parsePipes(docValue(view))).toEqual([['A'], ['hi'], ['hi'], ['hi']])
    view.destroy()
  })

  it('extends embedded-number patterns', () => {
    const view = createEditor('| A |\n| --- |\n| Q1 |\n| Q2 |\n|  |')
    selectRegion(view, 1, 0, 2, 0)
    dragFill(view, 3, 0)
    expect(parsePipes(docValue(view))).toEqual([['A'], ['Q1'], ['Q2'], ['Q3']])
    view.destroy()
  })

  it('repeats a text cycle across rows', () => {
    const view = createEditor('| A |\n| --- |\n| Red |\n| Green |\n|  |')
    selectRegion(view, 1, 0, 2, 0)
    dragFill(view, 3, 0)
    expect(parsePipes(docValue(view))).toEqual([['A'], ['Red'], ['Green'], ['Red']])
    view.destroy()
  })

  it('shifts formula references as it fills down', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| =A2*2 | 0 |\n| 4 | 0 |\n|  |  |\n|  |  |')
    mousedown(cell(view, 1, 0))
    dragFill(view, 4, 0)
    const rows = parsePipes(docValue(view))
    expect(rows[2]?.[0]).toBe('=A3*2')
    expect(rows[3]?.[0]).toBe('=A4*2')
    expect(rows[4]?.[0]).toBe('=A5*2')
    view.destroy()
  })

  it('fills horizontally across a row', () => {
    const view = createEditor('| A | B | C |\n| --- | --- | --- |\n| 5 | 6 |  |')
    selectRegion(view, 1, 0, 1, 1)
    dragFill(view, 1, 2)
    expect(parsePipes(docValue(view))).toEqual([['A', 'B', 'C'], ['5', '6', '7']])
    view.destroy()
  })

  it('tints cells in the drag target region and previews the series', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |\n|  |  |')
    selectRegion(view, 1, 0, 2, 1)
    mousedown(fillHandle(view))
    cell(view, 3, 1).dispatchEvent(new MouseEvent('mousemove', { bubbles: true }))
    expect(cell(view, 3, 1).classList.contains('ss-fill-target')).toBe(true)
    expect(view.dom.querySelector('.ss-fill-tooltip')?.textContent).toBe('5 \u2192 7 \u2192 9')
    document.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }))
    expect(parsePipes(docValue(view))).toEqual([
      ['A', 'B'],
      ['1', '2'],
      ['3', '4'],
      ['5', '6'],
    ])
    view.destroy()
  })

  it('double-clicking the handle autofills down to the adjacent data extent', () => {
    const view = createEditor(
      '| A | B |\n| --- | --- |\n| 1 | 2 |\n|  | 3 |\n|  | 4 |\n|  |  |',
    )
    mousedown(cell(view, 1, 0))
    fillHandle(view).dispatchEvent(new MouseEvent('dblclick', { bubbles: true, cancelable: true }))
    const rows = parsePipes(docValue(view))
    expect(rows[2]).toEqual(['1', '3'])
    expect(rows[3]).toEqual(['1', '4'])
    expect(rows[4]).toEqual(['', ''])
    view.destroy()
  })

  it('Ctrl+D fills the selection down from its top row', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 5 | 6 |\n|  |  |')
    selectRegion(view, 1, 0, 2, 1)
    gridkey(view, 'd', true)
    expect(parsePipes(docValue(view))).toEqual([
      ['A', 'B'],
      ['5', '6'],
      ['5', '6'],
    ])
    view.destroy()
  })

  it('Ctrl+R fills the selection right from its left column', () => {
    const view = createEditor('| A | B | C |\n| --- | --- | --- |\n| 5 |  |  |\n| 7 |  |  |')
    selectRegion(view, 1, 0, 2, 2)
    gridkey(view, 'r', true)
    expect(parsePipes(docValue(view))).toEqual([
      ['A', 'B', 'C'],
      ['5', '5', '5'],
      ['7', '7', '7'],
    ])
    view.destroy()
  })
})

describe('TableNodeView column alignment', () => {
  beforeEach(() => {
    document.body.innerHTML = ''
  })

  it('renders alignment parsed from the delimiter row', () => {
    const view = createEditor('| A | B | C |\n| :--- | :---: | ---: |\n| 1 | 2 | 3 |')
    expect(cell(view, 0, 0).dataset.align).toBe('left')
    expect(cell(view, 0, 1).dataset.align).toBe('center')
    expect(cell(view, 0, 2).dataset.align).toBe('right')
    view.destroy()
  })

  it('aligns the active column and writes the colons into the delimiter row', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    mousedown(cell(view, 0, 1))
    alignTool(view, 'center').click()
    expect(docValue(view)).toContain('| --- | :---: |')
    expect(cell(view, 0, 1).dataset.align).toBe('center')
    expect(cell(view, 0, 0).dataset.align).toBe('none')
    view.destroy()
  })

  it('clears the alignment when the active alignment is clicked again', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    mousedown(cell(view, 0, 1))
    alignTool(view, 'center').click()
    expect(docValue(view)).toContain('| --- | :---: |')
    alignTool(view, 'center').click()
    expect(docValue(view)).toContain('| --- | --- |')
    expect(cell(view, 0, 1).dataset.align).toBe('none')
    expect(alignTool(view, 'center').classList.contains('ss-tool-active')).toBe(false)
    view.destroy()
  })

  it('aligns every selected column and highlights the active button', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    selectRegion(view, 0, 0, 1, 1)
    alignTool(view, 'right').click()
    expect(docValue(view)).toContain('| ---: | ---: |')
    expect(alignTool(view, 'right').classList.contains('ss-tool-active')).toBe(true)
    view.destroy()
  })

  it('preserves alignment when adding a row', () => {
    const view = createEditor('| A | B |\n| :---: | ---: |\n| 1 | 2 |')
    const gutter = rowGutter(view, 1)
    gutter.getBoundingClientRect = () =>
      ({ left: 0, right: 30, top: 100, bottom: 124, width: 30, height: 24, x: 0, y: 100, toJSON: () => ({}) }) as DOMRect
    gutter.dispatchEvent(new MouseEvent('mousemove', { bubbles: true, clientX: 5, clientY: 122 }))
    ;(view.dom.querySelector('.ss-insert-plus') as HTMLElement).click()
    expect(parsePipes(docValue(view))).toHaveLength(3)
    expect(docValue(view)).toContain('| :---: | ---: |')
    view.destroy()
  })

  it('remaps alignment when a column is removed', () => {
    const view = createEditor('| A | B | C |\n| :--- | :---: | ---: |\n| 1 | 2 | 3 |')
    deleteViaMenu(colHeader(view, 1), 'Delete column')
    expect(docValue(view)).toContain('| :--- | ---: |')
    view.destroy()
  })

  it('renders alignment in the plain table view', () => {
    const view = createPlainTable('| A | B |\n| :---: | ---: |\n| 1 | 2 |')
    const tds = view.dom.querySelectorAll('.ss-plain-table tbody td')
    expect(tds[0]!.getAttribute('data-align')).toBe('center')
    expect(tds[1]!.getAttribute('data-align')).toBe('right')
    view.destroy()
  })
})

describe('TableNodeView insert row/column', () => {
  beforeEach(() => {
    document.body.innerHTML = ''
  })

  function hoverInsert(el: Element, clientX = 0, clientY = 0): void {
    el.dispatchEvent(new MouseEvent('mousemove', { bubbles: true, clientX, clientY }))
  }

  function stubRect(el: Element, left: number, right: number, top = 0, bottom = 20): void {
    el.getBoundingClientRect = () =>
      ({ left, right, top, bottom, width: right - left, height: bottom - top, x: left, y: top, toJSON: () => ({}) }) as DOMRect
  }

  function insertPlus(view: EditorView): HTMLElement {
    const plus = view.dom.querySelector('.ss-insert-plus') as HTMLElement | null
    if (!plus) throw new Error('no insert plus rendered')
    return plus
  }

  function guide(view: EditorView): HTMLElement {
    return view.dom.querySelector('.ss-insert-guide') as HTMLElement
  }

  function spreadsheetDom(view: EditorView): HTMLElement {
    return view.dom.querySelector('.spreadsheet') as HTMLElement
  }

  it('has nothing left to yield: the insert button and the controls no longer share a corner', () => {
    // The + used to be measured against the dot grid in the block's left gutter
    // on every guide refresh and hand the click over while the two overlapped.
    // The controls are at the block's right edge now and there is no grid, so
    // the collision and its workaround are both gone.
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    const spreadsheet = spreadsheetDom(view)
    stubRect(insertPlus(view), -16, 0, 44, 60)
    hoverInsert(colHeader(view, 1))
    expect(spreadsheet.classList.contains('ss-guide-near-handle')).toBe(false)
    expect(spreadsheet.querySelector('.block-handle')).toBeNull()
    expect(insertPlus(view).hidden).toBe(false)
    view.destroy()
  })

  it('shows the guide on a column boundary and inserts on click', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    expect(guide(view).hidden).toBe(true)
    hoverInsert(colHeader(view, 1))
    expect(guide(view).hidden).toBe(false)
    expect(spreadsheetDom(view).classList.contains('ss-inserting-col')).toBe(true)
    insertPlus(view).click()
    expect(guide(view).hidden).toBe(true)
    expect(parsePipes(docValue(view))).toEqual([
      ['A', '', 'B'],
      ['1', '', '2'],
    ])
    view.destroy()
  })

  it('only shows the guide near a header boundary, not over its middle', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    const header = colHeader(view, 1)
    stubRect(header, 100, 150)
    hoverInsert(header, 125, 5)
    expect(guide(view).hidden).toBe(true)
    hoverInsert(header, 102, 5)
    expect(guide(view).hidden).toBe(false)
    expect(spreadsheetDom(view).classList.contains('ss-inserting-col')).toBe(true)
    view.destroy()
  })

  it('appends a column when hovering the last column trailing boundary', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    const header = colHeader(view, 1)
    stubRect(header, 100, 150)
    hoverInsert(header, 148, 5)
    expect(guide(view).hidden).toBe(false)
    expect((view.dom.querySelector('.ss-insert-line') as HTMLElement).style.left).toBe('149px')
    expect(insertPlus(view).title).toBe('Append column at the end')
    insertPlus(view).click()
    expect(parsePipes(docValue(view))).toEqual([
      ['A', 'B', ''],
      ['1', '2', ''],
    ])
    view.destroy()
  })

  it('appends a row when hovering the last row bottom boundary', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |')
    const gutter = rowGutter(view, 2)
    stubRect(gutter, 0, 30, 100, 124)
    hoverInsert(gutter, 5, 122)
    expect(guide(view).hidden).toBe(false)
    expect(spreadsheetDom(view).classList.contains('ss-inserting-row')).toBe(true)
    expect(insertPlus(view).title).toBe('Append row at the end')
    insertPlus(view).click()
    expect(parsePipes(docValue(view))).toEqual([
      ['A', 'B'],
      ['1', '2'],
      ['3', '4'],
      ['', ''],
    ])
    view.destroy()
  })

  it('inserts the guided column on a double-click of the header', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    const header = colHeader(view, 1)
    stubRect(header, 100, 150)
    hoverInsert(header, 148, 5)
    expect(guide(view).hidden).toBe(false)
    header.dispatchEvent(new MouseEvent('dblclick', { bubbles: true, cancelable: true }))
    expect(parsePipes(docValue(view))).toEqual([
      ['A', 'B', ''],
      ['1', '2', ''],
    ])
    view.destroy()
  })

  it('inserts the guided row on a double-click of the gutter', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |')
    const gutter = rowGutter(view, 2)
    stubRect(gutter, 0, 30, 100, 124)
    hoverInsert(gutter, 5, 122)
    expect(guide(view).hidden).toBe(false)
    gutter.dispatchEvent(new MouseEvent('dblclick', { bubbles: true, cancelable: true }))
    expect(parsePipes(docValue(view))).toEqual([
      ['A', 'B'],
      ['1', '2'],
      ['3', '4'],
      ['', ''],
    ])
    view.destroy()
  })

  it('hides the guide when hovering the middle of a cell', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    hoverInsert(colHeader(view, 1))
    expect(guide(view).hidden).toBe(false)
    hoverInsert(cell(view, 1, 0), 1000, 1000)
    expect(guide(view).hidden).toBe(true)
    view.destroy()
  })

  it('keeps the guide while the pointer travels to the floating button', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    hoverInsert(colHeader(view, 1))
    const fxbar = view.dom.querySelector('.ss-fxbar') as Element
    hoverInsert(fxbar, 0, 0)
    expect(guide(view).hidden).toBe(false)
    insertPlus(view).click()
    expect(parsePipes(docValue(view))).toEqual([
      ['A', '', 'B'],
      ['1', '', '2'],
    ])
    view.destroy()
  })

  it('shifts references past an inserted column', () => {
    const view = createEditor('| A | B | C |\n| --- | --- | --- |\n| 1 | 2 | =B2 |')
    hoverInsert(colHeader(view, 0))
    insertPlus(view).click()
    expect(parsePipes(docValue(view))).toEqual([
      ['', 'A', 'B', 'C'],
      ['', '1', '2', '=C2'],
    ])
    view.destroy()
  })

  it('carries column alignment across an insertion', () => {
    const view = createEditor('| A | B |\n| :---: | ---: |\n| 1 | 2 |')
    hoverInsert(colHeader(view, 1))
    insertPlus(view).click()
    expect(docValue(view)).toContain('| :---: | --- | ---: |')
    view.destroy()
  })

  it('grows a sum range when a row is inserted above the total', () => {
    const view = createEditor(
      '| Item | Qty |\n| --- | --- |\n| A | 1 |\n| B | 2 |\n| Total | =SUM(B2:B3) |',
    )
    expect(cell(view, 3, 1).textContent).toBe('3')
    hoverInsert(rowGutter(view, 3))
    insertPlus(view).click()
    expect(parsePipes(docValue(view))).toEqual([
      ['Item', 'Qty'],
      ['A', '1'],
      ['B', '2'],
      ['', ''],
      ['Total', '=SUM(B2:B4)'],
    ])
    expect(cell(view, 4, 1).textContent).toBe('3')

    // A value typed into the freshly inserted row flows into the total.
    mousedown(cell(view, 3, 1))
    const fx = view.dom.querySelector('.ss-fx-input') as HTMLInputElement
    fx.value = '5'
    fx.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }))
    expect(cell(view, 4, 1).textContent).toBe('8')
    view.destroy()
  })

  it('shows the guide over a row gutter and inserts above it', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |')
    hoverInsert(rowGutter(view, 2))
    expect(guide(view).hidden).toBe(false)
    expect(spreadsheetDom(view).classList.contains('ss-inserting-row')).toBe(true)
    insertPlus(view).click()
    expect(parsePipes(docValue(view))).toEqual([
      ['A', 'B'],
      ['1', '2'],
      ['', ''],
      ['3', '4'],
    ])
    view.destroy()
  })

  it('shifts references at or below an inserted row', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | =A3 |\n| 3 | 4 |')
    hoverInsert(rowGutter(view, 2))
    insertPlus(view).click()
    expect(parsePipes(docValue(view))).toEqual([
      ['A', 'B'],
      ['1', '=A4'],
      ['', ''],
      ['3', '4'],
    ])
    view.destroy()
  })

  it('leaves references above the insertion point untouched', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | =A2 |\n| 3 | 4 |')
    hoverInsert(rowGutter(view, 2))
    insertPlus(view).click()
    expect(parsePipes(docValue(view))).toEqual([
      ['A', 'B'],
      ['1', '=A2'],
      ['', ''],
      ['3', '4'],
    ])
    view.destroy()
  })
})

describe('TableNodeView formula point mode', () => {
  beforeEach(() => {
    document.body.innerHTML = ''
  })

  function editInput(view: EditorView): HTMLInputElement {
    const input = tableGrid(view).querySelector('.ss-edit-input') as HTMLInputElement | null
    if (!input) throw new Error('no .ss-edit-input rendered')
    return input
  }

  it('inserts a cell reference when clicking while entering a formula', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 5 | 6 |')
    mousedown(cell(view, 1, 0))
    gridkey(view, '=')
    const input = editInput(view)
    expect(input.value).toBe('=')
    mousedown(cell(view, 1, 1))
    expect(input.value).toBe('=B2')
    expect(editInput(view)).toBe(input)
    input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }))
    expect(parsePipes(docValue(view))[1]).toEqual(['=B2', '6'])
    view.destroy()
  })

  it('inserts a range reference when dragging while entering a formula', () => {
    const view = createEditor('| A | B | C |\n| --- | --- | --- |\n| 1 | 2 | 3 |\n| 4 | 5 | 6 |')
    mousedown(cell(view, 1, 0))
    gridkey(view, 'Enter')
    const input = editInput(view)
    input.value = '=SUM('
    input.setSelectionRange(5, 5)
    input.dispatchEvent(new Event('input', { bubbles: true }))
    mousedown(cell(view, 1, 0))
    cell(view, 2, 1).dispatchEvent(new MouseEvent('mousemove', { bubbles: true }))
    document.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }))
    expect(input.value).toBe('=SUM(A2:B3')
    expect(cell(view, 1, 0).classList.contains('ss-point')).toBe(true)
    expect(cell(view, 2, 1).classList.contains('ss-point')).toBe(true)
    input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }))
    expect(parsePipes(docValue(view))[1]?.[0]).toBe('=SUM(A2:B3')
    expect(tableGrid(view).querySelectorAll('.ss-point')).toHaveLength(0)
    view.destroy()
  })

  it('keeps editing when clicking the edit input itself', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 5 | 6 |')
    mousedown(cell(view, 1, 0))
    gridkey(view, 'Enter')
    const input = editInput(view)
    input.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true }))
    expect(editInput(view)).toBe(input)
    view.destroy()
  })

  it('still commits and moves when the cell is not a formula', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 5 | 6 |')
    mousedown(cell(view, 1, 0))
    gridkey(view, 'Enter')
    const input = editInput(view)
    input.value = 'X'
    mousedown(cell(view, 1, 1))
    expect(tableGrid(view).querySelector('.ss-edit-input')).toBeNull()
    expect(parsePipes(docValue(view))[1]).toEqual(['X', '6'])
    view.destroy()
  })

  it('inserts a reference into the fx bar formula', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 5 | 6 |')
    const fx = view.dom.querySelector('.ss-fx-input') as HTMLInputElement
    fx.focus()
    fx.value = '='
    fx.dispatchEvent(new Event('input', { bubbles: true }))
    mousedown(cell(view, 1, 1))
    expect(fx.value).toBe('=B2')
    expect(document.activeElement).toBe(fx)
    view.destroy()
  })

  it('does not treat a highlighted cell as a formula', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| ==x== | 6 |')
    mousedown(cell(view, 1, 0))
    gridkey(view, 'Enter')
    expect(editInput(view).value).toBe('==x==')
    mousedown(cell(view, 1, 1))
    expect(tableGrid(view).querySelector('.ss-edit-input')).toBeNull()
    view.destroy()
  })

  it('replaces the picked reference instead of concatenating', () => {
    const view = createEditor('| A | B | C |\n| --- | --- | --- |\n| 1 | 2 | 3 |')
    mousedown(cell(view, 1, 0))
    gridkey(view, '=')
    const input = editInput(view)
    mousedown(cell(view, 1, 1))
    document.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }))
    mousedown(cell(view, 1, 2))
    document.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }))
    expect(input.value).toBe('=C2')
    view.destroy()
  })

  it('double-clicking a cell finishes the formula and selects that cell', () => {
    const view = createEditor('| A | B | C |\n| --- | --- | --- |\n| 1 | 2 | 3 |\n| 4 | 5 | 6 |')
    mousedown(cell(view, 1, 0))
    gridkey(view, '=')
    mousedown(cell(view, 1, 1))
    document.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }))
    cell(view, 2, 2).dispatchEvent(new MouseEvent('dblclick', { bubbles: true, cancelable: true }))
    expect(parsePipes(docValue(view))[1]?.[0]).toBe('=C3')
    expect(view.dom.querySelector('.ss-namebox')?.textContent).toBe('C3')
    view.destroy()
  })

  it('uses the pointer cursor only while picking references', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    const grid = tableGrid(view)
    mousedown(cell(view, 1, 0))
    gridkey(view, '9')
    expect(editInput(view).value).toBe('9')
    expect(grid.classList.contains('ss-pointing')).toBe(false)
    editInput(view).dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    mousedown(cell(view, 1, 0))
    gridkey(view, '=')
    expect(grid.classList.contains('ss-pointing')).toBe(true)
    view.destroy()
  })

  it('drops the pointer cursor when Escape abandons an fx-bar formula', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    const grid = tableGrid(view)
    const fx = view.dom.querySelector('.ss-fx-input') as HTMLInputElement
    mousedown(cell(view, 1, 0))
    fx.focus()
    fx.value = '='
    fx.dispatchEvent(new Event('input', { bubbles: true }))
    expect(grid.classList.contains('ss-pointing')).toBe(true)
    fx.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }))
    expect(fx.value).toBe('1')
    expect(grid.classList.contains('ss-pointing')).toBe(false)
    view.destroy()
  })

  it('mirrors the in-cell editor into the fx bar', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 5 | 6 |')
    const fx = view.dom.querySelector('.ss-fx-input') as HTMLInputElement
    mousedown(cell(view, 1, 0))
    gridkey(view, '=')
    const input = editInput(view)
    expect(input.value).toBe('=')
    expect(fx.value).toBe('=')
    mousedown(cell(view, 1, 1))
    expect(input.value).toBe('=B2')
    expect(fx.value).toBe('=B2')
    view.destroy()
  })

  it('replaces a picked reference when extending it to a dragged range', () => {
    const view = createEditor('| A | B | C |\n| --- | --- | --- |\n| 1 | 2 | 3 |\n| 4 | 5 | 6 |')
    mousedown(cell(view, 1, 0))
    gridkey(view, '=')
    const input = editInput(view)
    mousedown(cell(view, 1, 1))
    document.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }))
    expect(input.value).toBe('=B2')
    mousedown(cell(view, 2, 1))
    cell(view, 2, 2).dispatchEvent(new MouseEvent('mousemove', { bubbles: true }))
    document.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }))
    expect(input.value).toBe('=B3:C3')
    view.destroy()
  })

  it('resolves formulas through the toolbar checkbox', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 10 | =A2*2 |')
    const input = view.dom.querySelector('.ss-tool-check input') as HTMLInputElement
    expect(input).toBeTruthy()
    expect(input.checked).toBe(false)

    input.checked = true
    input.dispatchEvent(new Event('change', { bubbles: true }))

    const node = view.state.doc.child(0)
    expect(node.attrs._resolved).toBe(true)
    const serialized = proseToMarkdown(view.state.doc)
    expect(serialized).toBe(
      '| A | B |\n| --- | --- |\n| 10 | 20 |\n\n<!-- edi-fml {"B2":"=A2*2"} -->\n',
    )

    const refreshed = view.dom.querySelector('.ss-tool-check input') as HTMLInputElement
    expect(refreshed.checked).toBe(true)
    view.destroy()
  })

  it('untoggles resolution back to formulas', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 10 | =A2*2 |')
    const input = view.dom.querySelector('.ss-tool-check input') as HTMLInputElement
    input.checked = true
    input.dispatchEvent(new Event('change', { bubbles: true }))
    const refreshed = view.dom.querySelector('.ss-tool-check input') as HTMLInputElement
    refreshed.checked = false
    refreshed.dispatchEvent(new Event('change', { bubbles: true }))
    const node = view.state.doc.child(0)
    expect(node.attrs._resolved).toBe(false)
    expect(proseToMarkdown(view.state.doc)).toBe(
      '| A | B |\n| --- | --- |\n| 10 | =A2*2 |\n',
    )
    view.destroy()
  })

  it('keeps the active cell when toggling resolve', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 10 | =A2*2 |')
    mousedown(cell(view, 1, 1))
    expect(view.dom.querySelector('.ss-namebox')?.textContent).toBe('B2')
    const input = view.dom.querySelector('.ss-tool-check input') as HTMLInputElement
    input.checked = true
    input.dispatchEvent(new Event('change', { bubbles: true }))
    expect(view.state.doc.child(0).attrs._resolved).toBe(true)
    expect(view.dom.querySelector('.ss-tool-check input')).toBe(input)
    expect(view.dom.querySelector('.ss-namebox')?.textContent).toBe('B2')
    expect(cell(view, 1, 1).classList.contains('ss-active')).toBe(true)
    view.destroy()
  })
})
describe('emoji autocomplete in a spreadsheet cell', () => {
  it('offers emoji for a `:` token in the fx bar and accepts it', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    mousedown(cell(view, 0, 0))
    const fx = view.dom.querySelector('.ss-fx-input') as HTMLInputElement
    fx.value = ':rocket'
    fx.dispatchEvent(new Event('input', { bubbles: true }))
    expect(document.body.querySelector('.emoji-suggest')).not.toBeNull()

    // The emoji card owns Enter while it is open.
    fx.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }))
    expect(fx.value).toBe('🚀')
    expect(document.body.querySelector('.emoji-suggest')).toBeNull()
    view.destroy()
  })

  it('never offers emoji inside a formula or a range reference', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    mousedown(cell(view, 0, 0))
    const fx = view.dom.querySelector('.ss-fx-input') as HTMLInputElement
    for (const draft of ['=SUM(A1:', '=A1:']) {
      fx.value = draft
      fx.dispatchEvent(new Event('input', { bubbles: true }))
      expect(document.body.querySelector('.emoji-suggest')).toBeNull()
    }
    view.destroy()
  })

  it('offers emoji in the in-cell editor and strips back to the glyph', () => {
    const view = createEditor('| A | B |\n| --- | --- |\n| 1 | 2 |')
    mousedown(cell(view, 0, 0))
    gridkey(view, ':')
    const input = view.dom.querySelector('.ss-edit-input') as HTMLInputElement
    input.value = ':tada'
    input.dispatchEvent(new Event('input', { bubbles: true }))
    expect(document.body.querySelector('.emoji-suggest')).not.toBeNull()
    input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }))
    expect(input.value).toBe('🎉')
    view.destroy()
  })
})
