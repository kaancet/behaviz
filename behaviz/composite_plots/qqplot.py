import numpy as np
from typing import Any, Optional
from numpy.typing import ArrayLike
from scipy import stats

from behaviz.core import BehavizAxes, BehavizFigure, plot_function, plot_scatter, plot_line, Channel
from behaviz.core.errors import data_error
from behaviz.spec import PlotSpec, AxisSpec, FigureSpec

from behaviz.composite_plots.styling import split_styles

QQ_SPEC = PlotSpec(
    figure=FigureSpec(figsize=(10, 10), dpi=300),
    x=AxisSpec(label="Theoretical quantiles", scale="linear", spines=["bottom", "left"]),
    y=AxisSpec(label="Sample quantiles", scale="linear", spines=["bottom", "left"]),
    title="Q-Q plot",
)


@plot_function(
    default_spec=QQ_SPEC,
    channels=[Channel("values")],
    grouping="overlay",
)
def plot_qq(
    values: ArrayLike,
    dist: str | Any = "norm",
    line: Optional[str] = "fit",
    ax: Optional[BehavizAxes] = None,
    spec: Optional[PlotSpec] = None,
    **overrides,
) -> BehavizAxes | BehavizFigure:
    """Q-Q plot: sorted samples against the matching quantiles of a distribution.

    Points come from ``scipy.stats.probplot`` (Filliben plotting positions).

    Args:
        values: the raw samples, shape (N,). Array-like, or a column name when ``data=`` is given.
        dist: a ``scipy.stats`` distribution name (``"norm"``, ``"expon"``…) or a frozen
            distribution, e.g. ``stats.t(df=5)``, to fix its shape parameters.
        line: reference line — ``"fit"`` (least-squares line through the points),
            ``"identity"`` (y = x) or None.
        data: optional dataframe-like the string channel is resolved against.
        ax: axes to plot on (created if None).
        spec: plot specification.
        **overrides: styling routed per component with ``scatter_``/``line_`` prefixes
            (unprefixed kwargs are shared). ``label`` goes on the scatter only.

    Returns:
        (fig, ax): backend figure and axes handles.

    Raises:
        BehavizDataError: on NaN/inf, fewer than 2 values, an unknown ``dist`` or ``line``.

    Example:
        >>> bv.plot_qq(residuals, line="fit")
    """
    values = values.astype(float)
    if not np.isfinite(values).all():
        raise data_error("plot_qq", "values has NaN or inf.", hint="drop missing/inf rows first.")
    if len(values) < 2:
        raise data_error("plot_qq", "needs at least 2 values.", details={"values": values})
    if line not in ("fit", "identity", None):
        raise data_error("plot_qq", f"`line` must be 'fit', 'identity' or None, got {line!r}.")
    if isinstance(dist, str) and not hasattr(getattr(stats, dist, None), "ppf"):
        raise data_error("plot_qq", f"`dist` {dist!r} is not a scipy.stats distribution.")

    label = overrides.pop("label", None)
    style = split_styles(
        overrides,
        components=("scatter", "line"),
        defaults={
            "scatter": {"color": "#4F8CD6", "alpha": 0.7},
            "line": {"color": "#011630", "linewidth": 2},
        },
    )
    if label is not None:
        style["scatter"]["label"] = label

    (theoretical, sample), (slope, intercept, _) = stats.probplot(values, dist=dist)
    plot_scatter(theoretical, sample, ax=ax, spec=spec, **style["scatter"])
    if line == "fit":
        ends = np.array([theoretical[0], theoretical[-1]])
        plot_line(ends, slope * ends + intercept, ax=ax, spec=spec, **style["line"])
    elif line == "identity":
        ends = np.array([min(theoretical[0], sample[0]), max(theoretical[-1], sample[-1])])
        plot_line(ends, ends, ax=ax, spec=spec, **style["line"])
    return ax
