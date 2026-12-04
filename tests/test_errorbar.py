import pytest
from bokeh.models import Segment

import behaviz as bv
from behaviz import BehavizDataError

pd = pytest.importorskip("pandas")

DF = pd.DataFrame(
    {
        "x": [0, 1, 2, 3],
        "y": [10, 20, 30, 40],
        "g": list("abab"),
        "e": [1, 2, 3, 4],
        "p": [[1, 2], [3, 4], [5, 6], [7, 8]],
    }
)


@pytest.fixture(autouse=True)
def reset_renderer():
    yield
    bv.set_renderer("matplotlib")


def drawn(ax, backend):
    """(low, high) ends of every vertical error line."""
    if backend == "matplotlib":
        return sorted(tuple(s[:, 1]) for c in ax.containers for s in c.lines[2][0].get_segments())
    vertical = [r for r in ax.renderers if isinstance(r.glyph, Segment)][::2]  # the others are x
    return sorted(p for r in vertical for p in zip(r.data_source.data["y0"], r.data_source.data["y1"]))


@pytest.mark.parametrize("backend", ["matplotlib", "bokeh"])
@pytest.mark.parametrize("hue", [None, "g"])  # hue gives 2 points per level: the (2, 2) case
@pytest.mark.parametrize(
    "col, expected",
    [("e", [(9, 11), (18, 22), (27, 33), (36, 44)]), ("p", [(9, 12), (17, 24), (25, 36), (33, 48)])],
)
def test_error_ends(backend, hue, col, expected):
    bv.set_renderer(backend)
    _, ax = bv.plot_errorbar("x", "y", yerr=col, data=DF, hue=hue)
    assert drawn(ax, backend) == expected


@pytest.mark.parametrize(
    "bad, msg",
    [
        ([1, -1, 1, 1], "negative"),
        ([[1, 1], [1, -1], [1, 1], [1, 1]], "negative"),
        ([[1, 2], [1], [1, 2], [1, 2]], "pair"),  # ragged
        ([[1, 1, 1, 1], [2, 2, 2, 2]], "pair"),  # old (2, N) layout
        ([1, 1], "same length"),  # was repeated into every hue level
    ],
)
def test_bad_errors_raise(bad, msg):
    with pytest.raises(BehavizDataError, match=msg):
        bv.plot_errorbar("x", "y", yerr=bad, data=DF, hue="g")
