"""The plugin's one window: a heading, a few lines, a bar and buttons, drawn one state at a time. A state drawn again with only its
words or its bar's value changed is set in place, so a poll never rebuilds or flickers it. The only module that draws; app.py
and the steps of a run say what to show. One state, the notice of a board with tracks of its own, also asks a choice among its
lines: one of a few options, picked before the button is pressed.
"""

from __future__ import annotations

from typing import Callable, Optional

import wx
import wx.adv

from . import words

TITLE = "Blackstar Router"
WIDTH = 520
# How often a bar with nothing to measure moves (milliseconds).
PULSE_MS = 80
# What a button does that its label can't say, on hovering it.
# (no price and no count of boards here or anywhere the package carries: what a key gives is the service's to say, and says)
TIPS = {"Use a key…": "Paste a key from your account on router.blackstar.inc. Boards you send then go under your account."}


def _kind(line) -> str:
    """What a line of a state is: "plain" (str), "small" (("small", str), a quieter one), or "choice" (("choice", [(words,
    value), …], the value picked as it opens, what to call with each pick))."""
    return line[0] if isinstance(line, tuple) else "plain"


def _keyed(line) -> tuple:
    """A line as the drawn state keeps it: its kind and its words. A choice is kept with the option it opens on and with what
    it tells: the same options asked by another caller, or opening on another pick, are another state, built afresh, so a
    window never keeps the options of a question that is over."""
    if _kind(line) == "choice":
        return ("choice", (tuple(line[1]), line[2], line[3]))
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
        self._lines: list = []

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

    def ask(self, message: str, title: str) -> Optional[str]:
        """A line of text asked for in a dialog over the window: what was typed, trimmed, or None where it was cancelled."""
        dialog = wx.TextEntryDialog(self, message, title, "")
        try:
            return dialog.GetValue().strip() if dialog.ShowModal() == wx.ID_OK else None
        finally:
            dialog.Destroy()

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
                label.SetLabelText(words.body(line[1] if isinstance(line, tuple) else line))
                label.Wrap(WIDTH)
                _measure(label)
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

    def _build(self, heading: str, lines: list, buttons: list, gauge: Optional[float], value: Optional[int], link: Optional[tuple]):
        """Builds one state's controls afresh; show() decides when."""
        self._lines = []
        self._pulse.Stop()
        self._gauge = None
        self._bar = None
        self.panel.DestroyChildren()
        box = wx.BoxSizer(wx.VERTICAL)
        # (a word longer than a heading's line, a long board name, is cut in its middle: wx's wrap loses what follows one, measured
        # with a 61-character file name. The body's lines say the whole name)
        h = wx.StaticText(self.panel, label="")
        font = h.GetFont()
        font.SetPointSize(font.GetPointSize() + 3)
        font.SetWeight(wx.FONTWEIGHT_BOLD)
        h.SetFont(font)
        # (the words set after the font, so the heading is measured in it: set before, GTK sometimes kept the plain font's width
        # and cut the heading's last letter, seen once in the dark theme)
        h.SetLabelText(words.heading(heading))
        h.Wrap(WIDTH)
        _measure(h)
        box.Add(h, 0, wx.LEFT | wx.RIGHT | wx.TOP, 20)

        def add(widget, top: int):
            # (every line at the same left edge: a sizer's border is one number for all its sides, so the gap above is a spacer)
            box.AddSpacer(top)
            box.Add(widget, 0, wx.LEFT | wx.RIGHT, 20)

        for line in lines:
            if _kind(line) == "choice":
                # (one of these at a time, the first of the group marked so: the toolkit then clears the others at a pick. A state
                # with a choice is never set in place: its lines are not all words, so _same_shape says no)
                _, options, picked, on_pick = line
                for i, (label, value) in enumerate(options):
                    r = wx.RadioButton(self.panel, label="", style=wx.RB_GROUP if i == 0 else 0)
                    r.SetLabelText(label)
                    r.SetValue(value == picked)
                    r.Bind(wx.EVT_RADIOBUTTON, lambda _e, v=value, tell=on_pick: tell(v))
                    add(r, 14 if i == 0 else 6)
                continue
            small = _kind(line) == "small"
            # (the words as written, "&" included: a label given to the constructor or SetLabel takes "&" for a mnemonic)
            t = wx.StaticText(self.panel, label="")
            if small:
                # (quieter by size alone, in the text's own colour: the system's grey is the colour of a switched-off control, and the
                # agreement line, which binds the person, is one of these)
                f = t.GetFont()
                f.SetPointSize(max(7, f.GetPointSize() - 1))
                t.SetFont(f)
            t.SetLabelText(words.body(line[1] if small else line))
            t.Wrap(WIDTH)
            _measure(t)
            self._lines.append(t)
            add(t, 8 if small else 16)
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
        box.Fit(self)
        if first is not None:
            first.SetDefault()
            first.SetFocus()
        if not self.IsShown():
            self.CentreOnScreen()
            self.Show()
            self.Raise()
