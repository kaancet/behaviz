from dataclasses import replace
from typing import Any, Optional

import numpy as np
from numpy.typing import ArrayLike
from scipy.stats import gaussian_kde

from behaviz.backends.renderer_manager import get_renderer
from behaviz.core import BehavizAxes, BehavizFigure, plot_bar, plot_hbar, plot_line, plot_scatter
from behaviz.core.data_source import resolve
from behaviz.core.errors import data_error
from behaviz.core.grouping import pop_grouping, _ordered_unique, _matches
from behaviz.core.palette import resolve_palette
from behaviz.core.layout import parse_mosaic
from behaviz.spec import PlotSpec, AxisSpec, FigureSpec

from behaviz.composite_plots.styling import split_styles
from behaviz.composite_plots.regressionplot import plot_regression
from behaviz.composite_plots.hist2dplot import plot_hist2d

JOINT_SPEC = PlotSpec(
    figure=FigureSpec(figsize=(10, 10), dpi=300),
    x=AxisSpec(scale="linear", spines=["bottom", "left"]),
    y=AxisSpec(scale="linear", spines=["bottom", "left"]),
    title="",
)

_KINDS = ("scatter", "reg", "hist", "hex", "kde")
_KDE_CUT = 3  # 1-D kde curves reach this many bandwidths past the data, like plot_hist2d's grid


def _column(value: Any, data: Any, name: str) -> tuple[np.ndarray, str]:
    """(float array, column name or "") for one channel."""
    if isinstance(value, str) and data is None:
        raise data_error("plot_joint", f"`{name}` is a string but no `data=` was given.")
    arr = np.asarray(resolve(value, data), dtype=float)
    if arr.ndim != 1:
        raise data_error("plot_joint", f"`{name}` must be 1-D.", details={name: arr})
    return arr, value if isinstance(value, str) else ""


def _kde_curve(v: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    kde = gaussian_kde(v)
    bw = np.sqrt(kde.covariance[0, 0])
    grid = np.linspace(v.min() - _KDE_CUT * bw, v.max() + _KDE_CUT * bw, 200)
    return grid, kde(grid)


def plot_joint(
    x: ArrayLike | str,
    y: ArrayLike | str,
    kind: str = "scatter",
    bins: int = 20,
    ratio: float = 5,
    data: Any = None,
    ax: Optional[BehavizAxes] = None,
    spec: Optional[PlotSpec] = None,
    **overrides,
) -> tuple[BehavizFigure, BehavizAxes, dict]:
    """Joint plot: ``(x, y)`` in a main panel, with each variable's distribution along the edges.

    Main panel by ``kind``: ``"scatter"`` (``plot_scatter``), ``"reg"`` (``plot_regression``),
    ``"hist"`` / ``"hex"`` / ``"kde"`` (``plot_hist2d``). The top and right panels show the
    x and y distributions: histograms of ``bins`` equal-width bins spanning the data (for
    ``"hist"`` the same edges as the 2-D bins), or for ``"kde"`` 1-D Gaussian KDE curves.
    The top panel shares the main panel's x axis, the right panel its y axis.

    ``hue=`` works with ``kind="kde"``: each group gets its own contour lines in the main
    panel and its own KDE curve on each edge, all in the group's colour (``hue_order`` /
    ``palette`` as elsewhere). Each group's density is its own (integrates to 1, whatever
    the group's size), so heights are not comparable across groups.

    Args:
        x, y: the points, shape (N,), or column names when ``data=`` is given.
        kind: ``"scatter"``, ``"reg"``, ``"hist"``, ``"hex"`` or ``"kde"``.
        bins: bins per axis for the edge histograms (and the 2-D bins / hexagons across x
            for ``"hist"`` / ``"hex"``).
        ratio: main panel size relative to the edge panels.
        hue: ``kind="kde"`` only — one category per point (or a column name with ``data=``).
        data: optional dataframe-like the string channels are resolved against.
        ax: must be None — a joint plot always makes its own figure.
        spec: plot specification for the main panel; ``spec.title`` becomes the figure title.
        **overrides: styling routed with ``joint_`` (main panel) / ``marginal_`` (edge panels)
            prefixes; unprefixed kwargs apply to both.

    Returns:
        (fig, ax, {"x": top_ax, "y": right_ax}): the figure, the main panel and the edge panels.

    Raises:
        BehavizDataError: if ``ax`` is given, ``kind`` is unknown, ``bins`` is not a positive
            int, x/y are not equal-length numeric 1-D data without NaN/inf, ``hue`` is used
            with a kind other than ``"kde"`` or does not match x in length, or ``group`` is given.

    Example:
        >>> fig, ax, edges = bv.plot_joint("rt", "accuracy", data=df, kind="kde")
    """
    if ax is not None:
        raise data_error("plot_joint", "draws its own 3-panel figure, so it can't draw onto `ax`.")
    if kind not in _KINDS:
        raise data_error("plot_joint", f"`kind` must be one of {', '.join(map(repr, _KINDS))}, got {kind!r}.")
    if not isinstance(bins, (int, np.integer)) or bins < 1:
        raise data_error("plot_joint", f"`bins` must be a positive int, got {bins!r}.")
    gspec = pop_grouping(overrides)
    if gspec is not None and gspec.group is not None:
        raise data_error("plot_joint", "does not support `group=`; use `hue=` with kind='kde'.")
    if gspec is not None and kind != "kde":
        raise data_error("plot_joint", f"`hue=` works with kind='kde' only; kind={kind!r} groups would cover each other.")
    x, xname = _column(x, data, "x")
    y, yname = _column(y, data, "y")
    if len(x) != len(y):
        raise data_error("plot_joint", f"x and y must have the same length, got {len(x)} and {len(y)}.")
    if not (np.isfinite(x).all() and np.isfinite(y).all()):
        raise data_error("plot_joint", "x or y has NaN or inf.", hint="drop missing/inf rows first.")
    hue = None
    if gspec is not None:
        if isinstance(gspec.hue, str) and data is None:
            raise data_error("plot_joint", "`hue` is a string but no `data=` was given.")
        hue = np.asarray(resolve(gspec.hue, data))
        if hue.ndim != 1 or len(hue) != len(x):
            raise data_error("plot_joint", f"`hue` needs one value per point ({len(x)}), got shape {hue.shape}.")
        # the same categories and colours the main panel's grouping picks
        cats = _ordered_unique(hue, gspec.hue_order)
        colors = resolve_palette(cats, gspec.palette)

    spec = spec or JOINT_SPEC
    sx = replace(spec.x, label=spec.x.label or xname)
    sy = replace(spec.y, label=spec.y.label or yname)
    main_spec = replace(spec, x=sx, y=sy, title="")
    count = "Density" if kind == "kde" else "Count"
    # Edge panels: the shared axis follows the main panel's (scale, lim…) unlabelled; the other one is linear.
    top_spec = replace(main_spec, x=replace(sx, label="", unit=""), y=AxisSpec(label=count, spines=sy.spines), show_legend=False)
    right_spec = replace(main_spec, x=AxisSpec(label=count, spines=sx.spines), y=replace(sy, label="", unit=""), show_legend=False)

    r = get_renderer()
    placements, nrows, ncols = parse_mosaic("T.\nMR")
    fig, axes = r.make_grid(spec, placements, nrows, ncols, width_ratios=[ratio, 1], height_ratios=[1, ratio],
                            suptitle=spec.title or None)
    main, top, right = axes["M"], axes["T"], axes["R"]
    r.share_axis(main, top, "x")
    r.share_axis(main, right, "y")

    edge_defaults = {"color": "#011630", "linewidth": 2} if kind == "kde" else {"color": "#4F8CD6", "edgecolor": "#FFFFFF", "linewidth": 0.75}
    style = split_styles(overrides, components=("joint", "marginal"), defaults={"marginal": edge_defaults})

    if kind == "scatter":
        plot_scatter(x, y, ax=main, spec=main_spec, **style["joint"])
    elif kind == "reg":
        plot_regression(x, y, ax=main, spec=main_spec, **style["joint"])
    elif hue is not None:
        plot_hist2d(x, y, kind=kind, bins=bins, hue=hue, hue_order=gspec.hue_order, palette=gspec.palette,
                    ax=main, spec=main_spec, **style["joint"])
    else:
        plot_hist2d(x, y, kind=kind, bins=bins, ax=main, spec=main_spec, **style["joint"])

    if kind == "kde":
        groups = [(np.ones(len(x), bool), {})] if hue is None else [(_matches(hue, c), {"color": colors[c]}) for c in cats]
        for m, color in groups:
            gx, px = _kde_curve(x[m])
            gy, py = _kde_curve(y[m])
            plot_line(gx, px, ax=top, spec=top_spec, **{**style["marginal"], **color})
            plot_line(py, gy, ax=right, spec=right_spec, **{**style["marginal"], **color})
    else:
        # same edges as np.histogram2d(x, y, bins) uses, so "hist" edges line up with the 2-D bins
        for v, panel, pspec in ((x, top, top_spec), (y, right, right_spec)):
            counts, edges = np.histogram(v, bins=bins)
            widths = np.diff(edges)
            centres = edges[:-1] + widths / 2
            if panel is top:
                plot_bar(centres, counts, width=widths, ax=panel, spec=pspec, **style["marginal"])
            else:
                plot_hbar(centres, counts, height=widths, ax=panel, spec=pspec, **style["marginal"])
    return fig, main, {"x": top, "y": right}
