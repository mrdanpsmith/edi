"""The shell's own prompts, file pickers and printing.

Everything the page needs a native answer for: Yes/No and OK prompts, the
prompts that grant a file (save a document opened from a link, move one to the
Trash, run a code block), the Open/Save/Import pickers, the typed-path prompts
and the print dialog. The page cannot draw or answer any of them, which is what
makes their answers trustworthy (``PathGrants`` in ``backend/bridge.py``).

Every dialog is **non-blocking**: it is opened with ``open()``, not ``exec()``,
and reports through a callback. The Qt event loop keeps running while it is up,
which keeps the webview alive and lets tests drive the dialog.
"""

from __future__ import annotations

import os
from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QFileDialog, QInputDialog, QLineEdit, QMessageBox, QWidget

from ..documents.files import check_rename_target, check_typed_open_path, resolve_typed_path, trash_name
from ..running.run_dialog import RunCodeDialog
from .printing import PrintJob

DOCUMENT_FILTER = "Markdown documents (*.md *.markdown *.txt *.mermaid *.mmd);;All files (*)"
DOCUMENT_EXTENSIONS = (".md", ".markdown", ".txt", ".mermaid", ".mmd")


def _open_centered(box: QMessageBox, owner: QWidget) -> None:
    """Open ``box`` window-modal, centred on ``owner``.

    Some desktop environments do not centre a parented dialog, and one opened
    from a dialog that has since moved could otherwise land off-screen.
    """
    box.setWindowTitle("Edi")
    box.setWindowModality(Qt.WindowModality.WindowModal)
    box.adjustSize()
    frame = box.frameGeometry()
    frame.moveCenter(owner.frameGeometry().center())
    box.move(frame.topLeft())
    box.open()


def _answer(box: QMessageBox, yes, callback: Callable[[bool], None] | None) -> None:
    """Report whether ``yes`` was the button pressed, once ``box`` closes."""

    def done(_result) -> None:
        accepted = box.clickedButton() == yes
        box.deleteLater()
        if callback is not None:
            callback(accepted)

    box.finished.connect(done)


class NativeDialogs:
    """The prompts and pickers, opened over ``window`` unless given a ``parent``."""

    def __init__(self, window: QWidget) -> None:
        self._window = window
        # The print in flight, kept alive until it reports back.
        self._print_job: PrintJob | None = None

    # --- Prompts -------------------------------------------------------------

    def confirm(self, message: str, callback=None, *, parent: QWidget | None = None) -> None:
        """A Yes/No question, No by default; ``callback(accepted)``.

        ``parent`` is the dialog it is asked from (Settings), so it stacks on
        that rather than behind it.
        """
        owner = parent or self._window
        box = QMessageBox(owner)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(message)
        yes = box.addButton(QMessageBox.StandardButton.Yes)
        box.addButton(QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        _answer(box, yes, callback)
        _open_centered(box, owner)

    def alert(self, message: str) -> None:
        """A warning with one OK."""
        box = QMessageBox(self._window)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(message)
        box.addButton(QMessageBox.StandardButton.Ok)
        box.finished.connect(lambda _result: box.deleteLater())
        _open_centered(box, self._window)

    def inform(self, message: str, parent: QWidget | None = None) -> QMessageBox:
        """A note with one OK, on top of ``parent`` (or the window).

        For a "…" item that turns out to have nothing to do: the item promised a
        dialog, and a note in the status bar would be hidden behind Settings.
        """
        box = QMessageBox(parent or self._window)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle("Edi")
        box.setText(message)
        box.addButton(QMessageBox.StandardButton.Ok)
        box.setWindowModality(Qt.WindowModality.WindowModal)
        box.finished.connect(lambda _result: box.deleteLater())
        box.open()
        return box

    def confirm_write_path(self, path: str, callback=None) -> None:
        """Ask whether Edi may save the document at ``path``, which was opened
        by following a link and so was never handed to Edi to write;
        ``callback(accepted)``."""
        box = QMessageBox(self._window)
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(f"Save changes to “{os.path.basename(path)}”?")
        box.setInformativeText(
            f"This document was opened from a link, so Edi asks once before saving it.\n\n{path}"
        )
        save = box.addButton("Save", QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(save)
        _answer(box, save, callback)
        _open_centered(box, self._window)

    def confirm_trash(self, path: str, dirty: bool, callback=None) -> None:
        """Ask whether to move the document at ``path`` to the Trash;
        ``callback(accepted)``.

        Cancel is the default, so a stray Return keeps the file. ``dirty`` only
        adds the warning that unsaved edits go with it: the page supplies it,
        so a wrong answer changes the wording, never which file is moved.
        """
        place = trash_name()
        box = QMessageBox(self._window)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(f"Move “{os.path.basename(path)}” to the {place}?")
        detail = f"You can restore it from the {place}.\n\n{path}"
        box.setInformativeText(f"Its unsaved changes will be lost. {detail}" if dirty else detail)
        move = box.addButton(f"Move to {place}", QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        _answer(box, move, callback)
        _open_centered(box, self._window)

    def confirm_run(self, document: str, command: list[str], source: str, can_trust: bool, callback) -> RunCodeDialog:
        """Ask whether to run ``source`` with ``command`` (`backend/running/run_dialog.py`);
        ``callback(run, trust_document)``."""
        dialog = RunCodeDialog(self._window, document, command, source, can_trust)

        def finished(result: int) -> None:
            accepted = result == int(QDialog.DialogCode.Accepted)
            callback(accepted, accepted and dialog.trusts_document())
            dialog.deleteLater()

        dialog.finished.connect(finished)
        dialog.open()
        return dialog

    # --- Typed paths ---------------------------------------------------------

    def pick_typed_open_path(self, base_dir: str | None, callback=None, *, text: str = "", error: str = "") -> None:
        """Ask for a document path as text; ``callback(path | None)``.

        Relative paths resolve against ``base_dir`` (:func:`resolve_typed_path`).
        A path that does not name a supported, existing file asks again with the
        reason above the field and the typed text kept, so a typo is corrected
        rather than retyped.
        """

        def chosen(typed: str) -> None:
            path = resolve_typed_path(typed, base_dir)
            problem = check_typed_open_path(path)
            if problem is not None:
                self.pick_typed_open_path(base_dir, callback, text=typed, error=problem)
            elif callback is not None:
                callback(path)

        self._ask_path(
            "Open Path", "File path (absolute, ~, or relative to the current document):",
            "Open", text, error, chosen, callback,
        )

    def pick_rename_path(self, old_path: str, callback=None, *, text: str | None = None, error: str = "") -> None:
        """Ask where the document at ``old_path`` should go; ``callback(path | None)``.

        The field opens on the current name with its stem selected, so typing
        renames in place. A path moves the document (relative to its folder,
        ``~`` or absolute), and a folder keeps the name. A destination that
        cannot be used asks again with the reason (:func:`check_rename_target`).
        """
        name = os.path.basename(old_path)

        def chosen(typed: str) -> None:
            path = resolve_typed_path(typed, os.path.dirname(old_path))
            if path and os.path.isdir(path):
                path = os.path.join(path, name)
            problem = check_rename_target(old_path, path)
            if problem is not None:
                self.pick_rename_path(old_path, callback, text=typed, error=problem)
            elif callback is not None:
                callback(path)

        dialog = self._ask_path(
            "Rename or Move", "New name, or a path to move it to (relative to its folder, ~, or absolute):",
            "Rename", name if text is None else text, error, chosen, callback,
        )
        # After `open`, which selects all of the text: the stem is what a rename
        # changes, so typing replaces it and keeps the extension.
        field = dialog.findChild(QLineEdit)
        if field is not None and text is None:
            dot = name.rfind(".")
            field.setSelection(0, dot if dot > 0 else len(name))

    def _ask_path(self, title, prompt, ok, text, error, chosen, callback) -> QInputDialog:
        dialog = QInputDialog(self._window)
        dialog.setWindowTitle(title)
        dialog.setLabelText(f"{error}\n\n{prompt}" if error else prompt)
        dialog.setTextValue(text)
        dialog.setOkButtonText(ok)
        dialog.resize(max(dialog.width(), 560), dialog.height())
        dialog.setWindowModality(Qt.WindowModality.WindowModal)

        def done(result) -> None:
            typed = dialog.textValue()
            dialog.deleteLater()
            if result:
                chosen(typed)
            elif callback is not None:
                callback(None)

        dialog.finished.connect(done)
        dialog.open()
        return dialog

    # --- File pickers --------------------------------------------------------

    def pick_open_path(self, callback=None) -> None:
        """``callback(paths)``: the documents chosen, ``[]`` on cancel."""
        dialog = self._file_dialog("Open documents", DOCUMENT_FILTER, save=False)
        dialog.setFileMode(QFileDialog.FileMode.ExistingFiles)
        self._run(dialog, callback, multiple=True)

    def pick_save_path(self, default_name, callback=None) -> None:
        dialog = self._file_dialog("Save document", DOCUMENT_FILTER, save=True)
        if not default_name.lower().endswith(DOCUMENT_EXTENSIONS):
            default_name = f"{default_name}.md"
        dialog.selectFile(default_name)
        self._run(dialog, callback)

    def pick_export_path(self, default_name, callback=None) -> None:
        dialog = self._file_dialog("Export HTML", "HTML documents (*.html *.htm);;All files (*)", save=True)
        stem = default_name
        for ext in (".markdown", ".mermaid", ".mmd", ".md", ".txt"):
            if stem.lower().endswith(ext):
                stem = stem[: -len(ext)]
                break
        if not stem.lower().endswith((".html", ".htm")):
            stem = f"{stem}.html"
        dialog.selectFile(stem)
        self._run(dialog, callback)

    def pick_image_save_path(self, default_name, callback=None) -> None:
        dialog = self._file_dialog("Save image", "PNG images (*.png);;All files (*)", save=True)
        dialog.setDefaultSuffix("png")
        if not default_name.lower().endswith(".png"):
            default_name = f"{default_name}.png"
        dialog.selectFile(default_name)
        self._run(dialog, callback)

    def pick_import_path(self, callback=None) -> None:
        self._pick_one(
            "Import spreadsheet",
            "Spreadsheets (*.csv *.tsv *.ods *.xlsx *.xlsm);;"
            "CSV / TSV (*.csv *.tsv *.txt);;"
            "ODS (*.ods);;"
            "Excel (*.xlsx *.xlsm);;"
            "All files (*)",
            callback,
        )

    def pick_text_import_path(self, callback=None) -> None:
        self._pick_one(
            "Import text file",
            "Markdown / text files (*.md *.markdown *.txt *.mermaid *.mmd *.log);;All files (*)",
            callback,
        )

    def pick_image_import_path(self, callback=None) -> None:
        self._pick_one(
            "Insert image", "Images (*.png *.jpg *.jpeg *.gif *.svg *.webp *.bmp);;All files (*)", callback
        )

    def _pick_one(self, title: str, name_filter: str, callback) -> None:
        dialog = self._file_dialog(title, name_filter, save=False)
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
        self._run(dialog, callback)

    def _file_dialog(self, title: str, name_filter: str, *, save: bool) -> QFileDialog:
        dialog = QFileDialog(self._window, title)
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave if save else QFileDialog.AcceptMode.AcceptOpen)
        dialog.setNameFilter(name_filter)
        return dialog

    def _run(self, dialog: QFileDialog, callback=None, multiple: bool = False) -> None:
        """Open ``dialog`` and report the choice: ``callback(path | None)``, or
        with ``multiple`` the list of paths (``[]`` on cancel)."""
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

    # --- Printing ------------------------------------------------------------

    def print_html(self, html: str, document_path: str | None, callback) -> None:
        """Print ``html`` through the native dialog; ``callback(printed, error)`` once."""
        if self._print_job is not None:
            callback(False, "A print is already in progress")
            return

        def done(printed: bool, error: str | None) -> None:
            self._print_job = None
            callback(printed, error)

        self._print_job = PrintJob(self._window, html, document_path, done)
        self._print_job.start()
