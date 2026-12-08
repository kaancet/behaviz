# Hover tooltips

Opt-in tooltips that show the data under the cursor. Bokeh renders them in the browser;
matplotlib shows them only in an interactive window (Qt, Tk, `%matplotlib widget`).

```python
bv.plot_scatter(x, y, hover_annotate=True)
bv.plot_scatter("time", "volt", data=df, hover_annotate=True)       # rows read "time: …", "volt: …"
bv.plot_scatter(x, y, hover_annotate=True, hover_labels=("Time", "Voltage"))
bv.plot_scatter(x, y, hover_annotate=True, hover_format="{xl}={x} | {yl}={y}")
```

## What the tooltip shows

The text is built from your data in Python, so both backends show the same thing:

- numbers to 3 significant digits, without dropping integer digits (`12345.6` → `12346`);
- dates as dates, categories as their labels;
- `±err` on error bars, the bar's own height (not its stacked top), `count` on hexbins,
  `size (percent%)` on pie slices;
- the `hue=` / `group=` value, named after its column when it is one;
- the data, not the drawn position, where a plot moves it: dodged bars, ridge offsets
  and normalisation, jittered or beeswarm points, lollipop heads on a `bottom`, a box's
  Q1 – Q3 range.

Labels default to the axis labels (column names from `data=` fill them), else `x` / `y`.
`hover_format` is a Python format string with the fields `xl`, `yl`, `x`, `y` (already
formatted text) and, where they exist, `count`, `hue`, `group`; a pie offers `label`,
`size`, `percent`.

## Which plots hover

| Plot type | Priority | bokeh | matplotlib |
|---|---|---|---|
| scatter | 1 | ✓ | ✓ |
| errorbar | 2 | ✓ | ✓ |
| bar / hbar | 3 | ✓ | ✓ |
| line / step | 4 | ✓ | ✓ |
| pie | 5 | ✓ | — |
| hexbin / image | 6 | ✓ | hexbin only |

Anything else (`fill_between`, `violin`, `contour`, `text`, …) has no tooltips; asking
for them where nothing in the plot can hover gives a warning.

**Composite plots** draw several parts. On each axes only the parts of the best
priority present get tooltips, so they never stack: a regression plot hovers its
points, not its fit line; a boxplot hovers its outliers (or its boxes when there are
none). Panels are separate axes, so `plot_joint` hovers its main panel *and* its
marginals.

## Limits (matplotlib)

The tooltip snaps to the nearest point within 25 px. It does not fire on the base axes
under a twin axes, and a tooltip still showing when you save ends up in the file.
