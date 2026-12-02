import { beforeEach, describe, expect, it, vi } from 'vitest'

import {
  confirmWritePath,
  dirname,
  fileExtension,
  fileName,
  imageReference,
  isAbsolutePath,
  isSupportedFile,
  listHistory,
  pickExportPath,
  pickImageImportPath,
  pickImportPath,
  pickOpenPath,
  pickRenamePath,
  pickTypedOpenPath,
  pickSavePath,
  pickTextImportPath,
  printHtml,
  readAnyTextFile,
  readHistoryVersion,
  readTextFile,
  renameTextFile,
  UNTITLED,
  writeTextFile,
} from './files'

vi.mock('../shell/bridge', () => ({
  invoke: vi.fn(),
}))

import { invoke } from '../shell/bridge'

beforeEach(() => {
  vi.mocked(invoke).mockReset()
})

describe('bridge wrappers', () => {
  it('readTextFile passes the path to the bridge', async () => {
    vi.mocked(invoke).mockResolvedValue('hello')
    await expect(readTextFile('/tmp/a.md')).resolves.toBe('hello')
    expect(invoke).toHaveBeenCalledWith('readTextFile', { path: '/tmp/a.md' })
  })

  it('readAnyTextFile passes the path to the bridge', async () => {
    vi.mocked(invoke).mockResolvedValue('raw')
    await expect(readAnyTextFile('/tmp/a.log')).resolves.toBe('raw')
    expect(invoke).toHaveBeenCalledWith('readAnyTextFile', { path: '/tmp/a.log' })
  })

  it('writeTextFile passes the path and content to the bridge', async () => {
    vi.mocked(invoke).mockResolvedValue(undefined)
    await expect(writeTextFile('/tmp/a.md', 'body')).resolves.toBeUndefined()
    expect(invoke).toHaveBeenCalledWith('writeTextFile', {
      path: '/tmp/a.md',
      content: 'body',
      history: false,
    })
  })

  it('writeTextFile asks for a version only when told to', async () => {
    vi.mocked(invoke).mockResolvedValue(undefined)
    await writeTextFile('/tmp/a.md', 'body', { history: true })
    expect(invoke).toHaveBeenCalledWith('writeTextFile', {
      path: '/tmp/a.md',
      content: 'body',
      history: true,
    })
  })

  it('listHistory and readHistoryVersion pass the path (and version) to the bridge', async () => {
    const history = { versions: [{ id: 'a'.repeat(40), time: 1, message: 'Saved' }], git: null }
    vi.mocked(invoke).mockResolvedValueOnce(history).mockResolvedValueOnce('old text')
    await expect(listHistory('/tmp/a.md')).resolves.toEqual(history)
    await expect(readHistoryVersion('/tmp/a.md', 'a'.repeat(40))).resolves.toBe('old text')
    expect(invoke).toHaveBeenNthCalledWith(1, 'listHistory', { path: '/tmp/a.md', git: false })
    expect(invoke).toHaveBeenNthCalledWith(2, 'readHistoryVersion', {
      path: '/tmp/a.md',
      id: 'a'.repeat(40),
      source: 'edi',
    })
  })

  it('listHistory asks for git commits, and readHistoryVersion reads one', async () => {
    vi.mocked(invoke).mockResolvedValueOnce({ versions: [], git: null }).mockResolvedValueOnce('committed')
    await listHistory('/tmp/a.md', { git: true })
    await readHistoryVersion('/tmp/a.md', 'c'.repeat(40), 'git')
    expect(invoke).toHaveBeenNthCalledWith(1, 'listHistory', { path: '/tmp/a.md', git: true })
    expect(invoke).toHaveBeenNthCalledWith(2, 'readHistoryVersion', {
      path: '/tmp/a.md',
      id: 'c'.repeat(40),
      source: 'git',
    })
  })

  it('renameTextFile hands the old name, the new one and the body over in one call', async () => {
    vi.mocked(invoke).mockResolvedValue(undefined)
    await expect(renameTextFile('/tmp/a.md', '/tmp/b.md', 'body')).resolves.toBeUndefined()
    // One call, not a write followed by a delete: the document is never on disk
    // under both names.
    expect(invoke).toHaveBeenCalledTimes(1)
    expect(invoke).toHaveBeenCalledWith('renameTextFile', {
      oldPath: '/tmp/a.md',
      newPath: '/tmp/b.md',
      content: 'body',
    })
  })

  it('pickOpenPath resolves to null when the user cancels', async () => {
    vi.mocked(invoke).mockResolvedValue(null)
    await expect(pickOpenPath()).resolves.toBeNull()
    expect(invoke).toHaveBeenCalledWith('pickOpenPath', {})
  })

  it('pickOpenPath resolves to the chosen paths', async () => {
    vi.mocked(invoke).mockResolvedValue(['/tmp/a.md', '/tmp/b.md'])
    await expect(pickOpenPath()).resolves.toEqual(['/tmp/a.md', '/tmp/b.md'])
  })

  it('pickTypedOpenPath passes the base directory', async () => {
    vi.mocked(invoke).mockResolvedValue('/tmp/notes/a.md')
    await expect(pickTypedOpenPath('/tmp/notes')).resolves.toBe('/tmp/notes/a.md')
    expect(invoke).toHaveBeenCalledWith('pickTypedOpenPath', { baseDir: '/tmp/notes' })
  })

  it('pickRenamePath passes the document being renamed', async () => {
    vi.mocked(invoke).mockResolvedValue('/tmp/archive/a.md')
    await expect(pickRenamePath('/tmp/notes/a.md')).resolves.toBe('/tmp/archive/a.md')
    expect(invoke).toHaveBeenCalledWith('pickRenamePath', { path: '/tmp/notes/a.md' })
  })

  it('confirmWritePath passes the document to be saved', async () => {
    vi.mocked(invoke).mockResolvedValueOnce(true)
    await expect(confirmWritePath('/tmp/notes/linked.md')).resolves.toBe(true)
    expect(invoke).toHaveBeenCalledWith('confirmWritePath', { path: '/tmp/notes/linked.md' })
  })

  it('pickSavePath passes the default name', async () => {
    vi.mocked(invoke).mockResolvedValue('/tmp/Untitled.md')
    await expect(pickSavePath('Untitled.md')).resolves.toBe('/tmp/Untitled.md')
    expect(invoke).toHaveBeenCalledWith('pickSavePath', { defaultName: 'Untitled.md' })
  })

  it('pickExportPath passes the default name', async () => {
    vi.mocked(invoke).mockResolvedValue('/tmp/out.html')
    await expect(pickExportPath('out.html')).resolves.toBe('/tmp/out.html')
    expect(invoke).toHaveBeenCalledWith('pickExportPath', { defaultName: 'out.html' })
  })

  it('printHtml hands the page and the document path over', async () => {
    vi.mocked(invoke).mockResolvedValue(true)
    await expect(printHtml('<html></html>', '/tmp/a.md')).resolves.toBe(true)
    expect(invoke).toHaveBeenCalledWith('printHtml', { html: '<html></html>', documentPath: '/tmp/a.md' })
  })

  it('pickImportPath resolves a path', async () => {
    vi.mocked(invoke).mockResolvedValue('/tmp/data.csv')
    await expect(pickImportPath()).resolves.toBe('/tmp/data.csv')
    expect(invoke).toHaveBeenCalledWith('pickImportPath', {})
  })

  it('pickTextImportPath resolves a path', async () => {
    vi.mocked(invoke).mockResolvedValue('/tmp/data.txt')
    await expect(pickTextImportPath()).resolves.toBe('/tmp/data.txt')
    expect(invoke).toHaveBeenCalledWith('pickTextImportPath', {})
  })

  it('pickImageImportPath resolves a path', async () => {
    vi.mocked(invoke).mockResolvedValue('/tmp/pic.png')
    await expect(pickImageImportPath()).resolves.toBe('/tmp/pic.png')
    expect(invoke).toHaveBeenCalledWith('pickImageImportPath', {})
  })
})

describe('fileExtension', () => {
  it('returns the lowercase extension', () => {
    expect(fileExtension('/home/user/notes.MD')).toBe('md')
  })

  it('returns empty string when there is no extension', () => {
    expect(fileExtension('/home/user/notes')).toBe('')
  })

  it('handles dotfiles', () => {
    expect(fileExtension('/home/user/.gitignore')).toBe('gitignore')
  })
})

describe('fileName', () => {
  it('strips the directory and extension', () => {
    expect(fileName('/home/user/notes.md')).toBe('notes')
  })

  it('keeps the name when there is no extension', () => {
    expect(fileName('README')).toBe('README')
  })
})

describe('isSupportedFile', () => {
  it('accepts supported markdown extensions', () => {
    expect(isSupportedFile('/tmp/a.md')).toBe(true)
    expect(isSupportedFile('/tmp/a.markdown')).toBe(true)
    expect(isSupportedFile('/tmp/a.mermaid')).toBe(true)
    expect(isSupportedFile('/tmp/a.mmd')).toBe(true)
    expect(isSupportedFile('/tmp/A.MMD')).toBe(true)
  })

  it('rejects unsupported extensions', () => {
    expect(isSupportedFile('/tmp/a.pdf')).toBe(false)
    expect(isSupportedFile('/tmp/a')).toBe(false)
  })
})

describe('isAbsolutePath', () => {
  it('detects absolute paths', () => {
    expect(isAbsolutePath('/tmp/a.md')).toBe(true)
    expect(isAbsolutePath('a.md')).toBe(false)
  })
})

describe('dirname', () => {
  it('returns the parent directory', () => {
    expect(dirname('/home/user/docs/notes.md')).toBe('/home/user/docs')
  })

  it('returns the root for a top-level path', () => {
    expect(dirname('/notes.md')).toBe('/')
  })
})

describe('imageReference', () => {
  it('uses a relative path when the image is inside the doc directory', () => {
    expect(imageReference('/docs/notes.md', '/docs/img/pic.png')).toBe('img/pic.png')
  })

  it('keeps the absolute path when the image is elsewhere', () => {
    expect(imageReference('/docs/notes.md', '/home/user/Pictures/pic.png')).toBe(
      '/home/user/Pictures/pic.png',
    )
  })

  it('keeps the absolute path for an unsaved document', () => {
    expect(imageReference(null, '/home/user/pic.png')).toBe('/home/user/pic.png')
  })
})

describe('UNTITLED', () => {
  it('is the untitled placeholder', () => {
    expect(UNTITLED).toBe('Untitled')
  })
})
