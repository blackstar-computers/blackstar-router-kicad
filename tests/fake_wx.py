"""A stand-in for wxPython where none is installed (the checks' environment): enough of it for app.py to import and for its Window
to be made and drawn, each control a plain object that keeps what was set on it. Not a toolkit: nothing is laid out or painted;
window_pictures.py draws the real window on the Windows runner.
"""

from __future__ import annotations

import importlib.util
import sys
import types


class _Font:
    def __init__(self):
        self.size = 10

    def GetPointSize(self):
        return self.size

    def SetPointSize(self, size):
        self.size = size

    def SetWeight(self, _weight):
        pass


def _shown(label: str) -> str:
    """What wx shows of a label given with mnemonics: a lone "&" marks the next letter and is not shown, "&&" shows one."""
    return label.replace("&&", "\0").replace("&", "").replace("\0", "&")


class _Colour:
    def __init__(self, r=0, g=0, b=0, a=255):
        self.rgb = (r, g, b)

    def Red(self):
        return self.rgb[0]

    def Green(self):
        return self.rgb[1]

    def Blue(self):
        return self.rgb[2]


class _Window:
    """A control: its parent's child until destroyed, with the words, value and font set on it."""

    def __init__(self, parent=None, *_args, label="", **_kwargs):
        self.parent, self.children, self.label, self.value, self.pulses = parent, [], _shown(label), 0, 0
        self.shown, self.destroyed, self.sizer, self.font = False, False, None, _Font()
        if parent is not None:
            parent.children.append(self)

    def DestroyChildren(self):
        for child in self.children:
            child.destroyed = True
        self.children = []

    def Destroy(self):
        self.destroyed = True

    def GetFont(self):
        return self.font

    def SetFont(self, font):
        self.font = font

    def SetLabelText(self, words):
        self.label = words

    def SetLabel(self, words):
        self.label = _shown(words)

    def SetValue(self, value):
        self.value = value

    def GetValue(self):
        return self.value

    def Pulse(self):
        self.pulses += 1

    def IsShown(self):
        return self.shown

    def Show(self, show=True):
        self.shown = show

    def SetSizer(self, sizer):
        self.sizer = sizer

    def SetFocus(self):
        _Window.focused = self

    def GetSizer(self):
        return self.sizer

    def GetBestSize(self):
        # (a line's height per line of its words)
        return types.SimpleNamespace(width=8 * len(self.label), height=19 * (self.label.count("\n") + 1))

    def GetLabel(self):
        return self.label

    def GetTextExtent(self, words):
        return (8 * len(words), 19)

    def SetMinSize(self, size):
        self.min_size = size

    def GetMinSize(self):
        return types.SimpleNamespace(width=getattr(self, "min_size", (-1, -1))[0], height=getattr(self, "min_size", (-1, -1))[1])

    def GetBackgroundColour(self):
        return _Colour(240, 240, 240)

    def GetSize(self):
        return types.SimpleNamespace(width=956, height=700)

    def GetClientSize(self):
        return types.SimpleNamespace(width=956, height=672)

    def __getattr__(self, name):
        # (whatever else a control is asked to do, by wx's capitalised names: Bind, Wrap, Layout, SetDefault, SetFocus, …; any
        # other name is missing, so a misspelt attribute of the window itself still raises)
        if not name[:1].isupper():
            raise AttributeError(name)
        return lambda *a, **k: None


class _Radio(_Window):
    """One option of a choice: it keeps what its pick calls, and `pick()` is a person's press on it (the toolkit clears the
    group's others)."""

    def Bind(self, _event, handler):
        self.handler = handler

    def pick(self):
        for other in self.parent.children:
            if isinstance(other, _Radio):
                other.value = other is self
        self.handler(None)


class _Choice(_Window):
    """A drop-down: `pick(n)` is a person's pick of its nth option."""

    def __init__(self, parent=None, choices=(), **kwargs):
        super().__init__(parent, **kwargs)
        self.choices, self.at, self.handlers = list(choices), 0, {}

    def SetSelection(self, n):
        self.at = n

    def GetSelection(self):
        return self.at

    def Bind(self, event, handler):
        self.handlers[event] = handler

    def pick(self, n):
        self.at = n
        self.handlers["EVT_CHOICE"](None)


class _Dialog(_Window):
    """A dialog: `answers` holds what a person types in each, in turn, or None for Cancel."""

    answers: list = []

    def ShowModal(self):
        answer = _Dialog.answers.pop(0)
        if answer is not None:
            self.field.value = answer
        return 0 if answer is not None else 1

    def CreateStdDialogButtonSizer(self, _flags):
        return _Sizer()


class _Timer:
    def __init__(self, *_args):
        self.running = False

    def Start(self, *_args):
        self.running = True

    def Stop(self):
        self.running = False


class _Sizer:
    # (what a window's lines ask for in all, as the test says)
    asks = 700

    def GetMinSize(self):
        return (916, 540)

    def CalcMin(self):
        return types.SimpleNamespace(width=956, height=_Sizer.asks)

    def __getattr__(self, _name):
        return lambda *a, **k: None


class _Display:
    """The one screen: 1440 by 800 clear of the menu bar and the dock."""

    def __init__(self, _index=0):
        pass

    @staticmethod
    def GetFromWindow(_window):
        return 0

    def GetClientArea(self):
        return types.SimpleNamespace(x=0, y=0, width=1440, height=800)


def install() -> None:
    """Puts the stand-in in sys.modules as wx and wx.adv, unless a real wxPython is installed."""
    if "wx" in sys.modules or importlib.util.find_spec("wx") is not None:
        return
    wx = types.ModuleType("wx")
    wx.Frame = wx.Panel = wx.StaticText = wx.Gauge = wx.Button = wx.ScrolledWindow = _Window
    wx.RadioButton = _Radio
    wx.Dialog, wx.TextCtrl, wx.Choice = _Dialog, _Window, _Choice
    wx.Timer, wx.BoxSizer, wx.FlexGridSizer = _Timer, lambda *a, **k: _Sizer(), lambda *a, **k: _Sizer()
    wx.CallAfter = lambda fn, *a, **k: fn(*a, **k)
    wx.Colour = _Colour
    wx.SystemSettings = types.SimpleNamespace(GetColour=lambda *_a: _Colour(), GetMetric=lambda *_a: 15)
    wx.Display = _Display
    wx.Platform = "__WXGTK__"
    for name in ("CANCEL", "DEFAULT_DIALOG_STYLE", "OK", "ALIGN_CENTER_VERTICAL", "ALIGN_RIGHT", "ST_NO_AUTORESIZE", "SYS_COLOUR_WINDOWTEXT", "SYS_VSCROLL_X", "EVT_PAINT", "EVT_SIZE",
                 "ALL", "DEFAULT_FRAME_STYLE", "EXPAND", "FONTWEIGHT_BOLD", "HORIZONTAL", "ID_OK", "LEFT", "MAXIMIZE_BOX",
                 "ALWAYS_SHOW_SB", "RB_GROUP", "RESIZE_BORDER", "RIGHT", "STAY_ON_TOP", "TOP", "VERTICAL", "VSCROLL", "EVT_BUTTON", "EVT_MOUSEWHEEL", "EVT_CHOICE", "EVT_CLOSE", "EVT_RADIOBUTTON",
                 "EVT_TIMER", "EVT_WINDOW_DESTROY"):
        # (an event by its own name, so a control's handlers are told apart; every other constant is a number)
        setattr(wx, name, name if name.startswith("EVT_") else 0)
    wx.adv = types.ModuleType("wx.adv")
    wx.adv.HyperlinkCtrl = _Window
    wx.adv.EVT_HYPERLINK = "EVT_HYPERLINK"
    sys.modules["wx"] = wx
    sys.modules["wx.adv"] = wx.adv
