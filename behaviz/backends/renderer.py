from abc import ABC, abstractmethod
import numpy as np
from typing import Any

from ..spec.plot_spec import PlotSpec


# Each backend works with its own native objects.
# these are just placeholders for type hinting
BehavizFigure = Any
BehavizAxes = Any


class Renderer(ABC):
    name = ""
    """
    Abstract backend. Every backend implements this interface.
    Public plot functions talk only to this — never to matplotlib directly.
    """

    def __str__(self):
        return self.name

    @abstractmethod
    def make_figure(self, spec: PlotSpec):
        """Create and return a (fig, ax) equivalent for this backend."""
        pass

    @abstractmethod
    def get_figure(self, ax):
        """Get the figure of a given axes"""
        pass

    @abstractmethod
    def make_grid(
        self,
        spec: PlotSpec,
        placements,
        nrows: int,
        ncols: int,
        *,
        width_ratios=None,
        height_ratios=None,
        sharex: bool = False,
        sharey: bool = False,
        wspace=None,
        hspace=None,
        suptitle=None,
    ):
        """Create a multi-panel figure.

        ``placements`` is a list of :class:`~behaviz.core.layout.Placement`, each
        naming a panel and the block of cells it spans. Returns
        ``(fig, {name: ax})``.
        """
        pass

    # -- Optional capabilities -------------------------------------------------
    # Backends that can't express these inherit the raise, so a caller gets an
    # explicit error instead of a silently degraded figure.
    def _unsupported(self, feature: str, alternative: str) -> "NotImplementedError":
        return NotImplementedError(f"The {self.name} backend does not support {feature}. {alternative}")

    def make_inset(self, parent_ax, bounds, spec: PlotSpec = None):
        """Create an inset axes inside ``parent_ax``.

        ``bounds`` is ``(x, y, width, height)`` in parent-axes fractions.
        """
        raise self._unsupported(
            "inset axes",
            "Use the matplotlib backend, or place the inset as a separate panel.",
        )

    def shared_colorbar(self, fig, axes, mappable=None, **kwargs):
        """Draw one colorbar shared by several panels."""
        raise self._unsupported(
            "shared colorbars",
            "Use the matplotlib backend, or add a per-panel colorbar.",
        )

    def set_layout_engine(self, fig, engine: str) -> None:
        """Apply an automatic layout engine ("tight" / "constrained")."""
        raise self._unsupported(
            f"the {engine!r} layout engine",
            "Use the matplotlib backend, or set spacing explicitly with wspace/hspace.",
        )

    @abstractmethod
    def twin(self, ax, dim: str):
        """Second ``dim`` ("x"/"y") axis over ``ax``, sharing the other one."""

    def linked_axes(self, ax, dim: str) -> list:
        """Axes sharing ``ax``'s ``dim`` ("x"/"y") axis, ``ax`` included."""
        return [ax]

    def share_axis(self, ax, other, dim: str) -> None:
        """Link ``other``'s ``dim`` ("x"/"y") axis to ``ax``'s (separate panels; ``twin`` overlays one)."""
        raise self._unsupported("linking two panels' axes", "Use bv.grid(sharex=/sharey=) instead.")

    @abstractmethod
    def current_scale(self, ax, dim: str):
        """``(scale, bilog_c)`` the axes' ``dim`` axis has now."""

    @abstractmethod
    def position_extent(self, ax, dim: str):
        """``(min, max)`` of the data drawn along ``dim``, or ``None`` if there is none."""

    def refresh_category_ticks(self, ax, dim: str, labels: list) -> None:
        """Update a linked axes' category labels. No-op where linked axes share ticks."""

    @abstractmethod
    def get_xlims(self, ax):
        pass

    @abstractmethod
    def get_ylims(self, ax):
        pass

    @abstractmethod
    def apply_axis_spec(self, ax, spec: PlotSpec) -> None:
        """Apply axis labels, limits, grid, title, etc."""
        pass

    @abstractmethod
    def save(self, fig, path, **kwargs) -> str:
        """Write ``fig`` to ``path``, dispatching on the file extension.

        Raises ``BehavizSaveError`` for unsupported backend/format combinations.
        Returns the path written.
        """
        pass

    @abstractmethod
    def show(self, fig) -> None:
        """Display ``fig`` interactively (window, browser tab, or notebook cell)."""
        pass

    @abstractmethod
    def line(self, ax, x: np.ndarray, y: np.ndarray, **kwargs) -> None:
        pass

    @abstractmethod
    def scatter(self, ax, x: np.ndarray, y: np.ndarray, **kwargs) -> None:
        pass

    @abstractmethod
    def errorbar(self, ax, x, y, xerr=None, yerr=None, **kwargs) -> None:
        pass

    @abstractmethod
    def bar(self, ax, x, y, width, bottom=None, **kwargs) -> None:
        pass

    @abstractmethod
    def hbar(self, ax, x, y, width, bottom=None, **kwargs) -> None:
        pass

    @abstractmethod
    def step(self, ax, x, y, where="pre", **kwargs) -> None:
        pass

    @abstractmethod
    def violin(self, ax, ys, positions, **kwargs):
        pass

    @abstractmethod
    def text(self, ax, x, y, s, **kwargs):
        pass

    @abstractmethod
    def vertical(self, x, ymin, ymax, **kwargs):
        pass

    @abstractmethod
    def horizontal(self, x, ymin, ymax, **kwargs):
        pass

    @abstractmethod
    def image(self, ax, data, extent=None, origin="upper", cmap="viridis", vmin=None, vmax=None, **kwargs):
        pass

    @abstractmethod
    def colorbar(self, ax, mappable, cbar_spec):
        """Attach a colorbar for a colour-mapped artist (e.g. the result of image())."""
        pass

    @abstractmethod
    def fill_between(self, ax, x, y1, y2=0, **kwargs):
        pass

    @abstractmethod
    def pie(self, ax, sizes, labels=None, colors=None, autopct=None, **kwargs):
        pass

    @abstractmethod
    def hexbin(self, ax, x, y, gridsize=30, cmap="viridis", **kwargs):
        pass

    @abstractmethod
    def contour(self, ax, x, y, z, levels=10, filled=False, cmap="viridis", **kwargs):
        """Contour lines (``filled=False``) or bands (``filled=True``) of grid ``z``
        sampled at 1-D coordinates ``x`` (columns) and ``y`` (rows)."""
        pass

    @abstractmethod
    def sankey(self, ax, layout, **kwargs):
        """Draw a precomputed flow layout (ribbons + nodes) on ``ax``."""
        pass

    @abstractmethod
    def alluvial(self, ax, layout, **kwargs):
        """Draw a precomputed multi-stage flow layout on ``ax``."""
        pass
