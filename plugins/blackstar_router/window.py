"""The plugin's one window: a heading, a few lines, a bar and buttons, drawn one state at a time. A state drawn again with
only its words or its bar's value changed is set in place, so a poll never rebuilds or flickers it. The only module that lays
out the window (drawn.py holds the drawings in it); app.py and the steps of a run say what to show. One state, the notice of a
board with tracks of its own, also asks a choice among its lines: one of a few options, picked before the button is pressed.
The notice also lists the board's rules, as a table among its lines.
"""

from __future__ import annotations

from typing import Callable, Optional

import wx
import wx.adv

from . import drawn, words

TITLE = "Blackstar Router"
WIDTH = 520
# A state's own margin, a card's, and the gap between two cards side by side (pixels).
INSET = 20
CARD_INSET = 14
COLUMN_GAP = 16
# Two cards side by side: how wide each is. The first holds the board's drawing, as wide as the card less its insets.
COLUMNS = (400, 500)
# Two cards that share a state's usual width evenly (a result's two counts).
EVEN = ((WIDTH - COLUMN_GAP) // 2, (WIDTH - COLUMN_GAP) // 2)
# The main button's colour and its words', where the system draws every button alike (GTK, Windows; macOS colours its default
# itself). Never on a button that only ends or closes.
MAIN, MAIN_WORDS = (10, 104, 208), (255, 255, 255)
PLAIN_BUTTONS = ("Cancel", "Close")
# The board's drawing: how tall, and how tall with a second card under it.
PICTURE_HEIGHT, PICTURE_SHORT = 236, 170
# A table's gap between columns; its columns of plain numbers, set at their right edge; and its column of counts, where a
# count of none is drawn as a warning.
TABLE_GAP = 16
TABLE_RIGHT = ("Nets", "Track", "Clearance")
TABLE_COUNT = "Nets"
# How wide a question's dialog lays its words and its field (pixels).
ASK_WIDTH = 440
# The most rows of a table drawn at once: more scroll in a pane about that tall, so a project of many net classes keeps the
# window on the screen.
TABLE_ROWS = 10
# The same for rows that each ask for a pick, which stand taller.
PICK_ROWS = 4
# The least a window's title bar takes, where the toolkit can't say before the window is up (pixels).
FRAME = 32
# How often a bar with nothing to measure moves (milliseconds).
PULSE_MS = 80
# What a button does that its label can't say, on hovering it.
# (no price and no count of boards here or anywhere the package carries: what a key gives is the service's to say, and says)
TIPS = {"Use a key…": "Paste a key from your account on router.blackstar.inc. Boards you send then go under your account."}


def _kind(line) -> str:
    """What a line of a state is: "plain" (str), "small" (("small", str), a quieter one), "choice" (("choice", [(words,
    value), …], the value picked as it opens, what to call with each pick)), "table" (("table", its header's words, its
    rows, each as many words as the header, and how many show at once where that is not the usual)), "quiet" or "title" (as
    "small": _text), "board" (("board", the board's drawing, what says the pick as it stands, what says the drawing's line for
    a pick)), "card" (("card", its lines)), or
    "columns" (("columns", [a column's lines, …]): cards side by side; with "even" after them, sharing the usual width), or
    "figure" (("figure", a count, whether it is a warning): a count drawn large), "stack" (("stack", the stackup's
    drawing)), "picks" (("picks", the header, rows that each ask for a pick, what to call with each): _picks), or "link"
    (("link", its words, what to call when it is pressed))."""
    return line[0] if isinstance(line, tuple) else "plain"


def _keyed(line) -> tuple:
    """A line as the drawn state keeps it: its kind and its words. A choice is kept with the option it opens on and with what
    it tells: the same options asked by another caller, or opening on another pick, are another state, built afresh, so a
    window never keeps the options of a question that is over."""
    if _kind(line) == "choice":
        return ("choice", (tuple(line[1]), line[2], line[3]))
    if _kind(line) == "table":
        return ("table", (tuple(line[1]), tuple(tuple(row) for row in line[2]), *line[3:]))
    if _kind(line) == "picks":
        # (as a choice: the same rows asked by another caller are another state)
        return ("picks", (tuple((row[0], tuple(row[2])) for row in line[2]), line[3]))
    if _kind(line) == "stack":
        return ("stack", (id(line[1]),))
    if _kind(line) == "link":
        return ("link", (line[1], line[2]))
    if _kind(line) == "card":
        return ("card", tuple(_keyed(inner) for inner in line[1]))
    if _kind(line) == "columns":
        return ("columns", (tuple(tuple(_keyed(inner) for inner in column) for column in line[1]), line[2:]))
    if _kind(line) == "figure":
        return ("figure", (line[1], line[2]))
    if _kind(line) == "board":
        # (one drawing of one board is one state, whatever is picked: a pick draws it again in place, _picked)
        return ("board", (id(line[1]),))
    return (_kind(line), str(line[1] if isinstance(line, tuple) else line))


def _measure(text) -> None:
    """Sizes a line of words by its own font, wrapped lines and all. GTK reports a label's size in the font it had before a new one
    is applied, so the bold heading measured 19 px high where it draws 25, and the window came out 6 px short with Cancel squeezed
    (measured under GTK 3); the font's own extents are right at once."""
    sizes = [text.GetTextExtent(part or " ") for part in text.GetLabel().split("\n")]
    # (2 px over the extent: GTK's own size for the same words came out 1 px wider, and a label 1 px short loses its last letter)
    extent = (max(w for w, _ in sizes) + 2, sum(h for _, h in sizes))
    if wx.Platform == "__WXGTK__":
        # (GTK's own size is in the label's earlier font, wrong both ways: short for the bold heading, tall for a quieter line)
        text.SetMinSize(extent)
        return
    # (elsewhere never below the toolkit's own size, so where it needs more a label never comes out short; the min size cleared
    # first, as a best size is never below it, so words set in place on fewer lines shrink the label)
    text.SetMinSize((-1, -1))
    text.InvalidateBestSize()
    best = text.GetBestSize()
    text.SetMinSize((max(extent[0], best.width), max(extent[1], best.height)))


def _say(text, said: str, width: int) -> None:
    """Sets a label's words, on as many lines as `width` asks for, and sizes it by them. The lines are broken here, not by wx's own
    Wrap: in late wxWidgets 3.3 (KiCad 10's on Windows) a label wrapped a second time at the same width is left on one line, and
    whatever is past its edge is not drawn."""
    lines: list[str] = []
    for given in said.split("\n"):
        if text.GetTextExtent(given)[0] <= width:
            lines.append(given)
            continue
        line = ""
        for word in given.split(" "):
            longer = f"{line} {word}" if line else word
            if line and text.GetTextExtent(longer)[0] > width:
                lines.append(line)
                longer = word
            line = longer
        lines.append(line)
    # (the words as written, "&" included: a label given to the constructor or SetLabel takes "&" for a mnemonic)
    text.SetLabelText("\n".join(lines))
    _measure(text)


class Window(wx.Frame):
    def __init__(self):
        # (kept above KiCad's own window, which is another program's: a window manager otherwise opens it behind the editor the
        # person just clicked in)
        super().__init__(None, title=TITLE, style=(wx.DEFAULT_FRAME_STYLE & ~(wx.RESIZE_BORDER | wx.MAXIMIZE_BOX)) | wx.STAY_ON_TOP)
        self.panel = wx.Panel(self)
        self.SetBackgroundColour(self.panel.GetBackgroundColour())
        self.on_close: Callable[[], None] = lambda: None
        # (while Apply changes the open board, the window stays: closing it then would end the change half made)
        self.closable: Callable[[], bool] = lambda: True
        self.Bind(wx.EVT_CLOSE, self._closing)
        # (a bar with nothing to measure sweeps, moved every PULSE_MS, so a wait never looks stuck; the same state drawn again keeps
        # its bar)
        self._pulse = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._tick, self._pulse)
        # (however the window goes, closed or destroyed, its sweep stops with it and never moves a bar that is gone. Bound to the
        # window's own id: the event also travels up from each control a redraw destroys, and those have other ids)
        self.Bind(wx.EVT_WINDOW_DESTROY, self._destroyed, self)
        self._gauge = None
        self._bar = None
        self._drawn = None
        # (the drawn state's main button, which Return presses)
        self._main = None
        self._lines: list = []
        # (each board's drawing with its line: its drawing, the line, what the line says for a pick, the pick, the line's width)
        self._boards: list = []
        # (the pane two columns of cards stand in, and how tall the board is drawn there)
        self._pane = None
        self._tall = PICTURE_HEIGHT

    def _same_shape(self, before: tuple, after: tuple, lines: list) -> bool:
        """Whether two drawn states differ only in their lines' words and their bar's value: the same heading, buttons, kind of bar
        and link, and as many lines, each as quiet as before."""
        if (before[0], before[2], before[3], before[5]) != (after[0], after[2], after[3], after[5]) or len(before[1]) != len(after[1]):
            return False
        return len(self._lines) == len(lines) and [kind for kind, _ in before[1]] == [kind for kind, _ in after[1]]

    def _destroyed(self, event):
        self._pulse.Stop()
        event.Skip()

    def _tick(self, _event):
        if self._gauge is not None:
            self._gauge.Pulse()

    def _closing(self, event):
        if event.CanVeto() and not self.closable():
            event.Veto()
            return
        self._pulse.Stop()
        self.on_close()
        event.Skip()

    def ask(self, message: str, title: str, link: Optional[tuple] = None, small: Optional[str] = None) -> Optional[str]:
        """A line of text asked for in a dialog over the window: what was typed, trimmed, or None where it was cancelled.
        `link` (words, address): a link over the question, to where what is asked for is found. `small`: a quieter line
        under the field."""
        dialog = self.asking(message, title, link, small)
        try:
            return dialog.field.GetValue().strip() if dialog.ShowModal() == wx.ID_OK else None
        finally:
            dialog.Destroy()
            # (back on the window's main button: left on the button that asked, Return opened the same question again)
            if self._main is not None:
                self._main.SetFocus()

    def asking(self, message: str, title: str, link: Optional[tuple] = None, small: Optional[str] = None):
        """ask()'s dialog, built and not yet shown: the link first, then the question, the field (dialog.field), the quieter
        line, and OK and Cancel in the system's own order."""
        dialog = wx.Dialog(self, title=title, style=wx.DEFAULT_DIALOG_STYLE | wx.STAY_ON_TOP)
        box = wx.BoxSizer(wx.VERTICAL)

        def add(widget, top: int):
            box.AddSpacer(top)
            box.Add(widget, 0, wx.LEFT | wx.RIGHT, 20)

        def text(said: str, quiet: bool):
            t = wx.StaticText(dialog, label="")
            if quiet:
                f = t.GetFont()
                f.SetPointSize(max(7, f.GetPointSize() - 1))
                t.SetFont(f)
            _say(t, words.body(said), ASK_WIDTH)
            return t

        if link:
            add(wx.adv.HyperlinkCtrl(dialog, label=link[0], url=link[1]), 20)
        add(text(message, False), 10 if link else 20)
        dialog.field = wx.TextCtrl(dialog, size=(ASK_WIDTH, -1))
        add(dialog.field, 8)
        if small:
            add(text(small, True), 10)
        box.Add(dialog.CreateStdDialogButtonSizer(wx.OK | wx.CANCEL), 0, wx.EXPAND | wx.ALL, 20)
        dialog.SetSizerAndFit(box)
        dialog.field.SetFocus()
        dialog.CentreOnParent()
        return dialog

    def _text(self, parent, said: str, kind: str, width: int):
        """One line of words: "plain"; "small", quieter by size alone, in the text's own colour (the system's grey is the colour
        of a switched-off control, and the agreement line, which binds the person, is one of these); "quiet", small and in a
        card's quieter colour, for what only labels something beside it; "title", a card's first line, in bold."""
        t = wx.StaticText(parent, label="")
        f = t.GetFont()
        if kind in ("small", "quiet"):
            f.SetPointSize(max(7, f.GetPointSize() - 1))
        if kind == "title":
            f.SetWeight(wx.FONTWEIGHT_BOLD)
        if kind in ("figure", "warning"):
            f.SetPointSize(f.GetPointSize() + 11)
            f.SetWeight(wx.FONTWEIGHT_BOLD)
        if kind == "warning":
            t.SetForegroundColour(drawn.Palette(parent).warn)
        if kind != "plain":
            t.SetFont(f)
        if kind == "quiet":
            t.SetForegroundColour(drawn.Palette(parent).quiet)
        _say(t, words.body(said), width)
        return t

    def _table(self, parent, header: tuple, rows: tuple, most: int = TABLE_ROWS):
        """A table among a state's lines: a quieter header and its rows under it. The columns are as wide as their widest cell,
        the header's too, so the header stays over them while more rows than `most` scroll under it; a column of plain
        numbers (TABLE_RIGHT) is set at its right edge, and a count of none in the warning's colour."""
        scrolls = len(rows) > most
        colours = drawn.Palette(parent)
        # (its scroll bar always drawn: one that shows only under the pointer leaves no sign that there are more rows)
        pane = wx.ScrolledWindow(parent, style=wx.VSCROLL | wx.ALWAYS_SHOW_SB) if scrolls else parent
        if scrolls:
            pane.SetBackgroundColour(parent.GetBackgroundColour())
        right = [name in TABLE_RIGHT for name in header]

        def cell(on, text: str, column: int, head: bool):
            t = wx.StaticText(on, label="", style=(wx.ALIGN_RIGHT | wx.ST_NO_AUTORESIZE) if right[column] else 0)
            if head:
                f = t.GetFont()
                f.SetPointSize(max(7, f.GetPointSize() - 1))
                t.SetFont(f)
                t.SetForegroundColour(colours.quiet)
            elif header[column] == TABLE_COUNT and text == "0":
                t.SetForegroundColour(colours.warn)
            t.SetLabelText(text)
            _measure(t)
            return t

        head = [cell(parent, text, i, True) for i, text in enumerate(header)]
        body = [[cell(pane, text, i, False) for i, text in enumerate(row)] for row in rows]
        widths = [max(c.GetMinSize().width for c in column) for column in zip(head, *body)]
        for line in (head, *body):
            for c, width in zip(line, widths):
                c.SetMinSize((width, c.GetMinSize().height))
        over, under = wx.FlexGridSizer(len(header), 0, TABLE_GAP), wx.FlexGridSizer(len(header), 6, TABLE_GAP)
        for c in head:
            over.Add(c)
        for row in body:
            for c in row:
                under.Add(c)
        box = wx.BoxSizer(wx.VERTICAL)
        box.Add(over)
        box.AddSpacer(7)
        if scrolls:
            height = body[0][0].GetMinSize().height + 6
            across = sum(widths) + TABLE_GAP * (len(widths) - 1)
            pane.SetSizer(under)
            # (told its rows' whole height itself: left to its first layout, GTK drew it with no bar, its last rows out of reach)
            pane.SetVirtualSize((across, len(rows) * height))
            pane.SetScrollRate(0, height)
            # (wide enough for its rows beside its own scroll bar, and half a row short of `most`: a row cut in two says
            # there are more under it on a system that draws no bar until the pane is scrolled)
            pane.SetMinSize((across + 28, most * height - height // 2))
            box.Add(pane)
        else:
            box.Add(under)
        return box

    def _picks(self, parent, header: tuple, rows: list, tell):
        """Rows that each ask for one pick: what the row is (its whole list of nets on hovering it), the options, and what the
        pick comes to, said again at each pick in place. `tell(row, value)` hears each pick."""
        colours = drawn.Palette(parent)
        scrolls = len(rows) > PICK_ROWS
        pane = wx.ScrolledWindow(parent, style=wx.VSCROLL | wx.ALWAYS_SHOW_SB) if scrolls else parent
        if scrolls:
            pane.SetBackgroundColour(parent.GetBackgroundColour())
        head = [self._text(parent, words_, "quiet", WIDTH) for words_ in header]
        body = []
        for i, (label, nets, options, picked, said) in enumerate(rows):
            name = self._text(pane, label, "plain", WIDTH)
            name.SetToolTip(nets)
            menu = wx.Choice(pane, choices=[words_ for words_, _ in options])
            values = [v for _, v in options]
            menu.SetSelection(values.index(picked) if picked in values else 0)
            comes = self._text(pane, "0.000 / 0.000", "plain", WIDTH)
            comes.SetMinSize((comes.GetMinSize().width + 8, comes.GetMinSize().height))

            plain = comes.GetForegroundColour()

            def show(v, comes=comes, said=said, plain=plain):
                text, tip, warns = said(v)
                comes.SetLabelText(text)
                comes.SetToolTip(tip)
                comes.SetForegroundColour(colours.warn if warns else plain)

            def press(_event, i=i, menu=menu, values=values, show=show):
                v = values[menu.GetSelection()]
                tell(i, v)
                show(v)

            show(picked)
            menu.Bind(wx.EVT_CHOICE, press)
            menu.Bind(wx.EVT_MOUSEWHEEL, lambda event, rows_=pane if scrolls else None: self._wheel(event, rows_ or self._pane))
            body.append((name, menu, comes))
        # (a menu is as wide as its widest option, a text as wide as it measured)
        wide = [[(c.GetBestSize() if isinstance(c, wx.Choice) else c.GetMinSize()).width for c in line] for line in (head, *body)]
        widths = [max(column) for column in zip(*wide)]
        for line in (head, *body):
            for n, (c, width) in enumerate(zip(line, widths)):
                c.SetMinSize((width, c.GetMinSize().height if n != 1 or line is head else -1))
        over, under = wx.FlexGridSizer(3, 0, TABLE_GAP), wx.FlexGridSizer(3, 4, TABLE_GAP)
        for c in head:
            over.Add(c)
        for row in body:
            for c in row:
                under.Add(c, 0, wx.ALIGN_CENTER_VERTICAL)
        box = wx.BoxSizer(wx.VERTICAL)
        box.Add(over)
        box.AddSpacer(4)
        if scrolls:
            height = body[0][1].GetBestSize().height + 4
            across = sum(widths) + TABLE_GAP * 2
            pane.SetSizer(under)
            pane.SetVirtualSize((across, len(rows) * height))
            pane.SetScrollRate(0, height // 2)
            pane.SetMinSize((across + 28, PICK_ROWS * height - height // 2))
            box.Add(pane)
        else:
            box.Add(under)
        return box

    @staticmethod
    def _wheel(event, pane):
        """The wheel over a menu scrolls the pane it stands in, if any: GTK and Windows would change the menu's pick."""
        if pane is not None and event.GetWheelRotation():
            pane.ScrollLines(-2 if event.GetWheelRotation() > 0 else 2)

    def _picked(self):
        """After a pick among a choice's options: each board's drawing and its line are drawn for the pick as it now stands."""
        for picture, line, caption, mode, width in self._boards:
            picture.Refresh()
            self._level(line, caption, mode(), width)
        self.panel.Layout()

    def _level(self, line, caption, now: str, width: int):
        """Sets a drawing's line to what it says for the pick `now`, as tall as the longest of what it says for any pick, so a pick
        never moves what is under it."""
        widest, tallest = width, 0
        for mode in ("keep", "afresh", now):
            _say(line, words.body(caption(mode)), width)
            widest, tallest = max(widest, line.GetMinSize().width), max(tallest, line.GetMinSize().height)
        line.SetMinSize((widest, tallest))

    def _stack(self, parent, box, lines: list, width: int, inset: int, top: bool = False, stretch: bool = False):
        """A state's lines, or a card's or a column's, one under the other in `box`, each `inset` from its sides and wrapped at
        `width`. `top`: these are the state's own lines, the ones a poll sets in place. `stretch`: the last card here takes
        the height left, so two columns of cards end level."""

        def add(widget, above: int, share: int = 0, flag: int = 0):
            # (every line at the same left edge: a sizer's border is one number for all its sides, so the gap above is a spacer)
            box.AddSpacer(above)
            box.Add(widget, share, wx.LEFT | wx.RIGHT | flag, inset)

        inside = isinstance(parent, drawn.Card)
        for n, line in enumerate(lines):
            kind = _kind(line)
            # (a card's first line sits the card's own inset from its top)
            first = inside and n == 0
            if kind == "choice":
                # (one of these at a time, the first of the group marked so: the toolkit then clears the others at a pick. A state
                # with a choice is never set in place: its lines are not all words, so _same_shape says no)
                _, options, picked, on_pick = line

                def press(_event, v, tell):
                    tell(v)
                    self._picked()

                for i, (label, value) in enumerate(options):
                    r = wx.RadioButton(parent, label="", style=wx.RB_GROUP if i == 0 else 0)
                    r.SetLabelText(label)
                    r.SetValue(value == picked)
                    r.Bind(wx.EVT_RADIOBUTTON, lambda e, v=value, tell=on_pick: press(e, v, tell))
                    add(r, 14 if i == 0 else 6)
            elif kind == "table":
                # (never set in place either: a state with a table is built afresh, as one with a choice is)
                add(self._table(parent, *line[1:]), 12)
            elif kind == "picks":
                add(self._picks(parent, *line[1:]), 12)
            elif kind == "stack":
                add(drawn.StackPicture(parent, line[1], width), 12)
            elif kind == "link":
                # (its press is this program's, never a browser's: the event goes no further)
                to = wx.adv.HyperlinkCtrl(parent, label=line[1], url=line[1])
                to.SetToolTip("Opens KiCad's Board Setup")
                to.Bind(wx.adv.EVT_HYPERLINK, lambda _e, press=line[2]: press())
                add(to, 10)
            elif kind == "board":
                # (the board's drawing, and under it the line that says what the drawing shows for the pick as it stands)
                _, picture, mode, caption = line
                drawing = drawn.BoardPicture(parent, picture, mode, (width, self._tall))
                add(drawing, 10)
                said = self._text(parent, "", "small", width)
                self._level(said, caption, mode(), width)
                add(said, 8)
                self._boards.append((drawing, said, caption, mode, width))
            elif kind == "card":
                card = drawn.Card(parent)
                within = wx.BoxSizer(wx.VERTICAL)
                self._stack(card, within, line[1], width - 2 * CARD_INSET, CARD_INSET)
                within.AddSpacer(CARD_INSET)
                # (as wide as its place, however short its words: cards side by side stand even)
                within.SetMinSize((width, -1))
                card.SetSizer(within)
                add(card, 0 if n == 0 and stretch else 14, 1 if stretch and n == len(lines) - 1 else 0, wx.EXPAND)
            elif kind == "columns":
                # (in a pane of their own, which scrolls where the screen is too short for them: _fit)
                self._pane = pane = wx.ScrolledWindow(parent, style=wx.VSCROLL)
                pane.SetBackgroundColour(parent.GetBackgroundColour())
                self._tall = PICTURE_SHORT if any(len(column) > 1 for column in line[1]) else PICTURE_HEIGHT
                row = wx.BoxSizer(wx.HORIZONTAL)
                for i, (column, across) in enumerate(zip(line[1], EVEN if line[2:] == ("even",) else COLUMNS)):
                    side = wx.BoxSizer(wx.VERTICAL)
                    self._stack(pane, side, column, across, 0, stretch=True)
                    row.Add(side, 0, wx.EXPAND | (wx.LEFT if i else 0), COLUMN_GAP)
                pane.SetSizer(row)
                pane.SetMinSize(row.GetMinSize())
                add(pane, 16)
            elif kind == "figure":
                add(self._text(parent, line[1], "warning" if line[2] else "figure", width), CARD_INSET - 4 if first else 16)
            else:
                t = self._text(parent, line[1] if isinstance(line, tuple) else line, kind, width)
                if top:
                    self._lines.append(t)
                # (what a large count counts stands close under it)
                under = n > 0 and _kind(lines[n - 1]) == "figure"
                add(t, CARD_INSET if first else 0 if under else 8 if kind in ("small", "quiet") else 16)

    # --- drawing one state ------------------------------------------------------------------------------------------------

    def show(self, heading: str, lines: list, buttons: list, gauge: Optional[float] = None, link: Optional[tuple] = None):
        """Draws one state: a heading, its lines (str, ("small", str) for a quieter one, or a choice: _kind), an optional gauge
        (0..1, or -1 for "waiting"), an optional link (words, address), and its buttons [(label, action, default?)], the default
        first.

        A state drawn again with the same heading, labels, bar and link keeps the buttons it has, their actions included: a label
        must always mean the same act on this run (every caller's does: "Close" closes, "Apply to board" applies)."""
        # (the same state again, as a poll redraws it: left as it is, its sweeping bar not started over)
        # (heading, lines as (kind, words), labels, kind of bar, the bar's value in thousandths, link)
        bar = None if gauge is None else ("waiting" if gauge < 0 else "measured")
        value = int(max(0.0, min(1.0, gauge)) * 1000) if bar == "measured" else None
        state = (
            heading,
            tuple(_keyed(line) for line in lines),
            tuple(b[0] for b in buttons),
            bar,
            value,
            link,
        )
        if state == self._drawn and self.IsShown():
            return
        # (the same state with only its words or its bar's value changed, as each poll while routing, in line or not answering: set in
        # place, the window not rebuilt, so it does not flicker and a sweeping bar keeps sweeping)
        if self._drawn is not None and self.IsShown() and self._same_shape(self._drawn, state, lines):
            self._drawn = state
            heights = [label.GetMinSize().height for label in self._lines]
            for label, line in zip(self._lines, lines):
                _say(label, words.body(line[1] if isinstance(line, tuple) else line), WIDTH)
            if self._bar is not None and value is not None:
                self._bar.SetValue(value)
            self.panel.Layout()
            # (the window keeps its size unless the new words take more or fewer lines: fitted again on every poll, it grew 6 px under a
            # still Cancel, as GTK's buttons ask for more height once drawn than when made, measured under GTK 3 and in a recording)
            if [label.GetMinSize().height for label in self._lines] != heights:
                self.panel.GetSizer().Fit(self)
            return
        # (taken as drawn only once built: a rebuild that raised midway is built again by the next show. The build is a method of its
        # own, so the state kept here and the build's own names never share a scope)
        self._drawn = None
        self._build(heading, lines, buttons, gauge, value, link)
        self._drawn = state

    def _fit(self, box):
        """Sizes the window to what it draws, and to its screen: where the columns of cards make it taller than that, they scroll
        in their pane, and the buttons under them stay in sight."""
        box.Fit(self)
        if self._pane is None:
            return
        area = wx.Display(max(0, wx.Display.GetFromWindow(self))).GetClientArea()
        # (by what the lines ask for: the window's own size is cut to the screen's by the fit, its buttons then past its edge)
        frame = max(FRAME, self.GetSize().height - self.GetClientSize().height)
        over = box.CalcMin().height + frame - area.height
        if over <= 0:
            return
        least = self._pane.GetMinSize()
        self._pane.SetVirtualSize((least.width, least.height))
        self._pane.SetScrollRate(0, 12)
        bar = max(0, wx.SystemSettings.GetMetric(wx.SYS_VSCROLL_X))
        self._pane.SetMinSize((least.width + bar + 4, max(160, least.height - over)))
        box.Fit(self)

    def _keep_centre(self, before):
        """After a state wider or narrower than the last: the window stays about the middle it had, and on its screen (it
        otherwise grows from its corner, and the notice, opened small in the screen's middle, ran past the screen's edge)."""
        size = self.GetSize()
        if size.width == before.width:
            return
        area = wx.Display(max(0, wx.Display.GetFromWindow(self))).GetClientArea()
        x = before.x + (before.width - size.width) // 2
        y = before.y + (before.height - size.height) // 2
        self.SetPosition((
            max(area.x, min(x, area.x + area.width - size.width)),
            max(area.y, min(y, area.y + area.height - size.height)),
        ))

    def _build(self, heading: str, lines: list, buttons: list, gauge: Optional[float], value: Optional[int], link: Optional[tuple]):
        """Builds one state's controls afresh; show() decides when."""
        self._lines = []
        self._boards = []
        self._pane = None
        self._tall = PICTURE_HEIGHT
        self._pulse.Stop()
        self._gauge = None
        self._bar = None
        self.panel.DestroyChildren()
        box = wx.BoxSizer(wx.VERTICAL)
        # (a state with two cards side by side is as wide as they are; its own lines wrap at that width)
        width = WIDTH
        if any(_kind(line) == "columns" and len(line) == 2 for line in lines):
            width = sum(COLUMNS) + COLUMN_GAP
        # (the mark, then the heading beside it. A word longer than a heading's line, a long board name, is cut in its middle:
        # it has no line it fits on. The body's lines say the whole name)
        mark = drawn.Mark(self.panel)
        h = wx.StaticText(self.panel, label="")
        font = h.GetFont()
        font.SetPointSize(font.GetPointSize() + 3)
        font.SetWeight(wx.FONTWEIGHT_BOLD)
        h.SetFont(font)
        # (the words set after the font, so the heading is measured in it: set before, GTK sometimes kept the plain font's width
        # and cut the heading's last letter, seen once in the dark theme)
        _say(h, words.heading(heading), width - drawn.Mark.SIZE - 12)
        over = wx.BoxSizer(wx.HORIZONTAL)
        over.Add(mark, 0, wx.RIGHT, 12)
        over.Add(h, 0, wx.ALIGN_CENTER_VERTICAL)
        box.Add(over, 0, wx.LEFT | wx.RIGHT | wx.TOP, INSET)

        def add(widget, top: int):
            box.AddSpacer(top)
            box.Add(widget, 0, wx.LEFT | wx.RIGHT, INSET)

        self._stack(self.panel, box, lines, width, INSET, top=True)
        if gauge is not None:
            g = wx.Gauge(self.panel, range=1000, size=(WIDTH, 8))
            if gauge < 0:
                g.Pulse()
                self._gauge = g
                self._pulse.Start(PULSE_MS)
            else:
                g.SetValue(value)
                self._bar = g
            add(g, 20)
        if link:
            add(wx.adv.HyperlinkCtrl(self.panel, label=link[0], url=link[1]), 12)
        row = wx.BoxSizer(wx.HORIZONTAL)
        row.AddStretchSpacer()
        first = None
        made = []
        for i, (label, action) in enumerate(buttons):
            b = wx.Button(self.panel, label=label)
            if label in TIPS:
                b.SetToolTip(TIPS[label])
            b.Bind(wx.EVT_BUTTON, lambda _e, act=action: act())
            made.append(b)
            if i == 0:
                first = b
                if label not in PLAIN_BUTTONS and wx.Platform != "__WXMAC__":
                    b.SetBackgroundColour(wx.Colour(*MAIN))
                    b.SetForegroundColour(wx.Colour(*MAIN_WORDS))
        # (each system's own order: the default, first in `buttons`, leftmost on Windows and rightmost on GTK and macOS, as their own
        # dialogs place it; Tab follows the order drawn)
        order = made if wx.Platform == "__WXMSW__" else list(reversed(made))
        for i, b in enumerate(order):
            row.Add(b, 0, wx.LEFT, 8)
            if i:
                # (Tab follows the order drawn, not the order made)
                b.MoveAfterInTabOrder(order[i - 1])
        box.Add(row, 0, wx.EXPAND | wx.ALL, 20)
        self.panel.SetSizer(box)
        box.SetMinSize((WIDTH + 40, -1))
        self.panel.Layout()
        before = self.GetRect() if self.IsShown() else None
        self._fit(box)
        if before:
            self._keep_centre(before)
        self._main = first
        if first is not None:
            first.SetDefault()
            first.SetFocus()
        if not self.IsShown():
            self.CentreOnScreen()
            self.Show()
            self.Raise()
