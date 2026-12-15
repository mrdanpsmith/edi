/**
 * `npm run dupcheck`: jscpd's duplicate-code scan, held to a ratchet.
 *
 * `.jscpd-ratchet.json` holds two numbers from the last scan: how many clones jscpd
 * found and how many lines they cover. Both are held because each catches creep the
 * other misses: a new small clone raises the count, an existing clone grown longer
 * raises the lines.
 *
 * - **Either number going up fails**, and nothing is written. To accept more
 *   duplication on purpose, raise the numbers in the file by hand.
 * - **When neither goes up and one goes down, the file is lowered automatically**:
 *   a local run rewrites it to the new numbers and says so, so the drop is committed
 *   with the change that made it. CI does not write files it would throw away, and
 *   there a drop only prints a note.
 *
 * A missing file is written from the scan locally and fails in CI.
 *
 * The scan's settings (sizes, ignores) are in `.jscpd.json`; this script adds only
 * the JSON report it reads the numbers from, kept in `build/dupcheck/`.
 */

import { spawnSync } from 'node:child_process'
import { existsSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const JSCPD = fileURLToPath(new URL('../node_modules/jscpd/run-jscpd.js', import.meta.url))
/** Both relative to the directory the scan runs in, the repository root. */
const RATCHET = '.jscpd-ratchet.json'
const REPORT_DIR = join('build', 'dupcheck')
/** The numbers held, keyed as in jscpd's JSON report (`statistics.total`). */
export const METRICS = ['clones', 'duplicatedLines']

/** Which held numbers `current` raised and which it lowered, as `name old → new` lines. */
export function compare(held, current) {
  const rose = []
  const fell = []
  for (const name of METRICS) {
    if (current[name] > held[name]) rose.push(`${name} ${held[name]} → ${current[name]}`)
    else if (current[name] < held[name]) fell.push(`${name} ${held[name]} → ${current[name]}`)
  }
  return { rose, fell }
}

/** The held numbers of a parsed file or report section, or null if one is missing or not a count. */
export function numbers(object) {
  const out = {}
  for (const name of METRICS) {
    const value = object?.[name]
    if (!Number.isInteger(value) || value < 0) return null
    out[name] = value
  }
  return out
}

/**
 * Run jscpd over `.` and return its totals. Its console report is passed through; the
 * JSON one stays in `REPORT_DIR` (gitignored), which jscpd names in its output.
 */
function scan() {
  rmSync(REPORT_DIR, { recursive: true, force: true })
  const run = spawnSync(process.execPath, [JSCPD, '.', '--reporters', 'console,json', '--output', REPORT_DIR], {
    stdio: ['ignore', 'inherit', 'inherit'],
  })
  if (run.error) throw run.error
  if (run.status !== 0) throw new Error(`jscpd exited with ${run.status}`)
  const report = JSON.parse(readFileSync(join(REPORT_DIR, 'jscpd-report.json'), 'utf8'))
  const totals = numbers(report?.statistics?.total)
  if (totals === null) throw new Error(`jscpd's report has no ${METRICS.join(' and ')} totals`)
  return totals
}

function write(totals) {
  writeFileSync(RATCHET, `${JSON.stringify(totals, null, 2)}\n`)
}

function fail(message) {
  console.error(`FAIL ${message}`)
  process.exit(1)
}

function main() {
  const current = scan()
  const shown = METRICS.map((name) => `${name} ${current[name]}`).join(', ')

  if (!existsSync(RATCHET)) {
    if (process.env.CI) fail(`${RATCHET} is missing; run \`npm run dupcheck\` locally to write it`)
    write(current)
    console.log(`dupcheck: wrote ${RATCHET} (${shown})`)
    return
  }
  const held = numbers(JSON.parse(readFileSync(RATCHET, 'utf8')))
  if (held === null) fail(`${RATCHET} needs whole-number ${METRICS.join(' and ')}`)

  const { rose, fell } = compare(held, current)
  if (rose.length > 0) {
    fail(
      `duplication went up (${rose.join(', ')}). jscpd lists every clone above; remove the new ` +
        `duplication, or raise the numbers in ${RATCHET} by hand to accept it.`,
    )
  }
  if (fell.length === 0) {
    console.log(`dupcheck: ${shown}, as held in ${RATCHET}`)
  } else if (process.env.CI) {
    console.log(`dupcheck: duplication went down (${fell.join(', ')}); a local \`npm run dupcheck\` lowers ${RATCHET}`)
  } else {
    write(current)
    console.log(`dupcheck: duplication went down (${fell.join(', ')}); lowered ${RATCHET}, commit it with this change`)
  }
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  try {
    main()
  } catch (error) {
    fail(error instanceof Error ? error.message : String(error))
  }
}
