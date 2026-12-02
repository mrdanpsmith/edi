"""Main window: native Qt shell hosting the frontend in a webview."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QFile, QPoint, QUrl, Qt
from PySide6.QtGui import QAction, QActionGroup, QDesktopServices, QIcon, QKeySequence, QPixmap
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineScript, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from .bridge import Bridge
from .historymanager import HistoryManager
from .files import check_rename_target, check_typed_open_path, resolve_typed_path, trash_name
from .preferences import Preferences
from .printing import PrintJob
from .recents import Recents
from .recentsmanager import RecentsManager, confirm_clear
from .remote import shared_hosts
from .rundialog import RunCodeDialog
from .settingsdialog import Action, Option, SettingsDialog
from .updates import UpdateCheck, UpdateResult, UpdateSettings, macos_install_command, release_page

DIST_DIR = Path(__file__).resolve().parent.parent / "dist"

CONFIRM_QUIT_MESSAGE = "Unsaved changes will be lost. Quit anyway?"

# Mirrors ``ZOOM_LEVELS`` in ``src/zoom.ts``; used to build the View > Zoom
# submenu. The frontend is the source of truth for clamping, this is only the
# menu's list of rungs.
ZOOM_LEVELS = (0.5, 0.67, 0.75, 0.8, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2, 2.5, 3)

_QWEBCHANNEL_JS = Path(__file__).resolve().parent / "qwebchannel.js"


def _is_main_index_file(local: str) -> bool:
    """True if ``local`` is the app's index.html, separator-agnostic.

    QUrl.toLocalFile() keeps forward slashes on every platform (Qt never
    converts them), while ``DIST_DIR / "index.html"`` uses the native
    separator. On Windows the two would never string-match, so the initial
    load would be rejected and the webview would stay blank; normalize both.
    """
    return (
        local.replace("\\", "/") == str(DIST_DIR / "index.html").replace("\\", "/")
    )


def _recent_label(path: str) -> str:
    """Menu text for a recent document: its file name, qualified by its folder."""
    name = os.path.basename(path) or path
    parent = os.path.dirname(path)
    if not parent:
        return name
    return f"{name} — {parent}"


def _app_url(is_selftest: bool = False) -> QUrl:
    """URL for the frontend index file, optionally tagged for selftest mode.

    ``?selftest=1`` makes the frontend boot the Welcome document into a tab so
    the packaged-build smoke probe (``.ProseMirror`` + ``.mermaid``) still has a
    rendered editor to test, instead of the home screen shown on normal launch.
    """
    url = QUrl.fromLocalFile(str(DIST_DIR / "index.html"))
    if is_selftest:
        url.setQuery("selftest=1")
    return url


class _AppPage(QWebEnginePage):
    """Webview page that never lets the main frame leave the app.

    Link clicks are intercepted in the frontend (they open in the system
    browser or an Edi tab), but this is a backstop so no middle-click,
    keyboard, or JS-initiated navigation can replace the editor UI.
    """

    def acceptNavigationRequest(self, url: QUrl, _navigation_type, is_main_frame: bool) -> bool:  # pyright: ignore[reportIncompatibleMethodOverride]
        if is_main_frame:
            return _is_main_index_file(url.toLocalFile())
        return True


class _AppWebView(QWebEngineView):
    """Webview with no default right-click context menu.

    QWebEngineView's default ``contextMenuEvent`` raises Chromium's
    Cut/Copy/Paste menu; swallowing the event leaves right-clicks inert so the
    app can later provide its own menu if it wants one.
    """

    def contextMenuEvent(self, event) -> None:
        event.accept()


def _child_env() -> dict[str, str]:
    """Environment for spawned children, minus the PyInstaller bundle path.

    The PyInstaller bootloader exports ``LD_LIBRARY_PATH`` pointing at the
    bundle's ``_internal`` dir full of Ubuntu 22.04 libraries. A browser child inherits it
    and loads those older libs instead of the host's system ones, breaking
    e.g. Waterfox with ``Couldn't load XPCOM``. Strip it so children behave
    like a plain terminal launch.
    """
    return {
        key: value
        for key, value in os.environ.items()
        if key not in ("LD_LIBRARY_PATH", "LD_PRELOAD")
    }


def _xdg_open(url: str) -> bool:
    """Spawn the system ``xdg-open`` handler for ``url``; True if it started.

    ``QDesktopServices.openUrl`` cannot be given a custom environment, and the
    PyInstaller bootloader exports ``LD_LIBRARY_PATH`` pointing at the
    bundled Ubuntu 22.04 libraries — a browser spawned with that inherited
    path breaks (e.g. Waterfox's "Couldn't load XPCOM"). ``xdg-open`` is the
    same handler QDesktopServices uses on Linux, but it can be run with a
    sanitized environment. stdio is discarded so a failing handler cannot
    flood Edi's console.
    """
    opener = shutil.which("xdg-open")
    if opener is None:
        return False
    # xdg-open receives a single argv element, no shell; the OS registered
    # handler is exactly what QDesktopServices would use.
    try:
        subprocess.Popen(  # nosec B603
            [opener, url],
            env=_child_env(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        return False
    return True


def _find_icon() -> Path | None:
    """Locate the app icon (source tree, packaged, or container layout)."""
    meipass = getattr(sys, "_MEIPASS", None)
    candidates = [
        Path(meipass) / "assets" / "app-icon.png" if meipass else None,
        Path(__file__).resolve().parent.parent / "scripts" / "assets" / "app-icon.png",
    ]
    for candidate in candidates:
        if candidate is not None and candidate.is_file():
            return candidate
    return None


def load_app_icon() -> QIcon | None:
    """Return the Edi icon, or ``None`` if it is not bundled."""
    icon_path = _find_icon()
    if icon_path is None:
        return None
    icon = QIcon(str(icon_path))
    return icon if not icon.isNull() else None


def load_about_logo(max_size: int = 180) -> QPixmap | None:
    """Return the app icon scaled to fit ``max_size``, or ``None``.

    The about dialog reuses the window/taskbar artwork so Edi has a single
    icon; the dedicated ``assets/edi-logo.png`` was removed.
    """
    icon_path = _find_icon()
    if icon_path is None:
        return None
    pixmap = QPixmap(str(icon_path))
    if pixmap.isNull():
        return None
    return pixmap.scaled(
        max_size,
        max_size,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


def _load_qwebchannel_js() -> str:
    """Source of ``QWebChannel`` for the page.

    PySide6 6.11 no longer bundles the ``:/qtwebchannel/qwebchannel.js`` Qt
    resource, so prefer the vendored copy shipped with this app and fall back
    to the resource on older PySide6 versions that still provide it.
    """
    if _QWEBCHANNEL_JS.exists():
        return _QWEBCHANNEL_JS.read_text(encoding="utf-8")
    qwebchannel_js = QFile(":/qtwebchannel/qwebchannel.js")
    if qwebchannel_js.open(QFile.OpenModeFlag.ReadOnly):
        return str(qwebchannel_js.readAll(), "utf-8")  # pyright: ignore[reportArgumentType]
    raise FileNotFoundError("qwebchannel.js not found (vendored copy or Qt resource)")


class _AboutDialog(QDialog):
    """Frameless About dialog: logo, title, version, description.

    Frameless so the window-manager titlebar (with its minimize/maximize/close
    buttons) can never clip the title text; drag the dialog body to move it,
    Ok or Escape to close it.
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setWindowTitle("About Edi")
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self._drag_offset: QPoint | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 16)
        layout.setSpacing(6)

        pixmap = load_about_logo()
        if pixmap is not None:
            logo = QLabel()
            logo.setPixmap(pixmap)
            logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(logo)

        title = QLabel("Edi")
        title_font = title.font()
        title_font.setPointSize(18)
        title_font.setBold(True)
        title.setFont(title_font)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        version = QLabel(f"Version {__version__}")
        version.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(version)

        description = QLabel(
            "A fast markdown editor with live preview, Mermaid diagrams, "
            "spreadsheet tables, executable code blocks, and more."
        )
        description.setWordWrap(True)
        description.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(description)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons, alignment=Qt.AlignmentFlag.AlignCenter)

        self.setMinimumWidth(360)
        self.adjustSize()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = (
                event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            )
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_offset = None
        super().mouseReleaseEvent(event)


class MainWindow(QMainWindow):
    def __init__(self, pending_files: list[str] | None = None, restore_session: bool = False) -> None:
        super().__init__()
        self.setWindowTitle("Edi")
        self.setMinimumSize(800, 560)
        icon = load_app_icon()
        if icon is not None:
            self.setWindowIcon(icon)
        self._dirty = False
        self._allow_close = False
        self._revert_action = None
        self._export_action = None
        self._print_action = None
        self._copy_path_action = None
        self._copy_line_reference_action = None
        self._go_to_line_action = None
        self._history_action = None
        self._rename_action = None
        self._trash_action = None
        self._toolbar_action = None
        self._insert_actions = None
        self._close_tab_action = None
        self._next_tab_action = None
        self._previous_tab_action = None
        # The page's open tabs as of its last `setMenuState`, and the Window
        # menu actions drawn from them (`_refresh_window_menu`).
        self._open_tabs: list[dict] = []
        self._tab_actions: list[QAction] = []
        self._tab_group: QActionGroup | None = None
        self._zoom_in_action = None
        self._zoom_out_action = None
        self._zoom_actions: dict[float, QAction] = {}
        # The print in flight, kept alive until it reports back.
        self._print_job: PrintJob | None = None

        self._preferences = Preferences()
        # Whether to look for a newer Edi at launch (`backend/updates.py`).
        self._update_settings = UpdateSettings()
        self._update_check: UpdateCheck | None = None
        self._bridge = Bridge(self, pending_files, restore_session)
        # Quitting does not always close the window first (Cmd+Q on macOS), and a
        # code block still running would outlive the app.
        app = QCoreApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._bridge.shutdown)
        self._web = _AppWebView()
        self._web.setPage(_AppPage(self._web))
        self._setup_web()
        self.setCentralWidget(self._web)
        self._build_menus()

    def _setup_web(self) -> None:
        # Before the first load: no request leaves for a site the reader has
        # not allowed (`backend/remote.py`).
        self._image_hosts = shared_hosts()
        settings = self._web.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
        settings.setAttribute(
            QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True
        )

        channel = QWebChannel(self._web)
        channel.registerObject("bridge", self._bridge)
        self._web.page().setWebChannel(channel)
        # A reload gets a fresh page that has not asked for pending files yet.
        self._web.page().loadStarted.connect(self._bridge.reset_frontend_ready)

        script = QWebEngineScript()
        script.setName("qwebchannel")
        script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        script.setSourceCode(_load_qwebchannel_js())
        self._web.page().scripts().insert(script)

        # The preferences, injected before the app's own bundle runs — see
        # `backend/preferences.py` for why they cannot simply be read over the
        # bridge at boot. Same injection point as `qwebchannel.js` and, like it,
        # a static string: which is why `set_preference` rewrites this script's
        # source on every write, so that a document created later in the run
        # replays the current answers instead of the ones this window booted with.
        self._preferences_script = QWebEngineScript()
        self._preferences_script.setName("edi-preferences")
        self._preferences_script.setInjectionPoint(
            QWebEngineScript.InjectionPoint.DocumentCreation
        )
        self._preferences_script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        self._preferences_script.setSourceCode(self._preferences_source())
        self._web.page().scripts().insert(self._preferences_script)

        # The automatic update check waits for the page, whose status bar it
        # reports to, and runs once per window.
        self._web.loadFinished.connect(self._maybe_check_for_updates)
        self._web.load(_app_url(is_selftest=os.environ.get("EDI_SELFTEST") == "1"))

    def _preferences_source(self) -> str:
        """The page's one line of preferences, as JavaScript.

        Assigned to a single global rather than passed to a function: the reader
        in ``src/preferences.ts`` runs at module load, during the bundle's own
        execution, and there is no earlier point at which the bridge exists to
        call. ``json.dumps`` of the coerced dict is safe to inline — every value
        is a float or a bool, and the keys are the store's own names.
        """
        return "window.ediPreferences = %s;" % json.dumps(self._preferences.all())

    def preferences(self) -> dict:
        """Every persisted preference, defaults filled in."""
        return self._preferences.all()

    def set_preference(self, name: str, value) -> None:
        """Persist one preference and keep the injected copy in step.

        ``scripts().insert`` stores a copy of the script, so editing
        ``_preferences_script`` afterwards changes nothing the page will run: the
        collection's entry is replaced by name instead.
        """
        if self._preferences.set(name, value):
            self._preferences_script.setSourceCode(self._preferences_source())
            scripts = self._web.page().scripts()
            for stale in scripts.find(self._preferences_script.name()):
                scripts.remove(stale)
            scripts.insert(self._preferences_script)

    def _menubar_action(self, label: str, command: str, *, shell_owns_key: bool) -> QAction:
        """Build a menubar item, and decide explicitly who owns its key.

        **The ``\t`` in a label is not a shortcut, and this file used to believe it
        was.** A ``\t`` in a ``QAction`` label gives the action no ``QShortcut`` at
        all in PySide6 — verified by reading ``action.shortcut()`` back, which is
        empty for every action built the old way, while the zoom actions a few lines
        below, which call ``setShortcut()``, do have one. So ``Ctrl+C`` and ``Ctrl+A``
        were *labels*: the keys reached the webview, where there was no DOM selection
        to copy, and nothing happened at all. The menu item worked and the keyboard
        did not, which is the whole of the symptom.

        So the shortcut is now set explicitly, and only where the **shell** should
        own the key (``shell_owns_key=True``, which binds the sequence the label
        declared). The document commands pass ``shell_owns_key=False`` and have the
        ``\t`` stripped instead: the page implements them, and it implements them
        better, because it is the only thing that knows about a CodeMirror buffer's
        own selection or a spreadsheet grid's. A window-level shortcut would shadow
        the page's handling of precisely the case the shortcut exists for.

        Stripping rather than honouring is the point. A menu item advertising a
        shortcut that does not work is the bug, and it is a worse bug than a menu
        item with no hint on it.
        """
        text, _, declared = label.partition("\t")
        action = QAction(text, self)
        if shell_owns_key:
            if not declared:
                raise ValueError(f"{label!r} claims a key but declares no sequence")
            action.setShortcut(QKeySequence(declared))
        action.setShortcutContext(Qt.WindowShortcut)  # pyright: ignore[reportAttributeAccessIssue]
        self._link_command(action, command)
        return action

    def _link_command(self, action: QAction, command: str, argument: str = "") -> QAction:
        """Name an action's command on the action itself, and wire it to the page.

        Every command the menubar can dispatch goes through here exactly once,
        and ``setData(command)`` is what makes the *built* menu bar readable as
        data: ``tests/test_contract.py`` walks the real menus of a window built
        by ``_build_menus`` and compares the commands it finds with
        ``shared/edi-contract.json``. So a command string is written down in one
        place per action instead of scattered across a lambda per call site, and
        a rename on either side fails that test instead of leaving a menu item
        that quietly does nothing.

        ``argument`` is the per-action payload (a zoom rung, a recent path) —
        bound at link time rather than read from the action, because it is part
        of what the action *is*, not state that can change. Quit and About are
        deliberately absent: they are not commands the page implements, so they
        carry no name and the walk skips them.
        """
        action.setData(command)
        action.triggered.connect(
            lambda _checked=False, cmd=command, arg=argument: self._menu_command(cmd, arg)
        )
        return action

    def _build_menus(self) -> None:
        """File · Edit · Insert · View · Window · Help.

        No menu is named after the app on Linux or Windows, so File comes first,
        where it is on those platforms. The app's own actions (About, Check for
        Updates, Settings, Quit) go where those platforms keep them; on macOS
        they go in the system's application menu. See ``_build_app_actions``.
        """
        menubar = self.menuBar()

        # Keep Python references: PySide6 hands ownership of addMenu() results
        # to Python, and dropping them garbage-collects the C++ menus.
        self._file_menu = menubar.addMenu("&File")
        file_menu = self._file_menu
        for label, command in (
            ("&New\tCtrl+N", "new"),
            ("&Open…\tCtrl+O", "open"),
            ("Open &Path…\tCtrl+Shift+O", "openPath"),
        ):
            file_menu.addAction(self._menubar_action(label, command, shell_owns_key=True))

        # The recent list changes as documents are opened and as their files
        # come and go on disk, so the submenu is repopulated every time it is
        # opened rather than once here. `self._recent_menu` is kept for the same ownership reason as the
        # other menus above.
        self._recent_menu = file_menu.addMenu("Open &Recent")
        self._recent_menu.aboutToShow.connect(self._refresh_recent_menu)

        file_menu.addSeparator()

        for label, command in (
            ("&Save\tCtrl+S", "save"),
            ("Save &As…\tCtrl+Shift+S", "saveAs"),
        ):
            file_menu.addAction(self._menubar_action(label, command, shell_owns_key=True))

        self._revert_action = QAction("&Revert", self)
        self._revert_action.setEnabled(False)
        self._link_command(self._revert_action, "revert")
        file_menu.addAction(self._revert_action)

        file_menu.addSeparator()

        # No shortcut: F2 is the spreadsheet cell editor's key to edit in place,
        # and a menubar shortcut wins over the page, so one would cost that.
        self._rename_action = QAction("Re&name or Move…", self)
        self._rename_action.setEnabled(False)
        self._link_command(self._rename_action, "rename")
        file_menu.addAction(self._rename_action)

        # Enabled by the frontend only while the document in view has a path.
        # `setShortcut` rather than a `\t` in the label, for the reason
        # `_menubar_action` documents — and the label carries no shortcut because Qt
        # renders a real one in the menu item itself, so a `\t` would show it twice.
        self._copy_path_action = QAction("Copy File &Path", self)
        self._copy_path_action.setShortcut(QKeySequence("Ctrl+Alt+Shift+C"))
        self._copy_path_action.setEnabled(False)
        self._link_command(self._copy_path_action, "copyFilePath")
        file_menu.addAction(self._copy_path_action)

        # A document's saved versions (`backend/history.py`). Enabled with Copy
        # File Path: both need only that the document has a path.
        self._history_action = QAction("Version &History…", self)
        self._history_action.setEnabled(False)
        self._link_command(self._history_action, "versionHistory")
        file_menu.addAction(self._history_action)

        file_menu.addSeparator()

        # No shortcut: Ctrl+Shift+E is the page's block-source toggle
        # (`Mod-Shift-e` in `src/editor.ts`), and a menubar shortcut wins over
        # the page — see the Rename action above. This label used to claim it,
        # which is why block source mode had no working keyboard entry.
        # Both start disabled: Edi opens on the home screen, with no document.
        # The frontend enables them while one is in view.
        self._export_action = QAction("&Export HTML…", self)
        self._export_action.setEnabled(False)
        self._link_command(self._export_action, "export")
        file_menu.addAction(self._export_action)

        self._print_action = self._menubar_action("&Print…\tCtrl+P", "print", shell_owns_key=True)
        self._print_action.setEnabled(False)
        file_menu.addAction(self._print_action)

        file_menu.addSeparator()

        # No shortcut: Cmd/Ctrl+Backspace deletes back to the line start in the
        # editor, and a menubar shortcut wins over the page. The confirmation is
        # the shell's own (`confirm_trash`), never the page's.
        self._trash_action = QAction(f"Move to {trash_name()}…", self)
        self._trash_action.setEnabled(False)
        self._link_command(self._trash_action, "moveToTrash")
        file_menu.addAction(self._trash_action)

        self._edit_menu = menubar.addMenu("&Edit")
        edit_menu = self._edit_menu
        for label, command in (
            ("&Undo\tCtrl+Z", "undo"),
            ("&Redo\tCtrl+Shift+Z", "redo"),
        ):
            edit_menu.addAction(self._menubar_action(label, command, shell_owns_key=False))

        edit_menu.addSeparator()

        for label, command in (
            ("Cu&t\tCtrl+X", "cut"),
            ("&Copy\tCtrl+C", "copy"),
            ("Copy as &Markdown\tCtrl+Shift+C", "copyAsMarkdown"),
            ("&Paste\tCtrl+V", "paste"),
            ("Paste as &Markdown\tCtrl+Shift+V", "pasteAsMarkdown"),
        ):
            edit_menu.addAction(self._menubar_action(label, command, shell_owns_key=False))

        edit_menu.addSeparator()

        select_all_action = QAction("Select &All", self)
        self._link_command(select_all_action, "selectAll")
        edit_menu.addAction(select_all_action)

        edit_menu.addSeparator()

        encrypt_action = QAction("&Encrypt Selection…", self)
        self._link_command(encrypt_action, "encrypt")
        edit_menu.addAction(encrypt_action)

        edit_menu.addSeparator()

        for label, command in (
            ("&Find…\tCtrl+F", "find"),
            ("&Replace…\tCtrl+H", "replace"),
        ):
            edit_menu.addAction(self._menubar_action(label, command, shell_owns_key=False))

        edit_menu.addSeparator()

        # Line numbers as an agent counts them (docs/line-numbers.md). The page
        # owns Go to Line's keys (Ctrl+L, Ctrl+G), like every other Edit
        # command, so neither action has a shortcut. Copy Line Reference has no
        # key: it is Ctrl+C in the Go to Line dialog.
        self._go_to_line_action = QAction("&Go to Line…", self)
        self._go_to_line_action.setEnabled(False)
        self._link_command(self._go_to_line_action, "goToLine")
        edit_menu.addAction(self._go_to_line_action)

        # Enabled with Copy File Path: the reference is that path plus lines.
        self._copy_line_reference_action = QAction("Copy Line Re&ference", self)
        self._copy_line_reference_action.setEnabled(False)
        self._link_command(self._copy_line_reference_action, "copyLineReference")
        edit_menu.addAction(self._copy_line_reference_action)

        self._insert_menu = menubar.addMenu("&Insert")
        insert_menu = self._insert_menu
        table_action = QAction("&Table…", self)
        self._link_command(table_action, "insertTableDefault")
        insert_menu.addAction(table_action)
        kanban_action = QAction("&Kanban Board…", self)
        self._link_command(kanban_action, "insertKanban")
        insert_menu.addAction(kanban_action)
        image_action = QAction("&Image…", self)
        self._link_command(image_action, "insertImage")
        insert_menu.addAction(image_action)
        insert_menu.addSeparator()
        # From a file on disk, so named for the file they read rather than the
        # block they make.
        import_action = QAction("Import &Spreadsheet…", self)
        self._link_command(import_action, "importTable")
        insert_menu.addAction(import_action)
        text_action = QAction("Import Te&xt File…", self)
        self._link_command(text_action, "importText")
        insert_menu.addAction(text_action)
        self._insert_actions = (table_action, kanban_action, import_action, text_action, image_action)

        self._view_menu = menubar.addMenu("&View")
        view_menu = self._view_menu
        self._toolbar_action = QAction("&Toolbar", self)
        self._toolbar_action.setCheckable(True)
        self._toolbar_action.setChecked(True)
        self._link_command(self._toolbar_action, "toggleToolbar")
        view_menu.addAction(self._toolbar_action)

        view_menu.addSeparator()

        # Zoom shortcuts are registered as *real* QAction shortcuts, unlike the
        # rest of the menus whose `\t...` text is only a label and whose keys the
        # frontend handles. A real shortcut is consumed by Qt before the webview
        # sees it, which is what stops Chromium's whole-page zoom from scaling
        # the tab bar and toolbar along with the document.
        self._zoom_in_action = QAction("Zoom &In", self)
        self._zoom_in_action.setShortcuts(
            [QKeySequence(QKeySequence.StandardKey.ZoomIn), QKeySequence("Ctrl+=")]
        )
        self._link_command(self._zoom_in_action, "zoomIn")
        view_menu.addAction(self._zoom_in_action)

        self._zoom_out_action = QAction("Zoom &Out", self)
        self._zoom_out_action.setShortcut(QKeySequence(QKeySequence.StandardKey.ZoomOut))
        self._link_command(self._zoom_out_action, "zoomOut")
        view_menu.addAction(self._zoom_out_action)

        reset_zoom_action = QAction("&Reset Zoom", self)
        reset_zoom_action.setShortcut(QKeySequence("Ctrl+0"))
        self._link_command(reset_zoom_action, "zoomReset")
        view_menu.addAction(reset_zoom_action)

        view_menu.addSeparator()

        zoom_menu = view_menu.addMenu("&Zoom")
        zoom_group = QActionGroup(self)
        zoom_group.setExclusive(True)
        for level in ZOOM_LEVELS:
            level_action = QAction(f"{round(level * 100)}%", self)
            level_action.setCheckable(True)
            self._link_command(level_action, "zoomTo", str(level))
            zoom_group.addAction(level_action)
            zoom_menu.addAction(level_action)
            self._zoom_actions[level] = level_action

        self._build_window_menu(menubar.addMenu("&Window"))

        self._help_menu = menubar.addMenu("&Help")
        help_menu = self._help_menu
        guide_action = QAction("&Edi Guide…", self)
        self._link_command(guide_action, "helpGuide")
        help_menu.addAction(guide_action)
        reference_action = QAction("&Formula Reference…", self)
        self._link_command(reference_action, "formulaReference")
        help_menu.addAction(reference_action)

        self._build_app_actions()

    def _build_app_actions(self) -> None:
        """About, Check for Updates, Settings and Quit.

        On Linux and Windows each goes where those platforms keep it, after a
        separator: About and Check for Updates at the end of Help, Settings at
        the end of Edit, Quit at the end of File.

        Each also carries a menu role, which is what puts it in the application
        menu on macOS (with Cmd+, and Cmd+Q, and "Quit Edi" spelled Qt's way)
        and is ignored elsewhere. On macOS all four are appended to Help, which
        Qt then moves them out of, so no separators go in: they would trail the
        Help items there. Like Quit always has, none of these carries a command
        name: each is the shell's own, never routed to the page.
        """
        about_action = QAction("&About Edi…", self)
        about_action.setMenuRole(QAction.MenuRole.AboutRole)
        about_action.triggered.connect(lambda _checked=False: self._show_about())
        self._about_action = about_action

        # The shell's own, like the request it makes (`backend/updates.py`).
        check_action = QAction("Check for &Updates…", self)
        check_action.setMenuRole(QAction.MenuRole.ApplicationSpecificRole)
        check_action.triggered.connect(lambda _checked=False: self._check_for_updates(manual=True))
        self._check_updates_action = check_action

        settings_action = QAction("&Settings…", self)
        settings_action.setMenuRole(QAction.MenuRole.PreferencesRole)
        settings_action.setShortcut(QKeySequence("Ctrl+,"))
        settings_action.setShortcutContext(Qt.WindowShortcut)  # pyright: ignore[reportAttributeAccessIssue]
        settings_action.triggered.connect(lambda _checked=False: self._show_settings())
        self._settings_action = settings_action

        quit_action = QAction("&Quit Edi", self)
        quit_action.setMenuRole(QAction.MenuRole.QuitRole)
        quit_action.setShortcut(QKeySequence("Ctrl+Q"))
        quit_action.triggered.connect(self.close)
        self._quit_action = quit_action

        if sys.platform == "darwin":
            for action in (about_action, check_action, settings_action, quit_action):
                self._help_menu.addAction(action)
            return

        for menu, actions in (
            (self._help_menu, (about_action, check_action)),
            (self._edit_menu, (settings_action,)),
            (self._file_menu, (quit_action,)),
        ):
            menu.addSeparator()
            for action in actions:
                menu.addAction(action)

    def _build_window_menu(self, menu) -> None:
        """Window: the tabs, then (refilled each time it opens) the tab list.

        On macOS it opens with the system's own Minimize and Zoom, which Qt does
        not add by itself. Next and Previous Tab are the Control key on every
        platform: Cmd+Tab is macOS's app switcher, and Qt spells the Control key
        ``Meta`` there. Shift+Tab can reach Qt as Backtab, so both spellings are
        bound.
        """
        self._window_menu = menu
        if sys.platform == "darwin":
            minimize = QAction("&Minimize", self)
            minimize.setShortcut(QKeySequence("Ctrl+M"))
            minimize.triggered.connect(lambda _checked=False: self.showMinimized())
            menu.addAction(minimize)
            zoom = QAction("&Zoom", self)
            zoom.triggered.connect(
                lambda _checked=False: self.showNormal() if self.isMaximized() else self.showMaximized()
            )
            menu.addAction(zoom)
            menu.addSeparator()

        menu.addAction(self._menubar_action("New &Tab\tCtrl+T", "newTab", shell_owns_key=True))
        self._close_tab_action = self._menubar_action("&Close Tab\tCtrl+W", "closeTab", shell_owns_key=True)
        self._close_tab_action.setEnabled(False)
        menu.addAction(self._close_tab_action)

        menu.addSeparator()

        tab_key = "Meta" if sys.platform == "darwin" else "Ctrl"
        self._next_tab_action = QAction("&Next Tab", self)
        self._next_tab_action.setShortcuts([QKeySequence(f"{tab_key}+Tab")])
        self._previous_tab_action = QAction("&Previous Tab", self)
        self._previous_tab_action.setShortcuts(
            [QKeySequence(f"{tab_key}+Shift+Tab"), QKeySequence(f"{tab_key}+Shift+Backtab")]
        )
        for action, command in (
            (self._next_tab_action, "nextTab"),
            (self._previous_tab_action, "previousTab"),
        ):
            action.setShortcutContext(Qt.WindowShortcut)  # pyright: ignore[reportAttributeAccessIssue]
            action.setEnabled(False)
            self._link_command(action, command)
            menu.addAction(action)

        menu.aboutToShow.connect(self._refresh_window_menu)

    def _show_settings(self) -> SettingsDialog:
        """Settings…: the options and the stored-data actions. Non-blocking.

        Hover band and git commits are page preferences, so they go through
        ``change_page_preference``; the update check is the shell's own setting.
        """
        prefs = self._preferences
        dialog = SettingsDialog(
            self,
            options=[
                Option(
                    "hoverBand",
                    "Show the hover band behind the block under the pointer",
                    bool(prefs.get("hoverBand")),
                    lambda value: self.change_page_preference("hoverBand", value),
                ),
                Option(
                    "gitHistory",
                    "Include git commits in Version History",
                    bool(prefs.get("gitHistory")),
                    lambda value: self.change_page_preference("gitHistory", value),
                ),
                Option(
                    "automaticUpdates",
                    "Check for updates automatically",
                    self._update_settings.automatic(),
                    self._update_settings.set_automatic,
                ),
            ],
            actions=[
                Action("history", "Manage Version History…", lambda parent: self._manage_history(parent)),
                Action("recents", "Manage Recent Documents…", lambda parent: self._manage_recents(parent)),
                Action("imageSites", "Forget Allowed Image Sites…", lambda parent: self._forget_image_hosts(parent)),
                Action("approvedCode", "Forget Approved Code…", lambda parent: self._forget_approved_code(parent)),
            ],
        )
        dialog.finished.connect(lambda _result: dialog.deleteLater())
        dialog.open()
        return dialog

    def change_page_preference(self, name: str, value) -> None:
        """Store a preference the page applies, then tell the page.

        The page adopts it without writing it back (``adoptPreference`` in
        ``src/preferences.ts``), so the store has one writer per change.
        """
        self.set_preference(name, value)
        self.push_event({"type": "preferenceChanged", "name": name, "value": self._preferences.get(name)})

    def _manage_history(self, parent: QWidget | None = None) -> HistoryManager:
        """Settings › Manage Version History…: every document with history, to
        recover or delete. Non-blocking, like ``confirm``."""
        dialog = HistoryManager(
            parent or self,
            open_files=self.open_files,
            flash=self._flash,
            watched=self._bridge.disk.watched,
            moved=self.move_recent_file,
        )
        dialog.finished.connect(lambda _result: dialog.deleteLater())
        dialog.open()
        return dialog

    def allowed_image_hosts(self) -> list[str]:
        """Every site the page may load from now (`backend/remote.py`)."""
        return self._image_hosts.allowed()

    def allow_image_hosts(self, hosts: list[str], remember: bool) -> list[str]:
        """Allow ``hosts`` until Edi quits, or for good when ``remember``."""
        self._image_hosts.allow(hosts, remember)
        return self._image_hosts.allowed()

    def _forget_image_hosts(self, parent: QWidget | None = None) -> None:
        """Settings › Forget Allowed Image Sites…: after a prompt naming them."""
        sites = self._image_hosts.allowed()
        if not sites:
            self._inform("No image sites are allowed, so there is nothing to forget.", parent)
            return
        shown = ", ".join(sites[:8]) + (f" and {len(sites) - 8} more" if len(sites) > 8 else "")

        def answered(accepted: bool) -> None:
            if not accepted:
                return
            self._image_hosts.forget()
            self.push_event({"type": "imageHostsChanged", "allowed": []})
            self._flash("Images from other sites will ask again.")

        self.confirm(f"Forget the sites Edi may load images from?\n\n{shown}", answered, parent=parent)

    def _maybe_check_for_updates(self, ok: bool) -> None:
        """At launch, once the page is up: check if the reader turned it on and
        the last check is a day old. Never in the packaged smoke test."""
        if not ok or self._update_check is not None or os.environ.get("EDI_SELFTEST") == "1":
            return
        if self._update_settings.due():
            self._check_for_updates(manual=False)

    def _check_for_updates(self, manual: bool, fetch=None) -> UpdateCheck:
        """Ask GitHub for the newest release, off the main thread.

        Check for Updates… answers in a dialog either way; the automatic
        check says nothing unless there is a newer version, and then only in the
        page's status bar. ``fetch`` replaces the request, for tests.
        """
        check = UpdateCheck(fetch, parent=self) if fetch is not None else UpdateCheck(parent=self)
        # Bound methods of this window, so the answer is handled on its thread.
        check.finished.connect(self._manual_update_checked if manual else self._automatic_update_checked)
        self._update_check = check
        check.start()
        return check

    def _automatic_update_checked(self, result: UpdateResult) -> None:
        if result.latest is None:
            return  # Offline or refused: try again at the next launch.
        self._update_settings.mark_checked()
        if result.newer:
            self.push_event({"type": "updateAvailable", "version": result.latest, "url": release_page(result.latest)})

    def _manual_update_checked(self, result: UpdateResult) -> QMessageBox:
        box = QMessageBox(self)
        box.setWindowTitle("Edi")
        box.setWindowModality(Qt.WindowModality.WindowModal)
        box.setTextFormat(Qt.TextFormat.PlainText)
        if result.latest is None:
            box.setIcon(QMessageBox.Icon.Warning)
            box.setText("Edi couldn't check for updates.")
            box.setInformativeText(result.error or "")
            box.addButton(QMessageBox.StandardButton.Ok)
        elif result.newer:
            self._update_settings.mark_checked()
            latest = result.latest
            box.setIcon(QMessageBox.Icon.Information)
            box.setText(f"Edi {latest} is available. You have {result.current}.")
            if sys.platform == "darwin":
                box.setInformativeText(f"To upgrade, run the installer again:\n\n{macos_install_command(latest)}")
            else:
                box.setInformativeText("Download it from the release page and install it over this one.")
            open_button = box.addButton("Open Release Page", QMessageBox.ButtonRole.AcceptRole)
            later = box.addButton("Later", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(later)
            open_button.clicked.connect(lambda: self.open_external_url(release_page(latest)))
        else:
            self._update_settings.mark_checked()
            box.setIcon(QMessageBox.Icon.Information)
            box.setText(f"Edi {result.current} is the newest version.")
            box.addButton(QMessageBox.StandardButton.Ok)
        box.finished.connect(lambda _result: box.deleteLater())
        box.open()
        return box

    def confirm_run(self, document: str, command: list[str], source: str, can_trust: bool, callback) -> RunCodeDialog:
        """Ask whether to run ``source`` with ``command`` (`backend/rundialog.py`).

        ``callback(run: bool, trust_document: bool)`` runs when the reader
        answers. Non-blocking, like ``confirm``.
        """
        dialog = RunCodeDialog(self, document, command, source, can_trust)

        def finished(result: int) -> None:
            accepted = result == int(QDialog.DialogCode.Accepted)
            callback(accepted, accepted and dialog.trusts_document())
            dialog.deleteLater()

        dialog.finished.connect(finished)
        dialog.open()
        return dialog

    def _forget_approved_code(self, parent: QWidget | None = None) -> None:
        """Settings › Forget Approved Code…: every block asks again before it runs."""
        approvals = self._bridge.approvals
        if approvals.count() == 0:
            self._inform("No code is approved to run, so there is nothing to forget.", parent)
            return

        def answered(accepted: bool) -> None:
            if accepted:
                approvals.forget()
                self._flash("Every code block will ask before it runs.")

        self.confirm(
            "Forget all approved code? Every code block will ask again before it runs.", answered, parent=parent
        )

    def _inform(self, message: str, parent: QWidget | None = None) -> QMessageBox:
        """A non-blocking message with one OK, on top of ``parent`` (or the window).

        For a "…" action that turns out to have nothing to do: the item promised
        a dialog, and a note in the status bar would be hidden by Settings.
        """
        box = QMessageBox(parent or self)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle("Edi")
        box.setText(message)
        box.addButton(QMessageBox.StandardButton.Ok)
        box.setWindowModality(Qt.WindowModality.WindowModal)
        box.finished.connect(lambda _result: box.deleteLater())
        box.open()
        return box

    def _flash(self, message: str) -> None:
        """Say something in the page's status bar (a `flashStatus` native event)."""
        self._bridge.emit_event({"type": "flashStatus", "message": message})

    def _show_about(self) -> None:
        """Open the non-blocking About dialog: logo, version, description."""
        dialog = _AboutDialog(self)
        dialog.open()

    def _menu_command(self, command: str, argument: str = "") -> None:
        """Run a menu command in the page, with an optional string argument."""
        self._web.page().runJavaScript(
            f"window.ediMenuCommand({json.dumps(command)}, {json.dumps(argument)})"
        )

    def _refresh_recent_menu(self) -> None:
        """Rebuild File > Open Recent from the stored recent documents.

        Each entry is labelled with its file name plus the containing folder, so
        two documents called ``notes.md`` stay distinguishable; the full path is
        the action's tooltip.
        """
        self._recent_menu.clear()
        paths = self.recent_files()
        if not paths:
            empty = self._recent_menu.addAction("No recent documents")
            empty.setEnabled(False)
        for path in paths:
            action = self._recent_menu.addAction(_recent_label(path))
            action.setToolTip(path)
            self._link_command(action, "openRecent", path)
        # The whole history, not one entry: the shell's own dialog and prompt,
        # never page commands, so nothing in the page can list or wipe it.
        # Clear goes by the history, not the shown list: it may hold only
        # files that are missing right now.
        self._recent_menu.addSeparator()
        manage = self._recent_menu.addAction("&Manage Recent Documents…")
        manage.triggered.connect(lambda _checked=False: self._manage_recents())
        clear = self._recent_menu.addAction("&Clear Recent Documents…")
        clear.setEnabled(bool(paths) or bool(Recents().history()))
        clear.triggered.connect(lambda _checked=False: self._clear_recents())

    def _recents_changed(self) -> None:
        """Tell the page the recent list changed, so the launcher redraws it."""
        self._bridge.emit_event({"type": "recentsChanged"})

    def _manage_recents(self, parent: QWidget | None = None) -> RecentsManager:
        """File › Open Recent › Manage Recent Documents…, also in Settings. Non-blocking."""
        dialog = RecentsManager(
            parent or self, open_files=self.open_files, changed=self._recents_changed, flash=self._flash
        )
        dialog.finished.connect(lambda _result: dialog.deleteLater())
        dialog.open()
        return dialog

    def _clear_recents(self) -> QMessageBox:
        """File › Open Recent › Clear Recent Documents…, after a yes."""

        def cleared() -> None:
            self._recents_changed()
            self._flash("Cleared the recent documents")

        return confirm_clear(self, Recents(), cleared)

    def open_external_url(self, url: str) -> None:
        """Open ``url`` in the system default application (usually a browser).

        ``xdg-open`` is used instead of ``QDesktopServices.openUrl`` so the
        handler runs with a sanitized environment (see ``_xdg_open``), falling
        back to the desktop service if the helper is unavailable.
        """
        if not _xdg_open(url):
            QDesktopServices.openUrl(QUrl(url))

    def _refresh_window_menu(self) -> None:
        """Redraw the Window menu's tab list from the page's last report.

        Each entry activates its tab by id, with the active one checked; the
        full path is the tooltip. The list is the page's (``setMenuState``), so
        it is only as fresh as that, which is every state change.
        """
        for action in self._tab_actions:
            self._window_menu.removeAction(action)
            action.deleteLater()
        self._tab_actions = []
        if self._tab_group is not None:
            self._tab_group.deleteLater()
            self._tab_group = None
        if not self._open_tabs:
            return
        self._tab_actions.append(self._window_menu.addSeparator())
        group = self._tab_group = QActionGroup(self)
        group.setExclusive(True)
        for tab in self._open_tabs:
            # `&&`, or a file called `R&D.md` would show as an underlined D.
            action = QAction(tab["title"].replace("&", "&&"), group)
            action.setCheckable(True)
            action.setChecked(tab["active"])
            if tab["path"]:
                action.setToolTip(tab["path"])
            self._link_command(action, "activateTab", tab["id"])
            self._window_menu.addAction(action)
            self._tab_actions.append(action)

    def update_menu_state(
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
        """Follow the page: what is enabled, what is checked, and the open tabs.

        ``tabs`` is ``[{"id", "title", "path", "active"}]`` in tab-strip order,
        already checked by the bridge. It enables Close Tab while any is open
        and Next/Previous Tab while there is another to go to.
        """
        self._open_tabs = list(tabs or [])
        if self._close_tab_action is not None:
            self._close_tab_action.setEnabled(bool(self._open_tabs))
        for action in (self._next_tab_action, self._previous_tab_action):
            if action is not None:
                action.setEnabled(len(self._open_tabs) > 1)
        for action in (self._export_action, self._print_action, self._go_to_line_action):
            if action is not None:
                action.setEnabled(has_document)
        if self._revert_action is not None:
            self._revert_action.setEnabled(can_revert)
        for action in (self._copy_path_action, self._history_action, self._copy_line_reference_action):
            if action is not None:
                action.setEnabled(can_copy_path)
        # Both need exactly a document on disk, so they share the page's answer.
        for action in (self._rename_action, self._trash_action):
            if action is not None:
                action.setEnabled(can_rename)
        if self._toolbar_action is not None:
            self._toolbar_action.setChecked(toolbar_visible)
        if self._insert_actions is not None:
            for action in self._insert_actions:
                action.setEnabled(True)
        if self._zoom_in_action is not None:
            self._zoom_in_action.setEnabled(can_zoom_in)
        if self._zoom_out_action is not None:
            self._zoom_out_action.setEnabled(can_zoom_out)
        if self._zoom_actions:
            nearest = min(self._zoom_actions, key=lambda level: abs(level - zoom_factor))
            self._zoom_actions[nearest].setChecked(True)

    def set_dirty(self, dirty: bool) -> None:
        self._dirty = dirty

    def is_dirty(self) -> bool:
        return self._dirty

    def set_title(self, title: str) -> None:
        self.setWindowTitle(title or "Edi")

    def open_files(self, paths: list[str]) -> None:
        """Open files the OS asked Edi to open (macOS ``kAEOpenDocuments``).

        A cold launch can deliver the event before the page has asked for its
        pending files, so queue it there. Once the page is listening, push an
        event and let the frontend open the files as tabs in this window.
        """
        files = [path for path in paths if path]
        if not files:
            return
        self.raise_()
        self.activateWindow()
        if not self._bridge.frontend_ready:
            self._bridge.add_pending_files(files)
            return
        self._bridge.grant_opened(files)
        self.push_event({"type": "openFiles", "paths": files})

    def push_event(self, event: dict) -> None:
        """Push a backend event to the webview (e.g. system color-scheme change)."""
        self._bridge.emit_event(event)

    def recent_files(self) -> list[str]:
        """The recent documents to offer, best first (``backend/recents.py``).

        Ranked by how often and how lately each was opened; files that no
        longer exist are left out. The submenu and the launcher read this each
        time they are shown, so a change reaches both without a refresh.
        """
        return Recents().shown()

    def add_recent_file(self, path: str) -> None:
        """Count an open of ``path`` in the recent documents."""
        Recents().opened(path)

    def move_recent_file(self, old_path: str, new_path: str) -> None:
        """Carry a renamed document's history to its new path."""
        Recents().move(old_path, new_path)

    def confirm(self, message: str, callback=None, *, parent: QWidget | None = None) -> None:
        """Show a non-blocking centered Yes/No dialog.

        ``callback(accepted: bool)`` runs when the user answers. Non-blocking
        (``open()`` instead of ``exec()``) so the Qt event loop keeps pumping,
        which both lets tests drive the dialog and keeps the webview alive.
        ``parent`` is the dialog it belongs to, when it is asked from one
        (Settings), so it stacks on that rather than behind it.
        """
        owner = parent or self
        box = QMessageBox(owner)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Edi")
        box.setText(message)
        yes = box.addButton(QMessageBox.StandardButton.Yes)
        box.addButton(QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        box.setWindowModality(Qt.WindowModality.WindowModal)
        # Center on the window frame explicitly: some desktop environments do
        # not center parented dialogs, and the previous stack's dialog could
        # end up off-screen.
        box.adjustSize()
        frame = box.frameGeometry()
        frame.moveCenter(owner.frameGeometry().center())
        box.move(frame.topLeft())

        def done(_result) -> None:
            box.deleteLater()
            if callback is not None:
                callback(box.clickedButton() == yes)

        box.finished.connect(done)
        box.open()

    def confirm_write_path(self, path: str, callback=None) -> None:
        """Ask whether Edi may save the document at ``path``, which was opened
        by following a link and so was never handed to Edi to write.

        ``callback(accepted: bool)`` runs when the user answers. The prompt is
        the shell's own, so the page cannot answer it (see ``PathGrants``).
        """
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Edi")
        box.setText(f"Save changes to “{os.path.basename(path)}”?")
        box.setInformativeText(
            f"This document was opened from a link, so Edi asks once before saving it.\n\n{path}"
        )
        save = box.addButton("Save", QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(save)
        box.setWindowModality(Qt.WindowModality.WindowModal)
        box.adjustSize()
        frame = box.frameGeometry()
        frame.moveCenter(self.frameGeometry().center())
        box.move(frame.topLeft())

        def done(_result) -> None:
            accepted = box.clickedButton() == save
            box.deleteLater()
            if callback is not None:
                callback(accepted)

        box.finished.connect(done)
        box.open()

    def confirm_trash(self, path: str, dirty: bool, callback=None) -> None:
        """Ask whether to move the document at ``path`` to the Trash.

        ``callback(accepted: bool)`` runs when the user answers. Cancel is the
        default button, so a stray Return keeps the file. The prompt is the
        shell's own, naming the file, so nothing in the page can answer it or
        point it at another file (see ``PathGrants``). ``dirty`` only adds the
        warning that unsaved edits go with it; the page supplies it, and a wrong
        answer changes the wording, never which file is moved.
        """
        place = trash_name()
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Edi")
        box.setText(f"Move “{os.path.basename(path)}” to the {place}?")
        detail = f"You can restore it from the {place}.\n\n{path}"
        if dirty:
            detail = f"Its unsaved changes will be lost. {detail}"
        box.setInformativeText(detail)
        move = box.addButton(f"Move to {place}", QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.setWindowModality(Qt.WindowModality.WindowModal)
        box.adjustSize()
        frame = box.frameGeometry()
        frame.moveCenter(self.frameGeometry().center())
        box.move(frame.topLeft())

        def done(_result) -> None:
            accepted = box.clickedButton() == move
            box.deleteLater()
            if callback is not None:
                callback(accepted)

        box.finished.connect(done)
        box.open()

    def alert(self, message: str) -> None:
        """Show a non-blocking centered message box with a single OK button.

        Unlike :meth:`confirm`, this is informational: there is no Yes/No
        decision, so the dialog has exactly one button ("OK").
        """
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Edi")
        box.setText(message)
        box.addButton(QMessageBox.StandardButton.Ok)
        box.setWindowModality(Qt.WindowModality.WindowModal)
        box.adjustSize()
        frame = box.frameGeometry()
        frame.moveCenter(self.frameGeometry().center())
        box.move(frame.topLeft())
        box.finished.connect(lambda _result: box.deleteLater())
        box.open()

    def _run_dialog(self, dialog: QFileDialog, callback=None, multiple: bool = False) -> None:
        """Open a file dialog non-blocking and report the chosen path(s).

        ``callback(path: str | None)`` runs on accept (selected file) or cancel
        (``None``). With ``multiple=True`` the callback receives the full list
        of selected files (``[]`` on cancel). Non-blocking (``open()``) so the
        event loop keeps pumping.
        """
        dialog.setWindowModality(Qt.WindowModality.WindowModal)

        def done(result) -> None:
            selected = dialog.selectedFiles()
            if multiple:
                value = selected if result else []
            else:
                value = selected[0] if result and selected else None
            dialog.deleteLater()
            if callback is not None:
                callback(value)

        dialog.finished.connect(done)
        dialog.open()

    def pick_open_path(self, callback=None) -> None:
        dialog = QFileDialog(self, "Open documents")
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptOpen)
        dialog.setFileMode(QFileDialog.FileMode.ExistingFiles)
        dialog.setNameFilter("Markdown documents (*.md *.markdown *.txt *.mermaid *.mmd);;All files (*)")
        self._run_dialog(dialog, callback, multiple=True)

    def pick_typed_open_path(
        self, base_dir: str | None, callback=None, *, text: str = "", error: str = ""
    ) -> None:
        """Ask for a document path as text and report it once it can be opened.

        ``callback(path: str | None)`` gets the resolved absolute path, or
        ``None`` on cancel. A path that does not name a supported, existing file
        reopens the prompt with the reason above it and the typed text kept, so a
        typo is corrected rather than retyped. Relative paths resolve against
        ``base_dir`` (see :func:`resolve_typed_path`).
        """
        dialog = QInputDialog(self)
        dialog.setWindowTitle("Open Path")
        prompt = "File path (absolute, ~, or relative to the current document):"
        dialog.setLabelText(f"{error}\n\n{prompt}" if error else prompt)
        dialog.setTextValue(text)
        dialog.setOkButtonText("Open")
        dialog.resize(max(dialog.width(), 560), dialog.height())
        dialog.setWindowModality(Qt.WindowModality.WindowModal)

        def done(result) -> None:
            typed = dialog.textValue()
            dialog.deleteLater()
            if not result:
                if callback is not None:
                    callback(None)
                return
            path = resolve_typed_path(typed, base_dir)
            problem = check_typed_open_path(path)
            if problem is not None:
                self.pick_typed_open_path(base_dir, callback, text=typed, error=problem)
                return
            if callback is not None:
                callback(path)

        dialog.finished.connect(done)
        dialog.open()

    def pick_rename_path(self, old_path: str, callback=None, *, text: str | None = None, error: str = "") -> None:
        """Ask where the document at ``old_path`` should be renamed or moved to.

        ``callback(path: str | None)`` gets the resolved absolute destination,
        or ``None`` on cancel. The prompt opens on the current name with its
        stem selected, so typing renames in place; a path moves the document
        (relative to its folder, ``~`` or absolute), and a folder keeps the
        name. A destination that cannot be used — a missing folder, a file
        already there, the document itself — reopens the prompt with the reason
        and the typed text kept (see :func:`check_rename_target`).
        """
        name = os.path.basename(old_path)
        dialog = QInputDialog(self)
        dialog.setWindowTitle("Rename or Move")
        prompt = "New name, or a path to move it to (relative to its folder, ~, or absolute):"
        dialog.setLabelText(f"{error}\n\n{prompt}" if error else prompt)
        dialog.setTextValue(name if text is None else text)
        dialog.setOkButtonText("Rename")
        dialog.resize(max(dialog.width(), 560), dialog.height())
        dialog.setWindowModality(Qt.WindowModality.WindowModal)

        def done(result) -> None:
            typed = dialog.textValue()
            dialog.deleteLater()
            if not result:
                if callback is not None:
                    callback(None)
                return
            path = resolve_typed_path(typed, os.path.dirname(old_path))
            if path and os.path.isdir(path):
                path = os.path.join(path, name)
            problem = check_rename_target(old_path, path)
            if problem is not None:
                self.pick_rename_path(old_path, callback, text=typed, error=problem)
                return
            if callback is not None:
                callback(path)

        dialog.finished.connect(done)
        dialog.open()
        # After `open`: showing the dialog selects all of its text. The stem is
        # what a rename changes, so typing replaces it and keeps the extension.
        field = dialog.findChild(QLineEdit)
        if field is not None and text is None:
            dot = name.rfind(".")
            field.setSelection(0, dot if dot > 0 else len(name))

    def pick_save_path(self, default_name, callback=None) -> None:
        dialog = QFileDialog(self, "Save document")
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setNameFilter("Markdown documents (*.md *.markdown *.txt *.mermaid *.mmd);;All files (*)")
        if not default_name.lower().endswith((".md", ".markdown", ".txt", ".mermaid", ".mmd")):
            default_name = f"{default_name}.md"
        dialog.selectFile(default_name)
        self._run_dialog(dialog, callback)

    def pick_export_path(self, default_name, callback=None) -> None:
        dialog = QFileDialog(self, "Export HTML")
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setNameFilter("HTML documents (*.html *.htm);;All files (*)")
        stem = default_name
        for ext in (".markdown", ".mermaid", ".mmd", ".md", ".txt"):
            if stem.lower().endswith(ext):
                stem = stem[: -len(ext)]
                break
        if not stem.lower().endswith((".html", ".htm")):
            stem = f"{stem}.html"
        dialog.selectFile(stem)
        self._run_dialog(dialog, callback)

    def pick_image_save_path(self, default_name, callback=None) -> None:
        dialog = QFileDialog(self, "Save image")
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setNameFilter("PNG images (*.png);;All files (*)")
        dialog.setDefaultSuffix("png")
        if not default_name.lower().endswith(".png"):
            default_name = f"{default_name}.png"
        dialog.selectFile(default_name)
        self._run_dialog(dialog, callback)

    def print_html(self, html: str, document_path: str | None, callback) -> None:
        """Print ``html`` via the native dialog; ``callback(printed, error)`` once."""
        if self._print_job is not None:
            callback(False, "A print is already in progress")
            return

        def done(printed: bool, error: str | None) -> None:
            self._print_job = None
            callback(printed, error)

        self._print_job = PrintJob(self, html, document_path, done)
        self._print_job.start()

    def pick_import_path(self, callback=None) -> None:
        dialog = QFileDialog(self, "Import spreadsheet")
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptOpen)
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
        dialog.setNameFilter(
            "Spreadsheets (*.csv *.tsv *.ods *.xlsx *.xlsm);;"
            "CSV / TSV (*.csv *.tsv *.txt);;"
            "ODS (*.ods);;"
            "Excel (*.xlsx *.xlsm);;"
            "All files (*)"
        )
        self._run_dialog(dialog, callback)

    def pick_text_import_path(self, callback=None) -> None:
        dialog = QFileDialog(self, "Import text file")
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptOpen)
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
        dialog.setNameFilter(
            "Markdown / text files (*.md *.markdown *.txt *.mermaid *.mmd *.log);;"
            "All files (*)"
        )
        self._run_dialog(dialog, callback)

    def pick_image_import_path(self, callback=None) -> None:
        dialog = QFileDialog(self, "Insert image")
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptOpen)
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
        dialog.setNameFilter(
            "Images (*.png *.jpg *.jpeg *.gif *.svg *.webp *.bmp);;"
            "All files (*)"
        )
        self._run_dialog(dialog, callback)

    def closeEvent(self, event) -> None:
        if self._dirty and not self._allow_close:
            event.ignore()
            self.confirm(CONFIRM_QUIT_MESSAGE, callback=self._confirm_quit)
            return
        self._allow_close = True
        event.accept()

    def _confirm_quit(self, accepted: bool) -> None:
        if accepted:
            self._allow_close = True
            self.close()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._allow_close = False
