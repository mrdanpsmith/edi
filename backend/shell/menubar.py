"""The native menu bar: File, Edit, Insert, View, Window, Help.

Almost every item is a **page command**: triggering it calls
``window.ediMenuCommand(command, argument)`` in the page. The command name is
stored on the action (``setData``), so ``backend/tests/test_contract.py`` can walk the
built menus and compare them with ``shared/edi-contract.json``.

The menus are written as tables (``_EDIT``, ``_INSERT``, …) of :class:`Command`
rows. A row says what the item is called, which command it sends, which keys
the shell binds to it, and which part of the page's state enables it. Four
parts do not fit a table and are built in code: Open Recent and the Window
menu's tab list (refilled each time they open), the Zoom submenu, and the app
actions (About, Check for Updates, Settings, Quit), which are the shell's own.

**Who owns a key.** A key in ``keys`` is a real Qt shortcut, which the window
takes before the page sees it. Only file, tab, zoom and app commands have one.
The document commands (all of Edit's, and Insert's) leave their keys to the
page, which is the only thing that knows about a CodeMirror buffer's own
selection or a spreadsheet grid's; a menu-bar shortcut would shadow exactly
that. Qt shows a key beside an item only when it owns it, so those items show
none. Where a row has no key on purpose, a comment beside it says what owns it.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import Callable

from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import QMainWindow, QMenu

from ..documents.files import trash_name
from ..documents.recents import Recents

# Mirrors ``ZOOM_LEVELS`` in ``frontend/app/zoom.ts``. The page clamps zoom; this is
# only the View › Zoom submenu's list of rungs.
ZOOM_LEVELS = (0.5, 0.67, 0.75, 0.8, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2, 2.5, 3)

Key = str | QKeySequence.StandardKey


@dataclass(frozen=True)
class Command:
    """One menu item that sends a page command.

    ``enabled_when`` names a flag of :meth:`MenuBar.update` (``has_document``,
    ``can_copy_path``, …). Such an item starts disabled, until the page first
    reports, unless ``starts_enabled``. ``None`` means always enabled.
    """

    label: str
    command: str
    keys: tuple[Key, ...] = ()
    enabled_when: str | None = None
    starts_enabled: bool = False
    checkable: bool = False


SEPARATOR = None
#: Where File › Open Recent goes.
RECENT = "recent"
#: Where View › Zoom goes.
ZOOM = "zoom"

Row = Command | str | None


def _file_rows() -> tuple[Row, ...]:
    return (
        Command("&New", "new", keys=("Ctrl+N",)),
        Command("&Open…", "open", keys=("Ctrl+O",)),
        Command("Open &Path…", "openPath", keys=("Ctrl+Shift+O",)),
        RECENT,
        SEPARATOR,
        Command("&Save", "save", keys=("Ctrl+S",)),
        Command("Save &As…", "saveAs", keys=("Ctrl+Shift+S",)),
        Command("&Revert", "revert", enabled_when="can_revert"),
        SEPARATOR,
        # No key: F2 is the spreadsheet cell editor's edit-in-place key.
        Command("Re&name or Move…", "rename", enabled_when="can_rename"),
        Command("Copy File &Path", "copyFilePath", keys=("Ctrl+Alt+Shift+C",), enabled_when="can_copy_path"),
        # A document's saved versions (`backend/history/history.py`).
        Command("Version &History…", "versionHistory", enabled_when="can_copy_path"),
        SEPARATOR,
        # No key: Ctrl+Shift+E is the page's block-source toggle.
        Command("&Export HTML…", "export", enabled_when="has_document"),
        Command("&Print…", "print", keys=("Ctrl+P",), enabled_when="has_document"),
        SEPARATOR,
        # No key: Cmd/Ctrl+Backspace deletes back to the line start. The
        # confirmation is the shell's own (`confirm_trash`), never the page's.
        Command(f"Move to {trash_name()}…", "moveToTrash", enabled_when="can_rename"),
    )


_EDIT: tuple[Row, ...] = (
    Command("&Undo", "undo"),
    Command("&Redo", "redo"),
    SEPARATOR,
    Command("Cu&t", "cut"),
    Command("&Copy", "copy"),
    Command("Copy as &Markdown", "copyAsMarkdown"),
    Command("&Paste", "paste"),
    Command("Paste as &Markdown", "pasteAsMarkdown"),
    SEPARATOR,
    Command("Select &All", "selectAll"),
    SEPARATOR,
    Command("&Encrypt Selection…", "encrypt"),
    SEPARATOR,
    Command("&Find…", "find"),
    Command("&Replace…", "replace"),
    SEPARATOR,
    # Line numbers as an agent counts them (docs/line-numbers.md). Copying a
    # reference is Ctrl+C in the Go to Line dialog; this item copies it too.
    Command("&Go to Line…", "goToLine", enabled_when="has_document"),
    Command("Copy Line Re&ference", "copyLineReference", enabled_when="can_copy_path"),
)

_INSERT: tuple[Row, ...] = (
    Command("&Table…", "insertTableDefault"),
    Command("&Kanban Board…", "insertKanban"),
    Command("&Image…", "insertImage"),
    SEPARATOR,
    # From a file on disk, so named for the file they read, not the block they make.
    Command("Import &Spreadsheet…", "importTable"),
    Command("Import Te&xt File…", "importText"),
)

# The zoom keys are real shortcuts: Qt takes them before the webview, which is
# what stops Chromium's whole-page zoom from scaling the tab bar and toolbar.
_VIEW: tuple[Row, ...] = (
    Command("&Toolbar", "toggleToolbar", checkable=True),
    SEPARATOR,
    Command(
        "Zoom &In", "zoomIn", keys=(QKeySequence.StandardKey.ZoomIn, "Ctrl+="),
        enabled_when="can_zoom_in", starts_enabled=True,
    ),
    Command(
        "Zoom &Out", "zoomOut", keys=(QKeySequence.StandardKey.ZoomOut,),
        enabled_when="can_zoom_out", starts_enabled=True,
    ),
    Command("&Reset Zoom", "zoomReset", keys=("Ctrl+0",)),
    SEPARATOR,
    ZOOM,
)


def _window_rows() -> tuple[Row, ...]:
    # The Control key on every platform: Cmd+Tab is macOS's app switcher, and Qt
    # spells the Control key `Meta` there. Shift+Tab can reach Qt as Backtab.
    tab = "Meta" if sys.platform == "darwin" else "Ctrl"
    return (
        Command("New &Tab", "newTab", keys=("Ctrl+T",)),
        Command("&Close Tab", "closeTab", keys=("Ctrl+W",), enabled_when="has_tabs"),
        SEPARATOR,
        Command("&Next Tab", "nextTab", keys=(f"{tab}+Tab",), enabled_when="has_other_tabs"),
        Command(
            "&Previous Tab", "previousTab", keys=(f"{tab}+Shift+Tab", f"{tab}+Shift+Backtab"),
            enabled_when="has_other_tabs",
        ),
    )


_HELP: tuple[Row, ...] = (
    Command("&Edi Guide…", "helpGuide"),
    Command("&Formula Reference…", "formulaReference"),
)


@dataclass(frozen=True)
class AppHandlers:
    """What the shell's own items do. None of them is a page command."""

    about: Callable[[], object]
    check_for_updates: Callable[[], object]
    settings: Callable[[], object]
    manage_recents: Callable[[], object]
    clear_recents: Callable[[], object]


def recent_label(path: str) -> str:
    """Menu text for a recent document: its file name, qualified by its folder."""
    name = os.path.basename(path) or path
    parent = os.path.dirname(path)
    return f"{name} — {parent}" if parent else name


class MenuBar:
    """Builds ``window``'s menu bar and keeps it in step with the page.

    ``send(command, argument)`` runs a page command, and ``recent_files()`` is
    the list Open Recent offers. The menus are kept as attributes because
    PySide6 hands their ownership to Python: dropping the reference would
    delete the C++ menu.
    """

    def __init__(
        self,
        window: QMainWindow,
        send: Callable[[str, str], None],
        app: AppHandlers,
        recent_files: Callable[[], list[str]],
    ) -> None:
        self._window = window
        self._send = send
        self._app = app
        self._recent_files = recent_files
        self._actions: dict[str, QAction] = {}
        self._enabled_when: list[tuple[QAction, str]] = []
        self._zoom_actions: dict[float, QAction] = {}
        self._open_tabs: list[dict] = []
        self._tab_group: QActionGroup | None = None
        #: The Window menu's current tab entries (and the separator before them).
        self.tab_actions: list[QAction] = []

        bar = window.menuBar()
        self.file_menu = bar.addMenu("&File")
        self.recent_menu = QMenu("Open &Recent", window)
        self._fill(self.file_menu, _file_rows())
        self.edit_menu = self._fill(bar.addMenu("&Edit"), _EDIT)
        self.insert_menu = self._fill(bar.addMenu("&Insert"), _INSERT)
        self.view_menu = self._fill(bar.addMenu("&View"), _VIEW)
        self.window_menu = bar.addMenu("&Window")
        if sys.platform == "darwin":
            self._add_macos_window_items()
        self._fill(self.window_menu, _window_rows())
        self.window_menu.aboutToShow.connect(self.refresh_tabs)
        self.help_menu = self._fill(bar.addMenu("&Help"), _HELP)
        self.action("toggleToolbar").setChecked(True)
        self._add_app_actions()

    def action(self, command: str) -> QAction:
        """The item that sends ``command``, one of the tables' commands."""
        return self._actions[command]

    @property
    def app_actions(self) -> tuple[QAction, QAction, QAction, QAction]:
        """About, Check for Updates, Settings and Quit, in that order."""
        return (self.about_action, self.check_updates_action, self.settings_action, self.quit_action)

    # --- Following the page ------------------------------------------------

    def update(
        self,
        can_revert: bool,
        can_copy_path: bool,
        toolbar_visible: bool,
        can_rename: bool = False,
        zoom_factor: float = 1.0,
        can_zoom_in: bool = True,
        can_zoom_out: bool = True,
        has_document: bool = False,
        tabs: list[dict] | None = None,
    ) -> None:
        """Follow the page's ``setMenuState``: what is enabled, what is checked,
        and the open tabs (``[{"id", "title", "path", "active"}]`` in tab-strip
        order, already checked by the bridge)."""
        self._open_tabs = list(tabs or [])
        flags = {
            "can_revert": can_revert,
            "can_copy_path": can_copy_path,
            "can_rename": can_rename,
            "can_zoom_in": can_zoom_in,
            "can_zoom_out": can_zoom_out,
            "has_document": has_document,
            "has_tabs": bool(self._open_tabs),
            "has_other_tabs": len(self._open_tabs) > 1,
        }
        for action, flag in self._enabled_when:
            action.setEnabled(flags[flag])
        self.action("toggleToolbar").setChecked(toolbar_visible)
        nearest = min(self._zoom_actions, key=lambda level: abs(level - zoom_factor))
        self._zoom_actions[nearest].setChecked(True)

    def refresh_recent(self) -> None:
        """Refill File › Open Recent from the stored recent documents.

        Each entry is the file name plus its folder, so two `notes.md` stay
        apart; the full path is the tooltip. Manage and Clear are the shell's
        own dialog and prompt, never page commands, so nothing in the page can
        list or wipe the history. Clear goes by the whole history, not the
        shown list, which leaves out files missing right now.
        """
        menu = self.recent_menu
        menu.clear()
        paths = self._recent_files()
        if not paths:
            menu.addAction("No recent documents").setEnabled(False)
        for path in paths:
            action = menu.addAction(recent_label(path))
            action.setToolTip(path)
            self._link(action, "openRecent", path)
        menu.addSeparator()
        manage = menu.addAction("&Manage Recent Documents…")
        manage.triggered.connect(lambda _checked=False: self._app.manage_recents())
        clear = menu.addAction("&Clear Recent Documents…")
        clear.setEnabled(bool(paths) or bool(Recents().history()))
        clear.triggered.connect(lambda _checked=False: self._app.clear_recents())

    def refresh_tabs(self) -> None:
        """Redraw the Window menu's tab list from the page's last report.

        Each entry activates its tab by id, the active one checked, with the
        full path as the tooltip.
        """
        for action in self.tab_actions:
            self.window_menu.removeAction(action)
            action.deleteLater()
        self.tab_actions = []
        if self._tab_group is not None:
            self._tab_group.deleteLater()
            self._tab_group = None
        if not self._open_tabs:
            return
        self.tab_actions.append(self.window_menu.addSeparator())
        group = self._tab_group = QActionGroup(self._window)
        group.setExclusive(True)
        for tab in self._open_tabs:
            # `&&`, or a file called `R&D.md` would show as an underlined D.
            action = QAction(tab["title"].replace("&", "&&"), group)
            action.setCheckable(True)
            action.setChecked(tab["active"])
            if tab["path"]:
                action.setToolTip(tab["path"])
            self._link(action, "activateTab", tab["id"])
            self.window_menu.addAction(action)
            self.tab_actions.append(action)

    # --- Building ----------------------------------------------------------

    def _fill(self, menu: QMenu, rows: tuple[Row, ...]) -> QMenu:
        for row in rows:
            if row is SEPARATOR:
                menu.addSeparator()
            elif row == RECENT:
                # Refilled each time it opens: the list changes as documents
                # are opened and as their files come and go on disk.
                menu.addMenu(self.recent_menu)
                self.recent_menu.aboutToShow.connect(self.refresh_recent)
            elif row == ZOOM:
                self._add_zoom_menu(menu)
            elif isinstance(row, Command):
                menu.addAction(self._command_action(row))
        return menu

    def _command_action(self, row: Command) -> QAction:
        action = QAction(row.label, self._window)
        if row.keys:
            action.setShortcuts([QKeySequence(key) for key in row.keys])
        action.setCheckable(row.checkable)
        if row.enabled_when is not None:
            action.setEnabled(row.starts_enabled)
            self._enabled_when.append((action, row.enabled_when))
        self._actions[row.command] = action
        return self._link(action, row.command)

    def _link(self, action: QAction, command: str, argument: str = "") -> QAction:
        """Name ``action``'s page command on it, and send that when triggered.

        ``argument`` is part of what the action is (a zoom rung, a recent path),
        so it is bound here rather than read when it fires.
        """
        action.setData(command)
        action.triggered.connect(lambda _checked=False, cmd=command, arg=argument: self._send(cmd, arg))
        return action

    def _add_zoom_menu(self, parent: QMenu) -> None:
        menu = parent.addMenu("&Zoom")
        group = QActionGroup(self._window)
        group.setExclusive(True)
        for level in ZOOM_LEVELS:
            action = QAction(f"{round(level * 100)}%", self._window)
            action.setCheckable(True)
            self._link(action, "zoomTo", str(level))
            group.addAction(action)
            menu.addAction(action)
            self._zoom_actions[level] = action

    def _add_macos_window_items(self) -> None:
        """Minimize and Zoom, which macOS expects in Window and Qt does not add."""
        window = self._window
        minimize = QAction("&Minimize", window)
        minimize.setShortcut(QKeySequence("Ctrl+M"))
        minimize.triggered.connect(lambda _checked=False: window.showMinimized())
        zoom = QAction("&Zoom", window)
        zoom.triggered.connect(
            lambda _checked=False: window.showNormal() if window.isMaximized() else window.showMaximized()
        )
        self.window_menu.addAction(minimize)
        self.window_menu.addAction(zoom)
        self.window_menu.addSeparator()

    def _add_app_actions(self) -> None:
        """About, Check for Updates, Settings and Quit: the shell's own.

        Each carries a menu role, which on macOS moves it into the application
        menu (with Cmd+, and Cmd+Q). There all four go in Help for Qt to move,
        with no separators, which would be left trailing the Help items. On
        Linux and Windows each goes where those platforms keep it, after a
        separator: About and Check for Updates in Help, Settings in Edit, Quit
        in File.
        """
        window = self._window
        self.about_action = QAction("&About Edi…", window)
        self.about_action.setMenuRole(QAction.MenuRole.AboutRole)
        self.about_action.triggered.connect(lambda _checked=False: self._app.about())
        self.check_updates_action = QAction("Check for &Updates…", window)
        self.check_updates_action.setMenuRole(QAction.MenuRole.ApplicationSpecificRole)
        self.check_updates_action.triggered.connect(lambda _checked=False: self._app.check_for_updates())
        self.settings_action = QAction("&Settings…", window)
        self.settings_action.setMenuRole(QAction.MenuRole.PreferencesRole)
        self.settings_action.setShortcut(QKeySequence("Ctrl+,"))
        self.settings_action.triggered.connect(lambda _checked=False: self._app.settings())
        self.quit_action = QAction("&Quit Edi", window)
        self.quit_action.setMenuRole(QAction.MenuRole.QuitRole)
        self.quit_action.setShortcut(QKeySequence("Ctrl+Q"))
        self.quit_action.triggered.connect(window.close)

        if sys.platform == "darwin":
            for action in self.app_actions:
                self.help_menu.addAction(action)
            return
        for menu, actions in (
            (self.help_menu, (self.about_action, self.check_updates_action)),
            (self.edit_menu, (self.settings_action,)),
            (self.file_menu, (self.quit_action,)),
        ):
            menu.addSeparator()
            for action in actions:
                menu.addAction(action)
