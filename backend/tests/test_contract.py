"""``shared/edi-contract.json`` against the Python side of the boundary.

Three surfaces cross between Python and TypeScript as bare strings, and every
one of them used to drift silently: a renamed menu command left a menu item
that did nothing, a renamed bridge method answered ``Unknown method``, and a
changed preference default disagreed between the store and the page. The
manifest is the single source of truth for the *names*; this file is the
Python half of that gate and ``frontend/shell/contract.test.ts`` is the TypeScript half
(failing ``tsc --noEmit``, so a rename breaks ``npm run check`` rather than the
running app).

The menu commands are read off a **built menu bar**, not out of the source:
``MenuBar._link`` (``backend/shell/menubar.py``) names every action as it is wired,
so what is checked is the menu the reader dispatches from. A command declared
somewhere but never attached to an action cannot pass, and neither can an
action wired to a name the manifest lacks.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PySide6.QtWidgets import QMainWindow

from backend.bridge import Bridge
from backend.shell.menubar import AppHandlers, MenuBar
from backend.settings.preferences import DEFAULTS, NAMES
from backend.tests.test_bridge import StubWindow

REPO_ROOT = Path(__file__).resolve().parents[2]  # backend/tests/ is two below it
MANIFEST_PATH = REPO_ROOT / "shared" / "edi-contract.json"


@pytest.fixture(scope="module")
def contract() -> dict:
    """The manifest, parsed once for the whole module."""
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


class _MenusOnly(QMainWindow):
    """A bare window with the real menu bar and nothing else.

    No webview, bridge or page: the menu bar needs only somewhere to send
    commands (recorded in ``sent``). It is given one recent document and one
    open tab, so Open Recent and the Window menu hold an ``openRecent`` and an
    ``activateTab`` action as they do in a real window. The real recent store
    would answer with the developer's own list.

    Reading the commands off built menus, rather than out of the source, means
    a command named in a comment or never attached to an item cannot pass.
    """

    def __init__(self) -> None:
        super().__init__()
        self.sent: list[tuple[str, str]] = []
        nothing = lambda: None  # noqa: E731
        self.menus = MenuBar(
            self,
            lambda command, argument: self.sent.append((command, argument)),
            AppHandlers(nothing, nothing, nothing, nothing, nothing),
            lambda: ["/tmp/one-recent-document.md"],
        )
        self.menus.update(
            can_revert=False, can_copy_path=False, toolbar_visible=True,
            tabs=[{"id": "tab-1", "title": "notes.md", "path": "", "active": True}],
        )
        self.menus.refresh_recent()
        self.menus.refresh_tabs()


def _built_menu_commands() -> set[str]:
    """Every command name carried by an action in a freshly built menu bar.

    Walks the bar's menus recursively, skipping separators and the actions
    that are deliberately not commands (the app actions, the shell's own data
    dialogs and macOS's Minimize and Zoom are never routed to the page, so none
    carries a name).
    """
    window = _MenusOnly()
    commands: set[str] = set()

    def walk(menu) -> None:
        for action in menu.actions():
            if action.isSeparator():
                continue
            data = action.data()
            if isinstance(data, str):
                commands.add(data)
            if action.menu() is not None:
                walk(action.menu())

    walk(window.menuBar())
    # A walk that found nothing would compare equal to a manifest that listed
    # nothing; the menu bar is not allowed to be empty of commands.
    assert commands, "the built menu bar declared no commands at all"
    return commands


def test_every_bridge_method_is_declared_and_vice_versa(contract):
    """(a) ``Bridge._handlers`` and ``bridgeMethods`` name the same methods."""
    bridge = Bridge(StubWindow())
    assert set(bridge._handlers) == set(contract["bridgeMethods"])


def test_the_built_menubar_declares_exactly_the_declared_commands(contract, qapp):
    """(b) the real menu bar and ``menuCommands`` name the same commands.

    ``qapp`` first: constructing a widget with no QApplication under the
    offscreen platform does not raise, it segfaults.
    """
    assert _built_menu_commands() == set(contract["menuCommands"])


def test_the_preference_defaults_are_the_declared_ones(contract):
    """(c) the store's defaults and names are the manifest's, exactly."""
    assert DEFAULTS == contract["preferences"]
    assert NAMES == frozenset(contract["preferences"])


def test_the_bridge_error_codes_are_the_declared_ones(contract):
    """(d) every ``code`` the bridge can reply with is one the page knows."""
    from backend.bridge import CHANGED_ON_DISK, FOLDER_MISSING, NO_DRIVE, NOT_PERMITTED, RUN_DECLINED

    assert set(contract["errorCodes"]) == {CHANGED_ON_DISK, FOLDER_MISSING, NO_DRIVE, NOT_PERMITTED, RUN_DECLINED}


def test_both_name_sections_are_sorted(contract):
    """Sorted, so a rename shows up in a diff as one changed line."""
    for section in ("menuCommands", "bridgeMethods"):
        names = list(contract[section])
        assert names, f"{section} is empty"
        assert names == sorted(names), f"{section} is not in sorted order"
