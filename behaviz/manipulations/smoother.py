import numpy as np
from typing import Literal
from abc import ABC, abstractmethod


class _SmootherStrategy(ABC):
    @abstractmethod
    def apply(
        self,
        x: np.ndarray,
        y: np.ndarray,
        window: int,
        axis: Literal["x", "y"],
        **params,
    ) -> tuple[np.ndarray, np.ndarray]:
        pass


def _convolve(values: np.ndarray, kernel: np.ndarray) -> np.ndarray:
    """Centred convolution, same length as ``values``. Near the ends the kernel is
    renormalised over the samples that exist, instead of padding with zeros."""
    start = (len(kernel) - 1) // 2
    keep = slice(start, start + len(values))
    weight = np.convolve(np.ones(len(values)), kernel)[keep]
    return np.convolve(values, kernel)[keep] / weight


class BoxcarSmooth(_SmootherStrategy):
    def apply(self, x, y, *, axis="y", window=5, **_):
        kernel = np.ones(window) / window
        if axis == "x":
            x = np.convolve(x, kernel, mode="same")
        elif axis == "y":
            y = np.convolve(y, kernel, mode="same")
        else:
            raise ValueError(f"Unknown coordinate axis {axis}")
        return x, y


class GaussianSmooth(_SmootherStrategy):
    def apply(self, x, y, *, axis="y", window=5, sigma=1.0, **_):
        t = np.arange(window) - window // 2
        kernel = np.exp(-0.5 * (t / sigma) ** 2)
        kernel /= kernel.sum()

        if axis == "x":
            x = _convolve(x, kernel)
        elif axis == "y":
            y = _convolve(y, kernel)
        else:
            raise ValueError(f"Unknown coordinate axis {axis}")
        return x, y
