"""Tests for the native bridge dispatch (no WebEngine needed)."""

from __future__ import annotations

import json
import os
import time

from PySide6.QtCore import QObject, QSettings
from PySide6.QtWidgets import QApplication

import backend.bridge as bridge_module
import backend.running.exec as exec_module
from backend.running.approvals import CodeApprovals
from backend.bridge import RUN_DECLINED, Bridge
from backend.running.exec import parse_shebang, run_code_block, strip_shebang_line

import pytest


class StubWindow(QObject):
    def __init__(self) -> None:
        super().__init__()
        # The bridge opens prompts and pickers through `window.dialogs`
        # (`backend/shell/dialogs.py`); this stub answers them itself.
        self.dialogs = self
        self.dirty = False
        self.title = "Edi"
        self.closed = False
        self.confirm_messages: list[str] = []
        self.alert_messages: list[str] = []
        self.write_confirmations: list[str] = []
        self.write_confirmation_answer = True
        self.trash_confirmations: list[tuple[str, bool]] = []
        self.trash_confirmation_answer = True
        self.can_revert = False
        self.can_rename = False
        self.toolbar_visible = True
        self.tabs: list[dict] = []
        self.preference_store = {
            "zoomFactor": 1.0,
            "toolbarVisible": True,
            "hoverBand": True,
        }
        self.preference_writes: list[tuple[str, object]] = []
        self.opened_urls: list[str] = []
        self.recent_files_list: list[str] = []
        self.printed: list[tuple[str, str | None]] = []
        self.print_outcome: tuple[bool, str | None] = (True, None)
        self.image_hosts: set[str] = set()
        self.run_prompts: list[tuple[str, list[str], str, bool]] = []
        # (run, trust the document until quit): the existing run tests agree.
        self.run_answer: tuple[bool, bool] = (True, False)
        self.image_host_grants: list[tuple[list[str], bool]] = []

    def confirm(self, message, callback=None) -> None:
        self.confirm_messages.append(message)
        if callback is not None:
            callback(True)

    def alert(self, message) -> None:
        self.alert_messages.append(message)

    def set_dirty(self, dirty: bool) -> None:
        self.dirty = dirty

    def set_title(self, title: str) -> None:
        self.title = title

    def update_menu_state(
        self,
        can_revert=False,
        can_copy_path=False,
        toolbar_visible=True,
        can_rename=False,
        zoom_factor=1.0,
        can_zoom_in=True,
        can_zoom_out=True,
        has_document=False,
        tabs=None,
    ) -> None:
        self.tabs = tabs or []
        self.has_document = has_document
        self.can_revert = can_revert
        self.can_copy_path = can_copy_path
        self.toolbar_visible = toolbar_visible
        self.can_rename = can_rename
        self.zoom_factor = zoom_factor
        self.can_zoom_in = can_zoom_in
        self.can_zoom_out = can_zoom_out

    def preferences(self) -> dict:
        return dict(self.preference_store)

    def set_preference(self, name: str, value) -> None:
        self.preference_writes.append((name, value))
        if name in self.preference_store:
            self.preference_store[name] = value

    def pick_open_path(self, callback=None) -> None:
        if callback is not None:
            callback(None)

    def confirm_write_path(self, path, callback=None) -> None:
        self.write_confirmations.append(path)
        if callback is not None:
            callback(self.write_confirmation_answer)

    def confirm_trash(self, path, dirty, callback=None) -> None:
        self.trash_confirmations.append((path, dirty))
        if callback is not None:
            callback(self.trash_confirmation_answer)

    def pick_save_path(self, default_name, callback=None) -> None:
        if callback is not None:
            callback(f"/tmp/{default_name}.md")

    def pick_export_path(self, default_name, callback=None) -> None:
        if callback is not None:
            callback(f"/tmp/{default_name}.html")

    def pick_import_path(self, callback=None) -> None:
        if callback is not None:
            callback("/tmp/table.csv")

    def pick_text_import_path(self, callback=None) -> None:
        if callback is not None:
            callback("/tmp/notes.txt")

    def pick_image_import_path(self, callback=None) -> None:
        if callback is not None:
            callback("/tmp/pic.png")

    def close(self) -> None:
        self.closed = True

    def open_external_url(self, url: str) -> None:
        self.opened_urls.append(url)

    def print_html(self, html: str, document_path, callback) -> None:
        self.printed.append((html, document_path))
        callback(*self.print_outcome)

    def recent_files(self) -> list[str]:
        return self.recent_files_list

    def add_recent_file(self, path: str) -> None:
        if path in self.recent_files_list:
            self.recent_files_list.remove(path)
        self.recent_files_list.insert(0, path)

    def move_recent_file(self, old_path: str, new_path: str) -> None:
        self.recent_files_list = [new_path if entry == old_path else entry for entry in self.recent_files_list]

    def confirm_run(self, document, command, source, can_trust, callback) -> None:
        self.run_prompts.append((document, list(command), source, can_trust))
        callback(*self.run_answer)

    def allowed_image_hosts(self) -> list[str]:
        return sorted(self.image_hosts)

    def allow_image_hosts(self, hosts, remember) -> list[str]:
        self.image_host_grants.append((list(hosts), remember))
        self.image_hosts |= {host.lower() for host in hosts}
        return sorted(self.image_hosts)


@pytest.fixture
def bridge(qapp, tmp_path):
    window = StubWindow()
    result: dict[int, dict] = {}

    def on_result(payload):
        message = json.loads(payload)
        result[message["id"]] = message

    bridge = Bridge(window)
    bridge.approvals = CodeApprovals(QSettings(str(tmp_path / "approvals.ini"), QSettings.Format.IniFormat))
    bridge.result.connect(on_result)
    return bridge, window, result


@pytest.fixture
def stream_bridge(qapp, tmp_path):
    """A bridge that captures both ``result`` replies and ``stream`` chunks."""
    window = StubWindow()
    result: dict[int, dict] = {}
    stream_events: list[dict] = []

    def on_result(payload):
        message = json.loads(payload)
        result[message["id"]] = message

    def on_stream(payload):
        stream_events.append(json.loads(payload))

    bridge = Bridge(window)
    bridge.approvals = CodeApprovals(QSettings(str(tmp_path / "approvals.ini"), QSettings.Format.IniFormat))
    bridge.result.connect(on_result)
    bridge.stream.connect(on_stream)
    return bridge, window, result, stream_events


def _invoke(bridge, method, payload=None, request_id=1):
    bridge.invoke(method, request_id, json.dumps(payload or {}))


def _wait_for(predicate, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents()
        value = predicate()
        if value is not None:
            return value
        time.sleep(0.01)
    raise AssertionError("timed out waiting for bridge reply")


def test_ping_round_trip(bridge):
    bridge_obj, _window, result = bridge
    _invoke(bridge_obj, "ping", {"now": 7})
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is True
    assert message["data"] == 7


def test_unknown_method(bridge):
    bridge_obj, _window, result = bridge
    _invoke(bridge_obj, "nope")
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is False
    assert "Unknown method" in message["error"]


def test_set_dirty(bridge):
    bridge_obj, window, result = bridge
    _invoke(bridge_obj, "setDirty", {"dirty": True})
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is True
    assert window.dirty is True


def test_set_title(bridge):
    bridge_obj, window, result = bridge
    _invoke(bridge_obj, "setTitle", {"title": "notes.md — Edi"})
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is True
    assert window.title == "notes.md — Edi"


def test_set_menu_state(bridge):
    bridge_obj, window, result = bridge
    _invoke(
        bridge_obj,
        "setMenuState",
        {
            "hasDocument": True,
            "canRevert": True,
            "toolbarVisible": False,
            "canRename": True,
        },
    )
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is True
    assert window.has_document is True
    assert window.can_revert is True
    assert window.toolbar_visible is False
    assert window.can_rename is True


def test_set_menu_state_passes_the_open_tabs_through(bridge):
    bridge_obj, window, result = bridge
    _invoke(bridge_obj, "setMenuState", {"toolbarVisible": True})
    _wait_for(lambda: result.get(1))
    assert window.tabs == []

    tabs = [
        {"id": "a", "title": "a.md", "path": "/tmp/a.md", "active": False},
        {"id": "b", "title": "New Tab", "path": "", "active": True},
    ]
    _invoke(bridge_obj, "setMenuState", {"toolbarVisible": True, "tabs": tabs}, request_id=2)
    _wait_for(lambda: result.get(2))
    assert window.tabs == tabs


def test_set_menu_state_drops_tabs_it_cannot_draw(bridge):
    """An entry without an id would be a Window menu item that activates nothing."""
    bridge_obj, window, result = bridge
    _invoke(
        bridge_obj,
        "setMenuState",
        {
            "tabs": [
                {"id": "a", "title": "a.md"},
                {"title": "no id"},
                {"id": "", "title": "empty id"},
                {"id": "c", "title": 3},
                "not a tab",
                {"id": "d", "title": "d.md", "path": 7, "active": "yes"},
            ]
        },
    )
    _wait_for(lambda: result.get(1))
    assert window.tabs == [
        {"id": "a", "title": "a.md", "path": "", "active": False},
        {"id": "d", "title": "d.md", "path": "", "active": False},
    ]

    _invoke(bridge_obj, "setMenuState", {"tabs": "a.md"}, request_id=2)
    _wait_for(lambda: result.get(2))
    assert window.tabs == []


def test_get_preferences_returns_the_whole_store(bridge):
    bridge_obj, _window, result = bridge
    _invoke(bridge_obj, "getPreferences")
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is True
    assert message["data"] == {
        "zoomFactor": 1.0,
        "toolbarVisible": True,
        "hoverBand": True,
    }


def test_set_preference_writes_one_named_preference(bridge):
    bridge_obj, window, result = bridge
    _invoke(bridge_obj, "setPreference", {"name": "hoverBand", "value": False}, request_id=1)
    assert _wait_for(lambda: result.get(1))["ok"] is True
    assert window.preference_writes == [("hoverBand", False)]

    _invoke(
        bridge_obj, "setPreference", {"name": "zoomFactor", "value": 1.5}, request_id=2
    )
    assert _wait_for(lambda: result.get(2))["ok"] is True
    assert window.preference_writes[-1] == ("zoomFactor", 1.5)
    assert window.preferences()["zoomFactor"] == 1.5


def test_set_preference_without_a_name_is_a_no_op(bridge):
    """The name is the store's, not the page's: no name means no write.

    A page cannot ask to change "whatever the first one is", and an empty name
    must not reach ``setValue`` — the store refuses unknown names, and "" is
    just one more unknown name.
    """
    bridge_obj, window, result = bridge
    _invoke(bridge_obj, "setPreference", {"value": False})
    assert _wait_for(lambda: result.get(1))["ok"] is True
    assert window.preference_writes == []


def test_pick_import_path(bridge):
    bridge_obj, _window, result = bridge
    _invoke(bridge_obj, "pickImportPath")
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is True
    assert message["data"] == "/tmp/table.csv"


def test_pick_open_path_multiple_files(bridge):
    bridge_obj, window, result = bridge
    window.pick_open_path = lambda callback: callback(["/tmp/a.md", "/tmp/b.md"])
    _invoke(bridge_obj, "pickOpenPath")
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is True
    assert message["data"] == ["/tmp/a.md", "/tmp/b.md"]


def test_pick_open_path_cancel_returns_none(bridge):
    bridge_obj, window, result = bridge
    window.pick_open_path = lambda callback: callback([])
    _invoke(bridge_obj, "pickOpenPath")
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is True
    assert message["data"] is None


def test_pick_typed_open_path_grants_write(bridge):
    bridge_obj, window, result = bridge
    seen = {}

    def pick(base_dir, callback):
        seen["base_dir"] = base_dir
        callback("/tmp/notes/typed.md")

    window.pick_typed_open_path = pick
    _invoke(bridge_obj, "pickTypedOpenPath", {"baseDir": "/tmp/notes"})
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is True
    assert message["data"] == "/tmp/notes/typed.md"
    assert seen["base_dir"] == "/tmp/notes"
    assert bridge_obj.grants.may_write("/tmp/notes/typed.md")


def test_pick_typed_open_path_cancel_returns_none(bridge):
    bridge_obj, window, result = bridge
    window.pick_typed_open_path = lambda base_dir, callback: callback(None)
    _invoke(bridge_obj, "pickTypedOpenPath", {"baseDir": None})
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is True
    assert message["data"] is None


def test_pick_text_import_path(bridge):
    bridge_obj, _window, result = bridge
    _invoke(bridge_obj, "pickTextImportPath")
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is True
    assert message["data"] == "/tmp/notes.txt"


def test_pick_image_import_path(bridge):
    bridge_obj, _window, result = bridge
    _invoke(bridge_obj, "pickImageImportPath")
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is True
    assert message["data"] == "/tmp/pic.png"


def test_read_any_text_file(bridge, tmp_path):
    bridge_obj, _window, result = bridge
    target = tmp_path / "notes.log"
    target.write_text("log line", encoding="utf-8")
    bridge_obj.grants.allow_read(str(target))  # as the import dialog does
    _invoke(bridge_obj, "readAnyTextFile", {"path": str(target)}, request_id=2)
    message = _wait_for(lambda: result.get(2))
    assert message["ok"] is True
    assert message["data"] == "log line"


def test_parse_table_file_csv(bridge, tmp_path):
    bridge_obj, _window, result = bridge
    target = tmp_path / "data.csv"
    target.write_text("a,b\n1,2\n", encoding="utf-8")
    bridge_obj.grants.allow_read(str(target))  # as the import dialog does

    _invoke(bridge_obj, "parseTableFile", {"path": str(target)}, 30)
    message = _wait_for(lambda: result.get(30))
    assert message["ok"] is True
    assert message["data"]["name"] == "data"
    assert message["data"]["rows"] == [["a", "b"], ["1", "2"]]


def test_parse_table_file_missing_path(bridge):
    bridge_obj, _window, result = bridge
    _invoke(bridge_obj, "parseTableFile", {}, 31)
    message = _wait_for(lambda: result.get(31))
    assert message["ok"] is False
    assert "Missing path" in message["error"]


def test_parse_table_file_bad_file(bridge, tmp_path):
    bridge_obj, _window, result = bridge
    target = tmp_path / "broken.ods"
    target.write_bytes(b"not a zip archive")
    _invoke(bridge_obj, "parseTableFile", {"path": str(target)}, 32)
    message = _wait_for(lambda: result.get(32))
    assert message["ok"] is False


def test_copy_table_sets_clipboard(bridge):
    from PySide6.QtGui import QGuiApplication

    bridge_obj, _window, result = bridge
    _invoke(
        bridge_obj,
        "copyTable",
        {"html": "<table><tr><td>x</td></tr></table>", "plain": "x"},
        40,
    )
    message = _wait_for(lambda: result.get(40))
    assert message["ok"] is True
    mime = QGuiApplication.clipboard().mimeData()
    assert mime.hasText()
    assert mime.text() == "x"
    assert mime.hasHtml()
    assert "<table>" in mime.html()


def test_copy_text_sets_clipboard(bridge):
    from PySide6.QtGui import QGuiApplication

    bridge_obj, _window, result = bridge
    _invoke(bridge_obj, "copyText", {"text": "hello"}, 41)
    message = _wait_for(lambda: result.get(41))
    assert message["ok"] is True
    assert QGuiApplication.clipboard().text() == "hello"


def test_copy_content_sets_html_text_and_markdown_clipboard(bridge):
    from PySide6.QtGui import QGuiApplication

    bridge_obj, _window, result = bridge
    _invoke(
        bridge_obj,
        "copyContent",
        {"html": "<strong>bold</strong>", "text": "bold", "markdown": "**bold**"},
        42,
    )
    message = _wait_for(lambda: result.get(42))
    assert message["ok"] is True
    mime = QGuiApplication.clipboard().mimeData()
    assert mime.hasText()
    assert mime.text() == "bold"
    assert mime.hasHtml()
    assert "<strong>bold</strong>" in mime.html()
    assert bytes(mime.data("text/markdown")).decode("utf-8") == "**bold**"


def test_read_clipboard_text_includes_the_markdown_flavor(bridge):
    from PySide6.QtCore import QMimeData
    from PySide6.QtGui import QGuiApplication

    bridge_obj, _window, result = bridge
    mime = QMimeData()
    mime.setHtml("<p>x</p>")
    mime.setText("x")
    mime.setData("text/markdown", b"**x**")
    QGuiApplication.clipboard().setMimeData(mime)

    _invoke(bridge_obj, "readClipboardText", {}, 43)
    message = _wait_for(lambda: result.get(43))
    assert message["ok"] is True
    assert message["data"]["markdown"] == "**x**"
    assert message["data"]["html"] == "<p>x</p>"
    assert message["data"]["text"] == "x"


def test_copy_image_sets_clipboard(bridge):
    import base64

    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QColor, QGuiApplication, QImage

    bridge_obj, _window, result = bridge
    # A 10x5 PNG, produced exactly as the webview's canvas does.
    png = QImage(10, 5, QImage.Format.Format_ARGB32)
    png.fill(QColor("#ffffff"))
    png.setPixelColor(5, 2, QColor("#d6e4ff"))
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    png.save(buffer, "PNG")
    data = base64.b64encode(buffer.data()).decode("ascii")

    _invoke(bridge_obj, "copyImage", {"data": data}, 43)
    message = _wait_for(lambda: result.get(43))
    assert message["ok"] is True

    mime = QGuiApplication.clipboard().mimeData()
    assert mime.hasImage()
    pasted = mime.imageData()
    assert isinstance(pasted, QImage)
    assert not pasted.isNull()
    assert pasted.size().width() == 10
    assert pasted.size().height() == 5
    assert pasted.pixelColor(5, 2).name() == "#d6e4ff"
    assert pasted.pixelColor(0, 0).name() == "#ffffff"


def test_copy_image_accepts_theme_background_rendered_by_webview(bridge):
    import base64

    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QColor, QGuiApplication, QImage

    bridge_obj, _window, result = bridge
    png = QImage(10, 5, QImage.Format.Format_ARGB32)
    png.fill(QColor("#0d1117"))
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    png.save(buffer, "PNG")
    data = base64.b64encode(buffer.data()).decode("ascii")

    # The theme background is baked into the PNG by the webview; the bridge no
    # longer needs a background argument.
    _invoke(bridge_obj, "copyImage", {"data": data, "background": "red"}, 43)
    message = _wait_for(lambda: result.get(43))
    assert message["ok"] is True

    pasted = QGuiApplication.clipboard().mimeData().imageData()
    assert pasted.pixelColor(0, 0).name() == "#0d1117"


def test_copy_image_rejects_garbage_base64(bridge):
    bridge_obj, _window, result = bridge
    _invoke(bridge_obj, "copyImage", {"data": "not base64!?"}, 43)
    message = _wait_for(lambda: result.get(43))
    assert message["ok"] is False


def test_copy_image_rejects_non_image_bytes(bridge):
    import base64

    bridge_obj, _window, result = bridge
    _invoke(bridge_obj, "copyImage", {"data": base64.b64encode(b"hello").decode()}, 43)
    message = _wait_for(lambda: result.get(43))
    assert message["ok"] is False


def test_copy_image_rejects_missing_data(bridge):
    bridge_obj, _window, result = bridge
    _invoke(bridge_obj, "copyImage", {}, 44)
    message = _wait_for(lambda: result.get(44))
    assert message["ok"] is False


def test_confirm_uses_window(bridge):
    bridge_obj, window, result = bridge
    _invoke(bridge_obj, "confirm", {"message": "Continue?"})
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is True
    assert message["data"] is True
    assert window.confirm_messages == ["Continue?"]


def test_alert_uses_window(bridge):
    bridge_obj, window, result = bridge
    _invoke(bridge_obj, "alert", {"message": "Something broke"})
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is True
    assert message["data"] is None
    assert window.alert_messages == ["Something broke"]


def test_quit_closes_window(bridge):
    bridge_obj, window, result = bridge
    _invoke(bridge_obj, "quit")
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is True
    assert window.closed is True


def test_open_url_forwards_to_window(bridge):
    bridge_obj, window, result = bridge
    _invoke(bridge_obj, "openUrl", {"url": "https://example.com/a"})
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is True
    assert window.opened_urls == ["https://example.com/a"]


def test_get_recent_files_returns_empty_initially(bridge):
    bridge_obj, window, result = bridge
    _invoke(bridge_obj, "getRecentFiles")
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is True
    assert message["data"] == []


def test_add_recent_file_then_get_recent_files(bridge):
    bridge_obj, window, result = bridge
    bridge_obj.grants.allow_write("/x.md")  # a document the user opened or saved
    _invoke(bridge_obj, "addRecentFile", {"path": "/x.md"})
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is True
    assert window.recent_files_list == ["/x.md"]

    _invoke(bridge_obj, "getRecentFiles", request_id=2)
    message = _wait_for(lambda: result.get(2))
    assert message["ok"] is True
    assert message["data"] == ["/x.md"]


def test_pending_files_returned_from_bridge(bridge):
    _bridge, window, result = bridge
    pending = Bridge(window, ["/tmp/notes.md", "/tmp/other.txt"])

    def on_result(payload):
        message = json.loads(payload)
        result[message["id"]] = message

    pending.result.connect(on_result)
    _invoke(pending, "getPendingFiles")
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is True
    assert message["data"] == ["/tmp/notes.md", "/tmp/other.txt"]


def test_get_pending_files_empty_by_default(bridge):
    bridge_obj, window, result = bridge
    _invoke(bridge_obj, "getPendingFiles")
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is True
    assert message["data"] == []


def test_pending_files_queue_until_the_page_asks(bridge):
    bridge_obj, _window, result = bridge
    assert bridge_obj.frontend_ready is False

    bridge_obj.add_pending_files(["/tmp/a.md", "/tmp/a.md", ""])
    _invoke(bridge_obj, "getPendingFiles", request_id=2)
    message = _wait_for(lambda: result.get(2))
    assert message["ok"] is True
    assert message["data"] == ["/tmp/a.md"]
    assert bridge_obj.frontend_ready is True

    bridge_obj.reset_frontend_ready()
    assert bridge_obj.frontend_ready is False


def test_print_html_forwards_the_page_and_document_path(bridge):
    bridge_obj, window, result = bridge
    _invoke(bridge_obj, "printHtml", {"html": "<html></html>", "documentPath": "/tmp/a.md"})
    message = _wait_for(lambda: result.get(1))
    assert message == {"id": 1, "ok": True, "data": True}
    assert window.printed == [("<html></html>", "/tmp/a.md")]


def test_print_html_replies_false_when_cancelled(bridge):
    bridge_obj, window, result = bridge
    window.print_outcome = (False, None)
    _invoke(bridge_obj, "printHtml", {"html": "<html></html>", "documentPath": None})
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is True
    assert message["data"] is False
    assert window.printed == [("<html></html>", None)]


def test_print_html_reports_a_failed_print(bridge):
    bridge_obj, window, result = bridge
    window.print_outcome = (False, "Printing failed")
    _invoke(bridge_obj, "printHtml", {"html": "<html></html>"})
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is False
    assert message["error"] == "Printing failed"


def test_print_html_missing_html_errors(bridge):
    bridge_obj, window, result = bridge
    _invoke(bridge_obj, "printHtml", {})
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is False
    assert "Missing html" in message["error"]
    assert window.printed == []


def test_allow_image_hosts_adds_sites_and_answers_the_allowed_list(bridge):
    bridge_obj, window, result = bridge
    _invoke(bridge_obj, "allowImageHosts", {"hosts": ["I.Imgur.com", "example.org"], "remember": True})
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is True
    assert message["data"] == ["example.org", "i.imgur.com"]
    assert window.image_host_grants == [(["I.Imgur.com", "example.org"], True)]
    _invoke(bridge_obj, "allowedImageHosts", request_id=2)
    assert _wait_for(lambda: result.get(2))["data"] == ["example.org", "i.imgur.com"]


@pytest.mark.parametrize(
    "payload",
    [{}, {"hosts": "example.org"}, {"hosts": [1]}, {"hosts": ["exa mple.org"]}, {"hosts": ["a/b"]}, {"hosts": ["x.org"] * 101}],
)
def test_allow_image_hosts_refuses_anything_but_host_names(bridge, payload):
    bridge_obj, window, result = bridge
    _invoke(bridge_obj, "allowImageHosts", payload)
    assert _wait_for(lambda: result.get(1))["ok"] is False
    assert window.image_host_grants == []


def test_open_url_missing_url_errors(bridge):
    bridge_obj, _window, result = bridge
    _invoke(bridge_obj, "openUrl", {})
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is False
    assert "Missing url" in message["error"]


def test_write_and_read_round_trip(bridge, tmp_path):
    bridge_obj, _window, result = bridge
    target = tmp_path / "notes.md"
    bridge_obj.grants.allow_write(str(target))  # as the Save dialog does

    _invoke(bridge_obj, "writeTextFile", {"path": str(target), "content": "hello edi"}, 10)
    write = _wait_for(lambda: result.get(10))
    assert write["ok"] is True

    _invoke(bridge_obj, "readTextFile", {"path": str(target)}, 11)
    read = _wait_for(lambda: result.get(11))
    assert read["ok"] is True
    assert read["data"] == "hello edi"


def test_read_missing_file_errors(bridge):
    bridge_obj, _window, result = bridge
    _invoke(bridge_obj, "readTextFile", {"path": "/nonexistent/notes.md"}, 12)
    message = _wait_for(lambda: result.get(12))
    assert message["ok"] is False
    assert "Not a file" in message["error"]


def test_run_code_block_python(bridge):
    bridge_obj, _window, result = bridge
    _invoke(
        bridge_obj,
        "runCodeBlock",
        {"shebang": "#!/usr/bin/env python3", "source": "print('hi from edi')"},
        20,
    )
    message = _wait_for(lambda: result.get(20))
    assert message["ok"] is True
    assert message["data"]["stdout"].strip() == "hi from edi"
    assert message["data"]["exitCode"] == 0
    assert message["data"]["timedOut"] is False


def test_run_code_block_unsupported_interpreter(bridge):
    bridge_obj, _window, result = bridge
    _invoke(bridge_obj, "runCodeBlock", {"shebang": "#!brainfuck", "source": "+++"}, 21)
    message = _wait_for(lambda: result.get(21))
    assert message["ok"] is False
    assert "Unsupported interpreter" in message["error"]


def test_a_run_asks_first_and_shows_what_would_run(bridge):
    bridge_obj, window, result = bridge
    _invoke(
        bridge_obj,
        "runCodeBlock",
        {"shebang": "#!/usr/bin/env python3 -u", "source": "print(1)\n", "document": "/notes/plan.md"},
    )
    assert _wait_for(lambda: result.get(1))["ok"] is True
    assert window.run_prompts == [("plan.md", ["python3", "-u"], "print(1)\n", True)]


def test_a_declined_run_runs_nothing(bridge, tmp_path):
    bridge_obj, window, result = bridge
    window.run_answer = (False, False)
    marker = tmp_path / "ran"
    _invoke(bridge_obj, "runCodeBlock", {"shebang": "#!sh", "source": f"touch '{marker}'"})
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is False
    assert message["code"] == RUN_DECLINED
    assert not marker.exists()


def test_a_declined_stream_runs_nothing(stream_bridge):
    bridge_obj, window, result, stream_events = stream_bridge
    window.run_answer = (False, False)
    _invoke(bridge_obj, "streamCodeBlock", {"shebang": "#!sh", "source": "echo no"}, 60)
    assert _wait_for(lambda: result.get(60))["code"] == RUN_DECLINED
    assert stream_events == []


def test_approved_code_runs_again_without_asking_until_it_changes(bridge):
    bridge_obj, window, result = bridge
    run = {"shebang": "#!sh", "source": "echo same", "document": "/a.md"}
    _invoke(bridge_obj, "runCodeBlock", run, 1)
    _invoke(bridge_obj, "runCodeBlock", {**run, "document": "/b.md"}, 2)
    assert _wait_for(lambda: result.get(2))["ok"] is True
    assert len(window.run_prompts) == 1
    _invoke(bridge_obj, "runCodeBlock", {**run, "source": "echo changed"}, 3)
    _wait_for(lambda: result.get(3))
    assert len(window.run_prompts) == 2
    _invoke(bridge_obj, "runCodeBlock", {**run, "shebang": "#!bash"}, 4)
    _wait_for(lambda: result.get(4))
    assert len(window.run_prompts) == 3


def test_a_document_trusted_until_quit_runs_any_of_its_code(bridge):
    bridge_obj, window, result = bridge
    window.run_answer = (True, True)
    _invoke(bridge_obj, "runCodeBlock", {"shebang": "#!sh", "source": "echo 1", "document": "/a.md"}, 1)
    _wait_for(lambda: result.get(1))
    _invoke(bridge_obj, "runCodeBlock", {"shebang": "#!sh", "source": "echo 2", "document": "/a.md"}, 2)
    _invoke(bridge_obj, "runCodeBlock", {"shebang": "#!sh", "source": "echo 3", "document": "/other.md"}, 3)
    _wait_for(lambda: result.get(3))
    assert [prompt[0] for prompt in window.run_prompts] == ["a.md", "other.md"]


def test_an_untitled_document_is_named_as_one_and_code_with_no_document_cannot_be_trusted(bridge):
    bridge_obj, window, result = bridge
    _invoke(bridge_obj, "runCodeBlock", {"shebang": "#!sh", "source": "echo u", "document": "untitled:7"}, 1)
    _invoke(bridge_obj, "runCodeBlock", {"shebang": "#!sh", "source": "echo none"}, 2)
    _wait_for(lambda: result.get(2))
    assert [(prompt[0], prompt[3]) for prompt in window.run_prompts] == [
        ("an untitled document", True),
        ("this document", False),
    ]


def test_code_edi_cannot_run_needs_no_agreement(bridge):
    bridge_obj, window, result = bridge
    _invoke(bridge_obj, "runCodeBlock", {"shebang": "#!brainfuck", "source": "+++"})
    assert "Unsupported interpreter" in _wait_for(lambda: result.get(1))["error"]
    assert window.run_prompts == []


def test_stream_code_block_outputs_chunks_and_done(stream_bridge):
    bridge_obj, _window, result, stream_events = stream_bridge
    rid = 50
    _invoke(
        bridge_obj,
        "streamCodeBlock",
        {"shebang": "#!sh", "source": "echo first; echo second"},
        rid,
    )
    done = _wait_for(lambda: next((e for e in stream_events if e["kind"] == "done"), None))
    assert done["id"] == rid
    assert done["ok"] is True
    text = "".join(e.get("text", "") for e in stream_events if e["kind"] == "output")
    assert "first" in text
    assert "second" in text
    message = _wait_for(lambda: result.get(rid))
    assert message["ok"] is True
    assert message["data"]["exitCode"] == 0
    assert message["data"]["stopped"] is False


def test_stream_python_stdout_is_incremental(stream_bridge):
    """A pty makes Python line-buffer stdout, so output streams before exit.

    Python block-buffers stdout when it is a pipe, which would hold every
    ``print`` until the process exits. Streaming through a pty makes the
    interpreter fall back to line buffering, so chunks arrive while the program
    is still running.
    """
    bridge_obj, _window, result, stream_events = stream_bridge
    rid = 60
    _invoke(
        bridge_obj,
        "streamCodeBlock",
        {
            "shebang": "#!python3",
            "source": "import time\nprint('N 1')\ntime.sleep(2)\nprint('N 2')",
        },
        rid,
    )

    def got_count(n):
        return (
            len([e for e in stream_events if e["kind"] == "output" and "N" in e.get("text", "")])
            >= n
        )

    # The first line arrives while the process is still sleeping, before the
    # run has finished (its result reply has not been sent yet).
    def first_line_streamed_before_completion():
        if rid in result:
            # The run finished before we ever observed a chunk — not incremental.
            return None
        return got_count(1) or None

    assert _wait_for(first_line_streamed_before_completion, timeout=10)
    assert rid not in result, "output should stream before the run completes"

    done = _wait_for(lambda: next((e for e in stream_events if e["kind"] == "done"), None))
    assert done["ok"] is True
    text = "".join(e.get("text", "") for e in stream_events if e["kind"] == "output")
    assert "N 1" in text
    assert "N 2" in text
    message = _wait_for(lambda: result.get(rid))
    assert message["ok"] is True
    assert message["data"]["stdout"] == "N 1\nN 2\n"


def test_stop_code_block_kills_running_process(stream_bridge):
    bridge_obj, _window, result, stream_events = stream_bridge
    rid = 51
    _invoke(
        bridge_obj,
        "streamCodeBlock",
        {"shebang": "#!sh", "source": "for i in $(seq 1 200); do echo $i; sleep 0.05; done"},
        rid,
    )
    # Wait until the process is registered, then stop it.
    _wait_for(lambda: bridge_obj._procs.get(rid))
    _invoke(bridge_obj, "stopCodeBlock", {"id": rid}, rid)
    done = _wait_for(lambda: next((e for e in stream_events if e["kind"] == "done"), None))
    assert done["ok"] is True
    message = _wait_for(lambda: result.get(rid))
    assert message["ok"] is True
    assert message["data"]["stopped"] is True


def test_run_code_block_timeout(bridge, monkeypatch):
    monkeypatch.setattr(exec_module, "EXEC_TIMEOUT_SECONDS", 1)
    bridge_obj, _window, result = bridge
    _invoke(
        bridge_obj,
        "runCodeBlock",
        {"shebang": "#!sh", "source": "sleep 5"},
        22,
    )
    message = _wait_for(lambda: result.get(22))
    assert message["ok"] is False
    assert "timed out" in message["error"]


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("#!python", ["python"]),
        ("#!/usr/bin/env python3", ["python3"]),
        ("#!/usr/bin/env -S python3 -u", ["python3", "-u"]),
        ("#!/bin/bash", ["bash"]),
        ("#!node --experimental-foo", ["node", "--experimental-foo"]),
        ("#!", None),
        ("", None),
    ],
)
def test_parse_shebang(line, expected):
    assert parse_shebang(line) == expected


def test_strip_shebang_line():
    assert strip_shebang_line("#!/bin/sh\necho hi") == "echo hi"
    assert strip_shebang_line("#!/bin/sh") == ""
    assert strip_shebang_line("echo hi") == "echo hi"


def test_run_code_block_direct():
    result = run_code_block("#!/usr/bin/env python3", "print('direct')")
    assert result["stdout"].strip() == "direct"
    assert result["exitCode"] == 0


def test_run_code_block_streamed_without_pty(monkeypatch):
    """With no pseudo-terminal (Windows: pty import fails on missing termios),
    stdout and stderr must stream over plain pipes instead of crashing at import
    time, and the run is not told it has a color terminal."""
    monkeypatch.setattr(exec_module, "pty", None)
    monkeypatch.setenv("TERM", "dumb")
    events: list[tuple[str, str]] = []

    def on_output(stream, text):
        events.append((stream, text))

    result = exec_module.run_code_block_streamed(
        "#!/usr/bin/env python3",
        "import os, sys\nprint('piped', os.environ['TERM'])\nprint('err', file=sys.stderr)",
        on_output,
        lambda: False,
    )
    assert result["exitCode"] == 0
    assert result["timedOut"] is False
    assert result["stopped"] is False
    assert result["stdout"] == "piped dumb\n"
    assert result["stderr"] == "err\n"
    # Streamed as read, so the chunks fall wherever the child's writes did (an
    # unbuffered Python writes `print`'s items one at a time): what arrived, in
    # order, is the output.
    assert "".join(text for stream, text in events if stream == "stdout") == "piped dumb\n"
    assert "".join(text for stream, text in events if stream == "stderr") == "err\n"


def test_invalid_payload_replies_error(bridge):
    bridge_obj, _window, result = bridge
    bridge_obj.invoke("ping", 1, "{not json")
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is False
    assert "Invalid payload" in message["error"]


def test_handler_exception_replies_error(bridge, monkeypatch):
    bridge_obj, window, result = bridge

    def boom(_message, _callback=None):
        raise RuntimeError("boom")

    monkeypatch.setattr(window, "confirm", boom)
    _invoke(bridge_obj, "confirm", {"message": "x"})
    message = _wait_for(lambda: result.get(1))
    assert message["ok"] is False
    assert "boom" in message["error"]


def test_pick_save_path_replies_default_path(bridge):
    bridge_obj, _window, result = bridge
    _invoke(bridge_obj, "pickSavePath", {"defaultName": "notes"}, 60)
    message = _wait_for(lambda: result.get(60))
    assert message["ok"] is True
    assert message["data"] == "/tmp/notes.md"


def test_pick_export_path_replies_default_path(bridge):
    bridge_obj, _window, result = bridge
    _invoke(bridge_obj, "pickExportPath", {"defaultName": "out"}, 61)
    message = _wait_for(lambda: result.get(61))
    assert message["ok"] is True
    assert message["data"] == "/tmp/out.html"


def test_read_text_file_missing_path(bridge):
    bridge_obj, _window, result = bridge
    _invoke(bridge_obj, "readTextFile", {}, 62)
    message = _wait_for(lambda: result.get(62))
    assert message["ok"] is False
    assert "Missing path" in message["error"]


def test_read_any_text_file_missing_path(bridge):
    bridge_obj, _window, result = bridge
    _invoke(bridge_obj, "readAnyTextFile", {}, 63)
    message = _wait_for(lambda: result.get(63))
    assert message["ok"] is False
    assert "Missing path" in message["error"]


def test_read_any_text_file_error(bridge):
    bridge_obj, _window, result = bridge
    _invoke(bridge_obj, "readAnyTextFile", {"path": "/nonexistent/notes.log"}, 64)
    message = _wait_for(lambda: result.get(64))
    assert message["ok"] is False


def test_write_text_file_missing_path(bridge):
    bridge_obj, _window, result = bridge
    _invoke(bridge_obj, "writeTextFile", {}, 65)
    message = _wait_for(lambda: result.get(65))
    assert message["ok"] is False
    assert "Missing path" in message["error"]


def test_write_text_file_error(bridge, tmp_path):
    bridge_obj, _window, result = bridge
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    # Granted, so what fails is the write itself, not the permission.
    bridge_obj.grants.allow_write(str(blocker / "sub" / "out.md"))
    _invoke(
        bridge_obj,
        "writeTextFile",
        {"path": str(blocker / "sub" / "out.md"), "content": "x"},
        66,
    )
    message = _wait_for(lambda: result.get(66))
    assert message["ok"] is False


def test_rename_text_file_renames_and_moves_the_recent(bridge, tmp_path):
    bridge_obj, window, result = bridge
    old = tmp_path / "notes.md"
    old.write_text("stale", encoding="utf-8")
    new = tmp_path / "ideas.md"
    window.recent_files_list = [str(old), "/other.md"]
    bridge_obj.grants.allow_write(str(old))
    bridge_obj.grants.allow_write(str(new))

    _invoke(
        bridge_obj,
        "renameTextFile",
        {"oldPath": str(old), "newPath": str(new), "content": "# Edited"},
        67,
    )
    message = _wait_for(lambda: result.get(67))
    assert message["ok"] is True
    assert new.read_text(encoding="utf-8") == "# Edited"
    assert not old.exists()
    # The old name no longer names anything; the document keeps its place
    # under the new one.
    assert window.recent_files_list == [str(new), "/other.md"]


@pytest.fixture
def fake_trash(monkeypatch, tmp_path):
    """Stand in for the system Trash, so no test puts files in the real one.

    Trashed files are moved into ``tmp_path / "Trash"``; set ``failure`` to make
    the next move raise instead, the way a volume with no Trash does.
    """
    trash = tmp_path / "Trash"
    trash.mkdir()
    state = {"failure": None}

    def trash_file(path: str) -> None:
        if state["failure"] is not None:
            raise state["failure"]
        os.replace(path, trash / os.path.basename(path))

    monkeypatch.setattr(bridge_module, "trash_file", trash_file)
    return trash, state


def test_trash_document_moves_the_file_once_the_user_agrees(bridge, tmp_path, fake_trash):
    bridge_obj, window, result = bridge
    trash, _state = fake_trash
    doc = tmp_path / "notes.md"
    doc.write_text("# Notes", encoding="utf-8")
    window.recent_files_list = [str(doc), "/other.md"]
    bridge_obj.grants.allow_write(str(doc))

    _invoke(bridge_obj, "trashDocument", {"path": str(doc), "dirty": True}, 90)
    message = _wait_for(lambda: result.get(90))
    assert message == {"id": 90, "ok": True, "data": True}
    # The shell asked, about this file, and was told about the unsaved edits.
    assert window.trash_confirmations == [(str(doc), True)]
    assert not doc.exists()
    assert (trash / "notes.md").read_text(encoding="utf-8") == "# Notes"
    # Left in the recent history: the real list hides a missing file but keeps
    # its rank, so Manage Recent Documents can recover it.
    assert window.recent_files_list == [str(doc), "/other.md"]


def test_trash_document_cancel_leaves_everything(bridge, tmp_path, fake_trash):
    bridge_obj, window, result = bridge
    doc = tmp_path / "notes.md"
    doc.write_text("# Notes", encoding="utf-8")
    window.recent_files_list = [str(doc)]
    window.trash_confirmation_answer = False
    bridge_obj.grants.allow_write(str(doc))

    _invoke(bridge_obj, "trashDocument", {"path": str(doc)}, 91)
    message = _wait_for(lambda: result.get(91))
    assert message == {"id": 91, "ok": True, "data": False}
    assert window.trash_confirmations == [(str(doc), False)]
    assert doc.read_text(encoding="utf-8") == "# Notes"
    assert window.recent_files_list == [str(doc)]


def test_trash_document_refuses_a_file_edi_was_never_given(bridge, tmp_path, fake_trash):
    bridge_obj, window, result = bridge
    elsewhere = tmp_path / "id_rsa"
    elsewhere.write_text("secret", encoding="utf-8")

    _invoke(bridge_obj, "trashDocument", {"path": str(elsewhere)}, 92)
    message = _wait_for(lambda: result.get(92))
    assert message["ok"] is False
    assert message["code"] == "notPermitted"
    # Refused before the prompt: the page cannot put an arbitrary path in
    # front of the user, let alone move it.
    assert window.trash_confirmations == []
    assert elsewhere.exists()


def test_trash_document_asks_about_a_document_opened_from_a_link(bridge, tmp_path, fake_trash):
    # Readable but never granted for writing: the shell's own prompt naming it
    # is the user's say-so, as it is for saving such a document.
    bridge_obj, window, result = bridge
    doc = tmp_path / "linked.md"
    doc.write_text("# Linked", encoding="utf-8")
    bridge_obj.grants.note_opened(str(doc))

    _invoke(bridge_obj, "trashDocument", {"path": str(doc)}, 93)
    message = _wait_for(lambda: result.get(93))
    assert message["data"] is True
    assert window.trash_confirmations == [(str(doc), False)]
    assert not doc.exists()


def test_trash_document_failure_keeps_the_file_and_the_recents(bridge, tmp_path, fake_trash):
    bridge_obj, window, result = bridge
    _trash, state = fake_trash
    state["failure"] = OSError("Could not move to the Trash")
    doc = tmp_path / "notes.md"
    doc.write_text("# Notes", encoding="utf-8")
    window.recent_files_list = [str(doc)]
    bridge_obj.grants.allow_write(str(doc))

    _invoke(bridge_obj, "trashDocument", {"path": str(doc)}, 94)
    message = _wait_for(lambda: result.get(94))
    assert message["ok"] is False
    assert "Could not move to the Trash" in message["error"]
    assert doc.exists()
    assert window.recent_files_list == [str(doc)]


def test_trash_document_missing_path(bridge, fake_trash):
    bridge_obj, window, result = bridge
    _invoke(bridge_obj, "trashDocument", {}, 95)
    message = _wait_for(lambda: result.get(95))
    assert message["ok"] is False
    assert "Missing path" in message["error"]
    assert window.trash_confirmations == []


def test_rename_text_file_missing_path(bridge):
    bridge_obj, _window, result = bridge
    _invoke(bridge_obj, "renameTextFile", {"oldPath": "/tmp/notes.md"}, 68)
    message = _wait_for(lambda: result.get(68))
    assert message["ok"] is False
    assert "Missing path" in message["error"]


def test_rename_text_file_error_keeps_the_recents(bridge, tmp_path):
    bridge_obj, window, result = bridge
    old = tmp_path / "notes.md"
    old.write_text("mine", encoding="utf-8")
    taken = tmp_path / "ideas.md"
    taken.write_text("taken", encoding="utf-8")
    window.recent_files_list = [str(old)]
    # Granted, so what fails is the existing destination, not the permission.
    bridge_obj.grants.allow_write(str(old))
    bridge_obj.grants.allow_write(str(taken))

    _invoke(
        bridge_obj,
        "renameTextFile",
        {"oldPath": str(old), "newPath": str(taken), "content": "# Edited"},
        69,
    )
    message = _wait_for(lambda: result.get(69))
    assert message["ok"] is False
    # The rename did not happen, so the old name is still the document's.
    assert window.recent_files_list == [str(old)]
    assert old.exists()


# ── version history ───────────────────────────────────────────────────────


@pytest.fixture
def history_store(tmp_path, monkeypatch):
    monkeypatch.setenv("EDI_HISTORY_DIR", str(tmp_path / "history"))


def _versions(bridge_obj, result, path, request_id, git=False):
    _invoke(bridge_obj, "listHistory", {"path": str(path), "git": git}, request_id)
    message = _wait_for(lambda: result.get(request_id))
    assert message["ok"] is True, message
    return message["data"]["versions"]


def test_a_tracked_document_lists_its_commits_only_when_the_page_asks(bridge, tmp_path, history_store):
    from dulwich import porcelain
    from dulwich.repo import Repo

    bridge_obj, _window, result = bridge
    work = tmp_path / "project"
    work.mkdir()
    Repo.init(str(work)).close()
    doc = work / "notes.md"
    doc.write_text("committed\n", encoding="utf-8")
    porcelain.add(str(work), [str(doc)])
    commit_id = porcelain.commit(str(work), message=b"Add notes", author=b"A <a@x>", committer=b"A <a@x>").decode()
    bridge_obj.grants.allow_write(str(doc))

    assert [v["source"] for v in _versions(bridge_obj, result, doc, 150, git=True)] == ["git"]
    assert _versions(bridge_obj, result, doc, 151, git=False) == []

    _invoke(bridge_obj, "readHistoryVersion", {"path": str(doc), "id": commit_id, "source": "git"}, 152)
    assert _wait_for(lambda: result.get(152)) == {"id": 152, "ok": True, "data": "committed\n"}


def test_a_save_asked_to_keep_a_version_records_one_and_an_export_does_not(
    bridge, tmp_path, history_store
):
    bridge_obj, _window, result = bridge
    doc = tmp_path / "notes.md"
    export = tmp_path / "notes.html"
    bridge_obj.grants.allow_write(str(doc))
    bridge_obj.grants.allow_write(str(export))

    _invoke(bridge_obj, "writeTextFile", {"path": str(doc), "content": "# One", "history": True}, 120)
    assert _wait_for(lambda: result.get(120))["ok"] is True
    _invoke(bridge_obj, "writeTextFile", {"path": str(export), "content": "<html>"}, 121)
    assert _wait_for(lambda: result.get(121))["ok"] is True

    versions = _versions(bridge_obj, result, doc, 122)
    assert len(versions) == 1
    assert _versions(bridge_obj, result, export, 123) == []

    _invoke(bridge_obj, "readHistoryVersion", {"path": str(doc), "id": versions[0]["id"]}, 124)
    message = _wait_for(lambda: result.get(124))
    assert message == {"id": 124, "ok": True, "data": "# One"}


def test_a_rename_carries_the_history_along(bridge, tmp_path, history_store):
    bridge_obj, _window, result = bridge
    old = tmp_path / "notes.md"
    new = tmp_path / "ideas.md"
    bridge_obj.grants.allow_write(str(old))
    bridge_obj.grants.allow_write(str(new))
    _invoke(bridge_obj, "writeTextFile", {"path": str(old), "content": "one", "history": True}, 125)
    assert _wait_for(lambda: result.get(125))["ok"] is True

    _invoke(bridge_obj, "renameTextFile", {"oldPath": str(old), "newPath": str(new), "content": "two"}, 126)
    assert _wait_for(lambda: result.get(126))["ok"] is True

    versions = _versions(bridge_obj, result, new, 127)
    assert [v["message"] for v in versions] == ["Renamed from notes.md", "Saved"]


def test_clear_history_forgets_a_documents_versions(bridge, tmp_path, history_store):
    bridge_obj, _window, result = bridge
    doc = tmp_path / "notes.md"
    bridge_obj.grants.allow_write(str(doc))
    for i, text in enumerate(("one", "two")):
        _invoke(bridge_obj, "writeTextFile", {"path": str(doc), "content": text, "history": True}, 130 + i)
        assert _wait_for(lambda i=i: result.get(130 + i))["ok"] is True

    _invoke(bridge_obj, "clearHistory", {"path": str(doc)}, 132)
    assert _wait_for(lambda: result.get(132))["ok"] is True
    assert [v["message"] for v in _versions(bridge_obj, result, doc, 133)] == ["History cleared"]

    secret = tmp_path / "secret.md"
    secret.write_text("x", encoding="utf-8")
    _invoke(bridge_obj, "clearHistory", {"path": str(secret)}, 134)
    assert _refused(_wait_for(lambda: result.get(134)))


def test_history_is_only_read_for_documents_the_user_gave_edi(bridge, tmp_path, history_store):
    bridge_obj, _window, result = bridge
    secret = tmp_path / "secret.md"
    secret.write_text("x", encoding="utf-8")
    _invoke(bridge_obj, "listHistory", {"path": str(secret)}, 128)
    assert _refused(_wait_for(lambda: result.get(128)))
    _invoke(bridge_obj, "readHistoryVersion", {"path": str(secret), "id": "0" * 40}, 129)
    assert _refused(_wait_for(lambda: result.get(129)))


# ── what the page may touch ───────────────────────────────────────────────


def _refused(message: dict) -> bool:
    return message["ok"] is False and message.get("code") == "notPermitted"


def test_paths_exist_answers_for_a_document_the_page_may_move(bridge, tmp_path):
    """A move rebases only references that name something (`frontend/documents/relink.ts`); the
    shell says which do, one boolean per path and nothing more."""
    bridge_obj, _window, result = bridge
    doc = tmp_path / "draft.md"
    (tmp_path / "img").mkdir()
    (tmp_path / "img" / "a.png").write_bytes(b"x")
    bridge_obj.grants.allow_write(str(doc))
    paths = [str(tmp_path / "img" / "a.png"), str(tmp_path / "img"), str(tmp_path / "block-modes.md"), "img/a.png"]
    _invoke(bridge_obj, "pathsExist", {"documentPath": str(doc), "paths": paths}, 150)
    # A directory counts; a relative path is never resolved against the process's folder.
    assert _wait_for(lambda: result.get(150)) == {"id": 150, "ok": True, "data": [True, True, False, False]}


def test_paths_exist_is_refused_for_a_document_the_user_never_gave(bridge, tmp_path):
    bridge_obj, _window, result = bridge
    (tmp_path / "secret").write_text("s", encoding="utf-8")
    _invoke(bridge_obj, "pathsExist",
            {"documentPath": str(tmp_path / "draft.md"), "paths": [str(tmp_path / "secret")]}, 151)
    assert _refused(_wait_for(lambda: result.get(151)))


def test_paths_exist_rejects_a_malformed_or_oversized_request(bridge, tmp_path):
    bridge_obj, _window, result = bridge
    doc = tmp_path / "draft.md"
    bridge_obj.grants.allow_write(str(doc))
    for request_id, payload in (
        (152, {"documentPath": str(doc), "paths": "not a list"}),
        (153, {"documentPath": str(doc), "paths": [1, 2]}),
        (154, {"paths": []}),
        (155, {"documentPath": str(doc), "paths": ["/x"] * (bridge_module.MAX_EXISTENCE_QUERIES + 1)}),
    ):
        _invoke(bridge_obj, "pathsExist", payload, request_id)
        message = _wait_for(lambda: result.get(request_id))
        assert message["ok"] is False and not _refused(message), message


def test_a_page_normalized_windows_path_is_native_again(monkeypatch):
    """The page's POSIX normalization turns `C:/notes/a.md` into `/C:/notes/a.md`."""
    monkeypatch.setattr(bridge_module.os, "name", "nt")
    assert bridge_module._native_page_path("/C:/notes/a.md") == "C:/notes/a.md"
    assert bridge_module._native_page_path("/home/a.md") == "/home/a.md"
    monkeypatch.setattr(bridge_module.os, "name", "posix")
    assert bridge_module._native_page_path("/C:/notes/a.md") == "/C:/notes/a.md"


def test_the_page_cannot_write_a_file_the_user_never_named(bridge, tmp_path):
    bridge_obj, _window, result = bridge
    target = tmp_path / ".zshrc"
    _invoke(bridge_obj, "writeTextFile", {"path": str(target), "content": "evil"}, 80)
    assert _refused(_wait_for(lambda: result.get(80)))
    assert not target.exists()

    _invoke(bridge_obj, "writeBinaryFile", {"path": str(tmp_path / "x.png"), "data": "aGk="}, 81)
    assert _refused(_wait_for(lambda: result.get(81)))


def test_the_page_cannot_read_arbitrary_files(bridge, tmp_path):
    bridge_obj, _window, result = bridge
    secret = tmp_path / "id_rsa"
    secret.write_text("key", encoding="utf-8")
    _invoke(bridge_obj, "readAnyTextFile", {"path": str(secret)}, 82)
    assert _refused(_wait_for(lambda: result.get(82)))
    _invoke(bridge_obj, "parseTableFile", {"path": str(secret)}, 83)
    assert _refused(_wait_for(lambda: result.get(83)))


def test_a_save_dialog_grants_the_path_it_returns(bridge, tmp_path, monkeypatch):
    bridge_obj, window, result = bridge
    chosen = tmp_path / "chosen.md"
    monkeypatch.setattr(window, "pick_save_path", lambda _name, callback=None: callback(str(chosen)))
    _invoke(bridge_obj, "pickSavePath", {"defaultName": "x"}, 84)
    assert _wait_for(lambda: result.get(84))["data"] == str(chosen)

    _invoke(bridge_obj, "writeTextFile", {"path": str(chosen), "content": "mine"}, 85)
    assert _wait_for(lambda: result.get(85))["ok"] is True
    assert chosen.read_text(encoding="utf-8") == "mine"
    # The same file by another spelling is the same file.
    assert bridge_obj.grants.may_write(str(tmp_path / "." / "chosen.md"))


def test_files_given_at_launch_or_by_the_os_may_be_saved(bridge, tmp_path):
    _bridge, window, _result = bridge
    launched = tmp_path / "launched.md"
    opened = tmp_path / "opened.md"
    fresh = Bridge(window, [str(launched)])
    fresh.grant_opened([str(opened)])
    assert fresh.grants.may_write(str(launched))
    assert fresh.grants.may_write(str(opened))


def test_reopening_a_recent_file_grants_it_but_the_page_cannot_add_one(bridge, tmp_path):
    bridge_obj, window, result = bridge
    recent = tmp_path / "recent.md"
    recent.write_text("r", encoding="utf-8")
    window.recent_files_list = [str(recent)]
    _invoke(bridge_obj, "readTextFile", {"path": str(recent)}, 86)
    assert _wait_for(lambda: result.get(86))["ok"] is True
    assert bridge_obj.grants.may_write(str(recent))

    # Adding a path to the list would otherwise be a grant the page gave itself.
    _invoke(bridge_obj, "addRecentFile", {"path": "/elsewhere/evil.md"}, 87)
    _wait_for(lambda: result.get(87))
    assert "/elsewhere/evil.md" not in window.recent_files_list


def test_a_link_opened_document_is_readable_but_not_writable(bridge, tmp_path):
    bridge_obj, _window, result = bridge
    linked = tmp_path / "linked.md"
    linked.write_text("l", encoding="utf-8")
    _invoke(bridge_obj, "readTextFile", {"path": str(linked)}, 88)
    assert _wait_for(lambda: result.get(88))["ok"] is True
    _invoke(bridge_obj, "writeTextFile", {"path": str(linked), "content": "x"}, 89)
    assert _refused(_wait_for(lambda: result.get(89)))


def test_a_save_into_a_deleted_folder_is_refused_until_the_page_says_to_make_it(bridge, tmp_path):
    bridge_obj, _window, result = bridge
    doc = tmp_path / "gone" / "notes.md"
    bridge_obj.grants.allow_write(str(doc))
    _invoke(bridge_obj, "writeTextFile", {"path": str(doc), "content": "x", "history": True}, 160)
    refused = _wait_for(lambda: result.get(160))
    assert refused["ok"] is False and refused["code"] == "folderMissing"
    assert not (tmp_path / "gone").exists()

    _invoke(bridge_obj, "writeTextFile", {"path": str(doc), "content": "x", "history": True, "makeFolders": True}, 161)
    assert _wait_for(lambda: result.get(161))["ok"] is True
    assert doc.read_text(encoding="utf-8") == "x"


def test_a_save_to_a_drive_that_is_not_connected_says_so(bridge, monkeypatch):
    from backend.documents import files

    bridge_obj, _window, result = bridge
    doc = "/Volumes/EdiTestDrive/notes.md"
    bridge_obj.grants.allow_write(doc)
    monkeypatch.setattr(files, "missing_volume", lambda path: "/Volumes/EdiTestDrive")
    _invoke(bridge_obj, "writeTextFile", {"path": doc, "content": "x", "makeFolders": True}, 162)
    refused = _wait_for(lambda: result.get(162))
    assert refused["ok"] is False and refused["code"] == "noDrive"


def test_saving_a_link_opened_document_asks_once_in_the_shell(bridge, tmp_path):
    bridge_obj, window, result = bridge
    linked = tmp_path / "linked.md"
    linked.write_text("l", encoding="utf-8")
    _invoke(bridge_obj, "readTextFile", {"path": str(linked)}, 140)
    assert _wait_for(lambda: result.get(140))["ok"] is True

    window.write_confirmation_answer = False
    _invoke(bridge_obj, "confirmWritePath", {"path": str(linked)}, 141)
    assert _wait_for(lambda: result.get(141))["data"] is False
    assert not bridge_obj.grants.may_write(str(linked))

    window.write_confirmation_answer = True
    _invoke(bridge_obj, "confirmWritePath", {"path": str(linked)}, 142)
    assert _wait_for(lambda: result.get(142))["data"] is True
    _invoke(bridge_obj, "writeTextFile", {"path": str(linked), "content": "mine", "history": True}, 143)
    assert _wait_for(lambda: result.get(143))["ok"] is True
    assert linked.read_text(encoding="utf-8") == "mine"

    # Granted now: asking again needs no second prompt.
    _invoke(bridge_obj, "confirmWritePath", {"path": str(linked)}, 144)
    assert _wait_for(lambda: result.get(144))["data"] is True
    assert window.write_confirmations == [str(linked), str(linked)]


def test_the_page_cannot_ask_to_save_a_file_edi_never_opened(bridge, tmp_path):
    bridge_obj, window, result = bridge
    target = tmp_path / ".zshrc"
    _invoke(bridge_obj, "confirmWritePath", {"path": str(target)}, 145)
    assert _refused(_wait_for(lambda: result.get(145)))
    assert window.write_confirmations == []
    assert not bridge_obj.grants.may_write(str(target))


def test_a_rename_goes_only_where_the_user_named(bridge, tmp_path):
    """The destination comes from the shell's prompt, not the page: an
    ungranted one is refused even in the document's own folder."""
    bridge_obj, _window, result = bridge
    old = tmp_path / "notes.md"
    old.write_text("n", encoding="utf-8")
    bridge_obj.grants.allow_write(str(old))
    (tmp_path / "sub").mkdir()
    elsewhere = tmp_path / "sub" / "notes.md"
    sibling = tmp_path / "ideas.md"
    for request_id, target in ((90, elsewhere), (91, sibling)):
        _invoke(bridge_obj, "renameTextFile", {"oldPath": str(old), "newPath": str(target), "content": "x"}, request_id)
        assert _refused(_wait_for(lambda: result.get(request_id)))
    assert old.exists()

    bridge_obj.grants.allow_write(str(elsewhere))
    _invoke(bridge_obj, "renameTextFile", {"oldPath": str(old), "newPath": str(elsewhere), "content": "x"}, 92)
    assert _wait_for(lambda: result.get(92))["ok"] is True
    assert elsewhere.read_text(encoding="utf-8") == "x"
    assert not old.exists()


def test_pick_rename_path_grants_the_destination(bridge, tmp_path):
    bridge_obj, window, result = bridge
    old = tmp_path / "notes.md"
    bridge_obj.grants.allow_write(str(old))
    seen = {}

    def pick(path, callback):
        seen["path"] = path
        callback(str(tmp_path / "sub" / "ideas.md"))

    window.pick_rename_path = pick
    _invoke(bridge_obj, "pickRenamePath", {"path": str(old)}, 93)
    message = _wait_for(lambda: result.get(93))
    assert message == {"id": 93, "ok": True, "data": str(tmp_path / "sub" / "ideas.md")}
    assert seen["path"] == str(old)
    assert bridge_obj.grants.may_write(str(tmp_path / "sub" / "ideas.md"))


def test_pick_rename_path_refuses_a_document_edi_may_not_write(bridge, tmp_path):
    bridge_obj, window, result = bridge
    window.pick_rename_path = lambda path, callback: pytest.fail("prompted for an ungranted document")
    _invoke(bridge_obj, "pickRenamePath", {"path": str(tmp_path / "notes.md")}, 94)
    assert _refused(_wait_for(lambda: result.get(94)))


def test_pick_rename_path_cancel_returns_none(bridge, tmp_path):
    bridge_obj, window, result = bridge
    old = tmp_path / "notes.md"
    bridge_obj.grants.allow_write(str(old))
    window.pick_rename_path = lambda path, callback: callback(None)
    _invoke(bridge_obj, "pickRenamePath", {"path": str(old)}, 95)
    assert _wait_for(lambda: result.get(95)) == {"id": 95, "ok": True, "data": None}


def test_parse_shebang_env_without_interpreter_returns_none():
    assert parse_shebang("#!/usr/bin/env -S") is None


def test_run_code_block_empty_shebang_raises():
    with pytest.raises(ValueError, match="Invalid shebang"):
        run_code_block("#!", "print('x')")


def test_run_code_block_interpreter_not_found(monkeypatch):
    monkeypatch.setitem(exec_module._INTERPRETERS, "edi", ("edi-nonexistent", "-"))
    with pytest.raises(ValueError, match="Failed to start"):
        run_code_block("#!edi", "print('x')")
