# Composite plots

One idea behind behaviz is to give flexibility and freedom to create composite plots using the provided primitives. That's why every primitive outputs a figure and an axes object, so it can be used with others and if needed directly modified with the selected backends' built-in methods (e.g. ```ax.set_xlim()``` for matplotlib).

## Regression

Scatter with a least-squares polynomial fit (`order=`) and the `ci`% confidence band of the
fitted mean (`ci=None` for no band). The line spans min(x) to max(x) only; `hue=` fits each
series separately. Style parts with `scatter_` / `line_` / `band_` prefixes:

```python
fig, ax = bv.plot_regression("rt", "accuracy", data=df, order=2, band_alpha=0.3)
```

## Q-Q plot

Sorted samples against the matching quantiles of a distribution (`scipy.stats.probplot`).
`dist` is a `scipy.stats` name or a frozen distribution (`stats.t(df=5)`); `line` is `"fit"`
(least-squares line through the points), `"identity"` (y = x) or `None`. Style parts with
`scatter_` / `line_` prefixes:

```python
fig, ax = bv.plot_qq(residuals, dist="norm", line="fit")
```

## 2-D histogram

The 2-D distribution of `(x, y)` points, three ways:

- `kind="hist"`: counts in `bins` equal-width rectangles spanning the data (`np.histogram2d`;
  the last bin includes its right edge). `bins` is an int or `(nx, ny)`.
- `kind="hex"`: counts in hexagons, `bins` hexagons across x.
- `kind="kde"`: Gaussian KDE density as filled contours, on a grid reaching 3 bandwidths past
  the data. `levels` and `bw_method` tune it.

`"hist"` and `"hex"` need linear axes and raise otherwise.

`hue=` / `group=` (or a single `color=`) work with `kind="kde"` only: each group is drawn as
contour lines in its own colour, so groups don't cover each other. Each group's density is its
own (it integrates to 1 whatever the group's size) with its own levels, so lines are not
comparable in height across groups. `"hist"` / `"hex"` raise, as overlaid groups would hide
each other.

```python
fig, ax = bv.plot_hist2d("rt", "accuracy", data=df, kind="kde", colorbar="density")
```

## Joint plot

`(x, y)` in a main panel, with each variable's distribution along the top and right edges. The
main panel depends on `kind`: `"scatter"`, `"reg"` (`plot_regression`), or `"hist"` / `"hex"` /
`"kde"` (`plot_hist2d`). The edges are histograms of `bins` equal-width bins spanning the data
(for `"hist"` the same edges as the 2-D bins), or 1-D KDE curves for `"kde"`. The top panel
shares the main panel's x axis and the right panel its y axis, so `lim`, `invert` and `scale`
set on the main panel apply to the edges too.

It always makes its own 3-panel figure (`ax=` raises) and returns the main panel plus the edges:

```python
fig, ax, edges = bv.plot_joint("rt", "accuracy", data=df, kind="kde", ratio=4)
edges["x"], edges["y"]  # top and right panels
```

Style the main panel with `joint_` and the edges with `marginal_` prefixes
(`marginal_color="grey"`).

`hue=` works with `kind="kde"`: each group gets its own contour lines in the main panel and its
own KDE curve on each edge, all in the group's colour (`hue_order` / `palette` as elsewhere).
Each group's density is its own (integrates to 1 whatever the group's size), so heights are not
comparable across groups. Other kinds, and `group=`, raise.

```python
fig, ax, edges = bv.plot_joint("rt", "accuracy", data=df, kind="kde", hue="condition")
```

## Building your own plots

We will build a boxplot as an example. First, set a spec that you want to use (optional)

```python
import behaviz as bv
from behaviz.spec import PlotSpec, AxisSpec, FigureSpec

BOXPLOT_SPEC = PlotSpec(
    figure=FigureSpec(figsize=(10, 10), dpi=300),
    x=AxisSpec(scale="linear", spines=["bottom", "left"]),
    y=AxisSpec(scale="linear", spines=["bottom", "left"]),
    title="Boxplot plot",
)
```

A simple boxplot can be composed of a ```plot_bar``` and a ```plot_errorbar```. And we can use the ```canvas``` context manager to quickly combine the plots

```python
pos    = np.array([1.0, 2.0, 3.0, 4.0])
dists  = [rng.normal(loc=p, scale=0.5, size=200) for p in pos]

with bv.canvas(spec=BOXPLOT_SPEC, ax=ax) as ax:
    # plot the errorbar with min and max extrema
    mins = np.array([np.nanmin(yi) for yi in dists])
    maxs = np.array([np.nanmax(yi) for yi in dists])
    medians = np.array([np.nanmedian(yi) for yi in dists])

    err = np.column_stack((medians - mins, maxs - medians))

    _, ax = bv.plot_errorbar(pos, medians, yerr=err, color="#000000", linewidth=0,capsize=4, ecolor="#000000")

    # plot the bars with IQR-median-IQR
    t_iqr = np.array([np.nanquantile(yi, q=0.75) for yi in dists])
    l_iqr = np.array([np.nanquantile(yi, q=0.25) for yi in dists])
    
    
    _, ax = bv.plot_bar(pos, l_iqr - medians, bottom=medians,color="#FFFFFF",edgecolor="#000000")
    _, ax = bv.plot_bar(pos, t_iqr - medians, bottom=medians,color="#FFFFFF",edgecolor="#000000")

```

![boxplot_plot](../res/boxplot.png)

behaviz already comes with some composed plots built-in. They live under `behaviz.composite_plots`. Available modules (so far): `boxplot`, `raincloudplot`, `lollipopplot`, `parallelplot`, `hist1dplot`

!!! warning "Composite plot API's can change"
