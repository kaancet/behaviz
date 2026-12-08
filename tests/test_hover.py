"""Hover tooltips: the text shown must match the data, on both backends."""

import warnings

import numpy as np
import pytest
from bokeh.models import HoverTool
from matplotlib.backend_bases import MouseEvent

import behaviz as bv
from behaviz.backends.hover import fmt_value

H = dict(hover_annotate=True)
X = np.array([0.0, 1.0, 2.0])
Y = np.array([1.0, 3.0, 2.0])


@pytest.fixture(params=["matplotlib", "bokeh"])
def backend(request):
    bv.set_renderer(request.param)
    yield request.param
    bv.set_renderer("matplotlib")


def tips(ax) -> list[list[str]]:
    """Tooltip texts per hoverable element: bokeh text columns, or matplotlib series."""
    if hasattr(ax, "tools"):
        out = []
        for t in ax.tools:
            if isinstance(t, HoverTool):
                for r in t.renderers:
                    text = list(r.data_source.data.get("_hv_text", []))
                    if text not in out:  # errorbar parts share one text column each
                        out.append(text)
        return out
    st = getattr(ax, "_behaviz_hover", None)
    return [] if st is None else [s["text"] for s in st.series]


def flat(ax) -> list[str]:
    return [t for ts in tips(ax) for t in ts]


def hover_at(ax, x, y):
    """matplotlib: fire a mouse move at data (x, y); return the tooltip text or None."""
    fig = ax.figure
    fig.canvas.draw()
    px, py = ax.transData.transform((x, y))
    fig.canvas.callbacks.process("motion_notify_event", MouseEvent("motion_notify_event", fig.canvas, px, py))
    st = ax._behaviz_hover
    return st.annot.get_text() if st.annot.get_visible() else None


@pytest.mark.parametrize(
    "v, want",
    [(1.0, "1"), (29.0, "29"), (1.23456, "1.23"), (12345.678, "12346"), (999.9, "1000"), (2.1, "2.1"),
     (0.000123456, "0.000123"), (-2e-7, "-2e-07"), (float("nan"), "nan"), (np.datetime64("2024-01-02"), "2024-01-02")],
)
def test_fmt_value(v, want):
    assert fmt_value(v) == want


class TestValues:
    def test_scatter(self, backend):
        _, ax = bv.plot_scatter(X, Y, **H)
        assert tips(ax) == [["x: 0\ny: 1", "x: 1\ny: 3", "x: 2\ny: 2"]]

    def test_column_names_label_the_tooltip(self, backend):
        _, ax = bv.plot_scatter("time", "volt", data={"time": X, "volt": Y}, **H)
        assert flat(ax)[1] == "time: 1\nvolt: 3"

    def test_errorbar_shows_centre_and_error(self, backend):
        _, ax = bv.plot_errorbar(X, Y, yerr=[0.5, 0.5, 0.5], capsize=3, **H)
        assert tips(ax) == [["x: 0\ny: 1 ± 0.5", "x: 1\ny: 3 ± 0.5", "x: 2\ny: 2 ± 0.5"]]

    def test_bar_bottom_shows_height(self, backend):
        _, ax = bv.plot_bar(X, Y, bottom=10, **H)
        assert tips(ax) == [["x: 0\ny: 1", "x: 1\ny: 3", "x: 2\ny: 2"]]

    def test_categorical_shows_label(self, backend):
        _, ax = bv.plot_bar(["a", "b", "b2"], Y, **H)
        assert flat(ax) == ["x: a\ny: 1", "x: b\ny: 3", "x: b2\ny: 2"]

    def test_repeated_categories(self, backend):
        _, ax = bv.plot_scatter(["a", "b", "a"], Y, **H)
        assert flat(ax) == ["x: a\ny: 1", "x: b\ny: 3", "x: a\ny: 2"]

    def test_hbar(self, backend):
        _, ax = bv.plot_hbar(["p", "q"], [4.0, 5.0], left=1, **H)
        assert flat(ax) == ["x: 4\ny: p", "x: 5\ny: q"]

    def test_dodged_bars_name_category_and_hue(self, backend):
        _, ax = bv.plot_bar(["a", "a", "b", "b"], [1, 2, 3, 4], hue=["u", "v", "u", "v"], **H)
        assert sorted(flat(ax)) == sorted(
            ["x: a\ny: 1\nhue: u", "x: b\ny: 3\nhue: u", "x: a\ny: 2\nhue: v", "x: b\ny: 4\nhue: v"]
        )

    def test_stacked_bars_show_own_value(self, backend):
        _, ax = bv.plot_bar([0, 0], [5, 3], hue=["a", "b"], dodge="stacked", **H)
        assert sorted(flat(ax)) == ["x: 0\ny: 3\nhue: b", "x: 0\ny: 5\nhue: a"]

    def test_group_named_by_column(self, backend):
        _, ax = bv.plot_line("t", "v", group="trial", data={"t": [0, 1, 0, 1], "v": [1, 2, 3, 4], "trial": [7, 7, 8, 8]}, **H)
        assert sorted(flat(ax)) == sorted(["t: 0\nv: 1\ntrial: 7", "t: 1\nv: 2\ntrial: 7", "t: 0\nv: 3\ntrial: 8", "t: 1\nv: 4\ntrial: 8"])

    def test_dates(self, backend):
        d = np.array(["2024-01-01", "2024-01-02", "2024-01-03"], dtype="datetime64[D]")
        _, ax = bv.plot_line(d, Y, **H)
        assert flat(ax)[1] == "x: 2024-01-02\ny: 3"

    def test_bilog_and_log_show_data(self, backend):
        y = np.array([-100.0, 0.0, 1000.0])
        _, ax = bv.plot_scatter(X, y, spec=bv.PlotSpec(y=bv.AxisSpec(scale="bilog")), **H)
        assert flat(ax) == ["x: 0\ny: -100", "x: 1\ny: 0", "x: 2\ny: 1000"]

    def test_several_calls_on_one_axes(self, backend):
        _, ax = bv.plot_scatter(X, Y, **H)
        bv.plot_line(X, Y * 10, ax=ax, **H)
        assert tips(ax) == [["x: 0\ny: 1", "x: 1\ny: 3", "x: 2\ny: 2"], ["x: 0\ny: 10", "x: 1\ny: 30", "x: 2\ny: 20"]]

    def test_labels_and_format(self, backend):
        _, ax = bv.plot_scatter(X, Y, hover_labels=("T", "V"), **H)
        assert flat(ax)[0] == "T: 0\nV: 1"
        _, ax = bv.plot_scatter(X, Y, hover_format="{xl}={x}|{yl}={y}", **H)
        assert flat(ax)[0] == "x=0|y=1"

    def test_bad_options_raise(self, backend):
        with pytest.raises(ValueError, match="pair of strings"):
            bv.plot_scatter(X, Y, hover_labels="Time", **H)
        with pytest.raises(ValueError, match="unknown field"):
            bv.plot_scatter(X, Y, hover_format="{nope}", **H)

    def test_unsupported_warns(self, backend):
        with pytest.warns(UserWarning, match="nothing in this plot supports hover"):
            bv.plot_fill_between(X, Y, **H)

    def test_off_by_default(self, backend):
        _, ax = bv.plot_scatter(X, Y)
        assert tips(ax) == []


class TestComposites:
    """Per axes, only the best-priority part gets tooltips, showing the data (not the drawn offsets)."""

    def test_boxplot_outliers_win(self, backend):
        _, ax = bv.plot_boxplot([0, 1], [[1, 2, 3, 4, 40], [2, 3, 4, 5]], **H)
        assert flat(ax) == ["x: 0\ny: 40"]

    def test_boxplot_without_outliers_shows_box_range(self, backend):
        _, ax = bv.plot_boxplot([0, 1], [[1, 2, 3, 4], [2, 3, 4, 5]], **H)
        assert flat(ax) == ["x: 0\ny: 1.75 – 3.25", "x: 1\ny: 2.75 – 4.25"]

    def test_boxplot_data_not_jittered(self, backend):
        _, ax = bv.plot_boxplot([0, 1], [[1, 2, 3, 4], [2, 3, 4, 5]], with_data=True, **H)
        assert sorted(flat(ax))[:2] == ["x: 0\ny: 1", "x: 0\ny: 2"]

    def test_lollipop_with_bottom(self, backend):
        _, ax = bv.plot_lollipop([0, 1], [2, 3], bottom=5, **H)
        assert flat(ax) == ["x: 0\ny: 2", "x: 1\ny: 3"]

    def test_ridge_shows_unoffset_unnormalised_data(self, backend):
        _, ax = bv.plot_ridge(X, [Y, Y * 10], normalize="each", **H)
        assert sorted(flat(ax)) == sorted(["X: %d\nCounts: %d" % (x, y) for x, y in zip(np.r_[X, X], np.r_[Y, Y * 10])])

    def test_joint_marginals_hover(self, backend):
        rng = np.random.default_rng(0)
        _, main, edges = bv.plot_joint(rng.normal(size=30), rng.normal(size=30), **H)
        assert len(flat(main)) == 30
        counts = [int(t.split("Count: ")[1]) for t in flat(edges["x"])]
        assert sum(counts) == 30 and sum(int(t.split("\n")[0][7:]) for t in flat(edges["y"])) == 30


class TestBokehOnly:
    def test_pie(self):
        bv.set_renderer("bokeh")
        try:
            _, fig = bv.plot_pie([1, 2, 3], labels=["a", "b", "c"], **H)
            assert flat(fig) == ["a: 1 (16.7%)", "b: 2 (33.3%)", "c: 3 (50%)"]
        finally:
            bv.set_renderer("matplotlib")

    def test_one_tool_per_call(self):
        bv.set_renderer("bokeh")
        try:
            _, fig = bv.plot_scatter(X, Y, hue=["a", "b", "a"], **H)
            assert sum(isinstance(t, HoverTool) for t in fig.tools) == 1
        finally:
            bv.set_renderer("matplotlib")


class TestHexbinCounts:
    def test_counts_sum_to_n(self, backend):
        rng = np.random.default_rng(1)
        _, ax = bv.plot_hexbin(rng.normal(size=200), rng.normal(size=200), gridsize=5, **H)
        assert sum(int(t.split("count: ")[1]) for t in flat(ax)) == 200


class TestMatplotlibInteraction:
    def test_bar_with_bottom_snaps_to_drawn_top(self):
        _, ax = bv.plot_bar(X, Y, bottom=10, **H)
        assert hover_at(ax, 1, 13) == "x: 1\ny: 3"

    def test_nan_does_not_break_hover(self):
        _, ax = bv.plot_line(X, np.array([1.0, np.nan, 2.0]), **H)
        assert hover_at(ax, 0, 1) == "x: 0\ny: 1"
        _, ax = bv.plot_lollipop(X, Y, **H)
        assert hover_at(ax, 1, 3) == "x: 1\ny: 3"

    def test_log_axis_nonpositive_point(self):
        _, ax = bv.plot_scatter(X, np.array([0.0, 10.0, 100.0]), spec=bv.PlotSpec(y=bv.AxisSpec(scale="log")), **H)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            assert hover_at(ax, 1, 10) == "x: 1\ny: 10"

    def test_hover_does_not_change_limits(self):
        _, a = bv.plot_scatter(X, Y)
        _, b = bv.plot_scatter(X, Y, **H)
        assert a.get_xlim() == b.get_xlim() and a.get_ylim() == b.get_ylim()
