from __future__ import annotations


import numpy as np

from behaviz.backends.hover import HoverEngine


class _HoverState:
    """Per-axes hover controller.

    A single annotation box and one ``motion_notify_event`` callback are shared
    across every series drawn on the axes, so adding three traces does not stack
    three independent tooltips.  On each mouse move we find the nearest data
    point (in *display* pixels) across all registered series and, if it falls
    within ``pixel_radius``, show its value.
    """

    def __init__(self, ax, pixel_radius: float = 25.0) -> None:
        self.ax = ax
        self.fig = ax.figure
        self.radius = pixel_radius
        self.series: list[dict] = []

        self.annot = ax.annotate(
            "",
            xy=(0, 0),
            xytext=(12, 12),
            textcoords="offset points",
            bbox=dict(boxstyle="round,pad=0.4", fc="#ffffe0", ec="0.4", alpha=0.95),
            arrowprops=dict(arrowstyle="->", color="0.4"),
            fontsize=8,
            zorder=10_000,
            annotation_clip=False,
        )
        self.annot.set_visible(False)
        self.cid = self.fig.canvas.mpl_connect("motion_notify_event", self._on_move)

    def add_series(self, x, y, texts: list[str]) -> None:
        # Units (dates, …) to axis floats; non-finite points can never be the nearest one.
        x = np.asarray(self.ax.xaxis.convert_units(np.asarray(x)), dtype=float).ravel()
        y = np.asarray(self.ax.yaxis.convert_units(np.asarray(y)), dtype=float).ravel()
        x, y = np.broadcast_arrays(x, y)
        ok = np.isfinite(x) & np.isfinite(y)
        self.series.append(dict(x=x[ok], y=y[ok], text=[t for t, k in zip(texts, ok) if k]))

    def _on_move(self, event) -> None:
        if event.inaxes is not self.ax or event.x is None:
            self._hide()
            return

        best = None  # (dist2, x_value, y_value, series, index)
        for s in self.series:
            if not len(s["x"]):
                continue
            pts = self.ax.transData.transform(np.column_stack([s["x"], s["y"]]))
            d2 = (pts[:, 0] - event.x) ** 2 + (pts[:, 1] - event.y) ** 2
            d2 = np.where(np.isfinite(d2), d2, np.inf)  # e.g. y <= 0 on a log axis
            i = int(np.argmin(d2))
            if best is None or d2[i] < best[0]:
                best = (d2[i], s["x"][i], s["y"][i], s, i)

        if best is None or best[0] > self.radius**2:
            self._hide()
            return

        _, xv, yv, s, i = best
        self.annot.xy = (xv, yv)
        self.annot.set_text(s["text"][i])
        self.annot.set_visible(True)
        self.fig.canvas.draw_idle()

    def _hide(self) -> None:
        if self.annot.get_visible():
            self.annot.set_visible(False)
            self.fig.canvas.draw_idle()


class MatplotlibHoverEngine(HoverEngine):
    """Attaches an interactive 'nearest point' tooltip to a matplotlib axes.

    Note
    ----
    Hover events only fire on an *interactive* matplotlib backend (Qt, TkAgg,
    ``%matplotlib widget`` / ``notebook`` in Jupyter, …).  With the non-interactive
    Agg backend the annotation is created but never triggered — it does not error,
    it simply has nothing to listen to.
    """

    def attach(self, ax, candidates: list, texts: list[list[str]], labels) -> None:
        state = getattr(ax, "_behaviz_hover", None)
        if state is None:
            state = _HoverState(ax)
            # Stash on the axes so subsequent series share one annotation/callback.
            ax._behaviz_hover = state
        for c, t in zip(candidates, texts):
            x, y = c.anchor if c.anchor is not None else (c.x, c.y)
            state.add_series(x, y, t)
