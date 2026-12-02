"""Mermaid diagrams and kanban boards in the real engine: rendering, editing and dragging.

One session-scoped window serves every window test, so QtWebEngine boots once.
"""

from __future__ import annotations

import base64
import json

import pytest
from PySide6.QtGui import QGuiApplication

from backend.tests.window.mermaid_render import (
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
    _pump_until,
    _render,
    _set_document,
    _set_scheme,
    _type,
    _type_and_confirm,
    _wait,
    _wait_baked,
    _wait_text,
    _zoom,
)

pytestmark = [pytest.mark.window, pytest.mark.slow]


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
