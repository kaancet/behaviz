# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## RULE #1: PLOTS MUST BE DATA-ACCURATE

**The most important thing in this repository. It overrides every other instruction, convenience and feature. NEVER make a change that produces erroneous, faulty or inaccurate plots. NEVER.**

- Never silently aggregate, drop, reorder, hide, move or relabel the user's data. Transformations happen only when the user explicitly asks for them (e.g. manipulators). If a backend cannot draw the data faithfully, raise an error instead of approximating.
- Verify every plotting change on all three backends (matplotlib, bokeh): read positions, values and tick labels back from what was drawn and compare them with the input. "Tests pass" or "no exception" is not proof.
- Include the awkward cases: repeated x values or labels, `bottom=`/`left=`, horizontal plots, `group=`/`hue=`, and several calls on the same axes.
- If a change cannot be shown to be accurate, do not make it. Tell the user, including about inaccuracies you find in existing code.

## Commands

Python ≥3.10 (`.python-version` pins 3.12). Dependencies are managed with `uv`; `dev` (pytest, polars, pre-commit, ipykernel) and `docs` are `[dependency-groups]` in `pyproject.toml`.

```bash
uv sync                                   # install package + dev group
uv run pytest tests/                      # full suite (also the pre-commit hook and CI step)
uv run pytest tests/test_core.py::test_name -x   # single test
uv run --group docs mkdocs serve          # docs preview (mkdocs.yml; built on Read the Docs)
uv run behaviz init|list|where            # preset-dir CLI (behaviz/cli.py)
```

- `tests/conftest.py` forces matplotlib's `Agg` backend and closes all figures after each test. Backend-parametrized tests call `bv.set_renderer(...)` and reset to matplotlib afterward (see `tests/test_grouping.py`).
- Ruff config lives in `pyproject.toml` (`E`,`F`,`W`; `E501`/`W293` ignored). Ruff is not a declared dependency.
- CI (`.github/workflows/tests.yml`) runs pytest on 3.10–3.12 and installs `.[dev]`, but `dev` is a dependency *group*, not an extra, so optional test deps like polars may be absent there.

## Architecture

The same `bv.plot_*` call renders through matplotlib or bokeh. `docs/architecture.md` is a stub; the real picture needs several files:

**Call flow.** `plot_*` function → `@plot_function` decorator (`core/plot_setup.py`) → active `Renderer` (`backends/`).
The decorator does everything uniform: resolves `ax=` (explicit, or the active `bv.canvas` block via a `ContextVar` in `core/context.py`), binds/resolves/coerces declared `Channel`s (`core/channels.py`; column names are resolved against the reserved `data=` kwarg and auto-fill axis labels), handles `group=`/`hue=` splitting (`core/grouping.py`, mode `"overlay"` or `"dodge"`), creates the figure from the `PlotSpec`, calls the body, then `apply_axis_spec`. The body must accept keyword-only `ax`/`spec` and return `ax` or `(ax, *extra)`. Public return is `(fig, ax, *extra)`.

**Specs** (`spec/`): plain dataclasses (`PlotSpec` → `AxisSpec`, `FigureSpec`, `ColorbarSpec`), treated as immutable (`dataclasses.replace`). Backend-independent. `serialization.py` + `presets.py` persist them as versioned JSON under `~/.behaviz/presets` (override with `BEHAVIZ_HOME`); `PlotSpec.preset(...)` / `_style_presets.py` hold the built-in styles.

**Backends** (`backends/`): `Renderer` ABC (`renderer.py`) has one abstract method per plot type plus figure/axis/save/show. Optional capabilities (inset, shared colorbar, layout engine) default to raising `NotImplementedError`. `set_renderer("matplotlib"|"bokeh")` swaps a module-global instance (`renderer_manager.py`, backends self-register in `renderer_registry.py`).

- Each backend has an `Overrider` (`backends/override.py`) that routes user kwargs: `CANON_TO_NATIVE` expands canonical names (`color`, `label`…) to native ones (an explicit native key beats the canonical expansion; `[]` means drop), then `VALID_CALL_KWARGS[plot_type]` splits them into call-time kwargs vs. post-hoc artist setters (`apply_post`). The matplotlib tables are built at import by introspecting `Axes` signatures and artist setters, using each plot type's `mpl_dummy_args`.
- Opt-in hover tooltips (`hover_annotate=True`) are stripped from kwargs before routing and attached by per-backend `HoverEngine`s.

**Registry** (`core/plot_registry.py`, `core/registry_validation.py`): `ALL_PLOTS` maps each plot type to its native method per backend. `import behaviz.backends` calls `validate_registry()`, which raises `RuntimeError` at import if any concrete `Renderer` lacks a registered plot method or any `Overrider.VALID_CALL_KWARGS` lacks an entry.

**Adding a plot type:** add a `PlotType` to `ALL_PLOTS`; add the abstract method to `Renderer`; implement it on every concrete renderer; add a `VALID_CALL_KWARGS` entry in every overrider; then the public function. Plain `(x, y)` plots only need a `_make_xy_plot(...)` entry in `core/core_factory.py`; others are hand-written in `core/core.py` (or `core/flows.py` / `core/auxiliary.py`). Export from `behaviz/__init__.py`.

**Composite plots** (`composite_plots/`): built from the basic plot functions inside their own `@plot_function`. `split_styles` routes `**overrides` to sub-components by prefix (`bar_color=`, `scatter_alpha=`); unprefixed kwargs apply to all, prefixed win.

**Manipulations** (`manipulations/`): `VisualManipulator` dispatches to strategy classes (jitter/smoother/normaliser/binner) registered in name→instance dicts in `manipulator.py`. Results are frozen `ManipulationResult`s that keep the original data; plotted data is never mutated.

**Scales** (`core/scales.py`, `backends/*/bilog_scale.py`): backend-agnostic tick math (log decade snapping, `"bilog"` math) lives in core; each backend has its own bilog implementation (matplotlib: a registered scale; bokeh: transforms data and relabels axes via `apply_bilog_axes`/`sync_bilog_data`). `AxisSpec.scale` accepts a string or `ScaleType` and normalises to the string. `core/axis.py` (`bv.set_xaxis/set_yaxis`) changes one axis setting by looking up the axes' last spec in a `WeakKeyDictionary` (`context.py`).

**Figure output / layout** (`io.py`, `core/layout.py`): `save`, `canvas`, `grid`, `inset`, `shared_colorbar`. `make_figure`/`make_grid` call `plt.style.use(["default", style])` so rcParams from one spec never leak into the next figure.

## Gotchas

- `io.py` deliberately duplicates `core.DEFAULT_SPEC` as `_DEFAULT_SPEC` to avoid importing the plot functions.
- `behaviz/__init__.py` `__all__` lists `"plot_distribution"`, which doesn't exist, so `from behaviz import *` raises.
- `__version__` comes from installed package metadata, not `pyproject.toml` directly. Reinstall after bumping the version.
- `examples/*.ipynb` are the usage demos (no automated run); `docs/res/embeds/*.html` are pre-rendered bokeh outputs.
