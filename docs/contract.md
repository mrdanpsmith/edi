# The cross-language contract

`shared/edi-contract.json` is the single source of truth for names that cross
the Python ↔ TypeScript boundary as bare strings:

- **menu commands** — `window.ediMenuCommand("…")` from `backend/shell/menubar.py`
  into `MenuCommands` in `frontend/app/menus.ts`;
- **bridge methods** — the `invoke('…')`/`invokeStream('…')` names against
  `Bridge._handlers` in `backend/bridge.py`;
- **the preference defaults**;
- **bridge error codes** — the `code` an error reply may carry beside its
  message (`errorCodes`), read on the page as `BridgeError.code`.
  `notPermitted` is a file access the user never handed to Edi (see
  [architecture.md](architecture.md)), and `changedOnDisk` is a save refused
  because the file changed on disk since Edi read it (see
  [disk-changes.md](disk-changes.md)). `folderMissing` is a save into a folder
  that no longer exists, which the page may retry with `makeFolders` once the
  reader agrees, and `noDrive` is a save to a drive that isn't connected (both
  in [disk-changes.md](disk-changes.md)). `runDeclined` is a code block run the
  reader said no to in the shell's run prompt (see
  [architecture.md](architecture.md)).

The first three used to drift silently: a rename on one side left a menu item
that did nothing, a call that answered `Unknown method`, or a store disagreeing
with the page.

Each side checks itself against the manifest:

- `backend/tests/test_contract.py` checks Python's `_handlers`, the **built menubar**,
  `DEFAULTS`/`NAMES` and the bridge's error codes;
- `frontend/shell/contract.ts` and `frontend/shell/contract.test.ts` check the page at typecheck
  time.

Payload *schemas* are deliberately not in the manifest. It is names only.

## Objects, not arrays

The two name sections are objects keyed by the name, not arrays of names, and
that shape is load-bearing.

TypeScript widens a JSON array to `string[]`. `typeof
contract.menuCommands[number]` would then be plain `string`, and every derived
type would guard nothing (measured with this repo's tsc 5.9.3).

An object's **keys** survive JSON import as an exact literal union:

```ts
type MenuCommand = keyof typeof contract.menuCommands
```

That is what makes a manifest rename fail `npm run check` rather than the
running application. `contract.test.ts` re-asserts that the unions are still
literal (`IsExactlyString<T> = false` assignments), because a reshape that
widened them again would pass everything else.

Both sections are kept sorted, so a rename diffs as one line.

## The menu command lives on the QAction

The menus are tables of `Command` rows in `backend/shell/menubar.py`, and
`MenuBar._link(action, command, argument="")` is the one place a command
enters the menubar. It calls `setData(command)` on the action and wires
`triggered` to the page (`MainWindow._menu_command`).

`backend/tests/test_contract.py` walks the menus of a built `MenuBar`:

- `_MenusOnly` is a bare `QMainWindow` with the real `MenuBar` and no
  webview, bridge or page;
- it needs the `qapp` fixture, because a widget with no `QApplication` under
  the offscreen platform segfaults rather than raising.

The gate is therefore the menu **as built**, not a regex over the source.
`_MenusOnly` also gives the menu bar one recent document and one open tab, so
the dynamic `openRecent` and `activateTab` items are built and walked too. The
app actions (About, Check for Updates, Settings, Quit) and macOS's
Minimize and Zoom carry no name because they are not commands the page
implements. Neither do the Settings dialog's data actions, which are the
shell's own.

Preferences the page applies but the shell's Settings dialog changes (the
hover band, git commits in Version History) travel the other way, as a
`preferenceChanged` native event naming a preference from the manifest.

An unknown command reaching the page is a `console.error` naming the manifest,
never a silent drop. `runJavaScript` ignores its result, so a `throw` would
land in the same console without any more reach.
