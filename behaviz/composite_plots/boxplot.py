import numpy as np
from typing import Optional
from numpy.typing import ArrayLike
from matplotlib.cbook import boxplot_stats

from behaviz.core import (
    BehavizAxes,
    BehavizFigure,
    plot_function,
    plot_bar,
    plot_hbar,
    plot_line,
    plot_scatter,
    Channel,
)
from behaviz.core.errors import data_error
from behaviz.backends.hover import fmt_value
from behaviz.backends.renderer_manager import get_renderer
from behaviz.spec import PlotSpec, AxisSpec, FigureSpec

from behaviz.manipulations.manipulator import VisualManipulator
from behaviz.composite_plots.styling import split_styles

BOXPLOT_SPEC = PlotSpec(
    figure=FigureSpec(figsize=(10, 10), dpi=300),
    x=AxisSpec(scale="linear", spines=["bottom", "left"]),
    y=AxisSpec(scale="linear", spines=["bottom", "left"]),
    title="Boxplot plot",
)


def _draw_boxes(
    func,
    horizontal,
    pos,
    samples,
    width,
    ax,
    spec,
    *,
    whis=1.5,
    autorange=False,
    usermedians=None,
    showbox=True,
    showcaps=True,
    showfliers=None,
    showmeans=False,
    capwidth=None,
    color=None,
    label=None,
    with_data=False,
    seed=42,
    **overrides,
):
    """Shared body of plot_boxplot / plot_hboxplot. ``pos`` is the box axis, ``samples`` the values."""
    n = len(pos)
    samples = [np.asarray(s, dtype=float) for s in samples]

    # raise instead of drawing something wrong
    if len(np.unique(pos)) != n:
        raise data_error(
            func, "two boxes share a position and would hide each other.", hint="use hue= to put them side by side."
        )
    if not np.isfinite(pos).all() or any(s.size == 0 or not np.isfinite(s).all() for s in samples):
        raise data_error(
            func, "a box is empty, or has NaN/inf values or position.", hint="drop missing/inf values first."
        )
    if label is not None and not isinstance(label, str):
        raise data_error(func, "`label` must be a single string.")

    # same statistics as matplotlib's ax.boxplot
    stats = [boxplot_stats(s, whis=whis, autorange=autorange)[0] for s in samples]
    if usermedians is not None:
        if len(usermedians) != n:
            raise data_error(func, "`usermedians` needs one entry (or None) per box.")
        for stat, median in zip(stats, usermedians):
            if median is not None:
                stat["med"] = median
    q1, med, q3, low, high, mean = (
        np.array([stat[key] for stat in stats], dtype=float) for key in ("q1", "med", "q3", "whislo", "whishi", "mean")
    )
    if not np.isfinite(med).all():
        raise data_error(func, "`usermedians` has NaN or inf.")
    value_axis = spec.x if horizontal else spec.y
    if value_axis.scale == "log" and min(v.min() for v in [*samples, med]) <= 0:
        raise data_error(func, "a log value axis cannot show values <= 0.")

    # `s` is area in points^2 on matplotlib but diameter in pixels on bokeh
    dot, big_dot = (30, 40) if get_renderer().name == "matplotlib" else (7, 8)
    style = split_styles(
        overrides,
        ("box", "median", "whisker", "cap", "flier", "mean", "data"),
        defaults={
            "box": {"color": "#FFFFFF" if color is None else color, "edgecolor": "#000000", "linewidth": 1},
            "median": {"color": "#000000", "linewidth": 2},
            "whisker": {"color": "#000000", "linewidth": 1},
            "cap": {"color": "#000000", "linewidth": 1},
            "flier": {"s": dot, "color": "#FFFFFF", "edgecolor": "#000000", "zorder": 3},
            "mean": {"color": "#000000", "linewidth": 1, "linestyle": "--", "zorder": 3},
            "data": {"s": dot, "color": "#000000", "edgecolor": "#FFFFFF", "zorder": 3},
        },
    )
    if label is not None:
        style["box" if showbox else "median"]["label"] = label

    width = np.broadcast_to(width, n).astype(float)
    capwidth = width / 2 if capwidth is None else np.broadcast_to(capwidth, n).astype(float)

    def xy(p, v):
        """(position, value) -> (x, y)."""
        return (v, p) if horizontal else (p, v)

    def segments(p0, p1, v0, v1):
        """Separate segments (p0, v0)-(p1, v1) as one NaN-broken path."""
        gap = np.full(len(p0), np.nan)
        return xy(np.column_stack([p0, p1, gap]).ravel(), np.column_stack([v0, v1, gap]).ravel())

    def across(v, style_):
        """A line across each box at value v."""
        plot_line(*segments(pos - width / 2, pos + width / 2, v, v), ax=ax, spec=spec, **style_)

    both = np.r_[pos, pos]

    if showbox:
        # tooltips show the box's range, not its drawn length
        iqr = {"x" if horizontal else "y": [f"{fmt_value(a)} – {fmt_value(b)}" for a, b in zip(q1, q3)]}
        if horizontal:
            plot_hbar(pos, q3 - q1, height=width, left=q1, ax=ax, spec=spec, _hover_values=iqr, **style["box"])
        else:
            plot_bar(pos, q3 - q1, width=width, bottom=q1, ax=ax, spec=spec, _hover_values=iqr, **style["box"])

    whiskers = segments(both, both, np.r_[q1, q3], np.r_[low, high])
    plot_line(*whiskers, ax=ax, spec=spec, **style["whisker"])

    if showcaps:
        half = np.r_[capwidth, capwidth] / 2
        caps = segments(both - half, both + half, np.r_[low, high], np.r_[low, high])
        plot_line(*caps, ax=ax, spec=spec, **style["cap"])

    across(med, style["median"])

    if showmeans:
        across(mean, style["mean"])

    # with_data already shows the outliers; drawing fliers too would show them twice
    fliers = [stat["fliers"] for stat in stats]
    counts = [len(f) for f in fliers]
    if (not with_data if showfliers is None else showfliers) and sum(counts):
        plot_scatter(*xy(np.repeat(pos, counts), np.concatenate(fliers)), ax=ax, spec=spec, **style["flier"])

    if with_data:
        sizes = [s.size for s in samples]
        # jitter only along the box axis, within the middle half of each box
        jittered = VisualManipulator(seed=seed).jitter(
            np.repeat(pos, sizes).astype(float),
            np.concatenate(samples),
            kind="uniform",
            axis="x",
            strength=np.repeat(width, sizes) / 4,
        )
        unjittered = {"y" if horizontal else "x": np.repeat(pos, sizes)}  # tooltips name the box, not the jitter
        plot_scatter(*xy(jittered.x, jittered.y), ax=ax, spec=spec, _hover_values=unjittered, **style["data"])

    return ax


@plot_function(
    default_spec=BOXPLOT_SPEC,
    channels=[
        Channel("x", categorical=True),
        Channel("ys", kind="vectors", same_length_as="x"),
        Channel("width", kind="scalar_or_vector", required=False, same_length_as="x"),
    ],
    grouping="dodge",
)
def plot_boxplot(
    x: ArrayLike,
    ys: list[ArrayLike],
    width: float | ArrayLike = 0.7,
    ax: Optional[BehavizAxes] = None,
    spec: Optional[PlotSpec] = None,
    **options,
) -> BehavizAxes | BehavizFigure:
    """Box-and-whisker plot with the statistics of matplotlib's ``ax.boxplot``.

    Args:
        x: box positions or category labels, shape (N,). Array-like, or a column
            name when ``data=`` is given.
        ys: N 1-D arrays (ragged lengths allowed), or a 2-D array read as one
            distribution per row.
        width: box width in data units, scalar or one per box.
        data: optional dataframe-like the string channels are resolved against.
        group, hue: split boxes side by side (``hue`` colors them).
        ax: axes to plot on (created if None).
        spec: plot specification.
        **options:
            ``whis`` (1.5): whisker reach in IQRs, or a (low, high) percentile pair.
            ``autorange`` (False): whiskers go to min/max when the IQR is 0.
            ``usermedians``: one median (or None) per box.
            ``showbox``, ``showcaps`` (True), ``showmeans``.
            ``showfliers``: defaults to True, or False when ``with_data``.
            ``capwidth``: cap width in data units, defaults to half of ``width``.
            ``color``: box fill. ``label``: legend entry.
            ``with_data`` (False): also draw every raw point, jittered; ``seed``.
            Styling with ``box_``/``median_``/``whisker_``/``cap_``/``flier_``/
            ``mean_``/``data_`` prefixes (unprefixed kwargs are shared).

    Returns:
        (fig, ax): backend figure and axes handles.

    Raises:
        BehavizDataError: on empty or non-finite data, boxes sharing a position,
            or values <= 0 on a log value axis.

    Example:
        >>> bv.plot_boxplot(["ctrl", "treat"], [ctrl, treat], with_data=True)
    """
    return _draw_boxes("plot_boxplot", False, x, ys, width, ax, spec, **options)


@plot_function(
    default_spec=BOXPLOT_SPEC,
    channels=[
        Channel("y", categorical=True),
        Channel("xs", kind="vectors", same_length_as="y"),
        Channel("height", kind="scalar_or_vector", required=False, same_length_as="y"),
    ],
    grouping="dodge",
)
def plot_hboxplot(
    y: ArrayLike,
    xs: list[ArrayLike],
    height: float | ArrayLike = 0.7,
    ax: Optional[BehavizAxes] = None,
    spec: Optional[PlotSpec] = None,
    **options,
) -> BehavizAxes | BehavizFigure:
    """Horizontal :func:`plot_boxplot`: boxes at ``y``, values along x.

    Args:
        y: box positions or category labels, shape (N,). Array-like, or a column
            name when ``data=`` is given.
        xs: N 1-D arrays (ragged lengths allowed), or a 2-D array read as one
            distribution per row.
        height: box thickness in data units, scalar or one per box.
        ax: axes to plot on (created if None).
        spec: plot specification.
        **options: same as :func:`plot_boxplot`.

    Returns:
        (fig, ax): backend figure and axes handles.

    Example:
        >>> bv.plot_hboxplot(["ctrl", "treat"], [ctrl, treat])
    """
    return _draw_boxes("plot_hboxplot", True, y, xs, height, ax, spec, **options)
