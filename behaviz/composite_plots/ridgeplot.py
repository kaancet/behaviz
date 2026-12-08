import numpy as np
from typing import Optional, Literal
from numpy.typing import ArrayLike

from behaviz.core import BehavizAxes, BehavizFigure, plot_function, plot_line, plot_fill_between, Channel
from behaviz.core.errors import data_error
from behaviz.spec import PlotSpec, AxisSpec, FigureSpec
from behaviz.manipulations import VisualManipulator

from behaviz.composite_plots.styling import split_styles


RIDGE_SPEC = PlotSpec(
    figure=FigureSpec(figsize=(10, 10), dpi=300),
    x=AxisSpec(label="X", unit="", scale="linear"),
    y=AxisSpec(label="Counts", unit="", scale="linear"),
    title="",
)


@plot_function(
    default_spec=RIDGE_SPEC,
    channels=[
        Channel("x", required=True, kind="vector"),
        Channel("ys", required=True, kind="vectors", element_length_as="x", labels_to="y"),
    ],
    grouping="overlay",
)
def plot_ridge(
    x: ArrayLike,
    ys: dict[ArrayLike] | list[ArrayLike],
    normalize: Literal["none", "each", "all"] = "none",
    normalize_method: Literal["constant", "minmax", "baseline", "zscore"] = "constant",
    ax: Optional[BehavizAxes] = None,
    spec: Optional[PlotSpec] = None,
    **overrides,
) -> BehavizAxes | BehavizFigure:
    """Plot a ridge plot from a collection of one-dimensional line plots.

    Args:
        x (ArrayLike):
            Shared x-axis coordinates for all line plots.

        ys (dict[ArrayLike] | list[ArrayLike]):
            Collection of y-values to plot. Each element represents one ridge.
            If a dictionary is provided, only its values are used for plotting,
            and the insertion order determines the stacking order.

        normalize (Literal["none", "each", "all"], optional):
            Controls amplitude normalization.

            - ``"none"``: Plot the original values.
            - ``"each"``: Normalize each line plot dataindependently.
            - ``"all"``: Normalize all line plot data using the global maximum value.

            Defaults to ``"none"``.

        normalize_method (Literal["constant", "minmax", "baseline", "zscore"], optional):
            Method used when normalizing the data. When
            ``normalize="all"``, only ``"constant"`` is supported.
            Defaults to ``"constant"``.

        ax (Optional[BehavizAxes], optional):
            Existing axes to draw on. If ``None``, a new figure and axes are
            created. Defaults to ``None``.

        spec (Optional[PlotSpec], optional):
            Plot specification used to configure figure and axes properties.
            Defaults to ``None``.

        **overrides:
            Additional keyword arguments used to customize plotting styles.
            Style arguments are split into two groups:

            - ``line_*``: Passed to the line plot.
            - ``fill_*``: Passed to the filled region.

            By default:

            - ``linewidth=1`` for lines.
            - ``alpha=0.5`` for fills.

    Returns:
        BehavizAxes | BehavizFigure:
            The axes containing the ridge plot. If a new figure is created,
            the associated figure is created internally by the plotting
            utilities.

    Raises:
        ValueError:
            If an invalid normalization mode is specified.

        ValueError:
            If ``normalize="all"`` is used with a normalization method other
            than ``"constant"``.

        BehavizDataError:
            If ``"constant"`` normalisation would divide by a maximum that is
            not a positive finite number.
    """
    style = split_styles(
        overrides,
        ("line", "fill"),
        defaults={
            "line": {
                "linewidth": 1,
            },
            "fill": {
                "alpha": 0.5,
            },
        },
    )
    vm = VisualManipulator()
    y_pos = np.array([i for i in range(len(ys))])

    # Divisor per ridge for "constant" normalisation, checked before anything is drawn.
    # NaNs are ignored (they stay gaps); a maximum <= 0 would flip the data, inf would flatten it.
    peaks = [None] * len(ys)
    if normalize in ("each", "all") and normalize_method == "constant":
        groups = ys if normalize == "each" else [np.concatenate(ys)] * len(ys)
        peaks = [np.nanmax(g) for g in groups]
        for k, peak in enumerate(peaks):
            if not 0 < peak < np.inf:
                what = f"ys[{k}]" if normalize == "each" else "all ys"
                raise data_error(
                    "plot_ridge",
                    f"cannot normalise by the maximum of {what}: it is {peak}, not a positive finite number.",
                    hint="use normalize='none', or normalize='each' with normalize_method='minmax'.",
                )

    for i, yi in enumerate(ys[::-1]):
        pos = y_pos[::-1][i]
        base_yi = np.ones_like(yi) * pos

        if normalize == "each":
            mnp = vm.normalise(x, yi, kind=normalize_method, normalise_by=peaks[pos], baseline_idx=0)
            x_plot = mnp.x
            y_plot = mnp.y + pos
        elif normalize == "all":
            if normalize_method != "constant":
                raise ValueError("Only constant value normalization can be used with normalize=all")
            mnp = vm.normalise(x, yi, kind=normalize_method, normalise_by=peaks[pos])
            x_plot = mnp.x
            y_plot = mnp.y + pos
        elif normalize == "none":
            x_plot = x
            y_plot = yi + pos
        else:
            raise ValueError(f"{normalize} is an invalid value for normalization, try 'all', 'each' or 'none'")

        # drawn y is offset (and maybe normalised); tooltips show the data
        _, ax = plot_line(x_plot, y_plot, spec=spec, ax=ax, _hover_values={"y": yi}, **style["line"])
        _, ax = plot_fill_between(x_plot, y_plot, base_yi, spec=spec, ax=ax, **style["fill"])

    return ax
