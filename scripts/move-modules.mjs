#!/usr/bin/env node
/**
 * Move files and fix every TypeScript import that names them.
 *
 * A tool for the source restructure (docs/plans/restructure.md), deleted when
 * it is done. Each step of the restructure is one move table:
 *
 *   { "moves": [["src/mermaid-edit.ts", "frontend/mermaid/edit.ts"], ...] }
 *
 * A row may name a folder, which moves every tracked file under it, and a
 * later row overrides an earlier one for the same file. A moved
 * module takes its unit tests with it: `foo.ts` moving to `bar.ts` also moves
 * `foo.test.ts` (and `foo.view.test.ts` and the like) to `bar.test.ts`, unless
 * the table moves them itself.
 *
 *   node scripts/move-modules.mjs <table.json>           report only
 *   node scripts/move-modules.mjs <table.json> --apply   move and rewrite
 *
 * What it rewrites is only **module specifiers**, read off TypeScript's own
 * syntax tree, never a text search: `import … from`, `export … from`, a bare
 * `import '…'`, `import('…')`, `typeof import('…')` and the `vi.*` calls that
 * take a module path (`vi.mock`, `vi.importActual`, …), plus `@import` in the
 * stylesheets. Each relative specifier is resolved the way the build resolves
 * it (the path itself, then `.ts`, `.tsx`, `.js`, then `/index.ts`), pointed
 * at the file's new place and written back in the same form: no extension if
 * it had none, the same `?raw` query.
 *
 * It refuses to start if any relative specifier in the repository does not
 * resolve today, since one it cannot follow is one it cannot fix. After
 * rewriting it checks that every changed line holds a rewritten specifier and
 * nothing else changed.
 *
 * It does not rewrite Python imports, which are few and edited by hand, or
 * paths in docs and comments. For those it prints every remaining mention of
 * a moved file's old path (and, for Python, its dotted module name) to fix in
 * the same commit.
 */

import { execFileSync } from 'node:child_process'
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import ts from 'typescript'

const ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname), '..')
const SOURCE = /\.(ts|tsx|mts|js|mjs)$/
const STYLES = /\.css$/
const RESOLVE_SUFFIXES = ['', '.ts', '.tsx', '.js', '/index.ts']
const VI_MODULE_CALLS = new Set(['mock', 'doMock', 'unmock', 'doUnmock', 'importActual', 'importMock'])
// Files whose mentions of old paths are not for fixing.
const NO_REPORT = new Set(['package-lock.json'])

function git(...args) {
  return execFileSync('git', args, { cwd: ROOT, encoding: 'utf8' })
}

function trackedFiles() {
  return git('ls-files', '-z').split('\0').filter(Boolean)
}

/** The table's rows, folders expanded and tests paired, as old → new repo paths. */
function expandMoves(table, tracked) {
  const moves = new Map()
  for (const [from, to] of table.moves) {
    const under = tracked.filter((file) => file.startsWith(`${from}/`))
    if (tracked.includes(from)) moves.set(from, to)
    else if (under.length > 0) for (const file of under) moves.set(file, to + file.slice(from.length))
    else throw new Error(`nothing tracked at ${from}`)
  }
  for (const [from, to] of [...moves]) {
    if (!/\.ts$/.test(from) || /\.test\.ts$/.test(from)) continue
    const dir = path.posix.dirname(from)
    const stem = path.posix.basename(from, '.ts')
    for (const file of tracked) {
      if (path.posix.dirname(file) !== dir || moves.has(file)) continue
      const match = new RegExp(`^${escapeRegExp(stem)}\\.((?:[^/]+\\.)?test\\.ts)$`).exec(path.posix.basename(file))
      if (match) moves.set(file, `${to.replace(/\.ts$/, '')}.${match[1]}`)
    }
  }
  const targets = new Map()
  for (const [from, to] of moves) {
    if (targets.has(to)) throw new Error(`${from} and ${targets.get(to)} both move to ${to}`)
    if (existsSync(path.join(ROOT, to)) && !moves.has(to)) throw new Error(`${to} already exists`)
    targets.set(to, from)
  }
  return moves
}

/** Every relative module specifier in `text`, with its span and kind. */
function specifiers(file, text) {
  if (STYLES.test(file)) {
    const found = []
    for (const match of text.matchAll(/@import\s+(['"])(\.\.?\/[^'"]+)\1/g)) {
      const start = match.index + match[0].indexOf(match[2])
      found.push({ value: match[2], start, end: start + match[2].length })
    }
    return found
  }
  const source = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true)
  const found = []
  const take = (node) => {
    if (node && ts.isStringLiteralLike(node) && /^\.\.?\//.test(node.text)) {
      // The literal's text, inside its quotes.
      found.push({ value: node.text, start: node.getStart(source) + 1, end: node.getEnd() - 1 })
    }
  }
  const visit = (node) => {
    if (ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) take(node.moduleSpecifier)
    else if (ts.isImportTypeNode(node) && ts.isLiteralTypeNode(node.argument)) take(node.argument.literal)
    else if (ts.isCallExpression(node)) {
      const callee = node.expression
      const isImport = callee.kind === ts.SyntaxKind.ImportKeyword
      const isVi =
        ts.isPropertyAccessExpression(callee) &&
        ts.isIdentifier(callee.expression) &&
        callee.expression.text === 'vi' &&
        VI_MODULE_CALLS.has(callee.name.text)
      if (isImport || isVi) take(node.arguments[0])
    }
    ts.forEachChild(node, visit)
  }
  visit(source)
  return found
}

/** The repo path `value` names from `file`, and how it was spelled. */
function resolve(file, value, exists) {
  const query = value.includes('?') ? value.slice(value.indexOf('?')) : ''
  const bare = query ? value.slice(0, -query.length) : value
  const base = path.posix.normalize(path.posix.join(path.posix.dirname(file), bare))
  for (const suffix of RESOLVE_SUFFIXES) {
    if (exists(base + suffix)) return { target: base + suffix, suffix, query }
  }
  return null
}

/** How a file at `from` names `target`, spelled as the original was. */
function spell(from, target, suffix, query) {
  const named = suffix ? target.slice(0, -suffix.length) : target
  let relative = path.posix.relative(path.posix.dirname(from), named)
  if (!relative.startsWith('.')) relative = `./${relative}`
  return relative + query
}

function escapeRegExp(text) {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function plan(table) {
  const tracked = trackedFiles()
  const trackedSet = new Set(tracked)
  const moves = expandMoves(table, tracked)
  const newPath = (file) => moves.get(file) ?? file
  const scanned = tracked.filter((file) => SOURCE.test(file) || STYLES.test(file))

  const unresolved = []
  const edits = new Map()
  for (const file of scanned) {
    const text = readFileSync(path.join(ROOT, file), 'utf8')
    const changes = []
    for (const spec of specifiers(file, text)) {
      const found = resolve(file, spec.value, (candidate) => trackedSet.has(candidate))
      if (!found) {
        unresolved.push(`${file}: ${spec.value}`)
        continue
      }
      const rewritten = spell(newPath(file), newPath(found.target), found.suffix, found.query)
      if (rewritten !== spec.value) changes.push({ ...spec, rewritten })
    }
    if (changes.length > 0) edits.set(file, { text, changes })
  }
  if (unresolved.length > 0) {
    throw new Error(`these relative imports resolve to no tracked file, so nothing was moved:\n  ${unresolved.join('\n  ')}`)
  }
  return { moves, edits }
}

function rewrite(text, changes) {
  let out = ''
  let at = 0
  for (const change of [...changes].sort((a, b) => a.start - b.start)) {
    out += text.slice(at, change.start) + change.rewritten
    at = change.end
  }
  return out + text.slice(at)
}

/** Every changed line must hold a rewritten specifier; nothing else may change. */
function checkOnlySpecifiersChanged(file, before, after, changes) {
  const old = before.split('\n')
  const now = after.split('\n')
  if (old.length !== now.length) throw new Error(`${file}: the rewrite changed the number of lines`)
  const written = changes.map((change) => change.rewritten)
  now.forEach((line, k) => {
    if (line !== old[k] && !written.some((spec) => line.includes(spec))) {
      throw new Error(`${file}:${k + 1}: a line changed that holds no rewritten import`)
    }
  })
}

/** Remaining mentions of moved files' old paths, for fixing by hand. */
function leftovers(moves) {
  const needles = []
  for (const from of moves.keys()) {
    needles.push(from)
    if (from.endsWith('.py')) needles.push(from.slice(0, -3).replaceAll('/', '.'))
  }
  // A whole path, not the tail of a longer one (`src/node/table.ts` is not a
  // mention of `node/table.ts`).
  const patterns = needles.map((needle) => ({
    needle,
    pattern: new RegExp(`(^|[^\\w./-])${escapeRegExp(needle)}(?![\\w-])`),
  }))
  const found = []
  for (const file of trackedFiles()) {
    if (NO_REPORT.has(path.posix.basename(file))) continue
    let text
    try {
      text = readFileSync(path.join(ROOT, file), 'utf8')
    } catch {
      continue // Removed by this move, or not text.
    }
    if (text.includes('\0')) continue
    text.split('\n').forEach((line, k) => {
      for (const { needle, pattern } of patterns) {
        if (line.includes(needle) && pattern.test(line)) found.push(`${file}:${k + 1}: ${needle}`)
      }
    })
  }
  return found
}

function main() {
  const [tablePath, flag] = process.argv.slice(2)
  if (!tablePath || (flag && flag !== '--apply')) {
    console.error('usage: node scripts/move-modules.mjs <table.json> [--apply]')
    process.exit(2)
  }
  const apply = flag === '--apply'
  const table = JSON.parse(readFileSync(path.resolve(tablePath), 'utf8'))
  const { moves, edits } = plan(table)

  console.log(`${moves.size} files move:`)
  for (const [from, to] of moves) console.log(`  ${from} → ${to}`)
  const count = [...edits.values()].reduce((sum, edit) => sum + edit.changes.length, 0)
  console.log(`\n${count} imports change, in ${edits.size} files:`)
  for (const [file, { changes }] of edits) {
    for (const change of changes) console.log(`  ${moves.get(file) ?? file}: '${change.value}' → '${change.rewritten}'`)
  }

  if (apply) {
    for (const [from, to] of moves) {
      mkdirSync(path.join(ROOT, path.posix.dirname(to)), { recursive: true })
      git('mv', from, to)
    }
    for (const [file, { text, changes }] of edits) {
      const after = rewrite(text, changes)
      checkOnlySpecifiersChanged(file, text, after, changes)
      writeFileSync(path.join(ROOT, moves.get(file) ?? file), after)
    }
    // The tree as it now stands must resolve as completely as it did before.
    plan({ moves: [] })
    console.log('\nMoved and rewritten; every relative import resolves.')
  } else {
    console.log('\nReport only: run again with --apply to move.')
  }

  const remaining = leftovers(moves)
  console.log(`\n${remaining.length} mentions of old paths${apply ? '' : ', if this were applied'}, to fix by hand:`)
  for (const line of remaining) console.log(`  ${line}`)
}

main()
