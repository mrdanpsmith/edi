"""Tests for the native Qt shell: centered confirm dialog and close behavior.

One session-scoped window is used for the whole suite so QtWebEngine only
boots once.
"""

from __future__ import annotations

import pytest

pytestmark = [pytest.mark.window, pytest.mark.slow]

import sys
import base64
import json
from pathlib import Path

from PySide6.QtCore import QBuffer, QEvent, QIODevice, QItemSelectionModel, QPoint, QPointF, QSettings, QSize, QUrl, Qt
from PySide6.QtGui import QAction, QContextMenuEvent, QGuiApplication, QImage, QMouseEvent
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
from backend.shell.window import (
    DIST_DIR,
    MainWindow,
    _AppWebView,
    _is_main_index_file,
)

import pytest

from backend.tests.window.mermaid_render import (  # re-exported: the other test modules import these
    BOARD_DIALOG,
    CARDS_AND_BANDS,
    COLUMNS,
    COMPOSER_FIT,
    DELETE_PROMPT,
    DOC_SOURCE,
    EDIT_STATE,
    FLOW,
    KANBAN,
    KANBAN_BARE,
    KANBAN_CARD_SLOT,
    KANBAN_CHROME,
    KANBAN_COLUMN_SLOT,
    KANBAN_EMPTY,
    KANBAN_LONE,
    KANBAN_MENU,
    KANBAN_ONE,
    KANBAN_QUOTED,
    KANBAN_SLOTS,
    KANBAN_TRASH,
    LABEL_INVENTORY,
    LABEL_STATE,
    RASTER,
    SEQUENCE,
    SECTIONS,
    _cancel_board_dialog,
    _click_first_offered,
    _click_done,
    _answer_delete_prompt,
    _click_kanban_column_slot,
    _click_kanban_slot,
    _click_kanban_menu_item,
    _composer,
    _hover,
    _open_kanban_menu,
    _press_at_the_menu_seam,
    _click_label,
    _altclick_below_document,
    _dump,
    _enter_edit_mode,
    _open_board_dialog,
    _pointer_drag,
    _pointer_drag_to_the_trash,
    _pointer_drag_column,
    _resize_view,
    _press_enter,
    _press_key,
    _press_source,
    _pump_for,
    _pump_until,
    _render,
    _set_document,
    _set_scheme,
    _settle,
    _type,
    _type_and_confirm,
    _wait,
    _wait_baked,
    _wait_text,
    _zoom,
)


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


def _run_prompt(window, timeout=5):
    """The shell's run prompt, once it is open (`backend/running/run_dialog.py`)."""
    from backend.running.run_dialog import RUN_DIALOG_NAME, RunCodeDialog

    found = {}

    def opened():
        # An answered prompt lingers until its deleteLater runs: take the open one.
        for dialog in window.findChildren(RunCodeDialog, RUN_DIALOG_NAME):
            if dialog.isVisible():
                found["dialog"] = dialog
        return "dialog" in found

    assert _pump_until(opened, timeout=timeout), "run prompt never opened"
    return found["dialog"]


def test_runnable_code_block_result_cell_shows_output(visible, qtbot):
    import json as _json

    window = visible
    window._bridge.approvals.forget()
    result = {}

    def js(code, cb):
        window._web.page().runJavaScript(code, cb or (lambda _v: None))

    md = (
        "```\n"
        "#!/usr/bin/env python3\n"
        'print("Hello, World!")\n'
        "```"
    )
    js("window.ediSetContent(" + _json.dumps(md) + "); true", None)
    _settle(window)

    button = {"clicked": False, "click": None}

    def run_button_clicked():
        if not button["clicked"]:
            button["clicked"] = True
            def done(v):
                button["click"] = v
            js(
                "(function(){var b=document.querySelector('.exec-run');"
                "if(!b) return 'NOBTN'; b.click(); return 'CLICKED';})()",
                done,
            )
        return button["click"] is not None

    assert _pump_until(run_button_clicked, timeout=5), "Run button not rendered"
    assert button["click"] == "CLICKED"

    # The shell asks first, showing what would run, with Cancel the default.
    prompt = _run_prompt(window)
    assert prompt.code.toPlainText() == 'print("Hello, World!")'
    assert "python3" in prompt.findChildren(QLabel)[0].text()
    assert prompt.cancel_button.isDefault()
    prompt.run_button.click()

    # Output appears incrementally while the run is in flight: the run streams
    # stdout live (as it is read, via a pty), so the cell fills up before the
    # process exits. Wait for the run to finish (Run returns to its idle state)
    # so the final trimmed result is what we assert against.
    def run_finished():
        def done(v):
            result["done"] = v
        js(
            "(document.querySelector('.exec-run')||{}).getAttribute('aria-label')||''",
            done,
        )
        return result.get("done") == "Run"

    assert _pump_until(run_finished, timeout=20), "run never completed"

    def read_output():
        def done(v):
            result["out"] = v
        js(
            "(document.querySelector('.exec-output')||{}).textContent||''",
            done,
        )
        return result.get("out") not in (None, "")

    assert _pump_until(read_output, timeout=20), "output cell never populated"
    assert result["out"] == "Hello, World!"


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


# --- Right-click on a link (frontend/editor/editor.ts, frontend/app/main.ts) ---------------------------


@pytest.mark.parametrize("shebang", ["#!/usr/bin/env python3", "#!/bin/sh"])
def test_copying_run_output_from_the_context_menu_keeps_the_view_and_the_selection(visible, shebang):
    """A real drag across a run's output, a real right-click, and Copy.

    The output is selected by the browser, not the editor, whose own selection
    stays near the top of the document. Picking an item used to hand focus back
    to the editor, which wrote that selection into the page: the reader's
    selection went, and QtWebEngine scrolled to the editor's caret, the top of
    the document. Chromium alone does not scroll there, so this is the test of it.
    Both renderers: CodeMirror (a grammar) and the plain `<pre>`.
    """
    from PySide6.QtTest import QTest

    window = visible
    window._bridge.approvals.forget()
    filler = "\n\n".join(f"paragraph {i}" for i in range(60))
    source = (
        "print('first output line'); print('second output line')"
        if "python" in shebang
        else "echo first output line; echo second output line"
    )
    _set_document(window, f"# Copy\n\n{filler}\n\n```\n{shebang}\n{source}\n```\n\nbelow\n", "Copy")
    # Each probe answers with something: `_dump` waits for a non-empty object.
    _dump(window, "(() => { document.querySelector('.exec-run').click(); return { clicked: true }; })()")
    _run_prompt(window).run_button.click()

    def output_text():
        return _dump(window, "(() => ({ t: (document.querySelector('.exec-output') || {}).textContent || '' }))()")["t"]

    assert _pump_until(lambda: "second" in output_text(), timeout=20), output_text()

    # The editor has focus, its caret at the top; the reader scrolls to the output.
    window._web.setFocus()
    _dump(window, "(() => { document.querySelector('.ProseMirror').focus(); return { focused: true } })()")
    _settle(window)
    _dump(window, "(() => { document.querySelector('.exec-output').scrollIntoView({ block: 'center' });"
                  " return { scrolled: true } })()")
    _settle(window)

    lines = _dump(
        window,
        """(() => { const l = document.querySelectorAll('.exec-output .term-line');
          const a = l[0].getBoundingClientRect(), b = l[1].getBoundingClientRect();
          return { ax: a.left + 50, ay: a.top + a.height / 2, bx: b.left + 60, by: b.top + b.height / 2 } })()""",
    )
    proxy = window._web.focusProxy()
    start = QPoint(int(lines["ax"]), int(lines["ay"]))
    end = QPoint(int(lines["bx"]), int(lines["by"]))
    QTest.mousePress(proxy, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
    for step in range(1, 11):
        QTest.mouseMove(proxy, QPoint(start.x() + (end.x() - start.x()) * step // 10,
                                      start.y() + (end.y() - start.y()) * step // 10))
    QTest.mouseRelease(proxy, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end)
    _settle(window)

    def view():
        return _dump(
            window,
            "(() => ({ top: document.querySelector('#editor-container').scrollTop,"
            " selected: document.getSelection().toString() }))()",
        )

    before = view()
    assert before["selected"] == "utput line\nsecond o", before
    assert before["top"] > 0, before

    point = QPoint(int(lines["ax"]) + 20, int(lines["ay"]))
    QTest.mousePress(proxy, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, point)
    QTest.mouseRelease(proxy, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, point)
    _settle(window)
    copy = _dump(
        window,
        """(() => { const item = [...document.querySelectorAll('.edi-context-menu button')]
            .find((b) => b.textContent.trim() === 'Copy');
          const r = item ? item.getBoundingClientRect() : null;
          return r ? { x: r.left + 10, y: r.top + r.height / 2 } : { missing: true } })()""",
    )
    assert not copy.get("missing"), "the context menu offered no Copy"
    QGuiApplication.clipboard().clear()
    at = QPoint(int(copy["x"]), int(copy["y"]))
    QTest.mousePress(proxy, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
    QTest.mouseRelease(proxy, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)

    assert _pump_until(lambda: QGuiApplication.clipboard().text() == "utput line\nsecond o", timeout=5), (
        QGuiApplication.clipboard().text()
    )
    # The focus handler's selection write is a timer of its own; let it run.
    _settle(window)
    assert view() == before

    # Leave the window as it was found: the scroller snapping back to the top
    # under the next test's document is a `scroll`, which closes an open menu.
    _dump(window, "(() => { document.querySelector('#editor-container').scrollTop = 0;"
                  " document.getSelection().removeAllRanges(); return { reset: true } })()")
    _settle(window)


def test_right_click_edits_a_link_and_never_opens_it(window, monkeypatch):
    """A real right-click on a link offers to edit it, and does not follow it.

    ProseMirror hands *every* button's click to its `handleClick` prop -- its
    mouse-down handler picks the single-click path with no button test, and only
    the selection branch below it filters on button 0 -- so a right-click used
    to open the link as well as raise the context menu. The plugin turns the
    right button away itself, and the menu edits the link in place.

    The link points off the machine, so "open" is observable at the bridge:
    ``open_external_url`` is what would launch a browser, and it is replaced
    with a recorder that does nothing.
    """
    opened = []
    monkeypatch.setattr(window, "open_external_url", lambda url: opened.append(url))

    md = "See [the site](https://example.com/) now"
    window._web.page().runJavaScript(f"window.ediSetContent({json.dumps(md)}); true")

    # The buttons are pressed in the browser's own order, so the menu is raised
    # by the contextmenu event and the release still runs ProseMirror's click
    # path -- the one that used to open the link.
    state = _wait(
        window,
        "(() => { const a = document.querySelector('#editor-container a[href]');"
        " if (!a) return { found: false };"
        " const r = a.getBoundingClientRect();"
        " const at = { x: r.left + r.width / 2, y: r.top + r.height / 2 };"
        " const ev = (type) => new MouseEvent(type, { bubbles: true,"
        "   cancelable: true, composed: true, view: window, clientX: at.x,"
        "   clientY: at.y, button: 2, buttons: 2 });"
        " ['mousedown', 'contextmenu', 'mouseup'].forEach((type) =>"
        "   a.dispatchEvent(ev(type)));"
        " return { found: true, menu: [...document.querySelectorAll('.edi-menu-item')]"
        "   .map((b) => b.textContent) }; })()",
        lambda d: d.get("found") and "Edit link…" in (d.get("menu") or []),
        timeout=10,
    )
    assert "Edit link…" in state["menu"], state
    assert opened == [], "a right-click opened the link"

    # Confirming the edit dialog rewrites the href, in one undoable step.
    def open_and_update():
        return _dump(
            window,
            "(() => { const item = [...document.querySelectorAll('.edi-menu-item')]"
            "   .find((b) => b.textContent === 'Edit link…'); if (!item) return { missing: true };"
            " item.click();"
            " const box = document.querySelector('.edi-dialog');"
            " if (!box) return { opened: false };"
            " const title = box.querySelector('.edi-dialog-title').textContent;"
            " const url = box.querySelector('.edi-dialog-input');"
            " const was = url.value;"
            " url.value = 'https://example.org/edited';"
            " box.querySelector('.toolbar-primary').click();"
            " return { opened: true, title, was }; })()",
        )

    dialog = open_and_update()
    assert dialog.get("opened"), dialog
    assert dialog["title"] == "Edit link"
    assert dialog["was"] == "https://example.com/", dialog

    edited = _wait(
        window,
        "(() => { const doc = document.querySelector('.ProseMirror').pmViewDesc.node;"
        " const out = []; doc.descendants((n) => { if (!n.isText) return;"
        "   for (const m of n.marks) if (m.type.name === 'link') out.push(m.attrs.href); });"
        " return { hrefs: out }; })()",
        lambda d: d.get("hrefs") == ["https://example.org/edited"],
        timeout=5,
    )
    assert edited["hrefs"] == ["https://example.org/edited"], edited
    assert opened == [], "editing the link opened it"


# --- Mermaid visual editing (frontend/mermaid/edit.ts) ---------------------------------
# These stay in this module on purpose: they render in the session window above,
# after every other test has run. A module of their own would need a second
# MainWindow -- another WebEngine page -- and the real-engine template sweep
# already takes two, which is all a small container can bring up.


def test_visual_edit_mode_and_label_commit(window):
    _render(window, FLOW)
    assert _dump(window, EDIT_STATE)["marked"] == 0, "the preview is not read-only"

    _enter_edit_mode(window)
    state = _dump(window, EDIT_STATE)
    assert state["editing"], "the block did not get the editing class"
    assert state["marked"] >= 3, state  # Alpha, Beta and the Yes edge label
    assert state["button"] == "Done", state

    assert _click_label(window, "Alpha") == "Alpha"
    _type_and_confirm(window, "Renamed")
    # The bug this pins: the source was patched but the SVG kept the old
    # glyphs, because the node view skipped the re-render.
    texts = _wait_text(window, ["Renamed"])
    assert "Alpha" not in texts, texts
    assert not _dump(
        window,
        "(() => ({ notice: !!document.querySelector('.mermaid-edit-notice'),"
        " error: !!document.querySelector('.mermaid-error') }))()",
    )["notice"]


def _drawn(cards):
    """A column's own cards, without the slot the board is drawn with.

    The board is drawn with somewhere to add a card in every column, so a column
    reports one more card than it holds. A place to add is not a card.
    """
    return [card for card in cards if card != KANBAN_CARD_SLOT]


def _board(cols):
    """The board's own columns, in board order, as a read of a whole sequence.

    ``COLUMNS`` reads the cards mermaid drew, in the order it drew them, and every
    column is drawn with a card slot -- so a column reports a card it does not
    hold, and the column at the end of the board is a place rather than a column
    of the document at all. ``_drawn`` takes the first of those away and this
    takes the second, by position rather than by emptiness: a real column that
    happens to be empty keeps its place in the read.
    """
    return [_drawn(cards) for cards in list(cols.values())[:-1]]


def test_kanban_label_edit_and_card_drag(window):
    _render(window, KANBAN)
    _enter_edit_mode(window)

    # Chromium makes SVG nodes natively draggable, and its own drag swallows
    # the pointer stream: the card would snap back and nothing would happen.
    assert _dump(
        window,
        "(() => { const c = document.querySelector('.mermaid .items > g.node');"
        " const e = new Event('dragstart', { bubbles: true, cancelable: true });"
        " c.dispatchEvent(e); return { prevented: e.defaultPrevented }; })()",
    )["prevented"], "a native drag would swallow the pointer stream"

    assert _click_label(window, "One") == "One"
    _type_and_confirm(window, "Renamed")
    _wait_text(window, ["Renamed"])

    mid = _pointer_drag(window, card=0, section=1)["mid"]
    # The card under the pointer is the card itself: no clone, and it is the
    # real node that moved (and paints last, so it is on top of the board).
    assert mid["clone"] is False
    assert mid["lifted"] is True
    assert mid["last"] is True
    cols = _wait(
        window,
        COLUMNS,
        lambda d: any("Renamed" in cards for cards in d["cols"].values()),
        timeout=15,
    )["cols"]
    # Mermaid lays a column's cards out side by side, so the renamed card is the
    # right-hand one now: the drag crossed into the second column. The drawn slot
    # every column is drawn with is a place rather than content, so it is not in
    # the comparison.
    board = _board(cols)
    assert sorted(board, key=len)[0] == ["Two"], cols
    assert ["Renamed", "Three"] in [sorted(c) for c in board], cols


def test_kanban_drag_shows_the_slot_before_the_release(window):
    """A drag has to say where the card will land, not only where it is.

    Inside one column the slot changes with no change in what is highlighted,
    so the line in the gap is the only thing that can answer it — and the card
    the pointer carries has to be the real one, or the board shows two of it.
    """
    _render(window, KANBAN)
    _enter_edit_mode(window)
    # The board is drawn with a slot at the foot of every column and one more
    # column at the end, so there is a place to add without any chrome at all.
    slots = _wait(
        window,
        KANBAN_SLOTS,
        lambda d: len(d["cards"]) == 3 and d["column"] is not None,
        timeout=15,
    )
    bands = _wait(
        window,
        KANBAN_CHROME,
        lambda d: len(d["bands"]) == 3 and all(b["box"] for b in d["bands"]),
        timeout=15,
    )["bands"]
    band = bands[0]["box"]

    # Card 0 down its own column, to the last slot: the drop index changes, the
    # highlighted column does not.
    drag = _pointer_drag(window, card=0, section=0, aim="last")
    mid = drag["mid"]
    assert mid["clone"] is False, "the drag drew a second copy of the card"
    assert mid["lifted"] is True
    # The card under the pointer is the one that moved, by the pointer's own
    # distance: neither twice as far, nor stuck, nor a copy that lags behind.
    travel = mid["travel"]
    assert abs(travel["dx"] - travel["px"]) <= 1.0, mid
    assert abs(travel["dy"] - travel["py"]) <= 1.0, mid
    # It is painted there too, and on top of the board it is passing over — the
    # svg paints in document order, so a card that stayed in its slot would be
    # drawn under its neighbours however well it followed the pointer.
    assert mid["atPointer"] is True, mid
    assert mid["target"] is True
    # Mermaid's svg clips and the preview scrolls, so a card that travelled off
    # the board would be cut off without the drag switching both off.
    assert mid["unclipped"] is True
    assert mid["scrolled"] is False
    # The line is in the target column, spanning it, and in the last slot — which
    # is where the release is about to act. It overhangs the column a little on
    # each side so it still shows either side of the card covering it.
    line = mid["line"]
    assert line is not None and line["shown"] is True, mid
    assert line["x"] >= band["left"] - 6, mid
    assert 0 < line["w"] <= band["right"] - band["left"] + 12, mid
    assert line["y"] > (band["top"] + band["bottom"]) / 2, mid
    # The line is an svg child ahead of the cards, so it is painted over the
    # column's own background and under every card — the dragged one included,
    # which is what reads as "this card is over the gap".
    assert mid["lineUnder"] is True, mid
    assert "line" in mid["overLine"], mid
    # The slots the drag was aimed between are still the board's own, afterwards.
    assert _wait(
        window, KANBAN_SLOTS, lambda d: len(d["cards"]) == 3, timeout=15
    )["cards"], slots

    cols = _wait(
        window,
        COLUMNS,
        lambda d: ["Two", "One"] in [_drawn(cards) for cards in d["cols"].values()],
        timeout=15,
    )["cols"]
    # The card went to the bottom of its own column, the gap the line was in.
    assert ["Two", "One"] in [_drawn(cards) for cards in cols.values()], cols


def test_kanban_drop_line_stays_above_the_drawn_slot(window):
    """The line says where the card lands, and a slot is not a place below it.

    The foot of every column is drawn as a "+ Add a card" slot, so it is where
    the bottom of a column *looks* like it is -- which is exactly where a user
    drags to put a card last. There is no gap under it, because the slot is
    where the next card goes and stays the last thing drawn: the card lands
    above it. So the line has to be drawn in that gap, or it promises a place
    the release does not act on.

    Real browser only: the slot's drawn box, the gap heights and the line's
    position in the drawing are mermaid's own layout.
    """
    _render(window, KANBAN)
    _enter_edit_mode(window)
    _wait(window, KANBAN_CHROME, lambda d: len(d["bands"]) == 3, timeout=15)

    # Card 0 dragged to the foot of its own column, aimed at the lower half of
    # the drawn slot -- past the slot's middle, where a slot-as-a-card would
    # have been counted as something above the pointer.
    mid = _pointer_drag(window, card=0, section=0, aim="slot")["mid"]
    slot = mid["slot"]
    line = mid["line"]
    assert slot is not None and line is not None and line["shown"] is True, mid
    # The gap the card actually fills is the one above the slot.
    assert line["y"] < slot["top"], (
        f"the line is at {line['y']:.1f}, over the slot at {slot['top']:.1f}"
        f"-{slot['bottom']:.1f}: it offers a place below it, which does not exist: {mid}"
    )

    # And the release lands the card above the slot, in the gap the line was in.
    cols = _wait(
        window,
        COLUMNS,
        lambda d: ["Two", "One"] in [_drawn(cards) for cards in d["cols"].values()],
        timeout=15,
    )["cols"]
    drawn = _board(cols)
    assert ["Two", "One"] in drawn, cols
    # The slot is still the last thing in the column it belongs to.
    assert all(cards[-1] == "+ Add a card" for cards in cols.values()), cols


def test_kanban_column_drag_reorders_the_board(window):
    """A column is a thing you can pick up, and a drag has to say where it lands.

    The mirror of the card drag: a card drops into a slot inside a list, so its
    line is a short bar in a band, while a list drops into a *gap* between two
    lists, so its line is a full-height vertical rule. Either way the list that
    moves is the real one — frame and cards together, since mermaid draws those in
    two separate sibling lists and only the frame is under the pointer.
    """
    _render(window, KANBAN)
    _enter_edit_mode(window)
    _wait(window, KANBAN_SLOTS, lambda d: len(d["cards"]) == 3, timeout=15)

    drag = _pointer_drag_column(window, column=0, slot=1)
    mid = drag["mid"]
    assert mid["clone"] is False, "the drag drew a second copy of the column"
    assert mid["lifted"] is True, mid
    assert mid["cardsLifted"] is True, "the cards did not travel with their column"
    # Everything held moved by the pointer's own distance: neither twice as far
    # for the cards, nor stuck, nor a copy that lags behind.
    travel = mid["travel"]
    assert abs(travel["dx"] - travel["px"]) <= 1.0, mid
    assert abs(travel["dy"] - travel["py"]) <= 1.0, mid
    assert all(abs(m["dx"] - travel["dx"]) <= 1.0 for m in mid["cardMoved"]), mid
    assert all(abs(m["dy"] - travel["dy"]) <= 1.0 for m in mid["cardMoved"]), mid
    # Painted on top of what it is passing over. The board is two sibling lists --
    # the frames in `.sections`, the cards in `.items`, the frames first -- and the
    # svg paints in document order, so every card is drawn over every frame: a
    # frame left in `.sections` is over the other frames and under every card on
    # the board. A column is not one element, so it is held in a group of its own,
    # appended last, frame first and then the cards it carries.
    assert mid["heldInGroup"] is True, mid
    # This column is released past the last one, over the column the board is
    # drawn with at its end. That column holds nothing of the document and paints
    # no card — its card slot is the bin, and the bin is only there while a card
    # is in the air — so the frame is what is under the held column, and what
    # answers there is the group and not the frame. The drag that is over other
    # columns' *cards* is `test_..._paints_over`.
    fronted = mid["fronted"]
    assert fronted is not None, mid
    assert fronted["under"] == KANBAN_COLUMN_SLOT, fronted
    assert fronted["held"] is True, fronted
    # A list that travels off the board is clipped by the svg and the scrolling
    # preview, exactly as a card is.
    assert mid["unclipped"] is True, mid

    # The line is a full-height vertical rule, in the gap the release will fill.
    line = mid["line"]
    assert line is not None and line["shown"] is True, mid
    assert line["w"] <= 8, mid
    assert line["h"] > mid["sr"]["h"] * 0.5, mid
    band = mid["sr"]
    assert line["x"] > band["x"] + band["w"], mid
    # The line is an svg child ahead of the *frames* and behind everything else,
    # so the column it is previewing is not drawn across by its own rule — a rule
    # the column is next to is one the column does not hide.
    assert mid["lineUnder"] is True, mid
    assert "line" in mid["overLine"], mid
    # And the held column is the size it was drawn at: a `scale` on the lift would
    # grow the frame about its own origin (where an svg transform scales) and push
    # the cards out through the bottom of it.
    assert mid["rigid"] is True, mid

    # `COLUMNS` is keyed by the band's x, so the dict is the board's order: a
    # column drag has to be read as the whole sequence, not as one column's cards.
    cols = _wait(
        window,
        COLUMNS,
        lambda d: _board(d["cols"]) == [["Three"], ["One", "Two"]],
        timeout=15,
    )["cols"]
    # Todo took its two cards along, whole, as one source patch — and it is one
    # undo away, because it is one setNodeMarkup. The column the board is drawn
    # with holds no cards, so it is not in the reading.
    assert _board(cols) == [["Three"], ["One", "Two"]], cols


# The board the two paint-order bugs were reported on: a last column with nothing
# in it, so the only thing standing in it is the drawn card slot.
KANBAN_TRAILING_EMPTY = (
    "kanban\n"
    "  col1[Todo]\n"
    "  col2[Specified]\n"
    "    [STDIN support for code blocks]\n"
    "  col3[Doing]\n"
    "    [Kanban editor]\n"
    "  col4[Done]"
)


def test_kanban_column_line_stays_left_of_the_drawn_column_slot(window):
    """The rule says where the column lands, and the drawn column is not a place
    after it.

    The end of the board is drawn as a "+ Add a column" column, so it is where
    the right-hand end of the board *looks* like it is -- which is where a user
    drags to put a column last. There is no gap beyond it, because the slot is
    where the next column goes and stays the last thing drawn: the column lands
    before it. So the rule has to be drawn in that gap, or it promises a place
    the release does not act on.

    Real browser only: the slot's drawn box, the gap widths and the rule's
    position in the drawing are mermaid's own layout.
    """
    _render(window, KANBAN)
    _enter_edit_mode(window)
    _wait(window, KANBAN_SLOTS, lambda d: len(d["cards"]) == 3, timeout=15)

    # Column 0 dragged to the right of the board, aimed at the drawn column's
    # right portion -- past its middle, where a slot-as-a-column would have been
    # counted as something left of the pointer.
    mid = _pointer_drag_column(window, column=0, slot="slot")["mid"]
    slot = mid["slot"]
    line = mid["line"]
    assert slot is not None and line is not None and line["shown"] is True, mid
    # The gap the column actually fills is the one before the slot.
    assert line["x"] < slot["left"], (
        f"the rule is at {line['x']:.1f}, over the drawn column at "
        f"{slot['left']:.1f}-{slot['right']:.1f}: it offers a place after it,"
        f" which does not exist: {mid}"
    )

    # And the release lands the column before the drawn one, in the gap the rule
    # was in: Todo took its two cards to the end, and the board is read as a
    # whole sequence. The drawn column holds no cards, so it is not in the read.
    cols = _wait(
        window,
        COLUMNS,
        lambda d: _board(d["cols"]) == [["Three"], ["One", "Two"]],
        timeout=15,
    )["cols"]
    assert _board(cols) == [["Three"], ["One", "Two"]], cols


def test_kanban_column_drag_paints_over_the_cards_it_passes(window):
    """A column in flight is *on top* of the board it is passing over.

    The board is drawn as two sibling lists — the frames in `.sections`, the cards
    in `.items`, the frames first — and svg paints in document order, so a frame
    re-appended to the end of `.sections` is over the other frames and still under
    every card in `.items`. Two things were wrong with that, and both were read as
    one: a neighbouring column's cards lay *across* the column being dragged, and a
    column passing over a neighbour's cards looked like it had picked them up —
    which is how an empty `Done` at the end of a board came to look like it was
    carrying `Specified`'s card with it. The lift is a group of its own for exactly
    this, and this asks the rendering which of the two is on top rather than asking
    the DOM where things are: with a group the answer is the held column, without
    one the answer is the neighbour's card.
    """
    _render(window, KANBAN_TRAILING_EMPTY)
    _enter_edit_mode(window)
    _wait(window, KANBAN_SLOTS, lambda d: len(d["cards"]) == 5, timeout=15)

    # The empty trailing column, dragged left over `Specified` and its card.
    mid = _pointer_drag_column(window, column=3, slot=1)["mid"]
    assert mid["lifted"] is True, mid
    # The group is this column and nothing else: its frame, and the drawn slot
    # that is all it holds. A card the model does not place in this column is not
    # in the group, however near it the pointer is.
    assert mid["heldInGroup"] is True, mid
    assert mid["cardsLifted"] is True, mid
    fronted = mid["fronted"]
    assert fronted is not None, mid
    assert fronted["under"] == "STDIN support for code blocks", fronted
    # The question, asked of the page: over the neighbour's card, what is on top?
    # A held card is `pointer-events: none` so the drop is read off the pointer,
    # and the helper lifts that for the sample and puts it straight back — so this
    # is the paint order and not the hit-test order.
    assert fronted["held"] is True, fronted
    # And the drop is the real thing: `Done` is now the second column, with
    # everything still where the board had it.
    assert _wait(
        window,
        LABEL_STATE,
        lambda d: d.get("source", "").index("col4[Done]") < d.get("source", "").index("col2[Specified]")
        if d.get("source")
        else False,
        timeout=15,
    )["source"] == (
        "kanban\n"
        "  col1[Todo]\n"
        "  col4[Done]\n"
        "  col2[Specified]\n"
        "    [STDIN support for code blocks]\n"
        "  col3[Doing]\n"
        "    [Kanban editor]"
    )


def _slot_sits_in_its_band(slot, band):
    """A card slot is drawn *in* its own column, at the foot of it.

    So this is one reading rather than a placement to keep: the board is drawn
    with somewhere to add a card, and mermaid draws that somewhere inside the
    band whose column it belongs to.
    """
    return (
        band["box"]["left"] - 1 <= slot["box"]["left"]
        and slot["box"]["right"] <= band["box"]["right"] + 1
        and slot["box"]["bottom"] <= band["box"]["bottom"] + 1
    )


def _slots_in_their_bands(board, slots):
    """Every card slot in the band of the column it belongs to, in board order.

    The one thing a stale drawing would break, and the only thing worth
    asserting: which column each place to add a card is standing in. Where the
    board sits on screen is its business, not the test's. The board is drawn with
    one band more than it has columns — the one the next column goes in — so the
    last band is not a column with a slot in it.
    """
    bands = board["bands"][: len(slots["cards"])]
    if len(bands) != len(slots["cards"]):
        return False
    return all(
        _slot_sits_in_its_band(slot, band) for slot, band in zip(slots["cards"], bands)
    )


def _column_slot_past_the_board(board, slots):
    """The drawn column standing past the last real one, where a new one goes."""
    column = slots["column"]
    last = board["bands"][-1]
    return (
        column is not None
        and abs(column["box"]["left"] - last["box"]["left"]) <= 1.0
        and abs(column["box"]["right"] - last["box"]["right"]) <= 1.0
    )


# A title and a column name with nowhere in them to break: one run of letters
# with no space in it, which is what an identifier, a URL or an acronym pasted
# into a board actually looks like.
UNBREAKABLE = "VERY LONG TEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEXT"


def test_unbreakable_kanban_titles_stay_inside_their_cards(window):
    """A card is a fixed width, so its title has to wrap inside it.

    Real browser only, and layout only: jsdom computes no boxes at all. Mermaid
    measures a label with ``white-space: break-spaces`` — it breaks at whitespace
    and nowhere else — and a run with no whitespace in it is therefore measured
    as one line several times the card's width. A board's card width is fixed by
    ``kanban.sectionWidth``, so nothing downstream can absorb that: the card is
    drawn at the width it was told to be and the title paints outside it, over
    the columns next door.

    The rule that lets a label break has to be in the stylesheet mermaid
    measures with (``themeCSS``), not in ours: applied after the render it puts
    the text inside the card and leaves the card the height of the *un*-wrapped
    text, so the last line sticks out of the bottom instead.
    """
    _render(window, "kanban\n  %s\n    id1[%s]\n    id2[Second]\n  Doing\n    id3[Short]"
            % (UNBREAKABLE, UNBREAKABLE))

    board = _dump(
        window,
        """(() => {
          // A label is a `foreignObject` with text in it; the empty ones mermaid
          // draws alongside it (a card's spacer and assignee, a section's spare)
          // are what the first test in the file calls "the empty labels".
          const labelOf = (scope) => [...scope.querySelectorAll('foreignObject')]
            .find(fo => (fo.textContent || '').trim().length > 0);
          const cards = [];
          for (const card of document.querySelectorAll('.mermaid .items > g.node')) {
            const fo = labelOf(card);
            if (!fo) continue;
            const frame = card.querySelector('rect').getBoundingClientRect();
            const box = fo.getBoundingClientRect();
            cards.push({
              text: fo.textContent.trim().slice(0, 10),
              insideWidth: box.left >= frame.left - 1 && box.right <= frame.right + 1,
              insideHeight: box.top >= frame.top - 1 && box.bottom <= frame.bottom + 1,
              overflow: Math.round(Math.max(0, box.right - frame.right)),
            });
          }
          const band = document.querySelector('.mermaid .sections > g');
          const b = band ? band.querySelector('rect').getBoundingClientRect() : null;
          const bandLabel = band ? labelOf(band) : null;
          const bandBox = bandLabel ? bandLabel.getBoundingClientRect() : null;
          const lowest = [...document.querySelectorAll('.mermaid .items > g.node')]
            .map(c => c.getBoundingClientRect().bottom).reduce((a, x) => Math.max(a, x), 0);
          return {
            cards,
            band: b ? {
              bottom: Math.round(b.bottom),
              lowest: Math.round(lowest),
              insideWidth: bandBox ? bandBox.left >= b.left - 1 && bandBox.right <= b.right + 1 : false,
              label: bandBox ? bandLabel.textContent.trim().slice(0, 10) : '',
            } : null,
          };
        })()""",
    )
    assert board["cards"], board

    long_card, short_card = board["cards"][0], board["cards"][1]
    assert long_card["text"] == "VERY LONG ", long_card
    assert long_card["insideWidth"] is True, long_card
    assert long_card["overflow"] == 0, long_card
    # And the card is tall enough for the wrapped title, which is the half a
    # post-render rule cannot do: mermaid only knows the height if it measured
    # the wrapped label, and the next card down sits below that.
    assert long_card["insideHeight"] is True, long_card
    assert short_card["insideWidth"] and short_card["insideHeight"], short_card
    # The column's own name is a label too, and the band around it is just as
    # fixed a width as a card is.
    assert board["band"]["label"] == "VERY LONG ", board["band"]
    assert board["band"]["insideWidth"] is True, board["band"]
    # Nothing is left hanging below the board it is in.
    assert board["band"]["lowest"] <= board["band"]["bottom"] + 1, board["band"]


def test_kanban_card_editor_grows_with_its_text_and_only_with_it(window):
    """A composer stands in for a card, so it has to be the card's size.

    Real browser only: the whole of this is layout, and jsdom computes none of
    it. The card is stretched to the title -- its own height plus the card's
    padding -- and *that* is the whole of what a title may do to it. The field's
    floor used to be read back off the very card the field was stretching, so the
    two fed each other and the card grew by a line for every character typed: a
    sentence left a composer taller than the board it was standing on.
    """
    title = (
        "A title long enough that mermaid has to wrap it across several lines "
        "of the card it is drawn in"
    )

    def measure():
        return _dump(
            window,
            """(() => {
              const card = document.querySelector('.mermaid .items > g.node.mermaid-node-editing');
              const input = document.querySelector('.mermaid-edit-input');
              if (!card || !input) return { missing: true };
              const height = Number(card.querySelector('rect').getAttribute('height'));
              return {
                card: height,
                field: Math.round(input.getBoundingClientRect().height),
                text: input.value.length,
              };
            })()""",
        )

    def settled():
        # Wait for the two to *agree*, not for the card to merely exist. `h > 0` is
        # true the instant the field opens, so it waited for nothing and left this
        # to whichever of the two the renderer got to first — which is why the same
        # numbers failed about one run in twelve.
        _wait(
            window,
            """(() => {
              const card = document.querySelector('.mermaid .items > g.node.mermaid-node-editing');
              const input = document.querySelector('.mermaid-edit-input');
              if (!card || !input) return { h: 0, agree: false };
              const h = Number(card.querySelector('rect').getAttribute('height'));
              const f = input.getBoundingClientRect().height;
              return { h, agree: input.style.height !== 'auto' && h > 0 && h <= f + 9 };
            })()""",
            lambda d: d["agree"],
        )

    _render(window, KANBAN)
    _enter_edit_mode(window)

    # The whole title at once: the height it actually needs.
    _click_kanban_slot(window, 0)
    drawn = measure()["card"]
    _type_into(window, title)
    settled()
    whole = measure()
    assert not whole.get("missing"), whole
    # The card ends up the composer's content plus the card's own 8px of padding,
    # so it is taller than the slot it replaces and no taller than that.
    assert whole["card"] > drawn, (whole, drawn)
    assert whole["card"] <= whole["field"] + 8 + 1, whole

    # The same title, arriving in pieces rather than at once. Feeding each other,
    # each chunk would leave the card a line taller than the one before it, so the
    # two would not agree on a height the text has already settled at.
    _type_and_confirm(window, "One")
    _click_kanban_slot(window, 0)
    for chunk in (title[:20], title[:60], title[:100], title):
        _type_into(window, chunk)
    settled()
    piecemeal = measure()
    assert piecemeal["text"] == len(title), piecemeal
    assert piecemeal["card"] == pytest.approx(whole["card"], abs=1.0), (piecemeal, whole)

    # Confirm what is in the field, which `_type_and_confirm` cannot do: it sets
    # the value before pressing Enter, and the value is the thing under test.
    _press_key(window, "Enter")
    _wait(
        window,
        "(() => ({ gone: !document.querySelector('.mermaid-edit-input') }))()",
        lambda d: d["gone"],
    )
    assert _wait_text(window, [title]), "the title did not reach the source"


def _type_into(win, value):
    """Fill the open field with ``value`` and let the editor react to it."""
    _dump(
        win,
        """(() => {
          const input = document.querySelector('.mermaid-edit-input');
          if (!input) return { missing: true };
          input.value = %s;
          input.dispatchEvent(new Event('input', { bubbles: true }));
          return { ok: true };
        })()"""
        % json.dumps(value),
    )
    return value


def test_kanban_drawn_slot_creates_a_card(window):
    """The place a card is added is drawn in the board, and it adds one there.

    Real browser only, because the whole feature is the drawing: a card slot in
    every column and a column at the end of the board, both put in the source
    only for as long as the board is being edited, and a commit that strips them.
    """
    _render(window, KANBAN_EMPTY)
    _enter_edit_mode(window)

    slots = _wait(window, KANBAN_SLOTS, lambda d: len(d["cards"]) == 4, timeout=15)
    board = _wait(
        window,
        KANBAN_CHROME,
        lambda d: len(d["bands"]) == 4 and all(b["box"] for b in d["bands"]),
        timeout=15,
    )
    assert [card["text"] for card in slots["cards"]] == [KANBAN_CARD_SLOT] * 4, slots
    assert slots["column"] and slots["column"]["text"] == KANBAN_COLUMN_SLOT, slots
    assert _slots_in_their_bands(board, slots), (slots, board)
    # The drawn column *is* the last band, past the last real one, where the next
    # column goes: the place is shown rather than described.
    assert _column_slot_past_the_board(board, slots), (slots, board)
    # The empty column is the one worth checking: mermaid sizes its band to the
    # header alone, and the slot is drawn in it all the same — the place to add a
    # card does not need a card to be there already. With a slot, the band is
    # about a card tall again, which is what used to be the bar's problem.
    def band_height(band):
        return band["box"]["bottom"] - band["box"]["top"]

    assert band_height(board["bands"][1]) < band_height(board["bands"][0]), board

    # Magnifying rescales the whole drawing, and there is nothing to keep in step:
    # the slot *is* the board's own card, so it is in the same column after the
    # document is magnified as before it.
    _zoom(window, "1.25")
    zoomed = _wait(
        window,
        KANBAN_SLOTS,
        lambda d: len(d["cards"]) == 4
        and d["cards"][0]["box"]["width"] > slots["cards"][0]["box"]["width"],
        timeout=15,
    )
    assert _slots_in_their_bands(_dump(window, KANBAN_CHROME), zoomed), zoomed
    _zoom(window, "1")

    opened = _click_kanban_slot(window, 1)
    # The slot's own caption becomes the editor — same box as the card that is
    # about to stand there, not a panel floating over the diagram.
    assert opened["v"] == "" and opened["ph"] == "Card title", opened
    assert opened["box"]["top"] >= opened["anchor"]["top"] - 1.0
    assert opened["box"]["bottom"] <= opened["anchor"]["bottom"] + 1.0, opened
    _type_and_confirm(window, "Fresh")
    state = _wait(
        window,
        LABEL_STATE,
        lambda d: any("Fresh" in t for t in d["texts"]),
        timeout=20,
    )
    assert not state["input"] and not state["error"] and not state["notice"], state
    # The document's own source holds the card and no slots: the places to add
    # exist only for as long as the board is drawn.
    assert state["source"] and "    [Fresh]" in state["source"], state
    assert KANBAN_CARD_SLOT not in state["source"], state
    assert KANBAN_COLUMN_SLOT not in state["source"], state
    # Into the column that was pressed: the empty one, so its band grew.
    cols = _wait(
        window,
        COLUMNS,
        lambda d: any("Fresh" in cards for cards in d["cols"].values()),
        timeout=15,
    )["cols"]
    assert ["Fresh"] in [sorted(_drawn(cards)) for cards in cols.values()], cols

    # The commit re-drew the board, and with it the slots: one per column still,
    # the new card's column among them, and the drawn column at the end.
    after = _wait(window, KANBAN_SLOTS, lambda d: len(d["cards"]) == 4, timeout=15)
    assert _slots_in_their_bands(_dump(window, KANBAN_CHROME), after), after

    # ...and the field it opens is the same one a label edit uses, so Esc is
    # the same way out of it.
    _click_kanban_slot(window, 0)
    _type(window, "Discarded")
    _dump(
        window,
        "(() => { const i = document.querySelector('.mermaid-edit-input, .mermaid [contenteditable=\"true\"]');"
        " i.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));"
        " return { closed: true }; })()",
    )
    gone = _wait(window, LABEL_STATE, lambda d: not d["input"], timeout=10)
    assert "Discarded" not in (gone["source"] or ""), gone


def test_kanban_editors_sit_on_their_slots_when_the_document_is_magnified(window):
    """A card composer, a column editor and the `⋯` are placed in document pixels.

    Real browser only, and only at a zoom that is not 100%: `zoom:` makes
    `getBoundingClientRect()` answer in viewport pixels, while an absolutely
    positioned child's `left`/`top`/`width` are document pixels that the browser
    multiplies on the way out. The placement used to copy one straight into the
    other, so at 125% a composer sat a fifth of the way too far from the board's
    corner and came out a fifth too wide — the field and the slot it was opened
    from disagreed about where the card was, and every rung was further off.
    """
    _render(window, KANBAN_EMPTY)
    _enter_edit_mode(window)
    _zoom(window, "1.25")
    _wait(window, KANBAN_SLOTS, lambda d: len(d["cards"]) == 4, timeout=15)

    # A fresh composer *is* the card it stands in, so the two boxes are one box.
    # Read only once the page has settled on it: opening a field near the bottom
    # can give the editor a scrollbar, which narrows what the centred board is
    # centred in and moves the drawing under the field by a few pixels — the
    # placement re-runs for that, and the claim here is the box it settles on.
    opened = _click_kanban_slot(window, 1)
    opened = _wait(window, _field_and(
        "document.querySelectorAll('.mermaid .items > g.node.mermaid-kanban-slot')[1]"
    ), lambda d: d.get("agreed"), timeout=10)
    assert opened.get("agreed"), opened
    for edge in ("left", "right", "top", "bottom"):
        assert opened["field"][edge] == pytest.approx(opened["anchor"][edge], abs=1.5), opened
    _press_key(window, "Escape")
    _wait(
        window,
        "(() => ({ gone: !document.querySelector('.mermaid-edit-input') }))()",
        lambda d: d["gone"],
    )

    # A column's name stands in its band at one line: the band's own width and
    # top, and one line tall in document pixels — 37.5 of them on screen at 125%.
    _click_kanban_column_slot(window)
    placed = _wait(window, _field_and(
        "document.querySelector('.mermaid .sections > g.mermaid-kanban-column-slot')",
        ("left", "right", "top"),
    ), lambda d: d.get("agreed"), timeout=10)
    assert placed.get("agreed"), placed
    assert placed["field"]["height"] == pytest.approx(30 * 1.25, abs=1.5), placed
    _press_key(window, "Escape")
    _wait(
        window,
        "(() => ({ gone: !document.querySelector('.mermaid-edit-input') }))()",
        lambda d: d["gone"],
    )

    # The `⋯` is sized and inset in the same space; opening its menu is a
    # placement at 125%, which is what a board that merely *loaded* at 125% would
    # have made possible at the next resize.
    _open_kanban_menu(window, 0)
    board = _dump(window, KANBAN_CHROME)
    menus = _menus(board)
    assert menus, board
    assert _menu_in_its_band(board["bands"][0], menus[0], board["bands"][0]["name"]), board
    _zoom(window, "1")


def _field_and(anchor, edges=("left", "right", "top", "bottom")):
    """One snapshot of the open field's box and the box it was opened from.

    Both read in the same turn, because a board settles between two reads: two
    boxes taken at two moments are two moments of the layout, not two boxes.
    ``agreed`` is the claim a placement makes — the field stands on the thing it
    replaces, along the edges the two really share — so a caller can wait for the
    settle loop to finish rather than race it. A column editor is one line tall
    in a band that is card-tall, so its bottom is not one of them.
    """
    checks = " && ".join(f"near(field.{edge}, anchor.{edge})" for edge in edges)
    return (
        "(() => { const f = document.querySelector('.mermaid-edit-field');"
        f" const a = {anchor};"
        " if (!f || !a) return { missing: true };"
        " const box = (el) => { const r = el.getBoundingClientRect();"
        "   return { left: r.left, right: r.right, top: r.top, bottom: r.bottom,"
        "            width: r.width, height: r.height }; };"
        " const field = box(f), anchor = box(a);"
        " const near = (x, y) => Math.abs(x - y) <= 1;"
        f" return {{ field, anchor, agreed: {checks} }}; }})()"
    )


def _menus(board):
    """The per-column `⋯` of a `KANBAN_CHROME` snapshot, matched to their bands.

    By horizontal order, which is board order: a menu says which column it is for
    only in an aria-label, and that is no help to a test comparing boxes.
    """
    return sorted(
        (b for b in board["buttons"] if b["kind"] == "mermaid-kanban-menu"),
        key=lambda menu: menu["box"]["left"],
    )


def _menu_in_its_band(band, menu, name=None):
    """A `⋯` belongs in its own column's corner — and clear of its name.

    In the band because that is the shape it annotates and the drag and the hit
    test both read positions from; clear of the name because the name is what a
    click there renames, and a control lying across it covers that.
    """
    if not (
        band["box"]["left"] - 0.5 <= menu["box"]["left"]
        and menu["box"]["right"] <= band["box"]["right"] + 0.5
        and band["box"]["top"] - 0.5 <= menu["box"]["top"]
        and menu["box"]["bottom"] <= band["box"]["bottom"] + 0.5
    ):
        return False
    if name is None:
        return True
    return not (
        menu["box"]["left"] < name["right"]
        and name["left"] < menu["box"]["right"]
        and menu["box"]["top"] < name["bottom"]
        and name["top"] < menu["box"]["bottom"]
    )


def _placed(board):
    """Whether every control is where the board it belongs to now is.

    The one thing a stale placement breaks, and the only thing worth asserting
    after a resize: every `⋯` in its own band's corner, and no control over any
    band's name. The places to add a card are not in the list, because they are
    not controls: they are drawn in the board, so there is nothing to place. The
    drawn column at the end is drawn too, so it has no `⋯` — it is a place to
    type a name, not a column to add to, rename or delete yet.
    """
    bands = board["bands"]
    real = [b for b in bands if b["text"] != KANBAN_COLUMN_SLOT]
    menus = _menus(board)
    if len(bands) - len(real) != 1 or len(menus) != len(real):
        return False
    return all(
        _menu_in_its_band(band, menu, band["name"])
        for band, menu in zip(real, menus)
    )


def _buttons_in(shape, button):
    """Whether a control's whole box sits inside the card or band it belongs to."""
    return (
        shape["box"]["left"] - 0.5 <= button["box"]["left"]
        and button["box"]["right"] <= shape["box"]["right"] + 0.5
        and shape["box"]["top"] - 0.5 <= button["box"]["top"]
        and button["box"]["bottom"] <= shape["box"]["bottom"] + 0.5
    )


def test_kanban_chrome_is_one_mark_per_column(window):
    """A board's own controls are one `⋯` per column, and nothing else.

    Adding used to be a ＋ on every column header *and* a ＋ in every band *and* an
    empty column standing beside the board: four positioned things per column,
    none of them drawn by mermaid, all of them answering "how do I add". Now the
    board is *drawn* with a card slot in every column and a column at the end, so
    adding is part of the diagram rather than a control laid over it, and a card
    carries nothing at all: a card's own corner is its own title, so a mark there
    is drawn on the words, and a card is deleted by being picked up and dropped on
    the drawn column slot instead.

    What is left is one `⋯` per column, always on screen: a control nobody can
    find is not quieter, it is missing.

    Real browser only: the boxes are laid out by mermaid and its stylesheet.
    """
    _render(window, KANBAN_EMPTY)
    _enter_edit_mode(window)
    board = _wait(
        window,
        KANBAN_CHROME,
        lambda d: len(d["buttons"]) == 3 and len(d["cards"]) == 6 and len(d["bands"]) == 4,
        timeout=15,
    )
    # Two real cards, a slot in each of the three columns, and the drawn column
    # with one of its own -- which is the bin, and is a place a card is dropped on
    # rather than added to.
    texts = [card["text"] for card in board["cards"]]
    assert texts.count(KANBAN_CARD_SLOT) == 4, texts
    assert sorted(t for t in texts if t != KANBAN_CARD_SLOT) == ["One", "Two"], texts
    kinds = sorted(b["kind"] for b in board["buttons"])
    assert kinds == ["mermaid-kanban-menu"] * 3, kinds
    assert {b["text"] for b in board["buttons"]} == {"⋯"}

    # Each control's whole box sits inside the band it names.
    for button in board["buttons"]:
        assert any(_buttons_in(shape, button) for shape in board["bands"]), (button, board["bands"])
    # And the drawn column is the board's own, not a control laid beside it.
    slots = _dump(window, KANBAN_SLOTS)
    assert _column_slot_past_the_board(board, slots), (slots, board)

    # A card is not covered by anything: no ✕, and nothing standing in for one.
    # The bin is a card slot, and a card slot is a place to add a card until a
    # card is in the air — at rest the column says what it is for, and so does
    # the card slot in it.
    assert not any(b["kind"] == "mermaid-kanban-card-remove" for b in board["buttons"]), board
    quiet = _dump(window, KANBAN_TRASH)
    assert quiet["band"]["words"] == KANBAN_COLUMN_SLOT, quiet
    assert quiet["card"] is not None, quiet
    assert quiet["card"]["words"] == KANBAN_CARD_SLOT, quiet
    assert quiet["band"]["mark"] is False and quiet["card"]["mark"] is False, quiet


def test_an_empty_column_draws_its_own_place_to_add(window):
    """A board of empty columns still shows where a card goes, and takes the press.

    The shape every report was about: a board whose every column is empty, so
    mermaid sizes each band to its header alone. The place to add a card is drawn
    in that band by mermaid itself, so it is a card-shaped thing rather than a
    bar laid out over a 24px name — and the press is taken through the document's
    own hit test, because a slot nobody can reach is not a place to add.
    """
    _render(window, KANBAN_BARE)
    _enter_edit_mode(window)
    board = _wait(window, KANBAN_CHROME, lambda d: len(d["bands"]) == 5, timeout=15)
    slots = _wait(window, KANBAN_SLOTS, lambda d: len(d["cards"]) == 5, timeout=15)
    assert _slots_in_their_bands(board, slots), (slots, board)
    # Every band is sized to its header alone, and the slot is drawn in it all the
    # same — so the band grew to a card's height to hold the place to add one.
    heights = {band["box"]["bottom"] - band["box"]["top"] for band in board["bands"][:4]}
    assert len(heights) == 1, board["bands"]

    opened = _click_kanban_slot(window, 1)
    assert opened["v"] == "" and opened["ph"] == "Card title", opened
    # The field is the slot's own box — its top edge and its centre line are the
    # slot's, and it is a composer so it is a little taller than the card it
    # becomes — which is what makes the slot read as turning into a card rather
    # than as opening a field elsewhere.
    assert abs(opened["box"]["x"] - opened["anchor"]["x"]) <= 1.0, opened
    assert abs(opened["box"]["top"] - opened["anchor"]["top"]) <= 1.0, opened
    assert opened["box"]["height"] >= 20, opened
    _press_key(window, "Escape")


def test_a_composer_gets_the_room_it_needs_to_be_usable(window):
    """A field taller than the band it fills is still a field you can see.

    A drawn slot is a card, so an empty column's band is sized to header *and*
    card — but a title that needs several lines takes the composer to more than
    twice that, and a field is absolutely positioned, so the part of it below the
    board contributes nothing to the block's height and is not something the
    editor can scroll to. The preview (and so the block) grows to hold it.
    """
    _render(window, KANBAN_BARE)
    _enter_edit_mode(window)
    board = _wait(window, KANBAN_CHROME, lambda d: len(d["bands"]) == 5, timeout=15)
    band = board["bands"][0]["box"]

    # The short field is the slot's own box, inside the band that was drawn for it.
    _click_kanban_slot(window, 0)
    short = _composer(window)
    assert band["top"] - 0.5 <= short["box"]["top"] <= band["bottom"] + 0.5, (short, band)
    assert short["box"]["bottom"] <= band["bottom"] + 0.5, (short, band)

    # Long enough that the field has to run past the bottom of the block whatever
    # slack the document happens to leave, so what is asserted is the block
    # growing rather than the field happening to fit.
    _type(window, "a card title long enough that the composer grows well past the height of the column it was opened in")
    grown = _wait(
        window,
        COMPOSER_FIT,
        lambda d: d["box"] is not None
        and d["box"]["height"] > short["box"]["height"] + 20

        and d["box"]["bottom"] <= d["block"]["bottom"] + 0.5,
        timeout=10,
    )
    assert grown["box"]["bottom"] > band["bottom"], (grown, band)
    assert float(grown["pad"].replace("px", "")) > 0, grown
    # ...and the room is given back, so the diagram is not left padded out.
    _press_key(window, "Escape")
    let_go = _wait(window, COMPOSER_FIT, lambda d: d["box"] is None, timeout=10)
    assert float((let_go["pad"] or "0px").replace("px", "")) == 0, let_go

    # A title that is committed leaves nothing behind either: the card takes the
    # room the composer had, in the band it was written in.
    _click_kanban_slot(window, 0)
    _type_and_confirm(window, "Ask")
    filled = _wait(
        window, DOC_SOURCE, lambda d: d["n"] == 1 and "[Ask]" in d["sources"][0], timeout=15
    )
    # Under the first column, which is where the slot it was written in was drawn.
    assert filled["sources"][0].splitlines()[2].strip() == "[Ask]", filled
    settled = _wait(window, COMPOSER_FIT, lambda d: d["box"] is None, timeout=10)
    assert float((settled["pad"] or "0px").replace("px", "")) == 0, settled


def test_the_chrome_follows_the_board_when_the_window_is_resized(window):
    """A control is placed from a rect read off the board, so it must be re-placed.

    A window resize narrows the preview while the svg keeps the size mermaid drew
    it at, and the board is *centred* in the preview, so everything the controls
    are positioned from moves without the size of anything observed changing.
    Left behind, a `⋯` and a `✕` belong to a column that has moved away from
    them — and the slots, which are part of the drawing, are re-laid-out by
    mermaid itself.
    """
    _render(window, KANBAN_BARE)
    _enter_edit_mode(window)
    _wait(window, KANBAN_CHROME, lambda d: len(d["bands"]) == 5, timeout=15)
    try:
        for width in (860, 640):
            _resize_view(window, width)
            board = _wait(
                window,
                KANBAN_CHROME,
                lambda d: len(d["bands"]) == 5 and _placed(d),
                timeout=10,
            )
            assert _placed(board), board
    finally:
        _resize_view(window, 1280)


def test_a_card_dropped_on_the_board_s_slot_column_is_deleted(window):
    """The drawn slot column is the bin a card is dropped on to be deleted.

    A card's own corner is its own title -- mermaid lays a label into the whole
    inner width of a card, so a title long enough to fill the card runs right up
    to its edge -- which is why a delete mark on a card has nowhere to sit that is
    not on the words. The board is already drawn with a *card slot* at its end
    that a card has no business in, and while a card is in the air there is nothing
    that card would rather be, so the slot becomes the bin for the length of the
    drag and says what it is now for.

    Two halves, because a card in the air covers the card slot it is aimed at: the
    slot is the bin, and the band it stands in is dressed with it -- taller than a
    card, so its header is the half still readable while the card is over the
    middle. The one complaint that sent this back for another pass was that a bin
    said on the band alone was invisible in use, so both are asserted here, on both
    of the things a user can read.

    The bin is *of* the drawing, not laid over it: a board is two sibling lists,
    the frames in `.sections` and the cards in `.items`, painted frames first, and
    a lift puts the held card last. So the card on its way to the bin paints over
    both halves of it, which is the whole of what makes this readable -- an overlay
    is a child of the preview and answers over the whole board, the very card
    included.

    The one thing that would make this worse is the two gestures sharing one
    column: a *press* on the slot still has to name a new column, not add a card
    to a column that does not exist yet. So the bin goes with the drag, and the
    `+ Add a card` is back the moment it ends.

    Real browser only: the bin is a card and a band mermaid sized, painted through
    styles only a browser resolves, and what a card can reach in a column is
    mermaid's own layout.
    """
    _render(window, KANBAN)
    _enter_edit_mode(window)
    _wait(window, KANBAN_CHROME, lambda d: len(d["bands"]) == 3, timeout=15)
    # Nothing there until a card is in the air, and by "nothing" it means painted
    # nothing: the card slot in the drawn column is *not* a place to add a card.
    # It is the one place on the board offering a card to a column that does not
    # exist yet, and the press it invites is answered with a *column*, so a card
    # captioned `+ Add a card` standing in a column captioned `+ Add a column` is
    # a caption over the wrong answer. The space is still drawn -- mermaid sized
    # the band around it, and a drag may not re-render the drawing out from under
    # the card it is holding -- so the slot is in the DOM and paints nothing, and
    # a bin that was showing all the time would be a delete round every card.
    quiet = _dump(window, KANBAN_TRASH)
    assert quiet["present"] is True, quiet
    assert quiet["band"]["words"] == KANBAN_COLUMN_SLOT, quiet
    assert quiet["band"]["painted"] is True, quiet
    assert quiet["card"] is not None, quiet
    assert quiet["card"]["words"] == KANBAN_CARD_SLOT, quiet
    assert quiet["card"]["painted"] is False, quiet
    assert quiet["card"]["wordsPainted"] is False, quiet
    assert quiet["band"]["mark"] is False and quiet["card"]["mark"] is False, quiet
    assert quiet["band"]["opacity"] in ("0", "1"), quiet
    assert quiet["card"]["opacity"] in ("0", "1"), quiet

    mid = _pointer_drag_to_the_trash(window, card=0)["mid"]
    bin = mid["bin"]
    # Both halves of it say what it is for, and both say it *whole*: mermaid sized
    # each label box to the words it drew and a foreignObject clips — in both
    # axes, so the mark has to sit on the label's line like a word (the drawing's
    # own `svg` rule makes it a block, and a block mark pushes "card" onto a
    # second line the one-line box cuts) and the card, whose box was sized for
    # `+ Add a card`, says the one word that fits beside the mark while the band,
    # sized for a longer name, says both. A screenshot of a just-mutated DOM is a
    # stale frame and would not be trusted to say any of it.
    for half, what, says in ((bin["card"], "card", "Delete"), (bin["band"], "band", "Delete card")):
        assert half is not None, (what, bin)
        assert half["words"] == says, (what, bin)
        assert half["painted"] is True and half["wordsPainted"] is True, (what, bin)
        assert half["mark"] is True, (what, bin)
        # The mark is painted by its own paths, and mermaid styles `path` inside a
        # board with its own palette -- which beats an inherited value, and beat
        # one too here: the words were the danger colour and the mark beside them
        # was the diagram's. So the colour is read off the path, not off the mark.
        assert half["markStroke"] == half["colour"], (what, bin)
        assert half["markFill"] == "none", (what, bin)
        assert half["opacity"] == "0.28", (what, bin)
        assert half["width"], (what, bin)
        assert "255, 255, 255" not in half["fill"], (what, bin)
        assert half["colour"].startswith("rgb("), (what, bin)
        assert half["box"] is not None, (what, bin)
        assert half["fits"] is True, (what, bin)
    # And nothing is promised where a card cannot land. The slot column is a place
    # to *name*, so nothing is offered over it and the line goes away there -- and
    # a lit bin in its place is the answer rather than a contradiction of one.
    assert mid["line"] is None or mid["line"]["shown"] is False, mid
    assert mid["target"] is False, mid
    # The bin is *under* the card being dragged, not over it. This is the whole
    # reason it is drawn rather than laid on, and it is what the paint order says:
    # the card is in front of the band, and the band is there to be behind it. An
    # overlay answered with itself instead -- the very card on its way to it,
    # hidden behind the thing to drop it on. Read as paint order and geometry
    # rather than as a hit test, because a held card takes no pointer events (that
    # is what makes the drop read off the pointer) and is therefore invisible to
    # one.
    over = mid["over"]
    assert over == {
        "order": True,
        "last": True,
        "covers": True,
        "onBand": True,
        "onCard": True,
    }, (over, mid)

    # A delete is still a decision with two answers, and it is still a question
    # about the board rather than a guess at what is being taken.
    prompt = _wait(window, DELETE_PROMPT, lambda d: d["present"], timeout=10)
    assert "One" in prompt["title"], prompt
    _answer_delete_prompt(window, "Cancel")
    _wait(window, DELETE_PROMPT, lambda d: not d["present"], timeout=10)
    kept = _wait(window, DOC_SOURCE, lambda d: d["n"] == 1, timeout=10)
    assert "id1[One]" in kept["sources"][0], kept
    # The other answer, on a board that still has the card to lose.
    _pointer_drag_to_the_trash(window, card=0)
    _wait(window, DELETE_PROMPT, lambda d: d["present"], timeout=10)
    _answer_delete_prompt(window, "Delete")
    dropped = _wait(window, DOC_SOURCE, lambda d: d["n"] == 1 and "id1" not in d["sources"][0], timeout=15)
    assert "id2[Two]" in dropped["sources"][0], dropped

    # And the column is a place to add a column again, and its card slot a place to
    # add a card: the bin went with the drag, in every part of itself, so a board
    # nobody is dragging on is a board to add to -- and nothing of the bin is left
    # painted on either half of it.
    after = _wait(
        window,
        KANBAN_TRASH,
        lambda d: d["band"]["words"] == KANBAN_COLUMN_SLOT and d["card"]["words"] == KANBAN_CARD_SLOT,
        timeout=15,
    )
    assert after["band"]["mark"] is False and after["card"]["mark"] is False, after
    slots = _wait(window, KANBAN_SLOTS, lambda d: d["column"] is not None, timeout=15)
    assert slots["column"]["text"] == KANBAN_COLUMN_SLOT, slots


def test_kanban_menu_and_drawn_add_and_delete_columns(window):
    """A column's menu is the two things that are not places on the board.

    Rename and delete, both of them named by what they do rather than by the
    column they are on: the item belongs to the `⋯` it hangs off, and that `⋯`
    already carries the name. Which column is the *prompt's* to say, and it does.
    Adding is not in the list at all, because the place a new column goes is
    *drawn* in the board — so the menu is not the only way to add one, and a
    board drawn without a slot column has nothing in it to add.
    """
    _render(window, KANBAN_EMPTY)
    _enter_edit_mode(window)
    _wait(window, KANBAN_CHROME, lambda d: len(d["bands"]) == 4, timeout=15)

    menu = _open_kanban_menu(window, 0)
    assert menu["label"] == "Todo column actions", menu
    # The whole of the column's own actions, in one list, with the one that takes
    # something away marked as such.
    assert [i["text"] for i in menu["items"]] == ["Rename column", "Delete column"], menu
    assert [i["danger"] for i in menu["items"]] == [False, True], menu
    assert menu["items"][0]["focused"] is True, menu
    # It hangs below its own ⋯ and inside the column, so it is not the next
    # column's menu opened one to the left.
    board = _dump(window, KANBAN_CHROME)
    band = board["bands"][0]
    assert menu["box"]["top"] >= band["box"]["top"], (menu, band)
    assert menu["box"]["right"] <= band["box"]["right"] + 1.0, (menu, band)
    assert menu["box"]["left"] >= band["box"]["left"] - 1.0, (menu, band)
    # An item is bounded by the popover and not by its own words, so a label
    # wider than the menu wraps inside it instead of widening the menu off the
    # board. The wrapping is what a translation gets; nothing this app writes
    # today is long enough to need it.
    for item in menu["items"]:
        assert item["wrap"] == "normal", item
        assert item["box"]["right"] <= menu["box"]["right"] + 0.5, (item, menu)
        assert item["box"]["left"] >= menu["box"]["left"] - 0.5, (item, menu)

    # Attached to its own ⋯: the popover starts exactly where the button ends, so
    # there is no strip of board between the two, and the whole way down from the
    # button to the first item is answered by the button and the menu. A press
    # there is a press on the menu, so the menu is still there afterwards.
    seam = _press_at_the_menu_seam(window)
    assert seam["gap"] == 0, seam
    assert seam["seen"] == ["its button", "the menu"], seam
    assert seam["stillOpen"] is True, seam

    # On the same line as the name it is the menu of, which is what the eye puts
    # it against: the mark belongs to the header, and the band is padded around
    # it, so an inset from the band's own top edge sits below the text.
    name = band["name"]
    dot = next(b for b in board["buttons"] if b["label"] == "Todo column actions")
    assert abs(
        (dot["box"]["top"] + dot["box"]["bottom"]) / 2
        - (name["top"] + name["bottom"]) / 2
    ) <= 1.0, (dot, band)

    # The walk back up to the `⋯` that opened it is the other half of the same
    # gesture, and the menu is still there: the mark the list hangs off is part
    # of the menu, so leaving the list for it is not leaving the menu.
    _hover(window, ".mermaid-kanban-menu", 0)
    assert _dump(window, KANBAN_MENU)["open"] is True

    # A *different* column's `⋯` is a move rather than a return, so it does take
    # the menu away: only the one that owns it is the menu's own.
    _hover(window, ".mermaid-kanban-menu", 1)
    _wait(window, KANBAN_MENU, lambda d: not d["open"], timeout=10)
    _open_kanban_menu(window, 0)

    # Moving the pointer off it takes the menu away again: it is a popover over a
    # board, not a dialog, so it must not keep the rest of the board out of reach.
    _hover(window, ".items > g.node", 0)
    _wait(window, KANBAN_MENU, lambda d: not d["open"], timeout=10)

    # A new column is the board's own drawn place, and it is named through the
    # label editor its own header is edited by, so the name is keyed into the band
    # rather than asked for somewhere else.
    _click_kanban_column_slot(window)
    _type_and_confirm(window, "In review")
    added = _wait(
        window,
        DOC_SOURCE,
        lambda d: d["n"] == 1 and "In review" in d["sources"][0],
        timeout=20,
    )
    assert "col1[In review]" in added["sources"][0], added
    _wait(
        window,
        SECTIONS,
        lambda d: d["n"] == 5 and any("In review" in s for s in d["sections"]),
        timeout=15,
    )

    # And "Delete" says how many cards go with it, then goes.
    _open_kanban_menu(window, 0)
    _click_kanban_menu_item(window, "Delete column")
    prompt = _wait(window, DELETE_PROMPT, lambda d: d["present"], timeout=10)
    assert prompt["title"] == "Delete the Todo column?" and prompt["danger"], prompt
    # Todo is empty by now, so the prompt must not claim it is taking cards.
    assert "cards go with it" not in prompt["note"], prompt
    _answer_delete_prompt(window, "Delete")
    dropped = _wait(
        window,
        DOC_SOURCE,
        lambda d: d["n"] == 1 and "\n  Todo\n" not in "\n" + d["sources"][0] + "\n",
        timeout=15,
    )
    assert "id2[Two]" in dropped["sources"][0], dropped
    # The column drawn at the end is still at the end: the board's own order is
    # what a delete leaves behind, and the new one was appended, not inserted.
    assert dropped["sources"][0].splitlines()[-1].strip() == "col1[In review]", dropped
    # The board re-rendered into three columns plus the place a fourth goes, so
    # the chrome is back to four bands and the band that was Todo is gone.
    board = _wait(window, KANBAN_CHROME, lambda d: len(d["bands"]) == 4, timeout=15)
    assert [b["text"] for b in board["bands"]] == [
        "Doing",
        "Done",
        "In review",
        KANBAN_COLUMN_SLOT,
    ], board

    # The drawn column is where the *next* one goes, and it is named through the
    # label editor its own header is edited by, so the name is keyed into the band
    # rather than asked for somewhere else. The field is *empty*: what the board
    # drew there is a place to put a name, not a name to retype, and a card's
    # composer has always started this way.
    opened = _click_kanban_column_slot(window)
    assert opened["v"] == "" and opened["ph"] == "Column name", opened
    _type_and_confirm(window, "Archive")
    _wait(
        window,
        DOC_SOURCE,
        lambda d: d["n"] == 1 and "Archive" in d["sources"][0],
        timeout=20,
    )
    _wait(
        window,
        SECTIONS,
        lambda d: d["n"] == 5 and "Archive" in d["sections"],
        timeout=15,
    )
    # And the board is drawn with a *new* place to add a column: the one that was
    # named is a real column now, so there is a fresh slot at the end again.
    after = _wait(window, KANBAN_CHROME, lambda d: len(d["bands"]) == 5, timeout=15)
    slots = _dump(window, KANBAN_SLOTS)
    assert _column_slot_past_the_board(after, slots), (slots, after)


def test_kanban_menu_offers_no_delete_on_a_board_of_one(window):
    """A board keeps at least one column, so a board of one is not offered the
    delete that would leave nothing behind. What cannot be done is not on the
    board — the menu included, which is now the only place a column is deleted
    from."""
    _set_scheme(window, False)
    _render(window, KANBAN_ONE)
    _enter_edit_mode(window)
    board = _wait(window, KANBAN_CHROME, lambda d: len(d["bands"]) == 2, timeout=15)

    menu = _open_kanban_menu(window, 0)
    assert [i["text"] for i in menu["items"]] == ["Rename column"], menu
    assert not any(i["danger"] for i in menu["items"]), menu
    # A board of one is drawn with the column it would need to get back to two —
    # and that drawn column is not a column, so it is neither offered the delete
    # nor counted as the second one that would make the delete possible.
    slots = _dump(window, KANBAN_SLOTS)
    assert _column_slot_past_the_board(board, slots), (slots, board)


def test_kanban_card_delete_asks_first(window):
    """Dropping a card on the bin asks before it takes, and says what it takes.

    A delete is still a decision with two answers even when the answer is a
    gesture rather than a button: the bin is the board's own drawn column, so the
    one that can be got wrong is the one that moves a card somewhere -- and the
    prompt says which card and which column, so neither answer is a guess. It is
    a red Delete because it is the one that takes something away.

    Real browser only: the bin is a band mermaid sized and the drag is the gesture
    itself.
    """
    _render(window, KANBAN_EMPTY)
    _enter_edit_mode(window)
    # Two real cards and a slot in every column, so a card is found by what it
    # says rather than by where it happens to be in the list of drawn cards.
    _wait(
        window,
        KANBAN_CHROME,
        lambda d: len([c for c in d["cards"] if c["text"] == KANBAN_CARD_SLOT]) == 4,
        timeout=15,
    )

    # A bin that is not armed takes nothing: a Cancel keeps the card.
    _pointer_drag_to_the_trash(window, card=0)
    prompt = _wait(window, DELETE_PROMPT, lambda d: d["present"], timeout=10)
    assert prompt["title"] == "Delete “One”?" and prompt["danger"], prompt
    assert prompt["buttons"] == ["Cancel", "Delete"], prompt
    assert "removed from the Todo column" in prompt["note"], prompt
    _answer_delete_prompt(window, "Cancel")
    _wait(window, DELETE_PROMPT, lambda d: not d["present"], timeout=10)
    kept = _wait(window, DOC_SOURCE, lambda d: d["n"] == 1, timeout=10)
    assert "id1[One]" in kept["sources"][0], kept

    # And answering it removes the card, as one source patch.
    _pointer_drag_to_the_trash(window, card=0)
    _wait(window, DELETE_PROMPT, lambda d: d["present"], timeout=10)
    _answer_delete_prompt(window, "Delete")
    gone = _wait(
        window,
        DOC_SOURCE,
        lambda d: d["n"] == 1 and "id1[One]" not in d["sources"][0],
        timeout=15,
    )
    assert "id2[Two]" in gone["sources"][0], gone
    # One real card is left, and the board is still drawn with a slot in every
    # column, so what the delete removed was a card and not a place to add one.
    board = _wait(window, KANBAN_CHROME, lambda d: len(d["bands"]) == 4, timeout=15)
    assert [c["text"] for c in board["cards"] if c["text"] != KANBAN_CARD_SLOT] == ["Two"], board
    assert [b["kind"] for b in board["buttons"]] == ["mermaid-kanban-menu"] * 3, board


def test_kanban_drawn_slot_composes_a_wrapping_title(window):
    """A drawn slot becomes a field where it stood, and the field is a composer.

    A card title is written rather than replaced and is often longer than the
    card that will hold it, so the field wraps: the whole of what is being typed
    stays visible instead of scrolling out of sight to the right. Enter still
    commits it, and Shift+Enter is not a way to write a line break into a title
    mermaid cannot read one into.
    """
    _render(window, KANBAN_EMPTY)
    _enter_edit_mode(window)
    _wait(window, KANBAN_CHROME, lambda d: len(d["bands"]) == 4, timeout=15)

    # The second slot is the second column's, and the field reads in the same
    # snapshot as the slot it came from: two boxes read at two moments are two
    # moments of the layout, not two boxes.
    _click_kanban_slot(window, 1)
    opened = _composer(
        window,
        "document.querySelectorAll('.mermaid .items > g.node.mermaid-kanban-slot')[1]",
        expression=True,
    )
    assert opened["v"] == "" and opened["ph"] == "Card title", opened
    # The slot's own caption became the editor, standing where the card will
    # stand: no panel floats over the diagram.
    assert opened["box"]["top"] >= opened["anchor"]["top"] - 1.0, opened
    assert opened["box"]["left"] >= opened["anchor"]["left"] - 1.0, opened

    # A line break cannot be written into a card title, so Shift+Enter is refused
    # rather than left to make a title mermaid will not read back: the field
    # closes, the slot is restored, nothing is written.
    title = "A title long enough to wrap onto a second line of the composer"
    _type(window, title)
    refused = _press_key(window, "Enter", shift=True)
    assert refused["value"] == title, refused
    # Refused means the editor is still there, with the title still in it, and
    # nothing was written to the board: the shift key is not a commit key.
    assert _dump(window, DOC_SOURCE)["sources"][0] == KANBAN_EMPTY, "Shift+Enter wrote to the board"
    # Enter is the commit key, and the card is the title that was written.
    _press_key(window, "Enter")
    _wait(
        window,
        DOC_SOURCE,
        lambda d: d["n"] == 1 and "A title long enough to wrap" in d["sources"][0],
        timeout=20,
    )


def test_a_double_click_in_a_spreadsheet_cell_stays_a_word_selection(window):
    """A bare double click inside a spreadsheet cell is the browser's, not a mode.

    §5.2 of the block-modes spec moved the block-mode gestures off double click
    onto Alt+click precisely because the old handler was stealing this: a double
    click on a word is the word being selected, and it also used to be the gesture
    that left the sheet. A real engine with the real grid, so the grid's own double
    click (its inline cell editor) and the browser's selection are both in play.
    """
    window._web.page().runJavaScript(
        "window.ediSetContent('| Name | Qty |\\n| --- | --- |\\n| Widget | 4 |\\n'); true"
    )
    opened = _wait(
        window,
        "(() => { const b = document.querySelector('.block-control-form');"
        " if (!b) return { missing: true };"
        " if (b.getAttribute('aria-label') === 'Edit') b.click();"
        " return { sheet: !!document.querySelector('.spreadsheet'),"
        "  label: b.getAttribute('aria-label') }; })()",
        lambda d: d.get("sheet") is True,
        timeout=15,
    )
    assert opened["sheet"], opened

    before = _dump(window, "(() => ({ plain: !!document.querySelector('.ss-plain') }))()")
    assert not before["plain"], "the table was not a sheet to begin with"

    # A real double click, at real coordinates, on a real word.
    spot = _dump(
        window,
        """(() => {
          const cell = document.querySelector('.spreadsheet .ss-grid tbody td');
          if (!cell) return { missing: true };
          const range = document.createRange();
          range.selectNodeContents(cell);
          const rect = range.getBoundingClientRect();
          const x = rect.left + rect.width / 2;
          const y = rect.top + rect.height / 2;
          const at = document.elementFromPoint(x, y) || cell;
          const opts = { bubbles: true, cancelable: true, button: 0, clientX: x, clientY: y };
          for (const type of ['mousedown', 'mouseup', 'click', 'dblclick']) {
            at.dispatchEvent(new MouseEvent(type, opts));
          }
          return { x, y, cell: cell.textContent, target: at.tagName };
        })()""",
    )
    assert not spot.get("missing"), "no spreadsheet cell to double click in"

    _settle(window)
    after = _dump(window, "(() => ({ sheet: !!document.querySelector('.spreadsheet'),"
                         " plain: !!document.querySelector('.ss-plain'),"
                         " form: (document.querySelector('.block-control-form') || {}).getAttribute('aria-label') }))()")
    assert after["sheet"] and not after["plain"], after
    assert after["form"] == "Visual", after

    # ...and the gesture that *does* toggle the block still does, from the cell: a
    # sheet IS a table's Edit mode (§5.1), so the press from a cell goes back to
    # plain text rather than into the block's own source (§5.2).
    _dump(
        window,
        "(() => { const cell = document.querySelector('.spreadsheet .ss-grid tbody td');"
        " cell.dispatchEvent(new MouseEvent('click',"
        " { bubbles: true, cancelable: true, button: 0, altKey: true }));"
        " return { clicked: true }; })()",
    )
    sourced = _wait(
        window,
        "(() => ({ source: !!document.querySelector('.block-source-mode'),"
        " sheet: !!document.querySelector('.spreadsheet'),"
        " plain: !!document.querySelector('.ss-plain') }))()",
        lambda d: d.get("plain") is True,
        timeout=10,
    )
    assert not sourced["source"] and not sourced["sheet"], sourced

    # And a table still reaches Source by its own route — the cluster's Source
    # button, which is not a mode gesture and never was. Back to the sheet first,
    # so there is a sticky form to come home to.
    _dump(
        window,
        "(() => { const b = document.querySelector('.block-control-form');"
        " if (!b) return { missing: true };"
        " b.click(); return { clicked: true }; })()",
    )
    _wait(window, "(() => ({ sheet: !!document.querySelector('.spreadsheet') }))()",
          lambda d: d.get("sheet") is True, timeout=10)
    _dump(
        window,
        "(() => { const b = document.querySelector('.block-control-representation');"
        " if (!b) return { missing: true };"
        " b.click(); return { clicked: true }; })()",
    )
    _wait(
        window,
        "(() => ({ source: !!document.querySelector('.block-source-mode'),"
        " sheet: !!document.querySelector('.spreadsheet'),"
        " plain: !!document.querySelector('.ss-plain') }))()",
        lambda d: d.get("source") is True,
        timeout=10,
    )

    # The cluster's Visual button is the way out of a source block, and a form is
    # sticky: it is the sheet this block left that comes back, not its default.
    # (Escape is the ladder's job and is covered as such.)
    _dump(
        window,
        "(() => { const b = document.querySelector('.block-source-mode .block-control-representation');"
        " if (!b) return { missing: true };"
        " b.click(); return { clicked: true }; })()",
    )
    back = _wait(
        window,
        "(() => ({ sheet: !!document.querySelector('.spreadsheet'),"
        " plain: !!document.querySelector('.ss-plain'),"
        " form: (document.querySelector('.block-control-form') || {}).getAttribute('aria-label') }))()",
        lambda d: d.get("sheet") is True,
        timeout=10,
    )
    assert back["sheet"] and not back["plain"] and back["form"] == "Visual", back


# ── Forcing the reveal, because this harness cannot hover ───────────────────
#
# The row is revealed by `:hover` on the block or on the cluster, and a synthesised
# event does **not** set `:hover` in Chromium: no JS can hover, and a Qt-injected
# mouse event never reaches the page. So a test that needs to ask a question of the
# *revealed* row re-installs the page's own reveal declarations with `:hover` read
# out of the loaded stylesheet and swapped for a class — the shipped rule, not a
# copy of it — and puts that class on the blocks and the strips. `ediUnreveal`
# takes both the rule and the class away, so nothing leaks into the next test.
INSTALL_REVEAL = r"""(() => {
  if (window.ediReveal) return { rules: window.ediRevealRules };
  const bits = [];
  for (const sheet of document.styleSheets) {
    let rules; try { rules = sheet.cssRules; } catch (e) { continue; }
    for (const rule of rules) {
      const sel = rule.selectorText;
      if (!sel || !sel.includes(':hover') || !sel.includes('.block-control')) continue;
      bits.push(sel.split(',').map((part) => part.replaceAll(':hover', '.edi-reveal'))
        .join(',') + '{' + rule.style.cssText + '}');
    }
  }
  const style = document.createElement('style');
  style.className = 'edi-reveal-probe';
  style.textContent = bits.join('\n');
  document.head.appendChild(style);
  window.ediRevealRules = bits.length;
  window.ediReveal = () => {
    const holders = document.querySelectorAll(
      '#editor-container .ProseMirror > *, #editor-container .block-controls');
    for (const el of holders) el.classList.add('edi-reveal');
    return { n: holders.length };
  };
  window.ediUnreveal = () => {
    for (const el of document.querySelectorAll('.edi-reveal')) el.classList.remove('edi-reveal');
    document.querySelector('.edi-reveal-probe')?.remove();
    delete window.ediReveal;
    delete window.ediUnreveal;
    return { d: 1 };
  };
  return { rules: bits.length };
})()"""


# What a code block's one control row holds, and — the claim this test exists
# for — that nothing else is floating over the code where it sits. The copy button
# used to be there: absolutely positioned in the same corner as the cluster, with
# `padding-right` on the source to make room for it. A screenshot of a just-mutated
# DOM under the offscreen platform is a stale frame and would have believed it, so
# the question is asked of the computed style and of `elementFromPoint`.
#
# The buttons are pictures now, so their **name** is `aria-label` — the word the
# button used to spell out. Reading `textContent` would read the `<svg>` and answer
# with nothing, which is why every label in this file is read off the attribute.
CODE_BLOCK_CONTROLS = """
(() => {
  const block = document.querySelector('.runnable-block');
  const cluster = block && block.querySelector('.block-controls');
  if (!block || !cluster) return { missing: true };
  const cs = (el) => getComputedStyle(el);
  const rect = (el) => el.getBoundingClientRect();
  const buttons = [...cluster.querySelectorAll('button')];
  const bar = block.querySelector('.code-lang-bar');
  const floating = [...block.querySelectorAll('*')].filter((el) => {
    // The cluster is the block's own chrome, and the pill *inside* it is the
    // cluster's visible face — neither is a second control floating over the code.
    if (el.closest('.block-controls')) return false;
    const r = rect(el);
    return cs(el).position === 'absolute' && r.width > 0 && r.height > 0;
  }).map((el) => String(el.getAttribute('class')));
  cluster.style.pointerEvents = 'auto';
  return {
    buttons: buttons.map((b) => b.getAttribute('aria-label')),
    floating,
    reserve: !!block.querySelector('.source-has-copy'),
    // Every cluster button has to be what is under its own centre, or a control
    // that is present and hit-testable-looking is not pressable. The answer is the
    // button's own `<svg>` — the face *is* the button — so the question is which
    // button the point belongs to, not which node.
    hits: buttons.map((b) => {
      const r = rect(b);
      const at = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      return !!at && at.closest('button') === b;
    }),
    // One button, one border. The copy used to keep the floating button's border
    // and fill *on top of* `.block-control`'s, which drew a second outline round
    // it and — being a second set of metrics too — made it 3px taller than the
    // button beside it.
    borders: buttons.map((b) => [cs(b).borderTopWidth, cs(b).borderRightWidth,
      cs(b).borderBottomWidth, cs(b).borderLeftWidth].join(' ')),
    backgrounds: buttons.map((b) => cs(b).backgroundColor),
    heights: buttons.map((b) => Math.round(rect(b).height)),
    rowHeight: Math.round(rect(cluster).height),
    // **The row is beside the block, not on it.** `standoff` is the cluster's left
    // edge measured from the block's right edge: zero means flush against it, and
    // anything negative means the row is drawn over the block's own content. That
    // is the invariant this whole layout exists for — the code block is where it
    // used to fail loudest, with the row across its language bar and 11px of code.
    chrome: bar ? { topGap: Math.round(rect(cluster).top - rect(block).top),
                    standoff: Math.round(rect(cluster).left - rect(block).right),
                    barHeight: Math.round(rect(bar).height) } : null,
  };
})()
"""


def test_a_code_blocks_copy_lives_in_its_control_cluster(window):
    """A code block's **Copy** is one of its cluster's buttons, not a second control
    floating in the same corner.

    Real engine: the overlap was two absolutely-positioned boxes on top of each
    other, which jsdom cannot see (no layout) and a screenshot cannot be trusted
    to show. The copy is now a contributed action, which is what §6.3 says a
    block's own controls are, so the two can no longer be in the same place.
    """
    _set_scheme(window, False)

    window._web.page().runJavaScript(
        "window.ediSetContent('```python\\nprint(1)\\nprint(2)\\n```'); true"
    )
    _settle(window)

    installed = _dump(window, INSTALL_REVEAL)
    assert installed["rules"] >= 1, installed
    try:
        _dump(window, "(() => window.ediReveal())()")
        plain = _dump(window, CODE_BLOCK_CONTROLS)
        assert not plain.get("missing"), plain
        # Copy, then Source: Source is the right-most control on every block (§6.3),
        # so a block's own actions read to its left in the order the block itself does.
        assert plain["buttons"] == ["Copy", "Source"], plain
        # Nothing is left floating over the code, and nothing reserves room for it.
        assert plain["floating"] == [], plain
        assert not plain["reserve"], plain
        assert all(plain["hits"]), plain
        # Copy is one of the cluster's buttons, so it is drawn like the rest of them:
        # one 1px border, no fill of its own, and the same height as its neighbour.
        assert plain["borders"] == ["1px 1px 1px 1px"] * 2, plain
        assert plain["backgrounds"] == ["rgba(0, 0, 0, 0)"] * 2, plain
        assert len(set(plain["heights"])) == 1, plain

        window._web.page().runJavaScript(
            "window.ediSetContent('```\\n#!/usr/bin/env python3\\nprint(1)\\n```'); true"
        )
        _settle(window)
        _dump(window, "(() => window.ediReveal())()")
        runnable = _dump(window, CODE_BLOCK_CONTROLS)
        assert not runnable.get("missing"), runnable
        # Copy, then Run, then Source — the block's own actions in the order the block
        # reads in, with the one control every block has pinned to the right.
        assert runnable["buttons"] == ["Copy", "Run", "Source"], runnable
        assert runnable["floating"] == [], runnable
        assert all(runnable["hits"]), runnable
        assert len(set(runnable["heights"])) == 1, runnable
    finally:
        _dump(window, "(() => window.ediUnreveal())()")

    # The row is level with the block's first row of chrome and **beside it**: a
    # control on a code block belongs in the margin at the block's own top line,
    # not over the bar and not over the code under it — which is what `top: 6px`
    # inside the block did (the row covered the 25px bar and 11px of the first
    # lines of code).
    #
    # `standoff` is allowed to be -1 and no less: `left: 100%` resolves against the
    # block's *padding* box, so on a bordered block the row's edge sits on the 1px
    # border rather than past it. That is the row touching the block, which is what
    # keeps a pointer moving from one to the other over nothing.
    chrome = runnable["chrome"]
    assert chrome is not None, runnable
    assert chrome["topGap"] <= 3, chrome
    assert chrome["standoff"] >= -1, chrome


def test_a_source_blocks_way_out_lives_in_its_control_cluster(window):
    """A source editor has no chrome of its own any more: its way out is the same
    right-margin cluster every other block uses.

    Real engine, because the first version put the cluster where it belonged and
    then clipped it: `.block-source-mode` had `overflow: hidden` for its rounded
    frame, and the cluster is positioned *outside* that frame (`left: 100%`), so
    the buttons existed and could never be seen. The hit test is the one that
    catches that; jsdom has no layout and happily reports the button.
    """
    _set_scheme(window, False)
    window._web.page().runJavaScript(
        "window.ediSetContent('First paragraph.\\n\\nSecond paragraph.'); true"
    )
    _wait(window, "(() => ({ p: document.querySelectorAll('#editor-container p').length }))()",
          lambda d: d.get("p") == 2, timeout=15)

    # Source is reached the way every block reaches it: the cluster button.
    _dump(window, """(() => {
      const b = document.querySelector('#editor-container .block-control-representation');
      if (!b) return { missing: 'control' };
      b.click();
      return { label: b.getAttribute('aria-label') };
    })()""")
    _wait(window, "(() => ({ source: !!document.querySelector('.block-source-mode') }))()",
          lambda d: d.get("source") is True, timeout=10)

    # The old banner is gone, and the cluster carries the way back.
    removed = _dump(window, """(() => ({
      toolbar: !!document.querySelector('.block-source-toolbar'),
      label: !!document.querySelector('.block-source-label'),
      exit: !!document.querySelector('.block-source-exit'),
      cluster: !!document.querySelector('.block-source-mode > .block-controls'),
      button: (document.querySelector(
        '.block-source-mode > .block-controls .block-control-representation') || {})
        .getAttribute?.('aria-label') ?? null,
    }))()""")
    assert not removed["toolbar"] and not removed["label"] and not removed["exit"], removed
    assert removed["cluster"] and removed["button"] == "Visual", removed

    installed = _dump(window, INSTALL_REVEAL)
    assert installed["rules"] >= 1, installed
    try:
        _dump(window, "(() => window.ediReveal())()")
        hit = _dump(window, """(() => {
          const btn = document.querySelector(
            '.block-source-mode > .block-controls .block-control-representation');
          if (!btn) return { missing: 'button' };
          const r = btn.getBoundingClientRect();
          const at = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
          return {
            left: Math.round(r.left), width: Math.round(r.width),
            hit: !!at && (at === btn || btn.contains(at)),
            at: at ? at.tagName : null,
          };
        })()""")
        assert not hit.get("missing"), hit
        assert hit["width"] > 0, hit
        assert hit["hit"], hit
    finally:
        _dump(window, "(() => window.ediUnreveal())()")

    # ...and it is the same exit it always was: pressing it commits and returns
    # to the rendering.
    _dump(window, """(() => {
      const b = document.querySelector(
        '.block-source-mode > .block-controls .block-control-representation');
      if (!b) return { missing: 'control' };
      b.click();
      return { clicked: true };
    })()""")
    back = _wait(window, """(() => ({
      source: !!document.querySelector('.block-source-mode'),
      visual: !!document.querySelector('.block-visual-mode'),
    }))()""", lambda d: d.get("source") is False and d.get("visual") is True, timeout=10)
    assert not back["source"] and back["visual"], back


# — where every block's controls sit. Two questions, both of which jsdom cannot
# answer (it has no layout) and a screenshot of a just-mutated DOM cannot be
# trusted with: does the row cover a glyph, and does making room for it cost the
# page a horizontal scrollbar. A **Range** over the block's first character is the
# measurement that matters — a paragraph's box is the whole column, so the box
# cannot tell text from the space past the end of a short line.
CLUSTER_GEOMETRY = """
(() => {
  const pm = document.querySelector('#editor-container .ProseMirror');
  if (!pm) return { missing: true };
  const scroller = document.querySelector('#editor-container');
  const pmBox = pm.getBoundingClientRect();
  const rows = [...pm.children].map((block) => {
    const cluster = block.querySelector(':scope > .block-controls');
    const b = block.getBoundingClientRect();
    let text = null;
    const walker = document.createTreeWalker(block, NodeFilter.SHOW_TEXT);
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      if (!n.textContent.trim()) continue;
      if (cluster && cluster.contains(n)) continue;
      const r = document.createRange();
      r.setStart(n, 0);
      r.setEnd(n, Math.min(1, n.textContent.length));
      const box = r.getBoundingClientRect();
      if (box.width > 0) { text = [box.left, box.top, box.right, box.bottom]; break; }
    }
    const c = cluster ? cluster.getBoundingClientRect() : null;
    const pill = cluster ? cluster.querySelector(':scope > .block-control-pill') : null;
    const p = pill ? pill.getBoundingClientRect() : null;
    return {
      cls: String(block.className).split(' ')[0],
      block: [Math.round(b.left), Math.round(b.right)],
      cluster: c ? [Math.round(c.left), Math.round(c.right)] : null,
      // The visible row, which stands off the block: see `.block-control-pill`.
      pill: p ? [Math.round(p.left), Math.round(p.right)] : null,
      overlaps: !!(c && text) && !(c.right <= text[0] || c.left >= text[2] ||
                                   c.bottom <= text[1] || c.top >= text[3]),
    };
  });
  return {
    pm: [Math.round(pmBox.left), Math.round(pmBox.right)],
    width: Math.round(pmBox.width),
    rows,
    // A scrollbar here means the row stuck out of the page to make room for
    // itself, which is the failure mode of every margin that was too narrow.
    overflow: scroller.scrollWidth - scroller.clientWidth,
  };
})()
"""


def test_a_blocks_controls_are_beside_it_and_never_over_its_text(window):
    """Every block's cluster is **outside** the block, and the page stays put.

    The row used to be drawn *on* the block — a rail above it, a pill on the band,
    a corner of a code block's language bar — and each of those covered a glyph on
    some block type, because a block's first line of text is exactly where a
    control wants to be. The margin is the one region that is never content, so the
    row moved there (`left: 100%` of the block), and this is the claim that it
    stayed there: no cluster intersects its block's own text, every cluster starts
    at or after its block's right edge, and the row is narrow enough for the margin
    that holds it — a page that grew a horizontal scrollbar would be a control
    making room for itself out of the reader's column.

    Two widths, because the margin is a fixed 96px and the row is a fixed 80px: if
    either were proportional this is where it would show.
    """
    _set_scheme(window, False)

    window._web.page().runJavaScript(
        "window.ediSetContent(%s); true" % json.dumps(
            "A paragraph long enough to reach the right edge of the column, with words.\n"
            "\n"
            "## A heading\n"
            "\n"
            "- a list item\n"
            "- another one\n"
            "\n"
            "```python\nprint(1)\n```\n"
            "\n"
            "```python\n#!/usr/bin/env python3\nprint(2)\n```\n"
            "\n"
            "| A | B |\n| --- | --- |\n| 1 | 2 |\n"
            "\n"
            "```mermaid\ngraph TD\n  A[Alpha] --> B[Beta]\n```\n"
        )
    )
    _wait(window, "(() => ({ m: !!document.querySelector('#editor-container .mermaid') }))()",
          lambda d: d.get("m") is True, timeout=20)

    try:
        for width in (1280, 900):
            _resize_view(window, width, 900)
            _wait(window, "(() => ({ w: window.innerWidth }))()",
                  lambda d, w=width: d.get("w") == w, timeout=10)
            out = _dump(window, CLUSTER_GEOMETRY)
            assert not out.get("missing"), out
            assert out["width"] == width, out
            assert out["overflow"] == 0, (
                f"the control margin is narrower than the row it holds, so the page "
                f"scrolls sideways: {out}")
            # paragraph, heading, list, two code blocks, a table and a diagram:
            # every top-level block, each with its own cluster.
            assert len(out["rows"]) == 7, out["rows"]
            for row in out["rows"]:
                assert row["cluster"] is not None, (
                    f"every top-level block has its cluster: {row}")
                assert not row["overlaps"], (
                    f"the control row is drawn over the block's own text: {row}")
                # -1 because `left: 100%` resolves against the *padding* box: on a
                # bordered block the row's edge lands on the 1px border rather than
                # past it, which is touching, not covering.
                assert row["cluster"][0] >= row["block"][1] - 1, (
                    f"the row must start at the block's right edge or past it: {row}")
                # **And the visible row stands off it.** A block being edited — or a
                # selected atom — wears a 2px outline 2px outside its border box, so a
                # row flush against the block painted over that segment. The pill
                # starts 8px into the strip and still fits inside the gutter it lives
                # in (8 + 80 + 8 is the 96px margin).
                assert row["pill"] is not None, row
                assert row["pill"][0] - row["block"][1] >= 4, (
                    f"the row has to clear a block's outline (2px at 2px offset): {row}")
                assert row["pill"][1] <= row["cluster"][1], (
                    f"and it has to fit the margin that holds it: {row}")

            # **A table's controls are the page's, like every other block's.** Its
            # grid is narrow, but the block is the row — the same as a paragraph
            # whose text stops short of the edge — so its cluster and its pill are
            # where every other block's are, not at the grid's edge.
            table = next(row for row in out["rows"] if row["cls"] == "ss-plain")
            para = next(row for row in out["rows"] if row["cls"] == "block-visual-mode")
            assert table["cluster"][0] == para["cluster"][0], (
                f"a table's cluster is in the page's margin like every other"
                f" block's: table {table} paragraph {para}")
            assert table["pill"][0] == para["pill"][0], (
                f"and the row itself is in the same place: table {table}"
                f" paragraph {para}")

            # **The text column is the same distance from either window edge.** The
            # left margin is written 24px smaller than the right because every block
            # carries a 24px indent; a block that is flush with the column proves the
            # sum is the margin the reader sees.
            left_edge, right_edge = out["pm"]
            for row in out["rows"]:
                assert row["block"][0] - left_edge == right_edge - row["block"][1], (
                    f"the text column is not centred in the page: {row} in {out['pm']}")
    finally:
        _resize_view(window, 1280)


# — can the row be **reached**? A second question about the same box, and the one the
# row's own geometry cannot answer: the row is drawn outside the block, in a region no
# `:hover` covers, so the pointer that goes to fetch it leaves the block on the way.
# Measured on the reported board (`pm/edi-pm.md`'s kanban): the row appeared at the
# top-right of a 600px board and could not be pressed at all, because the pointer
# crossed the block's right edge 500px below the row and every element that could
# have kept the row alive was behind it.
#
# The harness cannot hover — a synthesised event does not set `:hover` in Chromium —
# so this asks the question the hover is built out of: **what is under the pointer**,
# at `elementFromPoint`, along the path a reader's hand takes.
CLUSTER_REACH = r"""(() => {
  const pm = document.querySelector('#editor-container .ProseMirror');
  if (!pm) return { missing: true };
  const kind = (x, y, block) => {
    const el = document.elementFromPoint(x, y);
    if (!el) return 'none';
    if (el.closest('button')) return 'button';
    if (el.closest('.block-controls')) return 'strip';
    return block.contains(el) ? 'block' : (el.closest('.ProseMirror') ? 'editor' : 'page');
  };
  const centre = (el) => {
    const r = el.getBoundingClientRect();
    return [Math.round(r.left + r.width / 2), Math.round(r.top + r.height / 2)];
  };
  const rows = [...pm.children].map((block) => {
    const cluster = block.querySelector(':scope > .block-controls');
    const pill = cluster && cluster.querySelector(':scope > .block-control-pill');
    const b = block.getBoundingClientRect();
    const c = cluster && cluster.getBoundingClientRect();
    const p = pill && pill.getBoundingClientRect();
    const buttons = pill ? [...pill.querySelectorAll('button')] : [];
    // The journey a reader makes, at the row's own height: from 24px inside the
    // block's right edge, over the edge, to the row. A single `page` sample in
    // between is a pointer that has left the block and its cluster.
    const py = p ? Math.round(p.top + p.height / 2) : Math.round(b.top + 10);
    const path = [];
    for (let x = Math.round(b.right - 24); p && x <= Math.round(p.left + 40); x += 4) {
      path.push(kind(x, py, block));
    }
    // The entry from any height: a tall block's row is at its top, so the pointer
    // has to be able to sit in the margin beside the *middle* of the block.
    const entry = [0.1, 0.5, 0.9].map((f) => kind(
      Math.round(b.right + 8), Math.round(b.top + b.height * f), block));
    return {
      cls: String(block.className).split(' ')[0],
      block: [Math.round(b.left), Math.round(b.right), Math.round(b.height)],
      bottom: Math.round(b.bottom),
      strip: c ? [Math.round(c.left), Math.round(c.right), Math.round(c.height)] : null,
      pill: p ? [Math.round(p.left), Math.round(p.top), Math.round(p.height)] : null,
      entry,
      path,
      // At rest the pill is inert, so a button's own centre is the strip — a press
      // there is white space and not a control the reader cannot see.
      rest: buttons.map((btn) => kind(...centre(btn), block)),
    };
  });
  // And the same buttons once the row is showing: each one has to be the thing
  // under its own centre, or it is a picture of a button.
  const revealed = !window.ediReveal ? null : (() => {
    window.ediReveal();
    return rows.map((row, i) => [...pm.children[i].querySelectorAll(
      ':scope > .block-controls button')].map((btn) => {
        const el = document.elementFromPoint(...centre(btn));
        return { label: btn.getAttribute('aria-label'),
                 self: el === btn || (!!el && btn.contains(el)) };
      }));
  })();
  return { rows, revealed };
})()"""


def test_a_blocks_controls_can_be_reached_with_the_pointer(window):
    """A row in the margin is only a control if the pointer can get to it.

    The report: *it's sometimes impossible to click on the buttons … on hover on the
    content instead of on the band of the content*, and the case that made it
    certain was the kanban board in `pm/edi-pm.md`. The row is drawn outside the
    block — that is what keeps it off the text — so the reveal is keyed to the
    block's `:hover`, and a pointer leaving the block for the buttons takes the
    reveal away with it. On a one-line paragraph the row is within a few pixels of
    where the pointer already is, which is why the crossing often happened to work;
    measured on that board at 1280x900, the block is 1617px tall and the row is a
    28px box at its top, so the pointer crosses the block's right edge hundreds of
    pixels below the row and the row is gone before the hand arrives.

    So the cluster is **two boxes** (`.block-controls` the strip, `.block-control-pill`
    the row) and the claims here are about the strip:

    - it starts at the block's right edge, runs to the page's right edge and is
      **as tall as the block**, so the margin beside any part of the block
      belongs to that block's row;
    - the path from inside the block to the row never leaves the block or the strip
      — no sample in between is the page;
    - at rest the row is **inert** (its buttons are not what is under them), so an
      invisible row cannot be pressed by accident;
    - and when the row is showing, every button is the thing under its own centre.

    The last one is read with the page's own reveal declarations re-installed as a
    class (`INSTALL_REVEAL`): no JS can hover, and this is the mechanism the hover
    is made of rather than a copy of its values.
    """
    _set_scheme(window, False)

    window._web.page().runJavaScript(
        "window.ediSetContent(%s); true" % json.dumps(
            "Prose above the board.\n"
            "\n"
            "```mermaid\nkanban\n"
            "  col5[To spec]\n    [HTML support]\n    [Printing]\n    [Mutex]\n"
            "  col1[Specing]\n    [Gutters / margin / rendering of block elements]\n"
            "    [Selection by pointer (shift-click, drag, one caret)]\n"
            "    [STDIN support for code blocks]\n"
            "  col6[To do]\n    [Opening / converting PDFs]\n"
            "  col2[Speced]\n    [Deselect a Visual table]\n    [No caret in a document of only tables]\n"
            "  col3[Doing]\n    [Implementing some maintainability garbage]\n"
            "  col4[Done]\n    [Task list button duplicated the document]\n"
            "```\n"
            "\n"
            "| A | B |\n| --- | --- |\n| 1 | 2 |\n"
            "\n"
            "Prose below the board.\n"
        )
    )
    _wait(window, "(() => ({ m: !!document.querySelector('#editor-container .mermaid svg') }))()",
          lambda d: d.get("m") is True, timeout=25)
    _settle(window)

    installed = _dump(window, INSTALL_REVEAL)
    assert installed["rules"] >= 1, installed
    try:
        out = _dump(window, CLUSTER_REACH)
        assert not out.get("missing"), out
        # Prose, the board, a table, prose.
        assert [row["cls"] for row in out["rows"]] == [
            "block-visual-mode", "mermaid", "ss-plain", "block-visual-mode"], out["rows"]
        assert out["revealed"] is not None, out

        for row in out["rows"]:
            assert row["strip"] is not None, row
            assert row["pill"] is not None, row
            # **The strip is the block's whole right margin**: it starts where the
            # block ends and runs to the page's right edge — 96px for a block as wide
            # as the column, and the row's empty space plus that 96px for a block that
            # hugs its content — and it is as tall as the block. That is what makes
            # the margin beside any part of a tall block belong to it.
            assert row["strip"][0] >= row["block"][1] - 1, row
            assert row["strip"][1] == out["rows"][0]["strip"][1], (
                f"every strip ends at the page's right edge: {row}")
            assert row["strip"][2] == row["block"][2], row
            # **And the pointer can sit on it at any height.** A row keyed to the
            # block's own box would answer `page` for all three of these.
            assert row["entry"] == ["strip"] * 3, (
                f"the margin beside the block belongs to its row at every height, so a"
                f" pointer can reach it from wherever the reader happens to be: {row}")
            # **The journey never crosses the page.** This is the bug in hit-test
            # terms: one `page` sample between the text and the row is the row fading
            # out under the hand.
            bad = [k for k in row["path"] if k in ("page", "editor", "none")]
            assert not bad, (
                f"the path from the block to its row never leaves the block and its"
                f" cluster — no gap for the pointer to fall through: {row}")
            assert row["path"][0] == "block" and row["path"][-1] == "strip", row
            # **At rest the row is inert**: the thing under a button is the strip, so
            # a press on a row the reader cannot see is a press on white space.
            assert row["rest"] == ["strip"] * len(row["rest"]), (
                f"an invisible button is not a button: {row}")

        # The reported shape, so the claim above is made about the board it was
        # reported on: the row is a small box at the top of a block several times its
        # height, so most of the margin beside the board is nowhere near the row.
        board = next(row for row in out["rows"] if row["cls"] == "mermaid")
        assert board["block"][2] >= board["pill"][2] * 4, (
            f"this board is several rows tall, so the row's own box cannot be reached"
            f" from most of the height beside it — the reported gesture: {board}")
        assert board["bottom"] - board["pill"][1] >= board["pill"][2] * 4, (
            f"and the row sits at the top of it, far above the block's own bottom edge:"
            f" {board}")

        # **When it is showing, every button is the thing under its own centre.**
        for row, hits in zip(out["rows"], out["revealed"]):
            assert hits, row
            assert all(hit["self"] for hit in hits), (
                f"a revealed control has to be what the pointer presses: {row} {hits}")
    finally:
        _dump(window, "(() => window.ediUnreveal())()")


def test_a_rules_whole_row_reaches_its_controls(window):
    """A rule is 1px tall, so its row is the whitespace around it.

    An `<hr>` is the one block whose box is not its row: the block is the 1px
    line, and everything that reads as "the rule's row" is the margins above and
    below it. A control strip keyed to the block's own `height: 100%` was
    therefore a 1px line — technically reachable, and in practice a target the
    pointer had to land on exactly, which is why a rule's Source button could
    look like it did not exist.

    So the strip covers the margins, and this asks the question the reveal is
    built out of — **what is under the pointer** — in the margin above the line,
    on the line, and below it, at the strip's own x. The block's box and the
    editor's are measured rather than assumed, because a collapsed margin is
    what makes the whitespace the rule's own.
    """
    _set_scheme(window, False)
    window._web.page().runJavaScript(
        "window.ediSetContent('Above the rule.\\n\\n---\\n\\nBelow the rule.'); true"
    )
    _wait(window, "(() => ({ r: !!document.querySelector('.block-visual-rule') }))()",
          lambda d: d.get("r") is True, timeout=15)

    out = _dump(window, """(() => {
      const rule = document.querySelector('#editor-container .block-visual-rule');
      const strip = rule && rule.querySelector(':scope > .block-controls');
      if (!strip) return { missing: 'strip' };
      const b = rule.getBoundingClientRect();
      const c = strip.getBoundingClientRect();
      const x = Math.round(c.left + c.width / 2);
      const at = (y) => {
        const el = document.elementFromPoint(x, Math.round(y));
        if (!el) return 'none';
        if (el.closest('button')) return 'button';
        return el.closest('.block-controls') ? 'strip' : 'other';
      };
      return {
        blockTop: Math.round(b.top), blockBottom: Math.round(b.bottom),
        stripTop: Math.round(c.top), stripBottom: Math.round(c.bottom),
        // The whitespace the row is made of: 1.5em above and below the 1px line.
        above: at(b.top - 12), on: at(b.top + b.height / 2), below: at(b.bottom + 12),
      };
    })()""")
    assert not out.get("missing"), out
    assert out["stripTop"] <= out["blockTop"] - 12, (
        f"the strip has to cover the margin above the rule, not start on its 1px"
        f" box: {out}")
    assert out["stripBottom"] >= out["blockBottom"] + 12, (
        f"and the margin below it: {out}")
    assert out["above"] == out["on"] == out["below"] == "strip", (
        f"the whole row belongs to the rule's controls, so a pointer anywhere in"
        f" it arrives at the strip: {out}")


def test_a_rules_hover_band_covers_the_row_the_strip_covers(window):
    """The rule's band takes the same row the strip already covers.

    Reported as *the hover band on an hr is like 2px high*. The generic band
    leans 4px past its block's box — a merge with the neighbours' rows for a
    block that has one — but an `<hr>` is 1px tall, so 4px each way was a ~9px
    rectangle centred on the line: a sliver in the middle of ~48px of margin,
    and the one control on the page that still thought the line was the row.
    The strip had been given the margins (`block-visual-rule`, pinned by
    `test_a_rules_whole_row_reaches_its_controls`), and the band now takes that
    same answer with the same numbers — the two controls must not disagree
    about where a rule's row is.

    `:hover` cannot be exercised here, so the rule-over rule's own declarations
    are re-injected with `:hover` swapped for a class — the same instrument the
    band geometry probes use — with `position` and `content` restored from the
    band they override (the rule-over rule carries only the two offsets, and a
    pseudo without `content` generates no box to measure). What is measured is
    the pseudo's *computed* offsets: it has no rect of its own.
    """
    _set_scheme(window, False)
    window._web.page().runJavaScript(
        "window.ediSetContent('Above the rule.\\n\\n---\\n\\nBelow the rule.'); true"
    )
    _wait(window, "(() => ({ r: !!document.querySelector('.block-visual-rule') }))()",
          lambda d: d.get("r") is True, timeout=15)

    out = _dump(window, """(() => {
      const rule = document.querySelector('#editor-container .block-visual-rule');
      if (!rule) return { missing: 'rule' };
      const strip = rule.querySelector(':scope > .block-controls');
      if (!strip) return { missing: 'strip' };
      const SEL = '.ProseMirror > .block-visual-rule:not(.edi-block-mode)'
        + ':not(.encrypted-block-reveal-editor *):hover::before';
      let band = null;
      for (const sheet of document.styleSheets) {
        let rules; try { rules = sheet.cssRules; } catch (err) { continue; }
        for (const r of rules) { if (r.selectorText === SEL) band = r; }
      }
      if (!band) return { missing: 'band' };
      const style = document.createElement('style');
      style.textContent = SEL.replace(':hover', '.edi-band-probe')
        + '{position: absolute;content: "";' + band.style.cssText + '}';
      document.head.appendChild(style);
      const b = rule.getBoundingClientRect();
      const s = strip.getBoundingClientRect();
      rule.classList.add('edi-band-probe');
      const cs = getComputedStyle(rule, '::before');
      const out = {
        content: String(cs.content),
        bandTop: Math.round(b.top + parseFloat(cs.top)),
        bandBottom: Math.round(b.bottom - parseFloat(cs.bottom)),
        stripTop: Math.round(s.top), stripBottom: Math.round(s.bottom),
        blockTop: Math.round(b.top), blockBottom: Math.round(b.bottom),
      };
      rule.classList.remove('edi-band-probe');
      style.remove();
      return out;
    })()""")
    assert not out.get("missing"), out
    assert out["content"] != "none", out
    # The sliver is gone: the band reaches the margins above and below the line,
    # the same ±12 the strip's own gate asks of the strip.
    assert out["bandTop"] <= out["blockTop"] - 12, (
        f"the band above the rule was the 4px lean around a 1px line — the very "
        f"sliver the strip's row fix answered for the controls: {out}")
    assert out["bandBottom"] >= out["blockBottom"] + 12, (
        f"and the margin below it: {out}")
    # And it answers with the strip's own numbers, so "where is this rule's row?"
    # has one answer on the page rather than two boxes that disagree by 20px.
    assert abs(out["bandTop"] - out["stripTop"]) <= 1, (
        f"band and strip must cover the same margin above the line: {out}")
    assert abs(out["bandBottom"] - out["stripBottom"]) <= 1, (
        f"and the same margin below it: {out}")


def test_a_blocks_controls_clear_its_own_editing_outline(window):
    """The row stands **off** the block, because the block's own edge is where its
    outline is.

    Reported as the tools *overlapping the editing border*. A block that is not
    being viewed as its document — a diagram in its editing layer, a table as a
    sheet, a revealed encrypted block — wears a 2px dashed accent outline at
    `outline-offset: 2px`, and a selected atom wears the same shape solid: either
    way 4px of accent line is painted **outside** the block's border box, and the
    style that is on screen while you are editing is whichever of the two applies
    (this one is selected, so it is solid). A row whose left edge was flush against
    the block therefore painted its own opaque fill and 1px border over that
    segment, which reads as the controls clipping the frame the reader is working
    in.

    The row now starts 8px inside the strip, and the distance is measured against
    the outline's own computed width and offset rather than against a number in
    this file, because the outline is the thing it has to clear. The strip behind
    the gap is what keeps the standoff free: it is hit-testable across the whole
    margin, so the pointer is on the block's own cluster the entire way
    (`test_a_blocks_controls_can_be_reached_with_the_pointer` walks the same gap).
    """
    _set_scheme(window, False)
    _render(window, "graph TD\n  A[Alpha] --> B[Beta]")
    _enter_edit_mode(window)

    out = _wait(window, """(() => {
      const block = document.querySelector('#editor-container .mermaid');
      const cluster = block && block.querySelector(':scope > .block-controls');
      const pill = cluster && cluster.querySelector(':scope > .block-control-pill');
      if (!pill) return { missing: true };
      const cs = getComputedStyle(block);
      const b = block.getBoundingClientRect();
      const c = cluster.getBoundingClientRect();
      const p = pill.getBoundingClientRect();
      return {
        mode: block.classList.contains('edi-block-mode-editing'),
        style: cs.outlineStyle,
        width: parseFloat(cs.outlineWidth) || 0,
        offset: parseFloat(cs.outlineOffset) || 0,
        blockRight: b.right,
        strip: [Math.round(c.left), Math.round(c.right)],
        pill: [p.left, p.right],
      };
    })()""", lambda d: d.get("mode") is True and d.get("style") in ("dashed", "solid"),
        timeout=15)
    assert not out.get("missing"), out
    assert out["width"] >= 2 and out["offset"] >= 2, out
    reach = out["width"] + out["offset"]
    gap = out["pill"][0] - out["blockRight"]
    assert gap >= reach + 2, (
        f"the row has to clear the block's own editing outline ({out['width']}px at"
        f" {out['offset']}px offset reaches {reach}px past the block) and it is"
        f" {gap}px away: {out}")
    # And it is still inside the margin it lives in: making room for the outline
    # must not push the last button out of the page, which would put a horizontal
    # scrollbar under the whole document.
    assert out["pill"][1] <= out["strip"][1] + 1, (
        f"the row has to fit the gutter it was given: {out}")


def test_a_press_beside_a_table_puts_the_caret_beside_it(window):
    """The white space to the right of a table's grid is **not** the grid.

    The block is the row, like a paragraph whose text stops short of the edge: to
    the right of the grid is the block's own margin (the scroller is wider than
    the table) and then the page. ProseMirror's own answer in the empty column
    beside a narrow atom is a `NodeSelection` on that atom — the whole table
    painted and no caret anywhere — so `frontend/editor/blocks/press.ts` answers a press in that
    margin as the white space it is and places the caret at the nearest text.

    Real engine, real coordinates and a real hit test: which element is under the
    point is the whole question, and it is the one thing a unit test cannot ask.
    """
    _set_scheme(window, False)
    window._web.page().runJavaScript(
        "window.ediSetContent(%s); true" % json.dumps(
            "| A | B |\n| --- | --- |\n| 1 | 2 |\n"
            "\n"
            "A paragraph after the table, with words to put a caret in.\n"
        )
    )
    _wait(window, "(() => ({ t: !!document.querySelector('#editor-container .ss-plain') }))()",
          lambda d: d.get("t") is True, timeout=20)

    out = _dump(window, """(() => {
      const table = document.querySelector('#editor-container .ss-plain');
      const grid = table.querySelector('.ss-plain-table');
      const box = grid.getBoundingClientRect();
      // **Past the grid, inside the row**: the block is as wide as the column, so
      // 120px right of a 63px grid is still its scroller and nowhere near the edge.
      const x = box.right + 120;
      const y = box.top + box.height / 2;
      const at = document.elementFromPoint(x, y);
      const opts = { bubbles: true, cancelable: true, button: 0, clientX: x, clientY: y };
      for (const type of ['mousedown', 'mouseup', 'click']) {
        at.dispatchEvent(new MouseEvent(type, opts));
      }
      const sel = document.getSelection();
      return {
        // The press has to land in the row beside the grid and not on the grid
        // itself, or this is not the gesture under test at all.
        target: !!at && at.closest('.ss-plain') === table,
        onMargin: !!at && !!at.closest('.ss-plain-scroll') && !at.closest('.ss-plain-table'),
        selectedAtom: document.querySelectorAll('.ProseMirror-selectednode').length,
        tableSelected: table.classList.contains('ProseMirror-selectednode'),
        gapCursor: !!document.querySelector('.ProseMirror-gapcursor'),
        collapsed: !!sel && sel.isCollapsed,
        inTable: !!sel && !!sel.anchorNode && table.contains(sel.anchorNode),
      };
    })()""")
    assert out["target"] and out["onMargin"], (
        "120px to the right of the grid is still the table's row — the block is the"
        " whole row, and that is what makes this a press beside the table: %r" % (out,))
    assert out["selectedAtom"] == 0 and not out["tableSelected"], (
        "a press beside the table selected it, which paints the whole block and "
        "leaves no caret: %r" % (out,))
    assert out["collapsed"] and not out["inTable"], (
        "the caret has to be beside the table, in the text next to it: %r" % (out,))
    assert not out["gapCursor"], (
        "the document has text to put a caret in, so the affordance is a caret and "
        "not a gap cursor: %r" % (out,))


def test_source_from_a_board_s_own_cluster_while_it_is_being_edited(window):
    """The block's **Source** control works from inside its edit mode.

    This is the gesture that looks like it does nothing: alt-click a board into
    its interactive mode, press Source, and the record changes while the board
    stays drawn — pressing again puts it back, so the control reads as inert.

    The cause is not the control but how the mode reaches the node views. A mode
    is not a document edit, so ProseMirror re-walks the tree only when a node's
    *decorations* change (`ViewDesc.matchesNode` compares them by value), and a
    decoration that only said \"there is a mode\" is byte-identical across two
    different modes: entering Source from Edit leaves it unchanged, the walk is
    skipped, `MermaidNodeView.update()` is never asked, and the block keeps
    drawing the board. The record therefore says Source and the board says Edit.
    Fixed by making the mode's class carry the mode — which is what §7.2's accent
    rule was for anyway — so this is the test that keeps it load-bearing.
    """
    _set_scheme(window, False)
    _render(window, KANBAN_LONE)
    _enter_edit_mode(window)
    before = _dump(window, EDIT_STATE)
    assert before["editing"] and before["button"] == "Done", before

    _press_source(window)

    # The board is gone, the raw source is on screen, and nothing of the editing
    # layer outlived it — the drawn places to add are edit mode's.
    after = _wait(
        window,
        "(() => ({ source: !!document.querySelector('.block-source-mode'),"
        " visual: (document.querySelector('.block-source-mode .block-control-representation') || {}).getAttribute('aria-label'),"
        " editing: !!document.querySelector('.mermaid-editing'),"
        " cluster: !!document.querySelector('.mermaid .block-controls'),"
        " marked: document.querySelectorAll('.mermaid-editables').length }))()",
        lambda d: d["source"] is True,
        timeout=10,
    )
    assert after["visual"] == "Visual", after
    assert not after["editing"], after
    assert not after["cluster"], after
    assert not after["marked"], after
    slots = _dump(window, KANBAN_SLOTS)
    assert slots["cards"] == [] and slots["column"] is None, "a drawn slot outlived the mode"

    # ...and back again, from the banner: one control, both directions.
    _dump(
        window,
        "(() => { const b = document.querySelector('.block-source-mode .block-control-representation');"
        " if (!b) return { missing: true };"
        " b.dispatchEvent(new MouseEvent('click', { bubbles: true, button: 0 }));"
        " return { label: b.getAttribute('aria-label') }; })()",
    )
    back = _wait(
        window,
        "(() => ({ editing: !!document.querySelector('.mermaid-editing'),"
        " labels: [...document.querySelectorAll('.mermaid .block-controls button')]"
        "  .map((b) => b.getAttribute('aria-label')) }))()",
        lambda d: d["editing"] is False and "Source" in d["labels"],
        timeout=10,
    )
    # Source is the right-most control on every block (§6.3), and coming back
    # from Source is what put the board on screen again — so it is where the
    # record's own button is found, not merely one of the labels.
    assert back["labels"][-1] == "Source", back


def test_alt_click_below_a_lone_board_closes_it(window):
    """A press that names no block closes whatever is open — including below a lone board.

    This press **was** the way out of a working state, then it was withdrawn as too eager — one
    press ending a block's state with no block named — and it is now back with a rule that makes
    it predictable: **`Alt`+click means the mode and nothing else.** On a block it toggles that
    block's mode; anywhere else it closes. A press that names no block can only mean *close*, so
    there is nothing for it to mean accidentally, and it is the one way out that needs no aiming
    at the block you are already in.

    The editor's box is only as tall as its content, so a document of one board leaves the space
    below it on the **scroller** — which is why the listener is bound there and why this press is
    the one that exercises it.
    """
    _set_scheme(window, False)
    _render(window, KANBAN_LONE)
    _enter_edit_mode(window)
    assert _dump(window, EDIT_STATE)["editing"], "the board never opened for editing"

    spot = _altclick_below_document(window)
    assert not spot["inEditor"], f"the Alt+click landed inside the editor: {spot}"

    # **It closed the session**, and it took the edit layer's own chrome with it — the drawn
    # places to add are edit mode's, so a close that left them behind would be half a close.
    closed = _wait(window, EDIT_STATE, lambda d: not d["editing"], timeout=10)
    assert closed["marked"] == 0, closed
    slots = _dump(window, KANBAN_SLOTS)
    assert not slots["cards"] and slots["column"] is None, (
        f"and the edit layer's chrome went with it: {slots}")

    # **And it is repeatable**, and the board's own gesture still opens it: the gesture is a
    # toggle on a block and a close everywhere else — one meaning, two cases.
    _enter_edit_mode(window)
    assert _dump(window, EDIT_STATE)["editing"], "the board did not reopen"
    _altclick_below_document(window)
    assert _wait(window, EDIT_STATE, lambda d: not d["editing"], timeout=10)["editing"] is False
    _enter_edit_mode(window)
    _click_done(window)
    assert _wait(window, EDIT_STATE, lambda d: not d["editing"], timeout=10)["marked"] == 0

def test_every_quoted_kanban_delimiter_renders_and_reads_back(window):
    """Every character `KANBAN_QUOTE_CHARS` (frontend/mermaid/edit.ts) quotes renders
    when quoted, and reads back without the quotes.

    Real browser only. Real mermaid rejects only `]`, `(`, `)` and `}` in a
    *bare* label -- a 40-diagram sweep, one per character, found `[`, `{`, `<`
    and a stray `>` all render -- so the set is deliberately wider than the
    minimum, for two reasons of our own: a bare `@{ … }` is eaten as metadata,
    and a bare `>` is a shape `kanbanLabelSpan` refuses to map back. This pins
    the half that could actually break: quoting is *always* writable, so the
    superset costs invisible quotes and never a board.
    """
    _set_scheme(window, False)
    chars = list("[](){}@>")
    # One diagram per character: a board that fails to parse takes only itself
    # down, so all eight verdicts arrive in a single render pass.
    doc = "".join('```mermaid\nkanban\n  Todo\n    ["Fix ' + ch + ' it"]\n```\n\n' for ch in chars)
    _set_document(window, doc, expect_text="Fix")

    def drawn(d):
        return all(f"Fix {ch} it" in " ".join(d["texts"]) for ch in chars)

    state = _wait(
        window,
        "(() => { const bs = [...document.querySelectorAll('.mermaid')];"
        " const labels = (b) => { const s = b.querySelector('.mermaid-preview svg');"
        "   return s ? [...s.querySelectorAll("
        "     'text, .nodeLabel, .edgeLabel, .labelText, .loopText, .titleText,"
        " .sectionTitle, .taskText')].map((t) => t.textContent.trim()) : []; };"
        " return { n: bs.length,"
        "   errs: bs.map((b) => { const e = b.querySelector('.mermaid-error');"
        "     return e ? e.textContent.replace(/\\s+/g, ' ').slice(0, 70) : null; }),"
        "   texts: bs.flatMap(labels) }; })()",
        lambda d: d["n"] == len(chars) and (drawn(d) or any(d["errs"])),
        timeout=25,
    )
    assert not any(state["errs"]), state["errs"]
    assert drawn(state), state["texts"]
    # Drawn as the text inside the quotes: a board never shows them.
    assert not any('"' in t for t in state["texts"]), state["texts"]


def test_kanban_titles_holding_delimiters_stay_editable(window):
    """A title holding a delimiter is quoted in the source and drawn without the
    quotes -- and adding or renaming one keeps working.

    Real browser only: whether ``["Fix (bug)"]`` parses, draws as ``Fix (bug)``
    and accepts a rename is mermaid's own grammar, which no jsdom test can
    confirm. This is the path that used to strand a board on its last good
    render, so it asserts the board is still *editable* throughout, not just
    that the text is somewhere.
    """
    _set_scheme(window, False)
    _render(window, KANBAN_QUOTED)
    _enter_edit_mode(window)

    # Drawn as the text inside the quotes: the board never shows them.
    drawn = _wait(
        window,
        LABEL_STATE,
        lambda d: any("Fix (the bug)" in t for t in d["texts"]),
        timeout=20,
    )
    assert not any('"' in t for t in drawn["texts"]), drawn

    # Offered for editing, because the span is the whole quoted run.
    assert _click_label(window, "Fix (the bug)") == "Fix (the bug)"
    _type_and_confirm(window, "Ship (v2)")
    renamed = _wait(
        window,
        LABEL_STATE,
        lambda d: any("Ship (v2)" in t for t in d["texts"]),
        timeout=20,
    )
    assert renamed["source"].count('"Ship (v2)"') == 1, renamed
    assert not renamed["error"] and not renamed["notice"], renamed
    # The quoted column header, the other shape our own quoting writes.
    assert _click_label(window, "Doing (now)") == "Doing (now)"
    _type_and_confirm(window, "Doing (later)")
    header = _wait(
        window,
        LABEL_STATE,
        lambda d: any("Doing (later)" in t for t in d["texts"]),
        timeout=20,
    )
    assert header["source"].count('"Doing (later)"') == 1, header

    # A bare card is renamed into a title that needs quoting, in place.
    assert _click_label(window, "Plain") == "Plain"
    _type_and_confirm(window, "Ship (v1)")
    quoted = _wait(
        window,
        LABEL_STATE,
        lambda d: any("Ship (v1)" in t for t in d["texts"]),
        timeout=20,
    )
    assert '["Ship (v1)"]' in quoted["source"], quoted
    assert not quoted["error"] and not quoted["notice"], quoted

    # A drawn slot takes the same kind of title and lands it the same way.
    _click_kanban_slot(window, 0)
    _type_and_confirm(window, "Add (the log)")
    added = _wait(
        window,
        LABEL_STATE,
        lambda d: any("Add (the log)" in t for t in d["texts"]),
        timeout=20,
    )
    assert '    ["Add (the log)"]' in added["source"], added
    assert not added["error"] and not added["notice"], added

    # A double quote is carried, as `&quot;`: a raw one would close the label
    # its own quote opened, but the entity is not a quote to the grammar and
    # mermaid draws it as `"`. Real browser only, for the same reason.
    _click_kanban_slot(window, 1)
    _type_and_confirm(window, 'He said "hi"')
    quoted_amp = _wait(
        window,
        LABEL_STATE,
        lambda d: any('He said "hi"' in t for t in d["texts"]),
        timeout=20,
    )
    assert '["He said &quot;hi&quot;"]' in quoted_amp["source"], quoted_amp
    assert not quoted_amp["error"] and not quoted_amp["notice"], quoted_amp
    assert quoted_amp["editing"] and quoted_amp["editable"], quoted_amp
    # Renaming it again keeps the escape rather than writing a raw quote back.
    assert _click_label(window, 'He said "hi"') == 'He said "hi"'
    _type_and_confirm(window, 'He said "bye"')
    requoted = _wait(
        window,
        LABEL_STATE,
        lambda d: any('He said "bye"' in t for t in d["texts"]),
        timeout=20,
    )
    assert '["He said &quot;bye&quot;"]' in requoted["source"], requoted

    # What really cannot be carried is a title that is not text at all, and it
    # is refused *in place*: nothing committed, the input still open, the board
    # still in edit mode, so a second attempt is one edit away.
    before = requoted["source"]
    _click_kanban_slot(window, 1)
    _press_enter(window, "one\ntwo")
    refused = _wait(
        window,
        LABEL_STATE,
        lambda d: d["notice"] or d["invalid"],
        timeout=10,
    )
    assert refused["input"], f"the refused title closed the editor anyway: {refused}"
    assert refused["source"] == before, f"a refused title changed the source: {refused}"
    assert refused["editing"] and refused["editable"], f"the board stopped being editable: {refused}"
    assert not refused["error"], f"a refused title was committed anyway: {refused}"


def test_kanban_board_command_inserts_a_board_ready_to_fill(window):
    """Insert → Kanban Board… asks for columns and drops in a board that is
    already open for editing, so its per-column ＋ can be pressed straight away.

    Real browser only: it is the built source that has to satisfy real mermaid
    (``col1[…]`` columns and all) and the round-trip back out to markdown.
    """
    _set_scheme(window, False)
    # A document to insert into, so the editor is real before the command runs.
    _set_document(window, "# Tasks\n", "Tasks")
    _open_board_dialog(window, ["Todo", "Doing", "Done"])
    # Real mermaid accepted the built source (col1[…] columns and all), and the
    # board came up already open for editing — drawn with a place to add a card
    # in every column and a column to add at the end.
    slots = _wait(
        window, KANBAN_SLOTS, lambda d: len(d["cards"]) == 4 and d["column"] is not None, timeout=20
    )
    assert [c["text"] for c in slots["cards"]] == [KANBAN_CARD_SLOT] * 4, slots
    assert slots["column"]["text"] == KANBAN_COLUMN_SLOT, slots
    assert _dump(window, EDIT_STATE)["editing"], "the new board is not in edit mode"
    sections = _wait(window, SECTIONS, lambda d: d["n"] == 4, timeout=15)
    joined = " ".join(sections["sections"])
    assert all(name in joined for name in ("Todo", "Doing", "Done")), sections
    # The board round-trips: what the document holds is what mermaid rendered.
    assert _dump(window, DOC_SOURCE)["sources"] == [
        "kanban\n  col1[Todo]\n  col2[Doing]\n  col3[Done]"
    ]

    # And it behaves like any other board from here: a drawn slot creates a card,
    # in the column it was drawn in.
    _click_kanban_slot(window, 1)
    _type_and_confirm(window, "Write the spec")
    state = _wait(
        window, LABEL_STATE, lambda d: any("Write the spec" in t for t in d["texts"]), timeout=20
    )
    assert not state["notice"], state
    filled = _wait(
        window,
        CARDS_AND_BANDS,
        lambda d: any(c["text"] == "Write the spec" for c in d["cards"]),
        timeout=15,
    )
    card = next(c for c in filled["cards"] if c["text"] == "Write the spec")
    landed = min(range(len(filled["bands"])), key=lambda k: abs(card["x"] - filled["bands"][k]))
    assert sections["sections"][landed] == "Doing", (card, filled, sections)
    _wait(
        window,
        DOC_SOURCE,
        lambda d: d["sources"]
        == ["kanban\n  col1[Todo]\n  col2[Doing]\n    [Write the spec]\n  col3[Done]"],
        timeout=10,
    )

    # A cancelled dialog inserts nothing at all.
    _open_board_dialog(window)
    _cancel_board_dialog(window)
    _wait(window, BOARD_DIALOG, lambda d: not d["present"], timeout=10)
    assert _dump(window, DOC_SOURCE)["sources"] == [
        "kanban\n  col1[Todo]\n  col2[Doing]\n    [Write the spec]\n  col3[Done]"
    ]


def test_magnifying_the_document_redraws_a_baked_diagram(window):
    """A baked diagram is a bitmap, so the document zoom has to redraw it.

    There is no per-diagram zoom left, so the document's one zoom is the only way
    to make a diagram bigger — and at 150% a bitmap rasterized for 100% is
    magnified rather than redrawn. Read the raster's own pixel width rather than
    trusting the look of it: `naturalWidth` is what the bake produced, and the
    displayed width is unchanged either way.
    """
    _set_scheme(window, True)
    _render(window, SEQUENCE)
    assert _wait_baked(window, timeout=25)

    base = _wait(window, RASTER, lambda d: d.get("w", 0) > 0, timeout=25)
    _zoom(window, "1.5")
    magnified = _wait(window, RASTER, lambda d: d.get("w", 0) > base["w"], timeout=25)
    # 2x at 100%, 3x at 150% — a bitmap scaled by the document rather than redrawn
    # would report the same number as `base`.
    assert magnified["w"] > base["w"] * 1.2, (base, magnified)
    # ...and back down again, waited for rather than read: the re-bake is
    # asynchronous, so the raster behind the diagram catches up a frame later.
    _zoom(window, "1")
    assert _wait(window, RASTER, lambda d: d.get("w") == base["w"], timeout=25)["w"] == base["w"]


def test_sequence_participant_wrapped_in_a_tspan_is_editable(window):
    _set_scheme(window, True)
    _render(window, SEQUENCE)
    # Sequence diagrams paint light native text, so the view mode bakes them to
    # a bitmap; edit mode has to unbake, or no label stays clickable.
    _wait_baked(window, timeout=25)
    markup = _dump(
        window,
        "(() => { const t = document.querySelector('.mermaid-preview svg text.actor');"
        " return { hasTspan: !!(t && t.querySelector('tspan')),"
        " text: t ? t.textContent.trim() : '' }; })()",
    )
    assert markup["hasTspan"], markup  # the shape this test is really about
    assert markup["text"] in ("Alice", "Bob"), markup  # mermaid's own order

    _enter_edit_mode(window)
    assert not _dump(
        window, "(() => ({ img: !!document.querySelector('.mermaid img.mermaid-img') }))()"
    )["img"], "edit mode left the diagram baked"

    assert _click_label(window, "Alice") == "Alice"
    _type_and_confirm(window, "Zoe")
    # Mermaid draws each participant twice (lifeline head and foot), so one
    # rename must repaint both: proof the tspan-wrapped label was really the
    # one that got committed.
    texts = _wait_text(window, ["Zoe"])
    assert texts.count("Zoe") == 2, texts
    assert "Alice" not in texts, texts
    _set_scheme(window, False)


# One case per distinct patch strategy, so a regression in any of them names
# itself. The exhaustive walk in backend/tests/window/test_mermaid_templates.py renames every
# label of every template but accepts either outcome; these pin which outcome
# each strategy must take, in the session window. `expect` is which of the
# app's two documented outcomes the rename must take: "drawn" (mermaid
# rendered it) or "refused" (it refused the rewritten source and the editor
# said so, last good diagram up).
LABEL_CASES = [
    pytest.param(FLOW, "Alpha", "drawn", id="flowchart-text"),
    pytest.param(SEQUENCE, "Alice", "drawn", id="sequence-tspan"),
    pytest.param("classDiagram\n  class Shape {\n    +area()\n  }", "Shape", "drawn", id="class-entity"),
    pytest.param("stateDiagram-v2\n  [*] --> Idle\n  Idle --> Busy", "Idle", "drawn", id="state-entity"),
    # `date` is a type here and `placed` its name: whole-word matching is what
    # keeps the type from also matching inside a name like `order_date`.
    pytest.param(
        "erDiagram\n  CUSTOMER ||--o{ ORDER : places\n  ORDER {\n"
        "    string id PK\n    date placed\n  }",
        "CUSTOMER",
        "drawn",
        id="er-entity",
    ),
    # Mermaid draws the row under its own idea of the key, so the input holds
    # the value alone -- exactly the span the patch replaces.
    pytest.param(
        "requirementDiagram\n  requirement test_req {\n    id: 1\n"
        "    text: the test text\n    risk: high\n    verifymethod: test\n  }",
        "Text: ",
        "drawn",
        id="requirement-value-only",
    ),
    # A sankey node shares its element with its computed total.
    pytest.param(
        "sankey-beta\n\nAgricultural waste,Bio-conversion,124.729\nBio-conversion,Liquid,0.597",
        "Agricultural waste",
        "drawn",
        id="sankey-first-line",
    ),
    # `main` is mermaid's implicit first branch: it is named by the `checkout`
    # alone, so a rename points at a branch that was never declared and mermaid
    # refuses the source. The patch still has to land, and the notice has to
    # appear -- that is the whole contract for an invalid value.
    # Ids on the commits: mermaid draws a bare `commit` as the literal word,
    # and that word is in the source on every line, so no commit label maps.
    pytest.param(
        'gitGraph\n    commit id: "Initial commit"\n    branch develop\n    checkout develop\n'
        '    commit id: "Feature work"\n    checkout main\n    merge develop\n    commit id: "Release v1.0"',
        "main",
        "refused",
        id="git-branch-refused",
    ),
    # Mermaid draws the root's total next to its label; the total is not in the
    # source, so it must not be offered (GENERATED_BY_FAMILY in frontend/mermaid/edit.ts).
    pytest.param('treemap-beta\n"Root"\n  "Alpha": 40\n  "Beta": 10', None, "withheld", id="treemap-withholds-total"),
]


def test_leaving_edit_mode_resolves_the_label_being_edited(window):
    """Finishing a diagram while a label is being retyped has to land, not
    strand. Real browser only: Done's own press keeps the label input focused,
    so nothing else (no blur) will resolve it -- the toggle has to. And a double
    click outside the diagram finishes edit mode the same way, while leaving
    the click to the page underneath."""
    md = f"```mermaid\n{FLOW}\n```\n\nAfter the diagram\n"
    window._web.page().runJavaScript(f"window.ediSetContent({json.dumps(md)}); true")
    _wait(
        window,
        "(() => ({ n: document.querySelectorAll('.mermaid .mermaid-preview svg').length }))()",
        lambda d: d["n"] > 0,
        timeout=20,
    )

    _enter_edit_mode(window)
    seeded = _click_first_offered(window, "Alpha")
    assert seeded == "Alpha", seeded
    _type(window, "Beta")

    # Done, mid-edit.
    _click_done(window)
    state = _wait(
        window,
        LABEL_STATE,
        lambda d: not d["input"] and not d["editing"],
        timeout=20,
    )
    assert not state["editable"], "the diagram kept its edit layer after Done"
    assert not state["error"], state
    assert state["source"] and "A[Beta]" in state["source"], "Done dropped the pending edit"
    assert any("Beta" in t for t in state["texts"]), state

    # An Alt+click outside the diagram finishes edit mode too, and an Alt+click
    # in the label input while editing one does not — a click in a text field is
    # that field's own, not a request about the diagram behind it.
    _enter_edit_mode(window)
    _click_first_offered(window, "Beta")
    _dump(
        window,
        "(() => { const i = document.querySelector('.mermaid-edit-input, .mermaid [contenteditable=\"true\"]');"
        " if (!i) return { missing: true };"
        " i.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, button: 0, altKey: true }));"
        " return { in: true }; })()",
    )
    assert _dump(window, LABEL_STATE)["editing"], "an Alt+click in the label input left edit mode"

    _dump(
        window,
        "(() => { const p = [...document.querySelectorAll('.ProseMirror p')]"
        " .find((e) => e.textContent === 'After the diagram');"
        " if (!p) return { missing: true };"
        " p.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, button: 0, altKey: true }));"
        " return { hit: p.textContent }; })()",
    )
    state = _wait(window, LABEL_STATE, lambda d: not d["editing"], timeout=20)
    assert not state["input"], "the outside Alt+click left the label editor open"
    assert not state["editable"], state


@pytest.mark.parametrize("source, needle, expect", LABEL_CASES)
def test_every_offered_label_rename_resolves(window, source, needle, expect):
    _render(window, source)
    offered = _enter_edit_mode(window)
    inv = _dump(window, LABEL_INVENTORY)
    assert not inv.get("error"), inv
    assert offered == len(inv["labels"]) and offered > 0, inv

    if expect == "withheld":
        # Only the withholding claim: the computed total is on screen, and no
        # label showing it was offered.
        assert "50" in inv["allText"], inv
        assert "50" not in inv["labels"], inv
        assert "Root" in inv["labels"], inv
        return

    if needle:
        assert any(lbl.startswith(needle) for lbl in inv["labels"]), (needle, inv["labels"])
        if "erDiagram" in source:
            assert "date" in inv["labels"], inv
    seeded = _click_first_offered(window, needle)
    assert seeded, "the editor seeded an empty value"
    value = seeded + "X"
    _type_and_confirm(window, value)
    # A drawn value can share its text element with a generated one (a sankey
    # node shows its total below its name), hence the substring test.
    drawn = lambda d: any(value in t for t in d["texts"])  # noqa: E731
    state = _wait(window, LABEL_STATE, lambda d: drawn(d) or d["notice"] or d["error"], timeout=20)
    assert not state["input"], state
    assert not state["error"], "a visual edit left an error block behind"
    assert not state["invalid"], "the label went ambiguous once edited"
    # The one thing that is never acceptable: the editor closed and the source
    # never changed, which is what an unmappable patch looks like from here.
    assert state["source"] and value in state["source"], "the patch never reached the source"
    if expect == "drawn":
        assert drawn(state), state
    else:
        assert state["notice"], "mermaid refused the source without saying so"
        assert not drawn(state), state


# The mode cycle's one gesture, asked the question that made it necessary: which
# block is under the pointer? `.cm-editor` in the `chromeOwnsClick` list used to
# answer "none of them", because a code block's visual form is a CodeMirror
# instance and a click in a text field was being handed to that field — on the
# one block type whose whole content is that field, so by aiming at the code you
# were guaranteed to aim at something the gesture declined.
#
# Real engine, real build, real coordinates on a real `.cm-line`: this is the
# gesture with the mouse where a user's would be, and the only place the geometry
# is real.
CODE_BLOCK_CYCLE_DOC = """An ordinary paragraph.

```python
print(1)
```
"""


def _altclick_on(win, selector):
    """Alt+click the middle of the first match, at real coordinates."""
    return _dump(win, """(() => {
      const el = document.querySelector(%s);
      if (!el) return { missing: true };
      const r = el.getBoundingClientRect();
      const x = r.left + r.width / 2, y = r.top + r.height / 2;
      const at = document.elementFromPoint(x, y) || el;
      const opts = { bubbles: true, cancelable: true, button: 0, altKey: true,
                     clientX: x, clientY: y };
      for (const type of ['mousedown', 'mouseup', 'click']) {
        at.dispatchEvent(new MouseEvent(type, opts));
      }
      return { tag: at.tagName, cls: String(at.className).slice(0, 40) };
    })()""" % json.dumps(selector))


def test_alt_click_on_a_code_blocks_text_toggles_its_modes(window):
    """Alt+click the code, not its language bar, and the block toggles.

    The distinction being pinned is `.cm-editor`'s: a code block's visual form is
    a CodeMirror instance, and the rule that hands an Alt+click in a text field to
    that field made the gesture unreachable on the only part of the block anyone
    clicks. A block in its *source* form is the other half and must still keep
    the click, which is what the second assertion here is for — a code block has no
    edit step, so visual ⇄ source is the whole of its Alt+click.
    """
    window._web.page().runJavaScript(
        "window.ediSetContent(%s); true" % json.dumps(CODE_BLOCK_CYCLE_DOC)
    )
    _wait(window, "(() => ({ line: !!document.querySelector('.cm-content .cm-line') }))()",
          lambda d: d.get("line") is True, timeout=20)

    # A real click lands on a real code line, not on the block's chrome.
    spot = _altclick_on(window, ".cm-content .cm-line")
    assert not spot.get("missing"), "no code block line to click"
    assert spot["cls"], spot

    state = _wait(
        window,
        "(() => ({ source: !!document.querySelector('.block-source-mode'),"
        " editor: !!document.querySelector('.ProseMirror .block-source-mode .cm-content') }))()",
        lambda d: d.get("source") is True,
        timeout=10,
    )
    assert state["editor"], "the block did not become its own source form"

    # ...and the same click, in the block's *own source form*, toggles back out.
    # That is the second half of §5.2's toggle and it is the reason `.cm-editor`
    # is not in `chromeOwnsClick`: with it there, a block Alt+click had just
    # opened could not be Alt+clicked closed, which is a toggle that can only be
    # entered.
    again = _altclick_on(window, ".block-source-mode .cm-content .cm-line")
    assert not again.get("missing"), again
    back = _wait(
        window,
        "(() => ({ source: !!document.querySelector('.block-source-mode'),"
        " editor: !!document.querySelector('.cm-editor') }))()",
        lambda d: d.get("source") is False,
        timeout=10,
    )
    assert back["editor"], "the block did not come back to its rendered form"


# The band's own selector, named **once**. Five probes below have to *find* the
# rule in the loaded sheet to measure it, rewrite it, or force it on, and each used
# to spell the whole selector out — so one legitimate change to the rule read as "the
# rule is not in the sheet" in five places at once, which is the failure mode
# `BAND_MATCHES_PROBE` already warns about for anchors: the reader is sent looking
# in the wrong place. One definition, so a change is one edit.
# **`> `, because the band is one per row and the row is a top-level block's.**
# A nested block (a list item's paragraph, a blockquote's child) is inset past the
# 24px every top-level block is indented by, and the band's `right` is written for
# that indent; a descendant selector gave a nested block a band that ran its own
# inset past the page's right edge (measured: 28px over at 900px wide), which is a
# horizontal scrollbar across the document for as long as the pointer was on the
# item. The band's left/right arithmetic below is only meaningful for a block whose
# left edge is the editor's text column, so the selector says exactly that.
BAND_SELECTOR = (
    ".ProseMirror > :is(.block-visual-mode, .mermaid, .runnable-block,"
    " .spreadsheet, .ss-plain, .encrypted-block):not(.edi-block-mode)"
    ":not(.encrypted-block-reveal-editor *):hover::before"
)
BAND_SELECTOR_JS = json.dumps(BAND_SELECTOR)

# The hover affordance that answers "which block would Alt+click alter?", added
# because the gesture is one click over every top-level block and the page had no
# way to say which one the pointer was over.
#
# `:hover` cannot be exercised here: `QTest` mouse injection never reaches the
# page, which is why every gesture above is dispatched by hand. So what this pins
# is the three things a synthetic pointer *can* reach — that the rule is in the
# sheet the page actually loaded, that it is keyed off the control cluster's own
# block list rather than a second spelling of it, and that the value it paints
# with is defined once per scheme.
HOVER_BAND_RULE = """(() => {
  const HIT = ['.block-visual-mode', '.mermaid', '.runnable-block',
               '.spreadsheet', '.ss-plain', '.encrypted-block'];
  const SEL = %s;
  let rule = null;
  for (const sheet of document.styleSheets) {
    let rules;
    try { rules = sheet.cssRules; } catch (err) { continue; }
    for (const r of rules) { if (r.selectorText === SEL) rule = r; }
  }
  if (!rule) return { missing: true };
  const style = rule.style;
  return {
    css: style.background || style.backgroundColor,
    absolute: style.position,
    behind: style.zIndex,
    // Inset, because the minifier collapses the four offsets — read back as one
    // value so the assertion is on the geometry rather than on the spelling.
    inset: style.inset || [style.top, style.right, style.bottom, style.left].join(' '),
    blocks: HIT.filter((c) => SEL.includes(c)),
    notMode: SEL.includes(':not(.edi-block-mode)'),
    // A revealed encrypted block is a second editor inside the encrypted block
    // that already has a band, and its one block can never be what Alt+click would
    // alter. So the band has to be able to say "not in there".
    notReveal: SEL.includes(':not(.encrypted-block-reveal-editor *)'),
  };
})()""" % BAND_SELECTOR_JS


HOVER_BAND_HIT = (
    ".block-visual-mode", ".mermaid", ".runnable-block",
    ".spreadsheet", ".ss-plain", ".encrypted-block",
)


def test_the_hover_band_says_which_block_alt_click_would_alter(window):
    """One rule, the cluster's own block list, and a value per scheme.

    The list is the control cluster's own reveal list on purpose: a block shows
    its cluster on exactly this hover, so the same set of blocks is the set an
    Alt+click would do something to — and the band cannot claim a block already in
    a mode, which carries the accent rule instead. The geometry is measured
    separately, by `test_the_hover_band_reaches_the_page_edges`.
    """
    document = """A paragraph.

```python
print(1)
```

| A | B |
| --- | --- |
| 1 | 2 |

```mermaid
graph TD
  A[Alpha]
```
"""
    window._web.page().runJavaScript(
        "window.ediSetContent(%s); true" % json.dumps(document)
    )
    _wait(window, "(() => ({ m: !!document.querySelector('.ProseMirror .mermaid') }))()",
          lambda d: d.get("m") is True, timeout=20)

    band = _dump(window, HOVER_BAND_RULE)
    assert not band.get("missing"), "no band rule in the loaded sheet: the affordance is dead"
    assert band["absolute"] == "absolute", (
        "the band must be positioned: a background on the block is painted below "
        "its children and was invisible on a code block. %r" % band)
    assert band["behind"] == "-1", (
        "the band must paint behind the block's content, or it covers the text: %r"
        % band["behind"])
    assert band["blocks"] == list(HOVER_BAND_HIT), (
        "the band list has drifted from the control cluster's own: %s" % band["blocks"])
    assert band["notMode"], (
        "a block already in a mode must keep the accent rule, not be banded")
    assert band["notReveal"], (
        "a revealed encrypted block is an editor inside the encrypted block that "
        "already has a band, and its one block can never be the one Alt+click "
        "would alter: %r" % band)

    # Every top-level block in this document is a candidate, and a block in its
    # source form is not — which is what `:not(.edi-block-mode)` plus the list's
    # own silence about `block-source-mode` together buy.
    reached = _dump(window, """(() => {
      const SEL = '.ProseMirror :is(.block-visual-mode, .mermaid, .runnable-block,'
        + ' .spreadsheet, .ss-plain, .encrypted-block):not(.edi-block-mode)';
      return { classes: [...document.querySelectorAll('.ProseMirror > *')]
        .map((el) => String(el.className).split(' ')[0]) };
    })()""")
    assert set(reached["classes"]) <= {
        "block-visual-mode", "mermaid", "runnable-block", "spreadsheet", "ss-plain",
    }, reached

    # One step off the page, per scheme, so it reads as "not selected" rather
    # than as a selection — and distinct, so the dark one is not the light one.
    for scheme in ("light", "dark"):
        value = _dump(window, """(() => {
          const root = document.documentElement;
          const was = root.dataset.colorScheme;
          root.dataset.colorScheme = %s;
          const v = getComputedStyle(root).getPropertyValue('--block-hover').trim();
          root.dataset.colorScheme = was;
          return { v };
        })()""" % json.dumps(scheme))
        assert value["v"], f"--block-hover is undefined in {scheme}"
        assert value["v"] != "#eef4fd" or scheme == "light", (
            "the dark scheme must not reuse the light band: %s" % value)
        # Blue, and only just: the channel that leads must be blue, or the band is
        # the grey it was — this app's chrome is four greys a few points apart and
        # a grey band read as one more of them.
        r, g, b = (int(value["v"][i:i + 2], 16) for i in (1, 3, 5))
        assert b > g >= r, f"--block-hover must lean blue in {scheme}: {value['v']}"
        assert max(r, g, b) - min(r, g, b) < 24, (
            f"--block-hover must be *very* faint in {scheme}: {value['v']}")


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


# The band's geometry. `:hover` cannot be exercised by this harness (QTest mouse
# injection never reaches the page), so the rule is injected with `:hover` swapped
# for a class and the box is *measured*. That is a legitimate instrument for the
# one question that can actually be wrong — does the band reach the page edges, and
# does it clear the block on every type — and it is an instrument, not the claim:
# the `:hover` match itself is still CSS that only a real pointer exercises.
BAND_GEOMETRY_PROBE = """(() => {
  const SEL = %s;
  let rule = null;
  for (const sheet of document.styleSheets) {
    let rules; try { rules = sheet.cssRules; } catch (e) { continue; }
    for (const r of rules) { if (r.selectorText === SEL) rule = r; }
  }
  if (!rule) return { missing: true };
  const css = rule.style.background || rule.style.backgroundColor;
  // The rule's own declarations, wholesale: rebuilding them property by property
  // is how this probe first measured a band that had not moved horizontally.
  const style = document.createElement('style');
  style.textContent = SEL.replace(':hover', '.edi-band-probe') + '{' + rule.style.cssText + '}';
  document.head.appendChild(style);
  const pm = document.querySelector('.ProseMirror');
  const pmBox = pm.getBoundingClientRect();
  const scroller = document.querySelector('#editor-container');
  // A band box that spilled past the editor's right edge would be a horizontal
  // scrollbar for as long as the pointer was on the block, so the widest band the
  // probe draws is measured against the scroller: `scrollWidth` counts an
  // absolutely positioned descendant, and the band is only a box while the probe
  // class is on (at rest it has no `content`, so it costs nothing).
  let overflow = 0;
  // **Every element the rule would paint for**, found by asking the rule's own
  // selector — not `[...pm.children]`, which is how this probe first "measured" a
  // band on each row while a nested block's band (a list item's paragraph, say)
  // drew past the page edge unmeasured. `:hover` is never true under `matches()`
  // and `::before` is not a target at all, so both come off: what is left is the
  // selector's own list and exclusions, which is the claim.
  const hit = SEL.replace(':hover', '').replace('::before', '');
  const candidates = [
    ...pm.querySelectorAll(
      '.block-visual-mode, .mermaid, .runnable-block, .spreadsheet, .ss-plain, .encrypted-block'),
  ].filter((el) => el.matches(hit));
  const top = [...pm.children];
  // The band is one per row, and the row belongs to the top-level block: anything
  // here is a band whose arithmetic the sheet cannot satisfy.
  const nested = candidates.filter((el) => !top.includes(el))
    .map((el) => String(el.className).split(' ')[0] + ':' + el.tagName.toLowerCase());
  // A pseudo-element has no rect of its own — `getBoundingClientRect()` on the
  // host returns the *host's* box, which is how this probe first "measured" a
  // band that had not moved at all. Its computed offsets are what there is.
  const rows = candidates.map((el) => {
    const box = el.getBoundingClientRect();
    el.classList.add('edi-band-probe');
    overflow = Math.max(overflow, scroller.scrollWidth - scroller.clientWidth);
    const cs = getComputedStyle(el, '::before');
    const inset = {
      top: parseFloat(cs.top), right: parseFloat(cs.right),
      bottom: parseFloat(cs.bottom), left: parseFloat(cs.left),
    };
    el.classList.remove('edi-band-probe');
    return {
      cls: String(el.className).split(' ')[0],
      marginLeft: parseFloat(getComputedStyle(el).marginLeft) || 0,
      blockLeft: Math.round(box.left), blockRight: Math.round(box.right),
      blockTop: Math.round(box.top), blockBottom: Math.round(box.bottom),
      bandTop: Math.round(box.top + inset.top),
      bandBottom: Math.round(box.bottom - inset.bottom),
      bandLeft: Math.round(box.left + inset.left),
      bandRight: Math.round(box.right - inset.right),
    };
  });
  style.remove();
  const pmCS = getComputedStyle(pm);
  return {
    css, decls: rule.style.cssText, overflow, nested,
    pmLeft: Math.round(pmBox.left), pmRight: Math.round(pmBox.right),
    padLeft: parseFloat(pmCS.paddingLeft) || 0,
    padRight: parseFloat(pmCS.paddingRight) || 0,
    rows,
  };
})()""" % BAND_SELECTOR_JS


def test_the_hover_band_reaches_the_page_edges(window):
    """The block taken out by the page's margins, and clear of its own content.

    The measurement is of a band produced by the *same* declarations as the live
    rule, so what is pinned is the geometry: the left edge cancels the block's 24px
    margin and the editor's left padding, the right edge is the editor's own content
    edge whatever the block's own width, and the band reaches past the block's box
    above and below so consecutive blocks read as one band.

    **The right edge is the row, not the block.** The rule names the editor's
    content width (`100cqw`, and `.ProseMirror` is the query container) rather than
    the block's own box, so the band is the row whatever the block's width. A table
    first showed the difference: while it shrink-wrapped its grid, cancelling the
    gutter from its own edge drew a 96px highlight beside a 63px grid, which read as
    the table's own outline rather than as the row it sits in. The declaration stays
    because the band is about the row, not about any one block's box.

    **And the row is the top-level block's, which is what the candidates are.** The
    probe measures every element the rule's own selector matches rather than
    `[...pm.children]`: a nested block carries the same classes, so measuring the
    children left its band unmeasured, and a nested band is one the offsets cannot
    satisfy — a list item's paragraph is inset 28px past the editor's text column,
    and the band ran that far past the page's right edge. Measured at 900px wide:
    band right 928, `#editor-container.scrollWidth` 928 — a horizontal scrollbar
    across the whole document for as long as the pointer was on the item.
    """
    import json
    document = """A paragraph.

> a quoted line

- a list item
- another

```python
print(1)
```

| A | B |
| --- | --- |
| 1 | 2 |

```mermaid
graph TD
  A[Alpha]
```
"""
    window._web.page().runJavaScript(
        "window.ediSetContent(%s); true" % json.dumps(document)
    )
    _wait(window, "(() => ({ m: !!document.querySelector('.ProseMirror .mermaid') }))()",
          lambda d: d.get("m") is True, timeout=20)

    probe = _dump(window, BAND_GEOMETRY_PROBE)
    assert not probe.get("missing"), "the band rule is not in the loaded sheet"
    assert probe["css"], f"the band paints nothing: {probe['css']!r}"

    rows = probe["rows"]
    assert len(rows) == 6, rows
    # **One band per row, and a row is a top-level block.** Anything here is a band
    # on a nested block, whose left and right the sheet cannot place: it is inset
    # past the 24px the arithmetic assumes, so the band lands that much past the
    # page's right edge (and the overflow assertion below then sees a scrollbar).
    assert probe["nested"] == [], (
        f"a nested block drew a band, and the band's offsets are written for a "
        f"top-level block's indent: {probe['nested']}")
    for row in rows:
        # **The band is the row the block sits in**, measured from the block's own
        # box and the editor's own padding rather than from a number in this file:
        # the left cancels the padding *and* the block's indent, and the right is the
        # editor's content edge — the rule names the editor's width rather than the
        # block's, which is what keeps the band the row whatever the block's own box.
        want_left = max(probe["pmLeft"],
                        row["blockLeft"] - probe["padLeft"] - row["marginLeft"])
        want_right = probe["pmRight"]
        assert abs(row["bandLeft"] - want_left) <= 1, (
            f"{row['cls']}: band left {row['bandLeft']} vs {want_left} ({row})")
        assert abs(row["bandRight"] - want_right) <= 1, (
            f"{row['cls']}: the band has to reach the row's right edge, not the"
            f" block's — band right {row['bandRight']} vs {want_right} ({row})")
        # And it stands off the block, which is what gives an opaque interior
        # (a code block's editor) somewhere to show.
        assert row["bandTop"] < row["blockTop"], row
        assert row["bandBottom"] > row["blockBottom"], row

    # **A rendered table's row is the editor's row**, like a paragraph's: the block
    # spans the text column with the grid inside it, so its band is the page's and
    # not a 96px margin round a grid.
    table = next(row for row in rows if row["cls"] == "ss-plain")
    para = next(row for row in rows if row["cls"] == "block-visual-mode")
    assert abs(table["blockRight"] - para["blockRight"]) <= 1, (table, para)
    assert abs(table["bandRight"] - probe["pmRight"]) <= 1, (
        f"a rendered table's row is the editor's row, not a 96px margin round its "
        f"grid: {table}")

    # And no band box spilled out of the editor. A band two pixels past the page
    # edge is a horizontal scrollbar for as long as the pointer is on that block,
    # which is how a bordered block's band announced that its border had not been
    # accounted for (`--edi-band-border`); `scrollWidth` is what sees it, because
    # the band really is that wide while it is drawn.
    assert probe["overflow"] <= 1, (
        f"a band box spilled past the editor's right edge — a horizontal scrollbar "
        f"under the document for as long as the pointer is on the block: "
        f"{probe['overflow']}px ({probe['rows']})")


# The band's other half: what it paints *over*. `:hover` cannot be exercised here,
# so the rule's own selector is rewritten into one that always matches — the same
# band the pointer draws, from the same declarations — and `pointer-events` is
# lifted from `none` so a hit test can reach it. That is what makes this a test
# rather than a reading of the stylesheet: **Chromium hit-tests in paint order**,
# so the answer to "who is on top at the checkbox" is the answer to "who is on
# top of it to look at", and it is available without reading a pixel.
#
# The bug it pins is a `z-index: -1` sibling painting over a *native form
# control*: the band is negative so it can reach the margin past a code block's
# editor, and a form control sits below a negative-z-index sibling unless it asks
# for a positive one of its own. A task list is the only banded block whose own
# content is a row of bare controls, so hovering one drew the band over every
# checkbox in it and they came and went with the pointer.
BAND_OVER_CONTROL_ON = """(() => {
  const SEL = %s;
  const always = SEL.replace(':hover', ':not(.edi-never-hover)');
  let forced = 0;
  for (const sheet of document.styleSheets) {
    let rules;
    try { rules = sheet.cssRules; } catch (e) { continue; }
    for (let i = 0; i < rules.length; i++) {
      const rule = rules[i];
      if (rule.selectorText !== SEL) continue;
      window.__ediBandProbe = {
        sheet, index: i, selector: SEL, cssText: rule.style.cssText,
      };
      rule.selectorText = always;
      rule.style.setProperty('pointer-events', 'auto');
      forced++;
    }
  }
  const cb = document.querySelector('li[data-checked] > input[type=checkbox]');
  if (!cb) return { missing: true };
  const r = cb.getBoundingClientRect();
  const x = r.left + r.width / 2, y = r.top + r.height / 2;
  const stack = document.elementsFromPoint(x, y).map((el) => String(el.className).split(' ')[0]
    || el.tagName.toLowerCase());
  return {
    forced, at: { x: Math.round(x), y: Math.round(y) }, stack,
    zIndex: getComputedStyle(cb).zIndex,
    position: getComputedStyle(cb).position,
    // A pseudo-element is not an element, so the band cannot be named in a hit
    // test: it answers as the block that owns it, which is why what is asserted
    // is the whole run above the checkbox rather than the checkbox alone.
    bandZ: getComputedStyle(cb.closest('.block-visual-mode'), '::before').zIndex,
  };
})()""" % BAND_SELECTOR_JS

BAND_OVER_CONTROL_OFF = """(() => {
  const saved = window.__ediBandProbe;
  if (!saved) return { missing: true };
  const rule = saved.sheet.cssRules[saved.index];
  if (rule) { rule.selectorText = saved.selector; rule.style.cssText = saved.cssText; }
  delete window.__ediBandProbe;
  return { restored: true };
})()"""


def test_the_hover_band_does_not_hide_a_tasks_checkbox(window):
    """The band's `z-index: -1` and the task checkbox's `z-index: 1` are one rule.

    A task list is the one block type in the band's own list whose content is a
    row of bare native controls, and it is the one that lost: the band painted
    over every checkbox in the list, so they appeared and disappeared as the
    pointer crossed the block. The control cluster is the other end of the same
    contract (`z-index: 3`, never hidden), so the two are asserted together —
    a fix that only lifted the checkbox would leave the band free to swallow the
    next control, and a band that stopped being negative would stop reaching the
    margins the affordance exists for.
    """
    window._web.page().runJavaScript(
        "window.ediSetContent(%s); true" % json.dumps("- [ ] one\n- [x] two\n")
    )
    _wait(window, "(() => ({ c: document.querySelectorAll('li[data-checked] > input[type=checkbox]').length }))()",
          lambda d: d.get("c") == 2, timeout=20)

    try:
        probe = _dump(window, BAND_OVER_CONTROL_ON)
        assert not probe.get("missing"), "the document has no task checkbox to protect"
        assert probe["forced"] == 1, (
            "the band's own rule was not found in the loaded sheet, so nothing was "
            "banded and this would pass for the wrong reason: %r" % probe)
        assert probe["bandZ"] == "-1", (
            "the band must still be behind the block's content, or it covers the "
            "text: %r" % probe["bandZ"])

        # The checkbox itself, first in the stack: nothing between it and the
        # pointer, which is the hit-test form of "still visible".
        assert probe["stack"][0] == "input", probe
        # And the band below it. A pseudo-element is not an element, so the band
        # cannot be named in a hit test: it answers as the element whose stacking
        # context it is painted in, and that is `.ProseMirror` — one level up from
        # the block, which is where a `z-index: -1` sibling is supposed to land. So
        # the claim is "under the checkbox, and in the editor rather than in the
        # block", not a fixed neighbour: a band that had found its way back inside
        # the block would pass `stack[0] == 'input'` here and paint over the block's
        # own frame, which is what
        # `test_the_hover_band_does_not_paint_over_a_code_blocks_own_frame` catches.
        assert probe["stack"].index("ProseMirror") > 0, probe
        # And the declaration that is what puts it there. `z-index: 0` is not
        # enough — a form control needs a *positive* one to clear a negative
        # sibling — so the claim is about the value, not about being positioned.
        assert probe["zIndex"] == "1", probe
        assert probe["position"] == "relative", probe
    finally:
        # The window is session-scoped: a page left with the band permanently on
        # would hand every later test a document that is hovered.
        _dump(window, BAND_OVER_CONTROL_OFF)


# The band's other half again, and the half a hit test cannot answer: what it
# paints over *silently*. `:hover` still cannot be exercised, so the rule is
# rewritten into one that always matches, exactly as `BAND_OVER_CONTROL_ON` does
# — but the instrument has to change with it. Lifting `pointer-events` answers
# "what is on top of the checkbox", because a checkbox is a hit-test target; a
# 1px border is not, and neither is the transparent padding ring between a code
# block's border and its CodeMirror editor. So this one reads **pixels**, out of a
# real grab of the page, and compares the band on against the band off.
#
# It is that comparison which makes it a test of paint order and not a reading of
# the stylesheet: the two frames are the same document, one rule apart, and the
# question is not "what colour is the border" but "did the band change it".
#
# The bug it pins is where a `z-index: -1` element *lands*. It lands in the
# nearest ancestor stacking context, and a block that isolated itself trapped it
# in its own painting order, where a negative layer is step 2 — above the block's
# own background and border, below its content. Every other banded type hid that
# behind a child painting the whole inset; a code block's frame *is* its own, so
# hovering one painted `--block-hover` over its 1px border and over the 12px of
# padding around the editor. The chrome did not get covered — it was the band.
BAND_OVER_FRAME_ON = """(() => {
  const SEL = %s;
  const always = SEL.replace(':hover', ':not(.edi-never-hover)');
  let forced = 0;
  for (const sheet of document.styleSheets) {
    let rules; try { rules = sheet.cssRules; } catch (e) { continue; }
    for (let i = 0; i < rules.length; i++) {
      const rule = rules[i];
      if (rule.selectorText !== SEL) continue;
      window.__ediFrame = { sheet, index: i, selector: SEL, cssText: rule.style.cssText };
      rule.selectorText = always;
      forced++;
    }
  }
  return { forced };
})()""" % BAND_SELECTOR_JS

BAND_FRAME_POINTS = """(() => {
  const block = document.querySelector('.runnable-block');
  if (!block) return { missing: true };
  const host = block.querySelector('.code-editor-host');
  if (!host) return { noHost: true };
  const b = block.getBoundingClientRect();
  const h = host.getBoundingClientRect();
  const pm = getComputedStyle(document.querySelector('.ProseMirror'));
  const s = getComputedStyle(block);
  return {
    points: {
      // Sampled off the block's own box, because a band's frame problem is
      // exactly a disagreement between the block's box and what sits over it.
      borderLeft: [b.left + 0.5, b.top + b.height - 8],
      borderRight: [b.right - 1.5, b.top + b.height - 8],
      borderBottom: [b.left + 60, b.bottom - 1.5],
      // `.code-editor-host` declares no background of its own, so its own 12px of
      // padding is whatever is behind it: the block's surface while the band is
      // behind that, the band while it is not. Sampled *inside* the host's edge —
      // one pixel further out and this is the margin, which is banded either way
      // and would pass for the wrong reason.
      padLeft: [h.left + 6, h.top + h.height / 2],
      padTop: [h.left + 60, h.top + 3],
      // And the margin the affordance exists for, which must still be banded.
      marginLeft: [b.left - 20, b.top + b.height / 2],
      marginAbove: [b.left + 60, b.top - 2],
    },
    // Why, not only what: the band escapes one level up, and the block must not be
    // the thing that stops it. Every one of these is a way to become a stacking
    // context, which is the bug.
    pmIsolation: pm.isolation,
    block: {
      isolation: s.isolation, opacity: s.opacity, transform: s.transform,
      filter: s.filter, contain: s.contain, mixBlendMode: s.mixBlendMode,
      willChange: s.willChange, perspective: s.perspective,
      zIndex: s.zIndex, position: s.position,
    },
  };
})()"""

BAND_OVER_FRAME_OFF = """(() => {
  const saved = window.__ediFrame;
  if (!saved) return { missing: true };
  const rule = saved.sheet.cssRules[saved.index];
  if (rule) { rule.selectorText = saved.selector; rule.style.cssText = saved.cssText; }
  delete window.__ediFrame;
  return { restored: true };
})()"""


def _band_frame_pixels(window, points):
    """The colour at each named point, read out of a real grab of the page.

    A screenshot of a just-mutated DOM is a stale frame, so the caller settles
    first; what is *not* stale is a rule that has been rewritten in the loaded
    sheet, which is what both halves of this comparison turn on.
    """
    from PySide6.QtGui import QColor

    _pump_for(0.4)
    image = window._web.grab().toImage()
    out = {}
    for name, (x, y) in points.items():
        colour = QColor(image.pixelColor(int(x), int(y)))
        out[name] = (colour.red(), colour.green(), colour.blue())
    return out


# The band's fourth exclusion: not inside a revealed encrypted block. This one is
# answered by `matches()` rather than by pixels or a hit test, because the question
# is purely "does the shipped selector match this shape of DOM" — and because a
# revealed block needs a password to reach, which this harness has no way to supply.
# The DOM is built outside the editor for the same reason it cannot be reached in
# the document: ProseMirror owns its own subtree and discards what it did not put
# there, so a fixture inside it would be gone before it was read.
BAND_MATCHES_PROBE = """(() => {
  // The rule is found by its *stable* anchors — the band list up to
  // `.encrypted-block)` and the `:hover::before` tail — and its selector is then
  // read out of the sheet rather than spelled here. A probe that hardcoded the
  // whole selector reported a missing exclusion as "the rule is not in the sheet",
  // which sends the next person looking in the wrong place.
  const HEAD = '.ProseMirror > :is(.block-visual-mode, .mermaid, .runnable-block,'
    + ' .spreadsheet, .ss-plain, .encrypted-block)';
  const TAIL = ':hover::before';
  document.querySelectorAll('.edi-band-fixture').forEach((el) => el.remove());
  const root = document.createElement('div');
  root.className = 'edi-band-fixture';
  root.innerHTML = [
    '<div class="ProseMirror">',
    '  <div class="encrypted-block">',
    '    <div class="encrypted-block-reveal">',
    // The reveal's editor is `createBlockEditor` — the document's own factory — so
    // it marks its content exactly as the document does, and without the exclusion
    // this block was banded inside a block that already had a band of its own.
    '      <div class="ProseMirror encrypted-block-reveal-editor">',
    '        <div class="block-visual-mode">inner</div>',
    '      </div>',
    '    </div>',
    '  </div>',
    '  <div class="runnable-block has-code-lang">code</div>',
    '  <div class="runnable-block has-code-lang edi-block-mode">code in a mode</div>',
    '</div>',
  ].join('\\n');
  document.body.appendChild(root);

  let found = null;
  for (const sheet of document.styleSheets) {
    let rules; try { rules = sheet.cssRules; } catch (err) { continue; }
    for (const r of rules) {
      const sel = r.selectorText;
      if (sel && sel.startsWith(HEAD) && sel.endsWith(TAIL)) found = sel;
    }
  }
  if (!found) { root.remove(); return { missing: true }; }

  // `:hover` is never true under `matches()` and `::before` is not a target at all,
  // so both come off and what is left is the selector's own list and exclusions.
  const probe = found.replace(TAIL, '');
  const out = {};
  root.querySelectorAll('.block-visual-mode, .runnable-block, .encrypted-block').forEach((el) => {
    const where = el.closest('.encrypted-block-reveal-editor') ? 'inside reveal'
      : el.closest('.encrypted-block') ? 'encrypted block' : 'document';
    // **Every distinguishing class has to be its own key.** An earlier version
    // suffixed only on one of them, so a second fixture element reported itself as
    // a plain `document` block and overwrote the first — it turned the ordinary
    // block's `True` into its own `False`, which read as "the band stopped working"
    // rather than as two elements sharing a key.
    const state = el.classList.contains('edi-block-mode') ? ', in a mode' : '';
    out[where + state] = el.matches(probe);
  });
  root.remove();
  return { selector: found, probe, out };
})()"""


def test_the_hover_band_stays_out_of_a_revealed_encrypted_block(window):
    """One encrypted block, so an inner band can never be the answer.

    A revealed encrypted block holds exactly one block by design, and the pointer
    over it is unambiguously over the encrypted block — which has a band of its
    own, in its margin. The reveal's editor is built by the document's own factory,
    so its content carries the same `.block-visual-mode` the document's blocks do
    and the band matched it too: two bands, one of them a rectangle drawn *inside*
    a frame the reader is already looking into. The encrypted block keeps its band;
    only the nested one loses it, and the mode exclusion is unaffected.
    """
    probe = _dump(window, BAND_MATCHES_PROBE)
    assert not probe.get("missing"), (
        "the band's own rule is not in the loaded sheet, so this would pass for the "
        "wrong reason: %r" % probe)
    assert ":not(.encrypted-block-reveal-editor *)" in probe["selector"], (
        "the band must be able to say \"not inside a revealed encrypted block\", "
        "or it bands that block too: %s" % probe["selector"])
    out = probe["out"]
    assert out.get("document") is True, (
        "an ordinary block must still be banded: %r" % out)
    assert out.get("encrypted block") is True, (
        "the encrypted block keeps its own band — it is the block the pointer is "
        "over: %r" % out)
    assert out.get("inside reveal") is False, (
        "a revealed encrypted block's one block must not be banded: %r" % out)
    assert out.get("document, in a mode") is False, (
        "a block already in a mode keeps the accent rule instead: %r" % out)


def test_the_hover_band_does_not_paint_over_a_code_blocks_own_frame(window):
    """The band is behind every block, including the one it is attached to.

    `z-index: -1` lands in the nearest ancestor stacking context, so a band that
    was trapped in the block's own painted over the block's own `background` and
    `border` — the 1px frame a code block *is*, and the transparent padding ring
    around its editor. Measured here in pixels, band on against band off: the
    frame and the editor's own inset must be identical in both, and the margin
    must be the band. A fix that made the band positive would pass the first half
    and fail the second, and a fix that hid the frame without the band still
    reaching the margins would pass the second and fail the first.
    """
    window._web.page().runJavaScript(
        "window.ediSetContent(%s); true"
        % json.dumps("before\n\n```python\nprint(1)\n```\n\nafter\n")
    )
    _wait(window, "(() => ({ c: document.querySelectorAll('.runnable-block').length }))()",
          lambda d: d.get("c") == 1, timeout=20)

    try:
        geom = _dump(window, BAND_FRAME_POINTS)
        assert not geom.get("missing"), "the document has no code block"
        assert not geom.get("noHost"), "the code block has no CodeMirror editor"

        # Band off first: the page is in that state already, and measuring it before
        # anything is rewritten is what makes the second frame a comparison rather
        # than a second reading of the same rule.
        off_pixels = _band_frame_pixels(window, geom["points"])

        turned_on = _dump(window, BAND_OVER_FRAME_ON)
        assert turned_on["forced"] == 1, (
            "the band's own rule was not found in the loaded sheet, so nothing was "
            "banded and this would pass for the wrong reason: %r" % turned_on)
        on_pixels = _band_frame_pixels(window, geom["points"])

        frame = ("borderLeft", "borderRight", "borderBottom", "padLeft", "padTop")
        for name in frame:
            assert on_pixels[name] == off_pixels[name], (
                "the band painted over the code block's own %s: %r with the band, "
                "%r without it" % (name, on_pixels[name], off_pixels[name]))

        margin = ("marginLeft", "marginAbove")
        for name in margin:
            assert on_pixels[name] != off_pixels[name], (
                "the band no longer reaches %s, which is the whole affordance: %r"
                % (name, on_pixels[name]))

        # And the reason, so a failure names the mechanism rather than a hex. The
        # band is a `z-index: -1` child, so what it paints over is decided by the
        # nearest *ancestor* stacking context — `.ProseMirror` has to be one, and
        # the block must not be.
        assert geom["pmIsolation"] == "isolate", (
            "the band escapes into the editor, and .ProseMirror is what has to be "
            "the stacking context it escapes into: %r" % geom["pmIsolation"])
        trapping = {
            key: value for key, value in geom["block"].items()
            if key in ("isolation", "transform", "filter", "contain", "mixBlendMode",
                       "willChange", "perspective")
            and value not in ("none", "auto", "normal", "")
        }
        assert not trapping, (
            "a banded block must not be its own stacking context: the band would be "
            "trapped in it and paint over the block's own background and border "
            "instead of behind them: %r" % trapping)
        assert geom["block"]["opacity"] == "1", geom["block"]
    finally:
        # The window is session-scoped: a page left with the band permanently on
        # would hand every later test a document that is hovered.
        _dump(window, BAND_OVER_FRAME_OFF)


# The sheet's own controls, and the mode buttons they were competing with. §6.3
# moves a block's *actions* into its cluster and this is that rule finishing its
# job: three alignment buttons and "Use values" were left in a `.ss-tools` row
# inside the sheet, under the cluster rather than in it.
SHEET_CONTROLS = """(() => {
  const sheet = document.querySelector('#editor-container .spreadsheet');
  if (!sheet) return { missing: true };
  const cluster = sheet.querySelector('.block-controls');
  const tools = sheet.querySelector('.ss-tools');
  const where = (sel) => {
    const el = sheet.querySelector(sel);
    return {
      present: !!el,
      inCluster: !!(el && cluster && cluster.contains(el)),
      inTools: !!(el && tools && tools.contains(el)),
      // Which side of the sheet it sits on, from the sheet's own box.
      left: el
        ? Math.round(el.getBoundingClientRect().left
          - sheet.getBoundingClientRect().left)
        : null,
    };
  };
  return {
    hasCluster: !!cluster,
    hasTools: !!tools,
    align: where('.ss-tool-icon'),
    values: where('.ss-tool-view'),
    status: where('.ss-status'),
    resolve: where('.ss-tool-check'),
    modeButtons: cluster
      ? [...cluster.querySelectorAll('.block-control-representation, .block-control-form')]
          .map((b) => b.getAttribute('aria-label'))
      : [],
  };
})()"""


def _open_a_sheet(window):
    window._web.page().runJavaScript(
        "window.ediSetContent(%s); true"
        % json.dumps("| A | B |\n| --- | --- |\n| 1 | 2 |\n"))
    _wait(window, "(() => ({ t: !!document.querySelector('#editor-container .ss-plain') }))()",
          lambda d: d.get("t") is True, timeout=20)
    _dump(window, """(() => {
      const cell = document.querySelector('#editor-container .ss-plain-table td');
      cell.dispatchEvent(new MouseEvent('click',
        { bubbles: true, cancelable: true, button: 0, altKey: true }));
      return { clicked: true };
    })()""")
    _wait(window, "(() => ({ s: !!document.querySelector('#editor-container .spreadsheet') }))()",
          lambda d: d.get("s") is True, timeout=10)


def test_a_sheets_own_controls_stay_in_its_own_row_at_the_left(window):
    """The sheet's controls are in the sheet's row, and the cluster is mode-only.

    They were briefly moved into the block's cluster, on the argument that §6.3
    puts a block's actions there. That was wrong and it was tried rather than
    argued: the sheet's row is where the alignment controls have always lived,
    they are column-and-cell controls for a grid that is right there, and putting
    them in a hover pill at the block's right edge moved three controls a long way
    from the columns they act on to sit beside a **Source** button that has nothing
    to do with either.
    """
    _open_a_sheet(window)
    out = _dump(window, SHEET_CONTROLS)
    assert out["hasCluster"], "the sheet has no cluster"
    assert out["hasTools"], "the sheet lost its own control row"

    for name in ("align", "values", "resolve"):
        entry = out[name]
        assert entry["present"], f"{name} is gone"
        assert entry["inTools"], f"{name} left the sheet's own row for the cluster"
        assert not entry["inCluster"], f"{name} is in the cluster again"
        # Left of the readout, which is `margin-left: auto` and so takes the slack
        # in the row and pushes whatever follows it to the far right.
        assert entry["left"] is not None and entry["left"] < out["status"]["left"], (
            f"{name} is not at the left of the sheet's row: {entry}")

    # The one thing in that row that is not a control stays in it too.
    assert out["status"]["present"] and out["status"]["inTools"], (
        "the status readout belongs in the row: a hover-only readout is unreadable")

    # And the Resolve checkbox sits *beside* "Use values", which it answers for
    # the whole sheet rather than the selection — not stranded at the row's far
    # right, which is what "after the readout" put it at.
    assert out["resolve"]["left"] > out["values"]["left"], (
        f"the Resolve checkbox is not beside Use values: {out}")

    # The cluster is the block's, holds the block's modes and nothing else, and —
    # being an open sheet — its form control names where it *goes*, so `Visual`.
    assert out["modeButtons"] == ["Visual", "Source"], out["modeButtons"]


def test_a_plain_tables_cluster_uses_the_modes_own_vocabulary(window):
    """`Edit`, then `Source` — the same words every mode control uses, in the same
    order a diagram's are, because Source is always the right-most one.

    The table's forms were `Show as text` / `Show as sheet` and then `Text` /
    `Sheet`, both of which name the *rendering* and neither of which says which
    mode the block is in. So a table said "Sheet" where a diagram said "Edit",
    three surfaces had to be taught two vocabularies, and the chip had to
    special-case which of the two it was in. A spreadsheet **is** a table's edit mode
    — the form you change the table in, as a diagram's editing layer is the form
    you change a diagram in — so the app's own words are the right ones.
    """
    window._web.page().runJavaScript(
        "window.ediSetContent(%s); true" % json.dumps("| A | B |\n| --- | --- |\n| 1 | 2 |\n"))
    _wait(window, "(() => ({ t: !!document.querySelector('#editor-container .ss-plain') }))()",
          lambda d: d.get("t") is True, timeout=20)
    labels = _dump(window, """(() => {
      const t = document.querySelector('#editor-container .ss-plain');
      return { labels: [...t.querySelectorAll('.block-control-representation, .block-control-form')]
        .map((b) => b.getAttribute('aria-label')) };
    })()""")['labels']
    assert labels == ["Edit", "Source"], labels


def test_the_task_list_button_touches_only_the_block_under_the_caret(window):
    """One click on **Task list** turns one block into a task item, not the document.

    The report was a screenshot: a click on the toolbar's Task list button produced a
    **second copy of the whole document** immediately after the caret's block, complete
    with a second copy of every table and diagram, and no error anywhere.

    The cause was one line: the command's fallback built the new list from
    `range.parent`'s **entire** content, keeping the blocks outside the range as siblings
    *inside* the list, and then replaced only `range.start..range.end`. With the caret in
    any block but the first, "the whole parent" was the whole document.

    **Nothing in ProseMirror would have caught it**, which is why it was silent: a
    `NodeType.create` does not validate content, and `replaceWith` of a whole node takes
    the `fitsTrivially` path — where `block+` at the top level accepts anything
    block-shaped — so a `bullet_list` holding raw headings and paragraphs entered the
    document as valid content.

    This drives the real button on a document shaped like the one in the report (several
    blocks, a diagram, a table) with the caret in the **second** block, and asserts the
    document's block count is unchanged and the caret's block is the only list.
    """
    doc = ("Intro prose.\n\nSecond prose, where the caret is.\n\n"
           "| A | B |\n| --- | --- |\n| 1 | 2 |\n\n"
           "```mermaid\ngraph TD\n  A[Alpha]\n```\n")
    _dump(window, "(() => { window.ediSetContent(%s); return { d: 1 }; })()"
          % json.dumps(doc))
    _wait(window, "(() => ({ m: !!document.querySelector('#editor-container .mermaid svg') }))()",
          lambda d: d.get("m") is True, timeout=25)

    def _shape():
        return _dump(window, """(() => {
          const ed = document.querySelector('#editor-container > .ProseMirror');
          return {
            blocks: [...ed.children].map((el) => String(el.className).split(' ')[0]),
            items: [...ed.querySelectorAll('ul > li')].map((li) => li.textContent.slice(0, 24)),
            lis: ed.querySelectorAll('ul > li').length,
            tasks: [...ed.querySelectorAll('li[data-checked]')].length,
          };
        })()""")

    before = _shape()
    assert before["blocks"] == ["block-visual-mode", "block-visual-mode", "ss-plain",
                                "mermaid"], before

    # The caret in the **second** block: the first block is the one case where the whole
    # document and the blocks in range are the same set, which is why every unit test of
    # this command used a single-block document and passed.
    _dump(window, """(() => {
      const p = document.querySelectorAll('#editor-container > .ProseMirror p')[1];
      const range = document.createRange();
      range.setStart(p.firstChild, 0); range.collapse(true);
      const sel = getSelection(); sel.removeAllRanges(); sel.addRange(range);
      document.querySelector('#editor-container .ProseMirror').focus();
      return { caret: String(sel) };
    })()""")
    _settle(window)
    clicked = _dump(window, """(() => {
      const btn = document.querySelector('.toolbar-btn[title="Task list"]');
      if (!btn) return { missing: true };
      btn.click();
      return { clicked: true };
    })()""")
    assert not clicked.get("missing"), clicked

    after = _wait(window, """(() => {
      const ed = document.querySelector('#editor-container > .ProseMirror');
      return {
        blocks: [...ed.children].map((el) => String(el.className).split(' ')[0]),
        tasks: ed.querySelectorAll('li[data-checked]').length,
        items: [...ed.querySelectorAll('li[data-checked]')]
          .map((li) => li.textContent.slice(0, 30)),
        // **A block inside the list that is not an item** is the duplication's shape: the
        // old code kept the blocks outside the range as siblings *in* the list.
        strays: [...ed.querySelectorAll('ul > *:not(li)')].length,
        // **Counts, not the text**: the duplication put the whole document's text in
        // here, and a failure message that prints it prints a diagram's stylesheet with
        // it. What matters is whether the document's own words are there once or twice.
        firstPara: (ed.textContent.match(/Intro prose[.]/g) || []).length,
        labels: (ed.textContent.match(/Alpha/g) || []).length,
      };
    })()""", lambda d: d.get("tasks", 0) > 0, timeout=10)

    assert after["tasks"] == 1, f"one click, one task item: {after}"
    assert after["strays"] == 0, (
        f"a list holding anything but items is the duplication: {after}")
    assert after["items"] == ["Second prose, where the caret "], (
        f"and the item is the block the caret was in: {after}")
    assert len(after["blocks"]) == len(before["blocks"]), (
        f"the document grew by {len(after['blocks']) - len(before['blocks'])} blocks: {after}")
    assert after["blocks"].count("ss-plain") == 1 and after["blocks"].count("mermaid") == 1, (
        f"the table and the diagram are still one each: {after}")
    # **The text is the tell** — the duplication wrote the document out twice.
    assert after["firstPara"] == 1 and after["labels"] == 1, (
        f"the document's own words are in it {after['firstPara']} and {after['labels']} "
        f"times rather than once: {after}")


def test_a_block_marker_typed_in_front_of_a_paragraph_keeps_its_words(window):
    """`## ` in front of a paragraph converts it to a heading and **keeps its text**.

    The report was silent text loss: type a block marker at the start of a paragraph that
    already has words in it, and the words were gone. A block-start rule rebuilds the block
    from the text its regex matched, and a regex can only match what is **before the
    cursor** — so a marker typed in front of an existing paragraph replaced those words with
    nothing.

    Measured before the fix, in this four-block document with the caret at the start of the
    second paragraph: `## ` made a heading holding nothing, `- [ ] ` a task item holding
    nothing, ```` ```py ```` an empty code block, `---` a horizontal rule — four ways to
    delete a sentence by typing three characters.

    **A fence and a rule are whole-line constructs**, so they take the other decision: they
    *decline* when the line has more on it, which is what keeps ```` ```py ``` plus prose as
    the prose it is. The list rules keep the text, because for them it becomes the item's
    text.

    **Why `execCommand('insertText')` and not a key event.** This ProseMirror takes text
    from `keypress` (`editHandlers` has no `beforeinput` text path), so a genuine keystroke
    is the only real route into these rules — and a key event sent to the Qt window does not
    reach the page: measured, `qtbot.keyClick` left the document untouched, so a gate built
    on it would pass for a document that never received the marker at all.
    `document.execCommand('insertText')` goes through Chromium's own editing pipeline, which
    is what raises the `keypress`/`input` sequence the rules listen for, and it is therefore
    the real thing: the rules fired, the block converted, and the words stayed.
    """
    doc = "First para.\n\nSecond para.\n\n## Heading\n\nTail para.\n"

    def _load():
        _dump(window, "(() => { window.ediSetContent(%s); return { d: 1 }; })()"
              % json.dumps(doc))
        _wait(window, """(() => ({
          n: document.querySelectorAll('#editor-container > .ProseMirror > *').length,
        }))()""", lambda d: d.get("n") == 4, timeout=25)

    def _caret_at_start_of_second_paragraph():
        _dump(window, """(() => {
          const ed = document.querySelector('#editor-container > .ProseMirror');
          const p = ed.querySelectorAll('.block-visual-mode > p')[1];
          const range = document.createRange();
          range.setStart(p.firstChild, 0); range.collapse(true);
          const sel = getSelection(); sel.removeAllRanges(); sel.addRange(range);
          ed.focus();
          return { caret: String(sel) };
        })()""")
        _settle(window)

    def _type(marker):
        for ch in marker:
            typed = _dump(window, """(() => {
              const ed = document.querySelector('#editor-container .ProseMirror');
              const ok = document.execCommand('insertText', false, %s);
              return { ok, native: String(getSelection()).slice(0, 24) };
            })()""" % json.dumps(ch))
            assert typed["ok"] is True, (
                f"the page did not take {ch!r}, so this test is not typing: {typed}")
        return _read()

    def _read():
        out = _dump(window, """(() => {
          const ed = document.querySelector('#editor-container > .ProseMirror');
          return { blocks: [...ed.children].map((el) => {
            // A code block is a CodeMirror instance, not a `<pre>` — so the fence cases
            // need its own name or they read as '?'.
            const inner = el.querySelector(
              'h1,h2,h3,h4,h5,h6,p,pre,ul,blockquote,hr,.cm-editor');
            if (!inner) return '?';
            const kind = inner.classList.contains('cm-editor')
              ? 'code' : inner.tagName.toLowerCase();
            return kind + ':' + inner.textContent.slice(0, 24);
          }) };
        })()""")
        _settle(window)
        return out["blocks"]

    # **A heading**, the ordinary case: the words become the heading's words.
    _load()
    _caret_at_start_of_second_paragraph()
    heading = _type("## ")
    assert heading[1] == "h2:Second para.", (
        f"the marker converted the paragraph and kept its words: {heading}")
    assert len(heading) == 4, heading
    assert heading[0] == "p:First para." and heading[2] == "h2:Heading", heading
    assert heading[3] == "p:Tail para.", heading

    # **A fence on a line with prose after it**: nothing happens, because an opening fence
    # with prose on the same line is prose.
    _load()
    _caret_at_start_of_second_paragraph()
    fence = _type("```py ")
    assert fence[1] == "p:```py Second para.", (
        f"a fence on a line with prose must not convert the prose: {fence}")
    assert len(fence) == 4, fence

    # **A rule on a line with prose after it**, same decision.
    _load()
    _caret_at_start_of_second_paragraph()
    rule = _type("---")
    assert rule[1] == "p:---Second para.", (
        f"a rule is a whole line, so it must not swallow a paragraph: {rule}")
    assert len(rule) == 4, rule

    # **And the ordinary case still converts**: a marker on a line of its own, which is
    # what a fence is for and the half of the fence rule that must not regress.
    _dump(window, "(() => { window.ediSetContent(''); return { d: 1 }; })()")
    _wait(window, "(() => ({ n: document.querySelectorAll('#editor-container > .ProseMirror > *').length }))()",
          lambda d: d.get("n", 0) >= 1, timeout=25)
    _dump(window, """(() => {
      const ed = document.querySelector('#editor-container > .ProseMirror');
      const p = ed.querySelector('p');
      const range = document.createRange();
      range.setStart(p.firstChild || p, 0); range.collapse(true);
      const sel = getSelection(); sel.removeAllRanges(); sel.addRange(range);
      ed.focus();
      return { caret: String(sel) };
    })()""")
    _settle(window)
    alone = _type("```py ")
    assert alone[0].startswith("code:"), (
        f"a fence on a line of its own is still a fence: {alone}")


def test_an_open_sheet_is_not_marked_with_a_mode_bar(window):
    """A sheet wears the shared outline, never a bar of its own, and the chip says Edit.

    The bar was a 3px accent rule down the left edge, in `--warning` — and it read as a
    fault on an entirely ordinary state. It is gone for every mode; what says "this
    block is being worked in" is the shared **dashed** outline, which a sheet wears like
    anything else. What must not come back is a *second*, heavier mark on the sheet
    alone, so this asks the one question that is still separable: no `box-shadow`.
    """
    _open_a_sheet(window)
    out = _dump(window, """(() => {
      const sheet = document.querySelector('#editor-container .spreadsheet');
      const chip = document.querySelector('#status-mode');
      return {
        shadow: getComputedStyle(sheet).boxShadow,
        chip: (chip || {}).textContent || '',
        chipHidden: (chip || {}).hidden,
      };
    })()""")
    assert out["shadow"] in ("none", ""), (
        f"a sheet must not wear the accent bar: {out['shadow']!r}")
    # A spreadsheet is a table's *Edit* (§5.1), so the chip says the one word every
    # cycled operation uses — which it could not do while the forms had their own
    # vocabulary of renderings.
    assert out["chip"].startswith("Edit"), (
        f"the chip must use the cycle's vocabulary: {out['chip']!r}")


# §7.2's block-level indication. It has been `--warning` for a plain view,
# `--accent` for source and `--danger` for editing; the last of those put the same
# red on a diagram being edited that the delete dialog and the kanban bin use, and it
# was reported as an artifact twice. It is now a dashed accent outline, shared by
# every non-visual mode.
#
# The scan is deliberately broad — every computed background, border, outline and
# shadow across the editor, not just the one element — because both reports were "a
# red bar *somewhere*", and the first time round only the suspected element was
# measured, which is how the mermaid-only frame at a higher specificity survived.
RECORD_BAR_IS_NOT_RED = r"""(() => {
  const RED = /rgba?\((\d+),\s*(\d+),\s*(\d+)/;
  const hits = [];
  for (const el of document.querySelectorAll('#editor-container *')) {
    const cs = getComputedStyle(el);
    for (const prop of ['backgroundColor', 'borderLeftColor', 'borderRightColor',
                        'borderTopColor', 'borderBottomColor', 'boxShadow',
                        'outlineColor']) {
      const value = cs[prop];
      const m = RED.exec(value);
      if (!m) continue;
      const [r, g, b] = [Number(m[1]), Number(m[2]), Number(m[3])];
      if (r > 110 && r > g + 45 && r > b + 45) {
        hits.push({ cls: String(el.className).slice(0, 40), prop, v: value.slice(0, 40) });
      }
    }
  }
  const kindOf = (el) => {
    if (!el) return null;
    const cs = getComputedStyle(el);
    return { style: cs.outlineStyle, colour: cs.outlineColor,
             dashed: cs.outlineStyle === 'dashed',
             width: parseFloat(cs.outlineWidth) || 0 };
  };
  return {
    hits,
    visual: kindOf(document.querySelector('#editor-container .mermaid')),
    editing: kindOf(document.querySelector('#editor-container .mermaid-editing')),
    sheet: kindOf(document.querySelector('#editor-container .spreadsheet')),
    plain: kindOf(document.querySelector('#editor-container .ss-plain')),
    chip: (document.querySelector('#status-mode') || {}).textContent || '',
  };
})()"""


def test_a_block_in_a_non_visual_mode_is_never_marked_in_red(window):
    """Editing a diagram is the point of the mode, not a hazard.

    `--danger` is this app's destructive colour — the delete dialog's button, the
    kanban bin's dressing — so wearing it for "you are editing this diagram" made an
    ordinary state look like a fault, and it was reported as an artifact. Editing,
    Source and a table's sheet now share one **dashed** accent outline.
    """
    import json
    from backend.tests.window.mermaid_render import _render
    window._web.page().runJavaScript(
        "window.ediSetContent(%s); true"
        % json.dumps("| A | B |\n| --- | --- |\n| 1 | 2 |\n"))
    _wait(window, "(() => ({ t: !!document.querySelector('#editor-container .ss-plain') }))()",
          lambda d: d.get("t") is True, timeout=20)
    _dump(window, """(() => {
      const cell = document.querySelector('#editor-container .ss-plain-table td');
      cell.dispatchEvent(new MouseEvent('click',
        { bubbles: true, cancelable: true, button: 0, altKey: true }));
      return { clicked: true };
    })()""")
    _wait(window, "(() => ({ s: !!document.querySelector('#editor-container .spreadsheet') }))()",
          lambda d: d.get("s") is True, timeout=10)

    sheet = _dump(window, RECORD_BAR_IS_NOT_RED)
    assert not sheet["hits"], f"something in the editor is drawn in red: {sheet['hits']}"
    assert sheet["sheet"] and sheet["sheet"]["dashed"], (
        f"a sheet is a block being worked in, so it wears the shared mark: {sheet['sheet']}")
    # ...but the chip still names the state, in the cycle's vocabulary.
    assert sheet["chip"].startswith("Edit"), (
        f"the chip must name the state: {sheet['chip']!r}")

    _set_scheme(window, False)
    _render(window, FLOW)
    _dump(window, """(() => {
      const el = document.querySelector('.mermaid .mermaid-preview')
        || document.querySelector('.mermaid');
      el.dispatchEvent(new MouseEvent('click',
        { bubbles: true, cancelable: true, button: 0, altKey: true }));
      return { clicked: true };
    })()""")
    _wait(window, "(() => ({ e: !!document.querySelector('.mermaid-editing') }))()",
          lambda d: d.get("e") is True, timeout=15)

    # Whether the diagram's outline is dashed or solid here depends on whether the
    # render also *selected* it — and it is, because `_render` leaves a NodeSelection
    # on the block it inserted. That is the documented precedence (selection wins
    # over the mode), and it is the subject of the other test; what matters here is
    # that nothing red is on the page at all.
    during = _dump(window, RECORD_BAR_IS_NOT_RED)
    assert not during["hits"], f"something in the editor is drawn in red: {during['hits']}"
    assert during["editing"], "a diagram being edited should be marked somehow"
    assert during["editing"]["colour"] != "rgb(209, 36, 47)", during["editing"]


def test_a_table_as_a_sheet_is_marked_like_any_other_mode(window):
    """A sheet wears the shared dashed outline, and a plain-text table wears none.

    The sheet used to be the one block in a non-default state with **no mark at all**,
    on the reasoning that a spreadsheet is a rendering rather than an alternate
    document. That made the one mark answering "which block am I working in" answer
    differently per block type — a diagram being edited was dashed and a table being
    edited was not — and the sheet is the block where the reader is demonstrably
    working.

    Both halves matter. Including it costs nothing in meaning, because a table in
    plain text holds no record and so stays unmarked; that is the distinction the mark
    was carrying, and it is asserted here rather than assumed. The chip still names the
    state, because that is where "what" is answered and the outline only says "where".
    """
    import json
    window._web.page().runJavaScript(
        "window.ediSetContent(%s); true" % json.dumps("| A | B |\n| --- | --- |\n| 1 | 2 |\n"))
    _wait(window, "(() => ({ t: !!document.querySelector('#editor-container .ss-plain') }))()",
          lambda d: d.get("t") is True, timeout=20)
    _dump(window, """(() => {
      const b = document.querySelector('#editor-container .block-control-form');
      b.click();
      return { clicked: true };
    })()""")
    _wait(window, "(() => ({ s: !!document.querySelector('#editor-container .spreadsheet') }))()",
          lambda d: d.get("s") is True, timeout=10)

    out = _dump(window, RECORD_BAR_IS_NOT_RED)
    assert out["sheet"] and out["sheet"]["dashed"], (
        f"a sheet is a block being worked in, so it wears the shared mark: {out['sheet']}")
    assert out["chip"].startswith("Edit"), f"the chip must name the state: {out['chip']!r}"

    # **The other half**, and the one that keeps the inclusion free: a table left in
    # its default rendering holds no record, so it is not a block in a mode and wears
    # nothing. Without this the rule could be satisfied by marking every table.
    _dump(window, """(() => {
      const b = document.querySelector('#editor-container .block-control-form');
      b.click();
      return { clicked: true };
    })()""")
    _wait(window, "(() => ({ t: !!document.querySelector('#editor-container .ss-plain') }))()",
          lambda d: d.get("t") is True, timeout=10)
    plain = _dump(window, RECORD_BAR_IS_NOT_RED)
    assert plain["plain"] and plain["plain"]["style"] == "none", (
        f"a table in its default rendering is not a block in a mode: {plain['plain']}")


# The two outlines of the block-level vocabulary (block-selection.css §7.2): a **solid**
# accent outline means *selected*, a **dashed** one means *not being viewed as its
# document*.
#
# The selection half is checked by actually selecting, because the report was that
# `Ctrl+A` shows no indication at all on `spreadsheets.md` — and that turned out to
# be a bug in `selectionHighlightPlugin` rather than a missing style: it required a
# `TextSelection`, and `Ctrl+A` is an `AllSelection`.
BLOCK_OUTLINES = r"""(() => {
  const kindOf = (el) => {
    if (!el) return null;
    const cs = getComputedStyle(el);
    return {
      style: cs.outlineStyle,
      width: parseFloat(cs.outlineWidth) || 0,
      colour: cs.outlineColor,
      dashed: cs.outlineStyle === 'dashed',
      solid: cs.outlineStyle === 'solid',
    };
  };
  return {
    selected: [...document.querySelectorAll('#editor-container .edi-block-selected')].map(
      (el) => ({ cls: String(el.className).split(' ')[0], ...kindOf(el) })),
    nodeSelected: [...document.querySelectorAll('#editor-container .ProseMirror-selectednode')]
      .map((el) => ({ cls: String(el.className).split(' ')[0], ...kindOf(el) })),
    editing: [...document.querySelectorAll('#editor-container .mermaid-editing')].map(kindOf),
    source: [...document.querySelectorAll('#editor-container .block-source-mode')].map(kindOf),
    sourceOwnBorder: (() => {
      const el = document.querySelector('#editor-container .block-source-mode');
      return el ? getComputedStyle(el).borderTopColor : null;
    })(),
    sheet: kindOf(document.querySelector('#editor-container .spreadsheet')),
    accent: getComputedStyle(document.documentElement).getPropertyValue('--accent').trim(),
  };
})()"""


# A stand-in for the document the select-all report was made against: a document
# function block and three tables — one with masked fields, one full of formulas, one
# plain. It is inline rather than read from a file because the original was a scratch
# document, and a test that depends on a file nobody keeps is a test that quietly
# stops running.
SPREADSHEET_DOC = """```edi-formula
GREET(name) = CONCAT("Hello, ", name, "!")
```

| # | Provider | Username |
| --- | --- | --- |
| 1 | Hulu | !masked[ARcwSrKv6Gxz]{label="Hulu Username"} |

| Name | Amount | Running | Greeting |
| --- | ---: | --- | --- |
| Dan | 25.25 | =D2+C2 | =GREET(A2) |
| Renee | =B2+1 | 25.32 | =D2+C3 | =GREET(A3) |
| **Total** | **=SUM(B2:B3)** |  |  |

| Height | Width |
| --- | --- |
| 97.6 | 63.7 |
"""


def _spreadsheets(window):
    """Open :data:`SPREADSHEET_DOC`, the shape the select-all report was made on."""
    window._web.page().runJavaScript(
        "window.ediSetContent(%s); true" % json.dumps(SPREADSHEET_DOC))
    _wait(window, "(() => ({ t: !!document.querySelector('#editor-container .ss-plain') }))()",
          lambda d: d.get("t") is True, timeout=25)


def _accent_rgb(window):
    """The `--accent` of whichever scheme is loaded, as an `(r, g, b)` tuple."""
    raw = _dump(window, BLOCK_OUTLINES)["accent"]
    assert raw.startswith("#") and len(raw) == 7, f"unexpected --accent: {raw!r}"
    return tuple(int(raw[i:i + 2], 16) for i in (1, 3, 5))


def _outline_colour_rgb(colour):
    parts = colour.replace("rgb(", "").replace(")", "").split(", ")
    return tuple(int(v) for v in parts[:3])


# Selection is **split by what the browser can already express**: text keeps the
# browser's own highlight, and only atoms — a table, a diagram, a code block, which
# have no selectable text inside them — are marked.
#
# Marking every top-level block was tried, to make the two look alike, and it made
# them worse on both counts: an outline round ordinary paragraphs reads as a
# decorative border around running text, and because `.edi-block-selected::selection`
# erases the browser's highlight inside a marked block, marking everything erased the
# native selection across the whole document at once — everything selected, nothing
# visible as selected.
SELECTION_SPLIT_DOC = """A paragraph of ordinary prose.

- a list item
- another

| A | B |
| --- | --- |
| 1 | 2 |

```mermaid
graph TD
  A[Alpha]
```
"""


def test_selection_is_the_browsers_where_the_browser_can_do_it(window):
    """Text shows the selection highlight; only real objects get the block mark.

    **Expectation change, and deliberately: the table is no longer marked.** It used
    to be, and the two marks now mean different things. A diagram has nothing the
    browser can paint inside it, so a range across one shows *no highlight at all* and
    the outline is the only thing saying it is in the selection. A Visual table is
    mostly words in rows, so it is **text in a range** now — painted cell by cell from
    `--selection`, the same token prose uses.

    So the test asserts the two marks **differ in kind**, rather than listing which
    blocks carry which. A list would pass for a change that merely stopped marking
    tables, and for one that started marking everything the other way round; the claim
    is that a block the browser can express is not dressed like a block it cannot.

    The suppression rule is asserted to exist only for marked blocks (§3.6): it erases
    the browser's highlight inside a marked block, where the outline *is* the selection.
    A table that carried the class would have its new cell paint erased, and the change
    would silently do nothing.
    """
    window._web.page().runJavaScript(
        "window.ediSetContent(%s); true" % json.dumps(SELECTION_SPLIT_DOC))
    _wait(window, "(() => ({ m: !!document.querySelector('#editor-container .mermaid') }))()",
          lambda d: d.get("m") is True, timeout=25)

    _ctrl_key(window, "a")
    out = _wait(
        window,
        """(() => {
          const kindOf = (el) => {
            const cs = getComputedStyle(el);
            return { cls: String(el.className).split(' ')[0], solid: cs.outlineStyle === 'solid',
                     dashed: cs.outlineStyle === 'dashed',
                     width: parseFloat(cs.outlineWidth) || 0 };
          };
          const para = document.querySelector('#editor-container p');
          const list = document.querySelector('#editor-container li');
          const table = document.querySelector('#editor-container .ss-plain');
          const mermaid = document.querySelector('#editor-container .mermaid');
          return {
            marked: [...document.querySelectorAll('#editor-container .edi-block-selected')]
              .map(kindOf),
            paraMarked: para ? para.classList.contains('edi-block-selected') : null,
            listMarked: list ? list.classList.contains('edi-block-selected') : null,
            tableMarked: table ? table.classList.contains('edi-block-selected') : null,
            tableOutline: table ? kindOf(table) : null,
            tableCells: table ? table.querySelectorAll('th, td').length : 0,
            painted: [...document.querySelectorAll(
              '#editor-container .ss-plain-table .ss-cell-in-selection')].length,
            mermaidOutline: mermaid ? kindOf(mermaid) : null,
            paraSelection: (() => {
              if (!para) return null;
              let bg = null;
              for (const sheet of document.styleSheets) {
                let rules; try { rules = sheet.cssRules; } catch (e) { continue; }
                for (const r of rules) {
                  const sel = r.selectorText;
                  if (!sel || !r.style) continue;
                  if (!/::selection/.test(sel)) continue;
                  if (!/edi-block-selected/.test(sel)) continue;
                  bg = { sel: sel.slice(0, 60), bg: r.style.backgroundColor };
                }
              }
              return bg;
            })(),
          };
        })()""",
        lambda d: d.get("painted", 0) > 0, timeout=10)

    # The diagram is an object: marked, solid, 2px. The table is not marked at all and
    # its cells are painted — which is the whole of the difference between the two.
    assert [entry["cls"] for entry in out["marked"]] == ["mermaid"], out["marked"]
    assert out["mermaidOutline"]["solid"] and out["mermaidOutline"]["width"] >= 2, out
    assert out["tableMarked"] is False, (
        f"a Visual table is text in a range now, so it takes no block mark: {out}")
    assert out["painted"] == out["tableCells"] and out["tableCells"] > 0, (
        f"select-all should paint every cell of the table: {out}")

    # ...and the two marks differ in *kind*, which is the claim a list cannot check.
    tableOutline = out["tableOutline"] or {"solid": False, "width": 0}
    assert not (tableOutline["solid"] and tableOutline["width"] >= 2), (
        f"a Visual table must come back with no solid selection outline: {out}")
    assert not out["mermaidOutline"]["dashed"], out

    assert out["paraMarked"] is False, "a paragraph must keep the selection highlight"
    assert out["listMarked"] is False, "a list item must keep the selection highlight"

    # ...and the suppression rule is only ever about marked blocks, which is what keeps
    # the highlight alive everywhere else — including in the table's cells.
    assert out["paraSelection"] is not None, "the ::selection suppression is gone"
    assert "edi-block-selected" in out["paraSelection"]["sel"], out["paraSelection"]


PROSE_SELECTION = r"""(() => {
  const para = document.querySelector('#editor-container .ProseMirror p');
  if (!para) return { missing: true };
  const probe = document.createRange();
  probe.selectNodeContents(para);
  const node = probe.startContainer.childNodes[0];
  // `matches()` is an Element method, and the subject here is the *word*, so the
  // question is asked of the element the word sits in — which is exactly what a
  // `::selection` rule's compound selector means.
  const el = node && node.nodeType === 3 ? node.parentElement : node;
  const hits = [];
  for (const sheet of document.styleSheets) {
    let rules; try { rules = sheet.cssRules; } catch (e) { continue; }
    for (const r of rules) {
      const sel = r.selectorText;
      if (!sel || !r.style || sel.indexOf('::selection') < 0) continue;
      for (const part of sel.split(',')) {
        // A descendant combinator before the pseudo-element is what makes a rule
        // about the editor's own prose rather than about one block; put it back,
        // because `matches()` will not follow a selector that ends in one.
        const raw = part.replace(/::selection/g, '');
        const base = /\s$/.test(raw) ? raw.trim() + ' *' : raw.trim();
        if (!base || base === '*') continue;
        let applies = false;
        try { applies = !!el && el.matches(base); } catch (e) { applies = false; }
        if (!applies) continue;
        hits.push({
          base,
          color: r.style.backgroundColor || null,
          textColor: r.style.color || null,
        });
        break;
      }
    }
  }
  return {
    hits,
    selection: getComputedStyle(document.documentElement)
      .getPropertyValue('--selection').trim(),
    find: getComputedStyle(document.documentElement)
      .getPropertyValue('--find').trim(),
    scheme: document.documentElement.dataset.colorScheme || 'light',
  };
})()"""




def test_prose_selection_is_the_apps_own_colour(window):
    """Prose selection resolves to `--selection`, in both schemes.

    This is the cheapest thing in the selection work and the one with the
    longest reach: **the one thing every reader calls selected was the one thing
    with no token.** Nothing set a `::selection` background for editor prose, so
    it was Chromium's own `#3367d1`, while `--selection` was worn by the find
    chips, the grid's own cell range and the autocomplete's selected row — four
    unrelated things in one paint, and the obvious one absent from all of it.

    **The token is asserted, not a literal.** A palette change must move prose
    selection with everything else rather than fail this test, which is why the
    rule is compared against the resolved `--selection` and why the token's own
    value is checked to *differ* between the two schemes: one rule following
    `--selection` passes both, and a hard-coded colour fails the second scheme
    without the literal ever being written down here.
    """
    _dump(window, """(() => {
      window.ediSetContent("A paragraph of ordinary prose, long enough that a word "
                           + "of it can be selected.\\n");
      return { d: 1 };
    })()""")
    _wait(window, "(() => ({ p: !!document.querySelector('#editor-container .ProseMirror p') }))()",
          lambda d: d.get("p") is True, timeout=25)

    seen = {}
    for dark in (False, True):
        _set_scheme(window, dark)
        out = _wait(window, PROSE_SELECTION, lambda d: d.get("hits"), timeout=10)
        assert not out.get("missing"), out
        painted = [h for h in out["hits"] if h["color"]]
        assert painted, (
            f"no ::selection rule paints prose in the {out['scheme']} scheme: {out['hits']}")
        assert any(h["color"] == "var(--selection)" for h in painted), (
            f"prose selection is not painted from the --selection token: {painted}")
        # `--find` is *derived* from `--selection`, so a find chip and a prose
        # selection are the same paint today — which is the collision this phase
        # is about, and the reason the two are named rules rather than one.
        assert out["selection"], "the --selection token is gone"
        assert out["find"] == out["selection"], (out["find"], out["selection"])
        seen[out["scheme"]] = out["selection"]

    assert seen["light"] != seen["dark"], (
        f"--selection does not vary by scheme, so one rule cannot follow it: {seen}")


# ── A working state ───────────────────────────────────────────────────────────
# What the page looks like while a block is *producing* something: a live sheet, a
# diagram being edited, an unlocked block. Exactly one of them holds the page's focus
# path — and that is deliberately the *whole* of the claim. The rest of the document
# is ordinary prose while one of them is live.
#
# It used not to be the whole of it. A working state used to dim every other
# top-level block and refuse every press in it, on the claim that the rest of the
# document should be *inert* while the reader was producing something. That overlay
# is gone, and the gate below is the one that holds the line in its place.
WORKING_STATE_DOC = """Prose before the board.

```mermaid
graph TD
  A[Alpha] --> B[Beta]
```

| A | B |
| --- | --- |
| 1 | 2 |

Prose after the table.
"""

# Read out of the computed styles rather than the classes, because the classes are
# the intent and the styles are the claim. There is no opacity to read for dimming
# any more, so what is left to read is that **nothing is faded and nothing has taken
# the pointer away** — plus the two names the removed feature owned, read as
# absences, so that a rule coming back one declaration at a time fails here.
WORKING_STATE = r"""(() => {
  const editor = document.querySelector('#editor-container > .ProseMirror');
  if (!editor) return { missing: true };
  const describe = (el) => el === null ? null : (() => {
    const cs = getComputedStyle(el);
    return {
      cls: String(el.className).slice(0, 60),
      opacity: cs.opacity,
      pointerEvents: cs.pointerEvents,
      dimmed: el.classList.contains('edi-block-mode-dimmed'),
    };
  })();
  return {
    blocks: [...editor.children].map(describe),
    scroller: describe(document.querySelector('#editor-container')),
    dimOut: getComputedStyle(document.documentElement)
      .getPropertyValue('--dim-out').trim(),
  };
})()"""


def _alt_click_a_cell(window, selector):
    """Alt+click a cell **at its own centre**, so the press carries a real geometry.

    A `MouseEvent` built without coordinates is at (0, 0). The mode gesture names the
    block it acts on from the event's *target*, so that part reads the same either way
    — but the editor's own hit test reads the coordinates, and (0, 0) is the top-left
    corner of the window rather than the cell. Every real press has coordinates; this
    one had to be given them.
    """
    _dump(window, """(() => {
      const cell = document.querySelector(%s);
      const r = cell.getBoundingClientRect();
      const x = Math.round(r.left + r.width / 2), y = Math.round(r.top + r.height / 2);
      cell.dispatchEvent(new MouseEvent('click',
        { bubbles: true, cancelable: true, button: 0, altKey: true, clientX: x, clientY: y }));
      return { d: 1 };
    })()""" % json.dumps(selector))


def _open_a_working_state(window):
    """Open the first table in `WORKING_STATE_DOC` as a sheet, through Alt+click."""
    _dump(window, "(() => { window.ediSetContent(%s); return { d: 1 }; })()"
          % json.dumps(WORKING_STATE_DOC))
    _wait(window, "(() => ({ t: !!document.querySelector('#editor-container .ss-plain') }))()",
          lambda d: d.get("t") is True, timeout=25)
    _alt_click_a_cell(window, "#editor-container .ss-plain-table td")
    _wait(window, "(() => ({ s: !!document.querySelector('#editor-container .spreadsheet') }))()",
          lambda d: d.get("s") is True, timeout=15)


def test_a_working_state_leaves_the_rest_of_the_document_alone(window):
    """With a sheet live, every other block is ordinary prose.

    This is the gate for the overlay that was withdrawn, and it is the mirror image of
    the one it replaced. A working state used to dim every other top-level block and
    refuse every press in it, on the claim that the rest of the document should be
    *inert* while the reader was producing something. It never earned that: a sheet's
    own block view already claims its grid, and the exclusivity a working state needs
    is the record's — one focus path — rather than a scrim's.

    **Three things are asserted, and the third is the one a rule comes back through.**
    Nothing is faded, nothing has taken the pointer away, and neither name the removed
    feature owned exists any more: not the class on a block, and not the token in the
    stylesheet. A dimming rule restored one declaration at a time — the opacity, then
    the class — fails the first two; one restored wholesale, with the token brought
    back but the rule forgotten, fails the last.
    """
    _open_a_working_state(window)

    out = _dump(window, WORKING_STATE)
    assert not out.get("missing"), out

    # Four blocks: the sheet's own table, the paragraph before the board, the board,
    # and the paragraph after the table.
    assert len(out["blocks"]) == 4, out
    for entry in out["blocks"]:
        assert entry["opacity"] == "1", (
            f"a block is faded while a working state is live: {entry}")
        assert entry["pointerEvents"] != "none", (
            f"a block has taken the pointer away while a working state is live: {entry}")
        assert entry["dimmed"] is False, (
            f"the withdrawn overlay's class is back on a block: {entry}")
    assert out["dimOut"] == "", (
        f"the withdrawn overlay's token is back in the stylesheet: {out}")

    # The scroller is asserted separately, and it is about scrolling rather than about
    # this: a composer hanging below a short board has to stay reachable.
    assert out["scroller"]["opacity"] == "1", out
    assert out["scroller"]["pointerEvents"] != "none", out


# ── An unlocked block is a working state ──────────────────────────────────────
# Everything below is about one reclassification: a reveal used to be a per-block,
# non-exclusive closure living in a node view, and is now the page's one focus path —
# the same slot a diagram's edit mode and a table's sheet occupy. The gates below are
# what that earns, and the three edges it creates.
THREE_PARAGRAPHS = "Opening the door.\n\nThe window.\n\nThe end.\n"

BLOCK_PASSWORD = "clipboard-gate-password"


def _encrypt_block_with(window, needle, password=BLOCK_PASSWORD, nth=None):
    """Encrypt the block whose text contains `needle`, through the app's own menu.

    The menu, not a caret: Edit ▸ Encrypt… acts on the selection,
    and a synthetic click does not move a ProseMirror selection in this harness. The
    context menu resolves its target through `blockPosForElement`, the app's one
    DOM→position authority, so right-clicking is both deterministic and the gesture a
    reader uses. See `_encrypt_and_reveal` for the rest of the path.
    """
    # Right-click and take the item **in one task**. The menu is a popover that a
    # press outside dismisses, so reading it from a second round trip can find it
    # already gone — which is not a claim about anything. The items it saw come back
    # in the result so a failure says what was on offer.
    offered = _dump(window, """(() => {
      const editor = %s;
      // By its own words, or by position when the rendered text is not the markdown
      // being looked for — a table's `textContent` is its cells, not its pipes.
      const block = %s === null
        ? [...editor.children].find((el) => el.textContent.indexOf(%s) >= 0)
        : editor.children[%s];
      if (!block) return { missing: true };
      const rect = block.getBoundingClientRect();
      const x = Math.round(rect.left + 40), y = Math.round(rect.top + rect.height / 2);
      const at = document.elementFromPoint(x, y) || block;
      for (const type of ['mousedown', 'contextmenu', 'mouseup']) {
        at.dispatchEvent(new MouseEvent(type,
          { bubbles: true, cancelable: true, button: 2, buttons: 2, clientX: x, clientY: y }));
      }
      const items = [...document.querySelectorAll('.edi-context-menu button')]
        .map((b) => b.textContent.trim());
      const item = [...document.querySelectorAll('.edi-context-menu button')]
        .find((b) => b.textContent.trim() === 'Encrypt…');
      if (!item) return { items };
      item.click();
      return { items };
    })()""" % (OUTER_EDITOR,
                "null" if nth is None else str(nth),
                json.dumps(needle),
                "null" if nth is None else str(nth)))
    assert not offered.get("missing"), (
        "no such block to encrypt: %r" % (offered,))
    assert "Encrypt…" in offered.get("items", []), (
        "the block's context menu offered no way to encrypt it: %r" % (offered,))
    # One dialog: the label (left blank), then the password asked twice.
    _wait(window, "(() => ({ t: (document.querySelector('.edi-dialog-title') || {}).textContent }))()",
          lambda d: (d.get("t") or "") == "Encrypt block", timeout=10)
    _dump(window, """(() => {
      for (const input of document.querySelectorAll('.edi-dialog-input[type="password"]')) {
        input.value = %s;
      }
      [...document.querySelectorAll('.edi-dialog-actions button')]
        .find((b) => b.textContent.trim() === 'Encrypt').click();
      return { d: 1 };
    })()""" % json.dumps(password))
    _wait(window,
          """(() => ({ r: !!document.querySelector('#editor-container .encrypted-block-reveal') }))()""",
          lambda d: d.get("r") is True, timeout=20)


def test_opening_a_block_takes_the_pages_one_working_state(window):
    """Unlocking marks the block like any other working state, and touches nothing else.

    Three claims in one test because they are one gesture:

    - **The rest of the document is left alone.** An unlocked block used to dim every
      other top-level block, which was the withdrawn overlay again: an open block is
      *one working state among the blocks*, not a scrim over the page.
    - **The block wears the shared dashed outline** and the chip names the state, and
      its cluster offers **Lock** rather than Unlock. The old 3px accent bar was standing
      in for "open", which the two-mark vocabulary had no slot for; adding the block
      to `INTERACTIVE_BLOCKS` gives it the same mark as a source form, an edited
      diagram and a sheet, so there is one outline to read rather than two.
      **Lock is the whole of the way out, because the row carries one control for
      this step and not two** — an `Unlock ▸` / `Lock ▾` button stood beside the
      generated one doing the same act, and only the generated one is repainted by
      the record. The words are this block's own too: a diagram's axis is
      `Edit`/`Done`, and one that read "Edit" here is the diagram's vocabulary
      again.
    - The **other** paragraph holds nothing and is marked nothing, which is what makes
      the dashed one the only outline on the page and therefore readable at a glance.
    """
    _dump(window, "(() => { window.ediSetContent(%s); return { d: 1 }; })()"
          % json.dumps(THREE_PARAGRAPHS))
    _wait(window, "(() => ({ p: !!document.querySelector('#editor-container p') }))()",
          lambda d: d.get("p") is True, timeout=25)
    _encrypt_block_with(window, "Opening the door.")

    out = _wait(window, r"""(() => {
      const reveal = document.querySelector('.encrypted-block-reveal');
      // The block holding the record, found the way a reader finds it: from the
      // reveal up to the block that owns it. There is no class naming the block that
      // holds the record any more — the outline is the mark, and it is read below.
      const el = reveal && reveal.closest('.encrypted-block');
      return ({
      others: [...document.querySelectorAll('#editor-container > .ProseMirror > *')]
        .filter((other) => other !== el)
        .map((other) => ({ cls: String(other.className).slice(0, 60),
                           opacity: getComputedStyle(other).opacity })),
      held: el === null ? [] : [(() => {
          const cs = getComputedStyle(el);
          return { dashed: cs.outlineStyle === 'dashed', width: parseFloat(cs.outlineWidth) || 0,
                   open: !!el.querySelector('.encrypted-block-reveal'),
                   buttons: [...el.querySelectorAll('.block-control')]
                     .map((b) => b.getAttribute('aria-label')),
                   // The block's **own** row, direct child only: an open reveal is a
                   // nested block editor inside this element and its blocks carry
                   // clusters of their own, which a descendant query counts.
                   interaction: [...el.querySelectorAll(
                     ':scope > .block-controls .block-control-interaction')]
                     .map((b) => b.getAttribute('aria-label')) };
        })()],
      // The bar that used to stand in for "open" is gone.
      bar: (() => {
        const r = document.querySelector('.encrypted-block-reveal');
        if (!r) return null;
        const cs = getComputedStyle(r);
        return { width: cs.borderLeftWidth, colour: cs.borderLeftColor };
      })(),
      chip: (document.querySelector('#status-mode') || {}).textContent || '',
    });
    })()""", lambda d: d.get("held"), timeout=10)

    assert len(out["held"]) == 1, out
    assert len(out["others"]) == 2, out
    for entry in out["others"]:
        assert entry["opacity"] == "1", (
            "unlocking takes the page's focus path and nothing else: %r" % (out,))
    assert out["held"][0]["open"], out
    assert out["held"][0]["dashed"] and out["held"][0]["width"] >= 2, (
        f"an open block should wear the shared dashed mode outline: {out}")
    assert out["held"][0]["interaction"] == ["Lock"], (
        f"the block's own row must carry exactly one control for its edit step, and "
        f"that one must read Lock while the block is open: {out}")
    accent = _accent_rgb(window)
    assert out["bar"] is not None and float(out["bar"]["width"].replace("px", "")) < 3, (
        f"the accent bar is standing in for a mark that now exists: {out}")
    assert _outline_colour_rgb(out["bar"]["colour"]) != accent, (
        f"the left bar is still painted in --accent: {out}")
    assert out["chip"].startswith("Unlocked"), (
        f"the chip names the state and this block is in one — in this block's own "
        f"words, which are not a diagram's: {out}")


def test_opening_a_second_block_takes_the_focus_path_from_the_first(window):
    """One at a time — and now the *second* one is reachable, which is the point.

    The rule is two blocks': one holds the page's focus path, and taking it hands it over.
    Which half of that was which used to be worth saying, because the first half was enforced
    by refusing: an open block dimmed every other block, and a press in the dimmed region was
    refused by `frontend/editor/blocks/press.ts`. That scrim is gone, so a second block **can** now be opened
    while one is open — and what happens is not that nothing occurs but that the first block
    locks itself, which is the rule the focus path always enforced and the one the refusal
    was only ever standing in for.

    Asserted as the behaviour that actually is, and through the real gesture: the second
    block's own **Source** control is pressed, the second block opens into its markdown, and
    the block that was open is closed. A version of this that only checked the first block
    locked would pass for a close button; a version that only checked the second block
    opened would pass for no exclusivity at all.

    What is genuinely given up is comparing two secrets side by side — and it was given up
    when the scrim went, which is the honest trade: one open block is still one open block,
    and a reader who wants two can have them without the document going dead around them.
    """
    _dump(window, "(() => { window.ediSetContent(%s); return { d: 1 }; })()"
          % json.dumps(THREE_PARAGRAPHS))
    _wait(window, "(() => ({ p: !!document.querySelector('#editor-container p') }))()",
          lambda d: d.get("p") is True, timeout=25)
    _encrypt_block_with(window, "Opening the door.")

    _wait(window, r"""(() => ({
      open: document.querySelectorAll('.encrypted-block-reveal').length,
    }))()""", lambda d: d.get("open") == 1, timeout=15)

    # **The press that takes the focus path**: a click on another block's own `Source`
    # control. Called directly rather than dispatched at the point, because the cluster
    # is `pointer-events: none` until the block is hovered — a press aimed at the
    # button's centre hit-tests *past* it into the paragraph, which is the one
    # mechanism this repo has the sharpest scar about.
    _dump(window, """(() => {
      const editor = document.querySelector('#editor-container > .ProseMirror');
      const other = [...editor.children]
        .find((el) => el.textContent.indexOf('The window.') >= 0);
      if (!other) return { missing: 'block' };
      const btn = other.querySelector('.block-control-representation');
      if (!btn) return { missing: 'control' };
      const before = document.querySelectorAll('.encrypted-block-reveal').length;
      btn.click();
      return { control: btn.getAttribute('aria-label'), revealsBefore: before };
    })()""")

    # **Waited on, not read**: closing a reveal persists the plaintext back into the
    # envelope first, and that is `crypto.subtle`, so the hand-over is not over when
    # the second block's source form is on screen — it is over when the first is gone.
    handed = _wait(window, r"""(() => ({
      open: document.querySelectorAll('.encrypted-block-reveal').length,
      sources: document.querySelectorAll(
        '#editor-container > .ProseMirror > .block-source-mode').length,
    }))()""",
        lambda d: d.get("sources") == 1 and d.get("open") == 0, timeout=20)
    assert handed["open"] == 0, (
        "the block that was open keeps the focus path after another block takes it: %r"
        % (handed,))
    assert handed["sources"] == 1, handed

    # ...and the block that took it keeps the way out it always had: its source
    # form's own **Visual** button, in the same right-margin cluster every block's
    # mode controls live in.
    _dump(window, """(() => {
      const done = document.querySelector(
        '#editor-container > .ProseMirror > .block-source-mode .block-control-representation');
      if (!done) return { missing: 'exit' };
      done.click();
      return { label: done.getAttribute('aria-label') };
    })()""")
    left = _wait(window, r"""(() => ({
      sources: document.querySelectorAll(
        '#editor-container > .ProseMirror > .block-source-mode').length,
      open: document.querySelectorAll('.encrypted-block-reveal').length,
    }))()""", lambda d: d.get("sources") == 0, timeout=15)
    assert left["open"] == 0, (
        f"leaving the source form handed the focus path back to nothing: {left}")


def test_closing_a_block_commits_what_was_typed_into_it(window):
    """Type into an open block, close it, unlock it again: the text is still there.

    This is the 600 ms debounce, and it is the edge that "one working state at a time"
    creates. Edits in a reveal persist on a timer (`schedulePersist`), and **closing is
    what flushes it** — so a close that skipped the flush would leave the block looking
    perfectly locked and quietly drop the last half-second of typing.

    The close is made the way a reader can make it. §2.4's own wording is "opening a
    second block locks the first", and since inertness makes every other block
    unreachable while one is open, that gesture does not exist any more; **the commit
    rule is the same on every route out**, which is what this exercises, and what a
    future automatic lock would have to honour.

    Read back by **unlocking again with its password**, because the only thing that can
    tell "the edit survived" from "the state object still looks right" is the text.
    """
    _dump(window, "(() => { window.ediSetContent(%s); return { d: 1 }; })()"
          % json.dumps(THREE_PARAGRAPHS))
    _wait(window, "(() => ({ p: !!document.querySelector('#editor-container p') }))()",
          lambda d: d.get("p") is True, timeout=25)
    _encrypt_block_with(window, "Opening the door.")

    _dump(window, """(() => {
      const el = document.querySelector('.encrypted-block-reveal p');
      el.textContent = 'Typed into the first secret.';
      el.closest('.ProseMirror').dispatchEvent(new Event('input', { bubbles: true }));
      return { d: 1 };
    })()""")

    # Close it without giving the debounce time to fire on its own, which is the whole
    # point: a plain wait here would make the test pass for a close that does nothing.
    _dump(window, """(() => {
      const btn = document.querySelector('.encrypted-block .block-control-interaction');
      btn.click();
      return { d: 1 };
    })()""")
    closed = _wait(window, """(() => ({
      open: document.querySelectorAll('.encrypted-block-reveal').length,
    }))()""", lambda d: d.get("open") == 0, timeout=15)
    assert closed["open"] == 0, closed

    # Unlock again through the real dialog and read what came back.
    _dump(window, """(() => {
      document.querySelector('.encrypted-block .block-control-interaction').click();
      return { d: 1 };
    })()""")
    _wait(window, """(() => ({
      dialog: (document.querySelector('.edi-dialog-title') || {}).textContent || '',
    }))()""", lambda d: d.get("dialog", "").startswith("Show encrypted block"), timeout=10)
    _dump(window, """(() => {
      document.querySelector('.edi-dialog-input').value = %s;
      [...document.querySelectorAll('.edi-dialog-actions button')]
        .find((b) => b.textContent.trim() === 'Unlock').click();
      return { d: 1 };
    })()""" % json.dumps(BLOCK_PASSWORD))
    back = _wait(window, r"""(() => ({
      open: document.querySelectorAll('.encrypted-block-reveal').length,
      text: [...document.querySelectorAll('.encrypted-block-reveal p')]
        .map((p) => p.textContent).join(' | ').slice(0, 80),
    }))()""", lambda d: d.get("open") == 1, timeout=20)
    assert "Typed into the first secret." in back["text"], (
        f"the edit did not survive being locked: {back}")


def test_a_sheet_inside_a_reveal_keeps_the_block_open(window):
    """The chain's own gate: a working state two levels deep does not lock its parent.

    This is the case §2.4a exists for, and the case the old one-slot arbitration got
    wrong by construction: opening a sheet inside an open block would have released the
    **outer** editor's record, and releasing that record *is* locking the block — so the
    common case of a sheet inside a reveal would close the thing it lives in.

    Two things hold at once, and they are the claim:

    - the **sheet** is a working state of the reveal's own document, and the sheet opens
      at all;
    - the **encrypted block holding it** stays **open**, and wears **no border of its
      own**, because the reader is not in there.

    The second is the one a per-editor implementation gets wrong by taking one step too
    close, and it is said in the only way a reader can: **exactly one edit border on the
    page**, and it is round the block being worked in. Two nested working states used to
    show two, which is the one thing a mark that claims "you are working here" is not
    allowed to do. It is counted from the computed outline rather than from the class
    list, because the claim is about what is drawn.

    The dimming that used to make each document recede around its own working state is
    gone, and the border is what is left of that vocabulary: one mark, on one block.
    """
    _dump(window, "(() => { window.ediSetContent(%s); return { d: 1 }; })()"
          % json.dumps("Opening the door.\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\n\nThe end.\n"))
    _wait(window, "(() => ({ p: !!document.querySelector('#editor-container .ss-plain') }))()",
          lambda d: d.get("p") is True, timeout=25)
    # Encrypt the **table**, so the reveal is a document with a table in it and the
    # sheet below is a working state genuinely two levels deep.
    _encrypt_block_with(window, "", nth=1)

    # A table in the *reveal's* editor, made a sheet by the same gesture as anywhere else.
    inner = _wait(window, """(() => ({
      table: !!document.querySelector('.encrypted-block-reveal .ss-plain'),
      outer: document.querySelectorAll('#editor-container > .ProseMirror > .ss-plain').length,
    }))()""", lambda d: d.get("table") is True, timeout=10)
    assert inner["outer"] == 0, (
        f"the table should be inside the reveal, not in the document: {inner}")
    _alt_click_a_cell(window, ".encrypted-block-reveal .ss-plain-table td")

    out = _wait(window, r"""(() => {
      const editor = document.querySelector('#editor-container > .ProseMirror');
      const block = document.querySelector('#editor-container .encrypted-block');
      return {
        open: !!document.querySelector('.encrypted-block-reveal'),
        sheet: !!document.querySelector('.encrypted-block-reveal .spreadsheet'),
        blockMarked: block.classList.contains('edi-block-mode'),
        blockEditing: block.classList.contains('edi-block-mode-editing'),
        // The outer document is *not* receded: the withdrawn overlay's whole claim
        // was that a working state two levels down reaches out and dims the prose
        // around the block that holds it.
        outerFaded: [...editor.children].filter(
          (el) => getComputedStyle(el).opacity !== '1').length,
        // **Every edit border on the page, and whose it is.** Read from the computed
        // outline, because "one border" is a claim about what is drawn and the class list
        // is only the route to it.
        marks: [...document.querySelectorAll(
          '.edi-block-mode-editing, .edi-block-mode-form')].map((el) => {
          const style = getComputedStyle(el);
          return {
            sheet: !!el.closest('.encrypted-block-reveal'),
            style: style.outlineStyle,
            width: parseFloat(style.outlineWidth) || 0,
          };
        }),
        blockOutline: getComputedStyle(block).outlineStyle,
      };
    })()""", lambda d: d.get("sheet") is True, timeout=15)

    assert out["open"], f"the block was closed out from under its own sheet: {out}"
    assert out["blockMarked"], (
        f"the block holding the sheet is still a block in a mode: {out}")
    assert not out["blockEditing"], (
        f"the block holding the sheet is not where the reader is: {out}")
    assert out["outerFaded"] == 0, (
        f"a working state two levels down does not reach the outer document: {out}")

    drawn = [m for m in out["marks"] if m["style"] == "dashed" and m["width"] >= 2]
    assert len(drawn) == 1 and drawn[0]["sheet"], (
        "a working state inside a working state must draw exactly one edit border, round "
        f"the block being worked in — not one round each: {out}")
    assert out["blockOutline"] != "dashed", (
        f"the block holding the sheet is not where the reader is: {out}")


def test_a_revealed_blocks_controls_are_in_the_pages_gutter(window):
    """An inner block's row is in the same column as every other row, and pressable.

    The reveal's editor has no gutter of its own, so its blocks' strips had no width and
    the row sat on the inner block's edge — inside the reveal's frame, and half under the
    encrypted block's own strip, which is painted above the reveal's editor. The second
    button of an inner table's row was the outer strip, not the button.

    Also asked here, because it is the same reveal: an encrypted table opens **without
    the table selected**. A document with no text used to start on a `NodeSelection`.
    """
    _dump(window, "(() => { window.ediSetContent(%s); return { d: 1 }; })()"
          % json.dumps("Intro.\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\n\nThe end.\n"))
    _wait(window, "(() => ({ p: !!document.querySelector('#editor-container .ss-plain') }))()",
          lambda d: d.get("p") is True, timeout=25)
    _encrypt_block_with(window, "", nth=1)
    _wait(window, "(() => ({ t: !!document.querySelector('.encrypted-block-reveal .ss-plain') }))()",
          lambda d: d.get("t") is True, timeout=10)
    assert _dump(window, INSTALL_REVEAL).get("rules"), "no reveal rules to install"

    out = _dump(window, r"""(() => {
      window.ediReveal();
      for (const el of document.querySelectorAll(
        '.encrypted-block-reveal .ProseMirror > *, .encrypted-block-reveal .block-controls')) {
        el.classList.add('edi-reveal');
      }
      const box = (el) => el.getBoundingClientRect();
      const page = document.querySelector('#editor-container > .ProseMirror > :first-child');
      const inner = document.querySelector('.encrypted-block-reveal .ss-plain');
      const strip = inner.querySelector(':scope > .block-controls');
      const pill = strip.querySelector('.block-control-pill');
      const s = box(strip), b = box(inner);
      const gutterAt = document.elementFromPoint(s.right - 4, b.top + b.height / 2);
      const out = {
        pagePill: box(page.querySelector(':scope > .block-controls > .block-control-pill')).left,
        pageStrip: box(page.querySelector(':scope > .block-controls')).right,
        pill: box(pill).left,
        strip: s.right,
        gutter: gutterAt === strip || strip.contains(gutterAt),
        buttons: [...pill.querySelectorAll('button')].map((btn) => {
          const r = box(btn);
          const at = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
          return at === btn || btn.contains(at);
        }),
        selected: inner.classList.contains('ProseMirror-selectednode'),
      };
      window.ediUnreveal();
      return out;
    })()""")

    assert abs(out["pill"] - out["pagePill"]) <= 1, (
        f"an inner block's row is not in the column every other row is in: {out}")
    assert abs(out["strip"] - out["pageStrip"]) <= 1, (
        f"an inner block's strip does not reach the page's edge: {out}")
    assert out["gutter"], (
        f"the gutter beside an inner block is not that block's strip: {out}")
    assert out["buttons"] and all(out["buttons"]), (
        f"an inner block's button is not the thing under its own centre: {out}")
    assert not out["selected"], (
        f"the encrypted table opened selected: {out}")


# A document with one of every kind of draggable block in it, so the gate below can ask
# each question about the same page: prose text (a word, a whole paragraph, a range across
# two), and an object the reader picks up whole (a diagram, a table).
# Three tables and a formula block: the shape of the document the deselect report was made
# against (`spreadsheets.md`). **Inline rather than read from that file**, because a test that
# depends on a file nobody keeps is a test that quietly stops running — and the shape is all
# that matters here: three tables, no textblock anywhere, which is what makes the document
# the hard case.
TABLE_ONLY_DOC = """```edi-formula
GREET(name) = CONCAT("Hello, ", name, "!")
```

| # | Provider | Username |
| --- | --- | --- |
| 1 | Hulu | one |
| 2 | Netflix | two |

| Name | Order | Amount |
| --- | --- | --- |
| Dan | 1 | 25.25 |
| Renee | 2 | 25.32 |
| John | 3 | 50 |

| Height | Width | Depth |
| --- | --- | --- |
| 97.6 | 63.7 | 5.1 |
"""

DRAG_GATE_DOC = """Ordinary prose, with a word worth dragging.

A second paragraph, so a range can cross a block boundary.

| A | B |
| --- | --- |
| 1 | 2 |

```mermaid
graph TD
  A[Alpha]
```
"""

# Start a drag from `selector`, the way Chromium starts one: a real `DataTransfer` on a real
# `DragEvent`, thrown at the element the pointer is on, with the pointer's own coordinates
# so ProseMirror can find the position under it. What comes back is whether the drag was
# refused (`defaultPrevented`) and **what, if anything, the app put in the transfer** — the
# second is the load-bearing reading, because a drag that is cancelled and a drag that
# happens to be ignored look identical from the page while only one of them is stoppable.
_DRAG_START = r"""(() => {
  const el = document.querySelector(%s);
  if (!el) return { missing: true };
  const box = el.getBoundingClientRect();
  const transfer = new DataTransfer();
  const event = new DragEvent('dragstart', {
    bubbles: true, cancelable: true, dataTransfer: transfer,
    clientX: box.left + box.width / 2,
    clientY: box.top + Math.min(box.height / 2, 12),
  });
  el.dispatchEvent(event);
  return {
    refused: event.defaultPrevented,
    types: Array.from(transfer.types),
    html: transfer.getData('text/html'),
    text: transfer.getData('text/plain'),
  };
})()"""

# Click a block, the way a reader clicks one: press and release on it, at a point inside
# its own box. For an atom this is what makes the editor hold the block as a node rather
# than put a caret in it.
_CLICK_BLOCK = r"""(() => {
  const el = document.querySelector(%s);
  if (!el) return { missing: true };
  const box = el.getBoundingClientRect();
  const options = { bubbles: true, cancelable: true, button: 0,
                    clientX: box.left + Math.min(box.width / 2, 40),
                    clientY: box.top + Math.min(box.height / 2, 12) };
  el.dispatchEvent(new MouseEvent('mousedown', options));
  el.dispatchEvent(new MouseEvent('mouseup', options));
  return { clicked: true };
})()"""

# Select characters of `selector`'s text, the way the range in `_reveal_selection` does: a
# DOM range, then a settle, because ProseMirror reads the browser's selection
# asynchronously and a range that exists is not yet a selection the editor will act on.
# Offsets are into the paragraph's first text node, which is what a plain prose paragraph
# has; `whole=True` takes the lot, which is the whole-block case the gate below is about.
_SELECT_TEXT = r"""(() => {
  const el = document.querySelector(%s);
  if (!el) return { missing: true };
  const node = el.firstChild;
  if (!node || node.nodeType !== 3) return { noText: true };
  const range = document.createRange();
  // Clamped in the page rather than in Python: an offset past the end of the text node is
  // an `IndexSizeError` in a `Range`, not a short range.
  const last = node.textContent.length;
  range.setStart(node, Math.min(%d, last));
  range.setEnd(node, Math.min(%d, last));
  const sel = getSelection();
  sel.removeAllRanges();
  sel.addRange(range);
  const editor = document.querySelector(%s);
  if (editor) editor.focus();
  return { selected: String(sel), length: node.textContent.length };
})()"""

# The prose blocks of `DRAG_GATE_DOC`, and the editor they live in — a block with a mode
# is a node view, so a paragraph is `div.block-visual-mode > p` rather than the `p` a reader
# would guess from the source.
DRAG_PARAGRAPH = "#editor-container > .ProseMirror > .block-visual-mode > p"
DRAG_EDITOR = "#editor-container > .ProseMirror"


def _select_text(window, selector, start, end=None, editor=DRAG_EDITOR):
    """Put a real text selection over `selector`, and let the editor see it."""
    stop = end if end is not None else 10 ** 6
    out = _dump(window, _SELECT_TEXT
                % (json.dumps(selector), start, stop, json.dumps(editor)))
    assert not out.get("missing") and not out.get("noText"), out
    _settle(window)
    return out


def _select_across_two_paragraphs(window):
    """Select from the first paragraph's first character to the second's last."""
    out = _dump(window, r"""(() => {
      const [a, b] = document.querySelectorAll(
        '#editor-container > .ProseMirror > .block-visual-mode > p');
      if (!a || !b) return { missing: true };
      const range = document.createRange();
      range.setStart(a.firstChild, 0);
      range.setEnd(b.firstChild, b.firstChild.textContent.length);
      const sel = getSelection();
      sel.removeAllRanges();
      sel.addRange(range);
      document.querySelector('#editor-container > .ProseMirror').focus();
      return { selected: String(sel) };
    })()""")
    assert not out.get("missing"), out
    _settle(window)
    return out


def test_dragging_a_whole_block_starts_no_drag(window):
    """Whole-block drag and drop is withdrawn: nothing about a block can be picked up.

    **It was never Chromium's.** Chromium supplies the drag mechanism and nothing else;
    what a block dragged is ProseMirror's `dragstart`, which serialises the selection into
    the transfer, and its `drop`, which puts it back — and this app never wrote either. The
    report that came out of it: a block dragged into an open reveal became a **second
    encrypted block inside the first** (`view.dragging` is null in the other editor, so the
    drop re-parses the payload and inserts a copy, ciphertext and all). That copy is not
    reachable now, because a drag that never starts has no drop.

    So the claim under test is the only one that can be made about a gesture the engine
    will not let us synthesise end to end: **the drag itself never begins, and the transfer
    is empty** — there is nothing for any other editor, or any other application, to take.
    Read from the transfer rather than from a class list, because "nothing was put in it"
    is the load-bearing half.

    **And the gate discriminates**, which is the other half of the claim: a word inside a
    paragraph still drags, with its text in the transfer. A gate that refused every drag
    would pass every refusal below and be worth nothing.
    """
    _dump(window, "(() => { window.ediSetContent(%s); return { d: 1 }; })()"
          % json.dumps(DRAG_GATE_DOC))
    _wait(window, "(() => ({ m: !!document.querySelector('#editor-container .mermaid svg') }))()",
          lambda d: d.get("m") is True, timeout=25)

    # **A word inside a paragraph** — the browser's own gesture, and the one case kept.
    word = _select_text(window, DRAG_PARAGRAPH, 0, 8)
    assert word["selected"] == "Ordinary", word
    allowed = _dump(window, _DRAG_START % json.dumps(DRAG_PARAGRAPH))
    assert not allowed.get("missing"), allowed
    assert allowed["refused"] is False, (
        f"dragging text inside a block is the browser's own gesture: {allowed}")
    assert "Ordinary" in allowed["text"], (
        f"and it carries the text it was started on: {allowed}")

    # **The whole paragraph**, selected as text rather than as a node — the case a rule
    # that only looked at the selection *type* would wave through.
    whole = _select_text(window, DRAG_PARAGRAPH, 0)
    assert whole["selected"].startswith("Ordinary prose"), whole
    refused = _dump(window, _DRAG_START % json.dumps(DRAG_PARAGRAPH))
    assert refused["refused"] is True, (
        f"a whole paragraph is a block, and blocks do not drag: {refused}")
    assert refused["types"] == [] and refused["html"] == "", (
        f"and nothing was put in the transfer for any drop to use: {refused}")

    # **A range across two paragraphs**: refused for the same reason, one step earlier.
    across = _select_across_two_paragraphs(window)
    assert "Ordinary" in across["selected"] and "second paragraph" in across["selected"], (
        f"the range really does reach into the next paragraph: {across}")
    dragged = _dump(window, _DRAG_START % json.dumps(DRAG_PARAGRAPH))
    assert dragged["refused"] is True and dragged["types"] == [], (
        f"a selection that carries block boundaries is not text inside a block: {dragged}")

    # **A block picked up as an object.** A diagram is an atom, and a click is what makes
    # ProseMirror hold one as a node — so this is a selection a reader can really be in.
    clicked = _dump(window, _CLICK_BLOCK % json.dumps("#editor-container .mermaid"))
    assert not clicked.get("missing"), clicked
    held = _wait(window, """(() => {
      const node = document.querySelector('#editor-container .ProseMirror-selectednode');
      return { held: node ? node.className.split(' ')[0] : null };
    })()""", lambda d: d.get("held") is not None, timeout=10)
    assert held["held"] == "mermaid", f"the diagram is the block held as an object: {held}"
    drag = _dump(window, _DRAG_START % json.dumps("#editor-container .mermaid"))
    assert not drag.get("missing"), drag
    assert drag["refused"] is True and drag["types"] == [] and drag["html"] == "", (
        f"a diagram is a block, and it does not drag: {drag}")

    # **Everything selected** — `Ctrl+A`, which is an `AllSelection`: every block in the
    # document, and so two blocks a reader would be dragging at once. Started from each of
    # the objects in turn, because the gate answers about the selection and not about the
    # element the pointer is on.
    _dump(window, "(() => { document.querySelector(%s).focus(); return { focused: true }; })()"
          % json.dumps(DRAG_EDITOR))
    _dump(window, """(() => {
      for (const type of ['keydown', 'keyup']) {
        document.dispatchEvent(new KeyboardEvent(type, {
          key: 'a', code: 'KeyA', keyCode: 65, which: 65,
          ctrlKey: true, metaKey: true, bubbles: true, cancelable: true }));
      }
      return { sent: true };
    })()""")
    everything = _wait(window, """(() => ({
      cells: document.querySelectorAll('#editor-container .ss-cell-in-selection').length,
      blocks: document.querySelectorAll('#editor-container .edi-block-selected').length,
      nodes: document.querySelectorAll('#editor-container .ProseMirror-selectednode').length,
    }))()""", lambda d: d.get("cells", 0) > 0, timeout=10)
    assert everything["cells"] > 0 and everything["blocks"] > 0, (
        f"select-all really did take the table's text and the blocks around it: {everything}")
    diagram = _dump(window, _DRAG_START % json.dumps("#editor-container .mermaid"))
    assert diagram["refused"] is True and diagram["types"] == [], (
        f"everything selected is blocks, and none of it drags: {diagram}")
    # **The table.** A `dragstart` dispatched on the block element is a press on the table's
    # *own* surface rather than inside a cell, and the plain view claims only the cells now
    # (the deselect fix), so this one reaches the drag gate and is refused outright. The
    # claim is the same either way — **the transfer is empty**, so there is no payload for any
    # drop anywhere — and `refused` is now the stronger reading of it.
    table = _dump(window, _DRAG_START % json.dumps("#editor-container .ss-plain"))
    assert table["refused"] is True, (
        f"a press on the table's own surface is refused like any other: {table}")
    assert table["types"] == [] and table["html"] == "" and table["text"] == "", (
        f"and a drag from the table carries nothing either: {table}")

    # **Nothing moved.** A withdrawn gesture that still moved the document would have been
    # worth knowing about before this gate was written.
    end_state = _dump(window, """(() => {
      const editor = document.querySelector(%s);
      return {
        blocks: [...editor.children].map((el) => el.className.split(' ')[0]),
        text: editor.textContent.slice(0, 60),
      };
    })()""" % json.dumps(DRAG_EDITOR))
    assert end_state["blocks"] == ["block-visual-mode", "block-visual-mode", "ss-plain",
                                   "mermaid"], end_state
    assert end_state["text"].startswith("Ordinary prose"), end_state


def test_dragging_an_encrypted_block_copies_nothing_into_a_reveal(window):
    """The reported case, as far as it can be driven: the payload does not exist.

    An encrypted block dragged from the document into an open reveal became a copy of
    itself, ciphertext and all, nested in the plaintext it was dropped into. A real
    cross-editor drag cannot be synthesised here, so the claim is the one that makes the
    copy unreachable: **the drag that would carry the block never begins and the transfer
    is empty**, in the document *and* from inside the open reveal, so there is nothing a
    drop in either editor could insert.
    """
    _encrypt_and_reveal(window, "A secret worth keeping.\n\nNot this one.\n",
                        "A secret worth keeping.")

    outside = _dump(window, _DRAG_START % json.dumps("#editor-container .encrypted-block"))
    assert not outside.get("missing"), outside
    assert outside["refused"] is True and outside["types"] == [] and outside["html"] == "", (
        f"the sealed block itself does not drag, so it cannot be copied into a reveal: {outside}")

    _reveal_selection(window, "A secret worth keeping.")
    inside = _select_text(window, "#editor-container .encrypted-block-reveal p", 0, 8,
                          editor="#editor-container .encrypted-block-reveal .ProseMirror")
    assert inside["selected"] == "A secret", inside
    text_drag = _dump(window, _DRAG_START
                      % json.dumps("#editor-container .encrypted-block-reveal p"))
    assert not text_drag.get("missing"), text_drag
    assert text_drag["refused"] is False and "A secret" in text_drag["text"], (
        f"and the text inside a reveal still drags as text, like anywhere else: {text_drag}")

    sealed = _wait(window, """(() => ({
      sealed: document.querySelectorAll('#editor-container .encrypted-block').length,
      nested: document.querySelectorAll(
        '#editor-container .encrypted-block .encrypted-block').length,
      open: document.querySelectorAll('#editor-container .encrypted-block-reveal').length,
      text: document.querySelector('#editor-container .encrypted-block-reveal').textContent,
    }))()""", lambda d: d.get("nested") == 0, timeout=10)
    assert sealed["sealed"] == 1, f"the sealed block is still itself: {sealed}"
    assert sealed["open"] == 1, f"and the reveal it was opened into is still open: {sealed}"


def test_switching_tabs_commits_what_was_typed_into_an_open_block(window):
    """Type into an unlocked block, walk to another tab and back, unlock: it is there.

    **The third route out of a working state, and the one that needed new machinery.**
    A reveal has three: the **Lock** button, another block taking the page's one focus
    path, and **the editor's document being replaced under it**. The first two go
    through `closeReveal`, which awaits the persist before it tears anything down, and
    both are covered by the gate above. The third had no way to: `view.updateState`
    destroys the node views of the document it is leaving *synchronously*, and writing
    the plaintext back is `crypto.subtle`'s asynchronous work — so the write always
    landed after the document it belonged to had gone.

    That was not merely a lost edit. `persist` built its transaction from
    `this.view.state`, which by then was the *incoming* document, and the position was
    one belonging to the outgoing one — so a tab switch could replace an unrelated node
    in the tab being switched **to**. `persist` now refuses a write whose block is not
    still the block at that position, and `BlockEditor.setMarkdown`/`applyState` wait
    for the flush so the ordinary case never reaches the guard at all.

    Driven by the gestures, because the distinction is the whole of it: **clicking
    another tab commits** (that document is stored and the reader is coming back to
    it), while **replacing a document from outside discards** (nothing to come back
    to). Two tests, because one of them passing says nothing about the other.
    """
    _dump(window, "(() => { window.ediSetContent(%s); return { d: 1 }; })()"
          % json.dumps(THREE_PARAGRAPHS))
    _wait(window, "(() => ({ p: !!document.querySelector('#editor-container p') }))()",
          lambda d: d.get("p") is True, timeout=25)
    _dump(window, "(() => { window.ediMenuCommand('new'); return { d: 1 }; })()")
    _wait(window, "(() => ({ n: document.querySelectorAll('#tabbar .tab').length }))()",
          lambda d: d.get("n", 0) >= 2, timeout=15)
    # The blank tab `new` made is now the active one, so the document the block lives
    # in is loaded into *it* — and there is nothing pending to discard on the way,
    # which is why this is a load into an empty tab rather than over a live one.
    _dump(window, "(() => { window.ediSetContent(%s); return { d: 1 }; })()"
          % json.dumps(THREE_PARAGRAPHS))
    _wait(window, "(() => ({ p: !!document.querySelector('#editor-container p') }))()",
          lambda d: d.get("p") is True, timeout=25)

    _encrypt_block_with(window, "Opening the door.")
    _dump(window, """(() => {
      const el = document.querySelector('.encrypted-block-reveal p');
      el.textContent = 'Typed into the first secret.';
      el.closest('.ProseMirror').dispatchEvent(new Event('input', { bubbles: true }));
      return { d: 1 };
    })()""")

    # Straight to another tab, without giving the 600 ms debounce time to fire on its
    # own — which is the whole point, since a plain wait would make a switch that
    # commits nothing look like one that does.
    switched = _wait(window, """(() => {
      const tabs = [...document.querySelectorAll('#tabbar .tab')];
      const other = tabs.find((t) => !t.classList.contains('active'));
      if (!other) return { missing: true, n: tabs.length };
      other.click();
      return { n: tabs.length };
    })()""", lambda d: d.get("missing") is not True, timeout=10)
    _wait(window, """(() => ({
      opens: document.querySelectorAll('.encrypted-block-reveal').length,
      tabs: [...document.querySelectorAll('#tabbar .tab')]
        .map((t) => t.classList.contains('active')),
    }))()""", lambda d: d.get("opens") == 0 and d.get("tabs", []).count(False) == 1,
          timeout=15)

    # Back. The block is locked again, because the other tab is a working state now —
    # and unlocking it is the only thing that can tell "the edit survived" from
    # "the state object still looks right".
    back = _dump(window, """(() => {
      const other = [...document.querySelectorAll('#tabbar .tab')]
        .find((t) => !t.classList.contains('active'));
      other.click();
      return { d: 1 };
    })()""")
    assert back is not None
    _dump(window, """(() => {
      document.querySelector('.encrypted-block .block-control-interaction').click();
      return { d: 1 };
    })()""")
    _wait(window, """(() => ({
      dialog: (document.querySelector('.edi-dialog-title') || {}).textContent || '',
    }))()""", lambda d: d.get("dialog", "").startswith("Show encrypted block"), timeout=10)
    _dump(window, """(() => {
      document.querySelector('.edi-dialog-input').value = %s;
      [...document.querySelectorAll('.edi-dialog-actions button')]
        .find((b) => b.textContent.trim() === 'Unlock').click();
      return { d: 1 };
    })()""" % json.dumps(BLOCK_PASSWORD))
    got = _wait(window, """(() => ({
      text: [...document.querySelectorAll('.encrypted-block-reveal p')]
        .map((p) => p.textContent),
    }))()""", lambda d: d.get("text"), timeout=15)
    assert any("Typed into the first secret" in t for t in got["text"]), (
        f"a tab switch dropped the last half-second of typing in the block: {got}")


def test_replacing_a_document_discards_its_pending_typing(window):
    """Loading a document over a tab throws away what that tab had not saved.

    The half of the pair above that is the opposite decision, and it is here because
    "make tab switches commit" is easy to over-apply. A tab being **left** has
    somewhere to be left *for* — it is stored, and the reader is coming back — so a
    half-second of typing has to be written into it first. A document being
    **replaced** (the file on disk reopening over the tab, the shell loading a document
    into it) has nowhere to go: the old document is being discarded whole, so
    committing into it would be writing to something about to be thrown away, and
    *waiting* for that write would make an operation that is otherwise instantaneous
    take as long as a crypto round trip.

    So this route **cancels** the pending commit instead of making it, which is also
    what keeps the replacement synchronous — a property the whole test harness relies
    on, since a `_dump` that loads a document is followed immediately by one that
    reads it back. That timing is asserted here rather than assumed: the probe runs in
    the same turn as the load.
    """
    _dump(window, "(() => { window.ediSetContent(%s); return { d: 1 }; })()"
          % json.dumps(THREE_PARAGRAPHS))
    _wait(window, "(() => ({ p: !!document.querySelector('#editor-container p') }))()",
          lambda d: d.get("p") is True, timeout=25)
    _encrypt_block_with(window, "Opening the door.")
    _dump(window, """(() => {
      const el = document.querySelector('.encrypted-block-reveal p');
      el.textContent = 'Never written back.';
      el.closest('.ProseMirror').dispatchEvent(new Event('input', { bubbles: true }));
      return { d: 1 };
    })()""")

    replaced = _dump(window, """(() => {
      window.ediSetContent('A different document entirely.\\n');
      // Same turn as the load, on purpose: if the replacement waited on a crypto
      // round trip, the document read back here would still be the old one.
      return {
        text: document.querySelector('#editor-container').textContent,
        locked: document.querySelectorAll('.encrypted-block-reveal').length,
      };
    })()""")
    assert "different document" in replaced["text"], (
        "loading a document did not land synchronously, so anything reading the "
        f"document on the next line of its own script sees the previous one: {replaced}")
    assert replaced["locked"] == 0, replaced


def test_a_source_block_is_not_a_working_state(window):
    """Opening a block's Source takes the working state and hands it over.

    A sheet is a *producing* state — it has a selection surface of its own — and a source
    form is a *reading* state: the reader is looking at the block's own document. So the
    two are not the same kind of thing, and the gesture that leaves a sheet is the one
    that enters a source form rather than a second sheet.
    """
    _open_a_working_state(window)
    # Out of the sheet, and into a paragraph's Source instead. **Not** undo: a form
    # is plugin state rather than a document edit — that is the whole of what the
    # record bought — so there is nothing in the history to take it back with.
    _alt_click_a_cell(window, "#editor-container .spreadsheet .ss-grid td")
    _wait(window, "(() => ({ p: !!document.querySelector('#editor-container .ss-plain') }))()",
          lambda d: d.get("p") is True, timeout=15)
    _dump(window, """(() => {
      const para = document.querySelector('#editor-container > .ProseMirror > .block-visual-mode p');
      const r = para.getBoundingClientRect();
      const x = Math.round(r.left + 12), y = Math.round(r.top + r.height / 2);
      const at = document.elementFromPoint(x, y) || para;
      at.dispatchEvent(new MouseEvent('click',
        { bubbles: true, cancelable: true, button: 0, altKey: true }));
      return { d: 1 };
    })()""")
    source = _wait(window, """(() => ({
      src: !!document.querySelector('#editor-container .block-source-mode'),
      sheet: document.querySelectorAll('#editor-container .spreadsheet').length,
    }))()""", lambda d: d.get("src") is True, timeout=10)
    assert source["src"], source
    assert source["sheet"] == 0, (
        "the sheet handed the working state over rather than sitting under it: %r" % source)


def test_a_press_in_the_document_does_not_damage_the_grid_holding_a_selection(window):
    """The grid's own selection is the grid's business, whatever the reader does outside it.

    This was half of "a dimmed document cannot take a second selection", and that test went
    with the overlay. Its *other* half is still true and still worth a gate: the temptation
    for any rule of that shape is to put `pointer-events: none` on the editor or the scroller
    rather than on a block, which would reach the *focused* block's grid as well — and a
    reader who had a cell selected would find the selection gone and the grid deaf.

    So the claim is the narrower one: the grid's `anchor`/`active`/`extra` and its
    `.ss-range` / `.ss-selected` / `.ss-active` classes are the reader's work, and a press in
    the paragraph above or below the sheet leaves them exactly where they were. **Focus does
    follow the press** — that is ordinary editing, and refusing it was the overlay's doing.
    """
    _open_a_working_state(window)

    # Click a cell first, so the grid has a real selection to lose.
    _dump(window, """(() => {
      const cell = document.querySelector('#editor-container .spreadsheet .ss-grid td:nth-child(2)');
      const r = cell.getBoundingClientRect();
      const x = Math.round(r.left + r.width / 2), y = Math.round(r.top + r.height / 2);
      const at = document.elementFromPoint(x, y) || cell;
      for (const type of ['mousedown', 'mouseup', 'click']) {
        at.dispatchEvent(new MouseEvent(type,
          { bubbles: true, cancelable: true, button: 0, clientX: x, clientY: y }));
      }
      return { d: 1 };
    })()""")
    grid = _wait(window, """(() => {
      const grid = document.querySelector('#editor-container .spreadsheet .ss-grid');
      if (!grid) return { missing: true };
      return {
        focused: document.activeElement === grid,
        range: grid.querySelectorAll('td.ss-range').length,
        selected: grid.querySelectorAll('td.ss-selected').length,
        active: grid.querySelectorAll('td.ss-active').length,
      };
    })()""", lambda d: d.get("range", 0) > 0, timeout=10)
    assert grid["focused"] and grid["active"], grid

    # A real press on a paragraph above the sheet and on the one below it. The two
    # paragraphs are picked out by their own wrapper — a *board* also has `<p>` elements
    # inside it, and pressing one of those would be a different test.
    def _paragraph(index):
        return _dump(window, """(() => {
          const els = [...document.querySelectorAll(
            '#editor-container > .ProseMirror > .block-visual-mode')]
            .map((el) => el.querySelector('p')).filter(Boolean);
          const el = els[%d];
          if (!el) return { missing: true, count: els.length };
          const r = el.getBoundingClientRect();
          const x = Math.round(r.left + 12), y = Math.round(r.top + r.height / 2);
          const at = document.elementFromPoint(x, y) || el;
          for (const type of ['mousedown', 'mouseup', 'click']) {
            at.dispatchEvent(new MouseEvent(type,
              { bubbles: true, cancelable: true, button: 0, clientX: x, clientY: y }));
          }
          return { at: at.className || at.tagName, x, y, count: els.length };
        })()""" % index)

    assert _paragraph(0).get("count") == 2, (
        "expected a paragraph on each side of the sheet: %r" % _paragraph(0))
    for index in (0, 1):
        assert not _paragraph(index).get("missing"), _paragraph(index)

    after = _dump(window, """(() => {
      const grid = document.querySelector('#editor-container .spreadsheet .ss-grid');
      return {
        focused: document.activeElement === grid,
        range: grid.querySelectorAll('td.ss-range').length,
        selected: grid.querySelectorAll('td.ss-selected').length,
        active: grid.querySelectorAll('td.ss-active').length,
      };
    })()""")
    assert after["range"] == grid["range"], f"the grid's selection moved: {after}"
    assert after["selected"] == grid["selected"], f"the grid's selection moved: {after}"
    assert after["active"] == grid["active"], f"the grid's active cell moved: {after}"


def test_ctrl_c_copies_the_cells_when_a_sheet_is_live_and_the_document_when_it_is_not(window):
    """`Ctrl+C` follows the selection, and the selection is the grid's.

    The user-visible payoff of §2.3, and it comes from **the collapse on entry**
    rather than from any change to `editCopy`: taking a sheet's form collapses the
    document selection (`setBlockModeAt`), so `editCopy`'s own
    `if (view.state.selection.empty) return` turns every document command into a
    no-op and the grid's handlers get the key. That is why the copy is TSV of the
    selected cells rather than three paragraphs of the document around the table —
    and the second half is what says the collapse is not permanent.
    """
    from PySide6.QtGui import QGuiApplication
    _open_a_working_state(window)

    _dump(window, """(() => {
      const cell = document.querySelector('#editor-container .spreadsheet .ss-grid td:nth-child(2)');
      const r = cell.getBoundingClientRect();
      const x = Math.round(r.left + r.width / 2), y = Math.round(r.top + r.height / 2);
      const at = document.elementFromPoint(x, y) || cell;
      for (const type of ['mousedown', 'mouseup', 'click']) {
        at.dispatchEvent(new MouseEvent(type,
          { bubbles: true, cancelable: true, button: 0, clientX: x, clientY: y }));
      }
      return { d: 1 };
    })()""")
    _wait(window, """(() => ({
      n: document.querySelectorAll('#editor-container .spreadsheet .ss-grid td.ss-range').length,
    }))()""", lambda d: d.get("n", 0) > 0, timeout=10)
    # Grow it to more than one cell, because the claim is about *TSV*: a one-cell
    # range copies one cell and proves nothing about the tab-separated form.
    _dump(window, """(() => {
      const grid = document.querySelector('#editor-container .spreadsheet .ss-grid');
      grid.focus();
      for (const key of ['ArrowRight', 'ArrowDown']) {
        grid.dispatchEvent(new KeyboardEvent('keydown',
          { key, shiftKey: true, bubbles: true, cancelable: true }));
      }
      return { d: 1 };
    })()""")
    _wait(window, """(() => ({
      n: document.querySelectorAll('#editor-container .spreadsheet .ss-grid td.ss-range').length,
    }))()""", lambda d: d.get("n", 0) >= 4, timeout=10)

    QGuiApplication.clipboard().clear()
    _ctrl_key_on(window, "#editor-container .spreadsheet .ss-grid", "c")
    cells = _clipboard_text()
    assert cells.strip(), "Ctrl+C with a sheet live put nothing on the clipboard"
    assert "\t" in cells, f"the copy is not TSV of cells: {cells[:80]!r}"
    assert "Prose before the board" not in cells, (
        f"Ctrl+C copied the document instead of the cells: {cells[:120]!r}")

    # Leave the sheet, and the document is copyable again.
    _alt_click_a_cell(window, "#editor-container .spreadsheet .ss-grid td")
    _wait(window, "(() => ({ p: !!document.querySelector('#editor-container .ss-plain') }))()",
          lambda d: d.get("p") is True, timeout=15)
    _dump(window, "(() => { window.ediMenuCommand('selectAll'); return { d: 1 }; })()")
    _wait(window, BLOCK_OUTLINES, lambda d: len(d["selected"]) >= 1, timeout=10)
    QGuiApplication.clipboard().clear()
    _ctrl_key(window, "c")
    # The document contains a diagram, so this copy rasterizes a snapshot before
    # it writes the clipboard — the wait is the feature, not a flake.
    assert _pump_until(lambda: QGuiApplication.clipboard().text().strip() != "", timeout=30), (
        "the document copy never reached the clipboard")
    doc = _clipboard_text()
    assert "Prose before the board" in doc, (
        f"the document is not copyable again after leaving the sheet: {doc[:120]!r}")


def test_a_cell_edit_begun_as_the_sheet_opens_survives_its_first_frame(window):
    """The grid takes focus a frame after the sheet opens; an edit begun before that keeps it.

    `focusSpreadsheetGrid` focuses the grid in the next animation frame. A cell edit
    begun inside that frame holds focus in its input, and taking focus back to the
    grid blurred the input and ended the edit: the editor opened and was gone a frame
    later. On a slow machine that is a test (or a reader) pressing F2 straight after
    Alt+click. So the open, the cell press and F2 run here in one task, before any
    frame, and the input must still be there once the page has settled.
    """
    _dump(window, "(() => { window.ediSetContent(%s); return { d: 1 }; })()"
          % json.dumps(WORKING_STATE_DOC))
    _wait(window, "(() => ({ t: !!document.querySelector('#editor-container .ss-plain') }))()",
          lambda d: d.get("t") is True, timeout=25)
    _settle(window)
    begun = _dump(window, """(() => {
      const press = (el, init) => {
        const r = el.getBoundingClientRect();
        const x = Math.round(r.left + r.width / 2), y = Math.round(r.top + r.height / 2);
        return { x, y, ...init };
      };
      const plain = document.querySelector('#editor-container .ss-plain-table td');
      plain.dispatchEvent(new MouseEvent('click',
        { bubbles: true, cancelable: true, button: 0, altKey: true, ...press(plain, {}) }));
      const cell = document.querySelector('#editor-container .spreadsheet .ss-grid td:nth-child(2)');
      if (!cell) return { noSheet: true };
      const at = press(cell, {});
      const target = document.elementFromPoint(at.x, at.y) || cell;
      for (const type of ['mousedown', 'mouseup', 'click']) {
        target.dispatchEvent(new MouseEvent(type,
          { bubbles: true, cancelable: true, button: 0, clientX: at.x, clientY: at.y }));
      }
      const grid = document.querySelector('#editor-container .spreadsheet .ss-grid');
      grid.focus();
      grid.dispatchEvent(new KeyboardEvent('keydown', { key: 'F2', bubbles: true, cancelable: true }));
      return { editing: !!document.querySelector('#editor-container .spreadsheet .ss-edit-input') };
    })()""")
    assert begun == {"editing": True}, begun
    _settle(window)
    after = _dump(window, """(() => {
      const input = document.querySelector('#editor-container .spreadsheet .ss-edit-input');
      return { editing: !!input, focused: !!input && document.activeElement === input };
    })()""")
    assert after == {"editing": True, "focused": True}, after


def test_escape_leaves_a_sheet_and_escape_in_a_cell_does_not(window):
    """Escape is a ladder in a sheet: reject the cell, then leave.

    Two presses, for a reason. A cell being edited holds the value in an input that
    is not in the document yet, so Escape there has to *reject* it — and it must do
    so on the first press, because a ladder that swallowed the first Escape to leave
    the sheet would have discarded what was typed with no way back. The field owns
    the key first (`onEditKeydown` → `cancelCellEdit`), so the reader is still in the
    sheet afterwards and the second press means *done*.

    Which is what the last rung now is. It used to call `view.focus()` and keep the
    sheet, which left the caret in a document the reader had been told was *inert*:
    nothing outside the sheet could be clicked, so Escape looked broken rather than
    finished.
    """
    _open_a_working_state(window)

    _dump(window, """(() => {
      const cell = document.querySelector('#editor-container .spreadsheet .ss-grid td:nth-child(2)');
      const r = cell.getBoundingClientRect();
      const x = Math.round(r.left + r.width / 2), y = Math.round(r.top + r.height / 2);
      const at = document.elementFromPoint(x, y) || cell;
      for (const type of ['mousedown', 'mouseup', 'click']) {
        at.dispatchEvent(new MouseEvent(type,
          { bubbles: true, cancelable: true, button: 0, clientX: x, clientY: y }));
      }
      const grid = document.querySelector('#editor-container .spreadsheet .ss-grid');
      grid.focus();
      grid.dispatchEvent(new KeyboardEvent('keydown', { key: 'F2', bubbles: true, cancelable: true }));
      return { d: 1 };
    })()""")
    editing = _wait(window, """(() => ({
      input: !!document.querySelector('#editor-container .spreadsheet .ss-edit-input'),
      sheet: !!document.querySelector('#editor-container .spreadsheet'),
    }))()""", lambda d: d.get("input") is True, timeout=10)
    assert editing["input"], editing

    # Type something, then Escape: the value is discarded and the sheet is still open.
    _dump(window, """(() => {
      const input = document.querySelector('#editor-container .spreadsheet .ss-edit-input');
      input.value = 'DISCARDS ME';
      input.dispatchEvent(new KeyboardEvent('keydown',
        { key: 'Escape', bubbles: true, cancelable: true }));
      return { d: 1 };
    })()""")
    rejected = _wait(window, """(() => ({
      input: !!document.querySelector('#editor-container .spreadsheet .ss-edit-input'),
      sheet: !!document.querySelector('#editor-container .spreadsheet'),
      leaked: (document.querySelector('#editor-container .spreadsheet') || { textContent: '' })
        .textContent.indexOf('DISCARDS ME') >= 0,
    }))()""", lambda d: d.get("input") is False, timeout=10)
    assert rejected["sheet"], (
        "the first Escape left the sheet, so the second would mean something else "
        f"entirely: {rejected}")
    assert not rejected["leaked"], f"the rejected value reached the grid: {rejected}"

    # Escape again, with nothing pending: out of the sheet, the same way Alt+click does.
    _dump(window, """(() => {
      const grid = document.querySelector('#editor-container .spreadsheet .ss-grid');
      grid.focus();
      grid.dispatchEvent(new KeyboardEvent('keydown',
        { key: 'Escape', bubbles: true, cancelable: true }));
      return { d: 1 };
    })()""")
    left = _wait(window, """(() => ({
      plain: !!document.querySelector('#editor-container .ss-plain'),
      sheet: !!document.querySelector('#editor-container .spreadsheet'),
      active: document.activeElement
        ? String(document.activeElement.className).slice(0, 40) : null,
    }))()""", lambda d: d.get("plain") is True, timeout=10)
    assert left["sheet"] is False, left


def test_a_press_beside_a_live_sheet_is_an_ordinary_press(window):
    """A paragraph beside a live sheet is a paragraph, and `Alt`+click on it means its own mode.

    This is the replacement for the dimmed region's gate, and the two claims are the two halves
    of what the withdrawn overlay did. A press over a block it considered *not where the reader
    is* used to be refused by `frontend/editor/blocks/press.ts`, and an `Alt`+click there used to mean *close* —
    because the press's coordinates landed in a block the press's target did not name, and the
    classifier had a case for exactly that. The press names the block it is over, and the block it
    is over is a block.

    - a **plain press** in the paragraph does the ordinary thing: it opens nothing, and it puts
      the caret where the reader clicked;
    - an **`Alt`+click** in the paragraph toggles **that paragraph's** mode and hands the working
      state over — the sheet closes and the paragraph's source form opens. One press, and it says
      which block it is about.
    """
    _open_a_working_state(window)

    def _press_beside_the_sheet(index, kind, alt=False):
        return _dump(window, """(() => {
          const ed = document.querySelector('#editor-container > .ProseMirror');
          // Prose only: a *board* draws `<p>` labels of its own, and pressing one of
          // those would be a different test.
          const paras = [...ed.querySelectorAll(
            ':scope > .block-visual-mode')]
            .map((b) => b.querySelector('p')).filter(Boolean);
          const el = paras[%d];
          if (!el) return { missing: true, have: paras.length };
          const r = el.getBoundingClientRect();
          const x = Math.round(r.left + 12), y = Math.round(r.top + r.height / 2);
          const at = document.elementFromPoint(x, y) || el;
          at.dispatchEvent(new MouseEvent(%s, {
            bubbles: true, cancelable: true, button: 0, altKey: %s,
            clientX: x, clientY: y }));
          return {
            target: String(at.className || at.tagName),
            pressed: el.textContent.slice(0, 40),
            cursor: getComputedStyle(el).cursor,
          };
        })()""" % (index, json.dumps(kind), json.dumps(bool(alt))))

    def _state():
        return _dump(window, """(() => {
          const ed = document.querySelector('#editor-container > .ProseMirror');
          return {
            sheet: !!document.querySelector('#editor-container .spreadsheet'),
            plain: !!document.querySelector('#editor-container .ss-plain'),
            source: ed.querySelectorAll(':scope > .block-source-mode').length,
            cm: !!document.querySelector('#editor-container > .ProseMirror > .cm-editor'),
          };
        })()""")

    # First: the press has to land where the bug lived — **on the paragraph itself**. A press
    # that hit-tested past it to the editor's own box was the old mechanism, and asserting it
    # would pin the bug back in place.
    below = _press_beside_the_sheet(1, 'click')
    assert below["pressed"].startswith("Prose after"), below
    assert below["target"].startswith("P"), (
        "this test is not pressing what it claims: the paragraph must receive its own "
        f"press: {below}")
    assert below["cursor"] != "default", (
        f"and must still be a text cursor, because it is still ordinary prose: {below}")

    after = _state()
    assert after["source"] == 0 and after["cm"] is False, (
        "a plain press opens no block's Source form: %r" % (after,))
    assert after["sheet"], f"and it left the live working state alone: {after}"

    # Then the gesture over it, which is **its** mode and not a close: one meaning for
    # `Alt`+click, and the block it names is the one it changes. Waited on for the same
    # reason the encrypted-block gate is — the block that lost the record is *released*,
    # and a sheet's release is the block view's own teardown.
    _press_beside_the_sheet(1, 'click', alt=True)
    left = _wait(window, """(() => ({
      plain: !!document.querySelector('#editor-container .ss-plain'),
      sheet: !!document.querySelector('#editor-container .spreadsheet'),
      source: document.querySelectorAll(
        '#editor-container > .ProseMirror > .block-source-mode').length,
    }))()""", lambda d: d.get("source") == 1 and d.get("sheet") is False, timeout=20)
    assert left["source"] == 1, (
        "an Alt+click names the block it is over, so the paragraph is the one that opens: %r"
        % (left,))
    assert left["plain"], (
        f"and the working state it took over is handed back as the table's plain form: {left}")


def test_alt_click_outside_a_working_state_closes_it(window):
    """A press naming no block closes — and it must not take any *other* block's state.

    This went round twice, and the settled rule is the simple one: **`Alt`+click means the mode
    and nothing else.** On a block it toggles that block's mode; a press that names no block can
    only mean *close*, so there is nothing for it to mean by accident.

    It was withdrawn once as too eager — a press in the scrim's own region hit-tested past the
    blocks onto the scroll container, and the gesture finished the sheet: one press, no block
    named, a working state closed by a click that was not about one. The fix for that was never
    to forbid the gesture, it was to make it mean one thing — and the listener staying on the
    **scroller** is why the press below a live sheet is the case that exercises it. The scrim
    itself is gone, and what the rule needs to keep saying is the narrower half: *the white
    space below a lone board names no block, and names no block is a close.*
    """
    _open_a_working_state(window)

    # The scroller's own margin, below the sheet: the shape a lone board leaves.
    clicked = _dump(window, """(() => {
      const scroller = document.querySelector('#editor-container');
      const sheet = document.querySelector('#editor-container .spreadsheet');
      const box = sheet.getBoundingClientRect();
      const s = scroller.getBoundingClientRect();
      const x = Math.round(s.left + s.width / 2);
      const y = Math.round(Math.min(box.bottom + 24, s.bottom - 8));
      const at = document.elementFromPoint(x, y);
      at.dispatchEvent(new MouseEvent('click',
        { bubbles: true, cancelable: true, button: 0, altKey: true,
          clientX: x, clientY: y }));
      return { at: at ? (at.className || at.tagName) : null, inSheet: !!(at && at.closest('.spreadsheet')) };
    })()""")
    assert not clicked["inSheet"], (
        "the press landed inside the sheet, so this is not the gesture it claims "
        f"to test: {clicked}")

    # Give it a beat rather than waiting for a condition it must never reach: the claim
    # is that nothing arrives, and a `_wait` for the sheet closing would pass by timing
    # out rather than by the app doing the right thing.
    _pump_for(0.5)
    after = _dump(window, """(() => ({
      plain: !!document.querySelector('#editor-container .ss-plain'),
      sheet: !!document.querySelector('#editor-container .spreadsheet'),
    }))()""")
    assert not after["sheet"] and after["plain"], (
        f"a press naming no block is the close gesture, so it closes: {after}")

    # **And the block's own gesture is still the toggle**, on the block: a table's edit step is
    # its form, so `Alt`+clicking a cell of the sheet is the toggle back to plain text (§5.2) —
    # the same press `_alt_click_a_cell` is everywhere else. One meaning, two cases.
    _alt_click_a_cell(window, "#editor-container .ss-plain-table td")
    opened = _wait(window, """(() => ({
      plain: !!document.querySelector('#editor-container .ss-plain'),
      sheet: !!document.querySelector('#editor-container .spreadsheet'),
    }))()""", lambda d: d.get("sheet") is True, timeout=10)
    assert opened["plain"] is False, opened
    _alt_click_a_cell(window, "#editor-container .spreadsheet .ss-grid td")
    left = _wait(window, """(() => ({
      plain: !!document.querySelector('#editor-container .ss-plain'),
      sheet: !!document.querySelector('#editor-container .spreadsheet'),
    }))()""", lambda d: d.get("sheet") is False, timeout=10)
    assert left["plain"], left


def test_a_composer_still_scrolls_into_view_when_a_board_is_being_edited(window):
    """An editing board does not take scrolling away.

    A card composer is an absolutely positioned field, so it contributes nothing to
    the block's height and `session.openField` grows the block's `padding-bottom` for
    exactly this reason — a field hanging below a short board has to be
    *scrollable-to*.

    Editing a board is a working state, which used to make this the one place the
    scroller could be checked against the overlay: the scrim was per-block, and the
    tempting mistake was to put it on the container. The scrim is gone, and the gate
    is the claim that survives it — **scrolling is the container's job whatever the
    block above it is doing** — read off the scroller's own computed style.
    """
    doc = ("Prose above the board.\n\n```mermaid\n" + KANBAN_BARE.strip()
           + "\n```\n\nProse below the board, far enough down that the document has to "
             "scroll to reach the composer's own block.\n")
    _dump(window, "(() => { window.ediSetContent(%s); return { d: 1 }; })()"
          % json.dumps(doc))
    _wait(window, "(() => ({ m: !!document.querySelector('#editor-container .mermaid') }))()",
          lambda d: d.get("m") is True, timeout=25)
    _enter_edit_mode(window)
    _wait(window, KANBAN_CHROME, lambda d: len(d["bands"]) == 5, timeout=15)

    scroller = _dump(window, """(() => {
      const el = document.querySelector('#editor-container');
      const cs = getComputedStyle(el);
      return {
        pointerEvents: cs.pointerEvents,
        opacity: cs.opacity,
        overflowY: cs.overflowY,
        scrollTop: el.scrollTop,
      };
    })()""")
    assert scroller["pointerEvents"] != "none", scroller
    assert scroller["opacity"] == "1", scroller
    assert scroller["overflowY"] in ("auto", "scroll"), scroller

    # And the gesture that needs the scroller still works: open a composer in the
    # board's last column, which is the one far enough down to be off the fold.
    _click_kanban_slot(window, 0)
    _type(window, "a card title long enough that the composer grows past the band it was opened in")
    grown = _wait(window, COMPOSER_FIT, lambda d: d["box"] is not None, timeout=10)
    scrolled = _dump(window, """(() => {
      const box = document.querySelector('.mermaid-edit-field');
      const el = document.querySelector('#editor-container');
      if (!box) return { missing: true };
      const r = box.getBoundingClientRect();
      const s = el.getBoundingClientRect();
      return { top: r.top, bottom: r.bottom, scrollerTop: s.top, scrollerBottom: s.bottom,
               scrollTop: el.scrollTop };
    })()""")
    assert not scrolled.get("missing"), scrolled
    assert scrolled["bottom"] <= scrolled["scrollerBottom"] + 1, (
        f"the composer hangs below the scroller's own edge: {scrolled}")


def test_select_all_marks_every_selected_object(window):
    """`Ctrl+A` on `spreadsheets.md` marks the blocks that are objects, and paints the
    rest.

    The report this test was written for is still the point: press select-all and not
    one block looks selected. The cause was not a missing style —
    `selectionHighlightPlugin` required a `TextSelection` and `Ctrl+A` is an
    `AllSelection`, so it decorated nothing. Every kind of non-empty selection has `from`
    and `to`, so the kind was never needed.

    **Expectation change, and deliberately.** This used to assert **four** solid
    `--accent` outlines on a document of one formula block and three tables. Only the
    formula block is an object now: a Visual table is text in a range, and paints its
    cells from the same `--selection` token as prose. Keeping the assertion at four would
    mean either that tables are still objects or that something else started being marked
    — and neither is true, so the test would be asserting a state the app is deliberately
    not in.
    """
    _spreadsheets(window)
    assert not _dump(window, BLOCK_OUTLINES)["selected"], (
        "something is already selected before the test selects anything")

    _dump(window, "(() => { document.querySelector('#editor-container .ProseMirror').focus();"
                  " return { focused: true }; })()")
    _dump(window, """(() => {
      for (const type of ['keydown', 'keyup']) {
        document.dispatchEvent(new KeyboardEvent(type, {
          key: 'a', code: 'KeyA', keyCode: 65, which: 65,
          ctrlKey: true, metaKey: true, bubbles: true, cancelable: true }));
      }
      return { sent: true };
    })()""")
    painted = _wait(
        window,
        """(() => ({
          selected: [...document.querySelectorAll('#editor-container .edi-block-selected')]
            .map((el) => ({ cls: String(el.className).split(' ')[0],
                             solid: getComputedStyle(el).outlineStyle === 'solid',
                             width: parseFloat(getComputedStyle(el).outlineWidth) || 0,
                             colour: getComputedStyle(el).outlineColor })),
          tables: [...document.querySelectorAll('#editor-container .ss-plain')]
            .map((el) => ({ outlined: getComputedStyle(el).outlineStyle === 'solid',
                            cells: el.querySelectorAll('th, td').length })),
          cells: [...document.querySelectorAll('#editor-container .ss-plain-table')]
            .map((t) => t.querySelectorAll('.ss-cell-in-selection').length),
        }))()""",
        lambda d: all(n > 0 for n in d.get("cells", [0])), timeout=10)

    # The formula block is the one object here: a CodeMirror-backed code block, which
    # the browser cannot paint inside either.
    assert [entry["cls"] for entry in painted["selected"]] == ["runnable-block"], painted
    accent = _accent_rgb(window)
    for entry in painted["selected"]:
        assert entry["solid"], f"a selected object needs a SOLID outline: {entry}"
        assert entry["width"] >= 2, f"the selection outline is too thin to see: {entry}"
        assert _outline_colour_rgb(entry["colour"]) == accent, (
            f"the selection outline is not --accent: {entry}")

    # ...and the three tables take none of it, while every one of their cells is painted.
    assert len(painted["tables"]) == 3, painted
    for entry in painted["tables"]:
        assert not entry["outlined"], (
            f"a Visual table is text in a range and must not wear the object outline: {entry}")
        assert entry["cells"] > 0, entry
    assert all(n == t["cells"] for n, t in zip(painted["cells"], painted["tables"])), (
        f"select-all should paint every cell of every table: {painted}")


def test_a_raw_block_does_not_take_focus_on_load_so_ctrl_a_selects_the_document(window):
    """An HTML comment under the title, then `Ctrl+A`: the whole document is selected.

    A raw block (raw HTML, front matter) is a code block drawn by a CodeMirror, and it
    comes from parsing, so it is built on every load. If building it focused that
    CodeMirror, the caret would land in the comment and `Ctrl+A` would go to CodeMirror
    and select the comment alone.
    """
    doc = "# Title\n\n<!--\n  a note\n-->\n\nFirst paragraph.\n\nSecond paragraph.\n"
    window._web.page().runJavaScript("window.ediSetContent(%s); true" % json.dumps(doc))
    _wait(window, "(() => ({ n: document.querySelectorAll("
                  "'#editor-container .runnable-block .cm-content').length }))()",
          lambda d: d.get("n") == 1, timeout=25)
    _dump(window, "(() => { document.querySelector('#editor-container .ProseMirror').focus();"
                  " return { focused: true }; })()")
    # Let the node view's deferred work run before asking where focus is.
    _settle(window)
    _dump(window, """(() => {
      for (const type of ['keydown', 'keyup']) {
        document.activeElement.dispatchEvent(new KeyboardEvent(type, {
          key: 'a', code: 'KeyA', keyCode: 65, which: 65,
          ctrlKey: true, metaKey: true, bubbles: true, cancelable: true }));
      }
      return { sent: true };
    })()""")
    state = _wait(
        window,
        """(() => ({
          inComment: !!document.activeElement?.closest('.cm-editor'),
          text: document.getSelection().toString(),
        }))()""",
        lambda d: "Second paragraph." in d.get("text", ""), timeout=10)
    assert not state["inComment"], state
    assert "Title" in state["text"], state


def test_entering_a_mode_drops_a_document_wide_selection(window):
    """Ctrl+A, *then* Alt+click: the block shows the mode's mark, not selection's.

    This is what made the dashed outline invisible in practice. Both marks are an
    `outline` on the same element and selection is declared second, so it wins — and
    a mode taken while the whole document was selected therefore read as *merely
    selected*, on every block, forever. Taking a mode now collapses the selection,
    which is also what a mode wants: it is a fresh start on one block.

    **Expectation change, and deliberate.** The set-up used to wait for *four* marked
    blocks on `spreadsheets.md`. Only one of them is an object now — the formula block —
    because a Visual table is text in a range and paints its cells instead. The claim
    this test makes does not need four: it needs one block that is both selected and in a
    mode, which is exactly what the formula block and the last table give.
    """
    _spreadsheets(window)
    _dump(window, "(() => { window.ediMenuCommand('selectAll'); return { d: 1 }; })()")
    everything = _wait(window, BLOCK_OUTLINES, lambda d: len(d["selected"]) >= 1, timeout=10)
    assert everything["selected"], everything

    # Alt+click the last table: visual -> edit (its sheet).
    _dump(window, """(() => {
      const tables = document.querySelectorAll('#editor-container .ss-plain-table');
      const cell = tables[tables.length - 1].querySelector('td');
      cell.dispatchEvent(new MouseEvent('click',
        { bubbles: true, cancelable: true, button: 0, altKey: true }));
      return { clicked: true };
    })()""")
    after = _dump(window, """(() => {
      const el = document.querySelector('#editor-container .spreadsheet');
      const s = getComputedStyle(el).outlineStyle;
      const sel = document.getSelection();
      return {
        marked: document.querySelectorAll('#editor-container .edi-block-selected').length,
        sheetOutline: s,
        domSelectionEmpty: !sel || sel.isCollapsed,
        chip: (document.querySelector('#status-mode') || {}).textContent || '',
      };
    })()""")
    assert after["marked"] == 0, (
        f"entering a mode must drop the selection, not carry it: {after}")
    assert after["domSelectionEmpty"], f"the document selection survived: {after}"
    # With the selection gone, the sheet's own mark is what reads — the same dashed
    # outline any other non-visual block wears.
    assert after["sheetOutline"] == "dashed", after
    assert after["chip"].startswith("Edit"), after["chip"]


CONTINUITY_DOC = """Prose that comes before the table and is long enough to have a
word in the middle of it.

| Alpha | Bravo | Charlie |
| --- | --- | --- |
| one | two | three |
| four | five | six |

Prose that comes after the table and also has a word worth reading.
"""

# Two tables with **nothing between them**, which is the case a copy across tables has
# to work in and the one that is easy to write a test for by accident: any prose between
# two tables would put a block in the way, and the reader's complaint was precisely about
# the copy when there is none.
TWO_TABLES_DOC = """Prose that comes before the tables and is long enough to have a
word in the middle of it.

| Alpha | Bravo |
| --- | --- |
| one | two |
| three | four |

| Echo | Foxtrot |
| --- | --- |
| five | six |

Prose that comes after the tables and also has a word worth reading.
"""


def test_a_range_across_a_table_is_one_continuous_highlight(window):
    """Prose → Visual table → prose reads as one selection, not a hole with a frame.

    **This is the claim §2.2 makes, and it cannot be tested any other way.** A table
    that is *in* a selection and a different colour from the prose beside it passes every
    structural check there is — the class is right, the rule is right, the node view is
    right — and fails this one. So the pixels are the test: a range is set across the
    whole document, and the most common colour inside the selected prose, inside a table
    cell and inside the table's own header is compared against the app's token.

    The colour is read from the token rather than written down, because a literal here
    would turn a palette change into a failing selection test.
    """
    _dump(window, "(() => { window.ediSetContent(%s); return { d: 1 }; })()"
          % json.dumps(CONTINUITY_DOC))
    _wait(window, "(() => ({ t: !!document.querySelector('#editor-container .ss-plain') }))()",
          lambda d: d.get("t") is True, timeout=25)

    _dump(window, "(() => { window.ediMenuCommand('selectAll'); return { d: 1 }; })()")
    _wait(window, """(() => ({
      painted: document.querySelectorAll('.ss-cell-in-selection').length,
    }))()""", lambda d: d.get("painted", 0) >= 9, timeout=10)

    boxes = _dump(window, r"""(() => {
      const word = (needle) => {
        const el = [...document.querySelectorAll('#editor-container .ProseMirror p')]
          .find((p) => p.textContent.indexOf(needle) >= 0);
        const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
        for (let n = walker.nextNode(); n; n = walker.nextNode()) {
          const at = n.textContent.indexOf(needle);
          if (at < 0) continue;
          const range = document.createRange();
          range.setStart(n, at + 1);
          range.setEnd(n, at + 1 + Math.max(3, Math.floor(needle.length / 3)));
          const r = range.getBoundingClientRect();
          if (r.width < 1) continue;
          return [Math.round(r.left), Math.round(r.top), Math.round(r.right), Math.round(r.bottom)];
        }
        return null;
      };
      const cellBox = (el) => {
        const r = el.getBoundingClientRect();
        return [Math.round(r.left + 4), Math.round(r.top + 4),
                Math.round(r.right - 4), Math.round(r.bottom - 4)];
      };
      return {
        before: word('comes before'),
        after: word('comes after'),
        cell: cellBox(document.querySelector('.ss-plain-table tbody td')),
        header: cellBox(document.querySelector('.ss-plain-table thead th')),
        selection: getComputedStyle(document.documentElement)
          .getPropertyValue('--selection').trim(),
      };
    })()""")
    for key in ("before", "after", "cell", "header"):
        assert boxes.get(key), boxes

    expected = tuple(int(boxes["selection"].lstrip("#")[i:i + 2], 16)
                     for i in (0, 2, 4))
    for key in ("before", "after", "cell", "header"):
        got = _dominant_pixel(window, boxes[key])
        assert got == expected, (
            f"the {key} does not read as the app's selection colour, so the range is "
            f"not one continuous highlight: {got} != {expected} ({boxes})")

    # ...and it really is the cells doing it, not a fill behind the block.
    block_bg = _dump(window, """(() => {
      const el = document.querySelector('#editor-container .ss-plain');
      return { bg: getComputedStyle(el).backgroundColor,
               marked: el.classList.contains('edi-block-selected') };
    })()""")
    assert not block_bg["marked"], block_bg


def test_a_table_in_a_range_is_painted_whole(window):
    """A table bracketed by a range is one highlight — and the finer claim is measured,
    not assumed.

    §2.2 promises a reader can *stop halfway down a table and select its first rows*.
    Neither half of the app can deliver it, and both are pinned here so the promise is
    not quietly re-asserted later:

    - **The model cannot hold it.** A table node has no content — the whole grid lives
      in `attrs.value` — so a `TextSelection` covers the whole block or none of it.
    - **The browser will not extend a range into it.** A range from the prose above the
      table into its second row leaves `getSelection().toString()` holding the prose and
      nothing from the table, because everything inside is `contenteditable=false`. A
      range from prose to prose *across* the table does span it — which is why this gate
      brackets rather than enters.

    So the answer is one highlight for the whole table, and what this is really about is
    the thing §6 asks for: **the range reads as continuous**, in the app's own selection
    colour, instead of as a hole with a frame round it. If someone later gives the table
    real content and gets per-row selection, this test is what has to change — which is
    exactly why it is written down.
    """
    _dump(window, "(() => { window.ediSetContent(%s); return { d: 1 }; })()"
          % json.dumps(CONTINUITY_DOC))
    _wait(window, "(() => ({ t: !!document.querySelector('#editor-container .ss-plain') }))()",
          lambda d: d.get("t") is True, timeout=25)

    prose = _dump(window, r"""(() => {
      const ps = [...document.querySelectorAll('#editor-container > .ProseMirror p')]
        .filter((p) => !p.closest('.ss-plain'));
      const first = ps[0], last = ps[ps.length - 1];
      const range = document.createRange();
      range.setStart(first.firstChild, 0);
      range.setEnd(last.firstChild, last.firstChild.length);
      const sel = getSelection();
      sel.removeAllRanges(); sel.addRange(range);
      return { text: String(sel).slice(0, 200) };
    })()""")
    # A prose-to-prose bracket spans the table in the DOM range — the case §3.1
    # measured, and the only one it measured.
    assert "comes before" in prose["text"], prose
    assert "comes after" in prose["text"], prose

    painted = _wait(window, """(() => ({
      cells: document.querySelectorAll('.ss-plain-table th, .ss-plain-table td').length,
      painted: document.querySelectorAll('.ss-cell-in-selection').length,
      marked: document.querySelectorAll('#editor-container .edi-block-selected').length,
    }))()""", lambda d: d.get("painted", 0) > 0, timeout=10)
    assert painted["painted"] == painted["cells"], (
        f"a table in a range is painted whole, or not at all: {painted}")
    assert painted["marked"] == 0, (
        f"and it carries no block mark of its own any more: {painted}")


def test_text_inside_a_visual_table_is_selected_word_by_word_and_copied(window):
    """Text inside a Visual table is selected by the browser, highlighted to the words,
    and copied off its range — across two tables with nothing between them.

    **This is the regression gate for "a table is worse to select in than it was".** The
    app used to fill every cell of the table whenever a selection touched it, so three
    characters of one cell lit the whole grid up; and the clipboard came from the editor,
    which cannot hold a selection inside an atom at all, so a copy of a table fragment was
    either nothing at all or the whole table's markdown.

    Each half below is load-bearing, and each is a measurement rather than a preference:

    - **The highlight is drawn to the words.** Chromium paints *nothing* inside a table —
      measured with the app's own fill taken off first, so the two cannot be confused:
      neither `::selection` nor a `CSS.highlights` `::highlight()` on the same range left
      anything but `#ffffff` in a cell. So the overlay is ours, and the gate compares the
      overlay's rectangle with the **range's own rectangle**: a fragment of three
      characters is a box three characters wide, and the cell around it is not filled. A
      gate that sampled the cell would pass for the grid-wide fill, which is the
      regression itself.
    - **The copy is off the range, not off `Selection.toString()`.** The browser's own
      text stops at the end of the first table — the asymmetry §3.7 measured from the
      other direction — so a selection out of one table and into the next would copy the
      first one twice and never the second.
    - **The chrome cannot leak into either.** The range walks over the block's own
      controls on its way in, and `Edit` / `Source` are neither what the reader selected
      nor what they copied.
    """
    _dump(window, "(() => { window.ediSetContent(%s); return { d: 1 }; })()"
          % json.dumps(TWO_TABLES_DOC))
    _wait(window, "(() => ({ t: document.querySelectorAll('#editor-container .ss-plain').length }))()",
          lambda d: d.get("t") == 2, timeout=25)
    from PySide6.QtGui import QGuiApplication
    expected = _selection_rgb(window)

    # A fragment of one cell, the way a drag out of it leaves the selection.
    boxes = _dump(window, r"""(() => {
      const table = document.querySelectorAll('#editor-container .ss-plain')[0];
      const cell = [...table.querySelectorAll('td')].find((c) => c.textContent === 'three');
      const walker = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT);
      const node = walker.nextNode();
      const range = document.createRange();
      range.setStart(node, 0);
      range.setEnd(node, 3);
      const sel = getSelection();
      sel.removeAllRanges(); sel.addRange(range);
      const before = [...table.querySelectorAll('td')].find((c) => c.textContent === 'one');
      const inset = (el) => {
        const r = el.getBoundingClientRect();
        return [Math.round(r.left + 2), Math.round(r.top + 2),
                Math.round(r.right - 2), Math.round(r.bottom - 2)];
      };
      const text = range.getBoundingClientRect();
      return {
        fragment: [Math.round(text.left), Math.round(text.top),
                   Math.round(text.right), Math.round(text.bottom)],
        cell: inset(cell),
        before: inset(before),
        cluster: inset(document.querySelector('.ss-plain .block-controls')),
        userSelect: getComputedStyle(cell).userSelect,
        text: String(sel),
      };
    })()""")

    drawn = _wait(window, r"""(() => {
      const rects = [...document.querySelectorAll('.ss-plain-selection-rect')];
      const r = rects[0] ? rects[0].getBoundingClientRect() : null;
      return {
        count: rects.length,
        box: r ? [Math.round(r.left), Math.round(r.top),
                  Math.round(r.right), Math.round(r.bottom)] : null,
        over: r ? !!(document.querySelector('.ss-plain-table')
                     ?.contains(document.elementFromPoint(
                       Math.round(r.left + r.width / 2), Math.round(r.top + r.height / 2))))
                : false,
        fills: document.querySelectorAll('.ss-cell-in-selection').length,
      };
    })()""", lambda d: d.get("count", 0) >= 1, timeout=5)

    assert boxes["text"] == "thr", boxes
    assert boxes["userSelect"] == "text", (
        f"the cells are not selectable text: {boxes['userSelect']}")
    assert drawn["count"] == 1, (
        f"three characters of one cell drew {drawn['count']} boxes: {drawn}")
    assert drawn["box"] == boxes["fragment"], (
        f"the highlight is not on the words the reader selected: {drawn['box']} != "
        f"{boxes['fragment']}")
    assert drawn["over"], (
        f"the highlight is not drawn inside the grid: {drawn}")
    fragment_pixel = _dominant_pixel(window, drawn["box"])
    assert fragment_pixel == expected, (
        "a fragment of a cell is not painted in the app's selection colour, so the "
        "highlight is not the reader's selection: %r != %r" % (fragment_pixel, expected))
    assert _dominant_pixel(window, boxes["cell"]) != expected, (
        "the whole cell is lit up for a fragment, which is the whole of the complaint")
    assert _dominant_pixel(window, boxes["before"]) != expected, (
        "the cell before the fragment is lit up too, so this is not a fragment at all")
    assert _dominant_pixel(window, boxes["cluster"]) != expected, (
        "the block's own controls are painted as part of a selection that never reached "
        "them")
    assert drawn["fills"] == 0, (
        f"the cells are still filled in under a fragment: {drawn}")

    # And the copy is the fragment.
    QGuiApplication.clipboard().clear()
    _ctrl_key(window, "c")
    assert _clipboard_text() == "thr", (
        "copying a fragment of a cell must give that fragment: %r" % _clipboard_text())

    # **Across two tables with no other block between them**, which is the case the
    # browser's own text cannot express.
    cross = _dump(window, r"""(() => {
      const tables = document.querySelectorAll('#editor-container .ss-plain');
      const firstTextIn = (root, needle) => {
        const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
        for (let n = walker.nextNode(); n; n = walker.nextNode()) {
          const at = n.textContent.indexOf(needle);
          if (at >= 0) return { node: n, at };
        }
        return null;
      };
      const a = firstTextIn(tables[0], 'one');
      const b = firstTextIn(tables[1], 'five');
      const range = document.createRange();
      range.setStart(a.node, a.at);
      range.setEnd(b.node, b.at + 4);
      const sel = getSelection();
      sel.removeAllRanges(); sel.addRange(range);
      return {
        // **The measurement the copy route exists for**: the browser's own text stops at
        // the end of the first table.
        browserText: String(sel),
        between: tables[0].nextElementSibling.className,
      };
    })()""")
    assert cross["between"] == "ss-plain", (
        f"this test needs two tables with nothing between them: {cross['between']!r}")
    assert "five" not in cross["browserText"], (
        "the browser's own selection text no longer stops at the end of the first table, "
        "so the copy route and its gate both need re-measuring: %r" % cross["browserText"])

    # The highlight reaches **both** tables — which is what the browser would not have done
    # for the second — and neither is filled to its edges.
    painted = _wait(window, """(() => ({
      rects: document.querySelectorAll('.ss-plain-selection-rect').length,
      tables: [...document.querySelectorAll('#editor-container .ss-plain')]
        .map((t) => [...t.querySelectorAll('.ss-plain-selection-rect')].length),
      fills: document.querySelectorAll('.ss-cell-in-selection').length,
      // Every box has to be inside the cell it was drawn in, which is the only way the
      // block's own controls stay out of it: a range walking in from prose crosses them.
      stray: [...document.querySelectorAll('.ss-plain-selection-rect')]
        .filter((b) => !b.parentElement || !b.parentElement.matches('th, td')).length,
    }))()""", lambda d: d.get("rects", 0) >= 2, timeout=5)
    assert painted["tables"] == [painted["tables"][0], painted["tables"][1]] and \
        min(painted["tables"]) >= 1, (
        f"a range between two tables must be highlighted in both of them: {painted}")
    assert painted["fills"] == 0, (
        f"a range between two tables still fills cells instead of highlighting the "
        f"words: {painted}")
    assert painted["stray"] == 0, (
        f"highlight boxes were drawn outside a cell — over the block's controls: {painted}")

    # **Every box is painted**, sampled one by one: the claim is that the words under them
    # read as selected, and a union box would say nothing (it is mostly cell padding, and a
    # header cell's own background legitimately wins over anything under it).
    for box in _dump(window, """(() => ({
      boxes: [...document.querySelectorAll('.ss-plain-selection-rect')]
        .map((r) => { const b = r.getBoundingClientRect();
          return [Math.round(b.left), Math.round(b.top),
                  Math.round(b.right), Math.round(b.bottom)]; }),
    }))()""")["boxes"]:
        got = _dominant_pixel(window, box)
        assert got == expected, (
            f"a highlight box is not painted in the app's selection colour, so the reader "
            f"cannot see what they selected: {got} != {expected} at {box} ({painted})")

    QGuiApplication.clipboard().clear()
    _ctrl_key(window, "c")
    copied = _clipboard_text()
    assert copied == "one\ttwo\nthree\tfour\nEcho\tFoxtrot\nfive", (
        f"a selection across two tables must copy both: {copied!r}")
    for chrome in ("Edit", "Source"):
        assert chrome not in copied, (
            f"the block's own controls leaked into the copy: {copied!r}")

def _selection_rgb(window):
    """`--selection` as the page computes it, read from the token and not written down."""
    token = _dump(window, "(() => ({ v: getComputedStyle(document.documentElement)"
                       ".getPropertyValue('--selection').trim() }))()")["v"]
    return tuple(int(token.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))


def test_copying_across_a_table_is_unaffected(window):
    """The table is still one unit to the gesture and to the clipboard.

    §3.5, and the guard against this change having moved anything it was not supposed
    to. `Ctrl+Shift+Down` walks a table as **one rung** — it did before and it does now
    — and `clipboardText`'s markdown rendering is untouched. A Visual table is now text
    *to look at* inside a range, which says nothing about what it *is*: still an atom,
    still bracketed by a `TextSelection`, still rendered as markdown on the way out.
    """
    from PySide6.QtGui import QGuiApplication
    _dump(window, "(() => { window.ediSetContent(%s); return { d: 1 }; })()"
          % json.dumps(SELECTION_SPLIT_DOC))
    _wait(window, "(() => ({ m: !!document.querySelector('#editor-container .ss-plain') }))()",
          lambda d: d.get("m") is True, timeout=25)
    QGuiApplication.clipboard().clear()

    # The gesture, from the paragraph above the table.
    _dump(window, """(() => {
      const ps = [...document.querySelectorAll('#editor-container > .ProseMirror p')];
      const first = ps[0];
      first.focus();
      const range = document.createRange();
      range.selectNodeContents(first);
      getSelection().removeAllRanges(); getSelection().addRange(range);
      return { d: 1 };
    })()""")
    _ctrl_key(window, "c")
    text = _clipboard_text()
    assert "ordinary prose" in text, f"the copy missed the prose: {text[:80]!r}"

    # ...and the whole document, whose markdown must still render the table as pipes.
    _dump(window, "(() => { window.ediMenuCommand('selectAll'); return { d: 1 }; })()")
    _wait(window, """(() => ({
      painted: document.querySelectorAll('.ss-cell-in-selection').length,
    }))()""", lambda d: d.get("painted", 0) > 0, timeout=10)
    QGuiApplication.clipboard().clear()
    _ctrl_key(window, "c")
    # The document ends in a diagram, so the copy rasterizes before writing.
    assert _pump_until(lambda: QGuiApplication.clipboard().text().strip() != "", timeout=30), (
        "the document copy never reached the clipboard")
    everything = _clipboard_text()
    assert "---" in everything, (
        f"the table no longer renders as markdown on the way out: {everything[:160]!r}")


def test_select_all_in_a_sheet_selects_its_cells_and_in_a_reveal_it_means_the_reveal(window):
    """`Ctrl+A` belongs to the editor the reader is in, and never crosses a live grid.

    The residual this closed had two faces. Inside a sheet, `Ctrl+A` used to select **the
    whole document** — the grid has no binding for it, so the key fell through to the
    window handler, which read the outer editor, whose selection the sheet had collapsed.
    That is §1.3's two-selections state reached by keyboard, and inertness does not touch
    it because nothing about it is a pointer.

    Inside an open encrypted block it used to select the document *around* the block
    rather than the block the reader was standing in, which is the focus-resolution rule
    the clipboard got in Phase 2 and select-all did not.

    In a grid, select-all means **every cell of that grid** — from the menu exactly as from
    the key, which used to differ (the key selected the cells, the menu did nothing). The
    half that must not regress is the caret: "route the command to the focused editor"
    naively resolves to the editor *containing* the grid and would then `focus()` the
    caret straight out of it.
    """
    _open_a_working_state(window)
    sheet_probe = r"""(() => {
      const grid = document.querySelector('#editor-container .spreadsheet .ss-grid');
      const cells = grid ? grid.querySelectorAll('td') : [];
      return {
        stillSheet: !!document.querySelector('#editor-container .spreadsheet'),
        gridFocused: !!grid && document.activeElement === grid,
        marked: document.querySelectorAll('#editor-container .edi-block-selected').length,
        cells: cells.length,
        inRange: [...cells].filter((td) => td.classList.contains('ss-range')).length,
      };
    })()"""
    for how in ("menu", "key"):
        _dump(window, "(() => { document.querySelector("
                      "'#editor-container .spreadsheet .ss-grid').focus(); return { d: 1 }; })()")
        if how == "menu":
            _dump(window, "(() => { window.ediMenuCommand('selectAll'); return { d: 1 }; })()")
        else:
            _ctrl_key_on(window, "#editor-container .spreadsheet .ss-grid", "a")
        _settle(window)
        sheet = _dump(window, sheet_probe)
        assert sheet["stillSheet"], (how, sheet)
        assert sheet["gridFocused"], (
            f"{how} select-all pulled the caret out of the sheet it was pressed in: {sheet}")
        assert sheet["marked"] == 0, (
            f"{how} select-all selected the document around a live sheet: {sheet}")
        assert sheet["cells"] > 1 and sheet["inRange"] == sheet["cells"], (
            f"{how} select-all should select every cell of the sheet: {sheet}")

    # Now the same key inside an open block, where it should mean the block.
    _alt_click_a_cell(window, "#editor-container .spreadsheet .ss-grid td")
    _wait(window, "(() => ({ p: !!document.querySelector('#editor-container .ss-plain') }))()",
          lambda d: d.get("p") is True, timeout=15)
    _encrypt_and_reveal(window, "A secret paragraph inside the block.\n", "secret paragraph")
    _reveal_selection(window, "secret paragraph")
    # The document around the block already carries a selection — the gesture that
    # opened the block left one — so the claim is that **the key does not touch it**,
    # not that it is empty. Comparing before and after says exactly that, and is
    # unmoved by whatever state the reveal gesture happened to leave behind.
    def outer_marks():
        return _dump(window, r"""(() => ({
          marked: [...document.querySelectorAll('#editor-container .edi-block-selected')]
            .map((el) => String(el.className).split(' ')[0]),
          editorMarked: [...document.querySelectorAll(
            '.encrypted-block-reveal .edi-block-selected')],
        }))()""")

    before_outer = outer_marks()
    _ctrl_key_on(window, ".encrypted-block-reveal .ProseMirror", "a")
    _settle(window)
    reveal = _dump(window, r"""(() => ({
      native: String(getSelection()).slice(0, 120),
      inside: document.activeElement
        ? !!document.activeElement.closest('.encrypted-block-reveal') : false,
    }))()""")
    assert "secret paragraph" in reveal["native"], (
        f"select-all inside the reveal should select the reveal: {reveal}")
    assert reveal["inside"], f"the caret should have stayed inside the reveal: {reveal}"

    after_outer = outer_marks()
    assert after_outer == before_outer, (
        "select-all inside the reveal reached out and changed the document around it: "
        f"{before_outer} -> {after_outer}")


def test_a_non_visual_mode_is_a_dashed_outline_whatever_the_mode(window):
    """Editing, Source and a sheet get the *same* mark: dashed, in the accent colour.

    A block that is not being viewed as its document is the reader's own doing and
    temporary, so a solid line is spent on selection. This was three separate
    treatments for three states — a 3px left bar, a source block's own solid accent
    border, and whatever a form did — and none of them matched.
    """
    _set_scheme(window, False)
    _render(window, FLOW)

    accent = _accent_rgb(window)

    # A press on the diagram selects it as a node, so this diagram is **selected and
    # being edited at once** — which is the precedence worth pinning. Selection's
    # solid outline is declared after the mode's dashed one and deliberately wins:
    # selection is the transient state a next keystroke or Ctrl+X will act on, where
    # the mode is the standing one. The dashed mark on its own is checked below, on a
    # block that is only in a mode. (A fresh document no longer *starts* with its
    # leading atom selected — `startSelection` — so the selection is made here.)
    _dump(window, _CLICK_BLOCK % json.dumps(".mermaid .mermaid-preview"))
    _dump(window, """(() => {
      const el = document.querySelector('.mermaid .mermaid-preview')
        || document.querySelector('.mermaid');
      el.dispatchEvent(new MouseEvent('click',
        { bubbles: true, cancelable: true, button: 0, altKey: true }));
      return { clicked: true };
    })()""")
    _wait(window, "(() => ({ e: !!document.querySelector('.mermaid-editing') }))()",
          lambda d: d.get("e") is True, timeout=15)

    editing = _dump(window, BLOCK_OUTLINES)
    assert editing["nodeSelected"], (
        f"the render should have selected the block it inserted: {editing}")
    assert editing["editing"] and editing["editing"][0]["solid"], (
        f"selection must win over the mode: {editing['editing']}")
    assert _outline_colour_rgb(editing["editing"][0]["colour"]) == accent, (
        f"the outline is not --accent: {editing['editing'][0]}")
    # ...and no trace of the `--danger` red the bar used to be.
    assert editing["editing"][0]["colour"] != "rgb(209, 36, 47)", editing["editing"][0]

    # **The mode mark on its own.** A paragraph in Source, which is only in a mode
    # and is not a block selection, so nothing else can be mistaken for the mark.
    _dump(window, "(() => { document.querySelector('.block-control-representation').click();"
                  " return { clicked: true }; })()")
    _wait(window, "(() => ({ s: !!document.querySelector('.block-source-mode') }))()",
          lambda d: d.get("s") is True, timeout=10)

    source = _dump(window, BLOCK_OUTLINES)
    assert source["source"] and source["source"][0]["dashed"], (
        f"a block in Source needs a DASHED outline: {source['source']}")
    assert _outline_colour_rgb(source["source"][0]["colour"]) == accent, (
        f"the mode outline is not --accent: {source['source'][0]}")
    # Its own border is chrome — `--border`, not the accent — so the frame around
    # the editor and the outline around the block are two different statements.
    assert source["sourceOwnBorder"] != f"rgb({accent[0]}, {accent[1]}, {accent[2]})", (
        f"a source block's own border must be chrome, not a mode: "
        f"{source['sourceOwnBorder']}")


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


def _ctrl_key(window, k, **mods):
    return _dump(window, """(() => {
      const el = document.querySelector('#editor-container .ProseMirror');
      for (const type of ['keydown', 'keyup']) {
        el.dispatchEvent(new KeyboardEvent(type, Object.assign(
          { key: %s, code: 'Key%s', keyCode: %d, bubbles: true, cancelable: true },
          { ctrlKey: true, metaKey: true }, %s)));
      }
      return { sent: true };
    })()""" % (repr(k).replace("'", '"'), k.upper(), ord(k.upper()), mods))


def _ctrl_key_on(window, selector, k):
    """`Ctrl+<k>` from wherever the key really comes from, not always the editor.

    `_ctrl_key` dispatches on the outer `.ProseMirror`, which is right for a
    document command and **wrong for a spreadsheet grid**: the grid is a node view
    inside that editor, it claims the key at its own element on the way up to
    `window`, and a key aimed at the editor never reaches it. What the app does when
    a cell is selected is press the key *on the grid*, let the grid answer, and let
    the window handler find nothing left to do — so that is what a test has to ask
    for, or it is testing a route no reader takes.
    """
    return _dump(window, """(() => {
      const el = document.querySelector(%s);
      if (!el) return { missing: true };
      for (const type of ['keydown', 'keyup']) {
        el.dispatchEvent(new KeyboardEvent(type, {
          key: %s, code: 'Key%s', keyCode: %d,
          ctrlKey: true, metaKey: true, bubbles: true, cancelable: true,
        }));
      }
      return { sent: true };
    })()""" % (json.dumps(selector), json.dumps(k), k.upper(), ord(k.upper())))


def _clipboard_text(timeout=5):
    """The clipboard once a copy has reached it. Every caller clears it first, so
    "not empty" is the copy arriving; a copy that never comes reads as ``""``."""
    from PySide6.QtGui import QGuiApplication
    _pump_until(lambda: QGuiApplication.clipboard().text() != "", timeout=timeout)
    return QGuiApplication.clipboard().text()


def _dominant_pixel(window, box, settle=0.4):
    """The most common colour in a viewport box, read out of a real grab.

    The settle matters: a screenshot of a just-mutated DOM is a stale frame, so
    every pixel claim in this file waits first (see `_band_frame_pixels`, which
    does the same for named sample points). "Most common" rather than a single
    pixel because a box straddles the gap between two lines of text and the reader
    is being asked whether the *fill* changed, not whether an antialiased glyph
    did.
    """
    from PySide6.QtGui import QColor

    _pump_for(settle)
    image = window._web.grab().toImage()
    counts = {}
    for y in range(int(box[1]), int(box[3])):
        for x in range(int(box[0]), int(box[2])):
            c = image.pixelColor(x, y)
            counts[(c.red(), c.green(), c.blue())] = counts.get(
                (c.red(), c.green(), c.blue()), 0) + 1
    return max(counts.items(), key=lambda kv: kv[1])[0] if counts else None


# ── A revealed encrypted block, reached the way a reader reaches one ─────────
# An unlocked block is a *whole second editor* nested in the document, and the
# selection work is mostly about what happens when the reader is standing in one.
# Nothing in this harness used to be able to get there — a block needs a password,
# and a test cannot supply one — so the hover-band test built the reveal's DOM by
# hand outside the editor instead.
#
# That is no longer needed. The page is a **secure context under `file://`**
# (verified: `isSecureContext` is true and `crypto.subtle.digest` resolves), so
# `encryptFieldVerified` runs for real, and the whole Encrypt → set password →
# unlock path is driven through its own dialogs. Nothing here is a test-only hook
# in the app: the block is encrypted, unlocked and typed into exactly as a
# reader's would be, which is the only way the gates below can be trusted.
# The outer editor, as opposed to the nested one a reveal brings with it. Every
# query that means "the document" rather than "a block inside it" has to be scoped
# this way: a revealed block is a second full ProseMirror under the same
# `#editor-container`, and an unscoped `.ProseMirror` descendant selector matches
# both — which is how "the second top-level block" silently became a paragraph
# *inside* the encrypted block.
OUTER_EDITOR = "document.querySelector('#editor-container > .ProseMirror')"




def _dialog_button(window, label):
    return _wait(
        window,
        """(() => {
          const btn = [...document.querySelectorAll('.edi-dialog-actions button')]
            .find((b) => b.textContent.trim() === %s);
          return { found: !!btn };
        })()""" % json.dumps(label),
        lambda d: d.get("found") is True,
        timeout=10)


def _encrypt_and_reveal(window, markdown, needle):
    """Encrypt the block containing `needle` and leave it open, then say so.

    "Lock immediately" is left unchecked, which is the default and the path a reader
    takes, so the fresh block arrives already decrypted and no second prompt appears.
    All the machinery — the menu route, the dialogs, why not a caret — lives in
    `_encrypt_block_with`; this is that plus the document and the check below.
    """
    _dump(window, """(() => { window.ediSetContent(%s); return { d: 1 }; })()""" % json.dumps(markdown))
    _wait(window, "(() => ({ p: !!document.querySelector('#editor-container p') }))()",
          lambda d: d.get("p") is True, timeout=25)
    _encrypt_block_with(window, needle)
    # The contract: the block that was asked for is the one now open. Without this
    # the helper would happily return after encrypting some other block, and every
    # gate below would be testing a different document than it reads like.
    opened = _wait(
        window,
        """(() => ({
          text: (document.querySelector('.encrypted-block-reveal') || { textContent: '' }).textContent,
          blocks: [...document.querySelector('#editor-container > .ProseMirror').children]
            .map((el) => el.className),
        }))()""",
        lambda d: needle in d.get("text", ""),
        timeout=10,
    )
    assert sum(1 for c in opened["blocks"] if "encrypted-block" in c) == 1, opened


def _reveal_selection(window, needle):
    """Select the open reveal's own text and put the caret in the reveal.

    **A DOM range, and then a settle.** ProseMirror reads the DOM selection
    *asynchronously* — on `selectionchange`, after the fact — so a range that exists
    in the browser is not yet a selection in the editor that will act on it, and the
    copy command reads the editor. Asking for it by keyboard instead looks tidier and
    does not work here at all: a synthetic `Ctrl+A` on a reveal is never handled by
    that editor, so it silently leaves the selection empty. Measured both ways in the
    real engine; the range is the one that produces the selection the copy reads.

    The extra settle is not politeness. Without a cycle for the renderer to deliver
    `selectionchange`, the copy runs against an empty selection and the clipboard
    comes back empty — which is exactly the "does nothing at all" bug this gate
    exists for, reached from the wrong side.
    """
    out = _wait(window, """(() => {
      const reveal = document.querySelector('#editor-container .encrypted-block-reveal');
      if (!reveal) return { missing: true };
      const p = reveal.querySelector('p');
      if (!p) return { missing: true };
      const range = document.createRange();
      range.selectNodeContents(p);
      const sel = getSelection();
      sel.removeAllRanges(); sel.addRange(range);
      const pm = reveal.querySelector('.ProseMirror');
      pm.focus();
      return { selected: String(sel), inner: reveal.contains(pm) };
    })()""", lambda d: d.get("selected") is not None, timeout=10)
    assert not out.get("missing"), out
    assert needle in out["selected"], out
    _settle(window)
    focus = _dump(window, """(() => ({
      active: document.activeElement ? String(document.activeElement.className) : null,
      inReveal: !!(document.activeElement && document.activeElement.closest('.encrypted-block-reveal')),
      native: String(getSelection()).slice(0, 60),
    }))()""")
    assert focus["inReveal"], focus
    assert needle in focus["native"], (
        f"the reveal's editor threw the selection away again: {focus}")
    return out


def test_a_revealed_block_answers_its_own_copy_key(window):
    """`Ctrl+C` inside an unlocked block copies *that block's* text.

    This is the user-visible payoff of the whole nested-editor question, and the
    behaviour it replaces is that **the three clipboard keys do nothing at all**
    inside a reveal. Not "copy the wrong thing" — nothing: the reveal is a bare
    `.ProseMirror` inside `.encrypted-block-reveal`, which matched none of the four
    selectors `focusIsForeign` claimed, so the window handler was reached, was not
    seen as foreign, `preventDefault()`ed the key (suppressing the nested editor's
    own copy too) and then called `editCopy` against the **outer** view, whose
    selection is empty because the caret went into the reveal.

    **Asserted by behaviour, not by reading `focusIsForeign`.** The point of the
    change is that a nested editor answers its own keys, and the way to know that
    is what landed on the clipboard.

    The other half is that the key is *routed* rather than declined. Letting the
    browser's own copy run is the obvious cheap fix and it leaks: the DOM selection
    spans a block boundary, so a drag from the outer prose into the reveal puts the
    plaintext in `getSelection().toString()` while nothing paints it. The rule is
    resolve the editor from focus and act on *that* editor's selection, which is
    inside the block by construction.
    """
    from PySide6.QtGui import QGuiApplication
    _encrypt_and_reveal(window, "The passphrase is hunter-two, kept on the tab.\n", "hunter-two")

    sel = _reveal_selection(window, "hunter-two")

    QGuiApplication.clipboard().clear()
    # **From the reveal's own editor, not the outer one.** The key is pressed on
    # whatever has focus; `_ctrl_key` dispatches on the outer `.ProseMirror`, whose
    # ProseMirror handler then reads the *reveal's* DOM selection as if it were its
    # own — adopting a NodeSelection on the encrypted block — and the copy that comes
    # back is that block's placeholder. No reader can make that gesture.
    _ctrl_key_on(window, ".encrypted-block-reveal .ProseMirror", "c")
    text = _clipboard_text()
    assert "hunter-two" in text, (
        f"Ctrl+C inside a reveal copied the wrong thing, or nothing: {text[:80]!r}")


def test_a_drag_across_an_open_block_copies_the_placeholder_not_the_secret(window):
    """A range bracketing an *open* block paints nothing inside it and copies the
    placeholder.

    Paint and copy have to agree that the block is an object, and this is the half
    a paint test cannot see. Measured in the real engine, and reproduced here: the
    DOM selection from prose to prose **across** an open block contains the secret
    (`getSelection().toString()` returns it) while **not one pixel inside the block
    changes** — Chromium paints per editing host and this selection's anchor is in
    the outer one. A drag therefore looks like it selected prose, with the secret
    silently inside the range.

    So the moment any path trusted the *native* selection, `Ctrl+C` would put a
    decrypted secret on the clipboard with nothing on screen to say so. What stands
    in the way is that the key is **routed** to the editor that has focus rather
    than declined and left to the browser — so the copy reads the editor's own
    selection, which excludes the block, and renders it as the placeholder.

    Note the shape of the leak, because it is the measured one and not the obvious
    one: a selection anchored *inside* the reveal and extended out is refused by
    Chromium outright (the native text stops at the block's boundary). It is the
    bracket — prose to prose — that walks the block's DOM on the way past.
    """
    from PySide6.QtGui import QGuiApplication
    _encrypt_and_reveal(
        window,
        "Before the secret.\n\nThe passphrase is hunter-two, kept on the tab.\n\nAfter the secret.\n",
        "hunter-two",
    )

    # The box inside the reveal to watch: the revealed paragraph's own text rect,
    # read before any selection exists so the "before" sample is of an untouched
    # page rather than of a stale frame.
    box = _dump(window, """(() => {
      const p = document.querySelector('.encrypted-block-reveal p');
      if (!p) return { missing: true };
      const r = p.getBoundingClientRect();
      return { box: [Math.round(r.left), Math.round(r.top),
                     Math.round(r.right), Math.round(r.bottom)], text: p.textContent };
    })()""")
    assert not box.get("missing"), box
    assert "hunter-two" in box["text"], box

    # A document selection that brackets the open block, exactly as a drag across
    # one makes. `selectAll` is the honest way to get one — it goes through the
    # editor's own state, where a hand-made DOM range gets reconciled away.
    #
    # The outer editor is focused first because **`selectAll` means "select all in the
    # editor I am in"**, which is the focus-resolution rule the clipboard commands got
    # in Phase 2 and select-all did not: opening a block leaves focus inside it, so
    # without this the command would select the block and not the document — correct,
    # and not what this test is about.
    _dump(window, "(() => { document.querySelector('#editor-container > .ProseMirror').focus();"
                  " return { d: 1 }; })()")
    _dump(window, "(() => { window.ediMenuCommand('selectAll'); return { d: 1 }; })()")
    _wait(window, BLOCK_OUTLINES, lambda d: len(d["selected"]) >= 1, timeout=10)
    before = _dominant_pixel(window, box["box"])

    # Stretch the DOM selection from the first outer paragraph to the last, which
    # is what a drag ending in prose past the block produces, and which makes
    # Chromium walk the block's DOM on the way.
    native = _dump(window, """(() => {
      const editor = %s;
      const own = [...editor.querySelectorAll('p')]
        .filter((p) => !p.closest('.encrypted-block-reveal'));
      if (own.length < 2) return { missing: true, own: own.length };
      const sel = getSelection();
      sel.setBaseAndExtent(own[0].firstChild, 0,
                           own[own.length - 1].firstChild,
                           own[own.length - 1].firstChild.length);
      return { text: String(sel).slice(0, 240) };
    })()""" % OUTER_EDITOR)
    assert "hunter-two" in native.get("text", ""), (
        "the DOM selection no longer spans the block, so this gate is not testing "
        f"the leak it exists for: {native}")

    # **And nothing painted inside it.** The secret is in the range and the screen
    # does not show it, which is the whole reason the copy has to be the editor's
    # and not the browser's.
    after = _dominant_pixel(window, box["box"])
    assert after == before, (
        "a range bracketing an open block painted inside it, so the block is not "
        f"reading as an object: {before} -> {after}")

    QGuiApplication.clipboard().clear()
    _ctrl_key(window, "c")
    text = _clipboard_text()
    assert "hunter-two" not in text, (
        "the plaintext of an open block reached the clipboard from outside it: "
        f"{text[:160]!r}")
    assert "[encrypted block]" in text, (
        f"the copy should say the block is an object: {text[:160]!r}")


def test_ctrl_c_copies_the_document_as_rich_text(window):
    """`Ctrl+A` then `Ctrl+C` puts the whole document on the clipboard, as HTML+text.

    This is the report: `Ctrl+A` then `Ctrl+C` copied nothing, while **Edit → Copy**
    worked. That signature is not a shortcut bound to the wrong thing, it is a
    shortcut bound to *nothing*: Qt never claimed it (a `\t` in a QAction label
    gives the action no shortcut), and ProseMirror has no `Mod-c` binding — it
    answers a native `copy` DOM event, which a webview whose selection is managed in
    JavaScript does not reliably produce. So the page now routes the key to
    `editCopy`, which is exactly what the menu item calls.
    """
    from PySide6.QtGui import QGuiApplication
    _spreadsheets(window)
    QGuiApplication.clipboard().clear()

    _ctrl_key(window, "a")
    # One marked block, not four: on this document the formula block is the only
    # object — the three tables are text in a range now and paint their cells. The
    # wait is here to know a selection exists at all, not to count marks.
    marked = _wait(window, BLOCK_OUTLINES, lambda d: len(d["selected"]) >= 1, timeout=10)
    assert len(marked["selected"]) == 1, marked["selected"]

    _ctrl_key(window, "c")
    text = _clipboard_text()
    assert text, "Ctrl+C put nothing on the clipboard"
    assert "GREET(name)" in text, f"not the document: {text[:80]!r}"
    assert text.count("|") > 20, f"the tables are missing: {text[:80]!r}"

    # **Rich text as well as plain** — that is what makes this different from
    # Ctrl+Shift+C, and it is what `editCopy` has always sent for the menu item.
    mime = QGuiApplication.clipboard().mimeData()
    assert mime is not None and mime.html(), "no HTML on the clipboard: plain text only"
    assert "GREET" in mime.html(), mime.html()[:80]
    assert mime.text() == text, "the plain-text flavour does not match"

    # ...and Ctrl+Shift+C is still *plain Markdown*, which is the difference between
    # the two keys and the reason both exist.
    QGuiApplication.clipboard().clear()
    _ctrl_key(window, "c", shiftKey="true")
    markdown = _clipboard_text()
    assert markdown, "Ctrl+Shift+C stopped working"
    assert "GREET(name)" in markdown, markdown[:80]
    shifted = QGuiApplication.clipboard().mimeData()
    assert shifted is not None and not shifted.html(), (
        "Ctrl+Shift+C must stay plain text; it is the Markdown key")


def test_paste_is_not_stolen_from_a_field_or_a_code_editor(window):
    """The clipboard keys yield to whatever actually holds the caret.

    A masked field's revealed input, a spreadsheet cell and a block's raw-markdown
    editor each have their own clipboard behaviour, and a document-level Copy in the
    middle of one would either copy the wrong thing or nothing. Pinned on a block in
    its Source form, which is the case most likely to be got wrong.
    """
    _spreadsheets(window)
    _ctrl_key(window, "a")
    _dump(window, """(() => {
      const b = document.querySelector('#editor-container .block-control-representation');
      b.click();
      return { d: 1 };
    })()""")
    _wait(window, "(() => ({ s: !!document.querySelector('#editor-container .cm-editor') }))()",
          lambda d: d.get("s") is True, timeout=10)

    # Inside the CodeMirror the handler must not claim the key, so the editor's own
    # copy runs and there is nothing on the document clipboard to contradict it.
    inside = _dump(window, """(() => {
      const el = document.querySelector('#editor-container .cm-content');
      const before = document.activeElement;
      for (const type of ['keydown', 'keyup']) {
        el.dispatchEvent(new KeyboardEvent(type, Object.assign(
          { key: 'c', code: 'KeyC', keyCode: 67, bubbles: true, cancelable: true },
          { ctrlKey: true, metaKey: true })));
      }
      return { prevented: false, focusedInside: document.activeElement === before };
    })()""")
    assert inside["focusedInside"], inside


def test_select_all_then_copy_reaches_the_clipboard(window):
    """`Ctrl+A` then `Ctrl+C`: the markdown of the whole document, on the clipboard.

    Every route is exercised, because they are different code: the page's own key
    handling, and the shell's menu commands that the Qt actions call. The report was
    that the keyboard did nothing while the menu worked, which is the signature of a
    `\t` label that never bound anything — so this asserts the *outcome* rather than
    that a shortcut exists.
    """
    from PySide6.QtGui import QGuiApplication
    _spreadsheets(window)

    def key(k):
        return _dump(window, """(() => {
          const el = document.querySelector('#editor-container .ProseMirror');
          for (const type of ['keydown', 'keyup']) {
            el.dispatchEvent(new KeyboardEvent(type, Object.assign(
              { key: %s, code: 'Key%s', keyCode: %d, bubbles: true, cancelable: true },
              { ctrlKey: true, metaKey: true })));
          }
          return { sent: true };
        })()""" % (repr(k).replace("'", '"'), k.upper(), ord(k.upper())))

    clipboard = _clipboard_text

    # 1. The page's own path: select all, then its `copy` handler. The `copy` event
    # is dispatched by hand because Chromium only fires one for a *real* key press,
    # and a synthetic keydown cannot become one — which is also why `QTest` keys
    # cannot test a shortcut here.
    key("a")
    # One marked block, not four: on this document the formula block is the only
    # object — the three tables are text in a range now and paint their cells. The
    # wait is here to know a selection exists at all, not to count marks.
    marked = _wait(window, BLOCK_OUTLINES, lambda d: len(d["selected"]) >= 1, timeout=10)
    assert len(marked["selected"]) == 1, marked["selected"]

    written = _dump(window, """(() => {
      const el = document.querySelector('#editor-container .ProseMirror');
      let text = null;
      const ev = new ClipboardEvent('copy', { bubbles: true, cancelable: true });
      Object.defineProperty(ev, 'clipboardData', { value: {
        setData: (type, value) => { if (type === 'text/plain') text = value; },
        getData: () => '', clearData: () => {}, types: ['text/plain'],
      }, configurable: true });
      el.dispatchEvent(ev);
      return { len: text === null ? 0 : text.length, head: (text || '').slice(0, 60) };
    })()""")
    assert written["len"] > 100, f"the page's copy handler wrote nothing: {written}"
    assert "GREET(name)" in written["head"], written

    # 2. The shell's commands, which is what the Qt actions call.
    QGuiApplication.clipboard().clear()
    _dump(window, "(() => { window.ediMenuCommand('selectAll'); return { d: 1 }; })()")
    _dump(window, "(() => { window.ediMenuCommand('copy'); return { d: 1 }; })()")
    text = clipboard()
    assert text, "Edit -> Copy put nothing on the clipboard"
    assert "GREET(name)" in text, f"the copied text is not the document: {text[:80]!r}"
    # The formula block and every table, in order.
    assert text.count("|") > 20, f"the copied text is missing the tables: {text[:80]!r}"


def test_a_click_with_nothing_to_select_drops_a_visual_tables_fill(window):
    """After `Ctrl+A`, a click that selected nothing drops the paint over every other table.

    The report: *once you select all there's no way to unselect*, in a document of nothing
    but tables. `Ctrl+A` paints every cell of every table in the document, and this view's
    `stopEvent` used to return `true` for **every** event in the block — so no press inside a
    table could reach ProseMirror, the selection could not change, and nothing cleared the
    fill. Measured before the fix: 27 cells lit, and `Escape`, a click in a cell, a click on
    the table's own margin and a click elsewhere in the document all left them lit.

    **The fix has two halves and each is measured here separately**, because they are two
    different routes to the same place:

    - **a press beside the table reaches ProseMirror**, which it could not before — the
      block is only as wide as its grid, so that strip is the page's white space and the
      press is answered as white space, selecting nothing;
    - **a press in a cell that selected nothing drops the app's own selection** (§3.1's wall
      again: a range inside `contenteditable=false` is the browser's, but the fill over every
      cell is ours and only ProseMirror's selection drives it).

    A click then leaves **the one block it landed on** painted, because a selection covering
    a whole block is what a selected block looks like (§7.2) — so the claim is "the paint over
    every *other* table is gone", not "nothing is painted".

    **One thing this deliberately does not assert**, and it is the harness's limit rather
    than the app's: that a click in prose clears the cells outright. A synthetic `mousedown`
    cannot move the browser's caret (measured: after the click the native selection was still
    the same 65-character range), so the browser's signal in `TablePlainView.paintSelection`
    cannot be made to go quiet from here — only a real press does that, and a key/mouse event
    sent to the Qt window does not reach the page. Asserting it would be asserting something
    this suite cannot see.
    """
    def _cells():
        return _dump(window, """(() => ({
          cells: document.querySelectorAll('.ss-cell-in-selection').length,
          boxes: document.querySelectorAll('.ss-plain-selection-rect').length,
          selectedNodes: [...document.querySelectorAll('.ProseMirror-selectednode')]
            .map((el) => String(el.className).split(' ')[0]),
        }))()""")

    def _select_all():
        _dump(window, "(() => { document.querySelector('#editor-container .ProseMirror').focus();"
                      " return { d: 1 }; })()")
        _dump(window, """(() => {
          for (const type of ['keydown', 'keyup']) {
            document.dispatchEvent(new KeyboardEvent(type, {
              key: 'a', code: 'KeyA', keyCode: 65, which: 65,
              ctrlKey: true, metaKey: true, bubbles: true, cancelable: true }));
          }
          return { d: 1 };
        })()""")
        _settle(window)

    def _press(where, index=0, dx=0):
        return _dump(window, """(() => {
          const block = document.querySelectorAll('#editor-container .ss-plain')[%d];
          const table = block.querySelector('.ss-plain-table');
          const box = table.getBoundingClientRect();
          let x, y, target;
          if (%s === 'margin' || %s === 'page') {
            // **Beside the grid.** The block is the whole row — a table's box is
            // the editor's column, exactly like a paragraph's — so both of these
            // points are inside the block: `margin` is 8px past the grid and `page`
            // is far into the empty row. Both are the scroller around the grid
            // (`.ss-plain-scroll.block-margin`), which is white space, and both are
            // answered the same way.
            x = Math.round(box.right + (%s === 'page' ? 200 : 8));
            y = Math.round(box.top + box.height / 2);
            target = document.elementFromPoint(x, y);
          } else {
            const cell = table.querySelectorAll('tbody td')[3];
            const c = cell.getBoundingClientRect();
            x = Math.round(c.left + c.width / 2);
            y = Math.round(c.top + c.height / 2);
            target = document.elementFromPoint(x, y);
          }
          if (!target) return { missing: true };
          // **The press is at `x` and only the release moves**, or a "drag" is two clicks
          // at the same point and the movement guard has nothing to see.
          target.dispatchEvent(new MouseEvent('mousedown',
            { bubbles: true, cancelable: true, button: 0, clientX: x, clientY: y }));
          for (const type of ['mouseup', 'click']) {
            target.dispatchEvent(new MouseEvent(type,
              { bubbles: true, cancelable: true, button: 0, clientX: x + %d, clientY: y }));
          }
          return { at: String(target.className || target.tagName).split(' ')[0] };
        })()""" % (index, json.dumps(where), json.dumps(where), json.dumps(where), dx))

    # **Half one, which has since changed its mind — and the change is the point.** This used
    # to assert that a press on the table's own margin *selects the table*, "as it always did
    # for a diagram". A click in the empty strip beside a small grid was reported as painting
    # "all of the pixels between the left and right margin" with "nowhere to click", and the
    # empty strip is the space *around* a table rather than its surface: measured, the press
    # selected the table and the selection painted the whole width of the block while the words
    # stopped at the grid. It is now answered as the white space it is (`press.ts`), and
    # the gate for that is `test_the_space_beside_a_table_is_white_space_not_part_of_the_table`.
    # What stays here is the half that is still true: the press no longer reaches ProseMirror as
    # a *block* press, so it selects nothing.
    _dump(window, "(() => { window.ediSetContent(%s); return { d: 1 }; })()"
          % json.dumps("Prose above.\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |\n"
                       "\nProse below.\n"))
    _wait(window, "(() => ({ t: !!document.querySelector('#editor-container .ss-plain') }))()",
          lambda d: d.get("t") is True, timeout=25)
    # **The space beside a table's grid is white space, and the block knows it.**
    # The block is the row (like a paragraph, whatever the width of what it
    # contains), so the empty room beside the grid is the scroller's own margin,
    # marked `.block-margin` and answered by `frontend/editor/blocks/press.ts` as white space. Both
    # distances are checked, because "beside the table" has to mean the same thing
    # at the grid's edge and further out into the row.
    margin = _press('margin')
    assert not margin.get("missing"), margin
    assert margin["at"] == "ss-plain-scroll", (
        f"8px past the grid is the block's own margin around it, whose presses are"
        f" white space: {margin}")
    page = _press('page')
    assert not page.get("missing"), page
    assert page["at"] == "ss-plain-scroll", (
        f"and further out into the row is the same margin: {page}")
    _settle(window)
    picked = _cells()
    assert picked["selectedNodes"] == [], (
        f"and it is not a press on the table, so it selects no block: {picked}")

    # **Half two, in the reported document — nothing but tables.** A click that selected
    # nothing drops the paint over every *other* table; it leaves the table it landed on
    # painted, because a selection covering a whole block is what a selected block looks like
    # (§7.2), and that is the same answer a diagram gives.
    _dump(window, "(() => { window.ediSetContent(%s); return { d: 1 }; })()"
          % json.dumps(TABLE_ONLY_DOC))
    _wait(window, "(() => ({ t: document.querySelectorAll('#editor-container .ss-plain').length }))()",
          lambda d: d.get("t", 0) >= 3, timeout=25)
    _select_all()
    every = _cells()
    assert every["cells"] == 27, f"three tables, every cell painted: {every}"
    assert every["selectedNodes"] == [], f"and no block is an object yet: {every}"

    # **Half two: one click in a cell drops the paint everywhere, the clicked table included.**
    # It used to leave the clicked table selected (`Selection.near` answered a press in the
    # table's upper half with a `NodeSelection` on the table itself), so deselecting took two
    # clicks. The click now puts a caret beside the table, as a press beside it does.
    _select_all()
    assert _cells()["cells"] == 27, "select-all again, from a clean slate"
    in_cell = _press('cell', index=1)
    assert not in_cell.get("missing"), in_cell
    _settle(window)
    rest = _cells()
    assert rest["cells"] == 0 and rest["selectedNodes"] == [], (
        f"one click in a cell drops the selection, the clicked table included: {rest}")

    # **A drag in a cell is not answered**: the browser is making a text selection, and a
    # press that moved is not a click.
    _select_all()
    dragged = _press('cell', index=1, dx=40)
    assert not dragged.get("missing"), dragged
    _settle(window)
    untouched = _cells()
    assert untouched["cells"] == 27 and untouched["selectedNodes"] == [], (
        f"a drag is a text selection, not a click to answer: {untouched}")

    # **A press with a modifier is not answered either**: `Ctrl`+click extends a selection,
    # and clearing it there would fight the reader.
    _select_all()
    modified = _dump(window, """(() => {
      const table = document.querySelectorAll('#editor-container .ss-plain')[1];
      const cell = table.querySelectorAll('tbody td')[3];
      const c = cell.getBoundingClientRect();
      const x = Math.round(c.left + c.width / 2), y = Math.round(c.top + c.height / 2);
      const at = document.elementFromPoint(x, y);
      for (const type of ['mousedown', 'mouseup', 'click']) {
        at.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, button: 0,
          clientX: x, clientY: y, ctrlKey: true, metaKey: true }));
      }
      return { at: String(at.className || at.tagName) };
    })()""")
    assert not modified.get("missing"), modified
    _settle(window)
    held = _cells()
    assert held["cells"] == 27, (
        f"Ctrl+click is extending a selection, not dropping one: {held}")


def test_a_press_in_a_document_with_nowhere_to_type_creates_nothing(window):
    """Clicking around a document must not change it — including where there is nowhere to type.

    The report that started this was that a caret is *nearly impossible to place* in a document
    made only of tables and code blocks, and the fix for it was to **insert a paragraph on a
    click** in the white space. That fix has been withdrawn: *"clicking around a document
    shouldn't create blocks."* The argument for it was that Word and Docs do the same; the
    argument against it is stronger here, because a stray click **edits the reader's file** —
    it marks the document dirty, and the line it left is a thing the reader has to notice and
    undo. A rule a reader cannot predict is not worth a feature.

    So the claims here are all refusals, and the last one is the answer to the original report:

    - **a press in the editor's white space creates nothing** — no line, no dirty file;
    - **a press in the empty space beside a small table creates nothing** either, which is the
      same rule in the place the two bugs met;
    - **and the way to write in such a document is the sheet**: one click in the block's own
      cluster, and it is a surface that takes a caret.
    """
    def _load(doc):
        _dump(window, "(() => { window.ediSetContent(%s); return { d: 1 }; })()"
              % json.dumps(doc))
        _wait(window, "(() => ({ t: document.querySelectorAll('#editor-container .ss-plain')"
                      ".length }))()", lambda d: d.get("t", 0) >= 3, timeout=25)

    def _blocks():
        """The document's top-level blocks, **and not the gap cursor**: `prosemirror-gapcursor`'s
        fake cursor is a direct child of the editor's DOM, so counting it as a paragraph would
        be counting the very affordance this rule is about."""
        return _dump(window, """(() => ({ kinds: [...document.querySelectorAll(
          '#editor-container > .ProseMirror > *')]
          .filter((b) => !b.classList.contains('ProseMirror-gapcursor'))
          .map((b) => b.classList.contains('ss-plain') ? 'table'
            : b.classList.contains('runnable-block') ? 'code'
            : b.classList.contains('spreadsheet') ? 'sheet' : 'para'),
          gapCursors: document.querySelectorAll('#editor-container .ProseMirror-gapcursor').length,
        }))()""")

    def _gap_cursors():
        return _blocks()["gapCursors"]

    def _dirty():
        return _dump(window, "(() => ({ markdown: window.ediGetMarkdown ? "
                      "window.ediGetMarkdown().length : -1 }))()")

    _load(TABLE_ONLY_DOC)
    before = _blocks()
    before_kinds = before["kinds"]
    assert before_kinds == ["code", "table", "table", "table"], before

    # Three presses, three regions a reader aims at: beside a block, in the gap between two, and
    # below the last block on the scroller.
    pressed = _dump(window, """(() => {
      const blocks = [...document.querySelectorAll('#editor-container > .ProseMirror > *')];
      const grid = blocks[1].querySelector('.ss-plain-table').getBoundingClientRect();
      const points = [
        { name: 'beside', x: Math.round(grid.right + 40), y: Math.round(grid.top + 20) },
        { name: 'between', x: Math.round(grid.left + 8),
          y: Math.round((blocks[1].getBoundingClientRect().bottom
            + blocks[2].getBoundingClientRect().top) / 2) },
        { name: 'below', x: Math.round(grid.left + 8),
          y: Math.round(blocks[blocks.length - 1].getBoundingClientRect().bottom + 60) },
      ];
      const hit = [];
      for (const p of points) {
        const at = document.elementFromPoint(p.x, p.y);
        if (!at) { hit.push({ name: p.name, missing: true }); continue; }
        for (const t of ['mousedown', 'mouseup', 'click']) {
          at.dispatchEvent(new MouseEvent(t, { bubbles: true, cancelable: true, button: 0,
            clientX: p.x, clientY: p.y }));
        }
        hit.push({ name: p.name,
                   at: String(at.className || at.id || at.tagName).split(' ')[0] });
      }
      return { hit: hit };
    })()""")
    _settle(window)

    after = _blocks()
    assert after["kinds"] == before_kinds, (
        f"**a press creates nothing**, in a document where there is nowhere to type and in the "
        f"three regions a reader aims at: {before_kinds} -> {after}; {pressed}")
    assert [h.get("missing") for h in pressed["hit"]] == [None, None, None], (
        f"and every press actually landed somewhere: {pressed}")

    # **And it gives the affordance the original report asked for, without the edit.** A press
    # in the white space of a document with no caret-capable textblock draws a **gap cursor** —
    # the mark at the height of the block, on the side that was pressed — which is what the
    # report described and what the withdrawn insert was standing in for. The difference is that
    # the mark is not a block: nothing in the document changed.
    assert _gap_cursors() >= 1, (
        f"a press where there is nowhere to type offers the gap cursor, which is the affordance"
        f" and not an edit: {after}")

    # --- **And the way to write in such a document is the sheet**: one click in the block's own
    # cluster, and a surface that takes a caret. That is the answer to "nowhere to type", and it
    # costs the reader one click rather than a document edit.
    opened = _dump(window, """(() => {
      const name = (b) => (b.getAttribute('aria-label') || '') + ' ' + (b.title || '');
      const btn = [...document.querySelectorAll('#editor-container .ss-plain .block-controls button')]
        .find((b) => /sheet|spread|edit/i.test(name(b)));
      if (!btn) return { noButton: true };
      btn.click();
      return { label: btn.getAttribute('aria-label') };
    })()""")
    assert not opened.get("noButton"), opened
    _wait(window, "(() => ({ s: !!document.querySelector('#editor-container .ss-grid') }))()",
          lambda d: d.get("s") is True, timeout=15)
    # The grid takes focus a frame after it is drawn (`focusSpreadsheetGrid`), so
    # its existing is not yet the caret being in it.
    _settle(window)
    focus = _dump(window, """(() => ({
      grid: !!document.querySelector('#editor-container .ss-grid'),
      /** Inside the grid rather than anywhere else — the sheet *is* the typing surface, which is
       * the whole answer to "nowhere to type". */
      focusInsideGrid: !!(document.activeElement &&
        document.querySelector('#editor-container .ss-grid').contains(document.activeElement)),
      focus: document.activeElement
        ? document.activeElement.tagName + '.' +
          String(document.activeElement.className).split(' ')[0] : null,
    }))()""")
    assert focus["grid"] is True, f"the sheet is open: {focus}"
    assert focus["focusInsideGrid"] is True, (
        f"and the caret is inside it, which is the point of opening it: {focus}")

def test_the_space_beside_a_table_is_white_space_not_part_of_the_table(window):
    """A small table in a wide editor: the empty space beside it must read as empty space.

    The report, after the deselect fix: *the selection box is all of the pixels all the way
    between the left and right margin*, with a 2x2 table and white space around it, and
    *nowhere to click*. Both halves were one gesture, and both were measured:

    - a click 60px right of a 63px grid **selected the table**, and a selected table was
      painted by `selectionHighlightPlugin` on the **block** — a 14%-accent fill and a 2px
      outline running **48→1256**, the full width between the margins, with all four cells lit
      besides. A tiny table in a wide editor therefore reads as a selected *row*;
    - and it left **no caret anywhere**, so the space beside the table was nowhere to click.

    **Every block is as wide as the text column** — that is what a block is here — and a table's
    content is its grid, which is as wide as its columns and no wider. So the claims are:

    - **a selected Visual table is painted on the grid**, the way a diagram's outline already
      hugs the drawing: the fill and the outline move off the block onto `ss-plain-table`, and
      the block paints nothing at all;
    - **a click in the empty strip beside the grid is a click in the white space**, so it gives
      a caret — the nearest prose where there is prose, and a new line where there is none,
      which is the `spreadsheets.md` case. It never selects the table, because that empty strip
      is not the table's surface but the space *around* it.

    A click **on the grid** is still a click on the table and still selects it, which is what
    "the empty space is not the table" has to leave alone.
    """
    def _read():
        return _dump(window, """(() => {
          const box = (el) => { if (!el) return null; const r = el.getBoundingClientRect();
            return [Math.round(r.left), Math.round(r.right)]; };
          const block = document.querySelector('#editor-container .ss-plain');
          const grid = block.querySelector('.ss-plain-table');
          const gridCs = getComputedStyle(grid);
          const sel = getSelection();
          const el = sel.anchorNode
            ? (sel.anchorNode.nodeType === 3 ? sel.anchorNode.parentElement : sel.anchorNode)
            : null;
          const blocks = [...document.querySelectorAll('#editor-container > .ProseMirror > *')];
          const indexOf = (n) => blocks.indexOf(n
            ? n.closest('#editor-container > .ProseMirror > *') : null);
          return {
            gridX: box(grid),
            blockX: box(block),
            pmX: box(document.querySelector('#editor-container .ProseMirror')),
            gridPaints: getComputedStyle(grid).outlineStyle !== 'none' ||
              gridCs.backgroundColor !== 'rgba(0, 0, 0, 0)',
            blockPaints: getComputedStyle(block).backgroundColor !== 'rgba(0, 0, 0, 0)' ||
              getComputedStyle(block).outlineStyle !== 'none',
            blockSelected: block.classList.contains('ProseMirror-selectednode'),
            cellsPainted: document.querySelectorAll('.ss-cell-in-selection').length,
            kinds: [...document.querySelectorAll('#editor-container > .ProseMirror > *')]
              .filter((b) => !b.classList.contains('ProseMirror-gapcursor'))
              .map((b) => b.classList.contains('ss-plain') ? 'table'
                : b.classList.contains('mermaid') ? 'diagram'
                : b.classList.contains('runnable-block') ? 'code'
                : b.querySelector('hr') !== null ? 'rule' : 'para'),
            /** The gap cursor is a direct child of the editor's DOM, so `blocks` counts it. */
            gapCursors: document.querySelectorAll('#editor-container .ProseMirror-gapcursor').length,
            caretInBlock: indexOf(el ? el.closest('p') ?? el : null),
            caretText: (el ? el.closest('p') : null)?.textContent.slice(0, 14) ?? null,
            collapsed: sel.isCollapsed,
          };
        })()""")

    def _load(doc):
        _dump(window, "(() => { window.ediSetContent(%s); return { d: 1 }; })()"
              % json.dumps(doc))
        _wait(window, "(() => ({ t: !!document.querySelector('#editor-container .ss-plain') }))()",
              lambda d: d.get("t") is True, timeout=25)

    def _click_where(where):
        """Click the empty space beside the grid, or the grid itself, and say what it hit."""
        return _dump(window, """(() => {
          const block = document.querySelector('#editor-container .ss-plain');
          const g = block.querySelector('.ss-plain-table').getBoundingClientRect();
          const x = %s, y = Math.round(g.top + g.height / 2);
          const at = document.elementFromPoint(x, y);
          if (!at) return { missing: true };
          for (const t of ['mousedown', 'mouseup', 'click']) {
            at.dispatchEvent(new MouseEvent(t,
              { bubbles: true, cancelable: true, button: 0, clientX: x, clientY: y }));
          }
          return { at: String(at.className || at.id || at.tagName).split(' ')[0] };
        })()""" % where)

    beside = "(() => Math.round(document.querySelector('#editor-container .ss-plain')" \
             ".querySelector('.ss-plain-table').getBoundingClientRect().right + 60))()"
    in_grid = "(() => { const c = document.querySelector('#editor-container .ss-plain')" \
              ".querySelectorAll('tbody td')[1].getBoundingClientRect();" \
              " return Math.round(c.left + c.width / 2); })()"

    # --- The reported document: a small table with prose around it.
    _load("Prose above.\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\n\nProse below.\n")
    start = _read()
    # **A 2x2 table is a tiny grid in a wide editor**, which is the whole of the report.
    # The block is the row, exactly like a paragraph whose text stops short of the edge:
    # it spans the column and the grid inside it is 63px wide, so the room to the right
    # is the block's own margin and is answered as white space.
    assert start["blockX"][1] - start["blockX"][0] > 300, (
        f"the block is the row, as it is for every block: {start}")
    assert start["gridX"][1] - start["gridX"][0] < 200, (
        f"and a 2x2 grid is tiny inside it, which is the whole of the report: {start}")
    assert start["gridX"][0] == start["blockX"][0], (
        f"the grid starts at the block's left edge: {start}")
    assert start["pmX"][1] - start["gridX"][1] > 300, (
        f"and the editor is far wider than it: {start}")

    # **A click in the empty strip gives a caret**, and paints nothing at all. 60px past the
    # grid is the block's own margin around the grid (`.ss-plain-scroll.block-margin`), which
    # paints nothing and is classified as white space by `frontend/editor/blocks/press.ts` — so what this asserts
    # is the answer, not which box took the press.
    hit = _click_where(beside)
    assert hit.get("missing") is not True and hit["at"] == "ss-plain-scroll", (
        f"this press has to land on the block's margin beside the grid to test anything —"
        f" the grid stops at its edge and the block's own row continues: {hit}")
    _settle(window)
    beside_out = _read()
    assert beside_out["blockSelected"] is False, (
        f"the space beside a table is not the table: {beside_out}")
    assert beside_out["cellsPainted"] == 0 and beside_out["blockPaints"] is False, (
        f"and it paints nothing: {beside_out}")
    assert beside_out["kinds"] == ["para", "table", "para"], (
        f"no line was added either — this document has prose to put the caret in: {beside_out}")
    # **The caret is beside the table, not on it.** Which prose paragraph is nearest is a
    # fact of the layout (the one above is as close as the one below), and a synthetic press
    # does not always move the browser's own caret, so the claim is the one that separates the
    # two answers: a caret (collapsed, in prose) rather than a block selection, which is
    # collapsed-not and paints the whole table.
    assert beside_out["collapsed"] is True and beside_out["caretInBlock"] != 1, (
        f"a click in the white space puts the caret in the prose beside the table, and never"
        f" on it: {beside_out}")

    # **A click in a cell is the browser's** — the cells are claimed, because a range inside
    # `contenteditable=false` is the browser's selection and the app's painter is per cell
    # (`frontend/spreadsheet/table-text-selection.ts`). So a cell click is not how a table gets selected, and the
    # claim here is only that it does not drag the block along with it.
    hit = _click_where(in_grid)
    assert hit.get("missing") is not True, hit
    _settle(window)
    cell_out = _read()
    assert cell_out["blockSelected"] is False and cell_out["cellsPainted"] == 0, (
        f"a click in a cell selects no cells and no block: {cell_out}")

    # **And the paint, which is the other half of the report.** A selected Visual table was
    # painted by `selectionHighlightPlugin` on the **block**, and the block is as wide as the
    # text column: measured, a 14%-accent fill and a 2px outline running 48→1256 around a 63px
    # grid, which reads as a selected row with a table in it.
    #
    # **Moving that ring onto the grid does not work either, and both halves are measured** —
    # which is why the paint is the cells and nothing else:
    #
    # - *Outside the grid it is clipped away on three sides.* `.ss-plain-scroll` is
    #   `overflow-x: auto; overflow-y: hidden` and its box is the block's — the
    #   column's width (measured: a grid of 48,161→253,221 inside a scroller of
    #   48,161→1256,221), so an outline drawn 2px out is cut on the top, bottom and
    #   left and **only the right survives** — the report's *"only part of the blue
    #   selected border, on the right of the table"*, which read as a rendering
    #   artifact rather than as a selection.
    # - *Inside the grid it is painted over by the cells.* Every cell is
    #   `position: relative; isolation: isolate`, so the header row's own backgrounds cover a
    #   ring drawn inside the table's border: measured at `outline-offset: -2px` against a real
    #   grab of the page, the bottom and right segments paint on every sample and **the top on
    #   one of 49**.
    #
    # So this asserts what the stylesheet does with the class the app really applies — and that
    # the class is applied rather than reached by a gesture, because the harness cannot place a
    # caret to drive the `Ctrl+Shift+Down` that selects a block (a synthetic press does not move
    # the browser's caret). A click on the empty strip really did put `ProseMirror-selectednode`
    # on this block before the fix (measured), and ProseMirror puts that class on any selected
    # atom.
    _dump(window, """(() => {
      const block = document.querySelector('#editor-container .ss-plain');
      block.classList.add('ProseMirror-selectednode');
      return { d: 1 };
    })()""")
    _settle(window)
    painted = _read()
    assert painted["blockSelected"] is True, f"the class is on the block: {painted}"
    assert painted["blockPaints"] is False, (
        f"and the empty space beside it is not part of the selection: {painted}")
    assert painted["gridPaints"] is False, (
        f"and the grid draws no ring either — a selected Visual table wears its cells:"
        f" {painted}")
    _dump(window, """(() => {
      document.querySelector('#editor-container .ss-plain')
        .classList.remove('ProseMirror-selectednode');
      return { d: 1 };
    })()""")

    # --- And the document with nowhere to type: the empty strip gives a **line**, not a
    # selection, which is the `spreadsheets.md` case and the whole of the last fix.
    _load(TABLE_ONLY_DOC)
    _wait(window, "(() => ({ t: document.querySelectorAll('#editor-container .ss-plain')"
                  ".length }))()", lambda d: d.get("t", 0) >= 3, timeout=25)
    hit = _click_where(beside)
    assert hit.get("missing") is not True, hit
    _settle(window)
    nowhere = _read()
    assert nowhere["blockSelected"] is False and nowhere["cellsPainted"] == 0, (
        f"nowhere to type, the empty strip is not a request for a selection: {nowhere}")
    # **And it is not a request for a block either.** The empty strip beside a table used to make
    # a paragraph — withdrawn, because *"clicking around a document shouldn't create blocks"* —
    # so here it does nothing at all, and the affordance is the **gap cursor** the mark plugin
    # already draws: the caret-height line beside the block, on the side that was pressed.
    assert nowhere["kinds"] == ["code", "table", "table", "table"], (
        f"a press in the empty strip creates nothing: {nowhere}")
    # **And the gap cursor belongs to the other region.** A press in the strip *beside* the grid
    # is `frontend/editor/blocks/press.ts`'s (`space`, answered with the nearest text when there is one and refused
    # when there is not); the editor's *own* white space, past the last block, is where
    # `prosemirror-gapcursor` draws its mark, because ProseMirror maps that point to nothing at
    # all. Two answers, and neither of them an edit.
    _dump(window, """(() => {
      const blocks = [...document.querySelectorAll('#editor-container > .ProseMirror > *')];
      const last = blocks[blocks.length - 1].getBoundingClientRect();
      const x = Math.round(last.left + 8), y = Math.round(last.bottom + 60);
      const at = document.elementFromPoint(x, y);
      if (!at) return { missing: true };
      for (const t of ['mousedown', 'mouseup', 'click']) {
        at.dispatchEvent(new MouseEvent(t, { bubbles: true, cancelable: true, button: 0,
          clientX: x, clientY: y }));
      }
      return { at: String(at.className || at.id || at.tagName).split(' ')[0] };
    })()""")
    _settle(window)
    space = _read()
    assert space["gapCursors"] >= 1, (
        f"the editor's own white space offers the gap cursor — the mark, not the block: {space}")
    assert space["kinds"] == ["code", "table", "table", "table"], (
        f"and even that press creates nothing: {space}")


# -- the press classifier's table: block types by press regions ----------------------
#
# Every bug behind `frontend/editor/blocks/press.ts` was one press reaching six mechanisms that each answered a
# different question, and each rule was stated against whichever one the author was reading. This
# is the gate that makes the vocabulary checkable: **every region, for every block type, must
# classify — and the two refusals that are rules rather than wording are asserted as behaviour.**
#
# The document is inline rather than read from a file, for the reason `TABLE_ONLY_DOC` is: a test
# that depends on a file nobody keeps quietly stops running.
PRESS_TABLE_DOC = """Prose above.

```mermaid
graph TD
  A[Alpha] --> B[Beta]
```

```python
print("hello")
```

| A | B |
| --- | --- |
| 1 | 2 |

---

Prose below.
"""


def test_every_press_in_every_block_classifies_and_the_two_refusals_hold(window):
    """Block types by press regions: one classification each, and two refusals that hold.

    **The table is the point.** A rule about presses that is only ever checked on one block type
    is a rule about that block type — that is how "a press on a block selects it" (true of a
    diagram) became "a press on a block selects it" (false of the empty space beside a table).

    So each row below is a **region**, pressed through the real gesture, and each column is a
    **block type**. Four regions × five block types, and two refusals that are behaviour rather
    than wording:

    - **a press in a block's content is the block's business** — a cell press selects no cells
      and no block, because a range inside `contenteditable=false` is the browser's (§3.1).
    - **a press on a control is the button's** — the cluster's own button still does what it
      says, so a live sheet can always be closed from the sheet itself.

    A third refusal used to be here: **a press in a dimmed block is inert**. That was the
    withdrawn overlay's own rule, and the overlay is gone, so there is nothing left to refuse.
    """
    _dump(window, "(() => { window.ediSetContent(%s); return { d: 1 }; })()"
          % json.dumps(PRESS_TABLE_DOC))
    _wait(window, "(() => ({ t: document.querySelectorAll('#editor-container .ss-plain').length }))()",
          lambda d: d.get("t", 0) >= 1, timeout=25)
    out = []

    def _read():
        """What the document is made of, and where the selection is.

        **The anchor is only walked when it is an `Element`**, and that is not defensive
        padding: with a sheet open the browser's selection anchor is a node inside CodeMirror,
        which is neither an `Element` nor a text node, and `closest` is not a function on it.
        """
        return _dump(window, """(() => {
          const blocks = [...document.querySelectorAll('#editor-container > .ProseMirror > *')];
          const kindOf = (b) => b.classList.contains('ss-plain') ? 'table'
            : b.classList.contains('mermaid') ? 'diagram'
            : b.classList.contains('runnable-block') ? 'code'
            : b.classList.contains('spreadsheet') ? 'sheet'
            : b.querySelector('hr') !== null ? 'rule' : 'para';
          const sel = getSelection();
          const node = sel.anchorNode;
          const el = node instanceof Element ? node
            : (node && node.nodeType === 3 ? node.parentElement : null);
          const blockOf = el ? el.closest('#editor-container > .ProseMirror > *') : null;
          return {
            kinds: blocks.map(kindOf),
            texts: blocks.map((b) => b.textContent.slice(0, 20)),
            selectedNodes: document.querySelectorAll('.ProseMirror-selectednode').length,
            cellsPainted: document.querySelectorAll('.ss-cell-in-selection').length,
            caretBlock: blockOf === null ? -1 : blocks.indexOf(blockOf),
            caretText: blockOf === null ? null
              : (blockOf.querySelector('p') || blockOf).textContent.slice(0, 12),
            caretKind: blockOf === null ? null : kindOf(blockOf),
            collapsed: sel.isCollapsed,
          };
        })()""")

    def _press(where):
        """Press one region, in the page, and say which element took it."""
        return _dump(window, """(() => {
          const blocks = [...document.querySelectorAll('#editor-container > .ProseMirror > *')];
          const kindOf = (b) => b.classList.contains('ss-plain') ? 'table'
            : b.classList.contains('mermaid') ? 'diagram'
            : b.classList.contains('runnable-block') ? 'code' : 'para';
          const ed = document.querySelector('#editor-container > .ProseMirror');
          const where = %s;
          let x, y, what = null;
          for (const b of blocks) {
            const r = b.getBoundingClientRect();
            if (kindOf(b) === where) {
              if (b.classList.contains('ss-plain')) {
                // **The margin: beside the grid, inside the block.**
                const g = b.querySelector('.ss-plain-table').getBoundingClientRect();
                x = Math.round(g.right + 40); y = Math.round(g.top + g.height / 2);
                what = 'margin';
              } else if (b.classList.contains('mermaid')) {
                const svg = b.querySelector('svg') || b;
                const r2 = svg.getBoundingClientRect();
                x = Math.round(r2.left + r2.width / 2); y = Math.round(r2.top + r2.height / 2);
                what = 'diagram body';
              } else {
                x = Math.round(r.left + r.width / 2); y = Math.round(r.top + r.height / 2);
                what = 'content';
              }
              break;
            }
          }
          if (x === undefined) return { missing: true, where: where };
          const at = document.elementFromPoint(x, y);
          if (!at) return { missing: true, where: where, x, y };
          for (const t of ['mousedown', 'mouseup', 'click']) {
            at.dispatchEvent(new MouseEvent(t,
              { bubbles: true, cancelable: true, button: 0, clientX: x, clientY: y }));
          }
          return { at: String(at.className || at.id || at.tagName).split(' ')[0],
                   x, y, what: what, where: where };
        })()""" % json.dumps(where))

    # --- **Every region of every block type classifies**, and none of them is a dead press
    # except the ones the vocabulary says are the block's own business.
    for where in ['table', 'diagram', 'code', 'para']:
        before = _read()
        hit = _press(where)
        assert not hit.get("missing"), f"nothing to press for a {where}: {hit}"
        _settle(window)
        after = _read()
        out.append({"press": where, "hit": hit, "after": after})
        assert after["kinds"] == before["kinds"], (
            f"a press never changes what the document is made of: {before} -> {after}")
        if where == 'para':
            # **The margin/space route**: a document with prose, so this is ProseMirror's answer
            # and the harness cannot see it move a caret — what it pins is that the press did not
            # insert a line.
            assert after["kinds"].count('para') == before["kinds"].count('para'), (
                f"a press in the white space of a document with prose adds nothing: {after}")

    # --- **A press on a block's content is the block's business**: a cell selects no cells and
    # no block, because the range inside a cell is the browser's.
    _dump(window, "(() => { window.ediSetContent(%s); return { d: 1 }; })()"
          % json.dumps("Prose above.\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\n\nProse below.\n"))
    _wait(window, "(() => ({ t: !!document.querySelector('#editor-container .ss-plain') }))()",
          lambda d: d.get("t") is True, timeout=25)
    cell = _dump(window, """(() => {
      const c = document.querySelector('#editor-container .ss-plain tbody td')
        .getBoundingClientRect();
      const x = Math.round(c.left + c.width / 2), y = Math.round(c.top + c.height / 2);
      const at = document.elementFromPoint(x, y);
      for (const t of ['mousedown', 'mouseup', 'click']) {
        at.dispatchEvent(new MouseEvent(t,
          { bubbles: true, cancelable: true, button: 0, clientX: x, clientY: y }));
      }
      return { at: String(at.tagName) };
    })()""")
    _settle(window)
    in_cell = _read()
    assert cell["at"] == "TD", cell
    assert in_cell["selectedNodes"] == 0 and in_cell["cellsPainted"] == 0, (
        f"a press in a cell selects neither cells nor block: {in_cell}")

    # --- **A press on a control is the button's**: the one press that has to get through
    # whatever the block around it is doing, or a live sheet could not be closed.
    reopened = _dump(window, """(() => {
      const buttons = [...document.querySelectorAll(
        '#editor-container .ss-plain .block-controls button')];
      const name = (b) => (b.getAttribute('aria-label') || '') + ' ' + (b.title || '');
      const btn = buttons.find((b) => /sheet|spread|edit/i.test(name(b)));
      if (!btn) return { noButton: buttons.map(name) };
      btn.click();
      return { label: btn.getAttribute('aria-label') };
    })()""")
    assert reopened.get("noButton") is None, f"the fixture can open a sheet: {reopened}"
    _pump_until(lambda: "sheet" in _read()["kinds"], timeout=5)
    assert "sheet" in _read()["kinds"], (
        "the sheet is open again, for the control claim")
    control = _dump(window, """(() => {
      const labels = [...document.querySelectorAll(
        '#editor-container .spreadsheet .block-controls button')]
        .map((b) => (b.getAttribute('aria-label') || '').trim());
      // **The sheet's way out is its `Visual` button** — the form control, which is what
      // `Lock` is to an encrypted block. Anchored, because "block" contains "lock" and a loose
      // match once opened the *source* form of the table instead.
      const btn = [...document.querySelectorAll(
        '#editor-container .spreadsheet .block-controls button')]
        .find((b) => /^visual$/i.test(b.getAttribute('aria-label') || ''));
      if (!btn) return { noButton: labels };
      const before = document.querySelectorAll('#editor-container .ss-grid').length;
      btn.click();
      return { label: btn.getAttribute('aria-label'), sheetsBefore: before };
    })()""")
    _pump_until(lambda: "sheet" not in _read()["kinds"], timeout=5)
    after_control = _read()
    assert control.get("noButton") is None, f"the cluster has a way out: {control}"
    assert "sheet" not in after_control["kinds"], (
        f"a press on the cluster's own button still does what the button says — which is the"
        f" one press that has to get through, or a live sheet could not be closed:"
        f" {control} -> {after_control}")


def test_a_selected_visual_table_is_painted_by_its_cells_and_nothing_else(window):
    """A selected Visual table has no border to get wrong — its cells are the paint.

    The report: *"only part of the blue selected border appears, on the right of the sheet"* and
    *"it looks like a visual artifact"*, which is what a selection ring looks like when three of
    its four sides are clipped away. `test_the_space_beside_a_table_is_white_space_not_part_of_the_table`
    pins *where* the paint may not be drawn (the page-wide band) and why a ring cannot simply be
    moved onto the grid; this one asks the only question that is left, in pixels: **with the
    table selected, is there an accent-coloured ring anywhere, and are all of its cells lit?**

    The two answers are different claims and both are needed. A ring would have to be a
    positioned overlay to survive the cells' own backgrounds, and an overlay round a block is the
    page-wide band this pair of tests exists to have removed. So the cells carry the paint — every
    cell, **header row included**, since a header row that stayed grey reads as a table selected
    only halfway, which is the same complaint pointing the other way.

    A real `Ctrl+A` rather than a hand-applied class, so the cell fill comes from the app's own
    painter reading a real selection. `Ctrl+A` is dispatched to the page because a key event sent
    to the Qt window does not reach it (measured), and the document is one table between two
    paragraphs so the selection covers the table without anything else to explain the pixels.
    """
    doc = ("Above.\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |\n\nBelow.\n")
    _dump(window, "(() => { window.ediSetContent(%s); return { d: 1 }; })()"
          % json.dumps(doc))
    _wait(window, "(() => ({ t: document.querySelectorAll('#editor-container .ss-plain-table th,"
                  " #editor-container .ss-plain-table td').length }))()",
          lambda d: d.get("t", 0) >= 6, timeout=25)
    geom = _dump(window, """(() => {
      const block = document.querySelector('#editor-container .ss-plain');
      const grid = block.querySelector('.ss-plain-table');
      const cs = getComputedStyle(block);
      const r = grid.getBoundingClientRect();
      return {
        rect: [Math.round(r.left), Math.round(r.top), Math.round(r.right),
               Math.round(r.bottom)],
        /** The empty strip beside the grid, where the old ring's left and top edges fell. */
        strip: [Math.round(block.getBoundingClientRect().left) - 6,
                Math.round(r.top) - 4],
        blockOutline: cs.outlineStyle, blockFill: cs.backgroundColor,
        /** `--selection` and `--accent` resolved through a probe element, because the tokens are
         * written as hex and a computed background comes back as `rgb()` -- comparing the two
         * spellings is how a paint gate passes or fails for the wrong reason. */
        selection: (() => { const p = document.createElement('div');
          p.style.background = 'var(--selection)'; document.body.appendChild(p);
          const v = getComputedStyle(p).backgroundColor; p.remove(); return v; })(),
        accent: (() => { const p = document.createElement('div');
          p.style.background = 'var(--accent)'; document.body.appendChild(p);
          const v = getComputedStyle(p).backgroundColor; p.remove(); return v; })(),
      };
    })()""")

    _dump(window, """(() => {
      const ed = document.querySelector('#editor-container > .ProseMirror');
      ed.focus();
      for (const type of ['keydown', 'keyup']) {
        ed.dispatchEvent(new KeyboardEvent(type, { key: 'a', code: 'KeyA', keyCode: 65,
          which: 65, ctrlKey: true, metaKey: true, bubbles: true, cancelable: true }));
      }
      return { d: 1 };
    })()""")
    lit = _wait(window, """(() => {
      const cells = [...document.querySelectorAll('#editor-container .ss-plain-table th,'
        + ' #editor-container .ss-plain-table td')];
      return {
        total: cells.length,
        lit: cells.filter((c) => c.classList.contains('ss-cell-in-selection')).length,
        /** The **computed** background of each cell, so the claim is about paint and not a
         * class: a header cell can carry the class and still lose the cascade. */
        fills: cells.map((c) => getComputedStyle(c).backgroundColor),
      };
    })()""", lambda d: d.get("lit", 0) == d.get("total") and d.get("total", 0) >= 6,
        timeout=10)
    assert lit["lit"] == lit["total"], f"a selected Visual table lights every cell: {lit}"
    assert lit["fills"].count(geom["selection"]) == lit["total"], (
        f"**and every cell shows it** -- a header cell carrying the class while its own"
        f" background wins the cascade is a table selected only halfway: {lit}")

    # **The ring's premise is applied rather than reached**, and the class is checked on: a whole
    # block `NodeSelection` puts `ProseMirror-selectednode` on the block (measured off a real one
    # earlier in this session, and it is the class `Ctrl+A` does *not* produce -- an `AllSelection`
    # marks nothing, which is why the cells above needed a real gesture and this needs the class).
    # A synthetic press cannot place a caret, so there is no way to drive `Ctrl+Shift+Down` to a
    # `NodeSelection` from here. Asserting the class is on is what keeps "no ring" from passing
    # vacuously: the ring would be one rule away.
    _dump(window, """(() => {
      document.querySelector('#editor-container .ss-plain')
        .classList.add('ProseMirror-selectednode');
      return { d: 1 };
    })()""")
    assert _dump(window, """(() => ({
      on: !!document.querySelector('#editor-container .ss-plain.ProseMirror-selectednode'),
    }))()""")["on"] is True

    left, top, right, bottom = geom["rect"]
    pixels = _band_frame_pixels(window, {
        # Points a 2px ring at `outline-offset: 2px` would occupy on each of the four sides.
        "top": (left + 20, top - 3),
        "bottom": (left + 20, bottom + 3),
        "left": (left - 3, top + 20),
        "right": (right + 3, top + 20),
        # And in the empty strip beside the grid, where the page-wide band's edge used to be.
        "strip": tuple(geom["strip"]),
        # A cell's own words, as a control: the fill is there, and it is `--selection`.
        "cell": (left + 6, top + 14),
    })
    assert pixels["cell"] == tuple(int(v) for v in geom["selection"][4:-1].split(",")), (
        f"the control: a lit cell is painted --selection: {pixels} vs {geom['selection']}")
    accent_rgb = tuple(int(v) for v in geom["accent"][4:-1].split(","))
    for side in ("top", "bottom", "left", "right", "strip"):
        assert pixels[side] != accent_rgb, (
            f"**no accent ring on the {side}** of a selected Visual table: {pixels}")


def test_saving_steps_with_code_blocks_keeps_them_steps(window, tmp_path):
    """A numbered list of steps with a code block in each: **open, save, reopen.**

    The report was that opening such a file screws it up. It did not screw up the
    *rendering* — every step drew its code block correctly — it screwed up the
    **save**, and the damage is only visible on the next open, which is why it
    looked like opening was the thing at fault.

    The cause was in the serializer, and it was one rule with two failures. A list
    item's blocks were written with the item's indent on the *first line only*:

    - the fence lines were indented but **the content between them was not**, so a
      fenced block inside a step came out with its code in column 0 and its closing
      fence at column 0 — and a closing fence at column 0 closes the *list*, not the
      block. One save later the steps' code is prose and the rest of the document has
      been re-read as the document;
    - blocks inside an item were written with no blank line between them, so a step
      with two paragraphs came back holding one.

    This drives the whole round trip through the real shell — a file on disk, opened
    by path, saved through the real Save command, and read back off disk — so what it
    asserts is the file, not a serializer's opinion of it.
    """
    doc = ("# Steps\n\n"
           "1. Install the thing:\n\n   ```bash\n   npm install thing\n   ```\n"
           "2. Run it:\n\n   ```bash\n   npm run thing\n   ```\n\n"
           "Done.\n")
    path = tmp_path / "steps.md"
    path.write_text(doc, encoding="utf-8")

    def _open_and_save():
        _dump(window, "(() => { window.ediMenuCommand('openRecent', %s); return { o: 1 }; })()"
              % json.dumps(str(path)))
        _wait(window, "(() => ({ t: (document.querySelector('#editor-container .ProseMirror')||{}).textContent }))()",
              lambda d: "Install the thing" in (d.get("t") or ""), timeout=20)
        _dump(window, "(() => { window.ediMenuCommand('save'); return { s: 1 }; })()")
        _wait(window, "(() => ({ t: document.title }))()",
              lambda d: "steps.md" in (d.get("t") or ""), timeout=20)

    _open_and_save()
    saved = path.read_text(encoding="utf-8")
    assert saved == doc, f"one save changed the file:\n{saved!r}"

    # Reopen what was written, save it again: a file that only survives one round
    # trip is a file that is being eaten one open at a time.
    _open_and_save()
    assert path.read_text(encoding="utf-8") == saved, "the second save changed the file again"

    # And the reopened file is still the document it was written as: two steps, each
    # with its own code block inside the step, not two code blocks beside the list.
    shape = _dump(window, """(() => {
      const ed = document.querySelector('#editor-container .ProseMirror');
      const items = [...ed.querySelectorAll('ol > li')];
      return {
        items: items.length,
        perItem: items.map((li) => [...li.querySelectorAll('.cm-editor .cm-content')].map((c) => c.textContent)),
        strayFences: ed.textContent.includes('```'),
      };
    })()""")
    assert shape["items"] == 2, shape
    assert shape["perItem"] == [["npm install thing"], ["npm run thing"]], shape
    assert shape["strayFences"] is False, shape


def test_exported_html_embeds_mermaid_as_a_png_with_collapsible_source(window, tmp_path, monkeypatch):
    """The exported HTML carries a PNG snapshot and its Mermaid source.

    The export runs through the real shell: the Save dialog is answered by the
    patched picker, the file is written by the real bridge, and the image is
    rasterized by the same Chromium that paints the editor. The diagram is a
    flowchart, whose HTML labels need no bake — so the snapshot is taken from a
    fresh render of the source rather than from a bitmap already on screen.
    """
    _render(window, FLOW)
    out = tmp_path / "diagram-export.html"

    def pick(default_name, callback=None):
        callback(str(out))

    monkeypatch.setattr(window.dialogs, "pick_export_path", pick)
    _dump(window, "(() => { window.ediMenuCommand('export'); return { exported: true }; })()")
    assert _pump_until(lambda: out.is_file() and out.stat().st_size > 0, timeout=30), (
        "export never wrote the HTML file"
    )

    html = out.read_text(encoding="utf-8")
    assert 'src="data:image/png;base64,' in html
    assert '<details class="mermaid-source">' in html
    assert '<summary>Mermaid source</summary>' in html
    assert "graph TD" in html
    assert "cdn.jsdelivr.net" not in html

    encoded = html.split('data:image/png;base64,', 1)[1].split('"', 1)[0]
    assert base64.b64decode(encoded)[:8] == b"\x89PNG\r\n\x1a\n"


def test_copying_a_mermaid_selection_puts_a_png_and_markdown_on_the_clipboard(window):
    """Ctrl+A / Ctrl+C on a diagram carries both representations.

    The HTML leg is for other apps — a PNG followed by the collapsible source,
    wrapped in the expand marker Confluence pastes as a real Expand (see
    docs/mermaid.md). The markdown leg is what Edi itself reads back, so the
    diagram stays a mermaid block rather than becoming the picture that was meant
    for Confluence.
    """
    _render(window, FLOW)
    QGuiApplication.clipboard().clear()
    _dump(
        window,
        "(() => { window.ediMenuCommand('selectAll'); window.ediMenuCommand('copy');"
        " return { started: true }; })()",
    )

    def copied():
        mime = QGuiApplication.clipboard().mimeData()
        return mime is not None and "data:image/png;base64," in (mime.html() or "")

    assert _pump_until(copied, timeout=30), "the copy never produced a PNG snapshot"

    mime = QGuiApplication.clipboard().mimeData()
    html = mime.html()
    assert '<div data-node-type="expand" data-title="Mermaid source">' in html
    assert '<details class="mermaid-source">' in html
    assert "<summary" not in html
    assert '<pre data-language="mermaid">' in html
    assert "<figure" not in html
    assert "graph TD" in html
    assert "cdn.jsdelivr.net" not in html

    markdown = bytes(mime.data("text/markdown")).decode("utf-8")
    assert "```mermaid" in markdown
    assert "graph TD" in markdown


def test_arrow_keys_leave_a_code_blocks_visual_and_source_views(window):
    """`ArrowDown` at the end of a code block gets the caret out of it.

    A grammar-backed block is an embedded CodeMirror instance, and CodeMirror's
    own arrow keymap prevents the default even when its cursor cannot move — so
    the press used to stop at the last line with no way out but the mouse. The
    exit has to work from both of the block's editors: the visual one and the
    raw-markdown Source form, where leaving must also commit the buffer.
    """
    _dump(window, "(() => { window.ediSetContent(%s); return { d: 1 }; })()"
          % json.dumps("before\n\n```js\nconst x = 1\n```\n\nafter"))
    _wait(window, "(() => ({ e: !!document.querySelector('.runnable-block .cm-content') }))()",
          lambda d: d.get("e") is True, timeout=15)

    def selected_paragraph():
        return (
            "(() => { const n = document.getSelection()?.anchorNode;"
            " const el = n && n.nodeType === 3 ? n.parentElement : n;"
            " const p = el && el.closest('p');"
            " return { p: p ? p.textContent : null,"
            " inside: !!(el && el.closest('#editor-container .ProseMirror')) }; })()"
        )

    # `Mod-End` (document end) is Cmd+End on macOS and Ctrl+End elsewhere; `mod`
    # presses the one the page's platform binds.
    visual = _dump(window, """(() => {
      const content = document.querySelector('.runnable-block .cm-content');
      content.focus();
      const modKey = /Mac/.test(navigator.platform) ? 'metaKey' : 'ctrlKey';
      const send = (key, keyCode, mod = false) => content.dispatchEvent(
        new KeyboardEvent('keydown',
          { key, code: key, keyCode, [modKey]: mod, bubbles: true, cancelable: true }));
      send('End', 35, true);
      send('ArrowDown', 40);
      return { d: 1 };
    })()""")
    assert visual.get("d") == 1, visual
    _wait(window, selected_paragraph(),
          lambda d: d.get("p") == "after" and d.get("inside") is True, timeout=10)

    _dump(window, """(() => {
      const button = document.querySelector('.runnable-block .block-control-representation');
      button.click();
      return { clicked: true };
    })()""")
    _wait(window, "(() => ({ s: !!document.querySelector('.block-source-mode .cm-content') }))()",
          lambda d: d.get("s") is True, timeout=15)

    source = _dump(window, """(() => {
      const content = document.querySelector('.block-source-mode .cm-content');
      content.focus();
      const modKey = /Mac/.test(navigator.platform) ? 'metaKey' : 'ctrlKey';
      const send = (key, keyCode, mod = false) => content.dispatchEvent(
        new KeyboardEvent('keydown',
          { key, code: key, keyCode, [modKey]: mod, bubbles: true, cancelable: true }));
      send('End', 35, true);
      send('ArrowDown', 40);
      return { d: 1 };
    })()""")
    assert source.get("d") == 1, source
    _wait(window, """(() => ({
      left: !!document.querySelector('.block-source-mode'),
      md: document.querySelector('#editor-container .ProseMirror').textContent,
    }))()""",
          lambda d: d.get("left") is False and "const x = 1" in (d.get("md") or "")
          and "after" in (d.get("md") or ""), timeout=10)
    _wait(window, selected_paragraph(),
          lambda d: d.get("p") == "after" and d.get("inside") is True, timeout=10)


_CODE_KEY_BLOCKS = """(() => {
  const ed = document.querySelector('#editor-container > .ProseMirror');
  return { blocks: [...ed.children].map((el) =>
    (el.classList.contains('runnable-block') ? 'code' : 'p') + ':'
    + (el.querySelector('.cm-content, code, p')?.textContent ?? '').trim()
    + (el.classList.contains('ProseMirror-selectednode') ? ' [selected]' : '')) };
})()"""


@pytest.mark.parametrize("fence", ["```", "```py"])
def test_code_block_keys_with_real_key_events(window, fence):
    """Backspace at a code block's start makes it text; Escape selects it; Backspace deletes it.

    `docs/code-blocks.md`'s two rules, **with real key events into QtWebEngine**, because a
    report from the app ("selected, then the next key turned the code into a paragraph") was
    about this engine and could not be reproduced in Chromium. The keys are sent to the
    view's ``focusProxy``: that is the widget QtWebEngine reads input from. ``qtbot.keyClick``
    on the window itself never reaches the page (see the block-marker test above), so a
    synthetic `KeyboardEvent` would only test ProseMirror's keymap, never the engine's own
    route to it — and a key the page fails to take is deleted *natively* by the engine, which
    strips a block's markup and leaves its text: exactly what was reported.

    Both renderers: a plain block, whose keys are ProseMirror's, and a highlighted one,
    whose keys are CodeMirror's and are handed back across (`createCodeEditor`).
    """
    from PySide6.QtTest import QTest

    doc = f"before\n\n{fence}\nfirst\nsecond\n```\n\nafter\n"
    target = window._web.focusProxy() or window._web

    def load_and_caret_at_code_start():
        _dump(window, "(() => { window.ediSetContent(%s); return { d: 1 }; })()" % json.dumps(doc))
        _wait(window, _CODE_KEY_BLOCKS, lambda d: len(d.get("blocks") or []) == 3, timeout=15)
        window._web.setFocus()
        _dump(window, """(() => {
          const block = document.querySelector('.runnable-block');
          const cm = block.querySelector('.cm-content');
          const host = cm ?? block.querySelector('code');
          (cm ?? document.querySelector('#editor-container > .ProseMirror')).focus();
          const text = document.createTreeWalker(host, NodeFilter.SHOW_TEXT).nextNode();
          const r = document.createRange(); r.setStart(text, 0); r.collapse(true);
          const s = getSelection(); s.removeAllRanges(); s.addRange(r);
          return { d: 1 };
        })()""")
        _settle(window)

    def key(k):
        QTest.keyClick(target, k)
        _settle(window)

    # Rule 1: Backspace at the start turns the block into text, one paragraph per line.
    load_and_caret_at_code_start()
    key(Qt.Key_Backspace)
    got = _wait(window, _CODE_KEY_BLOCKS, lambda d: "code" not in str(d.get("blocks")), timeout=10)
    assert got["blocks"] == ["p:before", "p:first", "p:second", "p:after"], got

    # Rule 2: Escape selects the block, and the next Backspace removes all of it.
    load_and_caret_at_code_start()
    key(Qt.Key_Escape)
    got = _wait(window, _CODE_KEY_BLOCKS, lambda d: "[selected]" in str(d.get("blocks")), timeout=10)
    assert got["blocks"][1].endswith("[selected]"), got
    key(Qt.Key_Backspace)
    got = _wait(window, _CODE_KEY_BLOCKS, lambda d: len(d.get("blocks") or []) == 2, timeout=10)
    assert got["blocks"] == ["p:before", "p:after"], got

    # The same with Delete, the key from the report.
    load_and_caret_at_code_start()
    key(Qt.Key_Escape)
    _wait(window, _CODE_KEY_BLOCKS, lambda d: "[selected]" in str(d.get("blocks")), timeout=10)
    key(Qt.Key_Delete)
    got = _wait(window, _CODE_KEY_BLOCKS, lambda d: len(d.get("blocks") or []) == 2, timeout=10)
    assert got["blocks"] == ["p:before", "p:after"], got


def test_a_raw_block_takes_code_block_keys_with_real_key_events(window):
    """An HTML block is a raw code block, so a code block's keys work on it in QtWebEngine.

    The same reason as the test above: a key the page does not take is handled natively by
    the engine, which only real key events show. Escape selects the block and Delete removes
    it; Backspace at the start of the line after selects it, keeping the line.
    """
    from PySide6.QtTest import QTest

    doc = "before\n\n<div>first</div>\n\nafter\n"
    target = window._web.focusProxy() or window._web
    raw = "code:<div>first</div>"

    def load(caret_js):
        _dump(window, "(() => { window.ediSetContent(%s); return { d: 1 }; })()" % json.dumps(doc))
        _wait(window, _CODE_KEY_BLOCKS, lambda d: (d.get("blocks") or [None, None])[1] == raw, timeout=15)
        window._web.setFocus()
        _dump(window, "(() => { %s; return { d: 1 }; })()" % caret_js)
        _settle(window)

    def key(k):
        QTest.keyClick(target, k)
        _settle(window)

    in_block = """
      const cm = document.querySelector('.runnable-block .cm-content'); cm.focus();
      const text = document.createTreeWalker(cm, NodeFilter.SHOW_TEXT).nextNode();
      const r = document.createRange(); r.setStart(text, 0); r.collapse(true);
      const s = getSelection(); s.removeAllRanges(); s.addRange(r)"""
    after_start = """
      document.querySelector('#editor-container > .ProseMirror').focus();
      const p = [...document.querySelectorAll('#editor-container p')].find((el) => el.textContent === 'after');
      const r = document.createRange(); r.setStart(p.firstChild, 0); r.collapse(true);
      const s = getSelection(); s.removeAllRanges(); s.addRange(r)"""

    load(in_block)
    key(Qt.Key_Escape)
    got = _wait(window, _CODE_KEY_BLOCKS, lambda d: "[selected]" in str(d.get("blocks")), timeout=10)
    assert got["blocks"][1] == raw + " [selected]", got
    key(Qt.Key_Delete)
    got = _wait(window, _CODE_KEY_BLOCKS, lambda d: len(d.get("blocks") or []) == 2, timeout=10)
    assert got["blocks"] == ["p:before", "p:after"], got

    load(after_start)
    key(Qt.Key_Backspace)
    got = _wait(window, _CODE_KEY_BLOCKS, lambda d: "[selected]" in str(d.get("blocks")), timeout=10)
    assert got["blocks"] == ["p:before", raw + " [selected]", "p:after"], got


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
