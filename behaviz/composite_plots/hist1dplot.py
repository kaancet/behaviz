import warnings
import numpy as np
from typing import Optional
from numpy.typing import ArrayLike
from scipy.stats import gaussian_kde

from behaviz.core.errors import data_error
from behaviz.io import twinx
from behaviz.core import BehavizAxes, BehavizFigure, plot_function, plot_bar, plot_line, Channel
from behaviz.spec import PlotSpec, AxisSpec, FigureSpec
from behaviz.core.axis import set_yaxis

from behaviz.composite_plots.styling import split_styles


HIST1D_SPEC = PlotSpec(
    figure=FigureSpec(figsize=(10, 10), dpi=300),
    x=AxisSpec(label="X", unit="", scale="linear"),
    y=AxisSpec(label="Counts", unit="", scale="linear"),
    title="Distribution plot",
)


@plot_function(
    default_spec=HIST1D_SPEC,
    channels=[Channel("values", required=True, kind="vector")],
    grouping="overlay",
)
def plot_hist1d(
    values: ArrayLike,
    bins: float | ArrayLike,
    pdf: bool = False,
    cdf: bool = False,
    ax: Optional[BehavizAxes] = None,
    spec: Optional[PlotSpec] = None,
    **overrides,
) -> BehavizAxes | BehavizFigure:
    """1-D histogram of raw samples, with an optional density (KDE) curve.

    Args:
        values (ArrayLike): the raw samples to bin, shape (N,). Array-like, or a column
            name when ``data=`` is given.
        bin_width: histogram bin width in data units.
        pdf (bool, Optional): also draw a Gaussian-KDE curve on a twin axis. Defaults to False
        cdf (bool, Optional): draw the cdf. Defaults to False
        data: optional dataframe-like the string channel is resolved against.
        ax: axes to plot on (created if None).
        spec: plot specification.
        **overrides: styling routed per component with ``bar_``/``line_``
            prefixes (unprefixed kwargs are shared).

    Returns:
        (fig, ax): backend figure and axes handles.

    Raises:
        BehavizDataError: if ``values`` is not a numeric 1-D sequence.

    Example:
        >>> bv.plot_hist1d(reaction_times, bin_width=25, density=True)
    """
    style = split_styles(
        overrides,
        components=("hist", "pdf", "cdf"),
        defaults={
            "hist": {
                "color": "#4F8CD6",
                "linewidth": 0.75,
                "edgecolor": "#FFFFFF",
            },
            "pdf": {
                "color": "#FBBE3B",
                "linewidth": 4,
            },
            "cdf": {
                "color": "#D282BE",
                "linewidth": 4,
            },
        },
    )

    step = overrides.pop("density_step", None)

    if not np.isfinite(values).all():
        raise data_error("plot_hist1d", message="values has NaN or inf.", hint="drop missing/inf rows first.")

    # make bins
    data_min = np.nanmin(values)
    data_max = np.nanmax(values)
    if np.ndim(bins) == 0:
        bin_edges = np.arange(data_min, data_max + bins, bins)
        bin_edges[-1] = max(bin_edges[-1], data_max)  # rounding must not drop the max
    else:
        if len(bins) < 2:
            raise data_error(
                func="plot_hist1d",
                message="when providing an array of bin edges, there should be at least 2 elements",
                details={"bins": bins},
            )

        bin_edges = np.asarray(bins)

    outside = np.sum((values < bin_edges[0]) | (values > bin_edges[-1]))
    if outside:
        warnings.warn(f"plot_hist1d: {outside} of {len(values)} values fall outside the bins, not counted.")

    counts, bin_edges = np.histogram(values, bins=bin_edges)
    widths = np.diff(bin_edges)
    centers = bin_edges[:-1] + widths / 2
    _, ax = plot_bar(centers, counts, width=widths, ax=ax, spec=spec, **style["hist"])

    if pdf or cdf:
        dx = step if step is not None else widths[0]
        kernel = gaussian_kde(values)
        x = np.arange(data_min, data_max + dx, dx)
        twin_spec = spec.with_title("")

        if pdf:
            plot_line(x, kernel(x), ax=twinx(ax), spec=twin_spec.with_ylabel("Probability density"), **style["pdf"])

        if cdf:
            cumul = np.array([kernel.integrate_box_1d(-np.inf, xi) for xi in x])
            cdf_ax = twinx(ax)
            plot_line(x, cumul, ax=cdf_ax, spec=twin_spec.with_ylabel("Cumulative probability"), **style["cdf"])
            if pdf:
                set_yaxis(ax=cdf_ax, spines=["right"], spine_offset=80)

    return ax
