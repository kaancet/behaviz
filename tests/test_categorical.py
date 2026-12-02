"""String x values: one position per unique label, shared across calls on one axes."""

import matplotlib.pyplot as plt
import numpy as np
import pytest

import behaviz as bv
from behaviz.core.context import get_axes_categories
from behaviz.core.errors import BehavizDataError

BACKENDS = ["matplotlib", "bokeh"]
YS = [np.arange(10.0) + i for i in range(3)]


@pytest.fixture(params=BACKENDS)
def backend(request):
    bv.set_renderer(request.param)
    yield request.param
    bv.set_renderer("matplotlib")


def tick_labels(ax, backend):
    if backend == "bokeh":
        return list(ax.xaxis[0].major_label_overrides.values())
    return [t.get_text() for t in ax.get_xticklabels()]


def line_x(ax, backend):
    """x data of every drawn line, in draw order."""
    if backend == "bokeh":
        return [list(r.data_source.data["x"]) for r in ax.renderers]
    return [list(line.get_xdata()) for line in ax.get_lines() if len(line.get_xdata())]


@pytest.mark.parametrize("plot", [bv.plot_line, bv.plot_scatter, bv.plot_step])
def test_unique_labels(backend, plot):
    _, ax = plot(["a", "b", "c"], [1, 2, 3])
    assert tick_labels(ax, backend) == ["a", "b", "c"]
    assert get_axes_categories(ax) == {"x": ["a", "b", "c"]}


def test_duplicates_share_a_position(backend):
    _, ax = bv.plot_line(["b", "a", "b"], [1, 2, 3])
    assert tick_labels(ax, backend) == ["b", "a"]  # first-seen order, not sorted
    assert line_x(ax, backend) == [[0, 1, 0]]


def test_overlay_extends_the_mapping(backend):
    _, ax = bv.plot_line(["a", "b", "c"], [1, 2, 3])
    bv.plot_line(["b", "c", "d"], [4, 5, 6], ax=ax)
    assert tick_labels(ax, backend) == ["a", "b", "c", "d"]
    assert line_x(ax, backend) == [[0, 1, 2], [1, 2, 3]]


def test_hue_series_share_positions(backend):
    data = {"g": ["a", "b", "a", "b"], "v": [1, 2, 3, 4], "h": ["x", "x", "y", "y"]}
    _, ax = bv.plot_line("g", "v", data=data, hue="h")
    assert tick_labels(ax, backend) == ["a", "b"]
    assert line_x(ax, backend) == [[0, 1], [0, 1]]


def test_hue_dodged_bars_centre_on_their_category():
    data = {"g": ["a", "b", "a", "b"], "v": [1, 2, 3, 4], "h": ["x", "x", "y", "y"]}
    _, ax = bv.plot_bar("g", "v", data=data, hue="h")
    centres = [p.get_x() + p.get_width() / 2 for p in ax.patches]
    np.testing.assert_allclose(centres, [-0.2, 0.8, 0.2, 1.2])


def test_canvas_shares_mapping(backend):
    with bv.canvas() as ax:
        bv.plot_line(["a", "b"], [1, 2])
        bv.plot_line(["c", "a"], [3, 4])
    assert tick_labels(ax, backend) == ["a", "b", "c"]
    assert line_x(ax, backend) == [[0, 1], [2, 0]]


def test_user_ticks_are_display_only(backend):
    """Custom tick text must not be mistaken for data categories."""
    spec = bv.PlotSpec(x=bv.AxisSpec(ticks=["Control", "Treated"]))
    with bv.canvas(spec=spec) as ax:
        bv.plot_line(["a", "b"], [1, 2])
        bv.plot_line(["a", "b"], [3, 4])
    assert tick_labels(ax, backend) == ["Control", "Treated"]
    assert line_x(ax, backend) == [[0, 1], [0, 1]]


@pytest.mark.parametrize(
    "plot, y",
    [
        (bv.plot_violin, YS),
        (bv.plot_raincloud, YS),
        (bv.plot_boxplot, YS),
        (bv.plot_lollipop, [1, 2, 3]),
        (bv.plot_parallel, np.vstack([[1, 2, 3], [3, 2, 1]])),
    ],
)
def test_composites_accept_strings(backend, plot, y):
    ax = plot(["a", "b", "c"], y)[1]
    assert tick_labels(ax, backend) == ["a", "b", "c"]


# --- strings must never relabel, hide or mismatch data --------------------------------


def test_failed_call_leaves_no_phantom_label(backend):
    _, ax = bv.plot_bar(["a"], [1])
    with pytest.raises(BehavizDataError):
        bv.plot_bar(["zzz"], [1], ax=ax, hue=["p", "q"])
    bv.plot_bar(["b"], [2], ax=ax)
    assert tick_labels(ax, backend) == ["a", "b"]


@pytest.mark.parametrize("share", ["sharex", "sharey"])
def test_linked_panels_share_one_mapping(backend, share):
    plot, dim = (bv.plot_bar, "x") if share == "sharex" else (bv.plot_hbar, "y")
    with bv.grid(2, 1, **{share: True}) as axs:
        top, bottom = axs[0, 0], axs[1, 0]
        plot(["a", "b"], [1, 2], ax=top)
        plot(["c", "a"], [3, 4], ax=bottom)
    assert get_axes_categories(top)[dim] == get_axes_categories(bottom)[dim] == ["a", "b", "c"]
    for ax in (top, bottom):
        if backend == "bokeh":
            assert list(getattr(ax, f"{dim}axis")[0].major_label_overrides.values()) == ["a", "b", "c"]
        else:
            assert [t.get_text() for t in getattr(ax, f"get_{dim}ticklabels")()] == ["a", "b", "c"]


def test_set_axis_on_a_linked_panel_keeps_all_labels(backend):
    with bv.grid(2, 1, sharex=True) as axs:
        bv.plot_bar(["a", "b"], [1, 2], ax=axs[0, 0])
        bv.plot_bar(["c"], [3], ax=axs[1, 0])
    bv.set_xaxis(ax=axs[0, 0], label="group")
    assert tick_labels(axs[0, 0], backend) == ["a", "b", "c"]


def test_linked_panels_with_conflicting_labels_raise():
    _, (a, b) = plt.subplots(2, 1)
    bv.plot_bar(["a", "b"], [1, 2], ax=a)
    bv.plot_bar(["b", "a"], [1, 2], ax=b)
    b.sharex(a)  # linked only after drawing
    with pytest.raises(BehavizDataError, match="different"):
        bv.plot_bar(["a"], [1], ax=a)


@pytest.mark.parametrize(
    "draw",
    [
        lambda: bv.plot_line([0, 1], [5, 6])[1],
        lambda: bv.plot_bar([3], [1])[1],
        lambda: bv.plot_vertical(5)[1],
        lambda: bv.plot_image(np.ones((2, 3)))[1],
        lambda: bv.plot_hexbin(np.arange(9.0), np.arange(9.0))[1],
    ],
)
def test_strings_over_numeric_data_raise(backend, draw):
    ax = draw()
    with pytest.raises(BehavizDataError, match="already holds data"):
        bv.plot_bar(["a", "b"], [1, 2], ax=ax)


def test_strings_over_linked_numeric_data_raise(backend):
    with bv.grid(2, 1, sharex=True) as axs:
        bv.plot_line([0, 1], [5, 6], ax=axs[0, 0])
        with pytest.raises(BehavizDataError, match="already holds data"):
            bv.plot_line(["a", "b"], [1, 2], ax=axs[1, 0])


def test_new_label_into_an_occupied_slot_raises(backend):
    _, ax = bv.plot_bar(["a"], [1])
    bv.plot_scatter([1], [1], ax=ax)  # numeric point where the next label would go
    with pytest.raises(BehavizDataError, match="already holds data"):
        bv.plot_bar(["b"], [2], ax=ax)
    bv.plot_bar(["a"], [2], ax=ax)  # no new label: nothing gets relabelled


def test_reference_line_on_the_other_axis_is_fine(backend):
    _, ax = bv.plot_horizontal(0.5)
    bv.plot_bar(["a", "b"], [1, 2], ax=ax)
    assert tick_labels(ax, backend) == ["a", "b"]


@pytest.mark.parametrize("plot", [bv.plot_raincloud, bv.plot_violin, bv.plot_boxplot])
def test_composites_still_extend(backend, plot, request):
    if plot is bv.plot_boxplot:
        reason = "existing bug: plot_boxplot passes its y errors as xerr, so whiskers cross other slots"
        request.applymarker(pytest.mark.xfail(strict=True, reason=reason))
    ax = plot(["a", "b"], YS[:2])[1]
    plot(["c"], YS[:1], ax=ax)
    assert tick_labels(ax, backend) == ["a", "b", "c"]


@pytest.mark.parametrize("scale", ["log", "symlog", "logit", "bilog"])
def test_non_linear_categorical_axis_raises(backend, scale):
    spec = bv.PlotSpec(x=bv.AxisSpec(scale=scale))
    with pytest.raises(BehavizDataError, match="linear"):
        bv.plot_line(["a", "b"], [1, 2], spec=spec)
    _, ax = bv.plot_line(["a", "b"], [1, 2])
    with pytest.raises(BehavizDataError, match="linear"):
        bv.plot_line([1], [1], ax=ax, spec=spec)  # numeric follow-up
    with pytest.raises(BehavizDataError, match="linear"):
        bv.set_xaxis(ax, scale)
    bv.set_yaxis(ax, "log")  # the numeric axis is still free


def test_non_linear_scale_on_a_linked_panel_raises(backend):
    with bv.grid(2, 1, sharex=True) as axs:
        bv.plot_line(["a", "b"], [1, 2], ax=axs[0, 0])
        with pytest.raises(BehavizDataError, match="linear"):
            bv.set_xaxis(axs[1, 0], "log")
