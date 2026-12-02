# BUGS: rule #1 violations in the matplotlib and bokeh backends

Found 2026-12-02 by reading the code and reading values back from drawn figures.
None are fixed. The full test suite (607 tests) passes with all of them present.

- Gaps in the uncommitted categorical-x change are **not** covered here.
- Line numbers are not given; file paths are.

Every example assumes:

```text
import numpy as np
import behaviz as bv
```

Matplotlib is the active backend unless the example calls `bv.set_renderer("bokeh")`.

## Index

| # | Bug | Backend |
|---|---|---|
| 1 | Histogram bars shifted by half a bin | both |
| 2 | Binning drops the maximum value | both |
| 3 | Smoother pulls the ends toward zero | both |
| 4 | Ridge normalisation flips the sign of negative data | both |
| 5 | `invert=True` flips back on every second call | matplotlib |
| 6 | `plot_pval` accepts invalid p-values | both |
| 7 | Hexbin ignores the y scale | bokeh |
| 8 | Log overlay hides data outside the first call's decade | both |
| 9 | Explicit log `lim` is overridden | both |
| 10 | Follow-up call turns a log axis linear | both |
| 11 | `yerr=` on bars and unknown keywords silently ignored | both |
| 12 | `vertical` / `horizontal` extents ignored | bokeh |
| 13 | `fill_between(where=...)` ignored | bokeh |
| 14 | `symlog` / `logit` silently drawn as linear | bokeh |
| 15 | Violin groups vanish | both |
| 16 | `NaN` in `hue=` drops points | both |
| 17 | Mixed-sign stacked bars overlap | both |
| 18 | Shared colorbar over different color scales | matplotlib |
| 19 | Image coordinates differ between backends | both |
| 20 | Pie accepts negative sizes | bokeh |
| 21 | Follow-up calls wipe tick and axis labels | matplotlib |

---

## Wrong values or positions

### 1. Histogram bars shifted by half a bin

Bin left edges are passed to `plot_bar`, which centres each bar on its x.

```python
data = [[0, 0.2, 0.4, 1.1, 1.5, 2.9, 3.0]]
_, ax = bv.plot_hist1d(data, bin_width=1)
print([(float(p.get_x()), float(p.get_x() + p.get_width()), int(p.get_height())) for p in ax.patches])
```

- **Expected** (left, right, count): `(0,1,3) (1,2,2) (2,3,2)`
- **Actual:** `(-0.5,0.5,3) (0.5,1.5,2) (1.5,2.5,2)`. Same on bokeh.
- **Where:** `behaviz/composite_plots/hist1dplot.py`
- **Possible fix:** place bars at `bin_edges[:-1] + bin_width / 2`.
- **Also noticed:** a flat list (`values=[1, 2, 3]`) is rejected although the docstring allows it, so the example wraps it in a list.

### 2. Binning drops the maximum value

Every bin is half-open, including the last.

```python
from behaviz.manipulations.manipulator import VisualManipulator

r = VisualManipulator().binning(np.arange(11.0), np.ones(11), bins=5, kind="count", axis="x")
print(int(r.y.sum()))
```

- **Expected:** `11`
- **Actual:** `10`. Affects `count`, `sum`, `mean`, `median`.
- **Where:** `behaviz/manipulations/binner.py`, `_bin`
- **Possible fix:** make the last bin include its right edge, as `np.histogram` does.

### 3. Smoother pulls the ends toward zero

`np.convolve(mode="same")` pads with zeros.

```python
from behaviz.manipulations.manipulator import VisualManipulator

r = VisualManipulator().smooth(np.arange(7.0), np.ones(7), window=5)
print([float(v) for v in r.y.round(2)])
```

- **Expected:** all `1.0` (the input is constant)
- **Actual:** `[0.6, 0.8, 1.0, 1.0, 1.0, 0.8, 0.6]`. The code for `gaussian` uses the same padding (not run).
- **Where:** `behaviz/manipulations/smoother.py`
- **Possible fix:** divide by the part of the kernel that overlaps real data.

### 4. Ridge normalisation flips the sign of negative data

Data is divided by its maximum, which is negative here.

```python
_, ax = bv.plot_ridge([0, 1, 2], [[-4, -2, -1]], normalize="each")
print([float(v) for v in ax.get_lines()[0].get_ydata()])
```

- **Expected:** negative values, or an error
- **Actual:** `[4.0, 2.0, 1.0]`. Same on bokeh.
- **Where:** `behaviz/composite_plots/ridgeplot.py` (`normalize="all"` uses the same approach, not run)
- **Possible fix:** raise when the maximum is ≤ 0.

### 5. `invert=True` flips back on every second call

`ax.invert_yaxis()` toggles, and it runs after every plot call.

```python
spec = bv.PlotSpec(y=bv.AxisSpec(invert=True))
_, ax = bv.plot_line([0, 1], [0, 1], spec=spec)
print(bool(ax.yaxis_inverted()))
bv.plot_line([0, 1], [1, 2], ax=ax, spec=spec)
print(bool(ax.yaxis_inverted()))
```

- **Expected:** `True`, `True`
- **Actual:** `True`, `False`. Composite plots call several plot functions, so their orientation may depend on the number of calls (not run).
- **Where:** `behaviz/backends/matplotlib/backend.py`, `apply_axis_spec`
- **Possible fix:** `ax.yaxis.set_inverted(spec.y.invert)`, taking care not to undo inversions made by `imshow`.

### 6. `plot_pval` accepts invalid p-values

```python
for p in (float("nan"), -1.0):
    _, ax = bv.plot_line([0, 1], [0, 1])
    bv.plot_pval(p, (0, 1), 2, ax=ax)
    print(p, ax.texts[-1].get_text())
```

- **Expected:** an error
- **Actual:** `nan ns`, `-1.0 ****`. Same on bokeh.
- **Where:** `behaviz/core/auxiliary.py`
- **Possible fix:** raise unless `0 <= p <= 1`.

### 7. Hexbin ignores the y scale (bokeh)

The bin size is computed from the x range and used for y too.

```python
bv.set_renderer("bokeh")
rng = np.random.default_rng(0)
_, fig = bv.plot_hexbin(rng.uniform(0, 1, 500), rng.uniform(0, 1000, 500), gridsize=10)
d = fig.renderers[0].data_source.data
print(round(fig.renderers[0].glyph.size, 2), int(min(d["r"])), int(max(d["r"])))
```

- **Expected:** about 10 bins across each axis, as on matplotlib
- **Actual:** bin size `0.1` on both axes, so hex rows run from `-6684` to `-1`. Nearly every point gets its own tiny hex.
- **Where:** `behaviz/backends/bokeh/backend.py`, `hexbin`
- **Possible fix:** set `aspect_scale` from the two ranges, or bin like matplotlib.

---

## Data hidden or silently ignored

### 8. Log overlay hides data outside the first call's decade

When data sits inside one decade, the limits are snapped and then stay fixed.

```python
spec = bv.PlotSpec(y=bv.AxisSpec(scale="log"))
_, ax = bv.plot_line([0, 1], [20, 80], spec=spec)
bv.plot_line([0, 1], [200, 800], ax=ax, spec=spec)
print([float(v) for v in ax.get_ylim()])
```

- **Expected:** limits that include 800
- **Actual:** `[10.0, 100.0]`. The second line is off the plot. Bokeh's range also ends at 100.
- **Where:** `apply_axis_spec` in both backends
- **Possible fix:** recompute from all drawn data, or leave autoscaling on.

### 9. Explicit log `lim` is overridden

```python
spec = bv.PlotSpec(x=bv.AxisSpec(scale="log", lim=(20, 80)))
_, ax = bv.plot_line([30, 50], [1, 2], spec=spec)
print([float(v) for v in ax.get_xlim()])
```

- **Expected:** `[20.0, 80.0]`
- **Actual:** `[10.0, 100.0]`. Same on bokeh.
- **Where:** the decade snap in `apply_axis_spec`, both backends
- **Possible fix:** skip the snap when `lim` is set.

### 10. Follow-up call turns a log axis linear

A call without `spec=` applies the default spec, whose scale is linear.

```python
_, ax = bv.plot_line([0, 1], [20, 80], spec=bv.PlotSpec(y=bv.AxisSpec(scale="log")))
bv.plot_line([0, 1], [30, 40], ax=ax)
print(ax.get_yscale())
```

- **Expected:** `log`
- **Actual:** `linear`. Same on bokeh.
- **Where:** `behaviz/core/plot_setup.py` and `apply_axis_spec`
- **Possible fix:** reuse the axes' stored spec when none is passed. Same root cause as #21.

### 11. `yerr=` on bars and unknown keywords silently ignored

Keywords not accepted by the draw call are routed to artist setters, and dropped if there is none.

```python
_, ax = bv.plot_bar([0, 1], [1, 2], yerr=[1, 1])
print(len(ax.collections))
bv.plot_bar([0, 1], [1, 2], not_a_keyword=1)
print("accepted")
```

- **Expected:** error bars; an error for the unknown keyword
- **Actual:** `0` error-bar artists, then `accepted`. Bokeh accepts both silently too.
- **Where:** `behaviz/backends/override.py` and both overriders
- **Possible fix:** raise on keywords nothing consumes. For `yerr`, pass it through or reject it.

### 12. `vertical` / `horizontal` extents ignored (bokeh)

```python
bv.set_renderer("bokeh")
_, fig = bv.plot_vertical(1, ymin=0.2, ymax=0.5)
print(type(fig.renderers[0].glyph).__name__)
```

- **Expected:** a line from 20% to 50% of the axis height
- **Actual:** a `VSpan`, which has no extent and covers the full height. `plot_horizontal(xmin, xmax)` discards its arguments the same way (from reading the code).
- **Where:** `behaviz/backends/bokeh/backend.py`, `vertical`, `horizontal`
- **Possible fix:** honour the extents, or raise when they are not the defaults.

### 13. `fill_between(where=...)` ignored (bokeh)

```python
bv.set_renderer("bokeh")
_, fig = bv.plot_fill_between([0, 1, 2, 3], [1, 1, 1, 1], 0, where=[True, True, False, False])
print([int(v) for v in fig.renderers[0].data_source.data["x"]])
```

- **Expected:** fill only over x = 0 to 1
- **Actual:** `[0, 1, 2, 3]`, filled everywhere
- **Where:** `behaviz/backends/bokeh/backend.py`, `fill_between`
- **Possible fix:** raise, or split into one area per run of `True`.

### 14. `symlog` / `logit` silently drawn as linear (bokeh)

```python
bv.set_renderer("bokeh")
spec = bv.PlotSpec(x=bv.AxisSpec(scale="symlog"))
_, fig = bv.plot_line([1, 10, 100], [1, 2, 3], spec=spec)
print(type(fig.x_scale).__name__)
```

- **Expected:** a symlog axis, or an error
- **Actual:** `LinearScale`. `logit` takes the same code path (not run).
- **Where:** `behaviz/backends/bokeh/backend.py`, `_scale_type`
- **Possible fix:** raise for unsupported scales.

### 15. Violin groups vanish

Matplotlib: a group containing one `NaN` gets an empty body.

```python
_, ax, vp = bv.plot_violin([0], [[1, np.nan, 3]])
v = vp["bodies"][0].get_paths()
print(len(v))
```

- **Expected:** a violin of the finite values, or an error
- **Actual:** `0` paths, so nothing is drawn and no warning is raised by behaviz.

Bokeh: a group with one value is skipped.

```python
bv.set_renderer("bokeh")
_, fig, vp = bv.plot_violin([0, 1], [[5.0], [1, 2, 3]])
print(len(vp["bodies"]))
```

- **Expected:** `2`, or an error
- **Actual:** `1`. A group with `NaN` raises on bokeh, which is acceptable.
- **Where:** `violin` in both backends
- **Possible fix:** raise on both for `NaN` and for groups too small to estimate.

### 16. `NaN` in `hue=` drops points

```python
_, ax = bv.plot_scatter([0, 1, 2], [1, 2, 3], hue=np.array([1.0, np.nan, 1.0]))
print(sum(len(c.get_offsets()) for c in ax.collections))
```

- **Expected:** `3`, or an error
- **Actual:** `2`. Same on bokeh. `group=` uses the same masking (not run).
- **Where:** `behaviz/core/grouping.py` (`NaN != NaN`)
- **Possible fix:** raise, or draw `NaN` as its own category.
- **Related:** `hue_order=` that omits a category also drops its points. That may be intended.

### 17. Mixed-sign stacked bars overlap

A negative value is stacked downward from the top of the positive bar.

```python
_, ax = bv.plot_bar([0, 0], [5, -3], hue=["a", "b"], dodge="stacked")
print([(float(p.get_y()), float(p.get_y() + p.get_height())) for p in ax.patches])
```

- **Expected:** `(0,5)` and `(0,-3)`
- **Actual:** `(0,5)` and `(5,2)`. The second bar covers part of the first. Same on bokeh.
- **Where:** `behaviz/manipulations/dodger.py`, `StackedDodge`
- **Possible fix:** keep separate running totals for positive and negative values.

---

## Misleading

### 18. Shared colorbar over different color scales (matplotlib)

Each image autoscales on its own, but one colorbar describes only one of them.

```python
with bv.grid(1, 2) as axs:
    bv.plot_image(np.arange(4.0).reshape(2, 2), ax=axs[0, 0])
    bv.plot_image(np.arange(4.0).reshape(2, 2) * 100, ax=axs[0, 1])
bv.shared_colorbar(axs[0, 0].get_figure(), axs, mappable=axs[0, 0].images[0])
print([tuple(float(v) for v in a.images[0].get_clim()) for a in axs.ravel()])
```

- **Expected:** one common scale, or an error
- **Actual:** `[(0.0, 3.0), (0.0, 300.0)]` under a bar that reads 0 to 3
- **Where:** `behaviz/backends/matplotlib/backend.py`, `shared_colorbar`
- **Possible fix:** raise when the panels' limits differ.

### 19. Image coordinates differ between backends

```python
data = np.arange(6.0).reshape(2, 3)
_, ax = bv.plot_image(data)
print([float(v) for v in ax.images[0].get_extent()])
bv.set_renderer("bokeh")
_, fig = bv.plot_image(data)
g = fig.renderers[0].glyph
print(g.x, g.y, g.dw, g.dh)
```

- **Matplotlib:** `[-0.5, 2.5, 1.5, -0.5]`. Row 0 is centred at y = 0, columns at 0, 1, 2.
- **Bokeh:** `0 0 3 2`. Row 0 is centred at y = 1.5, columns at 0.5, 1.5, 2.5.
- **Effect:** a point plotted at `(0, 0)` over the image lands on row 0 on matplotlib and on the corner of row 1 on bokeh. The docstring promises `(0, ncols, 0, nrows)`.
- **Where:** `image` in both backends
- **Possible fix:** choose one convention and apply it to both.

### 20. Pie accepts negative sizes (bokeh)

```python
bv.set_renderer("bokeh")
_, fig = bv.plot_pie([5, -1, 2])
print(len(fig.renderers))
```

- **Expected:** an error (matplotlib raises)
- **Actual:** draws `3` wedges
- **Where:** `behaviz/backends/bokeh/backend.py`, `pie`
- **Possible fix:** raise on negative sizes.

### 21. Follow-up calls wipe tick and axis labels (matplotlib)

The default spec is re-applied: `set_xscale` resets the ticks and empty labels overwrite the old ones.

```python
_, ax = bv.plot_bar("group", "score", data={"group": ["a", "b"], "score": [1, 2]})
bv.plot_text(0.5, 1, "hi", ax=ax)
print(repr(ax.get_xlabel()), [t.get_text() for t in ax.get_xticklabels()][:3])
```

- **Expected:** `'group' ['a', 'b']`
- **Actual:** `''` and numeric tick labels. `plot_pval`, `plot_horizontal` and numeric `plot_scatter` wipe the tick labels too. Bokeh keeps its ticks.
- **Where:** `apply_axis_spec` in `behaviz/backends/matplotlib/backend.py`
- **Possible fix:** in the `plot_function` wrapper, carry over stored ticks and labels when the new spec leaves them empty.
- **Workaround:** call `bv.set_xaxis(ax=ax, ticks=[...], label=...)` after the last plot call.

---

## Suspected, not verified

From reading the code only:

- Hover tooltips on categorical axes would show positions (0, 1, 2) instead of names.
- A stacked bokeh bar's tooltip would show its top, not its height.

Not audited: Sankey/alluvial drawing, bilog axes, presets.
