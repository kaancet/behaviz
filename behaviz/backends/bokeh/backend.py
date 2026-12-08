from __future__ import annotations

import numpy as np
from typing import Any
from weakref import WeakKeyDictionary, WeakSet

from bokeh.plotting import figure
from bokeh.models import (
    GlyphRenderer,
    LogAxis,
    LinearAxis,
    LogScale,
    LinearScale,
    LogTicker,
    BasicTicker,
    LogTickFormatter,
    BasicTickFormatter,
    Range1d,
    DataRange1d,
    FixedTicker,
    NumeralTickFormatter,
    PrintfTickFormatter,
    Label,
    Legend,
    LegendItem,
)

from behaviz.backends.renderer import Renderer
from behaviz.backends.bokeh.overrider import BokehOverrider, _to_bokeh_dash
from behaviz.backends.bokeh.hover_engine import BokehHoverEngine
from behaviz.backends.hover import cell_centres, pop_hover_kwargs, register as register_hover
from behaviz.spec.plot_spec import PlotSpec
from behaviz.spec.figure_spec import LegendPosition
from behaviz.core.plot_registry import get_plot
from behaviz.core.scales import log_decade_ticks
from behaviz.core.context import get_axes_spec
from behaviz.backends.bokeh.bilog_scale import sync_bilog_data, apply_bilog_axes, BILOG_TAG

# Names the auto range and tickers set by the decade snap, so a later call can undo it.
_LOG_SNAP = "behaviz-log-snap"
_IMAGE_BACKWARDS = "behaviz-image-backwards-"


def _scale_type(scale: str) -> str:
    """Return the Bokeh scale string for an AxisSpec ``scale`` string."""
    return "log" if scale == "log" else "linear"


def _detach_document(obj: Any) -> None:
    """Release ``obj`` from the Document a save attached it to.

    ``bokeh.io.save`` binds the whole model tree to a Document, and a model may
    belong to only one. Without this, saving a figure makes it unshowable
    ("Models must be owned by only a single document") — so ``save(...)`` plus a
    later ``show`` (or a second save) would blow up.
    """
    doc = getattr(obj, "document", None)
    if doc is not None:
        doc.remove_root(obj)


def _iter_figures(obj: Any):
    """Yield every bokeh ``figure`` in ``obj`` — itself, or the leaves of a layout."""
    children = getattr(obj, "children", None)
    if children is None:
        yield obj
        return
    for child in children:
        # GridPlot children are (figure, row, col, rowspan, colspan) tuples;
        # column/row children are plain models.
        yield from _iter_figures(child[0] if isinstance(child, tuple) else child)


# Figures seen per Range model. Linked figures share the Range object itself, and
# bokeh offers no way to get from a range back to its figures.
_RANGE_FIGS: WeakKeyDictionary = WeakKeyDictionary()

# Glyph properties that place data along each axis.
_POSITION_PROPS = {
    "x": ("x", "xs", "x0", "x1", "x2", "left", "right"),
    "y": ("y", "ys", "y0", "y1", "y2", "top", "bottom"),
}


def _glyph_positions(renderer, dim: str) -> list:
    """Finite coordinates ``renderer`` occupies along ``dim``."""
    glyph = getattr(renderer, "glyph", None)
    if glyph is None or type(glyph).__name__ == "Text":
        return []
    if type(glyph).__name__ == "HexTile":  # axial q/r only: treat as occupying everything
        return [np.array([np.inf])]
    data = renderer.data_source.data

    def values(prop):
        v = getattr(glyph, prop, None)
        if isinstance(v, dict):
            v = v.get("field", v.get("value"))
        else:
            v = getattr(v, "field", getattr(v, "value", v))
        if isinstance(v, str):
            v = data.get(v)
        if v is None:
            return np.array([])
        if prop in ("xs", "ys"):
            v = np.concatenate([np.ravel(part) for part in v])
        arr = np.atleast_1d(np.asarray(v, dtype=float))
        return arr[np.isfinite(arr)]

    found = [values(p) for p in _POSITION_PROPS[dim]]
    size = "dw" if dim == "x" else "dh"
    if getattr(glyph, size, None) is not None:  # image: far edge
        found.append(values(dim) + values(size))
    return [a for a in found if a.size]


def _style_rc(style) -> dict:
    """Resolve a FigureSpec.style (rcParams dict or named mpl style) to rcParams."""
    if isinstance(style, dict):
        return style
    if isinstance(style, str):
        import matplotlib as mpl

        return dict(mpl.style.library.get(style, {}))
    return {}


def _style_colors(style) -> tuple:
    """Background and foreground colours a preset implies, for bokeh figures.

    Bokeh has no rcParams, so the background (`axes/figure.facecolor`) and text
    (`text.color`/`axes.labelcolor`) of a matplotlib preset are mapped onto the
    figure explicitly — this is what makes the dark presets render dark."""
    rc = _style_rc(style)
    bg = rc.get("axes.facecolor") or rc.get("figure.facecolor")
    fg = rc.get("text.color") or rc.get("axes.labelcolor")
    return bg, fg


class BokehTwin:
    """A figure seen through a second axis: glyphs drawn on it use that axis' range."""

    def __init__(self, fig, dim: str):
        self.fig, self.dim = fig, dim
        self.range_name = f"twin{len(getattr(fig, f'extra_{dim}_ranges'))}"
        rng = DataRange1d()
        # without its own scale, the new range would follow a log main axis
        for kind, model in (("ranges", rng), ("scales", LinearScale())):
            prop = f"extra_{dim}_{kind}"
            setattr(fig, prop, {**getattr(fig, prop), self.range_name: model})
        setattr(self, f"{dim}_range", rng)
        setattr(self, f"{dim}_scale", LinearScale())
        self.axis = LinearAxis(**{f"{dim}_range_name": self.range_name})
        fig.add_layout(self.axis, "right" if dim == "y" else "above")

    @property
    def renderers(self) -> list:
        return list(getattr(self, f"{self.dim}_range").renderers)

    def __getattr__(self, attr):  # everything else is the figure's
        value = getattr(self.fig, attr)
        if not callable(value):
            return value

        def call(*args, **kwargs):
            out = value(*args, **kwargs)
            if isinstance(out, GlyphRenderer):
                setattr(out, f"{self.dim}_range_name", self.range_name)
                rng = getattr(self, f"{self.dim}_range")
                rng.renderers = [*rng.renderers, out]
            return out

        return call


def _axis_of(fig, dim: str):
    """``fig``'s own ``dim`` axis. ``fig.xaxis[0]`` is the top twin axis once there is one."""
    if isinstance(fig, BokehTwin) and fig.dim == dim:
        return fig.axis
    return next(a for a in getattr(fig, f"{dim}axis") if getattr(a, f"{dim}_range_name") == "default")


class BokehRenderer(Renderer):
    name = "bokeh"

    def __init__(self):
        self._ovr = BokehOverrider()
        self.hover_engine = BokehHoverEngine()

    def _call(self, fig, method: str, *args, **kwargs):
        """Route kwargs, call fig.<method>, apply post-hoc glyph property update."""
        pop_hover_kwargs(kwargs)  # hover is handled by the plot methods; never reaches Bokeh

        native_method = get_plot(method, "bokeh")
        call_kw, post_kw = self._ovr.route(method, kwargs)
        result = getattr(fig, native_method)(*args, **call_kw)
        self._ovr.apply_post(result, post_kw)
        return result

    def make_figure(self, spec: PlotSpec) -> tuple[Any, Any]:
        w_px, h_px = self._figsize_to_px(spec.figure.figsize)

        x_axis_type = _scale_type(spec.x.scale)
        y_axis_type = _scale_type(spec.y.scale)

        fig = figure(
            width=w_px,
            height=h_px,
            x_axis_type=x_axis_type,
            y_axis_type=y_axis_type,
            title=spec.title or "",
        )
        if not spec.x.grid:
            fig.xgrid.grid_line_color = None
        else:
            fig.xgrid.grid_line_color = spec.x.grid_color
            fig.xgrid.grid_line_alpha = spec.x.grid_alpha

        if not spec.y.grid:
            fig.ygrid.grid_line_color = None
        else:
            fig.ygrid.grid_line_color = spec.y.grid_color
            fig.ygrid.grid_line_alpha = spec.y.grid_alpha

        if spec.x.grid_minor:
            fig.xgrid.minor_grid_line_color = spec.x.grid_color
            fig.xgrid.minor_grid_line_alpha = spec.x.grid_alpha

        if spec.y.grid_minor:
            fig.ygrid.minor_grid_line_color = spec.y.grid_color
            fig.ygrid.minor_grid_line_alpha = spec.y.grid_alpha

        # Translate a preset's background/text colours (matplotlib rcParams) onto
        # the bokeh figure so dark presets actually render dark.
        bg, fg = _style_colors(spec.figure.style)
        if bg:
            fig.background_fill_color = bg
            fig.border_fill_color = bg
        if fg:
            fig.title.text_color = fg
            for axis in (fig.xaxis, fig.yaxis):
                axis.axis_label_text_color = fg
                axis.major_label_text_color = fg
                axis.axis_line_color = fg
                axis.major_tick_line_color = fg
                axis.minor_tick_line_color = fg

        return fig, fig

    def get_figure(self, ax: Any) -> Any:
        # ax IS the figure in bokeh
        return ax.fig if isinstance(ax, BokehTwin) else ax

    def twin(self, ax: Any, dim: str):
        if "bilog" in (self.current_scale(ax, "x")[0], self.current_scale(ax, "y")[0]):
            raise NotImplementedError("The bokeh backend does not support twin axes with bilog.")
        return BokehTwin(ax, dim)

    def _sync_autorange(self, fig: Any) -> None:
        """BokehJS autoranges a range over every glyph, whichever range the glyph uses.
        Once twins exist, give each main range only its own glyphs."""
        for dim in ("x", "y"):
            figs = [f for f in self.linked_axes(fig, dim) if not isinstance(f, BokehTwin)]
            rng = getattr(fig, f"{dim}_range")
            if isinstance(rng, DataRange1d) and any(getattr(f, f"extra_{dim}_ranges") for f in figs):
                rng.renderers = [r for f in figs for r in f.renderers if getattr(r, f"{dim}_range_name") == "default"]

    def _apply_twin_spec(self, ax: "BokehTwin", spec: PlotSpec) -> None:
        """Style only the new axis; the shared one belongs to the main plot."""
        asp, shared = (spec.y, spec.x) if ax.dim == "y" else (spec.x, spec.y)
        if asp.scale != "linear":
            raise NotImplementedError("bokeh twin axes are linear only.")
        numeric_ticks = shared.ticks is not None and not all(isinstance(t, str) for t in shared.ticks)
        if shared.lim or shared.invert or numeric_ticks:
            raise NotImplementedError("bokeh: set the shared axis' lim/ticks/invert on the main plot.")
        ax.axis.axis_label = asp.full_label
        ax.axis.axis_label_text_font_size = ax.axis.major_label_text_font_size = f"{asp.fontsize}pt"
        rng = getattr(ax, f"{ax.dim}_range")
        if asp.lim:
            rng.start, rng.end = asp.lim if asp.invert is None else sorted(asp.lim, reverse=asp.invert)
        elif asp.invert is not None:
            rng.flipped = asp.invert
        if asp.ticks is not None:
            text = all(isinstance(t, str) for t in asp.ticks)
            ax.axis.ticker = FixedTicker(ticks=list(range(len(asp.ticks))) if text else list(asp.ticks))
            if text:
                ax.axis.major_label_overrides = dict(enumerate(asp.ticks))
        if asp.tick_fmt:
            ax.axis.formatter = PrintfTickFormatter(format=asp.tick_fmt)
        self._sync_autorange(ax.fig)

    def linked_axes(self, ax: Any, dim: str) -> list:
        rng = getattr(ax, f"{dim}_range")
        figs = _RANGE_FIGS.setdefault(rng, WeakSet())
        figs.add(ax)
        return [f for f in figs if getattr(f, f"{dim}_range") is rng]

    def share_axis(self, ax: Any, other: Any, dim: str) -> None:
        rng = getattr(ax, f"{dim}_range")
        setattr(other, f"{dim}_range", rng)
        _RANGE_FIGS.setdefault(rng, WeakSet()).update((ax, other))

    def current_scale(self, ax: Any, dim: str):
        if isinstance(getattr(ax, f"{dim}_scale"), LogScale):
            return "log", None
        if BILOG_TAG in _axis_of(ax, dim).tags:  # linear scale, transformed data
            spec = get_axes_spec(ax)
            return "bilog", spec and getattr(spec, dim).bilog_c
        return "linear", None

    def _release_log_snap(self, fig: Any, dim: str) -> None:
        """Back to auto range and ticks, so the snap is decided again from all the data."""
        rng = getattr(fig, f"{dim}_range")
        # edited since the snap: it is the user's now
        if rng.name != _LOG_SNAP or {rng.start, rng.end} != set(rng.tags):
            return
        rng.name, rng.flipped = "", rng.start > rng.end
        rng.start = rng.end = float("nan")  # bokeh's "unset"
        for f in self.linked_axes(fig, dim):
            axis = _axis_of(f, dim)
            if axis.ticker.name == _LOG_SNAP:
                log = isinstance(getattr(f, f"{dim}_scale"), LogScale)
                axis.ticker = LogTicker(num_minor_ticks=10) if log else BasicTicker()

    def _snap_log_range(self, fig: Any, dim: str) -> None:
        """Log axis auto-ranged inside one decade: snap to decades so ticks show."""
        rng = getattr(fig, f"{dim}_range")
        # nan != nan: only a range nobody set (not spec.lim, not the user) is ours to snap
        if not isinstance(rng, DataRange1d) or rng.start == rng.start or rng.end == rng.end:
            return
        figs = self.linked_axes(fig, dim)
        # Glyphs sized in data units reach past their positions: leave those to bokeh.
        sizes = ("width", "dw", "radius") if dim == "x" else ("height", "dh", "radius")
        if any(hasattr(getattr(r, "glyph", None), size) for f in figs for r in f.renderers for size in sizes):
            return
        found = [extent for f in figs if (extent := self.position_extent(f, dim))]
        snap = log_decade_ticks(min(lo for lo, _ in found), max(hi for _, hi in found)) if found else None
        if not snap:
            return
        lo, hi, majors, minors = snap
        rng.name, rng.tags = _LOG_SNAP, [lo, hi]
        rng.start, rng.end = (hi, lo) if rng.flipped else (lo, hi)
        for f in figs:
            axis = _axis_of(f, dim)
            if isinstance(axis.ticker, LogTicker):  # not user ticks
                axis.ticker = FixedTicker(ticks=majors, minor_ticks=minors, name=_LOG_SNAP)

    def position_extent(self, ax: Any, dim: str):
        want = ax.range_name if isinstance(ax, BokehTwin) and ax.dim == dim else "default"
        found = [a for r in ax.renderers if getattr(r, f"{dim}_range_name") == want for a in _glyph_positions(r, dim)]
        if not found:
            return None
        pooled = np.concatenate(found)
        return float(pooled.min()), float(pooled.max())

    def refresh_category_ticks(self, ax: Any, dim: str, labels: list) -> None:
        axis = _axis_of(ax, dim)
        auto = dict(axis.major_label_overrides)
        # only labels behaviz derived from the categories, never user tick text
        if auto and auto.items() <= dict(enumerate(labels)).items():
            axis.ticker = FixedTicker(ticks=list(range(len(labels))))
            axis.major_label_overrides = dict(enumerate(labels))

    def make_grid(
        self,
        spec: PlotSpec,
        placements,
        nrows: int,
        ncols: int,
        *,
        width_ratios=None,
        height_ratios=None,
        sharex: bool = False,
        sharey: bool = False,
        wspace=None,
        hspace=None,
        suptitle=None,
    ):
        from bokeh.layouts import column
        from bokeh.models import Div, GridPlot

        total_w, total_h = self._figsize_to_px(spec.figure.figsize)
        # Bokeh sizes each cell, not the grid: split the figure across
        # rows/cols, weighted by the ratios when given.
        w_parts = list(width_ratios) if width_ratios else [1] * ncols
        h_parts = list(height_ratios) if height_ratios else [1] * nrows
        col_w = [max(50, int(total_w * p / sum(w_parts))) for p in w_parts]
        row_h = [max(50, int(total_h * p / sum(h_parts))) for p in h_parts]

        x_axis_type = _scale_type(spec.x.scale)
        y_axis_type = _scale_type(spec.y.scale)

        children, axes = [], {}
        shared_x = shared_y = None
        for p in placements:
            kw: dict = {}
            if sharex and shared_x is not None:
                kw["x_range"] = shared_x
            if sharey and shared_y is not None:
                kw["y_range"] = shared_y
            fig = figure(
                width=sum(col_w[p.col : p.col + p.colspan]),
                height=sum(row_h[p.row : p.row + p.rowspan]),
                x_axis_type=x_axis_type,
                y_axis_type=y_axis_type,
                **kw,
            )
            shared_x = shared_x or fig.x_range
            shared_y = shared_y or fig.y_range
            children.append((fig, p.row, p.col, p.rowspan, p.colspan))
            axes[p.name] = fig

        grid_kw = {}
        if wspace is not None or hspace is not None:
            grid_kw["spacing"] = int(wspace if wspace is not None else hspace)
        grid = GridPlot(children=children, **grid_kw)

        if suptitle:
            return column(Div(text=f"<h2>{suptitle}</h2>"), grid), axes
        return grid, axes

    def save(self, fig, path, **kwargs) -> str:
        # Saving must not consume the figure: detach it from the save Document
        # so it stays showable/re-saveable afterwards.
        try:
            return self._save(fig, path, **kwargs)
        finally:
            _detach_document(fig)

    def _save(self, fig, path, **kwargs) -> str:
        import os

        from behaviz.core.errors import BehavizSaveError

        ext = os.path.splitext(os.fspath(path))[1].lower()

        if ext in (".html", ".htm"):
            from bokeh.io import save as bokeh_save
            from bokeh.resources import CDN

            # A grid/column layout has no `.title` — only a single figure does.
            fig_title = getattr(fig, "title", None)
            title = (fig_title.text if fig_title and fig_title.text else None) or "behaviz"
            # Default to CDN resources so the standalone HTML stays small and we
            # avoid bokeh's "no resources supplied" warning; caller can override.
            kwargs.setdefault("resources", CDN)
            bokeh_save(fig, filename=os.fspath(path), title=title, **kwargs)
            return os.fspath(path)

        if ext == ".png":
            from bokeh.io import export_png

            try:
                export_png(fig, filename=os.fspath(path), **kwargs)
            except (ImportError, RuntimeError) as exc:
                raise BehavizSaveError(
                    "PNG export on the bokeh backend needs the optional export "
                    "dependencies (`pip install selenium pillow` plus a browser "
                    "driver such as geckodriver/chromedriver). Save to .html for "
                    "interactive output that needs no extra dependencies."
                ) from exc
            return os.fspath(path)

        if ext == ".svg":
            from bokeh.io import export_svg

            # output_backend lives on each figure, not on a grid/column layout.
            for f in _iter_figures(fig):
                f.output_backend = "svg"
            try:
                export_svg(fig, filename=os.fspath(path), **kwargs)
            except (ImportError, RuntimeError) as exc:
                raise BehavizSaveError(
                    "SVG export on the bokeh backend needs the optional export "
                    "dependencies (`pip install selenium` plus a browser driver). "
                    "Save to .html for interactive output that needs no extra "
                    "dependencies."
                ) from exc
            return os.fspath(path)

        raise BehavizSaveError(
            f"Unsupported file format '{ext or path}' for the bokeh backend. "
            "Supported: .html (interactive), .png and .svg (need export deps)."
        )

    def show(self, fig) -> None:
        import sys

        from bokeh.io import show as bokeh_show

        if "ipykernel" in sys.modules:
            from bokeh.io import output_notebook

            output_notebook(hide_banner=True)
        bokeh_show(fig)

    def get_xlims(self, ax):
        return [ax.x_range.start, ax.x_range.end]

    def get_ylims(self, ax):
        return [ax.y_range.start, ax.y_range.end]

    def apply_axis_spec(self, ax: Any, spec: PlotSpec) -> None:

        if isinstance(ax, BokehTwin):
            self._apply_twin_spec(ax, spec)
            return
        fig = ax  # ax is the Bokeh figure
        if (fig.extra_x_ranges or fig.extra_y_ranges) and "bilog" in (spec.x.scale, spec.y.scale):
            raise NotImplementedError("The bokeh backend does not support twin axes with bilog.")
        xaxis, yaxis = _axis_of(fig, "x"), _axis_of(fig, "y")

        # Backgrounds (explicit spec fields win over a preset's style colours)
        if spec.figure.axes_color:
            fig.background_fill_color = spec.figure.axes_color
        if spec.figure.face_color:
            fig.border_fill_color = spec.figure.face_color

        # Text colour — labels, title, tick labels
        if spec.text_color:
            fig.title.text_color = spec.text_color
            for axis in (xaxis, yaxis):
                axis.axis_label_text_color = spec.text_color
                axis.major_label_text_color = spec.text_color

        # Font family — all text
        if spec.figure.font_family:
            fam = spec.figure.font_family
            fig.title.text_font = fam
            for axis in (xaxis, yaxis):
                axis.axis_label_text_font = fam
                axis.major_label_text_font = fam

        # Title
        if spec.title:
            tfs = spec.title_fontsize if spec.title_fontsize is not None else spec.x.fontsize + 2
            fig.title.text = spec.title
            fig.title.text_font_size = f"{tfs}pt"

        # Axis labels
        xaxis.axis_label = spec.x.full_label
        yaxis.axis_label = spec.y.full_label
        xaxis.axis_label_text_font_size = f"{spec.x.fontsize}pt"
        yaxis.axis_label_text_font_size = f"{spec.y.fontsize}pt"
        xaxis.major_label_text_font_size = f"{spec.x.fontsize}pt"
        yaxis.major_label_text_font_size = f"{spec.y.fontsize}pt"

        # Scale: axis_type is fixed when the figure is made, so switch it here
        # when it changed afterwards (bv.set_xaxis). No-op when already right.
        for asp, dim, axis in ((spec.x, "x", xaxis), (spec.y, "y", yaxis)):
            want_log = _scale_type(asp.scale) == "log"
            if want_log != isinstance(getattr(fig, f"{dim}_scale"), LogScale):
                setattr(fig, f"{dim}_scale", LogScale() if want_log else LinearScale())
                axis.ticker = LogTicker() if want_log else BasicTicker()
                axis.formatter = LogTickFormatter() if want_log else BasicTickFormatter()

        # Undo an earlier decade snap; it is redone below if it still applies
        self._release_log_snap(fig, "x")
        self._release_log_snap(fig, "y")

        # bilog: glyph data = bilog(raw) (or raw again when the scale changed back)
        sync_bilog_data(fig, spec)

        # Limits
        # Set the existing range in place: shared panels hold this same object (BUG #22).
        for asp, dim in ((spec.x, "x"), (spec.y, "y")):
            if asp.lim:
                rng = getattr(fig, f"{dim}_range")
                rng.start, rng.end = asp.lim

        for asp, dim in ((spec.x, "x"), (spec.y, "y")):
            if asp.scale == "log" and asp.ticks is None:
                self._snap_log_range(fig, dim)

        # Ticks
        if spec.x.ticks is not None:
            numeric_ticks = (
                list(range(len(spec.x.ticks))) if all(isinstance(t, str) for t in spec.x.ticks) else list(spec.x.ticks)
            )
            xaxis.ticker = FixedTicker(ticks=numeric_ticks)
            if all(isinstance(t, str) for t in spec.x.ticks):
                xaxis.major_label_overrides = dict(zip(numeric_ticks, spec.x.ticks))

        if spec.y.ticks is not None:
            numeric_ticks = (
                list(range(len(spec.y.ticks))) if all(isinstance(t, str) for t in spec.y.ticks) else list(spec.y.ticks)
            )
            yaxis.ticker = FixedTicker(ticks=numeric_ticks)
            if all(isinstance(t, str) for t in spec.y.ticks):
                yaxis.major_label_overrides = dict(zip(numeric_ticks, spec.y.ticks))

        # bilog: limits/ticks/labels in transformed space (overrides the generic ones above)
        apply_bilog_axes(fig, spec)

        # Tick formatters (printf-style, e.g. "%.2f")
        if spec.x.tick_fmt:
            xaxis.formatter = PrintfTickFormatter(format=spec.x.tick_fmt)
        if spec.y.tick_fmt:
            yaxis.formatter = PrintfTickFormatter(format=spec.y.tick_fmt)

        # Grid (visibility + colour/alpha from the spec, major and minor)
        fig.xgrid.visible = spec.x.grid
        fig.ygrid.visible = spec.y.grid
        if spec.x.grid:
            fig.xgrid.grid_line_color = spec.x.grid_color
            fig.xgrid.grid_line_alpha = spec.x.grid_alpha
            fig.xgrid.grid_line_dash = _to_bokeh_dash(spec.x.grid_style)
            fig.xgrid.grid_line_width = spec.x.grid_width
        if spec.y.grid:
            fig.ygrid.grid_line_color = spec.y.grid_color
            fig.ygrid.grid_line_alpha = spec.y.grid_alpha
            fig.ygrid.grid_line_dash = _to_bokeh_dash(spec.y.grid_style)
            fig.ygrid.grid_line_width = spec.y.grid_width
        if spec.x.grid_minor:
            fig.xgrid.minor_grid_line_color = spec.x.grid_color
            fig.xgrid.minor_grid_line_alpha = spec.x.grid_alpha
        if spec.y.grid_minor:
            fig.ygrid.minor_grid_line_color = spec.y.grid_color
            fig.ygrid.minor_grid_line_alpha = spec.y.grid_alpha

        self._sync_autorange(fig)

        # Axis inversion (None: leave as is). DataRange1d (auto) flips via .flipped; set
        # bounds (lim, decade snap) by their order, and they may be bilog-transformed.
        # "Normal" is ascending, except that an image drawn with a backwards extent
        # runs its axis backwards (as matplotlib's imshow does); a lim overrides that.
        for dim, asp in (("x", spec.x), ("y", spec.y)):
            if asp.invert is None:
                continue
            backwards = not asp.lim and any(
                _IMAGE_BACKWARDS + dim in r.tags for f in self.linked_axes(fig, dim) for r in f.renderers
            )
            invert = asp.invert != backwards
            rng = getattr(fig, f"{dim}_range")
            # explicit bounds (Range1d, lim, decade snap) flip by their order; nan = unset
            if isinstance(rng, Range1d) or rng.start == rng.start:
                lo, hi = sorted((rng.start, rng.end))
                rng.start, rng.end = (hi, lo) if invert else (lo, hi)
            else:
                rng.flipped = invert

        # Spines → axis lines (+ outline box). Bokeh has no default top/right
        # axis, so the common ["bottom","left"] hides the box and keeps the two
        # axis lines. spine_width sets the axis line thickness.
        xaxis.axis_line_color = (spec.x.spine_color or "black") if "bottom" in spec.x.spines else None
        yaxis.axis_line_color = (spec.y.spine_color or "black") if "left" in spec.y.spines else None

        # Tick marks: direction (in/out/inout via tick_in+tick_out), length, width, colour.
        # bokeh only draws the primary side (x→bottom, y→left), so tick_sides can
        # only toggle that side off; other sides have no glyph to control.
        for axis, asp, primary in ((xaxis, spec.x, "bottom"), (yaxis, spec.y, "left")):
            length = asp.tick_length if asp.tick_length is not None else asp.spine_width * 3
            axis.axis_line_width = asp.spine_width
            axis.major_tick_line_width = asp.tick_width if asp.tick_width is not None else asp.spine_width
            axis.major_tick_out = 0 if asp.tick_dir == "in" else length
            axis.major_tick_in = 0 if asp.tick_dir == "out" else length
            if asp.tick_color:
                axis.major_tick_line_color = asp.tick_color
                axis.minor_tick_line_color = asp.tick_color
            if asp.tick_sides is not None and primary not in asp.tick_sides:
                axis.major_tick_line_color = None
                axis.minor_tick_line_color = None

        all_spines = {"bottom", "top", "left", "right"}
        if not all_spines <= (set(spec.x.spines) | set(spec.y.spines)):
            fig.outline_line_color = None

        # Legend
        if spec.show_legend and fig.legend:
            legend = fig.legend[0] if fig.legend else None
            if legend:
                if spec.legend_fontsize:
                    legend.label_text_font_size = f"{spec.legend_fontsize}pt"
                if spec.legend_pos == LegendPosition.OUTSIDE:
                    fig.add_layout(legend, "right")
                elif spec.legend_pos == LegendPosition.UPPER_RIGHT:
                    legend.location = "top_right"
                elif spec.legend_pos == LegendPosition.UPPER_LEFT:
                    legend.location = "top_left"
                elif spec.legend_pos == LegendPosition.LOWER_RIGHT:
                    legend.location = "bottom_right"
                elif spec.legend_pos == LegendPosition.LOWER_LEFT:
                    legend.location = "bottom_left"
                else:
                    legend.location = "top_right"
        elif not spec.show_legend and fig.legend:
            for leg in fig.legend:
                leg.visible = False

        # Annotations
        for ann in spec.annotations:
            label = Label(
                x=ann["x"],
                y=ann["y"],
                text=ann["text"],
                text_font_size=f"{spec.x.fontsize}pt",
                **{
                    k: v
                    for k, v in ann.get("kwargs", {}).items()
                    if k in {"text_color", "text_align", "x_offset", "y_offset"}
                },
            )
            fig.add_layout(label)

        # Post-processing hook – same signature as matplotlib backend
        if spec.post_hook:
            spec.post_hook(ax, spec)

    def line(self, ax, x, y, **kwargs):
        marker = kwargs.pop("marker", None)
        markersize = kwargs.pop("markersize", kwargs.pop("s", None))
        markeredgecolor = kwargs.pop("markeredgecolor", None)
        markeredgewidth = kwargs.pop("markeredgewidth", None)
        markerfacecolor = kwargs.pop("markerfacecolor", None)

        register_hover("line", ax, self._call(ax, "line", x, y, **kwargs), x, y)

        if marker not in (None, "none", "None", ""):
            mk = {k: v for k, v in kwargs.items() if k in ("color", "alpha")}
            mk["marker"] = marker
            if markersize is not None:
                mk["size"] = markersize
            if markerfacecolor is not None:
                mk["fill_color"] = markerfacecolor
            elif "color" in mk:
                mk["fill_color"] = mk.pop("color")
            if markeredgecolor is not None:
                mk["line_color"] = markeredgecolor
            if markeredgewidth is not None:
                mk["line_width"] = markeredgewidth
            self._call(ax, "scatter", x, y, **mk)

    def scatter(self, ax, x, y, **kwargs):
        register_hover("scatter", ax, self._call(ax, "scatter", x, y, **kwargs), x, y)

    def errorbar(self, ax, x, y, xerr=None, yerr=None, **kwargs) -> None:
        """
        Bokeh has no native errorbar glyph; we compose it from a connecting
        line, segments (error lines), dash markers (caps) and scatter centres.

        xerr,yerr may be:
            shape (N,)    → symmetric ±err
            shape (2, N)  → [lower_err, upper_err] (both positive magnitudes)

        Override routing mirrors matplotlib's ``ax.errorbar``:
            linewidth / lw → the connecting data line (0 hides it); also the
                             error lines unless ``elinewidth`` overrides
            elinewidth     → the error lines only
            ecolor         → the error lines + caps (defaults to ``color``)
            capsize        → cap length in px (caps are 2*capsize wide, as mpl)
            capthick       → cap line width (defaults to the error-line width)
        """
        # check for None
        if yerr is not None:
            yerr = np.asarray(yerr)
            if yerr.ndim == 1:
                y_lower = y - yerr
                y_upper = y + yerr
            else:
                y_lower = y - yerr[0]
                y_upper = y + yerr[1]
        else:
            y_lower = y_upper = y

        if xerr is not None:
            xerr = np.asarray(xerr)
            if xerr.ndim == 1:
                x_lower = x - xerr
                x_upper = x + xerr
            else:
                x_lower = x - xerr[0]
                x_upper = x + xerr[1]
        else:
            x_lower = x_upper = x

        linewidth = kwargs.pop("linewidth", kwargs.pop("lw", None))
        # elinewidth is independent of the connecting-line width (matplotlib parity):
        # `linewidth=0` hides the connector but must NOT zero the error lines.
        elinewidth = kwargs.pop("elinewidth", None)
        ecolor = kwargs.pop("ecolor", kwargs.get("color"))
        capsize = kwargs.pop("capsize", None)
        capthick = kwargs.pop("capthick", elinewidth)

        # Centre-marker styling (matplotlib draws these from marker/markersize even
        # when the connecting line is hidden). Pop them out so they don't leak into
        # the line / error-segment glyphs, then draw a scatter at the centres below.
        marker = kwargs.pop("marker", "o")
        markersize = kwargs.pop("markersize", None)
        markeredgecolor = kwargs.pop("markeredgecolor", None)
        markeredgewidth = kwargs.pop("markeredgewidth", None)
        kwargs.pop("dodge", None)  # a manipulation, not a glyph property

        # Every part with one row per point carries the tooltip (caps have 2 rows per point).
        parts = []
        # Connecting line through the data points (matplotlib draws one by
        # default; linewidth=0 hides it)
        if linewidth is None or linewidth > 0:
            line_kw = dict(kwargs)
            if linewidth is not None:
                line_kw["line_width"] = linewidth
            parts.append(self._call(ax, "line", x, y, **line_kw))

        # Vertical error lines
        err_kw = dict(kwargs)
        if ecolor is not None:
            err_kw["color"] = ecolor
        if elinewidth is not None:
            err_kw["line_width"] = elinewidth
        parts.append(self._call(ax, "errorbar", x0=x, y0=y_lower, x1=x, y1=y_upper, **err_kw))
        parts.append(self._call(ax, "errorbar", x0=x_lower, y0=y, x1=x_upper, y1=y, **err_kw))

        # Centre markers (bokeh has no errorbar centre glyph; draw explicitly).
        if marker not in (None, "none", "None", ""):
            mk = dict(kwargs)  # color / alpha
            mk["marker"] = marker
            if markersize is not None:
                mk["size"] = markersize
            if "color" in mk:  # avoid color -> line+fill fan-out on the edge
                mk["fill_color"] = mk.pop("color")
            if markeredgecolor is not None:
                mk["line_color"] = markeredgecolor
            if markeredgewidth is not None:
                mk["line_width"] = markeredgewidth
            parts.append(self._call(ax, "scatter", x, y, **mk))
        register_hover("errorbar", ax, parts, x, y, xerr=xerr, yerr=yerr)

        if capsize:
            cap_kw = dict(err_kw)
            cap_kw.pop("line_width", None)
            cap_kw["size"] = 2 * capsize
            if capthick is not None:
                cap_kw["line_width"] = capthick
            for err, xs, ys, angle in (
                (yerr, (x, x), (y_lower, y_upper), 0),
                (xerr, (x_lower, x_upper), (y, y), np.pi / 2),
            ):
                if err is not None:
                    self._call(
                        ax, "scatter", x=np.concatenate(xs), y=np.concatenate(ys), marker="dash", angle=angle, **cap_kw
                    )

    def bar(self, ax, x, y, width, bottom=None, **kwargs):
        # behaviz bar semantics follow matplotlib: y is the bar *height*
        # measured from `bottom`, but bokeh's vbar wants absolute top/bottom.
        bottom = np.zeros_like(y, dtype=float) if bottom is None else np.broadcast_to(bottom, np.shape(y))
        r = self._call(ax, "bar", x=x, top=np.asarray(y) + bottom, bottom=bottom, width=width, **kwargs)
        register_hover("bar", ax, r, x, y)

    def hbar(self, ax, y, x, height, left=None, **kwargs):
        # behaviz bar semantics follow matplotlib: y is the bar *height*
        # measured from `left`, but bokeh's vbar wants absolute top/left.
        left = np.zeros_like(y, dtype=float) if left is None else np.broadcast_to(left, np.shape(y))
        r = self._call(ax, "hbar", y=y, right=np.asarray(x) + left, left=left, height=height, **kwargs)
        register_hover("hbar", ax, r, x, y)

    def step(self, ax, x, y, where="pre", **kwargs) -> None:
        """
        Render a step plot.

        Bokeh's `step` glyph uses `mode` instead of `where`:
            matplotlib "pre"  → bokeh "before"
            matplotlib "post" → bokeh "after"
            matplotlib "mid"  → bokeh "center"
        """
        marker = kwargs.pop("marker", None)
        markersize = kwargs.pop("markersize", kwargs.pop("s", None))
        markeredgecolor = kwargs.pop("markeredgecolor", None)
        markeredgewidth = kwargs.pop("markeredgewidth", None)
        markerfacecolor = kwargs.pop("markerfacecolor", None)

        _where_map = {"pre": "before", "post": "after", "mid": "center"}
        kwargs["mode"] = _where_map.get(where, "before")
        register_hover("step", ax, self._call(ax, "step", x=x, y=y, **kwargs), x, y)

        if marker not in (None, "none", "None", ""):
            mk = {k: v for k, v in kwargs.items() if k in ("color", "alpha")}
            mk["marker"] = marker
            if markersize is not None:
                mk["size"] = markersize
            if markerfacecolor is not None:
                mk["fill_color"] = markerfacecolor
            elif "color" in mk:
                mk["fill_color"] = mk.pop("color")
            if markeredgecolor is not None:
                mk["line_color"] = markeredgecolor
            if markeredgewidth is not None:
                mk["line_width"] = markeredgewidth
            self._call(ax, "scatter", x, y, **mk)

    def violin(self, ax, ys: list, positions, **kwargs):
        """
        Approximate violin via a KDE patch on each position.

        Returns a dict with key 'bodies' (list of patches) so that callers
        like plot_rain can iterate vp['bodies'] – matching the matplotlib
        violinplot return convention.
        """
        from scipy.stats import gaussian_kde

        pop_hover_kwargs(kwargs)

        # to protect the naked patch call below
        call_kw, post_kw = self._ovr.route("violin", kwargs)

        bodies = []
        for pos, data in zip(positions, ys):
            data = np.asarray(data)
            if len(data) < 2:
                continue
            kde = gaussian_kde(data)
            support = np.linspace(data.min(), data.max(), 200)
            density = kde(support)
            density = density / density.max() * 0.4  # normalise to ±0.4 width

            xs_patch = np.concatenate([pos + density, (pos - density)[::-1]])
            ys_patch = np.concatenate([support, support[::-1]])

            patch = ax.patch(xs_patch, ys_patch, **call_kw)
            self._ovr.apply_post(patch, post_kw)
            bodies.append(patch)
            # Only the first body carries the legend entry, else N identical ones.
            call_kw = {k: v for k, v in call_kw.items() if not k.startswith("legend")}

        return {"bodies": bodies}

    def text(self, ax, x, y, s, **kwargs):
        if "rotation" in kwargs:
            kwargs["rotation"] = np.deg2rad(kwargs["rotation"])  # routed to bokeh angle (radians)
        # canonical fontsize -> bokeh needs a CSS size string ("14px"); rename to
        # text_font_size happens later in _call, so tag the px here.
        kwargs = {k: f"{v}px" if k in ("fontsize", "font_size") else v for k, v in kwargs.items()}
        return self._call(ax, "text", x, y, [s], **kwargs)

    def vertical(self, ax, x, ymin, ymax, **kwargs):
        return self._call(ax, "vertical", x=x, **kwargs)

    def horizontal(self, ax, y, xmin, xmax, **kwargs):
        return self._call(ax, "horizontal", y=y, **kwargs)

    def image(self, ax, data, extent=None, origin="upper", cmap="viridis", vmin=None, vmax=None, **kwargs):
        """Render a 2-D scalar array via Bokeh's ``image`` glyph.

        Bokeh draws rows bottom-up and needs an explicit colour mapper, so we
        flip for ``origin="upper"`` (to match matplotlib) and build a
        ``LinearColorMapper`` from a palette derived from the matplotlib colormap.
        """
        from bokeh.models import LinearColorMapper

        data = np.asarray(data, dtype=float)
        if data.ndim != 2:
            raise ValueError(f"The bokeh backend currently supports 2-D scalar images only, got shape {data.shape}.")

        h, w = data.shape
        # matplotlib's extent semantics: (left, right, bottom, top); column 0 at
        # `left`, row 0 at `top` ("upper") or `bottom` ("lower"); a backwards
        # extent runs that axis backwards. Bokeh puts array row 0 at the lowest y
        # and column 0 at the lowest x, so flip the array to match.
        left, right, bottom, top = (-0.5, w - 0.5, h - 0.5, -0.5) if extent is None else extent
        img = data
        if (origin == "upper") == (top > bottom):
            img = np.flipud(img)
        if left > right:
            img = np.fliplr(img)
        x0, x1 = sorted((left, right))
        y0, y1 = sorted((bottom, top))

        low = float(np.nanmin(data)) if vmin is None else vmin
        high = float(np.nanmax(data)) if vmax is None else vmax
        mapper = LinearColorMapper(palette=self._mpl_cmap_to_palette(cmap), low=low, high=high)

        call_kw, post_kw = self._ovr.route("image", kwargs)
        renderer = ax.image(image=[img], x=x0, y=y0, dw=x1 - x0, dh=y1 - y0, color_mapper=mapper, **call_kw)
        self._ovr.apply_post(renderer, post_kw)
        register_hover("image", ax, renderer)
        # Tag backwards dims so apply_axis_spec inverts relative to the image (as imshow does).
        for dim, backwards in (("x", left > right), ("y", bottom > top)):
            if backwards:
                renderer.tags = [*renderer.tags, _IMAGE_BACKWARDS + dim]
                rng = getattr(ax, f"{dim}_range")
                if isinstance(rng, DataRange1d):
                    rng.flipped = True
        return renderer

    def colorbar(self, ax, mappable, cbar_spec):
        import warnings
        from bokeh.models import ColorBar, FixedTicker, PrintfTickFormatter

        from bokeh.models import ContourRenderer

        _loc = {"top": "above", "bottom": "below", "right": "right", "left": "left"}
        style = dict(
            title=cbar_spec.label,
            title_text_font_size=f"{cbar_spec.fontsize}pt",
            major_label_text_font_size=f"{cbar_spec.fontsize}pt",
        )
        if isinstance(mappable, ContourRenderer):
            cbar = mappable.construct_color_bar(**style)
        else:
            mapper = self._color_mapper_of(mappable)
            if mapper is None:
                warnings.warn("No colour mapper found on the glyph; skipping bokeh colorbar.", stacklevel=2)
                return None
            cbar = ColorBar(color_mapper=mapper, **style)
        if cbar_spec.ticks is not None:
            cbar.ticker = FixedTicker(ticks=list(cbar_spec.ticks))
        if cbar_spec.tick_fmt:
            cbar.formatter = PrintfTickFormatter(format=cbar_spec.tick_fmt)
        ax.add_layout(cbar, _loc.get(cbar_spec.location, "right"))
        return cbar

    def fill_between(self, ax, x, y1, y2=0, **kwargs):
        return self._call(ax, "fill_between", x=x, y1=y1, y2=y2, **kwargs)

    def pie(self, ax, sizes, labels=None, colors=None, autopct=None, **kwargs):
        """Pie via wedge glyphs. Slice labels are drawn inside the wedges (Bokeh
        has no native pie); ``autopct`` is not supported and is ignored."""
        sizes = np.asarray(sizes, dtype=float)
        ends = np.cumsum(sizes) / sizes.sum() * 2 * np.pi
        starts = np.concatenate([[0.0], ends[:-1]])
        if colors is None:
            colors = self._category_palette(len(sizes))

        renderers = []
        for i in range(len(sizes)):
            renderers.append(
                ax.wedge(
                    x=0,
                    y=0,
                    radius=0.8,
                    start_angle=starts[i],
                    end_angle=ends[i],
                    fill_color=colors[i],
                    line_color="white",
                )
            )
            if labels is not None:
                mid = (starts[i] + ends[i]) / 2
                ax.text(
                    x=[0.5 * np.cos(mid)],
                    y=[0.5 * np.sin(mid)],
                    text=[str(labels[i])],
                    text_align="center",
                    text_baseline="middle",
                )
        register_hover("pie", ax, renderers, sizes=sizes, labels=labels)
        ax.match_aspect = True
        ax.axis.visible = False
        ax.grid.visible = False
        return renderers

    def hexbin(self, ax, x, y, gridsize=30, cmap="viridis", **kwargs):
        """2-D histogram as HexTiles, colour-mapped by count. matplotlib does the
        binning, so both backends draw the same hexagons and counts. (Bokeh's own
        hexbin has one size for both axes, which only works if they share a scale.)
        """
        from bokeh.models import ColumnDataSource
        from bokeh.transform import linear_cmap
        from matplotlib.figure import Figure

        # binning only: this Figure is never shown or registered with pyplot
        binned = Figure().subplots().hexbin(x, y, gridsize=gridsize)
        cx, cy = binned.get_offsets().T
        counts = np.asarray(binned.get_array())
        width, height = np.ptp(binned.get_paths()[0].vertices, axis=0)

        # bokeh centres a tile at x = size*sqrt(3)*(q + r/2)/aspect_scale, y = -1.5*size*r
        size = height / 2
        r = -cy / (1.5 * size)
        q = cx / width - r / 2

        low, high = counts.min(), counts.max()
        mapper = linear_cmap("c", self._mpl_cmap_to_palette(cmap), low, high if high > low else low + 1)
        tiles = ax.hex_tile(
            "q",
            "r",
            size=size,
            aspect_scale=np.sqrt(3) * size / width,
            source=ColumnDataSource(dict(q=q, r=r, c=counts)),
            fill_color=mapper,
            line_color=None,
        )
        register_hover("hexbin", ax, tiles, *cell_centres(cx, cy, width, height), count=counts)
        return tiles

    def contour(self, ax, x, y, z, levels=10, filled=False, cmap="viridis", **kwargs):
        """Contour lines/bands via bokeh's ``contour``. matplotlib picks the levels
        and colours, so both backends draw the same levels in the same colours."""
        from matplotlib.colors import to_hex
        from matplotlib.figure import Figure

        # levels + colours only: this Figure is never shown or registered with pyplot
        cs = (Figure().subplots().contourf if filled else Figure().subplots().contour)(
            x, y, z, levels=levels, cmap=cmap
        )
        colors = [to_hex(c, keep_alpha=True) for c in cs.to_rgba(cs.cvalues)]
        style = {"fill_color": colors, "line_color": None} if filled else {"fill_color": None, "line_color": colors}
        levels = [float(v) for v in cs.levels]
        # Bands are (lower, upper]; like matplotlib, close the lowest band at the
        # bottom when the data minimum sits exactly on it, so those cells are filled.
        draw_levels = [levels[0] - 1, *levels[1:]] if filled and cs.zmin == levels[0] else levels
        label = kwargs.pop("label", kwargs.pop("legend_label", None))
        call_kw, post_kw = self._ovr.route("contour", kwargs)
        if not filled:  # line contours have no fill on either backend
            call_kw = {k: v for k, v in call_kw.items() if not k.startswith(("fill_", "hatch_"))}
        renderer = ax.contour(x, y, np.ma.masked_invalid(z), levels=draw_levels, **{**style, **call_kw})
        if draw_levels is not levels:  # report the real levels (colorbar, data)
            renderer.levels = levels
            src = renderer.fill_renderer.data_source
            src.data = {**src.data, "lower_levels": np.where(src.data["lower_levels"] == draw_levels[0], levels[0], src.data["lower_levels"])}
        self._ovr.apply_post(renderer, post_kw)
        if label is not None:  # contour() takes no legend_label: add the entry by hand
            from bokeh.models import Legend, LegendItem

            item = LegendItem(label=label, renderers=[renderer.line_renderer], index=0)
            if ax.legend:
                ax.legend[0].items.append(item)
            else:
                ax.add_layout(Legend(items=[item]))
        return renderer

    def sankey(self, ax, layout, **kwargs):
        self._draw_flows(ax, layout, **kwargs)

    def alluvial(self, ax, layout, **kwargs):
        self._draw_flows(ax, layout, **kwargs)

    def _draw_flows(self, fig, layout, flow_alpha: float = 0.5, **kwargs):
        """Draw a precomputed FlowLayout: bezier ribbon patches + node quads + edge labels."""
        from bokeh.models import Label, Range1d

        for r in layout.ribbons:
            fig.patch(
                list(r.xs),
                list(r.ys),
                fill_color=r.color,
                fill_alpha=flow_alpha,
                line_color=r.color,
                line_alpha=flow_alpha,
                line_width=0.5,
            )
        for n in layout.nodes:
            fig.quad(
                left=n.x0,
                right=n.x1,
                bottom=n.y0,
                top=n.y1,
                fill_color=n.color,
                fill_alpha=0.9,
                line_color="white",
                line_width=2,
            )
            if n.first or n.last:
                fig.add_layout(
                    Label(
                        x=(n.x0 - 0.03) if n.first else (n.x1 + 0.03),
                        y=(n.y0 + n.y1) / 2,
                        text=n.label,
                        text_align="right" if n.first else "left",
                        text_baseline="middle",
                        text_font_size="9pt",
                    )
                )

        xs = [n.x0 for n in layout.nodes] + [n.x1 for n in layout.nodes]
        ys = [n.y0 for n in layout.nodes] + [n.y1 for n in layout.nodes]
        if xs:
            span = (max(ys) - min(ys)) or 1.0
            fig.x_range = Range1d(min(xs) - 0.5, max(xs) + 0.5)
            fig.y_range = Range1d(min(ys) - 0.05 * span, max(ys) + 0.05 * span)
        fig.xaxis.visible = False
        fig.yaxis.visible = False
        fig.xgrid.visible = False
        fig.ygrid.visible = False
        fig.outline_line_color = None

    @staticmethod
    def _mpl_cmap_to_palette(cmap, n: int = 256) -> list[str]:
        """Convert a matplotlib colormap (name or object) to a Bokeh hex palette.

        Lets ``cmap="viridis"`` mean the same thing on every backend without users
        needing to learn Bokeh palette names.
        """
        import matplotlib

        cm = matplotlib.colormaps[cmap] if isinstance(cmap, str) else cmap
        return [matplotlib.colors.to_hex(cm(i / (n - 1))) for i in range(n)]

    @staticmethod
    def _category_palette(n: int) -> list[str]:
        """``n`` distinct hex colours from matplotlib's ``tab10`` cycle (for pies)."""
        """``n`` distinct hex colours (shared categorical palette; used by pies)."""
        from behaviz.core.palette import categorical_palette

        return categorical_palette(n)

    @staticmethod
    def _color_mapper_of(mappable):
        """Find a colour mapper on a glyph renderer (image's color_mapper, or a
        ``linear_cmap`` transform on a glyph's fill_color, as hexbin uses)."""
        glyph = getattr(mappable, "glyph", None)
        if glyph is None:
            return None
        cm = getattr(glyph, "color_mapper", None)
        if cm is not None:
            return cm
        # A colour-mapped fill (e.g. hexbin's linear_cmap) carries the mapper as a
        # `transform`, on either a Field object or a plain dict.
        fill = getattr(glyph, "fill_color", None)
        transform = getattr(fill, "transform", None)
        if transform is not None:
            return transform
        if isinstance(fill, dict):
            return fill.get("transform")
        return None

    @staticmethod
    def _figsize_to_px(figsize: tuple, dpi: int = 96) -> tuple[int, int]:
        """Convert matplotlib-style inch figsize to pixel dimensions."""
        w_in, h_in = figsize
        return int(w_in * dpi), int(h_in * dpi)
