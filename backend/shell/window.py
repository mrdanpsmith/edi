"""The main window: the Qt shell around the page.

``MainWindow`` hosts the frontend (``dist/index.html``) in a
``QWebEngineView``, connects the page to Python over ``QWebChannel``
(``backend/bridge.py``), and injects the stored preferences before the page's
own script runs. It answers the bridge for the window's own state: the title,
the dirty flag, the open-files event, recent documents and allowed image
sites.

Its three other jobs each have a module, and an attribute here:

- ``self.menus``: the menu bar (``backend/shell/menubar.py``);
- ``self.dialogs``: the native prompts, file pickers and printing
  (``backend/shell/dialogs.py``), which the bridge calls directly;
- ``self.app``: About, Settings and what it opens, and update checks
  (``backend/shell/app_actions.py``).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QFile, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineScript, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QMainWindow

from ..bridge import Bridge
from ..documents.recents import Recents
from ..settings.preferences import Preferences
from .about import load_app_icon
from .app_actions import AppActions
from .dialogs import NativeDialogs
from .menubar import AppHandlers, MenuBar
from .remote import shared_hosts

# The repository (or, frozen, the bundle) root: backend/shell/ is two below it.
DIST_DIR = Path(__file__).resolve().parents[2] / "dist"

CONFIRM_QUIT_MESSAGE = "Unsaved changes will be lost. Quit anyway?"

_QWEBCHANNEL_JS = Path(__file__).resolve().parent / "qwebchannel.js"


def _is_main_index_file(local: str) -> bool:
    """True if ``local`` is the app's index.html, whatever its separators.

    ``QUrl.toLocalFile()`` keeps forward slashes on every platform, while
    ``DIST_DIR / "index.html"`` uses the native separator, so on Windows the two
    would never match and the first load would be refused.
    """
    return local.replace("\\", "/") == str(DIST_DIR / "index.html").replace("\\", "/")


def _app_url(is_selftest: bool = False) -> QUrl:
    """The frontend's index file, tagged ``?selftest=1`` for the smoke test.

    In selftest mode the page boots the Welcome document into a tab, so the
    packaged-build probe (``.ProseMirror`` and ``.mermaid``) has a rendered
    editor to find instead of the home screen.
    """
    url = QUrl.fromLocalFile(str(DIST_DIR / "index.html"))
    if is_selftest:
        url.setQuery("selftest=1")
    return url


class _AppPage(QWebEnginePage):
    """A page whose main frame never leaves the app.

    The page opens links itself (in the system browser or an Edi tab); this is
    the backstop, so no middle-click, key or script navigation can replace the
    editor.
    """

    def acceptNavigationRequest(self, url: QUrl, _navigation_type, is_main_frame: bool) -> bool:  # pyright: ignore[reportIncompatibleMethodOverride]
        if is_main_frame:
            return _is_main_index_file(url.toLocalFile())
        return True


class _AppWebView(QWebEngineView):
    """A webview without Chromium's own right-click menu; the page draws its own."""

    def contextMenuEvent(self, event) -> None:
        event.accept()


def _child_env() -> dict[str, str]:
    """The environment for a spawned program, without the bundle's library path.

    The PyInstaller bootloader exports ``LD_LIBRARY_PATH`` pointing at the
    bundle's Ubuntu 22.04 libraries. A browser that inherits it loads those
    instead of the host's and breaks (Waterfox: ``Couldn't load XPCOM``).
    """
    return {key: value for key, value in os.environ.items() if key not in ("LD_LIBRARY_PATH", "LD_PRELOAD")}


def _xdg_open(url: str) -> bool:
    """Hand ``url`` to ``xdg-open`` with :func:`_child_env`; True if it started.

    ``QDesktopServices.openUrl`` uses the same handler on Linux but cannot be
    given an environment. The output is discarded, so a failing handler cannot
    flood Edi's console.
    """
    opener = shutil.which("xdg-open")
    if opener is None:
        return False
    # One argv element and no shell: exactly the handler QDesktopServices would use.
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


def _load_qwebchannel_js() -> str:
    """The source of ``QWebChannel`` for the page.

    PySide6 6.11 no longer bundles the ``:/qtwebchannel/qwebchannel.js``
    resource, so the copy vendored beside this file comes first, and the
    resource is the fallback for older PySide6.
    """
    if _QWEBCHANNEL_JS.exists():
        return _QWEBCHANNEL_JS.read_text(encoding="utf-8")
    qwebchannel_js = QFile(":/qtwebchannel/qwebchannel.js")
    if qwebchannel_js.open(QFile.OpenModeFlag.ReadOnly):
        return str(qwebchannel_js.readAll(), "utf-8")  # pyright: ignore[reportArgumentType]
    raise FileNotFoundError("qwebchannel.js not found (vendored copy or Qt resource)")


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

        self._preferences = Preferences()
        self._bridge = Bridge(self, pending_files, restore_session)
        # Quitting does not always close the window first (Cmd+Q on macOS), and a
        # code block still running would outlive the app.
        app = QCoreApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._bridge.shutdown)
        # Before the first load: no request leaves for a site the reader has
        # not allowed (`backend/shell/remote.py`).
        self._image_hosts = shared_hosts()

        self.dialogs = NativeDialogs(self)
        self.app = AppActions(self, self._bridge, self._image_hosts)
        self.menus = MenuBar(
            self,
            self._menu_command,
            AppHandlers(
                about=self.app.show_about,
                check_for_updates=lambda: self.app.check_for_updates(manual=True),
                settings=self.app.show_settings,
                manage_recents=self.app.manage_recents,
                clear_recents=self.app.clear_recents,
            ),
            self.recent_files,
        )

        self._web = _AppWebView()
        self._web.setPage(_AppPage(self._web))
        self._setup_web()
        self.setCentralWidget(self._web)

    def _setup_web(self) -> None:
        settings = self._web.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)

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

        # The preferences, injected before the app's own bundle runs (see
        # `backend/settings/preferences.py` for why the page cannot read them over the
        # bridge at boot). A static string, like `qwebchannel.js`, so
        # `set_preference` replaces it on every write: a page loaded later in
        # the run then starts from the current answers.
        self._preferences_script = QWebEngineScript()
        self._preferences_script.setName("edi-preferences")
        self._preferences_script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        self._preferences_script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        self._preferences_script.setSourceCode(self._preferences_source())
        self._web.page().scripts().insert(self._preferences_script)

        # The automatic update check waits for the page, whose status bar it
        # reports to.
        self._web.loadFinished.connect(self.app.maybe_check_for_updates)
        self._web.load(_app_url(is_selftest=os.environ.get("EDI_SELFTEST") == "1"))

    def _menu_command(self, command: str, argument: str = "") -> None:
        """Run a page command, with an optional string argument."""
        self._web.page().runJavaScript(f"window.ediMenuCommand({json.dumps(command)}, {json.dumps(argument)})")

    # --- Preferences -------------------------------------------------------

    def _preferences_source(self) -> str:
        """The page's preferences, as one line of JavaScript.

        A global rather than a call: ``frontend/app/preferences.ts`` reads it at module
        load, before the bridge exists. Every value is a float or a bool and
        every key the store's own name, so ``json.dumps`` is safe to inline.
        """
        return "window.ediPreferences = %s;" % json.dumps(self._preferences.all())

    def preferences(self) -> dict:
        """Every persisted preference, defaults filled in."""
        return self._preferences.all()

    def set_preference(self, name: str, value) -> None:
        """Persist one preference and keep the injected copy in step.

        ``scripts().insert`` stores a copy of the script, so the collection's
        entry is replaced by name rather than edited.
        """
        if self._preferences.set(name, value):
            self._preferences_script.setSourceCode(self._preferences_source())
            scripts = self._web.page().scripts()
            for stale in scripts.find(self._preferences_script.name()):
                scripts.remove(stale)
            scripts.insert(self._preferences_script)

    # --- What the bridge reports and asks for ------------------------------

    def update_menu_state(self, **state) -> None:
        """The page's ``setMenuState``; see :meth:`MenuBar.update`."""
        self.menus.update(**state)

    def set_dirty(self, dirty: bool) -> None:
        self._dirty = dirty

    def is_dirty(self) -> bool:
        return self._dirty

    def set_title(self, title: str) -> None:
        self.setWindowTitle(title or "Edi")

    def open_files(self, paths: list[str]) -> None:
        """Open files the OS asked Edi to open (macOS ``kAEOpenDocuments``).

        A cold launch can deliver the event before the page has asked for its
        pending files, so they are queued there; once the page is listening,
        an event opens them as tabs in this window.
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
        """Send the page a native event (`notify` on the bridge)."""
        self._bridge.emit_event(event)

    def recent_files(self) -> list[str]:
        """The recent documents to offer, best first (``backend/documents/recents.py``).

        Ranked by how often and how lately each was opened, leaving out files
        that no longer exist. Read each time Open Recent or the launcher is
        shown, so a change reaches both without a refresh.
        """
        return Recents().shown()

    def add_recent_file(self, path: str) -> None:
        """Count an open of ``path`` in the recent documents."""
        Recents().opened(path)

    def move_recent_file(self, old_path: str, new_path: str) -> None:
        """Carry a renamed document's history to its new path."""
        Recents().move(old_path, new_path)

    def allowed_image_hosts(self) -> list[str]:
        """Every site the page may load from now (`backend/shell/remote.py`)."""
        return self._image_hosts.allowed()

    def allow_image_hosts(self, hosts: list[str], remember: bool) -> list[str]:
        """Allow ``hosts`` until Edi quits, or for good when ``remember``."""
        self._image_hosts.allow(hosts, remember)
        return self._image_hosts.allowed()

    def open_external_url(self, url: str) -> None:
        """Open ``url`` in the system's default application, usually a browser,
        through :func:`_xdg_open` where it is available."""
        if not _xdg_open(url):
            QDesktopServices.openUrl(QUrl(url))

    # --- Closing -----------------------------------------------------------

    def closeEvent(self, event) -> None:
        if self._dirty and not self._allow_close:
            event.ignore()
            self.dialogs.confirm(CONFIRM_QUIT_MESSAGE, callback=self._confirm_quit)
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
