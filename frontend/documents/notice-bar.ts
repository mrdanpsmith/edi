/**
 * The bar above the editor that the changed-on-disk notice and the remote
 * images notice both use: a message, then a row of buttons. Styled by
 * `disk-changes.css`.
 */
export interface NoticeBar {
  bar: HTMLDivElement
  message: HTMLSpanElement
  /** Append a button to the actions; `primary` marks the default choice. */
  button(label: string, onClick: () => void, primary?: boolean): void
}

/** A detached notice bar; `className` is added to `edi-disk-bar`. */
export function createNoticeBar(className?: string): NoticeBar {
  const bar = document.createElement('div')
  bar.className = className ? `edi-disk-bar ${className}` : 'edi-disk-bar'
  bar.setAttribute('role', 'status')
  const message = document.createElement('span')
  message.className = 'edi-disk-bar-message'
  const actions = document.createElement('span')
  actions.className = 'edi-disk-bar-actions'
  bar.append(message, actions)
  const button = (label: string, onClick: () => void, primary = false): void => {
    const element = document.createElement('button')
    element.type = 'button'
    element.className = primary ? 'toolbar-btn toolbar-primary' : 'toolbar-btn'
    element.textContent = label
    element.addEventListener('click', onClick)
    actions.append(element)
  }
  return { bar, message, button }
}
