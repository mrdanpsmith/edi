/**
 * Preferences that outlive a run: the toolbar row, the options in Settings…
 * that the page applies, and the document zoom level.
 *
 * **The store is the shell's, not the page's.** `window.ediPreferences` is
 * injected by `backend/shell/window.py`'s document-creation script before this bundle
 * runs — which is the whole reason a read can be synchronous here, and zoom has
 * to be applied before the editor's first paint. Writes go back over the bridge
 * to the same `QSettings` the recent-files list uses.
 *
 * It is not `localStorage`, and it cannot be: the app never creates a
 * `QWebEngineProfile`, so the page runs on the *default* profile, which is
 * off-the-record — `QWebEngineProfile.defaultProfile().isOffTheRecord()` is
 * `True` and every byte of web storage it holds is dropped when the process
 * exits. A packaged build showed this most plainly, since `build-pyzip.sh`
 * extracts to a fresh temp directory per run, so even a persistent web profile
 * would have keyed the app's origin by a path that no longer exists. Nothing
 * about that was migration-worthy: those keys had never reached a disk.
 *
 * `current` is seeded from the injected snapshot and is then the page's own
 * record of what it has asked for, because the menu checkmarks are published
 * from it (`setMenuState`) and a re-read of the injection would answer with the
 * answers this window booted with. A change made in the shell's Settings dialog
 * arrives as a `preferenceChanged` event and goes through `adoptPreference`.
 */
import { type PreferenceName } from '../shell/contract'
import { invoke } from '../shell/bridge'

export interface Preferences {
  zoomFactor: number
  toolbarVisible: boolean
  hoverBand: boolean
  /** Version History lists a git-tracked document's commits beside Edi's versions. */
  gitHistory: boolean
}

/**
 * Must match `DEFAULTS` in `backend/settings/preferences.py`, and both must match
 * `shared/edi-contract.json`'s `preferences` — that is the manifest this
 * declaration is checked against, by name at typecheck time (`satisfies`, so
 * a preference renamed or added only in the manifest fails `npm run check`
 * here) and by value in `frontend/shell/contract.test.ts`, which is where Python's
 * `backend/tests/test_contract.py` points too. Both are load-bearing: this is what a
 * page gets when there is no shell to ask (`npm run dev` in a browser, a unit
 * test), and that is what the shell injects when it has never been asked a
 * question.
 */
export const DEFAULT_PREFERENCES: Preferences = {
  zoomFactor: 1,
  toolbarVisible: true,
  hoverBand: true,
  gitHistory: true,
} satisfies Record<PreferenceName, number | boolean>

/**
 * The injected snapshot, or the defaults, with each value taken only if it is
 * the right shape — a shell built from an older edi, or a hand-edited
 * `Edi.conf` behind it, must not be able to put a string where the editor
 * wants a factor.
 */
function injected(): Preferences {
  const raw = (window.ediPreferences ?? {}) as Partial<Record<keyof Preferences, unknown>>
  const zoom = Number(raw.zoomFactor)
  return {
    zoomFactor: typeof raw.zoomFactor === 'number' && Number.isFinite(zoom) ? zoom : DEFAULT_PREFERENCES.zoomFactor,
    toolbarVisible: typeof raw.toolbarVisible === 'boolean' ? raw.toolbarVisible : DEFAULT_PREFERENCES.toolbarVisible,
    hoverBand: typeof raw.hoverBand === 'boolean' ? raw.hoverBand : DEFAULT_PREFERENCES.hoverBand,
    gitHistory: typeof raw.gitHistory === 'boolean' ? raw.gitHistory : DEFAULT_PREFERENCES.gitHistory,
  }
}

const current: Preferences = injected()

/** Every preference as this window last understood it. */
export function currentPreferences(): Preferences {
  return current
}

/**
 * Ask the shell to persist one preference. Fire-and-forget, like the menu state:
 * a preference is not worth failing an action over, and the page has already
 * applied the change by the time this is called — `current` is the page's
 * record, and the shell is the one that has to catch up.
 */
export function savePreference<K extends keyof Preferences>(name: K, value: Preferences[K]): void {
  current[name] = value
  void invoke('setPreference', { name, value }).catch(() => undefined)
}

/**
 * Take a value the shell has already stored, from its own Settings dialog (a
 * `preferenceChanged` event). Nothing is written back: the shell's store is
 * where the value came from. A name the page does not know, or a value of the
 * wrong shape, is refused, for the same reason `injected` checks shapes.
 * Returns whether `current` took it.
 */
export function adoptPreference(name: string, value: unknown): boolean {
  if (!Object.hasOwn(DEFAULT_PREFERENCES, name)) return false
  const key = name as keyof Preferences
  if (typeof value !== typeof DEFAULT_PREFERENCES[key]) return false
  if (typeof value === 'number' && !Number.isFinite(value)) return false
  ;(current as unknown as Record<string, unknown>)[key] = value
  return true
}

/**
 * Re-read the injected snapshot. Tests that boot a page with different
 * preferences use this; production reads it once at module load.
 */
export function resetPreferences(): void {
  Object.assign(current, injected())
}
