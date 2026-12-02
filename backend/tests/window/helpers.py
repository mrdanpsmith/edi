"""Helpers and constants that more than one of the window test files uses."""

from __future__ import annotations

import json

from backend.tests.window.mermaid_render import _pump_until, _wait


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
