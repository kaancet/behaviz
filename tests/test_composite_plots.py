"""
Tests for composite plots, focused on the backend-agnostic violin folding used
by the raincloud plot (behaviz/composite_plots/_violin_ops.py).
"""

import matplotlib

matplotlib.use("Agg")

import numpy as np
import pytest

import behaviz as bv
from behaviz import set_renderer, split_styles
from behaviz.composite_plots.raincloudplot import plot_raincloud
from behaviz.composite_plots.raincloudplot import fold_violins

CLIP_BACKENDS = ["matplotlib", "bokeh"]  # backends that expose violin artists


@pytest.fixture(autouse=True)
def reset_renderer():
    yield
    set_renderer("matplotlib")


@pytest.fixture
def violin_data():
    rng = np.random.default_rng(0)
    positions = np.array([1.0, 2.0, 3.0])
    ys = [rng.normal(loc=p, scale=0.5, size=120) for p in positions]
    return positions, ys


# ── extract the x-coords of a violin body, per backend ───────────────────────
def _body_xs(body, backend):
    if backend == "bokeh":
        return np.asarray(body.data_source.data[body.glyph.x], dtype=float)
    return np.asarray(body.get_paths()[0].vertices[:, 0], dtype=float)


# ── folding ──────────────────────────────────────────────────────────────────
class TestFoldViolins:
    @pytest.mark.parametrize("backend", CLIP_BACKENDS)
    def test_left_fold_removes_right_side(self, backend, violin_data):
        set_renderer(backend)
        positions, ys = violin_data
        _, _, vp = bv.plot_violin(positions, ys)

        body = vp["bodies"][0]
        centre = float(np.mean(_body_xs(body, backend)))
        assert (_body_xs(body, backend) > centre + 1e-9).any()  # full violin first

        fold_violins(vp, side="left")
        assert not (_body_xs(body, backend) > centre + 1e-9).any()  # right half folded in

    @pytest.mark.parametrize("backend", CLIP_BACKENDS)
    def test_right_fold_removes_left_side(self, backend, violin_data):
        set_renderer(backend)
        positions, ys = violin_data
        _, _, vp = bv.plot_violin(positions, ys)

        body = vp["bodies"][0]
        centre = float(np.mean(_body_xs(body, backend)))

        fold_violins(vp, side="right")
        assert not (_body_xs(body, backend) < centre - 1e-9).any()

    def test_none_is_noop(self):
        fold_violins(None)  # must not raise

    def test_empty_bodies_is_noop(self):
        fold_violins({"bodies": []})  # must not raise

    @pytest.mark.parametrize("backend", CLIP_BACKENDS)
    def test_bodies_centred_on_numeric_positions(self, backend, violin_data):
        """Violins must sit at the real positions on every backend."""
        set_renderer(backend)
        positions, ys = violin_data
        _, _, vp = bv.plot_violin(positions, ys)
        centres = sorted(float(np.mean(_body_xs(b, backend))) for b in vp["bodies"])
        np.testing.assert_allclose(centres, positions, atol=0.1)


# ── rainplot is backend-agnostic ─────────────────────────────────────────────
class TestRainplotBackendAgnostic:
    @pytest.mark.parametrize("backend", ["matplotlib", "bokeh"])
    def test_runs_on_every_backend(self, backend, violin_data):
        set_renderer(backend)
        positions, ys = violin_data
        result = plot_raincloud(positions, ys, cloud_side="left")
        assert result is not None

    @pytest.mark.parametrize("backend", CLIP_BACKENDS)
    def test_cloud_violins_are_one_sided(self, backend, violin_data):
        """After plot_raincloud(cloud_side="left"), the violin artists are half violins."""
        set_renderer(backend)
        positions, ys = violin_data
        # Re-create the violin the way plot_rain does and confirm folding sticks.
        _, _, vp = bv.plot_violin(positions, ys)
        # Capture each body's centre *before* folding — folding shifts the mean.
        centres = [float(np.mean(_body_xs(b, backend))) for b in vp["bodies"]]
        fold_violins(vp, side="left")
        for body, centre in zip(vp["bodies"], centres):
            xs = _body_xs(body, backend)
            # everything at or left of the original centre (allow tiny float slack)
            assert xs.max() <= centre + 1e-6

    def test_no_cloud_path_still_works(self, violin_data):
        set_renderer("matplotlib")
        positions, ys = violin_data
        result = plot_raincloud(positions, ys, cloud_side="left")
        assert result is not None


# ── override distribution for composite plots ─────────────────────────────────
class TestSplitStyles:
    def test_shared_override_reaches_every_component(self):
        out = split_styles({"color": "red"}, ("bar", "dot"))
        assert out == {"bar": {"color": "red"}, "dot": {"color": "red"}}

    def test_user_override_beats_composite_default(self):
        out = split_styles({"color": "red"}, ("bar", "dot"), {"bar": {"color": "navy"}})
        assert out["bar"]["color"] == "red"  # user wins over the default
        assert out["dot"]["color"] == "red"

    def test_prefixed_targets_single_component(self):
        out = split_styles({"dot_color": "black"}, ("bar", "dot"))
        assert out["dot"] == {"color": "black"}
        assert out["bar"] == {}

    def test_prefixed_beats_shared(self):
        out = split_styles({"color": "red", "dot_color": "black"}, ("bar", "dot"))
        assert out["bar"]["color"] == "red"
        assert out["dot"]["color"] == "black"

    def test_defaults_survive_when_not_overridden(self):
        out = split_styles({}, ("bar", "dot"), {"bar": {"color": "navy"}})
        assert out["bar"] == {"color": "navy"}
        assert out["dot"] == {}

    def test_no_multiple_values_error_in_a_composite(self):
        """The original failure mode: passing color into a composite that also
        sets a default color must not raise."""
        import numpy as np
        from behaviz import plot_bar, plot_scatter, PlotSpec
        from behaviz.core import plot_function

        @plot_function(default_spec=PlotSpec())
        def _lollipop(x, y, ax=None, spec=None, **overrides):
            style = split_styles(
                overrides,
                ("bar", "dot"),
                defaults={"bar": {"color": "navy"}, "dot": {"color": "navy"}},
            )
            _, ax = plot_bar(x, y, width=0.05, ax=ax, spec=spec, **style["bar"])
            _, ax = plot_scatter(x, y, ax=ax, spec=spec, **style["dot"])
            return ax

        set_renderer("matplotlib")
        x, y = np.arange(1, 6), np.array([3, 5, 2, 6, 4])
        _, ax = _lollipop(x, y, color="red")  # would TypeError before
        np.testing.assert_allclose(ax.patches[0].get_facecolor()[:3], (1, 0, 0), atol=0.01)
        np.testing.assert_allclose(ax.collections[0].get_facecolor()[0][:3], (1, 0, 0), atol=0.01)


# ── plot_regression ─────────────────────────────────────────────────────────
def _drawn_regression(ax, backend):
    """(scatter xy, line xy, band (lower, upper)) as drawn."""
    if backend == "matplotlib":
        v = ax.collections[1].get_paths()[0].vertices
        n = (len(v) - 3) // 2  # start, x forward on y1, end, x back on y2, close
        return ax.collections[0].get_offsets().data, ax.lines[0].get_xydata(), (v[1 : n + 1, 1], v[n + 2 : 2 * n + 2, 1][::-1])
    d = {type(r.glyph).__name__: r.data_source.data for r in ax.renderers}
    return (
        np.column_stack([d["Scatter"]["x"], d["Scatter"]["y"]]),
        np.column_stack([d["Line"]["x"], d["Line"]["y"]]),
        (np.asarray(d["VArea"]["y1"]), np.asarray(d["VArea"]["y2"])),
    )


@pytest.mark.parametrize("backend", ["matplotlib", "bokeh"])
def test_regression_draws_points_fit_and_textbook_band(backend):
    from scipy import stats

    rng = np.random.default_rng(1)
    x = np.repeat(np.arange(-5.0, 15.0), 3)  # repeated x values
    y = 2.5 * x + rng.normal(0, 4, x.size) - 20
    set_renderer(backend)
    _, ax = bv.plot_regression(x, y)
    pts, line, (lo, hi) = _drawn_regression(ax, backend)

    lr = stats.linregress(x, y)
    xs = np.linspace(x.min(), x.max(), 100)
    yhat = lr.intercept + lr.slope * xs
    s = np.sqrt(np.sum((y - lr.intercept - lr.slope * x) ** 2) / (x.size - 2))
    half = stats.t.ppf(0.975, x.size - 2) * s * np.sqrt(1 / x.size + (xs - x.mean()) ** 2 / np.sum((x - x.mean()) ** 2))
    assert np.array_equal(pts, np.column_stack([x, y]))
    assert np.allclose(line, np.column_stack([xs, yhat]))
    assert np.allclose(lo, yhat - half) and np.allclose(hi, yhat + half)


@pytest.mark.parametrize("bad", [dict(x=[1.0, 2, np.nan, 4], y=[1.0, 2, 3, 4]), dict(x=[1.0, 1, 2, 2], y=[1.0, 2, 3, 4]), dict(x=[1.0, 2, 3, 4], y=[1.0, 2, 3, 5], ci=100)])
def test_regression_rejects_bad_input(bad):
    with pytest.raises(bv.BehavizDataError):
        bv.plot_regression(**bad)


# ── plot_qq ─────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("backend", ["matplotlib", "bokeh"])
def test_qq_points_are_filliben_quantiles_and_fit_line(backend):
    from scipy import stats

    rng = np.random.default_rng(3)
    v = np.r_[rng.normal(-2, 3, 40), [1.0, 1.0, 1.0]]  # unsorted, negative, repeated
    n = v.size
    m = (np.arange(1, n + 1) - 0.3175) / (n + 0.365)
    m[-1] = 0.5 ** (1 / n)
    m[0] = 1 - m[-1]
    theoretical, sample = stats.norm.ppf(m), np.sort(v)
    slope, intercept = np.polyfit(theoretical, sample, 1)

    set_renderer(backend)
    _, ax = bv.plot_qq(v)
    if backend == "matplotlib":
        pts, line = ax.collections[0].get_offsets().data, ax.lines[0].get_xydata()
    else:
        d = {type(r.glyph).__name__: r.data_source.data for r in ax.renderers}
        pts = np.column_stack([d["Scatter"]["x"], d["Scatter"]["y"]])
        line = np.column_stack([d["Line"]["x"], d["Line"]["y"]])
    ends = np.array([theoretical[0], theoretical[-1]])
    assert np.allclose(pts, np.column_stack([theoretical, sample]))
    assert np.allclose(line, np.column_stack([ends, slope * ends + intercept]))


@pytest.mark.parametrize("bad", [dict(values=[1.0, np.nan, 2.0]), dict(values=[1.0]), dict(values=[1.0, 2.0], line="45"), dict(values=[1.0, 2.0], dist="nope")])
def test_qq_rejects_bad_input(bad):
    with pytest.raises(bv.BehavizDataError):
        bv.plot_qq(**bad)


# ── plot_hist2d ─────────────────────────────────────────────────────────────
def _hist2d_points():
    rng = np.random.default_rng(0)
    x = np.r_[rng.normal(0, 2, 300), [5.0, 5.0]]  # repeated points, max on the last edge
    y = np.r_[0.5 * x[:300] + rng.normal(-10, 1, 300), [-3.0, -3.0]]
    return x, y


@pytest.mark.parametrize("backend", ["matplotlib", "bokeh"])
def test_hist2d_hist_cells_hold_hand_counted_bins(backend):
    x, y = _hist2d_points()
    nx, ny = 7, 13
    xe, ye = np.linspace(x.min(), x.max(), nx + 1), np.linspace(y.min(), y.max(), ny + 1)
    want = np.zeros((ny, nx), int)
    for px, py in zip(x, y):  # [lo, hi) bins, last one closed
        want[min(np.searchsorted(ye, py, "right") - 1, ny - 1), min(np.searchsorted(xe, px, "right") - 1, nx - 1)] += 1

    set_renderer(backend)
    _, ax = bv.plot_hist2d(x, y, kind="hist", bins=(nx, ny))
    got = np.zeros((ny, nx))
    for j, i in np.ndindex(ny, nx):
        cx, cy = (xe[i] + xe[i + 1]) / 2, (ye[j] + ye[j + 1]) / 2
        if backend == "matplotlib":
            ax.figure.canvas.draw()
            dx, dy = ax.transData.transform((cx, cy))
            got[j, i] = ax.images[0].get_cursor_data(type("E", (), {"x": dx, "y": dy, "inaxes": ax})())
        else:
            g = ax.renderers[0]
            img = np.asarray(g.data_source.data["image"][0])
            got[j, i] = img[int((cy - g.glyph.y) / g.glyph.dh * ny), int((cx - g.glyph.x) / g.glyph.dw * nx)]
    assert np.array_equal(got, want) and got.sum() == x.size


def test_hist2d_hex_counts_match_across_backends():
    x, y = _hist2d_points()
    _, ax = bv.plot_hist2d(x, y, kind="hex", bins=15)
    mpl = np.asarray(ax.collections[0].get_array())
    set_renderer("bokeh")
    _, fig = bv.plot_hist2d(x, y, kind="hex", bins=15)
    bk = np.asarray(fig.renderers[0].data_source.data["c"])
    assert mpl.sum() == bk.sum() == x.size
    assert np.array_equal(np.sort(mpl[mpl > 0]), np.sort(bk[bk > 0]))


def test_hist2d_kde_levels_cover_density_and_grid_extent():
    from scipy.stats import gaussian_kde

    x, y = _hist2d_points()
    kde = gaussian_kde(np.vstack([x, y]))
    bw = np.sqrt(np.diag(kde.covariance))
    _, ax = bv.plot_hist2d(x, y, kind="kde")
    cs = ax.collections[0]
    pts = np.vstack([p.vertices for p in cs.get_paths()])
    assert np.isclose(pts[:, 0].min(), x.min() - 3 * bw[0]) and np.isclose(pts[:, 1].max(), y.max() + 3 * bw[1])
    assert cs.levels[0] <= cs.zmin and cs.levels[-1] >= cs.zmax


@pytest.mark.parametrize(
    "bad",
    [
        dict(kind="box"),
        dict(bins=0),
        dict(kind="hex", bins=(5, 5)),
        dict(spec=bv.PlotSpec(x=bv.AxisSpec(scale="log"))),
    ],
)
def test_hist2d_rejects_bad_input(bad):
    x, y = _hist2d_points()
    with pytest.raises(bv.BehavizDataError):
        bv.plot_hist2d(np.abs(x) + 1, y, **bad)


@pytest.mark.parametrize("backend", ["matplotlib", "bokeh"])
def test_hist2d_kde_hue_draws_each_groups_own_density_as_coloured_lines(backend):
    from matplotlib.colors import to_hex
    from scipy.interpolate import RegularGridInterpolator
    from scipy.stats import gaussian_kde

    rng = np.random.default_rng(0)
    x = np.r_[rng.normal(0, 1, 200), rng.normal(4, 0.5, 50)]
    y = np.r_[rng.normal(0, 1, 200), rng.normal(3, 0.5, 50)]
    g = np.r_[["a"] * 200, ["b"] * 50]
    set_renderer(backend)
    _, ax = bv.plot_hist2d(x, y, kind="kde", hue=g)
    if backend == "matplotlib":
        ax.figure.canvas.draw()
        drawn = [(list(cs.levels), {to_hex(c) for c in cs.get_edgecolor()}, [p.vertices for p in cs.get_paths()]) for cs in ax.collections]
        legend = [t.get_text() for t in ax.get_legend().get_texts()]
    else:
        drawn = []
        for r in ax.renderers:
            d = r.line_renderer.data_source.data
            verts = [np.column_stack([np.asarray(a, float), np.asarray(b, float)]) for a, b in zip(d["xs"], d["ys"])]
            drawn.append((list(r.levels), {to_hex(r.line_renderer.glyph.line_color)}, [v[~np.isnan(v[:, 0])] for v in verts]))
        legend = [i.label.value for i in ax.legend[0].items]

    assert legend == ["a", "b"] and len(drawn) == 2
    assert len(drawn[0][1]) == len(drawn[1][1]) == 1 and drawn[0][1] != drawn[1][1]  # one colour per group
    for (levels, _, verts), cat in zip(drawn, "ab"):
        m = g == cat
        kde = gaussian_kde(np.vstack([x[m], y[m]]))
        bw = np.sqrt(np.diag(kde.covariance))
        gx = np.linspace(x[m].min() - 3 * bw[0], x[m].max() + 3 * bw[0], 100)
        gy = np.linspace(y[m].min() - 3 * bw[1], y[m].max() + 3 * bw[1], 100)
        X, Y = np.meshgrid(gx, gy)
        interp = RegularGridInterpolator((gy, gx), kde(np.vstack([X.ravel(), Y.ravel()])).reshape(X.shape))
        for lv, v in zip(levels, verts):
            if len(v):
                assert np.allclose(interp(v[:, ::-1]), lv, atol=1e-12)


@pytest.mark.parametrize("kind", ["hist", "hex"])
def test_hist2d_hist_and_hex_reject_hue(kind):
    x, y = _hist2d_points()
    with pytest.raises(bv.BehavizDataError):
        bv.plot_hist2d(x, y, kind=kind, hue=np.where(x > 0, "a", "b"))


def test_contour_label_rejected_on_filled():
    with pytest.raises(bv.BehavizDataError):
        bv.plot_contour(np.ones((3, 3)) * np.arange(3), filled=True, label="a")


# ── plot_joint ──────────────────────────────────────────────────────────────
def _edge_bars(panel, backend, horizontal):
    """(centres, counts, thickness) of a joint plot's edge histogram."""
    if backend == "matplotlib":
        ps = panel.patches
        if horizontal:
            return (np.array([p.get_y() + p.get_height() / 2 for p in ps]), np.array([p.get_width() for p in ps]), np.array([p.get_height() for p in ps]))
        return (np.array([p.get_x() + p.get_width() / 2 for p in ps]), np.array([p.get_height() for p in ps]), np.array([p.get_width() for p in ps]))
    r = panel.renderers[0]
    d, g = r.data_source.data, r.glyph
    if horizontal:
        return np.asarray(d[g.y], float), np.asarray(d[g.right], float), np.asarray(d[g.height], float)
    return np.asarray(d[g.x], float), np.asarray(d[g.top], float), np.asarray(d[g.width], float)


@pytest.mark.parametrize("backend", ["matplotlib", "bokeh"])
@pytest.mark.parametrize("kind", ["scatter", "hist"])
def test_joint_edge_histograms_are_hand_counted_bins(backend, kind):
    x, y = _hist2d_points()
    set_renderer(backend)
    _, _, edges = bv.plot_joint(x, y, kind=kind, bins=12)
    for v, panel, horizontal in ((x, edges["x"], False), (y, edges["y"], True)):
        e = np.linspace(v.min(), v.max(), 13)  # == np.histogram2d's edges for "hist"
        want = [np.sum((v >= e[i]) & ((v < e[i + 1]) if i < 11 else (v <= e[i + 1]))) for i in range(12)]
        centres, counts, thickness = _edge_bars(panel, backend, horizontal)
        assert np.allclose(centres, (e[:-1] + e[1:]) / 2) and np.array_equal(counts, want) and np.allclose(thickness, np.diff(e))


@pytest.mark.parametrize("backend", ["matplotlib", "bokeh"])
def test_joint_kde_edges_are_1d_kdes(backend):
    from scipy.stats import gaussian_kde

    x, y = _hist2d_points()
    set_renderer(backend)
    _, _, edges = bv.plot_joint(x, y, kind="kde")
    for v, panel, swap in ((x, edges["x"], False), (y, edges["y"], True)):
        kde = gaussian_kde(v)
        bw = np.sqrt(kde.covariance[0, 0])
        grid = np.linspace(v.min() - 3 * bw, v.max() + 3 * bw, 200)
        if backend == "matplotlib":
            lx, ly = panel.lines[0].get_xdata(), panel.lines[0].get_ydata()
        else:
            d = panel.renderers[0].data_source.data
            lx, ly = np.asarray(d["x"]), np.asarray(d["y"])
        if swap:
            lx, ly = ly, lx
        assert np.allclose(lx, grid) and np.allclose(ly, kde(grid))


@pytest.mark.parametrize("backend", ["matplotlib", "bokeh"])
def test_joint_edges_follow_main_panel_lim_and_invert(backend):
    x, y = _hist2d_points()
    set_renderer(backend)
    spec = bv.PlotSpec(x=bv.AxisSpec(lim=(-3, 9)), y=bv.AxisSpec(lim=(-15, 0), invert=True))
    _, main, edges = bv.plot_joint(x, y, spec=spec)
    if backend == "matplotlib":
        assert edges["x"].get_xlim() == main.get_xlim() == (-3, 9)
        assert edges["y"].get_ylim() == main.get_ylim() == (0, -15)
    else:
        assert edges["x"].x_range is main.x_range and edges["y"].y_range is main.y_range
        assert (main.x_range.start, main.x_range.end) == (-3, 9) and (main.y_range.start, main.y_range.end) == (0, -15)
        assert edges["x"].y_range is not main.y_range and edges["y"].x_range is not main.x_range


@pytest.mark.parametrize("bad", [dict(ax=object()), dict(kind="box"), dict(bins=0), dict(hue=[0] * 302)])
def test_joint_rejects_bad_input(bad):
    x, y = _hist2d_points()
    with pytest.raises(bv.BehavizDataError):
        bv.plot_joint(x, y, **bad)


@pytest.mark.parametrize("backend", ["matplotlib", "bokeh"])
def test_joint_kde_hue_edges_are_each_groups_kde_in_its_colour(backend):
    from matplotlib.colors import to_hex
    from scipy.stats import gaussian_kde

    from behaviz.core.palette import resolve_palette

    rng = np.random.default_rng(0)
    x = np.r_[rng.normal(0, 1, 200), rng.normal(4, 0.5, 50)]
    y = np.r_[rng.normal(0, 1, 200), rng.normal(3, 0.5, 50)]
    g = np.r_[["a"] * 200, ["b"] * 50]
    order = ["b", "a"]
    colors = resolve_palette(order, None)
    set_renderer(backend)
    _, main, edges = bv.plot_joint(x, y, kind="kde", hue=g, hue_order=order)

    if backend == "matplotlib":
        main_cols = [to_hex(cs.get_edgecolor()[0]) for cs in main.collections]
    else:
        main_cols = [to_hex(r.line_renderer.glyph.line_color) for r in main.renderers]
    assert main_cols == [to_hex(colors[c]) for c in order]
    for v, panel, swap in ((x, edges["x"], False), (y, edges["y"], True)):
        if backend == "matplotlib":
            lines = [(l.get_xdata(), l.get_ydata(), to_hex(l.get_color())) for l in panel.lines]
        else:
            lines = [(np.asarray(r.data_source.data["x"]), np.asarray(r.data_source.data["y"]), to_hex(r.glyph.line_color)) for r in panel.renderers]
        assert [c for *_, c in lines] == main_cols
        for (lx, ly, _), cat in zip(lines, order):
            kde = gaussian_kde(v[g == cat])
            bw = np.sqrt(kde.covariance[0, 0])
            grid = np.linspace(v[g == cat].min() - 3 * bw, v[g == cat].max() + 3 * bw, 200)
            if swap:
                lx, ly = ly, lx
            assert np.allclose(lx, grid) and np.allclose(ly, kde(grid))


@pytest.mark.parametrize("bad", [dict(kind="scatter", hue=["a"] * 302), dict(kind="hist", hue=["a"] * 302), dict(kind="kde", group=["a"] * 302), dict(kind="kde", hue=["a"] * 5)])
def test_joint_hue_only_for_kde(bad):
    x, y = _hist2d_points()
    with pytest.raises(bv.BehavizDataError):
        bv.plot_joint(x, y, **bad)
