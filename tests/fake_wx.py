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

    def Pulse(self):
        self.pulses += 1

    def IsShown(self):
        return self.shown

    def Show(self, show=True):
        self.shown = show

    def SetSizer(self, sizer):
        self.sizer = sizer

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
        return None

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


class _Timer:
    def __init__(self, *_args):
        self.running = False

    def Start(self, *_args):
        self.running = True

    def Stop(self):
        self.running = False


class _Sizer:
    def __getattr__(self, _name):
        return lambda *a, **k: None


def install() -> None:
    """Puts the stand-in in sys.modules as wx and wx.adv, unless a real wxPython is installed."""
    if "wx" in sys.modules or importlib.util.find_spec("wx") is not None:
        return
    wx = types.ModuleType("wx")
    wx.Frame = wx.Panel = wx.StaticText = wx.Gauge = wx.Button = _Window
    wx.RadioButton = _Radio
    wx.Timer, wx.BoxSizer = _Timer, lambda *a, **k: _Sizer()
    wx.CallAfter = lambda fn, *a, **k: fn(*a, **k)
    wx.Platform = "__WXGTK__"
    for name in ("ALL", "DEFAULT_FRAME_STYLE", "EXPAND", "FONTWEIGHT_BOLD", "HORIZONTAL", "ID_OK", "LEFT", "MAXIMIZE_BOX",
                 "RB_GROUP", "RESIZE_BORDER", "RIGHT", "STAY_ON_TOP", "TOP", "VERTICAL", "EVT_BUTTON", "EVT_CLOSE", "EVT_RADIOBUTTON",
                 "EVT_TIMER", "EVT_WINDOW_DESTROY"):
        setattr(wx, name, 0)
    wx.adv = types.ModuleType("wx.adv")
    wx.adv.HyperlinkCtrl = _Window
    sys.modules["wx"] = wx
    sys.modules["wx.adv"] = wx.adv
