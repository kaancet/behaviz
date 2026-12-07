"""
Tests for the core plot functions in behaviz/core/core.py:
  plot_line, plot_scatter, plot_errorbar,
  plot_violin, plot_step, plot_bar
"""

import numpy as np
import pytest
import behaviz as bv
from behaviz import BehavizDataError
import matplotlib.figure
import matplotlib.pyplot as plt

from behaviz.core import (
    plot_line,
    plot_scatter,
    plot_errorbar,
    plot_violin,
    plot_step,
    plot_bar,
)
from behaviz.spec import PlotSpec, AxisSpec
from behaviz.core import get_renderer


# ── helpers ─────────────────────────────────────────────────────────────────
def _is_figure(obj):
    r = get_renderer()
    if r.name == "matplotlib":
        return isinstance(obj, matplotlib.figure.Figure)
    elif r.name == "bokeh":
        print("Not yet implemented")


def _is_axes(obj):
    r = get_renderer()
    if r.name == "matplotlib":
        return isinstance(obj, plt.Axes)
    elif r.name == "bokeh":
        print("Not yet implemented")


# =========
# plot_line
# =========
class TestPlotLine:
    def test_returns(self, xy):
        x, y = xy
        result_f, result_ax = plot_line(x, y)
        assert _is_figure(result_f)
        assert _is_axes(result_ax)

    def test_returns_with_axes(self, xy, existing_ax):
        x, y = xy
        _, ax = existing_ax
        result_f, result_ax = plot_line(x, y, ax=ax)
        assert _is_figure(result_f)
        assert _is_axes(result_ax)

    def test_adds_a_line(self, xy, existing_ax):
        x, y = xy
        _, ax = existing_ax
        plot_line(x, y, ax=ax)
        assert len(ax.lines) == 1

    def test_shape_mismatch_raises(self):
        x = np.array([1, 2, 3])
        y = np.array([1, 2])
        with pytest.raises(BehavizDataError):
            plot_line(x, y)

    def test_accepts_spec(self, xy):
        x, y = xy
        spec = PlotSpec.from_labels("Time", "Value", xunit="s")
        result_f, result_ax = plot_line(x, y, spec=spec)
        assert _is_figure(result_f)


# ============
# plot_scatter
# ============
class TestPlotScatter:
    def test_returns(self, xy):
        x, y = xy
        result_f, result_ax = plot_scatter(x, y)
        assert _is_figure(result_f)
        assert _is_axes(result_ax)

    def test_returns_with_axes(self, xy, existing_ax):
        x, y = xy
        _, ax = existing_ax
        result_f, result_ax = plot_scatter(x, y, ax=ax)
        assert _is_figure(result_f)
        assert _is_axes(result_ax)

    def test_shape_mismatch_raises(self):
        with pytest.raises(BehavizDataError):
            plot_scatter(np.array([1, 2, 3]), np.array([1, 2]))


# =============
# plot_errorbar
# =============
class TestPlotErrorbar:
    def test_returns(self, xy_err):
        x, y, err = xy_err
        result_f, result_ax = plot_errorbar(x, y, err)
        assert _is_figure(result_f)
        assert _is_axes(result_ax)

    def test_returns_with_axes(self, xy_err, existing_ax):
        x, y, err = xy_err
        _, ax = existing_ax
        result_f, result_ax = plot_errorbar(x, y, err, ax=ax)
        assert _is_figure(result_f)
        assert _is_axes(result_ax)

    def test_asymmetric_2row_errors(self, xy_err_2row, existing_ax):
        x, y, err = xy_err_2row
        _, ax = existing_ax
        result_f, result_ax = plot_errorbar(x, y, err, ax=ax)
        assert _is_axes(result_ax)

    def test_xy_shape_mismatch_raises(self):
        x = np.array([1, 2, 3])
        y = np.array([1, 2])
        err = np.array([0.1, 0.1])
        with pytest.raises(BehavizDataError):
            plot_errorbar(x, y, err)


# BUG #19: image cells sit at the same data coordinates on both backends.
@pytest.mark.parametrize("backend", ["matplotlib", "bokeh"])
@pytest.mark.parametrize("origin", ["upper", "lower"])
@pytest.mark.parametrize("extent", [None, (1, 4, 1, 4), (4, 1, 4, 1)])
def test_image_cells_match_imshow_semantics(backend, origin, extent):
    data = np.arange(6.0).reshape(2, 3)
    left, right, bottom, top = extent or ((-0.5, 2.5, 1.5, -0.5) if origin == "upper" else (-0.5, 2.5, -0.5, 1.5))
    bv.set_renderer(backend)
    try:
        _, ax = bv.plot_image(data, extent=extent, origin=origin)
        for i, j in np.ndindex(2, 3):
            x = left + (j + 0.5) * (right - left) / 3
            row_from_bottom = i if origin == "lower" else 1 - i
            y = bottom + (row_from_bottom + 0.5) * (top - bottom) / 2
            if backend == "matplotlib":
                ax.figure.canvas.draw()
                dx, dy = ax.transData.transform((x, y))
                event = type("E", (), {"x": dx, "y": dy, "inaxes": ax})()
                got = ax.images[0].get_cursor_data(event)
                inverted = (ax.xaxis_inverted(), ax.yaxis_inverted())
            else:
                g = ax.renderers[0]
                img = np.asarray(g.data_source.data["image"][0])
                got = img[int((y - g.glyph.y) / g.glyph.dh * 2), int((x - g.glyph.x) / g.glyph.dw * 3)]
                inverted = (bool(ax.x_range.flipped), bool(ax.y_range.flipped))
            assert got == data[i, j], (i, j)
        assert inverted == (left > right, bottom > top)
    finally:
        bv.set_renderer("matplotlib")


def test_image_rejects_degenerate_extent():
    with pytest.raises(BehavizDataError):
        bv.plot_image(np.ones((2, 2)), extent=(0, 0, 0, 1))


# ── plot_contour ────────────────────────────────────────────────────────────
def _contour_grid():
    x = np.linspace(-2, 3, 31)
    y = np.linspace(-1, 1.5, 23)
    X, Y = np.meshgrid(x, y)
    return np.round(np.exp(-(X**2) - 2 * Y**2) - 0.6 * np.exp(-((X - 1.5) ** 2) - 4 * (Y - 0.5) ** 2), 1), x, y


def _drawn_contour(backend, filled, **kw):
    """(levels, colours, per-level vertex arrays) as drawn."""
    from matplotlib.colors import to_hex

    z, x, y = _contour_grid()
    bv.set_renderer(backend)
    try:
        _, ax = bv.plot_contour(z, x=x, y=y, filled=filled, **kw)
    finally:
        bv.set_renderer("matplotlib")
    if backend == "matplotlib":
        cs = ax.collections[-1]
        ax.figure.canvas.draw()
        cols = cs.get_facecolor() if filled else cs.get_edgecolor()
        pts = [p.vertices[p.codes != 79] if p.codes is not None else p.vertices for p in cs.get_paths()]
        return list(cs.levels), [to_hex(c, keep_alpha=True) for c in cols], pts
    r = ax.renderers[-1]
    d = (r.fill_renderer if filled else r.line_renderer).data_source.data
    flat = lambda v: np.concatenate([np.ravel(np.asarray(a, float)) for a in np.ravel(np.asarray(v, dtype=object))]) if len(v) else np.empty(0)  # noqa: E731
    pts = [np.column_stack([flat(xs), flat(ys)]) for xs, ys in zip(d["xs"], d["ys"])]
    pts = [p[~np.isnan(p[:, 0])] for p in pts]
    return list(r.levels), list(d["fill_color" if filled else "line_color"]), pts


@pytest.mark.parametrize("filled", [False, True])
def test_contour_same_levels_colours_and_positions_on_both_backends(filled):
    from scipy.interpolate import RegularGridInterpolator

    z, x, y = _contour_grid()
    interp = RegularGridInterpolator((y, x), z)
    lm, cm, pm = _drawn_contour("matplotlib", filled)
    lb, cb, pb = _drawn_contour("bokeh", filled)
    assert np.allclose(lm, lb)
    assert cm == cb
    for k, (a, b) in enumerate(zip(pm, pb)):
        for pts in (a, b):
            if not len(pts):
                continue
            zz = interp(pts[:, ::-1])
            if filled:  # every band vertex lies within its band
                assert np.all((zz >= lm[k] - 1e-9) & (zz <= lm[k + 1] + 1e-9))
            else:  # every line vertex lies on its level
                assert np.allclose(zz, lm[k], atol=1e-9)
        if not filled:
            assert {tuple(v) for v in np.round(a, 9)} == {tuple(v) for v in np.round(b, 9)}


def test_contour_bokeh_fills_cells_on_lowest_level():
    # data minimum sits exactly on levels[0]: matplotlib fills it, so must bokeh
    z, _, _ = _contour_grid()
    levels = [z.min(), 0.0, 0.5, 1.0]
    _, _, pm = _drawn_contour("matplotlib", True, levels=levels)
    _, _, pb = _drawn_contour("bokeh", True, levels=levels)
    assert len(pm[0]) and {tuple(v) for v in np.round(pm[0], 9)} == {tuple(v) for v in np.round(pb[0], 9)}


def test_contour_rejects_bad_input():
    z, x, _ = _contour_grid()
    for kw in (dict(z=z[:1]), dict(z=z, x=x[:-1]), dict(z=z, x=x[::-1][np.r_[1, 0, 2:31]]), dict(z=z, levels=[1, 0.5])):
        with pytest.raises(BehavizDataError):
            bv.plot_contour(**kw)


def test_contour_bokeh_bilog_raises():
    z, x, y = _contour_grid()
    bv.set_renderer("bokeh")
    try:
        with pytest.raises(NotImplementedError):
            bv.plot_contour(z, x=x, y=y, spec=PlotSpec(y=AxisSpec(scale="bilog")))
    finally:
        bv.set_renderer("matplotlib")
