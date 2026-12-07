import numpy as np
from typing import Optional
from numpy.typing import ArrayLike
from scipy import stats

from behaviz.core import BehavizAxes, BehavizFigure, plot_function, plot_scatter, plot_line, plot_fill_between, Channel
from behaviz.core.errors import data_error
from behaviz.spec import PlotSpec, AxisSpec, FigureSpec

from behaviz.composite_plots.styling import split_styles

REGRESSION_SPEC = PlotSpec(
    figure=FigureSpec(figsize=(10, 10), dpi=300),
    x=AxisSpec(scale="linear", spines=["bottom", "left"]),
    y=AxisSpec(scale="linear", spines=["bottom", "left"]),
    title="Regression plot",
)


def fit_polynomial(x: np.ndarray, y: np.ndarray, order: int, ci: Optional[float], n_points: int = 100):
    """Least-squares polynomial fit evaluated on ``n_points`` from min(x) to max(x).

    Returns ``(xs, yhat, lower, upper)``; ``lower``/``upper`` are None when ``ci`` is None.
    The band is the ``ci``% confidence interval of the fitted mean (t distribution).
    """
    X = np.vander(x, order + 1)
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    xs = np.linspace(x.min(), x.max(), n_points)
    Xs = np.vander(xs, order + 1)
    yhat = Xs @ beta
    if ci is None:
        return xs, yhat, None, None
    dof = len(x) - (order + 1)
    s2 = np.sum((y - X @ beta) ** 2) / dof
    se = np.sqrt(s2 * np.sum((Xs @ np.linalg.inv(X.T @ X)) * Xs, axis=1))
    half = stats.t.ppf(0.5 + ci / 200, dof) * se
    return xs, yhat, yhat - half, yhat + half


@plot_function(
    default_spec=REGRESSION_SPEC,
    channels=[Channel("x"), Channel("y", same_length_as="x")],
    grouping="overlay",
)
def plot_regression(
    x: ArrayLike,
    y: ArrayLike,
    order: int = 1,
    ci: Optional[float] = 95,
    ax: Optional[BehavizAxes] = None,
    spec: Optional[PlotSpec] = None,
    **overrides,
) -> BehavizAxes | BehavizFigure:
    """Scatter of ``(x, y)`` with a least-squares polynomial fit and its confidence band.

    The fit line spans min(x) to max(x) only. With ``hue=``/``group=`` each series
    gets its own fit.

    Args:
        x, y: the points, shape (N,). Array-like, or column names when ``data=`` is given.
        order: polynomial order of the fit (1 = straight line).
        ci: confidence level (%) of the band around the fitted mean; None for no band.
        data: optional dataframe-like the string channels are resolved against.
        ax: axes to plot on (created if None).
        spec: plot specification.
        **overrides: styling routed per component with ``scatter_``/``line_``/``band_``
            prefixes (unprefixed kwargs are shared). ``label`` goes on the scatter only.

    Returns:
        (fig, ax): backend figure and axes handles.

    Raises:
        BehavizDataError: on NaN/inf, fewer than ``order + 2`` distinct x values,
            or ``ci`` outside (0, 100).

    Example:
        >>> bv.plot_regression("rt", "accuracy", data=df, order=2)
    """
    x, y = x.astype(float), y.astype(float)
    if not (np.isfinite(x).all() and np.isfinite(y).all()):
        raise data_error("plot_regression", "x or y has NaN or inf.", hint="drop missing/inf rows first.")
    if not isinstance(order, (int, np.integer)) or order < 1:
        raise data_error("plot_regression", f"`order` must be an integer >= 1, got {order!r}.")
    if len(np.unique(x)) < order + 2:
        raise data_error(
            "plot_regression",
            f"an order-{order} fit with a confidence band needs at least {order + 2} distinct x values.",
            details={"x": x},
        )
    if ci is not None and not 0 < ci < 100:
        raise data_error("plot_regression", f"`ci` must be between 0 and 100 (exclusive), got {ci!r}.")

    label = overrides.pop("label", None)
    style = split_styles(
        overrides,
        components=("scatter", "line", "band"),
        defaults={
            "scatter": {"color": "#4F8CD6", "alpha": 0.7},
            "line": {"color": "#011630", "linewidth": 3},
            "band": {"color": "#011630", "alpha": 0.2, "linewidth": 0},
        },
    )
    if label is not None:
        style["scatter"]["label"] = label

    xs, yhat, lower, upper = fit_polynomial(x, y, order, ci)
    plot_scatter(x, y, ax=ax, spec=spec, **style["scatter"])
    if ci is not None:
        plot_fill_between(xs, lower, upper, ax=ax, spec=spec, **style["band"])
    plot_line(xs, yhat, ax=ax, spec=spec, **style["line"])
    return ax
