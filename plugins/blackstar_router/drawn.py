"""The window's drawn parts, the ones no stock control gives: the mark beside a heading, a card (a rounded ground that groups
what belongs together), and the board's drawing (preview.Picture) with the routes that stay. Their colours are worked out from
the system's own, so they follow its light and dark themes as the stock controls round them do; the board is drawn on KiCad's
own dark ground in its own layer colours in both, as the editor behind the window draws it.
"""

from __future__ import annotations

import os
from typing import Callable

import wx

ICONS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "icons")
RADIUS = 8
# The board's drawing: KiCad's default colours for its ground, its copper layers, the board's edge, a pad and a via.
GROUND = (0, 16, 35)
LAYERS = {
    "F.Cu": (200, 52, 52), "In1.Cu": (127, 200, 127), "In2.Cu": (206, 125, 44), "In3.Cu": (79, 203, 203),
    "In4.Cu": (219, 98, 139), "In5.Cu": (167, 165, 198), "In6.Cu": (40, 204, 217), "B.Cu": (77, 127, 196),
}
OTHER_LAYER = (160, 160, 160)
EDGE = (208, 210, 205)
PAD = (104, 110, 120)
VIA = (227, 183, 46)
# A track that is not the point of the drawing (the board's own in a result, where the router's are; every one where they are
# about to be removed): this grey, at this strength.
QUIET = (150, 156, 166)


def mix(a, b, t: float):
    """The colour a share `t` of the way from `a` to `b`."""
    return wx.Colour(*(round(x + (y - x) * t) for x, y in zip((a.Red(), a.Green(), a.Blue()), (b.Red(), b.Green(), b.Blue()))))


def is_dark(window) -> bool:
    c = window.GetBackgroundColour()
    return (c.Red() * 299 + c.Green() * 587 + c.Blue() * 114) / 1000 < 128


class Palette:
    """The colours of the drawn parts on a window: its own ground and text, a card's ground and hairline, a quieter text for
    what labels something beside it, and a warning's."""

    def __init__(self, window):
        dark = is_dark(window)
        white, black = wx.Colour(255, 255, 255), wx.Colour(0, 0, 0)
        self.ground = window.GetBackgroundColour()
        self.text = wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOWTEXT)
        self.card = mix(self.ground, white, 0.07) if dark else mix(self.ground, white, 0.78)
        self.line = mix(self.ground, white if dark else black, 0.16 if dark else 0.14)
        self.quiet = mix(self.text, self.card, 0.38)
        self.warn = wx.Colour(255, 202, 22) if dark else wx.Colour(173, 91, 0)


class Mark(wx.Panel):
    """Blackstar's mark, as the toolbar button draws it, beside a window's heading."""

    SIZE = 28

    def __init__(self, parent):
        super().__init__(parent, size=(self.SIZE, self.SIZE))
        self.SetMinSize((self.SIZE, self.SIZE))
        self.Bind(wx.EVT_PAINT, self._paint)

    def _paint(self, _event):
        dc = wx.PaintDC(self)
        # (the toolbar's icon for this theme, its largest, drawn down to size: sharp on a dense screen too)
        path = os.path.join(ICONS, f"route-{'dark' if is_dark(self) else 'light'}-64.png")
        if not os.path.isfile(path):
            return
        gc = wx.GraphicsContext.Create(dc)
        gc.SetInterpolationQuality(wx.INTERPOLATION_BEST)
        gc.DrawBitmap(wx.Bitmap(path, wx.BITMAP_TYPE_PNG), 0, 0, self.SIZE, self.SIZE)


class Card(wx.Panel):
    """A rounded ground with a hairline, for what belongs together. Its controls are its children and take its colour."""

    def __init__(self, parent):
        super().__init__(parent)
        p = Palette(parent)
        self.outside, self.fill, self.line = p.ground, p.card, p.line
        self.SetBackgroundColour(p.card)
        self.Bind(wx.EVT_PAINT, self._paint)
        self.Bind(wx.EVT_SIZE, self._sized)

    def _sized(self, event):
        self.Refresh()
        event.Skip()

    def _paint(self, _event):
        dc = wx.PaintDC(self)
        w, h = self.GetClientSize()
        # (its corners in the window's colour, then the card over them)
        dc.SetBackground(wx.Brush(self.outside))
        dc.Clear()
        gc = wx.GraphicsContext.Create(dc)
        gc.SetBrush(wx.Brush(self.fill))
        gc.SetPen(wx.Pen(self.line, 1))
        gc.DrawRoundedRectangle(0.5, 0.5, w - 1, h - 1, RADIUS)


class StackPicture(wx.Panel):
    """The board's stackup (stackup.Stackup) as a cut through it: copper in its layers' colours, a plane drawn whole and a layer
    of tracks in pieces, each layer named beside it and, half a line lower, the dielectric under it with its thickness and
    permittivity."""

    BAR, COPPER, STEP = 120, 5, 19

    def __init__(self, parent, stack, width: int):
        self.stack = stack
        # (a board of many layers in shorter steps)
        self.step = self.STEP if len(stack.copper) <= 6 else 15
        size = (width, self.step * len(stack.copper))
        super().__init__(parent, size=size)
        self.SetMinSize(size)
        self.SetBackgroundColour(parent.GetBackgroundColour())
        self.Bind(wx.EVT_PAINT, self._paint)

    def _paint(self, _event):
        dc = wx.PaintDC(self)
        dc.SetBackground(wx.Brush(self.GetBackgroundColour()))
        dc.Clear()
        gc = wx.GraphicsContext.Create(dc)
        p = Palette(self)
        font = self.GetFont()
        font.SetPointSize(max(7, font.GetPointSize() - 1))
        gc.SetPen(wx.TRANSPARENT_PEN)
        filling = mix(self.GetBackgroundColour(), wx.Colour(196, 160, 84), 0.32)
        last, top = len(self.stack.copper) - 1, (self.step - self.COPPER) / 2
        for i, copper in enumerate(self.stack.copper):
            y = i * self.step
            if i < last:
                h, er = self.stack.between[i]
                gc.SetBrush(wx.Brush(filling))
                gc.DrawRectangle(0, y + top + self.COPPER, self.BAR, self.step - self.COPPER)
                said = f"{h:.3f}".rstrip("0").rstrip(".") + f" mm, εr {er:.2f}".rstrip("0").rstrip(".")
                self._say(gc, font, p.quiet, said, self.BAR + 112, y + self.step / 2, self.step)
            gc.SetBrush(wx.Brush(wx.Colour(*LAYERS.get(copper.name, OTHER_LAYER))))
            plane = copper.plane and 0 < i < last
            for x, long in ((0, self.BAR),) if plane else ((6, 14), (36, 14), (54, 14), (92, 22)):
                gc.DrawRectangle(x, y + top, long, self.COPPER)
            self._say(gc, font, self.GetForegroundColour(), copper.name, self.BAR + 14, y, self.step)
            if plane:
                self._say(gc, font, p.quiet, "plane", self.BAR + 66, y, self.step)

    @staticmethod
    def _say(gc, font, colour, words: str, x: float, y: float, height: float):
        gc.SetFont(font, colour)
        _, h = gc.GetTextExtent(words)
        gc.DrawText(words, x, y + (height - h) / 2)


class BoardPicture(wx.Panel):
    """The board's drawing. `mode()` says how its own tracks and vias are drawn now: "keep" (in their layers' colours: they
    stay), "afresh" (quiet: they are about to be removed), or "result" (quiet, under the router's own in colour)."""

    def __init__(self, parent, picture, mode: Callable[[], str], size: tuple):
        super().__init__(parent, size=size)
        self.SetMinSize(size)
        self.picture, self.mode = picture, mode
        self.outside = Palette(parent).ground
        self.Bind(wx.EVT_PAINT, self._paint)

    def _paint(self, _event):
        dc = wx.PaintDC(self)
        w, h = self.GetClientSize()
        dc.SetBackground(wx.Brush(self.outside))
        dc.Clear()
        gc = wx.GraphicsContext.Create(dc)
        gc.SetAntialiasMode(wx.ANTIALIAS_DEFAULT)
        gc.SetPen(wx.TRANSPARENT_PEN)
        gc.SetBrush(wx.Brush(wx.Colour(*GROUND)))
        gc.DrawRoundedRectangle(0, 0, w, h, RADIUS - 2)
        pic = self.picture
        x0, y0, x1, y1 = pic.bounds
        margin = 12
        scale = min((w - 2 * margin) / (x1 - x0), (h - 2 * margin) / (y1 - y0))
        ox, oy = (w - (x1 - x0) * scale) / 2 - x0 * scale, (h - (y1 - y0) * scale) / 2 - y0 * scale

        def at(x: float, y: float) -> tuple:
            return (ox + x * scale, oy + y * scale)

        def stroke(lines: list, colour: tuple, width: float, alpha: int = 255):
            path = gc.CreatePath()
            for pts in lines:
                path.MoveToPoint(*at(*pts[0]))
                for p in pts[1:]:
                    path.AddLineToPoint(*at(*p))
            gc.SetPen(gc.CreatePen(wx.GraphicsPenInfo(wx.Colour(*colour, alpha)).Width(width).Cap(wx.CAP_ROUND).Join(wx.JOIN_ROUND)))
            gc.StrokePath(path)

        # the pads, under everything
        gc.SetPen(wx.TRANSPARENT_PEN)
        gc.SetBrush(wx.Brush(wx.Colour(*PAD)))
        for x, y, pw, ph, round_pad in pic.pads:
            px, py = at(x - pw / 2, y - ph / 2)
            dw, dh = max(1.0, pw * scale), max(1.0, ph * scale)
            if round_pad:
                gc.DrawEllipse(px, py, dw, dh)
            else:
                gc.DrawRectangle(px, py, dw, dh)
        mode = self.mode()
        own_quiet = mode in ("afresh", "result")
        # (one path a layer and width, back layer first, so the front's copper lies over the rest as in the editor)
        for group, quiet in ((pic.tracks, own_quiet), (pic.laid, False)):
            by: dict = {}
            for layer, width, pts in group:
                by.setdefault((layer, round(width, 2)), []).append(pts)
            order = sorted(by, key=lambda k: (k[0] != "B.Cu", k[0] == "F.Cu", k[0]))
            for layer, width in order:
                colour = QUIET if quiet else LAYERS.get(layer, OTHER_LAYER)
                stroke(by[(layer, width)], colour, max(1.0, width * scale), 90 if quiet and mode == "afresh" else 150 if quiet else 255)
        for vias, quiet in ((pic.vias, own_quiet), (pic.laid_vias, False)):
            gc.SetPen(wx.TRANSPARENT_PEN)
            for x, y, d in vias:
                r = max(1.5, d * scale / 2)
                cx, cy = at(x, y)
                gc.SetBrush(wx.Brush(wx.Colour(*(QUIET if quiet else VIA), 110 if quiet else 255)))
                gc.DrawEllipse(cx - r, cy - r, 2 * r, 2 * r)
                if r >= 2.5:
                    gc.SetBrush(wx.Brush(wx.Colour(*GROUND)))
                    gc.DrawEllipse(cx - r / 2, cy - r / 2, r, r)
        if pic.outline:
            stroke(pic.outline, EDGE, 1.2)
