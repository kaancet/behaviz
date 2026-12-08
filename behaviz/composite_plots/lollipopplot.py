import numpy as np
from typing import Optional
from numpy.typing import ArrayLike

from behaviz.core import BehavizAxes, BehavizFigure, plot_function, plot_line, plot_scatter, Channel
from behaviz.spec import PlotSpec, AxisSpec, FigureSpec

from behaviz.composite_plots.styling import split_styles

LOLLIPOP_SPEC = PlotSpec(
    figure=FigureSpec(figsize=(10, 10), dpi=300),
    x=AxisSpec(scale="linear", spines=["bottom", "left"]),
    y=AxisSpec(scale="linear", spines=["bottom", "left"]),
    title="Lollipop plot",
)


@plot_function(
    default_spec=LOLLIPOP_SPEC,
    channels=[Channel("x", categorical=True), Channel("y", same_length_as="x")],
)
def plot_lollipop(
    x: ArrayLike,
    y: ArrayLike,
    ax: Optional[BehavizAxes] = None,
    spec: Optional[PlotSpec] = None,
    **overrides,
) -> BehavizAxes | BehavizFigure:
    """Lollipop plot: a thin stem with a dot at each value.

    Args:
        x: stem positions, shape (N,). Array-like, or a column name when
            ``data=`` is given.
        y: stem heights, shape (N,). Same accepted types as ``x``.
        data: optional dataframe-like the string channels are resolved against.
        ax: axes to plot on (created if None).
        spec: plot specification.
        **overrides: styling routed per component with ``stem_``/``head_``
            prefixes (unprefixed kwargs are shared).

    Returns:
        (fig, ax): backend figure and axes handles.

    Raises:
        BehavizDataError: if shapes or types are inconsistent.

    Example:
        >>> bv.plot_lollipop(range(5), counts, head_s=60)
    """
    style = split_styles(
        overrides,
        ("stem", "head"),
        defaults={
            "stem": {
                "color": "#000000",
                "linewidth": 2,
            },
            "head": {
                "s": 40,
                "color": "#FFFFFF",
                "edgecolor": "#000000",
                "zorder": 3,  # matplotlib draws lines above dots otherwise
            },
        },
    )

    # there might be bottom. for the stems, we need to offset the heads accordingly
    bottom = style["stem"].pop("bottom", 0) + np.zeros(len(y))
    top = bottom + y
    gap = np.full(len(y), np.nan)
    stem_x = np.column_stack([x, x, gap]).ravel()
    stem_y = np.column_stack([bottom, top, gap]).ravel()
    _, ax = plot_line(stem_x, stem_y, ax=ax, spec=spec, **style["stem"])
    _, ax = plot_scatter(x, top, ax=ax, spec=spec, _hover_values={"y": y}, **style["head"])

    return ax
