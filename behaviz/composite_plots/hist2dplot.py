import numpy as np
from typing import Optional
from numpy.typing import ArrayLike
from scipy.stats import gaussian_kde

from behaviz.core import BehavizAxes, BehavizFigure, plot_function, Channel
from behaviz.core.core import plot_image, plot_hexbin, plot_contour
from behaviz.core.errors import data_error
from behaviz.spec import PlotSpec, AxisSpec, FigureSpec
from behaviz.spec.colorbar_spec import ColorbarSpec

HIST2D_SPEC = PlotSpec(
    figure=FigureSpec(figsize=(10, 10), dpi=300),
    x=AxisSpec(scale="linear", spines=["bottom", "left"]),
    y=AxisSpec(scale="linear", spines=["bottom", "left"]),
    title="2-D distribution",
)

_KDE_GRID = 100  # ponytail: fixed kde grid resolution per axis; expose if someone needs it
_KDE_CUT = 3  # kde grid extends this many bandwidths past the data, as seaborn does


@plot_function(
    default_spec=HIST2D_SPEC,
    channels=[Channel("x"), Channel("y", same_length_as="x")],
    grouping="overlay",
)
def plot_hist2d(
    x: ArrayLike,
    y: ArrayLike,
    kind: str = "hist",
    bins: int | tuple[int, int] = 20,
    levels: int | ArrayLike = 10,
    bw_method: Optional[str | float] = None,
    cmap: str = "viridis",
    colorbar: bool | str | ColorbarSpec = False,
    ax: Optional[BehavizAxes] = None,
    spec: Optional[PlotSpec] = None,
    **overrides,
) -> BehavizAxes | BehavizFigure:
    """2-D distribution of ``(x, y)`` points as a histogram, hexbin or KDE.

    - ``"hist"``: counts in ``bins`` equal-width rectangular bins spanning the data
      (``np.histogram2d``; the last bin includes its right edge), drawn as an image.
    - ``"hex"``: counts in hexagons, ``bins`` hexagons across x (``plot_hexbin``).
    - ``"kde"``: Gaussian KDE density as filled contours (``plot_contour``) on a grid
      reaching 3 bandwidths past the data. With ``color=`` (or ``hue=``/``group=``)
      it draws contour lines in that colour instead, so groups don't cover each other.
      Each group's density is its own (it integrates to 1, whatever the group's size)
      with its own levels, so line heights are not comparable across groups.

    Args:
        x, y: the points, shape (N,). Array-like, or column names when ``data=`` is given.
        kind: ``"hist"``, ``"hex"`` or ``"kde"``.
        bins: ``"hist"``: bins per axis, an int or ``(nx, ny)``. ``"hex"``: hexagons across x.
        levels: ``"kde"`` only — number of contour levels or the level values.
        bw_method: ``"kde"`` only — passed to ``scipy.stats.gaussian_kde``.
        cmap: matplotlib colormap name.
        colorbar: add a colorbar — ``True`` / ``str`` / ``ColorbarSpec``.
        data: optional dataframe-like the string channels are resolved against.
        ax: axes to plot on (created if None).
        spec: plot specification.
        **overrides: styling forwarded to the underlying plot.

    Returns:
        (fig, ax): backend figure and axes handles.

    Raises:
        BehavizDataError: on NaN/inf, an unknown ``kind``, bad ``bins``, a non-linear
            axis scale for ``"hist"``/``"hex"``, ``color``/``hue``/``group`` with
            ``"hist"``/``"hex"`` (overlaid groups would hide each other), or points
            with no spread for ``"kde"``.

    Example:
        >>> bv.plot_hist2d("rt", "accuracy", data=df, kind="kde", colorbar="density")
    """
    x, y = x.astype(float), y.astype(float)
    if not (np.isfinite(x).all() and np.isfinite(y).all()):
        raise data_error("plot_hist2d", "x or y has NaN or inf.", hint="drop missing/inf rows first.")
    if kind not in ("hist", "hex", "kde"):
        raise data_error("plot_hist2d", f"`kind` must be 'hist', 'hex' or 'kde', got {kind!r}.")
    if kind != "kde" and (spec.x.scale != "linear" or spec.y.scale != "linear"):
        raise data_error(
            "plot_hist2d",
            f"kind={kind!r} bins in linear space, so it needs linear axes "
            f"(got x={spec.x.scale!r}, y={spec.y.scale!r}).",
        )
    # hue=/group= always arrive as a per-series color=
    if kind != "kde" and "color" in overrides:
        raise data_error(
            "plot_hist2d",
            f"color=, hue= and group= work with kind='kde' only; kind={kind!r} groups would cover each other.",
        )
    nb = np.atleast_1d(bins)
    if kind == "hist" and nb.size == 1:
        nb = np.repeat(nb, 2)
    if nb.size != (2 if kind == "hist" else 1) or not all(isinstance(b, (int, np.integer)) and b >= 1 for b in nb.tolist()):
        raise data_error("plot_hist2d", f"`bins` must be a positive int (or (nx, ny) for 'hist'), got {bins!r}.")

    if kind == "hist":
        counts, xe, ye = np.histogram2d(x, y, bins=nb.tolist())
        # histogram2d indexes [x_bin, y_bin]; an image's rows run along y
        plot_image(counts.T, extent=(xe[0], xe[-1], ye[0], ye[-1]), origin="lower", cmap=cmap,
                   colorbar=colorbar, ax=ax, spec=spec, **overrides)
    elif kind == "hex":
        plot_hexbin(x, y, gridsize=int(nb[0]), cmap=cmap, colorbar=colorbar, ax=ax, spec=spec, **overrides)
    else:
        try:
            if len(x) < 2:  # scipy raises a raw ValueError for this one
                raise np.linalg.LinAlgError
            kde = gaussian_kde(np.vstack([x, y]), bw_method=bw_method)
        except np.linalg.LinAlgError:
            raise data_error("plot_hist2d", "kind='kde' needs points that spread in both x and y.") from None
        bw = np.sqrt(np.diag(kde.covariance))
        gx = np.linspace(x.min() - _KDE_CUT * bw[0], x.max() + _KDE_CUT * bw[0], _KDE_GRID)
        gy = np.linspace(y.min() - _KDE_CUT * bw[1], y.max() + _KDE_CUT * bw[1], _KDE_GRID)
        X, Y = np.meshgrid(gx, gy)
        density = kde(np.vstack([X.ravel(), Y.ravel()])).reshape(X.shape)
        plot_contour(density, x=gx, y=gy, levels=levels, filled="color" not in overrides, cmap=cmap,
                     colorbar=colorbar, ax=ax, spec=spec, **overrides)
    return ax
