import functools
import warnings
from dataclasses import replace
from typing import Optional, Callable, Sequence

from ..backends.renderer_manager import get_renderer
from ..backends.renderer import BehavizAxes
from ..backends import hover
from ..spec.plot_spec import PlotSpec
from .data_source import resolve
from .channels import Channel, coerce_channel, check_lengths
from .context import get_active_canvas, set_axes_spec, get_axes_spec, get_axes_categories, set_axes_categories
from .grouping import pop_grouping, needs_grouping, build_series
from .errors import data_error, describe

# Channel names that map onto an axis for label auto-filling.
_CHANNEL_AXIS = {"x": "x", "y": "y", "ys": "y", "y1": "y"}


def plot_function(
    default_spec: PlotSpec,
    channels: Sequence[Channel] = (),
    grouping: Optional[str] = None,
):
    """
    Decorator factory for behaviz plot functions.

    Parameters
    ----------
    default_spec : PlotSpec
        The module-level default spec to use when the caller does not supply one.
    channels : Sequence[Channel]
        Declarative contracts for the function's data-carrying parameters, in
        the same order as its leading positional parameters. For every declared
        channel the decorator:
          1. binds it to the matching positional arg or keyword,
          2. resolves a column-name string against the ``data=`` keyword
             (which is reserved and consumed here — it never reaches the body),
          3. coerces the value to the channel's kind (scalars to length-1
             arrays, trivial 2-D squeezed, 2-D-to-list-of-rows for "vectors"…),
          4. enforces ``same_length_as`` constraints with errors that name the
             offending parameter.
        The function body therefore always sees clean, normalised arrays.
    grouping : {"overlay", "dodge"} or None
        Whether this plot supports ``group=``/``hue=`` (and how). ``"overlay"``
        draws colored series in place; ``"dodge"`` shifts categories side by
        side (bars/error bars). ``None`` (default) rejects group/hue.

    The wrapped function must accept `ax` and `spec` as keyword-only arguments
    and must return either:
      - ax                    (simple case)
      - (ax, extra_object)    (e.g. violinplot returns the vplot dict too)
    """

    def decorator(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def wrapper(*args, ax: Optional[BehavizAxes] = None, spec: Optional[PlotSpec] = None, **kwargs):
            # Hover keys are popped at every level. Only the outermost call opens a
            # session; composite parts and group/hue series register into it.
            opts = hover.pop_hover_kwargs(kwargs)
            values = kwargs.pop(hover.HOVER_VALUES_KW, None)
            tag = hover.push_tag({"values": values}) if values is not None else None
            try:
                if opts is None or hover.session() is not None:
                    return _draw(*args, ax=ax, spec=spec, **kwargs)
                token = hover.open_session(opts)
                try:
                    out = _draw(*args, ax=ax, spec=spec, **kwargs)
                    sess = hover.session()
                finally:
                    hover.close_session(token)
                _attach_hover(wrapper.__name__, sess)
                return out
            finally:
                if tag is not None:
                    hover.pop_tag(tag)

        def _draw(*args, ax: Optional[BehavizAxes] = None, spec: Optional[PlotSpec] = None, **kwargs):
            spec_provided = spec is not None
            spec = spec or default_spec
            func_name = wrapper.__name__  # factory plots overwrite the wrapper name
            data = None
            gspec = None

            # Inside a `bv.canvas(...)` block, bare plot calls (no explicit ax)
            # draw onto the block's shared axes and inherit its spec unless the
            # caller passed one. Done before channel resolution so autolabel fills
            # the canvas spec's empty labels (not a throwaway default). No-op
            # outside a block.
            if ax is None:
                active = get_active_canvas()
                if active is not None:
                    ax = active.ax
                    if not spec_provided:
                        spec = active.spec

            if ax is not None and not spec_provided:
                spec = _keep_scales(ax, spec)

            categories = merged_categories(func_name, ax) if ax is not None else {}
            n_before = {dim: len(labels) for dim, labels in categories.items()}

            if channels:
                data = kwargs.pop("data", None)
                gspec = pop_grouping(kwargs)
                args, kwargs, spec = _apply_channels(func_name, channels, args, kwargs, data, spec, categories)

            # Both checks run before anything is drawn.
            for dim, labels in categories.items():
                check_categorical_scale(func_name, dim, getattr(spec, dim).scale)
                n = n_before.get(dim, 0)
                if ax is not None and len(labels) > n:
                    _check_slots_free(func_name, ax, dim, n)

            standalone = ax is None

            # group=/hue= splits one call into per-category series. Resolved here
            # (after channels) and enables the legend when a hue is used.
            if needs_grouping(gspec):
                if grouping is None:
                    raise data_error(
                        func_name,
                        "does not support `group=` / `hue=`.",
                        hint="grouping works on line/scatter/step/bar/errorbar/fill_between.",
                    )
                if gspec.hue is not None:
                    spec = replace(spec, show_legend=True)

            if standalone:
                fig, ax_ = get_renderer().make_figure(spec)
            else:
                fig = get_renderer().get_figure(ax)
                ax_ = ax

            if needs_grouping(gspec):
                for s in build_series(func_name, channels, args, kwargs, data, gspec, grouping):
                    tag = hover.push_tag(s.hover)
                    try:
                        fn(*s.args, ax=ax_, spec=spec, **s.kwargs)
                    finally:
                        hover.pop_tag(tag)
                _finish(ax_, spec, categories)
                return fig, ax_

            result = fn(*args, ax=ax_, spec=spec, **kwargs)

            # Support (ax, extra) return values (e.g. violinplot)
            if isinstance(result, tuple):
                returned_ax, extra = result[0], result[1:]
                _finish(returned_ax, spec, categories)
                return (fig, returned_ax, *extra)
            else:
                _finish(result, spec, categories)
                return fig, result

        return wrapper

    return decorator


def _keep_scales(ax, spec: PlotSpec) -> PlotSpec:
    """A call without ``spec=`` must not reset a log (etc.) axis to the default's linear."""
    for dim in ("x", "y"):
        scale, bilog_c = get_renderer().current_scale(ax, dim)
        # anything else is linear, or a matplotlib scale a spec cannot hold
        if scale in ("log", "symlog", "logit", "bilog"):
            spec = replace(spec, **{dim: replace(getattr(spec, dim), scale=scale, bilog_c=bilog_c)})
    return spec


def merged_categories(func_name: str, ax) -> dict[str, list]:
    """String labels already on ``ax``, including those of axes linked to it
    (sharex/sharey/twin), which must all read the same label at the same position."""
    merged: dict[str, list] = {}
    for dim in ("x", "y"):
        lists = [get_axes_categories(a).get(dim, []) for a in get_renderer().linked_axes(ax, dim)]
        longest = max(lists, key=len, default=[])
        if any(labels != longest[: len(labels)] for labels in lists):
            raise data_error(
                func_name,
                f"linked axes have different {dim} labels at the same positions.",
                details={"labels": lists},
                hint="link the axes (sharex/sharey) before drawing on them.",
            )
        if longest:
            merged[dim] = longest
    return merged


def check_categorical_scale(func_name: str, dim: str, scale: str) -> None:
    """Categories sit at 0, 1, 2…: a non-linear scale hides or moves them."""
    if scale != "linear":
        raise data_error(
            func_name,
            f"the {dim} axis holds text categories, so its scale must be linear, not {scale!r}.",
        )


def _check_slots_free(func_name: str, ax, dim: str, n: int) -> None:
    """New labels go to positions ``n`` onwards. Data already there (or any data,
    on an axis with no labels yet) would be silently relabelled."""
    for linked in get_renderer().linked_axes(ax, dim):
        extent = get_renderer().position_extent(linked, dim)
        # ponytail: bars wider than 1 spill past n - 0.5 and are refused too.
        if extent is not None and (n == 0 or extent[1] > n - 0.5):
            raise data_error(
                func_name,
                f"cannot add text labels: the {dim} axis already holds data where they would go.",
                details={f"{dim} data range": extent},
                hint="draw onto a separate axes, or pass numeric positions.",
            )


def _attach_hover(func_name: str, sess) -> None:
    """Attach tooltips for what the finished call drew: per axes, the best-priority parts only."""
    groups = hover.select(sess.candidates)
    r = get_renderer()
    if not groups:
        warnings.warn(
            f"{func_name}: hover_annotate=True, but nothing in this plot supports hover on the "
            f"{r.name} backend; no tooltips were added.",
            stacklevel=3,
        )
        return
    for cs in groups.values():
        target = cs[0].target
        labels = sess.opts["labels"]
        if labels is None:
            spec = get_axes_spec(target)
            labels = ((spec.x.label if spec else "") or "x", (spec.y.label if spec else "") or "y")
        cats = get_axes_categories(target)
        r.hover_engine.attach(target, cs, [hover.texts(c, labels, cats, sess.opts["format"]) for c in cs], labels)


def _finish(ax, spec: PlotSpec, categories: dict) -> None:
    """Everything after a successful draw. Labels are stored only here, so a failed
    call leaves none behind."""
    r = get_renderer()
    r.apply_axis_spec(ax, spec)
    set_axes_spec(ax, spec)
    for dim in ("x", "y"):
        linked = r.linked_axes(ax, dim)  # also lets bokeh register the figure
        if dim not in categories:
            continue
        for a in linked:
            set_axes_categories(a, {**get_axes_categories(a), dim: categories[dim]})
            if a is not ax:
                r.refresh_category_ticks(a, dim, categories[dim])


def _is_str_seq(value) -> bool:
    """True for a non-empty sequence whose every element is a string (a categorical
    axis), False for a bare string or anything numeric."""
    if isinstance(value, str):
        return False
    try:
        return len(value) > 0 and all(isinstance(e, str) for e in value)
    except TypeError:
        return False


def _categorize(values, prior: list) -> tuple[list[int], list]:
    """Map string labels to positions, one per unique label in first-seen order,
    after any ``prior`` labels. Returns ``(positions, all_labels)``."""
    index = {label: i for i, label in enumerate(prior)}
    positions = [index.setdefault(v, len(index)) for v in values]
    return positions, list(index)


def _apply_channels(
    func_name: str,
    channels: Sequence[Channel],
    args: tuple,
    kwargs: dict,
    data,
    spec: PlotSpec,
    categories: dict,
) -> tuple[tuple, dict, PlotSpec]:
    """Bind, resolve, coerce and cross-check the declared data channels.

    Returns the rewritten args/kwargs plus a spec that may have had its x/y
    axis labels auto-filled from originating column names. ``categories`` holds
    the string labels already on the axes and is updated in place.
    """
    args = list(args)
    bound: dict = {}

    for i, ch in enumerate(channels):
        if i < len(args):
            raw, slot = args[i], ("args", i)
        elif ch.name in kwargs:
            raw, slot = kwargs[ch.name], ("kwargs", ch.name)
        else:
            continue  # not supplied — the function signature's default applies

        if isinstance(raw, str):
            if data is None:
                raise data_error(
                    func_name,
                    f"`{ch.name}` is a string but no `data=` was given.",
                    details={ch.name: describe(raw)},
                    hint="pass data=<dataframe or dict of arrays> to plot by column name, "
                    "or pass the values themselves.",
                )
            value = resolve(raw, data)
            # Free clarity win: when a channel came from a named column and the
            # matching axis has no label yet, use the column name.
            if ch.name in _CHANNEL_AXIS:
                spec = _autolabel(spec, _CHANNEL_AXIS[ch.name], raw)
        else:
            value = raw

        # A dict for a labelled vectors channel: values become the groups, keys
        # become that axis's tick labels (unless the caller already set ticks).
        if ch.labels_to and isinstance(value, dict):
            labels = list(value.keys())
            value = list(value.values())
            axis = getattr(spec, ch.labels_to)
            if axis.ticks is None:
                spec = replace(spec, **{ch.labels_to: replace(axis, ticks=labels)})

        # Categorical position axis: a sequence of strings becomes integer
        # positions, one per unique label, and the labels become that axis's tick
        # labels (unless the caller already set ticks).
        if ch.categorical and _is_str_seq(value):
            axis_name = _CHANNEL_AXIS[ch.name]
            value, categories[axis_name] = _categorize(value, categories.get(axis_name, []))
            axis = getattr(spec, axis_name)
            if axis.ticks is None:
                spec = replace(spec, **{axis_name: replace(axis, ticks=categories[axis_name])})

        coerced = coerce_channel(func_name, ch, value)
        bound[ch.name] = coerced
        if slot[0] == "args":
            args[slot[1]] = coerced
        else:
            kwargs[slot[1]] = coerced

    check_lengths(func_name, channels, bound)
    return tuple(args), kwargs, spec


def _autolabel(spec: PlotSpec, axis_name: str, column: str) -> PlotSpec:
    """Fill an empty x/y axis label from a column name (immutably)."""
    axis = getattr(spec, axis_name)
    if not axis.label:
        return replace(spec, **{axis_name: replace(axis, label=column)})
    return spec
