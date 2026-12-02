"""The native shell in the real engine: menus, dialogs, Settings, recents, About, and what the page may load and run.

One session-scoped window serves every window test, so QtWebEngine boots once.
"""

from __future__ import annotations

import sys
import base64
import json
from pathlib import Path

import pytest
from PySide6.QtCore import (
    QBuffer,
    QEvent,
    QIODevice,
    QItemSelectionModel,
    QPoint,
    QPointF,
    QSize,
    QUrl,
    Qt,
)
from PySide6.QtGui import (
    QAction,
    QContextMenuEvent,
    QImage,
    QMouseEvent,
)
from PySide6.QtWebEngineCore import QWebEnginePage
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFileSystemModel,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListView,
    QMessageBox,
)

import backend.shell.about as about_module
import backend.shell.window as window_module
from backend import __version__
from backend.shell.menubar import recent_label
from backend.shell.window import DIST_DIR, _AppWebView, _is_main_index_file
from backend.tests.window.conftest import wait_for_page
from backend.tests.window.mermaid_render import (
    _dump,
    _pump_until,
    _set_document,
    _settle,
    _wait,
)
from backend.tests.window.helpers import (
    BAND_SELECTOR_JS,
    _run_prompt,
)

pytestmark = [pytest.mark.window, pytest.mark.slow]


@pytest.fixture(scope="module", autouse=True)
def _fresh_page(window):
    """The shell's tests start from a fresh page: no document open, nothing unsaved.

    Several check what an empty window offers: a menu item disabled with no
    document, a close that asks nothing. The window is shared with the editing
    and Mermaid tests, which leave documents open behind them.
    """
    window.set_dirty(False)
    window._web.reload()
    wait_for_page(window)


def test_window_minimum_size(window):
    assert window.minimumSize() == QSize(800, 560)
    window.resize(100, 100)
    assert window.size() == window.minimumSize()
    window.resize(1280, 800)


def test_open_files_from_the_shell_opens_a_tab(window, tmp_path):
    """A warm macOS open-document event becomes a tab in the running window."""
    assert _pump_until(lambda: window._bridge.frontend_ready, timeout=5)
    target = tmp_path / "from-finder.md"
    target.write_text("# Opened by Finder\n", encoding="utf-8")

    window.open_files([str(target)])
    out = _wait(
        window,
        "(() => ({ tabs: [...document.querySelectorAll('.tab-title')].map((e) => e.textContent),"
        " active: (document.querySelector('.tab.active .tab-title') || {}).textContent || null }))()",
        lambda d: "from-finder.md" in d["tabs"] and d["active"] == "from-finder.md",
    )
    assert out["active"] == "from-finder.md"

    _dump(
        window,
        "(() => { const b = document.querySelector('.tab.active .tab-close');"
        " if (b) b.click(); return { clicked: !!b }; })()",
    )
    _wait(
        window,
        "(() => ({ tabs: [...document.querySelectorAll('.tab-title')].map((e) => e.textContent) }))()",
        lambda d: "from-finder.md" not in d["tabs"],
    )


def _call_confirm(window):
    window._web.page().runJavaScript(
        "window.__confirmResult = 'pending';"
        "window.bridge.result.connect(function (payload) {"
        "  var message = JSON.parse(payload);"
        "  if (message.id === 9001) {"
        "    window.__confirmResult = message.ok ? message.data : message.error;"
        "  }"
        "});"
        "window.bridge.invoke('confirm', 9001, JSON.stringify({ message: 'Discard changes?' }));"
        "true",
        lambda _v: None,
    )


def _wait_modal(qtbot, timeout=3000):
    box = {"value": None}

    def active_box():
        widget = QApplication.activeModalWidget()
        if isinstance(widget, QMessageBox):
            box["value"] = widget
            return True
        return False

    qtbot.waitUntil(active_box, timeout=timeout)
    return box["value"]


def _dismiss_box(box, qtbot, button):
    button.click()
    qtbot.waitUntil(lambda: QApplication.activeModalWidget() is None, timeout=2000)


def _read_confirm_result(window, qtbot):
    result = {}

    def fetch():
        window._web.page().runJavaScript(
            "window.__confirmResult", lambda v: result.__setitem__("value", v)
        )
        return result.get("value") is not None and result["value"] != "pending"

    qtbot.waitUntil(fetch, timeout=3000)
    return result["value"]


def test_confirm_dialog_is_centered(visible, qtbot):
    window = visible
    _call_confirm(window)
    box = _wait_modal(qtbot)
    wc = box.frameGeometry().center()
    fc = window.frameGeometry().center()
    assert abs(wc.x() - fc.x()) <= 2
    assert abs(wc.y() - fc.y()) <= 2
    _dismiss_box(box, qtbot, box.button(QMessageBox.StandardButton.Yes))
    assert _read_confirm_result(window, qtbot) is True


def test_confirm_dialog_no_returns_false(visible, qtbot):
    window = visible
    _call_confirm(window)
    box = _wait_modal(qtbot)
    _dismiss_box(box, qtbot, box.button(QMessageBox.StandardButton.No))
    assert _read_confirm_result(window, qtbot) is False


def _call_alert(window):
    window._web.page().runJavaScript(
        "window.bridge.invoke('alert', 9002, JSON.stringify({ message: 'Something broke' }));"
        "true",
        lambda _v: None,
    )


def test_alert_dialog_shows_single_ok_button(visible, qtbot):
    window = visible
    _call_alert(window)
    box = _wait_modal(qtbot)
    buttons = box.buttons()
    assert [b.text() for b in buttons] == ["OK"]
    _dismiss_box(box, qtbot, box.button(QMessageBox.StandardButton.Ok))


def _trash_box(window, qtbot, path, dirty):
    answers: list[bool] = []
    window.dialogs.confirm_trash(path, dirty, answers.append)
    return _wait_modal(qtbot), answers


def test_trash_prompt_names_the_file_and_defaults_to_cancel(visible, qtbot, tmp_path):
    from backend.documents.files import trash_name

    path = str(tmp_path / "notes.md")
    box, answers = _trash_box(visible, qtbot, path, dirty=False)
    place = trash_name()
    assert box.text() == f"Move “notes.md” to the {place}?"
    assert path in box.informativeText()
    assert "unsaved" not in box.informativeText()
    # A stray Return keeps the file.
    assert box.defaultButton() is box.button(QMessageBox.StandardButton.Cancel)
    _dismiss_box(box, qtbot, box.button(QMessageBox.StandardButton.Cancel))
    assert answers == [False]


def test_trash_prompt_warns_about_unsaved_changes_and_moves_on_yes(visible, qtbot, tmp_path):
    from backend.documents.files import trash_name

    box, answers = _trash_box(visible, qtbot, str(tmp_path / "notes.md"), dirty=True)
    assert "unsaved changes will be lost" in box.informativeText()
    move = next(b for b in box.buttons() if b.text() == f"Move to {trash_name()}")
    _dismiss_box(box, qtbot, move)
    assert answers == [True]


def test_trash_menu_item_follows_whether_the_document_has_a_path(visible):
    action = visible.menus.action("moveToTrash")
    assert action is not None and action.data() == "moveToTrash"
    assert not action.isEnabled()
    visible.update_menu_state(
        can_revert=True, can_copy_path=True, toolbar_visible=True, can_rename=True
    )
    assert action.isEnabled()
    visible.update_menu_state(
        can_revert=False, can_copy_path=False, toolbar_visible=True, can_rename=False
    )
    assert not action.isEnabled()


def test_manage_version_history_opens_the_shells_own_dialog_over_the_store(visible, qtbot, tmp_path, monkeypatch):
    """The dialog itself is tested in backend/tests/history/test_manager.py; this is the
    wiring: the Settings button, and the window's own open, flash and watched."""
    from backend.history import history
    from backend.history.manager import HistoryManager

    monkeypatch.setenv(history.ROOT_ENV, str(tmp_path / "history"))
    gone = tmp_path / "gone.md"
    gone.write_text("gone", encoding="utf-8")
    history.record(str(gone))
    gone.unlink()

    settings = visible.app.show_settings()
    try:
        qtbot.waitUntil(settings.isVisible, timeout=3000)
        settings.buttons["history"].click()
        qtbot.waitUntil(lambda: isinstance(QApplication.activeModalWidget(), HistoryManager), timeout=3000)
        dialog = QApplication.activeModalWidget()
        # On top of Settings, not behind it on the window.
        assert dialog.parent() is settings
        assert dialog.tree.topLevelItemCount() == 1
        assert dialog._open_files == visible.open_files
        assert dialog._watched == visible._bridge.disk.watched
        dialog.close()
    finally:
        settings.close()
        qtbot.waitUntil(lambda: QApplication.activeModalWidget() is None, timeout=3000)


def test_close_clean_exits_without_prompt(visible, qtbot):
    window = visible
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=3000)
    assert QApplication.activeModalWidget() is None


def test_close_dirty_prompts_and_cancel_keeps_window(visible, qtbot):
    window = visible
    window.set_dirty(True)
    window.close()

    box = _wait_modal(qtbot)
    _dismiss_box(box, qtbot, box.button(QMessageBox.StandardButton.No))

    qtbot.waitUntil(window.isVisible, timeout=3000)
    window.set_dirty(False)


def test_close_dirty_confirm_closes(visible, qtbot):
    window = visible
    window.set_dirty(True)
    window.close()

    box = _wait_modal(qtbot)
    _dismiss_box(box, qtbot, box.button(QMessageBox.StandardButton.Yes))

    qtbot.waitUntil(lambda: not window.isVisible(), timeout=3000)
    window.set_dirty(False)


def test_bridge_ping_round_trip(visible, qtbot):
    window = visible
    result = {}

    def fetch():
        window._web.page().runJavaScript(
            "window.__pingResult",
            lambda v: result.__setitem__("value", v),
        )
        return result.get("value") not in (None, "", "pending")

    window._web.page().runJavaScript(
        "window.__pingResult = 'pending';"
        "window.bridge.result.connect(function (payload) {"
        "  var message = JSON.parse(payload);"
        "  if (message.id === 7001) window.__pingResult = message.ok && message.data === 42;"
        "});"
        "window.bridge.invoke('ping', 7001, JSON.stringify({ now: 42 }));"
        "true",
        lambda _v: None,
    )
    qtbot.waitUntil(fetch, timeout=3000)
    assert result["value"] is True


def test_pick_open_path_cancel_returns_none(visible, qtbot):
    window = visible
    result = {}

    window._web.page().runJavaScript(
        "window.__openResult = 'pending';"
        "window.bridge.result.connect(function (payload) {"
        "  var message = JSON.parse(payload);"
        "  if (message.id === 2001) window.__openResult = message.ok ? message.data : message.error;"
        "});"
        "window.bridge.invoke('pickOpenPath', 2001, '{}');"
        "true",
        lambda _v: None,
    )

    qtbot.waitUntil(
        lambda: isinstance(QApplication.activeModalWidget(), QFileDialog), timeout=3000
    )
    QApplication.activeModalWidget().reject()

    def fetched():
        window._web.page().runJavaScript(
            "JSON.stringify(window.__openResult)", lambda v: result.__setitem__("value", v)
        )
        return "value" in result and result["value"] is not None and result["value"] != '"pending"'

    qtbot.waitUntil(fetched, timeout=3000)
    assert result["value"] == "null"


def _wait_input_dialog(qtbot, previous=None):
    found = {}

    def active():
        widget = QApplication.activeModalWidget()
        if isinstance(widget, QInputDialog) and widget is not previous:
            found["value"] = widget
            return True
        return False

    qtbot.waitUntil(active, timeout=3000)
    return found["value"]


def test_pick_typed_open_path_reprompts_until_the_file_exists(visible, qtbot, tmp_path):
    window = visible
    (tmp_path / "real.md").write_text("hi", encoding="utf-8")
    chosen = []
    window.dialogs.pick_typed_open_path(str(tmp_path), chosen.append)

    first = _wait_input_dialog(qtbot)
    first.setTextValue("missing.md")
    first.accept()

    # The reason is shown above the prompt and the typed text is kept to fix.
    second = _wait_input_dialog(qtbot, previous=first)
    assert "No such file" in second.labelText()
    assert second.textValue() == "missing.md"
    assert chosen == []
    second.setTextValue(" 'real.md' ")
    second.accept()

    qtbot.waitUntil(lambda: chosen != [], timeout=3000)
    assert chosen == [str(tmp_path / "real.md")]


def test_pick_typed_open_path_cancel_returns_none(visible, qtbot):
    window = visible
    chosen = []
    window.dialogs.pick_typed_open_path(None, chosen.append)
    _wait_input_dialog(qtbot).reject()
    qtbot.waitUntil(lambda: chosen != [], timeout=3000)
    assert chosen == [None]


def test_pick_rename_path_selects_the_stem_and_reprompts_until_usable(visible, qtbot, tmp_path):
    window = visible
    old = tmp_path / "notes.md"
    old.write_text("hi", encoding="utf-8")
    (tmp_path / "taken.md").write_text("theirs", encoding="utf-8")
    chosen = []
    window.dialogs.pick_rename_path(str(old), chosen.append)

    first = _wait_input_dialog(qtbot)
    assert first.textValue() == "notes.md"
    field = first.findChild(QLineEdit)
    assert field.selectedText() == "notes"
    first.setTextValue("missing/notes.md")
    first.accept()

    second = _wait_input_dialog(qtbot, previous=first)
    assert "No such folder" in second.labelText()
    assert second.textValue() == "missing/notes.md"
    second.setTextValue("taken.md")
    second.accept()

    third = _wait_input_dialog(qtbot, previous=second)
    assert "already exists" in third.labelText()
    assert chosen == []
    third.setTextValue("ideas.md")
    third.accept()

    qtbot.waitUntil(lambda: chosen != [], timeout=3000)
    assert chosen == [str(tmp_path / "ideas.md")]


def test_pick_rename_path_into_a_folder_keeps_the_name(visible, qtbot, tmp_path):
    window = visible
    old = tmp_path / "notes.md"
    old.write_text("hi", encoding="utf-8")
    (tmp_path / "archive").mkdir()
    chosen = []
    window.dialogs.pick_rename_path(str(old), chosen.append)

    dialog = _wait_input_dialog(qtbot)
    dialog.setTextValue("archive/")
    dialog.accept()

    qtbot.waitUntil(lambda: chosen != [], timeout=3000)
    assert chosen == [str(tmp_path / "archive" / "notes.md")]


def test_pick_rename_path_cancel_returns_none(visible, qtbot, tmp_path):
    window = visible
    chosen = []
    window.dialogs.pick_rename_path(str(tmp_path / "notes.md"), chosen.append)
    _wait_input_dialog(qtbot).reject()
    qtbot.waitUntil(lambda: chosen != [], timeout=3000)
    assert chosen == [None]


def test_pick_open_path_returns_multiple_files(visible, qtbot, tmp_path):
    window = visible
    first = tmp_path / "one.md"
    second = tmp_path / "two.md"
    first.write_text("one", encoding="utf-8")
    second.write_text("two", encoding="utf-8")
    result = {}

    window.dialogs.pick_open_path(lambda paths: result.__setitem__("paths", paths))
    qtbot.waitUntil(
        lambda: isinstance(QApplication.activeModalWidget(), QFileDialog), timeout=3000
    )
    dialog = QApplication.activeModalWidget()
    try:
        dialog.setDirectory(str(tmp_path))
        qtbot.waitUntil(lambda: dialog.findChild(QListView) is not None, timeout=3000)
        view = next(v for v in dialog.findChildren(QListView) if isinstance(v.model(), QFileSystemModel))
        model = view.model()

        def index_of(name):
            root = view.rootIndex()
            for row in range(model.rowCount(root)):
                index = model.index(row, 0, root)
                if model.fileName(index) == name:
                    return index
            return None

        qtbot.waitUntil(
            lambda: index_of("one.md") is not None and index_of("two.md") is not None,
            timeout=3000,
        )
        flags = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
        view.selectionModel().select(index_of("one.md"), flags)
        view.selectionModel().select(index_of("two.md"), flags)
        dialog.accept()
    finally:
        if QApplication.activeModalWidget() is dialog:
            dialog.reject()
    qtbot.waitUntil(lambda: "paths" in result, timeout=3000)
    assert result["paths"] == [str(first), str(second)]


def test_pick_import_path_cancel_returns_none(visible, qtbot):
    window = visible
    result = {}

    window._web.page().runJavaScript(
        "window.__importResult = 'pending';"
        "window.bridge.result.connect(function (payload) {"
        "  var message = JSON.parse(payload);"
        "  if (message.id === 3001) window.__importResult = message.ok ? message.data : message.error;"
        "});"
        "window.bridge.invoke('pickImportPath', 3001, '{}');"
        "true",
        lambda _v: None,
    )

    qtbot.waitUntil(
        lambda: isinstance(QApplication.activeModalWidget(), QFileDialog), timeout=3000
    )
    QApplication.activeModalWidget().reject()

    def fetched():
        window._web.page().runJavaScript(
            "JSON.stringify(window.__importResult)", lambda v: result.__setitem__("value", v)
        )
        return (
            "value" in result and result["value"] is not None and result["value"] != '"pending"'
        )

    qtbot.waitUntil(fetched, timeout=3000)
    assert result["value"] == "null"


def test_pick_image_import_path_cancel_returns_none(visible, qtbot):
    window = visible
    result = {}

    window._web.page().runJavaScript(
        "window.__imageImportResult = 'pending';"
        "window.bridge.result.connect(function (payload) {"
        "  var message = JSON.parse(payload);"
        "  if (message.id === 3002) window.__imageImportResult = message.ok ? message.data : message.error;"
        "});"
        "window.bridge.invoke('pickImageImportPath', 3002, '{}');"
        "true",
        lambda _v: None,
    )

    qtbot.waitUntil(
        lambda: isinstance(QApplication.activeModalWidget(), QFileDialog), timeout=3000
    )
    QApplication.activeModalWidget().reject()

    def fetched():
        window._web.page().runJavaScript(
            "JSON.stringify(window.__imageImportResult)",
            lambda v: result.__setitem__("value", v),
        )
        return (
            "value" in result and result["value"] is not None and result["value"] != '"pending"'
        )

    qtbot.waitUntil(fetched, timeout=3000)
    assert result["value"] == "null"


#: The app actions, in order. On macOS they are appended to Help (with no
#: separators), which Qt moves them out of into the application menu; elsewhere
#: each sits where Linux and Windows keep it (see `_build_app_actions`).
APP_ACTIONS = ["&About Edi…", "Check for &Updates…", "&Settings…", "&Quit Edi"]


def _labels(menu):
    return [action.text() for action in menu.actions()]


def _app_actions(window):
    return window.menus.app_actions


def test_the_menu_bar_is_file_edit_insert_view_window_help(visible):
    from backend.documents.files import trash_name

    window = visible
    mac = sys.platform == "darwin"
    # No menu named after the app: on Linux and Windows File comes first, and
    # the app actions sit in File, Edit and Help.
    assert _labels(window.menuBar()) == ["&File", "&Edit", "&Insert", "&View", "&Window", "&Help"]

    assert _labels(window.menus.file_menu) == [
        "&New", "&Open…", "Open &Path…", "Open &Recent",
        "",
        "&Save", "Save &As…", "&Revert",
        "",
        "Re&name or Move…", "Copy File &Path", "Version &History…",
        "",
        # No shortcut on Export: Ctrl+Shift+E is the page's block-source toggle,
        # and a menubar shortcut would win over the page.
        "&Export HTML…", "&Print…",
        "",
        f"Move to {trash_name()}…",
        *([] if mac else ["", "&Quit Edi"]),
    ]
    assert _labels(window.menus.edit_menu) == [
        "&Undo", "&Redo",
        "",
        "Cu&t", "&Copy", "Copy as &Markdown", "&Paste", "Paste as &Markdown",
        "",
        "Select &All",
        "",
        "&Encrypt Selection…",
        "",
        "&Find…", "&Replace…",
        "",
        "&Go to Line…", "Copy Line Re&ference",
        *([] if mac else ["", "&Settings…"]),
    ]
    assert _labels(window.menus.insert_menu) == [
        "&Table…", "&Kanban Board…", "&Image…",
        "",
        "Import &Spreadsheet…", "Import Te&xt File…",
    ]
    assert _labels(window.menus.view_menu) == [
        "&Toolbar",
        "",
        "Zoom &In", "Zoom &Out", "&Reset Zoom",
        "",
        "&Zoom",
    ]
    # The static part: the tab list after it is the page's open tabs.
    window_items = ["New &Tab", "&Close Tab", "", "&Next Tab", "&Previous Tab"]
    if mac:
        window_items = ["&Minimize", "&Zoom", "", *window_items]
    assert _labels(window.menus.window_menu)[: len(window_items)] == window_items

    help_items = ["&Edi Guide…", "&Formula Reference…"]
    if mac:
        assert _labels(window.menus.help_menu) == [*help_items, *APP_ACTIONS]
    else:
        assert _labels(window.menus.help_menu) == [*help_items, "", "&About Edi…", "Check for &Updates…"]
    assert [action.text() for action in _app_actions(window)] == APP_ACTIONS


def test_the_app_actions_carry_the_roles_that_put_them_in_the_macos_app_menu(visible):
    roles = {action.text(): action.menuRole() for action in _app_actions(visible)}
    assert roles == {
        "&About Edi…": QAction.MenuRole.AboutRole,
        "Check for &Updates…": QAction.MenuRole.ApplicationSpecificRole,
        "&Settings…": QAction.MenuRole.PreferencesRole,
        "&Quit Edi": QAction.MenuRole.QuitRole,
    }


def test_the_menu_bar_keys(visible, qtbot):
    window = visible

    # **The shell's own keys really are shortcuts.** Every one of these was a `\t` in
    # a label, which gives a PySide6 `QAction` no shortcut at all — so `Ctrl+S` and
    # `Ctrl+Q` have never worked either, and neither has `Ctrl+C`. Read back off the
    # actions rather than off the labels, because the label was never the evidence.
    shell_shortcuts = {
        action.text(): action.shortcut().toString()
        for action in window.menus.file_menu.actions()
    }
    assert shell_shortcuts["&New"] == "Ctrl+N", shell_shortcuts
    assert shell_shortcuts["&Open…"] == "Ctrl+O", shell_shortcuts
    assert shell_shortcuts["&Save"] == "Ctrl+S", shell_shortcuts
    assert shell_shortcuts["Save &As…"] == "Ctrl+Shift+S", shell_shortcuts

    app_shortcuts = {action.text(): action.shortcut().toString() for action in _app_actions(window)}
    assert app_shortcuts["&Settings…"] == "Ctrl+,", app_shortcuts
    assert app_shortcuts["&Quit Edi"] == "Ctrl+Q", app_shortcuts

    tab_shortcuts = {
        action.text(): [sequence.toString() for sequence in action.shortcuts()]
        for action in window.menus.window_menu.actions()
    }
    assert tab_shortcuts["New &Tab"] == ["Ctrl+T"]
    assert tab_shortcuts["&Close Tab"] == ["Ctrl+W"]
    # The Control key on every platform (Qt's `Meta` on macOS, where Cmd+Tab is
    # the app switcher), and Shift+Tab under both of the names Qt may give it.
    tab_key = "Meta" if sys.platform == "darwin" else "Ctrl"
    assert tab_shortcuts["&Next Tab"] == [f"{tab_key}+Tab"]
    assert tab_shortcuts["&Previous Tab"] == [f"{tab_key}+Shift+Tab", f"{tab_key}+Shift+Backtab"]
    if sys.platform == "darwin":
        assert tab_shortcuts["&Minimize"] == ["Ctrl+M"]

    # **No shortcut on any Edit item**, and that is deliberate rather than
    # missing: they are document commands, the page implements them, and the
    # page is the only thing that knows about a CodeMirror buffer's own
    # selection or a spreadsheet grid's. A window-level shortcut would shadow
    # exactly that.
    for label in _labels(window.menus.edit_menu):
        if label:
            assert "\t" not in label, (
                f"a `\\t` in a label is not a shortcut in PySide6 — {label!r} would "
                "advertise a key that does nothing")

    toolbar = _menu_action(window.menus.view_menu, "&Toolbar")
    assert toolbar.isCheckable()
    assert toolbar.isChecked() is True


def test_update_menu_state_disables_export_and_print_without_a_document(visible, qtbot):
    window = visible
    window.update_menu_state(can_revert=False, can_copy_path=False, toolbar_visible=True, has_document=True)
    assert window.menus.action("export").isEnabled() is True
    assert window.menus.action("print").isEnabled() is True
    assert window.menus.action("goToLine").isEnabled() is True

    window.update_menu_state(can_revert=False, can_copy_path=False, toolbar_visible=True)
    assert window.menus.action("export").isEnabled() is False
    assert window.menus.action("print").isEnabled() is False
    assert window.menus.action("goToLine").isEnabled() is False


def test_update_menu_state_toggles_actions(visible, qtbot):
    window = visible
    assert window.menus.action("revert").isEnabled() is False
    assert window.menus.action("copyFilePath").isEnabled() is False
    assert window.menus.action("rename").isEnabled() is False
    assert window.menus.action("toggleToolbar").isChecked() is True
    insert_actions = [action for action in window.menus.insert_menu.actions() if not action.isSeparator()]
    assert len(insert_actions) == 5
    assert all(action.isEnabled() for action in insert_actions)

    window.update_menu_state(
        can_revert=True, can_copy_path=True, toolbar_visible=False, can_rename=True
    )
    assert window.menus.action("revert").isEnabled() is True
    assert window.menus.action("copyFilePath").isEnabled() is True
    assert window.menus.action("copyLineReference").isEnabled() is True
    assert window.menus.action("rename").isEnabled() is True
    assert window.menus.action("toggleToolbar").isChecked() is False
    assert all(action.isEnabled() for action in insert_actions)

    window.update_menu_state(
        can_revert=False, can_copy_path=False, toolbar_visible=True
    )
    assert window.menus.action("revert").isEnabled() is False
    assert window.menus.action("copyFilePath").isEnabled() is False
    assert window.menus.action("copyLineReference").isEnabled() is False
    assert window.menus.action("rename").isEnabled() is False
    assert window.menus.action("toggleToolbar").isChecked() is True
    assert all(action.isEnabled() for action in insert_actions)


def _menu_action(menu, prefix):
    return next(action for action in menu.actions() if action.text().startswith(prefix))


def _swap_menu_command(window, body):
    """Record what the menu sends instead of acting on it.

    The real dispatcher is kept in ``window.__realMenuCommand``: these tests
    replace a page global, and the session window is shared with the real-engine
    mermaid tests, so a stub left behind would silently no-op every later
    command (``_restore_menu_command`` puts it back).
    """
    window._web.page().runJavaScript(
        "window.__menuCmd = null; window.__menuArgs = null;"
        "window.__realMenuCommand = window.ediMenuCommand;"
        "window.ediMenuCommand = function (cmd, arg) { " + body + " };"
        "true",
        lambda _v: None,
    )


def _restore_menu_command(window):
    window._web.page().runJavaScript(
        "if (window.__realMenuCommand) window.ediMenuCommand = window.__realMenuCommand;"
        "true",
        lambda _v: None,
    )


def _assert_menu_action_sends_command(visible, qtbot, action, expected):
    """Trigger ``action`` and assert the page's dispatcher received ``expected``."""
    window = visible
    result = {}

    _swap_menu_command(window, "window.__menuCmd = cmd;")
    action.trigger()
    _restore_menu_command(window)

    def fetched():
        window._web.page().runJavaScript(
            "window.__menuCmd", lambda v: result.__setitem__("value", v)
        )
        return result.get("value") is not None

    qtbot.waitUntil(fetched, timeout=3000)
    assert result["value"] == expected


def test_menu_action_invokes_js_command(visible, qtbot):
    _assert_menu_action_sends_command(
        visible, qtbot, _menu_action(visible.menus.file_menu, "&Open…"), "open"
    )


def test_copy_file_path_action_invokes_js_command(visible, qtbot):
    visible.update_menu_state(
        can_revert=True, can_copy_path=True, toolbar_visible=True
    )
    _assert_menu_action_sends_command(
        visible, qtbot, visible.menus.action("copyFilePath"), "copyFilePath"
    )


def test_view_menu_toolbar_action_invokes_js_command(visible, qtbot):
    _assert_menu_action_sends_command(
        visible, qtbot, _menu_action(visible.menus.view_menu, "&Toolbar"), "toggleToolbar"
    )


def test_window_menu_tab_items_follow_the_open_tabs(visible):
    """Driven with ``update_menu_state`` directly: the page republishes its real
    tabs on its next state change, so nothing here outlives the test."""
    window = visible
    window.update_menu_state(can_revert=False, can_copy_path=False, toolbar_visible=True, tabs=[])
    window.menus.refresh_tabs()
    assert not window.menus.action("closeTab").isEnabled()
    assert not window.menus.action("nextTab").isEnabled()
    assert not window.menus.action("previousTab").isEnabled()
    assert window.menus.tab_actions == []

    tabs = [
        {"id": "a", "title": "R&D.md", "path": "/tmp/R&D.md", "active": False},
        {"id": "b", "title": "New Tab", "path": "", "active": True},
    ]
    window.update_menu_state(can_revert=False, can_copy_path=False, toolbar_visible=True, tabs=tabs)
    window.menus.refresh_tabs()
    assert window.menus.action("closeTab").isEnabled()
    assert window.menus.action("nextTab").isEnabled()
    assert window.menus.action("previousTab").isEnabled()
    listed = [action for action in window.menus.tab_actions if not action.isSeparator()]
    # `&&` shows a literal ampersand rather than underlining the next letter.
    assert [action.text() for action in listed] == ["R&&D.md", "New Tab"]
    assert [action.isChecked() for action in listed] == [False, True]
    assert [action.data() for action in listed] == ["activateTab", "activateTab"]
    assert listed[0].toolTip() == "/tmp/R&D.md"
    assert window.menus.tab_actions[0].isSeparator()

    # Drawn again from scratch each time, never appended to.
    window.menus.refresh_tabs()
    assert len([a for a in window.menus.tab_actions if not a.isSeparator()]) == 2


def test_a_window_menu_tab_activates_that_tab_by_id(visible, qtbot):
    window = visible
    window.update_menu_state(
        can_revert=False, can_copy_path=False, toolbar_visible=True,
        tabs=[{"id": "tab-7", "title": "notes.md", "path": "", "active": False}],
    )
    window.menus.refresh_tabs()
    result = {}
    _swap_menu_command(window, "window.__menuCmd = cmd; window.__menuArgs = arg;")
    window.menus.tab_actions[1].trigger()
    _restore_menu_command(window)

    def fetched():
        window._web.page().runJavaScript(
            "JSON.stringify([window.__menuCmd, window.__menuArgs])",
            lambda v: result.__setitem__("value", v),
        )
        return result.get("value") not in (None, "[null,null]")

    qtbot.waitUntil(fetched, timeout=3000)
    assert json.loads(result["value"]) == ["activateTab", "tab-7"]


def test_window_menu_tab_actions_invoke_js_commands(visible, qtbot):
    window = visible
    window.update_menu_state(
        can_revert=False, can_copy_path=False, toolbar_visible=True,
        tabs=[
            {"id": "a", "title": "a.md", "path": "", "active": True},
            {"id": "b", "title": "b.md", "path": "", "active": False},
        ],
    )
    for action, command in (
        (_menu_action(window.menus.window_menu, "New &Tab"), "newTab"),
        (window.menus.action("closeTab"), "closeTab"),
        (window.menus.action("nextTab"), "nextTab"),
        (window.menus.action("previousTab"), "previousTab"),
    ):
        _assert_menu_action_sends_command(window, qtbot, action, command)


def _settings(window, qtbot):
    dialog = window.app.show_settings()
    qtbot.waitUntil(dialog.isVisible, timeout=3000)
    return dialog


def _close_settings(dialog, qtbot):
    dialog.close()
    qtbot.waitUntil(lambda: QApplication.activeModalWidget() is None, timeout=3000)


def test_settings_opens_from_its_menu_item_with_the_stored_answers(visible, qtbot, monkeypatch):
    window = visible
    from backend.settings.settings_dialog import SettingsDialog

    monkeypatch.setattr(window.app.update_settings, "automatic", lambda: True)
    window.set_preference("gitHistory", False)
    try:
        window.menus.settings_action.trigger()
        qtbot.waitUntil(lambda: isinstance(QApplication.activeModalWidget(), SettingsDialog), timeout=3000)
        dialog = QApplication.activeModalWidget()
        boxes = dialog.checkboxes
        assert list(boxes) == ["hoverBand", "gitHistory", "automaticUpdates"]
        assert boxes["hoverBand"].isChecked() is window.preferences()["hoverBand"]
        assert boxes["gitHistory"].isChecked() is False
        assert boxes["automaticUpdates"].isChecked() is True
        assert [button.text() for button in dialog.buttons.values()] == [
            "Manage Version History…",
            "Manage Recent Documents…",
            "Forget Allowed Image Sites…",
            "Forget Approved Code…",
        ]
        _close_settings(dialog, qtbot)
    finally:
        window.set_preference("gitHistory", True)


def test_a_settings_checkbox_stores_the_answer_and_tells_the_page(visible, qtbot, monkeypatch):
    """Stored first, then the page hears it, and the page writes nothing back."""
    window = visible
    pushed = []
    real_push = window.push_event
    monkeypatch.setattr(window, "push_event", lambda event: (pushed.append(event), real_push(event)))
    dialog = _settings(window, qtbot)
    try:
        dialog.checkboxes["gitHistory"].click()
        assert window.preferences()["gitHistory"] is False
        assert pushed[-1] == {"type": "preferenceChanged", "name": "gitHistory", "value": False}
        dialog.checkboxes["gitHistory"].click()
        assert window.preferences()["gitHistory"] is True
        assert pushed[-1] == {"type": "preferenceChanged", "name": "gitHistory", "value": True}
    finally:
        _close_settings(dialog, qtbot)


def test_settings_updates_checkbox_is_the_update_check_setting(visible, qtbot, monkeypatch):
    window = visible
    answers = []
    monkeypatch.setattr(window.app.update_settings, "automatic", lambda: False)
    monkeypatch.setattr(window.app.update_settings, "set_automatic", answers.append)
    dialog = _settings(window, qtbot)
    try:
        dialog.checkboxes["automaticUpdates"].click()
        assert answers == [True]
    finally:
        _close_settings(dialog, qtbot)


def test_settings_forget_with_nothing_to_forget_still_opens_a_message(visible, qtbot, monkeypatch):
    """A "…" item promises a dialog, so an empty store answers in one, on top of
    Settings: a status-bar note would sit behind it, unseen."""
    window = visible
    monkeypatch.setattr(window._image_hosts, "allowed", lambda: [])
    monkeypatch.setattr(window._bridge.approvals, "count", lambda: 0)
    dialog = _settings(window, qtbot)
    try:
        for key, text in (
            ("imageSites", "No image sites are allowed, so there is nothing to forget."),
            ("approvedCode", "No code is approved to run, so there is nothing to forget."),
        ):
            dialog.buttons[key].click()
            qtbot.waitUntil(lambda: isinstance(QApplication.activeModalWidget(), QMessageBox), timeout=3000)
            box = QApplication.activeModalWidget()
            assert box.text() == text
            assert box.parent() is dialog
            box.close()
            qtbot.waitUntil(lambda: QApplication.activeModalWidget() is dialog, timeout=3000)
    finally:
        _close_settings(dialog, qtbot)


def test_settings_forget_prompts_stack_on_settings(visible, qtbot, monkeypatch):
    """The Forget prompts are the window's own, parented to Settings."""
    window = visible
    asked = []
    monkeypatch.setattr(window._image_hosts, "allowed", lambda: ["example.com"])
    monkeypatch.setattr(window._bridge.approvals, "count", lambda: 1)
    monkeypatch.setattr(
        window.dialogs, "confirm", lambda message, callback=None, *, parent=None: asked.append((message, parent))
    )
    dialog = _settings(window, qtbot)
    try:
        dialog.buttons["imageSites"].click()
        dialog.buttons["approvedCode"].click()
        assert [parent for _message, parent in asked] == [dialog, dialog]
        assert "example.com" in asked[0][0]
        assert asked[1][0].startswith("Forget all approved code?")
    finally:
        _close_settings(dialog, qtbot)


def _read_zoom(window):
    out = {}

    def got(v):
        out.update(json.loads(v) if isinstance(v, str) else {})

    window._web.page().runJavaScript(
        "JSON.stringify((() => { const pm = document.querySelector('.ProseMirror');"
        " const tab = document.querySelector('#tabbar');"
        " const home = document.querySelector('#home-screen');"
        " const status = document.querySelector('#statusbar');"
        " return { zoom: getComputedStyle(pm).zoom,"
        " home: getComputedStyle(home).zoom,"
        " p: Math.round(pm.querySelector('p').getBoundingClientRect().height),"
        " tab: Math.round(tab.getBoundingClientRect().height),"
        " status: Math.round(status.getBoundingClientRect().height) }; })())",
        got,
    )
    assert _pump_until(lambda: bool(out), timeout=5), "no zoom probe"
    return out


def test_ctrl_shift_e_reaches_the_page(window):
    """Ctrl+Shift+E opens a block's source, because nothing in the shell claims it.

    §1.6 of the block-modes spec, tested rather than assumed. The Export HTML
    QAction's *label* used to carry `\\tCtrl+Shift+E`, and Qt is told a menubar
    shortcut by the `\\t` in its label — a shortcut that wins over the page, which
    is the same reason Rename has none. So the page's `Mod-Shift-e` binding existed
    and could never fire, and block source mode had no working keyboard entry.

    Two halves, because either alone would pass while the bug stands: the shell
    must not hold the sequence (read off the real QActions), and the page must
    answer it when the key arrives.
    """
    claimed = []
    # The menus the window stores, and only those: PySide6 hands ownership of an
    # `addMenu()` result to Python (see the note beside them in
    # `backend/shell/window.py`), so reaching a menu through `action.menu()` hands back a
    # second owner of an object that already has one, and letting that wrapper go
    # deletes the menu out from under every later test.
    for menu in (window.menus.file_menu, window.menus.edit_menu, window.menus.insert_menu,
                 window.menus.view_menu, window.menus.window_menu, window.menus.help_menu):
        for item in menu.actions():
            # A `\t` in a label is how Qt is told a shortcut, and it shows up in
            # the text as well — which is exactly how this went wrong: the Export
            # item's label carried one the page also wanted.
            claimed.append((item.text(), item.shortcut().toString()))
    assert any(sequence for _label, sequence in claimed), \
        "no menu action had a shortcut at all"
    # Nothing may take Ctrl+Shift+E, or the page is still starved.
    assert not any("Ctrl+Shift+E" in sequence for _label, sequence in claimed), claimed
    assert not any("Ctrl+Shift+E" in label for label, _sequence in claimed), claimed

    window._web.page().runJavaScript(
        "window.ediSetContent('Hello world'); true"
    )
    _settle(window)
    entered = _wait(
        window,
        # `Mod` is Cmd on macOS and Ctrl elsewhere, and a press holding both is
        # neither binding — so send the one the page's own platform means.
        "(() => { const p = document.querySelector('.ProseMirror p');"
        " if (!p) return { missing: true };"
        " const mod = /Mac/.test(navigator.platform) ? 'metaKey' : 'ctrlKey';"
        " p.dispatchEvent(new KeyboardEvent('keydown',"
        " { key: 'e', [mod]: true, shiftKey: true, bubbles: true, cancelable: true }));"
        " return { source: !!document.querySelector('.block-source-mode') }; })()",
        lambda d: d.get("source") is True,
        timeout=10,
    )
    assert entered["source"], "the page did not answer Mod-Shift-e"
    # ...and the shell opened nothing on the way, which is what the old label
    # would have done instead.
    assert not _dump(window, "(() => ({ dialogs: document.querySelectorAll('.edi-dialog').length }))()")[
        "dialogs"
    ]


def test_document_zoom_scales_the_editor_not_the_chrome(visible, qtbot):
    window = visible
    window._web.page().runJavaScript("window.ediSetContent('Hello world'); true")
    _settle(window)

    # The level is global and persisted, so normalise to 100% first.
    window._menu_command("zoomReset")
    assert _pump_until(lambda: _read_zoom(window)["zoom"] == "1", timeout=5)
    base = _read_zoom(window)

    # Zoom In carries a real Qt shortcut (so Qt consumes Ctrl+= before Chromium's
    # whole-page zoom ever sees it). Triggering the action is the same path the
    # shortcut takes; key delivery depends on window activation, which the
    # offscreen platform does not guarantee, so the action is the reliable half
    # and the ctrl-wheel probe covers the input plumbing separately.
    shortcuts = [sequence.toString() for sequence in window.menus.action("zoomIn").shortcuts()]
    assert any("Ctrl+=" in sequence for sequence in shortcuts), shortcuts
    window.menus.action("zoomIn").trigger()
    assert _pump_until(lambda: _read_zoom(window)["zoom"] == "1.1", timeout=5)
    zoomed = _read_zoom(window)
    assert zoomed["p"] > base["p"], (base, zoomed)
    assert zoomed["tab"] == base["tab"], (base, zoomed)
    assert zoomed["status"] == base["status"], (base, zoomed)
    # The start screen is a document surface too.
    assert zoomed["home"] == "1.1", (base, zoomed)

    window._menu_command("zoomReset")
    assert _pump_until(lambda: _read_zoom(window)["zoom"] == "1", timeout=5)
    assert _read_zoom(window)["p"] == base["p"]


def test_document_zoom_view_menu_has_levels_and_reset(visible, qtbot):
    window = visible
    labels = [action.text() for action in window.menus.view_menu.actions()]
    assert "Zoom &In" in labels
    assert "Zoom &Out" in labels
    assert "&Reset Zoom" in labels
    assert "&Zoom" in labels
    # The in/out actions are disabled at the ends of the ladder.
    window.update_menu_state(
        can_revert=False,
        can_copy_path=False,
        toolbar_visible=True,
        zoom_factor=3.0,
        can_zoom_in=False,
        can_zoom_out=True,
    )
    assert window.menus.action("zoomIn").isEnabled() is False
    assert window.menus.action("zoomOut").isEnabled() is True
    assert window.menus._zoom_actions[3.0].isChecked() is True


def test_help_menu_edi_guide_action_invokes_js_command(visible, qtbot):
    _assert_menu_action_sends_command(
        visible, qtbot, _menu_action(visible.menus.help_menu, "&Edi Guide"), "helpGuide"
    )


def test_about_action_opens_dialog_with_logo_and_version(visible, qtbot):
    window = visible
    window.menus.about_action.trigger()

    dialog = {"value": None}

    def active_dialog():
        widget = QApplication.activeModalWidget()
        if isinstance(widget, QDialog):
            dialog["value"] = widget
            return True
        return False

    qtbot.waitUntil(active_dialog, timeout=3000)
    box = dialog["value"]
    assert box.windowTitle() == "About Edi"

    labels = box.findChildren(QLabel)
    texts = {label.text() for label in labels}
    assert "Edi" in texts
    assert f"Version {__version__}" in texts
    assert any(label.pixmap() is not None and not label.pixmap().isNull() for label in labels)

    box.accept()
    qtbot.waitUntil(lambda: QApplication.activeModalWidget() is None, timeout=2000)


def test_page_allows_non_main_frame_navigation(visible):
    page = visible._web.page()
    assert (
        page.acceptNavigationRequest(
            QUrl("https://example.com/iframe"),
            QWebEnginePage.NavigationType.NavigationTypeLinkClicked,
            False,
        )
        is True
    )


def test_is_main_index_file_accepts_windows_and_native_separators():
    """QUrl.toLocalFile() keeps forward slashes on Windows while Path uses
    backslashes; _AppPage must match index.html either way or the webview
    renders blank."""
    expected = str(DIST_DIR / "index.html")
    assert _is_main_index_file(expected) is True
    assert _is_main_index_file(expected.replace("/", "\\")) is True


def test_main_frame_index_navigation_is_accepted(visible):
    page = visible._web.page()
    url = QUrl.fromLocalFile(str(DIST_DIR / "index.html"))
    assert (
        page.acceptNavigationRequest(
            url,
            QWebEnginePage.NavigationType.NavigationTypeTyped,
            True,
        )
        is True
    )


_INJECT_SCRIPT = """(() => {
  window.__cspRan = []
  window.__cspBlocked = []
  document.addEventListener('securitypolicyviolation', (e) => window.__cspBlocked.push(e.effectiveDirective))
  const host = document.createElement('div')
  host.innerHTML = '<img src="data:," onerror="window.__cspRan.push(\\'onerror\\')">'
  document.body.appendChild(host)
  const range = document.createRange()
  host.appendChild(range.createContextualFragment("<script>window.__cspRan.push('script')<\\/script>"))
  try { setTimeout("window.__cspRan.push('string timer')", 0) } catch (e) {}
  return { injected: true }
})()"""


def test_page_refuses_injected_script(window):
    """Markup that reaches the DOM from a document cannot run script: the page's
    Content-Security-Policy allows only the app's own bundle. Script in the page
    can call the bridge, and the bridge runs code blocks, so this is the backstop
    behind every place the page builds HTML."""
    assert _dump(window, _INJECT_SCRIPT)["injected"]
    state = {}

    def settled():
        state.update(_dump(window, "(() => ({ ran: window.__cspRan, blocked: window.__cspBlocked }))()"))
        return len(state.get("blocked", [])) >= 3

    assert _pump_until(settled, timeout=5), f"violations not all reported: {state}"
    assert state["ran"] == []
    assert set(state["blocked"]) <= {"script-src-attr", "script-src-elem", "script-src"}


_PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg=="
)


@pytest.fixture
def image_site():
    """A local HTTP server standing in for a remote image host, recording every
    path it is asked for."""
    import http.server
    import threading

    requested: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 (http.server name)
            requested.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(_PNG_1PX)))
            self.end_headers()
            self.wfile.write(_PNG_1PX)

        def log_message(self, *_args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}", requested
    server.shutdown()
    server.server_close()


def test_remote_images_load_only_from_a_site_the_reader_allows(window, image_site):
    """Nothing is requested from a site until the reader allows it on the bar:
    not the document's image, and not an image the page never offered, which
    only the shell's request interceptor can stop (`backend/shell/remote.py`)."""
    base, requested = image_site
    window._image_hosts.forget()
    try:
        _set_document(window, f"# Pictures\n\n![chart]({base}/doc.png)\n", "Pictures")
        _dump(
            window,
            "(() => { const i = document.createElement('img');"
            f" i.src = {json.dumps(base + '/sneaky.png')}; document.body.append(i); return {{ added: true }}; }})()",
        )
        state = {}

        def bar_shown():
            state.update(
                _dump(
                    window,
                    "(() => { const b = document.querySelector('.edi-remote-images-bar');"
                    " const img = document.querySelector('.ProseMirror img.edi-image');"
                    " return { bar: b ? b.textContent : null,"
                    "   blocked: img ? img.classList.contains('edi-image-blocked') : null }; })()",
                )
            )
            return bool(state.get("bar"))

        assert _pump_until(bar_shown, timeout=5), f"no bar: {state}"
        assert state["blocked"] is True
        assert "an image from 127.0.0.1" in state["bar"]
        _pump_until(lambda: False, timeout=1)
        assert requested == []

        _dump(
            window,
            "(() => { const b = [...document.querySelectorAll('.edi-remote-images-bar button')]"
            ".find((x) => x.textContent === 'Load images'); b.click(); return { clicked: true }; })()",
        )
        assert _pump_until(lambda: "/doc.png" in requested, timeout=5), f"requested: {requested}"
        assert window._image_hosts.saved() == []
        assert "/sneaky.png" not in requested
    finally:
        window._image_hosts.forget()
        _dump(window, "(() => { document.querySelectorAll('body > img').forEach((i) => i.remove()); return { ok: true }; })()")


def _open_message_box(window, timeout=5):
    found = {}

    def opened():
        for box in window.findChildren(QMessageBox):
            if box.isVisible():
                found["box"] = box
        return "box" in found

    assert _pump_until(opened, timeout=timeout), "no message box opened"
    return found["box"]


def test_check_for_updates_says_what_it_found(window):
    """Check for Updates… answers in a dialog: newer, current or failed."""
    window.app.check_for_updates(manual=True, fetch=lambda: "99.0.0")
    box = _open_message_box(window)
    assert box.text() == f"Edi 99.0.0 is available. You have {__version__}."
    assert [b.text() for b in box.buttons()] == ["Open Release Page", "Later"]
    box.reject()

    window.app.check_for_updates(manual=True, fetch=lambda: __version__)
    box = _open_message_box(window)
    assert box.text() == f"Edi {__version__} is the newest version."
    box.accept()

    def offline() -> str:
        raise OSError("network is unreachable")

    window.app.check_for_updates(manual=True, fetch=offline)
    box = _open_message_box(window)
    assert box.text() == "Edi couldn't check for updates."
    assert box.informativeText() == "network is unreachable"
    box.accept()


def test_a_candidate_is_offered_the_next_candidate_with_its_own_installer(window):
    from backend.settings.updates import UpdateResult

    box = window.app._manual_update_checked(UpdateResult("1.0.0-rc.2", None, "1.0.0-rc.1"))
    assert box.text() == "Edi 1.0.0-rc.2 is available. You have 1.0.0-rc.1."
    if sys.platform == "darwin":
        assert "releases/download/v1.0.0-rc.2/install.sh | EDI_VERSION=1.0.0-rc.2 bash" in box.informativeText()
    box.reject()


def test_an_automatic_update_check_reports_in_the_status_bar(window):
    """A newer release found at launch is a status-bar line, not a dialog."""
    window.app.check_for_updates(manual=False, fetch=lambda: "99.0.0")
    state = {}

    def shown():
        state.update(
            _dump(
                window,
                "(() => { const b = document.querySelector('.status-update');"
                " return { text: b && !b.hidden ? b.textContent : null }; })()",
            )
        )
        return bool(state.get("text"))

    assert _pump_until(shown, timeout=5), state
    assert state["text"] == "Edi 99.0.0 is available"
    assert not any(box.isVisible() for box in window.findChildren(QMessageBox))
    _dump(window, "(() => { document.querySelector('.status-update').hidden = true; return { ok: true }; })()")


def test_load_app_icon_none_when_no_icon_file(monkeypatch):
    monkeypatch.setattr(about_module, "_find_icon", lambda: None)
    assert about_module.load_app_icon() is None


def test_load_about_logo_none_when_no_icon_file(monkeypatch):
    monkeypatch.setattr(about_module, "_find_icon", lambda: None)
    assert about_module.load_about_logo() is None


def test_load_about_logo_none_when_pixmap_null(monkeypatch, tmp_path):
    bogus = tmp_path / "bogus.png"
    bogus.write_bytes(b"not a png")
    monkeypatch.setattr(about_module, "_find_icon", lambda: bogus)
    assert about_module.load_about_logo() is None


def test_load_qwebchannel_js_raises_without_vendored_or_resource(monkeypatch):
    monkeypatch.setattr(window_module, "_QWEBCHANNEL_JS", Path("/nonexistent/qwebchannel.js"))

    class _FakeQFile:
        class OpenModeFlag:
            ReadOnly = 0

        def __init__(self, *_args, **_kwargs):
            pass

        def open(self, *_args, **_kwargs):
            return False

        def readAll(self):
            return b""

    monkeypatch.setattr(window_module, "QFile", _FakeQFile)
    with pytest.raises(FileNotFoundError, match="qwebchannel.js"):
        window_module._load_qwebchannel_js()


def test_load_qwebchannel_js_uses_resource_fallback(monkeypatch):
    monkeypatch.setattr(window_module, "_QWEBCHANNEL_JS", Path("/nonexistent/qwebchannel.js"))

    class _FakeQFile:
        class OpenModeFlag:
            ReadOnly = 0

        def __init__(self, *_args, **_kwargs):
            pass

        def open(self, *_args, **_kwargs):
            return True

        def readAll(self):
            return b"resource qwebchannel js"

    monkeypatch.setattr(window_module, "QFile", _FakeQFile)
    assert window_module._load_qwebchannel_js() == "resource qwebchannel js"


def test_find_icon_returns_none_when_no_candidates(monkeypatch):
    monkeypatch.setattr(sys, "_MEIPASS", "/nonexistent/meipass", raising=False)
    monkeypatch.setattr(Path, "is_file", lambda _self: False)
    assert about_module._find_icon() is None
    assert about_module.load_app_icon() is None
    assert about_module.load_about_logo() is None


def test_open_external_url_falls_back_to_desktop_service(visible, monkeypatch):
    window = visible
    captured = {}

    class _FakeDesktop:
        @staticmethod
        def openUrl(url):
            captured["url"] = url.toString()

    monkeypatch.setattr(window_module, "_xdg_open", lambda _url: False)
    monkeypatch.setattr(window_module, "QDesktopServices", _FakeDesktop)
    window.open_external_url("https://example.com/x")
    assert captured["url"] == "https://example.com/x"


def test_is_dirty_reflects_set_dirty(visible):
    window = visible
    window.set_dirty(True)
    assert window.is_dirty() is True
    window.set_dirty(False)
    assert window.is_dirty() is False


def test_set_title_updates_window_title(visible):
    window = visible
    window.set_title("notes.md — Edi")
    assert window.windowTitle() == "notes.md — Edi"
    window.set_title("")
    assert window.windowTitle() == "Edi"


def test_app_url_selftest_query():
    assert window_module._app_url(is_selftest=True).query() == "selftest=1"
    assert window_module._app_url(is_selftest=False).query() == ""
    assert (
        window_module._app_url(is_selftest=True).toLocalFile()
        == str(DIST_DIR / "index.html")
    )


def test_recent_files_reads_the_old_single_entry_list(window, stored_recents, tmp_path):
    # QSettings' native format stores a one-element QStringList as a scalar
    # (`recentFiles=/only/x.md`), so a fresh process reads a str, not a list.
    only = tmp_path / "x.md"
    only.write_text("x", encoding="utf-8")
    stored_recents.setValue("recentFiles", str(only))
    assert window.recent_files() == [str(only)]


def test_right_click_context_menu_is_suppressed(window):
    web = window._web
    assert isinstance(web, _AppWebView)
    event = QContextMenuEvent(
        QContextMenuEvent.Reason.Mouse,
        QPoint(20, 20),
        QPoint(20, 20),
    )
    QApplication.sendEvent(web, event)
    assert event.isAccepted()
    QApplication.processEvents()
    assert QApplication.activePopupWidget() is None


def _files(folder: Path, *names: str) -> list[str]:
    paths = []
    for name in names:
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name, encoding="utf-8")
        paths.append(str(path))
    return paths


def test_recent_files_rank_repeat_opens_and_skip_missing_files(window, stored_recents, tmp_path):
    # The ranking itself is `backend/tests/documents/test_recents.py`; this is the window's wiring.
    a, b, c = _files(tmp_path, "a.md", "b.md", "c.md")
    assert window.recent_files() == []

    window.add_recent_file(a)
    window.add_recent_file(a)
    window.add_recent_file(b)
    window.add_recent_file(c)
    # Opened twice, `a` outranks the files opened once since.
    assert window.recent_files()[0] == a

    Path(b).unlink()
    assert b not in window.recent_files()
    Path(b).write_text("back", encoding="utf-8")
    assert b in window.recent_files()


def _recent_entries(window) -> list:
    """The submenu's documents: what is above the Manage/Clear separator."""
    actions = window.menus.recent_menu.actions()
    return actions[: next(i for i, action in enumerate(actions) if action.isSeparator())]


def _recent_tail(window) -> list[tuple[str, bool]]:
    actions = window.menus.recent_menu.actions()
    start = next(i for i, action in enumerate(actions) if action.isSeparator()) + 1
    return [(action.text(), action.isEnabled()) for action in actions[start:]]


def test_open_recent_menu_lists_stored_recent_files(window, stored_recents, tmp_path):
    first, second = _files(tmp_path, "docs/a.md", "other/b.md")
    stored_recents.setValue("recentFiles", [first, second])
    window.menus.refresh_recent()

    entries = _recent_entries(window)
    assert [action.text() for action in entries] == [
        f"a.md — {tmp_path / 'docs'}",
        f"b.md — {tmp_path / 'other'}",
    ]
    assert [action.toolTip() for action in entries] == [first, second]
    assert all(action.isEnabled() for action in entries)


def test_move_recent_file(window, stored_recents, tmp_path):
    a, renamed = _files(tmp_path, "a.md", "renamed.md")
    window.add_recent_file(a)

    window.move_recent_file(a, renamed)
    assert window.recent_files() == [renamed]


def test_rename_action_is_in_the_file_menu(window, qtbot):
    action = _menu_action(window.menus.file_menu, "Re&name")
    assert action.isEnabled() is False


def test_rename_action_is_enabled_from_the_menu_state(window):
    window.update_menu_state(
        can_revert=True, can_copy_path=True, toolbar_visible=True, can_rename=True
    )
    assert window.menus.action("rename").isEnabled() is True

    window.update_menu_state(
        can_revert=False, can_copy_path=False, toolbar_visible=True
    )
    assert window.menus.action("rename").isEnabled() is False


def test_rename_action_invokes_js_command(visible, qtbot):
    visible.update_menu_state(
        can_revert=True, can_copy_path=True, toolbar_visible=True, can_rename=True
    )
    _assert_menu_action_sends_command(visible, qtbot, visible.menus.action("rename"), "rename")


def test_open_recent_menu_replaces_previous_entries(window, stored_recents, tmp_path):
    first, second = _files(tmp_path, "docs/a.md", "other/b.md")
    window.add_recent_file(first)
    window.menus.refresh_recent()
    Path(first).unlink()
    window.add_recent_file(second)
    window.menus.refresh_recent()

    assert [action.text() for action in _recent_entries(window)] == [
        f"b.md — {tmp_path / 'other'}"
    ]


def test_open_recent_menu_is_disabled_placeholder_when_empty(window, stored_recents):
    window.menus.refresh_recent()

    entries = _recent_entries(window)
    assert [action.text() for action in entries] == ["No recent documents"]
    assert entries[0].isEnabled() is False
    # Nothing to clear; Manage stays, to show that the history is empty.
    assert _recent_tail(window) == [
        ("&Manage Recent Documents…", True),
        ("&Clear Recent Documents…", False),
    ]


def test_clear_recent_documents_is_offered_for_missing_files_too(window, stored_recents, tmp_path):
    (doc,) = _files(tmp_path, "gone.md")
    window.add_recent_file(doc)
    Path(doc).unlink()
    window.menus.refresh_recent()
    assert [action.text() for action in _recent_entries(window)] == ["No recent documents"]
    assert ("&Clear Recent Documents…", True) in _recent_tail(window)


def test_clear_recent_documents_asks_then_clears_and_tells_the_page(window, stored_recents, tmp_path, monkeypatch):
    (doc,) = _files(tmp_path, "a.md")
    window.add_recent_file(doc)
    events = []
    monkeypatch.setattr(window._bridge, "emit_event", events.append)
    box = window.app.clear_recents()
    clear = next(button for button in box.buttons() if button.text() == "Clear")
    clear.click()
    assert window.recent_files() == []
    assert {"type": "recentsChanged"} in events


def test_manage_recent_documents_opens_the_dialog(window, stored_recents, tmp_path):
    (doc,) = _files(tmp_path, "a.md")
    window.add_recent_file(doc)
    dialog = window.app.manage_recents()
    try:
        assert [path for path, _status in dialog.rows()] == [doc]
    finally:
        dialog.close()


def test_recent_label_falls_back_to_the_raw_path():
    assert recent_label("notes.md") == "notes.md"
    assert recent_label("/docs/notes.md") == "notes.md — /docs"


def test_open_recent_action_invokes_js_command_with_path(
    visible, qtbot, stored_recents, tmp_path
):
    window = visible
    (doc,) = _files(tmp_path, "a.md")
    window.add_recent_file(doc)
    result = {}

    _swap_menu_command(window, "window.__menuArgs = cmd + ':' + (arg || '');")

    window.menus.refresh_recent()
    window.menus.recent_menu.actions()[0].trigger()
    _restore_menu_command(window)

    def fetched():
        window._web.page().runJavaScript(
            "window.__menuArgs", lambda v: result.__setitem__("value", v)
        )
        return result.get("value") is not None

    qtbot.waitUntil(fetched, timeout=3000)
    assert result["value"] == f"openRecent:{doc}"


def test_pick_save_path_cancel_returns_none(visible, qtbot):
    window = visible
    result = {}
    window.dialogs.pick_save_path("notes", lambda path: result.__setitem__("path", path))

    qtbot.waitUntil(
        lambda: isinstance(QApplication.activeModalWidget(), QFileDialog), timeout=3000
    )
    QApplication.activeModalWidget().reject()
    qtbot.waitUntil(lambda: "path" in result, timeout=3000)
    assert result["path"] is None


def test_pick_save_path_does_not_double_the_extension(visible, qtbot, monkeypatch):
    window = visible
    proposed = {}
    real_select_file = QFileDialog.selectFile

    def capture(dialog, name):
        proposed["name"] = name
        real_select_file(dialog, name)

    monkeypatch.setattr(QFileDialog, "selectFile", capture)
    result = {}
    window.dialogs.pick_save_path("notes.md", lambda path: result.__setitem__("path", path))
    qtbot.waitUntil(
        lambda: isinstance(QApplication.activeModalWidget(), QFileDialog), timeout=3000
    )
    QApplication.activeModalWidget().reject()
    qtbot.waitUntil(lambda: "path" in result, timeout=3000)
    assert proposed["name"] == "notes.md"


def test_pick_export_path_cancel_returns_none(visible, qtbot):
    window = visible
    result = {}
    window.dialogs.pick_export_path("out", lambda path: result.__setitem__("path", path))

    qtbot.waitUntil(
        lambda: isinstance(QApplication.activeModalWidget(), QFileDialog), timeout=3000
    )
    QApplication.activeModalWidget().reject()
    qtbot.waitUntil(lambda: "path" in result, timeout=3000)
    assert result["path"] is None


def test_pick_image_save_path_cancel_returns_none(visible, qtbot):
    window = visible
    result = {}
    window.dialogs.pick_image_save_path("diagram", lambda path: result.__setitem__("path", path))

    qtbot.waitUntil(
        lambda: isinstance(QApplication.activeModalWidget(), QFileDialog), timeout=3000
    )
    QApplication.activeModalWidget().reject()
    qtbot.waitUntil(lambda: "path" in result, timeout=3000)
    assert result["path"] is None


def test_save_image_flow_via_bridge(visible, qtbot, tmp_path):
    """Save-image round trip: dialog yields a path, then writeBinaryFile writes
    the rasterized base64 PNG (validated by QImage) to disk byte-for-byte."""
    window = visible
    target = tmp_path / "diagram.png"

    image = QImage(4, 4, QImage.Format_ARGB32)
    image.fill(Qt.GlobalColor.darkCyan)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(buffer, "PNG")
    png = bytes(buffer.data())
    encoded = base64.b64encode(png).decode("ascii")

    js = (
        "window.__saveFlow = 'pending';"
        "window.bridge.result.connect(function (payload) {"
        "  var message = JSON.parse(payload);"
        "  if (message.id === 4010) {"
        "    if (message.ok) window.bridge.invoke('writeBinaryFile', 4011, "
        f"JSON.stringify({json.dumps({'path': str(target), 'data': encoded})}));"
        "    else window.__saveFlow = 'pick failed: ' + message.error;"
        "  } else if (message.id === 4011) {"
        "    window.__saveFlow = message.ok ? 'written' : 'write failed: ' + message.error;"
        "  }"
        "});"
        "window.bridge.invoke('pickImageSavePath', 4010, '{\"defaultName\":\"diagram\"}');"
        "true"
    )
    window._web.page().runJavaScript(js, lambda _v: None)

    qtbot.waitUntil(
        lambda: isinstance(QApplication.activeModalWidget(), QFileDialog), timeout=3000
    )
    dialog = QApplication.activeModalWidget()
    dialog.selectFile(str(target))
    dialog.accept()

    result = {}

    def fetched():
        window._web.page().runJavaScript(
            "window.__saveFlow", lambda v: result.__setitem__("value", v)
        )
        return (
            "value" in result and result["value"] is not None and result["value"] != "pending"
        )

    qtbot.waitUntil(fetched, timeout=3000)
    assert result["value"] == "written"
    assert target.read_bytes() == png


def test_pick_text_import_path_cancel_returns_none(visible, qtbot):
    window = visible
    result = {}
    window.dialogs.pick_text_import_path(lambda path: result.__setitem__("path", path))

    qtbot.waitUntil(
        lambda: isinstance(QApplication.activeModalWidget(), QFileDialog), timeout=3000
    )
    QApplication.activeModalWidget().reject()
    qtbot.waitUntil(lambda: "path" in result, timeout=3000)
    assert result["path"] is None


def test_about_dialog_drag_and_release(visible):
    dialog = about_module.AboutDialog(visible)

    press = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        QPointF(50, 30),
        QPointF(500, 400),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    dialog.mousePressEvent(press)
    assert press.isAccepted()
    assert dialog._drag_offset is not None

    move = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(80, 60),
        QPointF(530, 430),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    dialog.mouseMoveEvent(move)
    assert move.isAccepted()

    release = QMouseEvent(
        QEvent.Type.MouseButtonRelease,
        QPointF(80, 60),
        QPointF(530, 430),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    dialog.mouseReleaseEvent(release)
    assert dialog._drag_offset is None


def test_about_dialog_non_drag_mouse_events(visible):
    dialog = about_module.AboutDialog(visible)

    right_press = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        QPointF(5, 5),
        QPointF(5, 5),
        Qt.MouseButton.RightButton,
        Qt.MouseButton.RightButton,
        Qt.KeyboardModifier.NoModifier,
    )
    dialog.mousePressEvent(right_press)
    assert dialog._drag_offset is None

    no_button_move = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(5, 5),
        QPointF(5, 5),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    dialog.mouseMoveEvent(no_button_move)
    assert dialog._drag_offset is None


def test_a_code_block_runs_only_after_the_reader_agrees(visible, tmp_path):
    """Cancel in the shell's prompt runs nothing and shows nothing; Run does,
    and the same code then runs again without asking (`backend/running/approvals.py`)."""
    window = visible
    window._bridge.approvals.forget()
    marker = tmp_path / "ran"
    _set_document(window, f"# Run\n\n```\n#!/bin/sh\necho ran >> '{marker}'\necho done\n```\n", "Run")

    def click_run():
        _dump(window, "(() => { document.querySelector('.exec-run').click(); return { clicked: true }; })()")

    def output():
        return _dump(
            window,
            "(() => { const o = document.querySelector('.exec-output');"
            " const b = document.querySelector('.exec-run');"
            " return { hidden: o ? o.hidden : null, text: o ? o.textContent : null,"
            "   label: b ? b.getAttribute('aria-label') : null }; })()",
        )

    click_run()
    _run_prompt(window).cancel_button.click()
    assert _pump_until(lambda: output()["label"] == "Run", timeout=5)
    assert output()["hidden"] is True
    assert not marker.exists()

    click_run()
    _run_prompt(window).run_button.click()
    assert _pump_until(lambda: output()["text"] == "done", timeout=20), output()
    assert marker.read_text() == "ran\n"

    click_run()
    assert _pump_until(lambda: marker.read_text() == "ran\nran\n", timeout=20)
    from backend.running.run_dialog import RUN_DIALOG_NAME, RunCodeDialog

    assert not any(d.isVisible() for d in window.findChildren(RunCodeDialog, RUN_DIALOG_NAME))
    window._bridge.approvals.forget()


# The option, not the rule: does turning the band off actually take the band off
# the page? As with the geometry below, `:hover` cannot be exercised here, so the
# band's own declarations are re-injected with `:hover` swapped for a class and
# the *computed* `content` is read — which is the one declaration the option
# owns, and the one that answers the question: the band is drawn by
# `content: var(--hover-band-content, '')`, so "off" has to arrive as `none`.
BAND_OPTION_PROBE = """(() => {
  const SEL = %s;
  let rule = null;
  for (const sheet of document.styleSheets) {
    let rules; try { rules = sheet.cssRules; } catch (e) { continue; }
    for (const r of rules) { if (r.selectorText === SEL) rule = r; }
  }
  if (!rule) return { missing: true };
  const style = document.createElement('style');
  style.textContent = SEL.replace(':hover', '.edi-band-probe') + '{' + rule.style.cssText + '}';
  document.head.appendChild(style);
  const block = document.querySelector('.ProseMirror .runnable-block')
    || document.querySelector('.ProseMirror .block-visual-mode');
  if (!block) { style.remove(); return { missing: true }; }
  block.classList.add('edi-band-probe');
  const cs = getComputedStyle(block, '::before');
  const out = {
    content: cs.content,
    // Read straight off the pseudo-element: a `content: none` draws nothing at
    // all, so there is no box to measure — and a band "hidden" some other way
    // (opacity, a transparent colour) would still have one, which is the
    // difference this option is supposed to make.
    height: cs.height,
    background: cs.backgroundColor,
    off: document.documentElement.classList.contains('edi-hover-band-off'),
    declared: getComputedStyle(document.documentElement)
      .getPropertyValue('--hover-band-content').trim(),
  };
  block.classList.remove('edi-band-probe');
  style.remove();
  return out;
})()""" % BAND_SELECTOR_JS


def test_the_hover_band_is_a_settings_option_that_actually_turns_the_band_off(window):
    """Settings › Show the hover band, off, removes the band from the page and is remembered.

    Driven through the Settings checkbox's own setter (`change_page_preference`)
    rather than by writing the answer and reloading, because the chain this
    test is about is the whole one: the shell's settings store, the
    `preferenceChanged` event, the class and the pseudo-element.
    """
    window._web.page().runJavaScript(
        "window.ediSetContent(%s); true" % json.dumps("```python\nprint(1)\n```\n")
    )
    _wait(window, "(() => ({ c: document.querySelectorAll('.runnable-block').length }))()",
          lambda d: d.get("c") == 1, timeout=20)

    def toggle():
        window.app.change_page_preference("hoverBand", not window.preferences()["hoverBand"])

    def settle(enabled):
        """Wait for the page's class *and* the shell's store to agree on ``enabled``.

        The store is written first, then the page is told over the channel, so
        the class follows a moment later: a test that read the class
        immediately would race.
        """
        _wait(window, "(() => ({ off: document.documentElement"
                       ".classList.contains('edi-hover-band-off') }))()",
              lambda d: d.get("off") is (not enabled), timeout=10)
        if _pump_until(lambda: window.preferences()["hoverBand"] is enabled, timeout=10):
            return
        raise AssertionError(
            "the page asked for hoverBand=%s and the settings store never heard it"
            % enabled
        )

    try:
        on = _dump(window, BAND_OPTION_PROBE)
        assert not on.get("missing"), "no band rule or no banded block on the page"
        assert on["off"] is False, "a first run draws the band: %r" % on
        assert on["content"] == '""' and on["height"] != "auto", (
            "the band is drawn by default, so the pseudo-element exists: %r" % on)
        assert on["declared"] == "", (
            "--hover-band-content must be unset by default, so the band draws "
            "from var()'s own fallback: %r" % on)

        toggle()
        settle(False)
        off = _dump(window, BAND_OPTION_PROBE)
        assert off["declared"] == "none", (
            "the off class must resolve the band's content to none: %r" % off)
        assert off["content"] == "none", (
            "an off band must not be generated at all, rather than generated and "
            "hidden — the whole point of `content: none`: %r" % off)

        # Back on, and the band is the same band: same colour, same pseudo-element.
        toggle()
        settle(True)
        again = _dump(window, BAND_OPTION_PROBE)
        assert again["content"] == on["content"], (
            "the band must come back as itself, not as a different one: %r vs %r"
            % (again, on))
        assert again["background"] == on["background"], (again, on)
    finally:
        # The window is session-scoped and the probes above re-inject the band's
        # declarations, which resolve `var(--hover-band-content, …)` against the
        # live root — so a page left with the band off would leave every later
        # band's geometry measurements measuring nothing. The store is the
        # developer's own, so it goes back too.
        window.app.change_page_preference("hoverBand", True)
        window._web.page().runJavaScript(
            "document.documentElement.classList.remove('edi-hover-band-off'); true"
        )


# The persisted preferences, and the promise they are kept on. These answers used
# to live in the page's `localStorage`, which cannot survive a run of this app:
# `MainWindow` never creates a `QWebEngineProfile`, so the page runs on the
# default profile, which is off-the-record, and a packaged build showed it most
# plainly (`build-pyzip.sh` extracts to a fresh temp directory per run). The
# store is `backend/settings/preferences.py` — `QSettings`, beside the recent-files list —
# and the page's copy arrives *injected*, because zoom has to be applied before
# the editor's first paint and a bridge round trip cannot be waited on there.
PREFERENCES_PROBE = """(() => ({
  injected: window.ediPreferences || null,
  // Read back off the page rather than off the store, so this asserts the round
  // trip the app actually takes and not just the Python side of it.
  zoom: getComputedStyle(document.documentElement).getPropertyValue('--doc-zoom').trim(),
  bandOff: document.documentElement.classList.contains('edi-hover-band-off'),
  toolbarHidden: (document.querySelector('#toolbar') || {}).hidden === true,
}))()"""


def test_preferences_reach_the_page_before_its_own_bundle_runs(window):
    """The injected snapshot is on the page, whole, and already applied.

    Ordering is the claim: `window.ediPreferences` has to exist by the time the
    bundle executes, because `frontend/app/preferences.ts` reads it at module load and
    `init()` applies zoom synchronously right after. A snapshot that arrived a
    tick later would be a document painted at 100% and then resized under the
    reader.
    """
    seen = _dump(window, PREFERENCES_PROBE)
    assert seen["injected"] == {
        "zoomFactor": 1.0,
        "toolbarVisible": True,
        "hoverBand": True,
        "gitHistory": True,
    }, seen
    # And the page acted on it rather than merely holding it: 100% by default,
    # the toolbar row shown, the band drawn.
    assert seen["zoom"] == "1", seen
    assert seen["toolbarHidden"] is False, seen
    assert seen["bandOff"] is False, seen


def test_a_written_preference_is_what_the_next_window_would_inject(window):
    """A write reaches the store *and* the injection, which is a static string.

    `window.py`'s preferences script is built once and re-injected on every
    document creation, so it is a snapshot taken when this window booted. Left
    alone it would replay this launch's answers into any document created later
    in the same run — which is why `set_preference` rewrites its source.
    """
    try:
        window.set_preference("hoverBand", False)
        window.set_preference("zoomFactor", 1.5)
        assert window.preferences()["hoverBand"] is False
        assert window.preferences()["zoomFactor"] == 1.5
        # Read off the page's own collection: `insert` stored a copy, so the
        # window's script object is not what a reload runs.
        injected = window._web.page().scripts().find("edi-preferences")
        assert len(injected) == 1, injected
        source = injected[0].sourceCode()
        assert '"hoverBand": false' in source, source
        assert '"zoomFactor": 1.5' in source, source
    finally:
        # The window is session-scoped, and these are the developer's own
        # settings: put them back.
        window.set_preference("hoverBand", True)
        window.set_preference("zoomFactor", 1.0)


def test_an_unknown_preference_is_not_written(window):
    before = window.preferences()
    window.set_preference("somethingElse", "x")
    assert window.preferences() == before


def test_who_owns_each_edit_menu_key(window):
    """The shell's keys are real shortcuts; the document commands are not.

    The bug this exists for: a `\\t` in a `QAction` label gives the action **no**
    shortcut in PySide6, so `Ctrl+C` and `Ctrl+A` were labels and nothing else. The
    keys reached the webview, where there was no DOM selection to copy, and both did
    nothing — while clicking the same menu item worked, because clicking *triggers*
    the action regardless. Read off the actions, never off the labels: the label was
    never the evidence.
    """
    shell = {
        a.text(): a.shortcut().toString()
        for a in (*window.menus.file_menu.actions(), *window.menus.window_menu.actions(), *_app_actions(window))
    }
    for label, sequence in (("&New", "Ctrl+N"), ("New &Tab", "Ctrl+T"),
                            ("&Open…", "Ctrl+O"), ("&Save", "Ctrl+S"),
                            ("Save &As…", "Ctrl+Shift+S"), ("&Quit Edi", "Ctrl+Q"),
                            ("&Close Tab", "Ctrl+W"), ("&Settings…", "Ctrl+,"),
                            ("Copy File &Path", "Ctrl+Alt+Shift+C")):
        assert shell.get(label) == sequence, f"{label}: {shell.get(label)!r}"

    # The document commands are the page's, and must hold no shortcut that would
    # shadow it — including inside a CodeMirror buffer, where the page is the only
    # thing that knows what is selected. They are the Edit menu's actions that name
    # a page command; Settings sits at the end of Edit on Linux and Windows and is
    # the shell's own, so it keeps its real `Ctrl+,` (checked above).
    page_commands = [a for a in window.menus.edit_menu.actions() if isinstance(a.data(), str) and a.data()]
    assert len(page_commands) >= 10, [a.text() for a in page_commands]
    for action in page_commands:
        assert action.shortcut().isEmpty(), (
            f"{action.text()!r} holds {action.shortcut().toString()!r}, which would "
            "shadow the page's own handling")
    for action in window.menus.edit_menu.actions():
        assert "\t" not in action.text(), (
            f"{action.text()!r} advertises a key that does not work")


def test_a_move_rebases_only_references_that_name_something(window, tmp_path, monkeypatch):
    """Moving a draft next to the file it links keeps that link as written.

    `frontend/documents/relink.ts` rebases a relative reference so it names the same file from
    the new folder, but only where that file exists: a draft written for its
    destination links `block-modes.md` before it sits beside it. The page asks the
    shell (`pathsExist`); this is that whole route, through the real bridge.
    """
    assert _pump_until(lambda: window._bridge.frontend_ready, timeout=5)
    notes = tmp_path / "notes"
    docs = tmp_path / "docs"
    (notes / "img").mkdir(parents=True)
    docs.mkdir()
    (notes / "img" / "a.png").write_bytes(b"\x89PNG")
    (docs / "block-modes.md").write_text("# Block modes\n", encoding="utf-8")
    draft = notes / "draft.md"
    draft.write_text("See ![pic](img/a.png) and [modes](block-modes.md).\n", encoding="utf-8")
    moved = docs / "draft.md"

    window.open_files([str(draft)])
    _wait(window, "(() => ({ active: (document.querySelector('.tab.active .tab-title') || {}).textContent }))()",
          lambda d: d.get("active") == "draft.md", timeout=15)
    # The shell's Rename or Move prompt, answered as a reader typing the new path.
    monkeypatch.setattr(window.dialogs, "pick_rename_path",
                        lambda _old, callback=None, **_kw: callback(str(moved)))

    window._menu_command("rename")
    assert _pump_until(lambda: moved.exists() and not draft.exists(), timeout=15), "the move never happened"
    text = moved.read_text(encoding="utf-8")
    assert "![pic](../notes/img/a.png)" in text, text
    assert "[modes](block-modes.md)" in text, text
