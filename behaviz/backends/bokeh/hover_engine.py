from __future__ import annotations

from typing import Any

from bokeh.models import CustomJSHover, HoverTool

from behaviz.backends.hover import DIGITS, HoverEngine

_TEXT = "_hv_text"
# Field values are HTML-escaped by bokeh; pre keeps the "\n" between rows.
_TOOLTIP = '<div style="white-space: pre; font-size: 11px">@{%s}</div>' % _TEXT

# Same rule as hover.fmt_value, for values only known in the browser (image pixels, cursor).
_FMT_JS_CODE = f"""
    const v = Number(value);
    if (!Number.isFinite(v)) return String(v);
    if (Number.isInteger(v) && Math.abs(v) < 1e16) return String(v);
    const a = Math.abs(v);
    const d = a >= 1 ? Math.max({DIGITS}, Math.floor(Math.log10(a)) + 1) : {DIGITS};
    return String(Number(v.toPrecision(d)));
"""


class BokehHoverEngine(HoverEngine):
    """One ``HoverTool`` per axes and call, reading a precomputed text column.

    Tooltips never read the glyph's geometry columns (``top``, ``y0``, bilog-transformed
    values…): the text was formatted from the data in Python and stored as ``_hv_text``.
    """

    def attach(self, target, candidates: list, texts: list[list[str]], labels: tuple[str, str]) -> None:
        snap, follow = [], []
        for c, t in zip(candidates, texts):
            if c.kind == "image":
                self._image(target, c.renderers, labels)
                continue
            if c.kind == "pie":  # one renderer (one row) per wedge
                for r, text in zip(c.renderers, t):
                    r.data_source.data = {**r.data_source.data, _TEXT: [text]}
                follow += c.renderers
                continue
            for r in c.renderers:
                ds = r.data_source
                n = len(next(iter(ds.data.values()))) if ds.data else 0
                if n != len(t):
                    raise RuntimeError(f"hover: {c.kind} glyph has {n} rows but {len(t)} tooltip texts.")
                ds.data = {**ds.data, _TEXT: t}
            snap += c.renderers
        for renderers, policy in ((snap, "snap_to_data"), (follow, "follow_mouse")):
            if renderers:
                target.add_tools(HoverTool(renderers=renderers, tooltips=_TOOLTIP, mode="mouse", point_policy=policy))

    @staticmethod
    def _image(target: Any, renderers: list, labels: tuple[str, str]) -> None:
        xl, yl = labels
        for r in renderers:
            g, (h, w) = r.glyph, r.data_source.data["image"][0].shape
            # cursor -> centre of the pixel under it, so x/y name the cell, not the mouse position
            snap = "value = lo + (Math.min(Math.max(Math.floor((value - lo) / size * n), 0), n - 1) + 0.5) * size / n;"
            fx = CustomJSHover(args=dict(lo=g.x, size=g.dw, n=w), code=snap + _FMT_JS_CODE)
            fy = CustomJSHover(args=dict(lo=g.y, size=g.dh, n=h), code=snap + _FMT_JS_CODE)
            fv = CustomJSHover(code=_FMT_JS_CODE)  # a model belongs to one document: one per tool
            target.add_tools(
                HoverTool(
                    renderers=[r],
                    tooltips=[(xl, "$x{custom}"), (yl, "$y{custom}"), ("value", "@image{custom}")],
                    formatters={"$x": fx, "$y": fy, "@image": fv},
                    point_policy="follow_mouse",
                )
            )
