"""Opt-in hover tooltips, shared by both backends.

Flow
----
1. The outermost ``@plot_function`` call pops the hover keywords and opens a
   *session* (a ``ContextVar``). Nested calls (composite parts, ``group=``/``hue=``
   series) see the open session and drop their own hover keywords.
2. While the session is open, each renderer plot method :func:`register`\\ s one
   :class:`Candidate` holding the *data* values it drew (not the glyph geometry).
3. When the outermost call finishes, :func:`select` keeps, per axes, only the
   candidates of the best :data:`PRIORITY`; :func:`texts` formats their tooltip
   text in Python, and the backend :class:`HoverEngine` attaches it.

Tooltip text is computed from the data here, once, so both backends show the
same values: numbers to 3 significant digits (integer digits are never dropped),
dates as dates, categories as their labels, dodged bars at their category.
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

import numpy as np

HOVER_KW = "hover_annotate"  # bool — the opt-in switch
HOVER_LABELS_KW = "hover_labels"  # tuple[str, str] — (xlabel, ylabel) shown in tooltip
HOVER_FORMAT_KW = "hover_format"  # str — Python format string, same on every backend
HOVER_VALUES_KW = "_hover_values"  # internal: {"x"/"y": values} shown instead of the drawn ones

# Per axes, only the best (lowest) priority present gets tooltips, so a composite's
# parts do not stack tooltips on top of each other. Types not listed never hover.
PRIORITY: dict[str, int] = {
    "scatter": 1,
    "errorbar": 2,
    "bar": 3,
    "hbar": 3,
    "line": 4,
    "step": 4,
    "pie": 5,
    "hexbin": 6,
    "image": 6,
}

DIGITS = 3


@dataclass
class Candidate:
    """One drawn element that could carry tooltips."""

    kind: str
    target: Any  # axes (matplotlib) / figure or twin (bokeh)
    renderers: list
    x: Any = None  # data values, one per point (or None)
    y: Any = None
    anchor: tuple | None = None  # drawn (x, y) per point, where a point-hover snaps (matplotlib)
    extra: dict = field(default_factory=dict)
    tag: dict = field(default_factory=dict)  # hue/group/original values from the decorator


@dataclass
class Session:
    opts: dict
    candidates: list = field(default_factory=list)


_SESSION: ContextVar[Session | None] = ContextVar("behaviz_hover_session", default=None)
_TAG: ContextVar[dict] = ContextVar("behaviz_hover_tag", default={})


def pop_hover_kwargs(kwargs: dict) -> dict | None:
    """Strip the reserved hover keys out of ``kwargs`` (mutating it in place).

    Returns ``None`` when the user did not opt in, else ``{"labels", "format"}``.
    The keys are always removed, so they can never reach a native plot call.
    """
    enabled = bool(kwargs.pop(HOVER_KW, False))
    labels = kwargs.pop(HOVER_LABELS_KW, None)
    fmt = kwargs.pop(HOVER_FORMAT_KW, None)
    if not enabled:
        return None
    if labels is not None and (
        isinstance(labels, str) or len(labels) != 2 or not all(isinstance(s, str) for s in labels)
    ):
        raise ValueError(f"`{HOVER_LABELS_KW}` must be a pair of strings (xlabel, ylabel), got {labels!r}.")
    if fmt is not None and not isinstance(fmt, str):
        raise ValueError(f"`{HOVER_FORMAT_KW}` must be a str, got {type(fmt).__name__}.")
    return {"labels": labels, "format": fmt}


def session() -> Session | None:
    return _SESSION.get()


def open_session(opts: dict):
    return _SESSION.set(Session(opts))


def close_session(token) -> None:
    _SESSION.reset(token)


def push_tag(tag: dict):
    return _TAG.set({**_TAG.get(), **tag})


def pop_tag(token) -> None:
    _TAG.reset(token)


def register(kind: str, target: Any, renderers, x=None, y=None, anchor=None, **extra) -> None:
    """Record a drawn element as a hover candidate (no-op outside a hover session)."""
    s = _SESSION.get()
    if s is None or kind not in PRIORITY:
        return
    renderers = renderers if isinstance(renderers, (list, tuple)) else [renderers]
    s.candidates.append(
        Candidate(kind, target, [r for r in renderers if r is not None], x, y, anchor, extra, dict(_TAG.get()))
    )


def cell_centres(cx, cy, width: float, height: float):
    """Hexbin centres within 1e-6 of a cell from 0 set to 0: matplotlib pads the binning range
    by 1e-9 of the data range, so a centre at 0 would read e.g. ``-6e-09``."""
    cx, cy = np.array(cx, dtype=float), np.array(cy, dtype=float)
    cx[np.abs(cx) < 1e-6 * width] = 0.0
    cy[np.abs(cy) < 1e-6 * height] = 0.0
    return cx, cy


def select(candidates: list) -> dict[int, list]:
    """Per axes, keep only the candidates of the best priority present."""
    by_target: dict[int, list] = {}
    for c in candidates:
        by_target.setdefault(id(c.target), []).append(c)
    out = {}
    for key, cs in by_target.items():
        best = min(PRIORITY[c.kind] for c in cs)
        out[key] = [c for c in cs if PRIORITY[c.kind] == best]
    return out


# ---------------------------------------------------------------------------
# Tooltip text
# ---------------------------------------------------------------------------
def fmt_value(v: Any) -> str:
    """Display one value: 3 significant digits, but never drop integer digits."""
    if v is None:
        return ""
    if isinstance(v, np.datetime64):
        return str(np.datetime_as_string(v, unit="auto"))
    if isinstance(v, (str, np.str_)):
        return str(v)
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    if not math.isfinite(f):
        return str(f)
    if f.is_integer() and abs(f) < 1e16:
        return str(int(f))
    a = abs(f)
    if a >= 1:  # round to 3 significant digits, but keep every integer digit (12345.6 -> 12346)
        out = f"{f:.{max(DIGITS - (int(math.log10(a)) + 1), 0)}f}"
        return out.rstrip("0").rstrip(".") if "." in out else out
    return f"{f:.{DIGITS}g}"


def _display(values, n: int, cats: list | None) -> list[str]:
    """Format a column; integer positions on a categorical axis show their label."""
    if values is None:
        return [""] * n
    arr = np.broadcast_to(np.asarray(values), n)
    out = []
    for v in arr:
        if cats and arr.dtype.kind in "fiu" and np.isfinite(v) and float(v).is_integer() and 0 <= v < len(cats):
            out.append(str(cats[int(v)]))
        else:
            out.append(fmt_value(v))
    return out


def _err(err, n: int) -> tuple[np.ndarray, np.ndarray] | None:
    """(lower, upper) magnitudes, each length n, from a ±err of shape (), (n,) or (2, n)."""
    if err is None:
        return None
    e = np.asarray(err, dtype=float)
    if e.ndim == 2:
        return np.broadcast_to(e[0], n), np.broadcast_to(e[1], n)
    e = np.broadcast_to(e, n)
    return e, e


def _with_err(vals: list[str], err) -> list[str]:
    if err is None:
        return vals
    lo, hi = err
    return [
        f"{v} ± {fmt_value(a)}" if a == b else f"{v} (−{fmt_value(a)} / +{fmt_value(b)})" for v, a, b in zip(vals, lo, hi)
    ]


def texts(c: Candidate, labels: tuple[str, str], categories: dict, fmt: str | None) -> list[str]:
    """Tooltip text, one entry per point of ``c`` (one per wedge for a pie)."""
    xl, yl = labels
    if c.kind == "image":
        return []  # per-pixel values are looked up by the engine
    tag = c.tag
    xv = tag.get("values", {}).get("x", tag.get("pos", {}).get("x", c.x))
    yv = tag.get("values", {}).get("y", tag.get("pos", {}).get("y", c.y))

    if c.kind == "pie":
        sizes = np.asarray(c.extra["sizes"], dtype=float)
        names = c.extra.get("labels")
        names = [str(n) for n in names] if names is not None else [f"slice {i}" for i in range(len(sizes))]
        total = sizes.sum()
        rows = [[(name, f"{fmt_value(s)} ({fmt_value(100 * s / total)}%)")] for name, s in zip(names, sizes)]
        fields = [{"label": name, "size": fmt_value(s), "percent": fmt_value(100 * s / total)} for name, s in zip(names, sizes)]
    else:
        n = len(np.atleast_1d(c.x if c.x is not None else c.y))
        xs = _display(xv, n, categories.get("x"))
        ys = _display(yv, n, categories.get("y"))
        xs = _with_err(xs, _err(c.extra.get("xerr"), n))
        ys = _with_err(ys, _err(c.extra.get("yerr"), n))
        rows = [[(xl, a), (yl, b)] for a, b in zip(xs, ys)]
        fields = [{"x": a, "y": b} for a, b in zip(xs, ys)]
        if "count" in c.extra:
            counts = _display(c.extra["count"], n, None)
            for r, f, k in zip(rows, fields, counts):
                r.append(("count", k))
                f["count"] = k
        for key in ("group", "hue"):
            if key in tag:
                name, value = tag[key]
                for r, f in zip(rows, fields):
                    r.append((name, fmt_value(value)))
                    f[key] = fmt_value(value)

    if fmt is None:
        return ["\n".join(f"{k}: {v}" for k, v in r) for r in rows]
    try:
        return [fmt.format(xl=xl, yl=yl, **f) for f in fields]
    except (KeyError, IndexError) as e:
        raise ValueError(
            f"`{HOVER_FORMAT_KW}` uses an unknown field {e}; this plot offers {sorted(['xl', 'yl', *fields[0]])}."
        ) from None


class HoverEngine(ABC):
    """Backend-specific tooltip attacher; one instance lives on each renderer."""

    @abstractmethod
    def attach(self, target: Any, candidates: list, texts: list[list[str]], labels: tuple[str, str]) -> None:
        """Attach tooltips for ``candidates`` (all on ``target``); ``texts[i]`` belongs to ``candidates[i]``."""
        raise NotImplementedError
