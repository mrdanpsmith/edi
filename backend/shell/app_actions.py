"""What the shell does on its own account, never as a page command.

About, Check for Updates and Settings, with what Settings opens: managing
version history and recent documents, and forgetting allowed image sites and
approved code. The page can neither open nor answer any of these, so each
stored decision they take back (a site, an approval, a history) is the
reader's alone to undo.
"""

from __future__ import annotations

import os
import sys
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Qt
from PySide6.QtWidgets import QMessageBox, QWidget

from ..documents.recents import Recents
from ..documents.recents_manager import RecentsManager, confirm_clear
from ..history.manager import HistoryManager
from ..settings.settings_dialog import Action, Option, SettingsDialog
from ..settings.updates import UpdateCheck, UpdateResult, UpdateSettings, macos_install_command, release_page
from .about import AboutDialog

if TYPE_CHECKING:
    from ..bridge import Bridge
    from .remote import AllowedHosts
    from .window import MainWindow


class AppActions(QObject):
    """The shell's own commands, acting on ``window``.

    A ``QObject`` owned by the window, so it lives on the UI thread: the update
    check's ``finished`` comes from a worker thread, and Qt delivers it to a
    QObject's methods on that object's own thread.
    """

    def __init__(self, window: MainWindow, bridge: Bridge, image_hosts: AllowedHosts) -> None:
        super().__init__(window)
        self._window = window
        self._bridge = bridge
        self._image_hosts = image_hosts
        #: Whether to look for a newer Edi at launch (`backend/settings/updates.py`).
        self.update_settings = UpdateSettings()
        self._update_check: UpdateCheck | None = None

    def flash(self, message: str) -> None:
        """Say something in the page's status bar (a `flashStatus` event)."""
        self._window.push_event({"type": "flashStatus", "message": message})

    def show_about(self) -> AboutDialog:
        dialog = AboutDialog(self._window)
        dialog.open()
        return dialog

    # --- Settings ------------------------------------------------------------

    def show_settings(self) -> SettingsDialog:
        """Settings…: the options and the stored-data actions.

        The hover band and git commits are page preferences, so they go through
        :meth:`change_page_preference`; the update check is the shell's own.
        """
        prefs = self._window.preferences()
        dialog = SettingsDialog(
            self._window,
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
                    self.update_settings.automatic(),
                    self.update_settings.set_automatic,
                ),
            ],
            actions=[
                Action("history", "Manage Version History…", self.manage_history),
                Action("recents", "Manage Recent Documents…", self.manage_recents),
                Action("imageSites", "Forget Allowed Image Sites…", self.forget_image_hosts),
                Action("approvedCode", "Forget Approved Code…", self.forget_approved_code),
            ],
        )
        dialog.finished.connect(lambda _result: dialog.deleteLater())
        dialog.open()
        return dialog

    def change_page_preference(self, name: str, value) -> None:
        """Store a preference the page applies, then tell the page.

        The page adopts it without writing it back (``adoptPreference`` in
        ``frontend/app/preferences.ts``), so the store has one writer per change.
        """
        self._window.set_preference(name, value)
        self._window.push_event(
            {"type": "preferenceChanged", "name": name, "value": self._window.preferences()[name]}
        )

    def manage_history(self, parent: QWidget | None = None) -> HistoryManager:
        """Manage Version History…: every document with history, to recover or delete."""
        dialog = HistoryManager(
            parent or self._window,
            open_files=self._window.open_files,
            flash=self.flash,
            watched=self._bridge.disk.watched,
            moved=self._window.move_recent_file,
        )
        dialog.finished.connect(lambda _result: dialog.deleteLater())
        dialog.open()
        return dialog

    def manage_recents(self, parent: QWidget | None = None) -> RecentsManager:
        """Manage Recent Documents…, from File › Open Recent and from Settings."""
        dialog = RecentsManager(
            parent or self._window, open_files=self._window.open_files, changed=self._recents_changed, flash=self.flash
        )
        dialog.finished.connect(lambda _result: dialog.deleteLater())
        dialog.open()
        return dialog

    def clear_recents(self) -> QMessageBox:
        """Clear Recent Documents…, after a yes."""

        def cleared() -> None:
            self._recents_changed()
            self.flash("Cleared the recent documents")

        return confirm_clear(self._window, Recents(), cleared)

    def _recents_changed(self) -> None:
        """Tell the page the recent list changed, so the launcher redraws it."""
        self._window.push_event({"type": "recentsChanged"})

    def forget_image_hosts(self, parent: QWidget | None = None) -> None:
        """Forget Allowed Image Sites…, after a prompt naming them."""
        sites = self._image_hosts.allowed()
        if not sites:
            self._window.dialogs.inform("No image sites are allowed, so there is nothing to forget.", parent)
            return
        shown = ", ".join(sites[:8]) + (f" and {len(sites) - 8} more" if len(sites) > 8 else "")

        def answered(accepted: bool) -> None:
            if not accepted:
                return
            self._image_hosts.forget()
            self._window.push_event({"type": "imageHostsChanged", "allowed": []})
            self.flash("Images from other sites will ask again.")

        self._window.dialogs.confirm(f"Forget the sites Edi may load images from?\n\n{shown}", answered, parent=parent)

    def forget_approved_code(self, parent: QWidget | None = None) -> None:
        """Forget Approved Code…: every block asks again before it runs."""
        approvals = self._bridge.approvals
        if approvals.count() == 0:
            self._window.dialogs.inform("No code is approved to run, so there is nothing to forget.", parent)
            return

        def answered(accepted: bool) -> None:
            if accepted:
                approvals.forget()
                self.flash("Every code block will ask before it runs.")

        self._window.dialogs.confirm(
            "Forget all approved code? Every code block will ask again before it runs.", answered, parent=parent
        )

    # --- Updates -------------------------------------------------------------

    def maybe_check_for_updates(self, ok: bool) -> None:
        """Once the page has loaded: check if the reader turned it on and the
        last check is a day old. Once per window, never in the packaged smoke test."""
        if not ok or self._update_check is not None or os.environ.get("EDI_SELFTEST") == "1":
            return
        if self.update_settings.due():
            self.check_for_updates(manual=False)

    def check_for_updates(self, manual: bool, fetch=None) -> UpdateCheck:
        """Ask GitHub for the newest release, off the main thread.

        Check for Updates… answers in a dialog either way. The automatic check
        says nothing unless there is a newer version, and then only in the
        page's status bar. ``fetch`` replaces the request, for tests.
        """
        check = UpdateCheck(fetch, parent=self._window) if fetch is not None else UpdateCheck(parent=self._window)
        # This object's methods, so the answer runs on the UI thread (see the class).
        check.finished.connect(self._manual_update_checked if manual else self._automatic_update_checked)
        self._update_check = check
        check.start()
        return check

    def _automatic_update_checked(self, result: UpdateResult) -> None:
        if result.latest is None:
            return  # Offline or refused: try again at the next launch.
        self.update_settings.mark_checked()
        if result.newer:
            self._window.push_event(
                {"type": "updateAvailable", "version": result.latest, "url": release_page(result.latest)}
            )

    def _manual_update_checked(self, result: UpdateResult) -> QMessageBox:
        box = QMessageBox(self._window)
        box.setWindowTitle("Edi")
        box.setWindowModality(Qt.WindowModality.WindowModal)
        box.setTextFormat(Qt.TextFormat.PlainText)
        if result.latest is None:
            box.setIcon(QMessageBox.Icon.Warning)
            box.setText("Edi couldn't check for updates.")
            box.setInformativeText(result.error or "")
            box.addButton(QMessageBox.StandardButton.Ok)
        elif result.newer:
            self.update_settings.mark_checked()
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
            open_button.clicked.connect(lambda: self._window.open_external_url(release_page(latest)))
        else:
            self.update_settings.mark_checked()
            box.setIcon(QMessageBox.Icon.Information)
            box.setText(f"Edi {result.current} is the newest version.")
            box.addButton(QMessageBox.StandardButton.Ok)
        box.finished.connect(lambda _result: box.deleteLater())
        box.open()
        return box
